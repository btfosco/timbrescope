"""A held DAC stream plays only while the device still reads back as opened [design 4.2, steps 8 and 9]: everything is
read back with the stream running, and again at the end of every reading, and a mismatch is a refusal. Sole use lost
between two runs, or while a reading is taken, must stop the next play.

Demo mode only: the simulated analyzer and the simulated DACs; nothing plays to the computer's audio devices."""
import pytest

import dac.native as N
from app import dacsource as DS
from app import engine as E
from app.controller import ApiError
from tests.test_dac_app_acquire import SLOW, _analyzer, _ctx, _settings
from tests.test_dac_controller import _register_like, checked, confirm, ctl, digital, wait_state  # noqa: F401

ANOTHER_PROGRAM = "another program"        # an owner that is not this session's stream: another program holds it


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def test_sole_use_lost_between_two_runs_refuses_the_next_before_it_plays(ctl, monkeypatch):
    _register_like(monkeypatch)
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if p.name == "t60"])
    monkeypatch.setitem(E.ACQUIRE, "noise", lambda ctx: DS.acquire(ctx, "noise"))
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    digital(ctl, device=SLOW, acquisitionS=0.25)
    checked(ctl)
    confirm(ctl)
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    held = ctl._dac_held
    stream = held["stream"]
    plays = []
    real_play = stream.play
    monkeypatch.setattr(stream, "play", lambda *a, **kw: (plays.append(1), real_play(*a, **kw))[1])
    held["sink"].set_state(SLOW, sole_use=ANOTHER_PROGRAM)        # another program takes the device between the runs
    try:
        job = ctl.run("noise")
    except ApiError as e:
        refused = e
    else:
        refused = None
        j = wait_state(ctl, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] != "done", "a run played on a device whose sole use was lost"
    assert plays == [], "the held stream played after sole use was lost"
    assert refused is not None and refused.code == "dac_device_busy" and refused.extra.get("condition") == "sole_use"
    assert "Sole use" in refused.message


def test_sole_use_lost_during_a_reading_refuses_before_the_next_play(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SLOW, acquisitionS=0.3, zero="Dither alone (AES17)")
    assert len(DS.plans("noise", s)) > 1                          # a reading follows the one in which it is lost
    seen = {}
    real_open = DS._open

    def opened(ctx, d):
        sink, stream, owned, tmp = real_open(ctx, d)
        seen.update(sink=sink, stream=stream, plays=0, after=0)
        real_play = stream.play

        def play(*a, **kw):
            seen["plays"] += 1
            if seen.get("lost"):
                seen["after"] += 1
            return real_play(*a, **kw)
        monkeypatch.setattr(stream, "play", play)
        return sink, stream, owned, tmp
    monkeypatch.setattr(DS, "_open", opened)
    real_record = qa.record

    def record(*a, **kw):
        rec = real_record(*a, **kw)
        if "sink" in seen and seen["plays"] and not seen.get("lost"):
            seen["sink"].set_state(SLOW, sole_use=ANOTHER_PROGRAM)   # taken by another program while the reading runs
            seen["lost"] = True
        return rec
    monkeypatch.setattr(qa, "record", record)
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(_ctx(qa, s, tmp_path), "noise")
    assert seen.get("lost") and seen["after"] == 0, "the stream played again after sole use was lost"
    assert e.value.code == "dac_device_busy" and e.value.details.get("condition") == "sole_use"
    assert seen["stream"].closed                                  # the stream opened for the run is given back
