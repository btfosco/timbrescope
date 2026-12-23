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
from conftest import quick_settle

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
    quick_settle(c)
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


# -- the fix round: what a kept run was measured under, and what a recalculation leaves out, said ----------------------

def _kept_gated(ctl):
    """A log sweep, its record rewritten as 0.32.0 kept one with the gate on (5 ms) and figures it read from that alone."""
    ctl.new_project("Kept", {"dut": "none"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.patch_settings({"fr": {"method": "Chirp"}})
    ctl.wait_job(ctl.run("fr")["id"], 120)
    rid = ctl.results("fr")["runId"]
    f = _record(ctl, rid)
    rec = json.loads(f.read_text(encoding="utf-8"))
    rec["settings"]["fr"].update(OLD_FR)
    rec["results"]["gate"] = {"ms": 5.0, "lowHz": 200.0}
    rec["results"]["channels"]["L"]["gain1k"] = rec["results"]["channels"]["L"]["gain1k"] + 0.5      # (read from 5 ms alone)
    rec["appVersion"] = "0.32.0"
    f.write_text(json.dumps(rec), encoding="utf-8")
    return rid


def test_one_rule_gives_a_kept_run_s_words_for_what_it_was_measured_under():
    from app import reanalyse as RA
    assert RA.measured_under("fr", {}, {"gate": {"ms": 5.0, "lowHz": 200.0}}) == ["gated 5 ms when measured"]
    assert RA.measured_under("fr", {}, {"gate": None}) == [] and RA.measured_under("fr", {}, {}) == []
    assert RA.measured_under("imp", {"imp": {"mass": 10.0}}, {}) == ["10 g on the cone when measured"]
    assert RA.measured_under("imp", {"imp": {}}, {"ts": {"massG": 12.5}}) == ["12.5 g on the cone when measured"]
    assert RA.measured_under("imp", {"imp": {"mass": 0.0}}, {"ts": None}) == []
    assert RA.measured_under("thd", {"imp": {"mass": 10.0}}, {"gate": {"ms": 5.0}}) == []      # (another page: nothing)


def test_version_results_are_by_measurement_and_forgive_nothing_on_another_page():
    from app import reanalyse as RA
    assert set(RA.VERSION_RESULTS) == {"fr", "imp"} and set(RA.VERSION_RESULTS["fr"]) == {"gate"} and set(RA.VERSION_RESULTS["imp"]) == {"ts"}
    assert RA.same_figures({"results": {"meas": "fr", "x": 1}}, {"results": {"meas": "fr", "x": 1, "gate": None}}) == []
    assert RA.same_figures({"results": {"meas": "imp", "x": 1}}, {"results": {"meas": "imp", "x": 1, "ts": None}}) == []
    assert RA.same_figures({"results": {"meas": "thd", "x": 1}}, {"results": {"meas": "thd", "x": 1, "gate": None}}) == ["results.gate"]
    assert RA.same_figures({"results": {"meas": "fr", "x": 1}}, {"results": {"meas": "fr", "x": 1, "ts": None}}) == ["results.ts"]


def test_a_kept_gated_run_says_so_where_it_is_shown_as_measured_and_a_recalculation_names_what_it_left_out(ctl):
    from app import plots
    from app import reanalyse as RA
    rid = _kept_gated(ctl)
    ctl.open_run(rid)
    got = ctl.results("fr")
    assert got["analysis"] == "as measured" and got["measuredUnder"] == ["gated 5 ms when measured"] and "takenOut" not in got
    from app.runpage import Page as RunPage
    page = RunPage("fr", ctl.run_record(rid), got.get("present"))
    assert "gated 5 ms when measured" in page.run_line()
    png_title = []
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    plots.draw(ax, "fr", got["results"], ctl.run_record(rid)["settings"], "gain")
    png_title.append(ax.get_title(loc="left"))
    plt.close(fig)
    assert "gated 5 ms when measured" in png_title[0]
    # recalculated: its answer names what this version took out, apart from the twenty differences listed
    again = RA.for_app(ctl, rid, {"settings": None, "keep": False})
    assert [x["member"] for x in again["takenOut"]] == ["gate"] and len(again["takenOut"][0]["words"].split()) <= 12
    assert "0.33.0" in again["takenOut"][0]["why"]
    ctl.set_analysis("fr", "analysed again")
    now = ctl.results("fr")
    assert now["analysis"] == "analysed again" and [x["member"] for x in now["takenOut"]] == ["gate"] and "measuredUnder" not in now
    # a run with the gate off says nothing of it
    ctl.wait_job(ctl.run("fr")["id"], 120)
    fresh = ctl.results("fr")
    assert "measuredUnder" not in fresh and RA.for_app(ctl, fresh["runId"], {"settings": None, "keep": False})["takenOut"] == []


def test_a_comparison_and_an_overlay_say_a_gated_run_s_condition(ctl):
    rid = _kept_gated(ctl)
    ctl.wait_job(ctl.run("fr")["id"], 120)
    other = ctl.results("fr")["runId"]
    t = ctl.compare("fr", [rid, other], analysis="measured")
    assert "gated 5 ms when measured" in t["differs"] and f"{rid} gated 5 ms when measured" in t["analysisWords"]
    ov = ctl.run_results(rid, analysis="measured")
    assert ov["measuredUnder"] == ["gated 5 ms when measured"] and "measuredUnder" not in ctl.run_results(other, analysis="measured")
    path = ctl.save_compare("fr", [rid, other], analysis="measured")["path"]
    assert "gated 5 ms when measured" in Path(path).read_text(encoding="utf-8")


def test_a_kept_added_mass_run_says_its_mass_and_a_recalculation_names_the_driver_s_parameters(woofer):
    from app import reanalyse as RA
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    old = kept_fixture("imp_mass")["results"]
    rec = _keep_as_032(c, rid, old["ts"], "fs 33.7 Hz and Qts 0.479 with 10 g, Vas 19.7 litres")
    rec["settings"]["imp"].update(mass=10.0, sd=132.0)
    _record(c, rid).write_text(json.dumps(rec), encoding="utf-8")
    c.open_run(rid)
    got = c.results("imp")
    assert got["measuredUnder"] == ["10 g on the cone when measured"]
    from app.runpage import Page as RunPage
    assert "10 g on the cone when measured" in RunPage("imp", c.run_record(rid), got.get("present")).run_line()
    again = RA.for_app(c, rid, {"settings": None, "keep": False})
    assert [x["member"] for x in again["takenOut"]] == ["ts"]
    c.set_analysis("imp", "analysed again")
    now = c.results("imp")
    assert now["measuredUnder"] == ["10 g on the cone when measured"] and [x["member"] for x in now["takenOut"]] == ["ts"]


def test_the_window_shows_the_server_s_words_in_the_run_line_and_beside_recalculated(tmp_path):
    from present_claims import load
    from test_present_page import _drawn, _got
    got = _got(load("analogue_thd"))
    got["measuredUnder"] = ["gated 5 ms when measured"]
    a = _drawn(tmp_path, got, " return QA.pages.runLine('thd');")
    assert "gated 5 ms when measured" in a
    got["present"]["mode"]["analysis"] = "analysed again"
    got["takenOut"] = [{"member": "gate", "version": "0.33.0", "words": "Its 5 ms impulse gate was taken out: read whole now",
                        "why": "The Impulse gate was taken out of the program in 0.33.0."}]
    b = _drawn(tmp_path, got, " return QA.tiles('thd');")
    assert "Recalculated under today’s settings" in b and "Its 5 ms impulse gate was taken out: read whole now" in b
    assert "The Impulse gate was taken out of the program in 0.33.0." in b


DRIVER_CHECKS = [
    {"level": "warn", "text": "The resonance's peak (fs ÷ Qms, 10.0 Hz wide) spans only 2.7 of the sweep's 0.366 Hz frequency "
                              "steps: Qms and Zmax read low here, and Qes and Qts may too. A Length of 262144 or more reads it."},
    {"level": "warn", "text": "f1 × f2 ÷ fs² is 0.950, under the 1 an inductance-free driver gives: the voice coil's inductance "
                              "makes Qes and Qts read high here (by a few %, more as it falls), and Qms a little."},
    {"level": "warn", "text": "The DC resistance typed, 4 Ω, is well under the curve's lowest |Z|, 5.63 Ω: a driver's lowest |Z| "
                              "is seldom more than a few % above its Re. Check the ohmmeter's reading, its leads' own resistance "
                              "taken off: a low Re makes Qes and Qts read low."},
]


def test_a_kept_run_s_driver_checks_are_kept_unread_everywhere(woofer):
    """The driver readout's three check families are taken out with it: a kept run carrying their lines shows none of
    them, in its checks, its notices, its flags, its CSV or its report, and the Guide has no topic for them."""
    from app import engine as E
    from app import present as PR
    from app import report as RP
    from dac import names as NM
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    rec = _keep_as_032(c, rid, kept_fixture("imp")["results"]["ts"], "fs 42 Hz, Qts 0.386 as a driver in free air")
    rec["results"]["checks"] = list(rec["results"].get("checks") or []) + DRIVER_CHECKS
    _record(c, rid).write_text(json.dumps(rec), encoding="utf-8")
    c.open_run(rid)
    got = c.results("imp")
    assert len(got["results"]["checks"]) >= 3                         # kept in its record as kept
    p = got["present"]
    said = json.dumps([p.get("checks"), p.get("notices"), p.get("checkTable")], ensure_ascii=False)
    for gone in ("resonance's peak", "f1 × f2", "DC resistance typed", "Qes", "Qms"):
        assert gone not in said, gone
    assert not [k for k in p.get("checks") or [] if str(k.get("id", "")).startswith("ts.")]
    assert not [f for f in E.run_flags("imp", got["results"]) if "Qes" in f["text"] or "Qms" in f["text"]]
    csv = c.run_csv(rid, analysis="measured")
    assert "resonance's peak" not in csv and "f1 × f2" not in csv and "DC resistance typed" not in csv
    assert not [x for x in RP._check_lines(dict(got["results"], meas="imp")) if "Qes" in x or "Qms" in x]
    assert not {"ts.resolution", "ts.inductance", "ts.re_low"} & set(NM.ANALOGUE) and not {"tsres", "tsind", "tsre"} & set(NM.INFO)
    root = Path(__file__).resolve().parents[1]
    topics = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    assert not {"check_tsres", "check_tsind", "check_tsre"} & set(topics)
    assert all(NM.retired_check("imp", x) for x in DRIVER_CHECKS) and not NM.retired_check("fr", DRIVER_CHECKS[0])
    # a new run of the demo loudspeaker carries none
    c.wait_job(c.run("imp")["id"], 120)
    assert not [x for x in c.results("imp")["results"]["checks"] if NM.retired_check("imp", x)]


def test_a_card_hidden_and_since_taken_out_is_not_counted_as_hidden(tmp_path):
    from present_claims import load
    from test_present_page import _drawn, _got
    got = _got(load("analogue_thd"))
    first = next(f["id"] for f in got["present"]["figures"] if f["card"])
    a = _drawn(tmp_path, got, " QA.S.ui.cardsOff = { thd: ['fs', 'qts'] }; return QA.tiles('thd');")
    assert "muted\">2 hidden" not in a and "muted\">1 hidden" not in a   # (the driver's cards, hidden once: no longer there)
    b = _drawn(tmp_path, got, " QA.S.ui.cardsOff = { thd: ['fs', " + json.dumps(first) + "] }; return QA.tiles('thd');")
    assert "muted\">1 hidden" in b


def test_a_preset_holding_a_retired_key_or_choice_says_in_use_where_the_rest_matches(ctl, tmp_path):
    """Apply leaves a retired key or choice out; the panel's comparison does too (the server names them: `retired`)."""
    ctl.new_project("Kept", {"dut": "none"})
    saved = ctl.store.presets()
    now = ctl.settings["fr"]
    saved["fr"] = {"Old": {"made": "2026-12-01T10:00:00", "settings": {"smooth": now["smooth"], "gate": "On", "gateMs": 5.0,
                                                                      "view": "Waterfall", "csdSpan": 5}, "limit": None}}
    ctl.store.save_presets(saved)
    p = ctl.presets("fr")[0]
    assert sorted(p["retired"]) == ["csdSpan", "gate", "gateMs", "view"] and p["settings"]["gate"] == "On"   # (as kept)
    from test_present_page import _drawn, _got
    from present_claims import load
    got = _got(load("analogue_thd"))
    html = _drawn(tmp_path, got, " QA.S.server.presets = { fr: " + json.dumps([p]) + " }; return QA.panels('fr');")
    assert "In use" in html
    p2 = dict(p, retired=[])
    html2 = _drawn(tmp_path, got, " QA.S.server.presets = { fr: " + json.dumps([p2]) + " }; return QA.panels('fr');")
    assert "In use" not in html2


def test_a_limit_kept_on_a_driver_row_judges_nothing_and_can_be_seen_and_removed(woofer, tmp_path):
    """A project of 0.32.0 with a limit on "Driver: fs" and a kept run: nothing raises; the limits list holds the rule
    and it can be removed; graded alone it gives no verdict (no PASS), beside another rule it is "not read" and the
    verdict counts the rules it read, as for any rule on a row a run lacks."""
    from app import limits as LM
    c = woofer
    c.patch_settings({"limits": {"on": True}})
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    rec = _keep_as_032(c, rid, kept_fixture("imp")["results"]["ts"], "fs 42 Hz, Qts 0.386 as a driver in free air")
    path = c.project_info()["path"]
    c.close_project()
    f = next((tmp_path / "data").rglob("project.json"))
    data = json.loads(f.read_text(encoding="utf-8"))
    rule = {"meas": "imp", "reading": "Driver: fs", "channel": "LR", "min": 50.0, "max": None, "margin": 0.0}
    data["settings"]["moreLimits"] = {"rules": [rule]}
    f.write_text(json.dumps(data), encoding="utf-8")
    c.open_project(path)
    assert c.more_limits()["rules"] == [rule]
    c.open_run(rid)
    got = c.results("imp")
    assert got["verdict"] is None and not (got.get("present") or {}).get("verdict")
    lim = dict(c.settings["limits"], on=True)
    assert LM.grade("imp", rec["results"], lim, {"rules": [rule]}) is None
    other = {"meas": "imp", "reading": "|Z| at 1 kHz", "channel": "LR", "min": 1.0, "max": None, "margin": 0.0}
    v = LM.grade("imp", rec["results"], lim, {"rules": [rule, other]})
    assert v["pass"] is True and [x["state"] for x in v["more"]] == ["not read", "pass"]
    assert c.edit_limit_rule({"index": 0, "was": c.more_limits()["rules"][0], "rule": None})["rules"] == []


def test_a_project_of_0_32_0_opened_on_another_demo_device_and_closed_loses_the_five_and_rewrites_no_run(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.new_project("Kept", {"dut": "none"})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.wait_job(c.run("fr")["id"], 120)
        path = c.project_info()["path"]
        rid = c.results("fr")["runId"]
        rf = _record(c, rid)
        r = json.loads(rf.read_text(encoding="utf-8"))
        r["settings"]["fr"].update(OLD_FR)
        r["settings"]["imp"].update(OLD_IMP)
        rf.write_text(json.dumps(r), encoding="utf-8")
        before = {p.name: p.read_bytes() for p in (rf.parent).glob("*")}
        c.close_project()
        f = next((tmp_path / "data").rglob("project.json"))
        data = json.loads(f.read_text(encoding="utf-8"))
        data["settings"]["fr"].update(OLD_FR)
        data["settings"]["imp"].update(OLD_IMP)
        f.write_text(json.dumps(data), encoding="utf-8")
        c.patch_settings({"analyzer": {"demoDevice": "Line stage"}})     # (the analyzer made again, as on a reconnect)
        c.open_project(path)
        c.connect()
        c.close_project()
        saved = json.loads(f.read_text(encoding="utf-8"))["settings"]
        assert not set(GONE["fr"]) & set(saved["fr"]) and not set(GONE["imp"]) & set(saved.get("imp") or {})
        assert {p.name: p.read_bytes() for p in (rf.parent).glob("*")} == before       # every run record byte for byte
    finally:
        c.shutdown()


def test_a_sequence_already_imported_with_the_gate_in_a_response_step_runs(ctl):
    ctl.new_project("Kept", {"dut": "none"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    rec = {"format": "timbrescope-recipe", "version": 1, "id": "old-response", "name": "An old response", "device": "",
           "steps": [{"name": "Response", "meas": "fr", "settings": {"fr": dict(OLD_FR, method="Chirp", len=65536)}}]}
    d = ctl.store.recipe_dir
    d.mkdir(parents=True, exist_ok=True)
    (d / "old-response.json").write_text(json.dumps(rec), encoding="utf-8")     # (kept in the folder by 0.32.0)
    job = ctl.wait_job(ctl.run_recipe("old-response", show=False)["id"], 300)
    assert job["state"] == "done", job
    made = ctl.run_record(job["runIds"][-1])
    assert made["meas"] == "fr" and "gate" not in made["results"] and not set(GONE["fr"]) & set(made["settings"]["fr"])


def test_undo_and_the_run_s_settings_on_a_kept_run_that_holds_them(ctl):
    rid = _kept_gated(ctl)
    ctl.open_run(rid)
    ctl.patch_settings({"fr": {"smooth": "6"}})
    ctl.undo()
    assert not set(GONE["fr"]) & set(ctl.settings["fr"])
    ctl.patch_settings({"fr": {"smooth": "6", "len": 262144}})
    ctl.revert("fr", "all")                               # (the run on show's settings back: the gate's not among them)
    assert not set(GONE["fr"]) & set(ctl.settings["fr"]) and ctl.settings["fr"]["smooth"] == ctl.run_record(rid)["settings"]["fr"]["smooth"]
    for keys in (["fr.gate"], ["fr.gateMs"], ["imp.mass"]):
        with pytest.raises(ApiError) as e:
            ctl.set_defaults(keys)
        assert e.value.status == 400, keys
    with pytest.raises(ApiError):
        ctl.revert("fr", group="fr", key="gate")


def test_the_report_of_a_kept_gated_run_and_of_a_kept_driver_run_makes_its_pages(ctl, woofer):
    from app.report import make_report
    rid = _kept_gated(ctl)
    out = make_report(ctl, "both", [rid], analysis="measured")
    assert out["pages"] >= 1 and out["files"]
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    r2 = c.results("imp")["runId"]
    rec = _keep_as_032(c, r2, kept_fixture("imp_mass")["results"]["ts"], "fs 33.7 Hz and Qts 0.479 with 10 g, Vas 19.7 litres")
    rec["settings"]["imp"].update(mass=10.0, sd=132.0)
    rec["results"]["checks"] = list(rec["results"].get("checks") or []) + DRIVER_CHECKS
    _record(c, r2).write_text(json.dumps(rec), encoding="utf-8")
    out2 = make_report(c, "both", [r2], analysis="measured")
    assert out2["pages"] >= 1
    csvs = [Path(x) for x in out2["files"] if str(x).endswith(".csv")]
    text = "".join(p.read_text(encoding="utf-8") for p in csvs)
    assert "Driver" not in text and "resonance's peak" not in text


# -- the closing round -----------------------------------------------------------------------------------------------

def _kept_mass_run(c):
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    rec = _keep_as_032(c, rid, kept_fixture("imp_mass")["results"]["ts"], "fs 33.7 Hz and Qts 0.479 with 10 g, Vas 19.7 litres")
    rec["settings"]["imp"].update(mass=10.0, sd=132.0)
    _record(c, rid).write_text(json.dumps(rec), encoding="utf-8")
    return rid, rec


def test_a_kept_recalculation_of_an_added_mass_run_still_says_its_mass(woofer):
    from app import reanalyse as RA
    c = woofer
    rid, _ = _kept_mass_run(c)
    kept = RA.for_app(c, rid, {"settings": None, "keep": True})["keptAs"]
    new = c.run_record(kept)
    assert "ts" not in new["results"]
    assert c.run_results(kept, analysis="measured")["measuredUnder"] == ["10 g on the cone when measured"]
    c.open_run(kept)
    assert c.results("imp")["measuredUnder"] == ["10 g on the cone when measured"]
    again = RA.for_app(c, kept, {"settings": None, "keep": False})       # (read again it is the same: the mass reads nothing)
    assert again["sameAsKept"] is True and not [a for a in again["assumed"] if a["setting"].startswith("imp.")]
    # a kept recalculation of a gated run says nothing of a gate: it was read whole


def test_conditions_compare_by_their_values_not_their_words(ctl):
    from app import reanalyse as RA
    a = {"id": "r0001", "settings": {"fr": {}}, "results": {"gate": {"ms": 10.01, "lowHz": 100.0}}}
    b = {"id": "r0002", "settings": {"fr": {}}, "results": {"gate": {"ms": 10.04, "lowHz": 99.6}}}
    assert RA.measured_under("fr", a["settings"], a["results"]) == RA.measured_under("fr", b["settings"], b["results"])
    assert RA.condition_values("fr", a["settings"], a["results"]) != RA.condition_values("fr", b["settings"], b["results"])
    assert RA.measured_under("fr", {}, {"gate": {"ms": "ten"}}) == [] and RA.measured_under("imp", {"imp": {"mass": "x"}}, {}) == []


def test_two_runs_gated_alike_in_words_but_not_in_length_are_said_to_differ(ctl):
    a = _kept_gated(ctl)
    ctl.wait_job(ctl.run("fr")["id"], 120)
    b = ctl.results("fr")["runId"]
    for rid, ms in ((a, 10.01), (b, 10.04)):
        f = _record(ctl, rid)
        rec = json.loads(f.read_text(encoding="utf-8"))
        rec["results"]["gate"] = {"ms": ms, "lowHz": 100.0}
        f.write_text(json.dumps(rec), encoding="utf-8")
    t = ctl.compare("fr", [a, b], analysis="measured")
    assert "gated 10 ms when measured" in t["differs"] and f"{a} gated 10 ms when measured" in t["analysisWords"]


def test_a_kept_grade_s_rule_on_a_driver_row_is_not_read_and_does_not_count(woofer, tmp_path):
    """A project as 0.32.0 left it: a rule on "Driver: fs" in force, and a run that failed it, its failing verdict kept in
    its record. With the limits unchanged the kept verdict is shown: the rule there reads "not read" and the pass is
    worked out from what remains (here the rule on |Z| at 1 kHz: a pass); alone, no verdict. The record is not changed."""
    from app import settings as ST
    c = woofer
    c.patch_settings({"limits": {"on": True}})
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    rec = _keep_as_032(c, rid, kept_fixture("imp")["results"]["ts"], "fs 42 Hz, Qts 0.386 as a driver in free air")
    driver = {"meas": "imp", "reading": "Driver: fs", "channel": "LR", "min": 50.0, "max": None, "margin": 0.0}
    other = {"meas": "imp", "reading": "|Z| at 1 kHz", "channel": "LR", "min": 1.0, "max": None, "margin": 0.0}
    z1k = rec["results"]["channels"]["Z"]["z1k"]
    base = {"meas": "imp", "channel": "LR", "max": None, "margin": 0.0, "unit": "", "bounds": {}, "least": {}, "marginal": {"L": False}}
    rec["verdict"] = {"metric": "Limits on readings", "limit": None, "values": {}, "perChannel": {"L": False}, "own": None,
                      "ownPerChannel": {}, "pass": False, "marginal": False, "curve": None, "limitsOn": True,
                      "more": [dict(base, reading="Driver: fs", min=50.0, values={"L": 42.011}, unit="Hz", passes={"L": False},
                                    by={"L": -7.989}, ok=False, state="fail"),
                               dict(base, reading="|Z| at 1 kHz", min=1.0, values={"L": z1k}, unit="Ω", passes={"L": True},
                                    by={"L": z1k - 1.0}, ok=True, state="pass")]}
    rec["settings"]["limits"]["on"] = True
    rec["settings"]["moreLimits"] = {"rules": [driver, other], "curves": {}}     # (graded with these when made: unchanged)
    _record(c, rid).write_text(json.dumps(rec), encoding="utf-8")
    kept = _record(c, rid).read_bytes()
    path = c.project_info()["path"]
    c.close_project()
    f = next((tmp_path / "data").rglob("project.json"))
    data = json.loads(f.read_text(encoding="utf-8"))
    data["settings"]["limits"]["on"] = True
    data["settings"]["moreLimits"] = {"rules": [driver, other]}
    f.write_text(json.dumps(data), encoding="utf-8")
    c.open_project(path)
    c.open_run(rid)
    v = c.results("imp")["verdict"]
    # (changed on purpose, 0.44.0: the rule on the retired row is not read, and the saved outcome stands as recorded)
    assert v["pass"] == json.loads(kept)["verdict"]["pass"] and [x["state"] for x in v["more"]] == ["not read", "pass"]
    assert not v["more"][0]["values"]
    assert _record(c, rid).read_bytes() == kept
    assert "Driver: fs" in ST.RETIRED_ROWS["imp"][1]
    # with the driver's rule alone: the rule not read, the outcome as recorded (changed on purpose, 0.44.0)
    rec["verdict"]["more"] = rec["verdict"]["more"][:1]
    rec["settings"]["moreLimits"] = {"rules": [driver], "curves": {}}
    _record(c, rid).write_text(json.dumps(rec), encoding="utf-8")
    c.set_limit_rules([driver])
    c.open_run(rid)
    v = c.results("imp")["verdict"]
    assert v["pass"] is False and [x["state"] for x in v["more"]] == ["not read"]


def test_the_runs_list_is_read_without_a_kept_run_s_driver_warnings(woofer):
    """A kept run's stored flags with the driver's three lines: the runs as listed (the history entry's caveat, the
    "suspect" filter) are read without them; the project's list of runs is unchanged."""
    c = woofer
    c.wait_job(c.run("imp")["id"], 120)
    rid = c.results("imp")["runId"]
    info = next(r for r in c.session.runs if r["id"] == rid)
    info["flags"] = [{"level": x["level"], "code": "check", "text": x["text"]} for x in DRIVER_CHECKS]
    listed = next(r for r in c.runs() if r["id"] == rid)
    assert not listed.get("flags")
    assert rid not in [r["id"] for r in c.runs(suspect=True)]
    assert rid not in [r["id"] for r in c.state()["runs"] if r.get("flags")]
    assert len(info["flags"]) == 3                                 # (the project's own list as it was)


def test_the_window_s_runs_side_by_side_names_what_differs_between_the_runs(tmp_path):
    from present_claims import load
    from test_present_page import _drawn, _got
    got = _got(load("analogue_thd"))
    t = {"runs": [{"id": "r0001", "label": "r0001", "summary": ""}, {"id": "r0002", "label": "r0002", "summary": ""}],
         "rows": [{"reading": "THD", "L": ["-90.0 dB", "-80.0 dB"], "R": ["—", "—"], "deltaL": "+10.0 dB", "deltaR": None}],
         "delta": "difference", "analysis": "measured", "differs": ["Weighting", "gated 5 ms when measured"],
         "analysisWords": "As measured: …; r0002 gated 5 ms when measured: a reading it bears on differs partly by that"}
    js = (" QA.S.server.overlays = { thd: ['r0002'] }; QA.S.server.current = Object.assign({}, QA.S.server.current, { thd: 'r0001' });"
          " QA.S.compare = { thd: { t: " + json.dumps(t) + " } }; return QA.pages.compare('thd');")
    html = _drawn(tmp_path, got, js)
    assert "Differs between the runs: Weighting, gated 5 ms when measured." in html, html[:400]
    assert "a reading it bears on differs partly by that" in html                   # (the rest in its hint)
    t["differs"] = []
    assert "Differs between the runs" not in _drawn(tmp_path, got, " QA.S.server.overlays = { thd: ['r0002'] }; QA.S.server.current = Object.assign({}, QA.S.server.current, { thd: 'r0001' }); QA.S.compare = { thd: { t: " + json.dumps(t) + " } }; return QA.pages.compare('thd');")


def test_the_png_s_and_the_report_s_overlay_name_a_gated_run_as_the_window_s_legend_does(ctl, monkeypatch):
    from app import plots
    from app import report as RP
    rid = _kept_gated(ctl)
    ctl.wait_job(ctl.run("fr")["id"], 120)
    other = ctl.results("fr")["runId"]
    seen = []
    real = plots.draw_overlays

    def spy(ax, m, ovs, *a, **kw):
        seen.append([x[0] for x in ovs])
        return real(ax, m, ovs, *a, **kw)
    monkeypatch.setattr(plots, "draw_overlays", spy)
    ctl.export_png(other, "fr", "gain", overlays=[rid], analysis="as measured")
    assert any(f"{rid} · gated 5 ms when measured" in lab for labs in seen for lab in labs), seen
    seen.clear()
    said = []
    real_put = RP._put
    monkeypatch.setattr(RP, "_put", lambda fig, x, y, lines, *a, **kw: (said.extend(lines if isinstance(lines, list) else [lines]), real_put(fig, x, y, lines, *a, **kw))[1])
    RP.make_report(ctl, "pdf", [rid, other], sections={"combined": True}, analysis="measured")
    assert any("gated 5 ms when measured" in lab for labs in seen for lab in labs), seen
    assert any("gated 5 ms when measured" in str(x) for x in said)


def test_the_navigator_shows_no_stored_verdict_for_a_run_shown_recalculated_while_its_results_are_fetched(tmp_path):
    """A gated run that passed when kept and fails read whole, shown recalculated; a limit of another page edited: the
    page's results are fetched again, and meanwhile the navigator says no verdict, never the stored Pass."""
    from present_claims import load
    from test_present_page import _drawn, _got
    got = _got(load("analogue_thd"))
    setup = (" var st = QA.S.server; st.settings.limits.on = true; st.current = Object.assign({}, st.current, { fr: 'r0009' });"
             " st.runs = [{ id: 'r0009', meas: 'fr', verdict: true, limitsOn: true }];"
             " st.changes = Object.assign({}, st.changes, { fr: { run: [], applied: [], limits: false, extras: false } });"
             " QA.S.results.fr = { runId: 'r0009', verdict: { pass: false, limitsOn: true } }; QA.S.resultsKey.fr = 'stale';")
    a = _drawn(tmp_path, got, setup + " st.analysisMode = Object.assign({}, st.analysisMode, { fr: 'as measured' }); return String(QA.shownVerdict('fr'));")
    assert a == "true"                                               # (as measured, nothing moved: the stored verdict is the page's)
    b = _drawn(tmp_path, got, setup + " st.analysisMode = Object.assign({}, st.analysisMode, { fr: 'analysed again' }); return String(QA.shownVerdict('fr'));")
    assert b == "true"                               # (changed on purpose, 0.44.0: the navigator gives the saved verdict)
