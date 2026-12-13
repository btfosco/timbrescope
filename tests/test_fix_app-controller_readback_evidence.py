"""A direct stream plays only on a read-back taken with it running that shows every condition of [design 6.1]
[design 4.2, steps 8 and 9]: a read-back that can't be had is no evidence, so it refuses the next play; and the
read-back kept in the run's record at the start is the one judged, so a mismatch it records is never let through by a
second read-back taken after it.

Demo mode only: the simulated analyzer and the simulated DACs; nothing plays to the computer's audio devices."""
import dataclasses

import pytest

import dac.native as N
from app import dacsource as DS
from dac.errors import Refused
from tests.test_dac_app_acquire import SLOW, _analyzer, _ctx, _settings


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _watch(monkeypatch, seen, readback):
    real_open = DS._open

    def opened(ctx, d):
        sink, stream, owned, tmp = real_open(ctx, d)
        seen.update(stream=stream, plays=0, reads=0)
        real_play, real_readback = stream.play, stream.readback

        def play(*a, **kw):
            seen["plays"] += 1
            return real_play(*a, **kw)

        def read():
            seen["reads"] += 1
            return readback(seen, real_readback)
        monkeypatch.setattr(stream, "play", play)
        monkeypatch.setattr(stream, "readback", read)
        return sink, stream, owned, tmp
    monkeypatch.setattr(DS, "_open", opened)


def test_a_read_back_that_cannot_be_had_refuses_the_next_play(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SLOW, acquisitionS=0.3, zero="Dither alone (AES17)")
    assert len(DS.plans("noise", s)) > 1
    seen = {}

    def readback(seen, real):
        if seen["plays"]:                              # after the first part has played, the device can't be read
            raise Refused("no_readback", "The device can't be read back.")
        return real()
    _watch(monkeypatch, seen, readback)
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(_ctx(qa, s, tmp_path), "noise")
    assert seen["plays"] == 1, "the stream played again with nothing read back"
    assert e.value.code == "no_readback"
    assert seen["stream"].closed


def test_the_read_back_recorded_at_the_start_is_the_one_judged(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SLOW, acquisitionS=0.3, zero="Dither alone (AES17)")
    seen = {}

    def readback(seen, real):
        rb = real()
        if seen["reads"] == 1:                         # the first read-back shows sole use lost; later ones don't
            return dataclasses.replace(rb, sole_use=False)
        return rb
    _watch(monkeypatch, seen, readback)
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(_ctx(qa, s, tmp_path), "noise")
    assert seen["plays"] == 0, "a run played whose recorded read-back showed sole use lost"
    assert e.value.code == "dac_device_busy" and e.value.details.get("condition") == "sole_use"
    assert seen["stream"].closed
