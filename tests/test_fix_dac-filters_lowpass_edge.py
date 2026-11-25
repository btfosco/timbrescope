"""[AES17 5.2.5]: the standard low-pass is flat within ±0.1 dB from 20 Hz to 20 kHz, 20 kHz included, and at least
60 dB down above 24 kHz. A band sum shares the bins at its ends by their cells, which reads a line at the band-edge
about 3 dB down; read as the low-pass, a line at the band-edge is in the passband whole, on both paths of the split
(the exact spectrum of a period average, and the remainder read through a window). Simulated DAC only."""
import math

import numpy as np
import pytest

from dac import filters as F
from dac import meas, signals
from dac.clock import coherent as C
from dac.model import Split, spec
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _inp, _native_dir, _part  # noqa: F401  (the fixture builds in a temp folder)

FS = 192000
PERIOD = 9600                    # 20 Hz bins of the period: 20 kHz on a bin, as on a period's grid
N = PERIOD * 40


def _db(x):
    return 10.0 * math.log10(x)


def _split(x, where):
    z = np.zeros(N)
    coh = {"L": x if where == "coherent" else z, "R": z}
    rem = {"L": x if where == "remainder" else z, "R": z}
    return Split(method="period-average", lines={"L": [], "R": []}, coherent=coh, remainder=rem)


def _line(f):
    t = np.arange(N) / FS
    return math.sqrt(2.0) * np.sin(2.0 * np.pi * f * t + 0.3)      # 1 V RMS: 1 V^2


@pytest.mark.parametrize("where", ["coherent", "remainder"])
def test_the_low_pass_meets_its_template_on_both_paths(where):
    fs_ = [20.0, 1000.0, 19900.0, 19990.0, 19999.0, 20000.0, 24020.0, 30000.0, 60000.0]
    g = [C.band_sum(_split(_line(f), where), "L", F.LOWPASS_LO_HZ, F.LOWPASS_EDGE_HZ, fs=FS, lowpass=True)
         for f in fs_]
    assert abs(_db(g[fs_.index(20000.0)])) <= F.LOWPASS_FLAT_DB
    assert F.lowpass_template_ok(np.array(fs_), np.maximum(np.array(g), 1e-30))


@pytest.mark.parametrize("where", ["coherent", "remainder"])
def test_a_plain_band_still_shares_its_end_bins(where):
    # where a noise bandwidth is meant (third octaves, guard bands, adjoining segments) the ends stay fixed in hertz
    g = C.band_sum(_split(_line(20000.0), where), "L", F.LOWPASS_LO_HZ, F.LOWPASS_EDGE_HZ, fs=FS)
    assert g < 0.6


def test_idle_noise_reads_an_idle_tone_at_the_band_edge_whole():
    # [AES17 6.4.2]: idle channel noise through the standard low-pass and the CCIR-RMS weighting. An idle tone at the
    # band-edge, 20 kHz, is in the low-pass's passband: it reads as its own power through the weighting, within the
    # clause's 0.1 dB (the DAC's own noise 30 dB and more under it)
    tone_dbfs = -80.0
    full_scale_v = 2.0
    for f in (20000.0, 19000.0):
        dac = SimulatedDac(filter="sharp", noise_v=1e-7, full_scale_v=full_scale_v,
                           idle_tone={"base_hz": f, "dbfs": tone_dbfs})
        zero = signals.make(spec("zero", 48000, bits=24, zero="dither"))
        res = meas.run("aes17.idle_noise", _inp({"zero": _part("zero", zero, dac, fs=FS, noise_dbv=-150.0)}))
        want = 20.0 * math.log10(full_scale_v) + tone_dbfs + _db(float(F.weighting("CCIR-RMS", np.array([f]))[0]))
        for ch in ("L", "R"):
            got = res.reading("idleNoise", ch).value
            assert got == pytest.approx(want, abs=F.LOWPASS_FLAT_DB), (f, ch)
