"""Characterising the analyzer for DAC work [design 7.6, 7.5]: a guided procedure, run once and on demand, that
reads the figures section 7 of the design leans on [design 7], and keeps them beside the unit's baseline.

The procedure is the program's own [design 7.6]: no publication describes characterising an analyzer this way. The
tests it borrows are cited where they are used: [AES17 6.3.6] for the modulation distortion pair, [AES17 6.5.1] for
the power-line bands, [AES17 5.2.4] for the bound on the inputs' phase difference, [Dunn AN-5 p. 22-23, eqs. 7, 8]
for turning a skirt into time. The analyzer's ranges and rates are the maker's [QA403 sheet, Dynamic Range,
Sample Rates, Input Full Scale].

What it reads, with nothing beyond the loopback cables and shorting caps (and, for the polarity, a dry cell):

- the noise of each input range at each capture rate, 20 Hz to 20 kHz per channel [AES17 3.4, 4.3], with the inputs
  shorted [design 7.6; for a DAC the analyzer's own noise is the input's alone, without the generator's: design 12.1,
  7.5]; and from the same records, with no capture of their own, the analyzer's own power-line figure in the five
  bands of [AES17 6.5.1] at 50 and at 60 Hz, and its own noise above the band to the capture's reach, so that a DAC's
  power-line products and its out-of-band noise [AES17 6.4.3] can be judged by the three-times rule [AES17 5.2.11]
  (figures the table of [design 7.6] does not list: the program's own addition); and, from the same
  records again, the noise correlated between the two inputs, and in which polarity (app.xcorr.shared_noise: what
  cross-correlation averaging cannot remove);
- in loopback, the input's harmonics of the 997 Hz tone to the band's edge (2 to 20) by range and by distance under
  the range, with the analyzer's generator held 8 to 18 dB under its output range's full scale, where it is cleanest
  [design 2.2, 7.6];
- the second harmonic at 20, 50, 100 and 200 Hz, and the baseline of the modulation distortion test, 41 Hz with
  7993 Hz [AES17 6.3.6; design 2.2, 7.6];
- the step between adjacent ranges from one tone read on both [design 7.2 item 7];
- the close-in bound from a 20 kHz tone's skirt, in seconds per root hertz against offset [design 7.5];
- the wait after a change into each capture rate, from an 87 s record read block by block [design 7.4, 7.6; optional
  and off by default: it takes minutes];
- the analyzer's own difference between its inputs, from a cable swap [design 7.5], and the inputs' absolute polarity
  from a dry cell seen through the AC coupling [design 7.5; optional, answered yes or no].

run() is a job body: it asks the person at the bench through ctx.pause and measures with ctx.qa (the driver). The
analyzer's capture rate is changed inside the job only through ctx.set_rate(rate) when the controller provides it;
without it only the rate in force is read, and the figures say which rates are missing. The readings go through
dac.capture.characterisation_from, the one place their arithmetic lives. keep() and kept() store and read the figures
beside the unit's baseline records (app.baseline), keyed as those are [design 12.1].

Every figure here is a property of the unit that measured it: nothing is fitted to one analyzer [design 0, rule 1].
"""
from __future__ import annotations

import copy
import math
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import capture as _C
from dac import grid as _G
from dac import spectra as _S
from dac import text as _W
from dac import thresholds as _T
from dac.meas import aes17 as _A17
from dac.meas import aes17more as _A17M
from qa403 import analyzer as _QA
from qa403 import protocol as _P
from qa403 import signals as _SIG
from qa403.acquisitions import acquiring, counted, replaced

from . import baseline as BL
from . import engine as E
from . import lost as LO
from . import settings as ST
from . import xcorr as XC

# --- What is read, and how (each with its section of the design) ------------------------------------------------

# [design 7.6, 2.2]: the capture rates the noise is read at, the analyzer's three [QA403 sheet, Sample Rates]; 384 kHz
# is read by its own check (app.check384) [design 12.8, Decision 11].
CHAR_RATES = (48000, 96000, 192000)
CAPTURE_384_RATE = _P.CAPTURE_RATE
# [design 7.6; AES17 3.4, 4.3]: the band the noise figures are read in, the same object the analysis reads them against.
NOISE_BAND_HZ = _A17.CHAR_BAND
# [design 2.2, 7.6]: the distances under a range the loopback harmonics are read at, and the harmonics kept; the
# program's own choice of points. The first is the closest a DAC's tone sits under the range it is read on, its peak
# RANGE_SPARE_DB under a clip point RANGE_CLIP_ABOVE_NAME_DB over the range's name [design 7.2 item 1]: half a decibel,
# so such a tone is judged against a point read there, not one held from a quieter tone (dac.capture._by_under). Like
# every point it is played only where the generator stays clean and the ceiling in force allows it.
HARMONIC_UNDERS_DB = (_T.RANGE_SPARE_DB - _T.RANGE_CLIP_ABOVE_NAME_DB, 2.0, 8.0, 14.0, 20.0, 26.0, 32.0)
# ... and on the lowest range further under (26 to 38 dB under, the input's term rises again [design 2.2]; only there
# may a tone sit further than 20 dB under [design 7.2 item 1]), so a DAC's low-level tone has a loopback figure beside
# it.
HARMONIC_UNDERS_LOWEST_DB = (38.0, 44.0, 50.0, 56.0)
# [design 2.2]: the input's harmonics were read at 1 kHz; the DAC's tones are at 997 Hz [AES17 3.12.1, 6.2.1], so these
# are too.
HARMONIC_TONE_HZ = _G.AES17_REF_HZ
# ... every harmonic of it in the band the figures are read in (2 to 20 at 997 Hz to 20 kHz): a THD+N holds every
# harmonic of the analyzer's own in the band, beyond the tenth too [AES17 5.2.11, Table 2; design 2.2, 7.6]
HARMONICS = tuple(range(2, int(NOISE_BAND_HZ[1] // HARMONIC_TONE_HZ) + 1))
# [design 7.6, 2.2]: the generator is held this far under its output range's full scale, where it is cleanest (a
# finding of the loopback sessions, not of a publication).
GEN_UNDER_MIN_DB = 8.0
GEN_UNDER_MAX_DB = 18.0
# [design 7.2 item 8, 2.2]: the low-frequency second harmonic, at these frequencies and distances under the range (it
# falls about 9 dB for each 10 dB less level, so two distances give its slope). The first distance is the grid's first,
# half a decibel, the closest a DAC's tone sits under its range [design 7.2 item 1], so a low tone there (the -1 dB
# tone of [AES17 6.3.2]) is judged against a point read there, not one held from a quieter tone; played, like every
# point, only where the generator stays clean and the ceiling in force allows it.
LOW_FREQS_HZ = (20.0, 50.0, 100.0, 200.0)
LOW_FREQ_UNDERS_DB = (HARMONIC_UNDERS_DB[0], 2.0, 12.0)
# [design 7.6, 2.2]: the modulation distortion pair of [AES17 6.3.6] in loopback, 41 Hz and 7993 Hz, the low tone four
# times the high one in amplitude; sidebands kept at these multiples of the low tone either side of the high one (the
# standard reads the first pair only; 41 and 82 Hz were read in [design 2.2], and the third is the program's own
# addition).
IMD_LOW_HZ = 41.0
IMD_HIGH_HZ = 7993.0
IMD_RATIO = 4.0
IMD_SIDEBANDS = (1, 2, 3)
IMD_UNDERS_DB = (2.0, 8.0, 14.0, 20.0)
# [design 7.2 item 7]: the step between adjacent ranges, from one tone this far under the lower range (or as high as the
# generator plays, GEN_TOP_SPARE_DB under its highest output range's largest tone).
RANGE_STEP_UNDER_DB = 6.0
GEN_TOP_SPARE_DB = 1.0
# The output ceiling (the program's safety rule): no tone passes the level the controller armed the outputs to, the
# project's ceiling (0 dBV unless the project raises it, and a raised one is part of the hookup confirmed). A tone a
# step would play above it is not played: that point reads as a dash, and the notes and "aboveCeiling" say which
# ceiling would let it play. CEILING_EPS_DB: a tone this close over it is at it (a figure's rounding, not a level).
CEILING_EPS_DB = 1e-9
# [design 7.3]: the two ranges are read in turn, A, B, A, B (a reading repeats to 0.02 dB over half a minute, 0.1 dB
# over minutes, as the loopback sessions found)
RANGE_STEP_ORDER = ("lo", "hi", "lo", "hi")
# [design 7.2 item 1, 7.6]: each range's clip point, found per input with a rising 997 Hz tone in loopback: where the
# analyzer's own overload flag comes on, searched from CLIP_SEARCH_BELOW_DB under the range's name to CLIP_SEARCH_ABOVE_DB
# over it (as far as the generator plays), halving the step to CLIP_RESOLUTION_DB. The search is the program's own;
# the three figures are its starting values.
CLIP_SEARCH_BELOW_DB = 1.5
CLIP_SEARCH_ABOVE_DB = 3.0
CLIP_RESOLUTION_DB = 0.05
CLIP_TRIES_DOWN = 3             # a range that clips at its lower bound is tried this many times 3 dB lower
# [design 7.5, 7.6]: the close-in bound, from a 20 kHz tone's skirt at these offsets (bench check [design 15.2 B6] reads
# the same tone from a DAC); the offsets are the program's own choice.
CLOSE_IN_TONE_HZ = 20000.0
CLOSE_IN_UNDER_DB = 2.0
CLOSE_IN_OFFSETS_HZ = (10.0, 20.0, 50.0, 100.0, 200.0, 500.0, 1000.0)
CLOSE_IN_BIN_HZ = 2.5           # the skirt's bins are at most this wide, so 10 Hz stands clear of Hann's main lobe
CLOSE_IN_SPAN = 0.15            # each offset is read over the bins within this share of it, either side of the tone
CLOSE_IN_GUARD_BINS = 3         # ... never nearer the tone than this (Hann's first zero: 2 bins [Heinzel 2002, C.4])
CLOSE_IN_BLOCKS = 5             # Hann blocks, half overlapped, power averaged [Heinzel 2002, C.4, 10]
# [design 7.5]: the cable swap reads the inputs' difference at 997 Hz and 20 kHz, where [AES17 5.2.4] bounds a phase
# meter's error (±1° at 1 kHz, ±5° at 20 kHz).
SWAP_FREQS_HZ = (_G.AES17_REF_HZ, 20000.0)
SWAP_UNDER_DB = 8.0
# [design 7.4, 7.6]: the wait after a change into a rate, from an 87 s record straight after it, read block by block.
RATE_WAIT_S = 87.0
RATE_WAIT_UNDER_DB = 2.0
RATE_WAIT_TAIL_SHARE = 0.25     # a last step inside this last share of the record: the record can't show it settled
_clock = time.monotonic         # the clock the driver stamps a rate change with (rate_changed_at)
# [design 7.5]: the polarity check, a 1.5 V dry cell on IN+: the range that holds a fresh cell with room, the record that
# catches the person's touch, and the least step that counts as the cell (well under a cell, well over the noise).
# The check and its figures are the program's own.
POLARITY_RANGE_DBV = 12
POLARITY_RECORD_S = 4.0
POLARITY_MIN_V = 0.2
# Records: tones are bin-centred for blocks of at least TONE_BLOCK_S (bins under 3.4 Hz, so 20 Hz is clear of DC) and
# TONE_BLOCKS of them are averaged as vectors (lines only: noise is never read from a vector average [design 7.3;
# Dunn AN-5 p. 80]).
TONE_BLOCK_S = 0.3
TONE_BLOCKS = 4
NOISE_BLOCK_S = 0.17            # noise: Hann blocks of about this length, half overlapped, power averaged [design 7.3;
                                # Heinzel 2002, 10]
NOISE_ACQUISITION_S = 1.4              # ... over a record of this length (the program's reading, dac.acquisitionS's default)
# [AES17 6.5.1]: the analyzer's own power-line figure, read from each shorted-input record for every mains frequency
# (the project's may change after the characterisation), in the bands aes17more.power_line reads: the first
# POWER_LINE_ORDERS multiples, each POWER_LINE_BAND_SHARE of the mains frequency wide (the standard's widest
# frequency-domain band), with bins at least BAND_MIN_BINS to a band (Hann blocks, half overlapped, power averaged, as
# the noise is). Kept for the three-times rule [AES17 5.2.11]: the program's own addition to [design 7.6].
MAINS_HZ = _T.MAINS_HZ

CHANNELS = _C.CHANNELS
PROMPT = "characterise"         # the measurement name a prompt carries (ctx.pause's info)

# The guided steps: key, what the person does at the bench (`do`: each thing on its own line, in the order it is
# done), what is read next (`reads`), what the inputs need, and whether a run does it unless asked not to. `ask` is the
# same as one sentence (the API's and the log's words). A step that needs a choice says so (`choices`: {id, label},
# buttons named for what they do; a plain Continue is never taken as an answer).
STEPS: List[Dict[str, Any]] = [
    {"key": "shorted", "needs": "shorted", "default": True,
     "head": "short all four inputs", "done": "Done: inputs shorted",
     "do": ["Take whatever is on the inputs off them: cables or caps.",
            "Fit shorting caps: IN L+, IN R+, IN L−, IN R−.",
            "Leave the outputs unconnected."],
     "reads": "The noise of every input range is read next, at each capture rate."},
    {"key": "loopback", "needs": "loopback", "default": True,
     "head": "connect the loopback, unbalanced", "done": "Done: loopback connected",
     "do": ["Take the shorting caps off IN L+ and IN R+.",
            "Connect OUT L+ to IN L+ with an unbalanced loopback cable.",
            "Connect OUT R+ to IN R+ with the other.",
            "Leave the shorting caps on IN L− and IN R−."],
     "reads": "The analyzer's own harmonics, its low frequencies, its modulation distortion, its range steps and its "
              "close-in skirt are read next."},
    {"key": "rate-wait", "needs": "loopback", "default": False,
     "head": "leave the loopback as it is",
     "do": ["Leave the loopback cables as they are."],
     "reads": "The analyzer changes its sample rate and records for 87 seconds straight after each change, to time how "
              "long its readings take to come right: a few minutes in all."},
    {"key": "swap", "needs": "loopback", "default": True,
     "head": "swap the cables at the inputs, left for right", "done": "Done: cables swapped",
     "do": ["Take both loopback cables off the inputs.",
            "Connect OUT L+ to IN R+.",
            "Connect OUT R+ to IN L+.",
            "Leave the shorting caps on IN L− and IN R−."],
     "reads": "The analyzer's own difference between its inputs is read from the two ways round."},
    {"key": "polarity", "needs": "cell", "default": True,
     "head": "the inputs' polarity, with a 1.5 V cell, or skip it",
     "do": ["Take the loopback cables and the shorting caps off the inputs.", "Have a 1.5 V dry cell to hand."],
     "reads": "The inputs' absolute polarity, checked once with the cell. It can be left for another time.",
     "choices": [{"id": "check", "label": "Check polarity now"}, {"id": "skip", "label": "Skip it"}]},
]
for _st in STEPS:
    _st["ask"] = " ".join(list(_st.get("caution") or []) + _st["do"]) + " " + _st["reads"]
STEP_KEYS = tuple(s["key"] for s in STEPS)
# What a step takes off before it connects, from the bench the steps run before it left (bench_do): nothing known
# (None: the first step, or one whose steps before it ran none), the shorted inputs, the unbalanced loopback straight
# or swapped, the balanced loopback.
TAKE_OFF = {None: "Take whatever is on the inputs off them: cables or caps.",
            "shorted": "Take the four shorting caps off the inputs.",
            "loopback": "Take the loopback cables and the shorting caps off the inputs.",
            "swap": "Take the loopback cables and the shorting caps off the inputs.",
            "balanced": "Take the four loopback cables off the inputs.",
            "swap-balanced": "Take the four loopback cables off the inputs."}


def bench_do(key: str, before: Optional[str], wiring: str = "unbalanced") -> List[str]:
    """What a step asks to be done at the bench, from the bench as the steps run before it left it (`before`: a key
    of TAKE_OFF), so that nothing is said to be left or taken off that no step put there: the step's own list where
    the plan ran the step before it as the guided order has it. wiring: the inputs the procedure is for; "balanced"
    asks for the balanced loopback and the balanced swap (BALANCED_PROMPT) where the unbalanced procedure asks for its
    own, and a balanced prompt's own id may be given as the key."""
    if wiring == "balanced" and key in BALANCED_PROMPT:
        key = BALANCED_PROMPT[key]
    if key == "loopback-balanced":
        return [TAKE_OFF.get(before, TAKE_OFF[None])] + BALANCED_DO[1:]
    if key == "rate-wait-balanced":
        return list(_step_of("rate-wait")["do"])
    if key == "swap-balanced":
        return [TAKE_OFF.get(before, TAKE_OFF[None])] + list(BALANCED_SWAP_DO)
    st = _step_of(key) if key in STEP_KEYS else None
    if key == "loopback":
        if before == "shorted":
            return list(st["do"])
        return [TAKE_OFF[None] if before is None else TAKE_OFF.get(before, TAKE_OFF[None]),
                "Connect OUT L+ to IN L+ with an unbalanced loopback cable.", "Connect OUT R+ to IN R+ with the other.",
                "Fit shorting caps on IN L− and IN R−."]
    if key == "polarity":
        return [TAKE_OFF.get(before, TAKE_OFF[None]), "Have a 1.5 V dry cell to hand."]
    if key == "baseline-balanced":
        return [TAKE_OFF.get(before, TAKE_OFF[None])] + BALANCED_DO[1:]
    return list(st["do"]) if st else []


# The baseline for analogue readings (the Analyzer baseline sequence's readings), read in the same job where the bench is in its
# loopback: what its prompt says is read next, and the balanced loopback's cabling (after the swap).
BASELINE_READS = ("The analyzer's baseline for analogue readings is read next: its noise, distortion, response, low "
                  "corner and crosstalk, as in the Analyzer baseline sequence.")
BALANCED_DO = ["Take the loopback cables and the shorting caps off the inputs.",
               "Connect OUT L+ to IN L+ and OUT L− to IN L−.",
               "Connect OUT R+ to IN R+ and OUT R− to IN R−."]
BALANCED_HEAD = "connect the loopback balanced, four connections"
BALANCED_DONE = "Done: connected balanced"
# The procedure for balanced inputs (0.51.0): the same steps, read by the same method, on the balanced loopback (the
# four connections above) and with the same swap, both legs of each input swapped. The shorted inputs and the polarity
# are the unbalanced procedure's own steps: the analyzer reads IN+ less IN− either way, and the cell goes on IN+. Each
# prompt whose cabling differs has an id of its own (BALANCED_PROMPT), so it is drawn, wired in demo mode and armed for
# as what it is; its words where they differ from the unbalanced step's (BALANCED_STEPS: head, Done, what to do in the
# guided order).
BALANCED_SWAP_DO = ["Connect OUT L+ to IN R+ and OUT L− to IN R−.", "Connect OUT R+ to IN L+ and OUT R− to IN L−."]
BALANCED_PROMPT = {"loopback": "loopback-balanced", "rate-wait": "rate-wait-balanced", "swap": "swap-balanced"}
BALANCED_STEPS = {"loopback": {"head": BALANCED_HEAD, "done": BALANCED_DONE,
                               "do": [TAKE_OFF["shorted"]] + BALANCED_DO[1:]},
                  "swap": {"do": [TAKE_OFF["balanced"]] + BALANCED_SWAP_DO},
                  "polarity": {"do": [TAKE_OFF["swap-balanced"], "Have a 1.5 V dry cell to hand."]}}
# what the loopback prompt reads next where the loopback's own readings aren't asked for, as the plan has it
LOOPBACK_READS = {"swap": "The straight reading for the swap: each input's level and phase as the cables now are.",
                  "rate-wait": "The waits after a rate change, read next on this loopback."}
# The prompts after which the analyzer's outputs play (the loopback's tones, the rate waits' tone, the swap's): the
# controller arms the outputs after these only. The shorted inputs' noise and the polarity check play nothing, so they
# are read with the outputs disarmed (docs/api.md: armed only while something is allowed to play; the program's own).
TONE_PROMPTS = ("loopback", "rate-wait", "swap") + tuple(BALANCED_PROMPT.values())
# the bench as each prompt leaves it (bench_do's `before` for the next)
BENCH_AFTER = {"shorted": "shorted", "loopback": "loopback", "swap": "swap", "baseline": "loopback",
               "baseline-balanced": "balanced", "polarity": None, "loopback-balanced": "balanced",
               "swap-balanced": "swap-balanced"}


def steps_for(wiring: str = "unbalanced") -> List[Dict[str, Any]]:
    """The guided steps as the procedure for `wiring` asks for them (STEPS, with BALANCED_STEPS' words for balanced
    inputs), each with its `ask` and the id its prompt carries (`prompt`)."""
    out = []
    for st in STEPS:
        s = dict(st, **(BALANCED_STEPS.get(st["key"], {}) if wiring == "balanced" else {}))
        s["do"] = list(s["do"])
        s["ask"] = " ".join(list(s.get("caution") or []) + s["do"]) + " " + s["reads"]
        s["prompt"] = BALANCED_PROMPT.get(st["key"], st["key"]) if wiring == "balanced" else st["key"]
        out.append(s)
    return out

# The figures (Characterisation JSON keys) each step makes: kept from an earlier record when a run leaves the step out.
STEP_FIGURES = {"shorted": ("noiseDbv", "mainsDbv", "highNoiseDbv", "sharedNoise"),
                "loopback": ("harmonics", "harmonicsGenerator", "lowFreq", "imdBaseline", "rangeStepsDb",
                             "rangeStepRepeatDb", "closeInSRtHz", "clipDbv", "clipByInputDbv", "loopbackTolDb"),
                "rate-wait": ("waitsS", "rateWaits"),
                "swap": ("channelDiff",),
                "polarity": ("polarityKnown", "polarity")}
# Figures merged key by key with an earlier record (a run at one rate leaves the other rates' figures as they were).
MERGED_BY_KEY = ("noiseDbv", "mainsDbv", "highNoiseDbv", "sharedNoise", "waitsS", "rateWaits")
# The figures that belong to a capture rate (keyed by it): keep() writes them into each rate's record they cover.
RATE_FIGURES = {"shorted": "noiseDbv", "rate-wait": "waitsS"}
# Each part as the ending and the readout name it.
PART_NAMES = {"shorted": "the shorted inputs' noise", "loopback": "the loopback", "rate-wait": "the waits after a rate "
              "change", "swap": "the swap", "polarity": "the polarity"}
# Which step a point left out above the level played to belongs to (its "step" as _left_out names it).
ABOVE_STEP = {"harmonics": "loopback", "lowFreq": "loopback", "imd": "loopback", "rangeSteps": "loopback",
              "closeIn": "loopback", "clip": "loopback", "swap": "swap", "rateWait": "rate-wait"}
# The steps a characterisation must hold, each part of its own, for DAC readings to be judged against it all.
REQUIRED_STEPS = ("shorted", "loopback", "swap")


# --- Small helpers ------------------------------------------------------------------------------------------------

def _pow2_at_least(frames: float) -> int:
    return 1 << max(11, int(math.ceil(math.log2(max(2.0, frames)))))


def _chunks(frames: float) -> int:
    """frames rounded up to the driver's 2048-frame chunks."""
    c = _P.CHUNK_FRAMES
    return max(c, int(math.ceil(frames / c)) * c)


def _db20(v: float) -> Optional[float]:
    return 20.0 * math.log10(v) if v > 0 else None


def _rates() -> Tuple[int, ...]:
    """The rates the characterisation reads: the three that play. 384 kHz has a check of its own (app.check384), which
    makes it available; what the characterisation measures at 48, 96 and 192 kHz is not changed by it."""
    return CHAR_RATES


def _stop(ctx) -> None:
    stop = getattr(ctx, "should_stop", None)
    if stop is not None and stop():
        raise E.Cancelled("cancelled")


def _pause(ctx, step: str, text: str, **info) -> Optional[str]:
    """Ask the person and wait for them; what they answered (the id of the choice made, where the prompt offers
    choices), None with no answer, or no one to ask."""
    pause = getattr(ctx, "pause", None)
    if pause is None:
        return None
    return pause(text, dict(info, measurement=PROMPT, step=step))


def _ask(ctx, key: str, reads: Optional[str] = None, wiring: str = "unbalanced",
         found: Optional[str] = None) -> Optional[str]:
    """A guided step's own prompt: its words, its list of things to do (bench_do: from the bench the steps run before
    it left, ctx.char_bench), what is read next (`reads`, where the plan reads something else next than the step's
    own), what to know first, and its choices. Its one line (the API's and the log's) is the same words in order.
    wiring "balanced": the balanced procedure's own prompt where its cabling differs (BALANCED_PROMPT's id, its words).
    found: what the cabling check found wrong (_cabling_check), said first when the prompt returns for it."""
    st = _step_of(key)
    own = BALANCED_STEPS.get(key, {}) if wiring == "balanced" else {}
    pid = BALANCED_PROMPT.get(key, key) if wiring == "balanced" else key
    do = bench_do(key, getattr(ctx, "char_bench", None), wiring)
    extra = {"head": own.get("head", st["head"]), "steps": do, "reads": reads or st["reads"]}
    if st.get("caution") or found:
        extra["caution"] = ([found] if found else []) + list(st.get("caution") or [])
    if own.get("done", st.get("done")):
        extra["continueLabel"] = own.get("done", st.get("done"))
    if st.get("choices"):
        extra["choices"] = [dict(c) for c in st["choices"]]
    text = " ".join(([found] if found else []) + list(st.get("caution") or []) + do + [reads or st["reads"]])
    if pid in BENCH_AFTER:
        try:
            ctx.char_bench = BENCH_AFTER[pid]
        except AttributeError:
            pass
    return _pause(ctx, pid, text, **extra)


def _step_of(key: str) -> Dict[str, Any]:
    return next(s for s in STEPS if s["key"] == key)


def _selected(steps) -> List[str]:
    if steps is None:
        return [s["key"] for s in STEPS if s["default"]]
    keys = []
    for s in steps:
        k = s.get("key") if isinstance(s, dict) else s
        if k not in STEP_KEYS:
            raise ValueError(f"a characterisation step is one of {', '.join(STEP_KEYS)}, not {k!r}")
        if k not in keys:
            keys.append(k)
    return [k for k in STEP_KEYS if k in keys]


class _Job:
    """One run's state: the context, the readings as characterisation_from takes them, and the notes."""

    def __init__(self, ctx, keys: List[str], parent: Optional["_Job"] = None):
        self.ctx = ctx
        self.keys = keys
        # a rate's own job (its loopback, its swap) beside the run's (the shorted inputs, the waits, the polarity): its
        # progress is counted on the run's
        self.parent = parent
        self.readings: Dict[str, Any] = {"noise": [], "harmonics": [], "lowFreq": [], "imdBaseline": [],
                                         "rangeSteps": [], "closeIn": [], "waits": [], "clip": [], "mains": [],
                                         "highNoise": []}
        # figures kept beside the Characterisation's own (it has no field for them): the range steps' repeatability,
        # each rate's last step, each input's own clip point
        # (and the noise correlated between the two inputs, from the shorted inputs)
        self.extra: Dict[str, Dict[str, Any]] = {"rangeStepRepeatDb": {}, "rateWaits": {}, "clipByInputDbv": {},
                                                 "sharedNoise": {}}
        self.notes: List[str] = []
        self.above: List[Dict[str, Any]] = []      # points left out because their tone would pass the ceiling
        self.gen_left: List[Dict[str, Any]] = []   # points the generator's own limit kept from being read: {what, where}
        # points that failed to read, with why (an input overloaded): {step, what, where, why}; each part keeps its own
        self.failures: List[Dict[str, Any]] = []
        self.done: List[str] = []
        self.cur: Optional[str] = None             # the step being read now: its notes are its own (a part kept alone)
        self.step_notes: Dict[str, List[str]] = {}
        self.started: Dict[str, float] = {}        # when each step began (its prompt), and how long it took, seconds
        self.seconds: Dict[str, float] = {}
        self.made: Dict[str, str] = {}             # when each step was finished
        self.k = 0
        self.n = 1
        self.read_rates: List[int] = []
        self.ceiling: Optional[float] = None       # the level the outputs were armed to for the tones (ceilingDbv)
        self.set_rate: Optional[Callable[[int], Any]] = getattr(ctx, "set_rate", None)
        self.tally: Optional[Dict[str, Any]] = None      # what the run's records lost, and how much of it is noted
        self.noted: List[Any] = []                       # (the records whose losses a note has said)

    @property
    def qa(self):
        return self.ctx.qa        # read each time: setting the rate may give the job another driver object

    def lost(self) -> None:
        """What the records read since it was last asked may have lost (qa403.acquisitions), as a note of this step."""
        top = self.parent or self
        words = LO.note(top.tally, top.noted) if top.tally is not None else None
        if words:
            self.note(words)

    def progress(self, msg: str) -> None:
        self.lost()
        if self.parent is not None:
            self.parent.progress(msg)
            return
        self.k += 1
        progress = getattr(self.ctx, "progress", None)
        if progress is not None:
            progress(min(self.k, self.n), max(self.n, self.k), msg)
        _stop(self.ctx)

    def note(self, text: str) -> None:
        t = _W.minus(text)
        if t not in self.notes:
            self.notes.append(t)
        mine = self.step_notes.setdefault(self.cur or "_", [])
        if t not in mine:
            mine.append(t)

    def failed(self, what: str, where: str, why: str = "overloaded") -> None:
        """A point that failed to read (not one left out, not one not asked for): its own row in "Not read, and why"."""
        self.failures.append({"step": self.cur or "_", "what": what, "where": where, "why": why})

    def begin(self, step: str) -> None:
        """The step now read: its notes are kept with it, its time counted from here (its prompt), less the waits after
        a change of rate the controller makes meanwhile (ctx.char_waited), which the sheet counts on their own."""
        self.cur = step
        self.started.setdefault(step, time.monotonic())
        self.__dict__.setdefault("waited0", {}).setdefault(step, float(getattr(self.ctx, "char_waited", 0.0) or 0.0))

    def finish(self, step: str) -> None:
        """A step read through: kept as a part of its own, with when and how long (again as more of it is read: each
        rate's noise and wait is saved as it is read)."""
        self.lost()
        if step not in self.done:
            self.done.append(step)
        self.made[step] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        waited = float(getattr(self.ctx, "char_waited", 0.0) or 0.0) - (self.__dict__.get("waited0") or {}).get(step, 0.0)
        self.seconds[step] = round(max(0.0, time.monotonic() - self.started.get(step, time.monotonic()) - waited)
                                   + (self.__dict__.get("extra_s") or {}).get(step, 0.0), 1)

    def to_rate(self, rate: int) -> bool:
        """Set the analyzer's capture rate; False (with a note) when it can't be done inside the job."""
        if self.qa.sample_rate == rate:
            return True
        if self.set_rate is None:
            return False
        try:
            self.set_rate(int(rate))
        except E.Cancelled:
            raise
        except Exception as e:          # the controller refused it (384 kHz switched off, a rate the unit won't take)
            if not getattr(self.qa, "connected", True):
                raise                   # the analyzer gone on the way (its reopen failed): nothing more can be read
            self.note(f"The capture rate couldn't be set to {_W.num(rate / 1000, 'kHz')}: {e}")
            return False
        return self.qa.sample_rate == rate


# --- Reading records -----------------------------------------------------------------------------------------------

def _gen_range(tone_peak_dbv: float, out_scale: float) -> Optional[Tuple[int, float]]:
    """The output range to play a tone (its peak as the dBV of a sine, at the device) on: (range, how far the
    generator's converter sits under its full scale). Held GEN_UNDER_MIN_DB to GEN_UNDER_MAX_DB under [design 7.6]; a tone
    too quiet for that goes on the lowest range that keeps it at least GEN_UNDER_MIN_DB under (the distance is kept
    beside the figure); a tone too loud for it is not played (None): its figures would be the generator's."""
    leg = tone_peak_dbv + 20.0 * math.log10(out_scale)
    fits = [(r, r - leg) for r in _P.OUTPUT_RANGES_DBV if r - leg >= GEN_UNDER_MIN_DB]
    if not fits:
        return None
    inside = [f for f in fits if f[1] <= GEN_UNDER_MAX_DB]
    return (inside or fits)[0]


def _gen_top_dbv(out_scale: float) -> float:
    """The loudest tone (dBV at the device) the generator plays, with GEN_TOP_SPARE_DB to spare."""
    return (_P.OUTPUT_RANGES_DBV[-1] - _QA.OUTPUT_MARGIN_DB - GEN_TOP_SPARE_DB) - 20.0 * math.log10(out_scale)


def _gen_top_of(qa) -> float:
    """The loudest tone (dBV at the device) the procedure plays on the wiring armed: the generator's top as one
    unbalanced output plays it. A balanced pair, each leg at half the voltage, could put 6 dB more across the inputs; it
    is held to the same, so no tone at the inputs is louder than the unbalanced procedure plays it, and every point is
    read, or left unread, at the same place of the input range for the same cause (the program's own rule)."""
    return _gen_top_dbv(qa.out_scale / float(getattr(qa, "leg_scale", 1.0) or 1.0))


def ceiling_dbv(qa) -> float:
    """The most a tone may be at the device in this run, dBV: the level the controller armed the outputs to (the
    project's ceiling, never above the characterisation's own loudest tone). Unarmed, no limit is known here (the
    driver then refuses any tone)."""
    c = getattr(qa, "ceiling_dbv", None)
    return math.inf if c is None else float(c)


def _fits(job: "_Job", tone_dbv: float) -> bool:
    return float(tone_dbv) <= ceiling_dbv(job.qa) + CEILING_EPS_DB


def _top_dbv(job: "_Job") -> float:
    """The loudest tone a step may play: the generator's top (_gen_top_dbv), or the ceiling where that is lower."""
    return min(_gen_top_of(job.qa), ceiling_dbv(job.qa))


def _dbv_words(dbv: float) -> str:
    """A level as the sheet says it: "0 dBV" for zero, else signed to a tenth."""
    return "0 dBV" if abs(float(dbv)) < 1e-9 else _W.minus(f"{dbv:+.1f} dBV")


SHEET_LEVELS_DBV = (0.0, 10.0, 16.5)    # the levels the characterisation's sheet offers (Controller.CHAR_LEVELS)


def _sheet_level_words(need_dbv: float) -> str:
    """What reads a point whose tone is need_dbv: the lowest level the sheet offers at or over it, named."""
    lv = next((x for x in SHEET_LEVELS_DBV if x >= float(need_dbv) - 1e-9), SHEET_LEVELS_DBV[-1])
    return f"The level {_dbv_words(lv)}, chosen on the sheet, reads them"


# --- What each level of the sheet lets a DAC be judged on (0.54.0) -----------------------------------------------------

_COVERS: Dict[Tuple[str, float], Dict[str, Any]] = {}


def _wiring_scale(wiring: str) -> float:
    """Volts on each output leg for one volt at the inputs, on the bare loopback of `wiring` (the driver's out_scale)."""
    return 0.5 if wiring == "balanced" else 1.0


def loudest_tone_dbv(step: str, wiring: str = "unbalanced", level: Optional[float] = None) -> Optional[float]:
    """The loudest tone a step plays at the inputs, dBV, in a run at `level` (the loudest the sheet offers, left out);
    None for a step that plays nothing. The loopback alone goes as loud as the level chosen lets it: the swap (and the
    check of the cabling before it) and the wait after a change of rate play fixed tones under 0 dBV."""
    top = min(SHEET_LEVELS_DBV[-1] if level is None else float(level), _gen_top_dbv(1.0))
    if step == "loopback":
        return min(top, max(_C.RANGES_DBV) - RANGE_STEP_UNDER_DB)
    if step == "swap":
        return min(top, _C.RANGES_DBV[0] - SWAP_UNDER_DB)
    if step == "rate-wait":
        return min(top, _C.RANGES_DBV[0] - RATE_WAIT_UNDER_DB)
    return None


def level_covers(wiring: str, level: float) -> Dict[str, Any]:
    """What a characterisation for `wiring` played up to `level` lets a DAC be judged on: {judgedToDbv, judgedToV (the
    level of a DAC's test tone, RMS, up to which THD+N and harmonics are judged), clipRanges (the input ranges whose clip point is
    measured), quieterSteps ([lower, upper]: the range steps measured with a tone quieter than usual), words}.

    Worked out from the procedure's own points and by the judging's own code, so that it can't drift from either: the
    points of _harmonics and _low_freq that the generator plays cleanly and the level lets play are put in a record
    (their figures are placeholders: only where they lie matters), and the figure is the loudest tone up to which every
    tone, on the range a DAC run reads it on (dac.capture.lowest_range), finds a loopback figure measured at least as
    near the range's top (dac.capture.Characterisation.loopback, never one held from a quieter tone). A range's clip
    point counts as its name plus RANGE_CLIP_ABOVE_NAME_DB.

    It holds for a unit whose inputs clip above each range's name, which every unit seen does (docs/protocol.md: 0.37 to
    0.76 dB above): one that clips more than RANGE_CLIP_ABOVE_NAME_DB above is held to that (dac.capture.held_dbv), one that
    clips less changes range earlier, to a range with a point nearer its top too. It does not hold for a unit that clips
    at a range's name or under it. At 0 dBV the clip search's own 0 dBV tone then overloads the lowest range, a clip point is
    saved, and a tone from 1 dB under it up to the figure is read on +6 dBV, where that level played no point near
    enough. At any level, on a range that clips so far under its name that the nearest point overloads (a few tenths of a
    decibel), that point is left out, and a tone nearer the range's top than the next one is not judged."""
    if wiring not in WIRINGS:
        raise ValueError(f"a characterisation is for unbalanced or balanced inputs, not {wiring!r}")
    key = (wiring, float(level))
    if key not in _COVERS:
        _COVERS[key] = _level_covers(*key)
    return copy.deepcopy(_COVERS[key])


def _level_covers(wiring: str, level: float) -> Dict[str, Any]:
    scale, top = _wiring_scale(wiring), min(_gen_top_dbv(1.0), level)

    def plays(rng: int, under: float) -> bool:
        return _gen_range(rng - under, scale) is not None and rng - under <= level + CEILING_EPS_DB

    ranges = [r for r in _C.RANGES_DBV if not _C.is_attenuator(r)]
    ch = _C.characterisation_from({
        "harmonics": [{"range": r, "underDb": u, "channel": "L", "dbc": {str(h): -120.0 for h in HARMONICS}}
                      for r in ranges for u in _harmonic_unders(r) if plays(r, u)],
        "lowFreq": [{"range": r, "underDb": u, "freqHz": f, "L": -120.0}
                    for r in ranges for u in LOW_FREQ_UNDERS_DB for f in LOW_FREQS_HZ if plays(r, u)]})

    def judged(tone: float) -> bool:
        rng = _C.lowest_range(tone)
        for f, orders in ((HARMONIC_TONE_HZ, HARMONICS), (LOW_FREQS_HZ[0], (2,))):
            for h in orders:
                got = ch.loopback(rng, rng - tone, h, "L", f)
                if got is None or got["heldNearerTop"]:
                    return False
        return True

    step = 20                                          # (twentieths of a decibel: every point lies on a half)
    n = int((_C.RANGES_DBV[0] - 20.0) * step)          # from a tone the lowest range holds well inside its points, up
    while judged((n + 1) / step):
        n += 1
    to = n / step
    clips = [r for r in _C.RANGES_DBV if min(r + CLIP_SEARCH_ABOVE_DB, top) > r + _T.RANGE_CLIP_ABOVE_NAME_DB]
    quieter = [[lo, hi] for lo, hi in zip(_C.RANGES_DBV, _C.RANGES_DBV[1:])
               if min(lo - RANGE_STEP_UNDER_DB, _gen_top_dbv(1.0)) > top + CEILING_EPS_DB]
    out: Dict[str, Any] = {"judgedToDbv": to, "judgedToV": round(10.0 ** (to / 20.0), 4), "clipRanges": clips,
                           "quieterSteps": quieter}
    out["words"] = _covers_words(wiring, level, out)
    return out


def _volts_down(v: float) -> str:
    """Volts to a hundredth, rounded down: a limit is never said higher than it is."""
    return f"{math.floor(v * 100.0 + 1e-6) / 100.0:.2f} V"


def _covers_words(wiring: str, level: float, c: Dict[str, Any]) -> str:
    """level_covers' figure as the sheet says it: one line for the level, the voltage and nothing more. (What a
    louder tone shows instead, and what else a level measures, are in the help: covers_notes, help topic
    "characterise".)"""
    return f"DAC outputs up to {_volts_down(c['judgedToV'])} RMS."


def covers_notes(wiring: str) -> List[str]:
    """What the sheet says once under the three levels, for `wiring`: what a tone louder than a level covers shows
    instead; and the quiet tones whose harmonics no level covers (further under the lowest range than any point:
    dac.capture.Characterisation.loopback)."""
    quiet = 10.0 ** ((_C.RANGES_DBV[0] - max(_harmonic_unders(_C.RANGES_DBV[0]))) / 20.0)
    return ["Above the highest DAC output shown for a level, harmonics are shown as “not judged”, and THD+N is shown as “not "
            "judged” or “limited by the analyzer”.",
            f"Harmonics of a tone below {math.floor(quiet * 1e5 + 1e-6) / 100.0:.2f} mV RMS, such as a −90 dBFS tone from a DAC, are "
            "“not judged”, whichever level you choose on the sheet.",
            "The highest DAC outputs shown on the sheet assume equal levels on both channels. If one channel is louder, it sets "
            "the input range for both, and the quieter channel may be “not judged”."]


def cabling_words() -> List[Dict[str, Any]]:
    """What the sheet says of the check of the cabling, for the parts it belongs to: [{for, words}], the first whose
    part is ticked said. (The baseline alone is not checked: it plays nothing above 0 dBV.)"""
    tone = _dbv_words(_C.RANGES_DBV[0] - SWAP_UNDER_DB).replace(".0 dBV", " dBV")
    return [{"for": list(WIRINGS),
             "words": f"Each time you connect cables for the DAC characterisation, they are first checked with a quiet tone ({tone}). "
                      "Nothing plays above 0 dBV until the check has passed."},
            {"for": ["rate-wait"],
             "words": f"Before the settling time is measured, the cabling is checked with a quiet tone ({tone})."}]


def _ceiling_to(need_dbv: float) -> float:
    """The ceiling that lets a tone of need_dbv play: need_dbv rounded up to the setting's 0.1 dB."""
    return math.ceil(float(need_dbv) * 10.0 - 1e-6) / 10.0


def _left_out(job: "_Job", step: str, what: str, tone_dbv: float) -> None:
    job.above.append({"step": step, "what": what, "toneDbv": float(tone_dbv)})


def _note_above(job: "_Job", step: str, title: str) -> None:
    """One note for a step's points left out above the ceiling: which, and the ceiling that would let them play."""
    pts = [a for a in job.above if a["step"] == step]
    if not pts:
        return
    need = _ceiling_to(max(a["toneDbv"] for a in pts))
    # the level chosen on the characterisation's own sheet, the only way it starts
    job.note(f"{title} not read where the tone would pass the level this run played to, "
             f"{_dbv_words(ceiling_dbv(job.qa))} at the device: " + ", ".join(a["what"] for a in pts)
             + f". {_sheet_level_words(need)}.")


def _block(fs: int) -> int:
    return _pow2_at_least(fs * TONE_BLOCK_S)


def _bins(x: np.ndarray, blk: int) -> np.ndarray:
    """The complex spectrum (RMS volts per bin, rectangular) of the vector average of whole blocks of x: for lines on
    the blocks' bins only, where the rectangular window leaks nothing [Heinzel 2002, C.1; design 8.3]."""
    m = len(x) // blk
    b = np.asarray(x[:m * blk], dtype=float).reshape(m, blk).mean(axis=0)
    return np.fft.rfft(b) * (math.sqrt(2.0) / blk)


def _tone(job: _Job, rng: int, freq: float, dbv: float, *, pin: Optional[int] = None, channels: str = "LR"):
    """A bin-centred tone played and read on input range rng: (recording, block length, the tone's bin)."""
    qa = job.qa
    qa.set_input_range(rng)
    blk = _block(qa.sample_rate)
    was = qa.output_pin
    qa.output_pin = pin
    try:
        rec = qa.record(blk * TONE_BLOCKS, tone_hz=freq, tone_dbv=dbv, channels=channels, centre_n=blk)
    finally:
        qa.output_pin = was
    if rec.overloaded:
        replaced(rec)                    # (every step leaves such a record out: no figure comes of it)
    k = int(round(rec.tone_hz * blk / qa.sample_rate))
    return rec, blk, k


def _noise_dbv(x: np.ndarray, fs: int) -> Optional[float]:
    blk = min(_pow2_at_least(fs * NOISE_BLOCK_S), len(x))
    sp = _S.power_average(x, fs, blk, "hann")
    p = _S.band_power(sp, NOISE_BAND_HZ[0], NOISE_BAND_HZ[1])
    return 10.0 * math.log10(p) if p > 0 else None


def mains_bands_dbv(x: np.ndarray, fs: int, mains_hz: float) -> Optional[List[float]]:
    """The five bands of [AES17 6.5.1] read from one shorted-input record: the level in dBV in each frequency-domain
    band half the mains frequency wide at M = 1 to 5 times it, as aes17more.power_line reads a DAC's (its constants).
    None when the record is too short to give a band BAND_MIN_BINS bins."""
    width = _A17M.POWER_LINE_BAND_SHARE * float(mains_hz)
    blk = _pow2_at_least(fs * _A17M.BAND_MIN_BINS / width)
    if blk > len(x):
        return None
    sp = _S.power_average(np.asarray(x, dtype=float), fs, blk, "hann")
    out = []
    for h in range(1, _A17M.POWER_LINE_ORDERS + 1):
        p = _S.band_power(sp, h * mains_hz - width / 2.0, h * mains_hz + width / 2.0)
        if not p > 0:
            return None
        out.append(10.0 * math.log10(p))
    return out


def high_noise_dbv(x: np.ndarray, fs: int) -> Optional[List[float]]:
    """The analyzer's own noise above the audio band [AES17 6.4.3], from one shorted-input record: the level in dBV in
    each of dac.capture.high_noise_bands(fs), through the same Hann blocks as the noise in the band (_noise_dbv). None
    where a band gives nothing."""
    x = np.asarray(x, dtype=float)
    sp = _S.power_average(x, fs, min(_pow2_at_least(fs * NOISE_BLOCK_S), len(x)), "hann")
    ps = [_S.band_power(sp, lo, hi) for lo, hi in _C.high_noise_bands(fs)]
    return [10.0 * math.log10(p) for p in ps] if ps and all(p > 0 for p in ps) else None


# --- The noise correlated between the two inputs (from the shorted inputs' records) ------------------------------------

# The version that first measured it, as a record from before it is told (the window's words)
SHARED_SINCE = "0.61.0"
SHARED_NAME = "Correlated input noise"
# Why a range has no figure, in words that follow "Not measured" and its range
SHARED_WHY = {"overloaded": "an input overloaded with the inputs shorted. Check the shorting caps, then characterise again",
              "hum": "mains hum on {c} was more than 15 dB above the noise, which is too high for the noise to be measured. Check the "
                     "shorting caps, then characterise again",
              "line": "a line at {hz} on {c} was more than 15 dB above the noise, which is too high for the noise to be measured. "
                      "Switch off its source, then characterise again",
              "belowBand": "noise or drift below 20 Hz on {c} was too strong to exclude from the 20 Hz to 20 kHz band. Characterise again",
              "step": "the DC offset on {c} jumped during the recording, and part of the jump would count as noise. Characterise again",
              "unsteady": "the noise changed during the recording, for example because of a click or a burst. Characterise again",
              "short": "the recording was too short. Characterise again",
              "notFinite": "{c} returned invalid data (values that are not numbers). Characterise again",
              "gap": "{c} returned the same value many times in a row, so part of the recording is missing. Characterise again"}
SHARED_SAME_LINE_HZ = 3.0        # lines of two ranges this near each other are said as one (a bin of the blocks)


def shared_noise_of(rec: Any) -> Dict[str, Any]:
    """What the two inputs' noise has in common in one record of the shorted inputs, as "sharedNoise" holds it under
    "<range>|<rate>": app.xcorr.shared_noise's figures over the band the noise is read in, or {"notMeasured": a key of
    SHARED_WHY, "channel", and "hz" for a line's} for a record that will not do. Both inputs come in the same frames of one
    recording (qa403.protocol.deinterleave_in), so they are of one moment. A figure beside the others: it changes none."""
    if rec.overloaded:
        return {"notMeasured": "overloaded", "channel": None}
    try:
        return XC.shared_noise(rec.left, rec.right, rec.fs, *NOISE_BAND_HZ)
    except XC.NotRead as e:
        return dict({"notMeasured": e.why, "channel": e.channel}, **({"hz": round(e.hz, 2)} if e.hz else {}))


def _pct(share: float) -> str:
    """A share of noise power in per cent with one decimal, signed with the minus sign, a bound or a spread rounded up by
    the caller (_up)."""
    return _W.minus(f"{100.0 * share:.1f}")


def _signed(share: float) -> str:
    return ("+" if share > 0 else "") + _pct(share)


def _up(share: float) -> float:
    """Rounded up to the last decimal _pct shows, so that a bound holds what it bounds and a spread is never nought."""
    return max(1.0, math.ceil(1000.0 * share - 1e-9)) / 1000.0


def _dbv1(v: float, up: bool = False) -> str:
    return _W.minus(f"{math.ceil(10.0 * v - 1e-9) / 10.0 if up else v:.1f}") + " dBV"


def shared_words(f: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """One saved figure (app.xcorr.shared_figure) as the results table gives it: {"share": "+3.1 ± 0.6 %" (+: in the same
    polarity on both inputs, −: opposite) or the bound "< 1.9 %", "below": the same in dB below the inputs' noise, "15.1 dB"
    or "> 17.2 dB" (a bound rounded outward), "level": "−131.8 dBV" or "< −134.2 dBV"}."""
    if not f:
        return None
    got, dbv = f["measured"], f.get("dbv")
    size = abs(f["share"]) if got else f["under"]
    below = -10.0 * math.log10(size) if size > 0 else None
    return {"share": f"{_signed(f['share'])} ± {_pct(_up(f['shareSd']))} %" if got else f"< {_pct(_up(size))} %",
            "below": "" if below is None else f"{abs(below):.1f} dB" if got else f"> {max(0.0, math.floor(10.0 * below + 1e-9) / 10.0):.1f} dB",
            "level": "" if dbv is None else _dbv1(dbv) if got else "< " + _dbv1(dbv, up=True)}


def _line_hz(hz: float) -> str:
    return f"{hz / 1000.0:.2f} kHz" if hz >= 999.95 else f"{hz:.1f} Hz"


def _shared_why(e: Dict[str, Any]) -> str:
    c = e.get("channel")
    why = SHARED_WHY.get(e.get("notMeasured"), "the recording could not be used")
    if e.get("notMeasured") == "line" and not e.get("hz"):
        why = why.replace("a line at {hz} on {c} was", "interference was")
    return why.format(c="IN " + str(c) if c else "both inputs" if e.get("notMeasured") in ("belowBand", "step") else "an input",
                      hz=_line_hz(e["hz"]) if e.get("hz") else "")


def _on_ranges(rs: Sequence[int], n: int, others: bool = False) -> str:
    """The input ranges a figure is of, in brackets: "(all ranges)", "(0 and +12 dBV ranges)"; others: the figures before it named
    the rest."""
    if len(rs) == n:
        return "(all ranges)"
    if others and len(rs) > 1:
        return "(other ranges)"
    said = [_W.num(r, "", signed=True) if r else "0" for r in rs]
    return "(" + (", ".join(said[:-1]) + " and " if len(said) > 1 else "") + said[-1] + f" dBV range{'s' if len(said) > 1 else ''})"


def _sizes(figs: Sequence[Dict[str, Any]], signed: bool = True) -> str:
    """Measured shares together: "−4.1 ± 0.6 %" for one, "−4.0 to −2.7 %" for more, "+5.0 %" where they read the same."""
    say = _signed if signed else lambda v: _pct(abs(v))
    if len(figs) == 1:
        return f"{say(figs[0]['share'])} ± {_pct(_up(figs[0]['shareSd']))} %"
    v = sorted((f["share"] if signed else abs(f["share"])) for f in figs)
    return f"{say(v[-1])} %" if say(v[0]) == say(v[-1]) else f"{say(v[0])} to {say(v[-1])} %"


def _line_notes(at: Dict[int, Dict[str, Any]], n: int) -> List[str]:
    """The lines left out of the figure that carry a large part of what they were found in (app.xcorr: "named"), said once
    for the ranges that have the same: "Excluded: a line at 8.00 kHz common to both inputs, −123 dBV (all ranges)"."""
    out = []
    for common in (True, False):
        groups: List[Tuple[List[Dict[str, Any]], List[Tuple[int, float]]]] = []       # (the range's lines, largest first; its ranges)
        for r, e in at.items():
            mine = [x for x in e.get("lines") or [] if x.get("named") and bool(x["common"]) == common]
            if not mine:
                continue
            level = (lambda x: x["crossDbv"]) if common else lambda x: max(v for v in x["dbv"].values() if v is not None)   # noqa: E731
            mine.sort(key=level, reverse=True)
            ins = lambda x: max(x["dbv"], key=lambda c: -999.0 if x["dbv"][c] is None else x["dbv"][c])    # noqa: E731
            for g, rs in groups:
                if len(g) == len(mine) and abs(g[0]["hz"] - mine[0]["hz"]) <= SHARED_SAME_LINE_HZ and (common or ins(g[0]) == ins(mine[0])):
                    rs.append((r, level(mine[0])))
                    break
            else:
                groups.append((mine, [(r, level(mine[0]))]))
        for g, rs in groups:
            lo, hi = min(v for _, v in rs), max(v for _, v in rs)
            size = f"{hi:.0f} dBV" if f"{lo:.0f}" == f"{hi:.0f}" else f"{lo:.0f} to {hi:.0f} dBV"
            where = "common to both inputs" if common else "on IN " + max(g[0]["dbv"], key=lambda c: -999.0 if g[0]["dbv"][c] is None else g[0]["dbv"][c])
            hz, size = _line_hz(g[0]["hz"]), _W.minus(size)
            what = f"a line at {hz} {where}, {size}" if len(g) == 1 else f"{len(g)} lines {where}, the largest {size} at {hz}"
            out.append(f"Excluded: {what} {_on_ranges([r for r, _ in rs], n)}")
    return out


def shared_line(fig: Optional[Dict[str, Any]], rate: int) -> Optional[Dict[str, Any]]:
    """What a record says, at one sample rate, of the noise its two inputs have in common: {"state" ("measured", somewhere;
    "under", bounds alone; "notMeasured"), "words" (the figures, or why there is none), "notes" (a line each: a range with
    none and its cause, the lines left out, what is in common out of phase)}, over the band 20 Hz to 20 kHz without the
    lines; None for a record whose shorted inputs were not measured. No verdict: it is the unit's property."""
    if not fig or "shorted" not in (fig.get("stepsRun") or []):
        return None
    if not fig.get("sharedNoise"):
        return {"state": "notMeasured", "words": f"Not measured: this characterisation was made with a version before {SHARED_SINCE}. "
                                                 "Characterise again.", "notes": []}
    at = {int(k.split("|")[0]): v for k, v in fig["sharedNoise"].items() if int(k.split("|")[1]) == int(rate)}
    if not at:
        return {"state": "notMeasured", "words": "Not measured: the shorted inputs were not measured at this sample rate.", "notes": []}
    n = len(at)
    at = dict(sorted(at.items()))
    figs = {r: e["noise"]["none"] for r, e in at.items() if not e.get("notMeasured") and e["noise"].get("none")}
    groups = []
    for pol in ("same", "opposite"):
        rs = [r for r, f in figs.items() if f["measured"] and f["polarity"] == pol]
        if rs:
            groups.append((rs, _sizes([figs[r] for r in rs])))
    bound = [r for r, f in figs.items() if not f["measured"]]
    if bound:
        groups.append((bound, f"< {_pct(_up(max(figs[r]['under'] for r in bound)))} %"))
    words = " · ".join(f"{size} {_on_ranges(rs, n, others=0 < i == len(groups) - 1 and len(figs) == n)}" for i, (rs, size) in enumerate(groups))
    why: Dict[str, List[int]] = {}
    for r, e in at.items():
        if r not in figs:
            why.setdefault(_shared_why(e), []).append(r)
    notes = [f"Not measured {_on_ranges(rs, n)}: {w}." for w, rs in why.items()]
    if not figs:
        return {"state": "notMeasured", "words": f"Not measured: {next(iter(why))}." if len(why) == 1 else "Not measured on any range.",
                "notes": [] if len(why) == 1 else notes}
    notes += _line_notes({r: at[r] for r in figs}, n)
    late = [r for r, f in figs.items() if (f.get("quadrature") or {}).get("measured")]
    if late:
        notes.append(f"In quadrature (90° apart): {_sizes([figs[r]['quadrature'] for r in late], signed=False)} {_on_ranges(late, n)}")
    return {"state": "measured" if any(f["measured"] for f in figs.values()) else "under", "words": words, "notes": notes}


def shared_table(fig: Optional[Dict[str, Any]], rates: Sequence[int]) -> Optional[Dict[str, Any]]:
    """The same, a row per input range, for the results: {"name", "byRate" {rate: {"line" (shared_line), "mainsHz" (50 or 60:
    the mains frequency whose multiples stand out with more power, over all the ranges; None where none does), "rows":
    [{"range", "noise" and "mains" (shared_words, or None), "why" (why there is no figure, or None)}]}}}, for `rates` and every
    rate the record holds such figures of; None for a record whose shorted inputs were not measured."""
    held = (fig or {}).get("sharedNoise") or {}
    lines = {str(r): shared_line(fig, r) for r in sorted({int(r) for r in rates} | {int(k.split("|")[1]) for k in held})}
    if not any(lines.values()):
        return None
    out: Dict[str, Any] = {"name": SHARED_NAME, "byRate": {}}
    for r, line in lines.items():
        at = sorted((int(k.split("|")[0]), e) for k, e in held.items() if k.split("|")[1] == r)
        over: Dict[str, float] = {}
        for _, e in at:
            for hz, f in (e.get("mains") or {}).items():
                if f:
                    over[hz] = over.get(hz, 0.0) + 10.0 ** (f["ofDbv"] / 10.0)
        hz = max(over, key=lambda h: over[h]) if over else None
        out["byRate"][r] = {"line": line, "mainsHz": int(hz) if hz else None, "rows": [
            {"range": rng, "noise": None, "mains": None, "why": _shared_why(e)} if e.get("notMeasured") else
            {"range": rng, "noise": shared_words(e["noise"].get("none")), "mains": shared_words((e.get("mains") or {}).get(hz)),
             "why": None} for rng, e in at]}
    return out


# --- The steps ------------------------------------------------------------------------------------------------------

def _noise(job: _Job, back: bool = True, on_rate: Optional[Callable[[int], Any]] = None,
           end_at: Optional[int] = None) -> None:
    """[design 7.6]: the noise of each range at each capture rate, inputs shorted, outputs silent. back: the rate it
    started at put back after (a run that reads every rate goes on from where this leaves it, with one change less)."""
    qa0 = job.qa
    rate0 = qa0.sample_rate if qa0.sample_rate in _rates() else 192000     # (never 384 kHz: its own check reads it)
    rates = noise_order(rate0, end_at)
    read: List[int] = []
    for rate in rates:
        if not job.to_rate(rate):
            continue
        qa = job.qa
        fs = qa.sample_rate
        n = _chunks(fs * NOISE_ACQUISITION_S)
        for rng in _C.RANGES_DBV:
            job.progress(f"Noise of the {_W.num(rng, 'dBV', signed=True)} range at {_W.num(fs / 1000, 'kHz')}, inputs shorted")
            qa.set_input_range(rng)
            rec = qa.record(n)
            row: Dict[str, Any] = {"range": rng, "rate": fs}
            for c, x in zip(CHANNELS, (rec.left, rec.right)):
                v = _noise_dbv(x, fs)
                if v is not None and not rec.overloaded:
                    row[c] = v
            job.extra["sharedNoise"][f"{rng}|{fs}"] = shared_noise_of(rec)   # (its own figure, beside those that follow)
            if rec.overloaded:
                replaced(rec)
                job.note(f"The {_W.num(rng, 'dBV', signed=True)} range overloaded with the inputs shorted at "
                         f"{_W.num(fs / 1000, 'kHz')}: its noise was not saved. Check the shorting caps.")
                job.failed("noise", f"{_W.num(rng, 'dBV', signed=True)} at {_W.num(fs / 1000, 'kHz')}")
                continue
            job.readings["noise"].append(row)
            # the analyzer's own noise above the band [AES17 6.4.3] and its own power-line figure [AES17 6.5.1] from the
            # same record: no capture of their own
            hrow: Dict[str, Any] = {"range": rng, "rate": fs}
            for c, x in zip(CHANNELS, (rec.left, rec.right)):
                bands = high_noise_dbv(x, fs)
                if bands is not None:
                    hrow[c] = bands
            if any(c in hrow for c in CHANNELS):
                job.readings["highNoise"].append(hrow)
            for m in MAINS_HZ:
                mrow: Dict[str, Any] = {"range": rng, "rate": fs, "mainsHz": m}
                for c, x in zip(CHANNELS, (rec.left, rec.right)):
                    bands = mains_bands_dbv(x, fs, m)
                    if bands is not None:
                        mrow[c] = bands
                if any(c in mrow for c in CHANNELS):
                    job.readings["mains"].append(mrow)
        read.append(fs)
        job.read_rates = list(read)
        if on_rate is not None:         # each rate's noise saved as it is read, not when the sweep ends
            on_rate(fs)
    if back and job.qa.sample_rate != rate0:
        job.to_rate(rate0)
    job.read_rates = read


def _harmonic_unders(rng: int) -> Tuple[float, ...]:
    """The distances under a range its harmonics are read at: further down on the lowest range [design 7.2 item 1]."""
    return HARMONIC_UNDERS_DB + (HARMONIC_UNDERS_LOWEST_DB if rng == _C.RANGES_DBV[0] else ())


def _harmonics(job: _Job) -> None:
    """[design 2.2, 7.6]: the input's harmonics in the band (HARMONICS) by range and distance under it, the generator
    held clean, each read from the bin of a bin-centred tone. Not on the attenuator ranges [design 7.2 item 5: not
    characterised], nor where the generator can't play the tone that cleanly."""
    qa = job.qa
    skipped = []
    for rng in _C.RANGES_DBV:
        if _C.is_attenuator(rng):
            continue
        for under in _harmonic_unders(rng):
            tone = rng - under
            gen = _gen_range(tone, qa.out_scale)
            if gen is None:
                skipped.append(f"{_W.db(under)} under {_W.num(rng, 'dBV', signed=True)}")
                continue
            if not _fits(job, tone):
                _left_out(job, "harmonics", f"{_W.db(under)} under {_W.num(rng, 'dBV', signed=True)}", tone)
                continue
            job.progress(f"Harmonics on the {_W.num(rng, 'dBV', signed=True)} range, {_W.db(under)} under it")
            rec, blk, k = _tone(job, rng, HARMONIC_TONE_HZ, tone, pin=gen[0])
            if rec.overloaded:
                job.note(f"The {_W.num(rng, 'dBV', signed=True)} range overloaded {_W.db(under)} under its name: "
                         "that point was not saved.")
                job.failed("harmonics", f"{_W.db(under)} under {_W.num(rng, 'dBV', signed=True)}")
                continue
            for c, x in zip(CHANNELS, (rec.left, rec.right)):
                X = _bins(x, blk)
                f1 = abs(X[k])
                if not f1 > 0:
                    continue
                dbc = {}
                for h in HARMONICS:
                    if h * k < len(X):
                        v = _db20(abs(X[h * k]) / f1)
                        if v is not None:
                            dbc[str(h)] = v
                job.readings["harmonics"].append({"range": rng, "underDb": under, "channel": c, "dbc": dbc,
                                                  "outputRangeDbv": rec.output_range, "genUnderDb": gen[1]})
    if skipped:
        job.gen_left.append({"what": "harmonics", "where": list(skipped)})
        job.note("Harmonics not read where the generator can't stay " + _W.db(GEN_UNDER_MIN_DB)
                 + " under its full scale: " + ", ".join(skipped) + ". Nearer a range's top the nearest figure "
                 "read is held, and the result says so.")
    _note_above(job, "harmonics", "Harmonics")


def _low_freq(job: _Job) -> None:
    """[design 2.2, 7.2 item 8]: the input's own second harmonic at low frequencies, per range and level."""
    qa = job.qa
    for rng in _C.RANGES_DBV:
        if _C.is_attenuator(rng):
            continue
        for under in LOW_FREQ_UNDERS_DB:
            tone = rng - under
            gen = _gen_range(tone, qa.out_scale)
            if gen is None:
                continue
            if not _fits(job, tone):
                _left_out(job, "lowFreq", f"{_W.db(under)} under {_W.num(rng, 'dBV', signed=True)}", tone)
                continue
            for f in LOW_FREQS_HZ:
                job.progress(f"Second harmonic at {_W.num(f, 'Hz')} on the {_W.num(rng, 'dBV', signed=True)} range")
                rec, blk, k = _tone(job, rng, f, tone, pin=gen[0])
                if rec.overloaded:
                    job.failed("lowFreq", f"{_W.num(f, 'Hz')}, {_W.db(under)} under {_W.num(rng, 'dBV', signed=True)}")
                if rec.overloaded or k < 1:
                    continue
                row: Dict[str, Any] = {"range": rng, "underDb": under, "freqHz": f}
                for c, x in zip(CHANNELS, (rec.left, rec.right)):
                    X = _bins(x, blk)
                    v = _db20(abs(X[2 * k]) / abs(X[k])) if abs(X[k]) > 0 else None
                    if v is not None:
                        row[c] = v
                job.readings["lowFreq"].append(row)
    _note_above(job, "lowFreq", "The low-frequency second harmonic")


def _imd(job: _Job) -> None:
    """[design 7.6]: the baseline of the modulation distortion test of [AES17 6.3.6], 41 Hz with 7993 Hz at 4 : 1,
    the pair's peak that of a sine at the level asked, in loopback. Each sideband's figure is the larger of the two
    either side of the high tone, dB against it; the standard sums the first pair as RMS, and the larger one alone is
    the program's own reading for a baseline."""
    qa = job.qa
    fs = qa.sample_rate
    blk = _block(fs)
    k1 = max(1, int(round(IMD_LOW_HZ * blk / fs)))
    k2 = int(round(IMD_HIGH_HZ * blk / fs))
    f1, f2 = k1 * fs / blk, k2 * fs / blk          # on the blocks' bins, so nothing leaks: the baseline needs no window
    n = blk * TONE_BLOCKS
    lead = _SIG.lead_frames(fs)
    t = np.arange(lead * 2 + n) / fs
    for rng in _C.RANGES_DBV:
        if _C.is_attenuator(rng):
            continue
        for under in IMD_UNDERS_DB:
            peak = math.sqrt(2.0) * 10.0 ** ((rng - under) / 20.0)        # the pair's peak, a sine's at rng - under [AES17 6.3.6]
            gen = _gen_range(rng - under, qa.out_scale)
            if gen is None:
                continue
            if not _fits(job, rng - under):         # the pair's peak is a sine's at rng - under
                _left_out(job, "imd", f"{_W.db(under)} under {_W.num(rng, 'dBV', signed=True)}", rng - under)
                continue
            a2 = peak / (IMD_RATIO + 1.0)
            wave = IMD_RATIO * a2 * np.sin(2 * np.pi * f1 * t) + a2 * np.sin(2 * np.pi * f2 * t)
            job.progress(f"Modulation distortion baseline on the {_W.num(rng, 'dBV', signed=True)} range, "
                         f"{_W.db(under)} under it")
            qa.set_input_range(rng)
            was = qa.output_pin
            qa.output_pin = gen[0]
            try:
                rec = qa.record_waveform(n, wave, wave)
            finally:
                qa.output_pin = was
            if rec.overloaded:
                replaced(rec)
                continue
            row: Dict[str, Any] = {"range": rng, "underDb": under}
            for c, x in zip(CHANNELS, (rec.left, rec.right)):
                X = _bins(x, blk)
                hi = abs(X[k2])
                if not hi > 0:
                    continue
                sides = {}
                for m in IMD_SIDEBANDS:
                    vals = [abs(X[k2 + s * m * k1]) for s in (-1, 1) if 0 < k2 + s * m * k1 < len(X)]
                    v = _db20(max(vals) / hi) if vals else None
                    if v is not None:
                        sides[_W.sig(m * IMD_LOW_HZ, 6)] = v
                row[c] = sides
            job.readings["imdBaseline"].append(row)
    _note_above(job, "imd", "The modulation distortion baseline")


def _step_of_reads(a1: float, b1: float, a2: float, b2: float) -> float:
    """The step B less A from reads taken A, B, A, B [design 7.3]: the least-squares step with a level drifting
    linearly across the four equally spaced reads taken out, (3 (b1 - a2) + b2 - a1) / 4. A plain mean of each range's
    two reads leaves a drift's whole step between reads in the figure. The program's own arithmetic."""
    return (-a1 + 3.0 * b1 - 3.0 * a2 + b2) / 4.0


def _range_steps(job: _Job) -> None:
    """[design 7.2 item 7]: one steady tone read on two adjacent ranges in turn, lower, upper, lower, upper
    [design 7.3]; the level on the upper less that on the lower, a drift across the reads taken out (_step_of_reads).
    Beside each step, its repeatability: the larger difference between the two reads on the same range."""
    qa = job.qa
    gen_top = _gen_top_of(qa)
    top = _top_dbv(job)
    lowered = []
    for lo, hi in zip(_C.RANGES_DBV, _C.RANGES_DBV[1:]):
        want = min(lo - RANGE_STEP_UNDER_DB, gen_top)
        tone = min(want, top)
        if want > tone + CEILING_EPS_DB:
            # as for the generator's own top: the step is read with the loudest tone allowed, the ceiling, and said
            lowered.append((lo, hi, want))
            job.above.append({"step": "rangeSteps", "what": f"{_W.num(lo, 'dBV', signed=True)} to "
                                                          f"{_W.num(hi, 'dBV', signed=True)}", "toneDbv": float(want),
                              "readAtDbv": float(tone)})
        job.progress(f"Step from the {_W.num(lo, 'dBV', signed=True)} range to the {_W.num(hi, 'dBV', signed=True)}")
        reads: List[Dict[str, Optional[float]]] = []
        recs = []
        for which in RANGE_STEP_ORDER:
            with acquiring(again=False):         # (the four follow on each other evenly, so that a drift cancels)
                rec, blk, k = _tone(job, lo if which == "lo" else hi, HARMONIC_TONE_HZ, tone)
            recs.append(rec)
            if rec.overloaded:
                replaced(*recs)
                reads = []
                break
            reads.append({c: _db20(abs(_bins(x, blk)[k])) for c, x in zip(CHANNELS, (rec.left, rec.right))})
        if not reads:
            job.note(f"The step from {_W.num(lo, 'dBV', signed=True)} to {_W.num(hi, 'dBV', signed=True)} was not "
                     "read: the tone overloaded.")
            job.failed("rangeSteps", f"{_W.num(lo, 'dBV', signed=True)} to {_W.num(hi, 'dBV', signed=True)}")
            continue
        spread = {}
        for c in CHANNELS:
            v = [r[c] for r in reads]
            if any(x is None for x in v):
                continue
            a1, b1, a2, b2 = v
            step = _step_of_reads(a1, b1, a2, b2)
            a = (a1 + a2) / 2.0
            job.readings["rangeSteps"].append({"from": lo, "to": hi, "fromDbv": a, "toDbv": a + step, "channel": c})
            spread[c] = max(abs(a1 - a2), abs(b1 - b2))
        if spread:
            job.extra["rangeStepRepeatDb"][f"{lo}|{hi}"] = spread
    if lowered:
        job.note("The steps " + ", ".join(f"{_W.num(lo, 'dBV', signed=True)} to {_W.num(hi, 'dBV', signed=True)}"
                                          for lo, hi, _ in lowered)
                 + f" were read with the tone at the level this run played to, {_dbv_words(top)} at the device, under "
                 f"their usual level. {_sheet_level_words(_ceiling_to(max(w for _, _, w in lowered)))} at it.")


def _time_of(ratio: float, f0: float) -> float:
    """One side of a phase-modulation skirt (or one sideband), as a ratio to the tone's RMS, turned into RMS time
    [design X15; Dunn AN-5 p. 22-23, eqs. 7, 8]: sinusoidal timing of peak J on a tone f puts π f J on each side (Dunn's
    J ω / 4, his J peak to peak), so timing of RMS j puts √2 π f j there, and j = ratio / (√2 π f).
    For a density (per root hertz) the result is an RMS timing density, the program's convention (seconds per root
    hertz, one-sided: the simulated DAC's jitter_rms_s / √(rate / 2)); for a sideband of sinusoidal jitter of peak J it
    is J / √2 [design Appendix B: 500 ps peak-to-peak on 20 kHz puts each sideband at −96.1 dB]."""
    return ratio / (math.sqrt(2.0) * math.pi * f0)


def _close_in(job: _Job) -> None:
    """[design 7.5]: the skirt of a 20 kHz tone in loopback as seconds per root hertz against offset: the density
    either side of the tone (the larger side, the cautious one) over the tone's RMS, turned into an RMS timing density
    as phase noise would make it (_time_of). In loopback generator and input share a clock, so this is a bound on what the
    analyzer can add, not its share with a DAC. The bin-by-bin conversion of a skirt to time is [Dunn AN-5 p. 71-72];
    the offsets and the larger-side rule are the program's own."""
    qa = job.qa
    fs = qa.sample_rate
    if CLOSE_IN_TONE_HZ + max(CLOSE_IN_OFFSETS_HZ) >= E.BAND_TOP * fs:
        job.note(f"No close-in skirt at {_W.num(fs / 1000, 'kHz')}: the 20 kHz tone's skirt runs past what this rate reads.")
        return
    rng = _C.RANGES_DBV[0]
    tone = rng - CLOSE_IN_UNDER_DB
    if not _fits(job, tone):
        _left_out(job, "closeIn", f"{_W.num(CLOSE_IN_TONE_HZ, 'Hz')} at {_dbv_words(tone)}", tone)
        _note_above(job, "closeIn", "The close-in skirt")
        return
    gen = _gen_range(tone, qa.out_scale)
    blk = _pow2_at_least(fs / CLOSE_IN_BIN_HZ)
    job.progress("The close-in skirt of a 20 kHz tone")
    qa.set_input_range(rng)
    was = qa.output_pin
    qa.output_pin = None if gen is None else gen[0]
    try:
        rec = qa.record(blk * (CLOSE_IN_BLOCKS + 1) // 2, tone_hz=CLOSE_IN_TONE_HZ, tone_dbv=tone, channels="LR",
                        centre_n=blk)
    finally:
        qa.output_pin = was
    if rec.overloaded:
        replaced(rec)
        job.note("No close-in skirt: the 20 kHz tone overloaded the input.")
        job.failed("closeIn", "the 20 kHz tone")
        return
    f0 = float(rec.tone_hz)
    skirt = []
    for x in (rec.left, rec.right):
        sp = _S.power_average(x, fs, blk, "hann")
        dens = _S.density(sp)
        rms = math.sqrt(_S.line_power(sp, f0))
        if not rms > 0:
            continue
        pts = []
        for off in CLOSE_IN_OFFSETS_HZ:
            sides = []
            for s in (-1.0, 1.0):
                a, b = f0 + s * off * (1 - CLOSE_IN_SPAN), f0 + s * off * (1 + CLOSE_IN_SPAN)
                lo, hi = min(a, b), max(a, b)
                sel = (sp.f >= lo) & (sp.f <= hi) & (np.abs(sp.f - f0) > CLOSE_IN_GUARD_BINS * sp.bin_hz)
                if sel.any():
                    sides.append(math.sqrt(float(np.mean(dens[sel] ** 2))))
            if sides:
                pts.append([off, _time_of(max(sides) / rms, f0)])
        if pts:
            skirt.append(pts)
    if not skirt:
        return
    # the larger of the two channels at each offset: one bound for the unit
    worst: Dict[float, float] = {}
    for pts in skirt:
        for o, v in pts:
            worst[o] = max(v, worst.get(o, 0.0))
    job.readings["closeIn"].append([[o, worst[o]] for o in sorted(worst)])


def _clip_points(job: _Job) -> None:
    """[design 7.2 item 1, 7.6]: each range's clip point per input, as the dBV of a sine: a 997 Hz tone played on one
    output at a time in loopback (so the other input's overload doesn't count), raised until the analyzer's own
    overload flag comes on, the step halved to CLIP_RESOLUTION_DB (a bisection: the program's own search). The point is
    the peak read at the loudest tone that didn't clip (as the dBV of a sine with that peak, the terms a signal's peak is
    compared in [design 7.2 item 1]), plus half the last step. A range the generator can't drive into clip is left at its
    starting value, and the notes say so."""
    qa = job.qa
    top = _gen_top_of(qa)
    ceiling = ceiling_dbv(qa)
    blk = _block(qa.sample_rate)
    not_reached: List[str] = []

    def read(rng: int, c: str, dbv: float) -> Tuple[bool, Optional[float]]:
        rec, b, k = _tone(job, rng, HARMONIC_TONE_HZ, dbv, channels=c)
        x = np.asarray(rec.left if c == "L" else rec.right, dtype=float)
        top_v = float(np.max(np.abs(x))) if len(x) else 0.0
        return bool(rec.overloaded), (_C.peak_dbv(top_v) if top_v > 0 else None)

    def short(rng: int, name: str, gen_hi: float, hi: float) -> None:
        # not driven into clip: for want of the ceiling (it would be with the ceiling at gen_hi), or of the generator
        if hi < gen_hi - CEILING_EPS_DB:
            if not any(a["step"] == "clip" and a["what"] == name for a in job.above):
                _left_out(job, "clip", name, gen_hi)
        elif name not in not_reached:
            not_reached.append(name)

    for rng in _C.RANGES_DBV:
        name = _W.num(rng, "dBV", signed=True)
        gen_hi = min(rng + CLIP_SEARCH_ABOVE_DB, top)
        hi0 = min(gen_hi, ceiling)
        if hi0 < rng:
            if gen_hi >= rng:
                short(rng, name, gen_hi, hi0)
            else:
                not_reached.append(name)
            continue
        row: Dict[str, Any] = {"range": rng}
        for c in CHANNELS:
            hi = hi0
            job.progress(f"Clip point of the {name} range, IN {c}")
            over_hi, _ = read(rng, c, hi)
            if not over_hi:
                short(rng, name, gen_hi, hi0)
                continue
            lo = min(rng - CLIP_SEARCH_BELOW_DB, hi - CLIP_RESOLUTION_DB)
            over_lo, lv = read(rng, c, lo)
            tries = 0
            while over_lo and tries < CLIP_TRIES_DOWN:
                hi, lo, tries = lo, lo - 3.0, tries + 1
                over_lo, lv = read(rng, c, lo)
            if over_lo or lv is None:
                job.note(f"IN {c} overloaded on the {name} range even {_W.db(rng - lo)} under its name: its clip "
                         "point was not saved. Check the loopback cables.")
                job.failed("clip", f"IN {c}, {name}")
                continue
            while hi - lo > CLIP_RESOLUTION_DB:
                mid = (lo + hi) / 2.0
                over, got = read(rng, c, mid)
                if over or got is None:
                    hi = mid
                else:
                    lo, lv = mid, got
            row[c] = lv + (hi - lo) / 2.0
            job.extra["clipByInputDbv"].setdefault(str(rng), {})[c] = row[c]
        if any(c in row for c in CHANNELS):
            job.readings["clip"].append(row)
    if not_reached:
        # (balanced: not the generator's own limit but the hold of _gen_top_of, said as that)
        held = float(getattr(qa, "leg_scale", 1.0) or 1.0) < 1.0
        job.gen_left.append(dict({"what": "clip", "where": list(not_reached), "topDbv": float(top)},
                                 **({"held": True} if held else {})))
        job.note("Clip point not found on " + ", ".join(not_reached) + ": "
                 + ("the balanced procedure plays at most " + _W.num(top, "dBV", signed=True) + " across the inputs, "
                    "as the unbalanced one does" if held else
                    "the generator plays at most " + _W.num(top, "dBV", signed=True) + " here")
                 + ", short of the clip. Those ranges keep the starting value, their name plus "
                 + _W.db(_T.RANGE_CLIP_ABOVE_NAME_DB) + ".")
    if any(a["step"] == "clip" for a in job.above):
        _note_above(job, "clip", "Clip points")
        job.note("Those ranges keep the starting value, their name plus " + _W.db(_T.RANGE_CLIP_ABOVE_NAME_DB) + ".")


# The check of the cabling (the program's own), with the same tones, tolerances and words for both procedures, before
# the loopback's figures and again before the swap's (0.52.0: the unbalanced procedure's too, so a wrong cabling is found
# before minutes of tones are played into it; 0.54.0: with no way round it, a switch that only tests used among them): each output (pair) driven alone at the swap's level (−8 dBV, on the 0 dBV
# range), and each input read for where the tone arrives, at what level and in which polarity. A record read on a wrong
# cabling is never saved.
CABLING_TOL_DB = 1.5            # the input that should take the tone reads it within this of the level sent
CABLING_QUIET_DB = 30.0         # the other input stays at least this far under it
CABLING_LEG_DB = (4.5, 7.5)     # a reading this far low: one leg of the pair (6.02 dB) missing
CABLING_AGAIN_WORDS = "Nothing was saved for this step. Put the cables right, then continue."
# (0.52.0) a probe that overloaded an input: something with gain is in the loop (a gain stage left in it). The record says
# only that an input overloaded (qa403 Recording.overloaded: the larger of the two inputs' converter peaks against full
# scale), and its levels are after the calibration and the gain before the inputs, so which input reached full scale is
# not known: the words name none (N12)
CABLING_OVER_WORDS = ("An input is overloaded by the check's tone: take out anything but the cables between the outputs "
                      "and the inputs")


def _cabling_check(job: _Job, swapped: bool) -> Optional[str]:
    """What is wrong with the cabling, in plain words, or None where it is as the step says: the loopback (each output
    to the input of its side) or, swapped, each to the other side's. Each output is driven alone: the input it should
    reach must read the level sent within CABLING_TOL_DB, not inverted (its phase against the generator, the analyzer's
    own delay taken off), and the other input must stay quiet. The job's wiring (ctx.char_wiring, else the analyzer's
    input wiring): "balanced", each output and input a pair of leads; "unbalanced", one cable a side."""
    qa = job.qa
    rng = _C.RANGES_DBV[0]
    tone = rng - SWAP_UNDER_DB
    if not _fits(job, tone):
        # (0.54.0) never passed unmade: nothing plays on a cabling that was not checked
        raise E.MeasureError(f"The cabling could not be checked. The check plays {_dbv_words(tone)}, but the outputs are now "
                             f"limited to {_dbv_words(ceiling_dbv(qa))}. Nothing was measured with this cabling.")
    gen = _gen_range(tone, qa.out_scale)
    heard = {}
    for out in "LR":
        rec, blk, k = _tone(job, rng, HARMONIC_TONE_HZ, tone, pin=None if gen is None else gen[0], channels=out)
        heard[out] = (rec, blk, k, tone, not rec.overloaded)
    return _cabling_words(job, swapped, heard)


def _cabling_words(job: _Job, swapped: bool, heard: Dict[str, Tuple[Any, int, int, float, bool]]) -> Optional[str]:
    """_cabling_check's judgement of each output's record alone ({output: (record, block, the tone's bin, dBV sent,
    whether the record overloaded none of the inputs)}). A record that overloaded fails the check (0.52.0): at −8 dBV on
    the 0 dBV range the bare loop can't overload, so something with gain sits in it; the words name no input, as the
    record can't tell which one overloaded."""
    from qa403.sweep import LOOPBACK_DELAY_FRAMES, phase_against_generator
    qa = job.qa
    fs = int(qa.sample_rate)
    delay = (getattr(qa, "unit", None) or {}).get("loopbackDelayFrames") or LOOPBACK_DELAY_FRAMES.get(fs)
    bal = (getattr(job.ctx, "char_wiring", None) or getattr(qa, "input_wiring", "unbalanced")) == "balanced"
    found: List[str] = []
    for out in "LR":
        side = "left" if out == "L" else "right"
        want = ("R" if out == "L" else "L") if swapped else out
        other = "L" if want == "R" else "R"
        rec, blk, k, tone, clean = heard[out]
        x = {"L": np.asarray(rec.left, float), "R": np.asarray(rec.right, float)}
        lv = {c: 20.0 * math.log10(max(abs(_bins(x[c], blk)[k]), 1e-12)) for c in "LR"}
        heard_on = [c for c in "LR" if lv[c] > tone - CABLING_QUIET_DB]
        if not clean:
            # (C2) overloaded by the check's own tone: never passed for want of a level to judge; said once, naming no
            # input (the record can't tell which one overloaded)
            if CABLING_OVER_WORDS not in found:
                found.append(CABLING_OVER_WORDS)
            continue
        if want not in heard_on:
            if heard_on:
                found.append(f"the {side} output arrives on IN {heard_on[0]}: the cables are "
                             + ("not swapped" if swapped else "swapped"))
            else:
                found.append(f"no tone reached IN {want}. Check its cable")
            continue
        if other in heard_on:
            found.append(f"the {side} output arrives on IN {other} as well as on IN {want}: "
                         + (f"a cable of IN {other} is on the {side} output" if bal
                            else f"the cable of IN {other} is on the {side} output"))
        d = lv[want] - tone
        if abs(d) > CABLING_TOL_DB:
            # (C4) the same words for both wirings; balanced inputs about 6 dB low: one leg missing
            if bal and CABLING_LEG_DB[0] <= -d <= CABLING_LEG_DB[1]:
                found.append(f"IN {want} is {abs(d):.1f} dB low. One of its two cables is off or on the wrong connector")
            else:
                found.append(f"IN {want} is {abs(d):.1f} dB {'low' if d < 0 else 'high'}. Check its cable")
        ph = phase_against_generator(x[want], float(rec.tone_hz), fs, int(getattr(rec, "block_start", 0) or 0), delay)
        if ph is not None and abs(ph) > 90.0:
            found.append(f"IN {want} is inverted. Check its cable and any adapter on it")
    if not found:
        return None
    return ". ".join(f[:1].upper() + f[1:] for f in found) + ". " + CABLING_AGAIN_WORDS


def _cabled(ctx, job: _Job, key: str, reads: Optional[str], wiring: str, swapped: bool,
            arm: Callable[[], None], disarm: Callable[[], None]) -> None:
    """The cabling checked (_cabling_check) with the outputs armed; where it is wrong, the step's prompt returns
    saying what was found, and the check is made again once it is answered, until it passes (or the run is stopped).
    With no one to ask, the run ends there in those words."""
    while True:
        found = _cabling_check(job, swapped)
        if not found:
            return
        disarm()
        if getattr(ctx, "pause", None) is None:
            raise E.MeasureError(found)
        _ask(ctx, key, reads, wiring, found=found)
        arm()


def _swap_reading(job: _Job) -> Dict[str, Dict[str, float]]:
    """Left less right, level (dB) and phase (degrees), of the same tone played on both outputs, at each swap
    frequency."""
    out: Dict[str, Dict[str, float]] = {}
    rng = _C.RANGES_DBV[0]
    tone = rng - SWAP_UNDER_DB
    if not _fits(job, tone):
        if not any(a["step"] == "swap" for a in job.above):
            _left_out(job, "swap", f"the swap's tone at {_dbv_words(tone)}", tone)
            _note_above(job, "swap", "The inputs' difference")
        return out
    gen = _gen_range(tone, job.qa.out_scale)
    for f in SWAP_FREQS_HZ:
        if f >= E.BAND_TOP * job.qa.sample_rate:
            continue
        rec, blk, k = _tone(job, rng, f, tone, pin=None if gen is None else gen[0])
        if rec.overloaded:
            job.failed("swap", _W.num(f, "Hz"))
            continue
        a, b = _bins(rec.left, blk)[k], _bins(rec.right, blk)[k]
        if abs(a) > 0 and abs(b) > 0:
            out[_W.sig(f, 6)] = {"levelDb": 20.0 * math.log10(abs(a) / abs(b)),
                                 "phaseDeg": math.degrees(math.atan2((a * np.conj(b)).imag, (a * np.conj(b)).real))}
    return out


def _wrap(x: float) -> float:
    return (x + 180.0) % 360.0 - 180.0


def _swap_split(m1: float, m2: float, wrap: bool) -> Tuple[float, float]:
    """(the source's difference, the analyzer inputs' own) from left-less-right read straight (m1 = d + a) and with the
    cables swapped (m2 = -d + a) [design 7.5; the program's own arithmetic]. In degrees the pair gives d only to 180°:
    the one kept leaves the inputs' own nearer 0, as [AES17 5.2.4] bounds a phase meter at a few degrees."""
    if not wrap:
        return (m1 - m2) / 2.0, (m1 + m2) / 2.0
    d0 = _wrap(m1 - m2) / 2.0
    d = min((d0, _wrap(d0 + 180.0)), key=lambda x: abs(_wrap(m2 + x)))
    return _wrap(d), _wrap(m2 + d)


def _channel_diff(straight: Dict[str, Dict[str, float]], swapped: Dict[str, Dict[str, float]]) -> Dict[str, Any]:
    level, phase, gen_level, gen_phase = {}, {}, {}, {}
    for f, m1 in straight.items():
        m2 = swapped.get(f)
        if m2 is None:
            continue
        d, a = _swap_split(m1["levelDb"], m2["levelDb"], wrap=False)
        level[f], gen_level[f] = a, d
        d, a = _swap_split(m1["phaseDeg"], m2["phaseDeg"], wrap=True)
        phase[f], gen_phase[f] = a, d
    if not level:
        return {}
    ref = _W.sig(SWAP_FREQS_HZ[0], 6)
    return {"levelDb": level.get(ref, next(iter(level.values()))), "levelDbByHz": level, "phaseDeg": phase,
            "generatorLevelDb": gen_level, "generatorPhaseDeg": gen_phase,
            "range": _C.RANGES_DBV[0], "toneDbv": _C.RANGES_DBV[0] - SWAP_UNDER_DB}


def _last_step(t_s: np.ndarray, d_s: np.ndarray, block_s: float, thr_s: float,
               period_s: float) -> Optional[Tuple[float, float]]:
    """The last step in a record's block timings [design 2.2: after a change of rate the timing moves in steps of
    20.35 ns at lengthening intervals]: the last pair of adjacent blocks whose timings differ by more than thr_s (the
    threshold between two blocks [design 7.3]), read from the blocks themselves, never from the record's whole phase,
    against which every block after a step departs. A slow wander moves adjacent blocks by far less than a step and is not taken
    for one. The program's own method. Returns (where the step lies: the start of the first block after it, seconds
    into the record; the end of that block, from which the timing holds), or None when nothing steps."""
    t = np.asarray(t_s, dtype=float)
    d = np.asarray(d_s, dtype=float)
    if len(d) < 2:
        return None
    jump = np.diff(d)
    if period_s > 0:            # a block's timing is known modulo the tone's cycle
        jump = (jump + period_s / 2.0) % period_s - period_s / 2.0
    big = np.flatnonzero(np.abs(jump) > thr_s)
    if not len(big):
        return None
    start = float(t[int(big[-1]) + 1] - block_s / 2.0)
    return start, start + block_s


def _tone_there(x: Any, fs: int, f0: float, tone_dbv: float) -> bool:
    """Whether a record holds the tone it was played with: its level at f0 (over the whole record) no more than
    CABLING_QUIET_DB under the level sent, as the cabling check hears a tone."""
    x = np.asarray(x, float)
    if len(x) == 0:
        return False
    k = np.arange(len(x))
    amp = 2.0 * abs(np.dot(x - x.mean(), np.exp(-2j * np.pi * f0 * k / fs))) / len(x)
    return 20.0 * math.log10(max(amp / math.sqrt(2.0), 1e-12)) > tone_dbv - CABLING_QUIET_DB


def _rate_waits(job: _Job, on_rate: Optional[Callable[[int], Any]] = None) -> None:
    """[design 7.4, 7.6]: for each rate the generator plays at, a change into it, then RATE_WAIT_S of a loopback tone
    read block by block on one clock (dac.clock.blocks.block_check, single_clock). The reading is right from the end of the
    block after the last step in the blocks' timings (_last_step), counted from the change: the time from the change
    to the stream's first frame is taken when the stream starts, after the driver's own waits (its settle after the
    range change), plus the frames before the analysed block. Beside the wait, "rateWaits" keeps the last step's
    time and whether the record showed the timing settled. The block check is the program's own [design 7.3]."""
    from dac.clock import blocks as _B
    from dac.clock import fit as _F

    if job.set_rate is None:
        job.note("The wait after a change of rate was not timed: this run can't change the analyzer's rate.")
        return
    rate0 = job.qa.sample_rate
    for rate in [r for r in _rates() if r != CAPTURE_384_RATE]:
        other = next(r for r in _rates() if r not in (rate, CAPTURE_384_RATE))
        # the change it times is read straight after it: the controller does not wait it out (ctx.char_no_settle)
        try:
            job.ctx.char_no_settle = True
        except AttributeError:
            pass
        arm_hook = getattr(job.ctx, "char_arm", None)
        if arm_hook is not None and getattr(job.qa, "armed", False):
            job.qa.disarm()             # (the tone is played only by the record after the change: nothing across it)
        try:
            if job.qa.sample_rate == rate and not job.to_rate(other):
                continue
            if not job.to_rate(rate):
                continue
        finally:
            try:
                job.ctx.char_no_settle = False
            except AttributeError:
                pass
        if arm_hook is not None:
            arm_hook()
        qa = job.qa
        fs = qa.sample_rate
        rng = _C.RANGES_DBV[0]
        tone = rng - RATE_WAIT_UNDER_DB
        if not _fits(job, tone):
            _left_out(job, "rateWait", f"{_W.num(fs / 1000, 'kHz')}", tone)
            continue
        gen = _gen_range(tone, qa.out_scale)
        job.progress(f"The wait after a change into {_W.num(fs / 1000, 'kHz')}: {_W.num(RATE_WAIT_S, 's')} of a tone")
        relock, pin, told = qa.relock_s, qa.output_pin, getattr(qa, "on_capture", None)
        streamed: List[float] = []

        def on_capture(seconds, _told=told, _at=streamed):
            # the driver says so right before the stream starts: that instant, not the call's, after its waits
            if seconds is not None and not _at:
                _at.append(_clock())
            if _told is not None:
                _told(seconds)

        qa.relock_s = 0.0                    # the point is to read straight after the change, not to wait it out
        qa.output_pin = None if gen is None else gen[0]
        qa.on_capture = on_capture
        try:
            qa.set_input_range(rng)
            changed = getattr(qa, "rate_changed_at", None)
            with acquiring(again=False):         # (timed from the change of rate just made)
                rec = qa.record(_chunks(fs * RATE_WAIT_S), tone_hz=HARMONIC_TONE_HZ, tone_dbv=tone, channels="L")
            ended = _clock()
        finally:
            qa.relock_s, qa.output_pin, qa.on_capture = relock, pin, told
        start = streamed[0] if streamed else ended - float(getattr(rec, "seconds", 0.0) or 0.0)
        since = None if changed is None else max(0.0, start - changed) + rec.block_start / fs
        f0 = float(rec.tone_hz)
        if not _tone_there(rec.left, fs, f0, tone):
            # no tone to time: a record of silence (a cable off) would read settled from its start
            job.note(f"After the change into {_W.num(fs / 1000, 'kHz')} no tone arrived on IN L: the wait was not "
                     "timed. Check the loopback cables, then run it again.")
            continue
        rep = _B.block_check(rec.left, fs, f0, _F.unity(fs, fs), single_clock=True, since_change_s=since)
        base = since or 0.0
        step = _last_step(rep.t_s, rep.deviations_s, rep.block_s, rep.threshold_s, 1.0 / f0)
        span = len(rep.t_s) * rep.block_s
        if step is None:
            right, last, settled = base, None, True
        else:
            last, right = base + step[0], base + step[1]
            settled = step[0] < span * (1.0 - RATE_WAIT_TAIL_SHARE)
        job.readings["waits"].append({"rate": fs, "rightFromS": right})
        job.extra["rateWaits"][str(fs)] = {"rightFromS": right, "lastStepS": last, "settled": settled,
                                           "recordS": span, "sinceChangeS": since}
        if on_rate is not None:         # each rate's wait saved as it is read
            on_rate(fs)
        if not settled:
            job.note(f"After the change into {_W.num(fs / 1000, 'kHz')} the timing still stepped "
                     f"{_W.num(last, 's')} after it, near the record's end: the wait is at least that, and may be "
                     "longer.")
        if since is None:
            job.note(f"The change into {_W.num(fs / 1000, 'kHz')} has no time on this analyzer: the wait is counted "
                     "from the record's start.")
        _clock_at(job, fs)
    _note_above(job, "rateWait", "The wait after a change of rate")
    if getattr(job.ctx, "char_arm", None) is not None and getattr(job.qa, "armed", False):
        job.qa.disarm()                 # (nothing armed across the change back)
    if job.qa.sample_rate != rate0:
        job.to_rate(rate0)


def _clock_at(job: _Job, rate: int) -> None:
    """(0.53.0) The same option also times the clock: how long THD+N takes to hold steady after a change into `rate`,
    the figure the driver's wait follows on "Measured". The analyzer is changed away from the rate, held there with the
    outputs silent (ctx.char_relock_away: so that its clock has truly left), and changed back, read straight after;
    then the controller's own timing (ctx.char_relock: one code path with POST /analyzer/relock) reads its quieter tone
    on this loopback, saves the figure where the driver's wait finds it, and waits out the wait that follows from it
    before anything else is measured. Nothing of it goes into the characterisation's figures. Without the controller's
    hook (a run with no analyzer behind it) it is not timed; where it can't be, the hook is told why (the ending says
    it)."""
    hook = getattr(job.ctx, "char_relock", None)
    if hook is None or job.set_rate is None:
        return
    tone = float(getattr(job.ctx, "char_relock_dbv", -10.0))
    if not _fits(job, tone):
        hook(why=f"its {_dbv_words(tone)} tone is above the level this run may play", rate=rate)
        return
    arm_hook = getattr(job.ctx, "char_arm", None)
    if arm_hook is not None and getattr(job.qa, "armed", False):
        job.qa.disarm()                 # (nothing armed across the changes, nor while it waits at the other rate)
    away = BL.relock_away(rate)
    try:
        job.ctx.char_no_settle = True   # read straight after the change: its readings time it
    except AttributeError:
        pass
    try:
        if not job.to_rate(away):
            hook(why=f"the analyzer could not be put at {_W.num(away / 1000, 'kHz')}", rate=rate)
            return
        held = getattr(job.ctx, "char_relock_away", None)
        if held is not None:
            held()
        if not job.to_rate(rate):
            hook(why=f"the analyzer could not be put back at {_W.num(rate / 1000, 'kHz')}", rate=rate)
            return
    finally:
        try:
            job.ctx.char_no_settle = False
        except AttributeError:
            pass
    if arm_hook is not None:
        arm_hook()
    job.progress(f"The clock after a change into {_W.num(rate / 1000, 'kHz')}: THD+N read until it holds steady")
    hook()


def _polarity(job: _Job) -> Optional[Dict[str, Optional[str]]]:
    """[design 7.5]: a dry cell on IN+, seen through the AC coupling: the first large excursion of each input after
    the cell touches it is upward for an input that does not invert (reported in the two words of [AES17 6.2.8], whose
    methods are for a device; a cell for the analyzer's own input is the program's own check). None when the person leaves the check for another time."""
    ans = _ask(job.ctx, "polarity")
    if ans != "check":
        job.note("The inputs' polarity was not checked: polarity results stay relative to an unverified input.")
        return None
    seen: Dict[str, Optional[str]] = {}
    for c, x_of in (("L", lambda r: r.left), ("R", lambda r: r.right)):
        settle = getattr(job.ctx, "char_settle", None)
        if settle is not None:
            settle()                    # its two-second cue only once any wait after a change of rate is over
        _pause(job.ctx, f"polarity:{c}",
               f"IN {c}: after Continue, within two seconds, hold the cell's + end on the centre of IN {c}+ and its − "
               f"end on the connector's shell for a second or two, then take it away.", channel=c,
               # what is done before Continue, then what is done after it: the cell goes on once it is pressed
               head=f"IN {c}'s polarity: the cell goes on after you press Continue",
               steps=["Have the cell in your hand, nothing on the inputs."],
               after=[f"Within two seconds, hold the cell's + end on the centre of IN {c}+.",
                      "Hold its − end on that connector's shell.",
                      "Take it away after a second or two."],
               continueLabel="Continue, then the cell",
               reads=f"IN {c}'s first step from the cell tells whether it inverts.")
        qa = job.qa
        job.progress(f"Polarity of IN {c}")
        qa.set_input_range(POLARITY_RANGE_DBV)
        with acquiring(again=False):             # (the person holds the cell on within it)
            rec = qa.record(_chunks(qa.sample_rate * POLARITY_RECORD_S))
        x = np.asarray(x_of(rec), dtype=float)
        x = x - float(np.median(x))
        big = float(np.max(np.abs(x))) if len(x) else 0.0
        if big < POLARITY_MIN_V:
            seen[c] = None
            job.note(f"IN {c} saw no cell (the largest step was {_W.num(big, 'V')}, under {_W.num(POLARITY_MIN_V, 'V')}): "
                     "run the polarity check again.")
            continue
        first = int(np.argmax(np.abs(x) >= 0.5 * big))      # the first large excursion: the touch, before any bounce
        seen[c] = "non-inverting" if x[first] > 0 else "inverting"
        if seen[c] == "inverting":
            job.note(f"IN {c} read the cell's step downward: check which end of the cell touched IN {c}+ and run the "
                     "check again. Until both inputs read upward, polarity results stay relative to an unverified "
                     "input.")
    return seen


# --- The job --------------------------------------------------------------------------------------------------------

# The steps whose readings belong to the whole run, not to one rate: the shorted inputs' noise (read at every rate in
# its own step), the waits after a change of rate (each rate's its own) and the polarity (the input's, at any rate).
# Each rate's record holds them; the loopback and the swap are read at each rate into that rate's own job.
SHARED_STEPS = ("shorted", "rate-wait", "polarity")


def noise_order(rate0: int, end_at: Optional[int] = None) -> List[int]:
    """The rates the shorted inputs' noise is read at, from the rate the analyzer is at: ending at `end_at` where it
    is not the first (the 384 kHz check's part follows from 192 kHz, one change less), else as order_from."""
    if end_at is not None and int(end_at) in CHAR_RATES and int(end_at) != int(rate0):
        rest = [r for r in order_from(CHAR_RATES, rate0) if r not in (int(rate0), int(end_at))]
        return [int(rate0)] + rest + [int(end_at)]
    return order_from(CHAR_RATES, rate0)


def order_from(rates: Sequence[int], cur: Optional[int]) -> List[int]:
    """The rates in the order to visit them from the rate the analyzer is at, with the fewest changes of rate: that
    rate first, then on without turning back (from the lowest up, from the highest down, from the middle the shorter
    side first); from a rate not among them (384 kHz), from the highest down."""
    rs = sorted(int(r) for r in rates)
    if cur is None or int(cur) not in rs:
        return rs[::-1] if cur is not None and int(cur) > rs[-1] else rs
    i = rs.index(int(cur))
    up, down = rs[i + 1:], rs[:i][::-1]
    return [int(cur)] + (up + down if len(up) <= len(down) else down + up)


def _count(keys: List[str], n_rates: int, n_loop: int = 1) -> int:
    n = 0
    na = sum(1 for r in _C.RANGES_DBV if not _C.is_attenuator(r))
    if "shorted" in keys:
        n += len(_C.RANGES_DBV) * n_rates
    if "loopback" in keys:
        per = na * (len(HARMONIC_UNDERS_DB) + len(LOW_FREQ_UNDERS_DB) * len(LOW_FREQS_HZ) + len(IMD_UNDERS_DB))
        per += len(HARMONIC_UNDERS_LOWEST_DB) + len(_C.RANGES_DBV) - 1 + 1 + na * len(CHANNELS)
        n += per * max(1, n_loop)
    if "rate-wait" in keys:
        n += len(CHAR_RATES)
    if "polarity" in keys:
        n += 2
    return max(1, n)


def _compose(main: "_Job", own: "_Job", rate: Optional[int] = None) -> "_Job":
    """One rate's job as _out reads it: the run's shared steps (SHARED_STEPS: the noise of every rate, the waits, the
    polarity) from `main`, the loopback and the swap read at that rate from `own`; each step's notes, points left out,
    failures, date and time its own, as one run made at that rate would hold them."""
    v = _Job.__new__(_Job)
    v.ctx, v.keys, v.parent = main.ctx, main.keys, main
    shared = lambda k: k in SHARED_STEPS                       # noqa: E731
    # a shared part's figures only of the rates whose own reading completed in this run (an interrupted sweep never puts
    # a rate's unfinished map into any record), and the part in this rate's record only where its own reading completed
    noise_done = [int(r) for r in main.read_rates]
    waits_done = [int(k) for k in main.extra["rateWaits"]]
    ok = {"noise": noise_done, "mains": noise_done, "highNoise": noise_done, "waits": waits_done}
    v.readings = {k: ([x for x in main.readings.get(k) or [] if int(x.get("rate", 0)) in ok[k]] if k in ok
                      else list(own.readings.get(k) or [])) for k in main.readings}
    v.extra = {"rangeStepRepeatDb": copy.deepcopy(own.extra["rangeStepRepeatDb"]),
               "rateWaits": copy.deepcopy(main.extra["rateWaits"]),
               "clipByInputDbv": copy.deepcopy(own.extra["clipByInputDbv"]),
               "sharedNoise": {k: copy.deepcopy(v) for k, v in main.extra["sharedNoise"].items()
                               if int(k.split("|")[1]) in noise_done}}
    v.step_notes = {k: list(n) for k, n in main.step_notes.items() if shared(k)}
    v.step_notes.update({k: list(n) for k, n in own.step_notes.items() if not shared(k) and k != "_"})
    general = list(main.step_notes.get("_") or []) + [n for n in own.step_notes.get("_") or []
                                                      if n not in (main.step_notes.get("_") or [])]
    if general:
        v.step_notes["_"] = general
    v.notes = [n for ns in v.step_notes.values() for n in ns]
    v.above = [copy.deepcopy(a) for a in main.above] + [copy.deepcopy(a) for a in own.above]
    v.gen_left = copy.deepcopy(own.gen_left)
    v.failures = [copy.deepcopy(f) for f in main.failures] + [copy.deepcopy(f) for f in own.failures]
    mine = {"shorted": noise_done, "rate-wait": waits_done}
    v.done = [k for k in STEP_KEYS if k in (main.done if shared(k) else own.done)
              and (rate is None or k not in mine or int(rate) in mine[k])]
    v.cur = None
    v.started = {k: t for k, t in {**main.started, **own.started}.items()}
    v.seconds = {k: x for k, x in main.seconds.items() if shared(k)}
    v.seconds.update({k: x for k, x in own.seconds.items() if not shared(k)})
    v.made = {k: x for k, x in main.made.items() if shared(k)}
    v.made.update({k: x for k, x in own.made.items() if not shared(k)})
    v.k, v.n = main.k, main.n
    v.read_rates = list(main.read_rates)
    v.ceiling = own.ceiling if own.ceiling is not None else main.ceiling
    v.set_rate = main.set_rate
    return v


def run(ctx, steps=None, rates=None) -> Dict[str, Any]:
    """_run, its records' losses noted with the step that read them."""
    with counted() as tally, acquiring(again=lambda rec: not getattr(ctx, "should_stop", lambda: False)()):
        return _run(ctx, steps, rates, tally)


def _run(ctx, steps, rates, tally) -> Dict[str, Any]:
    """The guided procedure of [design 7.6] as a job body: asks the person through ctx.pause, measures with ctx.qa,
    and returns the figures as Characterisation JSON (dac.capture.Characterisation.to_json; "mainsDbv", the analyzer's own
    power-line figure, and "highNoiseDbv", its noise above the audio band, from the shorted step's records) with, beside
    them:
    "rate" and "wiring" (what the run was made at, for keep()), "stepsRun" (the steps that measured), "ratesRead" and
    "missingRates" (the capture rates whose noise was and was not read), "polarity" ({"L", "R"}: "non-inverting",
    "inverting" or None, when checked), "notes" (sentences for the person), and the figures the Characterisation has no
    field for: "rangeStepRepeatDb" ("<lo>|<hi>" -> {"L", "R"}: the larger difference between two reads on one range),
    "rateWaits" ("<rate>" -> {"rightFromS", "lastStepS", "settled", "recordS", "sinceChangeS"}) and "clipByInputDbv"
    ("<range>" -> {"L", "R"}: each input's clip point; "clipDbv" keeps the lower).

    Every rate (the owner, 16 December 2026: "Have char run at all possible rates"): with ctx.set_rate the loopback
    and the swap are read at each of `rates` (default: the three that play, CHAR_RATES; without set_rate only the rate
    in force), each hookup asked for once: at each stop everything it serves is read at every rate before the next
    stop. "byRate" {"<rate>": figures} holds each rate's record as one run made at that rate alone would (its own
    loopback and swap, the run's noise, waits and polarity); the figures at the top level are the first rate's (the
    rate the run was started at, 192 kHz when started at 384), as before. "ratesUnread" {"<rate>": why} names a rate
    the analyzer could not be put at. ctx.between(phase, wired, rate) is the controller's turn: "shorted" after the
    shorted inputs' noise (the inputs still shorted), "loopback" at each rate on the loopback of the wiring the run is
    for, "swap" after the swap.

    The wiring the figures are for: ctx.char_wiring ("unbalanced" or "balanced"), else the driver's input_wiring. For
    balanced inputs every step is read by the same method on the balanced loopback (OUT L+ and L− to IN L+ and L−, the
    same for R) and the balanced swap, the outputs armed balanced: each tone is played at the same level across the
    input pair as the unbalanced procedure plays it, so it reads at the same place of the same input range, each output
    leg at half the voltage (6 dB less than the unbalanced OUT+); no tone across the inputs is louder than the
    unbalanced procedure's loudest (_gen_top_of). The shorted inputs and the polarity are the same steps.

    steps: step keys (or STEPS entries) to run; None runs every step marked default (all but the rate wait, which
    takes minutes). ctx.qa must be armed for the loopback (the controller's hookup): the steps want up to the loudest
    range-step tone (about +16.5 dBV: the top output range [QA403 sheet, Output Full Scale] less the driver's margin and
    GEN_TOP_SPARE_DB), and every tone stays at or under the level armed (the project's ceiling): a point whose tone
    would pass it is left out, listed in "aboveCeiling" ({step, what, toneDbv, readAtDbv for a range step read lower})
    and said in the notes with the ceiling that would let it play; "ceilingDbv" is the level armed. ctx.set_rate(rate),
    when the controller provides it, sets the analyzer's capture rate (and may
    give ctx another driver object); without it only the rate in force is read."""
    keys = _selected(steps)
    job = _Job(ctx, keys)
    job.tally = tally
    qa = job.qa
    rate0 = int(qa.sample_rate)
    wiring = getattr(ctx, "char_wiring", None) or getattr(qa, "input_wiring", "unbalanced")
    if wiring not in WIRINGS:
        raise ValueError(f"a characterisation is for unbalanced or balanced inputs, not {wiring!r}")
    if rate0 not in CHAR_RATES:
        # started at 384 kHz: the characterisation reads the three rates that play and nothing else, and plays at
        # 192 kHz, which the page's rate then is, as after any change of rate inside the job
        try:
            ok = job.to_rate(192000)
        except E.Cancelled:
            raise
        except Exception as e:                         # the analyzer gone on the way: said as below, the analyzer lost
            raise RuntimeError("The characterisation was started at 384 kHz and the analyzer could not be put at 192 kHz: "
                               "nothing was read. Choose 192 kHz or lower on the Analyzer page, then characterise it.") from e
        if not ok:
            raise RuntimeError("The characterisation was started at 384 kHz and the analyzer could not be put at 192 kHz: "
                               "nothing was read. Choose 192 kHz or lower on the Analyzer page, then characterise it.")
        rate0 = 192000
        qa = job.qa
    if job.set_rate is None:
        loop_rates = [rate0]
    else:
        loop_rates = sorted({int(r) for r in (rates if rates is not None else _rates()) if int(r) in CHAR_RATES} | {rate0})
    per = {r: _Job(ctx, keys, parent=job) for r in loop_rates}
    unread: Dict[int, str] = {}
    job.n = _count(keys, len(_rates()) if job.set_rate is not None else 1, len(loop_rates)) \
        + int(getattr(ctx, "char_extra_steps", 0) or 0)
    if "rate-wait" in keys and job.set_rate is not None and getattr(ctx, "char_relock", None) is not None:
        job.n += len(CHAR_RATES)                       # (the clock timed at each rate too: _clock_at)
    try:
        ctx.char_step = job.progress                   # the controller's own readings in the run count on its counter
    except AttributeError:
        pass
    out_pin = qa.output_pin
    straight: Dict[int, Dict[str, Dict[str, float]]] = {r: {} for r in loop_rates}
    swapped: Dict[int, Dict[str, Dict[str, float]]] = {r: {} for r in loop_rates}
    pol: Dict[str, Any] = {"v": None}
    back: Dict[str, Any] = {"ok": True}
    straight_s: Dict[int, float] = {}
    cabled = {"loopback": False, "swap": False}   # the cabling checked at its first rate (_cabled)

    def outs(partial: bool, only: Optional[Sequence[int]] = None) -> Dict[int, Dict[str, Any]]:
        got = {}
        for r in (only if only is not None else loop_rates):
            v = _compose(job, per[r], r)
            got[r] = _out(v, keys, r, wiring, straight[r] if (not partial or "swap" in per[r].done) else {},
                          swapped[r], pol["v"], partial=partial)
        return got

    def whole(by: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
        top = copy.deepcopy(by[rate0])
        top["byRate"] = {str(r): by[r] for r in loop_rates}
        top["rates"] = list(loop_rates)
        if unread:
            top["ratesUnread"] = {str(r): w for r, w in unread.items()}
        top["backTo"] = {"rate": rate0, "reached": bool(back["ok"]), "why": back.get("why")}
        return top

    def saved(only: Optional[Sequence[int]] = None, step: Optional[str] = None,
              carries: Optional[Sequence[int]] = None) -> None:
        # a part read through: each rate it covers saved now, not when the job ends (_part_done); ctx.char_saving says
        # which part this write carries, for which rates' own reading (the controller's ledger of what was written)
        hook = getattr(ctx, "part_done", None)
        if hook is None:
            return
        carried = [int(x) for x in (carries if carries is not None else (only or loop_rates))]
        try:
            ctx.char_saving = (step, carried)
        except AttributeError:
            pass
        for r, fig in outs(True, only).items():
            # only the records this write carries a reading of, and never one with nothing of this run in it
            if r in carried and fig.get("stepsRun"):
                hook(fig)

    def done(step: str, own: Optional[_Job] = None, r: Optional[int] = None,
             carries: Optional[Sequence[int]] = None) -> None:
        (own or job).finish(step)
        (own or job).cur = None
        job.cur = None
        saved([r] if r is not None else None, step, carries)

    def noise_read(fs: int) -> None:
        if fs in per:
            job.finish("shorted")
            saved([fs], "shorted", [fs])
            job.cur = "shorted"

    def wait_read(fs: int) -> None:
        job.finish("rate-wait")
        saved(None, "rate-wait", [fs])
        job.cur = "rate-wait"

    arm_hook = getattr(ctx, "char_arm", None)
    settle_hook = getattr(ctx, "char_settle", None)

    def settle() -> None:
        # what is left of the wait after a change of rate (a change on the page just before, or the settling times'
        # own unwaited changes), waited out by the job itself before its next cue or reading
        if settle_hook is not None:
            settle_hook()

    def disarm() -> None:
        # the outputs armed only while a part that plays is read (never across a change of rate or a baseline's turn)
        if arm_hook is not None and getattr(job.qa, "armed", False):
            job.qa.disarm()

    def arm() -> None:
        if arm_hook is not None:
            arm_hook()

    def at(r: int) -> bool:
        """The analyzer at rate r for its own job's readings; False (said in that rate's notes) when it can't be."""
        if r in unread:
            return False
        if per[r].to_rate(r):
            return True
        unread[r] = f"the analyzer could not be put at {_W.num(r / 1000, 'kHz')}"
        return False

    try:
        try:
            settle()
            if "shorted" in keys:
                job.begin("shorted")
                _ask(ctx, "shorted", (getattr(ctx, "char_reads", None) or {}).get("shorted"))
                # the 384 kHz check with nothing playing, on the same shorted inputs: first where the run is at 192 kHz
                # already, else after the noise, which then ends at 192 kHz (a change of rate less either way)
                c384 = bool(getattr(ctx, "char_c384", False)) and job.set_rate is not None
                if c384 and int(job.qa.sample_rate) == 192000:
                    _between(ctx, "shorted", True)
                    c384 = False
                    # (its time is its own: the shorted inputs' counted from here, the 384 kHz part not in it twice)
                    job.started["shorted"] = time.monotonic()
                    job.__dict__.setdefault("waited0", {})["shorted"] = float(getattr(ctx, "char_waited", 0.0) or 0.0)
                _noise(job, back=job.set_rate is None, on_rate=noise_read, end_at=192000 if c384 else None)
                done("shorted", carries=list(job.read_rates))
                if c384 or not getattr(ctx, "char_c384", False):
                    _between(ctx, "shorted", True)
            wired = False                              # the bench in its loopback (the run's wiring), straight, after its prompt
            plays = any(k in keys for k in ("loopback", "rate-wait", "swap"))
            base_here = getattr(ctx, "char_baseline", None) == wiring      # the baseline on this loopback
            if plays or base_here:
                first = True
                for r in order_from(loop_rates, job.qa.sample_rate):
                    own = per[r]
                    if plays and first:
                        # its time counted from its prompt, as each part's is
                        (own.begin("loopback") if "loopback" in keys else own.begin("swap") if "swap" in keys
                         else job.begin("rate-wait"))
                        _ask(ctx, "loopback", None if "loopback" in keys else
                             LOOPBACK_READS["swap" if "swap" in keys else "rate-wait"], wiring)
                        wired = True
                        job.ceiling = ceiling_dbv(job.qa)      # armed now for the tones (a silent step after it is not)
                    first = False
                    if not ("loopback" in keys or "swap" in keys or base_here):
                        break                          # (the waits alone: they change the rate themselves)
                    disarm()
                    if not at(r):
                        continue
                    if "loopback" in keys or "swap" in keys:
                        arm()
                        if not cabled["loopback"]:
                            # the loopback's cabling, checked before any of its figures is read (the unbalanced
                            # procedure's too, since 0.52.0)
                            _cabled(ctx, own, "loopback", None if "loopback" in keys else
                                    LOOPBACK_READS["swap" if "swap" in keys else "rate-wait"], wiring, False, arm, disarm)
                            cabled["loopback"] = True
                    own.ceiling = job.ceiling
                    if "loopback" in keys:
                        own.begin("loopback")
                        _harmonics(own)
                        _low_freq(own)
                        _imd(own)
                        _range_steps(own)
                        _close_in(own)
                        _clip_points(own)
                        done("loopback", own, r)
                    if "swap" in keys:
                        own.begin("swap")
                        t_sw = time.monotonic()
                        straight[r] = _swap_reading(own)
                        straight_s[r] = time.monotonic() - t_sw
                        own.cur = None
                    disarm()
                    _between(ctx, "loopback", wired, rate=r)   # the baseline at this rate, on the same loopback
                if "rate-wait" in keys:
                    job.begin("rate-wait")
                    if plays:
                        _ask(ctx, "rate-wait", None, wiring)
                    if not cabled["loopback"]:
                        # the loopback's own check did not run in this run: the cabling checked before the waits, its
                        # prompt returned where it is wrong (the unbalanced procedure's too, since 0.52.0)
                        arm()
                        _cabled(ctx, job, "loopback", LOOPBACK_READS["rate-wait"], wiring, False, arm, disarm)
                        cabled["loopback"] = True
                        disarm()
                    _rate_waits(job, on_rate=wait_read)
                    settle()
                    if job.readings["waits"]:
                        done("rate-wait", carries=[int(k) for k in job.extra["rateWaits"]])
                    job.cur = None
                    disarm()
            else:
                _between(ctx, "loopback", False)
            if "swap" in keys:
                first = True
                for r in order_from(loop_rates, job.qa.sample_rate):
                    own = per[r]
                    if r in unread:
                        continue
                    # (its time from here: the straight reading's time is added, never the loopback stop between)
                    own.started["swap"] = time.monotonic()
                    own.__dict__.setdefault("waited0", {})["swap"] = float(getattr(ctx, "char_waited", 0.0) or 0.0)
                    own.cur = "swap"
                    if first:
                        _ask(ctx, "swap", None, wiring)
                        first = False
                    disarm()
                    if not at(r):
                        continue
                    arm()
                    if not cabled["swap"]:
                        _cabled(ctx, own, "swap", None, wiring, True, arm, disarm)     # the swap's, before it
                        cabled["swap"] = True
                    swapped[r] = _swap_reading(own)
                    if straight[r] and swapped[r]:
                        own.__dict__.setdefault("extra_s", {})["swap"] = straight_s.get(r, 0.0)
                        done("swap", own, r)
                    own.cur = None
                disarm()
            job.cur = None
            _between(ctx, "swap", "swap" in keys)      # what reads the balanced loopback, after the swap
            if "polarity" in keys:
                job.begin("polarity")
                pol["v"] = _polarity(job)
                if pol["v"] is not None:
                    done("polarity")
                job.cur = None
        finally:
            q = job.qa
            q.output_pin = out_pin
            if arm_hook is not None and getattr(q, "armed", False):
                q.disarm()                             # first: nothing armed again on the way back
            if q.sample_rate != rate0 and job.set_rate is not None:
                # the way back, its outcome kept (the controller checks the rate and the settings agree): a Cancel or a
                # lost analyzer on the way never masks why the run ended
                try:
                    back["ok"] = bool(job.to_rate(rate0))
                except BaseException as e2:            # noqa: BLE001
                    back["ok"], back["why"] = False, str(e2) or type(e2).__name__
    except BaseException as e:
        # stopped part way (a Cancel, the hookup withdrawn, a failure): the parts finished go with the exception, so
        # the controller can keep them; the part in progress is lost (the owner, 25 November)
        try:
            e.partial = whole(outs(True))
        except Exception:                              # noqa: BLE001  nothing finished that can be kept
            pass
        raise
    return whole(outs(False))


def _between(ctx, phase: str, wired: bool, rate: Optional[int] = None) -> None:
    """The controller's turn between the characterisation's parts (ctx.between, when it gives one): after the shorted
    inputs' noise ("shorted": the inputs still shorted), at each rate on the run's own loopback ("loopback", with that
    `rate`; wired: the bench is in it now) and after the swap ("swap"), so another part that reads the same cabling
    (the 384 kHz check with nothing playing, the analyzer's baseline) runs where it rewires least [the owner, 25
    November: shorted first, then loopback, then the swap, then the battery]."""
    between = getattr(ctx, "between", None)
    if between is None:
        return
    if rate is None:
        between(phase, wired)
    else:
        between(phase, wired, rate)


def _out(job: "_Job", keys: List[str], rate0: int, wiring: str, straight, swapped, polarity,
         partial: bool = False) -> Dict[str, Any]:
    """run()'s figures from what the job read: those of the steps read through only (a step not asked for, or stopped
    part way, has none, so an earlier record's are carried over when it is kept, and none is made to look present);
    each step a part of its own in "parts" {step: {made, seconds, firmware, ceilingDbv, notes, above, genLeft}}, its
    notes and its points left out its own; "notes", "aboveCeiling" and "ceilingDbv" gathered from the parts."""
    readings = dict(job.readings)
    readings["made"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    readings["channelDiff"] = _channel_diff(straight, swapped)
    readings["polarityKnown"] = bool(polarity) and all(polarity.get(c) == "non-inverting" for c in CHANNELS)
    char = _C.characterisation_from(readings)
    out = char.to_json()
    if "shorted" in job.done:
        missing = [r for r in _rates() if r not in job.read_rates]
        if missing:
            cur, job.cur = job.cur, "shorted"
            job.note("Noise not read at " + ", ".join(_W.num(r / 1000, "kHz") for r in missing)
                     + (": this run can't change the analyzer's rate." if job.set_rate is None else "."))
            job.cur = cur
    else:
        missing = list(_rates())
    out.update(copy.deepcopy(job.extra))
    firmware = getattr(job.qa, "firmware", None)
    parts: Dict[str, Any] = {}
    for st in job.done:
        parts[st] = {"made": job.made.get(st) or readings["made"], "seconds": job.seconds.get(st), "firmware": firmware,
                     "ceilingDbv": (None if job.ceiling is None or not math.isfinite(job.ceiling) else job.ceiling)
                     if st in TONE_PROMPTS else None,
                     "notes": list(job.step_notes.get(st) or []),
                     "above": [copy.deepcopy(a) for a in job.above if ABOVE_STEP.get(a["step"], "loopback") == st],
                     "genLeft": copy.deepcopy(job.gen_left) if st == "loopback" else [],
                     "failures": [copy.deepcopy(f) for f in job.failures if f["step"] == st]}
    for step, figs in STEP_FIGURES.items():
        if step not in job.done:
            for k in figs:
                out.pop(k, None)
    out.update({"rate": rate0, "wiring": wiring, "stepsRun": list(job.done),
                "ratesRead": list(job.read_rates) if "shorted" in job.done else [],
                "missingRates": missing, "polarity": (polarity or {}) if "polarity" in job.done else {},
                "parts": parts})
    if "polarity" not in job.done:
        out.pop("polarity", None)
        out.pop("polarityKnown", None)
    # a step asked for that read nothing (the polarity left for another time, a wait that couldn't be timed): its words
    # say why, kept apart from the parts (a merge keeps them only while no part of that step is kept); a step stopped
    # part way says nothing (its words were of a reading that never finished)
    unread = {k: list(job.step_notes.get(k) or []) for k in keys if k not in job.done and not partial
              and job.step_notes.get(k)}
    if unread:
        out["unreadNotes"] = unread
    out["notes"] = _gather_notes(parts, (job.step_notes.get("_") or []) + [n for v in unread.values() for n in v])
    _gather_parts(out)
    if partial:
        out["notRun"] = [k for k in keys if k not in job.done]
    return out


def _gather_notes(parts: Dict[str, Any], general: Sequence[str] = ()) -> List[str]:
    notes: List[str] = []
    for k in list(STEP_KEYS) + [k for k in parts if k not in STEP_KEYS]:
        for n in (parts.get(k) or {}).get("notes") or []:
            if n not in notes:
                notes.append(n)
    for n in general:
        if n not in notes:
            notes.append(n)
    return notes


def _gather_parts(out: Dict[str, Any]) -> None:
    """The record's own figures from its parts: the points left out above the level each part played to, that level
    (the loopback's, else any part's that played), and when it was made: its oldest part's, so a record never looks
    newer than what it holds."""
    parts = out.get("parts") or {}
    if not parts:
        return
    out["aboveCeiling"] = [a for k in STEP_KEYS for a in ((parts.get(k) or {}).get("above") or [])]
    ceil = (parts.get("loopback") or {}).get("ceilingDbv")
    if ceil is None:
        ceil = next((p.get("ceilingDbv") for p in parts.values() if p.get("ceilingDbv") is not None), None)
    if ceil is None:
        out.pop("ceilingDbv", None)
    else:
        out["ceilingDbv"] = ceil
    dates = [p.get("made") for k, p in parts.items() if p.get("made") and (k in REQUIRED_STEPS or k == "rate-wait")]
    if not dates:
        dates = [p.get("made") for p in parts.values() if p.get("made")]
    if dates:
        out["made"] = min(dates)


def _step_of_figure(k: str) -> Optional[str]:
    return next((st for st, figs in STEP_FIGURES.items() if k in figs), None)


def _merge(old: Optional[Dict[str, Any]], new: Dict[str, Any]) -> Dict[str, Any]:
    """A run's figures over the record kept before: what this run measured replaces what was kept (a part run again
    replaces the whole of that part, its other rates' noise and waits with it, so nothing older is dated by the new
    part); what it left out is carried over as it was, with its own date,
    firmware, level and notes (its part), and a figure neither holds stays absent, never made to look present; the
    loopback run again replaces its close-in skirt with the rest of it."""
    out = copy.deepcopy(new)
    if not old:
        return out
    ran = set(new.get("stepsRun") or [])
    for step, figs in STEP_FIGURES.items():
        if step not in ran:
            for k in figs:
                if k in old:
                    out[k] = copy.deepcopy(old[k])
                else:
                    out.pop(k, None)
    for k in MERGED_BY_KEY:
        if k not in old and k not in new:
            out.pop(k, None)
            continue
        if _step_of_figure(k) in ran:
            # the part was run again: what it read replaces the whole of it, so no entry of another rate keeps its old
            # reading under the new part's date and firmware
            out[k] = copy.deepcopy(new.get(k) or {})
            continue
        merged = dict(old.get(k) or {})
        if k in new:
            merged.update(new.get(k) or {})
        out[k] = merged
    if "polarity" not in ran:
        for k in ("polarity", "polarityKnown"):
            if k in old:
                out[k] = copy.deepcopy(old[k])
    old_parts = copy.deepcopy(old.get("parts") or {})
    if not old_parts:                                  # a record kept before its parts were: each step as one, its date
        old_parts = {k: {"made": old.get("made"), "firmware": None, "ceilingDbv": old.get("ceilingDbv")
                         if k in TONE_PROMPTS else None, "notes": [], "above": [a for a in old.get("aboveCeiling") or []
                         if ABOVE_STEP.get(a.get("step"), "loopback") == k]}
                     for k in old.get("stepsRun") or [] if k in STEP_KEYS}
        if old_parts and not set(old_parts) <= ran:
            old_parts["_kept"] = {"made": old.get("made"), "notes": list(old.get("notes") or [])}
    parts = dict(old_parts)
    parts.update(copy.deepcopy(new.get("parts") or {}))
    if not new.get("parts"):                           # (a run's figures made by hand, without parts: dated as it says)
        for k in ran:
            parts[k] = {"made": new.get("made"), "notes": [], "above": [a for a in new.get("aboveCeiling") or []
                        if ABOVE_STEP.get(a.get("step"), "loopback") == k],
                        "ceilingDbv": new.get("ceilingDbv") if k in TONE_PROMPTS else None}
    out["parts"] = parts
    out["stepsRun"] = [k for k in STEP_KEYS if k in parts]
    unread = {k: v for k, v in {**(old.get("unreadNotes") or {}), **(new.get("unreadNotes") or {})}.items()
              if k not in parts}
    if unread:
        out["unreadNotes"] = unread
    else:
        out.pop("unreadNotes", None)
    out["notes"] = _gather_notes(parts, [n for v in unread.values() for n in v])
    _gather_parts(out)
    out.pop("notRun", None)
    read = sorted({int(k.split("|")[1]) for k in (out.get("noiseDbv") or {})})
    out["ratesRead"] = read
    out["missingRates"] = [r for r in _rates() if r not in read]
    return out


def _rates_in(figures: Dict[str, Any]) -> List[int]:
    """The capture rates a run's rate-keyed figures cover (its noise and its waits)."""
    out = set()
    for k in (figures.get("noiseDbv") or {}):
        out.add(int(str(k).split("|")[1]))
    for k in (figures.get("waitsS") or {}):
        out.add(int(float(k)))
    return sorted(out)


def _rate_part(figures: Dict[str, Any], wiring) -> Dict[str, Any]:
    """Only a run's rate-keyed figures (noise, waits), as a run that measured those alone: for another rate's record."""
    ran = [k for k in RATE_FIGURES if k in (figures.get("stepsRun") or [])]
    keep_keys = [k for step in ran for k in STEP_FIGURES[step]]
    part = _C.Characterisation.from_json({k: figures[k] for k in keep_keys if k in figures}).to_json()
    part.update({k: copy.deepcopy(figures[k]) for k in keep_keys if k in figures})
    # none of the empty figures of the parts it didn't read (no harmonics, clip points, difference or polarity made to
    # look read)
    for step, figs in STEP_FIGURES.items():
        if step not in ran:
            for k in figs:
                if k not in keep_keys:
                    part.pop(k, None)
    for k in ("polarity", "polarityKnown", "channelDiff"):
        part.pop(k, None)
    src = figures.get("parts") or {}
    parts = {k: copy.deepcopy(src[k]) for k in ran if k in src} or {k: {"made": figures.get("made"), "notes": []} for k in ran}
    part.update({"rate": figures.get("rate"), "wiring": wiring, "stepsRun": ran, "parts": parts,
                 "made": figures.get("made")})
    part["notes"] = _gather_notes(parts)
    _gather_parts(part)
    read = sorted({int(k.split("|")[1]) for k in (part.get("noiseDbv") or {})})
    part.update({"ratesRead": read, "missingRates": [r for r in _rates() if r not in read]})
    return part


def keep(store_or_path, rate, wiring, figures, *, unit: str = "") -> None:
    """Keep a run's figures beside the unit's baseline records (app.baseline), for that capture rate and input wiring,
    merged over what was kept before (_merge). The figures that belong to a capture rate (noise, the wait after a
    change of rate) are merged too into the record of every other rate they cover, so that a later run at that rate
    finds them; the rest stays with the rate the run was made at. store_or_path: the app's Store, or a baselines file
    (or the folder holding it). unit: the analyzer the figures belong to, keyed as its baselines are. The figures must
    read as a Characterisation (ValueError otherwise)."""
    if not isinstance(figures, dict):
        raise ValueError("characterisation figures are a dict (run()'s JSON)")
    _C.Characterisation.from_json(figures)
    written: List[int] = []                            # the rates whose record reached the file: said when a write fails
    try:
        merged = _merge(kept(store_or_path, rate, wiring, unit=unit), figures)
        BL.keep_characterisation(store_or_path, rate, wiring, merged, unit=unit)
        written.append(int(rate))
        others = [r for r in _rates_in(figures) if r != int(rate)]
        if others:
            part = _rate_part(figures, wiring)
            for r in others:
                mine = dict(part, rate=r)                  # that rate's own record says its own rate
                BL.keep_characterisation(store_or_path, r, wiring, _merge(kept(store_or_path, r, wiring, unit=unit), mine),
                                         unit=unit)
                written.append(int(r))
    except Exception as e:
        e.written = list(written)                      # type: ignore[attr-defined]
        raise


def kept(store_or_path, rate, wiring, *, unit: str = "") -> Optional[dict]:
    """The figures kept for the unit at that capture rate and input wiring (run()'s JSON, merged), or None."""
    return BL.kept_characterisation(store_or_path, rate, wiring, unit=unit)


# --- What the person is shown: the readout and the standing of what is kept (the owner, 25 November) ------------------

# The wirings a characterisation is kept for, in the order the window lists them, and those this version makes one
# for: both since 0.51.0 (balanced inputs by the balanced procedure, run()). Each wiring's record is its own: a DAC run
# is judged against the record of the wiring it reads with, never the other's. A wiring outside BUILT_WIRINGS would
# read "notBuilt" (none is, now).
WIRINGS = ("unbalanced", "balanced")
BUILT_WIRINGS = ("unbalanced", "balanced")
# What a characterisation made now holds that one kept by an earlier version may not: each with what is not judged
# until it is made again. Read from the figures themselves, so a record kept before a figure existed says so. (The noise
# above the audio band, "highNoiseDbv", is not among them: a record without it stays current, everything else is judged
# against it as before, and the out-of-band noise alone says that it is not.)
CURRENT_FIGURES = (
    ("mainsDbv", "the analyzer's own power-line figure", "a DAC's power-line products are not judged"),
    ("clipByInputDbv", "each input's own clip point", "a tone near a range's top is judged against the lower input's"),
    ("rangeStepRepeatDb", "how well the range steps repeat", "the range steps are taken as read once"),
)


def _harmonics_top(fig: Dict[str, Any], rng: int) -> Optional[Tuple[float, Dict[str, Optional[float]]]]:
    """A range's own THD from the harmonics read nearest its top (the least distance under it that was read): (that
    distance in dB, {L, R}: dB, the power sum of H2 to H20 against the tone), or None where none was read there."""
    by = []
    for k, v in (fig.get("harmonics") or {}).items():
        r, _, under = str(k).partition("|")
        try:
            if int(r) == int(rng):
                by.append((float(under), v))
        except ValueError:
            continue
    if not by:
        return None
    under, hs = min(by, key=lambda x: x[0])
    out: Dict[str, Optional[float]] = {}
    for c in CHANNELS:
        vals = [float(x) for x in ((hs or {}).get(c) or {}).values() if x is not None and math.isfinite(float(x))]
        out[c] = 10.0 * math.log10(sum(10.0 ** (x / 10.0) for x in vals)) if vals else None
    return under, out


def _harmonics_whole(fig: Dict[str, Any]) -> bool:
    """Whether every harmonics point kept holds every order (H2 to H20) on both inputs, each a figure."""
    for v in (fig.get("harmonics") or {}).values():
        for c in CHANNELS:
            hs = (v or {}).get(c) or {}
            if not all(isinstance(hs.get(str(h)), (int, float)) for h in HARMONICS):
                return False
    return True


def _harmonics_count(fig: Dict[str, Any]) -> int:
    """The most harmonics any record of the figures holds (H2 to H20 is 19)."""
    n = 0
    for v in (fig.get("harmonics") or {}).values():
        for hs in (v or {}).values():
            n = max(n, len(hs or {}))
    return n


def readout(fig: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The figures as the person is shown them at the end of a run and later (the owner, 25 November): tables, not
    prose. {made, wiring, rates (the capture rates whose noise was read), noise: [{range, byRate {rate: {L, R}}}]
    (dBV, 20 Hz to 20 kHz), ranges: [{range, thd {L, R} (dB), thdUnderDb (how far under the range's name it was read),
    clip {L, R} (dBV), stepDb (to the next range up), stepTo}], channelDiff {levelDb, phaseDeg {997, 20000}}, polarity
    {L, R} or None, stepsRun, notRead (sentences: what was not read and why), higherCeiling {points, needsDbv, inForceDbv}
    or None (what a ceiling raised to needsDbv would add), waits {rate: seconds}, sharedNoise (shared_table)}. None for no
    figures."""
    if not fig:
        return None
    ranges = sorted({int(str(k).split("|")[0]) for k in (fig.get("noiseDbv") or {})}
                    | {int(str(k).split("|")[0]) for k in (fig.get("harmonics") or {})}
                    | {int(k) for k in (fig.get("clipByInputDbv") or fig.get("clipDbv") or {})})
    rates = sorted({int(str(k).split("|")[1]) for k in (fig.get("noiseDbv") or {})})
    noise = []
    for r in ranges:
        row = {str(rate): dict((fig.get("noiseDbv") or {}).get(f"{r}|{rate}") or {}) or None for rate in rates}
        if any(row.values()):
            noise.append({"range": r, "byRate": row})
    steps = fig.get("rangeStepsDb") or {}
    rows = []
    for r in ranges:
        top = _harmonics_top(fig, r)
        clip = (fig.get("clipByInputDbv") or {}).get(str(r))
        shared = False
        if clip is None and str(r) in (fig.get("clipDbv") or {}):
            v = float(fig["clipDbv"][str(r)])           # a record kept before each input's own: one bound for both
            clip, shared = {c: v for c in CHANNELS}, True
        nxt = next(((k, v) for k, v in steps.items() if str(k).split("|")[0] == str(r)), None)
        rows.append({"range": r, "thd": top[1] if top else {c: None for c in CHANNELS},
                     "thdUnderDb": top[0] if top else None, "clip": dict(clip) if clip else {c: None for c in CHANNELS},
                     "clipShared": shared,
                     "stepDb": float(nxt[1]) if nxt else None, "stepTo": int(str(nxt[0]).split("|")[1]) if nxt else None})
    cd = fig.get("channelDiff") or {}
    above = fig.get("aboveCeiling") or []
    higher = None
    if above:
        higher = {"points": len(above), "needsDbv": _ceiling_to(max(float(a["toneDbv"]) for a in above)),
                  "inForceDbv": fig.get("ceilingDbv"), "what": sorted({str(a.get("step")) for a in above})}
    pol = fig.get("polarity") or None
    return {"made": fig.get("made"), "wiring": fig.get("wiring"), "rates": rates, "noise": noise, "ranges": rows,
            # the swap reads left less right (dB, and degrees of phase): the analyzer's own difference between its inputs
            "channelDiff": {"levelDb": cd.get("levelDb"), "phaseDeg": dict(cd.get("phaseDeg") or {}), "sense": "L less R"}
            if cd else None,
            "polarity": pol if pol else None, "polarityKnown": bool(fig.get("polarityKnown")),
            "stepsRun": list(fig.get("stepsRun") or []), "notRead": [str(n) for n in fig.get("notes") or []],
            "higherCeiling": higher, "waits": dict(fig.get("waitsS") or {}),
            "missingRates": list(fig.get("missingRates") or []),
            "sharedNoise": shared_table(fig, [*rates, *([int(fig["rate"])] if fig.get("rate") else [])]),
            "parts": [{"step": k, "made": (fig.get("parts") or {})[k].get("made"),
                       "firmware": (fig.get("parts") or {})[k].get("firmware"),
                       "levelDbv": (fig.get("parts") or {})[k].get("ceilingDbv")}
                      for k in STEP_KEYS if k in (fig.get("parts") or {})],
            "notReadRows": not_read_rows(fig)}


def list_words(xs: Sequence[str]) -> str:
    """["a", "b", "c"] -> "a, b and c"."""
    xs = [str(x) for x in xs]
    return ", ".join(xs[:-1]) + " and " + xs[-1] if len(xs) > 1 else (xs[0] if xs else "")


def _rates_words(rates: Sequence[int]) -> str:
    """48000, 96000, 192000 -> "48, 96 and 192 kHz"."""
    ks = [f"{r / 1000:g}" for r in rates]
    if not ks:
        return "no capture rate"
    return (", ".join(ks[:-1]) + " and " + ks[-1] if len(ks) > 1 else ks[0]) + " kHz"


def _day(at: Optional[str]) -> str:
    """"2026-11-25T14:03:00Z" -> "25 Nov 2026", the day where the computer is."""
    try:
        t = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return str(at or "")
    if t.tzinfo is not None:
        t = t.astimezone()
    return f"{t.day} {t.strftime('%b %Y')}"


def _coverage(fig: Dict[str, Any]) -> List[str]:
    """What a record lacks for DAC readings to be judged against it all, in words: the noise of every input range at
    every capture rate on both channels, a figure each; harmonics read at all; the inputs' difference. Points left out
    above the level a run played to are not lacking (they are said as skipped)."""
    noise = fig.get("noiseDbv") or {}
    # a record is judged at its own rate only (each rate its own record, 0.37.0): the noise there is what it needs, so
    # a rate that could not be read never puts the others out of date
    own = [int(fig["rate"])] if isinstance(fig.get("rate"), (int, float)) and int(fig["rate"]) in CHAR_RATES else list(CHAR_RATES)
    ranges = [r for r in _C.RANGES_DBV if not all(isinstance((noise.get(f"{r}|{rate}") or {}).get(c), (int, float))
                                                  for rate in own for c in CHANNELS)]
    out = []
    rates = sorted({int(str(k).split("|")[1]) for k in noise})
    missing = [r for r in own if r not in rates]
    if missing:
        out.append(f"noise not read at {_rates_words(missing)}: readings at that rate are not judged")
    elif ranges:
        out.append("noise not read on every range at every rate (" + ", ".join(_dbv_words(r) for r in ranges[:4])
                   + (" and more" if len(ranges) > 4 else "") + " ranges)")
    if not _harmonics_count(fig):
        out.append("no harmonics saved")
    cd = fig.get("channelDiff") or {}
    phases = cd.get("phaseDeg") or {}
    if not isinstance(cd.get("levelDb"), (int, float)):
        out.append("the inputs' difference not read")
    elif not all(isinstance(phases.get(_W.sig(f, 6)), (int, float)) for f in SWAP_FREQS_HZ):
        out.append("the inputs' phase difference not read at " + " and ".join(_W.num(f, "Hz") for f in SWAP_FREQS_HZ
                                                                              if not isinstance(phases.get(_W.sig(f, 6)),
                                                                                                (int, float))))
    return out


FIRMWARE_UNREAD = "unread"     # standing()'s firmware for a connected unit whose firmware can't be read
OPTIONAL_STEPS = ("rate-wait", "polarity")
OPTIONAL_FIGURES = {"rate-wait": ("waitsS", "rateWaits"), "polarity": ("polarity", "polarityKnown")}


def _other_firmware(fig: Dict[str, Any], firmware: Any, steps) -> Dict[str, str]:
    """{step: the firmware it was made with} for those of `steps` kept from another firmware than the unit's now."""
    if firmware is None or firmware == FIRMWARE_UNREAD:
        return {}
    parts = fig.get("parts") or {}
    return {k: str(parts[k]["firmware"]) for k in steps if isinstance(parts.get(k), dict)
            and parts[k].get("firmware") is not None and str(parts[k]["firmware"]) != str(firmware)}


def for_dac(fig: Optional[Dict[str, Any]], wiring: str, firmware: Any = None) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """What a DAC run is handed of a kept record, and why nothing when nothing: a record that stands current (or current
    with points left out) only, without the optional parts kept from another firmware than the unit's (each left out
    on its own, as standing() says)."""
    if not fig:
        return None, "The analyzer is not characterised for these inputs: DAC figures are not judged against it."
    if str(fig.get("wiring") or "unbalanced") != str(wiring):
        # a record of the other wiring is never handed over, whatever asked for it (one that says no wiring was made
        # with unbalanced inputs, as every record was before balanced inputs were characterised)
        return None, "The analyzer is not characterised for these inputs: DAC figures are not judged against it."
    st = standing(fig, wiring, firmware=firmware)
    if st["state"] == "none":
        return None, "The analyzer is not characterised for these inputs: DAC figures are not judged against it."
    if st["state"] not in ("current", "skipped"):
        return None, ("The analyzer's characterisation for these inputs is out of date (" + st["words"].rstrip(".")
                      + "), so DAC figures are not judged against it: characterise it again.")
    if "sharedNoise" in fig:                           # nothing of a DAC run reads it yet: what a run stores stays as it was
        fig = {k: v for k, v in fig.items() if k != "sharedNoise"}
    gone = _other_firmware(fig, firmware, OPTIONAL_STEPS)
    if not gone:
        return fig, None
    out = copy.deepcopy(fig)
    for k in gone:
        for f in OPTIONAL_FIGURES[k]:
            out.pop(f, None)
        out.get("parts", {}).pop(k, None)
    out["stepsRun"] = [k for k in out.get("stepsRun") or [] if k not in gone]
    return out, None


def standing(fig: Optional[Dict[str, Any]], wiring: str, firmware: Any = None) -> Dict[str, Any]:
    """How the characterisation kept for one wiring stands, for the welcome card and the Analyzer page: {wiring,
    state, made, rates, words, short, action}. state: "current" (every required part kept, by this version, with this
    firmware, covering every range, rate and channel), "outOfDate" (made by a version that read less, a part not run, a
    range, rate or channel missing, or made with another firmware than `firmware`, the unit's now), "skipped" (made,
    with points left out: above the level played to, the polarity), "none" or "notBuilt" (a wiring this version
    cannot characterise: none since 0.51.0). words: the whole standing in one line (a DAC run's note quotes it); short: the one line of what was
    skipped; why: each reason it is out of date, apart (the card's cell; [] otherwise); action: what it offers ("view",
    "again", "characterise" or None)."""
    W = wiring[0].upper() + wiring[1:]
    if wiring not in BUILT_WIRINGS:
        return {"wiring": wiring, "state": "notBuilt", "made": None, "rates": [], "short": None, "action": None,
                "why": [],
                "words": f"{W}: not supported in this version, which cannot characterise {wiring} inputs for DAC "
                         f"measurements. DAC readings with {wiring} inputs run, but read 'not judged'."}
    if not fig:
        return {"wiring": wiring, "state": "none", "made": None, "rates": [], "short": None, "action": "characterise",
                "why": [],
                "words": f"{W}: not characterised. DAC readings with {wiring} inputs will read 'not judged' until it is."}
    rates = sorted({int(str(k).split("|")[1]) for k in (fig.get("noiseDbv") or {})})
    made = fig.get("made")
    if not whole(fig):
        # a record without every required part is not a characterisation (the owner's decision, 16 December 2026):
        # what it holds is said, never "characterised, out of date"
        held = [PART_NAMES[k] for k in STEP_KEYS if k in (fig.get("stepsRun") or [])]
        own = fig.get("rate")
        at = f" at {_rates_words([int(own)])}" if own else ""
        return {"wiring": wiring, "state": "none", "made": None, "rates": rates, "short": None, "action": "characterise",
                "why": [], "words": f"{W}: not characterised{at}" + (f" (only {list_words(held)} saved there)" if held else "")
                + f". DAC readings with {wiring} inputs will read 'not judged' until it is."}
    when = f"characterised {_day(made)}" if made else "characterised"
    at = f", at {_rates_words(rates)}" if rates else ""
    ran = set(fig.get("stepsRun") or [])
    # a figure of the current version is lacking only where the part that reads it was kept (a part not run is said so)
    lacks = [(what, then) for key, what, then in CURRENT_FIGURES if key not in fig and _step_of_figure(key) in ran]
    if _harmonics_count(fig) and not _harmonics_whole(fig):
        lacks.insert(0, (f"harmonics 2 to {HARMONICS[-1]} on both inputs", "997 Hz THD+N is not judged"))
    not_run = [k for k in REQUIRED_STEPS if k not in ran]
    parts = fig.get("parts") or {}
    # the required parts decide: each made with the firmware the unit runs now, and that known on both sides; an
    # optional part from another firmware is left out on its own, said as skipped
    other_fw = sorted(set(_other_firmware(fig, firmware, REQUIRED_STEPS).values()))
    opt_fw = _other_firmware(fig, firmware, OPTIONAL_STEPS)
    fw_unknown = [k for k in REQUIRED_STEPS if k in ran and not (isinstance(parts.get(k), dict)
                                                                 and parts[k].get("firmware") is not None)]
    why = []
    if lacks:
        why.append(f"before this version read {lacks[0][0]}: {lacks[0][1]} until it is made again")
    if not_run:
        why.append("not run: " + ", ".join(not_run))
    else:
        why += _coverage(fig)
    if firmware == FIRMWARE_UNREAD:
        why.append("this unit's firmware can't be read, so it can't be told the record was made with it")
    elif other_fw:
        why.append(f"made with firmware {', '.join(other_fw)}, and this unit now runs {firmware}")
    elif fw_unknown:
        why.append("the firmware it was made with is not known")
    if why:
        # words: as a DAC run's note quotes them (unchanged); why: each reason apart, for the card's cell, which says
        # "saved" (the owner, 16 December 2026)
        return {"wiring": wiring, "state": "outOfDate", "made": made, "rates": rates, "short": None, "action": "again",
                "why": [x.replace("no harmonics kept", "no harmonics saved") for x in why],
                "words": f"{W}: {when}{at}, " + "; ".join(why) + "."}
    skipped = []
    levels = _above_levels(fig)
    missing = ["levels above " + " and ".join(_dbv_words(lv) for lv in levels)] if levels else []
    pol = fig.get("polarity") if isinstance(fig.get("polarity"), dict) else {}
    inv = [c for c in CHANNELS if pol.get(c) == "inverting"]
    unseen = [c for c in CHANNELS if pol and pol.get(c) is None]
    if not fig.get("polarityKnown") and not inv and not unseen:
        missing.append("channel polarity")
    if missing:
        how = (["choose a louder level"] if levels else []) + (["tick Polarity"] if "channel polarity" in missing else [])
        skipped.append("Not measured: " + ", and ".join(missing) + ". In Characterise, " + " and ".join(how)
                       + (" to measure them" if len(missing) > 1 or levels else " to measure it"))
    if inv:
        skipped.append("Polarity: " + " and ".join("IN " + c for c in inv) + " read inverted; check the cell's wiring and "
                       "characterise again")
    if unseen:
        skipped.append("Polarity: " + " and ".join("IN " + c for c in unseen) + " saw no cell; characterise again")
    names = {"rate-wait": "the sample-rate settling time", "polarity": "the polarity"}
    for k, fw in opt_fw.items():
        skipped.append(f"{names[k]} left out: made with firmware {fw}, and this unit now runs {firmware}")
    # the loopback's figures are held at the rate the record was made at; only its noise covers the others
    own = fig.get("rate")
    if own and rates and [int(r) for r in rates] != [int(own)]:
        at = f", at {_rates_words([int(own)])} (its noise at {_rates_words(rates)})"
    elif own:
        at = f", at {_rates_words([int(own)])}"
    base = f"{W}: {when}{at}. DAC readings with {wiring} inputs are judged against it."
    short = (" ".join(x[0].upper() + x[1:] + ("" if x.endswith(".") else ".") for x in skipped)) if skipped else None
    return {"wiring": wiring, "state": "skipped" if skipped else "current", "made": made, "rates": rates,
            "short": short, "action": "view", "why": [], "words": base}


# Plain estimates of how long each part of the sheet takes with its rewiring, minutes (the program's own figures, said
# as estimates): replaced by this unit's own once a run has kept the part's time (its `parts` record, seconds).
# (0.53.0: "rate-wait" 9 minutes, the clock timed at each rate too: about a minute a rate, with its two changes, the
# 10 s held at the other rate, the readings until THD+N has held steady for 10 s, and the wait that follows from them)
PART_MINUTES = {"unbalanced": 6.0, "balanced": 6.0, "shorted": 2.0, "baseline": 3.0, "rate-wait": 9.0, "polarity": 1.0}
PART_STEPS = {"unbalanced": ("shorted", "loopback", "swap"), "balanced": ("shorted", "loopback", "swap"),
              "shorted": ("shorted",), "rate-wait": ("rate-wait",), "polarity": ("polarity",)}


def part_minutes(fig: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{part: {minutes, measured}} for the sheet: from the kept record's per-step times where every step of the part
    has one, else the plain estimate (measured false)."""
    parts = (fig or {}).get("parts") or {}
    out = {}
    for k, m in PART_MINUTES.items():
        steps = PART_STEPS.get(k, ())
        secs = [((parts.get(st) or {}).get("seconds")) for st in steps]
        if steps and all(isinstance(x, (int, float)) and x > 0 for x in secs):
            out[k] = {"minutes": round(sum(secs) / 60.0 + 0.5 * len(steps), 1), "measured": True}
        else:
            out[k] = {"minutes": m, "measured": False}
    return out


# The whole run at every rate (the owner, 16 December 2026): plain estimates, minutes, of each part with its rewiring,
# per rate where it is read at each rate (loopback, swap, baseline), else once (the program's own figures, said as
# estimates); replaced by this unit's own once a run has saved the part's time at each rate.
RUN_MINUTES = {"shorted": 2.0, "loopback": 3.0, "swap": 1.0, "baseline": 3.0, "rate-wait": 9.0, "polarity": 1.0,
               "check384": 1.5}
PER_RATE_PARTS = ("loopback", "swap", "baseline")


def rate_changes(ticked: Sequence[str], start: int) -> List[int]:
    """Every change of rate a run with these ticks makes from `start`, in order (each its destination): see
    plan_changes."""
    return [r for r, _w in plan_changes(ticked, start)]


def plan_changes(ticked: Sequence[str], start: int) -> List[Tuple[int, bool]]:
    """Every change of rate a run with these ticks makes from the rate the analyzer is at, in order (each a
    destination), as run() and the controller make them: the shorted inputs' noise (ending at 192 kHz before the
    384 kHz check's part, or that part first at 192 kHz), the 384 kHz part (to 384 kHz and back), the loopback stop
    (the loopback, the swap's straight reading, the unbalanced baseline), the settling times (each rate's change, then
    the clock's away and back), the swap, the balanced
    baseline, the way back, and back to 384 kHz for a run started there. ticked: the sheet's keys ("unbalanced" or
    "balanced", "shorted", "baseline:<wiring>", "rate-wait", "polarity", "check384"). A balanced run's stops are the
    same, on its balanced loopback, with an unbalanced baseline read after its swap."""
    t = set(ticked)
    # the wiring the DAC characterisation is for ("balanced" ticked: the balanced procedure, on its own loopback), and
    # the baseline read on that loopback (`here`) or, for the other wiring, on its own after the swap
    wiring = "balanced" if "balanced" in t else "unbalanced"
    shorted = wiring in t or "shorted" in t
    loopback = swap = wiring in t
    wait = "rate-wait" in t
    base = next((k.split(":", 1)[1] for k in t if k.startswith("baseline:")), None)
    here = base == wiring
    c384 = "check384" in t and shorted
    seq: List[Tuple[int, bool]] = []
    cur = int(start)

    def go(r: int, waited: bool = True) -> None:
        # (waited: the job waits out the settling after it; the settling times' own changes are read straight after)
        nonlocal cur
        if int(r) != cur:
            seq.append((int(r), waited))
            cur = int(r)
    rate0 = cur if cur in CHAR_RATES else 192000
    go(rate0)
    if shorted:
        if c384 and cur == 192000:
            go(384000)
            go(192000)
            c384 = False
        for r in noise_order(cur, 192000 if c384 else None):
            go(r)
        if c384:
            go(192000)
            go(384000)
            go(192000)
    if loopback or swap or wait or here:
        if loopback or swap or here:
            for r in order_from(CHAR_RATES, cur):
                go(r)
        if wait:
            back = cur
            for r in CHAR_RATES:
                other = next((x for x in CHAR_RATES if x != r), None)
                if cur == r and other is not None:     # (a change into r is what is timed: with one rate, none is made)
                    go(other, False)
                go(r, False)
                go(BL.relock_away(r), False)           # (0.53.0) the clock timed too: away and back, read straight after
                go(r, False)
            go(back)
    if swap:
        for r in order_from(CHAR_RATES, cur):
            go(r)
    if base is not None and not here:
        for r in order_from(CHAR_RATES, cur):
            go(r)
    go(rate0)
    if int(start) == 384000:
        go(384000)
    return seq


def run_plan(ticked: Sequence[str], start: int, part_min: Dict[str, Dict[str, Any]],
             waits_s: Dict[int, float]) -> Dict[str, Any]:
    """The time the sheet states for a run with these ticks from the rate the analyzer is at: its changes of rate (the
    way back included), each with that destination's own wait (waits_s; a wait timed at zero is zero), and the parts'
    own times (part_min, run_minutes: measured without the waits, so none is counted twice). {changes, waitMinutes,
    minutes, measured, everyRate}."""
    seq = plan_changes(ticked, start)
    # (no wait counted that the run skips: the settling times read straight after their own changes)
    wait = sum(float(waits_s.get(int(r), waits_s.get(0, 0.0)) or 0.0) for r, waited in seq if waited) / 60.0
    keys = [k.split(":", 1)[0] for k in ticked]
    parts = [part_min[k] for k in keys if k in part_min]
    every = any(k in ("unbalanced", "balanced", "shorted", "baseline", "rate-wait") for k in keys)
    return {"changes": len(seq), "waitMinutes": round(wait, 1), "minutes": round(sum(p["minutes"] for p in parts) + wait, 1),
            "measured": bool(parts) and all(p["measured"] for p in parts), "everyRate": every}


# The parts whose times a record keeps for its own wiring beside the DAC characterisation: a balanced run's sheet times
# them from the balanced records (run_minutes' byWiring), an unbalanced run's from the unbalanced ones.
WIRING_PARTS = ("shorted", "rate-wait", "polarity")


def run_minutes(figs_at: Dict[int, Optional[Dict[str, Any]]], relock_s: float,
                base_s: Optional[Dict[str, List[Optional[float]]]] = None,
                c384_s: Optional[float] = None,
                figs_bal: Optional[Dict[int, Optional[Dict[str, Any]]]] = None) -> Dict[str, Dict[str, Any]]:
    """{part: {minutes, measured}} for the sheet, each the whole run's at every rate (CHAR_RATES): "unbalanced" (the
    shorted inputs once, the loopback and the swap at each rate), "shorted", "baseline" (at each rate), "rate-wait",
    "polarity", "check384" (the 384 kHz check with nothing playing); and "rateChange" {minutes}: each change of rate's
    wait (the driver's relock wait, relock_s), which the sheet counts for the stages ticked. figs_at: each rate's record
    (its parts' seconds, where saved). figs_bal: each rate's record for balanced inputs, which gives "balanced" (the
    balanced procedure, timed as "unbalanced" is from its own records) and "byWiring" {"balanced": {part: ...}}: the
    parts each wiring's record times on its own (WIRING_PARTS), from the balanced records, for a balanced run's sheet."""
    if figs_bal is not None:
        out_b = run_minutes(figs_at, relock_s, base_s, c384_s)
        bal = run_minutes(figs_bal, relock_s, base_s, c384_s)
        out_b["balanced"] = bal["unbalanced"]
        out_b["byWiring"] = {"balanced": {k: bal[k] for k in WIRING_PARTS}}
        return out_b
    def secs(step: str, rate: Optional[int] = None) -> Optional[float]:
        for r, f in figs_at.items():
            if rate is not None and r != rate:
                continue
            x = (((f or {}).get("parts") or {}).get(step) or {}).get("seconds")
            if isinstance(x, (int, float)) and x > 0:
                return float(x)
        return None

    def part(step: str) -> Tuple[float, bool]:
        if step == "baseline":
            # (each wiring's own at each rate, where a run saved its time: the larger of the two wirings)
            got = [v for v in (base_s or {}).values() if v and all(isinstance(x, (int, float)) and x > 0 for x in v)]
            if got:
                return max(sum(v) for v in got) / 60.0 + 0.5, True
            return RUN_MINUTES[step] * len(CHAR_RATES), False
        if step == "check384":
            return ((c384_s / 60.0 + 0.5, True) if isinstance(c384_s, (int, float)) and c384_s > 0
                    else (RUN_MINUTES[step], False))
        if step in PER_RATE_PARTS:
            got = [secs(step, r) for r in CHAR_RATES]
            if all(x is not None for x in got):
                return sum(got) / 60.0 + 0.5, True
            return RUN_MINUTES[step] * len(CHAR_RATES), False
        x = secs(step)
        return (x / 60.0 + 0.5, True) if x is not None else (RUN_MINUTES[step], False)
    out: Dict[str, Dict[str, Any]] = {}
    sh, lb, sw = part("shorted"), part("loopback"), part("swap")
    out["unbalanced"] = {"minutes": round(sh[0] + lb[0] + sw[0], 1), "measured": sh[1] and lb[1] and sw[1]}
    for k in ("shorted", "baseline", "rate-wait", "polarity", "check384"):
        m, meas = part(k)
        out[k] = {"minutes": round(m, 1), "measured": meas}
    out["rateChange"] = {"minutes": round(float(relock_s) / 60.0, 2), "measured": False}
    return out


# What the readout's "Not read, and why" table calls each kind of point (the window has no codes or clause numbers).
KIND_WORDS = {"harmonics": "harmonics", "lowFreq": "low-frequency second harmonic", "imd": "modulation distortion",
              "rangeSteps": "range steps", "closeIn": "close-in skirt", "clip": "clip points", "swap": "the inputs' difference",
              "rateWait": "the sample-rate settling time"}
# (a range step above the level played is tried with a quieter tone, not left out: said so where the table lists it;
# one that then overloaded is also a failure row of its own)
ABOVE_KIND_WORDS = dict(KIND_WORDS, rangeSteps="range steps, tried with a quieter tone instead")


def _above_groups(fig: Dict[str, Any]) -> List[Tuple[Optional[float], List[Dict[str, Any]]]]:
    """The points left out above the level played to, grouped by the level of the part that left them out (its own,
    not the record's), lowest first."""
    parts = fig.get("parts") or {}
    groups: Dict[Optional[float], List[Dict[str, Any]]] = {}
    if parts and any((p or {}).get("above") for p in parts.values()):
        for k in STEP_KEYS:
            p = parts.get(k) or {}
            if p.get("above"):
                lv = p.get("ceilingDbv")
                groups.setdefault(None if lv is None else float(lv), []).extend(p["above"])
    elif fig.get("aboveCeiling"):
        lv = fig.get("ceilingDbv")
        groups[None if lv is None else float(lv)] = list(fig["aboveCeiling"])
    return sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0] or 0.0))


def _above_levels(fig: Dict[str, Any]) -> List[float]:
    return [lv if lv is not None else 0.0 for lv, _ in _above_groups(fig)]


FAIL_FIX = {"noise": "Check the shorting caps, then run the shorted inputs again",
            "swap": "Check the loopback cables, then run the swap again",
            "polarity": "Hold the cell on each input in turn, then run the polarity again"}


def _gen_left_fix(kinds) -> str:
    """What stands in for the points the generator's own limit leaves out: harmonics hold the nearest figure measured
    (dac.capture._by_under, context only), a clip point not reached keeps its starting value."""
    out = "Nothing: the generator cannot play these tones cleanly or loudly enough."
    if "harmonics" in kinds:
        out += " Nearer a range's top, the nearest harmonics measured stand in, as context only."
    if "clip" in kinds:
        out += (" A clip point not reached keeps its starting value, the range's name plus "
                + _W.db(_T.RANGE_CLIP_ABOVE_NAME_DB) + ".")
    return out.rstrip(".")


def not_read_rows(fig: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """"Not read, and why" as a short table, grouped by cause (the owner): [{cause, what, fix}], three
    causes in the usual case: the level the run played to, the generator's own limit, and what was not asked for."""
    if not fig:
        return []
    rows: List[Dict[str, str]] = []
    for lvl, above in _above_groups(fig):
        kinds: Dict[str, int] = {}
        for a in above:
            kinds[a.get("step") or "?"] = kinds.get(a.get("step") or "?", 0) + 1
        need = _ceiling_to(max(float(a["toneDbv"]) for a in above))
        rows.append({"cause": "The level this run played to" + (f", {_dbv_words(lvl)}" if lvl is not None else ""),
                     "what": "; ".join(f"{ABOVE_KIND_WORDS.get(k, k)}: {n} point{'s' if n != 1 else ''}" for k, n in kinds.items()),
                     "fix": _sheet_level_words(min(need, SHEET_LEVELS_DBV[-1])).replace(", chosen on the sheet, reads "
                                                                                       "them", " in Characterise")})
    # the points that failed to read, each cause its own row: never "not asked for"
    fails: Dict[str, List[Dict[str, Any]]] = {}
    for k in STEP_KEYS:
        for f in ((fig.get("parts") or {}).get(k) or {}).get("failures") or []:
            fails.setdefault(f.get("why") or "overloaded", []).append(f)
    for why, fs in fails.items():
        kinds = {}
        for f in fs:
            kinds.setdefault(f.get("what") or "?", []).append(f.get("where") or "")
        rows.append({"cause": "An input " + why if why == "overloaded" else why[0].upper() + why[1:],
                     "what": "; ".join(f"{KIND_WORDS.get(k, k)}: " + ", ".join(w for w in v if w)
                                       for k, v in kinds.items()),
                     "fix": FAIL_FIX.get(next(iter(kinds)), "Check the loopback cables, then run that part again")})
    ran = set(fig.get("stepsRun") or [])
    pol = fig.get("polarity") or {}
    if "polarity" in ran and not fig.get("polarityKnown"):
        said = [f"IN {c} saw no cell" if pol.get(c) is None else f"IN {c} read it downward"
                for c in CHANNELS if pol.get(c) != "non-inverting"]
        rows.append({"cause": "The polarity check didn't read the cell as it should",
                     "what": "the polarity: " + "; ".join(said), "fix": FAIL_FIX["polarity"]})
    every = [g for p in (fig.get("parts") or {}).values() for g in (p.get("genLeft") or [])]
    gen = [g for g in every if not g.get("held")]
    for g in (g for g in every if g.get("held")):      # (balanced inputs: the procedure's own hold, _gen_top_of)
        rows.append({"cause": "Not reached: the balanced procedure plays no more than "
                     + _dbv_words(float(g.get("topDbv") or 0.0)) + " across the inputs, as the unbalanced one does",
                     "what": f"{KIND_WORDS.get(g['what'], g['what'])}: " + ", ".join(g.get("where") or []),
                     "fix": "Nothing: a clip point not reached keeps its starting value, the range's name plus "
                            + _W.db(_T.RANGE_CLIP_ABOVE_NAME_DB)})
    if gen:
        rows.append({"cause": "The generator's own limit",
                     "what": "; ".join(f"{KIND_WORDS.get(g['what'], g['what'])}: " + ", ".join(g.get("where") or [])
                                       for g in gen),
                     "fix": _gen_left_fix({g.get("what") for g in gen})})
    asked = []
    if "polarity" not in ran and not fig.get("polarityKnown"):
        asked.append("the polarity")
    if "rate-wait" not in ran and not fig.get("waitsS"):
        asked.append("the sample-rate settling time")
    elif "rate-wait" in ran and not fig.get("waitsS"):
        rows.append({"cause": "The sample-rate settling time couldn't be timed", "what": "the sample-rate settling time",
                     "fix": "Tick Sample-rate settling time in Characterise again"})
    missing = list(fig.get("missingRates") or [])
    if missing and "shorted" in ran:
        rows.append({"cause": "This run couldn't change the analyzer's rate", "what": f"noise at {_rates_words(missing)}",
                     "fix": "Run the shorted inputs again"})
    elif missing:
        asked.append(f"noise at {_rates_words(missing)}")
    asked += [{"shorted": "the shorted inputs' noise", "loopback": "the loopback", "swap": "the swap"}[k]
              for k in REQUIRED_STEPS if k not in ran]
    if asked:
        rows.append({"cause": "Not asked for, or not run", "what": "; ".join(asked), "fix": "Tick it in Characterise"})
    return rows


# --- Is this wiring characterised at this rate, for this kind, and since when (the owner, 16 December 2026) -----------

KINDS = ("analogue", "dac")      # the baseline (for analogue measurements), the characterisation (for DAC measurements)
# a DAC measurement captured at 384 kHz has no loopback record of its own rate: the analyzer never plays there
NOT_AT_384 = "Capture only: the analyzer does not play at 384 kHz, so it cannot be characterised at this rate."


def dac_rate_state(fig: Optional[Dict[str, Any]], wiring: str, rate: int, firmware: Any = None) -> Dict[str, Any]:
    """The DAC characterisation of one wiring at one capture rate, from that rate's own record only (never another
    rate's): {kind "dac", wiring, rate, state, made, why [reasons apart], short (what was skipped), words}. state:
    "current", "skipped" (current, with points left out), "outOfDate", "partial" (only the shorted inputs' noise or
    the waits, another rate's run or a run stopped before the loopback: not characterised), "none", "notBuilt"
    (a wiring this version cannot characterise: none since 0.51.0) or "notSupported" (a rate the analyzer does not play
    at: 384 kHz)."""
    out = {"kind": "dac", "wiring": wiring, "rate": int(rate), "made": None, "why": [], "short": None}
    # the rate first: at 384 kHz nothing is ever characterised, whatever the wiring
    if int(rate) not in CHAR_RATES:
        return dict(out, state="notSupported", words=NOT_AT_384)
    if wiring not in BUILT_WIRINGS:
        return dict(out, state="notBuilt", words=f"Not supported in this version for {wiring} inputs.")
    if not fig:
        return dict(out, state="none", words=f"Not characterised at {_rates_words([int(rate)])}.")
    ran = [k for k in STEP_KEYS if k in (fig.get("stepsRun") or [])]
    made_of = {k: ((fig.get("parts") or {}).get(k) or {}).get("made") or fig.get("made") for k in ran}
    if not whole(fig):
        # "Characterised" only with every required part read there (the loopback, the swap, the shorted inputs)
        return dict(out, state="partial", steps=ran, partsMade=made_of, made=fig.get("made"),
                    words=f"Not characterised at {_rates_words([int(rate)])}: only "
                    + list_words([PART_NAMES[k] for k in ran]) + " saved there.")
    st = standing(fig, wiring, firmware=firmware)
    return dict(out, state=st["state"], made=st["made"], why=list(st.get("why") or []), short=st.get("short"),
                steps=ran, partsMade=made_of, words=st["words"])


def whole(fig: Optional[Dict[str, Any]]) -> bool:
    """Whether a record holds every part DAC readings are judged against all of (REQUIRED_STEPS), as read."""
    ran = set((fig or {}).get("stepsRun") or [])
    return bool(fig) and all(k in ran for k in REQUIRED_STEPS)


def base_rate_state(entry: Optional[Dict[str, Any]], wiring: str, rate: int) -> Dict[str, Any]:
    """The baseline (for analogue measurements) of one wiring at one rate, from that rate's own entry only: {kind
    "analogue", wiring, rate, state ("current", "flagged", "none"), made, flags, why}. An entry holding only the
    settling wait timed there is no baseline."""
    out = {"kind": "analogue", "wiring": wiring, "rate": int(rate), "made": None, "flags": [], "why": []}
    if not entry or entry.get("relockOnly") or not (entry.get("floors") and entry.get("thd")):
        return dict(out, state="none")          # (its measured figures, not only its metadata)
    flags = list(entry.get("flags") or [])
    what = [{"noise": "noise", "thd": "distortion"}.get(f, f) for f in flags]
    return dict(out, state="flagged" if flags else "current", made=entry.get("at"), flags=flags,
                why=([f"its {list_words(what)} failed {'its' if len(what) == 1 else 'their'} limit or a healthy analyzer’s "
                      "figures; analogue results are still set against it"] if flags else []))
