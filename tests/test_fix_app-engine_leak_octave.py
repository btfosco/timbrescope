"""The leakage message on THD+N under the one-octave notch [design F4/F5 4]: the residual leaves out everything from
f/sqrt(2) to f x sqrt(2) round the fundamental, so the bins the message tests are the ones left, not those within the
notch's lower half-width (f x (1 - 1/sqrt(2)), 293 Hz at 1 kHz) either side. A louder line at 1351 Hz, inside the
octave above a 1 kHz tone, leaks most into the bins beside it that the residual never holds; those were counted (the
message gave -39.5 dBc where the bins left hold -100.4 dBc).

The leak is worked out here from the window's own transform taken by numpy (tone and image at the most the two make
together)."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS = 48000
N = 32768


def _qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


def _leak_pwr(win, t, p_tone, nbins):
    w, _ = M._applied(win, N)
    j = np.arange(N)
    xp = np.fft.fft(w * np.exp(2j * np.pi * t * j / N))[:nbins]
    xm = np.fft.fft(w * np.exp(-2j * np.pi * t * j / N))[:nbins]
    ratio = (np.abs(xp) + np.abs(xm)) / float(w.sum())
    return p_tone * ratio ** 2 / (N * float(np.dot(w, w)) / float(w.sum()) ** 2)


@pytest.mark.parametrize("line_hz,volts", [(1351.37, 0.5), (1300.37, 0.15)])
def test_the_message_tests_only_the_bins_the_octave_notch_leaves(line_hz, volts):
    s = ST.validate_patch(ST.defaults(), {"thd": {"fft": N, "range": 0, "xtalk": "Off", "level": -20.0, "win": "Hann",
                                                  "notch": "One octave (AES17-2015)"}})
    raw = E.ACQUIRE["thd"](E.Ctx(_qa(seed=3, hum=[(line_hz, volts)]), s))
    r = E.ANALYSE["thd"](raw, s)
    ch = r["channels"]["L"]
    f0 = float(ch["harmonics"][0]["hz"]) / ch["harmonics"][0]["n"]        # the fundamental (peakHz is the louder line)
    assert f0 == pytest.approx(1000.5, abs=0.1) and ch["thdn"] is not None
    sp = M.spectrum(raw.arrays["L"][0].astype(float), FS, "hann")
    # the line, louder than the fundamental, is the largest tone: its leak is the one tested
    kl = int(round(line_hz / sp.bin_hz))
    t = kl + M.tone_offset(sp.amp, kl, "hann", N)
    p_line = float(sp.pwr[kl - 2:kl + 3].sum())
    p_fund = 10 ** (ch["fundamental"] / 10)
    assert p_line > p_fund
    # the bins THD+N reads: the band less the whole octave round the fundamental, and less the line's own lobe and a bin
    k = np.arange(len(sp.f))
    kept = (sp.f >= 20.0) & (sp.f <= 20000.0) & ((sp.f < f0 / math.sqrt(2)) | (sp.f > f0 * math.sqrt(2))) & (np.abs(k - t) > 3)
    b = np.flatnonzero(kept)
    leak = _leak_pwr("hann", t, p_line, len(sp.f))[b]
    floor = E.floor_per_bin(sp, b)
    lk = 10 * math.log10(float(leak.sum()) / p_line)
    fl = 10 * math.log10(floor * len(b) / p_line)
    limited = lk > fl - M.LEAK_MARGIN_DB
    each = (ch["leakLimited"] or {}).get("each") or {}
    assert ("thdn" in each) == limited
    if line_hz < 1310.0:
        assert not limited                              # just inside the notch's upper side: the bins left hold little
    if limited:                                         # the leak given is what the bins left hold
        assert each["thdn"]["leakDbc"] == pytest.approx(lk, abs=0.2)
        assert each["thdn"]["floorDbc"] == pytest.approx(fl, abs=0.2)
