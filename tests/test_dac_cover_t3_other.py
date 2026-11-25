"""[design T3] ([design 13.3], clock offsets) at the level of the procedures for aes17.crosstalk, aes17.idle_noise,
aes17more.noise_mod_low and lowlevel.x8_offset, at every offset of dac.thresholds.OFFSETS_PPM. Every DAC here drifts
(0.01 ppm/s) and wanders (0.01 ppm under 0.3 Hz), as in tests/test_dac_cover_t3.py, whose helpers this file uses.

How the parts are timed is as the runner times them: a tone strong enough to time [design 7.3] by its own lines
(dac.run.analyse_part's own fit); digital zero, all-zero codes and a tone too weak to time by the clock the runner's
pilots would give [design 8.5], here the fit of a strong part of the same DAC handed to analyse_part as a pilots' fit.
The same DAC settings and seed make the same clock from the play's start, so that fit is the clock of these captures.
lin:-5 takes it too, a strong tone timed the way lin:-20 is (tests/test_dac_cover_t3_lin.py; this keeps the files under
20 seconds).

Each figure is held against the 0 ppm case's within the tolerance fixed for its kind (the thresholds'
OFFSET_TOL_TONE_DB, OFFSET_TOL_HARMONIC_DB, OFFSET_TOL_NOISE_DB). The test can fail: it also analyses parts at +50 ppm
as if on one clock (the figures that follow the clock depart), and plants a change of the DAC itself at one offset for
the figures read as band powers, which a wrong clock leaves alone. One test, so that its parts are made once, never
again on another worker. tests/test_dac_cover_t3_lin.py takes gain non-linearity and X5's linearity with this file's
helpers."""
import math

import numpy as np
import pytest

from dac import meas
from dac import thresholds as T
from test_dac_cover_t3 import _native_dir, dac_at, departures, inp, made, pilots, sig, sine, value  # noqa: F401
from test_dac_cover_t3_more import _split

OFFSETS = tuple(float(p) for p in T.OFFSETS_PPM)
assert OFFSETS[0] == 0.0
XT_DB = -90.0                  # crosstalk planted into the right channel from the left
OFFSET_LSB = 2 ** 22 - 0.5   # the offset-tone's default at 24 bits: half of full scale less half an LSB, a major
#                              bit transition [design 10.2 X8]
OFFSET_PART = f"offset:{OFFSET_LSB:g}"
TONE, HARM, NOISE = T.OFFSET_TOL_TONE_DB, T.OFFSET_TOL_HARMONIC_DB, T.OFFSET_TOL_NOISE_DB

# the parts, by name: the signal each plays, and whether it is timed by its own lines (else by the pilots' clock)
PARTS = {"xt:997:L": ("xt", True), "lin:-20": ("lin:-20", True), "lin:-60": ("lin:-60", True),
         "lowmod:-40": ("lowmod:-40", True), "lin:-5": ("lin:-5", False), "zero": ("zero", False),
         "zero:codes": ("zero:codes", False), "lowmod:-50": ("lowmod:-50", False), OFFSET_PART: ("offset", False)}

_OTHER_SIGS = {}


def other_sigs():
    if not _OTHER_SIGS:
        _OTHER_SIGS.update({"xt": sig("sine", level=-20.0, freq=997.0, channels="L", zero="dither"),
                            "zero": sig("zero", zero="dither"), "zero:codes": sig("zero", zero="codes"),
                            "lin:-5": sine(-5.0), "lin:-20": sine(-20.0), "lin:-60": sine(-60.0),
                            "lowmod:-40": sine(-40.0, 41.0), "lowmod:-50": sine(-50.0, 41.0),
                            "offset": sig("offset-tone", params={"offset_lsb": OFFSET_LSB})})
    return _OTHER_SIGS


def leaky(ppm, db=XT_DB):
    """A DAC whose left channel leaks into its right at db."""
    d = dac_at(ppm)
    k = 10.0 ** (db / 20.0)

    def leak(dac, v, span):
        out = np.array(v, dtype=float, copy=True)
        out[:, 1] += k * v[:, 0]
        return out
    d.extra_stages.append(leak)
    return d


def other_parts(ppm, names):
    """The named parts at ppm: those strong enough timed by their own lines, the rest by the pilots' clock, taken from
    lin:-20 when it is among them, else from the crosstalk part (a 997 Hz tone at -20 dBFS as well)."""
    s = other_sigs()
    parts = {n: made(n, s[PARTS[n][0]], leaky(ppm) if n == "xt:997:L" else dac_at(ppm))
             for n in names if PARTS[n][1]}
    pil = pilots(parts["lin:-20" if "lin:-20" in parts else "xt:997:L"])
    for n in names:
        if not PARTS[n][1]:
            parts[n] = made(n, s[PARTS[n][0]], dac_at(ppm), fit=pil)
    return parts


def other_figures(parts):
    """The families' figures from whichever of their parts are given."""
    out = {}
    has = lambda *names: all(n in parts for n in names)
    pick = lambda pred: {k: v for k, v in parts.items() if pred(k)}
    if has("xt:997:L"):
        xt = meas.run("aes17.crosstalk", inp({"xt:997:L": parts["xt:997:L"]}))
        out["crosstalk:997:R"] = (value(xt, "crosstalk:997", "R"), HARM)      # a line 90 dB under the tone, and noise
    idle = meas.run("aes17.idle_noise", inp(pick(lambda k: k in ("zero", "zero:codes")))) if has("zero") else None
    lin = pick(lambda k: k.startswith("lin:"))
    gnl = meas.run("aes17more.gain_nonlinearity", inp({**lin, **pick(lambda k: k == "zero")})) if lin else None
    x5 = meas.run("spectra.x5_linearity", inp(lin)) if lin else None
    low = pick(lambda k: k.startswith("lowmod:"))
    nml = meas.run("aes17more.noise_mod_low", inp({**low, **pick(lambda k: k == "zero")})) if low else None
    off = meas.run("lowlevel.x8_offset", inp({OFFSET_PART: parts[OFFSET_PART]})) if has(OFFSET_PART) else None
    for ch in "LR":
        if idle is not None:
            out[f"idleNoise:{ch}"] = (value(idle, "idleNoise", ch), NOISE)
            if has("zero:codes"):
                out[f"idleNoiseZeroCodes:{ch}"] = (value(idle, "idleNoiseZeroCodes", ch), NOISE)
        if gnl is not None:
            out[f"gainNonlinearity:{ch}"] = (value(gnl, "gainNonlinearity", ch), TONE)
            for k in ("linearity", "linearityStd", "linearityFitted"):
                out[f"{k}:{ch}"] = (value(x5, k, ch), TONE)
        if nml is not None:
            out[f"noiseModLow:{ch}"] = (value(nml, "noiseModLow", ch), NOISE)
        if off is not None:
            out[f"offsetTone:{ch}"] = (value(off, f"offsetTone:{OFFSET_LSB:g}", ch), TONE)
            out[f"offsetNoise:{ch}"] = (value(off, f"offsetNoise:{OFFSET_LSB:g}", ch), NOISE)
    return out


THIS = ("xt:997:L", "zero", "zero:codes", "lowmod:-40", "lowmod:-50", OFFSET_PART)


def test_t3_crosstalk_idle_noise_noise_modulation_and_the_offset_tone_hold_at_every_offset():
    """[design T3] for crosstalk [AES17 6.5.2], idle noise (dithered zero and all-zero codes) [AES17 6.4.2], low-level
    noise modulation [AES17 6.4.5] and the tone on an
    offset: each figure within its fixed tolerance of the 0 ppm case's at every offset of OFFSETS_PPM; the figure held
    alike is the planted leak. One test, so its parts are made once, with the checks that the comparison can fail: on
    one clock at +50 ppm (a broken fit) the low-level noise modulation and the tone on an offset depart; crosstalk and
    idle noise are read as band powers, which a wrong clock leaves alone, so for them a change of the DAC at one offset
    is planted (a leak 1 dB stronger, its own noise 3 uV in place of 2 uV) and the same comparison flags it."""
    assert set(OFFSETS) == {float(p) for p in T.OFFSETS_PPM}
    others = [(ppm, other_figures(other_parts(ppm, THIS))) for ppm in OFFSETS]
    figs, tol = _split(others)
    assert all(set(f) == set(figs[0][1]) for _, f in figs)
    assert {k.rsplit(":", 1)[0] for k in figs[0][1]} == {"crosstalk:997", "idleNoise", "idleNoiseZeroCodes",
                                                        "noiseModLow", "offsetTone", "offsetNoise"}
    bad = departures(figs, tol)
    assert not bad, bad
    # the leak through [AES17 6.5.2]'s low-pass, so with the undriven channel's noise (the DAC's and the analyzer's,
    # white in 20 Hz to 20 kHz) beside the leaked tone
    tone_v = 2.0 * 10.0 ** (-20.0 / 20.0)
    noise_v2 = 2e-6 ** 2 + 10.0 ** (-116.0 / 10.0)
    want = 10.0 * math.log10(((tone_v * 10.0 ** (XT_DB / 20.0)) ** 2 + noise_v2) / tone_v ** 2)
    assert figs[0][1]["crosstalk:997:R"] == pytest.approx(want, abs=0.1)

    o = other_sigs()
    low = {n: made(n, o[n], dac_at(50.0), single_clock=True) for n in ("lowmod:-40", "lowmod:-50")}
    low[OFFSET_PART] = made(OFFSET_PART, o["offset"], dac_at(50.0), single_clock=True)
    one_clock = {k: v for k, (v, _) in other_figures(low).items()}
    names = {b[0].rsplit(":", 1)[0] for b in departures([figs[0], (50.0, one_clock)], tol)}
    assert {"noiseModLow", "offsetTone", "offsetNoise"} <= names, names

    ppm = OFFSETS[-1]
    parts = {"xt:997:L": made("xt:997:L", o["xt"], leaky(ppm, XT_DB + 1.0))}
    parts["zero"] = made("zero", o["zero"], dac_at(ppm, noise_v=3e-6), fit=pilots(parts["xt:997:L"]))
    changed = {k: v for k, (v, _) in other_figures(parts).items()}
    names = {b[0].rsplit(":", 1)[0] for b in departures([figs[0], (ppm, changed)], tol)}
    assert {"crosstalk:997", "idleNoise"} <= names, names
