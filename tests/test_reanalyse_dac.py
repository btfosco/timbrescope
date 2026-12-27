"""A kept DAC run analysed again (F10's first step, [design F10 step 1, 2 to 4 and 6]): every DAC-only measurement on
the simulated DAC (the DAC check first), kept, the project closed and opened again, analysed again from its capture with
its own settings: the two-clock fit, the block checks, the path checks and the measurement arithmetic all run from the
kept capture and give the stored figures exactly. The simulated DAC carries a planted clock offset and drift, which the
fit finds and finds again the same.

Everything runs in demo mode in the test's own temporary folders: a Controller over the simulated analyzer (unpaced),
the demo's simulated DAC through the audio-device route's simulated sink (nothing plays to the computer's audio
devices), the DAC plans shortened to a few short parts (as tests/test_dac_recipes.py does), the compiled library built
in a temporary folder.

The expected figures are the program's own stored ones, compared digit for digit [design F10 step 1, 3]; the planted
offset is one of [design 13.3, T3]'s."""
import json
import math
import time

import pytest

from conftest import need_native

import dac.native as N
from dac.run import Plan
from dac.sim import presets as PR
from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from app import reanalyse as RA
from app import settings as ST
from app import store as SR
from app.controller import Controller
from app.store import Store
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

# [design 13.3, T3]'s offset that is not round; a drift well above the demo's
PLANTED_PPM, PLANTED_DRIFT = -123.7, 0.02
SLOW = "sim-slow-filter"
PART_S = 0.15                                      # each part's seconds: short, so the file stays quick
CHECK_PARTS = ("left", "ladder:0")                 # the DAC check's parts kept: a tone on one channel, and full scale
# each measurement's choice of what it plays, where it has one: a part of its own without pilots (the quickest)
# the measurements an audio device plays, on this route; then the one played as a test file alone, on that one
PLAYED = tuple(m for m in ST.DAC_ONLY if m not in ST.DAC_FILES_ONLY)
WHAT = {"oob": {"what": "One high tone"}, "lowlevel": {"what": "Truncation"}}


def through(c, m):
    j = c.run(m, show=False)
    end = time.monotonic() + 120
    while True:
        j = c.job_info(j["id"])
        if j["state"] == "waiting":
            c.continue_job(j["id"], by="the test")
        elif j["state"] in ("done", "failed", "cancelled"):
            break
        assert time.monotonic() < end, j
        time.sleep(0.05)
    assert j["state"] == "done", (m, j)
    return j["results"][-1]["runId"]


def planted_slow():
    """The demo's slow-filter DAC with the planted offset and drift."""
    make = next(mk for dev, mk in PR.DEMO_DACS if dev.id == SLOW)

    def made():
        sim = make()
        sim.ppm, sim.drift_ppm_per_s = PLANTED_PPM, PLANTED_DRIFT
        return sim
    return tuple((dev, made if dev.id == SLOW else mk) for dev, mk in PR.DEMO_DACS)


@pytest.fixture(scope="module")
def native_dir(tmp_path_factory):
    return Path(run_native_dir())


@pytest.fixture(autouse=True)
def _native(monkeypatch, native_dir):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(native_dir))
    yield


@pytest.fixture(scope="module")
def kept(tmp_path_factory, native_dir):
    """A project holding the DAC check and a run of each other DAC-only measurement, from the simulated slow-filter DAC
    with its clock planted, then the DAC check of the demo's DSD-capable DAC in DSD (one short part); the project closed and the controller
    gone. {path, runs {m: id}, dsd}."""
    tmp = tmp_path_factory.mktemp("reanalyse-dac")
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, str(native_dir))
    N.reset()
    mp.setattr(PR, "DEMO_DACS", planted_slow())
    mp.setattr(Controller, "DAC_GUARD", False)
    plans = DS.plans

    def few(meas, s, l1_dbfs=None):                    # a few short parts on one range
        ps = plans(meas, s, l1_dbfs=l1_dbfs)
        if meas == "dac" and any(p.name in CHECK_PARTS for p in ps):
            return [Plan(p.name, p.spec, seconds=PART_S, ranges="one", pilots=p.pilots) for p in ps if p.name in CHECK_PARTS]
        if meas in ST.DAC_FILES_ONLY:                   # (one signal played whole: nothing of it to leave out)
            return ps
        p = next((x for x in ps if not x.pilots), ps[0])
        return [Plan(p.name, p.spec, seconds=PART_S, ranges="one", pilots=p.pilots)]
    mp.setattr(DS, "plans", few)
    c = Controller(Store(tmp / "projects", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("Kept DAC runs")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "A DAC"}, "limits": {"on": True}})
        c.connect()
        c.patch_settings({"dac": {"source": "Audio device", "device": SLOW, "checks": "Rate, level and continuity",
                                  "acquisitionS": 0.25}})
        c.patch_settings(WHAT)
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        runs = {m: through(c, m) for m in ("dac",) + tuple(m for m in PLAYED if m != "dac")}     # the check first
        c.patch_settings({"dac": {"source": "Test files"}, "impulse": {"window": 0.1, "length": 1.0, "sweeps": 2}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")      # another route: asked again
        # (the check this route asks for first: its outcome alone, for the checks' own plays are the audio device's above)
        c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), {
            "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "dac": {
                "record": {"l1Dbfs": -0.5, "l2V": 1.99, "l2VByChannel": {"L": 1.99, "R": 2.0}}, "clock": {"ppm": 0.0},
                "paths": [{"name": "rate", "word": "confirmed"}], "sentence": "", "l1Dbfs": -0.5, "l2V": 1.99}}, None)
        runs.update({m: through(c, m) for m in ST.DAC_FILES_ONLY})
        c.patch_settings({"dac": {"source": "Audio device", "device": "sim-dsd", "format": "DSD"}})                  # the demo's DSD-capable DAC
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")      # another format: asked again
        dsd = through(c, "dac")
        path = c.session.path
        c.close_project()
    finally:
        c.shutdown()
        mp.undo()
    return {"path": path, "runs": runs, "dsd": dsd}


def stored(x):
    return json.dumps(RA._tree(x))


@pytest.fixture(scope="module")
def again(kept, tmp_path_factory):
    """The project opened again by a fresh controller (never connected) and each run analysed again from its capture,
    the analysis kept in this process forgotten first: {m: (record, result)}, and how many simulated analyzers were
    made meanwhile (the class patched: a connect makes a new one)."""
    from qa403.fake import FakeAnalyzer
    tmp = tmp_path_factory.mktemp("again")
    n = {"made": 0}
    init = FakeAnalyzer.__init__

    def counted(self, *a, **kw):
        n["made"] += 1
        init(self, *a, **kw)
    mp = pytest.MonkeyPatch()
    mp.setattr(FakeAnalyzer, "__init__", counted)
    c = Controller(Store(tmp / "projects", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    try:
        c.open_project(str(kept["path"]))
        out = {}
        for m, rid in kept["runs"].items():
            DA.clear_cache()                           # from the capture, not from the analysis kept in this process
            out[m] = (c.session.run_record(rid), RA.analyse_again(c.session, rid, lock=c.lock))
        n["qa"] = c.qa
    finally:
        c.shutdown()
        mp.undo()
    return {"runs": out, "made": n["made"], "qa": n["qa"]}


def test_every_dac_measurement_kept_and_analysed_again_gives_its_stored_figures_exactly(kept, again):
    assert set(again["runs"]) == set(ST.DAC_ONLY) and list(kept["runs"])[0] == "dac"
    for m, (rec, res) in again["runs"].items():
        assert rec["results"]["generic"] == "dac" and rec["appVersion"]
        assert stored(res["results"]) == stored(rec["results"]), m
        assert stored(res["verdict"]) == stored(rec["verdict"]), m
        assert res["sameAsKept"] is True and res["differenceCount"] == 0 and res["assumed"] == []
        assert res["resampler"] in ("compiled", "NumPy reference")
    assert again["made"] == 0 and again["qa"] is None   # no analyzer made or opened: the capture holds everything


def test_the_impulse_response_kept_is_read_and_read_again_whole(again):
    rec, res = again["runs"]["impulse"]
    a, b = (x["results"]["dac"]["record"]["response"] for x in (rec, res))
    assert a["whole"] and a["marks"]["ppm"] == pytest.approx(PLANTED_PPM, abs=1.0) and set(a["channels"]) == {"L", "R"}
    assert a == b


def test_the_planted_clock_offset_and_drift_give_the_same_fit_block_report_and_path_words_the_second_time(again):
    rec, res = again["runs"]["dac"]
    kept_dac = rec["results"]["dac"]
    clock = kept_dac["record"]["clock"]
    # the fit found what was planted (relative to the analyzer's clock, which the simulation keeps exact)
    assert clock["ppm"] == pytest.approx(PLANTED_PPM, abs=0.5)
    assert clock["driftPpmPerS"] == pytest.approx(PLANTED_DRIFT, abs=0.01)
    again_dac = res["results"]["dac"]
    assert stored(again_dac["record"]["clock"]) == stored(clock) and stored(again_dac["clock"]) == stored(kept_dac["clock"])
    # the block report the continuity check read, and every path check's word, detail and figures
    cont = next(p for p in kept_dac["paths"] if p["name"] == "continuity")
    assert cont["word"] == "confirmed" and "No dropout" in cont["detail"]
    assert stored(again_dac["paths"]) == stored(kept_dac["paths"]) and again_dac["pathsWords"] == kept_dac["pathsWords"]
    # every other measurement's fit too, run by run
    for m, (rec, res) in again["runs"].items():
        a, k = res["results"]["dac"]["record"]["clock"], rec["results"]["dac"]["record"]["clock"]
        assert stored(a) == stored(k), m
        if a["ppm"] is not None:
            assert a["ppm"] == pytest.approx(PLANTED_PPM, abs=1.0), m


def test_a_kept_dac_capture_read_on_its_own_gives_the_same_result(kept):
    sess = SR.read_project(kept["path"])
    for m in ("dac",):
        rid = kept["runs"][m]
        DA.clear_cache()
        alone = RA.analyse_file(sess.path / "runs" / f"{rid}.npz")
        assert alone["sameAsKept"] is True and stored(alone["results"]) == stored(sess.run_record(rid)["results"])


def test_a_changed_dac_analysis_setting_is_taken_and_a_dac_capture_setting_refused(kept):
    sess = SR.read_project(kept["path"])
    rid = kept["runs"]["nmod"]
    rec = sess.run_record(rid)
    edge = 15000.0 if rec["settings"]["dac"]["bandEdge"] != 15000.0 else 18000.0
    DA.clear_cache()
    res = RA.analyse_again(sess, rid, changes={"dac": {"bandEdge": edge}})
    assert res["changed"] == [{"setting": "dac.bandEdge", "from": rec["settings"]["dac"]["bandEdge"], "to": edge}]
    assert res["results"]["dac"]["record"]["analysis"]["band"]["hiHz"] == edge
    DA.clear_cache()
    fresh = E.ANALYSE["nmod"](SR.read_capture(sess.path / "runs" / f"{rid}.npz"), res["settings"])
    assert stored(fresh) == stored(res["results"])
    for change in ({"dac": {"rate": 96000}}, {"dac": {"capture": 192000}}, {"dac": {"seed": 7}}, {"nmod": {"what": "x"}}):
        with pytest.raises(RA.Refused) as e:
            RA.analyse_again(sess, rid, changes=change)
        assert e.value.code in ("capture_setting", "no_such_setting"), change
        if e.value.code == "capture_setting":
            assert "can't be changed after the fact" in e.value.message


def test_a_dsd_capture_kept_and_analysed_again_in_a_fresh_process_renders_its_stream_again_and_is_exact(kept):
    """Played in this process, a DSD run's stream is kept in memory (dacanalyse's cache of what was sent); analysed again
    later it isn't there, and the stream is rendered again from the plan and the route: that path gives the stored
    figures exactly too."""
    sess = SR.read_project(kept["path"])
    rid = kept["dsd"]
    rec = sess.run_record(rid)
    assert rec["results"]["dac"]["record"]["dsd"] and rec["settings"]["dac"]["format"] == "DSD"
    DA.clear_cache()
    assert not DA._SENT                                # nothing sent is held: the stream must be rendered again
    res = RA.analyse_again(sess, rid)
    assert res["sameAsKept"] is True and res["differences"] == [] and res["assumed"] == []
    assert stored(res["results"]) == stored(rec["results"]) and stored(res["verdict"]) == stored(rec["verdict"])


def test_the_system_a_dac_run_was_played_on_is_kept_with_its_capture_not_taken_from_the_analysing_host(kept, monkeypatch):
    import platform
    sess = SR.read_project(kept["path"])
    rid = kept["runs"]["dac"]
    rec = sess.run_record(rid)
    raw = sess.raw(rid)
    played_on = rec["results"]["dac"]["record"]["playback"]["system"]
    assert raw.meta["system"] == played_on                       # kept with the capture when it was played
    monkeypatch.setattr(platform, "mac_ver", lambda *a, **k: ("99.9", ("", "", ""), ""))     # an update, or another Mac
    monkeypatch.setattr(platform, "system", lambda: "Elsewhere")
    assert DA._system_words() != played_on
    DA.clear_cache()
    res = RA.analyse_again(sess, rid)
    assert res["sameAsKept"] is True and res["assumed"] == [], res["differences"]
    assert res["results"]["dac"]["record"]["playback"]["system"] == played_on
    # a capture kept before the system was: this machine's words, and said so
    older = RA.E.Raw(raw.meas, raw.fs, raw.arrays, {k: v for k, v in raw.meta.items() if k != "system"})
    DA.clear_cache()
    res = RA.analyse_capture(older, rec, rid=rid)
    said = {a["setting"]: a for a in res["assumed"]}
    assert list(said) == ["meta.system"] and "this machine's was given instead" in said["meta.system"]["words"]
    assert res["results"]["dac"]["record"]["playback"]["system"] == "macOS 99.9"
    assert res["differences"] == ["results.dac.record.playback.system"]


def test_a_record_that_doesnt_say_which_resampler_made_it_says_what_was_assumed(kept):
    sess = SR.read_project(kept["path"])
    rid = kept["runs"]["nmod"]
    raw, rec = SR.read_kept(sess.path / "runs" / f"{rid}.npz")
    assert rec["resampler"] in ("compiled", "NumPy reference")  # kept with every digital run
    older = dict(rec)
    del older["resampler"]
    DA.clear_cache()
    res = RA.analyse_capture(raw, older, rid=rid)
    said = {a["setting"]: a for a in res["assumed"]}
    assert list(said) == ["resampler"] and "doesn't say which resampler" in said["resampler"]["words"]
    assert res["sameAsKept"] is True and res["compared"] == "exactly"


def test_the_numpy_resampler_agrees_with_the_compiled_one_to_rounding(kept, monkeypatch):
    """Not exact, and listed so: the compiled resampler and its NumPy reference agree to rounding, not bit for bit
    (the two sum in different orders [design 8.2 "Speed"]), so a capture analysed where the library can't be built may
    differ in the last digits. Tolerance:
    every number within 1e-6 relative (or 1e-9 absolute near zero); every word the same but for printed digits."""
    need_native()                    # without it both are the NumPy reference
    sess = SR.read_project(kept["path"])
    rid = kept["runs"]["jtest"]
    kept_res = sess.run_record(rid)["results"]
    monkeypatch.setenv(N.ENV_SWITCH, "off")
    N.reset()
    DA.clear_cache()
    try:
        with pytest.warns(N.SlowFallback):              # the NumPy reference did run
            res = RA.analyse_again(sess, rid)
    finally:
        monkeypatch.delenv(N.ENV_SWITCH)
        N.reset()
        DA.clear_cache()
    assert res["resampler"] == "NumPy reference"
    # the record says the compiled one made its figures: said, and compared to rounding, within which they agree
    said = {a["setting"]: a for a in res["assumed"]}
    assert list(said) == ["resampler"] and "made with the compiled resampler" in said["resampler"]["words"]
    assert res["compared"] == "to rounding" and res["sameAsKept"] is True, res["differences"]
    assert "to rounding" in RA._text(res)

    def close(a, b, path=""):
        if isinstance(a, dict):
            assert set(a) == set(b), path
            for k in a:
                close(a[k], b[k], f"{path}.{k}")
        elif isinstance(a, list):
            assert len(a) == len(b), path
            for i, (x, y) in enumerate(zip(a, b)):
                close(x, y, f"{path}[{i}]")
        elif isinstance(a, float) and isinstance(b, float):
            assert (math.isnan(a) and math.isnan(b)) or a == pytest.approx(b, rel=1e-6, abs=1e-9), path
        elif isinstance(a, str):
            assert "".join(ch for ch in a if not ch.isdigit()) == "".join(ch for ch in b if not ch.isdigit()), path
        else:
            assert a == b, path
    close(RA._tree(res["results"]), kept_res)
