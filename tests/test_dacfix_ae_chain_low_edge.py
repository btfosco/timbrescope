"""The two methods check's time-domain chain (dac.meas.checks.time_chain) at the bottom of the band. AES17's standard
low-pass is flat within ±0.1 dB from 20 Hz to the band-edge, both ends included [AES17 5.2.5], and the band sums read a
line at 20 Hz whole; so does the chain where the record is long enough for a filter that can. On a shorter one it keeps
its shorter filter, half-way down at 20 Hz, and a line there that alone sets the two methods apart leaves the check
unable to tell: never "failed" for it, and never "confirmed" on a filter that stops less."""
import dataclasses
import math

import numpy as np
import pytest

from dac import filters as F
from dac import meas
from dac import signals
from dac.meas import checks as K
from dac.model import spec
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _inp, _native_dir, _part  # noqa: F401  (the fixture builds in a temp folder)

FS = 192000
EDGE = F.LOWPASS_EDGE_HZ


def _gain_db(h, f):
    return 20.0 * math.log10(abs(np.sum(h * np.exp(-2j * np.pi * f * np.arange(len(h)) / FS))) + 1e-30)


def _long():
    return K.chain_band_fir(float(FS), K.LOW_HZ, EDGE, K.CHAIN_LOW_TRANSITION_HZ, whole_lo=True)


def _short():
    return K.chain_band_fir(float(FS), K.LOW_HZ, EDGE)


@pytest.mark.parametrize("f", (20.0, 20.5, 25.0, 40.0, 100.0, 1000.0, EDGE))
def test_the_long_filter_is_flat_from_20_hz_to_the_band_edge(f):
    assert abs(_gain_db(_long(), f)) < 0.002


@pytest.mark.parametrize("f", (0.0, 5.0, 10.0, 20050.0, 24000.0))
def test_both_filters_stop_80_db_outside_the_band(f):
    """A line at 10 Hz passed at half its amplitude through the filter that was flat from 20 Hz at the short one's
    length, and DC 45 dB down."""
    assert _gain_db(_long(), f) < -79.0
    assert f in (5.0, 10.0) or _gain_db(_short(), f) < -79.0
    assert _gain_db(_short(), 10.0) < -23.0


def test_the_short_filter_is_the_one_a_short_record_always_had():
    h = _short()
    assert len(h) == 26099 and abs(_gain_db(h, 20.0) - 20.0 * math.log10(0.5)) < 0.01
    assert max(abs(_gain_db(h, f)) for f in (40.0, 60.0, 100.0, 300.0, 1000.0, EDGE)) < 0.002


@pytest.mark.parametrize("lo", (0.0, -1.0))
def test_a_band_from_0_hz_has_no_lower_edge(lo):
    for whole in (False, True):
        h = K.chain_band_fir(float(FS), lo, EDGE, K.CHAIN_LOW_TRANSITION_HZ if whole else K.CHAIN_TRANSITION_HZ,
                             whole_lo=whole)
        assert np.all(np.isfinite(h)) and abs(_gain_db(h, 0.0)) < 0.002


def _with_low_line(periods, f0=20.0, dbfs=-40.0):
    """997 Hz at -1 dBFS from a 2 V DAC in periods of a second, with a line at f0 added to its remainder."""
    part = _part("t1", signals.make(spec("sine", 48000, bits=24, level=-1.0, freq=997.0)),
                 SimulatedDac(filter="sharp", noise_v=2e-6, full_scale_v=2.0), fs=FS, noise_dbv=-150.0, periods=periods)
    v = 2.0 * math.sqrt(2.0) * 10.0 ** (dbfs / 20.0)
    line = v * np.sin(2.0 * np.pi * f0 * np.arange(len(part.grid.left)) / part.grid.fs + 0.4)
    grid = dataclasses.replace(part.grid, left=part.grid.left + line, right=part.grid.right + line)
    return dataclasses.replace(part, grid=grid, split=dataclasses.replace(
        part.split, remainder={c: part.split.remainder[c] + line for c in "LR"}))


def _check(part):
    res = meas.run("checks.k5_chain", _inp({"t1": part}))
    return res, res.checks[0]


def test_a_line_at_20_hz_is_read_whole_on_a_long_record():
    """-40 dBFS under a tone at -1 dBFS: -39.0 dB by hand, by both methods."""
    res, c = _check(_with_low_line(3))
    assert c.word == "confirmed", c.detail
    for ch in "LR":
        assert res.reading("k5Chain:thdn:t1", ch).value == pytest.approx(-39.0, abs=0.02)
        assert "too short" not in " ".join(res.reading("k5Chain:thdn:t1", ch).notes)


@pytest.mark.parametrize("f0", (20.0, 27.0))
def test_on_a_short_record_such_a_line_leaves_the_check_unable_to_tell(f0):
    res, c = _check(_with_low_line(1, f0))
    assert c.word == "cannot tell", c.detail
    assert f"the strongest is at {f0:g} Hz" in c.detail and "too short for a filter" in c.detail, c.detail
    assert c.reason == "low-line-short-record", c.reason
    if f0 == 20.0:                                   # half its amplitude through the short filter: 6.02 dB
        assert res.reading("k5Chain:thdn:t1", "L").value == pytest.approx(-39.0 - 6.02, abs=0.02)
    assert "flat only from 40 Hz up" in " ".join(res.reading("k5Chain:thdn:t1", "L").notes)


def test_a_fault_beside_such_a_line_still_fails(monkeypatch):
    """The chain's notch 1 % off the tone as well: without the line the two still differ, so the check fails."""
    orig = K.chain_notch_ir
    monkeypatch.setattr(K, "chain_notch_ir", lambda fs, f0, q: orig(fs, f0 * 1.01, q))
    _, c = _check(_with_low_line(1))
    assert c.word == "failed" and "disagree" == c.reason, c.detail


def test_a_short_record_without_such_a_line_is_confirmed_as_before():
    _, c = _check(_with_low_line(1, dbfs=-160.0))
    assert c.word == "confirmed" and "can't be compared" not in c.detail, c.detail
