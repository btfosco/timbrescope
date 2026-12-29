"""After a test sequence's run every page has the settings it had before (the owner, issue #6): however the run ends, the
measurement, signal path, DAC and project settings a step set are put back, the limits stay as the run leaves them, and
the runs stay on show as measured. The project's file never holds a step's settings, so an app that ends in the middle of
a run opens the project with the settings from before it. While a sequence runs the settings are held, by hand and by a
script; Undo steps through the changes from before the run, to which the run adds nothing; and putting the settings back
counts as a change of them for the hookup's confirmation and for 384 kHz.

On the simulated analyzer and the simulated DACs alone. Nothing plays to an audio device."""
import copy
import hashlib
import json
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

import app.engine as E  # noqa: E402  (before any measurement module)
from app import limits as LMT  # noqa: E402
from app import recipes as RC  # noqa: E402
from app import settings as ST  # noqa: E402
from app.controller import ApiError, Controller  # noqa: E402
from app.store import Store  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import older_sequence  # noqa: E402
from test_sequence_page import _trip, confirm, device, seq, through  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "sequence_records_0581.json"
SLOW = "sim-slow-filter"
# the person's own settings, away from the app's defaults and from what the steps set
PAGE = {"thd": {"freq": 440.0, "level": -30.0, "fft": 32768, "avg": 2, "win": "Flat top", "weight": "A"},
        "noise": {"fft": 16384, "weight": "C", "input": "Generator, silent"},
        "tvf": {"start": 50.0, "stop": 500.0}, "session": {"load": 8.0, "loadWatts": 25.0, "notes": "Before the run"},
        "path": {"extMaxV": 300.0}}
THD = {"meas": "thd", "name": "Tone", "limit": -20.0, "settings": {"thd": {"freq": 2000.0, "level": -20.0, "fft": 8192}}}
NOISE = {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192, "weight": "A"}}}


def pages(c, s=None):
    """Every setting but the limits."""
    s = c.settings if s is None else s
    return {g: copy.deepcopy(s[g]) for g in ST.SCHEMA if g != "limits"}


def moved(a, b):
    """What differs, a setting one of the two doesn't have among it."""
    none = "not there"
    return {f"{g}.{k}": (a.get(g, {}).get(k, none), b.get(g, {}).get(k, none)) for g in dict.fromkeys([*a, *b])
            for k in dict.fromkeys([*a.get(g, {}), *b.get(g, {})]) if a.get(g, {}).get(k, none) != b.get(g, {}).get(k, none)}


def kept(c, where=None):
    """What the open project's file (or the project at `where`) holds."""
    return json.loads((Path(where or c.session.path) / (c.session.file if c.session is not None else "project.json")).read_text(encoding="utf-8"))


def stored(c, where=None):
    """The settings in it."""
    return kept(c, where)["settings"]


def beside(s):
    """What a project holds beside its settings (a weighting curve, a correction, limits on readings)."""
    return {k: copy.deepcopy(v) for k, v in s.items() if k not in ST.SCHEMA}


def _schema(c):
    """GET /schema's answer, as the window has it."""
    from app.client import Client
    from app.server import AppServer
    srv = AppServer(c, port=0, api_file=Path(c.session.path).parent / "api.json").start()
    try:
        return Client(api_file=Path(c.session.path).parent / "api.json").schema()
    finally:
        srv.stop()


def until(what, timeout=60.0):
    end = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < end
        time.sleep(0.01)


@pytest.fixture
def c(tmp_path):
    got = device(tmp_path)
    got.patch_settings(PAGE)
    confirm(got)
    yield got
    got.shutdown()


def waiting(c, *steps, name="Waits"):
    """A sequence whose steps have run but the last, which waits at its instruction: the job's id."""
    last = dict(steps[-1], ask="Ready?")
    jid = c.run_recipe(seq(c, name, list(steps[:-1]) + [last]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] != "running")
    assert c.job_info(jid)["state"] == "waiting", c.job_info(jid)
    return jid


# -- 1. however the run ends ----------------------------------------------------------------------------------------------
ENDS = ["passed", "failed", "stopped on a fail", "stopped at a prompt", "stopped while it measures", "couldn't run", "an error",
        "the input limit", "the analyzer lost", "the hookup withdrawn", "aborted", "quit"]


@pytest.mark.parametrize("how", ENDS)
def test_the_pages_have_the_settings_from_before_the_run_however_it_ends(tmp_path, monkeypatch, how):
    c = device(tmp_path)
    c.patch_settings(PAGE)
    confirm(c)
    c.set_user_weighting("Mine", [[20.0, -3.0], [1000.0, 0.0], [20000.0, -1.0]])
    before, was_limits, extras, where = pages(c), copy.deepcopy(c.settings["limits"]), beside(c.settings), c.session.path
    set_as = dict(c.state()["noiseLimitAs"])
    assert was_limits["on"] is False and set(extras) == {"userWeighting"}
    steps, state = [THD, NOISE], "done"
    if how in ("failed", "stopped on a fail"):
        steps = [dict(THD, limit=-200.0, onFail="stop" if how == "stopped on a fail" else "continue"), NOISE]
    elif how == "couldn't run":
        steps = [THD, {"meas": "thd", "name": "Too much", "settings": {"thd": {"drive": "Output volts", "outV": 13.5, "fft": 8192}}}]
    elif how in ("stopped at a prompt", "quit", "the hookup withdrawn"):
        steps = [THD, dict(NOISE, ask="Ready?")]
    jid, seen = None, []
    real = E.ACQUIRE["thd"]

    def thd(ctx):
        seen.append(pages(c))
        if how == "an error":
            raise RuntimeError("something else")
        if how == "stopped while it measures":
            c.cancel_job(jid)
        if how == "aborted":
            c.abort_step(jid, 0)
        if how == "the analyzer lost":
            from qa403.errors import Unplugged
            raise Unplugged("gone")
        raw = real(ctx)
        if how == "the input limit":
            _trip(c)
        return raw
    monkeypatch.setitem(E.ACQUIRE, "thd", thd)
    jid = c.run_recipe(seq(c, "Any end", steps), show=False)["id"]
    if how in ("stopped at a prompt", "quit", "the hookup withdrawn"):
        until(lambda: c.job_info(jid)["state"] == "waiting")
        if how == "quit":
            c.shutdown()
        elif how == "the hookup withdrawn":
            c.revoke_hookup()
        else:
            c.cancel_job(jid)
        state = "cancelled"
    if how == "quit":
        j = c.jobs[jid].public()
    else:
        j = through(c, jid)
    if how in ("stopped while it measures",):
        state = "cancelled"
    elif how in ("an error", "the input limit", "the analyzer lost"):
        state = "failed"
    assert j["state"] == state, j
    assert seen and seen[0]["thd"]["freq"] == 2000.0          # the step ran with its own
    assert moved(before, pages(c)) == {}
    # the project's file too, read as the ending "quit" leaves it on the disk
    file = json.loads((Path(where) / "project.json").read_text(encoding="utf-8")) if (Path(where) / "project.json").exists() else kept(c, where)
    assert moved(before, pages(c, file["settings"])) == {}
    assert c.settings["limits"] == file["settings"]["limits"] and beside(c.settings) == extras == beside(file["settings"])
    assert c._no_project.get("noiseLimitAs", set_as) == set_as and file.get("noiseLimitAs", set_as) == set_as
    # the limits as the run left them: the first step's own, and limits on
    assert c.settings["limits"] == dict(was_limits, on=True, thd=steps[0]["limit"])
    assert not c.shutdown() and moved(before, pages(c)) == {}


def test_a_load_a_step_connected_and_the_wiring_it_set_are_put_back_and_the_hookup_is_asked_again(c):
    before = pages(c)
    rid = seq(c, "Load and wiring", [dict(THD, load=4.0), dict(NOISE, settings={"noise": {"fft": 8192}, "path": {"chan": "Left"}}),
                                     dict(THD, name="Left alone", settings={"thd": THD["settings"]["thd"], "path": {"chan": "Left"}})])
    j = through(c, c.run_recipe(rid, show=False)["id"])
    assert j["state"] == "done", j.get("error")
    assert [c.run_record(r)["settings"]["path"]["chan"] for r in j["runIds"]] == ["Both", "Left", "Left"]
    assert c.run_record(j["runIds"][0])["settings"]["session"]["load"] == 4.0
    assert moved(before, pages(c)) == {} and c.hookup is None
    said = [e["text"] for e in c.session.data["log"] if e["kind"] == "hookup"][-1]
    assert said.startswith("Hookup withdrawn: the run stopped for the bench to be changed. See that it is as the Project page says")


def test_a_run_at_every_level_and_run_again_put_the_pages_back_too(c):
    before = pages(c)
    rid = c.save_recipe({"name": "Every", "levels": {"level": {"label": "Level", "default": "a", "choices": [
        {"id": "a", "label": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "volts": 0.2}]}},
        "steps": [{"meas": "thd", "name": "At {level}", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192}}}, NOISE]})["id"]
    j = through(c, c.run_recipe(rid, show=False, every="level")["id"])
    assert j["state"] == "done" and len(j["runIds"]) == 3
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    j = through(c, c.run_recipe(rid, show=False, every=False, only=[1])["id"])
    assert j["state"] == "done" and moved(before, pages(c)) == {}


# -- the DAC's settings, the sample rate and the device ---------------------------------------------------------------------
@pytest.fixture
def dac(tmp_path, monkeypatch):
    """A DAC project at 48 kHz on the Analyzer page, its checks in the project, each DAC run one short part."""
    pytest.importorskip("dac.native")
    from app import dacsource as DS
    from test_dac_recipes import checked, digital
    got = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    got.new_project("DAC")
    got.connect()
    got.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "A DAC"}})
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs) if p.name == "t60"])
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    for rate, bits in ((44100, 16), (96000, 24)):
        digital(got, rate=rate, bits=bits)
        checked(got, l1=-0.5)
    got.patch_settings({"dac": {"rate": 96000, "bits": 24, "level": -7.0, "zero": "All-zero codes", "bandEdge": 21000.0, "acquisitionS": 1.0},
                        "analyzer": {"rate": 48000}})
    confirm(got)
    yield got
    got.shutdown()


DAC_NOISE = {"meas": "noise", "name": "Noise", "settings": {"dac": {"rate": 44100, "bits": 16, "zero": "Dither alone (AES17)"}}}


def test_a_dac_sequence_puts_the_dac_page_and_the_sample_rate_back(dac):
    c, before = dac, pages(dac)
    jid = c.run_recipe(seq(c, "DAC noise", [DAC_NOISE]), show=False)["id"]
    j = through(c, jid)
    assert j["state"] == "done", j.get("error")
    rec = c.run_record(j["runIds"][0])["settings"]
    assert rec["dac"]["rate"] == 44100 and rec["analyzer"]["rate"] == 192000          # as the step plays, at the capture rate
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    assert c.qa.sample_rate == 48000 and c.qa.connected                               # connected again, as for a change by hand
    assert any("sample rate put back to 48 kHz" in e["text"] for e in c.session.data["log"])


def test_a_playback_device_lost_in_the_run_is_still_the_page_s_and_the_next_run_is_refused(dac, monkeypatch):
    """As for a project opened with a device that is not attached: the setting stands, a run is refused saying so."""
    from app.controller import NOT_ATTACHED_WORDS
    from dac.errors import Refused
    c, before = dac, pages(dac)

    def gone(ctx):
        monkeypatch.setattr(Controller, "_dac_device_missing", lambda self, s: NOT_ATTACHED_WORDS)
        raise Refused("dac_device_gone", NOT_ATTACHED_WORDS)
    monkeypatch.setitem(E.ACQUIRE, "noise", gone)
    j = through(c, c.run_recipe(seq(c, "DAC noise", [DAC_NOISE]), show=False)["id"])
    assert j["state"] == "failed" or j["recipe"]["steps"][0]["status"] == "couldn't run", j
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    with pytest.raises(ApiError) as e:
        confirm(c)                                               # nothing plays without it
    assert e.value.code == "dac_device_gone"


def test_a_rate_that_can_t_be_put_back_is_said_and_the_page_shows_it(dac, monkeypatch):
    c, before = dac, pages(dac)
    from qa403.errors import AnalyzerNotFound
    jid = c.run_recipe(seq(c, "DAC noise", [dict(DAC_NOISE, ask="Ready?")]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    c.fake_factory = lambda: (_ for _ in ()).throw(AnalyzerNotFound("No QA403 found"))
    j = through(c, jid)
    assert j["state"] == "done"
    assert moved(before, pages(c)) == {} and (c.qa is None or not c.qa.connected)
    assert "No QA403 found" in c.error
    assert any("couldn’t be opened at 48 kHz" in e["text"] and "Connect it again" in e["text"] for e in c.session.data["log"])


def test_384_khz_from_before_the_run_is_put_back_only_where_it_is_offered(tmp_path):
    """As an opened project's stored value is taken: 192 kHz, the band edge within what that reads."""
    c = device(tmp_path)
    c._384_forced = True
    c.patch_settings({"dac": {"capture": 384000, "bandEdge": 90000.0}})
    confirm(c)
    jid = waiting(c, dict(THD, settings=dict(THD["settings"], dac={"capture": 192000, "bandEdge": 20000.0})), NOISE)
    c._384_forced = False
    assert through(c, jid)["state"] == "done"
    d = c.settings["dac"]
    assert d["capture"] == 192000 and d["bandEdge"] == pytest.approx(ST.DAC_READ_SHARE * 192000) and c.settings["analyzer"]["capture384"] == "Off"
    c._384_forced = True
    c.patch_settings({"dac": {"capture": 384000, "bandEdge": 90000.0}})
    confirm(c)
    jid = waiting(c, dict(THD, settings=dict(THD["settings"], dac={"capture": 192000, "bandEdge": 20000.0})), NOISE, name="Offered")
    assert through(c, jid)["state"] == "done"
    assert (c.settings["dac"]["capture"], c.settings["dac"]["bandEdge"]) == (384000, 90000.0)
    c.shutdown()


# -- 2. an app that ends in the middle of a run -----------------------------------------------------------------------------
def test_a_project_cut_off_in_the_middle_of_a_run_opens_with_the_settings_from_before_it(c, tmp_path):
    before = pages(c)
    jid = waiting(c, THD, dict(THD, name="Second", settings={"thd": {"freq": 3000.0, "fft": 8192}}), NOISE)
    assert c.settings["thd"]["freq"] == 3000.0                 # the page shows the step's while the sequence runs
    assert moved(before, pages(c, stored(c))) == {}            # and the file never holds them
    c._save_log_now()
    shutil.copytree(c.session.path, tmp_path / "cut off")      # what a crash or a power cut leaves
    again = Controller(Store(tmp_path / "d2", config_dir=tmp_path / "c2"), demo=True, fake_realtime=False, project=str(tmp_path / "cut off"))
    try:
        assert again.session is not None and moved(before, pages(again)) == {}
        assert again.settings["limits"]["on"] is True and again.settings["limits"]["thd"] == -20.0       # as today
        assert len(again.session.runs) == 2 and again.hookup is None
        assert again.recipe_set_info() == {}
    finally:
        again.shutdown()
    c.cancel_job(jid)


def test_a_dac_run_cut_off_opens_at_the_rate_from_before_it(dac, tmp_path):
    before = pages(dac)
    jid = dac.run_recipe(seq(dac, "DAC noise", [dict(DAC_NOISE, ask="Ready?")]), show=False)["id"]
    assert dac.settings["analyzer"]["rate"] == 192000 and stored(dac)["analyzer"]["rate"] == 48000
    until(lambda: dac.job_info(jid)["state"] == "waiting")
    assert moved(before, pages(dac, stored(dac))) == {}
    dac.cancel_job(jid)


def test_the_file_that_can_t_be_written_as_the_run_ends_still_has_the_settings_and_so_have_the_pages(c, monkeypatch):
    before = pages(c)
    jid = waiting(c, THD, NOISE)
    real = type(c.session).save

    def save(self, *a, **k):
        if c.jobs[jid].state in ("done", "cancelled"):
            raise OSError(28, "No space left on device")
        return real(self, *a, **k)
    monkeypatch.setattr(type(c.session), "save", save)
    c.cancel_job(jid)
    c.wait_job(jid, 60)
    monkeypatch.setattr(type(c.session), "save", real)
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    c.patch_settings({"thd": {"avg": 4}})
    assert stored(c)["thd"]["avg"] == 4 and stored(c)["thd"]["freq"] == 440.0


# -- 3. the results -----------------------------------------------------------------------------------------------------------
def test_the_runs_stay_on_show_as_measured_and_the_page_says_what_differs(c):
    j = through(c, c.run_recipe(seq(c, "Two", [THD, NOISE]), show=False)["id"])
    assert c.current["thd"] == j["runIds"][0] and c.current["noise"] == j["runIds"][1]
    r = c.results("thd")
    rec = c.run_record(j["runIds"][0])
    assert r["analysis"] == "as measured" and r["runId"] == j["runIds"][0]
    assert r["results"]["channels"]["L"]["thdn"] == rec["results"]["channels"]["L"]["thdn"] and r["verdict"]["pass"] == rec["verdict"]["pass"]
    assert "reading" not in r
    ch = {(x["group"], x["key"]): x for x in r["changes"]["run"] + r["changes"]["applied"]}
    assert ch[("thd", "freq")]["was"] == 2000.0 and c.settings["thd"]["freq"] == 440.0
    assert ch[("thd", "weight")]["was"] == ST.SCHEMA["thd"]["weight"].default and ch[("thd", "weight")]["inReadings"] is False
    assert not any("recipe" in x for x in ch.values())


def test_run_on_the_page_measures_with_the_page_s_settings_and_recalculate_reads_the_step_s_recording(c):
    j = through(c, c.run_recipe(seq(c, "One", [THD]), show=False)["id"])
    again = c.set_analysis("thd", "analysed again")
    # (as in 0.58.1 after a change by hand: the run's own tone and recording, with the page's analysis settings)
    assert again["analysis"] == "analysed again" and again["runId"] == j["runIds"][0]
    assert again["results"]["fundamentalHz"] == pytest.approx(2000.0, rel=0.01)
    assert c.set_analysis("thd", "as measured")["analysis"] == "as measured"
    k = c.wait_job(c.run("thd")["id"], 60)
    assert k["state"] == "done", k
    rec = c.run_record(k["runIds"][0])["settings"]["thd"]
    assert (rec["freq"], rec["level"], rec["fft"], rec["win"]) == (440.0, -30.0, 32768, "Flat top")
    assert c.run_record(j["runIds"][0])["settings"]["thd"]["freq"] == 2000.0


def test_a_page_whose_step_couldn_t_run_shows_its_run_as_it_did_before(c, monkeypatch):
    first = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    assert c.results("thd")["analysis"] == "as measured"

    def no(ctx):
        raise E.MeasureError("not today")
    monkeypatch.setitem(E.ACQUIRE, "thd", no)
    j = through(c, c.run_recipe(seq(c, "No", [dict(THD, settings={"thd": {"weight": "C", "fft": 8192}})]), show=False)["id"])
    assert j["runIds"] == []
    r = c.results("thd")
    assert (r["runId"], r["analysis"]) == (first, "as measured") and r["changes"]["run"] == r["changes"]["applied"] == []


# (one short step of each measurement a sequence can have on the analyzer's own signal)
SHORT = {"thd": {"fft": 8192}, "fr": {"len": 65536, "level": -20.0}, "noise": {"fft": 8192}, "tvf": {"start": 1000.0, "stop": 2000.0, "pts": "1", "fft": 8192},
         "tvl": {"from": -30.0, "to": -20.0, "step": 10.0, "fft": 8192}, "xtalk": {"start": 1000.0, "stop": 2000.0},
         "zout": {"level": -20.0}, "cmrr": {"level": -20.0}, "wave": {"vpp": 0.2}, "imd": {"level": -20.0, "fft": 32768},
         "maxout": {"startLevel": -20.0}, "trend": {"duration": 4, "interval": 1}, "pop": {}, "gen": {"level": -20.0}, "wf": {}}


@pytest.mark.parametrize("m", [m for m in ST.MEASUREMENTS if m not in ST.DAC_ONLY and m != "imp"])
def test_every_page_a_step_can_use(c, m):
    away = {}
    for k, f in ST.SCHEMA[m].items():                      # two settings of the page away from the default and the step
        if f.kind in ("run", "analysis") and f.choices and k not in SHORT[m] and k not in RC.PROJECT_OWN.get(m, ()) and len(away) < 2 and (m, k) not in (
                ("pop", "arm"),):
            for v in f.choices:
                try:
                    if v != f.default and v != 384000:
                        c.patch_settings({m: {k: v}})
                        away[k] = v
                        break
                except ApiError:
                    continue
    confirm(c)
    before = pages(c)
    own = {k: v for k, v in SHORT[m].items() if k in ST.SCHEMA[m]}
    j = through(c, c.run_recipe(seq(c, "One of " + m, [{"meas": m, "name": "The step", "settings": {m: own}}]), show=False)["id"])
    assert j["runIds"], j
    assert moved(before, pages(c)) == {}
    r = c.results(m)
    rec = c.run_record(j["runIds"][-1])
    assert (r["runId"], r["analysis"]) == (j["runIds"][-1], "as measured") and "reading" not in r
    assert {k: rec["settings"][m][k] for k in own} == own
    listed = {(x["group"], x["key"]): x["was"] for x in r["changes"]["run"] + r["changes"]["applied"]}
    assert ST.changes(m, c.settings, rec["settings"])["run"] == [] or listed
    for (g, k), was in listed.items():
        assert was == rec["settings"][g][k] and c.settings[g][k] == before[g][k] != was


def test_every_page_that_only_a_dac_plays(tmp_path, monkeypatch):
    pytest.importorskip("dac.native")
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("DAC pages")
    c.connect()
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "A DAC"},
                      "dac": {"source": "Audio device", "device": SLOW, "rate": 48000, "bits": 24, "level": -9.0, "threeTones": "8.6, 9.725 and 19.313 kHz"},
                      "oob": {"what": "One high tone"}})
    confirm(c)
    # (what a DAC run reads takes minutes: each a short recording here, its result the one a record of these pages has)
    dac = {"record": {"l1Dbfs": -0.5, "l2V": 2.0, "l2VByChannel": {"L": 2.0, "R": 2.0}}, "paths": [], "sentence": "", "l1Dbfs": -0.5, "l2V": 2.0, "results": []}
    # (the pages an audio device plays; the one played as a test file alone: tests/test_dac_response_run.py)
    only = [m for m in ST.DAC_ONLY if m not in ST.DAC_FILES_ONLY]
    for m in only:
        monkeypatch.setitem(E.ACQUIRE, m, lambda ctx, m=m: E.Raw(m, 192000, {}))
        monkeypatch.setitem(E.ANALYSE, m, lambda raw, s: {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "dac": copy.deepcopy(dac)})
    before, short = pages(c), {"acquisitionS": 0.25, "settleS": 0.1}
    order = ["dac"] + [m for m in only if m != "dac"]
    j = through(c, c.run_recipe(seq(c, "DAC pages", [{"meas": m, "name": m, "settings": {"dac": short}} for m in order]), show=False)["id"])
    assert [r["measurement"] for r in j["results"]] == order, j
    assert moved(before, pages(c)) == {}
    for m, rid in zip(order, j["runIds"]):
        r, rec = c.results(m), c.run_record(rid)
        assert (r["runId"], r["analysis"]) == (rid, "as measured")
        listed = {(x["group"], x["key"]): x["was"] for x in r["changes"]["run"] + r["changes"]["applied"]}
        assert listed[("dac", "acquisitionS")] == 0.25, m
        assert all(was == rec["settings"][g][k] != c.settings[g][k] for (g, k), was in listed.items())
    c.shutdown()


# -- the settings are held while a sequence runs ------------------------------------------------------------------------------
HELD = "A test sequence is running. Settings can be changed when it has ended."
LABELS = {("session", k) for k in ("name", "model", "serial", "tubes", "operator", "notes")}
SHOWN = {(g, k) for g in ST.SCHEMA for k in ST.SCHEMA[g] if ST.shown_only(g, k)} - {("path", "genRef"), ("analyzer", "idle")}


def refused(c, ask, **where):
    """`ask` is answered 409 busy in the words, and nothing of the project, its file, the hookup or Undo is changed."""
    had = copy.deepcopy((c.settings, stored(c), c.hookup, c._undo, c._redo, c.session.data.get("noiseLimitAs")))
    with pytest.raises(ApiError) as e:
        ask()
    assert (e.value.status, e.value.code, e.value.message) == (409, "busy", HELD)
    assert {k: e.value.extra.get(k) for k in where} == where
    assert (c.settings, stored(c), c.hookup, c._undo, c._redo, c.session.data.get("noiseLimitAs")) == had


def another(g, k, now):
    """A value of a setting other than `now`."""
    f = ST.SCHEMA[g][k]
    if f.choices:
        return next((v for v in f.choices if v != now), now)
    return "Other" if f.type == "text" else f.lo if f.lo != now else f.hi


def test_every_setting_a_run_puts_back_is_held_while_it_runs_and_no_other(c):
    jid = waiting(c, THD, NOISE)
    held = [(g, k) for g in ST.SCHEMA for k in ST.SCHEMA[g] if (g, k) not in LABELS | SHOWN]
    assert {("limits", k) for k in ST.SCHEMA["limits"]} <= set(held)          # (a step's pass or fail is by them)
    assert len(held) > 250 and not {("session", k) for k in ("dut", "device", "kind", "load", "loadWatts", "loadTol", "rated", "ceiling", "rs")} - set(held)
    had = copy.deepcopy(c.settings)
    for g, k in held:
        for v in (another(g, k, had[g][k]), had[g][k]):          # another value, and the one a step may have left there
            if (g, k, v) == ("analyzer", "idle", "Off"):         # (what stops the tone is taken: the test after this one)
                continue
            with pytest.raises(ApiError) as e:
                c.patch_settings({g: {k: v}}, person=True)
            assert (e.value.status, e.value.code, e.value.message, e.value.extra) == (409, "busy", HELD, {"group": g, "key": k})
    refused(c, lambda: c.patch_settings({"session": {"notes": "With it"}, "thd": {"freq": 500.0}}, person=True), group="thd", key="freq")
    assert c.settings == had
    for g, k in sorted(LABELS | SHOWN):
        c.patch_settings({g: {k: another(g, k, had[g][k])}}, person=True)
    shown = {gk: c.settings[gk[0]][gk[1]] for gk in LABELS | SHOWN}
    assert through(c, jid)["state"] == "done"
    assert {gk: c.settings[gk[0]][gk[1]] for gk in shown} == shown
    c.patch_settings({"thd": {"freq": 500.0}}, person=True)


# (what PATCH /settings and /project still take while a sequence runs, one by one, and why none of them changes what plays, what
# is read or what is put back)
STILL_TAKEN = {
    "session": {"name", "model", "serial", "tubes", "operator", "notes"},          # labels for the report: in no check, no hookup and no analysis
    "path": {"genUnit"},                                                          # the unit that a level is shown and typed in; levels are in dBV
    "analyzer": {"idle", "reconnect"},                                             # idle: Off alone; reconnect: whether a lost analyzer is looked for after the run
}


def test_what_can_still_be_changed_while_a_sequence_runs_is_this_list(c):
    free = {g: {k for k in ST.SCHEMA[g] if not Controller._held_in_recipe(g, k)} for g in ST.SCHEMA}
    assert {g: free[g] | ({"idle"} if g == "analyzer" else set()) for g in STILL_TAKEN} == STILL_TAKEN
    rest = {(g, k) for g in free if g not in STILL_TAKEN for k in free[g]}
    assert rest and all(ST.SCHEMA[g][k].kind == "view" for g, k in rest)
    # nothing that measures or analyses reads one of them: the check before a run, what it plays and its results are the same
    for g, k in sorted(rest):
        assert k in ("liveHop", "liveSettle", "markers", "peak", "view", "panes", "density", "dist", "show", "xAxis", "mtRef") or k.startswith("sg"), (g, k)


def test_the_tone_between_runs_can_be_switched_off_but_not_on_while_a_sequence_runs(c, api):
    """Switched on at the last step's stop, that step's tone played on without end."""
    c.patch_settings({"thd": {"freq": 2000.0, "level": -20.0, "fft": 8192}})
    confirm(c)
    tone = {"thd": {k: c.settings["thd"][k] for k in ("freq", "level", "round", "wave", "fft")}}
    jid = waiting(c, NOISE, dict(THD, settings=tone))
    for v in ("Keep playing", "keep playing", "nonsense", None):
        for ask in (lambda: c.patch_settings({"analyzer": {"idle": v}}, person=True), lambda: api("PATCH", "settings", {"analyzer": {"idle": v}})):
            from app.client import ClientError
            with pytest.raises((ApiError, ClientError)) as e:
                ask()
            assert (e.value.status, e.value.code) == (409, "busy") and HELD in str(e.value)
    refused(c, lambda: c.patch_settings({"analyzer": {"idle": "Off"}, "thd": {"freq": 500.0}}, person=True), group="thd", key="freq")
    j = through(c, jid)
    until(lambda: not c.jobs[jid].thread.is_alive())
    assert j["state"] == "done" and c.idle is None and c.settings["analyzer"]["idle"] == "Off" == stored(c)["analyzer"]["idle"]
    # on before the run: Off is taken in it, and stays; nothing plays after it
    c.patch_settings({"analyzer": {"idle": "Keep playing"}})
    confirm(c)
    jid = c.run_recipe(seq(c, "Again", [NOISE, dict(THD, settings=tone, ask="Ready?")]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    assert api("PATCH", "settings", {"analyzer": {"idle": "off"}})["settings"]["analyzer"]["idle"] == "Off"
    through(c, jid)
    until(lambda: not c.jobs[jid].thread.is_alive())
    assert c.idle is None and c.settings["analyzer"]["idle"] == "Off" == stored(c)["analyzer"]["idle"]


def test_the_device_s_name_is_held_as_the_hookup_names_it(c):
    """A change of it withdrew the confirmation, and the steps after it did not play."""
    jid = waiting(c, THD, NOISE)
    refused(c, lambda: c.patch_settings({"session": {"device": "Another"}}, person=True), group="session", key="device")
    assert through(c, jid)["state"] == "done"


ROUTES = {
    "PATCH /settings": lambda c, f: c.patch_settings({"thd": {"avg": 8}}, person=True),
    "PATCH /project": lambda c, f: c.patch_settings({"session": {"rated": 40.0}}),
    "Defaults": lambda c, f: c.set_defaults(["thd.win", "thd.freq"]),
    "Defaults at the default": lambda c, f: c.set_defaults(["thd.win"]),
    "a preset": lambda c, f: c.apply_preset("thd", "Mine"),
    "a preset as the step": lambda c, f: c.apply_preset("noise", "As the step"),
    "project settings": lambda c, f: c.apply_setup(json.loads(Path(f).read_text(encoding="utf-8"))),
    "a settings file": lambda c, f: c.import_setup(f),
    "a template": lambda c, f: c.apply_template("T"),
    "a loudspeaker": lambda c, f: c.set_speaker([[20.0, 6.0, 0.0], [1000.0, 8.0, 5.0], [20000.0, 12.0, 20.0]], name="Mine"),
    "the generator reference": lambda c, f: c.set_generator_reference(-10.0),
    "the generator reference of a run": lambda c, f: c.set_generator_reference(meas="thd"),
}


@pytest.mark.parametrize("route", ROUTES)
def test_every_route_that_writes_such_a_setting_is_refused(c, tmp_path, route):
    c.save_preset("thd", "Mine", {"freq": 700.0})
    as_step = {**{k: v for k, v in ST.defaults()["noise"].items() if k != "snrRef"}, **NOISE["settings"]["noise"]}
    c.save_preset("noise", "As the step", as_step)
    c.save_template("T")
    file = c.export_setup(str(tmp_path / "s.json"))["path"]
    c.patch_settings({"thd": {"freq": 450.0}})
    confirm(c)
    before = pages(c)
    jid = waiting(c, THD, NOISE, NOISE)
    assert {k: c.settings["noise"][k] for k in as_step} == as_step
    refused(c, lambda: ROUTES[route](c, file))
    assert "speaker" not in c.settings
    for ask in (c.undo, c.redo, lambda: c.revert("thd", "all")):                   # (as they were: their own words)
        with pytest.raises(ApiError) as e:
            ask()
        assert e.value.code == "busy"
    through(c, jid)
    assert moved(before, pages(c)) == {} == moved(before, pages(c, stored(c)))
    ROUTES[route](c, file)                                       # taken once it has ended


def test_a_script_is_answered_409_waits_for_the_run_and_is_then_taken(c, tmp_path):
    from app.client import Client, ClientError
    from app.server import AppServer
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    try:
        api = Client(api_file=tmp_path / "api.json")
        send = lambda where, body: api.request("PATCH", "/api/v1/" + where, body)      # noqa: E731
        jid = waiting(c, THD, NOISE)
        for call in (lambda: send("settings", {"thd": {"freq": 500.0}}), lambda: send("project", {"load": 4.0})):
            with pytest.raises(ClientError) as e:
                call()
            assert (e.value.status, e.value.code) == (409, "busy") and HELD in str(e.value)
        assert send("settings", {"tvf": {"show": "Gain"}, "session": {"tubes": "ECC83"}})["settings"]["session"]["tubes"] == "ECC83"
        c.continue_job(jid, by="the test")
        assert api.get(f"/api/v1/jobs/{jid}/wait")["state"] == "done"
        assert send("settings", {"thd": {"freq": 500.0}})["settings"]["thd"]["freq"] == 500.0
    finally:
        srv.stop()


def test_the_settings_are_held_until_the_pages_are_back(c, monkeypatch):
    """The run's state says it has ended a little before that."""
    seen, real = [], Controller._keep_recipe_run

    def keep(self, job, *a, **k):
        if job.state not in ("running", "waiting"):
            with pytest.raises(ApiError) as e:
                self.patch_settings({"thd": {"freq": 500.0}}, person=True)
            seen.append((job.state, e.value.code))
        return real(self, job, *a, **k)
    monkeypatch.setattr(Controller, "_keep_recipe_run", keep)
    before = pages(c)
    assert through(c, c.run_recipe(seq(c, "Ends", [THD]), show=False)["id"])["state"] == "done"
    assert seen == [("done", "busy")] and moved(before, pages(c)) == {}


def test_what_may_be_done_while_it_runs_as_before(c):
    """Outputs off, the answers to its prompts, the verdict that a page shows, a label. The limits are refused."""
    first = c.wait_job(c.run("fr")["id"], 60)["runIds"][0]
    before = pages(c)
    jid = waiting(c, THD, NOISE)
    refused(c, lambda: c.set_limit_rules([]))
    refused(c, lambda: c.set_defaults(["limits.fr", "limits.on"]))
    refused(c, lambda: c.patch_settings({"limits": {"on": True, "fr": 0.5}}, person=True), group="limits", key="on")
    assert c.set_analysis("fr", "as measured", regrade=True, run=first)["gradedNow"] is True
    c.set_note(first, "Read meanwhile")
    c.patch_settings({"session": {"tubes": "ECC83"}}, person=True)
    assert c.undo_info()["recipe"] is True
    c.outputs_off()
    assert c.wait_job(jid, 60)["state"] == "cancelled"
    assert moved(before, pages(c)) == {"session.tubes": (before["session"]["tubes"], "ECC83")}
    assert c.results("fr")["gradedNow"] is True and c.run_record(first)["note"] == "Read meanwhile"
    c.undo()                                                     # (the person's own change, one step as before)
    assert moved(before, pages(c)) == {}


def test_the_window_shows_the_refusal_under_the_control_with_its_true_value(c, tmp_path):
    from test_window_js import window_js_async
    jid = waiting(c, THD, NOISE)
    look = """QA.S.server.view.page = 'thd'; QA.render = () => {}; QA.toastLog = [];
      const no = Object.assign(new Error('%s'), { status: 409, code: 'busy', group: 'thd', key: 'freq' });
      QA.patch = () => Promise.reject(no);
      const again = []; QA.forget = (id) => { again.push(id); };       // (the parts drawn again: the control at its true value)
      await QA.set('thd', 'freq', '500');
      done({ again, err: QA.S.ui.fieldErr['thd.freq'], log: QA.toastLog, col: QA.panels('thd') });""" % HELD
    a = window_js_async(tmp_path, look, c.state(), _schema(c), {})
    assert {"panels", "moreLimits"} <= set(a["again"])             # (a limit's box stands beside the results)
    assert a["err"] == {"text": HELD + " Not changed."} and a["log"] == ["Generator frequency: " + HELD]
    row = a["col"][a["col"].index('data-set="thd.freq"'):]
    assert HELD in row and 'value="2000"' in row[:300] and "500" not in row[:300]
    c.cancel_job(jid)


# -- 4. "Set by the sequence" -------------------------------------------------------------------------------------------------
def test_the_mark_stands_while_the_sequence_runs_and_the_limits_alone_after_it(c):
    jid = waiting(c, THD, NOISE)
    rs = c.recipe_set_info()
    assert rs["thd"]["text"] == "Set by the sequence “Waits”, step 1" and "freq" in rs["thd"]["keys"]
    through(c, jid)
    rs = c.recipe_set_info()
    assert set(rs) == {"limits"} and sorted(rs["limits"]["keys"]) == ["on", "thd"]
    assert not [x for ch in c.all_changes().values() for x in ch["run"] + ch["applied"] if "recipe" in x]
    c.patch_settings({"limits": {"on": False, "thd": -60.0}})
    assert c.recipe_set_info() == {}


def test_the_window_says_what_differs_and_names_the_sequence_only_while_it_runs(c, tmp_path):
    """The page of a step in the window's own scripts (JavaScriptCore, macOS), fed the state as it is."""
    from test_changed_column_window import text
    from test_window_js import window_js
    schema = _schema(c)
    look = "QA.S.server.view.page = 'thd'; return { title: QA.pages.titlebar(), col: QA.panels('thd'), seq: QA.pages.recipes() };"
    jid = waiting(c, THD, NOISE)
    a = window_js(tmp_path, look, c.state(), schema, {})
    assert "Set by the sequence “Waits”, step 1" in a["title"] and "After the run, the page has the settings it had before." in a["title"]
    assert 'data-act="revert-one"' not in a["col"]
    through(c, jid)
    a = window_js(tmp_path, look, c.state(), schema, {})
    assert "Set by the sequence" not in a["title"] and "by the sequence" not in a["col"]
    n = len(c.all_changes()["thd"]["run"]) + len(c.all_changes()["thd"]["applied"])
    assert f"{n} settings changed since this run" in text(a["col"]) and a["col"].count('<div class="was">') >= 4 and 'data-act="revert-' not in a["col"]
    assert "This run 2000 Hz → next run 440 Hz" in text(a["col"]).replace("\u00a0", " ")
    assert "After a run, every page has the settings it had before." in a["seq"]


# -- 5. Undo ------------------------------------------------------------------------------------------------------------------
def test_undo_steps_through_the_changes_from_before_the_run_and_never_to_a_step_s_value(c):
    c.patch_settings({"thd": {"freq": 500.0}})
    c.patch_settings({"limits": {"thd": -70.0}})
    c.patch_settings({"thd": {"level": -31.0}})
    c.undo()                                                     # one change to make again
    jid = waiting(c, THD, NOISE)
    assert c.undo_info()["undo"] is None and c.undo_info()["recipe"] is True
    with pytest.raises(ApiError) as e:
        c.undo()
    assert e.value.code == "busy"
    through(c, jid)
    assert c.redo()["did"]["n"] == 1 and c.settings["thd"]["level"] == -31.0
    c.undo()
    c.undo()                                                     # (the limit's own step is gone: the run set that limit)
    assert c.settings["thd"]["freq"] == 440.0 and c.settings["limits"]["thd"] == -20.0


def test_the_run_adds_nothing_to_undo_and_redo(c):
    c.patch_settings({"thd": {"freq": 500.0}})
    c.patch_settings({"thd": {"freq": 510.0}})
    c.undo()                                                     # one change to take back, one to make again
    confirm(c)
    had = copy.deepcopy((c._undo, c._redo))
    through(c, c.run_recipe(seq(c, "Adds nothing", [dict(THD, limit=None), NOISE]), show=False)["id"])
    assert (c._undo, c._redo) == had
    assert c.redo()["did"]["n"] == 1 and c.settings["thd"]["freq"] == 510.0
    c.undo()
    c.undo()                                                     # the last change made before the run
    assert c.settings["thd"]["freq"] == 440.0


# -- the hookup's confirmation --------------------------------------------------------------------------------------------------
def test_the_next_run_asks_for_what_it_would_after_the_same_change_by_hand(tmp_path):
    """A step's settings that the confirmation depends on, put back: the same as setting them back by hand."""
    asked = []
    for hand in (False, True):
        c = device(tmp_path / str(hand))
        c.patch_settings({"path": {"chan": "Both"}, "session": {"load": 8.0}})
        confirm(c)
        if hand:
            c.patch_settings({"path": {"chan": "Left"}})
            confirm(c)                                           # as the sequence's own stop has it confirmed
            c.patch_settings({"path": {"chan": "Both"}})
        else:
            j = through(c, c.run_recipe(seq(c, "Left", [{"meas": "thd", "name": "Left alone", "settings": {"thd": {"fft": 8192}, "path": {"chan": "Left"}}}]), show=False)["id"])
            assert j["state"] == "done" and c.run_record(j["runIds"][0])["settings"]["path"]["chan"] == "Left", j
        h = c.hookup_info()
        with pytest.raises(ApiError) as e:
            c.run("thd")
        # (each has a project of its own, which the mark last in the key tells apart: the rest of it is the same)
        asked.append((h["confirmed"], c._key_mark(h["key"])[0], h["checks"], h.get("drawing"), e.value.code, e.value.message))
        c.shutdown()
    assert asked[0] == asked[1] and asked[0][0] is False and asked[0][4] == "hookup_not_confirmed"


def test_a_confirmation_that_doesn_t_cover_the_settings_put_back_goes(c, monkeypatch):
    """With no stop in the run, so nothing else withdraws it."""
    real, key = E.ACQUIRE["noise"], c._hookup_key()

    def noise(ctx):
        with c.lock:
            c.hookup = dict(c.hookup, key=key + "|other")        # confirmed for other settings than the page's
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "noise", noise)
    j = through(c, c.run_recipe(seq(c, "No stop", [NOISE]), show=False)["id"])
    assert j["state"] == "done" and c._hookup_key() == key and c.hookup is None
    assert any(e["text"].startswith("Hookup confirmation lapsed") for e in c.session.data["log"] if e["kind"] == "hookup")


def test_a_confirmation_that_covers_the_pages_before_and_after_still_stands(c):
    held = dict(c.hookup)
    j = through(c, c.run_recipe(seq(c, "No stops", [THD, NOISE]), show=False)["id"])
    assert j["state"] == "done" and c.hookup is not None and c.hookup["key"] == held["key"] == c._hookup_key()
    assert c.wait_job(c.run("thd")["id"], 60)["state"] == "done"


def test_the_hookup_s_key_after_a_run_is_the_one_from_before_it_and_a_step_s_own_confirms_nothing(c):
    """A step on another load: the key read while it is on the page names that load; after the run the key is as before it,
    the same project being open, and confirms the hookup again. One read before the load of the page was changed doesn't."""
    checks, before = [True] * len(c.hookup_info()["checks"]), c.hookup_info()["key"]
    jid = c.run_recipe(seq(c, "Four", [dict(THD, load=4.0), dict(NOISE, ask="Ready?")]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    c.continue_job(jid, by="the test")
    until(lambda: (c.job_info(jid)["prompt"] or {}).get("recipeStep") == 1)
    step_s = c.hookup_info()["key"]
    assert step_s != before and c._key_mark(step_s)[1] == c._key_mark(before)[1]
    assert through(c, jid)["state"] == "done" and c.hookup is None and c.hookup_info()["key"] == before
    with pytest.raises(ApiError) as e:
        c.confirm_hookup(checks, by="the test", key=step_s)
    assert e.value.code == "hookup_changed" and c.hookup is None
    assert c.confirm_hookup(checks, by="the test", key=before)["confirmed"]
    c.patch_settings({"session": {"load": 16.0}})
    with pytest.raises(ApiError) as e:
        c.confirm_hookup(checks, by="the test", key=before)
    assert e.value.code == "hookup_changed"


def test_the_tone_between_runs_never_plays_a_step_s_tone_after_the_run(c):
    c.patch_settings({"analyzer": {"idle": "Keep playing"}})
    j = through(c, c.run_recipe(seq(c, "A tone", [THD]), show=False)["id"])
    assert j["state"] == "done" and c.idle is None
    # the page at the step's own tone: it carries on, as before
    c.patch_settings({"thd": {k: v for k, v in c.run_record(j["runIds"][0])["settings"]["thd"].items() if k in ("freq", "level", "round", "wave")}})
    confirm(c)
    j = through(c, c.run_recipe(seq(c, "A tone again", [THD]), show=False)["id"])
    assert j["state"] == "done" and c.idle is not None


# -- what is put back is what a person could have set ---------------------------------------------------------------------------
SNR = "S/N against the reference"


def test_384_khz_no_longer_offered_leaves_no_setting_that_doesn_t_fit(dac, tmp_path):
    """As the project opened again has it; what 192 kHz can't read gives way."""
    c = dac
    c._384_forced = True
    c.patch_settings({"dac": {"rate": 384000, "capture": 384000, "bandEdge": 90000.0}, "tvf": {"start": 20.0, "stop": 95000.0}})
    confirm(c)
    before = pages(c)
    jid = c.run_recipe(seq(c, "DAC noise", [dict(DAC_NOISE, ask="Ready?", settings={"dac": dict(DAC_NOISE["settings"]["dac"], capture=192000, bandEdge=20000.0)})]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    c._384_forced = False
    assert through(c, jid)["state"] == "done"
    ST.check_consistency(c.settings)
    got = moved(before, pages(c))
    assert set(got) == {"dac.capture", "dac.bandEdge", "tvf.stop"} and c.settings["tvf"]["stop"] < 0.45 * 192000
    assert any("Stop frequency" in e["text"] and "95000 Hz" in e["text"] for e in c.session.data["log"])
    c.patch_settings({"dac": {"level": -8.0}}, person=True)      # a change of the DAC page isn't refused for the sweep's stop
    shutil.copytree(c.session.path, tmp_path / "again")
    again = Controller(Store(tmp_path / "d2", config_dir=tmp_path / "c2"), demo=True, fake_realtime=False, project=str(tmp_path / "again"))
    try:
        assert moved(pages(c), pages(again)) == {}
    finally:
        again.shutdown()


def test_384_khz_waits_for_the_next_analyzer_where_the_run_ends_with_none_connected(dac, monkeypatch):
    """As a project opened with none connected: 192 kHz on the page, the 384 kHz asked for saved with the project."""
    c = dac
    c._384_forced = True
    c.patch_settings({"dac": {"rate": 384000, "capture": 384000, "bandEdge": 90000.0}})
    confirm(c)

    def gone(ctx):
        from qa403.errors import Unplugged
        c._384_forced = False
        raise Unplugged("gone")
    monkeypatch.setitem(E.ACQUIRE, "noise", gone)
    rid = seq(c, "DAC noise", [dict(DAC_NOISE, settings={"dac": dict(DAC_NOISE["settings"]["dac"], capture=192000, bandEdge=20000.0)})])
    assert through(c, c.run_recipe(rid, show=False)["id"])["state"] == "failed"
    assert c.settings["dac"]["capture"] == 192000 and c.settings["dac"]["bandEdge"] == pytest.approx(0.45 * 192000)
    assert (stored(c)["dac"]["capture"], stored(c)["dac"]["bandEdge"]) == (384000, 90000.0)
    c._384_forced = True
    c.connect()
    assert (c.settings["dac"]["capture"], c.settings["dac"]["bandEdge"]) == (384000, 90000.0)


# -- a load, its rating, its tolerance and the load of the rated output ---------------------------------------------------------
def _four(c):
    """A step on a 4 Ω load rated 1 W, over a page of 8 Ω rated 25 W; the sequence then waits."""
    c.set_parts({"loads": [{"ohms": 4.0, "watts": 1.0}], "dividers": []})
    c.patch_settings({"session": {"rated": 20.0, "ratedUnit": "W", "loadTol": 5.0}})
    confirm(c)
    jid = c.run_recipe(seq(c, "Four", [dict(THD, load=4.0), dict(NOISE, ask="Ready?")]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    c.continue_job(jid, by="the test")
    until(lambda: (c.job_info(jid)["prompt"] or {}).get("recipeStep") == 1)
    s = c.settings["session"]
    assert (s["load"], s["loadWatts"], s["ratedLoad"]) == (4.0, 1.0, 8.0)
    return jid


def _page_then(c, **sess):
    """Level & distortion run on the page into 8 Ω, then the Project page changed."""
    c.patch_settings({"session": {"rated": 20.0, "ratedUnit": "W", "load": 8.0, "loadWatts": 25.0, "loadTol": 2.0}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    c.patch_settings({"session": sess})
    return rid


def test_a_step_s_load_has_its_own_tolerance_never_that_of_the_step_before(c):
    c.set_parts({"loads": [{"ohms": 4.0, "watts": 50.0}], "dividers": []})
    c.patch_settings({"session": {"loadTol": 1.0}})
    confirm(c)
    j = through(c, c.run_recipe(seq(c, "Loads", [dict(THD, name="Page's"), dict(THD, load=4.0), dict(THD, name="Back", load=8.0)]), show=False)["id"])
    assert j["state"] == "done" and len(j["runIds"]) == 3, j
    got = [c.run_record(r)["settings"]["session"] for r in j["runIds"]]
    assert [(s["load"], s["loadTol"], s["loadWatts"]) for s in got] == [(8.0, 1.0, 25.0), (4.0, 5.0, 50.0), (8.0, 1.0, 25.0)]
    assert c.settings["session"]["loadTol"] == 1.0


# -- whatever fails as the run ends -----------------------------------------------------------------------------------------------
FAILS = ["_keep_recipe_run", "_settle_once", "_recipe_end_line", "_log", "_withdrawn_words", "_pages_back", "_regraded_on",
         "_mode_of", "patch_settings", "_saved_first", "_as_before_run", "hookup_key_of", "all_changes", "_noise_limit_as", "_driver_from",
         "_start_idle", "_idle_refusal", "_bump"]
# (called in one of the two endings alone: a stop's words, and the hookup and the tone where no stop withdrew it)
ONE_ENDING = {"_withdrawn_words": True, "hookup_key_of": False, "_start_idle": False, "_idle_refusal": False}


@pytest.mark.parametrize("name", FAILS)
@pytest.mark.parametrize("asks", [False, True], ids=["no stop", "a stop"])
def test_whatever_fails_as_the_run_ends_no_step_s_setting_stays_unsaid_and_nothing_plays(c, monkeypatch, name, asks):
    # (the page's tone is the step's, so that Keep playing would start it)
    c.patch_settings({"analyzer": {"idle": "Keep playing"}, "thd": {"round": ST.SCHEMA["thd"]["round"].default, "weight": "None"},
                      "session": {"loadWatts": 0.0}})
    confirm(c)
    before, hit = pages(c), []
    real = Controller.__dict__[name]

    def fails(me, *a, **k):
        j = c.job
        if j is not None and j.state in ("done", "failed", "cancelled") and threading.current_thread() is j.thread:
            hit.append(name)
            raise RuntimeError("made to fail")
        return real.__get__(me, Controller)(*a, **k)              # (as it is reached from the controller: the hookup's key has its project's mark)
    monkeypatch.setattr(Controller, name, fails)
    step = {"meas": "thd", "name": "Tone", "settings": {"thd": {"freq": 440.0, "level": -30.0, "fft": 8192}, "path": {"chan": "Both"}}}
    jid = c.run_recipe(seq(c, "Ends badly", [NOISE, dict(step, ask="Ready?") if asks else step]), show=False)["id"]
    if asks:
        until(lambda: c.job_info(jid)["state"] == "waiting")
        c.continue_job(jid, by="the test")
    assert c.jobs[jid].done.wait(8), "the job never ended"
    c.jobs[jid].thread.join(10)
    assert not c.jobs[jid].thread.is_alive() and not c.lock._is_owned()
    monkeypatch.undo()
    assert moved(before, pages(c)) == {} and c.state()["settingsNotBack"] is None
    # (read before anything else saves: what an app that ends now leaves)
    assert moved(before, pages(c, stored(c))) == {} or "The project file couldn’t be written" in c.error
    assert bool(hit) is (ONE_ENDING.get(name, asks) is asks)
    if hit:
        assert c.idle is None and c.hookup is None
    assert c._before_run is None and not getattr(c, "_quiet_pages", False)
    c.patch_settings({"thd": {"avg": 4}}, person=True)           # changes are taken again
    assert stored(c)["thd"]["avg"] == 4


@pytest.mark.parametrize("name", ["patch_settings", "_pages_back", "_mode_of", "_regraded_on"])
def test_a_fault_in_putting_back_ends_with_the_settings_from_before_the_run_in_the_file_too(c, monkeypatch, name):
    before = pages(c)
    jid = waiting(c, THD, NOISE)
    real = getattr(Controller, name)

    def fails(self, *a, **k):
        if self.job.state not in ("running", "waiting"):
            raise RuntimeError("made to fail")
        return real(self, *a, **k)
    monkeypatch.setattr(Controller, name, fails)
    c.cancel_job(jid)
    assert c.jobs[jid].done.wait(8)
    c.jobs[jid].thread.join(10)
    monkeypatch.undo()
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    assert c.hookup is None and "made to fail" in c.error


def test_an_analyzer_that_fails_as_it_is_connected_again_leaves_the_settings_from_before_the_run(dac, monkeypatch):
    c, before = dac, pages(dac)
    jid = c.run_recipe(seq(c, "DAC noise", [dict(DAC_NOISE, ask="Ready?")]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    monkeypatch.setattr(Controller, "connect", lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("made to fail")))
    through(c, jid)
    c.jobs[jid].thread.join(10)
    monkeypatch.undo()
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    assert c.hookup is None and "made to fail" in c.error
    with pytest.raises(ApiError):
        c.run("noise")                                            # nothing is measured at a rate the page doesn't name


def test_an_analyzer_without_384_khz_connected_after_the_run_leaves_no_setting_that_doesn_t_fit(dac, monkeypatch):
    """The analyzer is lost as the run ends, and the next one has no 384 kHz sample rate."""
    c = dac
    c._384_forced = True
    c.patch_settings({"dac": {"rate": 384000, "capture": 384000, "bandEdge": 90000.0}, "tvf": {"start": 20.0, "stop": 95000.0}})
    confirm(c)

    def gone(ctx):
        from qa403.errors import Unplugged
        c._384_forced = False
        raise Unplugged("gone")
    monkeypatch.setitem(E.ACQUIRE, "noise", gone)
    rid = seq(c, "DAC noise", [dict(DAC_NOISE, settings={"dac": dict(DAC_NOISE["settings"]["dac"], capture=192000, bandEdge=20000.0)})])
    through(c, c.run_recipe(rid, show=False)["id"])
    assert stored(c)["dac"]["capture"] == 384000
    c.connect()
    ST.check_consistency(c.settings)
    assert c.settings["dac"]["capture"] == 192000 and c.settings["tvf"]["stop"] < 0.45 * 192000 and c._384_wanted is None
    assert any("Stop frequency" in e["text"] and "95000 Hz" in e["text"] for e in c.session.data["log"])
    c.patch_settings({"dac": {"level": -8.0}}, person=True)


@pytest.mark.parametrize("offered", [True, False])
def test_a_fault_as_the_run_ends_leaves_384_khz_where_it_is_offered(tmp_path, monkeypatch, offered):
    c = device(tmp_path)
    c._384_forced = True
    c.patch_settings({"dac": {"capture": 384000, "bandEdge": 90000.0}})
    confirm(c)
    jid = waiting(c, dict(THD, settings=dict(THD["settings"], dac={"capture": 192000, "bandEdge": 20000.0})), NOISE)
    c._384_forced = offered
    monkeypatch.setattr(Controller, "_pages_back", lambda self, job: (_ for _ in ()).throw(RuntimeError("made to fail")))
    through(c, jid)
    want = (384000, 90000.0) if offered else (192000, 0.45 * 192000)
    assert (c.settings["dac"]["capture"], c.settings["dac"]["bandEdge"]) == pytest.approx(want)
    assert "Every page has the settings it had before the run" in c.error
    c.shutdown()


def test_a_fault_as_the_run_ends_whose_settings_can_t_be_saved_says_so(c, monkeypatch):
    before, jid = pages(c), waiting(c, THD, NOISE)
    real = type(c.session).save

    def save(self, *a, **k):
        if c.jobs[jid].state == "cancelled":
            raise OSError(28, "No space left on device")
        return real(self, *a, **k)
    monkeypatch.setattr(type(c.session), "save", save)
    monkeypatch.setattr(Controller, "_pages_back", lambda self, job: (_ for _ in ()).throw(RuntimeError("made to fail")))
    c.cancel_job(jid)
    c.wait_job(jid, 60)
    assert moved(before, pages(c)) == {} and "Every page has the settings it had before the run" in c.error
    assert "The project file couldn’t be written" in c.error and "It still has what was last saved." in c.error
    monkeypatch.undo()


# -- a DAC sequence refused as it starts --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["the connection", "the job", "the thread"])
def test_a_dac_sequence_that_fails_as_it_starts_leaves_the_rate_from_before_it(dac, monkeypatch, how):
    c, before, seen = dac, pages(dac), []
    rid = seq(c, "DAC noise", [DAC_NOISE])
    if how == "the connection":
        from qa403.errors import AnalyzerNotFound

        def none():
            seen.append(stored(c)["analyzer"]["rate"])           # what the file holds should the app end here
            raise AnalyzerNotFound("No QA403 found")
        c.fake_factory = none
    elif how == "the job":
        def no(self):
            seen.append(stored(c)["analyzer"]["rate"])
            raise RuntimeError("made to fail")
        monkeypatch.setattr(Controller, "_next_job_id", no)
    else:
        real = threading.Thread.start

        def start(self):
            if self.name == "qa403-app-job":
                seen.append(stored(c)["analyzer"]["rate"])
                raise RuntimeError("can't start new thread")
            return real(self)
        monkeypatch.setattr(threading.Thread, "start", start)
    with pytest.raises((ApiError, RuntimeError)):
        c.run_recipe(rid, show=False)
    monkeypatch.undo()
    assert seen and set(seen) == {48000}
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    assert c.qa is None or not c.qa.connected or c.qa.sample_rate == 48000
    assert c._recipe_running() is None and c._before_run is None
    c.fake_factory = None
    c.connect()
    c.patch_settings({"thd": {"avg": 8}}, person=True)
    assert stored(c)["thd"]["avg"] == 8


# -- the noise limit is judged only as what it was set as ------------------------------------------------------------------------------
WHY_LEVEL = "The project’s limit is for noise level, not for SNR."
WHY_SNR = "The project’s limit is for SNR, not for noise level."


@pytest.mark.parametrize("page", [SNR, "Level"])
def test_a_noise_limit_a_step_leaves_is_judged_only_as_what_it_was_set_as(c, page):
    other, limit, why = ("Level", -100.0, WHY_LEVEL) if page == SNR else (SNR, 30.0, WHY_SNR)
    c.patch_settings({"noise": {"grade": page}})
    confirm(c)
    j = through(c, c.run_recipe(seq(c, "Its own limit", [dict(NOISE, limit=limit, settings={"noise": {"fft": 8192, "grade": other}})]), show=False)["id"])
    assert c.run_record(j["runIds"][0])["verdict"]["limit"] == limit                # the step was judged by it
    assert c.settings["noise"]["grade"] == page and c.settings["limits"]["noise"] == limit
    assert stored(c)["limits"]["noise"] == limit
    # a run on the page, analysed again and regraded: no verdict, and why
    b = c.wait_job(c.run("noise")["id"], 60)["runIds"][0]
    rec = c.run_record(b)
    assert rec["verdict"] is None and rec["settings"]["limits"]["noise"] is None and rec["settings"]["limits"]["on"] is True
    for r in (c.results("noise"), c.set_analysis("noise", "as measured", regrade=True, run=b), c.set_analysis("noise", "analysed again")):
        assert r["runId"] == b and r["verdict"] is None and " ".join(r["ungraded"].values()) == why, r["analysis"]
        assert r["present"]["grade"]["state"] == "ungraded" and r["present"]["grade"]["why"] == why
    assert "Not judged" in c.run_csv(b) and why in c.run_csv(b)
    listed = {x["id"]: x["verdict"] for x in c.runs()}            # Run history: the step's run has one, this one none
    assert listed[b] is None and listed[j["runIds"][0]] in (True, False)
    # the sequence's own run, analysed again on the page
    assert c.settings["limits"]["noise"] == limit
    # set again by hand, as the page grades: judged
    c.patch_settings({"limits": {"noise": 20.0 if page == SNR else -90.0}}, person=True)
    r = c.set_analysis("noise", "analysed again")
    assert r["verdict"] is not None and r["verdict"]["atLeast"] is (page == SNR) and not r.get("ungraded")


def test_the_same_after_a_switch_of_the_metric_by_hand_and_back(c):
    c.patch_settings({"limits": {"on": True, "noise": -60.0}})
    confirm(c)
    a = c.wait_job(c.run("noise")["id"], 60)["runIds"][0]
    assert c.results("noise")["verdict"]["pass"] is True
    c.patch_settings({"noise": {"grade": SNR}}, person=True)
    r = c.set_analysis("noise", "analysed again")
    assert r["verdict"] is None and r["ungraded"] == {"L": WHY_LEVEL}
    c.patch_settings({"noise": {"grade": "Level"}}, person=True)
    r = c.set_analysis("noise", "analysed again")
    assert r["runId"] == a and r["verdict"]["pass"] is True and r["verdict"]["limit"] == -60.0


def test_a_limit_on_another_reading_still_judges_the_noise_page(c):
    c.patch_settings({"limits": {"on": True, "noise": -60.0}})
    confirm(c)
    c.wait_job(c.run("noise")["id"], 60)
    row = next(x for x in LMT.offered_places("noise", c.results("noise")["results"]) if x)
    c.set_limit_rules([dict(row, meas="noise", max=1e6)])
    c.patch_settings({"noise": {"grade": SNR}}, person=True)
    v = c.set_analysis("noise", "analysed again")["verdict"]
    assert v["pass"] is True and v["limit"] is None and v["own"] is None and len(v["more"]) == 1


def test_a_limit_can_t_be_typed_as_what_a_step_shows_it_as(c):
    """The step has turned the page to the SNR: what would be typed there is an SNR, on a page graded by the level."""
    jid = waiting(c, dict(NOISE, settings={"noise": {"fft": 8192, "grade": SNR}}), THD)
    assert c.settings["noise"]["grade"] == SNR
    refused(c, lambda: c.patch_settings({"limits": {"noise": 70.0, "on": True}}, person=True), group="limits", key="noise")
    through(c, jid)


@pytest.mark.parametrize("who", ["by hand", "a step", "Undo"])
def test_the_limit_and_what_it_was_set_as_are_written_in_one_save(c, monkeypatch, who):
    c.patch_settings({"noise": {"grade": SNR}, "limits": {"noise": 60.0}})
    c.patch_settings({"noise": {"grade": "Level"}, "limits": {"noise": -90.0}})
    seen, real = [], type(c.session).save

    def save(self, *a, **k):
        out = real(self, *a, **k)
        d = json.loads((Path(self.path) / self.file).read_text(encoding="utf-8"))
        seen.append((d["settings"]["limits"]["noise"], d["noiseLimitAs"]["limit"], d["noiseLimitAs"]["level"]))
        return out
    monkeypatch.setattr(type(c.session), "save", save)
    if who == "by hand":
        c.patch_settings({"noise": {"grade": SNR}, "limits": {"noise": 60.0}}, person=True)
        want = (60.0, 60.0, False)
    elif who == "Undo":
        c.undo()
        want = (60.0, 60.0, False)
    else:
        confirm(c)
        through(c, c.run_recipe(seq(c, "Its limit", [dict(NOISE, limit=50.0, settings={"noise": {"fft": 8192, "grade": SNR}})]), show=False)["id"])
        want = (50.0, 50.0, False)
    assert set(seen) <= {(-90.0, -90.0, True), want} and seen[-1] == want


def test_settings_saved_for_another_project_say_what_their_noise_limit_was_set_as(c, tmp_path):
    """An exported file, a template and a preset: none makes a limit in dBV an SNR limit."""
    c.patch_settings({"limits": {"on": True, "noise": -95.0}})
    c.patch_settings({"noise": {"grade": SNR}})
    file = c.export_setup(str(tmp_path / "s.json"))["path"]
    c.save_template("T")
    c.save_preset("noise", "P")
    assert c.presets("noise")[0]["limit"] is None
    c.patch_settings({"noise": {"grade": "Level"}, "limits": {"noise": -80.0}})
    for use in (lambda: c.import_setup(file), lambda: c.apply_template("T")):
        c.patch_settings({"noise": {"grade": "Level"}, "limits": {"noise": -80.0}})
        use()
        assert c.settings["noise"]["grade"] == SNR and c.session.data["noiseLimitAs"] == {"limit": -95.0, "level": True}


def test_the_window_shows_the_limit_as_what_it_was_set_as_and_why_nothing_is_judged(c, tmp_path):
    from test_changed_column_window import text
    from test_window_js import window_js
    c.patch_settings({"noise": {"grade": SNR}})
    confirm(c)
    through(c, c.run_recipe(seq(c, "Its limit", [dict(NOISE, limit=-100.0, settings={"noise": {"fft": 8192, "grade": "Level"}})]), show=False)["id"])
    c.wait_job(c.run("noise")["id"], 60)
    schema = _schema(c)
    look = "QA.S.server.view.page = 'noise'; return { lim: QA.pages.moreLimits('noise') };"
    said = text(window_js(tmp_path, look, c.state(), schema, {"noise": c.results("noise")})["lim"]).replace(" ", " ")
    assert "Noise limit −100.0 dBV" in said and "does not apply here, because this page judges SNR. Enter an SNR limit to judge runs." in said
    assert "SNR limit −100" not in said and "PASS" not in said and "FAIL" not in said


def test_a_preset_s_limit_applied_through_a_step_stays_what_the_preset_was_saved_for(c):
    """A −100 dBV preset, in a step that grades by the SNR: no SNR limit of −100 dB, which every run passes."""
    c.patch_settings({"limits": {"on": True, "noise": -100.0}})
    c.save_preset("noise", "Quiet")
    for project in (-90.0, -100.0):
        for page in ("Level", SNR):
            c.patch_settings({"noise": {"grade": SNR}, "limits": {"noise": 50.0}})
            c.patch_settings({"noise": {"grade": page}, "limits": {"noise": project}})
            confirm(c)
            rid = older_sequence.put(c, {"format": "timbrescope-recipe", "version": 1, "name": f"P{project}{page[0]}", "steps": [
                {"meas": "noise", "name": "N", "preset": "Quiet", "settings": {"noise": {"grade": SNR, "fft": 8192}}}]})
            j = through(c, c.run_recipe(rid, show=False)["id"])
            rec = c.run_record(j["runIds"][0])
            assert rec["settings"]["noise"]["grade"] == SNR and rec["verdict"] is None, j
            assert (rec["settings"]["limits"]["noise"], rec["settings"]["limits"]["noiseFor"]) == (None, "noise level")
            assert c.session.data["noiseLimitAs"] == {"limit": -100.0, "level": True}


def test_a_step_whose_metric_the_limit_is_not_for_saves_none_and_the_reason(c):
    c.patch_settings({"limits": {"on": True, "noise": -60.0}})
    confirm(c)
    j = through(c, c.run_recipe(seq(c, "By SNR", [dict(NOISE, settings={"noise": {"fft": 8192, "grade": SNR}})]), show=False)["id"])
    rec = c.run_record(j["runIds"][0])
    assert rec["verdict"] is None and (rec["settings"]["limits"]["noise"], rec["settings"]["limits"]["noiseFor"]) == (None, "noise level")
    assert j["results"][0]["notJudged"] == {"L": WHY_LEVEL}
    assert WHY_LEVEL in c.run_csv(rec["id"]) and c.results("noise")["ungraded"] == {"L": WHY_LEVEL}


def _snr_run_over_a_level_page(c):
    c.patch_settings({"noise": {"grade": SNR}, "limits": {"on": True, "noise": 20.0}})
    confirm(c)
    rid = c.wait_job(c.run("noise")["id"], 60)["runIds"][0]
    assert c.set_analysis("noise", "as measured", regrade=True, run=rid)["verdict"]["atLeast"] is True
    return rid


def test_the_report_and_the_csv_give_the_verdict_the_page_gives_and_never_misread_the_limit(c, tmp_path):
    from app import report as RPT
    rid = _snr_run_over_a_level_page(c)
    c.patch_settings({"noise": {"grade": "Level"}, "limits": {"noise": -100.0}})
    with c.lock:                                                  # (regraded as the page was put back, as a run's end leaves it)
        c._set_mode("noise", "as measured")
        c._regrade_run["noise"] = rid
    page = c.results("noise")
    assert page["gradedNow"] is False and page["verdict"]["limit"] == 20.0        # its saved verdict: the page regrades it no more
    csv = c.run_csv(rid)
    assert "saved with the run" in csv and "today" not in csv.lower()
    with c.lock:
        rec = c.run_record(rid)
        assert RPT._as_now(c, [rec], None) == [] and rec["_shown"]["regraded"] is False
    # asked of the one rule outright: an SNR against −100 dBV is not judged, in any of them
    assert LMT.grade("noise", rec["results"], c._limits_now()) is None and LMT.ungraded("noise", rec["results"], c._limits_now()) == {"L": WHY_LEVEL}


@pytest.mark.parametrize("how", ["pending", "failed"])
def test_a_verdict_shown_while_a_recalculation_is_pending_or_has_failed_is_of_the_figures_shown(c, monkeypatch, how):
    rid = _snr_run_over_a_level_page(c)
    c.set_analysis("noise", "analysed again")
    assert c.results("noise")["verdict"]["atLeast"] is True
    hold, real = threading.Event(), E.ANALYSE["noise"]

    def analyse(raw, s):
        if how == "failed":
            raise RuntimeError("made to fail")
        hold.wait(30)
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, "noise", analyse)
    c.patch_settings({"noise": {"grade": "Level"}, "limits": {"noise": -100.0}})
    if how == "failed":
        until(lambda: c.results("noise", wait=False).get("readFailed"))
    r = c.results("noise", wait=False)
    assert r["results"]["grade"] == SNR and r["verdict"] is None and r["ungraded"] == {"L": WHY_LEVEL}
    hold.set()
    monkeypatch.undo()
    r = c.set_analysis("noise", "analysed again")
    assert r["runId"] == rid and r["results"]["grade"] == "Level" and r["verdict"]["atLeast"] is False


def test_a_saved_run_worked_out_again_by_the_other_metric_is_not_judged_by_its_own_limit(c):
    from app import reanalyse as RA
    rid = _snr_run_over_a_level_page(c)
    rec, raw = c.run_record(rid), c.session.raw(rid)
    assert RA.analyse_capture(raw, rec)["verdict"]["limit"] == 20.0
    out = RA.analyse_capture(raw, rec, changes={"noise": {"grade": "Level"}})
    assert out["verdict"] is None and (out["settings"]["limits"]["noise"], out["settings"]["limits"]["noiseFor"]) == (None, "SNR")
    out = RA.analyse_capture(raw, rec, changes={"noise": {"grade": "Level"}, "limits": {"noise": -60.0}})
    assert out["verdict"]["limit"] == -60.0 and "noiseFor" not in out["settings"]["limits"]


def test_one_function_decides_what_a_noise_limit_judges():
    lim = {"on": True, "noise": -100.0, "thd": -60.0}
    assert LMT.judging(lim, SNR) is lim                           # (nothing said of it: a saved run's own, by its own metric)
    assert LMT.judging(dict(lim, noiseAs="noise level"), "Level") == lim
    assert LMT.judging(dict(lim, noiseAs="noise level"), SNR) == dict(lim, noise=None, noiseFor="noise level")
    assert LMT.judging(dict(lim, noiseAs="SNR"), "Level") == dict(lim, noise=None, noiseFor="SNR")
    assert LMT.judging(dict(lim, noise=None, noiseFor="SNR"), SNR) == dict(lim, noise=None)


# -- the person's work during a run ----------------------------------------------------------------------------------------------------
def _regraded(c):
    """Level & distortion's run on show regraded against today's limits: its id."""
    c.patch_settings({"limits": {"on": True, "thd": -10.0}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    c.patch_settings({"limits": {"thd": -199.0}})
    assert c.set_analysis("thd", "as measured", regrade=True, run=rid)["gradedNow"] is True
    return rid


def test_the_verdict_chosen_during_a_run_stays_chosen(c, monkeypatch):
    rid = _regraded(c)
    monkeypatch.setitem(E.ACQUIRE, "thd", lambda ctx: (_ for _ in ()).throw(E.MeasureError("not today")))
    jid = waiting(c, dict(THD, limit=None, settings={"thd": {"weight": "C", "fft": 8192}}), NOISE)
    c.set_analysis("thd", "as measured", regrade=False, run=rid)
    through(c, jid)
    r = c.results("thd")
    assert (r["runId"], r["analysis"], r["gradedNow"]) == (rid, "as measured", False) and r["verdict"]["pass"] is True


def test_a_page_a_step_turned_to_analysed_again_is_turned_back_with_nothing_else_to_put_back(c, monkeypatch):
    """The person sets every setting the step changed back by hand before the run ends."""
    rid = _regraded(c)
    monkeypatch.setitem(E.ACQUIRE, "thd", lambda ctx: (_ for _ in ()).throw(E.MeasureError("not today")))
    before = pages(c)
    jid = waiting(c, dict(THD, limit=None, settings={"thd": {"weight": "C", "fft": 8192}}), dict(THD, limit=None))
    assert c.results("thd", wait=False)["analysis"] == "analysed again" or c.analysis_mode["thd"] == "analysed again"
    with c.lock:                                                  # (as if every step had set what the page has)
        c.settings = dict(c.settings, **copy.deepcopy(before))
    c.cancel_job(jid)
    c.wait_job(jid, 60)
    r = c.results("thd")
    assert (r["runId"], r["analysis"], r["gradedNow"]) == (rid, "as measured", True)


def test_analysed_again_chosen_during_a_run_stays_with_the_page_s_own_settings(c, monkeypatch):
    rid = _regraded(c)
    monkeypatch.setitem(E.ACQUIRE, "thd", lambda ctx: (_ for _ in ()).throw(E.MeasureError("not today")))
    jid = waiting(c, dict(THD, limit=None, settings={"thd": {"weight": "C", "fft": 8192}}), NOISE)
    c.set_analysis("thd", "analysed again")
    through(c, jid)
    r = c.results("thd")
    assert (r["runId"], r["analysis"]) == (rid, "analysed again") and r["results"]["weighting"] == "A"


def test_settings_handed_out_during_a_run_are_the_project_s_never_a_step_s(c, tmp_path):
    before = pages(c)
    jid = waiting(c, THD, NOISE)
    c.patch_settings({"session": {"notes": "Noted meanwhile"}}, person=True)
    c.save_template("During")
    for s in (c.setup()["settings"], c.store.templates()["During"]["settings"]):
        assert (s["thd"]["freq"], s["thd"]["level"], s["noise"]["fft"]) == (440.0, -30.0, 16384)
        assert s.get("session", {}).get("notes", "Noted meanwhile") == "Noted meanwhile"      # (a file holds no labels of the project)
        assert s["limits"] == c.settings["limits"]
    refused(c, lambda: c.save_preset("thd", "As it is"))         # (a page preset would hold a step's)
    c.cancel_job(jid)
    c.wait_job(jid, 60)
    assert moved(before, pages(c)) == {"session.notes": (before["session"]["notes"], "Noted meanwhile")}


# -- the saved records -------------------------------------------------------------------------------------------------------------
# "Byte for byte" is after this much is made alike, and no more: every number is rounded to nine figures (the last bits of a
# double differ from one processor to another), and the keys of a date, a time taken and a version are left out (created,
# createdUtc, started, finished, at, when; tookS, seconds; appVersion, version, build). Everything else is digested as saved.
def plain(v):
    """A saved record less its dates, times taken and versions, its figures at nine figures."""
    if isinstance(v, dict):
        # (Player conversion, a setting that 0.58.1 did not have: left out of the DAC's settings at its default alone)
        # (and Loop inversion likewise, out of Frequency response's)
        new = {"dac": ("conversion", "None"), "fr": ("loopInversion", "auto")}
        v = {k: ({a: b for a, b in x.items() if (a, b) != new[k]} if k in new and isinstance(x, dict) else x) for k, x in v.items()
             # (and Impulse & step response's settings, a page that 0.58.1 did not have, at their defaults alone)
             if not (k == "impulse" and x == ST.defaults()["impulse"])}
        # (the count of recordings that lost frames, which it did not keep: left out where there was none)
        v = {k: x for k, x in v.items() if (k, x) != ("acquisitions", {"repeated": 0, "withLosses": 0})}
        return {k: plain(x) for k, x in v.items() if k not in ("created", "createdUtc", "started", "finished", "at", "appVersion", "version", "build", "when", "tookS", "seconds")}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return float(f"{v:.9g}") if isinstance(v, float) else v


def records(folder):
    """What a sequence of a load, a wiring, a limit, a nested sweep and a step that can't run saves, on pages away from the
    defaults: each run's record and the sequence's own, digested ({name: digest})."""
    c = device(folder)
    c.patch_settings(PAGE)
    confirm(c)
    rid = seq(c, "Records", [dict(THD, load=4.0), dict(NOISE, limit=-60.0),
                             {"meas": "tvf", "name": "Two levels", "settings": {"tvf": {"drive": "Generator", "level": -20.0, "nest": "-30", "pts": "1", "start": 1000.0, "stop": 2000.0}}},
                             {"meas": "thd", "name": "Too much", "settings": {"thd": {"drive": "Output volts", "outV": 13.5, "fft": 8192}}},
                             {"meas": "fr", "name": "Left alone", "settings": {"fr": {"len": 65536, "level": -20.0}, "path": {"chan": "Left"}}}])
    j = through(c, c.run_recipe(rid, show=False)["id"])
    out = {"state": j["state"], "steps": [s.get("status") for s in j["recipe"]["steps"]]}
    for r in j["runIds"]:
        out[r] = hashlib.sha256(json.dumps(plain(c.run_record(r)), sort_keys=True, default=str).encode()).hexdigest()
    kept = [x for x in c.recipe_runs() if x["job"] == j["id"]]
    out["sequence"] = hashlib.sha256(json.dumps(plain(kept), sort_keys=True, default=str).encode()).hexdigest()
    out["limits"] = c.settings["limits"]
    c.shutdown()
    return out


def test_what_a_run_saves_is_what_0_58_1_saved(tmp_path):
    """The fixture: this file's records(), run with 0.58.1's code (cb2b2e11)."""
    assert records(tmp_path) == json.loads(FIX.read_text(encoding="utf-8"))


# == the closing read's points ====================================================================================================
# -- every request that writes is refused while a sequence runs, but a short list -----------------------------------------------------
# (what is still answered then, by the name of its route: a route added later is refused unless it is added here and to the server's list)
ANSWERED = {
    "Stop, Outputs off, quitting": ["post_job_cancel", "post_outputs_off", "post_live_stop", "post_hookup_revoke", "post_quit", "post_quit_answer"],
    "the run's own prompts": ["post_job_continue", "post_job_abort_step", "post_job_skip_rest", "post_hookup_confirm"],
    "by the setting (_held_in_recipe)": ["patch_settings", "patch_project"],
    "the verdict that a page shows": ["post_results_analysis"],
    "the labels of a run": ["put_run_name", "put_run_note", "put_run_annotations"],
    "what the window shows": ["put_view", "put_overlays", "put_reference", "patch_prefs", "post_alerts_clear", "post_window",
                              "post_window_front", "post_dialog", "post_reveal", "post_selftest", "post_selftest_reads"],
    "what only returns data": ["post_recipe_check", "post_recipe_load_preset", "post_recipe_import", "post_dac_signal", "post_run_analyse", "post_runs_import"],
}
# (of those, the ones answered only while they write nothing, with a body that would write)
IF_IT_ONLY_READS = {"post_recipe_import": {"path": "/x.json"}, "post_run_analyse": {"keep": True}, "post_runs_import": {"path": "/x.zip"}}


@pytest.fixture
def api(c, tmp_path):
    from app.client import Client
    from app.server import AppServer
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    client = Client(api_file=tmp_path / "api.json")
    yield lambda method, path, body=None: client.request(method, "/api/v1/" + path, body)
    srv.stop()


RUN_WORDS = "A test sequence is running. Another run can start when it has ended."
EXPORT_WORDS = "A test sequence is running. You can export when it has ended."
OTHER_WORDS = "A test sequence is running. This can be done when it has ended."


def held(ask, *a, words=HELD):
    """The request is answered 409 busy in the words."""
    from app.client import ClientError
    with pytest.raises(ClientError) as e:
        ask(*a)
    assert (e.value.status, e.value.code) == (409, "busy") and words in str(e.value), (a, str(e.value))


def test_every_route_that_writes_is_refused_during_a_sequence_but_the_list(c, api):
    from app.server import HELD_AS, ROUTES
    from test_api_audit import _route_sample
    says = {"settings": HELD, "run": RUN_WORDS, "export": EXPORT_WORDS, "other": OTHER_WORDS}
    free = {n for names in ANSWERED.values() for n in names}
    writes = {n: (m, _route_sample(p)[len("/api/v1/"):]) for m, p, n, _ in ROUTES if m != "GET"}
    assert free <= set(writes) and len(set(writes) - free) > 60 and set(HELD_AS) <= set(writes)
    assert {n for n in writes if "export" in n or n in ("post_report", "post_tvf_testfile", "post_dac_testfiles", "post_compare_save", "post_run_audio",
                                                       "post_run_residual", "post_diagnostics_bundle")} == {n for n, k in HELD_AS.items() if k == "export"}
    c.save_preset("thd", "a-name", {"freq": 700.0})
    c.save_template("a-name")
    c.set_parts({"loads": [{"ohms": 4.0, "watts": 1.0}], "dividers": []})
    first = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    jid = waiting(c, THD, NOISE)
    had = copy.deepcopy((c.settings, stored(c), c.store.presets(), c.store.parts(), c.store.templates(), [r["id"] for r in c.runs()], c.hookup))
    for name in sorted(set(writes) - free):
        held(api, *writes[name], words=says[HELD_AS.get(name, "other")])
    for name, body in IF_IT_ONLY_READS.items():
        held(api, *writes[name], body, words=OTHER_WORDS)
    assert (c.settings, stored(c), c.store.presets(), c.store.parts(), c.store.templates(), [r["id"] for r in c.runs()], c.hookup) == had
    # on the list, each is answered by its own rules, never in those words
    for name in ("post_run_analyse", "put_run_note", "put_overlays", "post_recipe_check", "post_dac_signal", "post_results_analysis", "post_alerts_clear"):
        m, path = writes[name]
        try:
            api(m, path, {"mode": "as measured"} if name == "post_results_analysis" else {})
        except Exception as e:                                    # noqa: BLE001
            assert "A test sequence is running" not in str(e), name
    assert first and through(c, jid)["state"] == "done"


def test_the_list_of_the_server_is_the_one_written_here():
    from app.server import WHILE_A_SEQUENCE_RUNS
    assert set(WHILE_A_SEQUENCE_RUNS) == {n for names in ANSWERED.values() for n in names}
    assert {n for n, only in WHILE_A_SEQUENCE_RUNS.items() if only is not None} == set(IF_IT_ONLY_READS)


def test_what_a_step_that_waits_still_reads_can_t_be_changed_under_it(c, api):
    """The preset it names, the rating of the load it asks for, the weighting it reads by."""
    c.save_preset("thd", "Loud", {"freq": 1000.0, "level": -20.0, "fft": 8192})
    c.set_parts({"loads": [{"ohms": 4.0, "watts": 1.0}], "dividers": []})
    c.set_user_weighting("Mine", [[20.0, -3.0], [1000.0, 0.0], [20000.0, -1.0]])
    rid = older_sequence.put(c, {"format": "timbrescope-recipe", "version": 1, "name": "Waits", "steps": [
        dict(NOISE, name="First"), {"meas": "thd", "name": "By preset", "preset": "Loud", "load": 4.0}]})
    jid = c.run_recipe(rid, show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    held(api, "PUT", "presets/thd", {"name": "Loud", "settings": {"freq": 10000.0}})
    held(api, "DELETE", "presets/thd/Loud")
    held(api, "PUT", "parts", {"loads": [], "dividers": []})
    held(api, "PUT", "weighting", {"name": "Louder", "points": [[20.0, 0.0], [20000.0, 20.0]]})
    held(api, "PUT", "weighting", {"points": None})
    j = through(c, jid)
    assert j["state"] == "done" and len(j["runIds"]) == 2, j
    s = c.run_record(j["runIds"][1])["settings"]
    assert (s["thd"]["freq"], s["session"]["load"], s["session"]["loadWatts"], s["userWeighting"]["name"]) == (1000.0, 4.0, 1.0, "Mine")
    assert api("PUT", "parts", {"loads": [], "dividers": []})["loads"] == []          # taken once it has ended


def test_the_dac_check_s_records_can_t_be_changed_under_a_sequence(dac, tmp_path):
    from app.client import Client
    from app.server import AppServer
    c = dac
    check = [r["id"] for r in c.runs() if r["meas"] == "dac"][-1]
    level = c._dac_last(c.settings)
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    try:
        client = Client(api_file=tmp_path / "api.json")
        ask = lambda m, p, b=None: client.request(m, "/api/v1/" + p, b)      # noqa: E731
        jid = c.run_recipe(seq(c, "DAC noise", [dict(DAC_NOISE, ask="Ready?")]), show=False)["id"]
        until(lambda: c.job_info(jid)["state"] == "waiting")
        held(ask, "DELETE", f"runs/{check}", words=OTHER_WORDS)
        held(ask, "POST", "runs/import", {"path": "/x.zip"}, words=OTHER_WORDS)
        held(ask, "POST", f"trash/{check}/restore", words=OTHER_WORDS)
        held(ask, "POST", f"runs/{check}/analyse", {"keep": True}, words=OTHER_WORDS)
        assert through(c, jid)["state"] == "done"
        assert check in [r["id"] for r in c.runs()] and c._dac_last(c.settings) == level
    finally:
        srv.stop()


def test_a_write_that_passed_the_door_as_the_run_was_accepted_is_refused_where_it_writes(c, tmp_path):
    """What a waiting step reads is held under the same lock as the run's acceptance, for a request that was let in before it."""
    c.save_preset("thd", "Mine", {"freq": 700.0})
    a = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    file = str(tmp_path / "x.zip")
    c.export_runs([a], file)
    jid = waiting(c, THD, NOISE)
    for ask in (lambda: c.save_preset("thd", "Mine", {"freq": 900.0}), lambda: c.delete_preset("thd", "Mine"), lambda: c.set_parts({"loads": []}),
                lambda: c.set_user_weighting("Mine", [[20.0, 0.0], [20000.0, 0.0]]), lambda: c.set_fr_calibration(a), c.clear_fr_calibration,
                lambda: c.set_fr_curve("Mine", [[20.0, 0.0], [20000.0, 0.0]]), lambda: c.set_speaker(None)):
        refused(c, ask)
    for ask in (lambda: c.delete_run(a), lambda: c.restore_run(a), lambda: c.import_runs(file)):
        busy(ask, OTHER_WORDS)
    through(c, jid)
    c.save_preset("thd", "Mine", {"freq": 900.0})


def test_a_run_answered_over_the_api_completes_with_every_kind_of_step(c, api):
    """A load, a wiring, a question, an instruction, a limit of its own, a nested sweep, a preset, a rest, a level found at the output."""
    c.save_preset("noise", "Quiet", {"fft": 8192})
    before = pages(c)
    rid = older_sequence.put(c, {"format": "timbrescope-recipe", "version": 1, "name": "Every kind", "steps": [
        dict(THD, load=4.0), dict(NOISE, preset="Quiet", settings={}, note="Mains volts"), {"meas": "rest", "name": "Rest", "seconds": 5},
        {"meas": "tvf", "name": "Two levels", "settings": {"tvf": {"drive": "Generator", "level": -20.0, "nest": "-30", "pts": "1", "start": 1000.0, "stop": 2000.0}}},
        {"meas": "thd", "name": "At the output", "settings": {"thd": {"drive": "Output volts", "outV": 1.0, "fft": 8192}}},
        {"meas": "fr", "name": "One side", "ask": "Ready?", "settings": {"fr": {"len": 65536, "level": -20.0}, "path": {"chan": "Left"}}}]})
    jid = api("POST", f"recipes/{rid}/run", {"show": False})["id"]
    end = time.monotonic() + 120
    while True:
        j = api("GET", f"jobs/{jid}/wait")
        if j["state"] != "waiting":
            break
        assert time.monotonic() < end, j
        needs = j["prompt"].get("needs") or ""
        api("POST", f"jobs/{jid}/continue", {"prompt": j["prompt"]["n"], "by": "the test", **({"answer": "230"} if "answer" in needs else {})})
    assert j["state"] == "done" and {s.get("status") for s in j["recipe"]["steps"]} <= {"passed", "measured", "rested"}, [s.get("status") for s in j["recipe"]["steps"]]
    assert moved(before, pages(c)) == {}


# -- where the sequence meets the projects: the snapshot is never put into another one -------------------------------------------------------
def test_a_project_asked_for_as_a_run_ends_waits_for_the_pages_and_takes_nothing_of_the_run(c, api, monkeypatch):
    before, first = pages(c), c.session.path
    for ask in (("POST", "projects", {"name": "Next"}), ("POST", "projects/open", {"path": str(first)}), ("POST", "project/close", {}), ("DELETE", "project", {"confirm": "A line stage"})):
        jid = waiting(c, THD, NOISE)
        held(api, *ask, words=OTHER_WORDS)
        through(c, jid)
        confirm(c)                                                # (a run that stopped to ask ends with the hookup withdrawn)
    got, real = [], Controller._pages_back

    def back(self, job):
        t = threading.Thread(target=lambda: got.append(c.new_project("Next")))
        t.start()
        time.sleep(0.2)
        assert t.is_alive() and self.session.path == first        # (it waits: the pages are being put back)
        real(self, job)
        got.append(t)
    monkeypatch.setattr(Controller, "_pages_back", back)
    jid = c.run_recipe(seq(c, "Ends", [THD]), show=False)["id"]
    c.jobs[jid].thread.join(60)
    next(x for x in got if isinstance(x, threading.Thread)).join(30)
    monkeypatch.undo()
    assert c.session.path != first and c._before_run is None
    assert moved(before, pages(c, stored(c, first))) == {}
    fresh = ST.defaults()
    for s in (c.settings, stored(c)):
        assert (s["thd"], s["noise"]["fft"], s["session"]["notes"]) == (fresh["thd"], fresh["noise"]["fft"], "")


# -- a fault as the run ends: the file is written only with the snapshot in force -------------------------------------------------------------
def test_where_holding_384_khz_fails_twice_the_file_keeps_the_settings_from_before_the_run(c, monkeypatch):
    before, where = pages(c), c.session.path
    jid = waiting(c, THD, NOISE)

    def no(*a, **k):
        raise RuntimeError("made to fail")
    monkeypatch.setattr(Controller, "_held_384", no)
    c.cancel_job(jid)
    assert c.jobs[jid].done.wait(8)
    c.jobs[jid].thread.join(10)
    monkeypatch.undo()
    assert c.settings["thd"]["freq"] == 2000.0 and c.hookup is None and c.idle is None
    assert moved(before, pages(c, stored(c))) == {}
    said = "The settings from before the sequence could not be put back: made to fail."
    assert said in c.state()["settingsNotBack"]["text"] and any(said in e["text"] for e in c.session.data["log"])
    # (whatever is saved meanwhile)
    c.set_run_name(c.runs()[0]["id"], "Named")
    assert moved(before, pages(c, stored(c))) == {}
    # a new project has none of it, and the project opened again has the settings from before the run
    c.new_project("Another")
    assert c._before_run is None and c.settings["thd"] == ST.defaults()["thd"]
    c.open_project(where)
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    c.patch_settings({"thd": {"avg": 8}}, person=True)
    assert stored(c)["thd"]["avg"] == 8


# -- a field that the run did not save stays so through a recalculation -------------------------------------------------------------------------
def _without(c, rid, *keys):
    p = Path(c.session.path) / "runs" / f"{rid}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    for g, k in keys:
        del rec["settings"][g][k]
    p.write_text(json.dumps(rec), encoding="utf-8")


def test_a_recalculation_that_is_saved_says_of_no_field_that_the_run_saved_it(c):
    from app import reanalyse as RA
    rid = _page_then(c, load=16.0, loadWatts=100.0)
    _without(c, rid, ("session", "loadWatts"), ("thd", "wave"), ("noise", "grade"))
    out = RA.for_app(c, rid, {"keep": True, "settings": {"thd": {"win": "Hann"}}})
    rec = c.run_record(out["keptAs"])
    s = rec["settings"]
    assert "loadWatts" not in s["session"] and "wave" not in s["thd"] and "grade" not in s["noise"] and s["thd"]["win"] == "Hann"
    assert {a["setting"] for a in rec["assumed"]} >= {"session.loadWatts", "thd.wave"}
    again = RA.for_app(c, out["keptAs"], {})                      # and it is worked out again as it was
    assert again["sameAsKept"] is True, again["differences"]


# -- the noise limit: the figure and what it was set as go together --------------------------------------------------------------------------------
def test_a_preset_s_limit_given_by_itself_is_checked_and_is_of_the_preset_s_metric(c):
    c.patch_settings({"noise": {"grade": "Level"}, "limits": {"on": True, "noise": -100.0}})
    c.patch_settings({"noise": {"grade": SNR}})                   # (−100 dBV, over a page graded by the SNR)
    c.save_preset("noise", "Eighty", limit=80)
    p = c.presets("noise")[0]
    assert p["limit"] == 80.0 and p["settings"]["grade"] == SNR
    with pytest.raises(ApiError) as e:
        c.save_preset("noise", "Not a limit", limit="loud")
    assert e.value.status == 400 and [x["name"] for x in c.presets("noise")] == ["Eighty"]
    c.save_preset("noise", "As it is")
    assert next(x for x in c.presets("noise") if x["name"] == "As it is")["limit"] is None
    c.patch_settings({"limits": {"noise": 40.0}})
    c.apply_preset("noise", "Eighty")
    assert c.settings["limits"]["noise"] == 80.0 and c.session.data["noiseLimitAs"] == {"limit": 80.0, "level": False}


@pytest.mark.parametrize("what", ["preset", "template", "older template", "settings", "a change by hand", "Defaults"])
def test_the_same_figure_of_the_other_metric_is_another_limit(c, what):
    level = {"limit": -100.0 if what != "Defaults" else -110.0, "level": True}
    c.patch_settings({"noise": {"grade": "Level"}, "limits": {"on": True, "noise": level["limit"]}})
    c.save_preset("noise", "P")
    c.save_template("T")
    setup = c.setup()
    if what == "older template":                                  # (saved before 0.59.0: nothing says what its limit was set as)
        saved = c.store.templates()["T"]
        del saved["noiseLimitAs"]
        c.store.save_template("T", saved)
    c.patch_settings({"noise": {"grade": SNR}, "limits": {"noise": level["limit"]}})
    c.patch_settings({"noise": {"grade": "Level"}})
    assert c.session.data["noiseLimitAs"] == dict(level, level=False)
    confirm(c)
    rid = c.wait_job(c.run("noise")["id"], 60)["runIds"][0]
    regraded = lambda: c.set_analysis("noise", "as measured", regrade=True, run=rid)["verdict"]      # noqa: E731
    assert regraded() is None
    stamp = c.state()["stamps"]["noise"]
    {"preset": lambda: c.apply_preset("noise", "P"), "template": lambda: c.apply_template("T"), "older template": lambda: c.apply_template("T"), "settings": lambda: c.apply_setup(setup),
     "a change by hand": lambda: c.patch_settings({"limits": {"noise": -100.0}}, person=True), "Defaults": lambda: c.set_defaults(["limits.noise"])}[what]()
    assert c.settings["limits"]["noise"] == level["limit"] and c.session.data["noiseLimitAs"] == level == kept(c)["noiseLimitAs"]
    assert c.state()["stamps"]["noise"] > stamp and regraded() is not None
    c.undo()                                                      # one step back: the figure with what it was
    assert c.session.data["noiseLimitAs"] == dict(level, level=False) == kept(c)["noiseLimitAs"]


# == fewer things that can happen =================================================================================================
# -- while a sequence runs nothing is written but what the run needs ----------------------------------------------------------------
def busy(ask, words):
    """`ask` is refused, 409 busy, in `words`: over the API or of the controller."""
    from app.client import ClientError
    with pytest.raises((ApiError, ClientError)) as e:
        ask()
    assert (e.value.status, e.value.code) == (409, "busy") and words in str(e.value), str(e.value)


def test_a_limit_can_t_be_changed_before_the_step_that_stops_on_it(c, api):
    """A limit or a curve taken away before a step whose onFail is Stop the sequence let the run go on to a louder step."""
    c.patch_settings({"limits": {"on": True, "thd": -200.0, "noise": -60.0}})
    confirm(c)
    c.set_limit_rules([{"meas": "thd", "reading": "THD+N", "max": -199.0}])
    steps = [dict(NOISE, limit=None), dict(THD, name="Stops", limit=None, onFail="stop"), dict(THD, name="Louder", limit=None, settings={"thd": {"freq": 2000.0, "level": -10.0, "fft": 8192}})]
    jid = c.run_recipe(seq(c, "Stops", [steps[0], dict(steps[1], ask="Ready?"), steps[2]]), show=False)["id"]
    until(lambda: c.job_info(jid)["state"] == "waiting")
    had = copy.deepcopy((c.settings, stored(c)))
    for ask in (lambda: api("PATCH", "settings", {"limits": {"thd": 0.0}}), lambda: api("PATCH", "settings", {"limits": {"on": False}}),
                lambda: api("PUT", "limits/rules", {"rules": []}), lambda: api("PATCH", "limits/rules", {"index": 0, "was": c.more_limits()["rules"][0], "rule": None}),
                lambda: api("PUT", "limits/curve/fr", {"points": [[20, -3, 3], [20000, -3, 3]]}), lambda: api("DELETE", "limits/curve/fr"),
                lambda: api("POST", "settings/defaults", {"keys": ["limits.thd"]}),
                # (and for a request let in before the run was accepted)
                lambda: c.patch_settings({"limits": {"thd": 0.0}}, person=True), lambda: c.set_limit_rules([]), lambda: c.set_defaults(["limits.thd"]),
                lambda: c.edit_limit_rule({"index": 0, "was": c.more_limits()["rules"][0], "rule": None}),
                lambda: c.set_limit_curve("fr", {"points": [[20, -3, 3], [20000, -3, 3]]}), lambda: c.set_limit_curve("fr", None)):
        busy(ask, HELD)
    assert (c.settings, stored(c)) == had
    j = through(c, jid)
    assert [s.get("status") for s in j["recipe"]["steps"]] == ["passed", "failed", "skipped: the step before it failed"] or len(j["runIds"]) == 2, j
    assert not [r for r in j["runIds"] if c.run_record(r)["settings"]["thd"]["level"] == -10.0]
    c.patch_settings({"limits": {"thd": -44.0}}, person=True)                    # taken once it has ended


def _exports(c, folder):
    """Every export: {its route: (what the window sends, the same asked of the controller)}, each to a place of its own."""
    from app.report import make_report
    rid = next(r["id"] for r in c.runs() if r["meas"] == "thd")
    at = lambda name: str(Path(folder) / name)                   # noqa: E731
    return {
        "post_recipe_export": (("POST", "recipes/quick/export", {"path": at("a.json")}), lambda: c.export_recipe("quick", at("a.json"))),
        "post_tvf_testfile": (("POST", "tvf/testfile", {"path": at("b.wav")}), lambda: c.tvf_testfile(at("b.wav"))),
        "post_runs_export": (("POST", "runs/export", {"runIds": [rid], "path": at("c.zip")}), lambda: c.export_runs([rid], at("c.zip"))),
        "post_compare_save": (("POST", "compare/thd/save", {"runs": [rid]}), lambda: c.save_compare("thd", [rid])),
        "post_run_audio": (("POST", f"runs/{rid}/audio", {"path": at("d.wav")}), lambda: c.export_run_audio(rid, at("d.wav"))),
        "post_run_residual": (("POST", f"runs/{rid}/residual", {"path": at("e.wav")}), lambda: c.export_run_listen(rid, at("e.wav"))),
        "post_export_png": (("POST", "export/png", {"runId": rid}), lambda: c.export_png(rid, None, None)),
        "post_report": (("POST", "report", {"format": "csv", "runIds": [rid]}), lambda: make_report(c, "csv", [rid])),
        "post_diagnostics_bundle": (("POST", "diagnostics/bundle", {}), c.diagnostics_bundle),
        "post_setup_export": (("POST", "setup/export", {"path": at("f.json")}), lambda: c.export_setup(at("f.json"))),
        "post_project_export": (("POST", "project/export", {"path": at("g.zip")}), lambda: c.export_project(at("g.zip"))),
        "post_check384_export": (("POST", "analyzer/check384/export", {"path": at("h.csv")}), lambda: c.check_384_export(at("h.csv"))),
        "post_dac_testfiles": (("POST", "dac/testfiles", {"path": at("set"), "measurements": ["noise"]}), lambda: c.dac_testfiles(at("set"), ["noise"])),
    }


def _files(*folders):
    return {str(p): p.read_bytes() for f in folders for p in Path(f).rglob("*") if p.is_file() and p.name != "project.json"
            and "runs" not in p.relative_to(f).parts and not p.name.startswith((".", "events", "app.log", "in-use"))}


def test_every_export_is_refused_during_a_sequence_and_asked_again_as_its_file_is_put_in_place(c, api, tmp_path):
    """Sweep tones written over the WAV that a waiting Generator File step plays, a setup over the saved loads' file."""
    pytest.importorskip("dac.native")
    c.wait_job(c.run("thd")["id"], 60)
    out = tmp_path / "out"
    out.mkdir()
    exports = _exports(c, out)
    for name in ("a.json", "b.wav", "c.zip", "e.wav", "f.json", "g.zip", "h.csv"):
        (out / name).write_bytes(b"what the step reads")
    jid = waiting(c, THD, NOISE)
    had = _files(out, c.session.path)
    for name, (sent, ask) in exports.items():
        busy(lambda: api(*sent), EXPORT_WORDS)
        busy(ask, EXPORT_WORDS)                                   # (let in before the run was accepted)
        assert _files(out, c.session.path) == had, name
    assert not [p for p in out.iterdir() if p.name.startswith(".") or p.suffix == ".tmp"]
    through(c, jid)
    for name in ("d.wav", "set"):
        assert not (out / name).exists() or not list((out / name).iterdir())
    for name, (sent, ask) in exports.items():                     # taken once it has ended
        got = ask()
        assert got.get("path") or got.get("files") or got.get("dir"), name
    assert (out / "b.wav").read_bytes()[:4] == b"RIFF" and (out / "f.json").read_bytes()[:1] == b"{"


def test_what_only_returns_data_is_answered_during_a_sequence(c, api):
    first = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    jid = waiting(c, THD, NOISE)
    for path in ("state", "settings", "setup", f"runs/{first}", "recipes/quick", "results/thd", "limits", "jobs/" + jid):
        assert api("GET", path) is not None
    assert api("POST", "recipes/check", {"recipe": {"name": "X", "steps": [THD]}})["ok"] is True
    assert api("POST", f"runs/{first}/analyse", {})["keptAs"] is None
    c.cancel_job(jid)
    c.wait_job(jid, 60)


@pytest.mark.parametrize("earlier", [True, False], ids=["over an earlier set", "a new folder"])
def test_a_set_of_test_files_that_was_let_in_before_the_run_is_not_published_during_it(dac, tmp_path, monkeypatch, earlier):
    import dac.sink.files as DF
    c, folder = dac, tmp_path / "set"
    if earlier:
        c.dac_testfiles(str(folder), ["noise"])
    c._dac_exported = was = Path(tmp_path / "the set last written")
    had, jid, real = _files(folder), [], DF._write_set

    def writes(*a, **k):                                          # (the run is accepted while the files are being written)
        jid.append(c.run_recipe(seq(c, "DAC noise", [dict(DAC_NOISE, ask="Ready?")]), show=False)["id"])
        until(lambda: c.job_info(jid[0])["state"] == "waiting")
        return real(*a, **k)
    monkeypatch.setattr(DF, "_write_set", writes)
    c.patch_settings({"dac": {"level": -20.0, "zero": "Dither alone (AES17)"}})
    confirm(c)
    busy(lambda: c.dac_testfiles(str(folder), ["noise", "thd"]), EXPORT_WORDS)
    assert _files(folder) == had and c._dac_exported == was
    c.cancel_job(jid[0])
    c.wait_job(jid[0], 60)
    monkeypatch.undo()
    assert c.dac_testfiles(str(folder), ["noise"])["files"] and c._dac_exported == folder


def test_another_run_can_t_be_opened_or_started_during_a_sequence(c, api):
    first = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    jid = waiting(c, dict(THD, limit=None), NOISE)
    shown = dict(c.current)
    for body in ({}, {"settings": "page"}, {"settings": "run"}):
        busy(lambda: api("POST", f"runs/{first}/open", body), OTHER_WORDS)
    for s in ("page", "run"):
        busy(lambda: c.open_run(first, settings=s), OTHER_WORDS)
    for path, body in (("run", {"measurement": "thd"}), ("repeat", {"measurement": "fr"}), ("sequence", {"measurements": ["thd"]}), ("recipes/quick/run", {}), ("live/start", {"measurement": "thd"}),
                       ("dac/check", {}), ("analyzer/characterise", {}), ("analyzer/check384", {"part": "quiet"}), ("path/measure", {"what": "pad"}), ("analyzer/relock", {})):
        busy(lambda: api("POST", path, body), RUN_WORDS)
    for ask in (("DELETE", f"runs/{first}"), ("POST", "projects", {"name": "Next"}), ("DELETE", "recipes/quick"), ("POST", "disconnect", {})):
        busy(lambda: api(*ask), OTHER_WORDS)
    assert c.current == shown
    through(c, jid)
    c.open_run(first)
    assert c.current["thd"] == first


def test_the_tone_between_runs_is_at_the_level_of_the_very_run_that_was_checked(c, monkeypatch):
    """The run whose level is taken is the sequence's last, never the one the page shows as it ends."""
    c.patch_settings({"analyzer": {"idle": "Keep playing"}, "thd": {"drive": "Output volts", "outV": 0.5, "fft": 8192, "avg": 1}, "session": {"loadWatts": 0.0}})
    confirm(c)
    older = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    found = c.run_record(older)["results"]["drive"]["generatorDbv"]
    p = Path(c.session.path) / "runs" / f"{older}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec["results"]["drive"]["generatorDbv"] = found + 12.0        # (the same target, over another gain)
    p.write_text(json.dumps(rec), encoding="utf-8")
    levels, live, real = [], type(c.qa).live, Controller._pages_back

    def spy(self, *a, **k):
        levels.append(k.get("tone_dbv"))
        return live(self, *a, **k)
    monkeypatch.setattr(type(c.qa), "live", spy)

    def back(self, job):
        try:
            self.open_run(older)                                  # (asked as the run ends: refused)
        except ApiError as e:
            assert e.code == "busy"
        real(self, job)
        self._results["thd"] = rec["results"]                     # (whatever the page shows)
    monkeypatch.setattr(Controller, "_pages_back", back)
    step = {"meas": "thd", "name": "Tone", "settings": {"thd": {k: c.settings["thd"][k] for k in ("freq", "level", "drive", "outV", "fft", "round")}}}
    j = through(c, c.run_recipe(seq(c, "A tone", [step]), show=False)["id"])
    until(lambda: c.jobs[j["id"]].done.is_set() and not c.jobs[j["id"]].thread.is_alive())
    assert j["state"] == "done" and levels and c.idle is not None, [e["text"] for e in c.session.data["log"]][-3:]
    assert levels == [pytest.approx(c.run_record(j["runIds"][0])["results"]["drive"]["generatorDbv"])]


# -- a step's run: it shows its settings, and no request puts them on a page ---------------------------------------------------------
# (up to 24 December "Use this run's settings" put all of them on the page; it was taken out, and its tests are of the refusal now)
OF_SEQUENCE = ("This run was made by a test sequence. Its settings can’t be applied to the page. To repeat the run, run the "
               "sequence again or enter the values shown on the page.")
CARD = "This run was made by a test sequence. Its settings can’t be applied to the page."


def _none_put_on_the_page(c, m, rid, *keys, api=None):
    """No request puts a setting of run `rid`, on show on page `m`, on the page: each is refused in the one sentence, and nothing changes."""
    from app.client import ClientError
    put = (lambda path, body: api("POST", path, body)) if api else (
        lambda path, body: c.open_run(rid, settings="run") if path.startswith("runs/") else c.revert(m, body.get("kind", ""), body.get("group", ""), body.get("key", "")))
    had = copy.deepcopy((c.settings, stored(c), c._undo, c.hookup, c.current, c.analysis_mode))
    asks = [(f"runs/{rid}/open", {"settings": "run"})] + [("settings/revert", {"measurement": m, "kind": k}) for k in ("all", "run", "applied")]
    asks += [("settings/revert", {"measurement": m, "group": g, "key": k}) for g, k in keys]
    for path, body in asks:
        with pytest.raises((ApiError, ClientError)) as e:
            put(path, body)
        assert (e.value.status, e.value.code) == (409, "run_of_sequence") and OF_SEQUENCE in str(e.value), (path, body, str(e.value))
    assert (c.settings, stored(c), c._undo, c.hookup, c.current, c.analysis_mode) == had
    assert c.all_changes()[m]["bySequence"] is True


@pytest.mark.parametrize("m", [m for m in ST.MEASUREMENTS if m not in ST.DAC_ONLY and m != "imp"])
def test_no_setting_of_a_step_s_run_can_be_put_on_its_page(c, m):
    """For every measurement: the page lists what differs from the run, and no request takes it over, all together or one by one."""
    c.patch_settings({"path": {"chan": "Both", "pad": 0.0}, "analyzer": {"outRange": 18}})
    confirm(c)
    own = {k: v for k, v in SHORT[m].items() if k in ST.SCHEMA[m]}
    j = through(c, c.run_recipe(seq(c, "One of " + m, [{"meas": m, "name": "The step", "settings": {
        m: own, "path": {"chan": "Left"} if m not in ("noise", "pop", "xtalk") else {}}}]), show=False)["id"])
    assert j["runIds"], j
    c.patch_settings({"path": {"pad": 20.0}})
    ch = c.all_changes()[m]
    listed = [(x["group"], x["key"]) for x in ch["run"] + ch["applied"]]
    assert m in ("noise", "pop") or ("path", "pad") in listed, ch       # (shown on its row, as for any run)
    _none_put_on_the_page(c, m, j["runIds"][-1], *listed)
    r = c.open_run(j["runIds"][-1])                                     # opened as it was measured: as ever
    assert r["analysis"] == "as measured" and r["results"] is not None


def test_a_step_s_run_into_another_load_leaves_the_page_s_load_over_the_api_too(c, api):
    """Of a run into 4 Ω in watts, no value alone and not all together: the page keeps its own load, rating and level."""
    jid = _four(c)
    through(c, jid)
    c.patch_settings({"session": {"load": 16.0}})
    _none_put_on_the_page(c, "thd", c.current["thd"], ("session", "load"), ("thd", "level"), ("thd", "freq"), ("thd", "win"), api=api)
    # an ordinary run on the same page is put back as ever
    confirm(c)
    c.wait_job(c.run("thd")["id"], 60)
    c.patch_settings({"thd": {"level": -40.0}})
    r = api("POST", "settings/revert", {"measurement": "thd", "kind": "all"})
    assert r["reverted"] == [{"group": "thd", "key": "level"}] and c.settings["thd"]["level"] == -30.0
    assert "bySequence" not in c.all_changes()["thd"]


def test_a_dac_step_s_run_can_t_be_put_on_its_page(tmp_path, monkeypatch):
    pytest.importorskip("dac.native")
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Offsets")
    c.connect()
    c.patch_settings({"session": {"dut": "device", "device": "A DAC"}, "dac": {"source": "Audio device", "device": SLOW, "level": -9.0}})
    confirm(c)
    for m in ("dac", "lowlevel"):
        monkeypatch.setitem(E.ACQUIRE, m, lambda ctx, m=m: E.Raw(m, 192000, {}))
        monkeypatch.setitem(E.ANALYSE, m, lambda raw, s: {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "dac": {
            "record": {"l1Dbfs": -0.5, "l2V": 2.0, "l2VByChannel": {"L": 2.0, "R": 2.0}}, "paths": [], "sentence": "", "l1Dbfs": -0.5, "l2V": 2.0, "results": []}})
    short = {"acquisitionS": 0.25, "settleS": 0.1}
    step = {"lowlevel": {"what": "All", "offsetPlan": "One offset", "offset": 0.1}, "dac": dict(short, level=-20.0)}
    j = through(c, c.run_recipe(seq(c, "Low", [{"meas": "dac", "name": "Check", "settings": {"dac": short}}, {"meas": "lowlevel", "name": "All", "settings": step}]), show=False)["id"])
    assert len(j["runIds"]) == 2, j
    _none_put_on_the_page(c, "lowlevel", j["runIds"][1], ("dac", "level"), ("lowlevel", "what"))
    _none_put_on_the_page(c, "dac", j["runIds"][0], ("dac", "acquisitionS"))
    assert c.settings["dac"]["level"] == -9.0
    c.shutdown()


def test_a_recalculation_of_a_step_s_run_is_the_sequence_s_too(c):
    """Also one saved by an earlier version, whose record doesn't say so, and once the first run is in the trash."""
    from app import reanalyse as RA
    through(c, c.run_recipe(seq(c, "Two", [THD, NOISE]), show=False)["id"])
    a = c.current["thd"]
    b = RA.for_app(c, a, {"keep": True, "settings": {"thd": {"win": "Hann"}}})["keptAs"]
    old = RA.for_app(c, a, {"keep": True})["keptAs"]
    p = Path(c.session.path) / "runs" / f"{old}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    assert rec.pop("ofSequence") is True
    p.write_text(json.dumps(rec), encoding="utf-8")                # (as 0.65.0 saved it)
    of_old = RA.for_app(c, old, {"keep": True})["keptAs"]
    assert c.run_record(of_old)["ofSequence"] is True
    for gone in (False, True):
        if gone:
            c.delete_run(a)
        for rid in (b, old, of_old):
            c.open_run(rid)
            c.patch_settings({"thd": {"freq": 500.0}})
            _none_put_on_the_page(c, "thd", rid, ("thd", "freq"))


def _elsewhere(c, tmp_path, ids=None, zipped=False, name="Elsewhere"):
    """The open project's runs imported into a new one, whose page has 16 Ω, then on show: {the source's id: here}."""
    where = c.session.path
    if zipped:
        where = c.export_runs(ids or [r["id"] for r in c.runs()], str(tmp_path / "out.qa403runs.zip"))["path"]
    c.new_project(name, {"dut": "device", "device": "Another"})
    c.patch_settings({"session": {"load": 16.0}})
    return {x["from"]: x["id"] for x in c.import_runs(str(where), ids)["imported"]}


@pytest.mark.parametrize("zipped", [False, True], ids=["from its project", "from an archive"])
def test_an_imported_run_of_a_step_is_a_sequence_s_run_here_too(c, tmp_path, zipped):
    """Its sequence is another project's (importedFrom.recipe), and Undo of 1 W alone, on a page with 16 Ω, from a run into 4 Ω, would
    ask for twice the volts: refused as for a run made here, and so for its recalculation and for one imported again."""
    from app import reanalyse as RA
    c.set_parts({"loads": [{"ohms": 4.0, "watts": 2.0}], "dividers": []})
    j = through(c, c.run_recipe(seq(c, "Watts", [{"meas": "thd", "name": "W", "load": 4.0, "settings": {"thd": {"drive": "Output watts", "outW": 0.5, "fft": 8192}}}]), show=False)["id"])
    step = j["runIds"][0]
    confirm(c)
    page = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    again = RA.for_app(c, step, {"keep": True, "settings": {"thd": {"win": "Hann"}}})["keptAs"]
    p = Path(c.session.path) / "runs" / f"{again}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec.pop("ofSequence", None)                                    # (as 0.65.0 saved it: told by the run beside it as it is imported)
    p.write_text(json.dumps(rec), encoding="utf-8")
    here = _elsewhere(c, tmp_path, zipped=zipped)
    rec = c.run_record(here[step])
    assert "recipe" not in rec and rec["importedFrom"]["recipe"]["name"] == "Watts"
    of_it = RA.for_app(c, here[step], {"keep": True})["keptAs"]
    c.patch_settings({"thd": {"drive": "Output watts", "outW": 0.25}})
    for rid in (here[step], here[again], of_it):
        c.open_run(rid)
        assert "outW" in [x["key"] for x in c.all_changes()["thd"]["run"]]
        _none_put_on_the_page(c, "thd", rid, ("thd", "outW"), ("session", "load"))
    # a run of the page, imported: Undo as in 0.65.0
    c.open_run(here[page])
    assert "bySequence" not in c.all_changes()["thd"]
    c.revert("thd", group="thd", key="drive")
    assert c.settings["thd"]["drive"] == c.run_record(here[page])["settings"]["thd"]["drive"]
    # imported once more, where importedFrom names this project and no longer the sequence
    far = _elsewhere(c, tmp_path, name="Further on")
    for rid in (far[here[step]], far[here[again]], far[of_it]):
        c.open_run(rid)
        _none_put_on_the_page(c, "thd", rid, ("thd", "outW"))
    c.open_run(far[here[page]])
    assert "bySequence" not in c.all_changes()["thd"]


def test_an_imported_run_that_0_61_0_saved_is_told_by_where_it_came_from_and_never_by_another_run_of_its_number(c, tmp_path):
    from app import reanalyse as RA
    j = through(c, c.run_recipe(seq(c, "Two", [THD, NOISE]), show=False)["id"])
    confirm(c)
    page = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    again = RA.for_app(c, page, {"keep": True})["keptAs"]          # an ordinary run's
    here = _elsewhere(c, tmp_path, [j["runIds"][0], again])
    p = Path(c.session.path) / "runs" / f"{here[j['runIds'][0]]}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec.pop("ofSequence", None)                                    # (as an earlier version imported it)
    p.write_text(json.dumps(rec), encoding="utf-8")
    c.open_run(rec["id"])
    c.patch_settings({"thd": {"freq": 500.0}})
    _none_put_on_the_page(c, "thd", rec["id"], ("thd", "freq"))
    # the run that the imported recalculation names is another project's, though a sequence's run has that number here
    p = Path(c.session.path) / "runs" / f"{here[again]}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec["reanalysedFrom"]["id"] = here[j["runIds"][0]]
    p.write_text(json.dumps(rec), encoding="utf-8")
    c.open_run(rec["id"])
    assert "bySequence" not in c.all_changes()["thd"]


def test_the_window_says_at_the_head_that_a_sequence_s_run_can_t_be_used_and_has_no_undo_on_its_rows(c, tmp_path):
    from test_changed_column_window import text
    from test_window_js import window_js
    schema = _schema(c)
    look = "QA.S.server.view.page = 'thd'; return { col: QA.panels('thd'), acts: Object.keys(QA.actions) };"
    through(c, c.run_recipe(seq(c, "Two", [THD, NOISE]), show=False)["id"])
    a = window_js(tmp_path, look, c.state(), schema, {})
    col = a["col"]
    assert "This run 2000 Hz → next run 440 Hz" in text(col).replace(" ", " ")
    assert 'data-act="revert-' not in col and text(col).count(CARD) == 1 and "Use this run" not in text(col)
    assert "run-settings" not in a["acts"]                         # (the button is gone, its action too)
    # an ordinary run: Undo on each row and Undo all, as in 0.65.0
    confirm(c)
    c.wait_job(c.run("thd")["id"], 60)
    c.patch_settings({"thd": {"level": -40.0, "win": "Hann"}})
    col = window_js(tmp_path, look, c.state(), schema, {})["col"]
    assert col.count('data-act="revert-one"') == 2 and col.count('data-act="revert-all"') == 1 and CARD not in text(col)


def test_a_step_opened_from_the_sequence_s_results_changes_nothing_on_its_page(c, tmp_path):
    from test_window_js import window_js_async
    j = through(c, c.run_recipe(seq(c, "Two", [THD, NOISE]), show=False)["id"])
    out = window_js_async(tmp_path, "QA.toastLog = []; const sent = []; QA.post = (p, b) => { sent.push([p, b]); return Promise.resolve({}); };"
                          " await QA.actions['step-open']({ dataset: { id: '%s' } }); done(sent);" % j["runIds"][0], c.state(), _schema(c), {})
    assert out == [[f"/api/v1/runs/{j['runIds'][0]}/open", {"wait": False}]]
    had = copy.deepcopy(c.settings)
    r = c.open_run(j["runIds"][0])
    assert c.settings == had and r["analysis"] == "as measured" and r["verdict"]["limit"] == -20.0


def test_undo_to_an_ordinary_run_is_that_of_0_61_0(c):
    """One row, one value: the others stay, each with its own Undo."""
    c.patch_settings({"path": {"chan": "Left", "pad": 0.0}, "thd": {"level": -20.0}, "analyzer": {"outRange": 8}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    _without(c, rid, ("path", "pad"))
    c.patch_settings({"path": {"chan": "Both"}, "thd": {"level": -40.0, "win": "Hann"}, "session": {"load": 16.0}})
    ch = c.all_changes()["thd"]
    assert "bySequence" not in ch and not [x for x in ch["run"] + ch["applied"] if "undoWith" in x or "noUndo" in x]
    r = c.revert("thd", group="thd", key="level")
    assert (c.settings["thd"]["level"], c.settings["path"]["chan"], c.settings["thd"]["win"]) == (-20.0, "Both", "Hann")
    assert r["with"] == [] and "left" not in r
    c.revert("thd", group="session", key="load")
    s = c.settings["session"]
    assert (s["load"], s["loadWatts"]) == (8.0, 25.0)
    c.revert("thd", "all")
    assert (c.settings["path"]["chan"], c.settings["thd"]["win"]) == ("Left", "Flat top") and c.all_changes()["thd"]["run"] == []


def test_a_recalculation_of_an_ordinary_run_offers_undo_of_a_shared_setting_it_assumed_as_0_61_0_did(c):
    """The run did not save the attenuation, the output range or the load's rating: its recalculation was read with the defaults, and
    Undo on the page puts those back, one by one or all; a recalculation of the recalculation the same."""
    from app import reanalyse as RA
    c.patch_settings({"path": {"pad": 0.0}, "analyzer": {"outRange": "Auto"}, "session": {"loadWatts": 0.0}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    p = Path(c.session.path) / "runs" / f"{rid}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    for g, k in (("path", "pad"), ("analyzer", "outRange"), ("thd", "wave")):
        del rec["settings"][g][k]
    p.write_text(json.dumps(rec), encoding="utf-8")
    a = RA.for_app(c, rid, {"keep": True, "settings": {"thd": {"win": "Hann"}}})["keptAs"]
    b = RA.for_app(c, a, {"keep": True, "settings": {"thd": {"weight": "C"}}})["keptAs"]
    for r in (a, b):
        c.open_run(r)
        c.patch_settings({"path": {"pad": 20.0}, "analyzer": {"outRange": 18}})
        ch = {(x["group"], x["key"]): x for x in c.all_changes()["thd"]["run"]}
        for gk, was in ((("path", "pad"), 0.0), (("analyzer", "outRange"), "Auto")):
            assert gk in ch and (ch[gk]["was"], ch[gk]["recorded"], ch[gk]["used"]) == (was, True, True), (r, gk, ch)
        out = c.revert("thd", group="path", key="pad")
        assert out["reverted"] == [{"group": "path", "key": "pad"}] and (c.settings["path"]["pad"], c.settings["analyzer"]["outRange"]) == (0.0, 18)
        c.patch_settings({"path": {"pad": 20.0}})
        c.revert("thd", "all")
        assert (c.settings["path"]["pad"], c.settings["analyzer"]["outRange"], c.all_changes()["thd"]["run"]) == (0.0, "Auto", [])
    c.open_run(rid)                                                # (the run itself did not save it: not listed, as ever)
    c.patch_settings({"path": {"pad": 20.0}})
    assert ("path", "pad") not in {(x["group"], x["key"]) for x in c.all_changes()["thd"]["run"]}


def test_a_recalculation_of_a_recalculation_turns_no_assumed_value_into_a_recorded_one(c):
    from app import reanalyse as RA
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    _without(c, rid, ("session", "loadWatts"), ("thd", "wave"), ("thd", "units"))
    a = RA.for_app(c, rid, {"keep": True, "settings": {"thd": {"win": "Hann"}}})["keptAs"]
    held = lambda r: c.run_record(r)["settings"]                 # noqa: E731
    assert "loadWatts" not in held(a)["session"] and "wave" not in held(a)["thd"] and "units" not in held(a)["thd"]
    # as an earlier version saved it: the defaults it assumed among its settings, listed as assumed
    p = Path(c.session.path) / "runs" / f"{a}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec["settings"]["session"]["loadWatts"], rec["settings"]["thd"]["wave"] = 0.0, "Sine"
    p.write_text(json.dumps(rec), encoding="utf-8")
    out = RA.for_app(c, a, {"keep": True, "settings": {"thd": {"weight": "C"}}})
    b = c.run_record(out["keptAs"])
    assert "loadWatts" not in b["settings"]["session"] and "wave" not in b["settings"]["thd"] and (b["settings"]["thd"]["win"], b["settings"]["thd"]["weight"]) == ("Hann", "C")
    assert {"session.loadWatts", "thd.wave"} <= {x["setting"] for x in b["assumed"]}
    # one chosen for the recalculation is that run's own, though it is the default
    d = RA.for_app(c, a, {"keep": True, "settings": {"thd": {"units": ST.SCHEMA["thd"]["units"].default}}})["keptAs"]
    assert held(d)["thd"]["units"] == ST.SCHEMA["thd"]["units"].default


# -- the settings from before the run that could not be put back ----------------------------------------------------------------------------
NOT_BACK = "The settings from before the sequence could not be put back: made to fail. Put the settings back, or close the project and open it again."


@pytest.fixture
def not_back(c, monkeypatch):
    """A run of a sequence whose settings from before it could not be put back, twice: (the controller, those settings)."""
    before, where = pages(c), c.session.path
    jid = waiting(c, dict(THD, limit=None), NOISE)
    fail = [True]
    real = Controller._held_384
    monkeypatch.setattr(Controller, "_held_384", lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("made to fail")) if fail[0] else real(*a, **k))
    c.cancel_job(jid)
    assert c.jobs[jid].done.wait(8)
    c.jobs[jid].thread.join(10)
    assert c.settings["thd"]["freq"] == 2000.0 and c.hookup is None and c.idle is None
    assert moved(before, pages(c, stored(c))) == {}
    return c, before, where, fail


def _stopped(ask):
    from app.client import ClientError
    with pytest.raises((ApiError, ClientError)) as e:
        ask()
    assert (e.value.status, e.value.code) == (409, "settings_not_back") and NOT_BACK in str(e.value), str(e.value)


def test_nothing_plays_until_the_settings_from_before_the_run_are_back(not_back, tmp_path, monkeypatch):
    c, before, _, fail = not_back
    confirm(c)                                                    # (the step's hookup confirmed again: still nothing)
    for ask in (lambda: c.run("thd"), lambda: c.repeat("fr"), lambda: c.run_sequence(["thd"]), lambda: c.run_recipe("quick"), lambda: c.live_start("thd"),
                lambda: c.measure_path("pad"), c.measure_relock, lambda: c.characterise(by="the test"), lambda: c.check_384("quiet")):
        _stopped(ask)
    assert not c.qa.armed and c.idle is None and moved(before, pages(c, stored(c))) == {}
    # nor is a step's setting corrected by hand, saved nowhere: refused in the same words, a limit too; a label is taken and saved
    for patch in ({"thd": {"level": -31.0}}, {"limits": {"thd": -44.0}}):
        _stopped(lambda: c.patch_settings(patch, person=True))
    _stopped(c.undo)
    _stopped(lambda: c.revert("thd", "all"))
    c.patch_settings({"session": {"tubes": "ECC83"}}, person=True)
    assert stored(c)["session"]["tubes"] == "ECC83" and moved(before, pages(c, stored(c))) == {"session.tubes": (before["session"]["tubes"], "ECC83")}
    assert c.state()["settingsNotBack"]["text"].startswith("The settings from before the sequence could not be put back: made to fail.")
    _stopped(c.connect)
    assert c.state()["settingsNotBack"] is not None
    _stopped(c.put_settings_back)                                 # it fails again: as it was
    assert c.settings["thd"]["freq"] == 2000.0 and c.state()["settingsNotBack"] is not None
    fail[0] = False
    r = c.put_settings_back()
    assert moved(before, pages(c)) == {"session.tubes": (before["session"]["tubes"], "ECC83")} == moved(before, pages(c, stored(c)))
    assert r["settings"]["thd"]["freq"] == 440.0 and c.state()["settingsNotBack"] is None and c._before_run is None and c.hookup is None
    with pytest.raises(ApiError) as e:
        c.put_settings_back()
    assert (e.value.status, e.value.code) == (409, "nothing_to_put_back")
    c.patch_settings({"thd": {"avg": 4}}, person=True)
    confirm(c)
    assert stored(c)["thd"]["avg"] == 4 and c.wait_job(c.run("thd")["id"], 60)["state"] == "done"


def test_no_connection_is_made_until_the_settings_from_before_the_run_are_back(not_back, tmp_path):
    """POST /connect changed the rate, or went over to the demo analyzer, and saved it."""
    from app.client import Client
    from app.server import AppServer
    c, before, _, fail = not_back
    qa, had = c.qa, copy.deepcopy((c.settings, stored(c)))
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    try:
        api = Client(api_file=tmp_path / "api.json")
        for body in ({"rate": 96000}, {"demo": True}, {"demo": False}, {"demo": True, "rate": 192000}, {}):
            _stopped(lambda: api.request("POST", "/api/v1/connect", body))
        assert c.qa is qa and qa.connected and (c.settings, stored(c)) == had
        c.disconnect()                                             # (letting go of it is no start)
        _stopped(lambda: api.request("POST", "/api/v1/connect", {}))
        fail[0] = False
        c.put_settings_back()                                      # needs no analyzer
        assert moved(before, pages(c)) == {}
        assert api.request("POST", "/api/v1/connect", {})["connected"] is True
    finally:
        srv.stop()


def test_a_rate_that_differs_is_connected_as_the_settings_are_put_back(c, monkeypatch):
    """The program's own connection, for the rate from before the run, is no request of the person's."""
    fail, real = [True], Controller._held_384
    monkeypatch.setattr(Controller, "_held_384", lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("made to fail")) if fail[0] else real(*a, **k))
    jid = waiting(c, dict(THD, limit=None), NOISE)
    with c.lock:
        c._before_run = dict(c._before_run, analyzer=dict(c._before_run["analyzer"], rate=96000))
    c.cancel_job(jid)
    assert c.jobs[jid].done.wait(8)
    c.jobs[jid].thread.join(10)
    assert c.state()["settingsNotBack"] is not None and c.qa.sample_rate == 48000
    fail[0] = False
    c.put_settings_back()
    assert c.settings["analyzer"]["rate"] == 96000 == c.qa.sample_rate and c.qa.connected and c.error is None


def test_quitting_works_while_the_settings_are_not_back(not_back, tmp_path):
    from app.client import Client
    from app.server import AppServer
    c, before, where, fail = not_back
    asked = []
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json")
    srv.request_quit = lambda *a: asked.append(1)
    srv.start()
    try:
        api = Client(api_file=tmp_path / "api.json")
        assert api.request("GET", "/api/v1/quit/ask")["ask"] is False
        assert api.request("POST", "/api/v1/quit", {}) == {"quitting": True} and asked == [1]
    finally:
        srv.stop()
    c.shutdown()
    assert moved(before, pages(c, json.loads((Path(where) / "project.json").read_text(encoding="utf-8"))["settings"])) == {}


def test_what_is_left_of_a_run_can_t_be_listened_to_until_the_settings_are_back(not_back, tmp_path):
    """Listen (through the computer's output) is refused like every other start, also where its recording comes in after the state;
    what it plays as the state comes is stopped."""
    from test_window_js import window_js_async
    c, _, _, _ = not_back
    st, schema = c.state(), _schema(c)
    rid = c.current["thd"]
    pre = ("var made = []; var Audio = function (u) { var a = { loop: false, on: false, play: function () { a.on = true; return Promise.resolve(); }, pause: function () { a.on = false; } }; made.push(a); return a; };"
           " var URL = { createObjectURL: function () { return 'x'; } };")
    look = """QA.toastLog = []; QA.render = () => {}; QA.S.server.view.page = 'thd'; QA.S.results.thd = { runId: '%s' };
      const now = QA.S.server, fine = Object.assign({}, now, { settingsNotBack: null }), asked = [];
      QA.blob = (p) => { asked.push(p); return Promise.resolve({ blob: 1, gainDb: 20 }); };
      const out = {};
      await QA.actions.listen({ dataset: {} });
      out.refused = { asked: asked.length, made: made.length, listen: !!QA.S.listen, toasts: QA.toastLog.slice() };
      QA.S.server = fine;
      await QA.actions.listen({ dataset: {} });
      out.plays = { asked: asked.length, on: made[0].on, listen: !!QA.S.listen };
      QA.applyState(Object.assign({}, now, { rev: now.rev + 1 }));               // (the run's end, not put back)
      out.stopped = { on: made[0].on, listen: !!QA.S.listen };
      QA.S.server = fine;                                                       // (asked for just before the state comes)
      QA.blob = () => { QA.S.server = now; return Promise.resolve({ blob: 1, gainDb: 20 }); };
      QA.toastLog = [];
      await QA.actions.listen({ dataset: {} });
      out.late = { made: made.length, listen: !!QA.S.listen, toasts: QA.toastLog.slice() };
      done(out);""" % rid
    a = window_js_async(tmp_path, look, st, schema, {}, pre=pre)
    assert a["refused"] == {"asked": 0, "made": 0, "listen": False, "toasts": [NOT_BACK]}, a
    assert a["plays"] == {"asked": 1, "on": True, "listen": True} and a["stopped"] == {"on": False, "listen": False}
    assert a["late"] == {"made": 1, "listen": False, "toasts": [NOT_BACK]}


def test_the_project_closed_and_opened_again_has_the_settings_from_before_the_run(not_back):
    c, before, where, fail = not_back
    fail[0] = False
    c.close_project()
    assert c.state()["settingsNotBack"] is None
    c.open_project(where)
    assert moved(before, pages(c)) == {} == moved(before, pages(c, stored(c))) and c.state()["settingsNotBack"] is None
    confirm(c)
    assert c.wait_job(c.run("thd")["id"], 60)["state"] == "done"


def test_the_warning_and_its_button_in_the_window(not_back, tmp_path):
    from test_changed_column_window import text
    from test_window_js import window_js, window_js_async
    c, before, _, fail = not_back
    schema = _schema(c)
    top = window_js(tmp_path, "QA.S.server.view.page = 'thd'; QA.S.ui.dismissed = QA.S.server.error; return QA.pages.banners();", c.state(), schema, {})
    at = top[top.index("could not be put back"):]
    assert "The settings from before the sequence could not be put back: made to fail." in text(top)
    assert 'data-act="settings-put-back"' in at and "Put the settings back" in text(at) and "Dismiss" not in text(at.split("</div>")[0])
    sent = window_js_async(tmp_path, "const sent = []; QA.toastLog = []; QA.post = (p, b) => { sent.push(p); return Promise.resolve({ settings: QA.S.server.settings, changes: {} }); };"
                           " await QA.actions['settings-put-back']({ dataset: {} }); done(sent);", c.state(), schema, {})
    assert sent == ["/api/v1/settings/put-back"]


# -- a noise limit's default and its metric in one step ------------------------------------------------------------------------------------------
def test_a_noise_limit_s_default_is_of_the_metric_it_was_worked_out_for(c, monkeypatch):
    """The metric switched between the default being worked out and put in force: −110 dBV was tagged as an SNR."""
    c.patch_settings({"noise": {"grade": "Level"}, "limits": {"on": True, "noise": -50.0}})
    level, real, t = c.limit_defaults()["values"]["noise"], Controller.patch_settings, []

    def patch(self, p, *a, **k):
        if "limits" in p and not t:                               # (a put-back, say, of the page's own metric)
            t.append(threading.Thread(target=lambda: real(self, {"noise": {"grade": SNR}})))
            t[0].start()
            t[0].join(0.5)
        return real(self, p, *a, **k)
    monkeypatch.setattr(Controller, "patch_settings", patch)
    c.set_defaults(["limits.noise"])
    t[0].join(10)
    assert c.settings["limits"]["noise"] == level < 0 and c.settings["noise"]["grade"] == SNR
    assert c.session.data["noiseLimitAs"] == {"limit": level, "level": True}
