"""[design T3] ([design 13.3], clock offsets) at the level of the procedures for tones at 20 Hz, 41 Hz and 20 kHz
(aes17.response and aes17.thdn_vs_freq against the 997 Hz reference), at every offset of dac.thresholds.OFFSETS_PPM.

T3 asks for "tones at 20 Hz, 41 Hz, 997 Hz and 20 kHz" across the offsets; tests/test_dac_run.py takes 20 Hz, 41 Hz
and 20 kHz at 0 and -1000 ppm only. Every DAC here drifts (0.01 ppm/s) and wanders (0.01 ppm under 0.3 Hz), as in
tests/test_dac_cover_t3.py, whose helpers this file uses.

Each figure is held against the 0 ppm case's within the tolerance fixed for its kind (the thresholds'
OFFSET_TOL_TONE_DB for the response, OFFSET_TOL_NOISE_DB for THD+N). The test can fail: it also analyses the 997 Hz
and 20 kHz parts at +50 ppm as if on one clock, and those depart. One test, so its parts are made once, never again on
another worker.

The rest of T3's families, at every offset too: tests/test_dac_cover_t3_other.py (crosstalk, idle noise, low-level
noise modulation, the tone on an offset) and tests/test_dac_cover_t3_lin.py (gain non-linearity and X5's linearity);
split from this file so that each stays under 20 seconds."""
import math

import numpy as np
import pytest

from dac import meas
from dac import thresholds as T
from dac.sim.dac import filter_response
from test_dac_cover_t3 import RATE, _native_dir, dac_at, departures, inp, made, sine, value  # noqa: F401

TONE_OFFSETS = tuple(float(p) for p in T.OFFSETS_PPM)
assert TONE_OFFSETS[0] == 0.0
TONES_HZ = (20.0, 41.0, 20000.0)


# ---- tones at 20 Hz, 41 Hz and 20 kHz --------------------------------------------------------------------------------

_TONE_SIGS = {}


def tone_figures(ppm, single_clock=False):
    if not _TONE_SIGS:
        _TONE_SIGS.update({f: sine(-20.0, f) for f in (997.0,) + TONES_HZ})
    parts = {f"f:{f:g}:-20": made(f"f:{f:g}:-20", s, dac_at(ppm), single_clock=single_clock)
             for f, s in _TONE_SIGS.items()}
    resp = meas.run("aes17.response", inp(parts))
    tvf = meas.run("aes17.thdn_vs_freq", inp(parts))
    out = {}
    for ch in "LR":
        for f in TONES_HZ:
            out[f"response:{f:g}:{ch}"] = (value(resp, f"response:{f:g}", ch), T.OFFSET_TOL_TONE_DB)
        for f in (997.0,) + TONES_HZ:
            out[f"thdn:{f:g}:{ch}"] = (value(tvf, f"thdn:{f:g}:-20", ch), T.OFFSET_TOL_NOISE_DB)
    return out


def _split(figs):
    return [(c, {k: v for k, (v, _) in f.items()}) for c, f in figs], {k: t for k, (_, t) in figs[0][1].items()}


def test_t3_tones_at_20_41_and_20000_hz_hold_at_more_offsets():
    """[design T3]: the response at 20 Hz, 41 Hz and 20 kHz against 997 Hz [AES17 6.2.3], within the tone's tolerance
    (0.01 dB, [design 15.2]), and THD+N at each, within the noise's, at every offset of OFFSETS_PPM with drift and
    wander; the figure held alike is the filter's own response. The comparison can fail: the 997 Hz and 20 kHz parts at
    +50 ppm analysed as if on one clock depart (one test, so its parts are made once)."""
    assert set(TONE_OFFSETS) == {float(p) for p in T.OFFSETS_PPM}
    tones = [(ppm, tone_figures(ppm)) for ppm in TONE_OFFSETS]
    figs, tol = _split(tones)
    bad = departures(figs, tol)
    assert not bad, bad
    ref = abs(filter_response("sharp", np.array([997.0]), RATE)[0])
    for f in TONES_HZ:
        want = 20.0 * math.log10(abs(filter_response("sharp", np.array([f]), RATE)[0]) / ref)
        for ch in "LR":
            assert figs[0][1][f"response:{f:g}:{ch}"] == pytest.approx(want, abs=0.02), (f, ch)

    parts = {f"f:{f:g}:-20": made(f"f:{f:g}:-20", _TONE_SIGS[f], dac_at(50.0), single_clock=True)
             for f in (997.0, 20000.0)}
    resp = meas.run("aes17.response", inp(parts))
    tvf = meas.run("aes17.thdn_vs_freq", inp(parts))
    got = {"response:20000:L": value(resp, "response:20000", "L"), "thdn:997:L": value(tvf, "thdn:997:-20", "L")}
    assert {b[0] for b in departures([figs[0], (50.0, got)], tol)} == set(got)
