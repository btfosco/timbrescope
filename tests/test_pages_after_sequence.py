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
    assert any("couldn't be opened at 48 kHz" in e["text"] and "Connect again" in e["text"] for e in c.session.data["log"])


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
    # Undo on a row: the run's value; Undo all: every one
    c.revert("thd", group="thd", key="freq")
    assert c.settings["thd"]["freq"] == 2000.0
    c.revert("thd", "all")
    assert c.all_changes()["thd"]["run"] == [] and c.settings["thd"]["win"] == rec["settings"]["thd"]["win"]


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
    for m in ST.DAC_ONLY:
        monkeypatch.setitem(E.ACQUIRE, m, lambda ctx, m=m: E.Raw(m, 192000, {}))
        monkeypatch.setitem(E.ANALYSE, m, lambda raw, s: {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "dac": copy.deepcopy(dac)})
    before, short = pages(c), {"acquisitionS": 0.25, "settleS": 0.1}
    order = ["dac"] + [m for m in ST.DAC_ONLY if m != "dac"]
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
LABELS = {("session", k) for k in ("name", "device", "model", "serial", "tubes", "operator", "notes")}
SHOWN = {(g, k) for g in ST.SCHEMA for k in ST.SCHEMA[g] if ST.shown_only(g, k)} - {("path", "genRef")}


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
    held = [(g, k) for g in ST.SCHEMA if g != "limits" for k in ST.SCHEMA[g] if (g, k) not in LABELS | SHOWN]
    assert len(held) > 250 and not {("session", k) for k in ("dut", "kind", "load", "loadWatts", "loadTol", "rated", "ceiling", "rs")} - set(held)
    had = copy.deepcopy(c.settings)
    for g, k in held:
        for v in (another(g, k, had[g][k]), had[g][k]):          # another value, and the one a step may have left there
            with pytest.raises(ApiError) as e:
                c.patch_settings({g: {k: v}}, person=True)
            assert (e.value.status, e.value.code, e.value.message, e.value.extra) == (409, "busy", HELD, {"group": g, "key": k})
    refused(c, lambda: c.patch_settings({"session": {"notes": "With it"}, "thd": {"freq": 500.0}}, person=True), group="thd", key="freq")
    assert c.settings == had
    named = LABELS - {("session", "device")}                    # (the device's name is part of the hookup: the run then ends)
    for g, k in sorted(named | SHOWN):
        c.patch_settings({g: {k: another(g, k, had[g][k])}}, person=True)
    c.patch_settings({"limits": {"fr": 3.0}}, person=True)
    shown = {gk: c.settings[gk[0]][gk[1]] for gk in named | SHOWN}
    assert through(c, jid)["state"] == "done"
    assert {gk: c.settings[gk[0]][gk[1]] for gk in shown} == shown and c.settings["limits"]["fr"] == 3.0
    c.patch_settings({"thd": {"freq": 500.0}}, person=True)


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
        assert send("settings", {"tvf": {"show": "Gain"}, "limits": {"thd": -50.0}})["settings"]["limits"]["thd"] == -50.0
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
    """Outputs off, the answers to its prompts, the limits and their verdicts, a label."""
    first = c.wait_job(c.run("fr")["id"], 60)["runIds"][0]
    before = pages(c)
    jid = waiting(c, THD, NOISE)
    c.set_limit_rules([])
    c.set_defaults(["limits.fr", "limits.on"])
    c.patch_settings({"limits": {"on": True, "fr": 0.5}}, person=True)
    assert c.set_analysis("fr", "as measured", regrade=True, run=first)["gradedNow"] is True
    c.set_note(first, "Read meanwhile")
    c.patch_settings({"session": {"tubes": "ECC83"}}, person=True)
    assert c.undo_info()["recipe"] is True
    c.outputs_off()
    assert c.wait_job(jid, 60)["state"] == "cancelled"
    assert moved(before, pages(c)) == {"session.tubes": (before["session"]["tubes"], "ECC83")}
    assert c.settings["limits"]["fr"] == 0.5 and c.results("fr")["gradedNow"] is True and c.run_record(first)["note"] == "Read meanwhile"
    c.undo()                                                     # (the person's own change, one step as before)
    assert moved(before, pages(c)) == {}


def test_the_window_shows_the_refusal_under_the_control_with_its_true_value(c, tmp_path):
    from test_window_js import window_js_async
    jid = waiting(c, THD, NOISE)
    look = """QA.S.server.view.page = 'thd'; QA.render = () => {}; QA.toastLog = [];
      const no = Object.assign(new Error('%s'), { status: 409, code: 'busy', group: 'thd', key: 'freq' });
      QA.patch = () => Promise.reject(no);
      await QA.set('thd', 'freq', '500');
      done({ err: QA.S.ui.fieldErr['thd.freq'], log: QA.toastLog, col: QA.panels('thd') });""" % HELD
    a = window_js_async(tmp_path, look, c.state(), _schema(c), {})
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


def test_the_window_says_what_differs_with_its_undo_and_names_the_sequence_only_while_it_runs(c, tmp_path):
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
    assert f"{n} settings changed since this run" in text(a["col"]) and a["col"].count('data-act="revert-one" data-g="thd"') >= 4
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
        asked.append((h["confirmed"], h["key"], h["checks"], h.get("drawing"), e.value.code, e.value.message))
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


@pytest.mark.parametrize("how", ["all", "run", "one"])
def test_a_load_put_back_from_the_run_on_show_has_the_rating_of_that_run(c, how):
    jid = _four(c)
    through(c, jid)
    s = c.settings["session"]
    assert (s["load"], s["loadWatts"], s["loadTol"], s["ratedLoad"]) == (8.0, 25.0, 5.0, 0.0)
    c.patch_settings({"session": {"loadTol": 1.0}})
    c.revert("thd", **({"group": "session", "key": "load"} if how == "one" else {"kind": how}))
    s = c.settings["session"]
    assert (s["load"], s["loadWatts"], s["loadTol"], s["ratedLoad"]) == (4.0, 1.0, 5.0, 8.0)
    assert E.parts_limit(c.settings)[0] == pytest.approx(6.02, abs=0.01)       # 1 W into 4 Ω
    c.undo()
    s = c.settings["session"]
    assert (s["load"], s["loadWatts"], s["loadTol"], s["ratedLoad"]) == (8.0, 25.0, 1.0, 0.0)


def _page_then(c, **sess):
    """Level & distortion run on the page into 8 Ω, then the Project page changed."""
    c.patch_settings({"session": {"rated": 20.0, "ratedUnit": "W", "load": 8.0, "loadWatts": 25.0, "loadTol": 2.0}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    c.patch_settings({"session": sess})
    return rid


LOAD = [k for _, k in ST.LOAD_GROUP]


@pytest.mark.parametrize("how", ["one", "all"])
def test_a_load_put_back_never_has_the_rated_output_of_another(c, how):
    rid = _page_then(c, load=16.0, rated=40.0, loadWatts=100.0)
    c.patch_settings({"thd": {"freq": 700.0}})
    r = c.revert("thd", **({"group": "session", "key": "load"} if how == "one" else {"kind": "all"}))
    was = c.run_record(rid)["settings"]["session"]
    assert {k: c.settings["session"][k] for k in LOAD} == {k: was[k] for k in LOAD} and was["rated"] == 20.0
    assert {"rated", "loadWatts"} <= {x["key"] for x in r["with"]} and r["left"] == []
    assert c.settings["thd"]["freq"] == (700.0 if how == "one" else 440.0)


def test_a_load_whose_rating_the_run_did_not_save_is_not_put_back_and_the_row_says_why(c):
    rid = _page_then(c, load=16.0)
    c.patch_settings({"thd": {"freq": 700.0}})
    p = Path(c.session.path) / "runs" / f"{rid}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    del rec["settings"]["session"]["loadWatts"], rec["settings"]["session"]["loadTol"]
    p.write_text(json.dumps(rec), encoding="utf-8")
    why = "Undo is not available because this run did not save “Load power rating” and “Load impedance tolerance”, which go with this setting."
    rows = {(x["group"], x["key"]): x.get("noUndo") for x in c.all_changes()["thd"]["run"]}
    assert rows == {("session", "load"): why, ("thd", "freq"): None}
    had = copy.deepcopy(c.settings)
    with pytest.raises(ApiError) as e:
        c.revert("thd", group="session", key="load")
    assert (e.value.status, e.value.code, e.value.message) == (409, "run_unsaved", why) and c.settings == had
    r = c.revert("thd", "all")                                   # the rest goes back
    assert c.settings["thd"]["freq"] == 440.0 and c.settings["session"] == had["session"]
    assert [(x["key"], x["why"]) for x in r["left"]] == [("load", why)] and r["reverted"] == [{"group": "thd", "key": "freq"}]
    with pytest.raises(ApiError) as e:                           # nothing else is left to put back
        c.revert("thd", "all")
    assert e.value.code == "run_unsaved"


# (what the page has, what the run was made with, the row whose Undo is pressed)
MIXES = [
    ("tvl", {"drive": "Output volts", "plan": "Custom", "list": "0.01, 0.1", "toV": 10.0}, {"drive": "Output volts", "fromV": 0.01, "toV": 1.0, "step": 20.0}, "plan"),
    ("tvl", {"drive": "Output watts", "plan": "Custom", "list": "0.01, 0.1", "toW": 20.0}, {"drive": "Output watts", "fromW": 0.01, "toW": 0.05, "step": 6.0}, "plan"),
    ("thd", {"drive": "Generator", "level": -40.0, "outV": 5.0}, {"drive": "Output volts", "outV": 0.5, "level": -20.0}, "drive"),
    ("thd", {"wave": "Off: listen only", "level": -1.0}, {"wave": "Sine", "level": -30.0}, "wave"),
    ("imd", {"mode": "Single", "level": -40.0, "to": -1.0}, {"mode": "Sweep", "from": -30.0, "to": -20.0, "step": 10.0}, "mode"),
    ("fr", {"emph": "RIAA inv", "level": -50.0, "stop": 500.0}, {"emph": "None", "level": -20.0, "stop": 20000.0}, "stop"),
    ("trend", {"signal": "Listen", "level": -1.0}, {"signal": "Tone", "level": -30.0, "duration": 4}, "signal"),
]


@pytest.mark.parametrize("m,page,ran,row", MIXES, ids=[f"{x[0]} {x[3]} {i}" for i, x in enumerate(MIXES)])
def test_undo_to_a_run_s_value_never_plays_a_mix_of_the_run_and_the_page(c, m, page, ran, row):
    c.patch_settings({m: ran})
    if m == "tvl" and "toW" in ran:
        c.patch_settings({"session": {"loadWatts": 0.0}})
    confirm(c)
    rid = c.wait_job(c.run(m)["id"], 120)["runIds"][0]
    was = c.run_record(rid)["settings"]
    c.patch_settings({m: page})
    left = c.settings[m]["range"]
    r = c.revert(m, group=m, key=row)
    group = ST.goes_with(m, m, row, was)
    assert (m, row) in group and {gk: c.settings[gk[0]][gk[1]] for gk in group} == {gk: was[gk[0]][gk[1]] for gk in group}
    assert r["reverted"] == [{"group": m, "key": row}] and c.settings[m]["range"] == left
    assert E.peak_level(m, c.settings) == E.peak_level(m, was)
    assert not [x for x in c.all_changes()[m]["run"] if (x["group"], x["key"]) in group]
    c.undo()                                                     # one step
    assert {k: c.settings[m][k] for k in page} == page


def test_undo_of_a_dac_s_test_brings_its_offsets_and_its_level(tmp_path, monkeypatch):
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
    low = lambda: (c.settings["lowlevel"]["what"], c.settings["lowlevel"]["offsetPlan"], c.settings["lowlevel"]["offset"], c.settings["dac"]["level"])      # noqa: E731
    assert low() == ("Low-level tone", ST.LOWLEVEL_OFFSET_PLANS[0], 0.5, -9.0)
    c.revert("lowlevel", group="lowlevel", key="what")
    assert low() == ("All", "One offset", 0.1, -20.0)
    c.shutdown()


def test_undo_of_the_signal_source_brings_the_device_the_format_and_the_level_played_to_it():
    now, was = ST.defaults(), ST.defaults()
    now["dac"].update(source="Analyzer outputs", device="b", rate=96000, level=0.0)
    was["dac"].update(source="Audio device", device="a", rate=44100, bits=16, level=-20.0)
    for m, extra in (("noise", {}), ("tvf", {("tvf", "source"): was["tvf"]["source"]}), ("lowlevel", {("lowlevel", "offset"): 0.5})):
        got, unsaved = ST.back_to_run(m, "dac", "source", now, was)
        assert unsaved == [] and {**{("dac", k): was["dac"][k] for k in ("source", "device", "player", "format", "rate", "bits", "level")}, **extra}.items() <= got.items()
    # a run made before the DAC page existed came from the analyzer's outputs
    old = {g: kv for g, kv in was.items() if g != "dac"}
    assert ST.back_to_run("tvf", "tvf", "source", now, old)[1] == []


def test_every_level_that_is_played_goes_back_with_what_decides_whether_it_is():
    """From the schema's own conditions: a level that a setting of its page brings into force goes back with that setting."""
    import re
    looked = 0
    for g, k in sorted(ST.PLAYED_LEVELS):
        f = ST.SCHEMA[g][k]
        if g not in ST.MEASUREMENTS or f.kind != "run":
            continue
        plays = ST.what_plays(g)
        by = {x for x in re.findall(r"(\w+) (?:==|!=|in|not in) ", getattr(f.relevant, "when", "") or "") if x in ST.SCHEMA[g]}
        assert {(g, k), *((g, x) for x in by)} <= set(plays), (g, k, by)
        looked += len(by)
    assert looked > 30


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
    kind, real = type(Controller.__dict__[name]).__name__, getattr(Controller, name)

    def fails(*a, **k):
        j = c.job
        if j is not None and j.state in ("done", "failed", "cancelled") and threading.current_thread() is j.thread:
            hit.append(name)
            raise RuntimeError("made to fail")
        return real(*a[(kind != "function"):], **k)
    monkeypatch.setattr(Controller, name, fails)                 # (called with the controller, or the class, first)
    step = {"meas": "thd", "name": "Tone", "settings": {"thd": {"freq": 440.0, "level": -30.0, "fft": 8192}, "path": {"chan": "Both"}}}
    jid = c.run_recipe(seq(c, "Ends badly", [NOISE, dict(step, ask="Ready?") if asks else step]), show=False)["id"]
    if asks:
        until(lambda: c.job_info(jid)["state"] == "waiting")
        c.continue_job(jid, by="the test")
    assert c.jobs[jid].done.wait(8), "the job never ended"
    c.jobs[jid].thread.join(10)
    assert not c.jobs[jid].thread.is_alive() and not c.lock._is_owned()
    monkeypatch.undo()
    if moved(before, pages(c)):
        assert "settings of the sequence’s steps" in c.error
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
    assert "The project file couldn’t be written" in c.error and "as it was last saved" in c.error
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


def test_a_limit_set_by_hand_during_a_run_is_what_the_page_showed_it_as(c):
    """The step has turned the page to the SNR: what is typed there is an SNR, and the page, graded by the level after the
    run, doesn't judge by it."""
    jid = waiting(c, dict(NOISE, settings={"noise": {"fft": 8192, "grade": SNR}}), THD)
    assert c.settings["noise"]["grade"] == SNR
    c.patch_settings({"limits": {"noise": 70.0, "on": True}}, person=True)
    through(c, jid)
    assert c.settings["noise"]["grade"] == "Level" and c.settings["limits"]["noise"] == 70.0
    assert c.session.data["noiseLimitAs"] == {"limit": 70.0, "level": False}
    b = c.wait_job(c.run("noise")["id"], 60)["runIds"][0]
    assert c.run_record(b)["verdict"] is None and c.results("noise")["ungraded"] == {"L": WHY_SNR}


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
    assert "Noise limit −100.0 dBV" in said and "for noise level, not for SNR" in said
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
    c.patch_settings({"session": {"device": "Named meanwhile"}}, person=True)
    file = json.loads(Path(c.export_setup(str(tmp_path / "s.json"))["path"]).read_text(encoding="utf-8"))["settings"]
    c.save_template("During")
    for s in (c.setup()["settings"], file, c.store.templates()["During"]["settings"]):
        assert (s["thd"]["freq"], s["thd"]["level"], s["noise"]["fft"]) == (440.0, -30.0, 16384)
        assert s.get("session", {}).get("device", "Named meanwhile") == "Named meanwhile"      # (a file holds no details of the device)
        assert s["limits"] == c.settings["limits"]
    refused(c, lambda: c.save_preset("thd", "As it is"))         # (a page preset would hold a step's)
    c.cancel_job(jid)
    c.wait_job(jid, 60)
    assert moved(before, pages(c)) == {"session.device": (before["session"]["device"], "Named meanwhile")}


# -- the saved records -------------------------------------------------------------------------------------------------------------
# "Byte for byte" is after this much is made alike, and no more: every number is rounded to nine figures (the last bits of a
# double differ from one processor to another), and the keys of a date, a time taken and a version are left out (created,
# createdUtc, started, finished, at, when; tookS, seconds; appVersion, version, build). Everything else is digested as saved.
def plain(v):
    """A saved record less its dates, times taken and versions, its figures at nine figures."""
    if isinstance(v, dict):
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
    "by the setting (_held_in_recipe)": ["patch_settings", "patch_project", "post_settings_defaults"],
    "the limits and the verdicts": ["put_limit_rules", "patch_limit_rules", "put_limit_curve", "delete_limit_curve", "post_results_analysis"],
    "the labels of a run": ["put_run_name", "put_run_note", "put_run_annotations"],
    "what the window shows": ["put_view", "put_overlays", "put_reference", "post_run_open", "patch_prefs", "post_alerts_clear", "post_window",
                              "post_window_front", "post_dialog", "post_reveal", "post_selftest", "post_selftest_reads"],
    "what only reads or exports": ["post_recipe_check", "post_recipe_load_preset", "post_recipe_import", "post_recipe_export", "post_dac_signal",
                                   "post_tvf_testfile", "post_run_analyse", "post_runs_export", "post_runs_import", "post_compare_save", "post_run_audio",
                                   "post_run_residual", "post_export_png", "post_report", "post_diagnostics_bundle", "post_setup_export", "post_project_export",
                                   "post_check384_export"],
}
# (of those, the ones answered only while they write nothing, with a body that would write)
IF_IT_ONLY_READS = {"post_recipe_import": {"path": "/x.json"}, "post_run_analyse": {"keep": True}, "post_runs_import": {"path": "/x.zip"}, "post_run_open": {"settings": "run"}}


@pytest.fixture
def api(c, tmp_path):
    from app.client import Client
    from app.server import AppServer
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    client = Client(api_file=tmp_path / "api.json")
    yield lambda method, path, body=None: client.request(method, "/api/v1/" + path, body)
    srv.stop()


def held(ask, *a):
    """The request is answered 409 busy in the words."""
    from app.client import ClientError
    with pytest.raises(ClientError) as e:
        ask(*a)
    assert (e.value.status, e.value.code) == (409, "busy") and HELD in str(e.value), (a, str(e.value))


def test_every_route_that_writes_is_refused_during_a_sequence_but_the_list(c, api):
    from app.server import ROUTES
    from test_api_audit import _route_sample
    free = {n for names in ANSWERED.values() for n in names}
    writes = {n: (m, _route_sample(p)[len("/api/v1/"):]) for m, p, n, _ in ROUTES if m != "GET"}
    assert free <= set(writes) and len(set(writes) - free) > 45
    c.save_preset("thd", "a-name", {"freq": 700.0})
    c.save_template("a-name")
    c.set_parts({"loads": [{"ohms": 4.0, "watts": 1.0}], "dividers": []})
    first = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    jid = waiting(c, THD, NOISE)
    had = copy.deepcopy((c.settings, stored(c), c.store.presets(), c.store.parts(), c.store.templates(), [r["id"] for r in c.runs()], c.hookup))
    for name in sorted(set(writes) - free):
        held(api, *writes[name])
    for name, body in IF_IT_ONLY_READS.items():
        held(api, *writes[name], body)
    assert (c.settings, stored(c), c.store.presets(), c.store.parts(), c.store.templates(), [r["id"] for r in c.runs()], c.hookup) == had
    # on the list, each is answered by its own rules, never in those words
    for name in ("post_run_analyse", "post_run_open", "put_run_note", "put_overlays", "post_recipe_check", "post_setup_export", "post_results_analysis", "post_alerts_clear"):
        m, path = writes[name]
        try:
            api(m, path, {"mode": "as measured"} if name == "post_results_analysis" else {})
        except Exception as e:                                    # noqa: BLE001
            assert HELD not in str(e), name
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
        held(ask, "DELETE", f"runs/{check}")
        held(ask, "POST", "runs/import", {"path": "/x.zip"})
        held(ask, "POST", f"trash/{check}/restore")
        held(ask, "POST", f"runs/{check}/analyse", {"keep": True})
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
                lambda: c.set_fr_curve("Mine", [[20.0, 0.0], [20000.0, 0.0]]), lambda: c.delete_run(a), lambda: c.restore_run(a),
                lambda: c.import_runs(file), lambda: c.set_speaker(None)):
        refused(c, ask)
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
        held(api, *ask)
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
    said = ("The pages have the settings of the sequence’s steps.", "The project file has the settings from before the run")
    assert all(x in c.error for x in said) and any(all(x in e["text"] for x in said) for e in c.session.data["log"])
    # (whatever is saved meanwhile, a label, a limit or another setting among it)
    c.patch_settings({"limits": {"thd": -44.0}}, person=True)
    c.patch_settings({"thd": {"avg": 4}}, person=True)
    c.set_run_name(c.runs()[0]["id"], "Named")
    assert moved(before, pages(c, stored(c))) == {} and stored(c)["limits"]["thd"] == -44.0
    # a new project has none of it, and the project opened again has the settings from before the run
    c.new_project("Another")
    assert c._before_run is None and c.settings["thd"] == ST.defaults()["thd"]
    c.open_project(where)
    assert moved(before, pages(c)) == {} and moved(before, pages(c, stored(c))) == {}
    c.patch_settings({"thd": {"avg": 8}}, person=True)
    assert stored(c)["thd"]["avg"] == 8


# -- Undo to a run's value: everything that decides what is played -----------------------------------------------------------------------------
UNDO_ALL = "Undo puts back everything that decides what this run played."


def test_undo_of_a_level_brings_the_channels_the_attenuation_and_the_output_range_of_the_run(c):
    c.patch_settings({"path": {"chan": "Left", "pad": 0.0}, "thd": {"level": -20.0}, "analyzer": {"outRange": 8}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    was = c.run_record(rid)["settings"]
    c.patch_settings({"path": {"chan": "Both", "pad": 20.0}, "thd": {"level": -40.0, "avg": 4, "win": "Hann", "range": 18}, "analyzer": {"outRange": "Auto"}})
    rows = {(x["group"], x["key"]): x for x in c.all_changes()["thd"]["run"] + c.all_changes()["thd"]["applied"]}
    assert rows[("thd", "level")]["undoWith"] == rows[("path", "chan")]["undoWith"] == UNDO_ALL
    assert "undoWith" not in rows[("thd", "win")] and "undoWith" not in rows[("thd", "range")] and "undoWith" not in rows[("thd", "avg")]
    r = c.revert("thd", group="thd", key="level")
    s = c.settings
    assert (s["thd"]["level"], s["path"]["chan"], s["path"]["pad"], s["analyzer"]["outRange"]) == (-20.0, "Left", 0.0, 8)
    assert E.pad_db(s) == E.pad_db(was) and E.peak_level("thd", s) == E.peak_level("thd", was) and ST.wiring(s["path"]) == ST.wiring(was["path"])
    assert (s["thd"]["win"], s["thd"]["avg"], s["thd"]["range"]) == ("Hann", 4, 18)          # (how it is read goes back by itself)
    assert {"chan", "pad", "outRange"} <= {x["key"] for x in r["with"]} and c.hookup is None      # another hookup: asked again
    c.revert("thd", group="thd", key="win")
    assert c.settings["thd"]["win"] == "Flat top" and c.settings["thd"]["avg"] == 4


def test_undo_of_a_target_in_watts_brings_the_load_it_was_into(c):
    c.patch_settings({"thd": {"drive": "Output watts", "outW": 0.01}, "session": {"load": 8.0, "loadWatts": 25.0}})
    confirm(c)
    c.wait_job(c.run("thd")["id"], 60)
    c.patch_settings({"thd": {"drive": "Generator"}, "session": {"load": 100.0, "loadWatts": 5.0}})
    c.revert("thd", group="thd", key="drive")
    assert (c.settings["thd"]["drive"], c.settings["session"]["load"], c.settings["session"]["loadWatts"]) == ("Output watts", 8.0, 25.0)


def test_undo_never_raises_the_generator_level_limit_nor_allows_an_open_circuit(c):
    was, now = ST.defaults(), ST.defaults()
    was["session"]["ceiling"], was["zout"]["openOk"], was["path"]["extMaxV"] = ST.SCHEMA["session"]["ceiling"].hi, True, 1000.0
    for m in ST.MEASUREMENTS:
        for g, k in ST.what_plays(m):
            got, _ = ST.back_to_run(m, g, k, now, was)
            assert not {("session", "ceiling"), ("zout", "openOk"), ("path", "extMaxV")} & (set(got) - {(g, k)}), (m, g, k)


def test_undo_is_not_offered_where_the_run_did_not_save_what_decides_what_it_played(c):
    c.patch_settings({"path": {"pad": 0.0}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    p = Path(c.session.path) / "runs" / f"{rid}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    del rec["settings"]["path"]["pad"]
    p.write_text(json.dumps(rec), encoding="utf-8")
    c.patch_settings({"thd": {"level": -40.0, "win": "Hann"}})
    had = copy.deepcopy(c.settings)
    row = next(x for x in c.all_changes()["thd"]["run"] if x["key"] == "level")
    assert ST.SCHEMA["path"]["pad"].label in row["noUndo"] and "undoWith" not in row
    with pytest.raises(ApiError) as e:
        c.revert("thd", group="thd", key="level")
    assert (e.value.status, e.value.code) == (409, "run_unsaved") and c.settings == had
    c.revert("thd", group="thd", key="win")                       # (a reading's setting needs none of it)
    assert c.settings["thd"]["win"] == "Flat top"


def test_the_row_says_what_undo_brings_with_it_and_gives_the_reason_in_place_of_a_button_where_there_is_none(c, tmp_path):
    from test_changed_column_window import text
    from test_window_js import window_js
    c.patch_settings({"path": {"pad": 0.0}})
    confirm(c)
    rid = c.wait_job(c.run("thd")["id"], 60)["runIds"][0]
    c.patch_settings({"thd": {"level": -40.0, "win": "Hann"}, "path": {"chan": "Left"}})
    schema = _schema(c)

    def rows():
        col = window_js(tmp_path, "QA.S.server.view.page = 'thd'; return QA.panels('thd');", c.state(), schema, {})
        return {k: col[col.index(f'data-chg="thd.{k}"'):].split('<div class="was">')[1].split("</div>")[0] for k in ("level", "win")}
    got = rows()
    assert UNDO_ALL in text(got["level"]) and 'data-act="revert-one" data-g="thd" data-k="level"' in got["level"]
    assert UNDO_ALL not in text(got["win"]) and 'data-act="revert-one"' in got["win"]
    _without(c, rid, ("path", "pad"))
    got = rows()
    why = f"Undo is not available because this run did not save “{ST.SCHEMA['path']['pad'].label}”, which goes with this setting."
    assert why in text(got["level"]) and "<button" not in got["level"] and UNDO_ALL not in text(got["level"])
    assert 'data-act="revert-one"' in got["win"]


def test_every_setting_of_every_measurement_is_in_exactly_one_of_the_three():
    """Decides what is played, only how the result is taken or read, only what is shown. The first is written out here, so that a
    setting added later has to be put in one of them."""
    groups = [*ST.MEASUREMENTS, "path", "analyzer"]
    for g in groups:
        for k, f in ST.SCHEMA[g].items():
            assert ST.decides(g, k) in ("played", "read", "shown"), (g, k)
            assert (ST.decides(g, k) == "shown") == (f.kind in ("view", "label")) and (f.kind != "analysis" or ST.decides(g, k) == "read"), (g, k)
    got = {g: " ".join(k for k in ST.SCHEMA[g] if ST.decides(g, k) == "played") for g in groups}
    assert got == PLAYED, {g: (set(got[g].split()) ^ set(PLAYED.get(g, "").split())) for g in groups if got[g] != PLAYED.get(g)}
    read = {g: " ".join(k for k, f in ST.SCHEMA[g].items() if f.kind == "run" and ST.decides(g, k) == "read") for g in groups}
    assert {g: v for g, v in read.items() if v} == READ_ONLY


# (each page's settings that need a new run, by what they decide)
PLAYED = {
    "thd": "wave freq round level drive outV outW fft xtalk release snr",
    "fr": "method start stop level emph emphTop drive outV outW len fade sweeps noise periodic nfft ppo dwell",
    "noise": "outputs",
    "tvf": "source steadiness listen quiet silence emph emphTop start stop pts perOct count list nest spacing level drive outV outW dwell regulate approach settle settleFloor settleOn fft floor fftMode",
    "tvl": "freq from to drive fromV toV fromW toW step plan list nest stopAt dwell settle settleFloor settleOn fft floor",
    "xtalk": "start stop method pts level drive outV outW dwell fft len",
    "zout": "side rs load2 start stop pts level drive outV outW dwell fft",
    "cmrr": "start stop pts level dwell fft method",
    "wave": "shape freq drive vpp outVpp fft",
    "imd": "std f1 f2 ratio kind tf1 tf2 tf3 tl2 tl3 lowTone mtDensity mtSpacing mtCount mtExtra mode fStart fStop fPts drive level outV outW from to fromV toV fromW toW step stopAt floor fft",
    "maxout": "mode freq start stop pts metric target startLevel top fft hold confirm",
    "trend": "signal freq level by duration every fft",
    "pop": "duration",
    "gen": "signal freq level f2 ratio on period down modHz depth deviation file phaseR polR noiseTop duration fft",
    "imp": "start stop level len",
    "wf": "source carrier duration level rate depth",
    "dac": "source device player format rate bits inputBits dsdRate transport dsdFile dither zero profile modDither seed level threeTones acquisitionS checks formats",
    "nmod": "what",
    "oob": "what",
    "lowlevel": "what offsetPlan offset toneAt",
    "jtest": "bits",
    "path": "mode out in chan pad extL extR",
    "analyzer": "rate capture384 outRange",
}
READ_ONLY = {
    "thd": "range avg",
    "fr": "range navg",
    "noise": "range fft avg floors settleTime input inputOhms",
    "tvf": "range avg",
    "tvl": "range avg",
    "xtalk": "range",
    "zout": "openOk range",
    "cmrr": "range",
    "wave": "range avg",
    "imd": "range",
    "maxout": "range",
    "trend": "what range win band lo hi weight weightUser",
    "pop": "range",
    "gen": "range avg",
    "imp": "range",
    "wf": "range",
    "dac": "capture settleS",
    "path": "extMaxV",
    "analyzer": "settle relock",
}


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
    c.open_run(out["keptAs"])
    why = "this run did not save “Load power rating”"
    row = next(x for x in c.all_changes()["thd"]["run"] if x["key"] == "load")
    assert why in row["noUndo"]
    with pytest.raises(ApiError) as e:
        c.revert("thd", group="session", key="load")
    assert e.value.code == "run_unsaved" and c.settings["session"]["loadWatts"] == 100.0
    again = RA.for_app(c, out["keptAs"], {})                      # and it is worked out again as it was
    assert again["sameAsKept"] is True, again["differences"]
    # a copy that an earlier version saved holds the defaults that it filled in, listed as assumed: still not the run's
    p = Path(c.session.path) / "runs" / f"{out['keptAs']}.json"
    rec["settings"]["session"]["loadWatts"] = 0.0
    p.write_text(json.dumps(rec), encoding="utf-8")
    assert why in next(x for x in c.all_changes()["thd"]["run"] if x["key"] == "load")["noUndo"]
    with pytest.raises(ApiError) as e:
        c.revert("thd", group="session", key="load")
    assert e.value.code == "run_unsaved" and c.settings["session"]["loadWatts"] == 100.0


def test_a_step_size_that_a_custom_list_doesn_t_use_is_not_missed(c):
    c.patch_settings({"tvl": {"plan": "Custom", "list": "-40, -30", "fft": 8192}})
    confirm(c)
    rid = c.wait_job(c.run("tvl")["id"], 60)["runIds"][0]
    _without(c, rid, ("tvl", "step"))
    c.patch_settings({"tvl": {"plan": "Steps", "from": -20.0, "to": -10.0, "step": 10.0}})
    c.revert("tvl", group="tvl", key="plan")
    assert (c.settings["tvl"]["plan"], c.settings["tvl"]["list"]) == ("Custom", "-40, -30")
    # (a run in steps did use it)
    c.patch_settings({"tvl": {"plan": "Steps", "from": -20.0, "to": -10.0, "step": 10.0}})
    confirm(c)
    rid = c.wait_job(c.run("tvl")["id"], 60)["runIds"][0]
    _without(c, rid, ("tvl", "step"))
    c.patch_settings({"tvl": {"plan": "Custom"}})
    with pytest.raises(ApiError) as e:
        c.revert("tvl", group="tvl", key="plan")
    assert e.value.code == "run_unsaved" and "Step size" in e.value.message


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
