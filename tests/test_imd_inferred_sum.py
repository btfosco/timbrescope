"""An Intermodulation run kept with no record of its IMD summation method (made before the setting was kept with each
run, 11 November 2026, when every product was added as a power): every route that works its figures out again works
them out as Powers, so it gives what it stored, and wherever the run lists its settings it says the setting is inferred.
A run that holds the setting is untouched. The run's file is never written."""
import csv
import hashlib
import io
import json
from pathlib import Path

import pytest

from app import reanalyse as RA
from app import report as RP
from app import settings as ST
from app.controller import Controller
from app.store import Store
from qa403.fake import FakeAnalyzer


def _ctl(tmp_path):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.01, 0.003))   # noqa: E731
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("IMD kept earlier")
    c.patch_settings({"analyzer": {"settle": 0.1}, "imd": {"std": "SMPTE", "fft": 32768, "level": -6.0, "sum": "Powers"}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    return c


def _imd(res):
    return {ch: res["channels"][ch]["imd"] for ch in "LR"}


@pytest.fixture(scope="module")
def kept(tmp_path_factory):
    """Two runs made with Powers: r0001 with its record's IMD summation method taken out (as an earlier version kept
    it), r0002 left holding it. Today's setting is then put to Voltages."""
    tmp = tmp_path_factory.mktemp("imdsum")
    c = _ctl(tmp)
    for _ in range(2):
        assert c.wait_job(c.run("imd")["id"], 300)["state"] == "done"
    p = Path(c.session.path) / "runs" / "r0001.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    del rec["settings"]["imd"]["sum"]
    p.write_text(json.dumps(rec), encoding="utf-8")
    c.patch_settings({"imd": {"sum": "Voltages"}})
    stored = {rid: _imd(c.session.run_record(rid)["results"]) for rid in ("r0001", "r0002")}
    yield c, stored, p
    c.shutdown()


def _digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_the_inferred_value_is_powers_and_voltages_only_where_that_version_added_voltages():
    s = ST.defaults()
    del s["imd"]["sum"]
    assert ST.inferred(s) == {("imd", "sum"): "Powers"}
    s["imd"].update(std="CCIF", ccifRef="Both tones")             # an IEC difference-tone run added an order's two as voltages
    assert ST.inferred(s) == {("imd", "sum"): "Voltages"}
    s["imd"].update(std="DIM30")                                  # the setting does not apply: nothing inferred
    assert ST.inferred(s) == {}
    s = ST.defaults()
    assert ST.inferred(s) == {}                                   # a run that holds it


def test_every_route_works_the_run_out_as_powers_and_gives_what_it_stored(kept):
    c, stored, p = kept
    before = _digest(p)
    old, new = stored["r0001"], stored["r0002"]
    assert old == pytest.approx(new, abs=0.3)                     # (two runs of the same device, both made with Powers)
    # opened, as measured and recalculated with today's settings (Voltages): Powers, its stored figures
    c.open_run("r0001")
    assert _imd(c.results("imd")["results"]) == old
    c.set_analysis("imd", "analysed again")
    got = c.results("imd")
    assert got["present"]["mode"]["analysis"] == "analysed again"
    assert _imd(got["results"]) == pytest.approx(old, abs=1e-9)
    # an overlay, and runs side by side, recalculated
    assert _imd(c.run_results("r0001", "now")["results"]) == pytest.approx(old, abs=1e-9)
    # analysed again from its record alone (the command line's and the API's re-analysis)
    again = RA.analyse_again(c.session, "r0001")
    assert _imd(again["results"]) == pytest.approx(old, abs=1e-9) and not again.get("differences")
    said = [a for a in again["assumed"] if a["setting"] == "imd.sum"]
    assert said and said[0]["value"] == "Powers" and "inferred" in said[0]["words"], again["assumed"]
    # the CSV recalculated: the same figure
    t = c.run_csv("r0001", "now")
    assert "Powers (inferred)" in t or "inferred" in t
    # the run that holds its setting: today's Voltages, 3 dB over what it stored, as any analysis setting changed
    c.open_run("r0002")
    c.set_analysis("imd", "analysed again")
    assert _imd(c.results("imd")["results"])["L"] == pytest.approx(new["L"] + 3.01, abs=0.1)
    assert _digest(p) == before                                   # nothing stored is rewritten


def test_the_run_says_its_setting_is_inferred_wherever_it_lists_its_settings(kept):
    c, stored, p = kept
    c.open_run("r0001")
    pres = c.results("imd")["present"]
    inf = pres.get("inferred") or []
    assert [(x["group"], x["key"], x["value"]) for x in inf] == [("imd", "sum", "Powers")], inf
    assert "inferred" in inf[0]["said"] and len(inf[0]["why"].split()) <= 12
    # the changed settings: this run Powers (inferred), the next run Voltages; today's setting not moved by opening it
    assert c.settings["imd"]["sum"] == "Voltages"
    ch = c.all_changes()["imd"]
    it = [x for x in ch["run"] + ch["applied"] if x["key"] == "sum"]
    assert len(it) == 1 and it[0] in ch["run"] and it[0]["was"] == "Powers" and it[0]["inferred"] is True, ch
    assert it[0]["recorded"] is False
    # changing today's setting is a change for the next run: the run on show is not worked out again for it
    c.patch_settings({"imd": {"sum": "Powers"}})
    assert c.results("imd")["present"]["mode"]["analysis"] == "as measured"
    assert not [x for x in c.all_changes()["imd"]["run"] if x["key"] == "sum"]
    c.patch_settings({"imd": {"sum": "Voltages"}})
    assert c.results("imd")["present"]["mode"]["analysis"] == "as measured"
    # the report's settings table and the CSV's settings
    rec = c.session.run_record("r0001")
    rows = dict(RP._setting_parts(rec, "imd"))
    assert any("Powers (inferred)" in v for v in rows.values()), rows
    t = c.run_csv("r0001", "measured")
    assert any("inferred" in ",".join(r) for r in csv.reader(io.StringIO(t))), t[:2000]
    # the run that holds it says nothing of the kind
    c.open_run("r0002")
    assert not c.results("imd")["present"].get("inferred")
    rec2 = c.session.run_record("r0002")
    assert not any("inferred" in v for v in dict(RP._setting_parts(rec2, "imd")).values())
