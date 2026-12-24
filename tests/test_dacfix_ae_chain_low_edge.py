"""The two methods check's time-domain chain (dac.meas.checks.time_chain) at 20 Hz. AES17's standard low-pass is flat
within ±0.1 dB from 20 Hz to the band-edge, both ends included [AES17 5.2.5], and the band sums read a line at 20 Hz
whole; so must the chain they are checked against, or the check fails on a tone at 20 Hz that both read rightly."""
import math

import numpy as np
import pytest

from dac import filters as F
from dac import signals
from dac.meas import checks as K
from dac.model import spec
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _inp, _native_dir, _part  # noqa: F401  (the fixture builds in a temp folder)

FS = 192000
EDGE = F.LOWPASS_EDGE_HZ


def _gain_db(f):
    h = K.chain_band_fir(float(FS), K.LOW_HZ, EDGE)
    return 20.0 * math.log10(abs(np.sum(h * np.exp(-2j * np.pi * f * np.arange(len(h)) / FS))) + 1e-30)


@pytest.mark.parametrize("f", (20.0, 20.5, 25.0, 40.0, 1000.0, EDGE))
def test_the_chain_is_flat_from_20_hz_to_the_band_edge(f):
    assert abs(_gain_db(f)) < F.LOWPASS_FLAT_DB


def test_the_chain_still_stops_dc_and_is_no_longer_than_before():
    """The record's mean is taken off before it; a longer filter would leave a short record too little to read."""
    assert _gain_db(0.0) < -K.CHAIN_LOW_STOP_DB
    assert len(K.chain_band_fir(float(FS), K.LOW_HZ, EDGE)) == 26099


def test_both_methods_read_a_line_at_20_hz_alike():
    dac = SimulatedDac(filter="sharp", noise_v=1e-7, full_scale_v=2.0, idle_tone={"base_hz": 20.0, "dbfs": -40.0})
    part = _part("t1", signals.make(spec("sine", 48000, bits=24, level=-1.0, freq=997.0)), dac, fs=FS,
                 noise_dbv=-150.0, periods=2)
    for ch in "LR":
        f = {x["fig"]: x for x in K._k5_figures(_inp({"t1": part}), "t1", part, ch)}["thdn"]
        assert f["chain"] == pytest.approx(f["bands"], abs=K.CHAIN_AGREE_DB), ch
