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

from . import baseline as BL

KEY = "check384"                       # its place under the unit's entry in the characterisation's part of the file
PARTS = ("quiet", "dac")
PART_NAMES = {"quiet": "Nothing playing", "dac": "With a DAC"}
PART_HINTS = {"quiet": "Inputs shorted: noise, stray lines, lost blocks and the true rate.",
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
# the largest line may stand this far over the floor round it: the bench run of 22 November found none more than
# 5 dB over it; noise alone, read as here, stays under about 5 dB over it
LINE_LIMIT_DB = 10.0
# a continuous capture this long at 384 kHz loses no block: the bench run of 22 November lost none in 22 s
STREAM_S = 20.0
STREAM_BLOCK = 32768
LOST_BLOCKS_MOST = 0
# the true rate within this of 384 kHz: the bench read every rate within 9 ppm of the computer's clock, which may
# itself be some tens of ppm out; a wrong rate is out by thousands
RATE_TOL_PPM = 100.0
# --- What part B reads, and its limits ---------------------------------------------------------------------------
TONE_HZ = 997.0                        # [AES17 3.12.1]: the DAC tests' own tone
TONE_DB_RE_L1 = -1.0                   # dB re the DAC's maximum level, as Level & distortion's -1 dB tone
HIGH_HZ = 19100.0                      # the out-of-band test's one high tone (app.dacsource.WIDE_HZ): near 20 kHz
HIGH_DB_RE_L1 = -20.0                  # as the pass band's stepped tones
THDN_BAND_HZ = (20.0, 20000.0)
# the level read at 384 kHz within this of the level read at 192 kHz: two readings may differ by three times their
# repeatability, 0.1 dB over minutes (dac.thresholds.LEVEL_EARLIER_DOUBT_TIMES, LEVEL_REPEAT_MINUTES_DB)
LEVEL_TOL_DB = _T.LEVEL_EARLIER_DOUBT_TIMES * _T.LEVEL_REPEAT_MINUTES_DB
HZ_TOL_PPM = RATE_TOL_PPM              # the tone's frequency read at both rates: the same reasoning as the true rate's
# THD+N to 20 kHz read at both rates: the characterisation's own tolerance of a loopback figure
THDN_TOL_DB = _T.LOOPBACK_TOL_DB

TOLERANCES: List[Dict[str, Any]] = [
    {"name": "NOISE_TOL_DB", "figure": "Noise at 384 kHz against 192 kHz", "value": NOISE_TOL_DB, "unit": "dB",
     "from": "the characterisation's own tolerance of a loopback figure; the bench found the noise the same at every rate"},
    {"name": "LINE_LIMIT_DB", "figure": "Largest line, 20 to 192 kHz", "value": LINE_LIMIT_DB, "unit": "dB",
     "from": "the bench found no line more than 5 dB over the floor; noise alone stays under about 5 dB"},
    {"name": "STREAM_S", "figure": "Time captured without a break", "value": STREAM_S, "unit": "s",
     "from": "the bench lost no block in 22 s at 384 kHz"},
    {"name": "LOST_BLOCKS_MOST", "figure": "Blocks lost or short", "value": LOST_BLOCKS_MOST, "unit": "",
     "from": "none may be lost: a lost block is a gap in what is read"},
    {"name": "RATE_TOL_PPM", "figure": "True rate", "value": RATE_TOL_PPM, "unit": "ppm",
     "from": "the bench read every rate within 9 ppm of the computer's clock, itself some tens of ppm out"},
    {"name": "LEVEL_TOL_DB", "figure": "Tone level, 384 against 192 kHz", "value": LEVEL_TOL_DB, "unit": "dB",
     "from": "three times a level's repeatability over minutes (0.1 dB at 192 kHz)"},
    {"name": "HZ_TOL_PPM", "figure": "Tone frequency, 384 against 192 kHz", "value": HZ_TOL_PPM, "unit": "ppm",
     "from": "as the true rate's"},
    {"name": "THDN_TOL_DB", "figure": "THD+N to 20 kHz, 384 against 192 kHz", "value": THDN_TOL_DB, "unit": "dB",
     "from": "the characterisation's own tolerance of a loopback figure"},
]

# Each figure's hint, twelve words at most, shown under its name in the window
FIGURE_HINTS = {
    "Noise, 20 Hz to 20 kHz": "Each range’s noise at 384 kHz less at 192 kHz, inputs shorted.",
    "Noise, 20 Hz to 80 kHz": "The same, to 80 kHz: above the audio band.",
    "Largest line, 20 to 192 kHz": "How far the largest line stands over the floor round it.",
    "Blocks lost or short": "Gaps in 20 s captured at 384 kHz without a break.",
    "True rate": "The rate the blocks arrived at, from 384 kHz.",
    "Tone level": "The DAC’s tone read at 384 kHz less at 192 kHz.",
    "Tone frequency": "The tone’s frequency at 384 kHz against 192 kHz.",
    "THD+N to 20 kHz": "The 997 Hz tone’s THD+N at 384 kHz less at 192 kHz.",
}

# What the check does not measure (the bench's open questions, docs/bench-log.md 22 November): said at the end of its
# results, in its report and in its CSV.
NOT_MEASURED = (
    "The response from 86 to 173 kHz: no source here plays a known level there.",
    "The level calibration at 384 kHz beyond the check's own two tones.",
    "How well anything above 192 kHz is kept out (the rejection above half the rate).",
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
    """The largest line from LINE_BAND_HZ's start to half the rate: (its frequency, Hz; how far it stands over the
    floor round it, dB: the median of the bins within LINE_SEGMENT_HZ)."""
    f, pw = _welch(x, fs)
    lo, hi = LINE_BAND_HZ[0], min(LINE_BAND_HZ[1], fs / 2.0)
    best = (None, None)
    step = LINE_SEGMENT_HZ
    a = lo
    while a < hi - 1e-9:
        sel = (f >= a) & (f < min(a + step, hi))
        a += step
        if np.count_nonzero(sel) < 8:
            continue
        seg = pw[sel]
        floor = float(np.median(seg))
        if not floor > 0:
            continue
        k = int(np.argmax(seg))
        db = 10.0 * math.log10(float(seg[k]) / floor)
        if best[1] is None or db > best[1]:
            best = (float(f[sel][k]), db)
    return best


def _bh4(n: int) -> np.ndarray:
    k = np.arange(n) / n
    return (0.35875 - 0.48829 * np.cos(2 * np.pi * k) + 0.14128 * np.cos(4 * np.pi * k)
            - 0.01168 * np.cos(6 * np.pi * k))


def tone_figures(x: np.ndarray, fs: int, hz: float) -> Dict[str, Optional[float]]:
    """A tone near hz in x: its level (dBV), its frequency as read (Hz: so the rate's error shows in it whole) and THD+N
    to 20 kHz (dB against the tone), every figure by the same method at either rate. The frequency is found from the
    spectrum's peak and the phase the tone gains between the record's halves, then refined with the level by a
    four-parameter sine fit."""
    x = np.asarray(x, dtype=float)
    x = x - x.mean()
    n = len(x)
    w = _bh4(n)
    X = np.fft.rfft(x * w)
    p = np.abs(X) ** 2 * 2.0 / (n * float(np.sum(w ** 2)))
    df = fs / n
    k0 = int(round(hz / df))
    lo_k, hi_k = max(1, k0 - 20), min(len(p) - 2, k0 + 20)
    k = lo_k + int(np.argmax(p[lo_k:hi_k + 1]))
    a, b, c = (math.log(max(p[k - 1], 1e-300)), math.log(max(p[k], 1e-300)), math.log(max(p[k + 1], 1e-300)))
    d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    f0 = (k + d) * df
    # the phase each half gains at f0: the frequency's own correction (exact to well under a ppm on a clean tone)
    h = n // 2
    t = np.arange(h) / fs
    wh = _bh4(h)
    z1 = np.sum(x[:h] * wh * np.exp(-2j * np.pi * f0 * t))
    z2 = np.sum(x[h:2 * h] * wh * np.exp(-2j * np.pi * f0 * (t + h / fs)))
    f = f0 + float(np.angle(z2 / z1)) / (2 * np.pi * (h / fs)) if abs(z1) > 0 and abs(z2) > 0 else f0
    # the four-parameter sine fit (IEEE Std 1057's): amplitude, phase, offset and frequency refined together, so that
    # the tone taken away leaves the rest whole; THD+N is the rest in the band against the tone, read through Hann
    # blocks (a window's skirts round a full-level tone would otherwise be read as the rest)
    t = np.arange(n) / fs
    w0 = 2 * np.pi * f
    for _ in range(6):
        c, s_ = np.cos(w0 * t), np.sin(w0 * t)
        a, b, dc = np.linalg.lstsq(np.column_stack([c, s_, np.ones(n)]), x, rcond=None)[0]
        J = np.column_stack([c, s_, np.ones(n), t * (-a * s_ + b * c)])
        sol = np.linalg.lstsq(J, x - (a * c + b * s_ + dc), rcond=None)[0]
        w0 += sol[3]
        if abs(sol[3]) < 1e-9 * w0:
            break
    c, s_ = np.cos(w0 * t), np.sin(w0 * t)
    a, b, dc = np.linalg.lstsq(np.column_stack([c, s_, np.ones(n)]), x, rcond=None)[0]
    f = float(w0 / (2 * np.pi))
    tone = float(a * a + b * b) / 2.0
    rest_x = x - (a * c + b * s_ + dc)
    rest = band_power(rest_x, fs, THDN_BAND_HZ[0], THDN_BAND_HZ[1])
    return {"levelDbv": 10.0 * math.log10(tone) if tone > 0 else None, "hz": f,
            "thdnDb": 10.0 * math.log10(rest / tone) if tone > 0 and rest > 0 else None}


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

def _verdict(ok: Optional[bool]) -> str:
    return "not read" if ok is None else "pass" if ok else "fail"


def _rng(r: int) -> str:
    return _W.num(r, "dBV", signed=True) + " range"


def _row(rid: str, figure: str, where: str, inp: str, at384, at192, value, unit: str, limit: str,
         ok: Optional[bool], read_unit: Optional[str] = None) -> Dict[str, Any]:
    """One figure: what it is (figure), where it was read (a range, a tone), on which input, as read at 384 and at
    192 kHz (in readUnit), the figure judged (value, in unit: their difference, or the reading itself where only 384
    kHz reads it), its limit in words and its verdict."""
    return {"id": rid, "figure": figure, "where": where, "input": inp,
            "at384": None if at384 is None else round(float(at384), 4),
            "at192": None if at192 is None else round(float(at192), 4),
            "readUnit": unit if read_unit is None else read_unit,
            "value": None if value is None else round(float(value), 4), "unit": unit, "limit": limit,
            "verdict": _verdict(ok)}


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
        hz, db, r = lines.get(ch) or (None, None, None)
        rows.append(_row(f"line|{ch}", "Largest line, 20 to 192 kHz",
                         (_W.num(hz / 1000, "kHz") + " on the " + _rng(r)) if hz is not None else "", "IN " + ch,
                         db, None, db, "dB", "at most " + _W.num(LINE_LIMIT_DB, "dB", signed=True),
                         None if db is None else db <= LINE_LIMIT_DB))
    n_bad = blocks.get("lost")
    secs = blocks.get("seconds")
    rows.append(_row("blocks", "Blocks lost or short", (_W.num(secs, "s") + " captured") if secs else "", "Both",
                     n_bad, None, n_bad, "", f"at most {LOST_BLOCKS_MOST}",
                     None if n_bad is None or not secs or secs < STREAM_S - 1e-6 else n_bad <= LOST_BLOCKS_MOST))
    ppm = rate.get("ppm")
    unc = rate.get("uncertaintyPpm")
    known = ppm is not None and unc is not None and unc <= RATE_TOL_PPM
    rows.append(_row("rate", "True rate",
                     ("to within " + _W.num(unc, "ppm")) if unc is not None else "", "Both", ppm, None, ppm, "ppm",
                     "±" + _W.num(RATE_TOL_PPM, "ppm"), (abs(ppm) <= RATE_TOL_PPM) if known else None))
    return rows


def dac_rows(at: Dict[int, Dict[str, Dict[str, Optional[float]]]]) -> List[Dict[str, Any]]:
    """Part B's rows. at: {rate: {"<tone>|<ch>": tone_figures}} with tones "t1k" and "t20k"."""
    rows: List[Dict[str, Any]] = []
    a, b = at.get(RATE) or {}, at.get(BESIDE) or {}

    def pair(tone, ch, key):
        x, y = (a.get(f"{tone}|{ch}") or {}).get(key), (b.get(f"{tone}|{ch}") or {}).get(key)
        return x, y

    for ch in ("L", "R"):
        x, y = pair("t1k", ch, "levelDbv")
        d = None if x is None or y is None else x - y
        rows.append(_row(f"level1k|{ch}", "Tone level", "997 Hz", "IN " + ch, x, y, d, "dB",
                         "±" + _W.num(LEVEL_TOL_DB, "dB"), None if d is None else abs(d) <= LEVEL_TOL_DB + 1e-9, "dBV"))
    for ch in ("L", "R"):
        x, y = pair("t1k", ch, "hz")
        d = None if x is None or y is None or not y else (x / y - 1.0) * 1e6
        rows.append(_row(f"hz|{ch}", "Tone frequency", "997 Hz", "IN " + ch, x, y, d, "ppm",
                         "±" + _W.num(HZ_TOL_PPM, "ppm"), None if d is None else abs(d) <= HZ_TOL_PPM, "Hz"))
    for ch in ("L", "R"):
        x, y = pair("t1k", ch, "thdnDb")
        d = None if x is None or y is None else x - y
        rows.append(_row(f"thdn|{ch}", "THD+N to 20 kHz", "997 Hz", "IN " + ch, x, y, d, "dB",
                         "±" + _W.num(THDN_TOL_DB, "dB"), None if d is None else abs(d) <= THDN_TOL_DB + 1e-9))
    for ch in ("L", "R"):
        x, y = pair("t20k", ch, "levelDbv")
        d = None if x is None or y is None else x - y
        rows.append(_row(f"level20k|{ch}", "Tone level", "19.1 kHz", "IN " + ch, x, y, d, "dB",
                         "±" + _W.num(LEVEL_TOL_DB, "dB"), None if d is None else abs(d) <= LEVEL_TOL_DB + 1e-9, "dBV"))
    return rows


def passed(part: Optional[Dict[str, Any]]) -> bool:
    """A part passed: kept, with rows, every one of them passed (a row not read is not a pass)."""
    rows = (part or {}).get("rows") or []
    return bool(part) and bool(rows) and all(r.get("verdict") == "pass" for r in rows) and part.get("passed") is True


def record(rows: List[Dict[str, Any]], firmware: Any, notes: Sequence[str] = (), seconds: Optional[float] = None,
           extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A part as it is kept: when, with which firmware, its rows and verdict, its notes and what wasn't measured."""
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
        raise ValueError("the analyzer's serial can't be read, so its check can't be kept as its own")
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
    got = ((top if isinstance(top, dict) else {}).get(unit) or {}).get(KEY)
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


def part_state(part: Optional[Dict[str, Any]], firmware: Any) -> str:
    """One part: "none", "otherFirmware", "failed" or "passed"."""
    if not part:
        return "none"
    fw = part.get("firmware")
    if firmware is None or firmware == FIRMWARE_UNREAD or fw is None or str(fw) != str(firmware):
        return "otherFirmware"
    return "passed" if passed(part) else "failed"


WHY = {
    "noAnalyzer": "The 384 kHz sample rate is offered for an analyzer whose own 384 kHz check has passed. Connect one first.",
    "notChecked": "The 384 kHz sample rate is offered once this analyzer's own 384 kHz check has passed in both its parts: "
                  "with nothing playing, and with a DAC this computer plays to. It has not been run on this analyzer.",
    "partMissing": "Both parts of this analyzer's 384 kHz check must pass: one of them has not been run yet.",
    "failed": "This analyzer's 384 kHz check failed: the figures that failed are in its results. Run that part "
              "again once the cause is found.",
    "otherFirmware": "This analyzer's 384 kHz check was made with other firmware than it runs now (or its firmware "
                     "can't be read), so it counts as not made. Run the check again.",
    "passed": "This analyzer's 384 kHz check passed in both parts with the firmware it runs now: the 384 kHz sample rate can "
              "be turned on. It captures only; nothing plays at that rate.",
    "forced": "The 384 kHz sample rate is on offer for this run of the program without a check (for tests only).",
}


def state(parts: Optional[Dict[str, Any]], *, connected: bool, firmware: Any) -> Dict[str, Any]:
    """Whether 384 kHz capture is available for the analyzer connected, and why: {available, case, words (twelve words
    at most, for the greyed control), why (the (i)'s two or three sentences), checkedAt (the date of the check it rests
    on, when available), parts {quiet, dac}: each part's own state}. case: noAnalyzer, notChecked, partMissing, failed,
    otherFirmware, passed."""
    parts = parts or {}
    ps = {k: part_state(parts.get(k), firmware) for k in PARTS}
    out: Dict[str, Any] = {"available": False, "checkedAt": None, "parts": ps}
    if not connected:
        case, words = "noAnalyzer", "No analyzer connected"
    elif all(v == "none" for v in ps.values()):
        case, words = "notChecked", "Not checked on this analyzer"
    elif any(v == "failed" for v in ps.values()):
        when = max(str(parts[k].get("made") or "") for k in PARTS if ps[k] == "failed")
        case, words = "failed", f"Its 384 kHz check failed on {_day(when)}"
    elif any(v == "otherFirmware" for v in ps.values()):
        case, words = "otherFirmware", "Checked with other firmware"
    elif any(v == "none" for v in ps.values()):
        missing = next(k for k in PARTS if ps[k] == "none")
        case, words = "partMissing", f"Its check “{PART_NAMES[missing]}” is not run yet"
    else:
        case = "passed"
        out["available"] = True
        out["checkedAt"] = max(str(parts[k].get("made") or "") for k in PARTS)
        words = f"Checked on {_day(out['checkedAt'])}"
    out.update(case=case, words=words, why=WHY[case])
    return out


# --- What a program and the window read -----------------------------------------------------------------------------

def view(parts: Optional[Dict[str, Any]], st: Dict[str, Any], firmware: Any) -> Dict[str, Any]:
    """GET /analyzer/check384's body: the availability (state), each part with its name, hint, prompt, its state and
    rows, the tolerances and what was not measured."""
    parts = parts or {}
    out_parts = []
    for k in PARTS:
        p = parts.get(k)
        out_parts.append({"key": k, "name": PART_NAMES[k], "hint": PART_HINTS[k], "state": part_state(p, firmware),
                          "made": (p or {}).get("made"), "firmware": (p or {}).get("firmware"),
                          "rows": copy.deepcopy((p or {}).get("rows") or []), "notes": list((p or {}).get("notes") or []),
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
            if rec.overloaded:
                notes.append(f"The {_rng(r)} overloaded with the inputs shorted at {_W.num(fs / 1000, 'kHz')}: "
                             "its noise was not read. Check the shorting caps.")
                continue
            for ch, x in (("L", rec.left), ("R", rec.right)):
                for lo, hi in BANDS_HZ:
                    noise[f"{fs}|{r}|{int(hi)}|{ch}"] = band_dbv(x, fs, lo, hi)
                if fs == RATE:
                    hz, db = largest_line(x, fs)
                    if db is not None and (ch not in lines or db > lines[ch][1]):
                        lines[ch] = (hz, db, r)
    k += 1
    ctx.progress(k, total, f"{_W.num(STREAM_S, 's')} captured at 384 kHz without a break")
    _stop(ctx)
    blocks, rate = _stream(ctx)
    rows = quiet_rows(noise, lines, blocks, rate)
    return record(rows, getattr(ctx.qa, "firmware", None), notes,
                  extra={"blocks": blocks, "rate": rate})


def _stream(ctx) -> Tuple[Dict[str, Any], Dict[str, Optional[float]]]:
    """STREAM_S captured at 384 kHz without a break (nothing plays: qa403 sends zeros at this rate): the blocks lost
    (a gap in their count, a restart of the stream, an output queue that ran dry, a block the reader dropped) or short,
    and the true rate from when each block arrived."""
    qa = ctx.qa
    fs = int(qa.sample_rate)
    want = int(math.ceil(STREAM_S * fs / STREAM_BLOCK))
    clock = getattr(ctx, "block_clock", None)
    arrivals: List[float] = []
    frames: List[int] = []
    lost = short = 0
    got = 0
    last_index = last_seg = None
    with qa.live(block=STREAM_BLOCK, tone_hz=None, queue_blocks=64,
                 wait_when_full=bool(getattr(ctx, "wait_when_full", False))) as lv:
        while got < want:
            _stop(ctx)
            try:
                b = lv.next_block(timeout=5.0)
            except Exception:                   # noqa: BLE001  no block in time: lost, and the stream is over
                lost += want - got
                break
            if b is None:
                lost += want - got
                break
            if last_index is not None and b.index != last_index + 1:
                lost += max(1, b.index - last_index - 1)
            if last_seg is not None and b.segment != last_seg:
                lost += 1
            if len(b.left) < STREAM_BLOCK:
                short += 1
            last_index, last_seg = b.index, b.segment
            got += 1
            end = int(b.frame_start + len(b.left))
            frames.append(end)
            arrivals.append(float(clock(b)) if clock is not None else float(b.at))
        stats = lv.stats
    lost += int(getattr(stats, "dropped", 0) or 0) + int(getattr(stats, "underruns", 0) or 0)
    secs = got * STREAM_BLOCK / fs
    rate = true_rate(arrivals, frames, fs) if len(frames) >= 2 else {"ppm": None, "uncertaintyPpm": None, "rateHz": None}
    return {"lost": lost + short, "short": short, "blocks": got, "seconds": round(secs, 2)}, rate


def read_dac(raws: Dict[int, Any]) -> Dict[int, Dict[str, Dict[str, Optional[float]]]]:
    """Part B's readings from the two runs' Raws ({rate: Raw, as app.dacsource.acquire returns it}): each tone on each
    input, by tone_figures."""
    out: Dict[int, Dict[str, Dict[str, Optional[float]]]] = {}
    for fs, raw in raws.items():
        got: Dict[str, Dict[str, Optional[float]]] = {}
        for tone, hz in (("t1k", TONE_HZ), ("t20k", HIGH_HZ)):
            for ch in ("L", "R"):
                x = raw.arrays.get(f"{PART_ID[tone]}:{ch}") if raw is not None else None
                if x is None or len(x) < 4096:
                    continue
                got[f"{tone}|{ch}"] = tone_figures(np.asarray(x, dtype=float), int(raw.fs), hz)
        out[int(fs)] = got
    return out


# the parts the DAC plays for part B (their names in app.dacsource's plans and in the test files)
PART_ID = {"t1k": "c384:997", "t20k": "c384:19100"}
