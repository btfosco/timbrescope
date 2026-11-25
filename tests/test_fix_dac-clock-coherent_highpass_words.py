"""The high-pass start is described as revised [design errata E10] gives it: 26 kHz for a 20 kHz band-edge and 1.3 times
any other band-edge, below 20 kHz too (19.5 kHz at 15 kHz) [AES17 5.2.6]. The superseded "whichever is higher" wording,
and the disagreement it implied, is gone from both places that describe the rule."""

from dac import filters as F
from dac.meas import aes17more as M


def _words(fn):
    return " ".join((fn.__doc__ or "").split())


def test_highpass_lo_follows_revised_e10_example():
    assert abs(F.highpass_lo(15000.0) - 19500.0) < 1e-6
    assert abs(F.highpass_lo(20000.0) - 26000.0) < 1e-6
    assert abs(F.highpass_lo(24000.0) - 31200.0) < 1e-6


def test_descriptions_carry_the_revised_rule_not_the_superseded_one():
    for fn in (F.highpass_lo, M.oob_noise):
        w = _words(fn)
        assert "whichever is higher" not in w, fn.__qualname__
        assert "differs only" not in w, fn.__qualname__
        assert "19.5 kHz" in w and "15 kHz" in w, fn.__qualname__
