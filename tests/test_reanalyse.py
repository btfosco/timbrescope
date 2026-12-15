"""A kept run analysed again (F10's first step, [design F10 step 1, 2, 3, 4 and 6]): every analogue measurement on the
simulated analyzer, run, kept, the project closed and opened again, analysed again from its recording with its own
settings, gives the stored figures exactly (the JSON trees compared, not the printed words); a changed analysis setting
gives what the app's own analysis with that setting gives from the same capture; a capture setting is refused; nothing
opens an analyzer; an added-mass Impedance run pairs again with its free-air run.

Everything runs in demo mode in the test's own temporary folders: a Controller over the simulated analyzer (unpaced)
with a Store and a config folder there.

Analysing again is the program's own [design F10 step 1]; the expected figures are the program's own stored ones,
compared digit for digit [design F10 step 1, 3]."""
import copy
import json
import shutil
import time
from pathlib import Path

import pytest

from app import reanalyse as RA
from app import settings as ST
from app import store as SR
from app.controller import Controller
from app.engine import ANALYSE
from app.store import Store
from conftest import run_native_dir  # noqa: E402

# short readings, as tests/test_api_audit.py runs each measurement
QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0, "range": 6}, "fr": {"len": 65536, "level": -6.0, "range": 6},
         "noise": {"fft": 8192, "range": 0}, "tvf": {"pts": "1", "fft": 8192, "level": -10.0, "settle": None},
         "tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192}, "xtalk": {"pts": "1", "fft": 8192},
         "zout": {"load2": 4, "pts": "1", "fft": 8192}, "cmrr": {"pts": "1", "fft": 8192}, "wave": {}, "imd": {},
         "maxout": {"top": -6.0}, "trend": {"duration": 4.0, "fft": 8192}, "pop": {"duration": 2.0, "range": 0},
         "gen": {"duration": 1.0, "fft": 8192}, "imp": {"len": 65536},
         "wf": {"duration": 8.0, "source": "The analyzer", "depth": 0.1}}
ANALOGUE = [m for m in ST.MEASUREMENTS if m not in ST.DAC_ONLY]


def through(c, m):
    """Run m and see it through, answering whatever it stops to ask (the load swap of Output impedance...)."""
    j = c.run(m, show=False)
    end = time.monotonic() + 120
    while True:
        j = c.job_info(j["id"])
        if j["state"] == "waiting":
            c.continue_job(j["id"], by="the test")
        elif j["state"] in ("done", "failed", "cancelled"):
            break
        assert time.monotonic() < end, j
        time.sleep(0.02)
    assert j["state"] == "done", (m, j)
    return j["results"][-1]["runId"]


def confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def live_keep(c, m):
    """Live mode on m until it has analysed a few blocks, then kept as a run: its id."""
    confirm(c)
    c.live_start(m)
    end, seq, k = time.monotonic() + 60, 0, 0
    while k < 3:
        assert time.monotonic() < end, "live never analysed a block"
        x = c.live_latest(seq)
        if x is None:
            time.sleep(0.01)
            continue
        seq, k = x["live"]["seq"], k + 1
    info = c.live_keep()
    c.live_stop()
    return info["id"]


@pytest.fixture(scope="module")
def kept(tmp_path_factory):
    """A project holding a run of every analogue measurement; runs carrying what rides beside the settings (a Frequency
    response run with its calibration applied, a Noise run weighted with the user curve) and a Level & distortion run
    kept from live; then an Impedance run of the demo's loudspeaker driver in free air and one with 10 g on its cone;
    the project closed and the controller gone. {path, runs {m: id}, extras {what: id}, free, mass, tmp}."""
    tmp = tmp_path_factory.mktemp("reanalyse")
    mp = pytest.MonkeyPatch()
    from app import pop as POP                         # the inputs' settling before Switching transients listens: short here
    for k in ("SETTLE_S", "SETTLE_COARSE_S", "SETTLE_MIN_S"):
        mp.setattr(POP, k, 0.05)
    c = Controller(Store(tmp / "projects", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("Kept runs")
        c.patch_settings({"limits": {"on": True}})      # graded as kept: the verdict is a figure analysed again too
        c.connect()
        runs = {}
        for m in ANALOGUE:
            c.patch_settings({g: kv for g, kv in QUICK.items() if kv and g in ("analyzer", m)})
            if m == "imp":
                c.patch_settings({"session": {"dut": "jig", "device": "a part", "rs": 1000}, "path": {"mode": "Unbalanced"}})
            elif m in ("zout", "maxout"):
                c.patch_settings({"session": {"dut": "device", "device": "an amplifier", "load": 8}})
            else:
                c.patch_settings({"session": {"dut": "none"}, "path": {"mode": "Balanced"}})
            confirm(c)
            runs[m] = through(c, m)
        extras = {}
        c.patch_settings({"session": {"dut": "none"}, "path": {"mode": "Balanced"}})
        c.set_fr_calibration(runs["fr"])               # frCorrection rides beside the settings: the run reads it
        c.patch_settings({"fr": {"cal": "On"}})
        confirm(c)
        extras["frCalibrated"] = through(c, "fr")
        c.set_user_weighting("Tilted", [[10.0, -3.0], [1000.0, 0.0], [100000.0, 2.0]])
        c.patch_settings({"noise": {"weightUser": "On"}})
        confirm(c)
        extras["noiseUserCurve"] = through(c, "noise")
        extras["thdLive"] = live_keep(c, "thd")
        c.patch_settings({"analyzer": {"demoDevice": "Loudspeaker driver"}, "imp": {"mass": 0.0},
                          "session": {"dut": "jig", "rs": 100}, "path": {"mode": "Unbalanced"}})
        confirm(c)
        free = through(c, "imp")
        c.patch_settings({"imp": {"mass": 10.0, "sd": 214.0}})
        mass = through(c, "imp")
        path = c.session.path
        c.close_project()
    finally:
        c.shutdown()
        mp.undo()
    return {"path": path, "runs": runs, "extras": extras, "free": free, "mass": mass, "tmp": tmp}


@pytest.fixture
def opened(kept, tmp_path):
    """A fresh controller (never connected) with the kept project opened again."""
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.open_project(str(kept["path"]))
    yield c
    c.shutdown()


def stored(x):
    return json.dumps(RA._tree(x), sort_keys=False)


@pytest.fixture
def opens(monkeypatch):
    """A count of every simulated analyzer made or opened (the class patched: the controller makes a new one at each
    connect) and of every real transport opened."""
    from qa403.fake import FakeAnalyzer
    from qa403.transport import UsbTransport
    n = {"made": 0, "opened": 0, "usb": 0}
    init, open_ = FakeAnalyzer.__init__, FakeAnalyzer.open

    def counted_init(self, *a, **kw):
        n["made"] += 1
        init(self, *a, **kw)

    def counted_open(self, *a, **kw):
        n["opened"] += 1
        return open_(self, *a, **kw)

    def no_usb(self, *a, **kw):
        n["usb"] += 1
        raise AssertionError("a re-analysis opened the analyzer")
    monkeypatch.setattr(FakeAnalyzer, "__init__", counted_init)
    monkeypatch.setattr(FakeAnalyzer, "open", counted_open)
    monkeypatch.setattr(UsbTransport, "open", no_usb)
    return n


def test_every_analogue_measurement_kept_and_analysed_again_gives_its_stored_figures_exactly(kept, opens, opened):
    c = opened
    assert set(kept["runs"]) == set(ANALOGUE) and len(ANALOGUE) == 16
    for m, rid in list(kept["runs"].items()) + [("imp", kept["free"]), ("imp", kept["mass"])]:
        rec = c.session.run_record(rid)
        res = RA.analyse_again(c.session, rid, paired=c._paired, lock=c.lock)
        assert res["measurement"] == m and res["runId"] == rid and res["changed"] == [] and res["assumed"] == []
        # every stored number equal: the trees as kept, not their print
        assert stored(res["results"]) == stored(rec["results"]), m
        assert stored(res["verdict"]) == stored(rec["verdict"]), m
        assert res["sameAsKept"] is True and res["differences"] == [] and res["differenceCount"] == 0
        assert res["versions"] == {"record": rec["appVersion"], "program": ST_APP_VERSION(), "same": True}
        assert res["settings"] == rec["settings"]                     # the run's own, as its record keeps them
        assert res["keptAs"] is None and "WAV export" in res["exact"]
    # nothing opened an analyzer: the controller never connected, the analysis read the recordings only
    assert opens == {"made": 0, "opened": 0, "usb": 0}
    assert c.qa is None


def ST_APP_VERSION():
    from app import APP_VERSION
    return APP_VERSION


def test_the_runs_carrying_a_correction_a_user_curve_or_kept_from_live_are_exact_too(kept, opens):
    sess = SR.read_project(kept["path"])
    for what, rid in kept["extras"].items():
        rec = sess.run_record(rid)
        res = RA.analyse_again(sess, rid)
        assert res["sameAsKept"] is True and res["differences"] == [] and res["assumed"] == [], (what, res["assumed"])
        assert stored(res["results"]) == stored(rec["results"]) and stored(res["verdict"]) == stored(rec["verdict"]), what
    # each carried what it was made with, read from the record (not the project's settings of the moment)
    assert sess.run_record(kept["extras"]["frCalibrated"])["settings"]["frCorrection"]["cal"]["runId"] == kept["runs"]["fr"]
    assert sess.run_record(kept["extras"]["noiseUserCurve"])["settings"]["userWeighting"]["name"] == "Tilted"
    assert sess.run_record(kept["extras"]["thdLive"])["live"] is True
    # and the curve matters: with another one in its place the reading differs
    rid = kept["extras"]["noiseUserCurve"]
    raw, rec = SR.read_kept(sess.path / "runs" / f"{rid}.npz")
    flat = copy.deepcopy(rec)
    flat["settings"]["userWeighting"]["points"] = [[10.0, 0.0], [100000.0, 0.0]]
    assert RA.analyse_capture(raw, flat, rid=rid)["sameAsKept"] is False
    assert opens == {"made": 0, "opened": 0, "usb": 0}


def test_an_added_mass_impedance_run_pairs_again_with_the_free_air_run_its_record_names(kept):
    """The pairing is a value taken from the project at the time: read from the record (results.ts names the free-air
    run and its fs), so the same in a project read here, with the project's runs changed since, and read on its own."""
    sess = SR.read_project(kept["path"])
    rec = sess.run_record(kept["mass"])
    ts = rec["results"]["ts"]
    assert ts["pairedWith"] == kept["free"] and ts["mms"] is not None          # it was paired when made
    res = RA.analyse_again(sess, kept["mass"])
    assert res["pairedWith"]["id"] == kept["free"] and res["sameAsKept"] is True and res["assumed"] == []
    assert stored(res["results"]) == stored(rec["results"])
    # read on its own, with no project to look in: the record says what it was paired with
    alone = RA.analyse_file(sess.path / "runs" / f"{kept['mass']}.npz")
    assert alone["pairedWith"]["id"] == kept["free"] and alone["sameAsKept"] is True and alone["assumed"] == []


def _later_free_air(sess, free, fs):
    """A free-air Impedance run kept after the others, its driver's fs `fs` (planted in a copy of `free`)."""
    rec = sess.run_record(free)
    res = copy.deepcopy(rec["results"])
    res["ts"]["fs"] = fs
    return sess.add_run("imp", rec["settings"], sess.raw(free), res, rec["verdict"])["id"]


def test_a_kept_copy_of_an_added_mass_run_stays_exact_after_a_later_free_air_run(kept, tmp_path):
    folder = tmp_path / "Copy.qa403"
    shutil.copytree(kept["path"], folder)
    sess = SR.read_project(folder)
    later = _later_free_air(sess, kept["free"], 55.0)     # a free-air run made after the mass run, before the copy
    first = RA.analyse_again(sess, kept["mass"], keep=True)
    assert first["sameAsKept"] is True                 # the original pairs as its record says, not with the later one
    copy_id = first["keptAs"]
    assert sess.run_record(copy_id)["freeAir"]["id"] == kept["free"]          # the pairing kept with it
    again = RA.analyse_again(sess, copy_id)
    assert again["pairedWith"]["id"] == kept["free"] and again["sameAsKept"] is True, again["differences"]
    # the project's rule alone would pair it with the later run, which gives other figures
    rule = RA.project_paired(sess)("imp", RA.own_settings(sess.run_record(copy_id))[0], copy_id)
    assert rule["_tsFree"]["id"] == later


def test_an_added_mass_run_stays_exact_with_its_free_air_run_in_the_trash(kept, tmp_path):
    folder = tmp_path / "Copy.qa403"
    shutil.copytree(kept["path"], folder)
    sess = SR.read_project(folder)
    sess.delete_run(kept["free"])                      # the partner moved to the trash: the rule finds none before it
    res = RA.analyse_again(sess, kept["mass"])
    assert res["pairedWith"]["id"] == kept["free"] and res["sameAsKept"] is True, res["differences"]


def test_an_added_mass_run_whose_record_names_no_pairing_is_paired_by_the_rule_and_says_so(kept, tmp_path):
    sess = SR.read_project(kept["path"])
    raw, rec = SR.read_kept(sess.path / "runs" / f"{kept['mass']}.npz")
    old = copy.deepcopy(rec)
    old["results"]["ts"]["pairedWith"] = None          # as an unpaired run's record has it
    res = RA.analyse_capture(raw, old, paired=RA.project_paired(sess), rid=kept["mass"])
    said = {a["setting"]: a for a in res["assumed"]}
    assert said["pairedWith"]["value"] == kept["free"] and "found it again" in said["pairedWith"]["words"]
    alone = RA.analyse_capture(raw, old, rid=kept["mass"])
    assert "no project to look in" in {a["setting"]: a for a in alone["assumed"]}["pairedWith"]["words"]


def test_a_recording_without_a_value_newer_code_reads_is_analysed_and_says_what_was_assumed(kept):
    """A recording kept before its notes (meta) carried 'reach' (what each block reached) or, for Noise, how its blocks
    were read together: analysed with the default, each named in `assumed` with words."""
    sess = SR.read_project(kept["path"])
    for m, gone in (("thd", "reach"), ("noise", "block_segments"), ("thd", "ext_db"), ("fr", "load_ohms")):
        rid = kept["runs"][m]
        raw, rec = SR.read_kept(sess.path / "runs" / f"{rid}.npz")
        assert gone in raw.meta
        older = RA.E.Raw(raw.meas, raw.fs, raw.arrays, {k: v for k, v in raw.meta.items() if k != gone})
        res = RA.analyse_capture(older, rec, rid=rid)
        said = {a["setting"]: a for a in res["assumed"]}
        assert list(said) == [f"meta.{gone}"], (m, gone, res["assumed"])
        assert said[f"meta.{gone}"]["words"].startswith(f"The recording's notes have no {gone}")
        assert said[f"meta.{gone}"]["value"] == RA.META_ASSUMED[gone][0]
        assert "Assumed: The recording's notes" in RA._text(res)
    # the kept capture itself is untouched by the watching
    assert "reach" in sess.raw(kept["runs"]["thd"]).meta


def test_a_change_the_settings_check_cant_read_whole_is_refused_not_let_through():
    with pytest.raises(RA.Refused) as e:
        RA.check_changes({"thd": {"win": "Hann"}}, {"thd": {"win": "Hann"}})     # a part of the settings, not whole
    assert e.value.code == "invalid_setting" and "can't be checked together" in e.value.message


def test_a_changed_analysis_setting_gives_what_the_app_gives_from_the_same_capture(kept, opened):
    c = opened
    rid = kept["runs"]["thd"]
    rec = c.session.run_record(rid)
    other = next(w for w in ST.SCHEMA["thd"]["win"].choices if w != rec["settings"]["thd"]["win"])
    res = RA.analyse_again(c.session, rid, changes={"thd": {"win": other, "hTo": 7}}, paired=c._paired, lock=c.lock)
    assert res["changed"] == [{"setting": "thd.win", "from": rec["settings"]["thd"]["win"], "to": other},
                              {"setting": "thd.hTo", "from": rec["settings"]["thd"]["hTo"], "to": 7.0}]
    assert res["settings"]["thd"]["win"] == other and res["sameAsKept"] is None
    # a fresh analysis with that setting from the same capture: the engine's, from the file read on its own
    s = copy.deepcopy(rec["settings"])
    s["thd"].update(win=other, hTo=7.0)
    fresh = ANALYSE["thd"](SR.read_capture(c.session.path / "runs" / f"{rid}.npz"), s)
    assert stored(res["results"]) == stored(fresh)
    # and what the app itself shows for the run with the page set so (its current settings are the run's but these)
    c.patch_settings({"thd": {"win": other, "hTo": 7}})
    assert stored(c.run_results(rid)["results"]) == stored(res["results"])
    assert stored(res["results"]) != stored(rec["results"])            # the setting did change the reading
    # a view field may be changed too
    assert RA.analyse_again(c.session, rid, changes={"thd": {"view": "Spectrum"}})["changed"][0]["to"] == "Spectrum"


@pytest.mark.parametrize("change,code,words", [
    ({"thd": {"level": -3.0}}, "capture_setting", "can't be changed after the fact"),
    ({"analyzer": {"rate": 96000}}, "capture_setting", "can't be changed after the fact"),
    ({"path": {"chan": "Left"}}, "capture_setting", "can't be changed after the fact"),
    ({"thd": {"freq": 997.0}}, "capture_setting", "says what was captured"),
    ({"dac": {"rate": 96000}}, "capture_setting", "says what was captured"),
    ({"session": {"device": "another"}}, "label_setting", "is a label kept with the run"),
    ({"thd": {"nonesuch": 1}}, "no_such_setting", "there is no such setting"),
    ({"thd": {"win": "Nonesuch"}}, "invalid_setting", "choose one of"),
])
def test_a_setting_that_says_what_was_captured_is_refused_in_words(kept, change, code, words):
    sess = SR.read_project(kept["path"])
    before = {p.name: p.read_bytes() for p in (sess.path / "runs").iterdir()}
    with pytest.raises(RA.Refused) as e:
        RA.analyse_again(sess, kept["runs"]["thd"], changes=change, keep=True)
    assert e.value.code == code and words in e.value.message and e.value.status == 400
    assert {p.name: p.read_bytes() for p in (sess.path / "runs").iterdir()} == before      # nothing kept


def test_an_older_record_with_a_value_removed_is_analysed_and_says_what_was_assumed(kept, tmp_path):
    """A record kept before a setting existed (and before records named their version): analysed with the default, the
    result naming each value assumed; where the default is what the run had, its figures are the kept ones."""
    src = SR.read_project(kept["path"])
    rid = kept["runs"]["noise"]
    rec = src.run_record(rid)
    old = copy.deepcopy(rec)
    del old["appVersion"]
    gone = next(k for k, f in ST.SCHEMA["noise"].items() if f.kind == "analysis" and rec["settings"]["noise"][k] == f.default)
    del old["settings"]["noise"][gone]
    del old["settings"]["wf"]                                          # a whole group newer than the record
    folder = tmp_path / "older"
    folder.mkdir()
    shutil.copyfile(src.path / "runs" / f"{rid}.npz", folder / f"{rid}.npz")
    (folder / f"{rid}.json").write_text(json.dumps(old), encoding="utf-8")
    res = RA.analyse_file(folder / f"{rid}.npz")
    said = {a["setting"]: a for a in res["assumed"]}
    assert f"noise.{gone}" in said and said[f"noise.{gone}"]["value"] == ST.SCHEMA["noise"][gone].default
    assert "isn't in the record (made by a version that didn't name itself" in said[f"noise.{gone}"]["words"]
    # (0.32.0: a setting only shown changes no figure, so it is not said to be assumed; every other one of the group is)
    assert all((f"wf.{k}" in said) == (not ST.shown_only("wf", k)) for k in ST.SCHEMA["wf"])
    assert "appVersion" in said and "doesn't name the program version" in said["appVersion"]["words"]
    assert res["versions"]["record"] is None and res["versions"]["same"] is False
    assert res["sameAsKept"] is True and stored(res["results"]) == stored(rec["results"])
    assert "Assumed: " in RA._text(res)


def test_the_original_is_untouched_and_a_kept_one_names_its_source_and_both_versions(kept, tmp_path):
    folder = tmp_path / "Copy.qa403"
    shutil.copytree(kept["path"], folder)
    sess = Store(tmp_path / "projects", config_dir=tmp_path / "config").open_project(folder)
    rid = kept["runs"]["noise"]
    files = {ext: (folder / "runs" / f"{rid}.{ext}").read_bytes() for ext in ("json", "npz")}
    RA.analyse_again(sess, rid)
    assert {ext: (folder / "runs" / f"{rid}.{ext}").read_bytes() for ext in ("json", "npz")} == files
    other = next(w for w in ST.SCHEMA["noise"]["win"].choices if w != sess.run_record(rid)["settings"]["noise"]["win"])
    res = RA.analyse_again(sess, rid, changes={"noise": {"win": other}}, keep=True)
    assert {ext: (folder / "runs" / f"{rid}.{ext}").read_bytes() for ext in ("json", "npz")} == files
    new = res["keptAs"]
    assert new and new != rid and res["kept"]["id"] == new and res["kept"]["reanalysedFrom"]["id"] == rid
    rec = sess.run_record(new)
    orig = json.loads(files["json"])
    assert rec["reanalysedFrom"] == {"id": rid, "created": orig["created"], "appVersion": orig["appVersion"]}
    assert rec["versions"] == {"record": orig["appVersion"], "program": ST_APP_VERSION()}
    assert rec["appVersion"] == ST_APP_VERSION() and rec["changed"][0]["setting"] == "noise.win"
    assert rec["settings"]["noise"]["win"] == other and rec["analyzer"] == orig["analyzer"]
    assert (folder / "runs" / f"{new}.npz").read_bytes() == files["npz"]            # its recording a byte-for-byte copy
    assert stored(rec["results"]) == stored(res["results"])
    assert [r["id"] for r in sess.runs][-1] == new and "kept as " + new in sess.data["log"][-1]["text"]
    # the kept one, analysed again with its own settings, is exact in its turn
    again = RA.analyse_again(sess, new)
    assert again["sameAsKept"] is True and again["changed"] == []
    # and the project opened afresh lists it
    assert any(r["id"] == new and r["reanalysedFrom"]["id"] == rid for r in SR.read_project(folder).runs)


def test_a_capture_file_read_on_its_own_gives_the_same_result_as_through_its_project(kept, opens):
    sess = SR.read_project(kept["path"])
    for m in ("thd", "wave", "zout", "pop"):
        rid = kept["runs"][m]
        raw, rec = SR.read_kept(sess.path / "runs" / f"{rid}.npz")
        via = sess.raw(rid)
        assert rec == sess.run_record(rid) and raw.meas == via.meas and raw.fs == via.fs and raw.meta == via.meta
        assert raw.arrays.keys() == via.arrays.keys() and all((raw.arrays[k] == via.arrays[k]).all() for k in raw.arrays)
        alone = RA.analyse_file(sess.path / "runs" / f"{rid}.npz")
        assert stored(alone["results"]) == stored(RA.analyse_again(sess, rid)["results"]) == stored(rec["results"])
        assert alone["sameAsKept"] is True
    assert opens == {"made": 0, "opened": 0, "usb": 0}


# -- the command line --------------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]


def cli(*args, home):
    """python -m app.reanalyse in a child process, with the app not running: its exit status, output and errors."""
    import os
    import subprocess
    import sys
    env = dict(os.environ, PYTHONPATH=str(ROOT), HOME=str(home), TIMBRESCOPE_NATIVE_DIR=run_native_dir())
    p = subprocess.run([sys.executable, "-m", "app.reanalyse", *map(str, args)], capture_output=True, text=True,
                       env=env, cwd=str(home), timeout=120)
    return p.returncode, p.stdout, p.stderr


def test_the_command_line_analyses_again_refuses_a_capture_setting_and_keeps_only_when_the_project_is_free(kept, tmp_path):
    folder = tmp_path / "Copy.qa403"
    shutil.copytree(kept["path"], folder)
    rid = kept["runs"]["thd"]
    files = {ext: (folder / "runs" / f"{rid}.{ext}").read_bytes() for ext in ("json", "npz")}
    rec = json.loads(files["json"])
    code, out, err = cli(folder, rid, "--json", home=tmp_path)
    assert code == 0, err
    res = json.loads(out)
    assert res["sameAsKept"] is True and stored(res["results"]) == stored(rec["results"]) and res["keptAs"] is None
    code, out, err = cli(folder, rid, home=tmp_path)                      # in words
    assert code == 0 and "digit for digit" in out and rid in out and "Kept as" not in out
    code, out, err = cli(folder, rid, "--set", "thd.level=-3", home=tmp_path)
    assert code == 2 and out == "" and "can't be changed after the fact" in err and "capture_setting" in err
    code, out, err = cli(folder, "r9999", home=tmp_path)
    assert code == 2 and "No run r9999" in err
    # the capture file on its own, no project named
    code, out, err = cli(folder / "runs" / f"{rid}.npz", "--json", home=tmp_path)
    assert code == 0 and json.loads(out)["sameAsKept"] is True
    # keeping while the project is open in the app (held, as Store.open_project holds it) is refused; once let go, kept
    sess = Store(tmp_path / "projects", config_dir=tmp_path / "config").open_project(folder)
    assert SR.project_in_use(folder)
    code, out, err = cli(folder, rid, "--keep", home=tmp_path)
    assert code == 2 and "open in a running Timbrescope" in err and "project_in_use" in err
    assert sorted(p.name for p in (folder / "runs").iterdir()) == sorted(p.name for p in (kept["path"] / "runs").iterdir())
    sess.release()
    code, out, err = cli(folder, rid, "--keep", "--set", "thd.win=Hann", "--json", home=tmp_path)
    assert code == 0, err
    res = json.loads(out)
    new = res["keptAs"]
    assert new and res["changed"][0]["setting"] == "thd.win"
    back = SR.read_project(folder)
    assert back.run_record(new)["reanalysedFrom"]["id"] == rid and back.runs[-1]["id"] == new
    assert {ext: (folder / "runs" / f"{rid}.{ext}").read_bytes() for ext in ("json", "npz")} == files
    assert not SR.project_in_use(folder)                                 # the command let go of it
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Copy.qa403", "config", "projects"]   # nothing else written


def test_the_command_line_opens_no_analyzer(kept, opens, capsys):
    assert RA.main([str(kept["path"]), kept["runs"]["noise"], "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sameAsKept"] is True
    assert RA.main([str(kept["path"]), kept["runs"]["noise"], "--set", "analyzer.rate=48000"]) == 2
    assert "after the fact" in capsys.readouterr().err
    assert opens == {"made": 0, "opened": 0, "usb": 0}


def test_a_recipe_step_graded_pass_or_fail_only_is_graded_so_again_and_so_is_its_kept_copy(kept, tmp_path):
    """A step marked marginal false keeps its grade pass or fail only (limits.grade's marginalOff), analysed again and
    in a run kept from it, though that run is no recipe's step."""
    folder = tmp_path / "Copy.qa403"
    shutil.copytree(kept["path"], folder)
    rid = kept["runs"]["thd"]
    p = folder / "runs" / f"{rid}.json"
    rec = json.loads(p.read_text())
    assert rec["verdict"] and rec["verdict"].get("marginalOff") is None
    rec["recipe"] = {"id": "mine", "run": "q0001", "step": 0, "marginal": False}
    p.write_text(json.dumps(rec))
    sess = SR.read_project(folder)
    res = RA.analyse_again(sess, rid, keep=True)
    assert res["verdict"]["marginalOff"] is True and res["verdict"]["marginal"] is False
    new = sess.run_record(res["keptAs"])
    assert new["marginal"] is False and "recipe" not in new
    again = RA.analyse_again(sess, res["keptAs"])
    assert again["sameAsKept"] is True and again["verdict"]["marginalOff"] is True


def test_the_app_s_entry_for_the_route_answers_as_the_api_will(kept, tmp_path):
    """RA.for_app is what POST /api/v1/runs/{id}/analyse {settings?, keep?} calls: refusals as the controller's ApiError,
    a kept run in the open project's runs list (the window woken)."""
    from app.controller import ApiError
    folder = tmp_path / "Copy.qa403"
    shutil.copytree(kept["path"], folder)
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        with pytest.raises(ApiError) as e:
            RA.for_app(c, "r0001", {})
        assert e.value.status == 409 and e.value.code == "no_project"
        c.open_project(str(folder))
        rid = kept["runs"]["wave"]
        assert RA.for_app(c, rid, None)["sameAsKept"] is True
        for body, status, code in (({"settings": {"wave": {"freq": 500.0}}}, 400, "capture_setting"),
                                   ({"keep": "yes"}, 400, "bad_request"), ({"settings": [1]}, 400, "bad_request")):
            with pytest.raises(ApiError) as e:
                RA.for_app(c, rid, body)
            assert (e.value.status, e.value.code) == (status, code), body
        with pytest.raises(ApiError) as e:
            RA.for_app(c, "r9999", {})
        assert (e.value.status, e.value.code) == (404, "no_such_run")
        rev = c.rev
        out = RA.for_app(c, rid, {"keep": True})
        assert out["keptAs"] == c.session.runs[-1]["id"] and c.rev > rev
        assert c.run_record(out["keptAs"])["reanalysedFrom"]["id"] == rid
    finally:
        c.shutdown()


# a folder of kept captures from the real bench [design F10 step 1, 4]
BENCH_CAPTURES = "TIMBRESCOPE_KEPT_CAPTURES"


def bench_check(where) -> int:
    """Each kept capture under `where` (an rNNNN.npz with its rNNNN.json beside it) analysed again: in its project when
    it sits in one (runs/ of a folder with a project file: what it was paired with, in the rule's case, is there), else
    on its own. One made by this version gives its kept figures exactly. How many were checked."""
    found = [p for p in sorted(Path(where).rglob("*.npz")) if p.with_suffix(".json").is_file()]
    for p in found:
        project = p.parent.parent
        if p.parent.name == "runs" and ((project / SR.PROJECT_FILE).is_file() or (project / SR.LEGACY_FILE).is_file()):
            res = RA.analyse_again(SR.read_project(project), p.stem)
        else:
            res = RA.analyse_file(p)
        if res["versions"]["same"]:
            assert res["sameAsKept"] is True, (str(p), res["differences"])
    return len(found)


def test_kept_captures_from_the_bench_analyse_again_to_their_kept_figures():
    """Captures from the real bench never go into the repository: they stay on the machine that took them, in the folder
    this environment variable names (runs/rNNNN.npz with the record beside each, as a project keeps them, at any depth).
    Each one made by this version of the program gives its kept figures exactly; one made by another version is
    analysed, and its differences are the analysis's changes (not failed here). Skipped when the folder is absent."""
    import os
    where = os.environ.get(BENCH_CAPTURES)
    if not where or not Path(where).is_dir():
        pytest.skip(f"no folder of bench captures: set {BENCH_CAPTURES} to one to check them (they stay out of the repository)")
    if not bench_check(where):
        pytest.skip(f"{where} holds no kept capture (an rNNNN.npz with its rNNNN.json beside it)")


def test_the_bench_captures_check_passes_a_correct_project_with_an_added_mass_run(kept, tmp_path):
    """The check above, run on this file's own project (an added-mass Impedance run in it) and on captures standing
    alone: nothing wrong, so it passes."""
    shutil.copytree(kept["path"], tmp_path / "bench" / "Kept runs.qa403")
    lone = tmp_path / "bench" / "loose"
    lone.mkdir()
    for rid in (kept["mass"], kept["runs"]["thd"]):
        for ext in ("npz", "json"):
            shutil.copyfile(kept["path"] / "runs" / f"{rid}.{ext}", lone / f"{rid}.{ext}")
    assert bench_check(tmp_path / "bench") == len(list((kept["path"] / "runs").glob("*.npz"))) + 2
