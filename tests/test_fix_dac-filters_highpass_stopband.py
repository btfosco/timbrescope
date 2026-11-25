"""dac.filters.highpass_template_ok: AES17's high-pass stop band for a 20 kHz band-edge runs from 20 Hz to below
20 kHz [AES17 5.2.6]; below 20 Hz the clause asks nothing, so a response passing there still meets the template."""
import numpy as np

from dac import filters as F


def _response(f, gain_at):
    g = F.highpass_mask(f)
    for hz, gain in gain_at.items():
        g[np.isclose(f, hz)] = gain
    return g


def test_highpass_template_leaves_below_20_hz_unjudged():
    f = np.linspace(0, 400000, 800001)
    assert F.highpass_template_ok(f, _response(f, {10.0: 1.0}))         # below 20 Hz: not in the stop band
    assert F.highpass_template_ok(f, _response(f, {0.0: 1.0}))          # nor DC
    assert not F.highpass_template_ok(f, _response(f, {20.0: 1.0}))     # 20 Hz: in it
    assert not F.highpass_template_ok(f, _response(f, {19999.5: 1.0}))  # just below the band-edge: in it
