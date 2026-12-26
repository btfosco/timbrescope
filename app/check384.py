"""384 kHz capture's own check, for the analyzer connected (the owner, 15 December 2026: "add a characterization
loopback validation check for it, and gray it out if either: (a) char fails on it; (b) no char has ever been run";
and, told that the analyzer cannot play at that rate, "the analyzer needs to have a DAC attached for char in order to
ungray the 384k capture").

The analyzer captures at 384 kHz but never plays there (qa403's capture-only rule, unchanged): played at that rate its
outputs gave garbage that tripped its protection relay (docs/bench-log.md, 22 November 2026). So the check has two
parts, each run on its own, each with its prompt:

- **Nothing playing** ("quiet"): the inputs shorted, as the characterisation's shorted step. For every input range,
  the noise read at 384 kHz against the noise read at 192 kHz in the same bands (20 Hz to 20 kHz, and to 80 kHz); the
  largest line from 20 to 192 kHz at 384 kHz against the floor round it; a continuous capture of STREAM_S at 384 kHz
  with no block lost or short; and the true rate, from when its blocks arrived (dac.capture.rate_from_arrivals).
- **With a DAC** ("dac"): a DAC this computer plays to, on the DAC hookup confirmed as for any DAC test, played by the
  DAC routes that exist (app.dacsource: the test files a person plays or the computer plays, or the audio device). A
  997 Hz tone read at 192 kHz and then at 384 kHz: the level, the frequency (so the rate is what it says) and THD+N to
  20 kHz agree; a 19.1 kHz tone for the level alone. The analyzer's outputs stay silent throughout.

384 kHz capture is offered for an analyzer whose check passed in both parts with the firmware it runs now (state()).
The check is kept beside the unit's characterisation (app.baseline's file, under the unit's serial, key KEY), by the
same rules: another unit has its own, and a part kept from other firmware counts as not made.

Every figure here is read by the program's own method; the tolerances are the program's own starting values, each
with where it comes from (TOLERANCES), for the owner to change.
"""
from __future__ import annotations

import copy
import csv
import io
import math
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import capture as _CP
from dac import text as _W
from dac import thresholds as _T
from qa403 import protocol as _P
from qa403.acquisitions import acquiring, counted

from . import baseline as BL
from . import lost as LO

KEY = "check384"                       # its place under the unit's entry in the characterisation's part of the file
PARTS = ("quiet", "dac")
PART_NAMES = {"quiet": "Part 1 of 2 (nothing playing)", "dac": "Part 2 of 2 (with a DAC)"}
PART_HINTS = {"quiet": "Inputs shorted: noise, the largest line, lost blocks and the true rate.",
              "dac": "A DAC’s tone read at 192 and 384 kHz: they must agree."}
RATE = _P.CAPTURE_RATE                 # 384 kHz
BESIDE = 192000                        # the rate each figure is read against
RANGES = _P.INPUT_RANGES_DBV
FIRMWARE_UNREAD = "unread"             # the firmware of a connected unit that can't be read (as the characterisation's)

# --- What part A reads, and its limits ---------------------------------------------------------------------------
QUIET_RECORD_S = 1.4                   # each range's record at each rate, as the characterisation's noise records
NOISE_BLOCK_S = 0.17                   # Hann blocks of about this length, half overlapped, power averaged (as there)
BANDS_HZ = ((20.0, 20000.0), (20.0, 80000.0))
# the noise at 384 kHz may differ from the noise at 192 kHz, in the same band, by this much at most: the
# characterisation's own tolerance of a loopback figure (dac.thresholds.LOOPBACK_TOL_DB); the bench run of
# 22 November found the noise the same at 48, 96, 192 and 384 kHz
NOISE_TOL_DB = _T.LOOPBACK_TOL_DB
LINE_BAND_HZ = (20000.0, 192000.0)     # where a stray line is looked for: above the audio band, to half of 384 kHz
LINE_SEGMENT_HZ = 1000.0               # the floor round a line: the median of the bins within this stretch
# the largest line's level (its power summed over its lobe) in dB re the full scale of the range it was read on: at
# most this. The owner's decision of 16 December 2026: far under what a DAC's out-of-band products read at
LINE_LIMIT_DB = -100.0
LINE_LOBE_BINS = 2                     # a line's lobe: the bins this far either side of its peak (Hann's main lobe)
# a continuous capture this long at 384 kHz loses no block: the bench run of 22 November lost none in 22 s
STREAM_S = 20.0
STREAM_BLOCK = 32768
LOST_BLOCKS_MOST = 0
# the true rate from the blocks' arrivals within this of 384 kHz, judged where its uncertainty is within it: a coarse
# guard (the owner's decision of 16 December 2026), a wrong rate being out by thousands of ppm or by half; the precise
# proof of the rate is part B's tone frequency
RATE_TOL_PPM = 1000.0
# --- What part B reads, and its limits ---------------------------------------------------------------------------
TONE_HZ = 997.0                        # [AES17 3.12.1]: the DAC tests' own tone
TONE_DB_RE_L1 = -1.0                   # dB re the DAC's maximum level, as Level & distortion's -1 dB tone
HIGH_HZ = 19100.0                      # the out-of-band test's one high tone (app.dacsource.WIDE_HZ): near 20 kHz
HIGH_DB_RE_L1 = -20.0                  # as the pass band's stepped tones
THDN_BAND_HZ = (20.0, 20000.0)
# the level read at 384 kHz within this of the level read at 192 kHz: two readings may differ by three times their
# repeatability, 0.1 dB over minutes (dac.thresholds.LEVEL_EARLIER_DOUBT_TIMES, LEVEL_REPEAT_MINUTES_DB)
LEVEL_TOL_DB = _T.LEVEL_EARLIER_DOUBT_TIMES * _T.LEVEL_REPEAT_MINUTES_DB
# the tone's frequency read at 384 kHz against 192 kHz: the bench read every rate within 9 ppm of the computer's
# clock; the DAC's clock is the same for both readings, so they differ only by the analyzer's rate
HZ_TOL_PPM = 100.0
# THD+N to 20 kHz read at both rates: the characterisation's own tolerance of a loopback figure
THDN_TOL_DB = _T.LOOPBACK_TOL_DB
GUARD_HZ = _T.GUARD_HZ                 # THD+N leaves out this much round the tone, as the DAC tests do (a slow wander)
# before anything is compared, part B's readings are held to what the DAC was asked to play (could not be read else):
TONE_FIND_PPM = 1000.0                 # the 997 Hz tone found at 192 kHz within this of 997 Hz
TONE_SEARCH_PPM = 2000.0               # the tone is looked for this far either side of where it is asked
TONE_EXPECT_DB = 6.0                   # its level within this of the level expected from the DAC's checked maximum
TONE_CLEAR_DB = 40.0                   # standing this far over the rest to 20 kHz
CHANNEL_APART_DB = 40.0                # the left channel played alone: IN R at least this far under IN L
# the 19.1 kHz tone's level against the 997 Hz tone's, on each input at 192 kHz, within this of what was asked (19 dB
# lower): a DAC's own response at 19.1 kHz moves it by a fraction of a dB; more than this, what was read is not the tone
HIGH_LEVEL_MARGIN_DB = 6.0
FIT_MOST = 1 << 20                     # a tone is fitted over this many frames at most (2.7 s at 384 kHz): bounded work

TOLERANCES: List[Dict[str, Any]] = [
    {"name": "NOISE_TOL_DB", "figure": "Noise at 384 kHz against 192 kHz", "value": NOISE_TOL_DB, "unit": "dB",
     "from": "the characterisation's own tolerance of a loopback figure; the bench found the noise the same at every rate"},
    {"name": "LINE_LIMIT_DB", "figure": "Largest line, 20 to 192 kHz", "value": LINE_LIMIT_DB, "unit": "dB re full scale",
     "from": "the owner's starting value: far under what a DAC's out-of-band products read at"},
    {"name": "STREAM_S", "figure": "Time captured without a break", "value": STREAM_S, "unit": "s",
     "from": "the bench lost no block in 22 s at 384 kHz"},
    {"name": "LOST_BLOCKS_MOST", "figure": "Blocks lost or short", "value": LOST_BLOCKS_MOST, "unit": "",
     "from": "none may be lost: a lost block is a gap in what is read"},
    {"name": "RATE_TOL_PPM", "figure": "True rate", "value": RATE_TOL_PPM, "unit": "ppm",
     "from": "a coarse guard: a wrong rate is out by thousands or by half; the tone frequency is the precise proof"},
    {"name": "LEVEL_TOL_DB", "figure": "Tone level, 384 against 192 kHz", "value": LEVEL_TOL_DB, "unit": "dB",
     "from": "three times a level's repeatability over minutes (0.1 dB at 192 kHz)"},
    {"name": "HZ_TOL_PPM", "figure": "Tone frequency, 384 against 192 kHz", "value": HZ_TOL_PPM, "unit": "ppm",
     "from": "the bench read every rate within 9 ppm of the computer's clock; the DAC's clock is common to both"},
    {"name": "THDN_TOL_DB", "figure": "THD+N to 20 kHz, 384 against 192 kHz", "value": THDN_TOL_DB, "unit": "dB",
     "from": "the characterisation's own tolerance of a loopback figure"},
    {"name": "CHANNEL_APART_DB", "figure": "Left channel alone", "value": -CHANNEL_APART_DB, "unit": "dB",
     "from": "a channel swapped shows at once: the right input reads the tone at full level"},
]

# Each figure's hint, twelve words at most, shown under its name in the window
FIGURE_HINTS = {
    "Noise, 20 Hz to 20 kHz": "384 kHz noise minus 192 kHz noise, per range, inputs shorted.",
    "Noise, 20 Hz to 80 kHz": "384 kHz noise minus 192 kHz noise, per range, to 80 kHz.",
    "Largest line, 20 to 192 kHz": "Largest line, 20 kHz to 192 kHz, re the range’s full scale.",
    "Blocks lost or short": "Gaps in 20 s captured at 384 kHz without a break.",
    "True rate": "A coarse guard: how far the true rate is from 384 kHz.",
    "Tone level": "The DAC’s tone level at 384 kHz minus that at 192 kHz.",
    "Tone frequency": "The tone’s frequency at 384 kHz against 192 kHz.",
    "THD+N to 20 kHz": "997 Hz THD+N at 384 kHz minus that at 192 kHz.",
    "Left channel alone": "IN R with the left channel played alone, re IN L.",
}

# What the check does not measure (the bench's open questions, docs/bench-log.md 22 November): said at the end of its
# results, in its report and in its CSV.
NOT_MEASURED = (
    "The response from 86 to 173 kHz: no source here plays a known level there.",
    "The level calibration at 384 kHz, beyond the two tones of part 2 (with a DAC).",
    "How well anything above 192 kHz is kept out (the rejection above half the rate).",
    "The inputs' absolute polarity at 384 kHz.",
)

# The prompts: what to connect, each thing on its own line, and what is read next (as the characterisation's steps).
STEPS = {
    "quiet": {"head": "short all four inputs", "done": "Done: inputs shorted",
              "do": ["Take whatever is on the inputs off them: cables or caps.",
                     "Fit shorting caps: IN L+, IN R+, IN L−, IN R−.",
                     "Leave the outputs unconnected."],
              "reads": "The noise of every input range at 192 and at 384 kHz, then 20 s captured at 384 kHz without "
                       "a break. Nothing plays."},
    "dac": {"head": "connect the DAC as its hookup shows", "done": "Done: the DAC is connected",
            "do": ["Take the shorting caps off the inputs.",
                   "Connect the DAC's outputs to the analyzer's inputs, as the DAC hookup confirmed shows.",
                   "Leave the analyzer's outputs unconnected."],
            "reads": "A 997 Hz tone and a 19.1 kHz tone from the DAC, each read at 192 kHz and then at 384 kHz. The "
                     "analyzer's outputs stay silent."},
}
PROMPT = "check384"                    # the measurement name a prompt carries


# --- Readings ------------------------------------------------------------------------------------------------------

def _pow2_at_least(frames: float) -> int:
    return 1 << max(11, int(math.ceil(math.log2(max(2.0, frames)))))


def _welch(x: np.ndarray, fs: int, block_s: float = NOISE_BLOCK_S) -> Tuple[np.ndarray, np.ndarray]:
    """Power per bin (volts squared, the band's power is the sum of its bins), Hann blocks half overlapped and power
    averaged: (frequencies, power)."""
    x = np.asarray(x, dtype=float)
    blk = 1 << int(round(math.log2(max(2048, block_s * fs))))
    blk = min(blk, 1 << int(math.floor(math.log2(len(x)))))
    w = np.hanning(blk)
    hop = blk // 2
    acc = None
    k = 0
    for s in range(0, len(x) - blk + 1, hop):
        seg = x[s:s + blk]
        X = np.fft.rfft((seg - seg.mean()) * w)
        p = np.abs(X) ** 2
        acc = p if acc is None else acc + p
        k += 1
    pw = acc / k * 2.0 / (blk * float(np.sum(w ** 2)))
    pw[0] *= 0.5
    return np.fft.rfftfreq(blk, 1.0 / fs), pw


def band_dbv(x: np.ndarray, fs: int, lo: float, hi: float) -> Optional[float]:
    """The RMS of x in lo to hi, dBV, from Hann blocks power averaged."""
    f, pw = _welch(x, fs)
    sel = (f >= lo) & (f <= hi)
    tot = float(np.sum(pw[sel]))
    return 10.0 * math.log10(tot) if tot > 0 else None


def largest_line(x: np.ndarray, fs: int) -> Tuple[Optional[float], Optional[float]]:
    """The largest line from LINE_BAND_HZ's start to half the rate: (its frequency, Hz; its level, dBV: its power summed
    over its lobe, LINE_LOBE_BINS either side of its peak)."""
    f, pw = _welch(x, fs)
    sel = np.nonzero((f >= LINE_BAND_HZ[0]) & (f < min(LINE_BAND_HZ[1], fs / 2.0) - LINE_LOBE_BINS * (f[1] - f[0])))[0]
    if not len(sel):
        return None, None
    k = int(sel[np.argmax(pw[sel])])
    p = float(np.sum(pw[max(0, k - LINE_LOBE_BINS):k + LINE_LOBE_BINS + 1]))
    return float(f[k]), (10.0 * math.log10(p) if p > 0 else None)


def _bh4(n: int) -> np.ndarray:
    k = np.arange(n) / n
    return (0.35875 - 0.48829 * np.cos(2 * np.pi * k) + 0.14128 * np.cos(4 * np.pi * k)
            - 0.01168 * np.cos(6 * np.pi * k))


def _sine_fit(x: np.ndarray, fs: int, hz: float, refine: bool = True):
    """The sine nearest hz in x by a least-squares fit (IEEE Std 1057's three- or, refining the frequency, four-parameter
    fit): (a, b, dc, Hz) with x ~ a cos + b sin + dc, or None where the four-parameter fit does not converge."""
    n = len(x)
    t = np.arange(n) / fs
    w0 = 2 * np.pi * hz
    ok = not refine
    for _ in range(8 if refine else 0):
        c, s_ = np.cos(w0 * t), np.sin(w0 * t)
        a, b, dc = np.linalg.lstsq(np.column_stack([c, s_, np.ones(n)]), x, rcond=None)[0]
        J = np.column_stack([c, s_, np.ones(n), t * (-a * s_ + b * c)])
        step = float(np.linalg.lstsq(J, x - (a * c + b * s_ + dc), rcond=None)[0][3])
        if not math.isfinite(step) or abs(step) > 2 * np.pi * hz * TONE_SEARCH_PPM * 1e-6:
            return None
        w0 += step
        if abs(step) < 1e-10 * w0:
            ok = True
            break
    if not ok:
        return None
    c, s_ = np.cos(w0 * t), np.sin(w0 * t)
    a, b, dc = np.linalg.lstsq(np.column_stack([c, s_, np.ones(n)]), x, rcond=None)[0]
    return float(a), float(b), float(dc), float(w0 / (2 * np.pi))


def _bounded(x: np.ndarray) -> np.ndarray:
    """The middle FIT_MOST frames of x at most: the work of a fit bounded whatever the record's length."""
    x = np.asarray(x, dtype=float)
    if len(x) <= FIT_MOST:
        return x
    k = (len(x) - FIT_MOST) // 2
    return x[k:k + FIT_MOST]


def tone_figures(x: np.ndarray, fs: int, hz: float, level_only: bool = False) -> Dict[str, Optional[float]]:
    """A tone near hz in x: its level (dBV), its frequency as read (Hz: so the rate's error shows in it whole) and THD+N
    to 20 kHz (dB against the tone), by the same method at either rate. The tone is looked for TONE_SEARCH_PPM either
    side of hz (the spectrum's peak there), then fitted with four parameters; THD+N is what is left once the fitted
    tone is taken away, in the band, with GUARD_HZ round the tone left out as the DAC tests leave it (a slow wander
    of two free clocks is not distortion). A fit that does not converge gives no figure."""
    x = _bounded(x)
    x = x - x.mean()
    n = len(x)
    none = {"levelDbv": None, "hz": None, "thdnDb": None}
    if n < 4096:
        return none
    w = _bh4(n)
    p = np.abs(np.fft.rfft(x * w)) ** 2
    df = fs / n
    lo_k = max(1, int(math.floor(hz * (1 - TONE_SEARCH_PPM * 1e-6) / df)) - 2)
    hi_k = min(len(p) - 2, int(math.ceil(hz * (1 + TONE_SEARCH_PPM * 1e-6) / df)) + 2)
    k = lo_k + int(np.argmax(p[lo_k:hi_k + 1]))
    a, b, c = (math.log(max(p[k - 1], 1e-300)), math.log(max(p[k], 1e-300)), math.log(max(p[k + 1], 1e-300)))
    d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    fit = _sine_fit(x, fs, (k + d) * df)
    if fit is None:
        return none
    a, b, dc, f = fit
    tone = (a * a + b * b) / 2.0
    out = {"levelDbv": 10.0 * math.log10(tone) if tone > 0 else None, "hz": f, "thdnDb": None}
    if level_only or not tone > 0:
        return out
    t = np.arange(n) / fs
    rest_x = x - (a * np.cos(2 * np.pi * f * t) + b * np.sin(2 * np.pi * f * t) + dc)
    # (Hann blocks long enough that the guard is many bins wide: what wanders within it leaks no further)
    fr, pw = _welch(rest_x, fs, block_s=min(1.0, n / fs / 2.0))
    sel = (fr >= THDN_BAND_HZ[0]) & (fr <= THDN_BAND_HZ[1]) & (np.abs(fr - f) > GUARD_HZ)
    rest = float(np.sum(pw[sel]))
    out["thdnDb"] = 10.0 * math.log10(rest / tone) if rest > 0 else None
    return out


def level_at(x: np.ndarray, fs: int, hz: float) -> Optional[float]:
    """The level (dBV) of whatever is at exactly hz in x (a three-parameter fit: no search, no refinement)."""
    x = _bounded(x)
    if len(x) < 4096:
        return None
    fit = _sine_fit(x - x.mean(), fs, hz, refine=False)
    if fit is None:
        return None
    p = (fit[0] ** 2 + fit[1] ** 2) / 2.0
    return 10.0 * math.log10(p) if p > 0 else None


def band_power(x: np.ndarray, fs: int, lo: float, hi: float) -> float:
    """The power of x in lo to hi, volts squared, from Hann blocks power averaged."""
    f, pw = _welch(x, fs)
    return float(np.sum(pw[(f >= lo) & (f <= hi)]))


def true_rate(arrival_s: Sequence[float], frames: Sequence[int], nominal: int) -> Dict[str, Optional[float]]:
    """The rate the blocks arrived at against `nominal`: {"ppm", "uncertaintyPpm", "rateHz"}, ppm None when it can't
    be told (too few blocks, or arrivals that don't rise)."""
    try:
        r = _CP.rate_from_arrivals(list(arrival_s), list(frames), nominal_hz=float(nominal))
    except ValueError:
        return {"ppm": None, "uncertaintyPpm": None, "rateHz": None}
    unc = r.get("uncertaintyPpm")
    return {"ppm": float(r["ppm"]), "uncertaintyPpm": None if unc is None or not math.isfinite(unc) else float(unc),
            "rateHz": float(r["rateHz"])}


# --- Rows: one figure per row, with its limit and its verdict ---------------------------------------------------------

NOT_JUDGED = "not judged"              # a row's verdict in a part that a recording may have lost frames in
LOSSY = "Part of a recording may be missing."      # why such a part is not judged
LOSSY_AGAIN = "Run this part again. Closing other programs may help."
# ... and one whose expected levels are those of a DAC check that such a recording was used in
LOSSY_LEVELS = "This part uses levels from the DAC check, and part of a recording in that check may be missing."
LEVELS_AGAIN = "Run DAC: device and path again, then this part."


def _verdict(ok: Optional[bool]) -> str:
    return "not read" if ok is None else "pass" if ok else "fail"


def _rng(r: int) -> str:
    return _W.num(r, "dBV", signed=True) + " range"


def _row(rid: str, figure: str, where: str, inp: str, at384, at192, value, unit: str, limit: str,
         ok: Optional[bool], read_unit: Optional[str] = None) -> Dict[str, Any]:
    """One figure: what it is (figure), where it was read (a range, a tone), on which input, as read at 384 and at
    192 kHz (in readUnit), the figure judged (value, in unit; valueIs says what it is: "difference", "reading",
    "reFullScale" or "at384"): their difference, or the reading itself where only 384
    kHz reads it), its limit in words and its verdict."""
    return {"id": rid, "figure": figure, "where": where, "input": inp,
            "at384": None if at384 is None else round(float(at384), 4),
            "at192": None if at192 is None else round(float(at192), 4),
            "readUnit": unit if read_unit is None else read_unit,
            "value": None if value is None else round(float(value), 4), "unit": unit, "limit": limit,
            "verdict": _verdict(ok), "valueIs": "difference" if at192 is not None else "reading"}


def quiet_rows(noise: Dict[str, Dict[str, Optional[float]]], lines: Dict[str, Tuple], blocks: Dict[str, Any],
               rate: Dict[str, Optional[float]]) -> List[Dict[str, Any]]:
    """Part A's rows. noise: {"<rate>|<range>|<band hi>|<ch>": dBV}; lines: {ch: (Hz, dB, range)}; blocks: {lost,
    short, seconds}; rate: true_rate's."""
    rows: List[Dict[str, Any]] = []
    tol = _W.num(NOISE_TOL_DB, "dB")
    for lo, hi in BANDS_HZ:
        band = f"Noise, {_W.num(lo, 'Hz')} to {_W.num(hi / 1000, 'kHz')}"
        for r in RANGES:
            for ch in ("L", "R"):
                a = noise.get(f"{RATE}|{r}|{int(hi)}|{ch}")
                b = noise.get(f"{BESIDE}|{r}|{int(hi)}|{ch}")
                d = None if a is None or b is None else a - b
                rows.append(_row(f"noise|{int(hi)}|{r}|{ch}", band, _rng(r), "IN " + ch, a, b, d, "dB", "±" + tol,
                                 None if d is None else abs(d) <= NOISE_TOL_DB + 1e-9, "dBV"))
    for ch in ("L", "R"):
        hz, dbv, r = lines.get(ch) or (None, None, None)
        re_fs = None if dbv is None or r is None else dbv - r
        rows.append(_row(f"line|{ch}", "Largest line, 20 to 192 kHz",
                         (_W.num(hz / 1000, "kHz") + " on the " + _rng(r)) if hz is not None else "", "IN " + ch,
                         dbv, None, re_fs, "dB", "at most " + _W.num(LINE_LIMIT_DB, "dB", signed=True) + " re full scale",
                         None if re_fs is None else re_fs <= LINE_LIMIT_DB, "dBV"))
        rows[-1]["valueIs"] = "reFullScale"
    n_bad = blocks.get("lost")
    secs = blocks.get("seconds")
    rows.append(_row("blocks", "Blocks lost or short",
                     (_W.num(secs, "s") + " captured: gaps, restarts, stalls and short blocks") if secs else "", "Both",
                     n_bad, None, n_bad, "", f"at most {LOST_BLOCKS_MOST}",
                     None if n_bad is None or not secs or secs < STREAM_S - 1e-6 else n_bad <= LOST_BLOCKS_MOST))
    ppm = rate.get("ppm")
    unc = rate.get("uncertaintyPpm")
    known = ppm is not None and unc is not None and unc <= RATE_TOL_PPM
    rows.append(_row("rate", "True rate",
                     ("to within " + _W.num(unc, "ppm")) if unc is not None else "", "Both", ppm, None, ppm, "ppm",
                     "±" + _W.num(RATE_TOL_PPM, "ppm"), (abs(ppm) <= RATE_TOL_PPM) if known else None))
    return rows


NOT_FOUND_384 = "not found at 384 kHz"


def dac_rows(at: Dict[int, Dict[str, Dict[str, Optional[float]]]]) -> List[Dict[str, Any]]:
    """Part B's rows. at: {rate: {"<tone>|<ch>": tone_figures, "t1kL|apart": {db, levelDbv}}}. A tone found at 192 kHz
    (dac_unread has made sure) and not at 384 kHz: its rows say so and fail (the analyzer at 384 kHz did not read what it
    read at 192 kHz), and the part is kept."""
    rows: List[Dict[str, Any]] = []
    a, b = at.get(RATE) or {}, at.get(BESIDE) or {}
    hz_of = {"t1k": TONE_HZ, "t20k": HIGH_HZ}

    def one(rid, figure, where, tone, ch, key, unit, limit, judge, read_unit, ratio=False):
        ga, gb = a.get(f"{tone}|{ch}") or {}, b.get(f"{tone}|{ch}") or {}
        x, y = ga.get(key), gb.get(key)
        if not _found(ga, hz_of[tone]):
            rows.append(_row(rid, figure, where + ", " + NOT_FOUND_384, "IN " + ch, None, y, None, unit, limit, False, read_unit))
            return
        d = None if x is None or y is None else ((x / y - 1.0) * 1e6 if ratio else x - y)
        rows.append(_row(rid, figure, where, "IN " + ch, x, y, d, unit, limit, None if d is None else judge(d), read_unit))

    for ch in ("L", "R"):
        one(f"level1k|{ch}", "Tone level", "997 Hz", "t1k", ch, "levelDbv", "dB", "±" + _W.num(LEVEL_TOL_DB, "dB"),
            lambda d: abs(d) <= LEVEL_TOL_DB + 1e-9, "dBV")
    for ch in ("L", "R"):
        one(f"hz|{ch}", "Tone frequency", "997 Hz", "t1k", ch, "hz", "ppm", "±" + _W.num(HZ_TOL_PPM, "ppm"),
            lambda d: abs(d) <= HZ_TOL_PPM, "Hz", ratio=True)
    for ch in ("L", "R"):
        one(f"thdn|{ch}", "THD+N to 20 kHz", "997 Hz", "t1k", ch, "thdnDb", "dB", "±" + _W.num(THDN_TOL_DB, "dB"),
            lambda d: abs(d) <= THDN_TOL_DB + 1e-9, "dB")
    # the channels told apart: the left channel played alone, IN R read at its tone's frequency, against IN L
    xa = (a.get("t1kL|apart") or {}).get("db")
    ya = (b.get("t1kL|apart") or {}).get("db")
    found = (a.get("t1kL|apart") or {}).get("levelDbv") is not None
    r = _row("apart", "Left channel alone", "997 Hz, played on the left only" + ("" if found else ", " + NOT_FOUND_384),
             "IN R", xa, ya, xa, "dB", "at most " + _W.num(-CHANNEL_APART_DB, "dB", signed=True) + " re IN L",
             False if not found else (None if xa is None else xa <= -CHANNEL_APART_DB))
    r["valueIs"] = "at384"
    rows.append(r)
    for ch in ("L", "R"):
        one(f"level20k|{ch}", "Tone level", "19.1 kHz", "t20k", ch, "levelDbv", "dB", "±" + _W.num(LEVEL_TOL_DB, "dB"),
            lambda d: abs(d) <= LEVEL_TOL_DB + 1e-9, "dBV")
    return rows


def expected_ids(part: str) -> List[str]:
    """Every figure this version reads for a part, by its row's id: a kept part is whole only with each of them."""
    if part == "quiet":
        return ([f"noise|{int(hi)}|{r}|{ch}" for _lo, hi in BANDS_HZ for r in RANGES for ch in ("L", "R")]
                + ["line|L", "line|R", "blocks", "rate"])
    return ["level1k|L", "level1k|R", "hz|L", "hz|R", "thdn|L", "thdn|R", "apart", "level20k|L", "level20k|R"]


def _well_formed(part: Any) -> bool:
    return (isinstance(part, dict) and isinstance(part.get("rows"), list) and isinstance(part.get("made"), str)
            and all(isinstance(r, dict) and (r.get("id") is None or isinstance(r.get("id"), str)) for r in part["rows"])
            and (part.get("notes") is None or (isinstance(part.get("notes"), list)
                                                and all(isinstance(x, str) for x in part["notes"]))))


def passed(part: Optional[Dict[str, Any]], key: Optional[str] = None) -> bool:
    """A part passed: kept whole (every figure this version reads for it there by its id: expected_ids, when `key`
    names the part), each such row a finite figure that passed, and the part's own verdict a pass."""
    if not _well_formed(part) or part.get("passed") is not True or not part["rows"]:
        return False
    rows = {r.get("id"): r for r in part["rows"]}
    want = expected_ids(key) if key in PARTS else list(rows)

    def fine(r):
        v = r.get("value")
        return (r.get("verdict") == "pass" and isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(float(v)))
    return all(k in rows and fine(rows[k]) for k in want) and all(r.get("verdict") == "pass" for r in part["rows"])


def record(rows: List[Dict[str, Any]], firmware: Any, notes: Sequence[str] = (), seconds: Optional[float] = None,
           extra: Optional[Dict[str, Any]] = None, lost: Optional[str] = None, lost_levels: bool = False) -> Dict[str, Any]:
    """A part as it is kept: when, with which firmware, its rows and verdict, its notes and what wasn't measured. `lost`:
    what a recording of it may have lost (app.lost.note): the part is then not judged, neither passed nor failed, and none of
    its rows is ("notJudged": why). `lost_levels`: nor where the levels it was held against are those of a DAC check that
    used a recording that may have lost some."""
    if lost or lost_levels:
        said = ([f"{LOSSY_LEVELS} {LEVELS_AGAIN}"] if lost_levels else []) + ([lost] if lost else [])
        rows, notes = [dict(r, verdict=NOT_JUDGED) for r in rows], said + list(notes)
        extra = dict(extra or {}, notJudged=LOSSY_LEVELS if lost_levels else LOSSY)
    out = {"made": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "firmware": None if firmware is None else firmware, "rows": rows,
           "passed": bool(rows) and all(r.get("verdict") == "pass" for r in rows),
           "notes": [_W.minus(n) for n in notes], "seconds": seconds, "notMeasured": list(NOT_MEASURED)}
    if extra:
        out.update(extra)
    return out


# --- Kept beside the characterisation --------------------------------------------------------------------------------

def keep(store_or_path, unit: str, part: str, rec: Dict[str, Any]) -> None:
    """Keep one part's record for the unit (its serial), beside its characterisation; the other part as it was."""
    if not unit:
        raise ValueError("the analyzer's serial can't be read, so its check can't be saved as its own")
    if part not in PARTS:
        raise ValueError(f"a part of the 384 kHz check is one of {', '.join(PARTS)}, not {part!r}")
    allb = BL._read_all(store_or_path)
    top = allb.get(BL.CHARACTERISATIONS)
    top = top if isinstance(top, dict) else {}
    mine = top.setdefault(unit, {})
    ck = mine.get(KEY) if isinstance(mine.get(KEY), dict) else {}
    ck[part] = copy.deepcopy(rec)
    mine[KEY] = ck
    allb[BL.CHARACTERISATIONS] = top
    BL._write_all(store_or_path, allb)


def kept(store_or_path, unit: str) -> Optional[Dict[str, Any]]:
    """The check kept for the unit: {part: record}, or None."""
    return kept_in(BL._read_all(store_or_path), unit)


def kept_in(allb: Dict[str, Any], unit: str) -> Optional[Dict[str, Any]]:
    """As kept(), from the file's contents already read."""
    if not unit:
        return None
    top = allb.get(BL.CHARACTERISATIONS) if isinstance(allb, dict) else None
    mine = (top if isinstance(top, dict) else {}).get(unit)
    got = mine.get(KEY) if isinstance(mine, dict) else None
    if not isinstance(got, dict):
        return None
    got = {k: v for k, v in got.items() if k in PARTS and isinstance(v, dict)}
    return copy.deepcopy(got) or None


# --- Availability ---------------------------------------------------------------------------------------------------

def _day(at: Optional[str]) -> str:
    """"2026-12-16T10:00:00Z" -> "16 Dec 2026", the day where the computer is."""
    try:
        t = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return str(at or "")
    if t.tzinfo is not None:
        t = t.astimezone()
    return f"{t.day} {t.strftime('%b %Y')}"


def part_state(part: Optional[Dict[str, Any]], firmware: Any, key: Optional[str] = None) -> str:
    """One part: "none" (not kept, or kept in a shape this version can't read: not made), "otherFirmware", "notJudged" (a
    recording of it may have lost frames), "failed" (kept, but not whole or not passed) or "passed"."""
    if not _well_formed(part):
        return "none"
    fw = part.get("firmware")
    if firmware is None or firmware == FIRMWARE_UNREAD or fw is None or str(fw) != str(firmware):
        return "otherFirmware"
    if part.get("notJudged"):
        return "notJudged"
    return "passed" if passed(part, key) else "failed"


WHY = {
    "noAnalyzer": "The 384 kHz sample rate is offered for an analyzer whose own 384 kHz check has passed. Connect one first.",
    "notChecked": "The 384 kHz sample rate is offered once this analyzer's own 384 kHz check has passed in both its parts: "
                  "with nothing playing, and with a DAC this computer plays to. It has not been run on this analyzer.",
    "partMissing": "Both parts of this analyzer's 384 kHz check must pass: one of them has not been run yet.",
    "failed": "This analyzer's 384 kHz check failed: the figures that failed are in its results. Run that part "
              "again once the cause is found.",
    "notJudged": "This analyzer's 384 kHz check was not judged: part of a recording may be missing. Run that part again. "
                 "Closing other programs may help.",
    "notJudgedLevels": f"This analyzer's 384 kHz check was not judged. {LOSSY_LEVELS} {LEVELS_AGAIN}",
    "otherFirmware": "This analyzer's 384 kHz check was made with other firmware than it runs now (or its firmware "
                     "can't be read), so it counts as not made. Run the check again.",
    "passed": "This analyzer's 384 kHz check passed in both parts with the firmware it runs now: 384 kHz · capture only can "
              "be chosen in the sample-rate bar. It captures only; nothing plays at that rate.",
    "forced": "The 384 kHz sample rate is on offer for this run of the program without a check (for tests only).",
}


def state(parts: Optional[Dict[str, Any]], *, connected: bool, firmware: Any) -> Dict[str, Any]:
    """Whether 384 kHz capture is available for the analyzer connected, and why: {available, case, words (twelve words
    at most, for the greyed control), why (the (i)'s two or three sentences), checkedAt (the date of the check it rests
    on, when available), parts {quiet, dac}: each part's own state}. case: noAnalyzer, notChecked, partMissing, failed,
    notJudged, otherFirmware, passed."""
    parts = parts or {}
    parts = parts if isinstance(parts, dict) else {}
    ps = {k: part_state(parts.get(k), firmware, k) for k in PARTS}
    out: Dict[str, Any] = {"available": False, "checkedAt": None, "parts": ps}
    if not connected:
        case, words = "noAnalyzer", "No analyzer connected"
    elif all(v == "none" for v in ps.values()):
        case, words = "notChecked", "Not checked on this analyzer"
    elif any(v == "failed" for v in ps.values()):
        when = max(str(parts[k].get("made") or "") for k in PARTS if ps[k] == "failed")
        case, words = "failed", f"Its 384 kHz check failed on {_day(when)}"
    elif any(v == "notJudged" for v in ps.values()):
        lossy = next(k for k in PARTS if ps[k] == "notJudged")
        by_levels = parts[lossy].get("notJudged") == LOSSY_LEVELS
        case, words = "notJudged", f"{PART_NAMES[lossy]} not judged: {'repeat the DAC check' if by_levels else 'run it again'}"
        out["why"] = WHY["notJudgedLevels" if by_levels else "notJudged"]
    elif any(v == "otherFirmware" for v in ps.values()):
        case, words = "otherFirmware", "Checked with other firmware"
    elif any(v == "none" for v in ps.values()):
        missing = next(k for k in PARTS if ps[k] == "none")
        case, words = "partMissing", f"{PART_NAMES[missing]} not run yet"
    else:
        case = "passed"
        out["available"] = True
        out["checkedAt"] = max(str(parts[k].get("made") or "") for k in PARTS)
        words = f"Both parts passed by {_day(out['checkedAt'])}"
    out.update(case=case, words=words, why=out.get("why") or WHY[case])
    return out


# --- What a program and the window read -----------------------------------------------------------------------------

def view(parts: Optional[Dict[str, Any]], st: Dict[str, Any], firmware: Any) -> Dict[str, Any]:
    """GET /analyzer/check384's body: the availability (state), each part with its name, hint, prompt, its state and
    rows, the tolerances and what was not measured."""
    parts = parts or {}
    out_parts = []
    for k in PARTS:
        p = parts.get(k)
        p = p if _well_formed(p) else None
        out_parts.append({"key": k, "name": PART_NAMES[k], "hint": PART_HINTS[k], "state": part_state(p, firmware, k),
                          "made": (p or {}).get("made"), "madeWords": _day((p or {}).get("made")) if p else None,
                          "firmware": (p or {}).get("firmware"),
                          "rows": copy.deepcopy((p or {}).get("rows") or []),
                          "notes": [str(x) for x in ((p or {}).get("notes") or []) if isinstance(x, str)],
                          "head": STEPS[k]["head"], "steps": list(STEPS[k]["do"]), "reads": STEPS[k]["reads"]})
    return dict(copy.deepcopy(st), parts=out_parts, tolerances=copy.deepcopy(TOLERANCES), notMeasured=list(NOT_MEASURED),
                figureHints=dict(FIGURE_HINTS))


CSV_HEAD = ("part", "figure", "where", "input", "at_384_khz", "at_192_khz", "read_unit", "figure_judged", "unit", "limit",
            "verdict")


def csv_text(v: Dict[str, Any]) -> str:
    """The check's results as CSV: one row per figure, then what was not measured."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_HEAD)
    for p in v.get("parts") or []:
        for r in p.get("rows") or []:
            w.writerow([p["name"], r.get("figure"), r.get("where"), r.get("input"),
                        "" if r.get("at384") is None else r["at384"], "" if r.get("at192") is None else r["at192"],
                        r.get("readUnit") or "", "" if r.get("value") is None else r["value"], r.get("unit"),
                        r.get("limit"), r.get("verdict")])
    for m in v.get("notMeasured") or []:
        w.writerow(["Not measured", m] + [""] * (len(CSV_HEAD) - 2))
    return buf.getvalue()


# --- The parts, as job bodies -----------------------------------------------------------------------------------------

def _stop(ctx) -> None:
    stop = getattr(ctx, "should_stop", None)
    if stop is not None and stop():
        from . import engine as E
        raise E.Cancelled("cancelled")


def ask(ctx, part: str) -> None:
    """The part's prompt: what to connect, then what is read next."""
    st = STEPS[part]
    pause = getattr(ctx, "pause", None)
    if pause is None:
        return
    text = " ".join(st["do"] + [st["reads"]])
    pause(text, {"measurement": PROMPT, "step": part, "head": st["head"], "steps": list(st["do"]),
                 "reads": st["reads"], "continueLabel": st["done"]})


def run_quiet(ctx) -> Dict[str, Any]:
    """_run_quiet, not judged where a record may have lost frames (the stream's part counts its own)."""
    with counted() as tally, acquiring(again=lambda rec: not getattr(ctx, "should_stop", lambda: False)()):
        return _run_quiet(ctx, tally)


def _run_quiet(ctx, tally) -> Dict[str, Any]:
    """Part A, with nothing playing (the prompt asked first by the caller): ctx.qa (read each time: a change of rate
    gives another driver), ctx.set_rate(rate), ctx.progress(k, n, msg), ctx.should_stop, ctx.block_clock (None: the
    computer's clock at each block's arrival; else block -> seconds on the analyzer's own time base, the simulated
    analyzer's), ctx.wait_when_full (the simulated analyzer's live stream waits for its reader). Returns the record."""
    notes: List[str] = []
    noise: Dict[str, Optional[float]] = {}
    lines: Dict[str, Tuple] = {}
    total = 2 * len(RANGES) + 1
    k = 0
    for fs in (BESIDE, RATE):
        ctx.set_rate(fs)
        qa = ctx.qa
        n = _pow2_at_least(fs * QUIET_RECORD_S)
        n = max(_P.CHUNK_FRAMES, n // _P.CHUNK_FRAMES * _P.CHUNK_FRAMES)
        for r in RANGES:
            k += 1
            ctx.progress(k, total, f"Noise of the {_rng(r)} at {_W.num(fs / 1000, 'kHz')}, inputs shorted")
            _stop(ctx)
            qa.set_input_range(r)
            rec = qa.record(n)
            if rec.overloaded:                  # could not be read: the part keeps nothing (the owner, 16 December)
                raise ValueError(f"The {_rng(r)} overloaded with the inputs shorted at {_W.num(fs / 1000, 'kHz')}: "
                                 "check the shorting caps. Nothing was saved.")
            for ch, x in (("L", rec.left), ("R", rec.right)):
                for lo, hi in BANDS_HZ:
                    noise[f"{fs}|{r}|{int(hi)}|{ch}"] = band_dbv(x, fs, lo, hi)
                if fs == RATE:
                    hz, dbv = largest_line(x, fs)
                    if dbv is not None and (ch not in lines or dbv - r > lines[ch][1] - lines[ch][2]):
                        lines[ch] = (hz, dbv, r)
    k += 1
    ctx.progress(k, total, f"{_W.num(STREAM_S, 's')} captured at 384 kHz without a break")
    _stop(ctx)
    blocks, rate = _stream(ctx)
    rows = quiet_rows(noise, lines, blocks, rate)
    return record(rows, getattr(ctx.qa, "firmware", None), notes,
                  extra={"blocks": blocks, "rate": rate}, lost=LO.note(tally))


def _stream(ctx) -> Tuple[Dict[str, Any], Dict[str, Optional[float]]]:
    """STREAM_S captured at 384 kHz without a break (nothing plays: qa403 sends zeros at this rate): the losses, each
    counted once up to the last block wanted (a gap in the blocks' count, which a block the reader dropped also makes;
    a restart of the stream; an output queue that ran dry; a block that did not come in time), the short blocks, and
    the true rate from when each block arrived. Anything else that stops the stream (the analyzer unplugged, an error)
    is not a lost block: it goes up, and the part keeps nothing."""
    from qa403.errors import TransferError
    qa = ctx.qa
    fs = int(qa.sample_rate)
    want = int(math.ceil(STREAM_S * fs / STREAM_BLOCK))
    clock = getattr(ctx, "block_clock", None)
    arrivals: List[float] = []
    frames: List[int] = []
    gaps = restarts = short = late = 0
    stalls = 0
    got = 0
    last_index = last_seg = None
    with qa.live(block=STREAM_BLOCK, tone_hz=None, queue_blocks=64,
                 wait_when_full=bool(getattr(ctx, "wait_when_full", False))) as lv:
        stalls0 = int(getattr(lv.stats, "underruns", 0) or 0)
        while got < want:
            _stop(ctx)
            try:
                b = lv.next_block(timeout=5.0)
            except TransferError:
                if getattr(lv, "error", None) is not None:
                    raise lv.error              # the stream's own error, not a late block: could not be read
                late = want - got               # no block in time, the stream alive: the rest of what was wanted is lost
                break
            if b is None:
                late = want - got
                break
            if getattr(b, "overloaded", False):
                raise ValueError("A block overloaded with the inputs shorted at 384 kHz: check the shorting caps. "
                                 "Nothing was saved.")
            if last_index is None and b.index != 0:
                gaps += b.index                 # blocks dropped before the first read are gaps too
            elif last_index is not None and b.index != last_index + 1:
                gaps += max(1, b.index - last_index - 1)      # (a block the reader dropped shows here, and only here)
            if last_seg is not None and b.segment != last_seg:
                restarts += 1
            if len(b.left) < STREAM_BLOCK:
                short += 1
            last_index, last_seg = b.index, b.segment
            got += 1
            end = int(b.frame_start + len(b.left))
            frames.append(end)
            arrivals.append(float(clock(b)) if clock is not None else float(b.at))
            if got == want:                     # (the stalls as the last block wanted was read, not later: the block's own
                #                                 count, since the stream is read ahead of the blocks)
                stalls = int(getattr(b, "underruns", getattr(lv.stats, "underruns", 0)) or 0) - stalls0
        # An output queue that ran dry (qa403.transport's underruns): the analyzer streams only while output keeps
        # coming, so its inputs pause with it, and the record has a gap in time though its frames run on. Counted as a
        # loss, each once, as far as the last block wanted.
    secs = got * STREAM_BLOCK / fs
    rate = true_rate(arrivals, frames, fs) if len(frames) >= 2 else {"ppm": None, "uncertaintyPpm": None, "rateHz": None}
    return {"lost": gaps + restarts + stalls + late + short, "gaps": gaps, "restarts": restarts, "stalls": stalls,
            "late": late, "short": short, "blocks": got, "seconds": round(secs, 2)}, rate


def read_dac(raws: Dict[int, Any]) -> Dict[int, Dict[str, Dict[str, Optional[float]]]]:
    """Part B's readings from the two runs' Raws ({rate: Raw, as app.dacsource.acquire returns it}): each tone on each
    input (tone_figures; the 19.1 kHz tone's level alone), and with the left channel played alone, IN R's level at
    IN L's tone frequency against IN L's ("t1kL|apart": {"db"})."""
    out: Dict[int, Dict[str, Dict[str, Optional[float]]]] = {}
    for fs, raw in raws.items():
        got: Dict[str, Dict[str, Optional[float]]] = {}
        arr = (lambda tone, ch: raw.arrays.get(f"{PART_ID[tone]}:{ch}") if raw is not None else None)
        for tone, hz in (("t1k", TONE_HZ), ("t20k", HIGH_HZ)):
            for ch in ("L", "R"):
                x = arr(tone, ch)
                if x is None or len(x) < 4096:
                    continue
                got[f"{tone}|{ch}"] = tone_figures(np.asarray(x, dtype=float), int(raw.fs), hz, level_only=tone == "t20k")
        xl, xr = arr("t1kL", "L"), arr("t1kL", "R")
        if xl is not None and xr is not None and len(xl) >= 4096:
            fl = tone_figures(np.asarray(xl, dtype=float), int(raw.fs), TONE_HZ, level_only=True)
            lr = level_at(np.asarray(xr, dtype=float), int(raw.fs), fl["hz"]) if fl.get("hz") else None
            ok = _found(fl, TONE_HZ)
            got["t1kL|apart"] = {"db": None if lr is None or not ok else lr - fl["levelDbv"],
                                 "levelDbv": fl.get("levelDbv") if ok else None}
        out[int(fs)] = got
    return out


def _found(g: Optional[Dict[str, Optional[float]]], hz: float) -> bool:
    """A tone's figures say it was found: a level, and a frequency within TONE_FIND_PPM of where it was asked."""
    return bool(g) and g.get("levelDbv") is not None and g.get("hz") is not None and abs(g["hz"] / hz - 1.0) * 1e6 <= TONE_FIND_PPM


def dac_unread(raws: Dict[int, Any], at: Dict[int, Dict[str, Dict[str, Optional[float]]]],
               expected: Dict[str, Optional[float]]) -> List[str]:
    """Why part B can't be compared, in words, each naming the input (none: it can). 192 kHz is the reference: every
    tone must be found there (the owner's decision of 16 December 2026): a reading that overloaded at either rate; a
    part missing or with no tone seen at 192 kHz (the acquisition's own word); the 997 Hz tone not found on an input
    within TONE_FIND_PPM, not TONE_CLEAR_DB over the rest, or not within TONE_EXPECT_DB of the level expected from the
    DAC's checked maximum (`expected`: dBV per input; none known: can't be read); the 19.1 kHz tone not found on an
    input, or not HIGH_LEVEL_MARGIN_DB within its place under the 997 Hz tone; the left channel alone not found on
    IN L, or heard on IN R as well."""
    why: List[str] = []
    for fs, raw in raws.items():
        for row in ((getattr(raw, "meta", None) or {}).get("parts") or []):
            if row.get("overloaded"):
                why.append(f"A tone overloaded the analyzer's inputs at {_W.num(fs / 1000, 'kHz')}: choose a lower level "
                           "on the DAC's page or a higher input range")
                break
    ref = raws.get(BESIDE)
    rows = {r.get("name"): r for r in ((getattr(ref, "meta", None) or {}).get("parts") or []) if isinstance(r, dict)}
    for tone, pid in PART_ID.items():
        r = rows.get(pid)
        if ref is None or r is None or ref.arrays.get(f"{pid}:L") is None:
            why.append(f"The part “{pid}” was not read at {_W.num(BESIDE / 1000, 'kHz')}")
        elif (r.get("meta") or {}).get("toneSeen") is False:
            why.append(f"No tone was seen in the part “{pid}” at {_W.num(BESIDE / 1000, 'kHz')}")
    b = at.get(BESIDE) or {}
    for ch in ("L", "R"):
        e = expected.get(ch)
        if e is None:
            why.append(f"The level the DAC's check gives on IN {ch} is not known: run the DAC check")
        g = b.get(f"t1k|{ch}") or {}
        if not _found(g, TONE_HZ):
            why.append(f"No 997 Hz tone on IN {ch}")
        else:
            if g.get("thdnDb") is None or g["thdnDb"] > -TONE_CLEAR_DB:
                why.append(f"The 997 Hz tone on IN {ch} does not stand {_W.num(TONE_CLEAR_DB, 'dB')} over the rest")
            if e is not None and abs(g["levelDbv"] - e) > TONE_EXPECT_DB:
                why.append(f"The 997 Hz tone on IN {ch} reads {_W.num(g['levelDbv'], 'dBV')}, not the {_W.num(e, 'dBV')} "
                           f"the DAC's checked maximum gives (within {_W.num(TONE_EXPECT_DB, 'dB')})")
        h = b.get(f"t20k|{ch}") or {}
        if not _found(h, HIGH_HZ):
            why.append(f"No 19.1 kHz tone on IN {ch}")
        elif _found(g, TONE_HZ):
            step = h["levelDbv"] - g["levelDbv"] - (HIGH_DB_RE_L1 - TONE_DB_RE_L1)
            if abs(step) > HIGH_LEVEL_MARGIN_DB:
                why.append(f"The 19.1 kHz tone on IN {ch} is {_W.num(step, 'dB', signed=True)} off its place under the "
                           f"997 Hz tone (within {_W.num(HIGH_LEVEL_MARGIN_DB, 'dB')})")
    al = b.get("t1kL|apart") or {}
    if al.get("levelDbv") is None:
        why.append("No 997 Hz tone on IN L with the left channel played alone")
    elif al.get("db") is None or al["db"] > -CHANNEL_APART_DB:
        why.append("The left channel played alone was heard on IN R as well: check the DAC's hookup")
    return why


# the parts the DAC plays for part B (their names in app.dacsource's plans and in the test files)
PART_ID = {"t1k": "c384:997", "t20k": "c384:19100", "t1kL": "c384:997:L"}
