"""AES17-2020's tone measurements of a DAC, its maximum input and output levels, and the volume-control rule
[design 9.1, 9.3, 10.1, 11.1 to 11.3; design Decisions 6, 8, 13 and 17].

Each procedure follows its clause of AES17-2020, cited in its docstring, and says there where it departs from the
clause or where the design's errata correct the design's old wording:

- thdn [AES17 6.3.1]; thdn_vs_freq [AES17 6.3.2; design errata E5 for the sweep's end points]; thdn_vs_level
  [AES17 6.3.3 and 6.3.4, read as two readings with their own axes: design errata E1];
- dynamic_range [AES17 6.4.1] and idle_noise [AES17 6.4.2], through the CCIR-RMS weighting [AES17 5.2.7; BS.468-4;
  design Decision 13, errata E12, E13] and the notch [AES17 5.2.8; design Decision 8];
- response [AES17 6.2.3], gain_matching [AES17 6.2.4], phase_between [AES17 6.2.7], each a tone's fitted line, a
  band-pass about the tone that is noted, not a departure [AES17 5.2.9; design errata E4];
- polarity [AES17 6.2.8], reported in the clause's words from a signal at -20 dB re L1 [design errata E7];
- crosstalk [AES17 6.5.2], with the result as a graph or its words [AES17 5.5.3];
- max_levels [AES17 6.2.1, 6.2.6; design 9.1], with the volume-control rule of [design 9.3, Decision 12].

The conditions are [AES17 4.1 to 4.5] with [design errata E11]; the stimulus's dither is [AES17 5.1.3] at the DAC's
input word length [AES17 3.7; design errata E8]; sweeps are [AES17 5.3, 5.4] with [design errata E5]; the analyzer's
margin is [AES17 5.2.11]. The naming rule (a reading under the standard's name only when every clause it rests on was
met) is the design's own [design 0, rule 3; 11.3], and so is the split into coherent part and remainder that every
level comes from [design 8.3].

Every procedure is `name(inp: MeasInput) -> Result` and reads only the parts of [design 7.6] it names; a part not
measured gives dashes saying so, and a part that never reached the DAC's grid gives dashes saying why. Levels come from
the split of [design 8.3] (dac.clock.coherent): a tone's level is its fitted line, and every band is
dac.clock.coherent.band_sum, the coherent lines read without a window plus the remainder through one, so noise is always
read from power averages [design 7.3; Dunn AN-5 p. 80] and every band is fixed in hertz [AES17 B.5.1].

Naming [design 0, rule 3; 11.3]: a reading carries `named` "AES17 <clause>" only when every clause it rests on was met
as written; any departure, by clause, makes it "by the method of AES17 <clause>", and readings shown beside the
standard's (removed bins, the narrow notch, all-zero codes, the band at the tone) are never under its name. The four
forms of a claim and the one function that words a label with its claim (labelled) are here, for dac.meas.aes17more, the
run's summary and every view alike. The departures come from [design 10.1]'s list of shortfalls and from the run's own
record, worded by run_departures (which dac.meas.aes17more shares): the supply [AES17 4.2], the temperature, warm-up and
emphasis ([AES17 4.1, 4.5, and 4.4] on [AES17 6.2.1, 6.2.6 and 6.2.7]; design errata E11; a supplementary emphasis
setting is no departure but a mark on every reading, mark_supplementary), a volume control [AES17 6.2.1], the stimulus's
dither against the DAC's input word length where it is known, else against the path [AES17 5.1.3; design errata E8], the
capture rate behind the low-pass [AES17 5.2.5], the band-edge [AES17 4.3], the notch's Q [AES17 5.2.8], levels re full
scale where L1 is not known [AES17 6.2.1]; then L2 not measured [AES17 6.2.6], a level other than the clause's
[AES17 6.2.8], a fixed-width band in place of the low-pass where the clause asks for it ([AES17 6.5.2]'s band at the
tone), a sweep short of 20 Hz to the band-edge or wider in its steps than the clause (dac.grid.aes17_sweep_shortfalls,
[design errata E5]), and the analyzer's three-times margin [AES17 5.2.11]. The low-pass is a sum from 20 Hz:
[AES17 5.2.5] sets its response only from 20 Hz up (the passband of [AES17 3.4]), so that lower edge meets it. Every
result's record states once (aes17Notes) the dBFS reference and the dither generator, which differ from the letter of
[AES17 3.9, 3.12.1] and [AES17 5.1.3] by nothing measurable here [design errata, "Full scale"]. A tone's level read as
its fitted line is in effect a band-pass about it: [AES17 5.2.9] allows one for a noisy device where it is noted, so
[AES17 6.2.3 and 6.2.4] note it (no departure, [design errata E4]).

Standings [design 11.2] come from dac.standing against the analyzer's own figures (inp.analyzer, a characterisation of
the unit, [design 7.6]): its noise on the range and capture rate in use, and its harmonics in loopback. Without one a
figure is "not judged", and its [AES17 5.2.11] margin is not shown.

Every figure prints its band, weighting, detector (RMS), the notch's Q and shape, the guard's width and what its dB
is relative to [design 11.1]."""
from __future__ import annotations

import dataclasses
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _F
from dac import grid as _G
from dac import levels as _L
from dac import model as _M
from dac import standing as _S
from dac import text as _W
from dac import thresholds as _T
from dac import capture as _CP
from dac.capture import Characterisation
from dac.clock import coherent as _C
from dac.meas import grid_why
from dac.model import NOT_MEASURED, MeasInput, Reading, Result, Series

# ---------------------------------------------------------------------------------------------------------------------
# Constants of this module, each with its section. Thresholds shared with other modules live in dac.thresholds.
# ---------------------------------------------------------------------------------------------------------------------

LOW_HZ = _F.LOWPASS_LO_HZ                  # [design 10.1; AES17 5.2.5, 3.4]: every low-pass sum starts at 20 Hz
REF_HZ = 997.0                              # [AES17 3.12.1, 6.2.3]: the reference frequency (dac.grid.AES17_REF_HZ's
                                            # value)
FREQ_TOL = 0.0005                           # [AES17 5.1.4]: the generator sets frequency within ±0.05 %
REF_TOL_HZ = 1.0                            # [AES17 6.2.3]: a part within this of 997 Hz is the response's reference
                                            # (the tolerance is the program's own)
CHAR_BAND = (20.0, 20000.0)                 # [design 7.6]: the band the characterisation's noise figures are read in
# [design 7.6, 2.2]: the analyzer's own harmonics are characterised at orders 2 to this (20) of a 997 Hz tone, every one
# in that band (app.characterise.HARMONICS); orders above it have no figure by design
CHAR_HARMONICS_MAX = int(CHAR_BAND[1] // REF_HZ)
# [design 10.1, the row for 5.2.5; AES17 5.2.5]: the low-pass as a sum of bins needs 192 kHz capture or more, so nothing
# folds into the band. The design cites [AES17 A.2] for this; A.2 is about windowing and leakage, not folding, so the
# rule is the design's own
LOWPASS_CAPTURE_MIN_HZ = 192000
AES17_EDGE_RATES = (44100, 48000)           # [AES17 4.3]: at these rates the band-edge is 20 kHz; at others the maker
                                            # may state another
# [AES17 5.2.7; design Decision 13]: the weighting of [AES17 6.4.1 and 6.4.2], [BS.468-4]'s network with 5.629 dB
# taken off (the network's own figure at 2 kHz, as [Dunn AN-5 p. 105] gives it; the clause prints 5.63 dB)
# [design errata E12, E13]
WEIGHTING = "CCIR-RMS"
# [design 10.1, the row for 6.4.2]: all-zero codes reading this much better than the -60 dB tone's noise is "mute
# suspected"; an assumption, the program's own ([design 15.2] gives none; the example of [Dunn AN-5 p. 106] read 7 dB
# better, where the design cites p. 105)
MUTE_SUSPECT_DB = 3.0
# [design 5.2; AES17 5.1.3]: TPDF of +-1 LSB (LSB^2/6) and rounding to nearest (LSB^2/12): the -60 dB tone's own noise,
# taken out before the mute check of [design 10.1, the row for 6.4.2]
MUTE_DITHER_TPDF_LSB2 = 0.25
MUTE_ROUNDING_LSB2 = 1.0 / 12.0             # [design 5.2]: rounding alone, for an undithered stimulus
# [design 7.5]: the cable swap tells the DAC's phase difference only to 180 deg; the half kept is the one leaving the
# analyzer's own nearer 0 ([AES17 5.2.4] asks it within 1 to 5 deg), and beyond this either half is in doubt (an
# assumption, the program's own)
PHASE_SWAP_DOUBT_DEG = 45.0
# [design 11.2]: a harmonic stands this far over the noise in its own bin, or it is a "<" bound there; an assumption,
# as DSD_SEEN_OVER_FLOOR_DB (a bin of noise passes its mean by 10 dB with probability e^-10)
LINE_SEEN_OVER_NOISE_DB = 10.0
LINE_NOISE_SIDE_HZ = 50.0                   # [design 11.2]: the noise in a line's bin is read from the remainder this
                                            # far either side of it (the program's own)
# [design 10.1, the row for 6.5.2; AES17 6.5.2, 5.2.9]: the band at the tone shown beside crosstalk, a third of an
# octave wide (the width the program's own)
XT_BAND_OCTAVES = 1.0 / 3.0
# [design 10.1; AES17 6.2.8]: the output must correlate with the signal as sent by at least this (either sign) to tell
# its polarity (an assumption, the program's own)
POLARITY_MIN_CORR = 0.5
# [AES17 6.2.8 a, b]: the signals are asymmetrical so that the output and its inversion differ; the best correlation of
# one sign must exceed the best of the other sign, at any lag, by at least this, or the asymmetry does not show and the
# polarity cannot be told (a sine alone matches its inversion half a cycle later). The size is the program's own: the
# intact two-tone signal gives about 0.44, the burst about 0.09.
POLARITY_MIN_GAP = 0.05
HARMONICS_MAX = 10                          # [design 8.3]: harmonics 2 to this are read, as
                                            # dac.clock.coherent.line_list lists them by default
TVF_LEVELS_DB = (-1.0, -20.0)               # [AES17 6.3.2]: THD+N against frequency at -1 and -20 dB re L1
RESPONSE_LEVEL_DB = -20.0                   # [AES17 6.2.3, 6.2.7]: the response and the phase between channels at
                                            # -20 dB re L1
# [design 9.3 item 5]: a control at maximum driving the output past this much THD+N is brought down, as AES17's 1998
# edition had it [Dunn AN-5 pp. 95-96; the design cites p. 94]
VOLUME_BACKOFF_THDN_PCT = 1.0
_L_TOP_SLACK_DB = 0.01                      # [design 9.1]: a ladder step asked within this of 0 dBFS is full scale
SHORTFALL_GRAPH = ("compression", "dB short of the gain")   # the view and unit of the ladder's shortfall [AES17 6.2.1 b]:
                                            # another quantity than its THD+N's dB, so a graph of its own [design errata E1]
DBU_REF_V = math.sqrt(0.6)                  # [design 9.1; AES17 5.5.2 Table 4]: 0 dBu is the voltage of 1 mW in
                                            # 600 ohms, 0.7746 V
LEVEL_TOL_DB = 0.01                         # [AES17 5.1.4]: a digital generator sets its level within ±0.01 dB (and half
                                            # an LSB): a tone asked further than this from the level its clause names is
                                            # another signal
POLARITY_LEVEL_DB = -20.0                   # [AES17 6.2.8; design errata E7]: every polarity signal at -20 dB re L1
POLARITY_WORDS = ("non-inverting", "inverting")   # [AES17 6.2.8]: the polarity is reported in these words
CHANNELS = ("L", "R")
NOT_ON_GRID = "the capture was not brought onto the DAC's grid"
# What every AES17 result states once [design 11.1], not as a departure on each reading: two conventions of the program
# that differ from the standard's letter by less than anything measurable here: full scale at 2^(n-1), where
# [AES17 3.9, 3.12.1] take the highest code [design errata, "Full scale"], and a dither generator that is not the
# maximum-length polynomial of [AES17 5.1.3].
AES17_NOTES = (
    "Levels in dBFS are against 2^(n−1), half the code range (dac.levels.full_scale); AES17 3.12.1 puts full scale "
    "at the highest code, 2^(n−1) − 1, against which every level here reads about 0.0003 dB higher at 16 bits "
    "(less at more bits).",
    "The dither is triangular (TPDF) of ±1 LSB, the difference of two uniform numbers from numpy's PCG64 generator, "
    "fresh for every pass of a looped signal: pseudorandom, but not from the maximum-length polynomial AES17 5.1.3 "
    "names.",
)


# ---------------------------------------------------------------------------------------------------------------------
# How a reading's claim to the standard is carried and worded [design 0, rule 3; 11.3]: ONE place for every module and
# view. The rule and its four forms are the design's own; AES17 itself asks only for a statement of accordance [5.5.1]
# ---------------------------------------------------------------------------------------------------------------------
# A reading's claim lives in its `named`, in one of four forms: the full name "AES17 <clause>" (every condition of the
# clause met); "by the method of AES17 <clause>" (with ", in part" or a DSD's ", with 0 dB SA-CD as reference" after
# it: something departed); "a reading of AES17 <clause>" (read beside the clause, not by it); or "" (shown beside the
# standard's figures, no claim). Its label carries the same words, and only those: labelled() words any label so,
# for the procedures as they finish a reading, for the run's summary and for every view, so no text can carry a
# claim its reading's `named` does not make.
CLAIM_FULL, CLAIM_METHOD, CLAIM_READING, CLAIM_NONE = "full", "method", "reading", ""
CLAIM_FORMS = (CLAIM_FULL, CLAIM_METHOD, CLAIM_READING, CLAIM_NONE)
CLAIM_RANK = {CLAIM_NONE: 0, CLAIM_READING: 1, CLAIM_METHOD: 2, CLAIM_FULL: 3}   # how much each form claims
METHOD_WORDS = "by the method of"
READING_WORDS = "a reading of"
_STANDARD = r"AES17(?:-\d{4})?"
_CLAUSE_RE = r"\d+(?:\.\d+)*[a-z]?"
_FULL_NAMED = re.compile(rf"{_STANDARD}(?:\s+{_CLAUSE_RE})?")
# A claim names a measurement's clause (section 6) or, in older results, the standard alone; a citation of a
# condition or a part of a method ("AES17 5.2.9"'s band, 3.14's digital zero) claims nothing and is left as it is.
_CLAIMED_CLAUSE = rf"(?:\s+6(?:\.\d+)+[a-z]?\b|(?!-?\d|\s+\d))"
# Any claim as a label may write it: the standard's name with its clause, after the method's or a reading's words,
# with "in part" or the DSD reference after it. What else shares its bracket ("supplementary", a weighting) is kept.
_CLAIM_IN_LABEL = re.compile(rf"(?:(?:{METHOD_WORDS}|{READING_WORDS})\s+)?{_STANDARD}{_CLAIMED_CLAUSE}"
                             r"(?:,\s*in part)?(?:,\s*with 0 dB SA-CD as reference)?")
# the same without a DSD's reference, which a reading claiming nothing keeps as words about its dB
_CLAIM_NO_REFERENCE = re.compile(rf"(?:(?:{METHOD_WORDS}|{READING_WORDS})\s+)?{_STANDARD}{_CLAIMED_CLAUSE}"
                                 r"(?:,\s*in part)?")


def claim_form(named: Any) -> str:
    """The form of a reading's claim (CLAIM_FORMS) from its `named`. The bare "AES17" of results kept before the
    clause was carried in `named` is the full name too; any other wording that names the standard claims no more
    than its method."""
    n = str(named or "").strip()
    if not n or "AES17" not in n:
        return CLAIM_NONE
    if _FULL_NAMED.fullmatch(n):
        return CLAIM_FULL
    if n.startswith(READING_WORDS):
        return CLAIM_READING
    return CLAIM_METHOD


def claim(clause: str, form: str, *, in_part: bool = False) -> str:
    """`named` in its canonical words for a clause: "AES17 6.3.1", "by the method of AES17 6.3.1[, in part]",
    "a reading of AES17 6.8.4", or "" (CLAIM_NONE) [design 0, rule 3]."""
    if form == CLAIM_FULL:
        return f"AES17 {clause}"
    if form == CLAIM_METHOD:
        return f"{METHOD_WORDS} AES17 {clause}" + (", in part" if in_part else "")
    if form == CLAIM_READING:
        return f"{READING_WORDS} AES17 {clause}"
    if form == CLAIM_NONE:
        return ""
    raise ValueError(f"a claim's form is one of {CLAIM_FORMS}, not {form!r}")


def _tidy_brackets(text: str) -> str:
    text = re.sub(r"([(\[])\s*[,;]\s*", r"\1", text)            # "(, supplementary)" reads "(supplementary)"
    text = re.sub(r"\s*[,;]\s*(?=[)\]])", "", text)              # "(CCIR-RMS, )" reads "(CCIR-RMS)"
    text = re.sub(r"\s*(?:\(\s*\)|\[\s*\])", "", text)           # a bracket left empty goes
    text = re.sub(r"\s+,", ",", text)
    return re.sub(r"\s{2,}", " ", text).strip().rstrip(",;").strip()


def labelled(label: Any, named: Any) -> str:
    """The reading's label worded with its claim and with no other [design 0, rule 3]: every claim the label writes is
    taken
    out, and the reading's own (its `named`) stands where the first one stood, else after the label in brackets. A
    reading with no claim keeps none: a leftover "AES17" reads "the standard". The bare "AES17" of older results takes
    its clause from the label. The same label back when it already says what `named` says."""
    text = str(label or "").strip()
    n = str(named or "").strip()
    form = claim_form(n)
    if form == CLAIM_FULL and not re.search(r"\s\d", n):
        m = re.search(rf"(?<!{METHOD_WORDS} )(?<!{READING_WORDS} ){_STANDARD}\s+(6(?:\.\d+)+[a-z]?)\b", text)
        n = f"AES17 {m.group(1)}" if m else "AES17"
    if form == CLAIM_NONE:
        n = ""
    first = _CLAIM_IN_LABEL.search(text)
    if n and first is not None:
        # the claim stands where the label's first one stood (inside its bracket, beside what else it holds)
        text = _tidy_brackets(text[:first.start()] + "\0" + _CLAIM_IN_LABEL.sub("", text[first.end():]))
        text = text.replace("\0", n)
    else:
        text = _tidy_brackets((_CLAIM_IN_LABEL if n else _CLAIM_NO_REFERENCE).sub("", text))
        if n:
            text = f"{text} ({n})" if text else n
        else:
            text = re.sub(rf"{_STANDARD}(?!-?\d|\s+\d)", "the standard", text)
    return text


def claimed_label(r: Any) -> str:
    """labelled() of a Reading or its JSON."""
    if isinstance(r, dict):
        return labelled(r.get("label") or r.get("key") or "", r.get("named"))
    return labelled(getattr(r, "label", "") or getattr(r, "key", ""), getattr(r, "named", ""))


# Readings whose figure the clause reports as a word ([AES17 6.2.8]: "non-inverting" or "inverting"): the value is kept
# as 0 or 180 degrees for code that reads it, and every view prints the word in its place.
WORD_READINGS = {"polarityBurst": "polarity", "polarityTwoTone": "polarity"}


def reading_word(r: Any) -> Optional[str]:
    """The word a reading prints in place of its figure (WORD_READINGS), or None (it prints its figure)."""
    key = r.get("key") if isinstance(r, dict) else getattr(r, "key", "")
    value = r.get("value") if isinstance(r, dict) else getattr(r, "value", None)
    if WORD_READINGS.get(str(key or "")) != "polarity" or value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return POLARITY_WORDS[1] if abs(_wrap_deg(v)) > 90.0 else POLARITY_WORDS[0]


def reading_words(r: Reading) -> str:
    """The reading as printed (Reading.words), its word where the clause reports one (reading_word)."""
    w = reading_word(r)
    return w if w is not None else r.words()


# ---------------------------------------------------------------------------------------------------------------------
# The departures every AES17 reading shares [design 10.1], one function for this module and dac.meas.aes17more
# ---------------------------------------------------------------------------------------------------------------------

def edge_departures(rate: int, edge: float) -> List[str]:
    """[AES17 4.3]: at 44.1 and 48 kHz the upper band-edge is 20 kHz; a band-edge set otherwise there departs. (The
    design uses 20 kHz at every rate by default, a setting [design 10.1, the row for 4.3].)"""
    if int(rate) in AES17_EDGE_RATES and abs(float(edge) - _T.UPPER_BAND_EDGE_HZ) > 1e-6:
        return [f"AES17 4.3: the band-edge is {_hz(float(edge))}, not {_hz(_T.UPPER_BAND_EDGE_HZ)}"]
    return []


def _int_or_none(v) -> Optional[int]:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def path_width(record: Optional[Dict[str, Any]]) -> Optional[int]:
    """The width of the path to the DAC in bits (the stream's word): the read-back's "width", else "pathBits"."""
    rec = record or {}
    rb = rec.get("readback")
    w = rb.get("width") if isinstance(rb, dict) else None
    if w is None:
        w = rec.get("pathBits")
    return _int_or_none(w)


def input_word_length(record: Optional[Dict[str, Any]]) -> Tuple[Optional[int], str]:
    """The DAC's input word length [AES17 3.7] and where it came from: record "inputBits" (a value stated for the
    device), else record "bitsInUse" (the [AES17 6.7.3] toggle's bits in use, path.toggle's figure carried from a dac
    run); (None, "") when neither is there. [AES17 5.1.3] dithers at this length, not the stream's
    [design errata E8]."""
    rec = record or {}
    n = _int_or_none(rec.get("inputBits"))
    if n is not None:
        return n, "as stated"
    n = _int_or_none(rec.get("bitsInUse"))
    if n is not None:
        return n, "as the 6.7.3 toggle found it"
    return None, ""


# ---- [AES17 4.1, 4.4 and 4.5]: the conditions, as [design errata E11] has them ---------------------------------------
# Read from the settings by name with .get: a key absent, or 0 where 0 means not stated, is not stated, and departs.
TEMPERATURE_C = 23.0                        # [AES17 4.1]: the ambient temperature of every test ...
TEMPERATURE_SPAN_C = 5.0                    # ... within this either side (unless the maker specifies otherwise)
# the manufacturer's own specification that [AES17 4.1] allows in place of 23 ± 5: the maker's rated range, °C, used
# when the settings carry both ends (none do yet)
TEMPERATURE_MAKER_KEYS = ("temperatureMakerMinC", "temperatureMakerMaxC")
WARMUP_CLAUSE_MIN = 5.0                     # [AES17 4.5]: the preconditioning assumed where the maker specifies none
WARMUP_MAKER_KEY = "warmupMakerMin"         # the maker's own period, minutes, where the settings carry one (none do
                                            # yet)
EMPHASIS_NOT_STATED = "Not stated"          # dac.emphasis's choice for an unknown setting (a key absent reads alike)
EMPHASIS_SUPPLEMENTARY = ("Off (supplementary)", "On (supplementary)")   # [AES17 4.4]: another setting than the maker's
EMPHASIS_CLAUSES = ("6.2.1", "6.2.6", "6.2.7")   # the clauses that report a result per emphasis setting, off included
                                                 # [AES17 6.2.1, 6.2.6, 6.2.7; design errata E11]
TEMPERATURE_NOT_STATED = "AES17 4.1: the room's temperature is not stated"
TEMPERATURE_OUTSIDE = "AES17 4.1: measured at {t}, outside {range}"
TEMPERATURE_CLAUSE_RANGE = "23 ± 5 °C, the clause's range where the maker states none"
TEMPERATURE_MAKER_RANGE = "{lo} to {hi}, the maker's range"
WARMUP_NOT_STATED = "AES17 4.5: the DAC's warm-up before measuring is not stated"
WARMUP_SHORT = "AES17 4.5: the warm-up stated, {got}, is under {need}"
EMPHASIS_UNSTATED = ("AES17 4.4: the DAC's emphasis setting is not stated, and this figure is to be reported for each "
                     "setting of an emphasis filter, off included")
EMPHASIS_SUPPLEMENTARY_WORDS = ("AES17 4.4: measured with emphasis {how}, not at the position the maker recommends: a "
                                "supplementary result, to be read beside the results at that position")


def _setting_number(v: Any) -> Optional[float]:
    """A setting as a number, or None when absent, unreadable or not finite."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _outside_words(t: float, lo: float, hi: float, unit: str) -> str:
    """t with as many figures as it takes to read outside lo to hi (28.01 °C, never a rounded "28 °C" beside the
    words "outside 23 ± 5 °C"): 3 significant figures, more only where those would read inside."""
    for n in range(3, 13):
        r = round(t, n - 1 - math.floor(math.log10(abs(t)))) if t else 0.0
        if not lo - 1e-9 <= r <= hi + 1e-9:
            return _W.num(t, unit, n=n)
    return _W.num(t, unit, n=12)


def temperature_range(dac: Dict[str, Any]) -> Tuple[float, float, str]:
    """(lowest, highest, words) of [AES17 4.1]'s range: the maker's rated range where the settings carry both ends
    (TEMPERATURE_MAKER_KEYS, lowest under highest), else 23 ± 5 °C."""
    lo, hi = (_setting_number(dac.get(k)) for k in TEMPERATURE_MAKER_KEYS)
    if lo is not None and hi is not None and lo < hi:
        return lo, hi, TEMPERATURE_MAKER_RANGE.format(lo=_W.num(lo), hi=_W.num(hi, "°C"))
    return TEMPERATURE_C - TEMPERATURE_SPAN_C, TEMPERATURE_C + TEMPERATURE_SPAN_C, TEMPERATURE_CLAUSE_RANGE


def condition_departures(settings: Optional[Dict[str, Any]], *, emphasis: bool = False) -> List[str]:
    """AES17's measurement conditions as departures, from the settings' dac group [design errata E11, which replaces the
    design's "asked, timed, recorded" of 10.1]: [AES17 4.1] when dac.temperatureC is not stated (absent or 0) or outside
    the maker's rated range where the settings carry one (TEMPERATURE_MAKER_KEYS), else 23 ± 5 °C; [AES17 4.5] when
    dac.warmupMin is not stated (absent or 0, as for the temperature), or is under the maker's period (WARMUP_MAKER_KEY,
    where given) or else the clause's 5 minutes (the warm-up is as stated: the program does not time it); [AES17 4.4],
    with `emphasis` (the clauses of EMPHASIS_CLAUSES), when dac.emphasis is not stated. A supplementary emphasis setting
    is no departure: [AES17 4.4] allows such a result, marked as supplementary (condition_notes, mark_supplementary)."""
    dac = dict((settings or {}).get("dac") or {})
    out: List[str] = []
    t = _setting_number(dac.get("temperatureC"))
    lo, hi, words = temperature_range(dac)
    if t is None or t == 0.0:
        out.append(TEMPERATURE_NOT_STATED)
    elif not lo - 1e-9 <= t <= hi + 1e-9:
        out.append(TEMPERATURE_OUTSIDE.format(t=_outside_words(t, lo, hi, "°C"), range=words))
    w = _setting_number(dac.get("warmupMin"))
    maker = _setting_number(dac.get(WARMUP_MAKER_KEY))
    if w is None or w == 0.0:
        # 0 is the settings' "not stated", as for the temperature and the mains voltage
        out.append(WARMUP_NOT_STATED)
    else:
        need, why = ((maker, "the maker's period") if maker is not None and maker > 0
                     else (WARMUP_CLAUSE_MIN, "the clause's period where the maker states none"))
        if w < need - 1e-9:
            out.append(WARMUP_SHORT.format(got=_W.num(w, "min"), need=f"{_W.num(need, 'min')}, {why}"))
    em = str(dac.get("emphasis") or "").strip()
    if emphasis and em not in EMPHASIS_SUPPLEMENTARY and (not em or em == EMPHASIS_NOT_STATED):
        out.append(EMPHASIS_UNSTATED)
    return out


def condition_notes(settings: Optional[Dict[str, Any]]) -> List[str]:
    """What every reading of the run carries beside its name, not as a departure: [AES17 4.4]'s mark of a supplementary
    result when dac.emphasis is a supplementary setting (the clause allows such a result, reported in addition to
    those at the maker's recommended position)."""
    em = str(dict((settings or {}).get("dac") or {}).get("emphasis") or "").strip()
    if em in EMPHASIS_SUPPLEMENTARY:
        return [EMPHASIS_SUPPLEMENTARY_WORDS.format(how=em.split(" (")[0].lower())]
    return []


EMPHASIS_NO_CONTROL = "No emphasis control"
# [AES17 4.4] with [AES17 6.2.1, 6.2.6 and 6.2.7]: those clauses report a result for each setting of an emphasis
# filter, so each of their readings says which setting it was taken with wherever the setting is stated
# [design errata E11]
EMPHASIS_TAKEN_WORDS = "taken with the DAC's emphasis {how}, as stated (AES17 4.4; {clause} reports each setting)"


def emphasis_taken_note(settings: Optional[Dict[str, Any]], clause: str) -> Optional[str]:
    """The note a reading of one of EMPHASIS_CLAUSES carries to say which emphasis setting it was taken with, where
    dac.emphasis states one; None when not stated (it departs by [AES17 4.4] then) or when the setting is supplementary
    (its mark, mark_supplementary, says the setting already)."""
    em = str(dict((settings or {}).get("dac") or {}).get("emphasis") or "").strip()
    if clause not in EMPHASIS_CLAUSES or not em or em == EMPHASIS_NOT_STATED or em in EMPHASIS_SUPPLEMENTARY:
        return None
    how = ("setting: none, the DAC having no emphasis control" if em == EMPHASIS_NO_CONTROL
           else "setting " + em[:1].lower() + em[1:])
    return EMPHASIS_TAKEN_WORDS.format(how=how, clause=clause)


def _emphasis_marked(res: Result, settings: Optional[Dict[str, Any]]) -> Result:
    """Each reading of the result named by one of EMPHASIS_CLAUSES (in any claim but none) with
    emphasis_taken_note."""
    out = []
    for r in res.readings:
        m = re.search(r"AES17 (\d+(?:\.\d+)*)", str(r.named or ""))
        note = emphasis_taken_note(settings, m.group(1)) if m and not r.is_dash else None
        out.append(dataclasses.replace(r, notes=tuple(r.notes) + (note,)) if note and note not in r.notes else r)
    res.readings = out
    return res


SUPPLEMENTARY_MARK = "supplementary"


def mark_supplementary(res: Result, settings: Optional[Dict[str, Any]]) -> Result:
    """The result with condition_notes on every reading (once each) and in its record (aes17Supplementary), and
    each reading's label marked as supplementary: inside its "(AES17 <clause>)" where it has one, else after it.
    Its name and departures are left as they are. The same result when the setting is not supplementary.
    dac.meas.run applies it to every procedure of dac.meas.aes17 and dac.meas.aes17more."""
    notes = condition_notes(settings)
    if not notes:
        return res
    out = []
    for r in res.readings:
        label = r.label
        if not label.endswith(f"{SUPPLEMENTARY_MARK})"):
            head, _, last = label.rpartition(" (")
            label = (f"{head} ({last[:-1]}, {SUPPLEMENTARY_MARK})" if head and last.endswith(")") and "AES17" in last
                     else f"{label} ({SUPPLEMENTARY_MARK})")
        out.append(dataclasses.replace(r, label=label, notes=tuple(dict.fromkeys(tuple(r.notes) + tuple(notes)))))
    res.readings = out
    res.record["aes17Supplementary"] = list(notes)
    return res


def run_departures(inp: MeasInput, part: Optional[_M.Part] = None, *, lowpass: bool = True, notch: bool = True,
                   levels: bool = True, low_level: bool = False, emphasis: bool = False) -> List[str]:
    """The departures of the run a reading carries, in words by clause (the shortfalls listed in [design 10.1]): the
    supply [AES17 4.2.1 to 4.2.3; a USB-powered DAC is taken as the supply the maker intends, a reading of the clause,
    design 10.1]; a volume control at maximum [AES17 6.2.1; design 9.3] and, of the part: an undithered stimulus, or one
    dithered at another length than the DAC's input word length where that is known (input_word_length), else at fewer
    bits than the path carries ([AES17 5.1.3, 3.7; design errata E8], on every reading; low_level is kept for callers
    and no longer changes it); a capture under 192 kHz behind a sum of bins (lowpass, [AES17 5.2.5; design 10.1]); a
    band-edge other than 20 kHz at 44.1 or 48 kHz [AES17 4.3]; with levels, a level re L1 played re 0 dBFS because L1
    is not known [AES17 6.2.1]; and with notch, the notch's Q outside 1.2 to 3 [AES17 5.2.8]. The conditions of
    [AES17 4.1, 4.4 and 4.5] come from condition_departures (emphasis True for the clauses that report each emphasis
    setting, EMPHASIS_CLAUSES). Every procedure of dac.meas.aes17 and dac.meas.aes17more words these alike."""
    dac = dict((inp.settings or {}).get("dac") or {})
    out: List[str] = []
    supply = str(dac.get("supply", "") or "").strip()
    if not supply:
        out.append("AES17 4.2: the DAC's supply is not stated")
    elif "usb" in supply.lower():
        out.append("AES17 4.2: powered from the USB bus, taken as the supply the maker intends (a reading of "
                   "the clause)")
    out += condition_departures(inp.settings, emphasis=emphasis)
    if dac.get("control") == "At maximum":
        out.append("AES17 6.2.1: the volume control is at maximum, not at its minimum operational setting (9.3)")
    if part is not None:
        sp = part.spec
        pcm = sp.fmt == "pcm"
        if pcm and sp.dither == "off" and sp.kind not in ("zero",):
            out.append("AES17 5.1.3: the stimulus is not dithered")
        # [AES17 5.1.3] dithers every digital test signal at the DAC's input word length [AES17 3.7]: judged against
        # that length where it is known, on every reading; the path's width stands in for it only where it is not
        n, how = input_word_length(inp.record)
        if n is not None:
            if pcm and sp.dither != "off" and n != int(sp.bits):
                out.append(f"AES17 5.1.3: the stimulus is dithered at {int(sp.bits)} bits; the DAC's input word "
                           f"length is {n} bits ({how})")
        else:
            width = path_width(inp.record)
            if pcm and width and width > int(sp.bits):
                out.append(f"AES17 5.1.3: the stimulus is dithered at {int(sp.bits)} bits; the path carries {width}")
        if lowpass and int(part.capture.fs) < LOWPASS_CAPTURE_MIN_HZ:
            out.append(f"AES17 5.2.5: captured at {_W.num(part.capture.fs / 1000.0, 'kHz')}, under "
                       f"{_W.num(LOWPASS_CAPTURE_MIN_HZ / 1000.0, 'kHz')}, so the low-pass as a sum of bins may "
                       f"take in what folds into the band")
        edge = float(dac.get("bandEdge", _T.UPPER_BAND_EDGE_HZ) or _T.UPPER_BAND_EDGE_HZ)
        out += edge_departures(int(sp.rate), edge)
        if levels and sp.level is not None and inp.l1_dbfs is None:
            out.append(L1_UNKNOWN_DEPARTURE)
    if notch:
        q = float(dac.get("notchQ", _T.AES17_NOTCH_Q) or _T.AES17_NOTCH_Q)
        if not (_F.NOTCH_Q_RANGE[0] - 1e-9 <= q <= _F.NOTCH_Q_RANGE[1] + 1e-9):
            out.append(f"AES17 5.2.8: the notch's Q is {_W.sig(q)}, outside 1.2 to 3")
    from dac.pathcheck import converting              # here: dac.pathcheck reads this module's names
    if converting(dac):
        out.append(CONVERTED_DEPARTURE)
    return out


def converted(r: Reading) -> Reading:
    """A reading of a run whose player is stated as converting the files (dac.pathcheck.converting): one named after a
    clause carries CONVERTED_DEPARTURE, and so is by the clause's method, whatever procedure worded it (DSD's take no
    run_departures); any other is as it was."""
    form = claim_form(r.named)
    if form == CLAIM_NONE or CONVERTED_DEPARTURE in r.departures:
        return r
    named = claim(r.named.removeprefix("AES17 "), CLAIM_METHOD) if form == CLAIM_FULL else r.named
    return dataclasses.replace(r, departures=tuple(r.departures) + (CONVERTED_DEPARTURE,), named=named,
                               label=labelled(r.label, named))


def dithered_zero(sp: _M.SignalSpec) -> bool:
    """[AES17 3.14]: digital zero is dither alone; True for a signal that is that (not all-zero codes, not a tone)."""
    return sp.kind == "zero" and sp.zero == "dither" and sp.dither != "off"


def zero_departures(clause: str, part: Optional[_M.Part]) -> List[str]:
    """[AES17 3.14]: a departure by the clause where the part read as its digital zero is not dither alone."""
    if part is None or dithered_zero(part.spec):
        return []
    what = "all-zero codes" if part.spec.kind == "zero" else f"a {part.spec.kind} signal"
    return [f"AES17 {clause}: the part read as digital zero carried {what}, not dither alone (3.14)"]


# [AES17 6.2.1]: every level of the clauses is relative to L1; without it the run plays and reads them against full
# scale
CONVERTED_DEPARTURE = ("the player converts the files before the DAC, so this is a reading of the player and the DAC "
                       "together")
L1_UNKNOWN_DEPARTURE = ("AES17 6.2.1: L1 is not known in this run, so each level was played and read against full "
                        "scale (0 dBFS)")


class _Dash(Exception):
    """A reading that can't be made, with its reason [design 0, rule 2]."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------------

def _db10(p: float) -> float:
    return 10.0 * math.log10(p) if p > 0 else -math.inf


def _db20(a: float) -> float:
    return 20.0 * math.log10(a) if a > 0 else -math.inf


def _key_num(v: float) -> str:
    """A number in a reading's key (not words): a whole number without a point, else to 3 decimals."""
    v = float(v)
    r = round(v, 3)
    return str(int(r)) if r == int(r) else f"{r:.3f}".rstrip("0")


def _hz(v: float) -> str:
    return _W.num(v, "Hz", n=4)


def linked(series: Series, keys: Sequence[Optional[str]]) -> Series:
    """The series with each point's reading named where the series is built: keys[i] is the key of the reading (on the
    series' channel) that point i draws, or None for a point that is no reading. The analysis then sets each such point
    from its own reading as the clock's gate left it, a dash a gap and a bound with its sign [design 8.4; AES17 6.3.2],
    never from another reading that happens to share its value. Held as the series' attribute reading_keys, which
    dac.model.Series does not serialise. The program's own link."""
    keys = list(keys)
    if len(keys) != len(series.x):
        raise ValueError(f"{len(keys)} reading keys for the {len(series.x)} points of {series.key}")
    series.reading_keys = keys
    return series


def _off_db(v: float, asked: float, unit: str = "dB") -> str:
    """A level that is not the one asked, with as many figures as it takes to print differently (-60.02 dB, never
    "-60 dB" beside "not -60 dB")."""
    return next((w for n in range(3, 7) for w in [_W.db(v, unit, n=n)] if w != _W.db(asked, unit)), _W.db(v, unit, n=7))


def _band_words(lo: float, hi: float) -> str:
    return f"band {_hz(lo)} to {_hz(hi)}"


def _parse_level(name: str) -> Optional[float]:
    """The last field of a part's name as a number ("lvl:-20" -> -20), or None."""
    try:
        return float(name.split(":")[-1])
    except ValueError:
        return None


def _parse_freq(name: str) -> Optional[float]:
    """The middle field of "f:<hz>:<db>" or "xt:<hz>:<ch>"."""
    bits = name.split(":")
    try:
        return float(bits[1])
    except (IndexError, ValueError):
        return None


class _Ctx:
    """What one procedure call knows besides its parts: the DAC's settings, the characterisation, L1 and L2."""

    def __init__(self, inp: MeasInput):
        self.inp = inp
        st = inp.settings or {}
        self.dac: Dict[str, Any] = dict(st.get("dac") or {})
        self.char: Optional[Characterisation] = _CP.own_figures(inp.analyzer, inp.settings)
        self.q = float(self.dac.get("notchQ", _T.AES17_NOTCH_Q))
        self.edge_set = float(self.dac.get("bandEdge", _T.UPPER_BAND_EDGE_HZ) or _T.UPPER_BAND_EDGE_HZ)
        self.l1 = inp.l1_dbfs
        self.l2 = inp.l2_v

    # -- the band ---------------------------------------------------------------------------------------------------
    def band(self, part: _M.Part) -> Tuple[float, List[str], List[str]]:
        """(band-edge in Hz, departures, notes) for a reading of this part [AES17 4.3]; a capture that falls short of
        the band-edge departs by the same clause."""
        deps: List[str] = []
        notes: List[str] = []
        edge = self.edge_set
        rate = int(part.spec.rate)
        deps += edge_departures(rate, edge)
        if rate not in AES17_EDGE_RATES and abs(edge - _T.UPPER_BAND_EDGE_HZ) > 1e-6:
            notes.append(f"Band-edge {_hz(edge)} as set (AES17 4.3 lets the maker state another at this rate).")
        reach = min(_F.highpass_top(part.capture.fs), 0.5 * part.grid.fs if part.grid else math.inf)
        if edge > reach:
            deps.append(f"AES17 4.3: the capture reaches only {_hz(reach)}, under the band-edge of {_hz(edge)}")
            edge = reach
        return edge, deps, notes

    def reach(self, part: _M.Part) -> float:
        """How far a wide reading goes: the capture's usable top (0.45 of its rate, [design 2.3, 12.8]), inside the
        grid."""
        return float(min(_F.highpass_top(part.capture.fs), 0.5 * part.grid.fs))

    # -- the departures of the run ([design 10.1]'s shortfalls) --------------------------------------------------------
    def run_departures(self, part: Optional[_M.Part], *, lowpass: bool = True, levels: bool = True,
                       low_level: bool = False, emphasis: bool = False) -> List[str]:
        """The module-level run_departures for this call's input (the notch's Q checked, as every reading here has
        always carried it)."""
        return run_departures(self.inp, part, lowpass=lowpass, notch=True, levels=levels, low_level=low_level,
                              emphasis=emphasis)

    # -- levels re L1 -----------------------------------------------------------------------------------------------
    def re_l1(self, part: _M.Part, ch: Optional[str] = None, want: Optional[float] = None) -> Tuple[Optional[float], str]:
        """The part's level re L1 in dB and the words for its reference. want: the level its clause asks for, dB re L1: of
        the level stated and the one the signal sent on channel ch holds (sent_dbfs), the one further from it."""
        lvl = part.spec.level
        if lvl is None:
            return None, ""
        sent = None if want is None else sent_dbfs(part, ch)
        if sent is not None:
            lvl = max((float(lvl), sent), key=lambda v: abs(v - float(self.l1 or 0.0) - want))
        if self.l1 is None:
            return float(lvl), "re 0 dBFS (L1 not known in this run)"
        return float(lvl) - float(self.l1), f"re L1 ({_W.db(self.l1, 'dBFS')})"

    def level_notes(self, part: _M.Part) -> List[str]:
        """[design 11.1]: the test level and what it is relative to, as a note ("test level -1 dB re L1 (-1 dBFS)");
        nothing for a part with no level (digital zero)."""
        lvl = part.spec.level
        if lvl is None:
            return []
        if self.l1 is None:
            return [_W.minus(f"test level {_W.db(float(lvl), 'dBFS')} (L1 not known in this run)")]
        return [_W.minus(f"test level {_W.db(float(lvl) - float(self.l1))} re L1 ({_W.db(float(lvl), 'dBFS')})")]

    # -- the analyzer's own -----------------------------------------------------------------------------------------
    def own_noise_v2(self, part: _M.Part, ch: str, lo: float, hi: float, weight: str = "none",
                     notch: Optional[_F.Notch] = None) -> Optional[float]:
        """The analyzer's own noise power (V^2) in [lo, hi] through the weighting and notch, taken as white from its
        characterised 20 Hz to 20 kHz figure on this part's range and capture rate [design 7.6, 2.2]; None when not
        characterised. The figure the three-times rule of [AES17 5.2.11] is judged against."""
        if self.char is None:
            return None
        try:
            n = self.char.own_noise(part.capture.input_range, part.capture.fs, ch)
        except ValueError:
            return None
        if n is None:
            return None
        # the band's share of the characterised band, white noise taken through the weighting and notch
        share = _white_hz(lo, hi, weight, notch) / (CHAR_BAND[1] - CHAR_BAND[0])
        return 10.0 ** (n / 10.0) * share

    def loopback(self, part: _M.Part, ch: str, h: int, tone_dbv: float, f0: float) -> Optional[Dict[str, Any]]:
        """The analyzer in loopback beside harmonic h (dac.capture.Characterisation.loopback), or None."""
        if self.char is None:
            return None
        try:
            return self.char.loopback(part.capture.input_range, float(part.capture.input_range) - tone_dbv, h, ch, f0)
        except ValueError:
            return None

    def loopback_dbc(self, part: _M.Part, ch: str, h: int, tone_dbv: float, f0: float) -> Optional[float]:
        """The analyzer in loopback beside harmonic h, dBc, where it is a limit on the analyzer's own: None when not
        characterised, and when held from a quieter tone (context only [design 2.2, 11.2]; loopback() has it)."""
        lb = self.loopback(part, ch, h, tone_dbv, f0)
        return None if lb is None or lb.get("heldNearerTop") else float(lb["dbc"])

    def held_in_volts(self, part: _M.Part, ch: str, h: int, tone_dbv: float) -> Optional[Tuple[float, float]]:
        """(dBc, distance held from) for harmonic h of a tone on the lowest range further under it than the furthest
        distance read: that point's figure held at the same level in volts, so its dBc rises dB for dB as the tone
        falls. [design 2.2]: there the input's low-level term is fixed under the range's full scale whatever the tone's
        level, and the figure read at the furthest distance holds it and what still falls with level, so the held one
        errs on the large side. None elsewhere, and None where another order or channel was read as far under as the tone
        or further: there this order was missed, not out of reach. The tone's level is the one at the input, or at the
        device where that is further under (Characterisation.at_device). The program's own rule."""
        if self.char is None or int(part.capture.input_range) != _T.RANGES_DBV[0]:
            return None
        pts = self.char._grid(_T.RANGES_DBV[0], str(int(h)), ch)
        u, b = float(part.capture.input_range) - float(tone_dbv), self.char.before(ch)
        if not pts or not self.char.gain_known(ch) or min(u, u - b) <= self.char.furthest_under(_T.RANGES_DBV[0]):
            return None
        u = max(u, u - b)
        far = max(pts)
        return float(pts[far]) + (u - far), far

    def own_harm_dbc(self, part: _M.Part, ch: str, h: int, tone_dbv: float, f0: float) -> Optional[float]:
        """The analyzer's harmonic h, dBc, as its own THD+N takes it: loopback_dbc, else held_in_volts's."""
        d = self.loopback_dbc(part, ch, h, tone_dbv, f0)
        if d is None:
            hv = self.held_in_volts(part, ch, h, tone_dbv)
            d = None if hv is None else hv[0]
        return d


def sent_dbfs(part: _M.Part, ch: Optional[str] = None) -> Optional[float]:
    """The level the signal sent holds on channel ch (None: the louder one), dBFS, by its own line list: a tone's line, for
    a pair the sine with the pair's peak (their amplitudes summed [design errata E6]). None where it holds none, and for a
    signal whose lines are not its level (a gated tone, a multitone)."""
    if getattr(part.spec, "kind", "sine") not in ("sine", "sigmod", "pair"):
        return None
    by: Dict[str, float] = {}
    for ln in getattr(part.sent, "lines", ()) or ():
        if ln.role == "tone" and ln.amp > 0:
            by[ln.channel] = by.get(ln.channel, 0.0) + float(ln.amp)
    a = by.get(ch) if ch else max(by.values(), default=None)
    return None if a is None else _db20(a)


def _white_hz(lo: float, hi: float, weight: str = "none", notch: Optional[_F.Notch] = None) -> float:
    """The width in Hz that white noise of unit density keeps in [lo, hi] through the weighting and notch (their power
    gains integrated over the band)."""
    if hi <= lo:
        return 0.0
    f = np.linspace(lo, hi, 4001)
    g = np.ones_like(f)
    if weight and weight != "none":
        g = g * _F.weighting(weight, f)
    if notch is not None:
        g = g * _F.notch_response(notch, f)
    return float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(f)))


def _stimulus_noise_v2(part: _M.Part, tone: _M.LineFit, lo: float, hi: float, weight: str,
                       notch: Optional[_F.Notch]) -> float:
    """The stimulus's own dither and rounding as the DAC plays it, in V^2 through the band, weighting and notch: TPDF
    of +-1 LSB at the stimulus's word length with rounding to nearest is LSB^2/4, white to half the DAC's rate
    ([design 5.2; AES17 5.1.3];
    without dither the rounding alone, LSB^2/12), scaled to volts by the gain read from the tone's own line. A
    16-bit stimulus puts this near -94 dBFS in band, far over a good DAC's own noise (the mute check beside
    [AES17 6.4.2], [design 10.1]). The program's own correction."""
    sp = part.spec
    if sp.fmt != "pcm" or not tone.line.amp > 0:
        return 0.0
    lsb = 2.0 ** -(int(sp.bits) - 1)                      # one step of the codes, as a share of full-scale peak
    var = lsb * lsb * (MUTE_DITHER_TPDF_LSB2 if sp.dither == "tpdf" else MUTE_ROUNDING_LSB2)
    v_per_fs = tone.amp_v / tone.line.amp                  # volts of peak per full-scale peak
    density = var * v_per_fs * v_per_fs / (0.5 * float(sp.rate))
    return density * _white_hz(lo, min(hi, 0.5 * float(sp.rate)), weight, notch)


def _grid_ok(part: _M.Part) -> None:
    if part.capture.overloaded:
        raise _Dash("the analyzer's input was overloaded on this capture")
    if part.split is None or part.grid is None:
        why = grid_why(part)
        raise _Dash(f"{NOT_ON_GRID}: {why}" if why else NOT_ON_GRID)


def _tone(part: _M.Part, ch: str) -> _M.LineFit:
    """The fitted line of the strongest tone sent on channel ch."""
    _grid_ok(part)
    fits = [lf for lf in part.split.lines.get(ch, []) if lf.line.role == "tone" and lf.line.amp > 0
            and lf.line.channel == ch]
    if not fits:
        raise _Dash(f"no tone was sent on the {ch} channel")
    lf = max(fits, key=lambda x: x.line.amp)
    if not lf.amp_v > 0:
        raise _Dash("the tone was not found in the capture")
    return lf


def _line_at(part: _M.Part, ch: str, f: float) -> Optional[_M.LineFit]:
    best = None
    for lf in part.split.lines.get(ch, []):
        if abs(lf.line.freq - f) < 1e-6 * max(1.0, f):
            best = lf
    return best


def _bsum(part: _M.Part, ch: str, lo: float, hi: float, weight: str = "none",
          notch: Optional[_F.Notch] = None, lowpass: bool = True) -> float:
    """The band sum from lo to hi, by default as AES17's standard low-pass from 20 Hz (lo) to the band-edge hi, flat
    through both [AES17 5.2.5] (dac.clock.coherent.band_sum's lowpass); lowpass False for a band that is not that
    low-pass (the wide reading to the capture's reach, the band at the tone)."""
    if hi <= lo:
        return 0.0
    return float(_C.band_sum(part.split, ch, lo, hi, fs=int(part.grid.fs), weight=weight, notch=notch,
                             lowpass=lowpass))


def _bins_words(part: _M.Part, ch: str, bins: _F.Notch) -> str:
    """Removed bins in words at the widths _bsum applied them [design Decision 8; AES17 5.2.8, B.3]: on the remainder's
    spectrum (Hann blocks of dac.clock.coherent.remainder_block) a band narrower than the window's main lobe is widened
    to it (dac.spectra.notch_as_applied), and its describe() then gives the width applied, the width asked and a Q as
    applied outside 1.2 to 3; the coherent part is taken out over its own width (the fitted lines: the width asked)."""
    from types import SimpleNamespace
    from dac import spectra as _SP
    rem = part.split.remainder.get(ch) if part.split is not None and part.split.remainder else None
    if rem is None or len(rem) < 2 or part.grid is None:
        return bins.describe()
    fs = float(part.grid.fs)
    used = _SP.notch_as_applied(SimpleNamespace(window_name="hann",
                                                bin_hz=fs / _C.remainder_block(len(rem), fs, lo=LOW_HZ)), bins)
    if used.widened_from_hz is None:
        return bins.describe()
    if part.split.method == "lines":
        return used.describe() + f"; the fitted lines taken out over the {_W.num(bins.width, 'Hz')} asked"
    coh = np.asarray(part.split.coherent[ch], dtype=float)
    cw = _SP.notch_as_applied(SimpleNamespace(window_name="rect", bin_hz=fs / max(len(coh), 1)), bins).width
    return used.describe() + f"; the coherent part taken out over {_W.num(cw, 'Hz')}"


def _bparts(part: _M.Part, ch: str, lo: float, hi: float) -> Tuple[float, float]:
    if hi <= lo:
        return 0.0, 0.0
    return _C.band_parts(part.split, ch, lo, hi, fs=int(part.grid.fs))


def _outside_line(part: _M.Part, ch: str, lo: float, hi: float, f0: float, weight: str = "none",
                  notch: Optional[_F.Notch] = None, lowpass: bool = False) -> float:
    """The tone's own line at f0 on channel ch, in V^2 through the weighting and notch, when it lies outside [lo, hi];
    0 when it lies inside (the band sum already holds it) or is not on the split's list. A band meant to hold the tone
    holds it wherever the signal library put it: a tone asked at the band-edge and moved a hair past it ([AES17 5.1.4]
    allows 0.05 %) must not drop out of the total it is read against. The program's own safeguard. A tone further
    past an end (a band-edge set well under it) was not meant to lie in the band: it is not added.

    On a period-average split the band sum reads the line's bin by the share of its cell inside the ends it runs to
    (lowpass: half a bin past each, dac.clock.coherent.band_parts); only the rest is added, so the line counts once."""
    if lo <= f0 <= hi:
        return 0.0
    if not lo * (1.0 - FREQ_TOL) <= f0 <= hi * (1.0 + FREQ_TOL):
        return 0.0
    lf = _line_at(part, ch, f0)
    if lf is None:
        return 0.0
    g = _weight_at(weight, f0)
    if notch is not None:
        g *= float(_F.notch_response(notch, np.array([f0]))[0])
    share = 0.0
    if part.split.method != "lines":
        coh = part.split.coherent.get(ch)
        n = len(coh) if coh is not None else 0
        if n >= 2:
            b = float(part.grid.fs) / n
            a, z = _C._lowpass_ends(lo, hi, 0.5 * b, b) if lowpass else (lo, hi)
            fk = round(f0 / b) * b                          # the bin the line lies on, a whole number of cycles
            share = min(1.0, max(0.0, min(fk + 0.5 * b, z) - max(fk - 0.5 * b, a)) / b)
    return 0.5 * lf.amp_v ** 2 * g * (1.0 - share)


def _bsum_tone(part: _M.Part, ch: str, lo: float, hi: float, f0: float, weight: str = "none",
               notch: Optional[_F.Notch] = None, lowpass: bool = True) -> float:
    """_bsum of a band meant to hold the tone at f0: its own line counted even where it lies past an end."""
    return (_bsum(part, ch, lo, hi, weight=weight, notch=notch, lowpass=lowpass)
            + _outside_line(part, ch, lo, hi, f0, weight, notch, lowpass=lowpass))


def _bparts_tone(part: _M.Part, ch: str, lo: float, hi: float, f0: float) -> Tuple[float, float]:
    """_bparts of a band meant to hold the tone at f0 (its own line in the coherent part wherever it lies)."""
    coh, rem = _bparts(part, ch, lo, hi)
    return coh + _outside_line(part, ch, lo, hi, f0), rem


def _weight_at(weight: str, f: float) -> float:
    if not weight or weight == "none":
        return 1.0
    return float(_F.weighting(weight, np.array([f]))[0])


def _absent(key: str, label: str, unit: str, reason: str = NOT_MEASURED, channel: str = "") -> Reading:
    return _M.dash(key, label, unit, reason, channel=channel)


def _finish(r: Reading, clause: Optional[str], deps: Sequence[str], *, aes: bool = True) -> Reading:
    """Name the reading under [design 0, rule 3]: "AES17 <clause>" when nothing departed, "by the method of AES17
    <clause>" otherwise, and "" for a reading shown beside the standard's (aes False). The label carries the same words
    (labelled)."""
    deps = tuple(dict.fromkeys(deps))
    if clause is None or not aes:
        return dataclasses.replace(r, departures=deps, named="", label=labelled(r.label, ""))
    named = claim(clause, CLAIM_METHOD if deps else CLAIM_FULL)
    return dataclasses.replace(r, departures=deps, named=named, label=labelled(r.label, named))


# what a departure says of the signal played, after "AES17 <clause>: ": its dither, codes, frequency or level
_PLAYED_WORDS = re.compile(r"the stimulus is |the part read as digital zero carried |the undriven channel carried |"
                           r"both channels carried |the (?:tone|pair|signal|multitone|reference|sweep)"
                           r"(?:'s level is not stated| is at | was played at | at )")


def withdrawn_departures(departures: Iterable[str]) -> Tuple[str, ...]:
    """What still holds of a reading's departures once the reading is withdrawn (a break in the stream, the clock's
    gate): those that state a fact about what was played. One about the reading, or about the sweep it was judged
    with, goes with it. The one rule of it: the sweeps' functions below leave these on a dash, and app.dacanalyse puts
    them in the run's notes."""
    return tuple(d for d in departures if _PLAYED_WORDS.match(d.partition(": ")[2]))


# A sweep's coverage is judged on the points read, not on the points played [AES17 6.2.3, 6.2.7, 6.3.2, 6.3.7, 6.5.2,
# 6.6.7; design errata E5]: each procedure keeps in its record, under this key, the groups its clause sweeps (one per
# channel, level or driven direction) with the reading each point gives, and sweep_coverage_departures words the
# shortfall from the points that stand as figures, at the procedure's end and again after the clock's gate [design 8.4]
SWEEP_COVERAGE_RECORD = "sweepCoverage"
# the words a shortfall is said in (dac.grid.aes17_sweep_shortfalls, and the steps of a level sweep), after "AES17 <c>: "
_COVERAGE_WORDS = re.compile(r"the sweep (?:starts|ends) at |the sweep steps by up to |steps of up to |the steps read end at |"
                             r"no frequency was swept$|.+ is not among the frequencies$")


def coverage_group(clause: str, channel: str, keys: Dict[str, float], *, step: str, edge: Optional[float] = None,
                   rate: Optional[int] = None, ref_hz: Optional[float] = None, fixed: Sequence[float] = (),
                   most_db: Optional[float] = None, slack_db: float = 0.0, also: Sequence[str] = (),
                   stop_db: Optional[float] = None, stop_words: str = "") -> Dict[str, Any]:
    """One sweep for SWEEP_COVERAGE_RECORD: the readings (keys, each its point: hertz, or dB re L1 for step "levels")
    of one channel ("" for a reading of both) whose figures are the points read; step "octave" or "third" (with edge,
    rate and ref_hz as dac.grid.aes17_sweep_shortfalls takes them; fixed, points read elsewhere that always count) or
    "levels" (adjacent levels no further apart than most_db, slack_db allowed; stop_db, the level whose reading
    stopped the sweep, said with stop_words: the levels that stand must reach it [AES17 6.3.7]); also, readings that
    carry the departure without being a point (a headline)."""
    return {"clause": clause, "channel": channel, "keys": {str(k): float(x) for k, x in keys.items()}, "step": step,
            "edge": edge, "rate": rate, "refHz": ref_hz, "fixed": [float(x) for x in fixed], "mostDb": most_db,
            "slackDb": slack_db, "also": list(also), "stopDb": None if stop_db is None else float(stop_db),
            "stopWords": stop_words}


def _coverage_words(g: Dict[str, Any], xs: Sequence[float]) -> List[str]:
    if g["step"] == "levels":
        lv = sorted(set(xs), reverse=True)
        gaps = [a - b for a, b in zip(lv, lv[1:])]
        out = []
        if gaps and max(gaps) > float(g["mostDb"]) + float(g.get("slackDb") or 0.0):
            out.append(f"steps of up to {_off_db(max(gaps), float(g['mostDb']))}, not {_W.db(float(g['mostDb']))} at most")
        # the step that stopped the sweep no longer stands: the steps that do end short of the stop
        stop = g.get("stopDb")
        if stop is not None and lv and lv[-1] > float(stop) + 1e-9:
            out.append(f"the steps read end at {_W.db(lv[-1])} re L1, above the stop at {_W.db(float(stop))} re L1, "
                       f"{g.get('stopWords') or 'which is not read'}")
        return out
    return _G.aes17_sweep_shortfalls(list(xs) + list(g.get("fixed") or []), g["step"], float(g["edge"]),
                                     g.get("rate"), ref_hz=g.get("refHz"))


def sweep_coverage_departures(res: Result) -> Result:
    """Each sweep of the record's SWEEP_COVERAGE_RECORD judged on the points whose readings stand as figures: the
    shortfall words of its clause, as they stand on each named reading of the group, are put in place of any it
    carried before, and a reading the clause's full name was given departs by the method's [design 0, rule 3]. A dash
    keeps what withdrawn_departures leaves it."""
    groups = res.record.get(SWEEP_COVERAGE_RECORD) if isinstance(res.record, dict) else None
    for g in groups or []:
        clause, ch, keys, also = g["clause"], g["channel"], g["keys"], set(g.get("also") or [])
        xs = [keys[r.key] for r in res.readings if r.key in keys and r.channel == ch and not r.is_dash]
        words = [f"AES17 {clause}: {w}" for w in _coverage_words(g, xs)]
        head = f"AES17 {clause}: "
        for i, r in enumerate(res.readings):
            if r.channel != ch or (r.key not in keys and r.key not in also):
                continue
            if r.is_dash:
                res.readings[i] = dataclasses.replace(r, departures=withdrawn_departures(r.departures))
                continue
            if not r.named:
                continue
            kept = [d for d in r.departures if not (d.startswith(head) and _COVERAGE_WORDS.match(d[len(head):]))]
            deps = tuple(dict.fromkeys(kept + words))
            if deps == tuple(r.departures):
                continue
            named = claim(clause, CLAIM_METHOD) if deps and claim_form(r.named) == CLAIM_FULL else r.named
            res.readings[i] = dataclasses.replace(r, departures=deps, named=named, label=labelled(r.label, named))
    return res


def _line_band_note(part: _M.Part) -> str:
    """[AES17 5.2.9]: where a band-pass is used it shall be noted. A fitted line passes the tone and what lies within
    about a bin of the record of it, so it is in effect a band-pass of that width about the tone. For
    [AES17 6.2.3 to 6.2.5] this is a note, not a departure [design errata E4]."""
    n = len(part.grid.left) if part.grid is not None else 0
    width = float(part.grid.fs) / n if n else math.nan
    return (f"read through a band-pass about the tone (AES17 5.2.9, noted): the tone's fitted line, in effect "
            f"{_W.num(width, 'Hz')} wide (one bin of the record)")


def _margin_departure(r: Reading) -> List[str]:
    """[AES17 5.2.11]: a figure the analyzer is not shown three times better than (judged as [design 11.2] and
    dac.standing have it)."""
    st = r.standing
    if r.is_dash or st is None:
        return []
    if st.word == "verified":
        return []
    if st.word == "not judged":
        return ["AES17 5.2.11: the analyzer's own figure is not known here, so its three-times margin is not shown"]
    return [f"AES17 5.2.11: the analyzer is not shown three times better than this figure ({st.word})"]


def _dash_from(key: str, label: str, unit: str, e: _Dash, channel: str = "", clause: Optional[str] = None,
               aes: bool = True) -> Reading:
    """A dash with its reason; never under the standard's name (nothing was measured to meet it)."""
    return _M.dash(key, label, unit, e.reason, channel=channel)


# ---------------------------------------------------------------------------------------------------------------------
# THD+N [AES17 6.3.1] on one part and channel: the arithmetic the other procedures share
# ---------------------------------------------------------------------------------------------------------------------

def _thdn(ctx: _Ctx, part: _M.Part, ch: str) -> Dict[str, Any]:
    """Every power THD+N needs, in V^2, and the figures in dB.

    [AES17 6.3.1]: the low-pass sum from 20 Hz to the band-edge [AES17 5.2.5]; the fundamental removed by the
    second-order notch of Q dac.notchQ applied to the spectrum ([AES17 5.2.8] sets only the Q; the shape is
    [design Decision 8]'s); the residual over the TOTAL signal read through the same low-pass ([design 10.1, the row
    for 6.3.1; Dunn AN-5 pp. 117-118]: read wide, a DAC's ultrasonic noise swells the total). Beside it: the same notch
    as removed bins, and the narrow notch (the tone's own line and the guard round it taken out, nothing else); what
    lies in the guard is its own line, "close to the tone" [design 7.3]. The out-of-band reading [design Decision 6]
    reads both residual and total to the capture's reach."""
    tone = _tone(part, ch)
    f0 = float(tone.line.freq)
    edge, deps, notes = ctx.band(part)
    fund = 0.5 * tone.amp_v ** 2
    notch = _F.Notch(f0, ctx.q)
    bins = _F.Notch(f0, ctx.q, shape="removed-bins")
    # the total holds the tone's own line wherever it landed (a tone at the band-edge may sit a hair past it)
    total = _bsum_tone(part, ch, LOW_HZ, edge, f0)
    if not total > 0:
        raise _Dash("nothing was read in the band")
    res = _bsum(part, ch, LOW_HZ, edge, notch=notch)
    res_bins = _bsum(part, ch, LOW_HZ, edge, notch=bins)
    g = _T.GUARD_HZ
    coh_g, rem_g = _bparts_tone(part, ch, max(LOW_HZ, f0 - g), min(edge, f0 + g), f0)
    # the tone's line is taken out only where the total holds it: a tone further past the band-edge than
    # [AES17 5.1.4]'s tolerance is not in the total, and taking it out would leave nothing (the program's own rule)
    # (the total holds it whole once, _outside_line adding what the sum's end bin left out)
    fund_in = fund if LOW_HZ <= f0 <= edge or (LOW_HZ * (1.0 - FREQ_TOL) <= f0 <= edge * (1.0 + FREQ_TOL)
                                               and _line_at(part, ch, f0) is not None) else 0.0
    close = max(coh_g - fund_in, 0.0) + rem_g
    narrow = max(total - fund_in - close, 0.0)
    top = ctx.reach(part)
    total_w = _bsum_tone(part, ch, LOW_HZ, top, f0, lowpass=False)
    res_w = _bsum(part, ch, LOW_HZ, top, notch=notch, lowpass=False)
    tone_dbv = _db20(tone.amp_v / math.sqrt(2.0))
    harmonics = [h for h in range(2, HARMONICS_MAX + 1) if h * f0 <= edge]
    # [AES17 5.2.11, Table 2]: the analyzer's own THD+N holds every harmonic of its own in the band, beyond the tenth
    # too ([design 2.2]: its low-level term has harmonics to the tenth and beyond); those above the orders characterised
    # are taken as negligible (own_harm_needed)
    own_harmonics = [h for h in range(2, int(edge // f0) + 2) if h * f0 <= edge]
    return {"tone": tone, "f0": f0, "edge": edge, "bandDeps": deps, "bandNotes": notes, "fund": fund,
            "total": total, "res": res, "resBins": res_bins, "close": close, "narrow": narrow, "top": top,
            "totalWide": total_w, "resWide": res_w, "notch": notch, "toneDbv": tone_dbv, "harmonics": harmonics,
            "ownHarmonics": own_harmonics}


def _own_thdn_db(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any], lo: float, hi: float,
                 notch: Optional[_F.Notch], scale: Optional[float] = None) -> Optional[float]:
    """The analyzer's own THD+N against this part's total: its noise in the band (white, from the
    characterisation) and its loopback harmonics in band, as powers [design 7.6]. None without its noise. The figure
    [AES17 5.2.11]'s margin is judged against; scale 1.0 gives the same as a level in dBV, for the residual's own
    level.

    The analyzer's accuracy in THD+N is its noise and its distortion together [AES17 5.2.11, Table 2]. With a harmonic
    in band of the orders characterised (own_harm_needed) that has no loopback figure (or one held from a quieter tone)
    what is known is only part of it: enough to
    show the analyzer limits the reading, never enough to verify it nor to bound the DAC's (_own_harm_known, given to
    dac.standing as harmonics_known). The program's own rule."""
    n = ctx.own_noise_v2(part, ch, lo, hi, notch=notch)
    if n is None:
        return None
    return _db10((n + _own_harm_v2(ctx, part, ch, t, notch)) / (t["total"] if scale is None else scale))


def _own_harm_v2(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any], notch: Optional[_F.Notch],
                 weight: str = "none") -> float:
    """The analyzer's loopback harmonics in band through the notch and weighting, V^2 [design 7.6]; 0 when none is
    known."""
    hp = 0.0
    for h in t["ownHarmonics"]:
        d = ctx.own_harm_dbc(part, ch, h, t["toneDbv"], t["f0"])
        if d is not None:
            hp += t["fund"] * 10.0 ** (d / 10.0) * (float(_F.notch_response(notch, np.array([h * t["f0"]]))[0])
                                                     if notch is not None else 1.0) * _weight_at(weight, h * t["f0"])
    return hp


def own_under_tone(ctx: _Ctx, part: _M.Part, ch: str, edge: float, ref_v: float, weight: str = "none",
                   notch: Optional[_F.Notch] = None) -> Tuple[Dict[str, Any], List[str]]:
    """What a dynamic range read under this part's tone (ref_v, volts RMS, over all that is left in the band to `edge`, the
    tone's harmonics with it [AES17 6.4.1]) is judged against [AES17 5.2.11, Table 2]: the analyzer's own noise through the
    weighting and notch and its harmonics at this tone's level, as THD+N's claim takes them (_own_harm_v2,
    _own_harm_known). dac.standing.judged's arguments, and the notes on those harmonics."""
    tone = _tone(part, ch)
    f0, fund = float(tone.line.freq), 0.5 * tone.amp_v ** 2
    t = {"f0": f0, "fund": fund, "toneDbv": _db10(fund), "ownHarmonics": [h for h in range(2, int(edge // f0) + 2)
                                                                      if h * f0 <= edge]}
    n = ctx.own_noise_v2(part, ch, LOW_HZ, edge, weight=weight, notch=notch)
    if n is None:
        return {"own_db": None, "kind": "noise", "larger_is_better": True}, []
    hp = _own_harm_v2(ctx, part, ch, t, notch, weight)
    return {"own_db": _S.dr_limits(ref_v, _db10(n + hp))[0], "kind": "noise", "larger_is_better": True,
            "coherent_db": _S.dr_limits(ref_v, _db10(hp))[0] if hp > 0 else None,
            "harmonics_known": _own_harm_known(ctx, part, ch, t)}, _own_notes(ctx, part, ch, t)


def own_harm_needed(h: int) -> bool:
    """An order of the analyzer's own harmonics the characterisation defines (2 to CHAR_HARMONICS_MAX [design 7.6]):
    one in band there with no figure that limits it leaves the analyzer's own not known. Orders above it have no figure
    by design and are taken as [design 2.2] has the analyzer's harmonics beyond those read: far under the band's noise,
    not moving a THD+N figure (beyond_char_note says so on the reading)."""
    return int(h) <= CHAR_HARMONICS_MAX


def beyond_char_note(orders: Iterable[int]) -> List[str]:
    """The note on a reading whose band holds harmonics of the analyzer's own above the characterised orders with no
    figure (orders: those harmonics; the ones not above CHAR_HARMONICS_MAX are left out): taken as negligible
    [design 2.2, 7.6]. Empty when there are none."""
    hs = sorted({int(h) for h in orders if not own_harm_needed(h)})
    if not hs:
        return []
    runs: List[List[int]] = []
    for h in hs:
        if runs and h == runs[-1][1] + 1:
            runs[-1][1] = h
        else:
            runs.append([h, h])
    words = ", ".join(str(a) if a == b else f"{a}, {b}" if b == a + 1 else f"{a} to {b}" for a, b in runs)
    many = len(hs) > 1
    return [f"the analyzer's own harmonic{'s' if many else ''} of order{'s' if many else ''} {words} in the band "
            f"{'are' if many else 'is'} not characterised (7.6 reads 2 to {CHAR_HARMONICS_MAX}): taken as far under "
            f"the band's noise, not moving this figure (2.2)"]


def _own_harm_known(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any]) -> bool:
    """Every harmonic of the analyzer's own in the band that the characterisation defines has a loopback figure that
    limits it [AES17 5.2.11, Table 2; design 11.2]; those above it are taken as negligible (own_harm_needed). On the
    lowest range a figure held in volts from the furthest distance read limits it too (_Ctx.held_in_volts)."""
    return all(ctx.own_harm_dbc(part, ch, h, t["toneDbv"], t["f0"]) is not None for h in t["ownHarmonics"]
               if own_harm_needed(h))


def _own_notes(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any]) -> List[str]:
    """The notes on the analyzer's own harmonics in band beside a THD+N reading: those held from a quieter tone
    (_held_note), those held in volts from the furthest distance read (_volts_note) and those above the characterised
    orders taken as negligible (beyond_char_note)."""
    return _held_note(ctx, part, ch, t) + _volts_note(ctx, part, ch, t) + beyond_char_note(
        h for h in t["ownHarmonics"] if ctx.own_harm_dbc(part, ch, h, t["toneDbv"], t["f0"]) is None)


def _volts_note(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any]) -> List[str]:
    """[design 2.2]: the analyzer's harmonics in band held at the same level in volts from the furthest distance read
    (_Ctx.held_in_volts), said."""
    held = []
    for h in t["ownHarmonics"]:
        if own_harm_needed(h) and ctx.loopback_dbc(part, ch, h, t["toneDbv"], t["f0"]) is None:
            hv = ctx.held_in_volts(part, ch, h, t["toneDbv"])
            if hv is not None:
                held.append((h, hv[1]))
    if not held:
        return []
    runs: List[List[int]] = []
    for h, _ in held:
        if runs and h == runs[-1][1] + 1:
            runs[-1][1] = h
        else:
            runs.append([h, h])
    words = ", ".join(str(a) if a == b else f"{a}, {b}" if b == a + 1 else f"{a} to {b}" for a, b in runs)
    many = len(held) > 1
    far = max(u for _, u in held)
    tone_u = float(part.capture.input_range) - float(t["toneDbv"]) - ctx.char.before(ch)
    return [f"the analyzer's own harmonic{'s' if many else ''} of order{'s' if many else ''} {words} in loopback "
            f"{'were' if many else 'was'} read only to {_W.db(far)} under the range, this tone being {_W.db(tone_u)} "
            f"under: held at the same level in volts, the term fixed under the range's full scale (2.2), which errs "
            f"on the large side"]


def _own_harm_db(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any], notch: Optional[_F.Notch],
                 scale: Optional[float] = None) -> Optional[float]:
    """_own_harm_v2 re the total in dB (re 1 V^2 with scale 1.0), None when none is known: the share of the analyzer's
    own THD+N that adds to the DAC's as vectors, not as powers, and may cancel it [design 11.2]."""
    hp = _own_harm_v2(ctx, part, ch, t, notch)
    return _db10(hp / (t["total"] if scale is None else scale)) if hp > 0 else None


def _held_note(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any]) -> List[str]:
    """[design 2.2, 11.2]: the analyzer's harmonics in band whose loopback figure is held from a quieter tone, said:
    context only, nothing judged against them."""
    held = []
    for h in t["ownHarmonics"]:
        if not own_harm_needed(h):
            continue            # taken as negligible, said by beyond_char_note
        lb = ctx.loopback(part, ch, h, t["toneDbv"], t["f0"])
        if lb is not None and lb.get("heldNearerTop"):
            held.append((h, lb))
    if not held:
        return []
    hs = ", ".join(str(h) for h, _ in held)
    b = next((float(lb["beforeDb"]) for _, lb in held if lb.get("beforeDb") is not None), None)
    if b is not None:
        return [_W.minus(f"the analyzer's own harmonic{'s' if len(held) > 1 else ''} {hs} "
                         f"{'were' if len(held) > 1 else 'was'} measured in loopback with nothing connected before the "
                         f"inputs. This input has a Probe / preamp gain of {_W.db(b, signed=True)}, so "
                         f"{'they are' if len(held) > 1 else 'it is'} not used to judge this reading")]
    far = max(float(lb["heldFromDb"]) for _, lb in held if lb.get("heldFromDb") is not None)
    return [_W.minus(f"the analyzer's own harmonic{'s' if len(held) > 1 else ''} {hs} in loopback "
                     f"{'are' if len(held) > 1 else 'is'} known here only from a quieter tone (held from "
                     f"{_W.db(far)} under the range), no limit on its own nearer the range's top: neither verified "
                     f"nor bounded against (11.2)")]


def _thdn_notes(ctx: _Ctx, t: Dict[str, Any], what: str, part: _M.Part) -> List[str]:
    return [_band_words(LOW_HZ, t["edge"]), "unweighted", "detector RMS", what,
            f"guard ±{_W.num(_T.GUARD_HZ, 'Hz')} round the tone",
            "dB re the total signal read through the same low-pass"] + ctx.level_notes(part) + list(t["bandNotes"])


def _thdn_readings(ctx: _Ctx, part: _M.Part, ch: str, *, key: str, label: str, clause: str,
                   extra_deps: Sequence[str] = (), extra_notes: Sequence[str] = (), beside: bool = True,
                   harmonics: bool = False) -> List[Reading]:
    """The [AES17 6.3.1] reading of one part and channel, and (beside) the removed-bins and narrow-notch figures, the
    close line, the out-of-band reading and the harmonics."""
    try:
        t = _thdn(ctx, part, ch)
    except _Dash as e:
        return [_dash_from(key, label, "dB", e, ch, clause)]
    run_deps = ctx.run_departures(part)
    deps = list(t["bandDeps"]) + run_deps + list(extra_deps)
    total = t["total"]
    notch = t["notch"]
    r = Reading(key=key, label=label, value=_db10(t["res"] / total), unit="dB", channel=ch,
                notes=tuple(_thdn_notes(ctx, t, notch.describe(), part) + list(extra_notes)),
                reason=None if t["res"] > 0 else "the residual is empty")
    known = _own_harm_known(ctx, part, ch, t)
    r = dataclasses.replace(r, notes=r.notes + tuple(_own_notes(ctx, part, ch, t)))
    own = _own_thdn_db(ctx, part, ch, t, LOW_HZ, t["edge"], notch)
    r = _S.judged(r, own, kind="noise", coherent_db=_own_harm_db(ctx, part, ch, t, notch), harmonics_known=known)
    out = [_finish(r, clause, deps + _margin_departure(r))]
    if not beside:
        return out
    # [design Decision 8]: the standard's notch is the second-order one; removed bins are shown beside it, never under
    # its name
    bins = _F.Notch(t["f0"], ctx.q, shape="removed-bins")
    rb = Reading(key=key + "RemovedBins", label=f"{label}, removed bins", value=_db10(t["resBins"] / total),
                 unit="dB", channel=ch, notes=tuple(_thdn_notes(ctx, t, _bins_words(part, ch, bins), part)
                                                    + _own_notes(ctx, part, ch, t)),
                 reason=None if t["resBins"] > 0 else "the residual is empty")
    rb = _S.judged(rb, _own_thdn_db(ctx, part, ch, t, LOW_HZ, t["edge"], None), kind="noise",
                   coherent_db=_own_harm_db(ctx, part, ch, t, None), harmonics_known=known)
    out.append(_finish(rb, clause, deps + _margin_departure(rb), aes=False))
    rn = Reading(key=key + "Narrow", label=f"{label}, narrow notch (the tone's line and the guard taken out)",
                 value=_db10(t["narrow"] / total), unit="dB", channel=ch,
                 notes=tuple(_thdn_notes(ctx, t, "narrow notch: the tone's fitted line and the guard alone", part)),
                 reason=None if t["narrow"] > 0 else "nothing outside the guard")
    out.append(_finish(rn, clause, deps, aes=False))
    rc = Reading(key=key + "Close", label=f"Close to the tone (within ±{_W.num(_T.GUARD_HZ, 'Hz')})",
                 value=_db10(t["close"] / total), unit="dB", channel=ch,
                 notes=(f"what lies within ±{_W.num(_T.GUARD_HZ, 'Hz')} of the tone, less its own line (7.3)",
                        "detector RMS", "dB re the total signal read through the low-pass"),
                 reason=None if t["close"] > 0 else "nothing within the guard")
    out.append(_finish(rc, None, ()))
    rw = Reading(key=key + "Wide", label=f"{label}, out of band beside (Decision 6)",
                 value=_db10(t["resWide"] / t["totalWide"]) if t["totalWide"] > 0 else None, unit="dB", channel=ch,
                 notes=(_band_words(LOW_HZ, t["top"]), "unweighted", "detector RMS", notch.describe(),
                        "dB re the total signal read through the same band"),
                 reason=None if t["resWide"] > 0 and t["totalWide"] > 0 else "nothing read in the wide band")
    out.append(_finish(rw, None, ()))
    if harmonics:
        out.extend(_harmonic_readings(ctx, part, ch, t))
    return out


def held_standing(held: Dict[str, Any]) -> _M.Standing:
    """"not judged" against a loopback figure held from a quieter tone (dac.capture.Characterisation.loopback with
    heldNearerTop): the analyzer's own is usually larger nearer the range's top, so the figure is no limit on it here
    and nothing is verified or bounded against it [design 2.2, 11.2]. The figure and where it was held from are said."""
    return _M.Standing("not judged", None, None, _held_words(held) + (
        "." if held.get("beforeDb") is not None else ", and this one is not judged against it (11.2)."))


def with_held(r: Reading, held: Optional[Dict[str, Any]]) -> Reading:
    """r judged with no loopback figure, its standing saying the one held from a quieter tone (held_standing) in place
    of "not known"; the test signal's standing, where it limits r, kept before it [design 5.5]."""
    if held is None or r.is_dash or r.standing is None:
        return r
    st = held_standing(held)
    if r.standing.word == "limited by the test signal":
        st = dataclasses.replace(r.standing, text=r.standing.text.replace(_S.NOT_KNOWN_WORDS, st.text))
    return dataclasses.replace(r, standing=st)


def held_why(held: Dict[str, Any]) -> str:
    """Why a loopback figure is no limit on the analyzer's own here, in a few words (heldNearerTop)."""
    return ("known only from a quieter tone" if held.get("beforeDb") is None else
            "measured with nothing connected before the inputs, unlike this reading")


def _held_words(held: Dict[str, Any]) -> str:
    if held.get("beforeDb") is not None:
        return _W.minus(f"The analyzer's own harmonic at this input level is {_W.db(float(held['dbc']), 'dBc')} in loopback. It "
                        f"was measured with nothing connected before the inputs, and this input has a Probe / preamp gain of "
                        f"{_W.db(float(held['beforeDb']), signed=True)}, so it is shown but not used as a limit")
    return _W.minus(f"The analyzer in loopback is known here only from a quieter tone "
                    f"({_W.db(float(held['dbc']), 'dBc')}, held from {_W.db(float(held['heldFromDb']))} under the range): its own harmonic is usually "
                    f"larger nearer the range's top, so that figure is no limit on it here")


def under_noise_bound(key: str, label: str, ch: str, floor: float, own_dbc: Optional[float], notes: Sequence[str],
                      seen_db: float = LINE_SEEN_OVER_NOISE_DB, *, held: Optional[Dict[str, Any]] = None,
                      signal_dbc: Optional[float] = None, signal_seen: bool = True) -> Reading:
    """A harmonic no larger than the noise in its bin (floor, a fraction of the fundamental). What was read is the
    DAC's harmonic plus the analyzer's as vectors, so it may be the two cancelling while the DAC's is as large as the
    analyzer's [design 11.2]: the bound is the sum of the floor and the analyzer in loopback (own_dbc, its nominal
    figure alone, as the owner's open decision 7 has it built), as amplitudes, never the floor alone; the DAC's lies
    between their difference and their sum. Without the loopback figure the bound stays at the floor and is "not
    judged"; so too with a figure held from a quieter tone (held: dac.capture.Characterisation.loopback's, shown as
    context, no limit on the analyzer's own here [design 2.2]). The interval is the design's rule [design 11.2], not a
    published method. One endpoint for K1, K2, AES17's harmonics and the DSD harmonics; seen_db is the margin the
    caller's line must stand over its noise.

    signal_dbc: the test signal's own line at this harmonic (DSD: the stream as sent), which adds to the DAC's as a
    vector too [design 5.5, 11.2]; signal_seen False when it is known only as under its floor (signal_dbc its bound).
    It is in the sum and the interval, and a line within the three-times margin of the floor (seen, or its bound when
    unseen) marks the figure "limited by the test signal", with the analyzer's own figure known or not. The floor and
    an unseen line are limits, not sizes: each widens the top of the interval and lowers its bottom, and neither
    raises the bottom (dac.standing.interval's under)."""
    under = f"not {_W.db(seen_db)} over the noise in its bin"
    floor_db = _db20(floor)
    sig = [] if signal_dbc is None or not math.isfinite(float(signal_dbc)) else [float(signal_dbc)]

    def _sig_limits(text: str) -> Optional[_M.Standing]:
        """"limited by the test signal" when its line is within the three-times margin of the floor [design 5.5]."""
        if not sig or floor_db - sig[0] >= _T.THREE_TIMES_DB:
            return None
        m = floor_db - sig[0]
        if signal_seen:
            # a line over the floor lies above it, never "only -0.3 dB clear" of it (dac.standing._near)
            near, tail = _S._near(m, "the noise this figure is bounded by", "above", only="only")
            lead = f"The test signal's own line, {_W.db(sig[0], 'dBc')}, is {near}"
        else:
            lead = (f"The test signal's own line is known here only as under "
                    f"{_W.num(sig[0], 'dBc', toward=_W.UP)}, not clear of the noise this figure is bounded by")
            tail = f"less than the three-times margin of {_W.db(_T.THREE_TIMES_DB)}"
        return _M.Standing("limited by the test signal", m, sig[0], _W.minus(
            f"{lead}, {tail}: the figure may be the signal's. ") + text)

    if own_dbc is None:
        if held is not None:
            why = _W.minus(f"Under the noise ({_W.db(floor_db, 'dBc')}). {_held_words(held)}; the reading may be "
                           "the DAC's and the analyzer's cancelling, so the bound at the noise is not judged against "
                           "the analyzer (11.2).")
        else:
            why = _W.minus(f"Under the noise ({_W.db(floor_db, 'dBc')}), and the analyzer's own harmonic in "
                           "loopback is not known here: the reading may be the DAC's and the analyzer's "
                           "cancelling, so the bound at the noise is not judged against the analyzer (11.2).")
        st = _sig_limits(why) or _M.Standing("not judged", None, None, why)
        return Reading(key=key, label=label, value=floor_db, unit="dBc", channel=ch, bound="<", standing=st,
                       notes=tuple(notes) + (f"{under}: a bound at the noise, the analyzer's own not known",))
    own_dbc = float(own_dbc)
    lo, hi = _S.interval(floor_db, own_dbc, *sig, under=(True, False) + ((not signal_seen,) if sig else ()))
    if not sig:
        st = _M.Standing("bound", floor_db - own_dbc, own_dbc,
                         _W.minus(f"Under the noise ({_W.db(floor_db, 'dBc')}) beside the analyzer's own "
                                  f"{_W.db(own_dbc, 'dBc')} in loopback: as vectors the two may cancel, so the DAC's "
                                  f"is below {_W.num(hi, 'dBc', toward=_W.UP)}, the sum of the two, and may be as large as the "
                                  f"analyzer's (11.2)."))
        tail = "a bound at the sum of that and the analyzer in loopback"
    else:
        line = _W.db(sig[0], "dBc") if signal_seen else f"under {_W.num(sig[0], 'dBc', toward=_W.UP)}"
        text = _W.minus(f"Under the noise ({_W.db(floor_db, 'dBc')}) beside the analyzer's own "
                        f"{_W.db(own_dbc, 'dBc')} in loopback and the test signal's own line, {line}: as vectors "
                        f"they may cancel, so the DAC's "
                        f"{_S.between(lo if floor_db - sig[0] < _T.THREE_TIMES_DB else -math.inf, hi, 'dBc')}, the "
                        f"top the sum of them all "
                        f"(5.5, 11.2).")
        st = _sig_limits(text) or _M.Standing("bound", floor_db - own_dbc, own_dbc, text)
        tail = "a bound at the sum of that, the analyzer in loopback and the test signal's own line"
    # a bound alone keeps no lower end, stored or exported: the DAC's may be nothing at all [design 11.2]
    return Reading(key=key, label=label, value=hi, unit="dBc", channel=ch, bound="<", standing=st,
                   interval=(-math.inf if st.word == "bound" else lo, hi),
                   notes=tuple(notes) + (_W.minus(f"{under} ({_W.db(floor_db, 'dBc')}): {tail}"),))


def _harmonic_readings(ctx: _Ctx, part: _M.Part, ch: str, t: Dict[str, Any]) -> List[Reading]:
    """Each harmonic in band, from its own fitted line, in dBc ([design 11.2]: harmonics have their own limits, read in
    single
    bins); a "<" bound where it does not stand LINE_SEEN_OVER_NOISE_DB over the noise in its bin; its standing
    against the analyzer in loopback, as vectors; "limited by the analyzer" marked [design 7.2 item 4] by the margin
    that verifies it (dac.standing.limited_by_analyzer), so never beside "verified"."""
    out: List[Reading] = []
    f0, fund_amp = t["f0"], t["tone"].amp_v
    n_grid = len(part.split.remainder[ch])
    bin_hz = part.grid.fs / float(n_grid)
    for h in t["harmonics"]:
        fh = h * f0
        lf = _line_at(part, ch, fh)
        key, label = f"h{h}", f"Harmonic {h}"
        if lf is None:
            out.append(_M.dash(key, label, "dBc", "the harmonic was not on the split's line list", channel=ch))
            continue
        _, rem = _bparts(part, ch, max(LOW_HZ, fh - LINE_NOISE_SIDE_HZ), fh + LINE_NOISE_SIDE_HZ)
        width = min(fh + LINE_NOISE_SIDE_HZ, 0.5 * part.grid.fs) - max(LOW_HZ, fh - LINE_NOISE_SIDE_HZ)
        bin_noise = rem / width * bin_hz if width > 0 else 0.0
        p = 0.5 * lf.amp_v ** 2
        floor = bin_noise * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0)
        notes = [f"{_hz(fh)}, the fitted line in its own bin ({_W.num(bin_hz, 'Hz')} wide)",
                 "dBc re the fundamental's line"]
        lbd = ctx.loopback(part, ch, h, t["toneDbv"], f0)
        lb = None if lbd is None or lbd.get("heldNearerTop") else float(lbd["dbc"])
        # a figure held from a quieter tone is shown, never judged against [design 2.2, 11.2]
        held = lbd if lb is None and lbd is not None and lbd.get("heldNearerTop") else None
        if lbd is not None and lbd["words"]:
            # held from a quieter tone, or the larger of two neighbours: said
            notes.append(_W.minus(f"analyzer in loopback {_W.db(float(lbd['dbc']), 'dBc')}: {lbd['words']}"))
        if p <= floor:
            # [design 11.2]: the floor and the analyzer in loopback summed as amplitudes, never the floor alone
            out.append(under_noise_bound(key, label, ch, math.sqrt(floor / (0.5 * fund_amp ** 2)), lb, notes,
                                         held=held))
            continue
        val = _db20(lf.amp_v / fund_amp)
        r = Reading(key=key, label=label, value=val, unit="dBc", channel=ch, notes=tuple(notes))
        # a single harmonic against the analyzer's own of the same order: the range its own lies in where that figure
        # was measured at this level
        r = _S.judged(r, lb, kind="harmonic", ranged=_CP.measured_at_level(lbd))
        r = with_held(r, held)
        if lf.may_include_mains:
            r = dataclasses.replace(r, notes=r.notes + ("may include mains (8.3)",))
        if _S.limited_by_analyzer(val, None, lb if held is None else float(held["dbc"])):
            r = dataclasses.replace(r, notes=r.notes + ("limited by the analyzer (7.2 item 4)",))
        out.append(r)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.3.1] THD+N
# ---------------------------------------------------------------------------------------------------------------------

def thdn(inp: MeasInput) -> Result:
    """[AES17 6.3.1] on part t1 (997 Hz 1 dB under L1: the clause asks only for a sine, and the level and frequency
    are the design's, from the first level of [AES17 6.3.2] [design 10.1]): the 20 Hz to band-edge low-pass, the
    second-order notch of Q dac.notchQ, the residual over the total through the same low-pass, the band printed;
    beside it removed bins, the narrow notch, the close-to-the-tone line, the out-of-band reading and each harmonic.
    The reading one range up and the first range read again [design 7.2] are shown beside when the part carries
    them."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.thdn")
    label = "THD+N"
    if not inp.has("t1"):
        res.readings = [_absent("thdn", label, "dB", channel=c) for c in CHANNELS]
        res.summary = f"THD+N: {NOT_MEASURED}."
        return res
    part = inp.part("t1")
    for ch in CHANNELS:
        res.readings.extend(_thdn_readings(ctx, part, ch, key="thdn", label=label, clause="6.3.1", harmonics=True))
        for which, other in (("Up", part.up), ("Again", part.again)):
            if other is None:
                continue
            rs = _thdn_readings(ctx, other, ch, key="thdn" + which,
                                label=f"THD+N, {'one range up' if which == 'Up' else 'first range read again'}",
                                clause="6.3.1", beside=False)
            res.readings.extend(dataclasses.replace(r, named="", label=r.label.split(" (")[0]) for r in rs)
    _reread_note(part, res)
    res.record.update(_record(ctx, {"t1": part}))
    res.summary = _summary("THD+N", res, "thdn")
    return res


def _reread_note(part: _M.Part, res: Result) -> None:
    """[design 7.2 item 3]: when the first range read again moved, the comparison between ranges means less; say so."""
    if part.again is None or part.split is None or part.again.split is None:
        return
    for ch in CHANNELS:
        try:
            a, b = _tone(part, ch), _tone(part.again, ch)
        except _Dash:
            continue
        moved = abs(_db20(a.amp_v) - _db20(b.amp_v))
        if moved > _T.REREAD_LEVEL_TOL_DB:
            res.record.setdefault("moved", {})[ch] = moved
            res.readings = [dataclasses.replace(r, notes=r.notes + (
                f"the DAC moved between captures: the tone's level read again differs by {_W.db(moved)} (7.2 item 3)",))
                if r.channel == ch and r.key.startswith("thdn") else r for r in res.readings]


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.3.2] THD+N against frequency; [AES17 6.3.3 and 6.3.4] against level
# ---------------------------------------------------------------------------------------------------------------------

def _fparts(inp: MeasInput, db: float) -> List[Tuple[float, str, _M.Part]]:
    """The parts f:<hz>:<db> at this level (re L1), by frequency; swapped ones left out."""
    out = []
    for name, p in inp.parts_like("f:").items():
        bits = name.split(":")
        if len(bits) != 3:
            continue
        f, d = _parse_freq(name), _parse_level(name)
        if f is None or d is None or abs(d - db) > 1e-9:
            continue
        out.append((f, name, p))
    return sorted(out, key=lambda x: x[0])


def freq_sweep_departures(res: Result) -> Result:
    """[AES17 6.3.2] repeats the sweep at -20 dB re L1 after the one at -1 dB: judged on the readings as they stand (the
    procedure's, and again after the clock's gate has dashed some [design 8.4]), a channel with no figure at one of
    TVF_LEVELS_DB departs by the clause on every reading of the other it names [design 0, rule 3]."""
    for ch in CHANNELS:
        read = set()
        for r in res.readings:
            bits = r.key.split(":")
            if len(bits) == 3 and bits[0] == "thdn" and r.channel == ch and not r.is_dash:
                read.add(_parse_level(r.key))
        missing = [d for d in TVF_LEVELS_DB if not any(x is not None and abs(x - d) <= 1e-9 for x in read)]
        add_all = [_W.minus(f"AES17 6.3.2: no reading of the sweep at {_W.db(d)} re L1 on this channel, and the "
                            f"clause repeats the sweep at {_W.db(TVF_LEVELS_DB[0])} and {_W.db(TVF_LEVELS_DB[1])} "
                            f"re L1") for d in missing]
        if not add_all:
            continue
        for i, r in enumerate(res.readings):
            bits = r.key.split(":")
            if not (len(bits) == 3 and bits[0] == "thdn") or r.channel != ch or r.is_dash or not r.named:
                continue
            add = [d for d in add_all if d not in r.departures]
            if add:
                res.readings[i] = _finish(r, "6.3.2", list(r.departures) + add)
    return res


def thdn_vs_freq(inp: MeasInput) -> Result:
    """[AES17 6.3.2]: THD+N at each f:<hz>:-1 and f:<hz>:-20 part, 20 Hz to the band-edge in steps of an octave at
    most, the end points added to Table 3's octaves [design errata E5]. A point with no harmonic in the band (the
    second above the band-edge) is marked: its figure holds no harmonic of the tone, only the noise and any other
    product in band, such as one folded down (the 1998 edition stopped at half the band-edge for that reason,
    [Dunn AN-5 p. 116]; [design 10.1, the row for 6.3.2])."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.thdn_vs_freq")
    found = False
    groups: List[Dict[str, Any]] = []
    for db in TVF_LEVELS_DB:
        pts = _fparts(inp, db)
        for ch in CHANNELS:
            # [AES17 6.3.2]: 20 Hz to the band-edge by octaves at most, at each level, judged on the points read
            if pts:
                groups.append(coverage_group("6.3.2", ch, {f"thdn:{_key_num(f)}:{_key_num(db)}": f for f, _, _ in pts},
                                             step="octave", edge=ctx.edge_set, rate=int(pts[0][2].spec.rate)))
            xs, ys, mx, my, ks, mk = [], [], [], [], [], []
            for f, name, part in pts:
                found = True
                key = f"thdn:{_key_num(f)}:{_key_num(db)}"
                label = f"THD+N at {_hz(f)}, {_W.db(db)} re L1"
                rs = _thdn_readings(ctx, part, ch, key=key, label=label, clause="6.3.2", beside=False)
                r = rs[0]
                if not r.is_dash:
                    t_edge = ctx.band(part)[0]
                    f0 = _tone(part, ch).line.freq
                    if 2.0 * f0 > t_edge:
                        r = dataclasses.replace(r, notes=r.notes + (
                            "no harmonic in band (the second lies over the band-edge): the residual holds the noise "
                            "and any other product in band, one folded down among them, but no harmonic of the tone "
                            "(6.3.2)",))
                        mx.append(f0)
                        my.append(r.value)
                        mk.append(key)
                    xs.append(f0)
                    ys.append(r.value)
                    ks.append(key)
                res.readings.append(r)
            if xs:
                res.series.append(linked(Series(key=f"thdnVsFreq:{_key_num(db)}:{ch}",
                                                label=f"THD+N against frequency, {_W.db(db)} re L1",
                                                view="thdn-frequency", x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch,
                                                log_x=True), ks))
            if mx:
                # the marks stand on the points' own readings, so a point the gate dashes loses its mark too
                res.series.append(linked(Series(key=f"thdnVsFreqNoHarmonic:{_key_num(db)}:{ch}",
                                                label="no harmonic in band", view="thdn-frequency", x=mx,
                                                y=my, x_unit="Hz", y_unit="dB", channel=ch, kind="points", log_x=True,
                                                role="reference"), mk))
    if not found:
        res.readings = [_absent("thdnVsFreq", "THD+N against frequency", "dB", channel=c) for c in CHANNELS]
        res.summary = f"THD+N against frequency: {NOT_MEASURED}."
        return res
    res.record.update(_record(ctx, inp.parts_like("f:")))
    res.record[SWEEP_COVERAGE_RECORD] = groups
    res.summary = "THD+N against frequency at " + " and ".join(
        _W.minus(f"{len(_fparts(inp, d))} points at {_W.db(d)} re L1") for d in TVF_LEVELS_DB) + "."
    return freq_sweep_departures(sweep_coverage_departures(res))


RESIDUAL_LABEL = "THD+N residual's own level"    # the residual in dBV beside [AES17 6.3.3 and 6.3.4]: neither
                                                 # clause's figure, kept under a name that isn't AES17's
                                                 # [design errata E1]


def _step_between(ctx: _Ctx, a: int, b: int) -> Optional[float]:
    """[design 7.2 item 7]: how much higher a level reads on range b than on range a, dB, from the characterised steps
    between adjacent ranges; 0 on one range; None when a step between them is not characterised."""
    if int(a) == int(b):
        return 0.0
    if ctx.char is None:
        return None
    try:
        return ctx.char.range_step(int(a), int(b))
    except (ValueError, KeyError):
        return None


def _basis_step_db(ctx: _Ctx, part: _M.Part, basis: Optional[int] = None) -> Optional[float]:
    """[design 7.2 item 7]: how much higher a level reads on this part's range than on range `basis` (the lowest range
    unless given), dB (_step_between). Levels taken against each other across ranges (L2 and the noise of [AES17 6.4.1],
    the ladder's steps and the gain of [design 9.1]) are put on one range's basis by it (_common_basis)."""
    return _step_between(ctx, _T.RANGES_DBV[0] if basis is None else basis, int(part.capture.input_range))


def _common_basis(ctx: _Ctx, ranges: Iterable[int]) -> int:
    """The range whose basis levels read on `ranges` are compared on: the lowest range, unless more of them can be put on
    one of their own by the characterised steps (a step below them all that is not characterised then takes nothing from
    a comparison between them). The program's own choice."""
    rs = sorted({int(r) for r in ranges})
    return max([_T.RANGES_DBV[0]] + rs, key=lambda b: (sum(_step_between(ctx, b, r) is not None for r in rs), -b))


def _basis_words(ranges: Iterable[int], unknown: Iterable[int], low: Optional[int] = None) -> List[str]:
    """The note on levels put on the lowest range's basis (or range `low`'s, the basis L2 is kept on) [design 7.2
    item 7]: which ranges were moved, and which were left as read for want of a characterised step."""
    low = _T.RANGES_DBV[0] if low is None else int(low)
    moved = sorted(set(int(r) for r in ranges) - set(int(r) for r in unknown) - {low})
    unknown = sorted(set(int(r) for r in unknown))
    out = []
    names = lambda rs: ", ".join(_W.num(r, "dBV", signed=r > 0) for r in rs)
    if moved:
        out.append(_W.minus(f"levels measured on the {names(moved)} range{'s' if len(moved) > 1 else ''} corrected to the "
                            f"{names([low])} range for the characterised steps between ranges"))
    if unknown:
        out.append(_W.minus(f"the step from the {names([low])} range to the {names(unknown)} "
                            f"range{'s' if len(unknown) > 1 else ''} is not characterised: levels measured there are "
                            f"not corrected"))
    return out


def _as_read_departures(compared: Iterable[int], unknown: Iterable[int], low: Optional[int] = None) -> List[str]:
    """[design 7.2 item 7; AES17 5.2.11]: levels read on more than one range taken against each other, the step from
    the basis (range `low`, else the lowest) to a range among them not characterised, so compared as read: the
    analyzer's accuracy in the figure is not established, a departure, as dac.meas.aes17more.gain_nonlinearity departs
    in [AES17 6.3.7]. None where every level compared was read on one range."""
    low = _T.RANGES_DBV[0] if low is None else int(low)
    rs = {int(r) for r in compared}
    if len(rs) < 2:
        return []
    name = lambda r: _W.num(r, "dBV", signed=r > 0)
    return [_W.minus(f"AES17 5.2.11: the step between the {name(min(low, u))} and {name(max(low, u))} input ranges "
                     f"is not characterised, so levels measured on the {name(u)} range are compared without a correction")
            for u in sorted({int(r) for r in unknown} & rs) if u != low]


L2_AS_READ = _W.minus("AES17 5.2.11: L2 rests on levels read on different ranges whose step is not characterised "
                      "(7.2 item 7), so it is compared as read")


# said of an L2 from a record made before its basis (L2_BASIS_RECORD) was saved, and the departure of what is held against it
L2_RANGE_NOT_SAVED = ("the maximum output level (L2) comes from a DAC check made with an earlier version, which did not save its "
                      "input range, so L2 is compared without a correction (run the DAC check again)")
L2_NOT_SAVED_DEPARTURE = ("AES17 5.2.11: the input range of the maximum output level (L2) is not known, so L2 is "
                          "compared without a correction")
L2_BASIS_RECORD = "l2BasisRange"   # max_levels' record: {channel, and "" for the lower of the two: the range whose
                                    # basis that L2 is on, or None where its steps were read on ranges not put on one}


# max_levels' record of its gain: {"part", "levelDbfs", "inputRange"} it was read at, and the range whose basis it is on
GAIN_SOURCE_RECORD, GAIN_BASIS_RECORD = "gainSource", "gainBasisRange"


def l2_basis_saved(record: Optional[Dict[str, Any]], key: str) -> bool:
    """Whether the record says what range's basis an L2 (key as l2_step_db's) is on, None among what it can say."""
    by = (record or {}).get(L2_BASIS_RECORD)
    return isinstance(by, dict) and key in by


def l2_basis_of(record: Optional[Dict[str, Any]], key: str) -> Optional[int]:
    """The range whose basis the run's L2 (key as l2_step_db's) is kept on; None where it is on none, or not saved."""
    try:
        v = record[L2_BASIS_RECORD][key] if l2_basis_saved(record, key) else None
        return None if v is None else int(v)
    except (TypeError, ValueError):
        return None


def l2_unplaced_departure(record: Optional[Dict[str, Any]], key: str) -> str:
    """[AES17 5.2.11]'s departure of a figure held against an L2 whose basis is not known (l2_basis_of None)."""
    return L2_AS_READ if l2_basis_saved(record, key) else L2_NOT_SAVED_DEPARTURE


def l2_step_db(record: Optional[Dict[str, Any]], char: Optional[Characterisation], rng: int,
               key: str) -> Optional[float]:
    """[design 7.2 item 7]: how much higher a level reads on range rng than on the basis the run's L2 is kept on, dB
    (key: the channel whose own L2 is taken, or "" for the run's, the lower of the two), so that L2 and a level read
    on rng are put on one basis before one is taken against the other [AES17 6.4.1, 6.3.4]. From the characterised
    steps between those two ranges only, so a step below both is not needed; None when one of them is not
    characterised, or the basis is not known: L2 rests on steps left as read on different ranges, or was saved without
    its basis (record L2_BASIS_RECORD absent), and an unknown range is never taken for one. The program's own
    arithmetic."""
    rng, basis = int(rng), l2_basis_of(record, key)
    if basis is None:
        return None
    if rng == basis:
        return 0.0
    if char is None:
        return None
    try:
        return char.range_step(basis, rng)
    except (ValueError, KeyError):
        return None


def l2_on_range(inp: MeasInput, char: Optional[Characterisation], part: _M.Part, key: str, v: float,
                words: str) -> Tuple[float, str]:
    """The run's L2 (v volts RMS, key as l2_step_db's) put on the basis of the part's range before a level read there
    is taken against it [design 7.2 item 7; AES17 6.4.1], as dynamic_range puts it, and its words with what was done
    (or that it is as read, a step not being characterised)."""
    rng = int(part.capture.input_range)
    step, basis = l2_step_db(inp.record, char, rng, key), l2_basis_of(inp.record, key)
    if not l2_basis_saved(inp.record, key):
        return v, words + "; " + L2_RANGE_NOT_SAVED
    if step is None:
        if basis is None:
            return v, words + _W.minus("; L2 rests on levels read on different ranges and left as read: it is "
                                       "taken as it is against this tone's range (7.2 item 7)")
        return v, words + "; " + _basis_words([rng], [rng], int(basis))[0]
    if step == 0.0:
        return v, words
    return v * 10.0 ** (step / 20.0), words + _W.minus(
        f"; L2 put on the basis of this tone's range, {_W.db(step, signed=True)} from the "
        f"{_W.num(int(basis), 'dBV', signed=int(basis) > 0)} range's by the characterised steps between ranges "
        f"(7.2 item 7)")


def _l2_key(ctx: _Ctx, ch: str) -> str:
    """Which L2 _l2_of_run takes for channel ch: the channel's own (ch), else the run's ("")."""
    by = (ctx.inp.record or {}).get("l2VByChannel") or {}
    try:
        own = float(by.get(ch)) if isinstance(by, dict) and by.get(ch) is not None else None
    except (TypeError, ValueError):
        own = None
    return ch if own is not None and own > 0 else ""


def _l2_of_run(ctx: _Ctx, ch: str) -> Tuple[Optional[float], List[str]]:
    """L2 [AES17 6.2.6; design 9.1] in volts RMS as the run knows it: the channel's own (record "l2VByChannel"), else
    the run's (inp.l2_v, the lower channel's); (None, []) when neither is known."""
    by = (ctx.inp.record or {}).get("l2VByChannel") or {}
    try:
        own = float(by.get(ch)) if isinstance(by, dict) and by.get(ch) is not None else None
    except (TypeError, ValueError):
        own = None
    if own is not None and own > 0:
        older = [] if l2_basis_saved(ctx.inp.record, ch) else [L2_RANGE_NOT_SAVED]
        return own, [f"L2 of the {ch} channel itself"] + older
    if ctx.l2 is not None and ctx.l2 > 0:
        older = [] if l2_basis_saved(ctx.inp.record, "") else [L2_RANGE_NOT_SAVED]
        return float(ctx.l2), ["L2 of the run (the lower of the two channels)"] + older
    return None, []


def _l2_for_steps(ctx: _Ctx, ch: str, steps: Sequence[Tuple[float, str, _M.Part]]
                  ) -> Tuple[Optional[float], List[str], List[str], Optional[_M.Part]]:
    """[AES17 6.3.4]'s reference, L2 in volts RMS, with its notes and departures: the run's L2 (_l2_of_run); else the
    total through the low-pass at the step played at L1 (lvl:0, which is L2 by [design 9.1]'s definition); else the
    highest step's total scaled up by its level re L1, a departure by [AES17 6.2.6]. None when no step can be read.
    A step's total is put on the lowest range's basis [design 7.2 item 7] by _basis_step_db, or left on its own range's
    where that step is not characterised (thdn_vs_level then compares the others on that range's). Last, the step L2 was
    taken from (None for the run's L2)."""
    v, notes = _l2_of_run(ctx, ch)
    if v is not None:
        return v, notes, [], None
    for db, name, part in sorted(steps, key=lambda s: -s[0]):
        try:
            t = _thdn(ctx, part, ch)
        except _Dash:
            continue
        total_v = math.sqrt(t["total"]) * 10.0 ** (-(_basis_step_db(ctx, part) or 0.0) / 20.0)
        if abs(db) <= _L_TOP_SLACK_DB:
            return total_v, [f"L2 as the total through the low-pass at the step played at L1 ({name}, 9.1)"], [], part
        up = -db
        words = f"L2 not measured in this run: taken as the total at {name} scaled up {_W.db(up)}"
        return total_v * 10.0 ** (up / 20.0), [words], [_W.minus(f"AES17 6.2.6: {words}")], part
    return None, [], [], None


TVL_SPAN_DB = 80.0          # [AES17 6.3.3, 6.3.4]: from L1 (the level giving L2) down to -80 dB re it ...
TVL_STEP_DB = 10.0          # ... in steps no larger than 10 dB
LEVEL_SWEEP_KEYS = {"thdnLevel": "6.3.3", "thdnOutput": "6.3.4"}   # the readings each clause names
LEVEL_SWEEP_RECORD = "levelSweep"   # the record's steps by channel that are of the clauses' 997 Hz tone


def level_sweep_shortfalls(levels: Iterable[float]) -> List[str]:
    """Where the levels read (dB re L1) fall short of [AES17 6.3.3 and 6.3.4]'s sweep from L1 to -80 dB re L1 in
    steps no larger than 10 dB, in words for a departure after the clause; empty when the sweep meets it."""
    ls = sorted({float(x) for x in levels}, reverse=True)
    if not ls:
        return ["no step of the sweep was read"]
    out = []
    if ls[0] < -_L_TOP_SLACK_DB:
        out.append(_W.minus(f"the sweep starts at {_W.db(ls[0])} re L1, not at L1"))
    if ls[-1] > -TVL_SPAN_DB + _L_TOP_SLACK_DB:
        out.append(_W.minus(f"the sweep ends at {_W.db(ls[-1])} re L1, not {_W.db(-TVL_SPAN_DB)}"))
    widest = max((a - b for a, b in zip(ls, ls[1:])), default=0.0)
    if widest > TVL_STEP_DB + _L_TOP_SLACK_DB:
        out.append(f"the sweep steps by up to {_W.db(widest)}, not {_W.db(TVL_STEP_DB)} at most")
    return out


# level_sweep_shortfalls' words, so a pass judging the sweep again can take an earlier pass's out
_LEVEL_SWEEP_WORDS = re.compile(r"the sweep (?:starts at|ends at|steps by up to) |no step of the sweep was read$")


def level_sweep_departures(res: Result) -> Result:
    """[AES17 6.3.3, 6.3.4] judged on the readings as they stand (the procedure's, and again after the clock's gate
    has dashed some [design 8.4]): on each channel, the steps of the 997 Hz tone (the record's LEVEL_SWEEP_RECORD) whose
    6.3.3 reading is a figure must run from L1 to -80 dB re L1 in steps no larger than 10 dB; where they do not, every
    reading of that channel named by either clause departs by it [design 0, rule 3]. An earlier pass's words on the sweep
    are replaced, as sweep_coverage_departures replaces its own, so only what the steps still standing fall short of is
    said; a step that is a dash keeps what withdrawn_departures leaves it."""
    at = (res.record or {}).get(LEVEL_SWEEP_RECORD) if isinstance(res.record, dict) else None
    if not isinstance(at, dict):
        return res
    for ch in CHANNELS:
        ok = {float(x) for x in at.get(ch) or []}
        read = []
        for r in res.readings:
            root, _, rest = r.key.partition(":")
            if root == "thdnLevel" and r.channel == ch and not r.is_dash and _parse_level(r.key) in ok:
                read.append(_parse_level(r.key))
        words = level_sweep_shortfalls(read)
        for i, r in enumerate(res.readings):
            clause = LEVEL_SWEEP_KEYS.get(r.key.partition(":")[0])
            if clause is None or r.channel != ch:
                continue
            head = f"AES17 {clause}: "
            if r.is_dash:
                res.readings[i] = dataclasses.replace(r, departures=withdrawn_departures(r.departures))
                continue
            if not r.named:
                continue
            kept = [d for d in r.departures if not (d.startswith(head) and _LEVEL_SWEEP_WORDS.match(d[len(head):]))]
            deps = list(dict.fromkeys(kept + [head + w for w in words]))
            if tuple(deps) != tuple(r.departures):
                res.readings[i] = _finish(r, clause, deps)
    return res


def thdn_vs_level(inp: MeasInput) -> Result:
    """[AES17 6.3.3 and 6.3.4] on the parts lvl:<db> (997 Hz from L1 down 80 dB in steps of 10 dB at most, dB re L1),
    two readings with their own axes, as [design errata E1] corrects [design 10.1], which treated them as one.
    [AES17 6.3.3]: the THD+N ratio against the test level re L1 ("thdnLevel:<db>"). [AES17 6.3.4]: the THD+N ratio
    against the total output level through the low-pass relative to L2, the maximum output level [AES17 6.2.6]
    ("thdnOutput:<db>", its output level in its notes and the Series' x). For a DAC the level giving the maximum output
    is L1 [design 9.1], so the same captures serve both. Beside them, never under either clause's name, the residual's
    own level in dBV ("thdnLevelDbv:<db>", [design errata E1])."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.thdn_vs_level")
    parts = sorted(((_parse_level(n), n, p) for n, p in inp.parts_like("lvl:").items()
                    if _parse_level(n) is not None), key=lambda x: x[0])
    if not parts:
        res.readings = [_absent("thdnVsLevel", "THD+N against level", "dB", channel=c) for c in CHANNELS]
        res.summary = f"THD+N against level: {NOT_MEASURED}."
        return res
    at997: Dict[str, List[float]] = {ch: [] for ch in CHANNELS}
    for ch in CHANNELS:
        xs, ys, ys2, xo, yo, ks, ks2, ko = [], [], [], [], [], [], [], []
        l2, l2_notes, l2_deps, l2_src = _l2_for_steps(ctx, ch, parts)
        # [design 7.2 item 7]: each step's total is put on the basis L2 is on, by the steps between that range and the
        # step's alone: the run's L2 its saved basis, one taken from the steps the lowest range's or its own step's
        l2_key = _l2_key(ctx, ch) if _l2_of_run(ctx, ch)[0] is not None else None
        l2_base = (l2_basis_of(ctx.inp.record, l2_key) if l2_key is not None else
                    _T.RANGES_DBV[0] if l2_src is None or _basis_step_db(ctx, l2_src) is not None else
                    int(l2_src.capture.input_range))

        def to_l2(p: _M.Part) -> Optional[float]:
            return None if l2_base is None else _basis_step_db(ctx, p, l2_base)

        def as_read(p: _M.Part) -> List[str]:
            """[design 7.2 item 7; AES17 5.2.11]: the step's total and L2 compared as read across a range's step."""
            rng = int(p.capture.input_range)
            if to_l2(p) is not None or l2 is None:
                return []
            return (_as_read_departures([l2_base, rng], [rng], l2_base) if l2_base is not None else
                    [l2_unplaced_departure(ctx.inp.record, l2_key)])
        basis = (_basis_words([p.capture.input_range for _, _, p in parts],
                              [p.capture.input_range for _, _, p in parts if to_l2(p) is None], l2_base)
                 if l2_base is not None else [] if not l2_basis_saved(ctx.inp.record, l2_key) else
                 [_W.minus("L2 rests on levels read on different ranges and left as read: each step's total is "
                           "taken as read against it (7.2 item 7)")])
        for db, name, part in parts:
            key = f"thdnLevel:{_key_num(db)}"
            # [AES17 6.3.3, 6.3.4]: the clauses' tone is 997 Hz; a step played at another is no step of their sweep
            f_off = []
            try:
                f0 = float(_tone(part, ch).line.freq)
            except _Dash:
                f0 = REF_HZ
            if abs(f0 - REF_HZ) > REF_TOL_HZ:
                f_off = [f"the tone is at {_hz(f0)}, not {_hz(REF_HZ)}"]
            # ... and so is one played at another level than its step's [AES17 5.1.4], or at a level not stated
            lvl, ref = ctx.re_l1(part, ch, db)
            if lvl is None:
                f_off.append(_W.minus(f"the tone's level is not stated, so it can't be checked against the {_W.db(db)} "
                                      f"re L1 step"))
            elif abs(lvl - db) > LEVEL_TOL_DB + 1e-9:
                f_off.append(_W.minus(f"the tone was played at {_off_db(lvl, db)} {ref}, not {_W.db(db)}"))
            if not f_off:
                at997[ch].append(float(db))
            rs = _thdn_readings(ctx, part, ch, key=key, label=f"THD+N at {_W.db(db)} re L1", clause="6.3.3",
                                beside=False, extra_deps=[f"AES17 6.3.3: {w}" for w in f_off])
            r = rs[0]
            res.readings.append(r)
            okey, olabel = f"thdnOutput:{_key_num(db)}", f"THD+N against output level, the {_W.db(db)} re L1 step"
            rkey, rlabel = f"thdnLevelDbv:{_key_num(db)}", f"{RESIDUAL_LABEL} at {_W.db(db)} re L1"
            try:
                t = _thdn(ctx, part, ch)
            except _Dash as e:
                res.readings.append(_dash_from(okey, olabel, "dB", e, ch))
                res.readings.append(_dash_from(rkey, rlabel, "dBV", e, ch))
                ys2.append(None)
                xs.append(db)
                ys.append(None)
                ks.append(key)
                ks2.append(rkey)
                continue
            # [AES17 6.3.4]: the same ratio, its x the total output through the low-pass re L2
            if r.is_dash or l2 is None:
                why = r.reason if r.is_dash else "L2, the maximum output level, is not known and no step could stand in"
                res.readings.append(_M.dash(okey, olabel, "dB", why, channel=ch))
            else:
                # [design 7.2 item 7]: the total on the basis L2 is on before the one is taken against the other
                out_db = _db10(t["total"]) - (to_l2(part) or 0.0) - _db20(l2)
                ro = dataclasses.replace(
                    r, key=okey, label=olabel, named="", departures=(),
                    notes=tuple([_W.minus(f"total output {_W.db(out_db)} re L2 ({_W.num(l2, 'V')}), through the "
                                          f"same low-pass"), "THD+N ratio: the residual over that total"]
                                + l2_notes + basis + list(r.notes)))
                deps = [d for d in r.departures if not d.startswith("AES17 6.3.3:")] + l2_deps \
                    + [f"AES17 6.3.4: {w}" for w in f_off] + as_read(part)
                res.readings.append(_finish(dataclasses.replace(ro, label=olabel), "6.3.4", deps))
                xo.append(out_db)
                yo.append(r.value)
                ko.append(okey)
            # the residual's own level in dBV, beside both clauses (neither names it)
            lvl = Reading(key=rkey, label=rlabel, value=_db10(t["res"]), unit="dBV", channel=ch,
                          notes=tuple([_band_words(LOW_HZ, t["edge"]), "unweighted", "detector RMS",
                                       t["notch"].describe(), "dB re 1 V",
                                       "the residual's own level: shown beside 6.3.3 and 6.3.4, which read the ratio"]
                                      + ctx.level_notes(part) + _own_notes(ctx, part, ch, t)))
            # the same residual as the ratio, so judged against the same: the analyzer's noise and its harmonics in
            # band through the notch, as a level in dBV [AES17 5.2.11, Table 2; design 11.2]
            lvl = _S.judged(lvl, _own_thdn_db(ctx, part, ch, t, LOW_HZ, t["edge"], t["notch"], 1.0), kind="noise",
                            coherent_db=_own_harm_db(ctx, part, ch, t, t["notch"], 1.0),
                            harmonics_known=_own_harm_known(ctx, part, ch, t))
            res.readings.append(_finish(lvl, None, ()))
            ys2.append(lvl.value)
            xs.append(db)
            ys.append(None if r.is_dash else r.value)
            ks.append(key)
            ks2.append(rkey)
        res.series.append(linked(Series(key=f"thdnVsLevel:{ch}", label="THD+N against level", view="thdn-level",
                                        x=xs, y=ys, x_unit="dB re L1", y_unit="dB", channel=ch), ks))
        if xo:
            res.series.append(linked(Series(key=f"thdnVsOutput:{ch}", label="THD+N against output level re L2",
                                            view="thdn-level", x=xo, y=yo, x_unit="dB re L2", y_unit="dB", channel=ch),
                                     ko))
        res.series.append(linked(Series(key=f"thdnLevelDbv:{ch}", label="THD+N residual's own level against level",
                                        view="thdn-level", x=xs, y=ys2, x_unit="dB re L1", y_unit="dBV", channel=ch),
                                 ks2))
    res.record.update(_record(ctx, {n: p for _, n, p in parts}))
    res.record[LEVEL_SWEEP_RECORD] = at997
    res.summary = f"THD+N against level at {len(parts)} levels, {_W.db(parts[-1][0])} to {_W.db(parts[0][0])} re L1."
    return level_sweep_departures(res)


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.4.1] dynamic range and [AES17 6.4.2] idle channel noise
# ---------------------------------------------------------------------------------------------------------------------

def _noise_t60(ctx: _Ctx, part: _M.Part, ch: str, weight: str, notch: Optional[_F.Notch]) -> Tuple[float, float]:
    """(the -60 dB tone's residual in V^2 through the low-pass, weighting and notch, the band-edge). notch None takes
    the tone's own fitted line out alone (no filter on the noise)."""
    tone = _tone(part, ch)
    edge = ctx.band(part)[0]
    p = _bsum(part, ch, LOW_HZ, edge, weight=weight, notch=notch)
    if notch is None:
        p -= 0.5 * tone.amp_v ** 2 * _weight_at(weight, tone.line.freq)
    if not p > 0:
        raise _Dash("nothing was read under the tone")
    return p, edge


def _l2_for(ctx: _Ctx, part: _M.Part, ch: str) -> Tuple[float, List[str], List[str]]:
    """L2 in volts RMS, its notes and departures: the channel's own from the record (max_levels' "l2VByChannel",
    [AES17 6.4.1] reads each channel's L2 over its own noise), else the run's (inp.l2_v, the lower channel's), else,
    when not measured, the tone's level scaled up by its level re L1: not the maximum output level of [AES17 6.2.6],
    a departure."""
    v, notes = _l2_of_run(ctx, ch)
    if v is not None:
        # [design 7.2 item 7]: the run's L2 is kept on one range's basis (max_levels: the lowest range's where the
        # steps are characterised); the noise is read on this part's range, so L2 is put on that range's basis before
        # the one is divided by the other, by the steps between those two ranges alone
        key = _l2_key(ctx, ch)
        step = l2_step_db(ctx.inp.record, ctx.char, part.capture.input_range, key)
        basis = l2_basis_of(ctx.inp.record, key)
        if step is None:
            notes = notes + (_basis_words([part.capture.input_range], [part.capture.input_range], basis)
                             if basis is not None else [] if not l2_basis_saved(ctx.inp.record, key) else
                             [_W.minus("L2 rests on levels read on different ranges and left as read: it is taken "
                                       "as it is against this tone's range (7.2 item 7)")])
            # [design 7.2 item 7; AES17 5.2.11]: L2 and the noise compared as read across the step
            return v, notes, (_as_read_departures([basis, part.capture.input_range], [part.capture.input_range],
                                                  basis) if basis is not None else
                              [l2_unplaced_departure(ctx.inp.record, key)])
        elif step != 0.0:
            v = v * 10.0 ** (step / 20.0)
            notes = notes + [_W.minus(f"L2 put on the basis of this tone's range, {_W.db(step, signed=True)} from the "
                                      f"{_W.num(basis, 'dBV', signed=basis > 0)} range's by the characterised steps "
                                      f"between ranges (7.2 item 7)")]
        return v, notes, []
    tone = _tone(part, ch)
    lvl, _ = ctx.re_l1(part, ch, -_T.DR_DOWN_DB)
    down = -lvl if lvl is not None else _T.DR_DOWN_DB
    v = tone.amp_v / math.sqrt(2.0) * 10.0 ** (down / 20.0)
    words = f"L2 not measured in this run: taken as the tone's level scaled up {_W.db(down)}"
    return v, [words], [_W.minus(f"AES17 6.2.6: {words}")]


def dynamic_range(inp: MeasInput) -> Result:
    """[AES17 6.4.1] on part t60 (997 Hz 60 dB under L1): low-pass [AES17 5.2.5], the notch (second-order, Q
    dac.notchQ: [AES17 5.2.8; design Decision 8]), CCIR-RMS weighting [AES17 5.2.7; BS.468-4; design Decision 13],
    RMS; L2 [AES17 6.2.6] over that, "dB CCIR-RMS". Beside it, never under the standard's name: the notch as removed
    bins, no notch (the tone's own line taken out alone) and unweighted [design 10.1, Decision 8]. Its standing is
    against the analyzer's own dynamic range, its noise and its harmonics at this tone's level (own_under_tone)
    [AES17 5.2.11; design 11.2]."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.dynamic_range")
    label = "Dynamic range"
    if not inp.has("t60"):
        res.readings = [_absent("dynamicRange", label, "dB CCIR-RMS", channel=c) for c in CHANNELS]
        res.summary = f"Dynamic range: {NOT_MEASURED}."
        return res
    part = inp.part("t60")
    for ch in CHANNELS:
        try:
            tone = _tone(part, ch)
        except _Dash as e:
            res.readings.append(_dash_from("dynamicRange", label, "dB CCIR-RMS", e, ch, "6.4.1"))
            continue
        f0 = tone.line.freq
        l2, l2notes, l2deps = _l2_for(ctx, part, ch)
        edge, bdeps, bnotes = ctx.band(part)
        deps = list(bdeps) + ctx.run_departures(part, low_level=True) + l2deps
        lvl, ref = ctx.re_l1(part, ch, -_T.DR_DOWN_DB)
        notes_common = ([_band_words(LOW_HZ, edge), "detector RMS", f"dB re L2 ({_W.num(l2, 'V')})"]
                        + ctx.level_notes(part) + bnotes + l2notes)
        # [AES17 6.4.1]: the test signal is at -60 dB re the maximum input level
        if lvl is None:
            deps.append(_W.minus(f"AES17 6.4.1: the tone's level is not stated, so it can't be checked against "
                                 f"{_W.db(-_T.DR_DOWN_DB)} re L1"))
        elif abs(lvl + _T.DR_DOWN_DB) > LEVEL_TOL_DB + 1e-9:
            off = _off_db(lvl, -_T.DR_DOWN_DB)
            notes_common.append(f"the tone was played at {off} {ref}, not {_W.db(-_T.DR_DOWN_DB)}")
            deps.append(_W.minus(f"AES17 6.4.1: the tone at {off} {ref}, not {_W.db(-_T.DR_DOWN_DB)}"))
        if abs(f0 - REF_HZ) > REF_TOL_HZ:
            # [AES17 6.4.1]: the test signal is a 997 Hz sine
            deps.append(f"AES17 6.4.1: the tone is at {_hz(f0)}, not {_hz(REF_HZ)}")
        # [design Decision 8]: removed bins are shown beside the standard's second-order notch, never under its name
        variants = (("dynamicRange", label, WEIGHTING, _F.Notch(f0, ctx.q), True),
                    ("dynamicRangeRemovedBins", f"{label}, removed bins", WEIGHTING,
                     _F.Notch(f0, ctx.q, shape="removed-bins"), False),
                    ("dynamicRangeNoNotch", f"{label}, no notch (the tone's line alone taken out)", WEIGHTING, None,
                     False),
                    ("dynamicRangeUnweighted", f"{label}, unweighted, no notch", "none", None, False))
        for key, lab, weight, notch, aes in variants:
            unit = "dB CCIR-RMS" if weight == WEIGHTING else "dB"
            try:
                p, _ = _noise_t60(ctx, part, ch, weight, notch)
            except _Dash as e:
                res.readings.append(_dash_from(key, lab, unit, e, ch, "6.4.1", aes))
                continue
            value = _db20(l2) - _db10(p)
            notes = notes_common + [("CCIR-RMS weighting (BS.468-4 less 5.629 dB)" if weight == WEIGHTING
                                     else "unweighted"),
                                    _bins_words(part, ch, notch) if notch is not None else "no notch: the tone's fitted line "
                                                                                "taken out alone"]
            own, own_notes = own_under_tone(ctx, part, ch, edge, l2, weight, notch)
            r = _S.judged(Reading(key=key, label=lab, value=value, unit=unit, channel=ch,
                                  notes=tuple(notes + own_notes)), **own)
            res.readings.append(_finish(r, "6.4.1", deps + _margin_departure(r), aes=aes))
    res.record.update(_record(ctx, {"t60": part}))
    res.summary = _summary("Dynamic range", res, "dynamicRange")
    return res


def idle_noise(inp: MeasInput) -> Result:
    """[AES17 6.4.2] on part zero: digital zero as dither alone [AES17 3.14], low-pass and CCIR-RMS weighting
    [AES17 5.2.5, 5.2.7], "dB(V) CCIR-RMS". Beside it, never under the standard's name, the same on all-zero codes (part
    zero:codes, [design Decision 17]; the 1998 edition's digital zero, [Dunn AN-5 p. 105]). "Mute suspected", the
    program's own check [design 10.1, the row for 6.4.2; Dunn AN-5 p. 106], when all-zero codes read better than the
    -60 dB tone's noise (part t60, read as [AES17 6.4.1] reads it) by more than MUTE_SUSPECT_DB: a DAC that mutes on
    zeros would read impossibly well. The tone's noise holds the stimulus's own dither, which all-zero codes do not
    carry, so that is taken out first; where it is most of the tone's noise (a 16-bit stimulus on a DAC quieter than its
    dither) the check says "cannot tell" rather than accuse. All-zero codes read exactly silent are a mute suspected."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.idle_noise")
    unit = "dBV CCIR-RMS"
    zero_v: Dict[str, float] = {}
    codes_v: Dict[str, float] = {}
    for name, key, label, aes in (("zero", "idleNoise", "Idle channel noise", True),
                                  ("zero:codes", "idleNoiseZeroCodes", "Idle noise on all-zero codes", False)):
        if not inp.has(name):
            res.readings.extend(_absent(key, label, unit, channel=c) for c in CHANNELS)
            continue
        part = inp.part(name)
        for ch in CHANNELS:
            try:
                _grid_ok(part)
                edge, bdeps, bnotes = ctx.band(part)
                p = _bsum(part, ch, LOW_HZ, edge, weight=WEIGHTING)
                if not p > 0:
                    if not aes:
                        codes_v[ch] = 0.0        # the strongest sign of a mute: kept for the check below
                    raise _Dash("the output was silent: nothing at all was read in the band")
            except _Dash as e:
                res.readings.append(_dash_from(key, label, unit, e, ch, "6.4.2", aes))
                continue
            (zero_v if aes else codes_v)[ch] = p
            notes = [_band_words(LOW_HZ, edge), "CCIR-RMS weighting (BS.468-4 less 5.629 dB)", "detector RMS",
                     "dB re 1 V",
                     "digital zero as dither alone (AES17 3.14)" if dithered_zero(part.spec) else
                     "all-zero codes: not AES17-2020's digital zero (Decision 17)" if part.spec.kind == "zero" else
                     f"a {part.spec.kind} signal: not digital zero (AES17 3.14)"] + bnotes
            r = Reading(key=key, label=label, value=_db10(p), unit=unit, channel=ch, notes=tuple(notes))
            own = ctx.own_noise_v2(part, ch, LOW_HZ, edge, weight=WEIGHTING)
            r = _S.judged(r, None if own is None else _db10(own), kind="noise")
            deps = list(bdeps) + ctx.run_departures(part, low_level=True) + _margin_departure(r)
            if aes:
                # [AES17 6.4.2, 3.14]: the test signal is digital zero, dither alone
                deps += zero_departures("6.4.2", part)
            res.readings.append(_finish(r, "6.4.2", deps, aes=aes))
    # mute: all-zero codes against the -60 dB tone's noise, the stimulus's own dither taken out of the latter (the
    # program's own check, [design 10.1])
    suspected: Dict[str, bool] = {}
    cannot: List[str] = []
    mlabel = "All-zero codes against the −60 dB tone's noise"
    if codes_v and inp.has("t60"):
        t60 = inp.part("t60")
        for ch in CHANNELS:
            if ch not in codes_v:
                continue
            try:
                tone = _tone(t60, ch)
                notch = _F.Notch(tone.line.freq, ctx.q)
                p60, edge60 = _noise_t60(ctx, t60, ch, WEIGHTING, notch)
            except _Dash as e:
                res.readings.append(_dash_from("zeroCodesBetter", mlabel, "dB", e, ch))
                continue
            pd = _stimulus_noise_v2(t60, tone, LOW_HZ, edge60, WEIGHTING, notch)
            sp = t60.spec
            stim = f"{int(sp.bits)}-bit {'TPDF dither' if sp.dither == 'tpdf' else 'rounding'}"
            if pd > 0 and _db10(p60) - _db10(pd) < MUTE_SUSPECT_DB:
                # the DAC's own noise under the tone is hidden by the stimulus's dither: nothing to compare with
                cannot.append(ch)
                res.readings.append(_M.dash("zeroCodesBetter", mlabel, "dB", _W.minus(
                    f"cannot tell: the noise under the -60 dB tone, {_W.db(_db10(p60), 'dBV')}, is mostly the "
                    f"stimulus's own {stim} ({_W.db(_db10(pd), 'dBV')} expected), so the DAC's own noise there is "
                    f"not seen"), channel=ch))
                continue
            own60 = p60 - pd
            notes = [_W.minus(f"the -60 dB tone's noise less the stimulus's own {stim} "
                              f"({_W.db(_db10(pd), 'dBV')} expected through the same band, weighting and notch)"),
                     "both CCIR-RMS weighted, detector RMS", "dB: the tone's noise less the all-zero reading"]
            if codes_v[ch] <= 0:
                suspected[ch] = True
                res.readings.append(_M.dash("zeroCodesBetter", mlabel, "dB",
                                            "mute suspected: all-zero codes read exactly silent", channel=ch))
                continue
            better = _db10(own60) - _db10(codes_v[ch])
            sus = better > MUTE_SUSPECT_DB
            suspected[ch] = sus
            words = (f"mute suspected: all-zero codes read {_W.db(better)} better than the noise under the -60 dB "
                     f"tone (more than {_W.db(MUTE_SUSPECT_DB)})" if sus else
                     f"no mute seen: all-zero codes read within {_W.db(MUTE_SUSPECT_DB)} of the noise under the "
                     f"-60 dB tone")
            res.readings.append(Reading(key="zeroCodesBetter", label=mlabel, value=better, unit="dB", channel=ch,
                                        notes=tuple([_W.minus(words)] + notes)))
    elif codes_v:
        res.readings.extend(_absent("zeroCodesBetter", mlabel, "dB",
                                    "the −60 dB tone (t60) was not measured in this run", channel=c)
                            for c in CHANNELS if c in codes_v)
    res.record["muteSuspected"] = any(suspected.values())
    res.record["muteSuspectedBy"] = suspected
    res.record["muteCannotTell"] = cannot
    res.record.update(_record(ctx, {n: inp.part(n) for n in ("zero", "zero:codes", "t60") if inp.has(n)}))
    head = _summary("Idle channel noise", res, "idleNoise")
    tail = (" Mute suspected." if res.record["muteSuspected"] else
            " Mute: cannot tell (the stimulus's dither hides the DAC's own noise)." if cannot else "")
    res.summary = head + tail
    return res


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.2.3] response, [AES17 6.2.4] gain matching, [AES17 6.2.7] phase between channels
# ---------------------------------------------------------------------------------------------------------------------

# [AES17 5.2.11; design 7.5]: the analyzer's response, not characterised, is neither its correction nor its uncertainty
RESPONSE_UNKNOWN = ("AES17 5.2.11: the analyzer's own response is not known here (7.5), so it is neither taken out "
                    "nor stated as an uncertainty, and its three-times margin is not shown")


def response(inp: MeasInput) -> Result:
    """[AES17 6.2.3]: each f:<hz>:-20 part's tone level against the 997 Hz part's, dB, 20 Hz to the band-edge in
    octave steps at most with one tone at 997 Hz [design errata E5]. Each level is the tone's fitted line, a band-pass
    about it that is noted [AES17 5.2.9; design errata E4]. The analyzer's own response is its uncertainty
    [design 7.5]. The characterisation (dac.capture.Characterisation) carries no response by frequency yet, so it is
    never known here: every point says so and departs [AES17 5.2.11], "by the method of AES17 6.2.3"."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.response")
    pts = _fparts(inp, RESPONSE_LEVEL_DB)
    # [AES17 6.2.3]: re the 997 Hz tone: of the parts within the tolerance, the one closest to 997 Hz
    ref = sorted((p for p in pts if abs(p[0] - REF_HZ) <= REF_TOL_HZ), key=lambda p: abs(p[0] - REF_HZ))
    ref_part = ref[0][2] if ref else (inp.part("t20") if inp.has("t20") else None)
    if not pts:
        res.readings = [_absent("response", "Frequency response", "dB", channel=c) for c in CHANNELS]
        res.summary = f"Frequency response: {NOT_MEASURED}."
        return res
    # [AES17 6.2.3]: 20 Hz to the band-edge by octaves at most, one tone at 997 Hz (t20 stands in when no f part has it)
    # judged on the points read, each channel's (sweep_coverage_departures)
    fixed = [REF_HZ] if ref_part is not None and not ref else []
    res.record[SWEEP_COVERAGE_RECORD] = [
        coverage_group("6.2.3", ch, {f"response:{_key_num(f)}": f for f, _, _ in pts}, step="octave",
                       edge=ctx.edge_set, rate=int(pts[0][2].spec.rate), ref_hz=REF_HZ, fixed=fixed)
        for ch in CHANNELS]
    for ch in CHANNELS:
        xs, ys, ks = [], [], []
        try:
            if ref_part is None:
                raise _Dash("the 997 Hz reference was not measured in this run")
            ref_amp = _tone(ref_part, ch).amp_v
        except _Dash as e:
            res.readings.extend(_dash_from(f"response:{_key_num(f)}", f"Response at {_hz(f)}", "dB", e, ch, "6.2.3")
                                for f, _, _ in pts)
            continue
        for f, name, part in pts:
            key, label = f"response:{_key_num(f)}", f"Response at {_hz(f)}"
            try:
                tone = _tone(part, ch)
            except _Dash as e:
                res.readings.append(_dash_from(key, label, "dB", e, ch, "6.2.3"))
                continue
            v = _db20(tone.amp_v / ref_amp)
            notes = ["the tone's level, read as its fitted line", _line_band_note(part), "detector RMS",
                     "dB re the 997 Hz tone's level",
                     "the analyzer's own response is not known here (7.5): not taken out, and not stated as an "
                     "uncertainty"] + ctx.level_notes(part)
            r = Reading(key=key, label=label, value=v, unit="dB", channel=ch, notes=tuple(notes))
            res.readings.append(_finish(r, "6.2.3", ctx.run_departures(part, lowpass=False) + [RESPONSE_UNKNOWN]))
            xs.append(tone.line.freq)
            ys.append(v)
            ks.append(key)
        res.series.append(linked(Series(key=f"response:{ch}", label="Frequency response", view="response", x=xs,
                                        y=ys, x_unit="Hz", y_unit="dB", channel=ch, log_x=True), ks))
    res.record.update(_record(ctx, {n: p for _, n, p in pts}))
    res.summary = f"Frequency response at {len(pts)} frequencies, re 997 Hz."
    return sweep_coverage_departures(res)


def _swap_pair(m1: float, m2: Optional[float], wrap: bool = False) -> Tuple[float, Optional[float]]:
    """(the DAC's difference, the analyzer's) from a reading and the same with the cables swapped [design 7.5], the
    program's own method: the first is
    d + a, the swapped one -d + a. In degrees (wrap) the two give d only to 180 deg: of d and d + 180 the one kept
    leaves the analyzer's own a nearer 0, as [AES17 5.2.4] bounds it at a few degrees, so a DAC's 180 deg is not handed
    to the analyzer."""
    if m2 is None:
        return m1, None
    if wrap:
        d0 = _wrap_deg(m1 - m2) / 2.0
        d = min((d0, _wrap_deg(d0 + 180.0)), key=lambda x: abs(_wrap_deg(m2 + x)))
        return _wrap_deg(d), _wrap_deg(m2 + d)
    return (m1 - m2) / 2.0, (m1 + m2) / 2.0


def _wrap_deg(x: float) -> float:
    return (x + 180.0) % 360.0 - 180.0


def gain_matching(inp: MeasInput) -> Result:
    """[AES17 6.2.4]: 997 Hz at -20 dB re L1 on both channels (part t20), the left's level less the right's, each the
    tone's fitted line (a band-pass noted, [AES17 5.2.9; design errata E4]). With t20:swapped (the cables swapped,
    [design 7.5], the program's own) the two are averaged, which takes the analyzer's own difference out and gives
    it, printed beside. The figure is the clause's "greatest difference in levels", a magnitude; which channel is the
    louder is said in the notes and the summary. A ganged control is measured at one setting here, a departure the clause names
    [AES17 6.2.4; design 9.3 item 3]."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.gain_matching")
    label = "Gain matching"
    if not inp.has("t20"):
        res.readings = [_absent("gainMatching", label, "dB")]
        res.summary = f"Gain matching: {NOT_MEASURED}."
        return res
    part = inp.part("t20")
    try:
        m1 = _db20(_tone(part, "L").amp_v) - _db20(_tone(part, "R").amp_v)
        m2 = None
        if inp.has("t20:swapped"):
            sw = inp.part("t20:swapped")
            m2 = _db20(_tone(sw, "L").amp_v) - _db20(_tone(sw, "R").amp_v)
    except _Dash as e:
        res.readings = [_dash_from("gainMatching", label, "dB", e, "", "6.2.4")]
        res.summary = f"Gain matching: {e.reason}."
        return res
    d, a = _swap_pair(m1, m2)
    # [AES17 6.2.4]: the greatest difference in levels, a magnitude; its direction kept in the words
    louder = ("the left channel the louder" if d > 0 else "the right channel the louder" if d < 0
              else "the two channels equal in level")
    notes = ["the tones' levels, read as their fitted lines", _line_band_note(part), "detector RMS",
             "dB: the greater level less the lesser", louder]
    notes += ctx.level_notes(part)
    deps = ctx.run_departures(part, lowpass=False)
    if ctx.dac.get("control") == "At maximum":
        deps.append("AES17 6.2.4: measured at one setting of the volume control, not across it (9.3)")
    if a is None:
        cd = (ctx.char.channel_diff if ctx.char else {}) or {}
        if "levelDb" in cd:
            # [AES17 5.2.11; design 7.5]: the characterised difference is printed, not taken out, and how far it has
            # moved since is not known, so the figure still holds an analyzer bias of unknown size
            notes.append(_W.minus(f"not averaged over a cable swap: the analyzer's own difference, "
                                  f"{_W.db(float(cd['levelDb']))} when characterised, is in this figure"))
            deps.append("AES17 5.2.11: no cable swap took the analyzer's own difference between its inputs out of "
                        "this figure (7.5); its characterised figure is shown, not taken out")
        else:
            notes.append("not averaged over a cable swap: the analyzer's own difference between its inputs is in "
                         "this figure and is not known here (7.5)")
            deps.append("AES17 5.2.11: the analyzer's own difference between its inputs is not known here and no "
                        "cable swap took it out (7.5)")
    else:
        notes.append("averaged over the cable swap (7.5)")
    r = Reading(key="gainMatching", label=label, value=abs(d), unit="dB", notes=tuple(notes))
    res.readings.append(_finish(r, "6.2.4", deps))
    if a is not None:
        res.readings.append(Reading(key="analyzerGainDiff", label="The analyzer's own difference, left less right",
                                    value=a, unit="dB",
                                    notes=("from the cable swap (7.5)", "dB: its left input less its right")))
    res.record.update(_record(ctx, {n: inp.part(n) for n in ("t20", "t20:swapped") if inp.has(n)}))
    res.summary = _W.minus(f"Gain matching {_W.db(abs(d))}, {louder}"
                           + (", averaged over the cable swap." if a is not None else "."))
    return res


def phase_between(inp: MeasInput) -> Result:
    """[AES17 6.2.7]: the phase of the left channel's tone less the right's at each f:<hz>:-20 part (and t20 for
    997 Hz when no f part has it), 20 Hz to the band-edge in octave steps at most [design errata E5], averaged over the
    cable swap where the swapped part (<name>:swapped) is present [design 7.5], which also gives the analyzer's own
    difference; [AES17 5.2.4] asks it within ±1° at 1 kHz and ±5° at 20 kHz. The clause reports each emphasis setting,
    so the reading says which [AES17 4.4; design errata E11]."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.phase_between")
    pts = [(f, n, p) for f, n, p in _fparts(inp, RESPONSE_LEVEL_DB)]
    if not any(abs(f - REF_HZ) <= REF_TOL_HZ for f, _, _ in pts) and inp.has("t20"):
        pts.append((REF_HZ, "t20", inp.part("t20")))
        pts.sort(key=lambda x: x[0])
    if not pts:
        res.readings = [_absent("phaseBetween", "Phase between channels", "°")]
        res.summary = f"Phase between channels: {NOT_MEASURED}."
        return res
    # [AES17 6.2.7]: 20 Hz to the band-edge by octaves at most, judged on the points read (sweep_coverage_departures)
    res.record[SWEEP_COVERAGE_RECORD] = [coverage_group("6.2.7", "", {f"phaseBetween:{_key_num(f)}": f
                                                                      for f, _, _ in pts},
                                                        step="octave", edge=ctx.edge_set,
                                                        rate=int(pts[0][2].spec.rate))]
    xs, ys, ya, ks = [], [], [], []
    cd = ((ctx.char.channel_diff if ctx.char else {}) or {}).get("phaseDeg") or {}
    for f, name, part in pts:
        key, label = f"phaseBetween:{_key_num(f)}", f"Phase between channels at {_hz(f)}, left less right"
        try:
            m1 = _phase_lr(part)
            sw = name + ":swapped"
            m2 = _phase_lr(inp.part(sw)) if inp.has(sw) else None
        except _Dash as e:
            res.readings.append(_dash_from(key, label, "°", e, "", "6.2.7"))
            continue
        d, a = _swap_pair(m1, m2, wrap=True)
        notes = ["the tones' phases, read from their fitted lines on one grid", "degrees: left less right"]
        notes += ctx.level_notes(part)
        deps = ctx.run_departures(part, lowpass=False, emphasis=True)       # [AES17 6.2.7] names emphasis
        if a is not None and abs(a) > PHASE_SWAP_DOUBT_DEG:
            # either half of the swap's 180 deg leaves the analyzer far outside [AES17 5.2.4]: the DAC's half is in
            # doubt
            notes.append(_W.minus(f"the cable swap gives the analyzer's own difference as {_W.num(a, '°')}, far "
                                  f"outside AES17 5.2.4's few degrees: the DAC's difference may be 180° from this"))
            deps.append("AES17 5.2.4: the cable swap leaves the analyzer's own phase difference far outside its "
                        "limits, so the DAC's is known only to 180°")
        if a is None:
            own = _nearest_key(cd, f)
            if own is None:
                notes.append("not averaged over a cable swap: the analyzer's own phase difference is in this figure "
                             "and is not known here (7.5)")
                deps.append("AES17 5.2.4: the analyzer's own phase difference between its inputs is not measured")
            else:
                # [AES17 5.2.4; design 7.5]: the characterised difference is printed, not taken out
                notes.append(_W.minus(f"not averaged over a cable swap: the analyzer's own difference, "
                                      f"{_W.num(own, '°')} when characterised, is in this figure"))
                deps.append("AES17 5.2.4: no cable swap took the analyzer's own phase difference between its inputs "
                            "out of this figure (7.5); its characterised figure is shown, not taken out")
        else:
            notes.append("averaged over the cable swap (7.5)")
        r = Reading(key=key, label=label, value=d, unit="°", notes=tuple(notes))
        res.readings.append(_finish(r, "6.2.7", deps))
        if a is not None:
            res.readings.append(Reading(key=f"analyzerPhaseDiff:{_key_num(f)}",
                                        label=f"The analyzer's own phase difference at {_hz(f)}", value=a, unit="°",
                                        notes=("from the cable swap (7.5)", "degrees: its left input less its right")))
            ya.append(a)
        xs.append(f)
        ys.append(d)
        ks.append(key)
    if xs:
        res.series.append(linked(Series(key="phaseBetween", label="Phase between channels", view="phase", x=xs, y=ys,
                                        x_unit="Hz", y_unit="°", log_x=True), ks))
    res.record.update(_record(ctx, {n: p for _, n, p in pts}))
    res.summary = f"Phase between channels at {len(xs)} frequencies, left less right."
    return _emphasis_marked(sweep_coverage_departures(res), inp.settings)


def _phase_lr(part: _M.Part) -> float:
    a, b = _tone(part, "L"), _tone(part, "R")
    # Both fits are on one grid with one time origin, so the sent phases are compared as well: the DAC was sent
    # whatever phase the signal gives each channel. The program's own reading of [AES17 6.2.7] [design 8.3].
    sent = math.degrees(a.line.phase - b.line.phase)
    return _wrap_deg(math.degrees(a.phase - b.phase) - sent)


def _nearest_key(d: Dict[str, Any], f: float) -> Optional[float]:
    best, bd = None, math.inf
    for k, v in d.items():
        try:
            kf = float(k)
        except ValueError:
            continue
        dist = abs(math.log(kf / f)) if kf > 0 else math.inf
        if dist < bd:
            best, bd = float(v), dist
    return best


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.2.8] polarity
# ---------------------------------------------------------------------------------------------------------------------

def _polarity_corr(part: _M.Part, ch: str) -> Tuple[float, float]:
    """The largest correlation, in size, of the coherent part on the DAC's grid with the signal as sent, over every
    circular lag of the period; its sign is the polarity. Beside it, the largest correlation of the other sign at any
    lag (how well the inverted signal matches). The program's own way of reading [AES17 6.2.8]'s signals:
    the clause reads the direction at the burst's onset (a) or the sign of the single peak (b); a correlation with the
    whole signal as sent gives the same answer and uses every cycle [design 8.5, alignment by cross-correlation]."""
    _grid_ok(part)
    sent = part.sent
    period = int(getattr(sent, "period", 0) or 0)
    ideal = getattr(sent, "ideal", None)
    if not period or ideal is None:
        raise _Dash("the signal as sent has no period to compare with")
    k = int(round(part.grid.fs / part.spec.rate))
    if k < 1 or abs(k * part.spec.rate - part.grid.fs) > 1e-6:
        raise _Dash("the grid is not a whole multiple of the DAC's rate")
    coh = np.asarray(part.split.coherent[ch], dtype=float)
    if len(coh) < k * period:
        raise _Dash("the record holds less than one period of the signal")
    s0 = int(round(part.grid.start_t * part.spec.rate)) % period
    got = coh[: k * period: k][:period]
    ref = np.asarray(ideal, dtype=float)[(s0 + np.arange(period)) % period, 0 if ch == "L" else 1]
    got = got - got.mean()
    ref = ref - ref.mean()
    den = float(np.sqrt(np.sum(got * got) * np.sum(ref * ref)))
    if not den > 0:
        raise _Dash("nothing was sent or read on this channel")
    xc = np.fft.irfft(np.fft.rfft(got) * np.conj(np.fft.rfft(ref)), n=period) / den
    i = int(np.argmax(np.abs(xc)))
    other = float(np.min(xc)) if xc[i] > 0 else float(np.max(xc))
    return float(xc[i]), other


def polarity(inp: MeasInput) -> Result:
    """[AES17 6.2.8 a and b; design errata E7]: the burst (pol:burst) and the two-tone signal (pol:two-tone), each
    correlated with the signal as sent on the DAC's grid (the program's own reading, _polarity_corr); the sign of the
    largest correlation is the polarity, reported in the clause's words,
    "non-inverting" or "inverting": each reading prints the word in place of its figure (reading_word, in every view),
    and the record's "polarity", the summary and each reading's first note say it; the figure, 0° or 180°, stays the
    reading's value and is kept by channel and signal in the record's "polarityDeg". A signal played at another level
    than the -20 dB re L1 of [AES17 6.2.8] departs [design errata E7, which replaces the design's "degrees, at the
    test level"]. Relative to an unverified input unless the characterisation says the input's polarity was checked
    [design 7.5]."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.polarity")
    known = bool(ctx.char and ctx.char.polarity_known)
    words: Dict[str, Dict[str, str]] = {}
    degrees: Dict[str, Dict[str, float]] = {}
    any_part = False
    for name, what in (("pol:burst", "the burst"), ("pol:two-tone", "the two-tone signal")):
        key = "polarityBurst" if name == "pol:burst" else "polarityTwoTone"
        label = f"Polarity by {what}"
        if not inp.has(name):
            res.readings.extend(_absent(key, label, "°", channel=c) for c in CHANNELS)
            continue
        any_part = True
        part = inp.part(name)
        for ch in CHANNELS:
            if ch not in part.spec.channels:
                continue
            try:
                c, other = _polarity_corr(part, ch)
            except _Dash as e:
                res.readings.append(_dash_from(key, label, "°", e, ch, "6.2.8"))
                continue
            if abs(c) < POLARITY_MIN_CORR:
                res.readings.append(_dash_from(key, label, "°", _Dash(
                    _W.minus(f"cannot tell: the output correlates with the signal as sent by only {_W.sig(c)}")),
                    ch, "6.2.8"))
                words.setdefault(ch, {})[name] = "cannot tell"
                continue
            if abs(c) - abs(other) < POLARITY_MIN_GAP:
                # [AES17 6.2.8 b]: the signal's asymmetry is what tells the polarity; without it the output matches the
                # signal as sent and its inversion alike
                res.readings.append(_dash_from(key, label, "°", _Dash(_W.minus(
                    f"cannot tell: the output matches the signal as sent ({_W.sig(abs(c))}) and its inversion "
                    f"({_W.sig(abs(other))}) alike, so the signal's asymmetry does not show")), ch, "6.2.8"))
                words.setdefault(ch, {})[name] = "cannot tell"
                continue
            inverted = c < 0
            word = POLARITY_WORDS[1] if inverted else POLARITY_WORDS[0]
            words.setdefault(ch, {})[name] = word
            # [AES17 6.2.8] reports the polarity as a word: the word is the reading as printed (reading_word); its
            # figure, 0 or 180 degrees, is kept as the value and in the record for code that reads it
            degrees.setdefault(ch, {})[name] = 180.0 if inverted else 0.0
            notes = [f"{word}, in the words clause 6.2.8 reports polarity in",
                     _W.minus(f"correlation with the signal as sent {_W.sig(c)}"),
                     "as a figure, 0° (non-inverting, the output rises with the codes) or 180° (inverting)"]
            deps = ctx.run_departures(part, lowpass=False)
            lvl, ref = ctx.re_l1(part)
            if lvl is None:
                deps.append(_W.minus(f"AES17 6.2.8: the signal's level is not stated, so it can't be checked against "
                                     f"{_W.db(POLARITY_LEVEL_DB)} re L1"))
            elif abs(lvl - POLARITY_LEVEL_DB) > LEVEL_TOL_DB + 1e-9:
                deps.append(_W.minus(f"AES17 6.2.8: the signal at {_off_db(lvl, POLARITY_LEVEL_DB)} {ref}, not "
                                     f"{_W.db(POLARITY_LEVEL_DB)}"))
            if not known:
                notes.append("relative to an unverified input (7.5)")
                deps.append("AES17 6.2.8: relative to an unverified input: the analyzer input's own polarity has not "
                            "been checked (7.5)")
            r = Reading(key=key, label=label, value=180.0 if inverted else 0.0, unit="°", channel=ch,
                        notes=tuple(notes))
            res.readings.append(_finish(r, "6.2.8", deps))
    if not any_part:
        res.summary = f"Polarity: {NOT_MEASURED}."
        return res
    verdict: Dict[str, str] = {}
    for ch, by in words.items():
        seen = {w for w in by.values() if w != "cannot tell"}
        verdict[ch] = seen.pop() if len(seen) == 1 else ("cannot tell" if not seen else "the two signals disagree")
    res.record["polarity"] = verdict
    res.record["polarityDeg"] = degrees
    res.record["polarityRelativeToUnverifiedInput"] = not known
    res.record.update(_record(ctx, {n: inp.part(n) for n in ("pol:burst", "pol:two-tone") if inp.has(n)}))
    res.summary = "Polarity: " + "; ".join(f"{ch} {verdict[ch]}" for ch in sorted(verdict)) + (
        "" if known else " (relative to an unverified input).")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# [AES17 6.5.2] crosstalk
# ---------------------------------------------------------------------------------------------------------------------

XT_WORST_LABEL = "Crosstalk from the other channel, the largest over the frequencies"
XT_FEED_DEPARTURE = ("AES17 5.2.11: the analyzer's own feedthrough from its driven input to its undriven one is not "
                     "known here, so its three-times margin is not shown")
XT_WORST_NOTE = ("AES17 6.5.2 reports the crosstalk against frequency as a graph (5.5.3: or in words for it): this "
                 "one figure taken from it is shown beside, not under the standard's name")


def crosstalk(inp: MeasInput) -> Result:
    """[AES17 6.5.2] from parts xt:<hz>:L and xt:<hz>:R (one channel driven at -20 dB re L1, the other digital zero as
    dither [AES17 3.14]; never all-zero codes, [design 10.1, the row for 6.5.2]): the undriven channel through the
    low-pass over the driven channel through the same, dB, on the undriven channel. A band a third of an octave wide
    at the tone, for a noisy device, is shown beside and marked: [AES17 6.5.2] asks for the low-pass, so the band (the
    band-pass of [AES17 5.2.9] for a noisy device) is a departure by that clause. The frequencies are checked against
    the clause's sweep, 20 Hz to the band-edge by octaves at most [design errata E5], for each driven channel. The worst
    over the frequencies is the headline ("crosstalk"), shown beside: the clause's result is its graph
    [AES17 6.5.2, 5.5.3]."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.crosstalk")
    parts = []
    for name, p in inp.parts_like("xt:").items():
        bits = name.split(":")
        f = _parse_freq(name)
        if len(bits) == 3 and f is not None and bits[2] in CHANNELS:
            parts.append((f, bits[2], name, p))
    if not parts:
        res.readings = [_absent("crosstalk", "Crosstalk", "dB", channel=c) for c in CHANNELS]
        res.summary = f"Crosstalk: {NOT_MEASURED}."
        return res
    parts.sort(key=lambda x: (x[1], x[0]))
    # [AES17 6.5.2]: each driven direction's sweep, read on the undriven channel, judged on the points read
    # (sweep_coverage_departures)
    groups = [coverage_group("6.5.2", "R" if drv == "L" else "L",
                             {f"crosstalk:{_key_num(f)}": f for f, d, _, _ in parts if d == drv}, step="octave",
                             edge=ctx.edge_set, rate=int(next(p for _, d, _, p in parts if d == drv).spec.rate),
                             also=[f"crosstalkBand:{_key_num(f)}" for f, d, _, _ in parts if d == drv])
              for drv in sorted({d for _, d, _, _ in parts})]
    worst: Dict[str, Tuple[float, Reading]] = {}
    series: Dict[str, Tuple[List[float], List[Optional[float]], List[str]]] = {}
    half = 2.0 ** (XT_BAND_OCTAVES / 2.0)
    for f, driven, name, part in parts:
        ch = "R" if driven == "L" else "L"
        # one label for both channels' readings of a key (the views give a row one label): the column says which
        # channel took the crosstalk, the notes which drove it
        key, label = f"crosstalk:{_key_num(f)}", f"Crosstalk at {_hz(f)}, from the other channel"
        bkey, blabel = f"crosstalkBand:{_key_num(f)}", f"{label}, band at the tone"
        try:
            tone = _tone(part, driven)
            f0 = tone.line.freq
            edge, bdeps, bnotes = ctx.band(part)
            # both sums hold the tone's line (driven) and the crosstalk's at its frequency (undriven) wherever the
            # tone landed: one a hair past the band-edge would otherwise read about 0 dB (the program's own safeguard)
            drv = _bsum_tone(part, driven, LOW_HZ, edge, f0)
            und = _bsum_tone(part, ch, LOW_HZ, edge, f0)
            blo, bhi = f0 / half, min(f0 * half, edge)
            und_b = _bsum_tone(part, ch, blo, bhi, f0, lowpass=False)
            if not (drv > 0 and und > 0 and und_b > 0):
                raise _Dash("nothing was read on one of the channels")
        except _Dash as e:
            res.readings.append(_dash_from(key, label, "dB", e, ch, "6.5.2"))
            continue
        deps = list(bdeps) + ctx.run_departures(part)
        notes = [_band_words(LOW_HZ, edge), "unweighted", "detector RMS",
                 f"dB: the undriven ({ch}) channel over the driven ({driven}) channel, each through the low-pass"]
        notes += ctx.level_notes(part) + bnotes
        if part.spec.zero != "dither":
            deps.append("AES17 6.5.2: the undriven channel carried all-zero codes, not digital zero (dither alone): "
                        "a DAC that mutes one channel on its own zeros would read impossibly well")
        else:
            notes.append("the undriven channel carried digital zero (dither alone)")
        # [AES17 5.2.11]: the analyzer's own figure here is its feedthrough from the driven input to the undriven one
        # as well as its noise; the characterisation holds no feedthrough figure, so neither reading is judged
        # against it (its noise alone would let the analyzer's leak verify an isolated DAC)
        r = Reading(key=key, label=label, value=_db10(und / drv), unit="dB", channel=ch, notes=tuple(notes))
        r = _S.judged(r, None, kind="noise")
        r = _finish(r, "6.5.2", deps + [XT_FEED_DEPARTURE])
        res.readings.append(r)
        rb = Reading(key=bkey, label=blabel, value=_db10(und_b / drv), unit="dB", channel=ch,
                     notes=(_band_words(blo, bhi) + f" (a third of an octave at the tone)", "unweighted",
                            "detector RMS", f"dB: the undriven ({ch}) channel in the band over the driven channel "
                                            f"through the low-pass", "shown beside: a reading of the standard"))
        rb = _S.judged(rb, None, kind="noise")
        rb = _finish(rb, "6.5.2", deps + [XT_FEED_DEPARTURE] + [
            "AES17 6.5.2: read in a band a third of an octave wide at the tone (5.2.9's band-pass for a noisy "
            "device), not through the standard low-pass filter alone"])
        res.readings.append(rb)
        if ch not in worst or r.value > worst[ch][0]:
            worst[ch] = (r.value, r, label, f0)
        xs, ys, ks = series.setdefault(ch, ([], [], []))
        xs.append(f0)
        ys.append(r.value)
        ks.append(key)
    res.record[SWEEP_COVERAGE_RECORD] = groups
    sweep_coverage_departures(res)
    for ch, (_, r, base, f0) in sorted(worst.items()):
        r = res.reading(r.key, ch) or r          # as the sweep's coverage left it
        # each channel's largest may stand at another frequency: the label names none, the notes say where.
        # [AES17 6.5.2]'s result is the graph (or [AES17 5.5.3]'s words for it), so one figure taken from it is shown
        # beside, never under the standard's name
        res.readings.insert(0, dataclasses.replace(
            r, key="crosstalk", label=XT_WORST_LABEL, named="",
            notes=r.notes + (f"the largest over the frequencies measured, at {_hz(f0)}", XT_WORST_NOTE)))
    for ch, (xs, ys, ks) in sorted(series.items()):
        res.series.append(linked(Series(key=f"crosstalk:{ch}", label=f"Crosstalk into {ch}", view="crosstalk", x=xs,
                                        y=ys, x_unit="Hz", y_unit="dB", channel=ch, log_x=True), ks))
    res.record.update(_record(ctx, {n: p for _, _, n, p in parts}))
    res.summary = _summary("Crosstalk", res, "crosstalk")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# [design 9.1, 9.3; AES17 6.2.1, 6.2.6]: the maximum input and output levels, the gain, compression, the volume rule
# ---------------------------------------------------------------------------------------------------------------------

def _cross(x0: float, x1: float, v0: float, v1: float, crit: float) -> float:
    """Where a quantity going from v0 at x0 to v1 at x1 reaches crit, by straight-line interpolation in dB."""
    if v1 == v0:
        return x1
    return x0 + (x1 - x0) * (crit - v0) / (v1 - v0)


def _left_out_names(inp: MeasInput) -> List[str]:
    """The parts the run left out (the test-file route's record "leftOut": never heard), by name."""
    gone = (inp.record or {}).get("leftOut") if isinstance(inp.record, dict) else None
    return [str(x.get("name")) for x in gone or [] if isinstance(x, dict) and x.get("name")]


def _left_out(inp: MeasInput, prefix: str) -> List[Tuple[float, str]]:
    """(the level, the name) of each part named prefix<level> the run left out."""
    out = []
    for n in _left_out_names(inp):
        if n.startswith(prefix):
            try:
                out.append((float(n[len(prefix):]), n))
            except ValueError:
                continue
    return out


def max_levels(inp: MeasInput) -> Result:
    """[design 9.1] and [AES17 6.2.1, 6.2.6], with the rule of [design 9.3, Decision 12] for a volume control.

    L1 from the ladder (parts ladder:<dBFS>, 997 Hz): the level, interpolated between steps, at which THD+N
    [AES17 6.3.1] reaches L1_THDN_DB (-40 dB, [AES17 6.2.1 a]) or the output falls L1_SHORTFALL_DB (0.3 dB,
    [AES17 6.2.1 b]) short of following its gain. The clause asks for one of its two methods; the design applies both
    and takes whichever is reached first [design 9.1]. For a DAC that reaches neither by full scale, full scale: the
    note under Table 4 of [AES17 5.5.2] says the output for a full-scale digital input is what is measured for such a
    device [design 9.1]. L2, the output at L1 [AES17 6.2.6; design 9.1], in V, dBV and dBu. The gain in dB(V/FS) from
    t20 scaled up to full scale; the compression at full scale, the output at 0 dBFS less the gain
    [design 9.1; Dunn AN-5 pp. 84, 95]. L1 over both channels is the lower; L2 the lower of the two at that L1 (the
    program's own choice)."""
    ctx = _Ctx(inp)
    res = Result(procedure="aes17.max_levels")
    ladder = sorted(((float(p.spec.level), n, p) for n, p in inp.parts_like("ladder:").items()
                     if p.spec.level is not None), key=lambda x: x[0])
    # [design 4.3]: a step of the ladder left out of the run (on the test-file route, never heard) is a step not read,
    # as one that could not be read: L1 is never interpolated across it, and nothing over it is known
    gone = _left_out(inp, "ladder:")
    walk = sorted(ladder + [(lvl, n, None) for lvl, n in gone], key=lambda x: x[0])
    control = str(ctx.dac.get("control") or "No volume control")
    rule = _volume_rule(ctx, control)
    res.record["volumeRule"] = rule
    deps_run = ctx.run_departures(ladder[0][2] if ladder else (inp.part("t20") if inp.has("t20") else None),
                                  lowpass=False, levels=False, emphasis=True)     # [AES17 6.2.1, 6.2.6] emphasis
    # the gain, from t20 (else the lowest ladder step)
    gain: Dict[str, Optional[float]] = {}
    gain_src = inp.part("t20") if inp.has("t20") else (ladder[0][2] if ladder else None)
    # [design 7.2 item 7]: the range whose basis the gain and every step of the ladder are compared on
    basis = _common_basis(ctx, [p.capture.input_range for _, _, p in ladder]
                          + ([gain_src.capture.input_range] if gain_src is not None else []))
    gain_from_ladder = not inp.has("t20") and "t20" in _left_out_names(inp) and gain_src is not None
    for ch in CHANNELS:
        key, label = "gainDbVfs", "Gain"
        if gain_src is None:
            res.readings.append(_absent(key, label, "dB(V/FS)", channel=ch))
            gain[ch] = None
            continue
        try:
            tone = _tone(gain_src, ch)
            lvl = float(gain_src.spec.level)
            # [design 7.2 item 7]: on the basis of the ladder's steps it is compared with
            g = _db20(tone.amp_v / math.sqrt(2.0)) - lvl - (_basis_step_db(ctx, gain_src, basis) or 0.0)
        except (_Dash, TypeError) as e:
            res.readings.append(_M.dash(key, label, "dB(V/FS)", getattr(e, "reason", "the tone has no level"),
                                        channel=ch))
            gain[ch] = None
            continue
        gain[ch] = g
        res.readings.append(Reading(key=key, label=label, value=g, unit="dB(V/FS)", channel=ch,
                                    notes=(_W.minus(f"the output for the tone at {_W.db(lvl, 'dBFS')}, scaled up "
                                                    f"{_W.db(-lvl)} (9.1)"), "the tone's level as its fitted line",
                                           "dB re 1 V at full scale")
                                    + (("t20 was left out of the run (not heard): this is the ladder's lowest step's",)
                                       if gain_from_ladder else ())))
    if any(g is not None for g in gain.values()):
        # [design 9.1, 7.2 item 7]: the part, the level and the input range the gain was read at, and the range whose basis
        # it is on, for what says or compares it in this run and later ones
        read_on = int(gain_src.capture.input_range)
        res.record[GAIN_SOURCE_RECORD] = {"part": gain_src.name, "levelDbfs": float(gain_src.spec.level),
                                          "inputRange": read_on}
        res.record[GAIN_BASIS_RECORD] = read_on if _basis_step_db(ctx, gain_src, basis) is None else basis
    if not ladder:
        for key, label, unit in (("l1Dbfs", "Maximum input level (L1)", "dBFS"),
                                 ("l2V", "Maximum output level (L2)", "V")):
            res.readings.extend(_absent(key, label, unit, channel=c) for c in CHANNELS)
        res.summary = f"Maximum levels: the ladder was {NOT_MEASURED}."
        # this check's own levels are none: an earlier check's never stand in for them [design 9.1]
        why = (f"the ladder's steps were left out of the run ({', '.join(n for _, n in gone)}), not heard" if gone
               else f"the ladder was {NOT_MEASURED}")
        res.record.update({"l1Dbfs": None, "l2V": None, "l1Why": why, "l2Why": why})
        return res
    l1: Dict[str, Tuple[Optional[float], Optional[str], List[str]]] = {}
    under: Dict[str, bool] = {}       # L1 already passed at the lowest step: it lies somewhere under that step
    over: Dict[str, bool] = {}        # neither reached by the ladder's top: L1 lies over every step
    tables: Dict[str, List[Tuple[float, float, float, float]]] = {}
    # [design 7.2 item 7]: the steps may be read on different ranges; each level is put on one range's basis before the
    # shortfall is taken and L2 interpolated between steps (a range whose step from it is not characterised as read)
    steps_db = {name: _basis_step_db(ctx, part, basis) for _, name, part in ladder}
    basis_notes = _basis_words([p.capture.input_range for _, _, p in ladder]
                               + ([gain_src.capture.input_range] if gain_src is not None else []),
                               [p.capture.input_range for _, n, p in ladder if steps_db[n] is None]
                               + ([gain_src.capture.input_range] if gain_src is not None
                                  and _basis_step_db(ctx, gain_src, basis) is None else []), basis)
    # [AES17 5.2.5, 4.3; design 7.1]: THD+N up the ladder and the output at L1 are read through the low-pass as a sum
    # of bins, so every step a channel's L1 rests on carries its capture's departures (its rate and reach), not the
    # lowest step's alone
    ch_deps: Dict[str, List[str]] = {}
    for ch in CHANNELS:
        rows = []          # (level dBFS, THD+N dB, shortfall dB, output dBV of the tone)
        row_deps: List[List[str]] = []
        why = None
        for lvl, name, part in walk:
            if part is None:
                why = f"{name}: it was left out of the run, not heard"
                break
            try:
                t = _thdn(ctx, part, ch)
            except _Dash as e:
                why = f"{name}: {e.reason}"
                break
            step = steps_db[name] or 0.0
            out_dbv = t["toneDbv"] - step
            short = (gain[ch] + lvl - out_dbv) if gain[ch] is not None else 0.0
            rows.append((lvl, _db10(t["res"] / t["total"]), short, out_dbv, _db10(t["total"]) - step))
            row_deps.append(list(t["bandDeps"]) + ctx.run_departures(part, levels=False, emphasis=True))
        tables[ch] = rows
        if not rows:
            l1[ch] = (None, why or "the ladder gave no reading", [])
            continue
        notes: List[str] = []
        found = None
        used = len(rows)       # the steps L1 rests on: up to the one where it was reached, else all of them
        for i, (lvl, thdn_db, short, _, _) in enumerate(rows):
            hit_t = thdn_db >= _T.L1_THDN_DB
            hit_s = short >= _T.L1_SHORTFALL_DB
            if not (hit_t or hit_s):
                continue
            used = i + 1
            if i == 0:
                # where it was crossed is not known: a "<" bound at the lowest step, never a number [design 0, rule 2]
                found = lvl
                under[ch] = True
                notes.append(_W.minus(f"already reached at the lowest step of the ladder, {_W.db(lvl, 'dBFS')}: L1 "
                                      f"lies under it, and the ladder must start lower to find it"))
                # [AES17 6.2.1; design 0, rule 3]: the level the clause asks for was not found, only a bound over it
                row_deps[0] = row_deps[0] + [_W.minus(
                    f"AES17 6.2.1: THD+N of {_W.db(_T.L1_THDN_DB)} or a shortfall of {_W.db(_T.L1_SHORTFALL_DB)} "
                    f"was already passed at the ladder's lowest step, {_W.db(lvl, 'dBFS')}, so the level where it is "
                    f"reached was not found: a bound under that step")]
                break
            p = rows[i - 1]
            cands = []
            if hit_t:
                cands.append((_cross(p[0], lvl, p[1], thdn_db, _T.L1_THDN_DB),
                              f"THD+N reaches {_W.db(_T.L1_THDN_DB)}"))
            if hit_s:
                cands.append((_cross(p[0], lvl, p[2], short, _T.L1_SHORTFALL_DB),
                              f"the output falls {_W.db(_T.L1_SHORTFALL_DB)} short of following"))
            found, what = min(cands)
            notes.append(_W.minus(f"{what} here, interpolated between the steps at {_W.db(p[0], 'dBFS')} and "
                                  f"{_W.db(lvl, 'dBFS')}"))
            break
        if why:
            # [AES17 6.2.1]: the maximum input level is the level where THD+N or the shortfall is reached; steps above
            # it are no part of the method, so a dash there leaves an L1 found under it standing. With none found in
            # the steps read under the dash, this channel's L1 is not known
            if found is None:
                l1[ch] = (None, why, [])
                continue
            notes.append(f"a higher step of the ladder could not be read ({why}); L1 was reached under it")
        # [AES17 6.2.1 b, 5.1.3]: the shortfall at every step is judged against the gain, so L1 rests on the capture
        # the gain came from (t20 when there is one) as well; its tone is a fitted line, not a sum of bins
        g_deps = (ctx.run_departures(gain_src, lowpass=False, levels=False, emphasis=True)
                  if gain[ch] is not None else [])
        # [design 7.2 item 7; AES17 5.2.11]: the shortfall takes each step's output against the gain, as read where a
        # range's step is not characterised
        as_read = (_as_read_departures(
            [p.capture.input_range for _, _, p in walk[:used]] + [gain_src.capture.input_range],
            [p.capture.input_range for _, n, p in walk[:used] if steps_db[n] is None]
            + ([gain_src.capture.input_range] if _basis_step_db(ctx, gain_src, basis) is None else []), basis)
            if gain[ch] is not None else [])
        ch_deps[ch] = list(dict.fromkeys([d for ds in row_deps[:used] for d in ds] + g_deps + as_read))
        if found is None:
            top = rows[-1][0]
            if top >= -_L_TOP_SLACK_DB:
                found = 0.0
                notes.append(_W.minus(f"neither THD+N of {_W.db(_T.L1_THDN_DB)} nor a shortfall of "
                                      f"{_W.db(_T.L1_SHORTFALL_DB)} is reached by full scale: L1 is full scale, as the "
                                      f"note under the standard's Table 4 has it for such a device"))
            else:
                l1[ch] = (None, _W.minus(f"neither was reached by {_W.db(top, 'dBFS')}, the top of the ladder"), [])
                over[ch] = True
                continue
        l1[ch] = (found, None, notes)
    # readings of L1 per channel and the lower of the two
    vals = [v for v, _, _ in l1.values() if v is not None]
    overall = min(vals) if vals else None
    # the lower of the two is a bound when a channel's L1 lies under its lowest step and that step is the lowest value
    overall_under = overall is not None and any(under.get(ch) and l1[ch][0] is not None and l1[ch][0] <= overall
                                                for ch in CHANNELS)
    # [design 9.1]: the lower of the two is a figure only where each channel's L1 is known, as the DSD highest level's
    # (dac.meas.dsd): a channel not read may lie under anything the other gives, so it is withheld; one that reached
    # neither by the ladder's top lies over every step and leaves the other's figure the lower
    unread = [ch for ch in CHANNELS if l1[ch][0] is None and not over.get(ch)]
    withheld = None
    if overall is not None and not overall_under and unread:
        withheld = (f"the {unread[0]} channel's L1 was not found ({l1[unread[0]][1]}), so the lower of the two "
                    f"channels is not known")
        overall = None
    # [AES17 6.2.6] asks for the setting giving the most output, which a control at maximum meets: L2 drops the
    # departure by [AES17 6.2.1]
    deps = list(deps_run)
    by_ch = {ch: list(dict.fromkeys(deps + ch_deps.get(ch, []))) for ch in CHANNELS}
    # [AES17 6.2.6]: a channel's L2 is its output at the lower of the two L1, so where the other channel's is that one,
    # what the other's departs by is this L2's too
    setters = [ch for ch in CHANNELS if overall is not None and l1[ch][0] == overall]
    l2_deps = {ch: list(dict.fromkeys(by_ch[ch] + [d for s in ([] if ch in setters else setters) for d in by_ch[s]]))
               for ch in CHANNELS}
    # the lower of the two rests on both channels' steps
    deps = list(dict.fromkeys(deps + [d for ch in CHANNELS for d in ch_deps.get(ch, [])]))
    for ch in CHANNELS:
        v, why, notes = l1[ch]
        if v is None:
            res.readings.append(_M.dash("l1Dbfs", "Maximum input level (L1)", "dBFS", why, channel=ch))
            continue
        r = Reading(key="l1Dbfs", label="Maximum input level (L1)", value=v, unit="dBFS", channel=ch,
                    bound="<" if under.get(ch) else None,
                    notes=tuple(notes + [_W.minus(f"997 Hz raised until THD+N reaches {_W.db(_T.L1_THDN_DB)} or the "
                                                  f"output falls {_W.db(_T.L1_SHORTFALL_DB)} short (9.1)"),
                                         "dBFS: RMS against a full-scale sine"]))
        res.readings.append(_finish(r, "6.2.1", by_ch[ch]))
    if overall is not None:
        res.readings.append(_finish(Reading(key="l1Dbfs", label="Maximum input level (L1)", value=overall,
                                            unit="dBFS", bound="<" if overall_under else None,
                                            notes=("the lower of the two channels",)), "6.2.1",
                                    deps))
    elif withheld:
        res.readings.append(_M.dash("l1Dbfs", "Maximum input level (L1)", "dBFS", withheld))
    # L2 at L1
    l2s: Dict[str, float] = {}
    l2_basis: Dict[str, Optional[int]] = {}
    l2_as_read: Dict[str, List[str]] = {}
    part_of = {name: part for _, name, part in ladder}
    for ch in CHANNELS:
        rows = tables.get(ch) or []
        if overall is None or not rows:
            res.readings.append(_M.dash("l2V", "Maximum output level (L2)", "V",
                                        withheld or ("L1 was not found" if rows else (l1[ch][1] or NOT_MEASURED)),
                                        channel=ch))
            continue
        if overall_under:
            res.readings.append(_M.dash("l2V", "Maximum output level (L2)", "V",
                                        "L1 lies under the ladder's lowest step, so the output at L1 is not known: "
                                        "the ladder must start lower", channel=ch))
            continue
        # the RMS output through the low-pass at L1, interpolated in dB between the steps either side
        xs = [r[0] for r in rows]
        ys = [r[4] for r in rows]
        if overall < xs[0] - 1e-9 or overall > xs[-1] + 1e-9:
            res.readings.append(_M.dash("l2V", "Maximum output level (L2)", "V",
                                        "L1 lies outside the ladder's steps", channel=ch))
            continue
        dbv = float(np.interp(overall, xs, ys))
        l2s[ch] = 10.0 ** (dbv / 20.0)
        # [design 7.2 item 7]: the basis L2 is saved with: that of the steps it is interpolated between (the ladder's
        # basis, or a step's own range where its step from that one is not characterised); None where they differ
        near = [n for x, (_, n, _) in zip(xs, walk) if abs(x - overall) <= 1e-9]
        if not near:
            j = int(np.searchsorted(xs, overall))
            near = [walk[j - 1][1], walk[j][1]]
        bases = {basis if steps_db[n] is not None else int(part_of[n].capture.input_range) for n in near}
        l2_basis[ch] = bases.pop() if len(bases) == 1 else None
        # [design 7.2 item 7; AES17 5.2.11]: interpolated between steps on two ranges as read
        l2_as_read[ch] = _as_read_departures([part_of[n].capture.input_range for n in near],
                                             [part_of[n].capture.input_range for n in near if steps_db[n] is None],
                                             basis)
    for ch in CHANNELS:
        if ch in l2s:
            res.readings.extend(_l2_readings(l2s[ch], ch, overall, list(dict.fromkeys(l2_deps[ch] + l2_as_read[ch])),
                                             basis=basis_notes))
    if l2s:
        low = min(l2s.values())
        low_deps = list(dict.fromkeys(deps + l2_as_read[min(l2s, key=l2s.get)]))
        res.readings.extend(_l2_readings(low, "", overall, low_deps, extra="the lower of the two channels",
                                         basis=basis_notes))
        res.record["l2V"] = low
        res.record["l2VByChannel"] = dict(l2s)     # [AES17 6.4.1] reads each channel's dynamic range over its own L2
        res.record[L2_BASIS_RECORD] = dict(l2_basis, **{"": l2_basis[min(l2s, key=l2s.get)]})
    else:
        res.record["l2V"] = None
    # a bound is not a level later parts can be set from: the record holds None and the bound beside it
    res.record["l1Dbfs"] = None if overall_under else overall
    if overall_under:
        res.record["l1UnderDbfs"] = overall
    if overall is None and gone:
        # [design 9.1]: why this check gives no L1, where a step left out of the run is the cause
        why = withheld or next((w for _, w, _ in l1.values() if w and "left out" in w), None)
        if why:
            res.record["l1Why"] = why
            res.record["l2Why"] = "L1 was not found: " + why
    # compression at full scale: the output at 0 dBFS less the gain [Dunn AN-5 p. 95]. [design 9.1] words it as L2 less
    # the gain, which is the
    # same where L1 is full scale; where L1 is under full scale, L2 less the gain holds L1 itself as well, so the
    # output at full scale is the headline and L2 less the gain is printed beside it.
    for ch in CHANNELS:
        if ch in l2s and gain.get(ch) is not None:
            res.readings.append(Reading(
                key="l2LessGain", label="L2 less the gain", value=_L.compression_db(l2s[ch], gain[ch]), unit="dB",
                channel=ch, notes=(_W.minus(f"L2 in dBV less the gain in dB(V/FS), as 9.1 words the compression at "
                                            f"full scale; L1 is {_W.db(overall, 'dBFS')}, so this holds L1 as well "
                                            f"where L1 is under full scale"), "detector RMS")))
    for ch in CHANNELS:
        rows = tables.get(ch) or []
        key, label = "compressionFs", "Compression at full scale"
        top = [r for r in rows if abs(r[0]) <= _L_TOP_SLACK_DB]
        if gain.get(ch) is None:
            res.readings.append(_M.dash(key, label, "dB", "the gain was not measured", channel=ch))
        elif not top:
            res.readings.append(_M.dash(key, label, "dB", "the ladder did not reach full scale", channel=ch))
        else:
            c = top[-1][3] - top[-1][0] - gain[ch]
            res.readings.append(Reading(key=key, label=label, value=c, unit="dB", channel=ch,
                                        notes=("the tone's output at full scale less the gain (9.1)",
                                               "negative: the output falls short of what the gain predicts",
                                               "read at the 0 dBFS step whatever L1 is; L2 less the gain is "
                                               "beside it")))
    for ch in CHANNELS:
        rows = tables.get(ch) or []
        if rows:
            # the ladder's rows are no readings: no point is set from one
            res.series.append(linked(Series(key=f"ladderThdn:{ch}", label="THD+N up the ladder", view="levels",
                                            x=[r[0] for r in rows], y=[r[1] for r in rows], x_unit="dBFS",
                                            y_unit="dB", channel=ch), [None] * len(rows)))
            res.series.append(linked(Series(key=f"ladderShortfall:{ch}", label="Shortfall from the gain",
                                            view=SHORTFALL_GRAPH[0], x=[r[0] for r in rows], y=[r[2] for r in rows],
                                            x_unit="dBFS", y_unit=SHORTFALL_GRAPH[1], channel=ch),
                                     [None] * len(rows)))
    if control == "At maximum" and overall is not None and overall < -_L_TOP_SLACK_DB:
        # kept apart too ("l1Words"), so the sentence goes with L1 where L1 is later shown as a dash [design 8.4]
        rule["l1Words"] = _W.minus(
            f" At maximum the control drives the output to L1 at {'under ' if overall_under else ''}"
            f"{_W.db(overall, 'dBFS')}: 9.3 item 5 brings it down "
            f"to the highest setting that does not reach {_W.num(VOLUME_BACKOFF_THDN_PCT, '%')} THD+N or "
            f"{_W.db(_T.L1_SHORTFALL_DB)} of compression (as the 1998 edition had it).")
        rule["words"] += rule["l1Words"]
    # the run's record [design 11.1] under what this procedure found: its own L1 and L2, not the ones it was given
    used = {n: p for _, n, p in ladder}
    if inp.has("t20"):
        used["t20"] = inp.part("t20")             # the gain's part [design 9.1]
    res.record = {**_record(ctx, used), **res.record}
    l1_words = (_W.bound("<", overall, "dBFS") if overall_under else _W.db(overall, "dBFS")) if overall is not None \
        else ""
    res.summary = (_W.minus(f"L1 {l1_words}") if overall is not None else
                   f"L1: {withheld}" if withheld else "L1 not found") + (
        _W.minus(f", L2 {_W.num(res.record['l2V'], 'V')}.") if res.record.get("l2V") is not None else
        ", L2 not known: L1 lies under the ladder's lowest step." if overall_under else ".") + " " + rule["words"]
    return _emphasis_marked(res, inp.settings)



def _l2_readings(v: float, ch: str, l1: float, deps: Sequence[str], extra: str = "",
                 basis: Sequence[str] = ()) -> List[Reading]:
    base = [_W.minus(f"the output at L1 ({_W.db(l1, 'dBFS')}), read through the low-pass (9.1)"), "detector RMS"]
    if extra:
        base.append(extra)
    base += list(basis)
    out = []
    for key, value, unit, ref in (("l2V", v, "V", "volts RMS"), ("l2Dbv", _db20(v), "dBV", "dB re 1 V"),
                                  ("l2Dbu", _db20(v / DBU_REF_V), "dBu", "dB re 0.7746 V")):
        out.append(_finish(Reading(key=key, label="Maximum output level (L2)", value=value, unit=unit, channel=ch,
                                   notes=tuple(base + [ref])), "6.2.6", [d for d in deps if "6.2.1" not in d]))
    return out


def _volume_rule(ctx: _Ctx, control: str) -> Dict[str, Any]:
    """[design 9.3, Decision 12] as words for the record: how the DAC's volume control was set, and the departure
    from the minimum setting of [AES17 6.2.1] as a reading of the standard [design 9.3 item 4]."""
    setting = str(ctx.dac.get("volume", "") or "").strip()
    if control == "Fixed (line) mode":
        words = "Measured in the DAC's fixed-level (line) mode (9.3 item 1)."
    elif control == "At maximum":
        words = ("Measured with the volume control at maximum (9.3 item 2)"
                 + (f", set to {setting}" if setting else "") + ". AES17 6.2.1 puts a gain control at its minimum "
                 "operational setting for L1: this departs from it, a reading of the standard (9.3 item 4).")
    else:
        words = "No volume control."
    return {"control": control, "setting": setting, "words": words,
            "departure": control == "At maximum"}


# ---------------------------------------------------------------------------------------------------------------------
# The record [design 11.1] and summaries
# ---------------------------------------------------------------------------------------------------------------------

def _record(ctx: _Ctx, parts: Dict[str, _M.Part]) -> Dict[str, Any]:
    rec: Dict[str, Any] = {"band": {"loHz": LOW_HZ, "hiHz": ctx.edge_set}, "detector": "RMS",
                           "notch": _F.Notch(REF_HZ, ctx.q).describe(), "guardHz": _T.GUARD_HZ,
                           "l1Dbfs": ctx.l1, "l2V": ctx.l2, "control": ctx.dac.get("control") or "No volume control",
                           "supply": ctx.dac.get("supply") or "", "aes17Notes": list(AES17_NOTES)}
    rec["parts"] = {n: {"range": int(p.capture.input_range), "captureRate": int(p.capture.fs),
                        "rate": int(p.spec.rate), "bits": int(p.spec.bits), "dither": p.spec.dither,
                        "seed": int(p.spec.seed), "digest": p.capture.digest,
                        "periods": int(p.grid.periods) if p.grid else None,
                        "gridFs": int(p.grid.fs) if p.grid else None,
                        **_level_entry(ctx, p)} for n, p in parts.items()}
    return rec


def _level_entry(ctx: _Ctx, p: _M.Part) -> Dict[str, Any]:
    """[design 11.1]: a part's test level (dBFS, None for digital zero), its level re L1 and what that is relative
    to."""
    lvl = p.spec.level
    rel, _ = ctx.re_l1(p)
    return {"levelDbfs": None if lvl is None else float(lvl), "levelRe": rel,
            "levelReWhat": ("L1" if ctx.l1 is not None else "0 dBFS (L1 not known)") if lvl is not None else None}


def _summary(what: str, res: Result, key: str) -> str:
    bits = []
    for ch in CHANNELS:
        r = res.reading(key, ch)
        if r is not None and r.channel == ch:
            bits.append(f"{r.words()} ({ch})")
    if not bits:
        r = res.reading(key)
        if r is not None:
            bits.append(r.words())
    return f"{what} " + ", ".join(bits) + "." if bits else f"{what}: no reading."
