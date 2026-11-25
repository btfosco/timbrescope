"""The leakage message on a reading that sums its bins through a gain [design F4/F5 4]: THD+N under the AES17-2020
notch (a second-order response of Q 3 on every bin of the residual [AES17 5.2.8, 6.3.1; design Decision 8]) and the
hiss under CCIR-RMS weighting [AES17 5.2.7]. The leak and the floor in those bins are summed as the reading sums
them, each bin through its gain: unweighted, a Hann tone 0.0008 bin off read -94.8 dBc of leak where the notched
residual holds -122.7 dBc, and the message was given on a clean reading.

The leak is worked out here a second way, from the window's own transform taken by numpy at the tone and at its
image (the most the two make together, |X(k - t)| + |X(k + t)|, where the reading holds no one phase)."""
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
    """V^2 a bin a tone of power p_tone at t bins leaks into bins 0 .. nbins - 1 through `win`, its image's with it at
    the most the two make together: from the windowed exponentials' transforms, over the window's noise bandwidth."""
    w, _ = M._applied(win, N)
    j = np.arange(N)
    xp = np.fft.fft(w * np.exp(2j * np.pi * t * j / N))[:nbins]
    xm = np.fft.fft(w * np.exp(-2j * np.pi * t * j / N))[:nbins]
    ratio = (np.abs(xp) + np.abs(xm)) / float(w.sum())
    enbw = N * float(np.dot(w, w)) / float(w.sum()) ** 2
    return p_tone * ratio ** 2 / enbw


def _decide(leak, floor, g, p_tone):
    lk = 10 * math.log10(float(np.sum(leak * g)) / p_tone)
    fl = 10 * math.log10(floor * float(np.sum(g)) / p_tone)
    return lk, fl, lk > fl - M.LEAK_MARGIN_DB


def test_thdn_under_the_aes17_notch_is_tested_through_the_notch():
    t = 682.0008
    hz = t * FS / N
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": N, "range": 0, "xtalk": "Off",
                                                  "fund": "Strongest peak", "win": "Hann", "fit": "Window",
                                                  "notch": "AES17-2020, second-order"}})
    raw = E.ACQUIRE["thd"](E.Ctx(_qa(seed=3, hum=[(hz, 0.5)]), s))
    r = E.ANALYSE["thd"](raw, s)
    ch = r["channels"]["L"]
    sp = M.spectrum(raw.arrays["L"][0].astype(float), FS, "hann")
    p_tone = 10 ** (ch["fundamental"] / 10)
    # the residual's bins: the band less the notch's removed lobe, centred on the bin (an offset under 0.001 bin is
    # taken as none by the analysis), and less the tone's own lobe and a bin
    fc = round(t) * sp.bin_hz
    k = np.arange(len(sp.f))
    b = np.flatnonzero((sp.f >= 20.0) & (sp.f <= 20000.0) & (np.abs(sp.f - fc) > ch["notchHz"]) & (np.abs(k - t) > 3))
    leak = _leak_pwr("hann", t, p_tone, len(sp.f))[b]
    floor = E.floor_per_bin(sp, b)
    lk_u, fl_u, flag_u = _decide(leak, floor, np.ones(len(b)), p_tone)
    lk_w, fl_w, flag_w = _decide(leak, floor, M.aes17_notch_gain(sp.f[b], fc, 3.0), p_tone)
    assert lk_u == pytest.approx(-94.8, abs=0.1) and flag_u           # unweighted it would be limited
    assert lk_w == pytest.approx(-122.7, abs=0.1) and not flag_w      # through the notch it is not
    each = (ch["leakLimited"] or {}).get("each") or {}
    assert ("thdn" in each) == flag_w


@pytest.mark.parametrize("title,win,hz,amp", [("Flat top", "flattop", 20300.37, 0.03), ("Hamming", "hamming", 22000.37, 0.3)])
def test_the_hiss_under_ccir_rms_is_tested_through_the_weighting(title, win, hz, amp):
    # a tone past the band's top, so out of the hiss's bins: its leak into them is tested
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": N, "avg": 2, "mains": 60, "win": title,
                                                    "weight": "CCIR-RMS"}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(seed=4, hum=[(hz, amp)]), s))
    r = E.ANALYSE["noise"](raw, s)
    lo, hi = r["band"]
    sp = M.average_spectra(list(raw.arrays["L"].astype(float)), FS, win, "power")
    lobe = M._LOBE[win]
    kt = int(round(hz / sp.bin_hz))
    t = kt + M.tone_offset(sp.amp, kt, win, N)
    p_tone = float(sp.pwr[kt - lobe:kt + lobe + 1].sum())
    # the hiss's bins: the band less the mains multiples' lobes and a bin (no hum stands here, so no skirt either)
    k = np.arange(len(sp.f))
    near = np.zeros(len(sp.f), dtype=bool)
    for m in range(1, int(E.HUM_TOP_HZ / 60.0) + 1):
        near |= np.abs(k - m * 60.0 / sp.bin_hz) <= lobe + 1
    b = np.flatnonzero((sp.f >= lo) & (sp.f <= hi) & (sp.f > 0) & ~near)
    leak = _leak_pwr(win, t, p_tone, len(sp.f))[b]
    floor = E.floor_per_bin(sp, b)
    lk_u, fl_u, flag_u = _decide(leak, floor, np.ones(len(b)), p_tone)
    lk_w, fl_w, flag_w = _decide(leak, floor, M.weighting_gain("ARM", sp.f[b]), p_tone)
    assert flag_u
    if win == "flattop":
        assert not flag_w                             # weighting moves the decision: the leak lies where CCIR-RMS is low
    each = (r["channels"]["L"]["leakLimited"] or {}).get("each") or {}
    assert ("hiss" in each) == flag_w
    if flag_w:                                        # and the figures given are the weighted sums
        assert each["hiss"]["leakDbc"] == pytest.approx(lk_w, abs=0.2)
        assert each["hiss"]["floorDbc"] == pytest.approx(fl_w, abs=0.2)
