"""The signal library: every test signal of [design 5.3] as a SignalSpec and its codes, PCM and DSD. Each kind cites
its source where it is made (dac.signals.tones, dac.signals.exact).

make(spec) is the one door: it looks the kind up in KINDS, has the module that defines it make the PcmSignal, keeps the
result by spec.key() (the same description always makes the same codes, [design 5.1]), and applies the library's
refusals [design 5.1, 5.2] as dac.errors.SignalRefused:

- "over_full_scale": a signal whose true peak, found by oversampling the codes as sent, is over full scale
  ([design 5.1], no overs by accident). The kinds defined to exceed it are let through (OVER_FULL_SCALE_KINDS).
- "exact_submultiple": an undithered tone at an exact sub-multiple of the rate, whose quantisation error piles up on
  harmonics [design 5.2] (Kester, Analog Devices tutorial MT-013, p.6). The signals defined by their codes (the exact
  module's kinds) are defined that way and exempt [design 5.2; AP 2700 pp.114, 121]; their "as sent" analysis shows
  the lines (dac.assent).
- "unknown_kind": a kind not in KINDS.

The tonal kinds are made by dac.signals.tones, the kinds defined by their codes (and noise, multitones) by
dac.signals.exact, imported only when first needed.
"""
from __future__ import annotations

import importlib
import math
from collections import OrderedDict
from typing import Dict, List

from dac import grid as _grid
from dac import levels as _levels
from dac import text as _W
from dac.errors import NotBuilt, SignalRefused

# AES17's tone pairs and the other pairs of [design 5.3], by name: (f1 Hz, f2 Hz, amplitude ratio f1 : f2). "hf" is
# [AES17 6.3.5] (two equal tones 2 kHz apart, the upper at 20 kHz) and "mod" [AES17 6.3.6] (41 Hz four times 7993 Hz);
# the other three are the design's [design 5.3, 10.2] and cite no standard here. The pair's level is that of a sine
# with the same peak [design 9.1; AES17 6.3.5, 6.3.6; AP 2700 p.102].
AES17_PAIRS = {"hf": (18000.0, 20000.0, 1.0), "mod": (41.0, 7993.0, 4.0), "60-7k": (60.0, 7000.0, 4.0),
               "19-20k": (19000.0, 20000.0, 1.0), "700-1700": (700.0, 1700.0, 1.0)}

# Three equal tones (the kind "three-tone", 0.50.0), the two sets a DAC project chooses between (the setting "Three-tone
# frequencies"), by the words the setting shows. First the tones Robert Cordell proposed in "A Fully In-Band Multitone
# Test for Transient Intermodulation Distortion" (J. Audio Eng. Soc., 1981), the analogue page's default: clear of the
# multiples of 60 Hz, four of its low products (2 f2 - f3, f3 - f2 - f1, f2 - f1, f3 - 2 f1: 100, 950, 1050 and 2000 Hz)
# on multiples of 50 Hz. Then a set with all three under 0.45 of 44.1 kHz (19.845 kHz), f2 - f1 = 1125 Hz and
# f3 - f2 - f1 = 988 Hz, so the four low products, 137, 988, 1125 and 2113 Hz, each lie 12 Hz or more from every multiple
# of 50 Hz and of 60 Hz as asked (11.3 Hz or more as played, the tones on their bins, at every PCM rate).
THREE_TONES = {"9, 10.05 and 20 kHz": (9000.0, 10050.0, 20000.0),
               "8.6, 9.725 and 19.313 kHz": (8600.0, 9725.0, 19313.0)}

# Every PCM kind of [design 5.3] and the module of this package that makes it.
KINDS: Dict[str, str] = {
    "sine": "tones", "zero": "tones", "pair": "tones", "polarity-burst": "tones", "polarity-two-tone": "tones",
    "sigmod": "tones", "ratecheck": "tones", "lowlevel-dithered": "tones", "known-distortion": "tones",
    "pilot": "tones", "three-tone": "tones",
    "jtest": "exact", "jtest-control": "exact", "toggle": "exact", "sublsb": "exact", "lowbits": "exact",
    "lowlevel-undithered": "exact", "staircase": "exact", "offset-tone": "exact", "slow-sweep": "exact",
    "peaks-between": "exact", "headroom-square": "exact", "headroom-mls": "exact", "impulse": "exact",
    "square": "exact", "noise": "exact", "multitone": "exact",
    "response": "response",
}

# [design 5.1, 10.2 X12]: signals defined to go over full scale between samples. The design names the peaks-between
# family; the headroom square wave and sequence are made to find where a filter's ringing clips above full scale
# [design X12; Dunn AN-5 pp.98-101], so they are defined to exceed it too. dac.signals.exact.DEFINED_OVER is this same
# object.
OVER_FULL_SCALE_KINDS = frozenset({"peaks-between", "headroom-square", "headroom-mls"})

# [design 5.2]: the kinds defined by their exact codes, undithered by definition (the exact module's).
EXACT_SUBMULTIPLE_OK = frozenset(k for k, m in KINDS.items() if m in ("exact", "response"))

# [design 5.1]: how far, in LSBs of the signal's word, the true peak of the codes as sent may stand over full scale
# before the signal is refused: a rounding allowance, well under one LSB, the program's choice. A full-level dithered
# tone, lowered so its dithered peak just reaches the highest code [AES17 3.12.1 NOTE 2], can still peak a little over
# full scale between samples where the dither's noise is interpolated near a crest: up to 0.03 LSB in 590 seeds of
# 16-bit tones from 997 Hz to 20 kHz at 44.1 and 48 kHz. That is not an over by design; anything half an LSB over is.
OVER_SLACK_LSB = 0.5

# make() keeps this many signals by their key: a signal can be tens of megabytes at long periods.
CACHE_SIZE = 8
_cache: "OrderedDict[str, object]" = OrderedDict()


def clear_cache() -> None:
    """Forget every signal kept by make()."""
    _cache.clear()


def module_of(kind: str):
    """The module that makes `kind`, imported (the exact module only when first asked for)."""
    name = KINDS.get(kind)
    if name is None:
        raise SignalRefused("unknown_kind", f"There is no test signal of the kind “{kind}”.", kind=kind)
    try:
        return importlib.import_module(f"dac.signals.{name}")
    except ModuleNotFoundError as e:
        if e.name != f"dac.signals.{name}":
            raise
        raise NotBuilt(f"The signals of the kind “{kind}” are not built yet.") from e


def _refuse_submultiple(spec, freqs: List[float]) -> None:
    for f in freqs:
        if f is not None and f > 0 and _grid.is_exact_submultiple(spec.rate, f):
            raise SignalRefused(
                "exact_submultiple",
                f"An undithered tone at {_W.num(f, 'Hz', n=7)} is an exact sub-multiple of the "
                f"{_W.num(spec.rate, 'Hz', n=7)} rate, so its quantisation error would pile up on its harmonics; "
                f"turn dither on or choose another frequency.", freq=float(f), rate=int(spec.rate))


def _refuse_over(spec, sig) -> None:
    fs = _levels.full_scale(spec.bits)
    limit = 1.0 + OVER_SLACK_LSB / fs
    worst = max(float(sig.figures.true_peak), float(sig.figures.peak_formula))
    if worst > limit:
        over_db = 20.0 * math.log10(worst)
        raise SignalRefused(
            "over_full_scale",
            f"The signal's peak would reach {_W.db(over_db, 'dB FS peak', signed=True)}, over full scale; "
            f"lower its level.", peak=worst)


def make(spec):
    """The PcmSignal for `spec` [design 5.3], made once and kept by spec.key().

    Raises SignalRefused (over_full_scale, exact_submultiple, unknown_kind), NotBuilt when the module of a known kind
    is not present, and ValueError for a description that makes no sense."""
    if spec.fmt != "pcm":
        raise ValueError("make() makes PCM signals; a DSD stream is rendered by dac.dsd.render")
    key = spec.key()
    got = _cache.get(key)
    if got is not None:
        _cache.move_to_end(key)
        return got
    mod = module_of(spec.kind)
    undithered_tone = spec.dither == "off" and spec.kind not in EXACT_SUBMULTIPLE_OK
    if undithered_tone and hasattr(mod, "asked"):
        _refuse_submultiple(spec, mod.asked(spec))
    sig = mod.make(spec)
    if undithered_tone:
        _refuse_submultiple(spec, [l.freq for l in sig.lines if l.role == "tone"])
    if spec.kind not in OVER_FULL_SCALE_KINDS:
        _refuse_over(spec, sig)
    _cache[key] = sig
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)
    return sig
