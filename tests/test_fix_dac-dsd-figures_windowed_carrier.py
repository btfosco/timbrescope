"""A stream read windowed (no whole period in it): the carrier is split off before the window, so the stream's own
THD+N and weighted noise through a second-order notch are of the residual planted, not of the carrier's lobe
[design 5.5; AES17 5.2.8, 6.3.1]."""
import math

import numpy as np
import pytest

from dac import filters as Fi
from dac import standing as St
from dac.dsd import figures as F
from dac.meas import dsd as D
from dac.model import DsdStream, spec

DSD64 = 2822400
F0 = 10000.25          # a tone whose period is four seconds: no whole period in a 1.4 s stream
AMP = 0.05             # -20 dB SA-CD, as a sweep's tones are
SIGMA = 1e-5           # white noise at the DSD rate, fraction of full modulation


def _stream(noise=True, seed=3):
    n = int(1.4 * DSD64)
    t = np.arange(n) / DSD64
    x = AMP * np.sin(2 * np.pi * F0 * t)
    if noise:
        x = x + SIGMA * np.random.default_rng(seed).standard_normal(n)
    sp = spec("sine", DSD64, bits=1, fmt="dsd", freq=F0, level=-20.0, seed=seed)
    return DsdStream(spec=sp, profile="quiet", rate=DSD64, bits=np.c_[x, x], lead=0, tail=0,
                     period=int(4 * DSD64), lines=(), counts={}, figures={},
                     digest=f"test-windowed-carrier-{noise}-{seed}")


def _planted(weight=None, notch=None, lo=20.0, hi=20000.0):
    # the white noise's power from lo to hi through the weighting and notch, from its density alone
    f = np.linspace(lo, hi, 400001)
    g = np.ones_like(f)
    if notch is not None:
        g = g * Fi.notch_response(notch, f)
    if weight is not None:
        g = g * Fi.weighting(weight, f)
    dens = SIGMA ** 2 / (DSD64 / 2.0)
    return dens * float(np.trapezoid(g, f) if hasattr(np, "trapezoid") else np.trapz(g, f))


def test_the_stream_is_read_windowed():
    sp, how = F.in_band_spectrum(D._signal_bits(_stream(), 0), DSD64, period=int(4 * DSD64))
    assert how == "windowed"


def test_a_pure_windowed_carrier_has_no_thdn_of_its_own():
    notch = Fi.Notch(F0, 3.0)
    got = D._stream_thdn_db(_stream(noise=False), "L", F0, 20000.0, notch)
    assert got is None or got < -150.0


def test_stream_thdn_through_the_notch_is_the_planted_residual():
    notch = Fi.Notch(F0, 3.0)
    want = 10 * math.log10(_planted(notch=notch) / (AMP ** 2 / 2 + _planted()))
    got = D._stream_thdn_db(_stream(), "L", F0, 20000.0, notch)
    assert got == pytest.approx(want, abs=0.3)
    # a DAC reading 15 dB over the planted residual is clear of the stream's own, not limited by it
    assert St.standing(want + 15.0, None, got).word != "limited by the test signal"


def test_stream_weighted_noise_through_the_notch_is_the_planted_residual():
    notch = Fi.Notch(F0, 3.0)
    want = 10 * math.log10(_planted(weight=D.WEIGHTING, notch=notch) / D.SACD_POWER)
    got = D._stream_noise_db_sacd(_stream(), "L", 20.0, 20000.0, D.WEIGHTING, notch)
    assert got == pytest.approx(want, abs=0.3)
    # without a notch the carrier is in the band, read whole
    whole = D._stream_noise_db_sacd(_stream(), "L", 20.0, 20000.0)
    assert whole == pytest.approx(10 * math.log10((AMP ** 2 / 2 + _planted()) / D.SACD_POWER), abs=0.01)
