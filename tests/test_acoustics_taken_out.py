"""What served acoustics only, taken out in 0.33.0, the owner's decision of 15 December 2026 ("We're focused on
electronics measurements. Not acoustics."): a loudspeaker driver's parameters (Thiele-Small) on the Impedance page, with
the three settings they were typed in (imp.re, imp.sd, imp.mass), and the Impulse gate of Frequency response, with its
two settings (fr.gate, fr.gateMs). The Impedance page itself stays whole, a loudspeaker among the parts it measures.

Nothing stored is rewritten: a project, preset, setup or sequence an earlier version kept that names them opens without
an error and does not read them; a program that sends one is refused as for any key the program doesn't have; a run
kept with a driver's parameters or gated readings keeps them in its record and reads as kept in every view that
remains, and analysed again it is read without them."""
import gzip
import json
from pathlib import Path

import pytest

from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store

GONE = {"imp": ("re", "sd", "mass"), "fr": ("gate", "gateMs")}
OLD_IMP = {"re": 5.6, "sd": 132.0, "mass": 10.0}
OLD_FR = {"gate": "On", "gateMs": 5.0}
DRIVER_IDS = {"fs", "f1", "f2", "qms", "qes", "qts", "re", "r0", "zmax", "sd", "vas", "mms", "cms", "departure"}
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "present" / "analog"


def kept_fixture(name):
    return json.loads(gzip.decompress((FIXTURE / f"{name}.json.gz").read_bytes()).decode("utf-8"))


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


@pytest.fixture
def woofer(tmp_path):
    """The Loudspeaker driver demo device on the impedance jig: the Impedance page's demo, kept."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Woofer")
    c.connect()
    c.patch_settings({"analyzer": {"demoDevice": "Loudspeaker driver", "settle": 0.1}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    yield c
    c.shutdown()


def _record(c, rid):
    return c.session.path / "runs" / f"{rid}.json"


def test_the_settings_are_gone_retired_and_a_program_sending_them_is_refused(ctl):
    for g, keys in GONE.items():
        assert not set(keys) & set(ST.SCHEMA[g]), g
        assert all(ST.RETIRED_KEYS.get((g, k)) == "0.33.0" for k in keys)
    ctl.new_project("Kept", {"dut": "none"})
    for g, keys in GONE.items():
        for k in keys:
            with pytest.raises(ApiError) as e:
                ctl.patch_settings({g: {k: dict(OLD_IMP, **OLD_FR)[k]}})
            assert e.value.status == 400 and e.value.code == "invalid_setting", (g, k)
    assert not (Path(ST.__file__).resolve().parent / "ts.py").exists()          # the driver's readout, app/ts.py
    from qa403 import measure as M
    assert not hasattr(M, "gated_response")


def test_the_guide_has_neither_topic_and_no_sentence_points_to_them():
    root = Path(__file__).resolve().parents[1]
    help_ = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    assert not {"ts", "card_ts", "card_ts_mass", "fr_gate"} & set(help_["topics"])
    text = json.dumps(help_, ensure_ascii=False)
    for gone in ("Thiele", "Driver card", "Added mass", "added-mass", "Impulse gate", "Gate length", "measurement microphone",
                 "house curve", "a loudspeaker’s room"):
        assert gone not in text, gone
    from app import present_analog as PA
    assert not [k for k in PA.CARD_TOPICS if k.startswith("card_ts")]
    assert not {k for k, (_, topic) in PA.HELP.items() if topic.startswith("card_ts")}


def test_a_project_kept_by_an_earlier_version_holding_them_opens_without_them(ctl, tmp_path):
    info = ctl.new_project("Kept", {"dut": "none"})
    path = info.get("path") or ctl.project_info()["path"]
    ctl.close_project()
    f = next((tmp_path / "data").rglob("project.json"))
    data = json.loads(f.read_text(encoding="utf-8"))
    data["settings"].setdefault("imp", {}).update(OLD_IMP)
    data["settings"].setdefault("fr", {}).update(OLD_FR)
    f.write_text(json.dumps(data), encoding="utf-8")
    ctl.open_project(path)
    for g, keys in GONE.items():
        assert not set(keys) & set(ctl.settings[g]) and not set(keys) & set(ctl.state()["settings"][g]), g


def test_a_preset_and_a_setup_kept_with_them_apply_the_rest_and_list_them(ctl):
    ctl.new_project("Kept", {"dut": "none"})
    saved = ctl.store.presets()
    saved["fr"] = {"Old": {"made": "2026-12-01T10:00:00", "settings": dict(OLD_FR, smooth="12"), "limit": None}}
    saved["imp"] = {"Old": {"made": "2026-12-01T10:00:00", "settings": dict(OLD_IMP, smooth="6"), "limit": None}}
    ctl.store.save_presets(saved)
    r = ctl.apply_preset("fr", "Old")
    assert ctl.settings["fr"]["smooth"] == "12" and {x.split(":")[0] for x in r["ignored"]} == {"fr.gate", "fr.gateMs"}
    r = ctl.apply_preset("imp", "Old")
    assert ctl.settings["imp"]["smooth"] == "6" and {x.split(":")[0] for x in r["ignored"]} == {"imp.re", "imp.sd", "imp.mass"}
    r = ctl.apply_setup({"format": "qa403-setup", "settings": {"fr": dict(OLD_FR, smooth="3"), "imp": dict(OLD_IMP, smooth="3")}})
    assert ctl.settings["fr"]["smooth"] == "3" and ctl.settings["imp"]["smooth"] == "3"
    assert {x.split(":")[0] for x in r["ignored"]} == {"fr.gate", "fr.gateMs", "imp.re", "imp.sd", "imp.mass"}


def test_a_sequence_kept_with_the_gate_still_runs_its_response_step(ctl, tmp_path):
    ctl.new_project("Kept", {"dut": "none"})
    rec = {"format": "timbrescope-recipe", "version": 1, "name": "An old response", "device": "",
           "steps": [{"name": "Response", "meas": "fr", "settings": {"fr": dict(OLD_FR, method="Chirp", len=65536)}}]}
    f = tmp_path / "old.json"
    f.write_text(json.dumps(rec), encoding="utf-8")
    got = ctl.import_recipe(str(f))
    assert got["steps"][0]["settings"]["fr"] == {"method": "Chirp", "len": 65536}
    assert ctl.check_recipe(rec) is not None


def test_a_new_impedance_run_of_the_demo_loudspeaker_has_no_driver_s_parameters(woofer):
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    got = c.results("imp")
    res = got["results"]
    assert "ts" not in res and "fs " not in res["summary"] and "Qts" not in res["summary"]
    ids = {f["id"] for f in got["present"]["figures"]}
    assert not ids & DRIVER_IDS and {"z1k", "zMin", "zMax"} <= ids
    assert "Driver" not in c.run_csv(got["runId"], analysis="measured")


def _keep_as_032(c, rid, ts, tail):
    """The run's record rewritten as 0.32.0 kept an Impedance run of a driver: its driver's parameters (`ts`), its
    summary with their words, the three settings they were typed in."""
    f = _record(c, rid)
    rec = json.loads(f.read_text(encoding="utf-8"))
    rec["results"]["ts"] = ts
    if tail:
        rec["results"]["summary"] += " · " + tail
    rec["settings"]["imp"].update(re=0.0, sd=0.0, mass=0.0)
    rec["appVersion"] = "0.32.0"
    f.write_text(json.dumps(rec), encoding="utf-8")
    return rec


def test_a_run_kept_with_a_driver_s_parameters_reads_as_kept_without_them(woofer):
    from app import reanalyse as RA
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    old = kept_fixture("imp")["results"]
    rec = _keep_as_032(c, rid, old["ts"], "fs 42 Hz, Qts 0.386 as a driver in free air")
    c.open_run(rid)
    got = c.results("imp")
    # as kept: its summary and its record's member, nothing rewritten; no driver's card, row or CSV line
    assert got["results"]["summary"] == rec["results"]["summary"] and got["results"]["ts"] == old["ts"]
    assert json.loads(_record(c, rid).read_text(encoding="utf-8")) == rec
    assert not {f["id"] for f in got["present"]["figures"]} & DRIVER_IDS
    for analysis in ("measured", "now"):
        csv = c.run_csv(rid, analysis=analysis)
        assert "Driver" not in csv and "Thiele" not in csv, analysis
    # analysed again: read without them, the settings taken out not said to be assumed, the summary today's
    again = RA.for_app(c, rid, {"settings": None, "keep": False})
    assert "ts" not in again["results"] and not [a for a in again["assumed"] if a["setting"].startswith("imp.")]
    assert again["sameAsKept"] is False and "results.summary" in again["differences"], again["differences"]
    assert again["results"]["summary"] + " · fs 42 Hz, Qts 0.386 as a driver in free air" == rec["results"]["summary"]
    kept = RA.for_app(c, rid, {"settings": None, "keep": True})
    new = c.run_record(kept["keptAs"])
    assert not {"re", "sd", "mass"} & set(new["settings"]["imp"]) and "ts" not in new["results"] and "freeAir" not in new


def test_a_part_kept_with_no_driver_s_parameters_analysed_again_is_the_same_as_kept(woofer):
    """0.32.0 kept `ts: null` for every part with no driver's resonance (a resistor, a capacitor, a winding): a member that
    said nothing, whose absence now is no figure that moved."""
    from app import reanalyse as RA
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    _keep_as_032(c, rid, None, "")
    again = RA.for_app(c, rid, {"settings": None, "keep": False})
    assert again["sameAsKept"] is True, again["differences"]


def test_an_added_mass_run_kept_by_an_earlier_version_reads_as_kept_and_pairs_with_nothing(woofer):
    from app import reanalyse as RA
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    old = kept_fixture("imp_mass")["results"]
    rec = _keep_as_032(c, rid, old["ts"], "fs 33.7 Hz and Qts 0.479 with 10 g, Vas 19.7 litres")
    f = _record(c, rid)
    rec["settings"]["imp"].update(mass=10.0, sd=132.0)
    rec["freeAir"] = {"id": "r0000", "fs": 42.0, "why": None}
    f.write_text(json.dumps(rec), encoding="utf-8")
    c.open_run(rid)
    got = c.results("imp")
    assert got["results"]["ts"] == old["ts"] and not {f["id"] for f in got["present"]["figures"]} & DRIVER_IDS
    assert all("on the cone" not in line for line in got["present"].get("heading", []) if isinstance(line, str))
    again = RA.for_app(c, rid, {"settings": None, "keep": False})
    assert "pairedWith" not in again and not [a for a in again["assumed"] if a["setting"] in ("pairedWith", "imp.mass")]
    assert c.all_changes()["imp"]["extras"] is False


def test_a_response_kept_with_the_gate_on_reads_as_kept_and_analysed_again_without_it(ctl):
    from app import reanalyse as RA
    ctl.new_project("Kept", {"dut": "none"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.patch_settings({"fr": {"method": "Chirp"}})
    ctl.wait_job(ctl.run("fr")["id"], 120)
    got = ctl.results("fr")
    rid, res = got["runId"], got["results"]
    assert "gate" not in res
    f = _record(ctl, rid)
    rec = json.loads(f.read_text(encoding="utf-8"))
    # as 0.32.0 kept a gated run: its settings, its result's gate, and figures read from the first 5 ms alone
    rec["settings"]["fr"].update(OLD_FR)
    rec["results"]["gate"] = {"ms": 5.0, "lowHz": 200.0}
    rec["results"]["summary"] = rec["results"]["summary"] + " (gated)"
    rec["appVersion"] = "0.32.0"
    f.write_text(json.dumps(rec), encoding="utf-8")
    ctl.open_run(rid)
    shown = ctl.results("fr")
    assert shown["results"]["gate"] == {"ms": 5.0, "lowHz": 200.0} and shown["results"]["summary"] == rec["results"]["summary"]
    assert ctl.all_changes()["fr"]["applied"] == [] and ctl.all_changes()["fr"]["run"] == []
    again = RA.for_app(ctl, rid, {"settings": None, "keep": False})
    assert "gate" not in again["results"] and not [a for a in again["assumed"] if a["setting"].startswith("fr.gate")]
    assert again["sameAsKept"] is False and "results.gate" in again["differences"], again["differences"]
    # a response kept with the gate off (gate: null, every run of 0.32.0) is the same as kept, analysed again
    rec["settings"]["fr"].update(gate="Off")
    rec["results"]["gate"] = None
    rec["results"]["summary"] = res["summary"]
    f.write_text(json.dumps(rec), encoding="utf-8")
    assert RA.for_app(ctl, rid, {"settings": None, "keep": False})["sameAsKept"] is True


def test_a_program_naming_them_meets_what_it_meets_for_any_key_the_program_doesn_t_have(tmp_path):
    """Over HTTP, as docs/api.md's "Since 0.33.0" note says: PATCH /settings 400 invalid_setting, PUT /presets/{m} 400
    bad_settings, POST /runs/{id}/analyse 400 no_such_setting."""
    from app.client import Client, ClientError
    from app.server import AppServer
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        c.new_project("Kept", dut="none")
        c.set(analyzer={"settle": 0.1}, fr={"len": 65536})
        c.connect(demo=True)
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        rid = c.run("fr", wait=True)["runIds"][-1]
        calls = [("PATCH", "/api/v1/settings", {"fr": {"gate": "On"}}, "invalid_setting"),
                 ("PATCH", "/api/v1/settings", {"imp": {"mass": 10.0}}, "invalid_setting"),
                 ("PUT", "/api/v1/presets/fr", {"name": "Gated", "settings": {"gateMs": 5.0}}, "bad_settings"),
                 ("PUT", "/api/v1/presets/imp", {"name": "Driver", "settings": {"sd": 132.0}}, "bad_settings"),
                 ("POST", f"/api/v1/runs/{rid}/analyse", {"settings": {"fr": {"gate": "On"}}}, "no_such_setting")]
        for method, path, body, code in calls:
            with pytest.raises(ClientError) as e:
                c.request(method, path, body)
            assert e.value.status == 400 and e.value.code == code, (method, path, e.value.code, e.value.message)
    finally:
        ctl.shutdown()
        srv.stop()
