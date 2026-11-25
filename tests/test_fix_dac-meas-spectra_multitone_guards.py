"""[design 7.3, 10.2 X17]: the multitone's residue and gaps are band sums with the guard round every listed line taken
out. A bin's cell is a span of hertz: what it keeps is the share of the cell inside the band and outside every guard
(the guards' union), not the product of the shares, which is wrong wherever a band's edge and a guard's edge, or two
guards, fall in the same cell."""
import math

import numpy as np

import tests.test_dac_beyond_spectra as TB
from dac import meas
from dac.meas import spectra as X
from dac.sim.dac import SimulatedDac


def _kept(sp, lo, hi, guards):
    """Each bin's share of its cell inside [lo, hi] and outside the union of the guards, by interval arithmetic."""
    b = sp.bin_hz
    out = np.zeros(len(sp.f))
    for i, fc in enumerate(sp.f):
        a, z = max(fc - b / 2.0, 0.0), min(fc + b / 2.0, sp.fs / 2.0)
        if z <= a:
            continue
        spans = [(max(a, lo), min(z, hi))]
        for g0, g1 in guards:
            nxt = []
            for s0, s1 in spans:
                if s1 <= s0:
                    continue
                if g1 <= s0 or g0 >= s1:
                    nxt.append((s0, s1))
                    continue
                if g0 > s0:
                    nxt.append((s0, g0))
                if g1 < s1:
                    nxt.append((g1, s1))
            spans = nxt
        out[i] = sum(max(s1 - s0, 0.0) for s0, s1 in spans) / (z - a)
    return out


def test_x17_residue_and_gaps_keep_only_what_lies_in_the_band_and_outside_every_guard():
    mt = TB._sig("multitone", params={"record_s": 1.0})
    part = TB._part("multitone", mt, SimulatedDac(a3=1e-3), periods=2, noise_dbv=-140.0)
    inp = TB._inp({"multitone": part})
    res = meas.run("spectra.x17_multitone", inp)
    g = X.GUARD_HZ
    for ch in "LR":
        tones = sorted(float(ln.freq) for ln in X._tones_sent(part, ch))
        listed = sorted(float(lf.line.freq) for lf in part.split.lines.get(ch, []))
        guards = [(f - g, f + g) for f in listed]
        hi = min(X._edge(inp), X._reach(part))
        sp = X._rem_spec(part, ch)
        assert (tones[0] + g) / sp.bin_hz % 1.0 not in (0.0, 0.5)      # a gap's edge falls inside a cell
        p_tones = sum(0.5 * X._line_amp(part, ch, f) ** 2 for f in tones)
        resid = float(np.sum(_kept(sp, X.LOW_HZ, hi, guards) * sp.pwr))
        got = TB._get(res, "multitoneResidue", ch)
        assert abs(got.value - 10 * math.log10(resid / p_tones)) < 0.01, (got.value, 10 * math.log10(resid / p_tones))
        gaps = []
        for a, b in zip(tones, tones[1:]):
            lo, top = a + g, min(b - g, hi)
            if top <= lo or a < X.LOW_HZ:
                continue
            gaps.append(float(np.sum(_kept(sp, lo, top, guards) * sp.pwr)))
        want = 10 * math.log10(max(gaps) / (p_tones / len(tones)))
        worst = TB._get(res, "multitoneGapWorst", ch)
        assert abs(worst.value - want) < 0.01, (worst.value, want)


def test_guards_in_one_cell_and_overlapping_guards_take_out_their_union_once():
    from dac import spectra as S
    sp = S.exact(np.zeros(100), 1000.0)                 # 10 Hz bins: the cell of the bin at 110 Hz is 105 to 115 Hz
    i = int(np.argmin(np.abs(sp.f - 110.0)))
    g = X.GUARD_HZ
    assert g == 12.0
    # two guards in one cell, apart: 105 to 112 and 113 to 115 go, 112 to 113 stays
    assert abs(X._band_less_guards(sp, 20.0, 400.0, [100.0, 125.0])[i] - 0.1) < 1e-12
    # two overlapping guards: their union, 88 to 113 Hz, goes once; 113 to 115 stays
    assert abs(X._band_less_guards(sp, 20.0, 400.0, [100.0, 101.0])[i] - 0.2) < 1e-12
    # a band's edge and a guard's edge in one cell: the band from 112 Hz, the guard to 112 Hz; 112 to 115 stays
    assert abs(X._band_less_guards(sp, 112.0, 400.0, [100.0])[i] - 0.3) < 1e-12
