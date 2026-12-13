"""A DAC's capture is held to the analyzer's input limit as a block the analyzer played is (docs/api.md, the rules,
item 3): the first record that reads more than 40.5 V peak on an input stops the run there, the DAC's stream stopped
and no other file asked for, and the hookup is withdrawn, so nothing plays to the DAC again until it is confirmed
afresh.

Demo mode throughout: a Controller over the simulated analyzer (unpaced) and the simulated DACs, one of them made to
put about 71 V peak on the inputs (60 V RMS at full scale, the first part at -1.5 dBFS: 60 x 10^(-1.5/20) x sqrt(2))."""
import time

import pytest

import dac.native as N
import dac.sim.presets as PR
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from app.controller import Controller
from app.store import Store

SLOW = "sim-slow-filter"
QUICK = {"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0}}
LOUD_V = 60.0                    # RMS at full scale: -1.5 dBFS is 71 V peak, past the 40 V peak the inputs are held to


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("DAC")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def _wait(c, jid, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.01)
    raise AssertionError(c.job_info(jid))


def _two_loud_parts(monkeypatch):
    """A DAC run of two parts (t1 at -1 dB re L1, then t20), analysed to a stub."""
    was = E.needs_tone
    monkeypatch.setattr(E, "needs_tone", lambda m, s: False if (m in ST.DAC_CAPABLE and ST.dac_digital(s)) else was(m, s))
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: [
        p for p in plans("thd", s, l1_dbfs=l1_dbfs) if p.name in ("t1", "t20")])
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})


def _checked(c):
    res = {"summary": "", "checks": [], "channels": {"L": {}, "R": {}},
           "dac": {"record": {"l1Dbfs": -0.5, "l2V": 1.99}, "paths": [], "l1Dbfs": -0.5, "l2V": 1.99}}
    c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), res, None)


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def _withdrawn(c, j):
    assert j["state"] == "failed", j
    assert "40 V peak" in (j.get("error") or ""), j
    assert not c.hookup_info()["confirmed"]
    assert "inputLimit" in c.alerts
    assert any(e["text"].startswith("Hookup withdrawn: IN") for e in c.log())


def test_a_dac_stream_past_the_inputs_limit_stops_at_once_and_withdraws_the_hookup(ctl, monkeypatch):
    _two_loud_parts(monkeypatch)
    plays = []

    def acquire(ctx):
        ctx.qa.transport.source.full_scale_v = LOUD_V          # the held stream's DAC, attached to the analyzer
        play = ctx.sink.play

        def counted(feed, loop=False):
            plays.append(1)
            return play(feed, loop)
        ctx.sink.play = counted
        try:
            return DS.acquire(ctx, "noise")
        finally:
            del ctx.sink.play
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    ctl.patch_settings({"dac": {"source": "Audio device", "device": SLOW, "acquisitionS": 0.25}})
    _checked(ctl)
    _confirm(ctl)
    j = _wait(ctl, ctl.run("noise", show=False)["id"])
    _withdrawn(ctl, j)
    assert plays == [1]                                         # the second part never played


def test_a_test_file_past_the_inputs_limit_stops_before_another_file_is_asked_for(ctl, monkeypatch):
    _two_loud_parts(monkeypatch)
    monkeypatch.setitem(E.ACQUIRE, "noise", lambda ctx: DS.acquire(ctx, "noise"))

    def loud(make):
        def made():
            dac = make()
            dac.full_scale_v = LOUD_V
            return dac
        return made
    monkeypatch.setattr(PR, "DEMO_DACS", [(dev, loud(mk)) for dev, mk in PR.DEMO_DACS])
    # the person plays the files: asked for file by file (the demo's player stands in for them)
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them", "acquisitionS": 0.25},
                        "analyzer": {"rate": 192000}})
    _checked(ctl)
    _confirm(ctl)
    j = _wait(ctl, ctl.run("noise", show=False)["id"])
    _withdrawn(ctl, j)
    asked = [e for e in ctl.log() if "simulated player plays file" in e["text"]]
    assert len(asked) == 1, [e["text"] for e in asked]          # file 2 was never asked for


def test_a_test_file_the_program_plays_past_the_inputs_limit_stops_the_player_and_plays_nothing_more(ctl, monkeypatch):
    from app import dacplayer as DP
    _two_loud_parts(monkeypatch)
    monkeypatch.setitem(E.ACQUIRE, "noise", lambda ctx: DS.acquire(ctx, "noise"))

    def loud(make):
        def made():
            dac = make()
            dac.full_scale_v = LOUD_V
            return dac
        return made
    monkeypatch.setattr(PR, "DEMO_DACS", [(dev, loud(mk)) for dev, mk in PR.DEMO_DACS])
    plays, stops = [], []
    play, stop = DP.SimulatedPlayer.play, DP.SimulatedPlayer.stop

    def counted(self, path, **kw):
        plays.append(path)
        return play(self, path, **kw)

    def stopped(self):
        stops.append(len(plays))
        return stop(self)
    monkeypatch.setattr(DP.SimulatedPlayer, "play", counted)
    monkeypatch.setattr(DP.SimulatedPlayer, "stop", stopped)
    ctl.patch_settings({"dac": {"source": "Test files", "acquisitionS": 0.25}, "analyzer": {"rate": 192000}})
    _checked(ctl)
    _confirm(ctl)
    j = _wait(ctl, ctl.run("noise", show=False)["id"])
    _withdrawn(ctl, j)
    assert "the player was stopped, and nothing more plays" in j["error"]
    assert len(plays) == 1 and stops and stops[-1] == 1          # the second part never played; the first was stopped
