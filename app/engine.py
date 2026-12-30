"""The app's measurements: how each is acquired on the analyzer, and how its recordings are analysed.

Acquisition keeps the raw recordings (Raw), so every analysis setting (window, band, weighting, harmonics, smoothing,
reference, units) can be applied again later from the same data, without measuring again. Analysis is pure: Raw plus
settings in, a JSON-able result out (readings per channel, graph data, a one-line summary, the loopback check).

Levels are dBV at the device / at the inputs, gains dB, phases degrees, frequencies Hz, times seconds unless named."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from qa403 import measure as M
from qa403 import protocol as P
from qa403 import signals
from qa403 import sweep as SW
from qa403.acquisitions import acquiring, replaced
from qa403.response import IR_POINTS, IR_POST_MS, IR_PRE_MS, ir_views  # noqa: F401  (shared with the DAC's response)
from qa403.sweep import LOOPBACK_DELAY_FRAMES, phase_against_generator

from . import idle as _idle
from . import lost as LO
from . import settings as ST
from . import words as W
from . import xcorr as XC
from .settings import CEILING_DBV, DRIVEN, WINDOW_KEYS, wiring

COLS = 960                         # spectrum display columns, log-spaced from FMIN to fs/2
FMIN = 10.0
WAVE_MS = 10.0                     # the waveform view's span
MAX_FRAMES = 1 << 23               # averages x FFT size per measurement, 8M frames (32 MB a channel)
ISO3 = (20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500,
        3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000)
# The ISO point choices as they play, before From and To are applied (a tone within 0.1 % of either is kept): "ISO3"
# every third-octave centre; "ISO" every other one, anchored on 1 kHz as ISO 266's series are (25 Hz to 16 kHz in the
# audio band, not 20 Hz to 20 kHz). GET /api/v1/schema hands these out, so the window's count is the server's.
ISO_POINTS = {"ISO3": list(ISO3), "ISO": list(ISO3[ISO3.index(1000) % 2::2])}
LOOPBACK_GAIN_DB = 0.1             # a straight loopback reads within this of 0 dB
SWEEP_MARGIN = 2048                          # silent frames each side of a log sweep (signals.log_sweep)
MAX_STEPS = 400                    # a level sweep's steps
SMOOTH_PER_OCTAVE = {"None": 96, "48": 48, "24": 24, "12": 12, "6": 6, "3": 3}


KEEP_STEPS = 2                     # a sweep cancelled with this many steps measured is kept as a run, marked stopped


class Cancelled(Exception):
    pass


class MeasureError(Exception):
    pass


@dataclass
class Raw:
    meas: str
    fs: int
    arrays: Dict[str, np.ndarray]
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Ctx:
    """What a measurement needs from the app while it runs."""
    qa: Any
    settings: dict
    should_stop: Callable[[], bool] = lambda: False
    progress: Callable[[int, int, str], None] = lambda k, n, msg: None
    # Ask the person at the bench to do something (swap a load) and wait for them: (text, details). The app's controller
    # silences the outputs meanwhile; it raises Cancelled if they cancel. None: no person to ask.
    pause: Optional[Callable[[str, dict], None]] = None
    # A point of a sweep as it is measured, for whoever shows the curve growing while the job runs:
    # {"trace": which pass or curve ("" where there is one), "x": where, "unit": "Hz" | "dBV" | "s", "L": {reading: value}, "R": {...}}.
    # The readings are quick ones (what the sweep itself reads to choose its ranges); the run's results come from its analysis.
    point: Callable[[dict], None] = lambda p: None
    # The level a measurement set at the device's output plays at is found (its probe, and the level set: level_found),
    # and nothing has been recorded at it yet: the app asks now what it held back until the step was known to reach its
    # level (a recipe step's note, in a run at every level's rounds after the first), silencing the outputs meanwhile
    # and allowing them again after. None: nothing held back.
    ready: Optional[Callable[[], None]] = None
    # A digital run's sink or open stream, lent by the controller for the session [design 12.4, 4.1]; None:
    # app.dacsource opens one from the settings and closes it after the run. Further DAC attributes (dac_levels,
    # characterisation, dac_state_dir ...) are set on the Ctx as plain attributes and read with getattr.
    sink: Any = None
    # What the inputs that don't play read (app.idle.look), for the holds that keep them to the line: "probe" (the
    # probe's final reading), "last" (the last reading at the level set)
    idle: dict = field(default_factory=dict)

    def check(self) -> None:
        if self.should_stop():
            raise Cancelled("cancelled")


class Choice(str):
    """What ctx.pause gives back for a prompt that offered choices: the id of the one made, told from anything typed
    (a reading by hand typed as "finish" is a reading, not the Finish button)."""


# -- shared helpers ---------------------------------------------------------------------------------------------------------
def num(v, dp: int = 4) -> Optional[float]:
    if v is None:
        return None
    v = float(v)
    return round(v, dp) if math.isfinite(v) else None


def exact(v) -> Optional[float]:
    """(0.52.0) A figure a limit grades, kept as measured: never rounded before it is graded (−79.9996 dB, rounded to
    −80.000, passed at most −80 dB). None where there is none."""
    if v is None:
        return None
    v = float(v)
    return v if math.isfinite(v) else None


def exact_agree(chans: dict) -> None:
    """(N5, N6) Each channel's `exact` (the figures a limit grades, unrounded) made to hold what its stored readings hold,
    in place: a figure withheld (None: no signal found, a channel that did not play, a reading left out) has none there
    either, so a limit never grades a figure the readings show as a dash; THD given as a bound keeps the bound itself
    (`thdBound`) unrounded beside its rounding."""
    for ch in (chans or {}).values():
        ex = ch.get("exact") if isinstance(ch, dict) else None
        if not isinstance(ex, dict):
            continue
        for k in list(ex):
            if ch.get(k) is None:
                del ex[k]


def span_judged(lo: Optional[float], hi: Optional[float], least: Optional[float] = None, most: Optional[float] = None,
                lo_open: bool = False, hi_open: bool = False) -> Tuple[Optional[bool], Optional[float]]:
    """(0.52.0) The one rule a figure that is a range or a bound is graded by, for every limit (the page's own, a limit on
    a reading, Three-tone's totals): (True, the end with the least room) where the whole of [lo, hi] meets the limit
    (at least `least`, at most `most`), (False, the end nearest it) where the whole of it breaks it, else (None, None):
    not judged. A figure is the range [v, v]; "< b" is [−∞, b] with its top open (under b: at or under an "at least"
    of b it fails), "> b" [b, +∞] with its bottom open; "at least b" [b, +∞]. A range the limit cuts is not judged."""
    lo = -math.inf if lo is None else float(lo)
    hi = math.inf if hi is None else float(hi)
    if (least is None or lo >= least) and (most is None or hi <= most):
        ends = ([(most - hi, hi)] if most is not None else []) + ([(lo - least, lo)] if least is not None else [])
        return True, (min(ends)[1] if ends else lo)
    if least is not None and (hi < least or (hi == least and hi_open)):
        return False, hi
    if most is not None and (lo > most or (lo == most and lo_open)):
        return False, lo
    return None, None


BAND_EDGES = {"20-20k": (20.0, 20000.0), "22-22k": (22.0, 22000.0), "10-24k": (10.0, 24000.0),
              "20-30k": (20.0, 30000.0), "20-80k": (20.0, 80000.0)}     # 30 and 80 kHz: "common values of high-frequency cutoff" (AMH p.31)


BAND_TOP = 0.45                    # a band is read no higher than this fraction of the rate: above it the converter is rolling off


def band_of(g: dict, fs: int) -> Tuple[float, float]:
    b = g.get("band", "20-20k")
    lo, want = BAND_EDGES.get(b, (g.get("lo", 20.0), g.get("hi", 20000.0)))
    hi = min(want, BAND_TOP * fs)                      # 0.999 x Nyquist ran through the converter's transition band
    if lo >= hi:                                       # an empty band: no analysis can read it, so it is refused in words
        asked = f"The band asked for, {W.hz(lo).replace(' kHz', '') if lo >= 1000 and want >= 1000 else W.hz(lo)} to {W.hz(want)}"
        if want <= lo:
            raise MeasureError(f"{asked}, ends at or below where it starts: set Low-pass above High-pass.")
        need = next((r for r in (96000, 192000) if BAND_TOP * r > lo), None)
        raise MeasureError(f"{asked}, lies above {W.hz(hi)}, the most this rate reads ({BAND_TOP:g} × {W.hz(fs)}): "
                           f"choose a band under it" + (f", or {need // 1000} kHz." if need else "."))
    return float(lo), float(hi)


def band_has_bins(g: dict, fs: int, n: int) -> None:
    """A Custom band holding no bin centre at the run's own FFT size and rate (a kept run analysed with today's band)
    is refused in the words the setting is refused in, rather than read from nothing."""
    words = ST.empty_band_words(g, fs, n)
    if words:
        raise MeasureError(words[0].upper() + words[1:] + ".")


def band_checks(g: dict, fs: int) -> List[dict]:
    """A band asked for beyond what the sample rate captures is cut there: said, with the rate that reaches it."""
    b = g.get("band", "20-20k")
    want = BAND_EDGES.get(b, (g.get("lo", 20.0), g.get("hi", 20000.0)))[1]
    lo, hi = band_of(g, fs)
    if want <= hi + 1.0 or b in ("10-24k",):
        return []
    need = next((r for r in (96000, 192000) if 0.45 * r >= want), None)
    return [{"level": "warn", "id": "band.reach", "reason": "band-reach", "text": f"The band asked for goes to {want / 1000:g} kHz, but at {fs // 1000} kHz the analyzer sees only to "
                                      f"{hi / 1000:.3g} kHz: it was read to there." + (f" {need // 1000} kHz reaches it." if need else "")}]


def weighting_of(g: dict, s: Optional[dict] = None) -> str:
    """The weighting's name for qa403.measure; "User" registers the project's own curve (carried in the settings, so a
    run is analysed again with the curve it was measured with)."""
    w = g.get("weight", "None")
    if w == "User":
        uw = (s or {}).get("userWeighting") or g.get("_userWeighting")
        if not uw or not uw.get("points"):
            raise MeasureError("The User weighting has no curve: import one under Bandwidth & weighting first.")
        return M.register_weighting(uw["points"])
    # CCIR-RMS: AES17-2020's name [AES17 5.2.7] for the ARM curve, the 468 network set 0 dB at 2 kHz
    # [design Decision 13]
    name = {"None": "none", "A": "A", "C": "C", "468": "468", "ARM": "ARM", "CCIR-RMS": "ARM", "RIAA": "RIAA", "RIAA inv": "RIAA inv"}.get(w, "none")
    if g.get("weightUser") == "On":                             # the project's curve on top of the standard one
        uw = (s or {}).get("userWeighting") or g.get("_userWeighting")
        if not uw or not uw.get("points"):
            raise MeasureError("Additional user weighting is On but no curve is imported: import one under Bandwidth & weighting, or turn it off.")
        user = M.register_weighting(uw["points"])
        return user if name == "none" else name + "+" + user
    return name


def user_curve_name(g: dict, s: Optional[dict] = None) -> Optional[str]:
    """The name of the project's own curve where the figure went through it (Weighting User, or With the user curve
    On), for the words that name the weighting; None where it didn't."""
    if g.get("weight") != "User" and g.get("weightUser") != "On":
        return None
    uw = (s or {}).get("userWeighting") or g.get("_userWeighting") or {}
    return str(uw.get("name") or "User")


def columns(f: np.ndarray, db: np.ndarray, fmax: float, cols: int = COLS, fmin: float = FMIN, linear: bool = False) -> Tuple[list, list, list]:
    """dB per bin -> the max, the min and the power mean in each column, in tenths of a dB: the columns evenly spaced on
    a logarithmic frequency scale, or (linear) on a linear one. The max keeps a tone; the mean is what a noise floor
    reads (the loudest of a column's bins rises with how many it holds: +7 dB at 19 kHz on a white floor at 32k)."""
    edges = fmin + (fmax - fmin) * np.arange(cols + 1) / cols if linear else fmin * (fmax / fmin) ** (np.arange(cols + 1) / cols)
    idx = np.searchsorted(f, edges)
    lo, hi = idx[:-1], idx[1:]
    mx, mn, av = np.empty(cols), np.empty(cols), np.empty(cols)
    full = hi > lo
    if full.any():
        end = int(hi[full][-1])
        mx[full] = np.maximum.reduceat(db[:end], lo[full])
        mn[full] = np.minimum.reduceat(db[:end], lo[full])
        pw = 10 ** (db[:end] / 10)
        av[full] = 10 * np.log10(np.maximum(np.add.reduceat(pw, lo[full]) / (hi[full] - lo[full]), 1e-30))
    if (~full).any():
        centre = ((edges[:-1] + edges[1:]) / 2 if linear else np.sqrt(edges[:-1] * edges[1:]))[~full]
        near = np.clip(np.round(centre / (f[1] - f[0])).astype(int), 0, len(f) - 1)
        mx[~full] = mn[~full] = av[~full] = db[near]
    return np.round(mx * 10).astype(int).tolist(), np.round(mn * 10).astype(int).tolist(), np.round(av * 10).astype(int).tolist()


BAND_BASE = {"Base 10": 10 ** 0.3, "Base 2": 2.0}       # the octave ratio of the band grid: IEC 61260-1:2014's default, or base 2
ISO_THIRDS = (20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500,
              3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000)                     # ISO 266 nominal centres
ISO_OCTAVES = (31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
BAND_MIN_BINS = 2                  # a band narrower than this many bins is left out: the FFT can't resolve it


def band_power(f: np.ndarray, bin_hz: float, pwr: np.ndarray, a: float, b: float) -> Tuple[float, float]:
    """(power, bins' worth) of the band [a, b) from a spectrum's bins, each bin's cell (its centre +/- half a bin) weighted
    by its overlap with the band: counted whole by their centres, the low bands moved +/-1 dB at the default FFT."""
    lo, hi = f - bin_hz / 2, f + bin_hz / 2
    w = np.clip(np.minimum(hi, b) - np.maximum(lo, a), 0.0, bin_hz) / bin_hz
    return float(np.sum(w * pwr)), float(np.sum(w))


def nominal_hz(fc: float, per_octave: int) -> float:
    """The ISO 266 nominal frequency for a band centre (thirds and octaves), else the centre to three figures."""
    table = ISO_THIRDS if per_octave == 3 else ISO_OCTAVES if per_octave == 1 else ()
    for nom in table:
        if abs(math.log(fc / nom)) < math.log(1.04):
            return float(nom)
    return float(f"{fc:.3g}")


def band_graph(sps: Dict[str, M.Spectrum], fs: int, per_octave: int = 3, base: str = "Base 10") -> dict:
    """The spectra added up into bands 1/per_octave of an octave wide on the IEC 61260 grid (base 10: G = 10^0.3, or base
    2), from 20 Hz to 20 kHz or 0.45 x the rate: {perOctave, base, f, lo, hi, nominal, L, R, unresolved} with each band's
    level in dBV, its edge bins weighted by their overlap. Bands narrower than BAND_MIN_BINS bins are left out and
    counted in `unresolved`: the FFT can't resolve them (two 1/3-octave bands at 4k)."""
    n = int(per_octave)
    G = BAND_BASE.get(base, BAND_BASE["Base 10"])
    top = min(20000.0, 0.45 * fs)
    half = G ** (1 / (2 * n))
    # even b: the IEC grid's centres sit half a band off the 1 kHz line (G^((2k+1)/(2b))); odd b: on it (G^(k/b))
    off = 0.5 if n % 2 == 0 else 0.0

    def fc_of(k):
        return 1000.0 * G ** ((k + off) / n)
    lo_k = int(math.floor(n * (math.log(20.0 / 1000.0) / math.log(G)) - off - 0.5))
    hi_k = int(math.ceil(n * (math.log(top / 1000.0) / math.log(G)) - off + 0.5))
    out = {"perOctave": n, "base": base, "f": [], "lo": [], "hi": [], "nominal": [], "L": [], "R": [], "unresolved": 0}
    bin_hz = next(iter(sps.values())).bin_hz if sps else 1.0
    for k in range(lo_k, hi_k + 1):
        fc = fc_of(k)
        a, b = fc / half, fc * half
        if fc < 20.0 * 0.99 or fc > top * 1.01:          # centres from 20 Hz to the top (20 kHz, or 0.45 x the rate)
            continue
        if b - a < BAND_MIN_BINS * bin_hz:
            out["unresolved"] += 1
            continue
        row = {}
        for c, sp in sps.items():
            p, _ = band_power(sp.f, sp.bin_hz, sp.pwr, a, b)
            row[c] = num(M.db_power(p), 2) if p > 0 else None
        out["f"].append(num(fc, 4)); out["lo"].append(num(a, 4)); out["hi"].append(num(b, 4)); out["nominal"].append(nominal_hz(fc, n))
        for c in row:
            out[c].append(row[c])
    return out


def spectrum_graph(sps: Dict[str, M.Spectrum], fs: int, zoom: Optional[Tuple[float, float]] = None, linear: bool = False) -> dict:
    """The spectra as columns for the graph, log-spaced or (linear: "lin" true in what is returned) evenly spaced in
    hertz: the whole band, or, zoomed, just (from, to) Hz at the same number of columns: every bin of a narrow stretch."""
    fmin, fmax = FMIN, fs / 2
    if zoom:
        fmin, fmax = max(FMIN, float(zoom[0])), min(fs / 2, float(zoom[1]))
        if not fmax > fmin * 1.0001:
            fmin, fmax = FMIN, fs / 2
    out = {"fmin": fmin, "fmax": fmax, "cols": COLS, "lin": bool(linear), "binHz": num(next(iter(sps.values())).bin_hz, 6) if sps else None}
    for c, sp in sps.items():
        db = 20 * np.log10(np.maximum(sp.amp, 1e-12))
        out[c + "mx"], out[c + "mn"], out[c + "av"] = columns(sp.f, db, fmax, COLS, fmin, linear)      # av: each column's power mean, for a floor
        if sp.peak_amp is not None:                    # peak hold: the loudest any one block reached, per column
            out[c + "pk"] = columns(sp.f, 20 * np.log10(np.maximum(sp.peak_amp, 1e-12)), fmax, COLS, fmin, linear)[0]
    return out


SPEC_ROWS = 160                    # the spectrogram's rows at most (more blocks are averaged in runs of them)
SPEC_COLS = 256
SPEC_OFFSET = 200                  # stored as one byte per cell: whole dB plus this, 0..255 (-200 to +55 dBV)


def block_hop(starts: Optional[Sequence[int]], segments: Optional[Sequence[int]], nfft: int) -> int:
    """Frames from one block's start to the next: the median step between starts within a record, or the block itself
    when the starts aren't known (consecutive blocks) or every block is a record of its own."""
    if not starts or len(starts) < 2:
        return nfft
    segs = list(segments) if segments is not None and len(segments) == len(starts) else [0] * len(starts)
    steps = [b - a for (a, b), (sa, sb) in zip(zip(starts[:-1], starts[1:]), zip(segs[:-1], segs[1:])) if sa == sb and 0 < b - a <= nfft]
    return int(np.median(steps)) if steps else nfft


def segments_of(starts: Optional[Sequence[int]], segments: Optional[Sequence[int]]) -> Optional[List[int]]:
    """The record each block came from: `segments` where they are recorded, one per block; otherwise a new record
    wherever a block's start is not after the one before it (the blocks in the order taken). A Level & distortion run
    longer than 2^22 frames is taken in several records, each restarting at the same frames and none writing its
    segment: the blocks at one start were counted as one, half the averages [design F4/F5 5: each its own capture, the
    effective number the number set]. The rule is the program's own; block_hop already passes over such steps."""
    if not starts:
        return None
    n = len(starts)
    if segments is not None and len(segments) == n:
        return list(segments)
    out, seg = [], 0
    for i in range(n):
        if i and int(starts[i]) <= int(starts[i - 1]):
            seg += 1
        out.append(seg)
    return out


def record_count(n: int, nfft: int, starts: Optional[Sequence[int]], segments: Optional[Sequence[int]]) -> int:
    """How many contiguous records contiguous_records would rebuild n blocks of nfft frames into."""
    if not starts or len(starts) != n or n == 0:
        return 1 if n else 0
    segs = list(segments) if segments is not None and len(segments) == n else [0] * n
    order = sorted(range(n), key=lambda i: (segs[i], int(starts[i])))
    count, last = 0, None
    for i in order:
        s = int(starts[i])
        if last is None or segs[i] != last[0] or not 0 <= s - last[1] <= nfft:
            count += 1
        last = (segs[i], s)
    return count


def contiguous_records(blocks: np.ndarray, starts: Optional[Sequence[int]] = None, segments: Optional[Sequence[int]] = None) -> List[np.ndarray]:
    """The blocks rebuilt into the contiguous records they were cut from, each frame once: consecutive blocks of one
    record joined, overlapping ones (live, at the Faster hop) joined by their new part only, and a new record begun at a
    record boundary (another `segments` value, or a gap). Without starts the blocks are taken as one record laid end to
    end, as they were recorded in one go."""
    blocks = np.asarray(blocks)
    n, nfft = blocks.shape[0], blocks.shape[1]
    if not starts or len(starts) != n:
        return [np.concatenate(list(blocks))] if n else []
    segs = list(segments) if segments is not None and len(segments) == n else [0] * n
    order = sorted(range(n), key=lambda i: (segs[i], int(starts[i])))
    recs, cur, last = [], [], None
    for i in order:
        s = int(starts[i])
        if cur and segs[i] == last[0] and 0 < s - last[1] <= nfft:
            cur.append(blocks[i][nfft - (s - last[1]):])     # the part not already in the record
        elif cur and segs[i] == last[0] and s == last[1]:
            continue                                         # the same block twice
        else:
            if cur:
                recs.append(np.concatenate(cur))
            cur = [blocks[i]]
        last = (segs[i], s)
    if cur:
        recs.append(np.concatenate(cur))
    return recs


def spectrogram_graph(arrays: Dict[str, np.ndarray], fs: int, win: str, starts: Optional[Sequence[int]] = None,
                      segments: Optional[Sequence[int]] = None) -> Optional[dict]:
    """The spectrum of each block in turn, oldest first: how hum, noise and microphonics change over the recording.
    Rows of `merge` consecutive blocks power-averaged, SPEC_COLS log-spaced columns (each its loudest bin), whole dB
    as bytes, base64. A row's time is the blocks' hop (live blocks overlap: the axis ran N/hop too long), and `records`
    says how many separate records the blocks came from (a gap of unknown length between each)."""
    import base64
    n_blocks, nfft = arrays["L"].shape
    if n_blocks < 4:
        return None
    merge = int(math.ceil(n_blocks / SPEC_ROWS))
    rows = n_blocks // merge
    hop = block_hop(starts, segments, nfft)
    out = {"rows": rows, "cols": SPEC_COLS, "fmin": FMIN, "fmax": fs / 2, "dt": merge * hop / fs, "offset": SPEC_OFFSET,
           "blocks": n_blocks, "merge": merge, "hop": hop / fs, "block": nfft / fs,
           "records": record_count(n_blocks, nfft, starts, segments)}
    for c in "LR":
        grid = np.empty((rows, SPEC_COLS), dtype=np.uint8)
        for r in range(rows):
            seg = arrays[c][r * merge:(r + 1) * merge].astype(float)
            sp = M.average_spectra(list(seg), fs, win, "power") if merge > 1 else M.spectrum(seg[0], fs, win)
            _, _, av = columns(sp.f, 20 * np.log10(np.maximum(sp.amp, 1e-12)), fs / 2, cols=SPEC_COLS)     # the column's mean: the loudest bin tilted the colours 11 dB
            grid[r] = np.clip(np.round(np.asarray(av) / 10.0) + SPEC_OFFSET, 0, 255).astype(np.uint8)
        out[c] = base64.b64encode(grid.tobytes()).decode("ascii")
    return out


SG_ROWS = 120                      # a block's spectrogram: at most this many frames
# A log sweep's spectrogram (Frequency response): at most this many frames, an eighth of a frame apart or further. The
# sweep crosses the picture as a line and its harmonics as lines above it: at 1280 wide the plot is some 650 pixels
# across, so 320 frames give each two and the lines stay lines; the result kept with each run grows by 320 x 256 bytes
# a channel, some 220 kB as base64 for both (a default sweep's result held about 220 kB before 0.32.0: its impulse
# and harmonics views and the waterfall and burst decay it then had, together). More frames would only repeat pixels and double what a run keeps.
SWEEP_SG_ROWS = 320


def block_spectrogram(xs: Dict[str, np.ndarray], fs: int, win: str, frame: int, most: int = SG_ROWS,
                      overlap: int = 4) -> Optional[dict]:
    """One block's spectrogram: short FFTs of `frame` points through it, 1/`overlap` of a frame apart or further (at
    most `most` of them), oldest first; SPEC_COLS log-spaced columns (each its loudest bin), whole dB as bytes, base64,
    as spectrogram_graph keeps them. None when the block holds under two frames."""
    import base64
    if not xs:
        return None
    n = min(len(x) for x in xs.values())
    frame = int(frame)
    if n < 2 * frame:
        return None
    hop = max(frame // overlap, int(math.ceil((n - frame) / (most - 1))))
    starts = np.arange(0, n - frame + 1, hop)
    out = {"rows": len(starts), "cols": SPEC_COLS, "fmin": FMIN, "fmax": fs / 2, "dt": hop / fs, "offset": SPEC_OFFSET,
           "frame": frame, "frameMs": num(frame / fs * 1000, 3), "hopMs": num(hop / fs * 1000, 3), "blocks": 1, "merge": 1}
    for c, x in xs.items():
        x = np.asarray(x, dtype=float)
        grid = np.empty((len(starts), SPEC_COLS), dtype=np.uint8)
        for r, s0 in enumerate(starts):
            seg = x[s0:s0 + frame]
            sp = M.spectrum(seg - seg.mean(), fs, win)
            _, _, av = columns(sp.f, 20 * np.log10(np.maximum(sp.amp, 1e-12)), fs / 2, cols=SPEC_COLS)
            grid[r] = np.clip(np.round(np.asarray(av) / 10.0) + SPEC_OFFSET, 0, 255).astype(np.uint8)
        out[c] = base64.b64encode(grid.tobytes()).decode("ascii")
    return out


def sweep_spectrogram(raw: "Raw", frame: int) -> Optional[dict]:
    """A log sweep's spectrogram: short FFTs of `frame` points through the whole recording of each input (Hann), at
    most SWEEP_SG_ROWS of them; None where the run kept no recording of its inputs."""
    xs = {c: np.asarray(raw.arrays[c], dtype=float) for c in "LR" if c in raw.arrays and np.ndim(raw.arrays[c]) == 1}
    return block_spectrogram(xs, raw.fs, "hann", frame, most=SWEEP_SG_ROWS, overlap=8) if len(xs) == 2 else None


def waveform_graph(xs: Dict[str, np.ndarray], fs: int, dc_removed: bool = False) -> dict:
    n = int(WAVE_MS / 1000 * fs)
    step = max(1, n // 600)
    out = {"ms": WAVE_MS, "dt": step / fs}
    for c, x in xs.items():
        seg = np.asarray(x[:n], dtype=float)
        if dc_removed:
            seg = seg - float(np.mean(x))
        out[c] = [round(float(v), 9) for v in seg[::step]]
    return out


ENV_POINTS = 1500                  # the envelope's points at most


def envelope_graph(xs: Dict[str, np.ndarray], fs: int, f0: Optional[float] = None) -> dict:
    """The level against time over the whole block, dBV: the RMS of short windows (the fewest whole periods of a tone
    that make a millisecond, so a tone's own cycle doesn't ripple the trace: one period of 1 kHz, 7 of 2.1 kHz, one
    10 ms period of 100 Hz; 5 ms with no tone, so noise reads steadily), DC taken off, at most ENV_POINTS windows spread
    over the block. Bursts, fades, gating, a compressor pumping, dropouts: what the scope's few milliseconds don't show."""
    n = min(len(x) for x in xs.values())
    # with a tone: the fewest whole periods that make a millisecond (two periods rippled 0.4 dB at 2.1 kHz: not whole)
    if f0 and f0 > 0:
        k0 = max(1, math.ceil(f0 * 0.001))
        # of the whole-period counts from a millisecond's worth up, the one nearest a whole number of samples (7 periods
        # of 2.1 kHz are exactly 160 samples at 48 kHz; 3 are 68.57, and the fraction left a 0.05 dB ripple)
        k = min(range(k0, k0 + 8), key=lambda kk: (abs(kk * fs / f0 - round(kk * fs / f0)), kk))
        win = int(round(k * fs / f0))
    else:
        win = int(0.005 * fs)
    win = max(8, min(win, n))
    hop = max(win // 2, int(math.ceil((n - win) / ENV_POINTS)) or 1)
    starts = np.arange(0, n - win + 1, hop)
    out = {"dt": hop / fs, "t0": win / 2 / fs, "winMs": round(win / fs * 1000, 4), "ms": round(n / fs * 1000, 4)}
    for c, x in xs.items():
        x = np.asarray(x[:n], dtype=float)
        x = x - x.mean()
        cs = np.concatenate([[0.0], np.cumsum(x * x)])
        p = (cs[starts + win] - cs[starts]) / win
        out[c] = [round(float(v), 3) for v in 10 * np.log10(np.maximum(p, 1e-30))]
    return out


def stretch_view(xs: Dict[str, np.ndarray], fs: int, a: int, b: int, win: str, f0: Optional[float]) -> dict:
    """Frames a to b of a recording on their own: their spectrum (window `win`, all of them in one transform), their
    waveform and level, as a sweep step's preview has them, to look into one part of a block (a burst, a click, the
    moment a tone changes)."""
    seg = {c: np.asarray(x[a:b], dtype=float) for c, x in xs.items()}
    w = WINDOW_KEYS.get(win, "hann")
    sps = {c: M.spectrum(x - x.mean(), fs, w) for c, x in seg.items()}
    lv = {c: num(20 * math.log10(max(float(np.sqrt(np.mean((x - x.mean()) ** 2))), 1e-15)), 2) for c, x in seg.items()}
    pk = {c: num(float(np.max(np.abs(x))), 6) for c, x in seg.items()}
    return {"i": "stretch", "f": num(a / fs * 1000, 4), "dbv": num(b / fs * 1000, 4), "from": num(a / fs * 1000, 4), "to": num(b / fs * 1000, 4),
            "frames": int(b - a), "window": win, "binHz": num(fs / (b - a), 4), "levels": lv, "peaks": pk, "inputRange": None,
            "spectrum": spectrum_graph(sps, fs), "waveform": scope_graph(seg, fs, None, ms=min(10.0, (b - a) / fs * 1000), trig="Free")}


LISTEN_MIN_S = 4.0                 # what's left is repeated to at least this long, to be heard
LISTEN_MAX_S = 20.0
LISTEN_PEAK = 0.5                  # and raised so its peak is half of full scale (-6 dBFS)


def _band_only(x: np.ndarray, fs: int, lo: float, hi: float) -> np.ndarray:
    """x through the band, zero-phase, by FFT, the edges rounded over a sixth of an octave so it doesn't ring."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / fs)
    g = np.ones(len(f))
    a, b = lo * 2 ** (-1 / 6), hi * 2 ** (1 / 6)
    g[f < a] = 0.0
    g[f > b] = 0.0
    up = (f >= a) & (f < lo)
    g[up] = 0.5 - 0.5 * np.cos(np.pi * (np.log(f[up] / a) / np.log(lo / a)))
    dn = (f > hi) & (f <= b)
    g[dn] = 0.5 + 0.5 * np.cos(np.pi * (np.log(f[dn] / hi) / np.log(b / hi)))
    return np.fft.irfft(X * g, len(x))


def _faded(x: np.ndarray, fs: int, ms: float = 10.0) -> np.ndarray:
    k = min(int(ms / 1000 * fs), len(x) // 4)
    if k > 1:
        w = 0.5 - 0.5 * np.cos(np.pi * np.arange(k) / k)
        x = x.copy()
        x[:k] *= w
        x[-k:] *= w[::-1]
    return x


def listen_signal(meas: str, raw: Raw, results: dict) -> Tuple[Dict[str, np.ndarray], dict]:
    """What's left of a run, to be heard (Cabot: listening to the distortion products tells what kind they are):
    Level & distortion and the generator, the residual, each block less its own fitted fundamental and DC, in the run's
    band; Intermodulation by sidebands (SMPTE, DIN, a pair read so), the high tone's demodulated envelope: the low tone
    filtered off, the high tone's amplitude demodulated, the carrier filtered off again, as an analog SMPTE analyzer
    outputs it. Every block in turn with short fades, repeated to LISTEN_MIN_S; raised so the peak is LISTEN_PEAK.
    Returns ({L, R: samples, full scale 1}, {what, rate, seconds, gainDb (how far it was raised), rmsV {L, R} (before)}).
    Raises MeasureError when the run has nothing of the kind."""
    fs = int(raw.fs)
    if meas in ("thd", "gen"):
        f0 = results.get("fundamentalHz")
        if not f0:
            raise MeasureError("No fundamental to take out: this run had no tone to read.")
        lo, hi = results.get("band") or [20.0, 20000.0]
        hi = min(float(hi), 0.45 * fs)
        what = f"the residual: the record less its {float(f0):.6g} Hz fundamental, {float(lo):g} Hz to {hi / 1000:g} kHz"
        def part(x):
            # the frequency refined on the block first (the results keep it to 0.1 mHz, which over a block leaves microvolts
            # of the fundamental behind), and the residual filtered mirrored end to end: the inputs drift after a range
            # change, and a block whose ends differ by millivolts would otherwise ring at the band's edge
            x = np.asarray(x, dtype=float)
            f = M.tone_frequency(x, fs, float(f0))
            a, b, dc = fit_fundamental(x, f, fs)
            t = np.arange(len(x)) / fs
            r = x - (a * np.sin(2 * np.pi * f * t) + b * np.cos(2 * np.pi * f * t) + dc)
            u = (t - t.mean()) / max(float(np.ptp(t)), 1e-9)
            r = r - np.polyval(np.polyfit(u, r, 3), u)          # the drift's slow curve too: nothing of it is audio
            return _band_only(np.concatenate([r, r[::-1]]), fs, float(lo), hi)[:len(r)]
    elif meas == "imd" and results.get("mode") == "Single" and results.get("std") in ("SMPTE", "DIN", "Custom") and results.get("f1") and results.get("f2") \
            and (raw.meta.get("kind") or "Sidebands") == "Sidebands":
        f_lo, f_hi = sorted((float(results["f1"]), float(results["f2"])))
        cut = min(max(4 * f_lo, 0.25 * f_hi), 0.6 * f_hi)       # under the high tone's sidebands, over the low tone's harmonics
        what = f"the {f_hi:g} Hz tone's demodulated envelope: the products of {f_lo:g} Hz on it, as an SMPTE analyzer hears them"
        def part(x):
            x = np.asarray(x, dtype=float)
            X = np.fft.fft(x - x.mean())
            f = np.fft.fftfreq(len(x), 1 / fs)
            z = np.fft.ifft(np.where((f > cut) & (f < min(2 * f_hi - cut, 0.45 * fs)), 2 * X, 0))   # the high tone and its sidebands, analytic
            env = np.abs(z)
            env = env - env.mean()
            return _band_only(np.concatenate([env, env[::-1]]), fs, 5.0, min(f_hi - cut, 0.45 * fs))[:len(env)]
    else:
        raise MeasureError("Listening is for a Level & distortion or Signal generator run's residual, or an IMD run read by sidebands (SMPTE, DIN).")
    out, rms = {}, {}
    for c in "LR":
        a = raw.arrays[c]
        blocks = a if np.ndim(a) == 2 else [a]
        parts = [_faded(part(b), fs) for b in blocks]
        y = np.concatenate(parts)
        rms[c] = float(np.sqrt(np.mean(y ** 2)))
        reps = max(1, int(math.ceil(LISTEN_MIN_S * fs / max(len(y), 1))))
        out[c] = np.tile(y, reps)[: int(LISTEN_MAX_S * fs)]
    peak = max(float(np.max(np.abs(v))) for v in out.values()) if out else 0.0
    gain = LISTEN_PEAK / peak if peak > 0 else 1.0
    for c in out:
        out[c] = out[c] * gain
    return out, {"what": what, "rate": fs, "seconds": num(len(out["L"]) / fs, 3), "gainDb": num(20 * math.log10(gain), 2),
                 "rmsV": {c: num(v, 9) for c, v in rms.items()}}


FIT_FRAMES = 1 << 18               # the fundamental is fitted over at most this much of the block


def fit_fundamental(x: np.ndarray, f: float, fs: int) -> Tuple[float, float, float]:
    """(a, b, dc) of the least-squares fit x ~ a sin(2 pi f t) + b cos(2 pi f t) + dc over the block: exact for a tone
    whatever bin it falls on."""
    x = np.asarray(x[:FIT_FRAMES], dtype=float)
    t = np.arange(len(x)) / fs
    w = 2 * np.pi * f * t
    A = np.stack([np.sin(w), np.cos(w), np.ones_like(w)], axis=1)
    (a, b, dc), *_ = np.linalg.lstsq(A, x, rcond=None)
    return float(a), float(b), float(dc)


GLITCH_K = 12.0                    # a step this many times the residual's typical step (from its median deviation)...
GLITCH_MAX_CLUSTERS = 3            # ...in at most this many places in a block: more is the device's own, every cycle
GLITCH_FLOOR_V = 1e-5              # and above 10 uV, so the analyzer's own grass never counts


def glitches(x: np.ndarray, fs: int, f0: Optional[float]) -> Optional[dict]:
    """A glitch in one block: what's left once the tone and DC are fitted out (or DC alone, with no tone) holding one
    to GLITCH_MAX_CLUSTERS spikes GLITCH_K times its typical size and above GLITCH_FLOOR_V: a crackle, a dropout, a
    valve's intermittent contact. Spikes in every cycle (crossover distortion, a rectifier's buzz) are the device's own
    and don't count. Returns {at (seconds into the block), peakV, times (the spike against the typical size), snippet
    (+/-2 ms of the residual, volts)} or None."""
    x = np.asarray(x, dtype=float)
    if f0:
        # the tone and its harmonics to H10 fitted out (least squares), so a device's own distortion neither sets the
        # threshold nor reads as a spike: a 10 mV crackle on a 10 V tone was missed at 0.1 % THD before
        t = np.arange(len(x)) / fs
        hs = [h for h in range(1, 11) if h * f0 < 0.45 * fs]
        cols = [np.ones_like(t)]
        for h in hs:
            cols += [np.sin(2 * np.pi * h * f0 * t), np.cos(2 * np.pi * h * f0 * t)]
        A = np.stack(cols, axis=1)
        coef, *_ = np.linalg.lstsq(A[:FIT_FRAMES], x[:FIT_FRAMES], rcond=None)
        r = x - A @ coef
    else:
        r = x - float(np.median(x))
    # A crackle is sharp; hum and harmonics are smooth: look for it in the sample-to-sample steps, where a 1 mV pop
    # stands hundreds of times over the noise even under 100 uV of hum.
    d = np.diff(r)
    sigma = 1.4826 * float(np.median(np.abs(d - np.median(d))))
    if sigma <= 0:
        return None
    big = np.abs(d) > max(GLITCH_K * sigma, GLITCH_FLOOR_V)
    if not big.any():
        return None
    idx = np.flatnonzero(big)
    gap = int(0.002 * fs)                               # spikes within 2 ms are one place
    clusters = 1 + int(np.sum(np.diff(idx) > gap))
    cycles = f0 * len(x) / fs if f0 else 0.0
    if f0 and cycles >= 3 and len(idx) >= 3:
        # the device's own (crossover kinks, a rectifier's buzz through it) repeat with the tone: their times fold onto
        # the same phase of the cycle. Spikes within a tenth of a cycle of each other are one event.
        starts = idx[np.concatenate([[True], np.diff(idx) > max(1, int(0.1 * fs / f0))])]
        if len(starts) >= 3:
            ph = np.exp(2j * np.pi * ((starts / fs) * f0 % 1.0))
            # two phases a cycle (both zero crossings): fold at twice the frequency as well
            ph2 = np.exp(2j * np.pi * ((starts / fs) * 2 * f0 % 1.0))
            if max(abs(ph.mean()), abs(ph2.mean())) > 0.8:
                return None
    elif clusters > GLITCH_MAX_CLUSTERS:
        return None
    if f0 and cycles >= 3 and clusters > 2 * GLITCH_MAX_CLUSTERS:
        return None                                     # many places, not periodic: not one crackle either (a buzz)
    j = int(idx[np.argmax(np.abs(d[idx]))])
    k = j + int(np.argmax(np.abs(r[j:j + 2])))          # the sample the step leads to or from
    w = int(0.002 * fs)
    seg = r[max(0, k - w):k + w]
    step = max(1, len(seg) // 200)
    return {"at": num(k / fs, 4), "peakV": num(float(abs(r[k])), 4), "times": num(float(abs(d[j]) / sigma), 1),
            "clusters": clusters, "snippet": [num(float(v), 7) for v in seg[::step]], "snippetMs": num(len(seg) / fs * 1000, 2)}


SCOPE_PRE = 0.1                    # an edge trigger shows this much of the span before the crossing
SCOPE_POINTS = 1200


def edge_trigger(x: np.ndarray, level: float, rising: bool, pre: int, n: int) -> Optional[int]:
    """The first frame, at least `pre` in and with n - pre frames after it, where x crosses `level` going up (or
    down); None if it never does."""
    x = np.asarray(x, dtype=float)
    a, b = x[:-1], x[1:]
    hit = np.flatnonzero((a < level) & (b >= level)) if rising else np.flatnonzero((a > level) & (b <= level))
    hit = hit[(hit + 1 >= pre) & (hit + 1 + (n - pre) <= len(x))]
    return int(hit[0]) + 1 if len(hit) else None


SCOPE_MAX_POINTS = 4000            # a short span is drawn between its samples, band-limited, up to this many points
SCOPE_UP = 8                       # at most this many points to a sample
SCOPE_TAPS = 64                    # the interpolator's reach either side, in samples (Kaiser-windowed sinc): flat to
                                   # about 25 uV in 0.5 V up to 0.44 of the rate (21 kHz at 48 kHz): display only


def scope_interp(x: np.ndarray, i0: int, n: int, up: int, frac: float = 0.0) -> np.ndarray:
    """n frames of x from i0 (+ frac of a frame), with up - 1 points between each two, band-limited (a Kaiser-windowed sinc reaching
    SCOPE_TAPS samples either side; reflected at the recording's ends): what the signal does between its samples, so a
    tone near the top of the band draws as the sine it is, not as straight lines between two or three samples a cycle."""
    x = np.asarray(x, dtype=float)
    L = SCOPE_TAPS
    lo, hi = i0 - L + 1, i0 + n + L
    idx = np.arange(lo, hi)
    idx = np.where(idx < 0, -idx, idx)
    idx = np.where(idx >= len(x), 2 * (len(x) - 1) - idx, idx)
    seg = x[np.clip(idx, 0, len(x) - 1)]
    rows = np.lib.stride_tricks.sliding_window_view(seg, 2 * L)[:n]            # row i: x[i0 + i - L + 1 .. i0 + i + L]
    q = np.arange(-L + 1, L + 1)
    out = np.empty((n, up))
    beta = 8.0
    for j in range(up):
        t = j / up + frac - q                                                  # from each sample to the point wanted
        w = np.i0(beta * np.sqrt(np.clip(1 - (t / L) ** 2, 0, 1))) / np.i0(beta)
        out[:, j] = rows @ (np.sinc(t) * w)
    return out.ravel()


def scope_graph(xs: Dict[str, np.ndarray], fs: int, f0: Optional[float], ref: str = "L", ms: Optional[float] = None,
                trig: str = "Tone", level: float = 0.0, ch: str = "L") -> dict:
    """The scope: `ms` of the recording (None: 10 ms, or two periods of a low tone) from where the trigger says.
    "Tone": the fundamental's first rising zero crossing on `ref` (both channels from the same frame, so their timing
    compares). "Rising", "Falling": where channel `ch` crosses `level` volts, a tenth of the span shown before it.
    "Free": the start of the block. With a fundamental, each channel's residual too: the signal less its own fitted
    fundamental and DC (harmonics, crossover spikes and noise, in time). A span short enough is drawn between its
    samples too (scope_interp), and then starts at least SCOPE_TAPS frames into the recording."""
    span = float(ms) if ms else (max(WAVE_MS, 2000.0 / f0) if f0 else WAVE_MS)
    total = min(len(x) for x in xs.values())
    n = max(16, min(int(span / 1000 * fs), total))
    span = n / fs * 1000
    fits = {c: fit_fundamental(x, f0, fs) for c, x in xs.items()} if f0 else {}
    step = max(1, n // SCOPE_POINTS)
    up = 1 if step > 1 else max(1, min(SCOPE_UP, SCOPE_MAX_POINTS // n))      # a short span: points between the samples
    # drawn between its samples, the trace keeps the interpolator's reach from the recording's ends where it can
    edge = SCOPE_TAPS if up > 1 and total >= n + 2 * SCOPE_TAPS else 0
    i0, pre, found, frac = edge, 0, True, 0.0
    if trig in ("Rising", "Falling"):
        pre = int(SCOPE_PRE * n)
        xt = np.asarray(xs[ch if ch in xs else next(iter(xs))], dtype=float)
        i = edge_trigger(xt, float(level), trig == "Rising", pre + edge, n + 2 * edge)
        found = i is not None
        i0 = (i - pre) if found else edge
        pre = pre if found else 0
        if found and up > 1:                                                  # the crossing itself, between the samples
            fine = scope_interp(xt, i - 2, 2, 64)                              # the two frames before it, 1/64 frame apart
            d = fine - float(level)
            hit = np.flatnonzero((d[:-1] < 0) & (d[1:] >= 0)) if trig == "Rising" else np.flatnonzero((d[:-1] > 0) & (d[1:] <= 0))
            if len(hit):
                j = int(hit[-1])
                t = (j + d[j] / (d[j] - d[j + 1])) / 64.0                     # frames after i - 2
                i0, frac = i - 2 - pre + int(math.floor(t)), t - math.floor(t)
    elif trig == "Tone" and f0:
        if ref not in fits or math.hypot(*fits[ref][:2]) == 0:
            ref = max(fits, key=lambda c: math.hypot(*fits[c][:2]))
        a, b, _ = fits[ref]
        phi = math.atan2(b, a)                            # a sin + b cos = A sin(w t + phi)
        t0 = ((-phi) % (2 * math.pi)) / (2 * math.pi * f0)
        t0 += math.ceil(max(0.0, edge / fs - t0) * f0) / f0                  # whole periods on, past the edge
        i0 = min(int(round(t0 * fs)), max(0, total - n - edge))
        if up > 1 and i0 == int(round(t0 * fs)):                                # drawn between samples: from the crossing itself
            i0, frac = int(math.floor(t0 * fs)), t0 * fs - math.floor(t0 * fs)
    out = {"ms": round(span, 4), "dt": step / fs / up, "interp": up, "trigger": trig == "Tone" and bool(f0), "preMs": round(pre / fs * 1000, 4),
           "trig": {"kind": trig if (trig != "Tone" or f0) else "Free", "found": found, "level": float(level), "ch": ch}, "residualRms": {}}

    def trace(x):
        x = np.asarray(x, dtype=float)
        m = min(n, len(x) - i0)
        return scope_interp(x, i0, m, up, frac) if up > 1 else x[i0:i0 + m][::step]
    if not f0:
        for c, x in xs.items():
            out[c] = [round(float(v), 9) for v in trace(x)]
        return out
    for c, x in xs.items():
        x = np.asarray(x, dtype=float)
        y = trace(x)
        k = i0 + (np.arange(len(y)) * step if up == 1 else frac + np.arange(len(y)) / up)   # where each point falls, in frames
        a, b, dc = fits[c]
        w = 2 * np.pi * f0 * k / fs
        res = y - (a * np.sin(w) + b * np.cos(w) + dc)
        out[c] = [round(float(v), 9) for v in y]
        out["r" + c] = [round(float(v), 10) for v in res]
        allk = np.arange(min(len(x), FIT_FRAMES))
        wa = 2 * np.pi * f0 * allk / fs
        out["residualRms"][c] = num(float(np.sqrt(np.mean((x[allk] - (a * np.sin(wa) + b * np.cos(wa) + dc)) ** 2))), 10)
    return out


SPUR_ABOVE_DB = 10.0               # a peak counts as a spur at least this far above the floor around it, and far enough
SPUR_FALSE = 0.0005                # that noise alone would make one that high in one spectrum in 2000: one measurement in 1000
                                   # over its two channels (see spurs)
SPUR_COUNT = 10
SPUR_MAINS_TOP = 50                # mains multiples named up to this one (3 kHz at 60 Hz)
SPUR_BLOCK = 64                    # the floor: the median of each 64-bin block



def _peaks_over_floor(sp: M.Spectrum, lo: float):
    """spurs()' peaks before any is left out or named: the bins of the local maxima from `lo` to 0.45 x the rate that
    stand over the floor around them by its gate, with that floor per bin (power, and as a tone's amplitude)."""
    amp = sp.amp
    n = len(amp)
    nb = n // SPUR_BLOCK
    floor = np.repeat(np.median(sp.pwr[: nb * SPUR_BLOCK].reshape(nb, SPUR_BLOCK), axis=1) / M._median_factor(sp.averages),
                      SPUR_BLOCK)
    floor = np.concatenate([floor, np.full(n - len(floor), floor[-1] if len(floor) else 0.0)])
    floor_amp = np.sqrt(np.maximum(floor * M.enbw_at(sp.window, sp.nfft), 1e-300))         # a bin's noise as a tone's amplitude
    lobe = M._LOBE.get(sp.window, 2)
    bin_hz = sp.bin_hz
    top = 0.45 * sp.fs
    k = np.arange(2, n - 2)
    in_range = (sp.f[k] >= lo) & (sp.f[k] <= top)
    peak = (amp[k] >= amp[k - 1]) & (amp[k] >= amp[k + 1]) & (amp[k] > amp[k - 2]) & (amp[k] > amp[k + 2])
    ks = k[peak & in_range]
    with np.errstate(divide="ignore"):
        above = 20 * np.log10(amp[ks] / floor_amp[ks])
    m_avg = max(1, sp.averages)
    # the gate: a bin's power over the floor estimated for its 64-bin block, at the quantile that lets noise alone past
    # once in 1/SPUR_FALSE spectra across every bin searched (the window's correlation makes the searched bins fewer
    # independent ones), the block median's own scatter in (ratio_gate). The old fixed margin on top of the
    # chi-squared tail (2 dB read off one unit, then 2 sigma of the floor) made the detector hundreds of times stricter
    # than its stated 1 in 20: on pure noise it listed nothing in 600 spectra, and lines 11 to 13 dB over the floor
    # went unlisted
    corr = sum(M.bin_correlation(sp.window, d) ** 2 for d in range(0, 9)) * 2 - 1
    searched = max(1.0, float(in_range.sum()) / corr)         # every bin in range can throw the peak, not only today's maxima
    gate = M.ratio_gate(round(SPUR_FALSE / M.TAIL_ALLOWANCE / searched, 14), round(M.lobe_dof(sp.window, 1, m_avg), 6),
                        round(M.noise_rel_sd(sp.window, SPUR_BLOCK, m_avg), 6))
    ks = ks[above >= max(SPUR_ABOVE_DB, 10 * math.log10(gate))]
    return ks, floor, floor_amp


def spurs(sp: M.Spectrum, f0: Optional[float], mains: float, lo: float = 10.0, other: Optional[float] = None) -> List[dict]:
    """The largest peaks that are neither the tone nor its harmonics: hum (labelled with its multiple of the mains as
    the hum was read: measured where it stands clear, so both tiles name the same lines), a power supply's whine,
    interference. Local maxima well over the floor around them (the mean noise per bin, from the median of their
    64-bin block), from `lo` to 0.45 x the rate, largest first. "Well over": SPUR_ABOVE_DB, or more
    where needed so that noise alone, across all the bins searched, would reach it only once in 1/SPUR_FALSE spectra
    (one measurement in 1000 over its two channels; asked of ratio_gate measure.TAIL_ALLOWANCE times smaller, for
    the tail it under-rates): about 14.2 dB for one 64k Hann spectrum, 10 dB once a few are
    averaged (the floor estimate's own scatter is in the quantile: measure.ratio_gate). At 1 in 20 spectra a clean
    tone listed a spur in 13 % of runs. `other`: the mains as read at the other nominal, where the signal shows its
    lines and none of the project's (the check says so): its multiples are named as mains too, with that nominal, never
    "spur"."""
    amp = sp.amp
    n = len(amp)
    lobe = M._LOBE.get(sp.window, 2)
    bin_hz = sp.bin_hz
    top = 0.45 * sp.fs
    ks, floor, floor_amp = _peaks_over_floor(sp, lo)
    if f0:
        hs = np.arange(1, max(1, int(top / f0)) + 1) * f0     # the fundamental always, above 0.45 x the rate too
        near = np.min(np.abs(sp.f[ks][:, None] - hs[None, :]), axis=1) <= (lobe + 2) * bin_hz if len(ks) else np.array([], bool)
        ks = ks[~near] if len(ks) else ks
    ks = sorted(ks, key=lambda i: -amp[i])[:SPUR_COUNT]
    def level(i):                 # the power across the peak's lobe less the noise in it: free of the window's scalloping
        a, b = max(0, i - lobe), min(n, i + lobe + 1)
        return math.sqrt(max(float(np.sum(sp.pwr[a:b])) - (b - a) * float(floor[i]), float(amp[i]) ** 2))
    fund = level(int(np.argmax(amp[max(0, int(round(f0 / bin_hz)) - lobe): int(round(f0 / bin_hz)) + lobe + 1]))
                 + max(0, int(round(f0 / bin_hz)) - lobe)) if f0 else None
    out = []
    for i in ks:
        i = int(i)
        f = float(sp.f[i]) + M._peak_offset(amp, i) * bin_hz
        m = round(f / mains) if mains else 0
        mo = round(f / other) if other else 0
        # a multiple of the mains, up to the 50th: above that, coarse bins put any frequency near some multiple
        if 1 <= mo <= SPUR_MAINS_TOP and abs(f - mo * other) <= max(2 * bin_hz, 0.5):
            what = f"mains × {mo} ({W.mains_nominal(other):g} Hz)"
        else:
            what = f"mains × {m}" if 1 <= m <= SPUR_MAINS_TOP and abs(f - m * mains) <= max(2 * bin_hz, 0.5) else "spur"
        v = level(i)
        out.append({"hz": num(f, 3), "dbv": num(M.dbv(v), 2), "dbc": num(20 * math.log10(v / fund), 2) if fund else None,
                    "above": num(20 * math.log10(amp[i] / floor_amp[i]), 1), "what": what})
    return out


def dft_at(x: np.ndarray, f: float, fs: int) -> complex:
    w = M.window("hann", len(x))
    k = np.arange(len(x))
    return complex(np.sum(x * w * np.exp(-2j * np.pi * f * k / fs)))


def distinct_bins(pts: List[float], fs: int, n: int) -> List[float]:
    """Stepped tones are played bin-centred, so set points that round to the same FFT bin would measure one tone twice
    (20 and 21.19 Hz are both bin 14 of a 32k FFT at 48 kHz): keep the first of each."""
    seen, out = set(), []
    for f in pts:
        k = int(round(signals.bin_centred(f, fs, n) * n / fs))        # the bin the tone will be played on (an odd one by preference)
        if k >= 1 and k not in seen:
            seen.add(k)
            out.append(f)
    return out


def sweep_sizes(pts: List[float], fs: int, n: int, adaptive: bool) -> Tuple[List[float], List[int]]:
    """(the set points kept, each one's FFT size). Adaptive: n, doubled for the low steps until the tone sits on bin 32
    or higher. Set points that round to the same bin of their own FFT are measured once."""
    if not adaptive:
        keep = distinct_bins(pts, fs, n)
        return keep, [n] * len(keep)
    seen, keep, ns = set(), [], []
    for f in pts:
        nk = SW.adaptive_n(f, fs, n)
        k = int(round(signals.bin_centred(f, fs, nk) * nk / fs))
        if k >= 1 and (nk, k) not in seen:
            seen.add((nk, k))
            keep.append(f)
            ns.append(nk)
    return keep, ns


HUM_HIDE_HZ = 12.0                 # a tone this near a mains multiple takes the hum there out with it (the notch is 10 Hz or more)
HUM_HARM_HZ = 2.0                  # a harmonic this near one is read with the hum on top of it
HUM_ORDERS = 6                     # the mains' multiples that carry hum worth the warning


def mains_hit(f: float, mains: float, within: float, orders: int = HUM_ORDERS) -> Optional[int]:
    """Which multiple of the mains (1 = the mains itself, up to `orders`) lies within `within` Hz of f; None if none."""
    if not f or not mains:
        return None
    n = int(round(f / mains))
    return n if 1 <= n <= orders and abs(f - n * mains) <= within else None


MAINS_CLEAR_BINS = 2 * M._LOBE["hann"] + 2   # a stepped tone this many bins or more from every mains multiple's own (fractional) bin is
                                             # clear of its hum: the tone's Hann lobe (2 bins either side) and the hum's (2 either
                                             # side of a line that falls between bins) don't meet; nearer, the hum reads as the tone


def mains_bins(mains: float, fs: int, n: int, orders: int = HUM_ORDERS) -> List[float]:
    """The bins, fractional, that the mains' first `orders` multiples fall on in an n-point FFT (100 Hz: bin 68.27 at
    48 kHz on 32768)."""
    return [m * mains * n / fs for m in range(1, orders + 1)] if mains else []


def off_mains(pts: List[float], fs: int, n: int, mains: float, start: Optional[float] = None, stop: Optional[float] = None,
              bins: int = MAINS_CLEAR_BINS) -> Tuple[List[float], List[Tuple[float, float]], List[float]]:
    """Stepped tones clear of the mains' multiples (to HUM_ORDERS), so the device's own hum isn't read as the tone
    (crosstalk, common-mode rejection: a 49.8 Hz step read -100 dBV of hum as -100 dB of leak). A tone is clear when the
    bin it is played on lies `bins` or more from every multiple's fractional bin. One that isn't goes to the nearest clear
    bin (upward first on a tie) of a long period (as signals.bin_centred keeps), strictly between the tone kept before it
    and the next tone asked for, and inside From..To; with none there it is left out. The tones come back rising, each
    on its own bin. Returns (the tones, [(asked, played)] moved, [asked] left out)."""
    if not mains:
        return list(pts), [], []
    hz = fs / n
    hum = mains_bins(mains, fs, n)
    top = n // 2 - 1
    lo = max(1, math.ceil(start / hz - 1e-9)) if start else 1
    hi = min(top, math.floor(stop / hz + 1e-9)) if stop else top
    clear = lambda k: k >= 1 and all(abs(k - h) >= bins for h in hum)                                # noqa: E731
    long_ = lambda k: int(round(signals.bin_centred(k * hz, fs, n) / hz)) == k                      # noqa: E731
    asked = sorted((int(round(signals.bin_centred(f, fs, n) / hz)), f) for f in pts)
    out, out_k, moved, dropped = [], [], [], []
    for i, (k, f) in enumerate(asked):
        prev = out_k[-1] if out_k else 0
        nxt = asked[i + 1][0] if i + 1 < len(asked) else top + 1
        if clear(k):
            if k > prev:
                out.append(f)
                out_k.append(k)
            continue                                   # a bin already played: once is enough
        lo_k, hi_k = max(prev + 1, lo), min(nxt - 1, hi)
        cands = [c for c in range(lo_k, hi_k + 1) if clear(c) and long_(c)]
        if not cands:
            dropped.append(f)
            continue
        c = min(cands, key=lambda c: (abs(c - k), -c))
        out.append(c * hz)
        out_k.append(c)
        moved.append((f, c * hz))
    return out, moved, dropped


STEADY_MIN_STEPS = 3               # a tone's steady background is read from this many other steps or more


def step_spectra(records: Sequence[np.ndarray], fs: int, window_name: str = "hann") -> np.ndarray:
    """Each step's power spectrum of one input (steps x bins), as a tone's lobe is read from it."""
    return np.stack([M.spectrum(np.asarray(x, dtype=float), fs, window_name).pwr for x in records])


def steady_lobes(pwr: np.ndarray, tones: Sequence[float], fs: int, lobe: int) -> List[Optional[float]]:
    """For each step's tone: the power the listening input holds in that tone's lobe in the other steps, their median:
    what stays there whatever plays (a hum line's skirt; a tone 6 bins from a 100 uV line still read -130 dB of it as
    leak), each step's own tone left out. None with fewer than STEADY_MIN_STEPS other steps."""
    m = len(tones)
    if m < STEADY_MIN_STEPS + 1 or pwr.shape[0] != m:
        return [None] * m
    hz = fs / (2 * (pwr.shape[1] - 1))
    out = []
    for i, f in enumerate(tones):
        k = int(round(f / hz))
        p = pwr[:, max(k - lobe, 1):k + lobe + 1].sum(axis=1)
        out.append(float(np.median(np.delete(p, i))))
    return out


def on_steady(p: float, noise: float, steady: Optional[float], need: float) -> bool:
    """Whether a tone's reading (p, its lobe less the noise beside it) can't be told from what its lobe holds in every
    step (steady_lobes): the steady part over the noise is more than 1 / need of it."""
    return steady is not None and (steady - noise) * need > p


def _hann_kernel(d: float) -> float:
    """The power a Hann-windowed line puts in a bin d bins from it, against its power in its own centre bin (a long record)."""
    if abs(abs(d) - 1.0) < 1e-9:
        return 0.25
    return float((np.sinc(d) / (1.0 - d * d)) ** 2)


def hum_skirts(pwr: np.ndarray, tones: Sequence[float], fs: int, mains: float, window_name: str = "hann") -> List[float]:
    """For each step's tone: the power the mains' own lines (to HUM_ORDERS) put in its lobe through the window's skirt,
    each line read from its own lobe (less the noise beside it) in the steps' per-bin median spectrum (a step's own tone
    stands in one step only). A tone even MAINS_CLEAR_BINS from a 1 mV line reads -50 dB of it, with any number of steps;
    steady_lobes needs STEADY_MIN_STEPS others to see it. Nothing (0) for a window other than Hann, or no mains."""
    m = len(tones)
    if not mains or window_name != "hann" or not m or pwr.shape[0] == 0:
        return [0.0] * m
    n = 2 * (pwr.shape[1] - 1)
    hz, lobe = fs / n, M._LOBE[window_name]
    med = np.median(pwr, axis=0)
    lines = []
    for h in mains_bins(float(mains), fs, n):
        k = int(round(h))
        if k - lobe < 1 or k + lobe + 18 >= len(med):
            continue
        p = float(med[k - lobe:k + lobe + 1].sum()) - (2 * lobe + 1) * M._local_noise(med, k, lobe) / M._median_factor(1)
        if p > 0:
            lines.append((h, p / sum(_hann_kernel(b - h) for b in range(k - lobe, k + lobe + 1))))
    out = []
    for f in tones:
        k = int(round(f / hz))
        out.append(sum(a * sum(_hann_kernel(b - h) for b in range(max(k - lobe, 1), k + lobe + 1))
                       for h, a in lines if abs(k - h) > lobe))
    return out


MAINS_OTHER = {50.0: 60.0, 60.0: 50.0}
MAINS_OTHER_FALSE = 1e-3           # a line of the other family counts where noise alone would pass this often, its positions together


def other_mains(pwr: np.ndarray, fs: int, mains: float, window_name: str = "hann") -> Optional[dict]:
    """Whether a listening input hums at the other nominal's multiples (50 Hz where Mains is 60, 60 where it is 50):
    the per-bin median across the steps' power spectra (step_spectra: each step's own tone stands in one step only, so
    the median leaves it out), read at the other family's multiples up to HUM_ORDERS that lie MAINS_CLEAR_BINS or more from every
    multiple of the set one. A line counts where its lobe stands harmonic_gate over the noise beside it. Returns
    {other, lines: [Hz counted], bins: [their fractional bins], n} where two or more count; else None."""
    other = MAINS_OTHER.get(float(mains))
    if not other or pwr.shape[0] < STEADY_MIN_STEPS:
        return None
    n = 2 * (pwr.shape[1] - 1)
    pwr = np.median(pwr, axis=0)
    lobe = M._LOBE.get(window_name, 2)
    own = mains_bins(float(mains), fs, n)
    cand = [(m * other, h) for m, h in zip(range(1, HUM_ORDERS + 1), mains_bins(other, fs, n))
            if all(abs(h - b) >= MAINS_CLEAR_BINS for b in own) and h + lobe + 20 < len(pwr)]
    if not cand:
        return None
    gate = M.harmonic_gate(1, lobe, positions=HUM_ORDERS, false=MAINS_OTHER_FALSE, window_name=window_name, noise_bins=32)
    lines = []
    for f, h in cand:
        k = int(round(h))
        if k - lobe - 18 < 1:
            continue
        raw = float(pwr[k - lobe:k + lobe + 1].sum())
        noise = (2 * lobe + 1) * M._local_noise(pwr, k, lobe) / M._median_factor(1)
        if noise > 0 and raw / noise >= gate:
            lines.append((f, h))
    if len(lines) < 2:
        return None
    return {"other": other, "lines": [f for f, _ in lines], "bins": [h for _, h in lines], "n": n}


def other_mains_hits(found: Optional[dict], tones: Sequence[float], fs: int) -> List[int]:
    """The indices of the tones within MAINS_CLEAR_BINS of a counted line of the other family (other_mains)."""
    if not found:
        return []
    hz = fs / found["n"]
    return [i for i, f in enumerate(tones) if any(abs(f / hz - h) < MAINS_CLEAR_BINS for h in found["bins"])]


_OUTCOME = {"ok": "noted", "warn": "cannot tell", "bad": "failed"}


def ck(level: str, cid: str, text: str, reason: Optional[str] = None, affects: Sequence[str] = (),
       at: Optional[Sequence[float]] = None, outcome: Optional[str] = None) -> dict:
    """An after-run check of a sweep as it is kept: its level and words as before, and beside them its id, its result
    (from the level unless given: ok noted, warn cannot tell, bad failed), the reason it is not confirmed, the figures it
    bears on and the steps it was found at (`at`: their frequencies in Hz, or a level sweep's levels in dBV; None where
    it is of the whole run)."""
    out = {"level": level, "id": cid, "outcome": outcome or _OUTCOME[level], "affects": list(affects), "text": text}
    if reason:
        out["reason"] = reason
    if at is not None:
        out["at"] = [float(x) for x in at]
    return out


def other_mains_text(found: dict, mains: float, hit_lines: Sequence[float], what: str) -> str:
    """The warning: the listening input hums at the other family's multiples, the setting doesn't."""
    near = " and ".join(f"{f:g}" for f in hit_lines)
    there = (f": tones near {near} Hz may read that hum as {what} and are given as bounds" if hit_lines else "")
    return (f"The listening input hums at multiples of {found['other']:g} Hz, but Mains is set to {mains:g} Hz{there}. "
            f"Set Mains to {found['other']:g} Hz and run again.")


def mains_move_checks(meta: dict, what: str) -> List[dict]:
    """The checks for the tones off_mains moved or left out (`what`: what the hum would be read as)."""
    out = []
    mv, dr = meta.get("moved") or [], meta.get("dropped") or []
    if mv:
        out.append(ck("ok", "sweep.moved_off_mains", (
            f"{len(mv)} tone{'s' if len(mv) > 1 else ''} moved off a multiple of the mains, to the nearest bin {MAINS_CLEAR_BINS} or more "
            f"from it, clear of the hum line itself (a strong line's skirt reaching further is checked tone by tone): "
            + ", ".join(f"{a:.4g} → {b:.4g} Hz" for a, b in mv[:4]) + (", …" if len(mv) > 4 else "")),
            "moved-off-mains", at=[b for _, b in mv]))
    if dr:
        out.append(ck("warn", "sweep.left_off_mains", (
            f"{len(dr)} tone{'s' if len(dr) > 1 else ''} left out: no bin between {'their' if len(dr) > 1 else 'its'} neighbours is clear of the mains' "
            "multiples at this FFT size (a larger FFT reads them): " + ", ".join(f"{a:.4g} Hz" for a in dr[:6]) + (", …" if len(dr) > 6 else "")),
            "left-off-mains", ["xtalk"], at=list(dr)))
    return out


def notch_hz(fs: int, n: int, win: str, kind: str = "lobe") -> float:
    """Half the width of THD+N's notch for this FFT size and window: 10 Hz, or the window's main lobe and a bin; for
    the AES17-2020 notch (`kind` "aes17"), the lobe and a bin alone, the rest weighted by its response [design
    Decision 8]."""
    lobe_hz = (M._LOBE.get(win, 2) + 1) * fs / n
    return lobe_hz if kind == "aes17" else max(10.0, lobe_hz)


def hum_checks(f0: Optional[float], mains: float, notch: float = HUM_HIDE_HZ, harm: float = HUM_HARM_HZ,
               top: Optional[float] = None, q: Optional[float] = None) -> List[dict]:
    """A tone on the mains or one of its first multiples hides any hum there inside THD+N's notch, and THD+N reads low;
    a harmonic of the tone on one reads the hum as distortion. "Stay well away from the 50 Hz, 100 Hz, and 150 Hz
    area" (Metzler, Audio Measurement Handbook, p.25). `notch`: the run's own notch half-width (notch_hz: 17.6 Hz at
    48 kHz on 8k, 35 at 96 kHz; a fixed 12 Hz missed those), `harm`: how near a harmonic reads a line (two bins),
    `top`: the highest frequency the run reads (0.45 x the rate), when known. The frequency suggested instead is 20 Hz or
    more and under `top`; where the notch is so wide that none within 75 Hz is clear of every multiple (FFT 4096 at
    48 kHz, or 8192 with the wide windows), the check says so and that a larger FFT narrows the notch. `q`: the
    AES17-2020 notch's Q, where that notch is chosen: `notch` is then the band it removes outright (the lobe and a
    bin), and a multiple outside it that the second-order response still takes 3 dB or more off is said to be
    weighted, by how much, not removed [AES17 5.2.8; design Decision 8]."""
    if not f0:
        return []
    out = []
    n = mains_hit(f0, mains, notch)

    def weighted(f):
        # each of the first HUM_ORDERS multiples outside the band removed outright that the notch's response (Q q) at f
        # takes 3 dB or more off: [(order, dB)], every one of them, not the nearest alone (a 330 Hz tone weights the
        # 300 Hz hum 6.07 dB down at Q 3, its nearest multiple, 350 Hz, being the 7th) [AES17 5.2.8; design Decision 8]
        if not q:
            return []
        ms = np.arange(1, HUM_ORDERS + 1)
        g = 10.0 * np.log10(np.maximum(M.aes17_notch_gain(ms * mains, f, q), 1e-30))
        return [(int(m), float(d)) for m, d in zip(ms, g) if abs(f - m * mains) > notch and d <= -3.0]

    for m, g_db in weighted(f0):
        out.append({"level": "warn", "id": "tone.mains", "reason": "mains-near", "text": f"The tone at {f0:.4g} Hz is {abs(f0 - m * mains):.3g} Hz from the mains"
                                             + ("" if m == 1 else f"' {_ordinal(m)} multiple") + f" ({m * mains:g} Hz): "
                                             f"THD+N's notch (Q {q:g}) weights any hum there {-g_db:.3g} dB down, and THD+N reads it that much low."})
    if n:
        def clear_of(f, by_q):
            return (f >= 20.0 and (top is None or f < top)
                    # every multiple, not the nearest alone: a notch wider than half the mains reaches past the next one
                    and all(abs(f - m * mains) > notch for m in range(1, HUM_ORDERS + 1))
                    and all(mains_hit(k * f, mains, harm) is None for k in (2, 3))
                    # and under the AES17-2020 notch none weighted 3 dB or more by its response
                    and not (by_q and weighted(f)))
        near = [f0 + d * s for d in range(15, 80, 5) for s in (1, -1)]
        clear = next((f for f in near if clear_of(f, True)), None)
        if clear is not None:
            tail = f"{clear:.4g} Hz would count it."
        elif q and any(clear_of(f, False) for f in near):
            tail = (f"No frequency within 75 Hz keeps every one of the mains' first {HUM_ORDERS} multiples clear of the "
                    f"notch: its response (Q {q:g}) weights one or more of them 3 dB or more down at each.")
        else:
            tail = (f"No frequency within 75 Hz is clear of the mains' multiples at this FFT size "
                    f"(the notch is {notch:.3g} Hz either side of the tone): a larger FFT narrows it.")
        out.append({"level": "warn", "id": "tone.mains", "reason": "mains-near", "text": f"The tone at {f0:.4g} Hz sits on the mains" + ("" if n == 1 else f"' {_ordinal(n)} multiple")
                                             + f" ({n * mains:g} Hz): any hum there is taken out with the tone, and THD+N reads low. "
                                             + tail})
    hits = [(k, mains_hit(k * f0, mains, harm)) for k in (2, 3)]
    hits = [(k, m) for k, m in hits if m]
    if hits and not n:
        k, m = hits[0]
        out.append({"level": "ok", "id": "tone.mains", "text": f"The tone's H{k} ({k * f0:.4g} Hz) falls on the mains' {_ordinal(m) + ' multiple' if m > 1 else 'own frequency'}"
                                           f" ({m * mains:g} Hz): if there is hum, THD reads it as distortion."})
    return out


def _ordinal(n: int) -> str:
    return {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth"}.get(n, f"{n}th")


def sweep_hum_checks(steps: List[dict], played: str, mains: float, notch: float = HUM_HIDE_HZ) -> List[dict]:
    """A stepped frequency sweep: the steps whose tone sits on the mains or a multiple (their THD+N leaves the hum out),
    and a dip in THD+N there, which "should always be recognized as an indication that a hum problem exists"
    (Metzler, AMH pp.31-32): the hum is in THD+N at every other step."""
    on = [st for st in steps if mains_hit(st["f"], mains, notch)]
    if not on:
        return []
    fs_on = ", ".join(f"{st['f']:.3g}" for st in on)
    out = [ck("ok", "sweep.on_mains", f"The steps at {fs_on} Hz sit on the mains or its multiples: THD+N there leaves any hum out with the tone.",
              "on-mains", ["thdn"], at=[st["f"] for st in on])]
    dips = []
    for st in on:
        i = steps.index(st)
        near = [x for x in steps[max(0, i - 2):i] + steps[i + 1:i + 3] if not mains_hit(x["f"], mains, notch)]
        for c in played:
            here = (st.get(c) or {}).get("thdn")
            around = [(x.get(c) or {}).get("thdn") for x in near if (x.get(c) or {}).get("thdn") is not None]
            if here is not None and len(around) >= 2 and float(np.median(around)) - here >= 3.0:
                dips.append((st["f"], c, float(np.median(around)) - here))
    if dips:
        f, c, d = max(dips, key=lambda x: x[2])
        out.append(ck("warn", "sweep.thdn_dip", f"THD+N dips by {d:.1f} dB at {f:.3g} Hz ({c}), on the mains: hum is a part of THD+N at the other "
                                                "steps. The device or the bench has a hum problem; the Noise & hum page says which line.",
                      "thdn-dip", ["thdn", "worstThdn", "bestThdn"], at=[f]))
    return out


def regulated_summary(meta: dict) -> Optional[dict]:
    """A regulated sweep: at how many steps the output was held within REGULATE_TOL_DB, and where it wasn't. The steps
    left out (missing) count among the steps, never as held. capped: where the generator reached the ceiling (at any
    reading, one that came back later too) or was stopped short of a limit, cappedWhy saying which ("ceiling", "limit");
    lost: where the held input heard no tone on a reading, and the generator was not raised on it (lostLast: that
    reading ended the take; a run kept before lostLast was had only those, in lost)."""
    rs = [(m["f"], m.get("regulated")) for m in meta.get("steps") or [] if m.get("regulated")]
    ms = [(m["f"], m.get("regulated")) for m in meta.get("missing") or [] if m.get("regulated")]
    if not rs and not ms:
        return None
    capped = [(f, r) for f, r in rs + ms if r["capped"] or r.get("ceilingTries")]
    return {"steps": len(rs) + len(ms), "held": sum(1 for _, r in rs if r["held"]), "capped": [num(f, 4) for f, _ in capped],
            "cappedWhy": [r.get("why") or "ceiling" for _, r in capped],
            "missed": [num(f, 4) for f, r in rs if not r["held"] and not r["capped"] and not _lost_last(r)],
            "lost": [num(f, 4) for f, r in rs + ms if r.get("lost")], "tolDb": REGULATE_TOL_DB}


def _lost_last(r: dict) -> bool:
    """A regulated step's take ended on a reading whose held input heard no tone (a run kept before lostLast was: lost)."""
    return bool(r.get("lostLast", r.get("lost")))


def regulated_checks(meta: dict, limit_why: Optional[str] = None) -> List[dict]:
    """The checks a regulated sweep adds; limit_why names what the sweep's stop level is (parts_limit's why, or the
    inputs' limit), where a step was held short of it."""
    r = regulated_summary(meta)
    if not r:
        return []
    out = [ck("ok", "sweep.regulated", f"The output was held within {r['tolDb']:g} dB of its target at {r['held']} of {r['steps']} steps.",
              "output-held")]
    steps = [m for m in meta.get("steps") or [] if m.get("regulated")]
    gone = [m for m in meta.get("missing") or [] if m.get("regulated")]
    top = [m["f"] for m in steps if m["regulated"]["capped"] and m["regulated"].get("why", "ceiling") in (None, "ceiling")]
    if top:
        out.append(ck("warn", "sweep.held_ceiling", f"At {W.where(top)} the generator reached the ceiling before the output reached its target: "
                                                    "the device's gain is lowest there.", "held-at-ceiling", ["gainMin", "gainMax"], at=top))
    # played at the ceiling, not capped by it: a step that came back down, and one that ended there all the same (held
    # within the tolerance at the ceiling, its tries run out, its tone lost), each said as it went
    ceiling = drive_ceiling(meta["drive"]) if meta.get("drive") else None
    back = [m for m in steps + gone if m["regulated"].get("ceilingTries") and m["f"] not in top]
    for ms, how in (([m for m in back if ceiling is None or m.get("dbv") is None or m["dbv"] < ceiling - 1e-6],
                     "though the step did not end there"),
                    ([m for m in back if ceiling is not None and m.get("dbv") is not None and m["dbv"] >= ceiling - 1e-6],
                     "and the step ended there")):
        if ms:
            n = sum(m["regulated"]["ceilingTries"] for m in ms)
            out.append(ck("warn", "sweep.played_ceiling", f"At {W.where([m['f'] for m in ms])} the generator played at the ceiling for "
                                                            f"{n} reading{'' if n == 1 else 's'}, {how}.", "played-at-ceiling", at=[m["f"] for m in ms]))
    lim = [m["f"] for m in steps if m["regulated"]["capped"] and m["regulated"].get("why") == "limit"]
    if lim:
        out.append(ck("warn", "sweep.held_short", f"At {W.where(lim)} the output was held short of its target, so that no input "
                                                  f"passed {limit_why or 'the most this sweep may reach'}: another input's gain is higher there.",
                      "held-short", ["gainMin", "gainMax"], at=lim))
    if r["missed"]:
        # as many readings as the steps took (those that came up on the limit in half moves took more than the tries)
        ns = sorted({int(m["regulated"].get("tries") or REGULATE_TRIES) for m in steps if not m["regulated"]["held"]
                     and not m["regulated"]["capped"] and not _lost_last(m["regulated"])} or {REGULATE_TRIES})
        n = f"{ns[0]}" if len(ns) == 1 else f"{ns[0]} to {ns[-1]}"
        out.append(ck("warn", "sweep.not_held", f"At {W.where(r['missed'])} the output wasn't within {r['tolDb']:g} dB "
                                                f"after {n} reading{'' if ns[-1] == 1 else 's'}: a device whose gain changes "
                                                "with level there.", "not-held", at=r["missed"]))
    retaken = set(meta.get("retaken") or [])
    for fs, how in (([m["f"] for m in steps if m["regulated"].get("lost") and m["f"] in retaken], "the step was taken again"),
                    ([m["f"] for m in steps if m["regulated"].get("lost") and m["f"] not in retaken and _lost_last(m["regulated"])],
                     "the step was kept as read"),
                    ([m["f"] for m in steps if m["regulated"].get("lost") and m["f"] not in retaken and not _lost_last(m["regulated"])],
                     "the step was read again, lower, and kept from a reading that held its tone"),
                    ([m["f"] for m in gone if m["regulated"].get("lost")], "the step was left out")):
        if fs:
            out.append(ck("warn", "sweep.held_lost", f"At {W.where(fs)} the held input (IN {meta.get('channels', 'L')[0]}) heard no tone: "
                                                       f"the generator was not raised on that reading, and {how}.", "held-lost", at=fs))
    return out


def _steps(n: int, what: str = "") -> str:
    """'1 step', '4 steps': a count in plain words."""
    return f"{n} {what}step" + ("" if n == 1 else "s")


def _sweep_checks(steps: List[dict], played: str, mains: Optional[float] = None, reach: Optional[float] = None,
                  thd_reach: Optional[float] = None, settle_on: str = "Keep the last", fs: Optional[int] = None,
                  win: str = "Hann", fft: int = 0, level_sweep: bool = False, generator: bool = False) -> List[dict]:
    """A stepped sweep's checks: steps that never settled, harmonics beyond the figures' reach, steps too few bins up to
    read harmonics. level_sweep: the steps all play one tone, and are told apart by their levels (dBV, the generator's
    when generator), so the words name the levels and the one tone."""
    out = []
    loose = [st for st in steps if st["settled"] is False]
    if loose:
        # how far apart its readings were (and which is kept: the last, or with settleOn "Keep the median try" the try
        # nearest the tries' median), and the likely cause when the tone is near a mains multiple: a beat between the
        # tone and the hum, slower than a reading, that never settles (Metzler, AMH p.57)
        spreads = [st.get("spread") for st in loose if st.get("spread") is not None]
        kept = "the try nearest their median is kept" if str(settle_on).startswith("Keep the median") else "the last is kept"
        where = ""
        lv = sorted({st["dbv"] for st in loose if st.get("dbv") is not None}) if level_sweep else []
        if lv:                                     # a level sweep: which levels, up to four named, else their span
            fx = lambda x: W.fixed(x, 1)                                         # noqa: E731
            named = (fx(lv[0]) if len(lv) == 1 else ", ".join(fx(x) for x in lv[:-1]) + " and " + fx(lv[-1]) if len(lv) <= 4
                     else f"{fx(lv[0])} to {fx(lv[-1])}")
            where = f" ({'the generator ' if generator else ''}{'from' if len(lv) > 4 else 'at'} {named} dBV)"
        text = (f"{_steps(len(loose))} never settled" + where + (f": their readings were up to {W.sig(max(spreads), 2)} dB apart, and {kept}" if spreads else "")
                + ".")
        beat = [st for st in loose if mains and mains_hit(st["f"], mains, 5.0, 10)]
        if beat:
            st = beat[0]
            n = int(round(st["f"] / mains))
            text += (f" At {W.hz(st['f'])} the tone is {W.hz(abs(st['f'] - n * mains), 2)} from the mains' {_ordinal(n) + ' multiple' if n > 1 else 'own frequency'}"
                     f" ({W.hz(n * mains)}): a beat with hum there would do it.")
        out.append(ck("warn", "sweep.never_settled", text, "never-settled", ["thd", "thdn", "gain", "phase", "level"],
                      at=[st["dbv"] if level_sweep else st["f"] for st in loose]))
    # steps whose harmonics lie beyond the reach of the figures. THD counts harmonics to 0.45 fs whatever the band
    # (thd_reach); THD+N only to the band's top (reach). A harmonic past both can't be seen; one past the band alone is
    # in THD and left out of THD+N, which is all that is said of it (THD reached H2 at 96 kHz while this said it couldn't)
    if reach is not None:
        top = reach if thd_reach is None else max(reach, thd_reach)
        lone = top > reach + 1.0                                  # the figures reach apart: say which misses what

        def which(fs_, k, bounded=False, edge=False):
            n = len(fs_)
            where = (f"from {W.hz(min(fs_))} to {W.hz(max(fs_))}" if n > 1 else f"at {W.hz(fs_[0])}") if bounded else f"from {W.hz(min(fs_))} up"
            return f"{_steps(n)} {where} {'have their' if n > 1 else 'has its'} {k} harmonic {'on' if edge == 'on' else 'at or beyond' if edge else 'beyond'}"

        def bands(f2):
            # the bands that take a harmonic at f2 into THD+N at this rate
            ok = [b for b in ("20-30k", "20-80k") if BAND_EDGES[b][1] >= f2 and top >= f2]
            return "the " + " or ".join(ok) + " band" if ok else ""
        # H2 counts as past the band's top once its lobe crosses it: THD+N then reads a part of it (fs given)
        past = (lambda st: h2_past_band(st, fs, reach, win, fft)) if fs else (lambda st: 2 * st["f"] > reach)
        deaf = [st["f"] for st in steps if 2 * st["f"] > top]
        deaf_n = [st["f"] for st in steps if past(st) and 2 * st["f"] <= top] if lone or fs else []
        # a lobe across the top, on either side of it (H2 of 10.0005 kHz at 20.001 kHz still has a part inside): THD+N has
        # a part of it
        lobe_ = M._LOBE.get(WINDOW_KEYS.get(win, win), 2)
        part = [st["f"] for st in steps if fs and st["f"] in deaf_n and 2 * st["f"] - (lobe_ + 1) * fs / float(st.get("fft") or fft) <= reach]
        edge = "on" if part and len(part) == len(deaf_n) else bool(part)
        if deaf:
            # the rate and band named take in the highest listed step's H2, not only the lowest's (the 20-30k band was
            # named for steps whose H2 reached 40 kHz)
            f2 = 2 * max(deaf)
            rate = next((r for r in (96000, 192000) if 0.45 * r >= f2 and 0.45 * r > top + 1.0), None)
            band = next((b for b in ("20-30k", "20-80k") if BAND_EDGES[b][1] >= f2), None)
            # the band is offered only at a rate whose 0.45 reaches its top (20-80k: 192 kHz): that rate is named for THD+N
            rate_n = next((r for r in (96000, 192000) if 0.45 * r >= BAND_EDGES[band][1]), None) if band else None
            out.append(ck("warn", "sweep.h2_beyond_reach", f"{which(deaf, 'second')} {W.hz(top)}, the reach of THD and THD+N: distortion there can't be seen."
                                                            + ((f" {rate // 1000} kHz reaches it for THD, and with the {band} band for THD+N." if rate_n == rate else
                                                                f" {rate // 1000} kHz reaches it for THD; {rate_n // 1000} kHz with the {band} band, for THD+N too.") if rate and rate_n else
                                                               f" {rate // 1000} kHz reaches it for THD." if rate else ""),
                          "beyond-reach", ["thd", "thdn", "bestThdn"], at=deaf))
        if deaf_n:
            b = bands(2 * max(deaf_n))                         # the bands that take in every listed step's H2
            tail = f" {b[0].upper() + b[1:]} takes it into THD+N." if b else ""
            if not b:
                # none reaches the highest: the widest that reaches the lowest, and the steps it covers
                wide = next((k for k in ("20-80k", "20-30k") if min(BAND_EDGES[k][1], top) >= 2 * min(deaf_n)), None)
                if wide:
                    to = max(f for f in deaf_n if 2 * f <= min(BAND_EDGES[wide][1], top))
                    tail = f" The {wide} band takes it into THD+N for the steps to {W.hz(to)}."
            out.append(ck("warn", "sweep.h2_past_band", f"{which(deaf_n, 'second', bool(deaf), edge)} the band's top, {W.hz(reach)}: THD counts it there (to {W.hz(top)}), "
                                                        + ("THD+N reads only a part of it." if edge == "on" else "THD+N leaves it out, or reads only a part of it." if edge
                                                           else "THD+N leaves it out.") + tail,
                          "past-band", ["thdn", "bestThdn"], at=deaf_n))
        if not deaf and not deaf_n:
            odd = [st["f"] for st in steps if 3 * st["f"] > top >= 2 * st["f"]]
            odd_n = [st["f"] for st in steps if 3 * st["f"] > reach >= 2 * st["f"] and 3 * st["f"] <= top] if lone else []
            if odd:
                out.append(ck("warn", "sweep.h3_beyond_reach", f"{which(odd, 'third')} {W.hz(top)}: symmetrical clipping can't be seen there, only even-order distortion.",
                              "beyond-reach", ["thd", "thdn", "bestThdn"], at=odd))
            elif odd_n:
                out.append(ck("warn", "sweep.h3_past_band", f"{which(odd_n, 'third')} the band's top, {W.hz(reach)}: THD counts it there, THD+N leaves it out, "
                                                            "so THD+N there shows even-order distortion only.", "past-band", ["thdn", "bestThdn"], at=odd_n))
    # steps whose tone spread within the block (a gap, a change of tone part way, drift, wow) so far that THD, THD+N or SNR read
    # nothing: named, as a single run's check names it (the step said nothing, and a sweep's curve just had a gap)
    def spread_blank(st, c):
        x = st.get(c)
        return bool(x and x.get("spreadHz") and (x.get("spreadOver") or x.get("spreadCrowded")))
    blank = [st for st in steps if any(spread_blank(st, c) for c in played)]
    if blank:
        gone = sorted({k for st in blank for c in played if spread_blank(st, c)
                       for k, name in (("thd", "THD"), ("thdn", "THD+N"), ("snr", "SNR")) if st[c].get(k) is None},
                      key=["thd", "thdn", "snr"].index)
        names = [{"thd": "THD", "thdn": "THD+N", "snr": "SNR"}[k] for k in gone] or ["THD", "THD+N", "SNR"]
        what = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
        if level_sweep:
            lv = [st["dbv"] for st in blank if st.get("dbv") is not None]
            where = f"at {', '.join(W.fixed(x, 1) for x in lv[:4])}{' …' if len(lv) > 4 else ''} dBV" if lv else ""
        else:
            fs_ = [st["f"] for st in blank]
            where = f"at {W.hz(fs_[0])}" if len(fs_) == 1 else f"at {', '.join(W.hz(f) for f in fs_[:4])}{' …' if len(fs_) > 4 else ''}"
        out.append(ck("warn", "sweep.tone_spread", f"{_steps(len(blank))} {where}: the tone spread within the block (a gap, a change of "
                                                   f"tone part way, drift or wow), so far that {what} read nothing there.",
                      "tone-wanders", gone, at=[st["dbv"] if level_sweep else st["f"] for st in blank]))
    # no harmonic was even looked for (not: none stood above the noise, which a quiet device gives at any step)
    def unread(st, c):
        return st.get(c) and not st[c].get("harmonicsBeside") and (st[c].get("harmonicsUnread") or (
            st[c]["thd"] is None and st[c]["thdn"] is not None and not st[c].get("hAll") and "harmonicsUnread" not in st[c]))
    low = [st for st in steps if st["f"] < 1000 and any(unread(st, c) for c in played)]
    no_thd = len(low)
    # two causes (as analyse_thd's own check says): H2's lobe overlaps the tone's, and THD+N can't be read either; or
    # the harmonics' lobes fill the bins between them, and THD+N still reads. THD+N is named only where a step lacks it
    what = "THD, THD+N or SNR" if any(st[c].get("thdn") is None for st in low for c in played if unread(st, c)) else "THD or SNR"
    if no_thd and level_sweep:
        f = steps[0]["f"]
        out.append(ck("warn", "sweep.harmonics_unread", f"The {W.hz(f)} tone is too low for this FFT size to tell its harmonics from it, so "
                                                        + ("no step has" if no_thd == len(steps) else f"{no_thd} of the {len(steps)} steps have no")
                                                        + f" {what}: a larger FFT size reads them.",
                      "too-few-bins", ["thd", "thdn", "snr"], at=[st["dbv"] for st in low]))
    elif no_thd:
        out.append(ck("warn", "sweep.harmonics_unread", f"{_steps(no_thd, 'low ')} {'are' if no_thd > 1 else 'is'} too low for this FFT size to tell harmonics from the "
                                                        f"fundamental: {what} can't be read there on at least one channel. A larger FFT per step, or "
                                                        "an adaptive size, reads it.", "too-few-bins", ["thd", "thdn", "snr", "thdFirst"],
                      at=[st["f"] for st in low]))
    beside = [st for st in steps if any(st.get(c) and st[c].get("harmonicsBeside") for c in played)]
    if beside:
        out.append(ck("warn", "sweep.harmonics_beside", f"{_steps(len(beside))} at {', '.join(W.hz(st['f']) for st in beside[:4])}{' …' if len(beside) > 4 else ''}: "
                                                        "the tone's skirt through the window stands over its harmonics' bins there, so a harmonic "
                                                        "can't be told from the skirt and THD or SNR read nothing. Hann or Blackman-Harris leaves no "
                                                        "skirt on a tone played on a bin.", "skirt-over-harmonics", ["thd", "snr", "thdFirst"],
                      at=[st["dbv"] if level_sweep else st["f"] for st in beside]))
    return out


def step_points(g: dict, kind: str) -> List[float]:
    """The set points of a stepped sweep, as the settings describe them."""
    if kind == "tvl":
        a, b, st = g["from"], g["to"], abs(g["step"])
        n = int(math.floor(abs(b - a) / st + 1e-9)) + 1
        if n > MAX_STEPS:
            raise MeasureError(f"{n} steps: at most {MAX_STEPS}. Make the step larger or the span smaller.")
        pts = [a + math.copysign(st * i, b - a) for i in range(n)]
        if abs(pts[-1] - b) > 1e-9:
            if len(pts) > 1 and abs(pts[-1] - b) < st / 4:
                pts[-1] = b                      # the end, rather than a step a hair short of it
            else:
                pts.append(b)
        return [round(p, 6) for p in pts]
    lo, hi = g["start"], g["stop"]
    pts = g["ppo"] if kind == "fr" else g["pts"]
    if pts in ("ISO3", "ISO"):
        # "ISO": every other third-octave centre, anchored on 1 kHz (ISO 266's series are): the old list skipped it, so
        # maximum output's '1 kHz' reference was 800 Hz and CMRR's 'At 1 kHz' a 1.25 kHz tone
        return [f for f in ISO_POINTS[pts] if lo * 0.999 <= f <= hi * 1.001]
    if pts == "Custom":                          # your own list, as typed, From and To aside
        try:
            return ST.parse_list(g.get("list", ""), 1.0, 96000.0, "Hz")
        except ValueError as e:
            raise MeasureError(f"The list of frequencies: {e}.") from None
    per = float(g["perOct"]) if pts == "PPO" else {"1": 1, "3": 3, "6": 6, "12": 12}.get(pts)
    linear = kind == "tvf" and g.get("spacing") == "Linear"
    n = max(2, int(round(math.log2(hi / lo) * per)) + 1) if per else int(g["count"]) if pts == "N" else int(pts)
    if n > MAX_STEPS:
        raise MeasureError(f"{n} points: at most {MAX_STEPS}. Fewer per octave, or a narrower span.")
    if linear:
        return list(np.linspace(lo, hi, n))
    return list(np.geomspace(lo, hi, n))


def series_ends(f, g: dict) -> Optional[dict]:
    """The first and last tones of a stepped series (output impedance, crosstalk), named as set: {lo, hi}, the nominal
    frequency each played tone stands for (25 Hz, not the 24.9 Hz bin it was played on; a tone moved a few bins off a
    mains multiple keeps its name), so the readings at the ends are named for the ends actually measured. None without
    tones."""
    f = [float(x) for x in (list(f) if f is not None else []) if x]
    if not f:
        return None
    try:
        nominal = step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf")
    except (KeyError, TypeError, ValueError, MeasureError):
        nominal = []

    def name(x: float) -> float:
        near = min(nominal, key=lambda n: abs(math.log(n / x)), default=None) if nominal else None
        return near if near and abs(math.log(near / x)) < math.log(2) / 6 else x
    return {"lo": num(name(f[0]), 4), "hi": num(name(f[-1]), 4)}


def ext_db(s: dict) -> Tuple[float, float]:
    """The gain of whatever sits between the device and IN L, IN R (Signal path): a divider or probe negative, a
    preamp positive. Recordings come back divided by it: volts at the device."""
    p = s.get("path") or {}
    return float(p.get("extL") or 0.0), float(p.get("extR") or 0.0)


def rated_load(s: dict) -> float:
    """The load a rating in watts is into: the one the Project page named (session.ratedLoad, kept while a recipe's step
    connects another, and when the rating is edited then: only naming a load changes it), else the load named there;
    0 for none. With none named when a step connected one (ratedLoad below 0), none: no load a step connects stands in
    for the one the rating is into."""
    sess = s.get("session") or {}
    rl = float(sess.get("ratedLoad") or 0.0)
    if rl < 0:
        return 0.0
    return rl or float(sess.get("load") or 0.0)


def rated_dbv(s: dict) -> Optional[float]:
    """The device's rated output (Project page), dBV at its output: the volts, or the watts into the load the Project page
    names (rated_load), whatever load a recipe's step connects: the rating itself, as a result quotes it (an S/N against
    the rated output, maximum output's margin over it). A level taken from it is levels.rating()'s, of the rating's
    kind into the load connected (a third of 50 W is 16.7 W into 4 Ω too). None when none is given (or watts with no
    load named on the Project page to put them into: a load a step connects never stands in for it)."""
    sess = s.get("session") or {}
    x = float(sess.get("rated") or 0.0)
    if sess.get("dut") != "device" or x <= 0:
        return None
    if sess.get("ratedUnit", "W") == "V":
        return 20 * math.log10(x)
    if sess.get("ratedUnit") == "mW":                 # a headphone amplifier's: milliwatts into the load
        x /= 1000.0
    load = rated_load(s)
    return 10 * math.log10(x * load) if load > 0 else None


def snr_ref_words(ref: float, rated: Optional[float], rated_words: Optional[str]) -> str:
    """The reference an S/N is stated against, in words: the rated output by name where it is that ('the rated 10 W into
    8 Ω'), else its level ('0 dBV')."""
    if rated is not None and rated_words and abs(rated - ref) < 0.01:
        return "the rated " + rated_words
    return f"{W.sig(ref)} dBV"


def rated_text(s: dict) -> Optional[str]:
    """The rated output as the Project page has it: '50 W into 8 Ω', '2 V'."""
    if rated_dbv(s) is None:
        return None
    sess = s["session"]
    unit = sess.get("ratedUnit", "W")
    return f"{float(sess['rated']):g} {unit} into {rated_load(s):g} Ω" if unit in ("W", "mW") else f"{float(sess['rated']):g} V"


def pad_db(s: dict) -> float:
    """The attenuator after the outputs (Signal path), in dB: every level and the ceiling are the device's, what comes
    out of it, and the analyzer plays that much more. None with the impedance jig, which is its own network."""
    if (s.get("session") or {}).get("dut") == "jig":
        return 0.0
    return max(0.0, float((s.get("path") or {}).get("pad") or 0.0))


def output_limit_dbv(s: dict) -> float:
    """The largest sine, dBV at the device, the analyzer can give through the wiring and the attenuator after its
    outputs: its top output range less the margin kept under full scale, twice that across a balanced pair, less the pad."""
    from qa403 import protocol as P
    from qa403.analyzer import OUTPUT_MARGIN_DB
    bal = 20 * math.log10(2.0) if ST.wiring(s["path"])["out"] == "balanced" else 0.0
    pin = (s.get("analyzer") or {}).get("outRange")
    top = P.OUTPUT_RANGES_DBV[-1] if pin in (None, "Auto") else float(pin)
    return top - OUTPUT_MARGIN_DB + bal - pad_db(s) - 0.01      # a hair under, so rounding never tips a level at the limit over it


def set_bench(qa, s: dict) -> None:
    """Tell the driver what sits around the device (Signal path): the gain before each input and the attenuator after
    the outputs. A simulated analyzer gets the attenuator itself, as a bench that has it fitted would."""
    qa.ext_db = ext_db(s)
    qa.pad_db = pad_db(s)
    fake = getattr(qa, "transport", None)
    if hasattr(fake, "pad_db") and hasattr(fake, "dut_gain"):
        fake.pad_db = qa.pad_db


def auto_range(qa, dbv_at_device: float) -> int:
    """The input range for a level at the device: what reaches the analyzer is that plus the gain before its inputs."""
    return SW.auto_range(dbv_at_device + max(getattr(qa, "ext_db", (0.0, 0.0))))


def parts_limit(s: dict) -> Tuple[Optional[float], str]:
    """The most the bench's own parts allow at the device's output, dBV, and which part says so: the load's power rating
    (the volts that put that power into it) and what a divider before the inputs takes, where the Project and Signal
    path pages give them. (None, "") when neither is given."""
    best, why = None, ""
    sess = s.get("session") or {}
    load = load_ohms(s)
    watts = float(sess.get("loadWatts") or 0.0) if sess.get("dut") == "device" else 0.0
    if load > 0 and watts > 0:
        best = 10 * math.log10(watts * load)
        why = f"the {watts:g} W the {load:g} Ω load is rated for ({math.sqrt(watts * load):.4g} V RMS across it)"
    mv = float((s.get("path") or {}).get("extMaxV") or 0.0)
    if mv > 0 and min(ext_db(s)) < 0:
        d = 20 * math.log10(mv)
        if best is None or d < best:
            best, why = d, f"the {mv:g} V RMS the divider before the inputs takes"
    return best, why


def _limit_words(s: dict) -> str:
    """What input_limit_dbv is, in words: the part that comes first, or the analyzer's inputs."""
    part, why = parts_limit(s)
    if part is not None and part <= INPUT_LIMIT_DBV - max(ext_db(s)):
        return why
    return f"the {INPUT_PEAK_LIMIT_V:g} V peak this app drives the analyzer's inputs to"


def limit_words(s: dict) -> Tuple[float, str]:
    """input_limit_dbv and what sets it, in words for a stop past it: the load's rating or a divider's (an RMS), or the
    analyzer's inputs (a peak)."""
    return input_limit_dbv(s), _limit_words(s)


def input_limit_dbv(s: dict) -> float:
    """The most a run may reach at the device's output: the level that puts INPUT_PEAK_LIMIT_V on an analyzer input
    (higher behind a divider), or less where the load's rating or the divider's own limit comes first. Sweeps and
    searches stop before a step they expect to pass it, or after the first step that does."""
    lim = INPUT_LIMIT_DBV - max(ext_db(s))
    part, _ = parts_limit(s)
    return lim if part is None else min(lim, part)


# Measurements whose recordings are kept in volts at the device and whose results give no RMS level of their own: the
# parts check reads the level from the recordings (raw_top_dbv). Their raw "L" and "R" arrays, or the names in
# RAW_LEVEL_KEYS (Crosstalk: by the output driven, then the input).
RAW_LEVEL_MEAS = ("fr", "wave", "xtalk", "imd")
RAW_LEVEL_KEYS = {"xtalk": ("LL", "LR", "RL", "RR")}
# IMD's level is the level of the sine with the same peak (what an input range is rated in), not an RMS: a multitone's
# read 9 dB over the power the load took, and DIM's square 0.5 dB under it. Its parts check reads the recordings alone.
RAW_LEVEL_ONLY = ("imd",)
from qa403.analyzer import top_rms as _top_rms  # noqa: E402  how a run's meta 'reach' reads a block


def recorded_top_dbv(blocks, fs: int) -> Optional[float]:
    """The highest RMS level of the recordings `blocks` (each one a recording, or rows of them), dBV, read as a run's
    meta 'reach' reads every block (qa403.analyzer.top_rms: any fifth of a second, Hann-weighted; a recording no longer
    than that, the whole of it), so a stop during a run and the parts check after it read one figure; each recording's
    mean taken off: the analyzer's own offset is not the device's. None for silence."""
    top = 0.0
    for x in blocks:
        if x is None:
            continue
        for y in np.atleast_2d(np.asarray(x, dtype=float)):
            if y.size:
                top = max(top, _top_rms(y, int(fs)))
    return 20 * math.log10(top) if top > 0 else None


def stop_past_or_clipped(s: dict, rec, fs: int, what: str, then: str, reread: bool = False) -> None:
    """Called before anything more plays at the level `rec` was played at (`then` says what would: "sweep the right
    output too"): raises where `rec` (`what` played it: "The sweep on the left output") put more at the device's output
    than input_limit_dbv allows (recorded_top_dbv: the highest RMS over any fifth of a second, Hann-weighted, either input,
    as the parts check after a run reads it), or clipped. A clipped recording read less than the output put out, so its
    level isn't known: past the limit it is said as "at least" what it read; under it, whether it stayed within can't
    be told, and that stops the run too, as the analyzer's inputs could have taken more than INPUT_PEAK_LIMIT_V. `reread`: what plays next is the
    same once more on the top input range (reread_on_top), which reads its level: a clip is left to that, except where
    a part's rating (the load's, a divider's) is what holds the level, which stops at the clip as it always has."""
    top = recorded_top_dbv((rec.left, rec.right), fs)
    lim = input_limit_dbv(s)
    part, why = parts_limit(s)
    held = part is not None and part <= lim + 1e-9           # a part's rating holds the level, not the analyzer's inputs
    clipped = bool(rec.overloaded)
    past = top is not None and top > lim + 0.1
    if not past and not (clipped and (held or not reread)):
        return
    limit = why if held else f"the {lim:+.1f} dBV there that the analyzer's inputs allow"
    if past:
        least = "at least " if clipped else ""                # a clipped recording reads less than the output was
        raise MeasureError(W.minus(f"{what} put {least}{W.volts(10 ** (top / 20), 4)} RMS ({top:+.1f} dBV) at the device's "
                                   f"output, more than {limit}: the run stopped there rather than {then}. Lower the level."))
    read = f" (at least {W.volts(10 ** (top / 20), 4)} RMS, {top:+.1f} dBV, was read)" if top is not None else ""
    raise MeasureError(W.minus(f"{what} clipped the input on its {rec.input_range:+d} dBV range, so the level it put at the "
                               f"device's output isn't known{read}: whether it stayed within {limit} can't be told, and "
                               f"the run stopped there rather than {then}. Lower the level, or choose a higher input range."))


def reread_on_top(ctx: "Ctx", play: Callable[[], Any], rng: int, what: str) -> int:
    """Auto, after a recording on input range `rng` clipped (stop_past_or_clipped with reread=True let it by): the same
    played once more, `play()`, on the top input range, which reads any level past what the inputs may take, rather
    than a range at a time up, each played again at a level not known (a sweep that clipped on 0 dBV played on 0, +6
    and +12 dBV before it was read). Stopped there where that passes input_limit_dbv (`what` names it: "The sweep on the
    left output"); else the range its peak needs, the one above `rng` at the least."""
    qa = ctx.qa
    ranges = SW.P.INPUT_RANGES_DBV
    ctx.check()
    _set_range(ctx, ranges[-1])
    with acquiring(counts=False):
        rec = play()
    stop_past_or_clipped(ctx.settings, rec, qa.sample_rate, f"{what}, played again on the {ranges[-1]:+d} dBV range to read its level,",
                         "play it again")
    return max(ranges[ranges.index(rng) + 1], auto_range(qa, _peak_as_sine_dbv(rec)))


def raw_top_dbv(raw) -> Optional[float]:
    """The highest RMS level at the device of a run's recordings (recorded_top_dbv), either input, dBV, for a
    measurement whose results give no RMS level (RAW_LEVEL_MEAS: a frequency response's sweep, noise or steps, a
    square or triangle, crosstalk's sweeps or tones, IMD's blocks); None for the others."""
    meas = getattr(raw, "meas", None)
    if meas not in RAW_LEVEL_MEAS:
        return None
    arrays = getattr(raw, "arrays", None) or {}
    return recorded_top_dbv([arrays.get(k) for k in RAW_LEVEL_KEYS.get(meas, ("L", "R"))], raw.fs)


# Measurements whose inputs don't read the rated load throughout: Output impedance's second pass reads its second load
# (held to that load's own rating as it runs), its input side the device's input. Their parts check reads the results.
REACH_LEVEL_EXCEPT = ("zout",)
from qa403.analyzer import INPUT_OVER_DB as INPUT_PEAK_TOL_DB  # noqa: E402  a peak this much over INPUT_PEAK_LIMIT_V is past
# it: a level held at the limit is not. The driver's stop (qa403.analyzer.input_over_of) uses the same figure, so a red
# check past the limit and the outputs stopping for it agree (to the 3 decimals of a volt reach keeps).


def _reach_of(reach) -> Dict[str, dict]:
    """A run's meta 'reach' (QA403.reach_summary: what every block it read reached, per input), only its sound entries."""
    if not isinstance(reach, dict):
        return {}
    return {c: r for c, r in reach.items() if c in ("L", "R") and isinstance(r, dict)}


def input_peak_checks(reach, overloaded: bool = False) -> List[dict]:
    """After a run: did an analyzer input read more than the INPUT_PEAK_LIMIT_V this app lets them take? From the run's
    meta 'reach' (every block read, probes and retakes included); none for a run made before it was kept."""
    over = []
    for c, r in sorted(_reach_of(reach).items()):
        v = r.get("peakV")
        if isinstance(v, (int, float)) and math.isfinite(v) and v > INPUT_PEAK_LIMIT_V * 10 ** (INPUT_PEAK_TOL_DB / 20):
            over.append((c, float(v)))
    if not over:
        return []
    names = " and ".join(f"IN {c}" for c, _ in over)
    least = "at least " if overloaded else ""         # a clipped input read less than it had
    return [{"level": "bad", "id": "input.peak", "reason": "input-peak", "text": f"{names} read {'up to ' if len(over) > 1 else ''}{least}{W.sig(max(v for _, v in over))} V peak, more than "
                                     f"the {INPUT_PEAK_LIMIT_V:g} V peak this app lets the analyzer's inputs take (they are rated "
                                     "40 V RMS and 56 V of peak and DC together): lower the level, or put a divider before them "
                                     "(Signal path)."}]


def parts_checks(results: dict, s: dict, raw_top: Optional[float] = None, reach: Optional[dict] = None) -> List[dict]:
    """After a run: did the output go past what the bench's parts are rated for, or the analyzer's inputs past what they
    take? reach (the run's meta 'reach': every block it read, probes, retakes and regulating tries included) gives the
    highest RMS at the device and the largest peak on the inputs; a run made before it was kept reads the highest level
    at the device on any channel and at any step (a reading over time: its highest), or from the recordings where the
    results give none (raw_top: raw_top_dbv), against parts_limit. IMD's levels (RAW_LEVEL_ONLY) aren't RMS: its
    recordings alone. Output impedance (REACH_LEVEL_EXCEPT) reads its results whatever reach says."""
    if not isinstance(results, dict):
        return []
    checks = input_peak_checks(reach, results.get("overloaded") is True)
    lim, why = parts_limit(s)
    if lim is None:
        return checks
    # Frequency response against the right input: IN R reads the device's input, not the load
    reached = [r.get("rmsDbv") for c, r in _reach_of(reach).items() if c == "L" or results.get("reference") != "Right input"]
    reached = [v for v in reached if isinstance(v, (int, float)) and math.isfinite(v)]
    if _reach_of(reach) and results.get("meas") not in REACH_LEVEL_EXCEPT:
        return checks + _parts_words(results, s, max(reached) if reached else None, lim, why, REACH_SPAN)
    top = raw_top if isinstance(raw_top, (int, float)) and math.isfinite(raw_top) else None
    lt = results.get("levelTop")                       # a stepped sweep's every block, kept or not (qa403.sweep's top_dbv)
    if isinstance(lt, (int, float)) and math.isfinite(lt):
        top = lt if top is None else max(top, lt)
    levels_rms = results.get("meas") not in RAW_LEVEL_ONLY      # IMD's levels are a peak's: its recordings say instead
    for ch in ((results.get("channels") or {}).values() if levels_rms else ()):
        v = (ch or {}).get("level") if isinstance(ch, dict) else None
        if isinstance(v, dict):                        # a reading over time (Level over time): its highest
            v = v.get("max")
        if isinstance(v, (int, float)) and math.isfinite(v):
            top = v if top is None else max(top, v)
    for st in (results.get("steps") or [] if levels_rms else []):
        for c in "LR":
            v = (st.get(c) or {}).get("level") if isinstance(st, dict) and isinstance(st.get(c), dict) else None
            if isinstance(v, (int, float)) and math.isfinite(v):
                top = v if top is None else max(top, v)
    return checks + _parts_words(results, s, top, lim, why)


# What reach's RMS is (qa403.analyzer.top_rms): the loudest of Hann windows of REACH_WINDOW_S, 0.2 s, or the whole of a
# block no longer than one (a Level & distortion block of 4096 or 8192 frames at 48 kHz). A multitone's loudest window
# reads up to 0.3 dB over its RMS over the whole run, NPR's 0.6 dB, so the check says it is the loudest, and no span: a
# run of short blocks never read a fifth of a second.
REACH_SPAN = " at its loudest"


def _parts_words(results: dict, s: dict, top: Optional[float], lim: float, why: str, span: str = "") -> List[dict]:
    """The parts check's words for the highest RMS level reached at the device (top, dBV) against lim (parts_limit);
    span: what that RMS is over, said after it (REACH_SPAN), or nothing."""
    if top is None or top <= lim + 0.1:
        if results.get("overloaded") is True:          # a clipped recording reads less than the output was
            least = f" (at least {10 ** (top / 20):.4g} V RMS was read)" if top is not None else ""
            return [{"level": "warn", "id": "parts.clipped_level", "outcome": "cannot tell", "reason": "clipped-level", "affects": ["level"], "text": f"The input clipped, so the level the output reached isn't known{least}: whether it "
                                              f"stayed within {why} can't be told. Take it again on a higher input range."}]
        return []
    volts, load = 10 ** (top / 20), load_ohms(s)
    # a block that clipped the input (a stepped sweep's, where it read past the limit already, isn't played again on a
    # higher range) reads less than the output was: the figure is a least
    clipped = results.get("overloaded") is True or any(isinstance(st, dict) and st.get("overloaded") is True
                                                       for st in (results.get("steps") or []))
    least = "at least " if clipped else ""
    return [{"level": "bad", "id": "parts.over_rating", "outcome": "failed", "reason": "over-rating", "affects": ["level"], "text": f"The output reached {least}{volts:.4g} V RMS" + (f", {volts * volts / load:.4g} W into the {load:g} Ω load" if load > 0 else "")
                                     + f"{span}: more than {why}" + (" (a block clipped the input, so it reads low)" if clipped else "")
                                     + ". Let the part cool, and lower the level or fit a part rated for it."}]


def _range_for(qa, setting, expected_dbv: float) -> int:
    return auto_range(qa, expected_dbv) if setting == "Auto" else int(setting)


def _set_range(ctx: Ctx, rng: int) -> None:
    if ctx.qa.input_range != rng:
        ctx.qa.set_input_range(rng)


def _tone_waves(fs: int, n: int, f: float, dbv: float, chans: str, exact: bool):
    """Lead-in + n + tail frames of a tone on the playing channels; exact=True keeps the frequency as typed."""
    if exact:
        lead = signals.lead_frames(fs)
        x = np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f * np.arange(2 * lead + n) / fs)
    else:
        x, f = signals.tone(f, dbv, fs, n)
    z = np.zeros_like(x)
    return (x if "L" in chans else None), (x if "R" in chans else None), f, z


def _record_tone(ctx: Ctx, n: int, f: float, dbv: float, chans: str, exact: bool):
    ctx.check()
    qa = ctx.qa

    def readable(rec):
        # an input that doesn't play whose samples can't be read: whoever called looks at that first (idle_read)
        return not _idle.HOLDS or not _idle.look(qa, rec, chans, _idle.sine_peak(dbv), [getattr(rec, "tone_hz", None) or f], n)["bad"]
    if exact:
        left, right, f, _ = _tone_waves(qa.sample_rate, n, f, dbv, chans, True)
        with acquiring((f, dbv), again=readable):
            rec = qa.record_waveform(n, left=left, right=right)
        rec.tone_hz, rec.tone_dbv = f, dbv
        return rec
    with acquiring(again=readable):
        return qa.record(n, tone_hz=f, tone_dbv=dbv, channels=chans)


def _peak_as_sine_dbv(rec) -> float:
    """The largest peak on either input (DC taken off), as the level of the sine with that peak, dBV at the device: what
    an input range is rated in. A range chosen from the RMS would clip a wave with a higher crest factor than a sine's
    (distortion, hum riding on the tone, a pop); "the only safe autoranging scheme uses a peak-responding detector"
    (Metzler, Audio Measurement Handbook, p.13)."""
    pk = max(float(np.max(np.abs(x - x.mean()))) if len(x) else 0.0 for x in (rec.left, rec.right))
    return M.dbv(max(pk, 1e-9) / math.sqrt(2))


def _auto_measure_range(ctx: Ctx, f: Optional[float], dbv: Optional[float], chans: str, exact: bool) -> int:
    """Auto range: measure once on +42 dBV (the tone if one plays, else whatever arrives), then the most sensitive
    range whose full scale clears the largest peak by 3 dB."""
    _set_range(ctx, 42)
    with acquiring(counts=False):
        rec = _record_tone(ctx, 8192, f, dbv, chans, exact) if f is not None else ctx.qa.record(8192)
    return auto_range(ctx.qa, _peak_as_sine_dbv(rec))


def _range_up(ctx: Ctx) -> bool:
    """The next input range up, after a block clipped; False when already on the top one."""
    rs = SW.P.INPUT_RANGES_DBV
    i = rs.index(ctx.qa.input_range) if ctx.qa.input_range in rs else len(rs) - 1
    if i >= len(rs) - 1:
        return False
    _set_range(ctx, rs[i + 1])
    return True


def _at_words(at_hz: Optional[float]) -> str:
    """' at 1 kHz', ' at 40 Hz' or '': where a gain was read."""
    at_hz = float(f"{at_hz:.3g}") if at_hz else None           # a tone moved onto a bin (999.8 Hz) is said as it was asked for
    return "" if not at_hz else f" at {at_hz / 1000:g} kHz" if at_hz >= 1000 else f" at {at_hz:g} Hz"     # a gain is a gain at a frequency


def loopback_check(settings: dict, gain_db: Optional[float], delay_frames: Optional[float] = None, fs: int = 48000,
                   at_hz: Optional[float] = None, label: Optional[str] = None) -> List[dict]:
    """After a run: does the result look like what the Project page says is connected? `label` names a ratio the gain
    is of instead of the gain against the generator ("L over R", with the right input as the reference): unity is then
    0 dB whatever the wiring, and no delay is held to the analyzer's own."""
    if gain_db is None or not math.isfinite(gain_db):
        return []
    dut = settings["session"]["dut"]
    # the wiring's own loopback gain (E6): balanced outputs into unbalanced inputs read one leg, -6.02 dB; the rest 0
    w = wiring(settings["path"])
    expect = -6.0206 if (w["out"] == "balanced" and w["in"] == "unbalanced") and not label else 0.0
    if label:
        delay_frames = None
    loopish = abs(gain_db - expect) <= LOOPBACK_GAIN_DB
    ref = LOOPBACK_DELAY_FRAMES.get(fs)
    delay_known = delay_frames is not None and ref is not None
    if delay_known:
        loopish = loopish and abs(delay_frames - ref) < 1.0
    if dut == "none":
        if loopish:
            # confirmed only where the delay was measured too: the gain alone is what any unity-gain path reads
            return [{"level": "ok", "id": "path.loopback", "outcome": "confirmed" if delay_known else "noted", "affects": [], "text": f"Reads like a straight loopback: {label or 'gain'} {gain_db:+.3f} dB" + (f" ({expect:+.2f} expected for {w['out']} out into {w['in']} in)" if expect else "")
                                             + (f", delay {delay_frames:.2f} frames" if delay_frames is not None else "") + "."}]
        return [{"level": "warn", "id": "path.loopback", "outcome": "cannot tell", "reason": "device-in-loop", "affects": ["gain"], "text": f"The Project page says nothing is connected, but {label or 'the gain'} reads {gain_db:+.2f} dB" + (f" and the delay {delay_frames:.1f} frames" if delay_frames is not None else "") + ": is a device in the loop, or a cable missing?"}]
    if loopish and delay_known:
        return [{"level": "warn", "id": "path.loopback", "outcome": "cannot tell", "reason": "device-missing", "affects": ["gain"], "text": f"A device is named, but this reads like a bare loopback (gain {gain_db:+.3f} dB, the analyzer's own delay): is the device in the loop?"}]
    if loopish:
        # the gain alone can't tell a unity-gain device (a buffer, a line stage, a volume control at 0 dB) from a cable
        return [{"level": "ok", "id": "path.loopback", "outcome": "noted", "affects": [], "text": f"{label or 'Gain'} {gain_db:+.3f} dB: unity, as a buffer or a volume control at 0 dB reads, or a bare loopback with the device "
                                        "out of the loop. A delay or phase reading (Frequency response) tells the two apart."}]
    name = label or "The device's gain"
    return [{"level": "ok", "id": "path.gain", "outcome": "noted", "affects": [], "text": f"{name}{_at_words(at_hz)}: {gain_db:+.2f} dB."}]


def loopback_checks(settings: dict, gains: Dict[str, Optional[float]], delays: Optional[Dict[str, Optional[float]]] = None,
                    fs: int = 48000, at_hz: Optional[float] = None, unheard: Optional[Dict[str, Optional[float]]] = None) -> List[dict]:
    """loopback_check for the channels that played, each its own gain against the generator (and delay): one check where
    they agree (within LOOPBACK_GAIN_DB and a frame), else one line for each, named, never a mean of two that differ.
    An input that heard nothing (`unheard`: {channel: its gain against the generator, which is its noise}) is said so
    and left out of the gain and the delay."""
    out: List[dict] = []
    gs = {c: float(v) for c, v in gains.items() if v is not None and math.isfinite(v) and c not in (unheard or {})}
    ds = {c: float(v) for c, v in (delays or {}).items() if c in gs and v is not None and math.isfinite(v)}
    if gs:
        if max(gs.values()) - min(gs.values()) <= LOOPBACK_GAIN_DB and (len(ds) < 2 or max(ds.values()) - min(ds.values()) < 1.0):
            out += loopback_check(settings, float(np.mean(list(gs.values()))), float(np.mean(list(ds.values()))) if ds else None, fs, at_hz)
        else:
            for c in sorted(gs):
                out += [dict(k, channel=c, text=f"IN {c}: " + k["text"][:1].lower() + k["text"][1:]) for k in loopback_check(settings, gs[c], ds.get(c), fs, at_hz)]
    for c in sorted(unheard or {}):
        v = (unheard or {})[c]
        fig = f" ({float(f'{v:.3g}'):+g} dB against the generator{_at_words(at_hz)}: its own noise)" if v is not None and math.isfinite(v) else ""
        left = "gain and delay checks leave" if delays is not None else "gain check leaves"      # no delay checked: none named
        out.append({"level": "warn", "id": "path.unheard", "outcome": "failed", "reason": "unheard", "affects": ["level", "gain"], "channel": c,
                    "text": f"IN {c} reads no signal{fig}, so the {left} it out: is its cable in?"})
    return out


# -- the level set at the device's output ------------------------------------------------------------------------------------
# "Level control" Output volts or Output watts: the target is at the device's output (the analyzer's inputs), so a
# quiet probe tone measures the device's gain first and the generator is set from it. The probe plays PROBE_BELOW_DB
# under the target, less any gain, so for a device with up to that much gain it never puts more on its output than the
# target; the generator is never set above the ceiling, and no target may put more than INPUT_PEAK_LIMIT_V on the inputs.
from qa403.analyzer import INPUT_PEAK_LIMIT_V  # noqa: E402  peak, at the inputs (40 V): they take 40 V RMS, 56 V at the peak with DC
INPUT_LIMIT_DBV = 20 * math.log10(INPUT_PEAK_LIMIT_V / math.sqrt(2))     # the same as a sine's RMS, +29.0 dBV
PROBE_BELOW_DB = 40.0              # the final probe; it climbs there from PROBE_RUNGS_DB under the target (see probe_gain)
PROBE_RUNGS_DB = (80.0, 60.0, 40.0)
PROBE_MAX_DBV, PROBE_MIN_DBV = -20.0, -100.0
PROBE_SEEN_DB = -35.0              # a rung "sees" the device when every playing channel's THD+N reads under this: well
                                   # under PROBE_NOISY_DB, which the final reading must pass, so an amplifier with hum
                                   # and hiss (-80 dBV) climbs to the next rung rather than stopping where it can't pass
PROBE_HZ = 1000.0                  # where the response and frequency sweeps probe; Level & distortion and level sweeps
PROBE_FFT = 32768                  # probe at their own frequency
PROBE_NOISY_DB = -30.0             # a probe whose THD+N reads above this is mostly noise: no gain to go on
TRIM_FFT = 8192                    # one short reading at the level set, to correct for a gain that changed with level:
TRIM_TOL_DB = 0.02                 # done when within this; each correction at most TRIM_UP_DB up (a device compressing)
TRIM_UP_DB, TRIM_DOWN_DB = 1.0, 3.0  # and TRIM_DOWN_DB down, never above the ceiling
TRIM_TRIES = 4                     # readings at most: read, correct, read again ... the last one says what was reached
TRIM_SHORT_DB = 0.25               # the run is flagged where what was reached ends this far from the target
TRIM_CLIP_THDN_DB = -20.0          # 10 % THD+N at the level set: the output is clipping there
TRIM_CAREFUL_MOVES = 100           # careful (a frequency sweep's Careful): the moves up from the probe's level, 1 dB each at
                                   # most, the trim may make before its own readings (the probe plays 40 to 80 dB under, as a rule)
CEILING_TOL_DB = 0.1               # a generator level this close above the ceiling plays at the ceiling (a unity-gain stage
                                   # reading -0.01 dB asked for 0 dBV out); further above, it is refused


def at_ceiling(gen: float, top: float) -> Optional[float]:
    """A generator level held to the ceiling `top`: itself at or under it, the ceiling within CEILING_TOL_DB above it, None
    further above (refused)."""
    if gen <= top + 1e-9:
        return gen
    return top if gen <= top + CEILING_TOL_DB + 1e-9 else None


def load_ohms(s: dict) -> float:
    """The load on the device's output named on the Project page, ohms; 0 when none is named or nothing is connected."""
    sess = s["session"]
    return float(sess.get("load") or 0.0) if sess.get("dut") == "device" else 0.0


def load_tol_pct(s: dict) -> float:
    """The typed load's tolerance (Project page), %: watts are V^2 over the typed value, so a 5 % resistor is 0.2 dB of
    power either way (E4)."""
    return float((s.get("session") or {}).get("loadTol") or 0.0)


def level_list(g: dict, unit: str) -> List[float]:
    """A level sweep's own list, lowest first, in the unit its levels are set by: "dBV" at the device, "V" or "W" at
    its output."""
    try:
        vals = ST.parse_list(g.get("list", ""), *((-120.0, CEILING_DBV, "dBV at the device") if unit == "dBV" else
                                                   (1e-4, 100.0, "V") if unit == "V" else (1e-5, 1000.0, "W")))
    except ValueError as e:
        raise MeasureError(f"The list of levels: {e}.") from None
    if not vals:
        raise MeasureError("The list of levels is empty.")
    return sorted(set(vals))


def nest_plan(meas: str, s: dict) -> List[Tuple[str, dict]]:
    """A family of sweeps from one run: [(label, the settings each one changes)], the listed values first and the one
    in the settings last. The frequency sweep nests levels, in the unit its level is set by; the level sweep nests
    frequencies. One entry, changing nothing, without a list or for a converter run."""
    g = s.get(meas) or {}
    # (a converter run makes one pass, its levels the test's own: a list the analogue sweep left in the settings is not
    # played, 0.31.0; it played the whole run once per level)
    text = str(g.get("nest") or "").strip() if meas in ("tvf", "tvl") and g.get("source") != "Outside source" and not ST.dac_reads(meas, s) else ""
    if not text:
        return [("", {})]
    if meas == "tvl":
        key, unit, lo, hi, fmt = "freq", "Hz", 1.0, 96000.0, lambda v: f"{v:g} Hz"
    else:
        by = g.get("drive", "Generator")
        key, unit, lo, hi, fmt = (("level", "dBV at the device", -120.0, CEILING_DBV, lambda v: f"{v:+g} dBV") if by == "Generator" else
                                  ("outV", "V", 1e-4, 100.0, lambda v: f"{v:g} V") if by == "Output volts" else
                                  ("outW", "W", 1e-5, 1000.0, lambda v: f"{v:g} W"))
    try:
        vals = ST.parse_list(text, lo, hi, unit, ST.NEST_MOST)
    except ValueError as e:
        raise MeasureError(f"{ST.SCHEMA[meas]['nest'].label}: {e}.") from None
    main = float(g[key])
    vals = [v for v in dict.fromkeys(vals) if abs(v - main) > 1e-9]
    return [(fmt(v), {key: v}) for v in vals] + [(fmt(main), {})]


def _out_dbv(x: float, by: str, load: float) -> float:
    return 20 * math.log10(x) if by == "Output volts" else 10 * math.log10(x * load)


def out_text(x: float, by: str, load: float) -> str:
    return f"{x:.4g} V RMS" if by == "Output volts" else f"{x:.4g} W into {load:g} Ω"


def imd_out_text(x: float, by: str, load: float) -> str:
    """An Intermodulation level set at the output (imd.outV, imd.outW) in words: the sine's with the same peak, not
    what the pair plays (a 1:1 pair is 3.01 dB under it)."""
    return f"{x:.4g} V RMS peak as a sine" if by == "Output volts" else f"{x:.4g} W peak as a sine into {load:g} Ω"


def drive_key(meas: str, s: dict) -> str:
    """Everything a drive depends on: a run's generator level holds while this is unchanged."""
    g = s[meas]
    by = g.get("drive", "Generator")
    unit = "V" if by == "Output volts" else "W"
    w = wiring(s["path"])
    vals = [by, load_ohms(s), w["channels"], w["out"], w["in"], s["session"]["dut"], s["session"]["device"].strip(),
            s["analyzer"]["rate"]]
    swept = meas == "tvl" or (meas == "imd" and g.get("mode") == "Sweep")
    vals += [g.get("from" + unit), g.get("to" + unit), g.get("step")] if swept else [g.get("out" + unit)]
    if meas in ("thd", "tvl"):
        vals.append(g["freq"])
    return "|".join(str(v) for v in vals)


def input_peak_v(dbv_at_device: float, s: dict) -> float:
    """The peak a sine of `dbv_at_device` (dBV RMS at the device's output) puts on the analyzer's inputs, after whatever
    sits before them (Signal path: the input with the most gain before it). The window works it out the same way
    (QA.inputPeak, app/ui/js/core.js) for what it says before Run."""
    return math.sqrt(2) * 10 ** ((dbv_at_device + max(ext_db(s))) / 20)


def drive_of(meas: str, s: dict) -> Optional[dict]:
    """The target at the device's output, or None when the generator level is set directly. Raises MeasureError, before
    anything plays, for watts with no load named, or a target above the inputs' limit."""
    g = s.get(meas) or {}
    by = g.get("drive", "Generator")
    if meas not in DRIVEN or by == "Generator" or (meas == "thd" and g["wave"] != "Sine"):
        return None
    load = load_ohms(s)
    if by == "Output watts" and load <= 0:
        from . import levels as LV
        swept = meas == "tvl" or (meas == "imd" and g.get("mode") == "Sweep")
        what = "A level sweep in watts" if swept else f"{float(g['outW']):.4g} W"
        raise MeasureError(LV.load_missing(what, "volts") + ".")
    unit = "V" if by == "Output volts" else "W"
    swept = meas == "tvl" or (meas == "imd" and g.get("mode") == "Sweep")
    if meas == "tvl" and g.get("plan") == "Custom":
        own = level_list(g, unit)
        lo, hi = own[0], own[-1]
    else:
        lo, hi = (float(g["from" + unit]), float(g["to" + unit])) if swept else (float(g["out" + unit]),) * 2
    top = _out_dbv(hi, by, load)
    text = imd_out_text(hi, by, load) if meas == "imd" else out_text(hi, by, load)
    part, why = parts_limit(s)
    if part is not None and not swept:          # a sweep stops short of it by itself; one level is refused
        # IMD's level is the sine's with the same peak: the load's rating is held against the RMS of what plays
        rms = top + (20 * math.log10(_imd.rms_ratio(g, int(s["analyzer"]["rate"]))) if meas == "imd" else 0.0)
        if rms > part + 1e-6:
            if meas != "imd":
                raise MeasureError(f"{text} is more than {why}. Nothing was played.")
            v = 10 ** (rms / 20)
            raise MeasureError(f"{text}: {v:.4g} V RMS in all" + (f", {W.power(v * v / load)}" if load > 0 else "")
                               + f", more than {why}. Nothing was played.")
    peak = input_peak_v(top, s)                                       # at the analyzer, after whatever sits before it
    if peak > INPUT_PEAK_LIMIT_V + 1e-9:
        raise MeasureError(f"{text} is {peak:.1f} V peak at the analyzer's inputs, above the "
                           f"{INPUT_PEAK_LIMIT_V:g} V peak this app drives to (the hardware's own limits: 40 V RMS, 56 V of peak and DC together). "
                           "Nothing was played.")
    return {"by": by, "unit": unit, "loadOhms": load or None, "target": hi, "from": lo if swept else None,
            "targetDbv": round(top, 4), "fromDbv": round(_out_dbv(lo, by, load), 4), "ceilingDbv": ST.ceiling(s),
            "probeHz": float(g["freq"]) if meas in ("thd", "tvl") else PROBE_HZ,
            "text": text, "key": drive_key(meas, s)}


XTALK_ONE_CHANNEL = ("Crosstalk plays each output alone while the other output stays on the listening channel's input: set "
                     "Generator channels to Both, and confirm the hookup with both outputs wired.")


def drive_problem(meas: str, s: dict) -> Optional[str]:
    """Why a drive can't be met, found before anything plays; None if it can (or the level is the generator's). Also
    crosstalk with one channel playing: it plays both outputs, and the hookup confirmed names only the one."""
    if meas == "xtalk" and wiring(s["path"])["channels"] != "LR":
        return XTALK_ONE_CHANNEL
    if meas == "wave":                                 # a square or triangle set at the output: the page's own check
        return _wave.level_problem(s, None)          # (the parts' ratings first, then its peak on the inputs)
    try:
        drive_of(meas, s)
    except MeasureError as e:
        return str(e)
    return None


def tone_n(n: int, f: float, fs: int) -> int:
    """The probe's and the trim's reading length: n, doubled (to SW.ADAPT_MAX at most) until a tone at f sits far
    enough up the bins (through Hann) for its harmonics to be told from it. Fewer, and THD+N reads nothing
    (harmonics_unread): at 192 kHz a 20 Hz probe on 32768 points was refused as "mostly noise (THD+N +nan dB)", and
    at 48 kHz a 20 Hz trim on 8192 points no longer saw a device clipping."""
    while f * n / fs < 2 * M._LOBE["hann"] + 2 and n < SW.ADAPT_MAX:
        n *= 2
    return int(n)


def probe_level(target_dbv: float, below: float = PROBE_BELOW_DB) -> float:
    return max(PROBE_MIN_DBV, min(PROBE_MAX_DBV, target_dbv - below))


def _probe_lo(f: float) -> float:
    """Where the probe's own judgment of its tone starts: just under the tone. Whether a quiet tone came through is a
    question about the tone and what lies around and above it (hiss, its harmonics), not about mains hum far below: a
    phono stage's 60 Hz, 20 dB under a 50 microvolt probe tone, used to have the probe say "mostly noise" and stop."""
    return max(20.0, 0.6 * float(f))


def _probe_tone(x: np.ndarray, fs: int, f: float) -> M.ToneResult:
    """The probe's reading of its own tone at f. A tone between bins (Round to FFT bin Off) whose leakage stood too far
    over what it left for the window's model to be trusted (leakage_over) is read again resampled onto a bin, where
    there is no leakage to model: through the window alone, a 20 dB amplifier at 97.3 Hz read THD+N nothing at every
    rung and was refused as a tone that "can't be told from noise", its tone 57 dB over the noise."""
    t = M.analyse_tone(x, fs, f, lo=_probe_lo(f))
    if t.leakage_over and (not t.harmonics_unread or t.harmonics_beside):
        try:
            y, fs_r, k = M.resample_onto_bin(x, fs, f)
        except ValueError:
            return t
        r = M.analyse_tone(y, fs_r, k * fs_r / len(y), lo=_probe_lo(f))
        if math.isfinite(r.thdn_db) and (not r.harmonics_unread or r.harmonics_beside):
            return r
    return t


def emphasis_db(g: dict, f) -> np.ndarray:
    """How many dB above the level set each frequency is played at: the inverse RIAA (recording) curve where the group's
    `emph` asks for it (what a cartridge sends a phono stage: bass down 19 dB at 20 Hz, treble up 20 dB at 20 kHz),
    else nothing. `emphTop` caps the curve's rise: "3.18 µs pole" (a 50 kHz corner, as some cutting chains and
    Neumann's lathes had: +20.8 dB at 23 kHz becomes +20.0, +27.5 at 50 kHz becomes +24.5) or "Flat above 20 kHz" (held
    at its 20 kHz value), since the plain curve climbs without limit (+33 dB at 94 kHz) and no cartridge sends that."""
    f = np.asarray(f, dtype=float)
    if g.get("emph") != "RIAA inv":
        return np.zeros_like(f)
    db = 10 * np.log10(M.riaa_weighting(f, inverse=True))
    top = g.get("emphTop", "Unlimited")
    if top == "3.18 µs pole":
        db = db - 10 * np.log10(1 + (2 * np.pi * f * 3.18e-6) ** 2)
    elif top == "Flat above 20 kHz":
        cap = float(10 * np.log10(M.riaa_weighting(np.array([20000.0]), inverse=True))[0])
        db = np.minimum(db, cap)
    return db


def _emphasis_top(ctx: Ctx, meas: str, dbv: float, f_top: float) -> None:
    """Refuse, before anything plays, a shaped sweep whose loudest end would pass the ceiling."""
    g = ctx.settings[meas]
    top = dbv + float(emphasis_db(g, [f_top])[0])
    if g.get("emph") == "RIAA inv" and top > arm_dbv(meas, ctx.settings) + 1e-9:
        raise MeasureError(f"Shaped by the inverse RIAA curve, the sweep plays {top:+.1f} dBV at {f_top:g} Hz ({top - dbv:+.1f} dB over its "
                           f"level at 1 kHz), above the {arm_dbv(meas, ctx.settings):+.1f} dBV ceiling at the device. Lower the level, or end the sweep lower.")
    if g.get("emph") == "RIAA inv":
        # and each input that doesn't play, by what it read as the level was set at 1 kHz (app.idle): the curve's loudest
        # end plays louder than that
        idle_hold(ctx, ctx.idle.get("last"), top, f"the sweep's {f_top:g} Hz end, shaped by the inverse RIAA curve "
                  f"({top - dbv:+.1f} dB over its level at 1 kHz),", "the level set at 1 kHz")


# -- the inputs that don't play (app.idle) ----------------------------------------------------------------------------------

def idle_hold(ctx: Ctx, seen: Optional[dict], level_dbv: float, what: str, quietest: str) -> None:
    """Refuse, before a tone of `level_dbv` (dBV at the device) plays, a level that would put an input that doesn't play
    past the line by what it read in `seen` (app.idle.look), or that follows a reading of it that can't be read. `what`
    names the level ("20 V RMS at the device's output"); `quietest`, the loudest thing played so far."""
    hit = _idle.figure(seen, _idle.sine_peak(level_dbv))
    if hit is not None:
        raise MeasureError(_idle.refusal(what, *hit, quietest=quietest))


def idle_read(ctx: Ctx, rec, chans: str, level_dbv: float, n: int, replay: Callable[[], Any],
              prev: Optional[dict] = None, quietest: Optional[str] = None) -> Optional[dict]:
    """What the inputs that don't play read in `rec`, a tone of `level_dbv` on `chans` (app.idle.look; `prev`, the reading
    before, for the rise per dB the input showed). Called only for a block the caller keeps (one that overloaded is
    refused first, as 0.41.0 refuses it). An input whose samples can't be read is read once more, the same level on the
    top input range (`replay()`), and left unknown if it still can't (the hold refuses anything louder). None where
    every input plays or the holds are off."""
    if not _idle.HOLDS or not _idle.idle_of(chans):
        return None
    seen = _idle.look(ctx.qa, rec, chans, _idle.sine_peak(level_dbv), [getattr(rec, "tone_hz", None)], n, prev=prev)
    if seen["bad"]:
        was = ctx.qa.input_range
        _set_range(ctx, SW.P.INPUT_RANGES_DBV[-1])
        with acquiring(counts=False):
            again = replay()
        ctx.check()
        seen = _idle.look(ctx.qa, again, chans, _idle.sine_peak(level_dbv), [getattr(again, "tone_hz", None)], n, prev=prev)
        if was in SW.P.INPUT_RANGES_DBV:
            _set_range(ctx, was)
    if seen["bad"] and quietest is not None:
        # still not a reading: refused here, before anything reads the block, naming the input
        raise MeasureError(_idle.unknown_words(seen["bad"][0], quietest))
    return seen


QUIET_PART = 1 << 18               # the most frames one recording of the quiet first reading holds (a loop read whole is
                                   # recorded in parts of this, each led in by the loop's own frames before it)


def quiet_preflight(qa, left: Optional[np.ndarray], right: Optional[np.ndarray], periodic: bool) -> None:
    """What the driver refuses before a signal plays (in the order it asks: nothing plays at 384 kHz, a loop too short to
    stream, the ceiling, the outputs the hookup names, an output range that can play it), asked of the run's own signal
    at its full level before the quiet first reading plays anything: where the run would have been refused with nothing
    played, it still is."""
    bufs = [np.asarray(b, dtype=float) for b in (left, right) if b is not None]
    l = np.asarray(left, dtype=float) if left is not None else np.zeros(1)
    r = np.asarray(right, dtype=float) if right is not None else np.zeros(1)
    if hasattr(qa, "_no_playing"):
        qa._no_playing()
    if periodic and (len(l) != len(r) or len(l) < 16):
        # (the live stream's own refusal, in its words: qa403.live)
        raise ValueError("a looped waveform is the same length on both channels, 16 frames or more")
    if hasattr(qa, "_check_ceiling"):
        qa._check_ceiling(l, r, periodic=periodic)
    plays = ("L" if np.any(l) else "") + ("R" if np.any(r) else "")
    if hasattr(qa, "_need_outputs"):
        qa._need_outputs(plays)
    if hasattr(qa, "output_range_for") and bufs:
        qa.output_range_for(max(float(signals.true_peak_of(b, periodic=periodic)) for b in bufs) * float(getattr(qa, "out_scale", 1.0)))


def quiet_first(ctx: Ctx, what: str, dbv: float, chans: str, pieces: Sequence[dict], tail: str = "",
                off: Optional[bool] = None) -> None:
    """The quiet first reading (0.45.0, app.idle): before a page that plays at a generator level with no probe plays its
    signal at `dbv` (dBV at the device, the level of the sine with the signal's peak), the same signal plays
    app.idle.QUIET_DB lower with both inputs on the top range, and both are read. `pieces`: what the run plays at that
    level, each a dict: "left", "right" (volts at the device: one loop of a signal played round and round, zeros on a
    silent output; or, with "once", a whole buffer, lead-in and tail included, played once), "lines" (a steady signal's
    frequencies, app.idle.quiet_lines; None: read by its peak) and "short" (a few steady tones, read in a short record).
    Everything the driver would refuse at the full level is refused first, nothing played (quiet_preflight). A silent
    reading on the top range comes first, for each input's background (app.idle.quiet_background); every recording of
    the signal plays app.idle.quiet_pre_frames longer before its block and runs on silent past the signal's end. Where
    either input would pass the line at `dbv`, or a reading isn't one, or the driver's own stop trips during it, the run
    is refused (MeasureError, its words ending with `tail`) and nothing louder plays. `off`: what the refusal says of an
    output that doesn't play (None: IN c's own output is off where c isn't in `chans`). What the quiet first reading
    reads enters nothing the run saves. Nothing at all with app.idle.QUIET off."""
    if not _idle.QUIET:
        return
    qa = ctx.qa
    for pc in pieces:
        quiet_preflight(qa, pc["left"], pc["right"], periodic=not pc.get("once"))
    q = _idle.quiet_dbv(dbv)
    gain = 10 ** ((q - float(dbv)) / 20)
    fs = qa.sample_rate
    lead = signals.lead_frames(fs)
    pre = _idle.quiet_pre_frames(fs)
    chunk = SW.P.CHUNK_FRAMES
    longest = int(math.ceil(_idle.QUIET_LONGEST_S * fs / chunk)) * chunk
    ctx.check()
    ctx.progress(0, 1, f"The quiet first reading, {W.minus(f'{q:g}')} dBV on the top input range")
    _set_range(ctx, _idle.QUIET_RANGE)
    lock = getattr(qa, "_reach_lock", None)
    kept = copy.deepcopy(getattr(qa, "reach", None))
    said = lambda c: c not in (chans or "LR") if off is None else off       # noqa: E731

    def refuse(words):
        raise MeasureError(words)

    def end_faded(x):
        """x with the fade the driver gives a buffer's end (signals.fade_ends), its start left as it is."""
        y = np.array(x, dtype=float)
        k = min(int(signals.FADE_S * fs), lead // 2, len(y) // 2)
        if k > 0:
            y[-k:] *= (0.5 - 0.5 * np.cos(np.pi * np.arange(k) / k))[::-1]
        return y

    def record(lp, rp, s0, m):
        """m frames of a loop from frame s0, led in by the lead-in and `pre` frames of the loop before it and followed by
        a lead-in's frames of it (or the buffer once, lead-in and tail of its own), faded at its end as the driver fades
        it, then lead + pre silent frames for the device's answer to the end; the whole recording kept and validated
        before anything is read."""
        post = np.zeros(lead + pre)
        if s0 is None:
            bl, br = lp, rp
        else:
            idx = (np.arange(2 * lead + pre + m) + s0 - lead - pre) % len(lp)
            bl, br = lp[idx], rp[idx]
        bl = np.concatenate([end_faded(bl * gain), post]) if np.any(bl) else None
        br = np.concatenate([end_faded(br * gain), post]) if np.any(br) else None
        total = (len(lp) if s0 is None else 2 * lead + pre + m) + len(post)
        with acquiring(counts=False, again=lambda r: _idle.quiet_valid(qa, r, total) is None):
            rec = qa.record_waveform(total - 2 * lead, left=bl, right=br, keep_all=True)
        ctx.check()
        valid(rec, total)
        return rec

    def valid(rec, total):
        bad = _idle.quiet_valid(qa, rec, total)
        if bad is not None:
            kind, c = bad
            refuse(_idle.quiet_overload(what, c, float(dbv) - q, q, tail) if kind == "over" else _idle.quiet_unknown(c, tail))

    def stopped(rec, got):
        """The driver's own stop tripped in this recording (an input read past the line even at the quiet level): the run
        is held here, by what was read so far, and nothing more is played on a driver no longer armed."""
        over = getattr(qa, "input_over", None)
        if not (getattr(rec, "over_input", False) or over is not None):
            return
        seen = _idle.quiet_combine(reads + [got], _idle.sine_peak(q))
        hit = _idle.quiet_figure(seen, _idle.sine_peak(dbv))
        c = hit[0] if hit is not None else str((over or {}).get("channel") or "L")
        refuse(_idle.quiet_refusal(what, c, hit[1], said(c), tail) if hit is not None else _idle.quiet_unknown(c, tail))

    reads: list = []
    try:
        # the background: one silent reading on the top range, each input's true peak (what hum or noise there can hide
        # of a crest of the quiet signal)
        with acquiring(counts=False):
            rec = qa.record(_idle.QUIET_FRAMES)
        ctx.check()
        bad = _idle.quiet_valid(qa, rec, _idle.QUIET_FRAMES)
        if bad is not None:
            refuse(_idle.quiet_unknown(bad[1], tail))
        bg = _idle.quiet_background(qa, rec)
        stopped(rec, {"inputs": {c: (0.0, bg[c], 0.0) for c in "LR"}})       # (what is there with nothing played)
        for pc in pieces:
            lp = np.asarray(pc["left"], dtype=float)
            rp = np.asarray(pc["right"], dtype=float)
            lines = pc.get("lines")
            if pc.get("once"):
                rec = record(lp, rp, None, 0)
                got = _idle.quiet_read(qa, rec, lead, 0, None, bg=bg)
                stopped(rec, got)
                reads.append(got)
                continue
            size = len(lp)
            m = _idle.quiet_frames(lines, fs) if (lines and pc.get("short")) else None
            prior: Dict[str, Tuple[float, float]] = {}
            while m is not None and m <= longest:
                # a few steady tones: read for long enough (the loop round and round, as it plays), and longer while what
                # they put there can't be told from the rest, is still changing or is outweighed by the rest; what each
                # attempt left unexplained and its edges stay in the figure
                rec = record(lp, rp, 0, m)
                got = _idle.quiet_read(qa, rec, lead + pre, m, lines, bg=bg)
                got["inputs"] = {c: (v[0], max(v[1], prior.get(c, (0.0, 0.0))[0]), max(v[2], prior.get(c, (0.0, 0.0))[1]))
                                 for c, v in got["inputs"].items()}
                stopped(rec, got)
                if not got["unclear"]:
                    prior = {c: (v[1], v[2]) for c, v in got["inputs"].items()}
                # (a rest that outweighs the lines can only raise the figure through what leaks into their bins: read
                # longer only where it would refuse the run)
                dominant = got["dominant"] and _idle.quiet_figure(_idle.quiet_combine([got], _idle.sine_peak(q)),
                                                                  _idle.sine_peak(dbv)) is not None
                if (got["unclear"] or got["unsettled"] or dominant) and 2 * m <= longest:
                    m *= 2
                    continue
                if got["unsettled"]:
                    refuse(_idle.quiet_unknown(got["unsettled"], tail))
                reads.append(got)
                break
            else:
                # the whole loop, at least QUIET_FRAMES: in one part, read by its lines where they can be fitted; in
                # several, each part (its lead-in and tail too) by its peak
                total = max(_idle.QUIET_FRAMES, -(-size // chunk) * chunk)
                starts = list(range(0, total, QUIET_PART))
                for s0 in starts:
                    mm = min(QUIET_PART, total - s0)
                    one = len(starts) == 1 and lines
                    rec = record(lp, rp, s0, mm)
                    got = _idle.quiet_read(qa, rec, lead + pre, mm, lines if one else None, size if one else 0, bg=bg)
                    stopped(rec, got)
                    if got["unsettled"]:
                        refuse(_idle.quiet_unknown(got["unsettled"], tail))
                    reads.append(got)
    finally:
        if kept is not None and lock is not None:
            with lock:
                qa.reach = kept                          # the quiet first reading enters nothing the run saves as reached
    seen = _idle.quiet_combine(reads, _idle.sine_peak(q))
    hit = _idle.quiet_figure(seen, _idle.sine_peak(dbv))
    if hit is not None:
        refuse(_idle.quiet_refusal(what, hit[0], hit[1], said(hit[0]), tail))


def loop_piece(left: np.ndarray, right: np.ndarray, fs: float, short: bool = False) -> dict:
    """A signal played as a loop round and round, as quiet_first takes it: its lines from both outputs (app.idle)."""
    lines = _idle.quiet_lines([left, right], fs)
    return {"left": left, "right": right, "lines": lines, "short": bool(short and lines)}


def probe_gain(ctx: Ctx, target_dbv: float, f: float, chans: str, exact: bool = False,
               returns: Optional[Dict[str, float]] = None) -> dict:
    """Read the device's gain on each playing channel, from quiet tones. The gain is unknown, so the probe climbs: short
    readings on +42 dBV at 80, 60 and 40 dB under the target, stopping at the first that sees the device (or whose next
    rung would bring the output within 20 dB of the target), so even a device with 60 dB of gain never gets near the
    target. Then one longer reading at that level, on the most sensitive range with 3 dB to spare. `returns`, where
    given, is filled with what came back to each input, playing or not, from that reading: {input: dB against the
    probe's level, volts at the device}, None where nothing at the tone's frequency came back (for a check of the
    inputs' limit: an input that doesn't play can still take a share of it)."""
    qa = ctx.qa
    _set_range(ctx, SW.P.INPUT_RANGES_DBV[-1])
    p, seen = None, None
    ctx.idle.pop("probe", None)
    ctx.idle.pop("rung", None)
    for i, below in enumerate(PROBE_RUNGS_DB):
        p = probe_level(target_dbv, below)
        ctx.progress(0, 2, f"Probing the gain: {p:+.1f} dBV at the device")
        n_rung = tone_n(TRIM_FFT, f, qa.sample_rate)
        with acquiring(counts=False):                  # (the reading after the rungs gives the gain)
            rec = _record_tone(ctx, n_rung, f, p, chans, exact)
        if rec.overloaded:
            raise MeasureError(f"At {p:+.1f} dBV in, the device's output overloaded the analyzer's +42 dBV range: far more "
                               "than the ±40 V (peak, DC included) the analyzer may be given. Nothing louder was played. Disconnect the inputs, then "
                               "check the device and the wiring.")
        ts = [_probe_tone(rec.left if c == "L" else rec.right, qa.sample_rate, rec.tone_hz) for c in chans]
        seen = max(t.fundamental_dbv for t in ts)
        if all(math.isfinite(t.thdn_db) and t.thdn_db <= PROBE_SEEN_DB for t in ts):
            break
        if i + 1 < len(PROBE_RUNGS_DB):
            nxt = probe_level(target_dbv, PROBE_RUNGS_DB[i + 1])
            if math.isfinite(seen) and seen + (nxt - p) > target_dbv - 20.0:
                break                          # the next rung could already be near the target
            # or would put an input that doesn't play past the line, or follow a reading of it that can't be read
            # (app.idle): refused here, nothing louder played
            look = idle_read(ctx, rec, chans, p, n_rung, lambda p=p: _record_tone(ctx, n_rung, f, p, chans, exact),
                             ctx.idle.get("rung"), "the probe")
            ctx.idle["rung"] = look
            idle_hold(ctx, look, nxt, f"the probe's next step, {nxt:+.1f} dBV from the generator,", "the probe")
    _set_range(ctx, auto_range(ctx.qa, seen if math.isfinite(seen) else -100.0))
    ctx.progress(1, 2, f"Probing the gain: {p:+.1f} dBV at the device, input {qa.input_range:+d} dBV")
    n = tone_n(PROBE_FFT, f, qa.sample_rate)

    def tone_of(rec, c):
        return _probe_tone(rec.left if c == "L" else rec.right, qa.sample_rate, rec.tone_hz)

    def no_gain(t) -> bool:                            # (the refusal below, and so no reading made again for lost frames)
        return not math.isfinite(t.fundamental_dbv) or not t.thdn_db <= PROBE_NOISY_DB

    def last():
        with acquiring(again=lambda rec: not any(no_gain(tone_of(rec, c)) for c in chans)):
            return _record_tone(ctx, n, f, p, chans, exact)
    rec = last()
    while rec.overloaded and qa.input_range < SW.P.INPUT_RANGES_DBV[-1]:
        replaced(rec)
        _set_range(ctx, SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(qa.input_range) + 1])
        rec = last()
    ctx.check()
    # what the inputs that don't play took, for the holds of the level set from it (set_level); a reading that
    # overloaded is refused below, as 0.41.0 refuses it, and not read
    if not rec.overloaded:
        ctx.idle["probe"] = idle_read(ctx, rec, chans, p, n, lambda: _record_tone(ctx, n, f, p, chans, exact),
                                      ctx.idle.pop("rung", None), "the probe")
    if returns is not None:
        for c in "LR":
            try:
                t = _probe_tone(rec.left if c == "L" else rec.right, qa.sample_rate, rec.tone_hz)
                fund = float(t.fundamental_dbv)
            except (ArithmeticError, ValueError):       # (a reading the analysis can't take: not known)
                fund = float("nan")
            # -inf: nothing at all came back (0 V); anything else not finite: what came back isn't known
            returns[c] = (round(fund - p, 4) if math.isfinite(fund) else float("-inf") if fund == float("-inf") else None)
    gains, outs = {}, {}
    for c in chans:
        t = tone_of(rec, c)
        if rec.overloaded or no_gain(t):
            side = "left" if c == "L" else "right"
            if rec.overloaded:
                why = ", clipped"
            elif t.harmonics_unread and not t.harmonics_beside and math.isfinite(t.fundamental_dbv):
                # a tone too low for the longest reading to tell its harmonics from it: nothing says it isn't noise
                raise MeasureError(f"The probe, {p:+.1f} dBV at the device, reads {t.fundamental_dbv:+.1f} dBV at the {side} input, "
                                   f"but at {rec.tone_hz:.3g} Hz on {n} points the tone is too low for its THD+N to be "
                                   "read, so it can't be told from noise: no gain to set the level from. A higher frequency, or a "
                                   f"lower sample rate, reads it. Nothing louder than {p:+.1f} dBV was played.")
            elif (t.thd_db is not None and math.isfinite(t.thd_db) and t.thd_db > PROBE_NOISY_DB
                  and math.isfinite(t.snr_db) and t.snr_db > -PROBE_SEEN_DB):     # a clear tone, but distorted
                why = f", distorted (THD {t.thd_db:+.0f} dB): the device may be clipping or oscillating"
            else:
                why = (f", mostly noise (THD+N {t.thdn_db:+.0f} dB)" if math.isfinite(t.thdn_db) else
                       ", its THD+N unreadable (the tone's leakage stands over the rest): it can't be told from noise")
            raise MeasureError(f"The probe, {p:+.1f} dBV at the device, reads {t.fundamental_dbv:+.1f} dBV at the {side} "
                               f"input{why}: no gain to set the level from. Is the device on, and its output connected? "
                               f"Nothing louder than {p:+.1f} dBV was played.")
        gains[c] = round(float(t.fundamental_dbv - p), 4)
        outs[c] = round(float(t.fundamental_dbv), 4)
    return {"probeDbv": round(p, 4), "probeHz": float(rec.tone_hz), "probeRange": qa.input_range, "gainDb": gains,
            "probeOutDbv": outs}


def drive_generator(d: dict, probe: dict, out_dbv: Optional[float] = None) -> float:
    """The generator level that puts out_dbv (default: the target) on the device's output, from the probe's gain: the
    channel with more gain reaches it, the other a little under. MeasureError above the ceiling."""
    gain = max(probe["gainDb"].values())
    want = d["targetDbv"] if out_dbv is None else out_dbv
    gen = want - gain
    top = drive_ceiling(d)
    held = at_ceiling(gen, top)
    if held is None:
        raise probed(MeasureError(f"{d['text']} ({want:+.2f} dBV) takes {gen:+.2f} dBV at the device, as the gain reads "
                                  f"{gain:+.2f} dB: above the {top:+.1f} dBV ceiling. Only the probe played, at "
                                  f"{probe['probeDbv']:+.1f} dBV."), probe, d.get("loadOhms"))
    return round(float(held), 4)


def probed(e: MeasureError, probe: dict, load: Optional[float]) -> MeasureError:
    """A refusal after the probe read the device's gain, carrying that reading (e.probe: {loadOhms, probeHz, gainDb}):
    a gain is a gain whether or not the level it was read for could be reached, and the app works later steps out with
    it (a run at every level's rounds after the first, before anything is asked for a step)."""
    if getattr(e, "probe", None) is None and probe.get("gainDb") and probe.get("probeHz") is not None:
        e.probe = {"loadOhms": float(load or 0.0), "probeHz": float(probe["probeHz"]), "gainDb": dict(probe["gainDb"])}
    return e


def level_found(ctx: Ctx) -> None:
    """A measurement set at the device's output has found the level it plays at (the probe, and the level set) and has
    recorded nothing at it yet: whatever the app held back until then is asked now (Ctx.ready)."""
    if ctx.ready is not None:
        ctx.ready()


def probe_hz(meas: str, s: dict) -> float:
    """The frequency a measurement's probe reads the device's gain at, as its acquire plays it with the settings `s`:
    Level & distortion and the level sweep at their own frequency, a Square & triangle wave at its own, the rest at
    PROBE_HZ; each moved onto a bin as the measurement and the probe's own reading move it (what probe_gain records as
    probeHz)."""
    g = s.get(meas) or {}
    fs = int(s["analyzer"]["rate"])
    if meas == "thd" and g.get("round") == "Off":    # played exactly where asked
        return float(g["freq"])
    if meas in ("thd", "wave"):
        f = signals.bin_centred(float(g["freq"]), fs, int(g["fft"]))
    elif meas == "tvl":
        f = float(g["freq"])
    else:
        f = PROBE_HZ
    return float(signals.bin_centred(f, fs, tone_n(PROBE_FFT, f, fs)))


def finds_its_level(meas: str, s: dict) -> bool:
    """Whether a measurement, as the settings `s` have it, sets its level at the device's output from a gain it reads
    first (the probe), saying so through level_found before it records anything: the measurements in DRIVEN with their
    level at the output, and Square & triangle waves set in output volts."""
    if meas == "wave":
        return (s.get("wave") or {}).get("drive", "Generator") == "Output volts"
    try:
        return drive_of(meas, s) is not None
    except MeasureError:
        return False


def drive_ceiling(d: dict) -> float:
    """The ceiling a level set at the device's output may take the generator to: the project's (see ST.ceiling)."""
    return float(d.get("ceilingDbv", CEILING_DBV))


def arm_dbv(meas: str, s: dict) -> float:
    """What the outputs are armed to for a measurement: the project's ceiling where the level is reached from a measured
    gain (set at the device's output, or the Maximum output search), and CEILING_DBV for everything else, so a level
    typed at the generator can't pass 1 V RMS whatever the project allows."""
    top = ST.ceiling(s)
    if top <= CEILING_DBV or meas == "maxout":
        return top
    if meas == "wave":
        return top if (s.get("wave") or {}).get("drive", "Generator") == "Output volts" else CEILING_DBV
    try:
        return top if drive_of(meas, s) is not None else CEILING_DBV
    except MeasureError:
        return CEILING_DBV


def trim_lo(f: float) -> float:
    """The low edge of the band the trim reads THD+N over: 20 Hz, or for a tone under 13.3 Hz 1.5 times the tone, so its
    second harmonic and up count wherever they fall."""
    return min(20.0, 1.5 * float(f))


def _trim_climb(ctx: Ctx, d: dict, f: float, chans: str, exact: bool, careful: dict, gen: float,
                seen: Optional[dict] = None) -> Tuple[float, dict]:
    """The careful way to the level set (a frequency sweep's Careful): up from the probe's level, careful["fromDbv"], whose
    output read careful["outDbv"], in moves of SW.REGULATE_CAREFUL_DB at most toward the target, less near
    careful["limitDbv"] (half the room left under it, divided by the output's rise per dB of the generator read over the
    move before), each read before the next, never past the ceiling. A gain that rises with the level (an expander, a gate
    opening) reads low at the probe, and the trim's first reading at the level that gain led to put 3.79 V into a 2 V
    rating. It goes no further than the trim without it can: not past `gen` (the level the probe's gain gives) plus the
    trim's own corrections up, TRIM_UP_DB × (TRIM_TRIES − 1), and not on once a reading's THD+N passes TRIM_CLIP_THDN_DB
    (the probe ends under PROBE_NOISY_DB, and noise only falls from there as the level rises, so that is the output
    clipping). An amplifier clipping under the level asked, and a limiter holding its output there, were driven 1 dB at
    a time to the project's ceiling before, 15 dB past where the trim without it stops. Returns (the level the trim reads first: the last move, played by the trim itself, where it reaches the
    target; else the level of the last block read), and how the climb went: {"moves": readings taken, "rise": the output's
    rise per dB read last, "outDbv" and "lvl": the output last read and the level it was read at, "top": the level
    nothing of the trim's goes past, "clipping": a reading passed TRIM_CLIP_THDN_DB, "seen": what the inputs that don't
    play read last}. `seen`: what they read at the probe's level (app.idle.look); no move up puts one past the line, each
    held by what they read at the move before (idle_hold)."""
    lv, out, rise, moves = float(careful["fromDbv"]), float(careful["outDbv"]), 1.0, 0
    lim = float(careful["limitDbv"]) - SW.REGULATE_LIMIT_MARGIN_DB
    top = max(lv, min(drive_ceiling(d), float(gen) + TRIM_UP_DB * (TRIM_TRIES - 1)))
    clipping = False
    n = tone_n(TRIM_FFT, f, ctx.qa.sample_rate)
    while True:
        err = d["targetDbv"] - out
        step = min(err, SW.REGULATE_CAREFUL_DB, (lim - out) / (2 * rise), top - lv)
        how = {"moves": moves, "rise": rise, "outDbv": out, "lvl": lv, "top": top, "clipping": clipping, "seen": seen}
        if (not math.isfinite(err) or err <= TRIM_TOL_DB or step < SW.REGULATE_LIMIT_MARGIN_DB / 2
                or moves >= TRIM_CAREFUL_MOVES or clipping):
            return lv, how
        nxt = round(lv + step, 4)
        idle_hold(ctx, seen, nxt, f"{d['text']} at the device's output, coming up to it at {nxt:+.2f} dBV from the generator,",
                  f"{lv:+.2f} dBV from the generator" if moves else "the probe")
        if step >= err - 1e-9:
            return nxt, how
        ctx.progress(1, 2, f"Coming up to the level: {nxt:+.2f} dBV at the device for {d['text']}")
        with acquiring(counts=False):                  # (the trim's own reading follows)
            rec = _record_tone(ctx, n, f, nxt, chans, exact)
        ctx.check()
        if rec.overloaded:
            raise MeasureError(f"At {nxt:+.2f} dBV in, coming up to {d['text']} {SW.REGULATE_CAREFUL_DB:g} dB at a time, the output "
                               f"overloaded the {ctx.qa.input_range:+d} dBV range: more than 3 dB above it, so the device's "
                               "gain rises with level. Stopped there.")
        seen = idle_read(ctx, rec, chans, nxt, n, lambda nxt=nxt: _record_tone(ctx, n, f, nxt, chans, exact), seen,
                         f"{nxt:+.2f} dBV from the generator") if seen else seen
        tones = [M.analyse_tone(rec.left if c == "L" else rec.right, ctx.qa.sample_rate, rec.tone_hz, lo=trim_lo(rec.tone_hz))
                 for c in chans]
        now = max(t.fundamental_dbv for t in tones)
        clipping = any(t.thdn_db is not None and math.isfinite(t.thdn_db) and t.thdn_db > TRIM_CLIP_THDN_DB for t in tones)
        if math.isfinite(now) and nxt - lv >= SW.REGULATE_RATE_MIN_DB:
            rise = max(1.0, (now - out) / (nxt - lv))
        lv, out, moves = nxt, (now if math.isfinite(now) else out), moves + 1


def trim_level(ctx: Ctx, d: dict, gen: float, f: float, chans: str, exact: bool = False,
               careful: Optional[dict] = None, seen: Optional[dict] = None) -> Tuple[float, float]:
    """Short readings at `gen`, each followed by a correction towards the target (a gain that falls as the level
    rises, a device starting to compress, reads low otherwise), until the output is within TRIM_TOL_DB or TRIM_TRIES
    readings are spent; the last reading says what was reached. Fills d with achievedDbv, shortDb (target less
    reached) and thdnDb there. Returns (generator level, the corrections in dB, together). Refuses a level the device
    gives only by clipping (short of the target with THD+N over TRIM_CLIP_THDN_DB): an amplifier clipping at 25 W
    asked for 40 W ran at 33.5 W and 13.5 % THD+N before, under a report saying 40 W.
    careful ({fromDbv, outDbv, limitDbv}: the probe's level, its output, and the level limit): the trim comes up from the
    probe's level as _trim_climb says rather than reading at `gen` first, and its corrections up are held to the same
    bound and to the climb's top; none is made up into an output already clipping (d's trimMoves: the climb's
    readings).
    seen: what the inputs that don't play read at the probe (app.idle.look); no correction up, and no move of the climb,
    puts one past the line, each held by what they read last (idle_hold); `gen` itself is the caller's to hold. What
    they read last is left in ctx.idle["last"]."""
    _set_range(ctx, auto_range(ctx.qa, d["targetDbv"]))
    total, out, thdn, err, rec = 0.0, None, None, 0.0, None
    if careful is not None:
        start, climb = _trim_climb(ctx, d, f, chans, exact, careful, gen, seen)
        seen = climb.pop("seen")
        total, gen = round(start - gen, 4), start
        d["trimMoves"] = climb["moves"]

    def reading(rec) -> Tuple[float, Optional[float], float, float]:
        """(the output, its THD+N, what is missing to the target, the output's rise per dB of the generator from the reading
        before, the climb's last at first) of a reading at `gen`."""
        # THD+N from below the tone's second harmonic where that lies under 20 Hz: a 2 to 4 Hz tone's clipping puts most
        # of its harmonics there, and from 20 Hz a device clipping hard read 1.2 % (-38.7 dB) at 2 Hz and ran on
        tones = [M.analyse_tone(rec.left if c == "L" else rec.right, ctx.qa.sample_rate, rec.tone_hz, lo=trim_lo(rec.tone_hz))
                 for c in chans]
        out = max(t.fundamental_dbv for t in tones)
        thdn = max((t.thdn_db for t in tones if t.thdn_db is not None and math.isfinite(t.thdn_db)), default=None)
        rise = climb["rise"] if careful is not None else 1.0
        if careful is not None and math.isfinite(out) and gen - climb["lvl"] >= SW.REGULATE_RATE_MIN_DB:
            rise = max(1.0, (out - climb["outDbv"]) / (gen - climb["lvl"]))
        return out, thdn, d["targetDbv"] - out, rise

    def onward(rec, k, out, thdn, err, rise) -> Tuple[Optional[float], bool, Optional[str]]:
        """After the reading `k`: (the next level, None where this was the last; whether the trim is held short there; why the
        run ends there, else None). Asked of a reading that lost frames before it is made again, too."""
        held, ended, held_short = None, not math.isfinite(err) or abs(err) <= TRIM_TOL_DB or k == TRIM_TRIES - 1, False
        if not ended:
            step = max(-TRIM_DOWN_DB, min(TRIM_UP_DB, err))
            if careful is not None and step > 0:
                # careful: a correction up no larger than the climb's moves (half the room left under the limit, divided by
                # the rise read last), and none where that is too small to make: held short, as the shortfall says
                step = min(step, SW.REGULATE_CAREFUL_DB,
                           (float(careful["limitDbv"]) - SW.REGULATE_LIMIT_MARGIN_DB - out) / (2 * rise))
                if step < SW.REGULATE_LIMIT_MARGIN_DB / 2:
                    held_short = ended = True
                # and none past what the trim without it can reach, nor further into an output that is clipping: the
                # refusal or the shortfall below says which
                elif thdn is not None and thdn > TRIM_CLIP_THDN_DB:
                    ended = True
                elif drive_ceiling(d) > climb["top"] + 1e-9:
                    step = min(step, climb["top"] - gen)
                    ended = step < SW.REGULATE_LIMIT_MARGIN_DB / 2
        if not ended:
            held = at_ceiling(gen + step, drive_ceiling(d))
            if held is None:
                return None, False, (f"{d['text']} reads {out:+.2f} dBV at {gen:+.2f} dBV in: reaching it takes {gen + step:+.2f} dBV "
                                     f"at the device, above the {drive_ceiling(d):+.1f} dBV ceiling. Nothing louder was played.")
            if abs(held - gen) >= 1e-9:
                return held, False, None
            # (already at the ceiling: nothing more to gain by reading again)
        short, why = err if math.isfinite(err) else 0.0, None
        if short > TRIM_SHORT_DB and thdn is not None and thdn > TRIM_CLIP_THDN_DB:
            why = (f"The device can't give {d['text']}: at {gen:+.2f} dBV in its output reads {out:+.2f} dBV, {short:.2f} dB short, "
                   f"at {100 * 10 ** (thdn / 20):.3g} % THD+N: it is clipping. Ask for less, or measure its maximum output.")
        elif short > TRIM_SHORT_DB and thdn is None:
            # short of the target with no THD+N to say whether it is clipping (a tone too low for even the longest reading
            # to tell its harmonics apart): refused rather than run on unwatched
            why = (f"The device can't give {d['text']}: at {gen:+.2f} dBV in its output reads {out:+.2f} dBV, {short:.2f} dB short, "
                   f"and at {rec.tone_hz:.3g} Hz its THD+N can't be read (the tone too low to tell its harmonics apart), so whether it is "
                   "clipping can't be told. Ask for less, a higher frequency or a lower sample rate.")
        return None, held_short, why

    def goes_on(rec, k, n_t) -> bool:
        """Whether the run goes on from this reading: refused neither here nor by the hold of the next level (idle_hold)."""
        held, _, why = onward(rec, k, *reading(rec))
        if why is not None or held is None or not seen:
            return why is None
        look = _idle.look(ctx.qa, rec, chans, _idle.sine_peak(gen), [getattr(rec, "tone_hz", None)], n_t, prev=seen)
        return bool(look["bad"]) or _idle.figure(look, _idle.sine_peak(held)) is None

    for k in range(TRIM_TRIES):
        ctx.progress(1, 2, f"Setting the level: {gen:+.2f} dBV at the device for {d['text']}")
        n_t = tone_n(TRIM_FFT, f, ctx.qa.sample_rate)
        replaced(rec)                                  # (the level is what the last one reads)
        with acquiring(again=lambda rec, k=k: goes_on(rec, k, n_t)):
            rec = _record_tone(ctx, n_t, f, gen, chans, exact)
        ctx.check()
        if rec.overloaded:
            raise MeasureError(f"At {gen:+.2f} dBV in, the output overloaded the {ctx.qa.input_range:+d} dBV range: more than "
                               f"3 dB above {d['text']}, so the device's gain rises with level. Stopped there.")
        seen = idle_read(ctx, rec, chans, gen, n_t, lambda g_t=gen: _record_tone(ctx, n_t, f, g_t, chans, exact), seen,
                         f"{gen:+.2f} dBV from the generator") if seen else seen
        out, thdn, err, rise = reading(rec)
        held, held_short, why = onward(rec, k, out, thdn, err, rise)
        if careful is not None and math.isfinite(out):
            climb["rise"], climb["outDbv"], climb["lvl"] = rise, out, gen
        if held_short:
            d["trimHeld"] = True
        if why is not None:
            raise MeasureError(why)
        if held is None:
            break
        # nor up past the line on an input that doesn't play (app.idle)
        idle_hold(ctx, seen, held, f"{d['text']} at the device's output, reached at {held:+.2f} dBV from the generator,",
                  f"{gen:+.2f} dBV from the generator")
        total += held - gen
        gen = round(float(held), 4)
    short = err if math.isfinite(err) else 0.0
    d.update(achievedDbv=round(float(out), 4) if out is not None else None, shortDb=round(float(short), 4), thdnDb=round(float(thdn), 3) if thdn is not None else None,
             trimTries=k + 1)
    ctx.idle["last"] = seen
    return gen, round(float(total), 4)


def set_level(ctx: Ctx, d: dict, f: float, chans: str, exact: bool = False,
              careful: bool = False) -> Tuple[dict, float, float]:
    """The level set at the device's output for the drive record `d` (drive_of): the probe, the generator level from its
    gain, and the trim; returns (the probe's findings, the generator level, the trim's corrections). Each input that
    doesn't play is held to the line by what it read (app.idle) before the trim plays (the probe's reading) and at each
    move up after (trim_level's seen). `careful`: trim_level's careful, under the level limit. A refusal after the probe
    carries its reading (probed)."""
    pr = probe_gain(ctx, d["targetDbv"], f, chans, exact)
    try:
        gen = drive_generator(d, pr)
        seen = ctx.idle.get("probe")
        if not careful:                               # (Careful: each of its moves up is held instead)
            idle_hold(ctx, seen, gen, f"{d['text']} at the device's output", "the probe")
        how = ({"fromDbv": pr["probeDbv"], "outDbv": max(pr["probeOutDbv"].values()), "limitDbv": input_limit_dbv(ctx.settings)}
               if careful else None)
        gen, trim = trim_level(ctx, d, gen, f, chans, exact, careful=how, seen=seen)
    except MeasureError as e:                         # refused at the level: the probe's reading is still a gain read
        raise probed(e, pr, d.get("loadOhms")) from None
    return pr, gen, trim


def _drive_and_level(ctx: Ctx, meas: str, f: float, chans: str, exact: bool = False, found: bool = True,
                     careful: bool = False):
    """For a measurement set at the device's output: probe, set the level, and return (drive record, generator level,
    gain guess for auto-ranging). `found`: say the level is found (level_found) once it is; False for a measurement
    with a check of its own on the level still to make, which says it after that. `careful`: the trim comes up from the
    probe's level in bounded moves under the level limit (trim_level's careful; a frequency sweep's Careful only)."""
    d = drive_of(meas, ctx.settings)
    if d is None:
        return None, float(ctx.settings[meas]["level"]), 0.0
    pr, gen, trim = set_level(ctx, d, f, chans, exact, careful)
    d.update(pr, generatorDbv=gen, trimDb=trim)
    if found:
        level_found(ctx)
    return d, gen, round(d["targetDbv"] - gen, 4)


def output_power(level_dbv: Optional[float], load: float) -> Tuple[Optional[float], Optional[float]]:
    """(volts RMS, watts into the load or None) for a level at the inputs."""
    if level_dbv is None or not math.isfinite(level_dbv):
        return None, None
    v = 10 ** (level_dbv / 20)
    return num(v, 6), (num(v * v / load, 6) if load > 0 else None)


# -- Level & distortion ----------------------------------------------------------------------------------------------------
def acquire_thd(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["thd"], wiring(s["path"])
    fs = qa.sample_rate
    fft, n_avg = int(g["fft"]), int(g["avg"])
    if fft * n_avg > MAX_FRAMES:
        raise MeasureError(f"averages x FFT size is {fft * n_avg} frames; at most {MAX_FRAMES} (for example 64 x 128k)")
    tone = g["wave"] == "Sine"
    chans = w["channels"]
    exact = g["round"] == "Off"
    f = float(g["freq"]) if exact else signals.bin_centred(float(g["freq"]), fs, fft)
    drive, dbv, gain = _drive_and_level(ctx, "thd", f, chans, exact) if tone else (None, float(g["level"]), 0.0)
    meta = {"tone": tone, "f": f if tone else None, "dbv": dbv if tone else None, "channels": chans if tone else None,
            "fft": fft, "avg": n_avg, "out_wiring": w["out"], "in_wiring": w["in"], "exact": exact, "drive": drive,
            "load_ohms": load_ohms(s), "ext_db": list(ext_db(s))}
    steps = 1 + (1 if g["range"] == "Auto" and tone else 0) + (2 if tone and g["xtalk"] == "On" and chans == "LR" else 0)
    ctx.progress(0, steps, "Setting the input range")
    if g["range"] == "Auto":
        if drive:                                   # the probe found the gain: the output will be the target
            rng = auto_range(ctx.qa, dbv + gain)
        else:
            # listening only, the range is found from what arrives as well (it stayed on 0 dBV and could clip)
            rng = _auto_measure_range(ctx, f if tone else None, dbv if tone else None, chans, exact)
    else:
        rng = int(g["range"])
    _set_range(ctx, rng)
    ctx.check()
    release = None
    if tone and not exact and g.get("release") == "Measure" and rng < 24:
        # the attenuator's release timed (D3): the tone read on the +42 dBV range, then from the moment the driver's own
        # wait after the change back to the run's range has passed, RELEASE_RECORD_S of it (one unit read 24 dB low
        # for about a second after leaving the attenuated ranges)
        ctx.progress(0, steps, "Timing the attenuator's release")
        _set_range(ctx, 42)
        with acquiring(kept=False):
            qa.record(4096, tone_hz=f, tone_dbv=dbv, channels=chans)
        wait0 = getattr(qa, "settle_s", None)
        if wait0 is not None:
            qa.settle_s = TIMING_WAIT_S                # the record starts almost at the change, or the release is over before it
        try:
            _set_range(ctx, rng)
            n_rel = min(1 << 19, 1 << int(math.ceil(math.log2(RELEASE_RECORD_S * fs))))
            with acquiring(again=False):               # (timed from the change of range just made: over by a second one)
                rr = qa.record(n_rel, tone_hz=f, tone_dbv=dbv, channels=chans)
        finally:
            if wait0 is not None:
                qa.settle_s = wait0
        # counted from leaving the attenuated ranges: on the way to 0 dBV, the change to +6 dBV and the wait there before it
        out_at = getattr(qa, "attenuator_out_at", None)
        via = max(0.0, float(qa.input_changed_at) - float(out_at)) if out_at is not None and out_at > -1e8 else 0.0
        release = {"L": rr.left.astype(np.float32), "R": rr.right.astype(np.float32), "settle_s": _since_change(rr, fs) + via}
        ctx.check()
    per = max(1, min(n_avg, MAX_FRAMES // fft, max(1, (1 << 22) // fft)))
    while True:
        blocks_l, blocks_r, starts, over, recs = [], [], [], False, []
        while len(blocks_l) < n_avg:
            k = min(per, n_avg - len(blocks_l))
            ctx.progress(steps - 1 if not tone or g["xtalk"] == "Off" or chans != "LR" else steps - 3, steps,
                         f"Acquiring {len(blocks_l) + 1}–{len(blocks_l) + k} of {n_avg}")
            rec = _record_tone(ctx, k * fft, f, dbv, chans, exact) if tone else qa.record(k * fft)
            recs.append(rec)
            over = over or rec.overloaded
            for j in range(k):
                blocks_l.append(rec.left[j * fft:(j + 1) * fft].astype(np.float32))
                blocks_r.append(rec.right[j * fft:(j + 1) * fft].astype(np.float32))
                starts.append(rec.block_start + j * fft)
            ctx.check()
            if over and g["range"] == "Auto":
                break
        # Auto: a block that clipped after all (a peak the short probe missed) is taken again a range up
        if not (over and g["range"] == "Auto" and _range_up(ctx)):
            break
        replaced(*recs)
        meta["reranged"] = meta.get("reranged", 0) + 1
    arrays = {"L": np.stack(blocks_l), "R": np.stack(blocks_r)}
    meta.update(input_range=qa.input_range, output_range=qa.output_range if tone else None, overloaded=over,
                block_starts=starts)
    if tone and g["xtalk"] == "On" and chans == "LR":
        for drive in "LR":
            ctx.progress(steps - (2 if drive == "L" else 1), steps, f"Crosstalk: {drive} driven")
            rec = _record_tone(ctx, fft, f, dbv, drive, exact)
            arrays["x" + drive + "L"], arrays["x" + drive + "R"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
            ctx.check()
    if tone and g.get("snr") == "Measured":
        # Signal to noise, measured: the tone 60 dB down (dynamic range), then the generator off (noise, SNR, EIN)
        out = max(M.dbv(float(np.sqrt(np.mean((b[0] - b[0].mean()) ** 2)))) for b in (arrays["L"], arrays["R"]))
        auto = g["range"] == "Auto"
        ctx.progress(steps - 1, steps, "Dynamic range: the tone 60 dB down")
        if auto:
            _set_range(ctx, auto_range(qa, out - DR_DOWN_DB))
        rec = _record_tone(ctx, fft, f, dbv - DR_DOWN_DB, chans, exact)
        while auto and rec.overloaded and qa.input_range < SW.P.INPUT_RANGES_DBV[-1]:
            replaced(rec)
            _set_range(ctx, SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(qa.input_range) + 1])
            rec = _record_tone(ctx, fft, f, dbv - DR_DOWN_DB, chans, exact)
        arrays["dL"], arrays["dR"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
        ctx.check()
        ctx.progress(steps - 1, steps, "Signal to noise: the generator off")
        rec = _quiet_range(ctx, "Auto", fft) if auto else qa.record(fft)
        arrays["nL"], arrays["nR"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
        meta.update(snr_range=qa.input_range, snr_overloaded=bool(rec.overloaded))
    if release:
        arrays["rlL"], arrays["rlR"] = release["L"], release["R"]
        meta["release_settle_s"] = release["settle_s"]
    return Raw("thd", fs, arrays, meta)


def tone_between_bins(x: np.ndarray, fs: int, f0: float) -> float:
    """A tone's frequency to a ten-millionth of a hertz, from f0 within a bin of it: placed between the bins of a Hann
    spectrum first, then by qa403.measure.tone_frequency."""
    x = np.asarray(x, dtype=float)
    sp0 = M.spectrum(x - x.mean(), fs, "hann")
    k0 = int(round(f0 / sp0.bin_hz))
    if 1 < k0 < len(sp0.amp) - 1:
        f0 = (k0 + M._peak_offset(sp0.amp, k0)) * sp0.bin_hz
    return M.tone_frequency(x, fs, f0)


import hashlib as _hashlib  # noqa: E402  the resampled blocks' cache, beside the one reader that uses it
import threading as _threading  # noqa: E402
from collections import OrderedDict as _OrderedDict  # noqa: E402

# the resampled blocks kept: live re-reads every block of its average on each update, in the same order, so the cache
# holds both channels of the most a measurement may hold (MAX_FRAMES, as float64) and a quarter more, 160 MB. At 64 MB
# it thrashed past 64 x 64k or 32 x 128k: each block evicted before it was read again, and every update resampled
# every block (50 s an update for a 1.37 s block)
RESAMPLE_CACHE_BYTES = 2 * MAX_FRAMES * 8 * 5 // 4
_resample_cache: "_OrderedDict[tuple, tuple]" = _OrderedDict()
_resample_cache_lock = _threading.Lock()
_resample_cache_size = [0]


def _resampled_block(b: np.ndarray, fs: int, f: float) -> Tuple[np.ndarray, float, int]:
    """M.resample_onto_bin of one block, kept (least recently used out past RESAMPLE_CACHE_BYTES): live with a tone
    between bins resampled every block of the average on each update, 1.4 s an update at 32k with 4 averages for a
    0.68 s block, so it fell ever further behind. The key is the block's bytes, the rate and the frequency."""
    key = (_hashlib.blake2b(np.ascontiguousarray(b).tobytes(), digest_size=16).digest(), len(b), int(fs), float(f))
    with _resample_cache_lock:
        hit = _resample_cache.get(key)
        if hit is not None:
            _resample_cache.move_to_end(key)
            return hit
    y, fs_r, k = M.resample_onto_bin(b, fs, f)
    y.flags.writeable = False                     # shared between readings: never changed in place
    with _resample_cache_lock:
        if key not in _resample_cache:
            _resample_cache[key] = (y, fs_r, k)
            _resample_cache_size[0] += y.nbytes
            while _resample_cache_size[0] > RESAMPLE_CACHE_BYTES and len(_resample_cache) > 1:
                _, (old, _f, _k) = _resample_cache.popitem(last=False)
                _resample_cache_size[0] -= old.nbytes
    return y, fs_r, k


def resampled_reading(blocks, fs: int, f0: float, refine: bool = True, window: str = "hann", weights=None) -> Tuple[M.Spectrum, dict]:
    """A tone from outside put on a bin, as the analyzer's own tones are: its frequency found from the first block
    (refine: f0 is a seed within a bin; else f0 is the frequency, found already), each block resampled onto a bin at that
    (qa403.measure.resample_onto_bin) and their spectra through `window` averaged. On a bin, a cosine-sum window (Hann,
    Blackman-Harris) leaks nothing of the tone or its harmonics past its main lobe, while it still tapers what isn't
    periodic in the block (the inputs' slow drift, hum): with no window ("rect") those spread over the band. Returns (the
    spectrum, {how, toneHz, rateHz, periods, frames, window})."""
    blocks = [np.asarray(b, dtype=float) for b in blocks]
    f = tone_between_bins(blocks[0], fs, f0) if refine else float(f0)
    ys, fs_r, k = [], fs, 0
    # a tone from outside can drift between blocks (a record, a tape): each block is refined from the first's
    # frequency and resampled at its own, so the tone stays on a bin in every block (500 ppm a block read THD+N
    # 8 dB wrong before); the analyzer's own tone (refine False) is where it was put
    for b in blocks:
        fb = M.tone_frequency(b, fs, f) if refine and len(blocks) > 1 else f
        if abs(fb - f) > 0.5 * fs / len(b):          # pulled more than half a bin: a slip, not drift: keep the first
            fb = f
        y, fs_r, k = _resampled_block(b, fs, fb)
        ys.append(y)
    n = min(len(y) for y in ys)
    ys = [y[:n] - y[:n].mean() for y in ys]
    # exponential weights reach this path too: it averaged every block alike and was labelled Exponential
    sp = M.average_spectra(ys, fs_r, window, "power", weights) if len(ys) > 1 else M.spectrum(ys[0], fs_r, window)
    return sp, {"how": "Resampled", "toneHz": num(f, 7), "rateHz": num(fs_r, 4), "periods": int(k), "frames": int(n)}


TYPED_WITHIN = 0.01                # a typed fundamental: the strongest peak within this fraction of it (or 10 bins) is the tone
NOTCH_WIDTHS = {"±10 Hz (QA40x)": "lobe", "One octave (AES17-2015)": "octave",          # thd.notch -> measure.analyse_tone_spectrum
               "AES17-2020, second-order": "aes17"}       # Q 3, weighting the residual's bins [design Decision 8]
WIDENS = ("lobe", "aes17")         # the notches whose removed lobe widens where the tone leaks (the AES17 one removes it too)
THD_REFS = {"Fundamental (IEEE)": "fundamental", "Whole signal (IEC, AP)": "total"}      # thd.thdRef
BIN_MOVE_WARN = 0.005              # a tone moved onto a bin by more than this fraction of itself is said (20 Hz to 23.4 Hz on 2k at 48 kHz)


def _fundamental(g: dict, meta: dict, sp: M.Spectrum, lo: float, hi: float) -> float:
    if g["fund"] == "Typed":
        return typed_fundamental(float(g["fundHz"]), sp)[0]
    if g["fund"] == "Generator" and meta.get("f"):
        return float(meta["f"])
    band = (sp.f >= lo) & (sp.f <= hi)
    i = np.flatnonzero(band)[int(np.argmax(sp.amp[band]))]
    return float(sp.f[i])


PEAK_FALSE = 0.001                 # the strongest peak taken as the fundamental only where noise alone stands that clear this seldom, over the band and both inputs


def peak_clear(sp: M.Spectrum, lo: float, hi: float, inputs: int = 2,
               by_lobe: bool = False) -> Tuple[bool, Optional[float], Optional[float]]:
    """(whether the strongest peak in the band stands clear of the noise beside it, its frequency, its level in dBV):
    its window lobe against the noise in the ring beside it (as a hum line is read: _line_at), through the gate that
    lets noise alone past PEAK_FALSE of the time over every independent place in the band and the `inputs` searched.
    On silence the strongest bin was read as the tone and THD+N worked out of the noise against it (+32 dB, graded
    FAIL). A ring too thin to read (bins too coarse) gives no test, and the peak is taken as before. `by_lobe`: the
    strongest is the line whose lobe holds the most power, its peak bin within that lobe, not the tallest bin (a line
    half a bin off peaks 1.4 dB under its power through Hann, 3.9 dB through Rectangle) [design F4/F5 4]."""
    band = (sp.f >= lo) & (sp.f <= hi)
    if not band.any():
        return False, None, None
    lobe = M._LOBE.get(sp.window, 2)
    k = int(np.flatnonzero(band)[int(np.argmax(sp.amp[band]))])
    if by_lobe:
        ib = np.flatnonzero(band)
        c_ = np.concatenate(([0.0], np.cumsum(sp.pwr)))
        sums = c_[np.minimum(ib + lobe + 1, len(sp.pwr))] - c_[np.maximum(ib - lobe, 1)]
        k0 = int(ib[int(np.argmax(sums))])
        a_ = max(k0 - lobe, 1)
        k = a_ + int(np.argmax(sp.amp[a_:k0 + lobe + 1]))
    hz, dbv = float(sp.f[k]), M.dbv(float(sp.amp[k])) if sp.amp[k] > 0 else None
    ln = _line_at(sp, hz, lobe, np.zeros(len(sp.f), dtype=bool), 0.5 * sp.bin_hz)
    if ln is None:
        return True, hz, dbv
    places = _searched(sp, (min(hi, float(sp.f[band][-1])) - max(lo, float(sp.f[band][0]))) / 2) * max(1, inputs)
    gate = M.harmonic_gate(sp.averages, lobe, max(1, int(round(places))), PEAK_FALSE / M.TAIL_ALLOWANCE, sp.window, ln["ring"])
    return bool(ln["ratio"] >= gate), hz, dbv


def typed_fundamental(f_typed: float, sp: M.Spectrum) -> Tuple[float, bool]:
    """(the tone nearest the typed frequency, whether one stands there): the strongest bin within TYPED_WITHIN of it
    (at least 10 bins either side), as long as it stands 20 dB over the median of the span; else the typed frequency
    itself and False. Typed 1000 Hz for a 1003 Hz tone, the fundamental read 43 dB low and THD+N 9 dB wrong before."""
    k = f_typed / sp.bin_hz
    half = max(10.0, TYPED_WITHIN * k)
    a, b = max(1, int(k - half)), min(len(sp.amp) - 1, int(k + half) + 1)
    if b <= a + 1:
        return f_typed, False
    seg = sp.amp[a:b]
    j = int(np.argmax(seg))
    floor = float(np.median(seg)) or 1e-30
    if seg[j] < 10 * floor:                           # nothing 20 dB over the span's median: no tone there
        return f_typed, False
    return float((a + j + M._peak_offset(sp.amp, a + j)) * sp.bin_hz), True


DR_DOWN_DB = 60.0                  # dynamic range: THD+N read with the tone this far down (AES17)
LEAKY_FOR_NOISE = ("kaiser5", "kaiser7", "bartlett")   # leak a bin-centred tone across the band: no THD+N through them
LEAKY_BETWEEN = ("rect", "hamming")                     # leak a tone between bins too far to be taken off: read through Hann
HARMONICS_LISTED = 20              # the harmonics table goes this far (as far as 0.45 x the rate allows)


def harmonic_phase(x: np.ndarray, f0: float, h: int, fs: int) -> Optional[float]:
    """Harmonic h's phase against the fundamental's, in degrees, as sines: with the fundamental sin(wt), the harmonic
    is sin(h wt + phase). 0: both cross zero going up together."""
    a, b = dft_at(x, f0, fs), dft_at(x, h * f0, fs)
    if abs(a) == 0 or abs(b) == 0:
        return None
    d = math.degrees(np.angle(b)) - h * math.degrees(np.angle(a)) - (h - 1) * 90.0
    return num((d + 180.0) % 360.0 - 180.0, 2)


def harmonic_groups(pairs, lo: int = 2, hi: int = 5, top: Optional[int] = None, group_pairs=None) -> dict:
    """Harmonics summed by kind, in dB against the fundamental, from (order, dBc) pairs: the even ones (asymmetry, as a
    single-ended stage makes), the odd ones (symmetric bending: push-pull, cores, clipping), and orders lo..hi. The even
    and odd sums run over the harmonics THD counts (`top`; or `pairs` already cut to them), so even plus odd is THD; they
    ran to H20 whatever THD counted. The group is its own range, from `group_pairs` (default `pairs`), whatever THD
    counts (with H5 counted, H7 to H11 read nothing while H7 stood at -50 dBc). None where nothing of the kind stands
    above the floor."""
    def total(src, pick, cut):
        p = sum(10 ** (v / 10) for h, v in src if v is not None and math.isfinite(v) and pick(h) and (cut is None or h <= cut))
        return num(10 * math.log10(p), 3) if p > 0 else None
    return {"even": total(pairs, lambda h: h % 2 == 0, top), "odd": total(pairs, lambda h: h % 2 == 1, top),
            "group": total(pairs if group_pairs is None else group_pairs, lambda h: lo <= h <= hi, None)}


def effective_averages(sp: M.Spectrum, starts, segments=None, weights=None) -> M.Spectrum:
    """Live blocks at the Faster hop overlap (87.5 % at 128k), so N of them are not N independent averages: the noise
    statistics (median-to-mean factors, gates, spur thresholds) took them as N and every median floor read about half a
    dB low. The spectrum's averages become what the overlap leaves: measure.effective_averages_of, Welch's count from
    the window's own overlap correlation (the one definition of [design F4/F5 5], which the DAC measurements and
    block_stats use too), rounded; `weights`, an exponential average's, weigh the blocks as they were averaged. The
    overlap and the unrounded figure are kept on the spectrum (sp.overlap, sp.effective) for the result to print, the
    same way where each block is its own capture: overlap nought, the effective number the number averaged."""
    n = len(weights) if weights is not None else int(sp.averages)
    nfft = sp.nfft
    overlapped = n >= 2 and bool(starts) and len(starts) == n
    if overlapped:
        segments = segments_of(starts, segments)        # a run's records, each restarting at the same frames, kept apart
    hop = block_hop(starts, segments, nfft) if overlapped else nfft
    if n >= 2 and overlapped:
        # each pair at its own separation: one median hop over starts with blocks dropped between them counted
        # far-apart blocks as neighbours (measure.effective_averages_at)
        sp.effective = M.effective_averages_at(M._applied(sp.window, nfft)[0], starts, segments, weights)
    elif n >= 2:
        sp.effective = M.effective_averages_of(M._applied(sp.window, nfft)[0], hop, n, weights)
    else:
        sp.effective = float(max(1, n))
    sp.overlap = 1.0 - hop / nfft if hop < nfft else 0.0
    # the gates' count follows the effective count wherever two blocks of a record overlap, whatever the median step
    # (starts 0, h, h + N, h + 2N: a median of a whole block, one pair overlapping, 2.9 averages, not 4)
    near = False
    sp.overlap_range = None
    if overlapped:
        segs = list(segments) if segments is not None and len(segments) == n else [0] * n
        at = sorted(zip(segs, (int(v) for v in starts)))
        near = any(sa == sb and b - a < nfft for (sa, a), (sb, b) in zip(at, at[1:]))
        # the overlaps of the blocks next to each other in a record, where they are not all one: the median step's
        # alone said 0 % for starts 0, h, h + N, h + 2N, "each block its own capture", where one pair overlaps by 87.5 %
        # [design F4/F5 5]
        ovs = [max(0.0, 1.0 - (b - a) / nfft) for (sa, a), (sb, b) in zip(at, at[1:]) if sa == sb]
        if ovs and max(ovs) - min(ovs) > 1e-9:
            sp.overlap_range = (min(ovs), max(ovs))
    if hop < nfft or near:
        sp.averages = max(1, int(round(sp.effective)))
    return sp


def averaging_figures(sp: M.Spectrum, blocks: int) -> dict:
    """The overlap (percent) and the effective number of averages of the power average a result's noise readings were
    taken from, as the result prints them [design F4/F5 5]: wherever blocks overlap (live, Faster), and the same where
    each block is its own capture, overlap 0 % and the number averaged (an exponential average's
    (sum w)^2 / sum w^2)."""
    eff = sp.effective if sp.effective is not None else float(sp.averages)
    rng = getattr(sp, "overlap_range", None)
    return {"overlapPct": num(100.0 * float(sp.overlap or 0.0), 1), "effectiveAverages": num(float(eff), 3),
            "blocksAveraged": int(blocks),
            # blocks not evenly spaced: the least and the most two neighbours overlap by, percent (only then)
            **({"overlapRangePct": [num(100.0 * rng[0], 1), num(100.0 * rng[1], 1)]} if rng else {})}


EXP_KEEP = 4                       # exponential averaging keeps this many time constants of blocks (live mode)


def exp_weights(g: dict, n: int):
    """Weights for the n blocks at hand, oldest first, when the averaging is Exponential: each block back counts
    (1 - 1/N) as much, N the Averages setting. None otherwise (equal weights)."""
    if g.get("avgType") != "Exponential" or n < 2:
        return None
    a = 1.0 / max(2, int(g.get("avg") or 2))
    return (1.0 - a) ** np.arange(n - 1, -1, -1)


def _snr_measured(raw: Raw, c: str, f0: float, fund: float, lo: float, hi: float, win: str, wt: str, meta: dict) -> dict:
    """From a run's extra acquisitions (thd.snr Measured): the noise with the generator off in the band and weighting
    (dBV), the tone over it (SNR), that noise less the measured gain (EIN), and the dynamic range: the tone over the
    THD+N residual read with it DR_DOWN_DB lower. Empty when the run didn't take them."""
    if "n" + c not in raw.arrays:
        return {}
    n = raw.arrays["n" + c].astype(float)
    noise = _band_rms(M.spectrum(n - n.mean(), raw.fs, win), lo, hi, wt)
    out = {"noiseOff": num(noise, 3), "snrMeasured": num(fund - noise, 3) if math.isfinite(noise) else None, "ein": None,
           "dynamicRange": None, "snrRange": meta.get("snr_range")}
    if meta.get("dbv") is not None and meta.get("channels") and c in meta["channels"]:
        out["ein"] = num(noise - (fund - meta["dbv"]), 3)
    if "d" + c in raw.arrays:
        r = M.analyse_tone(raw.arrays["d" + c].astype(float), raw.fs, f0, lo, hi, win, wt)
        if math.isfinite(r.thdn_db) and math.isfinite(r.fundamental_dbv):
            out["dynamicRange"] = num(fund - (r.fundamental_dbv + r.thdn_db), 3)
            # what it is measured from: the tone's own level, which the person chose, not the device's maximum (the
            # handbook's dynamic range is from "the highest amplitude signal which a device can linearly handle")
            out["dynamicRangeRef"] = num(fund, 3)
    return out


def _cycle_peaks(x: np.ndarray, f0: float, fs: int) -> Optional[Tuple[float, float]]:
    """(highest, lowest) of a periodic wave as it is between the samples: each cycle's largest and smallest sample with
    its two neighbours gives a parabola's top, and the median over the cycles is taken (a 1 kHz tone at 48 kHz has its
    samples up to 0.2 % short of the true peak, and differently for the two peaks: read raw, a perfect sine looked
    0.01 dB lopsided). None with under 16 samples to the cycle, or under 8 cycles."""
    per = fs / f0 if f0 else 0.0
    if per >= 16 and len(x) > 60 * per:
        # the inputs' offset settling during the block moves both peaks together: a running mean over ten whole cycles
        # follows it, and is taken off
        span = int(round(10 * per))
        xf = x[:FIT_FRAMES]
        fa, fb, _ = fit_fundamental(xf, f0, fs)                    # (of the wave less its fundamental: ten cycles are never
        w = 2 * np.pi * f0 * np.arange(len(xf)) / fs              #  quite a whole number of samples, and the tone would leak in)
        csum = np.concatenate([[0.0], np.cumsum(xf - fa * np.sin(w) - fb * np.cos(w))])
        slow = (csum[span:] - csum[:-span]) / span
        x = xf[span // 2:span // 2 + len(slow)] - slow
    n_cyc = int((len(x) - 2) / per) if per else 0
    if per < 16 or n_cyc < 8:
        return None
    tops, bottoms = [], []
    for i in range(min(n_cyc, 600)):
        a, b = int(round(i * per)) + 1, int(round((i + 1) * per)) + 1
        seg = x[a:b]
        for arr, pick in ((tops, np.argmax), (bottoms, np.argmin)):
            k = a + int(pick(seg))
            y0, y1, y2 = x[k - 1], x[k], x[k + 1]
            d = y0 - 2 * y1 + y2
            arr.append(float(y1 - (y2 - y0) ** 2 / (8 * d)) if d != 0 else float(y1))
    return float(np.median(tops)), float(np.median(bottoms))


def _between_samples(x: np.ndarray, sign: float) -> float:
    """The waveform's highest point (sign 1) or its lowest point negated (sign -1) between its samples: its largest
    samples of that sign looked between, a sixteenth of a sample apart, with measure.sinc_at, as measure.true_peak does
    for the magnitude. Never under the largest sample."""
    y = sign * x
    top = float(y.max())
    if top <= 0 or len(y) < 4:
        return top
    loc = np.flatnonzero((y[1:-1] >= y[:-2]) & (y[1:-1] >= y[2:]) & (y[1:-1] >= top / math.sqrt(2))) + 1
    if len(y) > 256:
        loc = loc[(loc >= 64) & (loc < len(y) - 64)]          # the interpolator's reach from either end, as true_peak
    if not len(loc):
        return top
    loc = loc[np.argsort(-y[loc])][:32]
    off = np.arange(-M.TRUE_PEAK_UP, M.TRUE_PEAK_UP + 1) / M.TRUE_PEAK_UP
    return max(top, float((sign * M.sinc_at(x, (loc[:, None] + off[None, :]).ravel())).max()))


def _wideband(x: np.ndarray, f0: Optional[float] = None, fs: int = 0) -> dict:
    """The whole signal as a meter sees it, no band and no weighting, DC removed: RMS (dBV), peak (volts: the true peak,
    between the samples, qa403.measure.true_peak; samplePeakV the largest sample), and the crest factor, true peak over
    RMS in dB (3.01 for a sine, more with spikes or noise on top)."""
    x = np.asarray(x, dtype=float)
    # the DC fitted with the fundamental where it is known: the block's mean over a non-whole number of cycles isn't
    # the DC, and taking it off shifted a perfect 20 Hz sine 8.5 mV, the peaks 0.17 dB apart and the crest 0.1 dB high
    x = x - (fit_fundamental(x, f0, fs)[2] if f0 and fs and len(x) >= 8 else (x.mean() if len(x) else 0.0))
    # the RMS over whole cycles of the fundamental where it is known (a part-cycle left over moved a sine's RMS by up to
    # 0.04 dB in a 32k block at 20 Hz), else over the block
    whole = int(round(math.floor(len(x) * f0 / fs) * fs / f0)) if f0 and fs and len(x) * f0 / fs >= 1 else len(x)
    xr = x[:whole] if whole >= 8 else x
    rms = float(np.sqrt(np.mean(xr ** 2))) if len(xr) else 0.0
    sample = float(np.max(np.abs(x))) if len(x) else 0.0
    peak = M.true_peak(x)[0] if len(x) else 0.0
    pos, neg = (float(x.max()), float(x.min())) if len(x) else (0.0, 0.0)
    between = _cycle_peaks(x, f0, fs) if f0 and fs else None
    if between is not None:
        pos, neg = between
    elif len(x) >= 8:
        # too few samples a cycle for the parabola (over fs/16): each half's peak between the samples, as the true
        # peak is read (a 12 kHz sine whose samples straddle its crests read +-0.707 V for a 1 V peak)
        pos, neg = _between_samples(x, 1.0), -_between_samples(x, -1.0)
    return {"rmsWide": num(M.dbv(rms), 3) if rms > 0 else None, "peakV": num(peak, 6), "samplePeakV": num(sample, 6),
            "crest": num(20 * math.log10(peak / rms), 3) if rms > 0 and peak > 0 else None,
            # the two peaks apart: a stage that clips or bends one half first (single-ended, a tired valve) reads unequal
            "peakPos": num(pos, 6), "peakNeg": num(neg, 6),
            "asym": num(20 * math.log10(pos / -neg), 3) if pos > 0 and neg < 0 else None}


POLARITY_WITHIN_DEG = 45.0       # the tone's phase this near 0 or 180 degrees says which way up the output is
TRANSFER_BINS = 81


def polarity_of(phase_deg: Optional[float]) -> Optional[str]:
    """The output's polarity from the tone's phase against the generator (the analyzer's own delay removed): "same"
    (not inverted), "inverted", or "unclear" where the phase is too far from both to say from one tone."""
    if phase_deg is None or not math.isfinite(phase_deg):
        return None
    p = abs((float(phase_deg) + 180.0) % 360.0 - 180.0)
    return "same" if p <= POLARITY_WITHIN_DEG else "inverted" if p >= 180.0 - POLARITY_WITHIN_DEG else "unclear"


def transfer_graph(xs: Dict[str, np.ndarray], f0: float, fs: int) -> Optional[dict]:
    """The transfer curve's bend: each input's departure from its own fitted fundamental, against where in the swing
    the fundamental is, as percent of its peak. A straight transfer gives a flat line at zero; compression at the peaks
    bends the ends inward, a kink at the middle is crossover; the going-up and coming-down halves are kept apart, and a
    gap between them is distortion that depends on direction or on time (phase-shifted harmonics, a slow bias shift).
    {"x": percent of the peak, -100 to 100, c: {"up": [...], "down": [...], "peak": volts}}."""
    out, edges = {}, np.linspace(-1.0, 1.0, TRANSFER_BINS + 1)
    for c, x in xs.items():
        x = np.asarray(x[:FIT_FRAMES], dtype=float)
        a, b, dc = fit_fundamental(x, f0, fs)
        amp = math.hypot(a, b)
        if amp <= 0:
            continue
        w = 2 * np.pi * f0 * np.arange(len(x)) / fs
        ideal = a * np.sin(w) + b * np.cos(w)
        rising = (a * np.cos(w) - b * np.sin(w)) > 0
        resid = x - dc - ideal
        # What moves slowly is not the transfer curve: the inputs' offset settling after a relay (millivolts over a
        # second on this analyzer, a thousand times a good device's bend), hum, drift. A running mean over ten whole
        # cycles follows it and leaves the harmonics alone (they average to nothing over whole cycles); it is taken off.
        span = int(round(10 * fs / f0))
        if 4 <= span < len(x) // 4:
            csum = np.concatenate([[0.0], np.cumsum(resid)])
            slow = (csum[span:] - csum[:-span]) / span
            lead = span // 2
            x_keep = slice(lead, lead + len(slow))
            resid, ideal, rising = resid[x_keep] - slow, ideal[x_keep], rising[x_keep]
        resid = resid / amp * 100.0
        idx = np.clip(np.digitize(ideal / amp, edges) - 1, 0, TRANSFER_BINS - 1)
        halves = {}
        for name, sel in (("up", rising), ("down", ~rising)):
            sm = np.bincount(idx[sel], weights=resid[sel], minlength=TRANSFER_BINS)
            n = np.bincount(idx[sel], minlength=TRANSFER_BINS)
            halves[name] = [None if k == 0 else round(float(v / k), 5) for v, k in zip(sm, n)]
        out[c] = dict(halves, peak=num(amp, 6))
    if not out:
        return None
    out["x"] = [round(float(50.0 * (edges[i] + edges[i + 1])), 3) for i in range(TRANSFER_BINS)]
    return out


# What a channel the generator didn't play into has no figure of: its gain, distortion, SNR, SINAD and the harmonics (and
# for a response its gain, flatness, phase, delays and corners) would be noise and crosstalk over a stimulus it never
# had. They read None (a dash, 'not playing') on every page and in every export; its plain levels (level, wideband RMS,
# peaks, noise alone, its density, DC, spurs) stand, because they are so.
TONE_RELATIVE = ("gain", "thd", "thdn", "snr", "sinad", "enob", "thdFloor", "thdBound", "thdEven", "thdOdd", "thdGroup", "thdnLevel", "thdLevel",
                 "phase", "polarity", "made", "fundamental", "volts", "watts", "snrMeasured", "ein", "dynamicRange", "dynamicRangeRef",
                 "leakageDbc")
FR_RELATIVE = ("gain1k", "gainRef", "flatMin", "flatMax", "flatSpan", "phase20", "phase20k", "gd20us", "pd20kUs", "corners",
               "fittedDelayFrames", "extraDelayUs", "cohMean", "cohMin", "cohMinAt")


def blank_unplayed(chans: dict, played: str, fr: bool = False) -> None:
    """Sets the tone-relative readings of each channel not in `played` to None, in place (see TONE_RELATIVE). fr: the
    response's readings instead (FR_RELATIVE, and the marks' gain and phase), 'playing' kept False. A caller that reads
    the right input as the reference passes it in `played`."""
    for c in "LR":
        ch = chans.get(c)
        if c in (played or "LR") or not ch:
            continue
        if fr:
            for k in FR_RELATIVE:
                if k in ch:
                    ch[k] = None
            ch["at"] = [dict(a, gain=None, abs=None, phase=None) for a in ch.get("at") or []]
            ch["playing"] = False
            continue
        for k in TONE_RELATIVE:
            if k in ch:
                ch[k] = None
        ch["harmonics"] = []
        ch["leakageOver"] = False
        ch["playing"] = False
        exact_agree({c: ch})                           # (N5) nothing graded that the channel's readings withhold
        # the leakage message on the readings that stand: the density, not THD+N or a harmonic [design F4/F5 4]
        if "leakLimited" in ch:
            ch["leakLimited"] = leak_kept(ch["leakLimited"], lambda k: k != "thdn" and not k.startswith("H"))


def analyse_thd(raw: Raw, s: dict) -> dict:
    g = s["thd"]
    fs, meta = raw.fs, raw.meta
    win = WINDOW_KEYS[g["win"]]
    lo, hi = band_of(g, fs)
    band_has_bins(g, fs, int(raw.arrays["L"].shape[1]))
    if g["fund"] == "Typed" and float(g["fundHz"]) >= fs / 2:
        raise MeasureError(f"The fundamental typed, {W.hz(float(g['fundHz']))}, is above what this run captures "
                           f"(half its {W.hz(fs)} rate): type one below {W.hz(0.95 * fs / 2)}.")
    wt = weighting_of(g, s)
    maxh = {"H5": 5, "H10": 10}.get(g["harm"])
    harm_hi = hi if g["harm"] == "Band" else None      # H5 / H10: as far as the analyzer captures, not just the band
    tone = meta["tone"]
    # synchronous averaging needs the tone periodic in the block: with Round to FFT bin Off it isn't, and the blocks'
    # phases differ, so the tone would partly cancel (power averaging instead, and a check says so)
    sync_asked = g["avgType"] == "Synchronous" and tone and raw.arrays["L"].shape[0] > 1
    sync = sync_asked and not meta.get("exact")
    starts = meta.get("block_starts")
    # the block the scope, peaks, crest, asymmetry, match and phase are read from: the newest in live mode (the oldest
    # lagged the display by up to 85 s with averages), the first in a run
    newest = int(raw.arrays["L"].shape[0]) - 1 if meta.get("live") else 0
    sps, chans = {}, {}
    misfit = {}                                   # per channel: the leakage model missed the bins it was fitted to
    noise_sps = {}                                # per channel: the power average the noise readings were read from
    mains_seen = {}                               # per channel: (the mains as read, the noise spectrum, its reading)
    notch_cq = {}                                 # per channel: the AES17-2020 notch's combined Q (None for the others)
    f0, strongest = None, 0.0
    for c in "LR":
        blocks = raw.arrays[c].astype(float)
        sp = (M.average_spectra(list(blocks), fs, win, "sync" if sync else "power", None if sync else exp_weights(g, len(blocks)), starts)
              if len(blocks) > 1 else M.spectrum(blocks[0], fs, win))
        if not sync:
            # live blocks at the Faster hop overlap (87.5 % at 128k): the harmonic gate and the floors take the Welch
            # count, not N (17 % of absent harmonics read as figures at 128k with 8 averages, for a stated 1 %)
            effective_averages(sp, starts, meta.get("block_segments"), exp_weights(g, len(blocks)) if len(blocks) > 1 else None)
        sps[c] = sp
    # The fundamental: the generator's tone, a typed frequency, or the strongest peak, and that across both inputs (it
    # was the left input's alone: with a signal on the right only, the right was read against the left's noise).
    # By the peak, only a peak that stands clear of the noise is a tone (PEAK_FALSE): the clearest input's strongest; with
    # none, no signal was found and nothing is read against one
    by_peak = g["fund"] == "Strongest peak" or (g["fund"] == "Generator" and not meta.get("f"))
    clear = {c: peak_clear(sps[c], lo, hi) for c in "LR"} if by_peak else {}
    no_signal = bool(clear) and not any(v[0] for v in clear.values())
    quiet = max(clear.items(), key=lambda kv: kv[1][2] if kv[1][2] is not None else -1e9)[1] if no_signal else None
    for c in "LR":
        band_ = (sps[c].f >= lo) & (sps[c].f <= hi)
        peak_c = float(sps[c].amp[band_].max()) if band_.any() else 0.0
        if by_peak and not no_signal and not clear[c][0]:
            continue
        if f0 is None or (by_peak and peak_c > strongest):
            f0, strongest = _fundamental(g, meta, sps[c], lo, hi), peak_c
    # a tone between bins (one the analyzer didn't play, or its own with Round to FFT bin Off), read by resampling it
    # onto a bin (thd.fit): the analyzer's own at the frequency it played, an outside one at the frequency found in
    # the channel that carries it most
    fit = {"how": "Window", "window": g["win"]}
    resampled = False                             # the blocks were put on a bin: the leaky windows' Hann reading follows
    between = (not tone) or bool(meta.get("exact"))
    if between and f0 and not no_signal and g.get("fit", "Resample") == "Resample":
        try:
            if tone and meta.get("f"):
                f_t = float(meta["f"])
            else:
                k0 = int(round(f0 / sps["L"].bin_hz))
                top = max("LR", key=lambda c: float(sps[c].amp[max(k0 - 2, 0):k0 + 3].max()))    # the channel that carries it
                f_t = tone_between_bins(raw.arrays[top][0].astype(float), fs, f0)
            for c in "LR":
                sps[c], fit = resampled_reading(list(raw.arrays[c].astype(float)), fs, f_t, refine=False, window=win,
                                                weights=exp_weights(g, raw.arrays[c].shape[0]))
                effective_averages(sps[c], starts, meta.get("block_segments"), exp_weights(g, raw.arrays[c].shape[0]))
            fit["window"] = g["win"]
            f0 = float(f_t)
            resampled = True
        except ValueError:
            fit = {"how": "Window", "window": g["win"], "why": "too few cycles in the block to resample"}
    if s.get("_columns"):                         # the spectrum's columns alone (a zoom, another axis): nothing read
        return {"graph": {"spectrum": spectrum_graph(sps, fs, s.get("_zoom"), g.get("fscale") == "Linear")}}
    # a typed fundamental with no tone near it: say so, rather than reading noise there as the tone
    typed_missing = g["fund"] == "Typed" and not typed_fundamental(float(g["fundHz"]), sps["L"])[1] and not typed_fundamental(float(g["fundHz"]), sps["R"])[1]
    # a window that leaks a bin-centred tone across the band (its sidelobes never vanish) can't read THD+N, SNR or the
    # noise, and its skirt stands over the harmonics of a low tone (Bartlett read a 20 Hz tone's own skirt as H2 at
    # -61 dBc, for a true -83): every reading but the spectrum is taken through Hann instead, from the same blocks, and
    # the result says so. Rectangle and Hamming do the same to a tone between bins (read by Window): their sidelobes
    # fall too slowly for the leakage to be taken off (THD+N read 46 dB high).
    window_between = between and fit["how"] == "Window"
    leaky = win in LEAKY_FOR_NOISE or (window_between and win in LEAKY_BETWEEN)
    # the costs the result prints (the noise spectrum's window at its length: the blocks', or a resampled tone's),
    # worked out now, before the leakage tables and the noise spectra are made: the first analysis at a length then
    # holds the costs' working arrays and those at different times, not together (kept after, so the result's call
    # below finds them)
    M.window_costs("hann" if leaky else win, sps["L"].nfft)
    # A tone between bins read by Window, found as the strongest peak (or typed): the fundamental handed on is the bin's
    # centre (or a parabola's guess), a fraction of a bin off, and the harmonics' frequencies, the spurs' exclusions and
    # the phases with it (1001.953 Hz for a 1003.7 Hz tone at 8k). The window's shape over the tone's top bins reads
    # the offset (measure.analyse_tone_spectrum's fund_hz): the channel that carries the tone is read first and its
    # refined frequency is the one used from there on. The analyzer's own tone (Round to FFT bin Off) is where it was
    # played.
    # Only a tone that stood clear is refined: a typed fundamental with none near it (typed_missing), or no signal found,
    # has nothing to refine, and the offset read from the noise there moved a typed 1000 Hz to 996.26 Hz.
    refine_f0 = bool(window_between and f0 and not (g["fund"] == "Generator" and meta.get("f"))
                     and not typed_missing and not no_signal)
    k_f0 = int(round(float(f0 or 0.0) / sps["L"].bin_hz))
    order = sorted("LR", key=lambda c: -float(sps[c].amp[max(k_f0 - 2, 0):k_f0 + 3].max())) if refine_f0 else list("LR")
    for c in order:
        sp = sps[c]
        blocks = raw.arrays[c].astype(float)      # this channel's own (they were the right input's for both: the phases, the
        #                                           peaks and the wideband level of the left were read from the right)
        tone_kw = {"notch_width": NOTCH_WIDTHS.get(g.get("notch"), "lobe"), "ref": THD_REFS.get(g.get("thdRef"), "fundamental"),
                   "gated": g.get("thdCount", "Clear harmonics") == "Clear harmonics"}
        # synchronous averaging takes real noise out: everything read from the noise comes from a power average of the
        # same blocks instead (THD+N, SNR, noise level and density, spurs, made-of, out-of-band); the tone, its
        # harmonics and their phases keep the time-averaged spectrum
        # (resampled: the test was fit['how'] == 'Resample', a name resampled_reading never gives, so Kaiser 5 / 7 and
        # Bartlett read the noise from the blocks as they were, the tone between bins: THD+N -116.8 dB for -67.0)
        if leaky and resampled:
            spn = resampled_reading(list(blocks), fs, f0, refine=False, window="hann",
                                    weights=exp_weights(g, len(blocks)))[0]
            effective_averages(spn, starts, meta.get("block_segments"), exp_weights(g, len(blocks)))
            spt = spn
        elif leaky:
            # the noise from Hann's power average weighed as the setting says (an exponential average's weights and
            # effective count: unweighted, the newest block's residual read 6.06 dB low at Averages 4 over 16 blocks);
            # under synchronous averaging, a plain power average beside the time-averaged one
            if len(blocks) > 1 and sync:
                spn = effective_averages(M.average_spectra(list(blocks), fs, "hann", "power"), starts, meta.get("block_segments"))
            elif len(blocks) > 1:
                spn = effective_averages(M.average_spectra(list(blocks), fs, "hann", "power", exp_weights(g, len(blocks)), starts),
                                         starts, meta.get("block_segments"), exp_weights(g, len(blocks)))
            else:
                spn = M.spectrum(blocks[0], fs, "hann")
            spt = (M.average_spectra(list(blocks), fs, "hann", "sync", None, starts) if len(blocks) > 1 and sync else spn)
        elif sync:
            spn = effective_averages(M.average_spectra(list(blocks), fs, win, "power"), starts, meta.get("block_segments"))
            spt = sp
        else:
            spn = spt = sp
        # each harmonic gated for the whole measurement (reports2-26): both channels, and as many harmonics as the
        # more of THD's and the table's, so the two agree and noise alone shows one in at most 1 run in 1000
        rh = M.analyse_tone_spectrum(spt, f0, lo, fs / 2 * 0.999, "none", HARMONICS_LISTED, gated=tone_kw["gated"], family=2)
        r = M.analyse_tone_spectrum(spt, f0, lo, hi, wt, maxh, harm_hi, family=2, tried=rh.harmonics_tried, **tone_kw)
        if r.harmonics_tried > rh.harmonics_tried:     # THD over the band sought more (a low tone): the table's gate follows
            rh = M.analyse_tone_spectrum(spt, f0, lo, fs / 2 * 0.999, "none", HARMONICS_LISTED, gated=tone_kw["gated"], family=2,
                                         tried=r.harmonics_tried)
        rn = (M.analyse_tone_spectrum(spn, f0, lo, hi, wt, maxh, harm_hi, family=2, tried=rh.harmonics_tried, **tone_kw)
              if (sync or leaky) else r)
        if refine_f0:
            refine_f0 = False
            if math.isfinite(r.fund_hz) and abs(r.fund_hz - f0) <= spt.bin_hz:
                f0 = float(r.fund_hz)
        fund = r.fundamental_dbv
        misfit[c] = rn.leakage_misfit if rn.leakage_misfit is not None and abs(rn.leakage_misfit) > M.LEAK_MISFIT else None
        # the second-order notch with the band removed beside it, as measure reads it for notchWords [AES17 5.2.8]
        notch_cq[c] = M.aes17_combined_q(rn.notch_centre_hz, rn.notch_hz, rn.notch_q) if rn.notch_q else None
        floors = dict(rh.harmonic_floors_dbc)
        x0 = M.aligned_mean(blocks, starts) if sync else blocks[newest]
        harm = [{"n": h, "hz": num(h * f0, 3), "dbc": num(v, 2), "dbv": num(rh.fundamental_dbv + v, 2),
                 "floorDbc": num(floors.get(h), 1),
                 "phase": harmonic_phase(x0, f0, h, fs) if v is not None and math.isfinite(v) else None}
                for h, v in rh.harmonics_dbc]
        # even and odd over exactly the harmonics THD counts (r's: to H5 or H10, or to the band's top under Band, where
        # rh's ran to H20 and half the rate and the two no longer added up to THD); the group over the listed ones
        hg = harmonic_groups(r.harmonics_dbc, int(g.get("hFrom", 2)), int(g.get("hTo", 5)), None, rh.harmonics_dbc)
        # the highest harmonic THD counted (0 where none could be read), so the window states the engine's own count;
        # and what it counted above the table's last row (under Band a low tone's THD runs far past H20), summed
        thd_top = int(r.harmonics_dbc[-1][0]) if r.harmonics_dbc and not r.harmonics_unread else 0
        above = [10 ** (v / 10) for h, v in r.harmonics_dbc if h > HARMONICS_LISTED and v is not None and math.isfinite(v)]
        thd_above = num(10 * math.log10(sum(above)), 2) if thd_top > HARMONICS_LISTED and above and sum(above) > 0 else None
        ph = None
        # a phase (and so a polarity) only where the generator played into this channel: an input with no tone of its
        # own read its noise's phase at the tone, normal one run and inverted the next
        if tone and meta.get("f") and c in (meta.get("channels") or "LR") and abs(f0 - meta["f"]) < fs / len(blocks[0]):
            ph = phase_against_generator(blocks[newest], meta["f"], fs, meta["block_starts"][newest], loop_delay(raw),
                                         meta.get("phase0", 0.0))
        volts, watts = output_power(r.level_dbv, float(meta.get("load_ohms") or 0.0))
        # the generator didn't play into this input: it holds crosstalk and noise (its own level, THD and noise stay),
        # and has no gain, output voltage or power to give (a -150 dB 'gain' was read off its floor)
        silent = tone and c not in (meta.get("channels") or "LR")
        if silent:
            volts = watts = None
        # the mains as the signal shows it (None where no multiple stands clear), the multiples named at it
        mains_seen[c] = (measured_mains(spn, float(s["noise"]["mains"]), f0), spn, rn)
        mains_c = mains_seen[c][0] or float(s["noise"]["mains"])
        d_bins = density_bins(spn, mains_c, f0)            # the density's bins, read again by the leakage message below
        sp_list = spurs(spn, f0, mains_c)
        chans[c] = {"spurs": sp_list, "made": thdn_made_of(spn, rn, f0, float(s["noise"]["mains"]), lo, hi, wt), "level": num(r.level_dbv), "fundamental": num(fund), "thd": num(r.thd_db, 3), "thdn": num(rn.thdn_db, 3),
                    "thdFloor": num(r.thd_floor_db, 2),       # the harmonics' floors summed: the noise THD is read against
                    "thdBound": num(r.thd_bound_db, 2),       # the most the harmonics could hold unseen: THD is under this when none stands clear
                    "snr": num(rn.snr_db, 3), "peakHz": num(r.freq_hz, 3), "harmonics": harm, "phase": num(ph, 4),
                    "polarity": polarity_of(ph), "oob": out_of_band(spn, hi, f0, mains_c),
                    # SINAD: the tone against everything else, THD+N upside down; ENOB: the bits an ideal converter
                    # with that SINAD would have, (SINAD - 1.76) / 6.02
                    "sinad": num(-rn.thdn_db, 3), "enob": num((-rn.thdn_db - 1.76) / 6.02, 3),
                    # (0.52.0, G3) the figures a limit grades, as measured: the ones above are rounded to the thousandth
                    # for the cards and the record, and −79.9996 dB, rounded to −80.000, passed at most −80 dB
                    "exact": {k: x for k, x in (("thd", exact(r.thd_db)), ("thdn", exact(rn.thdn_db)), ("snr", exact(rn.snr_db)),
                                                ("sinad", exact(-rn.thdn_db) if rn.thdn_db is not None else None),
                                                ("enob", exact((-rn.thdn_db - 1.76) / 6.02) if rn.thdn_db is not None else None),
                                                # (N6) THD under a bound: the bound graded as worked out, never its rounding
                                                # ("< −79.996" rounded to "< −80.00" settled −80 dB both ways)
                                                ("thdBound", exact(r.thd_bound_db)))
                              if x is not None},
                    "leakageDbc": num(rn.leakage_dbc, 2),
                    "leakageOver": bool(rn.leakage_over),           # THD+N or SNR read nothing: the leakage stood over what it left
                    "notchHz": num(rn.notch_hz, 3),                 # the half-width of the notch THD+N and SNR were read with
                    # its Q (the AES17-2020 second-order notch's; None for the others) and its shape in words, printed
                    # with every THD+N and SNR [design Decision 8; AES17 5.2.8]
                    "notchQ": num(rn.notch_q, 3), "notchWords": rn.notch_words,
                    "harmonicsUnread": bool(r.harmonics_unread),    # the tone too few bins up for any harmonic to be read, or harmonicsBeside
                    # a harmonic beside the tone's skirt can't be told from it (its cross term with the skirt, the model's
                    # error or the skirt's beat with the noise could be too much of it): THD (harmonicsUnread) and/or SNR read nothing
                    "harmonicsBeside": bool(r.harmonics_beside or rn.harmonics_beside),
                    "spreadHz": num(r.spread_hz, 3),                # the tone wandered within the block over ±this (None: within the lobe)
                    "spreadOver": bool(rn.spread_over),             # leakageOver because a spread tone's skirt stood over the noise past the notch's furthest reach
                    "spreadCrowded": bool(r.spread_crowded),        # harmonicsUnread because that spread's harmonics reach halfway to each other
                    "spreadByHarmonics": bool(r.spread_harmonics),  # the spread told by the harmonics, the fundamental within its lobe
                    "thdTop": thd_top,                              # THD counts H2 to this (0: none)
                    "thdAboveListed": thd_above,                    # dBc: what THD counted above H20 together (None: none clear, or none counted)
                    "noiseWindow": "Hann" if leaky else g["win"],
                    # the residuals as levels (dBV): distortion plus noise, distortion alone, noise alone; the noise's
                    # density with the tone on (medians, so the tone and its harmonics don't count)
                    # (the residuals' own powers: fund + THD+N was the residual only with THD+N against the
                    # fundamental, 0.33 dB low near clipping against the whole signal)
                    "thdnLevel": num(rn.residual_dbv, 3),
                    "thdLevel": num(r.distortion_dbv, 3),
                    "noiseLevel": num(rn.noise_dbv, 3),
                    "density": noise_density(spn, float(g.get("extGain") or 0.0), mains_c, f0, bins=d_bins),
                    "thdEven": hg["even"], "thdOdd": hg["odd"], "thdGroup": hg["group"],
                    **_snr_measured(raw, c, f0, fund, lo, hi, win, wt, meta),
                    # (an outside tone's frequency too, where resampling found it to a ten-millionth of a hertz)
                    **_wideband(blocks[newest], f0 if (tone or meta.get("f") or fit.get("how") == "Resampled") else None, fs),
                    "gain": num(fund - meta["dbv"], 4) if tone and not silent and meta.get("dbv") is not None else None,
                    "volts": volts, "watts": watts}
        noise_sps[c] = spn
        # the leakage message [design F4/F5 4]: the harmonics, THD+N and the noise density, each against the tone's
        # leakage at its fitted frequency through the window it was read through, at that spectrum's length; with the
        # tone's fitted phase where one block was read as it was (an average's blocks each hold their own phase: the
        # most the tone and its image can leak together). A flag: every reading stays as read
        f_fit = float(r.fund_hz) if r.fund_hz is not None and math.isfinite(r.fund_hz) else float(f0 or 0.0)
        p_tone = 10 ** (fund / 10) if fund is not None and math.isfinite(fund) else 0.0
        ph_t = tone_phase(blocks[0], f_fit, fs) if len(blocks) == 1 and not resampled and f_fit > 0 else None
        # the largest tone in the capture, which may be a louder line than the fundamental selected: its leakage is the
        # one tested, the harmonics staying where the fundamental puts them [design F4/F5 4]
        f_lt, p_lt, ph_lt = f_fit, p_tone, ph_t
        # (looked for outside the fundamental's own lobe or spread, not THD+N's notch, which can hold a stronger line)
        big = largest_tone(spn, f_fit, p_tone, float(rn.spread_hz or 0.0))
        if big is not None:
            f_lt, p_lt = big
            ph_lt = tone_phase(blocks[0], f_lt, fs) if len(blocks) == 1 and not resampled else None
        reads = {}
        if rn.thdn_db is not None and math.isfinite(rn.thdn_db) and rn.notch_hz is not None:
            at_ = float(rn.notch_centre_hz) if math.isfinite(rn.notch_centre_hz) else f_fit     # the bins THD+N read
            # outside the whole span the residual leaves out, ends included (the one-octave notch reaches f x sqrt(2)
            # above the tone, past its lower half-width)
            span = rn.notch_span_hz or (at_ - rn.notch_hz, at_ + rn.notch_hz)
            out_b = np.flatnonzero((spn.f >= lo) & (spn.f <= hi) & ((spn.f < span[0]) | (spn.f > span[1])) & (spn.f > 0))
            # each bin through the gain THD+N reads it with: the weighting, and the AES17-2020 notch's response
            # [AES17 5.2.8, 6.3.1; design Decision 8]
            g_b = M.weighting_gain(wt, spn.f[out_b])
            if rn.notch_q:
                g_b = g_b * M.aes17_notch_gain(spn.f[out_b], at_, rn.notch_q)
            reads["thdn"] = (out_b, floor_per_bin(spn, out_b), g_b)
        for key, m in d_bins.items():
            if ((chans[c].get("density") or {}).get("at") or {}).get(key) is not None:
                b_ = np.flatnonzero(m)
                reads["density:" + key] = (b_, floor_per_bin(spn, b_))
        flags = leak_limited(spn, f_lt, p_lt, reads, ph_lt)
        # each harmonic: the bins it was summed over (its lobe, or wider for a spread tone) and the clean floor read
        # beside it, a bin (not floorDbc over the lobe: that holds the leakage model's error, a share of the very leak
        # it would be tested against, and a spread tone's wider sum)
        h_at, h_reads = {h: (kh, hw, fl) for h, kh, hw, fl in rh.harmonic_reads}, {}
        for hd in harm:
            if hd.get("dbc") is None or hd["n"] not in h_at:
                continue
            kh, hw, fl = h_at[hd["n"]]
            if kh < 1 or kh + hw >= len(spt.f):
                continue
            h_reads[f"H{hd['n']}"] = (np.arange(max(kh - hw, 1), kh + hw + 1), fl)
        h_flags = leak_limited(spt, f_lt, p_lt, h_reads, ph_lt)
        for hd in harm:
            hd["leakLimited"] = f"H{hd['n']}" in h_flags
        chans[c]["leakLimited"] = leak_summary(spn, f_lt, {**flags, **h_flags})
    if no_signal:
        # nothing stood clear of the noise: every reading against a tone is a dash; the levels, noise and spurs stay
        for c in "LR":
            for k in TONE_RELATIVE:
                if k in chans[c]:
                    chans[c][k] = None
            chans[c].update(harmonics=[], leakageOver=False, harmonicsUnread=False, noSignal=True, leakLimited=None,
                            # the spurs as found with no tone (none left out as its harmonics, none against it in dBc)
                            spurs=spurs(mains_seen[c][1], None, mains_seen[c][0] or float(s["noise"]["mains"])))
    # (N5) a figure withheld above (no signal found) or as read (THD+N or SNR that read nothing) has no `exact` either
    exact_agree(chans)
    xl, xr = dft_at(raw.arrays["L"][newest].astype(float), f0, fs), dft_at(raw.arrays["R"][newest].astype(float), f0, fs)
    # R against L: only where both channels carry the signal (with the generator on one channel the other input holds noise)
    match = ({"db": num(20 * math.log10(abs(xr) / abs(xl)) if abs(xl) > 0 and abs(xr) > 0 else None, 4),
              "deg": num(math.degrees(np.angle(xr / xl)) if abs(xl) > 0 else None, 4)}
             if (meta.get("channels") or "LR") == "LR" else None)
    xtalk = None
    if "xLL" in raw.arrays:
        # the listening input's tone as the Crosstalk page reads it: its lobe less the noise beside it, counted only
        # where it stands the Crosstalk page's gate over that noise (xtalk.need, for the two readings: noise alone
        # counts one in at most a thousand measurements; a ratio of single bins printed the noise bin as crosstalk when
        # nothing leaked), the bound widened for the floor's own scatter, a reading near the floor to whole dB
        def ratio(drv, other):
            x = raw.arrays["x" + drv + other]
            pd, _ = _tone_power(raw.arrays["x" + drv + drv].astype(float), f0, fs)
            pv, nv = _tone_power(x.astype(float), f0, fs)
            if pd <= 0:
                return None, None, None
            n = x.shape[-1]
            need = _xtalk.need(f0, fs, n, 2)
            floor = num(10 * math.log10(nv * (1.0 + need) * _xtalk.allowance(f0, fs, n) / pd), 1) if nv > 0 else None
            seen = pv > need * nv and pv > 0
            return (num(10 * math.log10(pv / pd), 2) if seen else None), floor, (_xtalk.places(pv, nv) if seen else None)
        lr, lr_f, lr_p = ratio("L", "R")
        rl, rl_f, rl_p = ratio("R", "L")
        # dpLR, dpRL: the places each reading is printed to (whole dB under xtalk.PRECISE_DB over its floor)
        xtalk = {"LR": lr, "RL": rl, "floorLR": lr_f, "floorRL": rl_f, "dpLR": lr_p, "dpRL": rl_p}
    # each played input's own gain against the generator: one line where they agree, else one each, never a mean of two
    # that differ (20 dB and 0 dB read "+10.00 dB", which neither channel has)
    gains = {c: chans[c]["gain"] for c in meta.get("channels") or "" if chans[c]["gain"] is not None}
    # an input whose tone stands no more than 10 dB over its noise (run_flags' test) heard nothing: its 'gain' is its noise against
    # the generator, said as such, never as the device's gain
    unheard = {c: v for c, v in gains.items() if chans[c].get("fundamental") is not None and isinstance(chans[c].get("noiseLevel"), (int, float))
               and chans[c]["fundamental"] <= chans[c]["noiseLevel"] + HEARD_TONE_CLEAR_DB}
    checks = loopback_checks(s, gains, None, fs, round(float(f0), 1) if gains and f0 else None, unheard)
    if meta.get("overloaded"):
        checks.append({"level": "bad", "id": "thd.clipped", "outcome": "failed", "reason": "clipped", "affects": ["level", "thd", "thdn", "snr", "sinad", "gain", "harmonics"], "text": "The input clipped: choose a higher input range."})
    elif meta.get("reranged"):
        checks.append({"level": "ok", "id": "thd.clipped_retaken", "outcome": "noted", "reason": "retaken", "affects": [], "text": f"A peak the first look missed clipped the input; the reading was taken again "
                                              f"{meta['reranged']} range{'s' if meta['reranged'] > 1 else ''} up, on +{meta['input_range']} dBV."})
    if tone:
        # the band THD+N's notch removes outright: for the AES17-2020 notch the lobe and a bin, past which hum is
        # weighted by its response, not removed (hum_checks' q)
        kind_ = NOTCH_WIDTHS.get(g.get("notch"), "lobe")
        checks += hum_checks(meta.get("f"), float(s["noise"]["mains"]), notch_hz(fs, int(raw.arrays["L"].shape[1]), "hann" if leaky else win, kind_),
                             2.0 * fs / raw.arrays["L"].shape[1], 0.45 * fs, M.AES17_NOTCH_Q if kind_ == "aes17" else None)
    checks += other_mains_check(chans, mains_seen, float(s["noise"]["mains"]), f0, lo, hi, wt, raw.meta)
    checks += band_checks(g, fs)
    checks += out_of_band_checks(chans)
    # the generator played into one channel: the other input holds crosstalk and noise, no gain, distortion or SNR
    shown = (meta.get("channels") or "LR") if tone else "LR"
    if shown != "LR":
        blank_unplayed(chans, shown)
    chans = {c: chans[c] for c in "LR"}
    nominal_notch = notch_hz(fs, int(raw.arrays["L"].shape[1]), "hann" if leaky else win, NOTCH_WIDTHS.get(g.get("notch"), "lobe"))   # the stated notch, ±10 Hz or the lobe
    # each channel's stated notch at the bins of the spectrum THD+N was read on: a tone read by Resample is on N <= n - 256
    # frames at its own rate, whose lobe and a bin are up to 1.9 % wider than the blocks', and the AES17-2020 notch
    # (no 10 Hz floor) was said to be widened for a leaking tone where nothing leaked (the program's own rule)
    nominal_c = {c: notch_hz(noise_sps[c].bin_hz * noise_sps[c].nfft, noise_sps[c].nfft, "hann" if leaky else win,
                             NOTCH_WIDTHS.get(g.get("notch"), "lobe")) if c in noise_sps else nominal_notch for c in "LR"}
    nominal_notch = max(nominal_c.values())
    # compared as kept: notchHz is kept to 0.001 Hz, and at 1,048,576 points through Rectangle the lobe and a bin, 0.0916 Hz,
    # kept as 0.092 stood more than 0.1 % over the unrounded one with nothing leaking; the readings' row compares the two
    # as kept too (the program's own rule)
    nominal_kept = {c: num(v, 3) for c, v in nominal_c.items()}
    over = [c for c in "LR" if c in chans and chans[c].get("thd") is not None and chans[c].get("thdn") is not None
            and chans[c]["thd"] > chans[c]["thdn"] + 0.2]
    # (said only where a harmonic counted does lie above the band: a 31 Hz tone's H10 is at 313 Hz, and the check said
    # they fell "as far as 21.6 kHz")
    reach = min((maxh or 0) * float(f0 or 0.0), 0.45 * fs)
    # the checks from here on that hold only of one steady tone read (its harmonics, leakage, notch, spread, or none
    # found) are marked "about": "tone", so a reading of a signal with no one tone (the generator's noise, two tones, a
    # burst) leaves them out by what they are about, not by their words
    if over and harm_hi is None and reach > hi:
        checks.append({"level": "ok", "id": "thd.thd_over_thdn", "outcome": "noted", "affects": ["thd"], "about": "tone", "text": f"THD reads above THD+N: it counts harmonics to {g['harm']} wherever they fall, as far as "
                                              f"{reach / 1000:.3g} kHz, and some lie above the band THD+N stops at ({hi / 1000:g} kHz). "
                                              "Maximum harmonic order: All in band keeps both to the band."})
    if leaky:
        how = ("leaks a tone across the whole band even on a bin (its sidelobes never vanish)" if win in LEAKY_FOR_NOISE else
               "leaks a tone between bins across the whole band, too far over the noise to be taken off")
        checks.append({"level": "ok", "id": "thd.window_chosen", "outcome": "noted", "affects": ["thd", "thdn", "snr"], "about": "tone", "text": f"{g['win']} {how}, so THD, the harmonics, THD+N, SNR and the noise readings were "
                                              "taken through Hann from the same blocks; the spectrum keeps the window chosen."})
    # the leakage against both residuals it was taken from: THD+N's, and the SNR's noise (THD+N less the harmonics);
    # where it stood too far over what it left for the window's model to be trusted, those read nothing (measure.leak_trust)
    def _near(ch):
        lk_, res = ch.get("leakageDbc"), [v for v in (ch.get("thdn"), -ch["snr"] if ch.get("snr") is not None else None) if v is not None]
        return lk_ is not None and bool(res) and lk_ > min(res) - 10
    lk = [chans[c]["leakageDbc"] for c in "LR" if _near(chans[c])]
    over = [c for c in "LR" if chans[c].get("leakageOver") and not chans[c].get("spreadOver")]
    skirt = [c for c in "LR" if chans[c].get("spreadOver")]
    if skirt:
        # a wandering tone's skirt through a window whose sidelobes fall slowly: no notch holds it (said with its spread)
        whose = "" if len(skirt) == 2 else f" on the {'left' if skirt[0] == 'L' else 'right'} input"
        gone = "THD+N and SNR" if any(chans[c].get("thdn") is None for c in skirt) else "SNR"
        win_n = chans[skirt[0]].get("noiseWindow") or g["win"]
        checks.append({"level": "warn", "id": "thd.skirt_past_notch", "outcome": "cannot tell", "reason": "skirt-past-notch", "affects": ["thdn"], "about": "tone", "text": f"The tone wanders within the block, and its skirt through {win_n} past THD+N's notch is more "
                                                f"than a tenth of what {gone} would read{whose}: no notch holds it, so {gone} read nothing there. "
                                                + ("A smaller FFT may read them." if win_n in ("Hann", "Blackman-Harris") else
                                                   "A window whose sidelobes fall faster (Hann, Blackman-Harris) or a smaller FFT may read them.")})
    # what puts a tone between bins onto one, as this run was made: the analyzer's own tone rounded to the FFT, an
    # outside one resampled (Read the tone by is offered only when listening, and not where resampling just failed)
    onto_bin = ["Round to FFT bin On"] if tone else ([] if fit.get("why") else ["Resample to FFT bin On"])
    # THD+N's notch widened past the stated one, where the tone's leakage stands ten times over the noise (the band left
    # out of THD+N and SNR is named with them: a 1000.3 Hz tone at 0 dBV, read by Window through Hann at 32k, had its
    # ±60 Hz sidebands at -60 dBc inside a ±189 Hz notch, and THD+N read -117 dB for a true -57.0)
    widened = {c: chans[c]["notchHz"] for c in shown if tone_kw["notch_width"] in WIDENS and chans[c].get("notchHz") is not None
               and chans[c]["notchHz"] > nominal_kept[c] * 1.001 and (chans[c].get("thdn") is not None or chans[c].get("snr") is not None)
               and not chans[c].get("spreadHz")}                  # a spread tone's notch is said with its spread, below
    if widened:
        side = {"L": "left", "R": "right"}
        if len(widened) == len(shown) and len(set(f"{v:.3g}" for v in widened.values())) == 1:
            out_to = f"±{max(widened.values()):.3g} Hz"
        else:
            out_to = " and ".join(f"±{widened[c]:.3g} Hz on the {side[c]} input" for c in "LR" if c in widened)
        n_pts = int(raw.arrays["L"].shape[1])
        if window_between:
            what = f"Through {'Hann' if leaky else g['win']} the tone between bins leaks ten times over the noise out to {out_to}"
            keep = f" {' or '.join(onto_bin)} keeps it at ±{notch_hz(fs, n_pts, win, tone_kw['notch_width']):.3g} Hz." if onto_bin else ""
        else:
            what = f"Through {g['win']} the tone leaks ten times over the noise out to {out_to}, even on a bin (its sidelobes never vanish)"
            # Hann's lobe and a bin on the spectrum THD+N would be read on: a resampled tone's, at its own rate and length
            # (the blocks' gave ±4.39 Hz at 32768 points for a Hann reading's ±4.43), as nominal_c takes it
            hann_keeps = (nominal_notch if leaky else
                          max(notch_hz(noise_sps[c].bin_hz * noise_sps[c].nfft, noise_sps[c].nfft, "hann", tone_kw["notch_width"])
                              for c in noise_sps) if resampled and noise_sps else
                          notch_hz(fs, n_pts, "hann", tone_kw["notch_width"]))
            keep = f" Hann keeps it at ±{hann_keeps:.3g} Hz."
        checks.append({"level": "ok", "id": "thd.notch_widened", "outcome": "noted", "affects": ["thdn"], "about": "tone", "text": f"{what}, so THD+N's notch was widened to there: anything within it (sidebands, hum "
                                              f"beside the tone) isn't in THD+N or SNR.{keep}"})
    # the AES17-2020 notch whose combined Q (the second-order notch with the band removed beside it) is outside 1.2 to
    # 3: the reading departs from the standard's notch [AES17 5.2.8; design Decision 8], said here as in notchWords
    lo_q, hi_q = M.AES17_NOTCH_Q_MIN * (1 - M.AES17_NOTCH_Q_TOL), M.AES17_NOTCH_Q_MAX * (1 + M.AES17_NOTCH_Q_TOL)
    departs = {c: notch_cq[c] for c in shown if notch_cq.get(c) is not None and not lo_q <= notch_cq[c] <= hi_q
               and (chans[c].get("thdn") is not None or chans[c].get("snr") is not None)}
    if departs:
        side = {"L": "left", "R": "right"}
        cqs = {c: f"{v:.3g}" for c, v in departs.items()}
        under = all(v < lo_q for v in departs.values())
        over_q = all(v > hi_q for v in departs.values())
        if len(departs) == len(shown) and len(set(cqs.values())) == 1:
            has = f"has a combined Q of {next(iter(cqs.values()))}"
        else:
            has = "has a combined Q of " + " and ".join(f"{cqs[c]} on the {side[c]} input" for c in "LR" if c in departs)
        limit = (f"under the {M.AES17_NOTCH_Q_MIN:g}" if under else f"over the {M.AES17_NOTCH_Q_MAX:g}" if over_q
                 else f"outside the {M.AES17_NOTCH_Q_MIN:g} to {M.AES17_NOTCH_Q_MAX:g}")
        checks.append({"level": "warn", "id": "thd.notch_departs", "outcome": "noted", "affects": ["thdn"], "about": "tone", "text": f"THD+N's notch, second-order of Q {chans[next(iter(departs))]['notchQ']:g} "
                                                  f"(AES17-2020) with the band round the tone removed beside it, {has}: {limit} AES17-2020 allows (5.2.8), "
                                                  "so THD+N and SNR depart from its notch."
                                                  + (" A larger FFT narrows the lobe." if under else "")})
    if over:
        # what read nothing, per channel where the two differ or only one is over (the left's THD+N read -52 dB while
        # the check said THD+N read nothing, the right's having read nothing); and why: the leakage too far over what
        # it left, or a model that missed the bins it was fitted to. Only what puts the tone on a bin is named: the
        # Equiripple window, named too, read nothing below 32k points, or 37 dB wrong at 4096
        what = {c: "THD+N and SNR" if chans[c]["thdn"] is None else "SNR" for c in over}
        side = {"L": "left", "R": "right"}
        if len(over) == 2 and what["L"] == what["R"]:
            subject = what["L"]
        elif len(over) == 1:
            subject = f"the {side[over[0]]} input's {what[over[0]]}"
        else:
            subject = f"the left input's {what['L']}, and the right's {what['R']},"
        missed = [c for c in over if misfit.get(c) is not None]
        if missed and len(missed) == len(over):
            worst = max(abs(misfit[c]) for c in missed)
            why = (f"couldn't be modelled closely enough to be taken off (the model missed the bins it was fitted to by "
                   f"{100 * worst:.0f} %)")
        else:
            why = ("stands too far over what is left of the residual once it is taken off for its model to be trusted"
                   + (" (or its model missed the bins it was fitted to)" if missed else ""))
        checks.append({"level": "warn", "id": "thd.leak_read_nothing", "outcome": "cannot tell", "reason": "leakage", "affects": ["thdn", "snr"], "about": "tone", "text": f"The tone's leakage through {g['win']} {why}, so {subject} read nothing: the reading "
                                                "would be the model's error."
                                                # a tone already on a bin isn't helped by what puts one there: a cosine sum is
                                                + (" Hann or Blackman-Harris leaks none of a tone on a bin." if not window_between
                                                   else f" {' or '.join(onto_bin)} reads them." if onto_bin else "")})
    elif lk:
        # a tone already on a bin leaks only through a window whose sidelobes never vanish (Kaiser): a cosine sum leaks none
        how = ("Hann or Blackman-Harris leaks none of a tone on a bin." if not window_between else
               f"{' or '.join(onto_bin)} keeps the tone on a bin instead." if onto_bin else "")
        checks.append({"level": "warn", "id": "thd.leak_near_floor", "outcome": "cannot tell", "reason": "leakage", "affects": ["thdn"], "about": "tone", "text": f"The tone's leakage through the window reaches {max(lk):.0f} dB in the band, within 10 dB of "
                                                "the residual read: what was taken off it is modelled, and THD+N and SNR are only as good as the "
                                                f"model. {how}".rstrip()})
    spread = [chans[c]["spreadHz"] for c in "LR" if chans[c].get("spreadHz")]
    if spread:
        # a tone that wanders within the block (a record's wow, a tape's flutter) spreads past the window's main lobe
        # once the bins are finer than the wandering: summed wider (measure.analyse_tone_spectrum), and said so
        win_name = chans["L"].get("noiseWindow") or g["win"]
        wide = [chans[c]["notchHz"] for c in "LR" if chans[c].get("spreadHz") and chans[c].get("notchHz") is not None
                and tone_kw["notch_width"] in WIDENS and chans[c]["notchHz"] > nominal_kept[c] * 1.001
                and (chans[c].get("thdn") is not None or chans[c].get("snr") is not None)]
        notch_too = (f" THD+N's notch was widened to ±{max(wide):.3g} Hz with it: anything within it isn't in THD+N or SNR."
                     if wide else "")
        if all(chans[c].get("spreadByHarmonics") for c in "LR" if chans[c].get("spreadHz")):
            # the fundamental within its lobe, its harmonics, spread h times as far, past theirs (at a small FFT)
            checks.append({"level": "warn", "id": "thd.tone_wanders", "outcome": "cannot tell", "reason": "tone-wanders", "affects": ["thd", "thdn"], "about": "tone", "text": f"The tone wanders within the block (wow, drift or modulation): the "
                                                    f"fundamental stays within {win_name}'s main lobe, but its harmonics, each spread h times as "
                                                    "far, reach past theirs, so each was summed past its lobe and its skirt counted as distortion, "
                                                    f"not noise.{notch_too} A smaller FFT keeps them within their lobes."})
        else:
            checks.append({"level": "warn", "id": "thd.tone_wanders", "outcome": "cannot tell", "reason": "tone-wanders", "affects": ["thd", "thdn"], "about": "tone", "text": f"The tone wanders within the block (wow, drift or modulation): it spreads over "
                                                    f"±{max(spread):.3g} Hz, wider than {win_name}'s main lobe, so the fundamental and each "
                                                    f"harmonic were summed over that width (h times it for the h-th).{notch_too} A smaller "
                                                    "FFT keeps it within the lobe."})
    unread = [c for c in "LR" if chans[c].get("harmonicsUnread") and not chans[c].get("spreadCrowded") and not chans[c].get("harmonicsBeside")]
    beside = [c for c in "LR" if chans[c].get("harmonicsBeside")]
    if beside:
        what = "THD and SNR" if any(chans[c].get("harmonicsUnread") for c in beside) else "SNR"
        # a tone on a bin has a skirt too through a window whose sidelobes never vanish (Kaiser, Equiripple): said as
        # that, with the windows that leave none, not as a tone between bins that Round to FFT bin (already On) would cure
        where = ("is between bins and low in the FFT, so its skirt through the window" if window_between else
                 f"is low in the FFT, and {chans[beside[0]].get('noiseWindow') or g['win']} leaves a skirt even on a tone on a bin (its "
                 "sidelobes never vanish), which")
        checks.append({"level": "warn", "id": "thd.harmonics_beside", "outcome": "cannot tell", "reason": "harmonics-unresolved", "affects": ["thd", "harmonics"], "about": "tone", "text": f"The tone ({float(f0):.3g} Hz) {where} stands over the bins of its "
                                                "harmonics: a harmonic there can't be told "
                                                f"from the skirt (the two add by their phases), and {what} can't be read."
                                                + (" Hann or Blackman-Harris reads them." if not window_between
                                                   else f" {' or '.join(onto_bin)} reads them." if onto_bin else "")})
    spread_unread = [c for c in "LR" if chans[c].get("spreadCrowded")]
    if spread_unread:
        checks.append({"level": "warn", "id": "thd.spread_crowded", "outcome": "cannot tell", "reason": "harmonics-unresolved", "affects": ["thd", "harmonics"], "about": "tone", "text": "The tone spreads so far that its harmonics, each spread h times as far, reach "
                                                "halfway to each other and can't be told apart: THD and SNR can't be read. A smaller "
                                                "FFT reads them."})
    if unread:
        # two causes: H2's lobe overlaps the tone's (THD+N can't be read either: any notch takes part of H2), or the
        # harmonics' lobes fill the bins between them, leaving no floor to read any of them against (THD+N still reads)
        what = "THD, THD+N and SNR" if any(chans[c].get("thdn") is None for c in unread) else "THD and SNR"
        checks.append({"level": "warn", "id": "thd.harmonics_unread", "outcome": "cannot tell", "reason": "harmonics-unresolved", "affects": ["thd", "harmonics"], "about": "tone", "text": f"The tone ({float(f0):.3g} Hz) is so few FFT bins up that its harmonics can't be told apart: "
                                                "its second harmonic's lobe overlaps its own, or its harmonics' lobes fill the bins between "
                                                f"them. {what} can't be read. A larger FFT reads them."})
    release_s = None
    if "rlL" in raw.arrays:
        # the attenuator's release, timed: how long after leaving the +42 dBV range the tone read right on this range
        release_s = {c: num(release_time(raw.arrays["rl" + c], fs, float(meta.get("release_settle_s") or 0.0)), 2) for c in "LR"}
        worst = max((v for v in release_s.values() if v is not None), default=None)
        if worst is None:
            checks.append({"level": "warn", "id": "thd.release_unsettled", "outcome": "cannot tell", "reason": "unsettled", "affects": ["level", "thd", "thdn"], "text": f"After leaving the +42 dBV range the tone hadn't settled to {RELEASE_WITHIN_DB:g} dB within "
                                                    f"{RELEASE_RECORD_S:g} s: this unit's attenuator releases slowly. A longer wait after a range change is safer."})
        else:
            checks.append({"level": "ok", "id": "thd.release_settled", "outcome": "confirmed", "affects": [], "text": f"The attenuator's release: the tone read within {RELEASE_WITHIN_DB:g} dB {worst:.2f} s after leaving the "
                                                  "+42 dBV range (counted from the change)."})
    if no_signal:
        checks.append({"level": "warn", "id": "thd.no_signal", "outcome": "cannot tell", "reason": "no-tone-found", "affects": ["level", "thd", "thdn", "snr", "sinad", "gain", "harmonics"], "about": "tone", "text": "No tone stands clear of the noise in the band: the strongest peak, "
                                                + (f"{W.sig(quiet[2])} dBV" if quiet[2] is not None else "nothing") + f" at {W.hz(quiet[1])}, is within what noise "
                                                "alone reaches, so there is nothing to read THD, THD+N or SNR against."})
    if typed_missing:
        checks.append({"level": "warn", "id": "thd.no_tone_near_typed", "outcome": "cannot tell", "reason": "no-tone-found", "affects": ["level", "thd", "thdn", "snr", "sinad", "gain", "harmonics"], "about": "tone", "text": f"No tone stands clear within 1 % of the typed fundamental ({float(g['fundHz']):g} Hz): the "
                                                "readings there are of noise. Check the frequency, or let the app take the strongest peak."})
    if tone and meta.get("f") and g.get("wave") == "Sine" and g.get("freq") and abs(float(meta["f"]) / float(g["freq"]) - 1.0) > BIN_MOVE_WARN:
        checks.append({"level": "ok", "id": "thd.moved_onto_bin", "outcome": "noted", "affects": [], "text": f"The tone was moved onto an FFT bin: {float(meta['f']):.4g} Hz for the {float(g['freq']):g} Hz asked "
                                               f"({100 * (float(meta['f']) / float(g['freq']) - 1):+.1f} %). A larger FFT, or Round to FFT bin Off, keeps it nearer."})
    if sync_asked and not sync:
        checks.append({"level": "warn", "id": "thd.sync_off_bin", "outcome": "cannot tell", "reason": "off-bin", "affects": ["thdn"], "text": "Synchronous averaging needs the tone on an FFT bin (Round to FFT bin On): with it Off "
                                                "the blocks' phases differ and the tone would partly cancel, so the spectra were power-averaged instead."})
    first = {c: (M.aligned_mean(raw.arrays[c].astype(float), starts) if sync else raw.arrays[c][newest].astype(float)) for c in "LR"}
    exact_agree(chans)                                 # (N5) as the readings stand at the end, whatever withheld them
    return {"meas": "thd", "fs": fs, "tone": {"hz": num(meta["f"], 4), "dbv": meta["dbv"], "channels": meta["channels"]} if tone else None,
            "fundamentalHz": None if no_signal else num(f0, 4), "noSignal": no_signal, "band": [lo, hi], "weighting": g["weight"], "weightingUser": g.get("weightUser") == "On", "weightingUserName": user_curve_name(g, s), "window": g["win"],
            "harmonicGroup": [int(g.get("hFrom", 2)), int(g.get("hTo", 5))],
            "averages": int(raw.arrays["L"].shape[0]),
            # [design F4/F5 5]: the overlap and the effective number of averages of the power average the noise readings
            # take (live blocks at the Faster hop overlap; a run's blocks are each its own capture: 0 %, the number
            # set); [design F4/F5 2]: what the window in use costs at the length in use
            **averaging_figures(noise_sps["L"], int(raw.arrays["L"].shape[0])),
            # the window the readings were read through: Hann where the chosen one leaks too far (noiseWindow), at the
            # length that spectrum has
            "windowCosts": M.window_costs(noise_sps["L"].window, noise_sps["L"].nfft).to_json(),
            "averaging": "Synchronous" if sync else "Exponential" if g.get("avgType") == "Exponential" and raw.arrays["L"].shape[0] > 1 else "Power",
            # exponential averaging in live mode: the time constant in seconds, and how many blocks the average holds (the
            # frame cap may hold fewer than the four time constants it wants, and the newest block then weighs more than 1/N)
            "expTimeConstantS": num(int(g.get("avg") or 1) * (block_hop(meta.get("block_starts"), meta.get("block_segments"), raw.arrays["L"].shape[1]) if meta.get("block_starts") else raw.arrays["L"].shape[1]) / fs, 3)
            if meta.get("live") and g.get("avgType") == "Exponential" else None,
            "expBlocksHeld": int(raw.arrays["L"].shape[0]) if meta.get("live") and g.get("avgType") == "Exponential" else None,
            "noiseAveraging": "Power",                # THD+N, SNR, noise, density, spurs and made-of: never time-averaged
            "extDb": list(meta.get("ext_db") or [0.0, 0.0]),       # the gain before IN L, IN R the readings were divided by
            "inputRange": meta["input_range"], "outputRange": meta["output_range"], "overloaded": meta["overloaded"], "releaseS": release_s,
            "notch": g.get("notch", "±10 Hz (QA40x)"), "notchNominalHz": num(nominal_notch, 3), "thdRef": g.get("thdRef", "Fundamental (IEEE)"), "thdCount": g.get("thdCount", "Clear harmonics"),
            "overloadedBlocks": meta.get("overloaded_blocks"),          # live: how many blocks of the average clipped
            "drive": meta.get("drive"), "loadOhms": meta.get("load_ohms") or None, "fit": fit,
            "channels": chans, "match": match, "crosstalk": xtalk,
            "graph": {"spectrum": spectrum_graph(sps, fs, s.get("_zoom"), g.get("fscale") == "Linear"), "bands": band_graph(sps, fs, int(g.get("rta", 3)), g.get("rtaBase", "Base 10")),
                      "waveform": scope_graph(first, fs, f0 if (tone or meta.get("f")) else None, (meta.get("channels") or "L")[0],
                                              None if g.get("scopeMs", "Auto") == "Auto" else float(g["scopeMs"]), g.get("trig", "Tone"),
                                              float(g.get("trigV", 0.0)), g.get("trigCh", "L")),
                      "transfer": transfer_graph(first, f0, fs) if (tone or meta.get("f")) and f0 else None,
                      "envelope": envelope_graph({c: raw.arrays[c][newest] for c in "LR"}, fs, f0),
                      # short FFTs through the first block; not for live mode's streaming updates, where every block
                      # would carry it (a run kept from live has its own)
                      "spectrogram": None if meta.get("streaming") else block_spectrogram({c: raw.arrays[c][0] for c in "LR"}, fs, win, int(g.get("sgFrame", 2048)))},
            # a clipped input: every figure is the analyzer's clipped input, its gain and level only lower bounds, so the
            # summary (the run list, the film strip, the log, a recipe's step) gives none of them as the device's
            "summary": "The input clipped: no reading of the device's" if meta.get("overloaded") else "No signal found" if no_signal else W.minus("THD+N " + " / ".join(("—" if chans[c]["thdn"] is None else f"{chans[c]['thdn']:.1f}") for c in "LR" if c in shown) + " dB"
                               + (" · gain " + " / ".join(W.fixed(chans[c].get("gain"), 1, signed=True) for c in "LR" if c in shown) + " dB"
                                  if (s.get("session") or {}).get("dut") == "device" and any(chans[c].get("gain") is not None for c in "LR") else "")),
            "checks": checks}


# -- Noise & hum -----------------------------------------------------------------------------------------------------------
def _quiet_range(ctx: Ctx, setting, n: int):
    """Auto: the most sensitive range that doesn't clip with the outputs off."""
    if setting != "Auto":
        _set_range(ctx, int(setting))
        return ctx.qa.record(n)
    for r in (0, 6, 12, 18, 24, 30, 36, 42):
        _set_range(ctx, r)
        rec = ctx.qa.record(n)
        if not rec.overloaded or r == 42:
            return rec
        replaced(rec)
        ctx.check()


def acquire_noise(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g = s["noise"]
    fs = qa.sample_rate
    fft, n_avg = int(g["fft"]), int(g["avg"])
    if fft * n_avg > MAX_FRAMES:
        raise MeasureError(f"averages x FFT size is {fft * n_avg} frames; at most {MAX_FRAMES}")
    floors = {"On": (6, 42), "Every range": tuple(ST.RANGES)}.get(g["floors"], ())
    time_settle = g.get("settleTime") == "Measure" and g["floors"] == "Every range"
    outputs = tuple(P.OUTPUT_RANGES_DBV) if g.get("outputs") == "Every range" else ()
    total = 1 + len(floors) + len(outputs)
    ctx.progress(0, total, "Listening")
    per = max(1, min(n_avg, max(1, (1 << 22) // fft)))
    first = _quiet_range(ctx, g["range"], per * fft)
    blocks_l, blocks_r, over = [], [], first.overloaded
    starts, segments, segment = [], [], 0              # each block's first frame in its record, and which record: a run over
    rec = first                                        # 2^22 frames is several records, with a gap between them
    while True:
        k = len(rec.left) // fft
        for j in range(k):
            if len(blocks_l) < n_avg:
                blocks_l.append(rec.left[j * fft:(j + 1) * fft].astype(np.float32))
                blocks_r.append(rec.right[j * fft:(j + 1) * fft].astype(np.float32))
                starts.append(j * fft)
                segments.append(segment)
        if len(blocks_l) >= n_avg:
            break
        ctx.check()
        rec = qa.record(min(per, n_avg - len(blocks_l)) * fft)
        over = over or rec.overloaded
        segment += 1
    rng = qa.input_range
    arrays = {"L": np.stack(blocks_l), "R": np.stack(blocks_r)}
    meta = {"input_range": rng, "fft": fft, "avg": n_avg, "overloaded": over, "block_starts": starts, "block_segments": segments,
            "in_wiring": wiring(s["path"])["in"], "load_ohms": load_ohms(s)}
    if floors:
        # timing the settling: the whole first SETTLE_RECORD_S after the range change (from the driver's own wait on) is
        # kept, the floor read from its settled end; the inputs drift by millivolts for seconds after a change (D7)
        n_settle = min(1 << 20, 1 << int(math.ceil(math.log2(SETTLE_RECORD_S * fs)))) if time_settle else 32768
        wait0 = getattr(qa, "settle_s", None)
        since = {}                                     # per range: the record's first frame, seconds after the change
        if time_settle and wait0 is not None:
            qa.settle_s = TIMING_WAIT_S                # the record starts almost at the change, or the settling is over before it
        try:
            for k, r in enumerate(floors, 1):
                ctx.check()
                ctx.progress(k, total, (f"Floor on {r:+d} dBV" if r else "Floor on 0 dBV") + (", timing the settling" if time_settle else ""))
                if time_settle and qa.input_range == r:
                    # already on it (the run's own range): no change would precede the record, and the time would count
                    # from a change seconds earlier; a neighbouring range first, so it is timed from a change of its own
                    _set_range(ctx, r + 6 if r + 6 in ST.RANGES else r - 6)
                _set_range(ctx, r)
                with acquiring(again=not time_settle):     # (timed from the change of range just made: over by a second one)
                    f = qa.record(n_settle)
                if time_settle:
                    arrays[f"S{r}L"], arrays[f"S{r}R"] = f.left.astype(np.float32), f.right.astype(np.float32)
                    since[str(r)] = _since_change(f, fs)
                arrays[f"F{r}L"], arrays[f"F{r}R"] = f.left[-32768:].astype(np.float32), f.right[-32768:].astype(np.float32)
        finally:
            if time_settle and wait0 is not None:
                qa.settle_s = wait0
        _set_range(ctx, rng)
        meta["settle_s"] = TIMING_WAIT_S if time_settle else float(getattr(qa, "settle_s", 0.0) or 0.0)
        if since:
            meta["settle_since_s"] = since
    if outputs:
        # the outputs' own noise: silence played on each output range in turn (the generator's noise follows the range),
        # read on the run's input range; against the inputs' floor it says what the generator adds (D2)
        pin = qa.output_pin
        try:
            for k, r in enumerate(outputs, 1 + len(floors)):
                ctx.check()
                ctx.progress(k, total, f"The outputs silent on their {r:+d} dBV range")
                qa.output_pin = r
                o = qa.record(32768)
                arrays[f"O{r}L"], arrays[f"O{r}R"] = o.left.astype(np.float32), o.right.astype(np.float32)
        finally:
            qa.output_pin = pin
        meta["output_ranges"] = list(outputs)
    return Raw("noise", fs, arrays, meta)


def _since_change(rec, fs: int) -> float:
    """Seconds from the last input-range change to a recording's first analysed frame: the driver's measure of the time
    to the stream's start, and the lead-in (the driver's wait alone, TIMING_WAIT_S, where it doesn't say)."""
    since = getattr(rec, "since_change_s", None)
    return float(since if since is not None else TIMING_WAIT_S) + int(getattr(rec, "block_start", 0) or 0) / fs


def unit_settle_s(qa, rng=None) -> Optional[float]:
    """This unit's measured settling after a change to input range `rng` (the one in use by default), as Check the
    analyzer timed it (qa.unit["settle"]); None where it isn't known."""
    unit = getattr(qa, "unit", None) or {}
    r = qa.input_range if rng is None else rng
    v = (unit.get("settle") or {}).get(str(int(r))) if r is not None else None
    return float(v) if v is not None else None


WATCH_WINDOW_S = 0.25              # watching the inputs settle: blocks this long ...
WATCH_DC_V = 50e-6                 # ... settled once two in a row agree in DC within this ...
WATCH_RMS_DB = 1.0                 # ... and in level within this


def wait_settled(ctx: Ctx, min_s: float, cap_s: float, what: str = "The inputs settling") -> dict:
    """Wait for the inputs to stop moving (E2): at least min_s after the last range change, then short blocks until two
    in a row agree in DC (WATCH_DC_V) and level (WATCH_RMS_DB), or cap_s has passed. Returns {waitedS, settled, capped}.
    Fixed waits were one bench's figures: a unit or device that settles slower read wrong, one that settles faster waited."""
    qa = ctx.qa
    t0 = float(getattr(qa, "input_changed_at", 0.0) or 0.0)
    import time as _time
    # timed on the analyzer's clock, as the range change was (a simulated analyzer sped up waits that much less)
    clock = qa.clock if callable(getattr(qa, "clock", None)) else _time.monotonic
    pace = float(getattr(qa, "pace", 1.0) or 1.0) if callable(getattr(qa, "clock", None)) else 1.0
    while True:
        left = t0 + min_s - clock()
        if left <= 0:
            break
        ctx.check()
        ctx.progress(0, 1, f"{what}, {math.ceil(left):.0f} s: don't switch yet")
        _time.sleep(min(0.25, left) / pace)
    n = 1 << int(math.ceil(math.log2(max(2048, WATCH_WINDOW_S * qa.sample_rate))))
    last = None
    start = clock()
    settled, capped = False, False
    while True:
        ctx.check()
        with acquiring(kept=False):                    # (only waited by)
            rec = qa.record(n)
        xs = [rec.left.astype(float), rec.right.astype(float)]
        now = [(float(x.mean()), float(np.sqrt(np.mean((x - x.mean()) ** 2)))) for x in xs]
        if last is not None and all(abs(a[0] - b[0]) < WATCH_DC_V and abs(20 * math.log10(max(a[1], 1e-12) / max(b[1], 1e-12))) < WATCH_RMS_DB
                                    for a, b in zip(last, now)):
            settled = True
            break
        last = now
        if clock() - start >= cap_s:
            capped = True
            break
        ctx.progress(0, 1, f"{what}: watching for the inputs to stop moving ({clock() - start:.0f} s)")
    return {"waitedS": round(max(0.0, clock() - t0), 2), "settled": settled, "capped": capped}


SETTLE_RECORD_S = 8.0              # the inputs' settling after a range change is timed over at least this long (the fine ranges took
                                   # 5 to 8 s on the unit tested), the record a power of two from TIMING_WAIT_S after the change
TIMING_WAIT_S = 0.1                # the driver's wait while the settling or the release is timed: the record must see them
SETTLE_WINDOW_S = 0.25
SETTLE_DC_V = 50e-6                # settled: the DC within this of its final value (a pop's found-threshold on the fine ranges) ...
SETTLE_RMS_DB = 1.0                # ... and the level within this of its final


def settling_time(x: np.ndarray, fs: int, offset_s: float = 0.0) -> Optional[float]:
    """How long after a change (offset_s before the record began) the input took to settle: the first SETTLE_WINDOW_S
    window from which every later window's DC is within SETTLE_DC_V of the final second's and its RMS within
    SETTLE_RMS_DB; None where the record never settles (the time is at least its length)."""
    x = np.asarray(x, dtype=float)
    w = max(1, int(SETTLE_WINDOW_S * fs))
    k = len(x) // w
    if k < 4:
        return None
    seg = x[:k * w].reshape(k, w)
    dc = seg.mean(axis=1)
    rms = np.sqrt(np.maximum(((seg - dc[:, None]) ** 2).mean(axis=1), 1e-30))
    tail = max(1, int(round(1.0 / SETTLE_WINDOW_S)))
    dc_f, rms_f = float(dc[-tail:].mean()), float(np.sqrt((rms[-tail:] ** 2).mean()))
    ok = (np.abs(dc - dc_f) < SETTLE_DC_V) & (np.abs(20 * np.log10(rms / rms_f)) < SETTLE_RMS_DB)
    if not ok[-1]:
        return None
    i = k - 1
    while i > 0 and ok[i - 1]:
        i -= 1
    return float(offset_s + i * w / fs)


RELEASE_RECORD_S = 2.5             # the attenuator's release is timed over this long after leaving the +42 dBV range
RELEASE_WINDOW_S = 0.05
RELEASE_WITHIN_DB = 0.1


def release_time(x: np.ndarray, fs: int, offset_s: float = 0.0) -> Optional[float]:
    """How long after leaving the attenuated ranges a tone took to read right: the first RELEASE_WINDOW_S window from
    which every later window's RMS is within RELEASE_WITHIN_DB of the final half second's (offset_s: the driver's own
    wait, already passed when the record began). None where it never settled."""
    x = np.asarray(x, dtype=float)
    w = max(1, int(RELEASE_WINDOW_S * fs))
    k = len(x) // w
    if k < 4:
        return None
    seg = x[:k * w].reshape(k, w)
    rms = np.sqrt(np.maximum((seg ** 2).mean(axis=1), 1e-30))
    tail = max(1, int(round(0.5 / RELEASE_WINDOW_S)))
    rms_f = float(np.sqrt((rms[-tail:] ** 2).mean()))
    ok = np.abs(20 * np.log10(rms / rms_f)) < RELEASE_WITHIN_DB
    if not ok[-1]:
        return None
    i = k - 1
    while i > 0 and ok[i - 1]:
        i -= 1
    return float(offset_s + i * w / fs)


HUM_FALSE = 0.0005                 # a line counts as hum where noise alone would give one this seldom, per spectrum: one
                                   # measurement in 1000 over its two channels (the ring's own scatter is in the gate:
                                   # measure.ratio_gate; at 1 in 100 noise alone gave a hum line in 0.3 to 1.25 % of spectra)
HUM_POSITIONS = 60                 # ... spread over at least this many multiples, so the first three read as the full set would
RING_OUT_BINS = 24                 # the noise beside a line: from just past its lobe out to this many bins (or 30 Hz) either side


def _mains_mask(sp: M.Spectrum, mains: float, half: float, f0: Optional[float] = None) -> np.ndarray:
    """The bins within `half` of any multiple of the mains (and within a lobe and a lobe beyond of a tone f0 and its
    harmonics, at least `half`): not noise. (Out to _tone_reach, a 100 Hz and a 150 Hz tone left too few bins beside
    the 120 Hz line through Blackman-Harris at 32768 points to read it, and its hum was counted as noise.)"""
    mask = np.zeros(len(sp.f), dtype=bool)
    if mains:
        k = np.round(sp.f / mains)
        mask |= (k >= 1) & (np.abs(sp.f - k * mains) <= half)
    if f0:
        k = np.round(sp.f / f0)
        mask |= (k >= 1) & (np.abs(sp.f - k * f0) <= max(half, (2 * M._LOBE.get(sp.window, 2) + 1) * sp.bin_hz))
    return mask


def _tone_reach(sp: M.Spectrum, half: float) -> float:
    """How far from a tone (or a harmonic) a mains multiple is left out, Hz: its search (`half`) and the lobe summed round
    the bin found there (a lobe either side) must not reach the tone's own main lobe (a lobe and a bin beyond). At 2 x
    half, Flat top at 32768 points found "mains x 17" at 1020 Hz on a clean 1 kHz tone: the tone's lobe edge. hum_split
    searches a multiple this near only where its lobe is clear of the tone's, and reads it only where it peaks there."""
    lobe = M._LOBE.get(sp.window, 2)
    return half + (2 * lobe + 1) * sp.bin_hz


def _searched(sp: M.Spectrum, half: float) -> float:
    """How many independent places a line is looked for within `half` of its nominal frequency: the bins there, fewer
    by the window's correlation (Hann: 5 bins are about 3.4 places). Each is a chance for noise to pass the gate."""
    one_sided = sum(M.bin_correlation(sp.window, d) ** 2 for d in range(0, 9))
    return max(1.0, (2 * int(round(half / sp.bin_hz)) + 1) / one_sided)


def _hum_coarse(sp: M.Spectrum, mains: float, lobe: int, half: float) -> bool:
    """The bins too coarse to read the multiples apart: a line searched within `half` of one multiple, with its lobe,
    reaches the next multiple's lobe. At 4096 points (11.7 Hz bins, Hann) the search for 240 Hz took the 180 Hz line's
    skirt and summed its lobe again, the 60 Hz line went missing and hum read 5 dB low, hiss 11 dB high."""
    return bool(mains) and half + 2 * lobe * sp.bin_hz >= mains


def _tone_skirt(sp: M.Spectrum, kt: int, beyond: int, top_hz: float) -> np.ndarray:
    """A tone's skirt, V^2 a bin: the window's spectrum at the tone's offset between the bins, scaled to its peak at bin
    kt; zero within `beyond` bins of it and over top_hz."""
    u = M.tone_offset(sp.amp, kt, sp.window, sp.nfft)
    top = float(sp.pwr[kt]) / max(float(M.leak_ratio(sp.window, sp.nfft, u)) ** 2, 1e-12)
    idx = np.flatnonzero((np.abs(np.arange(len(sp.pwr)) - kt) > beyond) & (sp.f <= top_hz))
    skirt = np.zeros(len(sp.pwr))
    skirt[idx] = top * M.leak_ratio(sp.window, sp.nfft, idx - (kt + u)) ** 2
    return skirt


def _line_at(sp: M.Spectrum, f: float, lobe: int, mask: np.ndarray, half: float,
             clear: Optional[Tuple[int, int]] = None, under: Optional[np.ndarray] = None,
             under_bin: Optional[int] = None) -> Optional[dict]:
    """A line expected at f: {p: its lobe power less the noise expected there (V^2), noise: that noise, ratio: lobe
    power over noise, dbv: the line's level from its lobe, k: the bin}, from the bin nearest its peak within `half`,
    the noise from the ring beside it (RING_OUT_BINS wide at least 30 Hz, every other multiple's lobe left out).
    None where the ring is too thin to read (bins too coarse). `clear` (bin, bins): only bins more than that many from
    that bin (a tone's) are searched, and "peak" says whether the bin found is a peak rather than a slope rising to
    the tone (its skirt). `under`: the skirt of a tone being measured (at bin under_bin), V^2 a bin (_tone_skirt), taken
    off the ring and the lobe wherever the line is (beside a 47.9 Hz tone at -20 dBV through Hann at 16384 points the ring beside the 120 Hz line,
    24 bins off, was the tone's skirt 40 dB over the noise, and a line 30 dB over it was dropped as not clear)."""
    near = np.flatnonzero(np.abs(sp.f - f) <= half)
    if clear is not None:
        near = near[np.abs(near - clear[0]) > clear[1]]
    if not len(near):
        return None
    k = int(near[np.argmax(sp.amp[near])])
    peak = 0 < k < len(sp.amp) - 1 and sp.amp[k] >= sp.amp[k - 1] and sp.amp[k] >= sp.amp[k + 1]
    out = max(30.0, (lobe + RING_OUT_BINS) * sp.bin_hz)
    d = np.abs(sp.f - sp.f[k])
    ring = (d <= out) & (d > (lobe + 1.5) * sp.bin_hz) & ~mask
    if ring.sum() < 4:
        return None
    a, b = max(k - lobe, 1), k + lobe + 1
    skirt = np.zeros(len(sp.pwr))
    if under is not None:
        skirt += under
    if clear is not None and (under is None or clear[0] != under_bin):
        # the tone's own skirt (the window's spectrum at the tone's offset between the bins, scaled to its peak), taken
        # off the ring and the lobe: beside a 49.3 Hz tone through Hann at 32768 points it read the 60 Hz line 3 dB high.
        # (Not twice where `under` is this tone's.)
        kt = clear[0]
        u = M.tone_offset(sp.amp, kt, sp.window, sp.nfft)
        top = float(sp.pwr[kt]) / max(float(M.leak_ratio(sp.window, sp.nfft, u)) ** 2, 1e-12)
        near_t = np.flatnonzero(np.abs(np.arange(len(sp.pwr)) - kt) > clear[1])
        near_t = near_t[(np.abs(sp.f[near_t] - sp.f[k]) <= out)]
        skirt[near_t] += top * M.leak_ratio(sp.window, sp.nfft, near_t - (kt + u)) ** 2
    floor_bin = float(np.median(np.maximum(sp.pwr[ring] - skirt[ring], 0.0))) / M._median_factor(sp.averages)   # the mean noise power per bin
    raw = float(sp.pwr[a:b].sum())
    noise = (b - a) * floor_bin + float(skirt[a:b].sum())
    p = max(raw - noise, 0.0)
    return {"p": p, "noise": noise, "ratio": raw / noise if noise > 0 else float("inf"), "dbv": M.dbv(math.sqrt(p)) if p > 0 else None,
            "k": k, "lobe": (a, b), "ring": int(ring.sum()), "peak": bool(peak)}


MAINS_SEARCH_HZ = 1.5              # the mains line is looked for this far either side of the project's nominal (n times as far at the n-th multiple)
MAINS_FALSE = 0.001                # ... and taken as found where noise alone would make a line that clear this seldom, over every place searched
OTHER_NOMINAL = {50.0: 60.0, 60.0: 50.0}     # the other mains nominal: a project left on one where the bench is on the other is said


def measured_mains(sp: M.Spectrum, nominal: float, f0: Optional[float] = None, family: bool = False) -> Optional[float]:
    """The mains frequency as the spectrum shows it (E5), from its clearest multiple: each of the first HUM_ORDERS is
    looked for within n x MAINS_SEARCH_HZ (at least 1.5 bins) of n x the nominal, the strongest bin there taken where it
    is a peak (not at either end of the search: the skirt of a 50 Hz line read as a 58.6 Hz mains) and its lobe stands
    clear of the noise in the ring beside it by the quantile that lets noise alone through MAINS_FALSE of the time over
    every place searched (a fixed 10 dB over a median let noise "find" a mains in 1 to 2.7 % of spectra); the clearest
    multiple counted, read between the bins (by the window's own lobe shape: the log-parabola put a 60 Hz line at
    60.09 Hz on 5.9 Hz bins) and divided by its order. None where no multiple stands clear. A multiple
    shared with the other nominal (300 Hz) is not looked at, nor one on the tone f0 or its harmonics. A mains 0.1 Hz
    off moves its n-th multiple by n x 0.1 Hz, past the search half-width from the 26th on at 262144 points, so hum
    there was counted as hiss when the multiples were sought at the nominal. `family` (the other nominal's mains,
    looked for where the project's shows none): taken only where a second multiple at the same mains stands clear by
    the same gate, or the clearest alone stands clear by the gate noise passes MAINS_FALSE squared of the time."""
    if not nominal or sp.bin_hz <= 0:
        return None
    lobe = M._LOBE.get(sp.window, 2)
    other = OTHER_NOMINAL.get(float(nominal))
    top = 0.45 * sp.fs
    # every multiple's possible span (and its lobe) is a line, not the noise beside another
    kk = np.round(sp.f / nominal)
    mask = (kk >= 1) & (np.abs(sp.f - kk * nominal) <= np.minimum(kk, HUM_ORDERS) * MAINS_SEARCH_HZ + (lobe + 1.5) * sp.bin_hz)
    found, places = [], 0.0
    for n in range(1, HUM_ORDERS + 1):
        fn = n * nominal
        half = max(n * MAINS_SEARCH_HZ, 1.5 * sp.bin_hz)
        if fn + half + (lobe + 2) * sp.bin_hz > top:
            break
        if other and abs(fn - round(fn / other) * other) <= half:
            continue                                   # the other nominal's line would read as this one (300 Hz)
        if f0 and round(fn / f0) >= 1 and abs(fn - round(fn / f0) * f0) <= half + (lobe + 2) * sp.bin_hz:
            continue                                   # the tone being measured, or a harmonic of it
        near = np.flatnonzero(np.abs(sp.f - fn) <= half)
        if len(near) < 3:
            continue
        places += _searched(sp, half)
        k = int(near[np.argmax(sp.amp[near])])
        if k == near[0] or k == near[-1]:
            continue                                   # a slope (a line's skirt from outside the search), not a peak
        ln = _line_at(sp, float(sp.f[k]), lobe, mask, 0.5 * sp.bin_hz)
        if ln is None or ln["p"] <= 0:
            continue
        found.append((ln["ratio"], ln["ring"], n, k))
    gate = lambda ring, false: M.harmonic_gate(sp.averages, lobe, max(1, int(round(places))), false, sp.window, ring)  # noqa: E731
    for ratio, ring, n, k in sorted(found, reverse=True):
        if ratio >= gate(ring, MAINS_FALSE):
            hz = float((k + M.tone_offset(sp.amp, k, sp.window, sp.nfft)) * sp.bin_hz / n)     # the window's own lobe shape
            if not family or ratio >= gate(ring, MAINS_FALSE ** 2):
                return hz
            # the other nominal's mains (family): a second multiple at the same mains clear by the same gate, or none.
            # One noise bin near 50 Hz, in either of two inputs, said the mains read 50 Hz on a project at 60 and blanked
            # the hiss in 1 run in 750 of pure noise
            for r2, ring2, n2, k2 in found:
                if n2 != n and r2 >= gate(ring2, MAINS_FALSE) and abs(float(sp.f[k2]) - n2 * hz) <= 1.5 * sp.bin_hz:
                    return hz
            return None
    return None



def hum_lines(sp: M.Spectrum, mains: float) -> List[dict]:
    """The first three multiples of the mains as lines: {hz, dbv (the line's own level, its lobe less the noise),
    above (dB over the noise in its lobe)}; a multiple whose line doesn't stand clear, or whose ring can't be read,
    is left out (the same test as hum_split)."""
    out = []
    if not mains:
        return out
    lobe = M._LOBE.get(sp.window, 2)
    half = max(2.0, (lobe + 0.5) * sp.bin_hz)
    if _hum_coarse(sp, mains, lobe, half):
        return out                                     # the multiples can't be read apart: none read (hum_split says coarse)
    mask = _mains_mask(sp, mains, half)
    for h in (1, 2, 3):
        ln = _line_at(sp, h * mains, lobe, mask, half)
        if ln is None:
            continue                                   # the bins too coarse to read a ring beside it
        gate = M.harmonic_gate(sp.averages, lobe, HUM_POSITIONS * _searched(sp, half), HUM_FALSE / M.TAIL_ALLOWANCE, sp.window, ln["ring"])
        clear = ln["ratio"] >= gate and ln["dbv"] is not None
        out.append({"hz": h * mains, "dbv": num(ln["dbv"], 2) if clear else None, "above": num(10 * math.log10(max(ln["ratio"], 1e-9)), 2), "clear": clear})
    return out


OOB_FROM_HZ = 20000.0        # "above the audio band" starts here, or at the band's own top if that is higher
OSC_ABOVE_DB = 10.0          # a peak up there this far over the noise in OSC_REF_HZ of bandwidth around it, and not a harmonic,
OSC_REF_HZ = 1000.0          # is worth a warning (over a bin's noise the test depended on the FFT size: 3 dB a doubling)
OSC_WIDE_DB = 10.0           # and so is the band's power standing this far over what its own floor accounts for: broad energy up there


def out_of_band(sp: M.Spectrum, hi: float, f0: Optional[float], mains: float) -> Optional[dict]:
    """What lies above the audio band, as far as the sample rate shows (0.45 x the rate): its level, and its largest
    peak that isn't a harmonic of the tone. A device that oscillates, a switching supply, a radio station: none of it
    is in a 20 kHz reading, and all of it can cook an output stage or a tweeter. None when the rate shows less than a
    fifth of an octave up there (48 kHz does)."""
    lo, top = max(float(hi), OOB_FROM_HZ), 0.45 * sp.fs
    if top < lo * 1.15:
        return None
    band = (sp.f > lo) & (sp.f <= top)
    if not band.any():
        return None
    peaks = spurs(sp, f0, mains, lo=lo)
    big = peaks[0] if peaks else None
    # a peak against the noise in OSC_REF_HZ around it, not a bin's: the same tone then clears the same margin whatever
    # the FFT size (a bin's noise falls 3 dB a doubling, and the per-bin test flagged a tone at one size and not another)
    per_ref = 10 * math.log10(OSC_REF_HZ / (M.enbw_at(sp.window, sp.nfft) * sp.bin_hz))     # the noise in OSC_REF_HZ over a bin's, dB
    above_ref = (big["above"] - per_ref) if big is not None else None
    # broad energy up there (a wideband or bursting oscillation never makes a peak): the band's power over what its own
    # median floor accounts for, with what a tone accounts for left out: the lobes of the tone's own harmonics that
    # stand as lines up there and of every peak spurs() lists. Those bins count at the floor and stay out of the median,
    # so a harmonic the result lists, or two tones, never read as broad energy. Only a multiple where a line stands
    # (a peak over spurs()' gate, within the width it counts a peak as the harmonic by) is left out: every multiple
    # blanked, a line there or not, took most of the band away beside a low tone (97 % near 15 Hz through
    # Blackman-Harris at 96 kHz and 131072 points) and a broad oscillation's energy with it
    lobe = M._LOBE.get(sp.window, 2)
    tonal = np.zeros(len(sp.f), bool)
    if f0:
        # the peak's own lobe beside that width; a harmonic just under the band's foot (H2 of 10 kHz) spills its lobe
        # into the band
        reach = (2 * lobe + 2) * sp.bin_hz
        lines = sp.f[_peaks_over_floor(sp, max(lo - reach, sp.bin_hz))[0]]
        for h in np.arange(max(1, int(lo // f0)), int(top // f0) + 2) * f0:
            if lo - reach < h <= top + reach and len(lines) and np.min(np.abs(lines - h)) <= (lobe + 2) * sp.bin_hz:
                tonal |= np.abs(sp.f - h) <= reach
    for p in peaks:
        tonal |= np.abs(sp.f - p["hz"]) <= (lobe + 0.5) * sp.bin_hz
    rest = band & ~tonal
    if not rest.any():
        rest = band
    floor_bin = float(np.median(sp.pwr[rest])) / M._median_factor(sp.averages)
    total = float(sp.pwr[rest].sum()) + floor_bin * int((band & ~rest).sum())
    wide_db = 10 * math.log10(max(total, 1e-30) / max(floor_bin * int(band.sum()), 1e-30))
    return {"from": num(lo, 1), "to": num(top, 1), "rms": num(M.db_power(float(sp.pwr[band].sum())), 2),
            "peak": None if big is None else {"hz": big["hz"], "dbv": big["dbv"], "above": big["above"], "aboveRef": num(above_ref, 1)},
            "suspect": bool(above_ref is not None and above_ref >= OSC_ABOVE_DB),
            "wideDb": num(wide_db, 1), "wide": bool(wide_db >= OSC_WIDE_DB)}


def out_of_band_checks(chans: dict) -> List[dict]:
    """A warning for a channel with a strong peak above the audio band."""
    out = []
    for c in "LR":
        o = (chans.get(c) or {}).get("oob") if isinstance(chans.get(c), dict) else None
        if o and o.get("suspect"):
            p = o["peak"]
            out.append({"level": "warn", "id": "input.out_of_band", "reason": "out-of-band", "text": f"The {'left' if c == 'L' else 'right'} input has a tone at {p['hz'] / 1000:.4g} kHz, {p['dbv']:.1f} dBV, "
                                                 f"{p.get('aboveRef', p['above']):.0f} dB over the noise in a kilohertz around it: above the audio band and not a harmonic of the "
                                                 "signal. The device may be oscillating, or a switching supply or a transmitter is getting in."})
        elif o and o.get("wide"):
            out.append({"level": "warn", "id": "input.out_of_band", "reason": "out-of-band", "text": f"The {'left' if c == 'L' else 'right'} input carries broad energy above the audio band: {o['wideDb']:.0f} dB more than "
                                                 "its own floor accounts for, with no single tone to name. A wideband or bursting oscillation, or noise coming in."})
    return out


HUM_TOP_HZ = 3000.0          # mains multiples are looked for up to here (a rectifier's buzz reaches this far)
HUM_FOLD_POINTS = 480        # points across the two mains cycles of the hum's waveform


def _lobe_share(sp: M.Spectrum, k: int, a: int, b: int) -> float:
    """The share of a line's power that falls in bins a to b-1 round its peak bin k, from the window's own spectrum at
    the line's offset between the bins (the whole line puts enbw bins' worth over all the bins), both at the
    transform's length."""
    u = M.tone_offset(sp.amp, k, sp.window, sp.nfft)
    inside = float((M.leak_ratio(sp.window, sp.nfft, np.arange(a, b) - k - u) ** 2).sum())
    return min(1.0, max(0.5, inside / M.enbw_at(sp.window, sp.nfft)))


def hum_split(sp: M.Spectrum, mains: float, lo: float, hi: float, wt: str, f0: Optional[float] = None,
              gain: Optional[np.ndarray] = None) -> dict:
    """The part of a band's power that is hum: every multiple of the mains up to 3 kHz whose line stands clear of the
    noise around it, each line's power less the noise under it, weighted as the band is. f0: a tone being measured,
    whose own frequency and harmonics are left out where a multiple falls on one. `gain`: a power gain per bin on top
    of the weighting, in "power" only (a THD+N residual's notch). Returns {"power": V^2, "lines": [{n, hz, dbv,
    above}], "odd": V^2, "even": V^2, "high": V^2 (the 7th multiple and above)}; "linePower" holds each line's share
    of "power", in the order of "lines"."""
    g = M.weighting_gain(wt, sp.f)
    if gain is not None:
        g = g * gain
    lobe = M._LOBE.get(sp.window, 2)
    half = max(2.0, (lobe + 0.5) * sp.bin_hz)        # the line's main lobe, and the mains a little off its nominal
    out = {"power": 0.0, "lines": [], "odd": 0.0, "even": 0.0, "high": 0.0, "unweighted": 0.0, "tested": 0, "coarse": False,
           "linePower": []}
    if not mains:
        return out
    if _hum_coarse(sp, mains, lobe, half):
        out["coarse"] = True
        return out
    mask = _mains_mask(sp, mains, half, f0)
    multiples = []
    out["lost"] = []                                 # the multiples beside the tone itself, their lobe on its own, not read: (Hz, their lobe's bins)
    kf = None
    if f0 and 1 <= int(round(f0 / sp.bin_hz)) < len(sp.amp) - 1:
        kf = int(round(f0 / sp.bin_hz))
        kf = kf - 1 + int(np.argmax(sp.amp[kf - 1:kf + 2]))
    out["toneBin"] = kf
    # the tone's skirt under every line searched, worked out once (a bin beyond its lobe and a lobe, up to the last ring)
    under = _tone_skirt(sp, kf, 2 * lobe + 1, HUM_TOP_HZ + max(60.0, 2 * (lobe + RING_OUT_BINS) * sp.bin_hz)) if kf is not None else None
    n = 1
    while n * mains <= min(hi, HUM_TOP_HZ, sp.f[-1] - 40.0):
        f = n * mains
        n += 1
        if f < lo:
            continue
        clear = None
        if f0 and round(f / f0) >= 1 and abs(f / f0 - round(f / f0)) * f0 <= _tone_reach(sp, half):
            # a multiple beside the tone or a harmonic: searched only where its lobe stays clear of the tone's lobe
            # and a bin beyond it, and read only where it peaks there. (Skipping every multiple within this reach
            # lost the 60 Hz line beside a 50 Hz tone through Hann at 32768 points, 6.8 bins clear of its 2-bin lobe,
            # and its power read as noise.) One whose own lobe is on the tone's is left out.
            fh = round(f / f0) * f0
            if abs(f - fh) <= (2 * lobe + 1.5) * sp.bin_hz:
                if round(f / f0) == 1:
                    kl = int(round(f / sp.bin_hz))
                    out["lost"].append((f, max(kl - lobe, 1), min(kl + lobe + 1, len(sp.pwr))))
                continue
            k0 = int(round(fh / sp.bin_hz))
            if not 1 <= k0 < len(sp.amp) - 1:
                continue
            clear = (k0 - 1 + int(np.argmax(sp.amp[k0 - 1:k0 + 2])), 2 * lobe + 1)
        multiples.append((n - 1, f, clear))
    # a line counts where its lobe power clears the noise estimated beside it by the quantile for the averages, the
    # window and the ring's own scatter, HUM_FALSE spread over every multiple tested (at 10 dB over the ring's median,
    # with no allowance for 50-60 tries, pure hiss got a hum diagnosis about half the time)
    unread = 0
    for m, f, clear in multiples:
        ln = _line_at(sp, f, lobe, mask, half, clear, under, kf)
        if ln is None:
            unread += 1
            continue
        out["tested"] += 1
        if clear is not None and not ln["peak"]:
            continue                                     # the tone's skirt sloping into the search, not a line
        # the gate for this line's own ring (its width sets the floor estimate's scatter), HUM_FALSE spread over the
        # multiples tested
        gate = M.harmonic_gate(sp.averages, lobe, max(HUM_POSITIONS, len(multiples)) * _searched(sp, half), HUM_FALSE / M.TAIL_ALLOWANCE, sp.window, ln["ring"])
        if ln["ratio"] < gate or ln["p"] <= 0:
            continue
        a, b = ln["lobe"]
        floor_bin = ln["noise"] / (b - a)
        pw = float((sp.pwr[a:b] * g[a:b]).sum()) - float(g[a:b].sum()) * floor_bin     # weighted as the band is
        if pw <= 0:
            continue
        # the line's power outside its lobe, as the window spreads it (the mains is never on a bin: through Hann up to
        # -33 dB of the line, through Rectangle a sixth of it), so the hum is the whole line and none of it is hiss
        scale = 1.0 / _lobe_share(sp, ln["k"], a, b)
        p = ln["p"] * scale
        pw *= scale
        out["lines"].append({"n": m, "hz": num(f, 2), "dbv": num(M.dbv(math.sqrt(p)), 2), "above": num(10 * math.log10(ln["ratio"]), 1), "p": p})
        out["linePower"].append(pw)
        out["power"] += pw
        out["unweighted"] += p
        out["odd" if m % 2 else "even"] += p             # the make-up is judged unweighted (A-weighting hid the mains itself)
        if m >= 7:
            out["high"] += p
    out["coarse"] = out["tested"] == 0 and unread > 0    # the bins too coarse to read a ring beside any multiple
    return out


HUM_BLIND_SHARE = 0.1              # THD+N's make-up gives hum and noise together where a mains multiple it can't read (on the tone's lobe) holds this share of the residual


def thdn_made_of(sp: M.Spectrum, r, f0: float, mains: float, lo: float, hi: float, wt: str,
                 other: Optional[float] = None) -> Optional[dict]:
    """What a THD+N reading is made of: the tone's harmonics (distortion), hum (the multiples of the mains that stand
    clear, other than where one falls on the tone or a harmonic) and the rest (noise), each in dB against the
    fundamental and as its share of the THD+N's power; "most" names the largest. All in the reading's band and weighting,
    so the three add up to the THD+N. `other`: the mains as read at the other nominal, none at the project's (the check
    says so): hum is then not told from noise at the project's mains, and the two are given together with "humOther"."""
    if r.thdn_db is None or not math.isfinite(r.thdn_db) or not math.isfinite(r.fundamental_dbv):
        return None
    if r.snr_db is None or not math.isfinite(r.snr_db) or getattr(r, "harmonics_unread", False):
        return None                                   # the harmonics can't be told from the noise: no make-up to give
    total = 10 ** (r.thdn_db / 10)
    rest = min(10 ** (-r.snr_db / 10), total)         # all but the harmonics
    dist = max(total - rest, 0.0)
    if other:
        # the hum isn't at the project's mains: given with the noise, the reason named, rather than read as 100 % noise
        parts = {"thd": dist, "humNoise": rest}
        return {**{k: (num(10 * math.log10(v), 2) if v > 0 else None) for k, v in parts.items()}, "hum": None, "noise": None,
                "share": {**{k: num(v / total, 4) for k, v in parts.items()}, "hum": None, "noise": None},
                "most": max(parts, key=parts.get), "humLines": [], "humKind": None, "humCoarse": False,
                "humOther": num(other, 3), "mains": num(mains, 3)}
    mains = measured_mains(sp, mains, f0) or mains               # the multiples at the mains as it is (E5)
    notch = getattr(r, "notch_hz", None)
    # the AES17-2020 notch weights every bin of the residual [AES17 5.2.8, 6.3.1; design Decision 8]: hum is in the
    # reading only as far as the notch passes it (a 960 Hz line beside a 1 kHz tone at Q 3, 0.057 of it, was counted
    # whole and capped at the residual: 100 % hum for a true 18 %)
    q = getattr(r, "notch_q", None)
    fc = getattr(r, "notch_centre_hz", float("nan"))
    fc = float(fc) if fc is not None and math.isfinite(fc) else f0
    ngain = M.aes17_notch_gain(sp.f, fc, q) if q else None
    hs = hum_split(sp, mains, lo, hi, wt, f0, ngain)
    # a multiple on the tone's own lobe but outside THD+N's notch is in the reading and can't be read as a line: what
    # stands in its lobe over the tone's skirt, weighted as the band is, may all be hum
    blind = 0.0
    for _, a, b in hs.get("lost") or []:
        idx = np.arange(a, b)
        idx = idx[np.abs(sp.f[idx] - f0) > (notch or 0.0)]
        if len(idx) and hs.get("toneBin") is not None:
            kt = hs["toneBin"]
            u = M.tone_offset(sp.amp, kt, sp.window, sp.nfft)
            top = float(sp.pwr[kt]) / max(float(M.leak_ratio(sp.window, sp.nfft, u)) ** 2, 1e-12)
            over = np.maximum(sp.pwr[idx] - top * M.leak_ratio(sp.window, sp.nfft, idx - (kt + u)) ** 2, 0.0)
            blind += float((M.weighting_gain(wt, sp.f[idx]) * (ngain[idx] if ngain is not None else 1.0) * over).sum())
    if hs.get("coarse") or blind / 10 ** (r.fundamental_dbv / 10) >= HUM_BLIND_SHARE * rest > 0:
        # the bins too coarse to read the multiples apart: hum can't be told from noise, so the two are given together
        # (at 4096 points, 11.7 Hz bins, a residual nearly all 60 Hz hum read as 100 % noise and no hum). So too where
        # such an unread multiple's lobe holds HUM_BLIND_SHARE of the residual or more (a 47.9 Hz tone beside 60 Hz hum
        # at 16384 points read '95 % noise, hum <1 %' of a residual nearly all hum)
        parts = {"thd": dist, "humNoise": rest}
        return {**{k: (num(10 * math.log10(v), 2) if v > 0 else None) for k, v in parts.items()}, "hum": None, "noise": None,
                "share": {**{k: num(v / total, 4) for k, v in parts.items()}, "hum": None, "noise": None},
                "most": max(parts, key=parts.get), "humLines": [], "humKind": None, "humCoarse": True}
    # multiples inside THD+N's notch aren't in the reading, so they aren't in its make-up either
    if notch:
        # as the residual takes them out: the one-octave notch reaches f x sqrt(2) above the tone, past the half-width
        # given for it (f x (1 - 1/sqrt(2)), its lower side)
        span = getattr(r, "notch_span_hz", None) or (f0 - notch, f0 + notch)
        inside = [i for i, l in enumerate(hs["lines"]) if span[0] <= float(l["hz"]) <= span[1]]
        if inside:
            # each line's own share of the power (weighted, and notched): its unweighted power took out more than it added
            hs = dict(hs, power=max(hs["power"] - sum(hs["linePower"][i] for i in inside), 0.0),
                      lines=[l for i, l in enumerate(hs["lines"]) if i not in inside])
    hum = min(hs["power"] / 10 ** (r.fundamental_dbv / 10), rest)
    noise = max(rest - hum, 0.0)
    parts = {"thd": dist, "hum": hum, "noise": noise}
    return {**{k: (num(10 * math.log10(v), 2) if v > 0 else None) for k, v in parts.items()},
            "share": {k: num(v / total, 4) for k, v in parts.items()}, "most": max(parts, key=parts.get),
            "humLines": hs["lines"][:8], "humKind": hum_kind(hs) if hum / total > 0.25 else None, "humCoarse": False}


def other_mains_held(meta: Optional[dict], nominal: float, now: bool) -> bool:
    """Whether the other nominal's mains, found (`now`) where the project's shows none, is said. A run: as found. Live
    (meta "streaming"): only where the update before found it too on the same project mains (meta "otherMainsBefore",
    which LiveBench carries from "otherMainsNow"), so a rare chance find on noise, re-read several times a second,
    doesn't flash a warning and blank the hum tiles for one update."""
    if not meta or not meta.get("streaming"):
        return now
    meta["otherMainsNow"] = float(nominal) if now else None
    return now and meta.get("otherMainsBefore") == float(nominal)


def other_mains_check(chans: dict, seen: dict, nominal: float, f0: Optional[float], lo: float, hi: float, wt: str,
                      meta: Optional[dict] = None) -> List[dict]:
    """Level & distortion's check on the mains as the signal shows it: no multiple of the project's mains stands clear in
    either input and the other nominal's do (50 Hz hum on a project left at 60): said, and in each input that shows
    them, the make-up gives hum and noise together with the reason and the other family's lines are named as mains
    (THD+N read as 100 % noise before). seen: {channel: (the mains read at the project's nominal, the noise spectrum,
    its reading)}, as analyse_thd keeps them. `meta`: the run's, for live's hold (other_mains_held)."""
    other = OTHER_NOMINAL.get(float(nominal))
    if other is None or not seen or any(v[0] is not None for v in seen.values()):
        return []
    at = {c: measured_mains(v[1], other, f0, family=True) for c, v in seen.items()}
    if not other_mains_held(meta, nominal, any(v is not None for v in at.values())):
        return []
    for c, mo in at.items():
        if mo is None or c not in chans:
            continue
        sp_, rn_ = seen[c][1], seen[c][2]
        chans[c]["spurs"] = spurs(sp_, f0, nominal, other=mo)
        if chans[c].get("made"):
            chans[c]["made"] = thdn_made_of(sp_, rn_, f0, nominal, lo, hi, wt, other=mo)
    mo = next(v for v in at.values() if v is not None)
    # marked "about": "mains": a signal of several lines (the generator's FM, AM, two tones, a burst) has lines of its
    # own where mains would stand, so the generator leaves it out there (gen.one_tone_only)
    return [{"level": "warn", "id": "mains.other", "reason": "mains-other", "about": "mains", "text": f"A line stands at {mo:.2f} Hz and none near {nominal:g} Hz: the mains here reads {other:g} Hz, where the "
                                      f"project says {nominal:g}. Set Mains to {other:g} Hz (under Hum) so its multiples are read as hum; until then "
                                      "THD+N's hum is given with its noise."}]


def hum_kind(h: dict) -> Optional[dict]:
    """What the hum's make-up usually points to: {"name": a few words, "text": a sentence or two}; None without hum."""
    k = _hum_kind(h)
    return None if k is None else {"name": k[0], "text": k[1]}


def _hum_kind(h: dict) -> Optional[Tuple[str, str]]:
    """From the lines' unweighted powers (each its lobe less the noise): the weighting changes the hum's level, not
    what made it."""
    p = h.get("unweighted") or h["power"]
    if p <= 0 or not h["lines"]:
        return None
    lp = lambda l: l.get("p") if l.get("p") is not None else 10 ** (l["dbv"] / 10)       # noqa: E731
    first = sum(lp(l) for l in h["lines"] if l["n"] == 1)
    second = sum(lp(l) for l in h["lines"] if l["n"] == 2)
    lines_p = sum(lp(l) for l in h["lines"]) or 1.0
    if h["high"] / p > 0.3:
        return ("a buzz", "A buzz: much of it is in high multiples of the mains. Usually the rectifier's charging pulses reaching the signal: "
                "a ground return shared with the reservoir capacitor, or wiring near the rectifier or transformer.")
    if second / lines_p > 0.6 or (h["even"] / p > 0.6):
        return ("twice the mains: ripple", "Mostly twice the mains frequency: ripple from a full-wave rectified supply. Usually too little smoothing or "
                "decoupling on a supply rail, or a ground return that carries the reservoir's charging current.")
    if first / lines_p > 0.6:
        return ("the mains frequency itself", "Mostly the mains frequency itself: usually a field picked up from a transformer or a mains lead, a ground "
                "loop between two earthed boxes, or an AC heater supply.")
    if h["odd"] / p > 0.6:
        return ("odd multiples of the mains", "Mostly odd multiples of the mains: usually a ground loop or a magnetic field from a transformer (their "
                "currents are distorted mains, rich in odd multiples).")
    return ("a mix of multiples", "A mix of the mains frequency and its multiples: more than one way in.")


def mains_cycle(xs: Dict[str, np.ndarray], fs: int, mains: float, lines: Dict[str, List[dict]]) -> dict:
    """The hum by itself: each input's samples laid over two cycles of the mains and averaged, so that what repeats with
    the mains stays and the noise averages away. The mains' actual frequency is found first (it wanders a few tenths
    of a percent from its nominal), from the strongest hum line; time zero is where the larger channel's component at
    the mains frequency rises through zero. xs: {channel: blocks (2-D)}. Returns the waveform graph's shape, with
    "hz" (the mains as found), "locked" (a hum line was there to lock to) and "pp" (peak to peak, volts, per channel)."""
    best = None
    for c, ls in lines.items():
        for l in ls:
            if best is None or l["dbv"] > best[1]["dbv"]:
                best = (c, l)
    f = float(mains)
    locked = best is not None
    # band-limited first (HUM_BAND_HZ): the fold averages raw samples, and the hiss left in it set the peak to peak high
    # (1 uV of hum in 2.5 uV of hiss read +3.4 dB on one block); the mains frequency is fitted over every block (one
    # block gave 60.0088 Hz for 60.0 against four figures shown)
    raw_xs = xs
    xs = {c: _band_limit(np.asarray(blocks, dtype=float), fs, HUM_BAND_HZ[0], HUM_BAND_HZ[1]) for c, blocks in xs.items()}
    if locked:
        c0, l0 = best
        # the frequency from the blocks as recorded, laid end to end (a run's blocks are consecutive; the band-limited
        # ones have their ends cut): one block's 0.7 s can't tell 60.0 from 60.5 Hz on a weak line, and the magnitudes
        # of several don't sharpen that; their coherent sum does
        x = np.concatenate([np.asarray(b, dtype=float) - float(np.mean(b)) for b in raw_xs[c0]])
        t = np.arange(len(x)) / fs
        target = l0["n"] * mains
        # tapered (Hann): untapered, the other multiples' and the line's own mirror image's skirts pulled the peak, a
        # fixed 0.013 Hz on one 32k block ("59.99 Hz" for exactly 60)
        x = x * M.window("hann", len(x))

        def strength(ft):
            w = 2 * np.pi * ft * t
            return float(np.hypot(np.dot(x, np.sin(w)), np.dot(x, np.cos(w))))
        span = max(target * 0.004, 0.6 * fs / len(x))             # the grid holds within 0.4 %; no finer than the block resolves
        grid = np.linspace(target - span, target + span, 41)
        k = int(np.argmax([strength(ft) for ft in grid]))
        fine = np.linspace(grid[max(k - 1, 0)], grid[min(k + 1, 40)], 21)
        sf = [strength(ft) for ft in fine]
        j = int(np.argmax(sf))
        f = float(fine[j])
        if 0 < j < 20:                                    # between the fine grid's points: a parabola through the top three
            den = sf[j - 1] - 2 * sf[j] + sf[j + 1]
            if den < 0:
                f += 0.5 * (sf[j - 1] - sf[j + 1]) / den * float(fine[1] - fine[0])
        f /= l0["n"]
    period = 1.0 / f
    out = {"ms": 2000.0 * period, "dt": 2.0 * period / HUM_FOLD_POINTS, "hz": num(f, 4), "locked": locked, "pp": {}}
    chs = list(xs)
    c0, n0 = (best[0], int(best[1]["n"])) if locked else (chs[0], 1)
    acc = {c: np.zeros(HUM_FOLD_POINTS) for c in chs}
    cnt = {c: np.zeros(HUM_FOLD_POINTS) for c in chs}
    folds = {c: [] for c in chs}                                   # each block's own fold: their spread says what noise is left
    for j in range(len(xs[c0])):
        blk = {c: np.asarray(xs[c][j], dtype=float) - float(np.mean(xs[c][j])) for c in chs}
        # Each block starts at its own point of the mains cycle: found from the strongest line's phase in it. A line at
        # n times the mains fixes that only to within one of n places; from the second block on, the place that best
        # matches what has been gathered so far is taken.
        a, b, _ = fit_fundamental(blk[c0], n0 * f, fs)
        psi = math.atan2(b, a)                                     # a sin(wt) + b cos(wt) = A sin(wt + psi)
        phi = psi / n0
        if j and n0 > 1:
            so_far = acc[c0] / np.maximum(cnt[c0], 1)
            scores = []
            for k in range(n0):
                sm, n = _fold(blk[c0], fs, f, (psi + 2 * np.pi * k) / n0)
                scores.append(float(np.dot(sm / np.maximum(n, 1), so_far)))
            phi = (psi + 2 * np.pi * int(np.argmax(scores))) / n0
        for c in chs:
            sm, n = _fold(blk[c], fs, f, phi)
            acc[c] += sm
            cnt[c] += n
            folds[c].append(sm / np.maximum(n, 1))
    ys = {c: acc[c] / np.maximum(cnt[c], 1) for c in chs}
    # what noise is left in the averaged fold: the blocks' folds scatter about it by that much, over sqrt(blocks)
    resid = {c: (float(np.sqrt(np.mean(np.var(np.stack(folds[c]), axis=0)) / len(folds[c]))) if len(folds[c]) > 1 else None) for c in chs}
    out["residual"] = {c: num(v, 10) for c, v in resid.items()}
    # time zero: where the mains-frequency part of the larger channel rises through zero (where there is such a part)
    th = 4 * np.pi * (np.arange(HUM_FOLD_POINTS) + 0.5) / HUM_FOLD_POINTS
    comp = {c: (float(np.dot(ys[c], np.sin(th))), float(np.dot(ys[c], np.cos(th)))) for c in chs}
    cr = max(chs, key=lambda c: math.hypot(*comp[c]))
    amp1 = math.hypot(*comp[cr]) * 2 / HUM_FOLD_POINTS
    shift = 0
    if amp1 > 0.05 * float(np.sqrt(np.mean(ys[cr] ** 2)) + 1e-18):
        shift = int(round(math.atan2(comp[cr][1], comp[cr][0]) / (4 * np.pi) * HUM_FOLD_POINTS))
    for c in chs:
        y = np.roll(ys[c], shift)
        out[c] = [round(float(v), 9) for v in y]
        # the peak to peak only where the hum stands over the noise left in the fold (HUM_PP_CLEAR x its RMS): with 1 uV of
        # hum in 2.5 uV of hiss the extremes of the residue read it 3.4 dB high
        rms = float(np.sqrt(np.mean(y ** 2)))
        clear = resid[c] is None or rms > HUM_PP_CLEAR * resid[c]
        out["pp"][c] = num(float(y.max() - y.min()), 9) if clear else None
    return out


HUM_BAND_HZ = (10.0, 3000.0)       # the hum graph's fold is band-limited to this: the mains and its multiples live here, hiss doesn't
HUM_PP_CLEAR = 3.0                 # the fold's peak to peak is given where the hum's RMS stands this many times over the noise left in it


def _band_limit(blocks: np.ndarray, fs: int, lo: float, hi: float) -> np.ndarray:
    """Each row of `blocks` through a brick-wall band pass by FFT (the blocks' ends tapered a little first)."""
    blocks = np.atleast_2d(np.asarray(blocks, dtype=float))
    blocks = blocks - blocks.mean(axis=1, keepdims=True)         # the offset off first: filtered with it, the ends made steps in the band
    n = blocks.shape[1]
    f = np.fft.rfftfreq(n, 1 / fs)
    keep = ((f >= lo) & (f <= hi)).astype(float)
    y = np.fft.irfft(np.fft.rfft(blocks, axis=1) * keep, n, axis=1)
    # the filter rings where the block's ends meet (the hum isn't periodic in it): those stretches are left out of the fold
    e = max(2, n // 32)
    return y[:, e:n - e]


def _fold(x: np.ndarray, fs: int, f: float, phi: float) -> Tuple[np.ndarray, np.ndarray]:
    """x laid over two cycles of f (its phase phi at the first sample): each point's sum and count."""
    ph = (2 * np.pi * f * np.arange(len(x)) / fs + phi) % (4 * np.pi)
    idx = np.minimum((ph / (4 * np.pi) * HUM_FOLD_POINTS).astype(int), HUM_FOLD_POINTS - 1)
    return np.bincount(idx, weights=x, minlength=HUM_FOLD_POINTS), np.bincount(idx, minlength=HUM_FOLD_POINTS)


def _tone_power(x: np.ndarray, f: float, fs: int) -> Tuple[float, float]:
    """(the tone's lobe power less the noise beside it, that noise) at f in x, volts squared, through Hann."""
    x = np.asarray(x, dtype=float)
    sp = M.spectrum(x - x.mean(), fs, "hann")
    lobe = M._LOBE["hann"]
    k = int(round(f / sp.bin_hz))
    raw = float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
    noise = (2 * lobe + 1) * M._local_noise(sp.pwr, k, lobe) / M._median_factor(sp.averages)
    return max(raw - noise, 0.0), noise


def band_bins(f: np.ndarray, lo: float, hi: float, wt: str) -> Tuple[np.ndarray, np.ndarray]:
    """The bins a band reading sums and their gains through the weighting: (the band's mask, the gain of each bin in
    it). The one definition, for the power average's reading (_band_rms) and the cross-correlated one (xcorr_noise)."""
    band = (f >= lo) & (f <= hi)
    return band, M.weighting_gain(wt, f)[band]


def _band_rms(sp: M.Spectrum, lo: float, hi: float, wt: str) -> float:
    band, g = band_bins(sp.f, lo, hi, wt)
    return M.db_power(float((sp.pwr[band] * g).sum()))


DENSITY_AT = (100.0, 1000.0, 10000.0)


DENSITY_CLEAN_BINS = 6             # a density point needs this many bins of plain noise in its third octave


FLOOR_SLOPE_SPAN = 4.0             # the floor's slope below the first block read is taken over the blocks up to this many times its frequency
FLOOR_BLOCK = 64                   # the noise floor under the lines: the median of each block of this many bins, lines left out
SKIRT_OVER = 0.1                   # a line's skirt is masked out to where it falls under this share of the floor there


def _row_medians(p: np.ndarray) -> np.ndarray:
    """np.nanmedian of each row, digit for digit (the middle value, or the two middle values' sum over 2), from one
    sort of them all: a row at a time took most of an analysis's time at a million points (8,192 rows a call)."""
    s = np.sort(p, axis=1)                             # NaN sorts last
    k = np.sum(~np.isnan(p), axis=1)
    r = np.arange(len(p))
    lo, hi = s[r, np.maximum(k - 1, 0) // 2], s[r, k // 2]
    return np.where(k % 2 == 1, lo, (lo + hi) / 2)


def _block_floor(sp: M.Spectrum, mask: np.ndarray, sloped: bool = False) -> Optional[np.ndarray]:
    """The mean noise power per bin under every bin: each FLOOR_BLOCK-bin block's median over the bins `mask` leaves
    (over the median factor for the averages), between blocks' centres interpolated; a block with under a quarter of its
    bins left is read from its neighbours. None where no block is left to read. `sloped`: interpolated on logarithmic
    scales, and below the first block read carried down the floor's slope there (a pink floor's rise toward the bass is
    a straight line so; read flat, a pink hiss under a strong hum's skirts, all of 20 to 520 Hz through Kaiser 7, read
    2 dB low)."""
    n = len(sp.pwr)
    B = FLOOR_BLOCK
    nb = -(-n // B)
    p = np.full(nb * B, np.nan)
    p[:n] = np.where(mask, np.nan, sp.pwr)
    p = p.reshape(nb, B)
    good = np.sum(~np.isnan(p), axis=1) >= B // 4
    if not good.any():
        return None
    med = _row_medians(p[good])
    centres = (np.flatnonzero(good) * B + (B - 1) / 2.0)
    if not sloped or not np.all(med > 0):
        return np.interp(np.arange(n), centres, med) / M._median_factor(sp.averages)
    x, y = np.log(centres), np.log(med)
    xi = np.log(np.maximum(np.arange(n), 0.5))
    out = np.interp(xi, x, y)
    near = x <= x[0] + math.log(FLOOR_SLOPE_SPAN)
    if near.sum() >= 4:
        # the line through the blocks read nearest the bottom, carried down from where it is: its slope where it stands
        # clear of the blocks' scatter (three standard errors), from flat to 1/f^2 (never rising: a floor that falls
        # toward the bass is carried flat, which reads it high, not low); else flat at their mean. (From the first block
        # alone, one spectrum's median scatters by a sixth, and the hiss with it where the skirts cover most of the band.)
        (b, a), cov = np.polyfit(x[near], y[near], 1, cov=True)
        if abs(b) > 3.0 * math.sqrt(max(float(cov[0, 0]), 0.0)):
            slope = float(np.clip(b, -2.0, 0.0))
            y0 = float(np.mean(y[near]) + slope * (x[0] - np.mean(x[near])))
        else:
            slope, y0 = 0.0, float(np.mean(y[near]))
        below = xi < x[0]
        out[below] = y0 + slope * (xi[below] - x[0])
    return np.exp(out) / M._median_factor(sp.averages)


SKIRTS_KEPT = 4                     # the last few spectra's skirt masks kept (both channels of two readings): the program's own choice
_skirts_kept: "_OrderedDict[tuple, tuple]" = _OrderedDict()
_skirts_kept_lock = _threading.Lock()


def _line_skirts(sp: M.Spectrum, mains: float, f0: Optional[float] = None, top_hz: float = 3000.0, skirts: Optional[list] = None) -> np.ndarray:
    """The bins a line's leakage reaches: every mains multiple (to top_hz) and harmonic of f0, its lobe, and every bin
    where the lines' modelled skirts together (each the window's own spectrum at the line's offset between the bins,
    scaled to its peak, its image at the negative frequency with it) stand over SKIRT_OVER of the noise floor there,
    however far that is. The floor is read from the blocks' medians with the lines (and then their skirts) left out, so
    a skirt that fills the bins beside its line is judged against the noise past it, not against itself (a ring 8 to 48
    bins out was skirt, and a 32-bin cap left a tone between bins lifting the 1 kHz density to 580 nV/rtHz for 10.3).
    For reading noise between lines. `skirts`: a list the modelled skirts (V^2 per bin) are appended to.

    Kept for a spectrum whose content is unchanged (SKIRTS_KEPT of them, keyed on its bins' bytes and everything else
    the mask is made from), and handed out as copies: a re-analysis of the same capture worked the window's leakage out
    over every bin twice a line again (some twenty million offsets a channel at a million points with nineteen lines)."""
    h = _hashlib.blake2b(digest_size=16)
    for a in (sp.pwr, sp.amp):
        h.update(np.ascontiguousarray(a, dtype=float).tobytes())
    key = (h.digest(), len(sp.pwr), sp.window, int(sp.nfft), int(sp.fs), float(sp.bin_hz), sp.averages,
           float(mains or 0.0), float(f0 or 0.0), float(top_hz))
    with _skirts_kept_lock:
        hit = _skirts_kept.get(key)
        if hit is not None:
            _skirts_kept.move_to_end(key)
    if hit is None:
        hit = _line_skirts_made(sp, mains, f0, top_hz)
        with _skirts_kept_lock:
            _skirts_kept[key] = hit
            while len(_skirts_kept) > SKIRTS_KEPT:
                _skirts_kept.popitem(last=False)
    mask, skirt = hit
    if skirts is not None and skirt is not None:
        skirts.append(skirt.copy())
    return mask.copy()


def _line_skirts_made(sp: M.Spectrum, mains: float, f0: Optional[float], top_hz: float) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """_line_skirts worked out: (the mask, the modelled skirts or None where no floor could be read)."""
    lobe = M._LOBE.get(sp.window, 2)
    n = len(sp.pwr)
    lines = []
    if mains:
        lines += [k * mains for k in range(1, int(top_hz / mains) + 1)]
    if f0:
        lines += [h * f0 for h in range(1, int(0.45 * sp.fs / f0) + 1)]
    peaks = []
    lobes = np.zeros(n, dtype=bool)
    lobes[:lobe + 1] = True                               # DC's own lobe
    for f in lines:
        k0 = int(round(f / sp.bin_hz))
        a, b = max(k0 - lobe, 1), min(k0 + lobe + 1, n)
        if b <= a:
            continue
        k = a + int(np.argmax(sp.pwr[a:b]))
        peaks.append(k)
        lobes[max(k - lobe, 0):k + lobe + 1] = True
    floor = _block_floor(sp, lobes)
    if floor is None:
        return np.ones(n, dtype=bool), None
    # the skirts of the lines that stand over the floor (a line under it has none worth a bin)
    skirt = np.zeros(n)
    idx = np.arange(n)
    nfft = sp.nfft
    for k in peaks:
        if float(sp.pwr[k]) <= 10.0 * float(floor[k]):
            continue
        frac = abs(M.tone_offset(sp.amp, k, sp.window, nfft))
        peak = float(sp.pwr[k]) / max(float(M.leak_ratio(sp.window, nfft, frac)) ** 2, 1e-12)      # the line's power on a bin

        def leak(d):
            # the window's leakage at the transform's own length (far out, 10000 bins of 32768, a Kaiser or Rectangle
            # skirt is 1.4 times the long-window one in power, and what was left of it read as hiss), the larger of the
            # line's two possible sides, its offset's sign being lost
            return np.maximum(M.leak_ratio(sp.window, nfft, d - frac), M.leak_ratio(sp.window, nfft, d + frac))

        # the line and its image both leak (far from a low line, through Rectangle, the two together are four times
        # the line's own skirt): bin i is |i - k| from the line and i + k from its image. Both are whole numbers of
        # bins under n + k, so the leak is worked out once for each and indexed (half the work of reading it twice)
        lm = leak(np.arange(n + k))
        skirt += (lm[np.abs(idx - k)] + lm[idx + k]) ** 2 * peak
    mask = lobes.copy()
    for _ in range(4):                                    # the floor read again with the skirts left out, till it holds
        new = lobes | (skirt > SKIRT_OVER * floor)
        if np.array_equal(new, mask) and _ > 0:
            break
        mask = new
        floor = _block_floor(sp, mask)
        if floor is None:
            return np.ones(n, dtype=bool), None
    return mask, skirt


HISS_MASKED_MAX = 0.5               # the hiss is read where no more than this share of the band's bins lies under a line's skirt (nor of the hiss is the floor put there)


def hiss_between(sp: M.Spectrum, mains: float, lo: float, hi: float, wt: str,
                 lines: Optional[Tuple[np.ndarray, list]] = None) -> Tuple[Optional[float], bool]:
    """The hiss: the band's power, weighted, with every mains multiple's lobe and skirt (as far as each reaches over the
    floor, _line_skirts) taken out and the noise floor under them (the blocks' medians around) put in their place. Taken
    as the band less the hum it left each line's skirt past its lobe in the hiss (6 to 26 dB high through Hann with a
    strong hum, 31 through Rectangle). (power V^2 or None, covered): None and True where the skirts cover over
    HISS_MASKED_MAX of the band, or the floor put under them would be over that share of the hiss, so there is too
    little floor left to read it. `lines`: (mask, skirts) as _line_skirts(sp, mains, None, HUM_TOP_HZ, skirts) gave
    them, where the caller has built them already."""
    g = M.weighting_gain(wt, sp.f)
    band = (sp.f >= lo) & (sp.f <= hi)
    if not band.any():
        return None, False
    if lines is not None:
        mask, skirts = lines
    else:
        skirts = []
        mask = _line_skirts(sp, mains, None, HUM_TOP_HZ, skirts) if mains else np.zeros(len(sp.f), dtype=bool)
    under = band & mask
    if under.sum() > HISS_MASKED_MAX * band.sum():
        return None, True
    # the skirts left in the clear bins (each under SKIRT_OVER of the floor, but over thousands of bins through Kaiser 7
    # a strong hum's added 0.7 dB, and lifted the floor put under the lines) are taken off as modelled
    left = skirts[0] if skirts else np.zeros(len(sp.pwr))
    floor = _block_floor(M.Spectrum(sp.f, sp.amp, np.maximum(sp.pwr - left, 0.0), sp.fs, sp.window, sp.averages), mask, sloped=True)
    if floor is None:
        return None, True
    clear = band & ~mask
    noise = float((sp.pwr * g)[clear].sum())
    noise = max(noise - float((left * g)[clear].sum()), 0.5 * noise)
    put = float((floor * g)[under].sum())
    if put > HISS_MASKED_MAX * (noise + put):
        return None, True           # most of the hiss would be the floor put under the skirts, not read (a pink hiss's bass)
    return noise + put, False


def density_bins(sp: M.Spectrum, mains: Optional[float] = None, f0: Optional[float] = None,
                 other: Optional[float] = None, mask: Optional[np.ndarray] = None) -> Dict[str, np.ndarray]:
    """The bins each noise density point is read from (noise_density): {"100": mask, ...}, the third octave round it with
    the lines' lobes and skirts left out; none for a point at or past 0.45 of the rate. `mask`: _line_skirts(sp, mains,
    f0) where the caller has built it already."""
    mask = _line_skirts(sp, mains or 0.0, f0) if mask is None else mask
    if other:
        mask = mask | _line_skirts(sp, other)
    return {str(int(f)): (sp.f >= f / 2 ** (1 / 6)) & (sp.f < f * 2 ** (1 / 6)) & ~mask
            for f in DENSITY_AT if f < sp.fs * 0.45}


def noise_density(sp: M.Spectrum, ext_gain_db: float = 0.0, mains: Optional[float] = None, f0: Optional[float] = None,
                  other: Optional[float] = None, bins: Optional[Dict[str, np.ndarray]] = None) -> dict:
    """The noise's spectral density, nV/sqrt(Hz), at 100 Hz, 1 kHz and 10 kHz: the median bin over a third of an octave
    around each, with the bins within a lobe of a mains multiple (`mains`) or of a tone f0 and its harmonics left out
    first (a line's skirt lifted the 100 Hz median by up to x5 before), null where fewer than DENSITY_CLEAN_BINS are
    left; and the same divided by the external gain (a device's gain typed under Display), which refers it to the
    device's input at 1 kHz only, where that gain is stated (a stage's gain at 100 Hz and 10 kHz is not the 1 kHz
    figure: a phono stage's is 13 dB off either way). `other`: the mains read at the other nominal (the check says so),
    whose multiples are left out too (the 100 Hz density read the 100 Hz line's skirt). "atHw" and "inputHw": each
    figure's 95 % half-width (from the clean bins and the averages), which sets how finely it is printed (density_step).
    `bins`: density_bins(sp, mains, f0, other) already worked out (the leakage message reads the same bins; working
    them out twice doubled the time of a Level & distortion analysis at a million points)."""
    out = {"at": {}, "input": {}, "atHw": {}, "inputHw": {}}
    for key, m in (density_bins(sp, mains, f0, other) if bins is None else bins).items():
        f = float(key)
        k = int(m.sum())
        if k < DENSITY_CLEAN_BINS:
            out["at"][key] = None
            out["input"][key] = None
            out["atHw"][key] = None
            out["inputHw"][key] = None
            continue
        d = density_nv(float(np.median(sp.pwr[m])) / M._median_factor(sp.averages), sp.bin_hz)        # median -> mean
        # the estimate's 95 % half-width, nV/sqrt(Hz): the median of k bins scatters by noise_rel_sd in power, half
        # that in amplitude (a handful of bins at one average reads anywhere from 0.7 to 2 times the truth)
        hw = 1.96 * M.noise_rel_sd(sp.window, k, sp.averages) / 2 * d
        out["at"][key] = num(d, 3)
        out["atHw"][key] = num(hw, 2)
        out["input"][key] = num(density_input(d, ext_gain_db, f), 3)
        out["inputHw"][key] = num(hw / 10 ** (ext_gain_db / 20), 2) if ext_gain_db and f == 1000 else None
    return out


def density_nv(power_per_bin: float, bin_hz: float) -> float:
    """A noise density, nV/sqrt(Hz), from a bin's mean power (V^2): the one scaling, for the power average's density
    (noise_density) and the cross-correlated one (xcorr_noise)."""
    return math.sqrt(max(power_per_bin, 0.0) / bin_hz) * 1e9


def density_input(d: Optional[float], ext_gain_db: float, f: float) -> Optional[float]:
    """The density referred to the device's input, at 1 kHz only, where an external gain is typed (else None)."""
    return d / 10 ** (ext_gain_db / 20) if d is not None and ext_gain_db and f == 1000 else None


# ---- The leakage message [design F4/F5 4]: a flag on a reading, never a change to it -----------------------------------

WINDOW_TITLES = {v: k for k, v in WINDOW_KEYS.items()}
LEAK_WORDS = "limited by the window's leakage"
_READING_NAMES = {"thdn": "THD+N", "hiss": "Hiss", "density:100": "Noise spectral density at 100 Hz",
                  "density:1000": "Noise spectral density at 1 kHz", "density:10000": "Noise spectral density at 10 kHz"}


def reading_name(key: str) -> str:
    """A reading's name in the leakage message: THD+N, H3, Hiss, Noise spectral density at 1 kHz."""
    return _READING_NAMES.get(key, key)


def tone_phase(block: np.ndarray, f: float, fs: int) -> float:
    """The phase of a tone A cos(2 pi f t + phase) at the block's first sample (radians), from the block's transform
    at f through Hann (whose own leakage at f from the image is far under the tone)."""
    return float(np.angle(dft_at(np.asarray(block, dtype=float), f, fs)))


# The readings that sum their bins (a band's noise): the leakage message tests them on the sums over their bins, the
# others (a harmonic's few bins, a density's median) bin by bin (measure.leakage_limited's combine)
LEAK_SUMMED = ("thdn", "hiss")


def leak_limited(sp: M.Spectrum, tone_hz: Optional[float], tone_power: float, reads: Dict[str, tuple],
                 phase: Optional[float] = None) -> Dict[str, dict]:
    """Which readings are limited by the window's leakage [design F4/F5 4]: for each, {name: (the bins it takes, the
    floor read there, V^2 a bin[, the power gain the reading gives each of those bins])}, the gains being a summed
    reading's own weighting and notch (THD+N's, the hiss's): its leak and its floor are summed through them as the
    reading sums its bins (a Q 3 notch takes a tone's near skirt down by tens of dB; the program's own reading of "in
    those bins"). measure.leakage_limited with the largest tone at its fitted frequency (bins,
    fractional), its power and, where the reading has it, its fitted phase (else the most the tone and its image can
    leak together), through the spectrum's own window at its own length. The tone's own main lobe (and a bin past it),
    and its image's, are the tone, not its leakage: a reading's bins there are left out of the test. A reading that sums
    its bins (LEAK_SUMMED) is tested on the sums, the others bin by bin. {name: {"leakDbc": the leak, dB under the tone,
    and "floorDbc": the floor, likewise, each a bin ("per": "bin", the bin the leak is most in) or summed over the bins
    read ("per": "band")}} for the limited ones only."""
    out: Dict[str, dict] = {}
    if not tone_hz or not math.isfinite(float(tone_hz)) or not tone_power > 0 or sp.bin_hz <= 0:
        return out
    t = float(tone_hz) / sp.bin_hz
    lv = 10.0 * math.log10(float(tone_power))
    own = M._LOBE.get(sp.window, 2) + 1
    w_, s1_ = M._applied(sp.window, sp.nfft)
    enbw_db = 10.0 * math.log10(len(w_) * float(np.dot(w_, w_)) / (s1_ * s1_))     # as measure.leakage_limited's power scale
    for name, rd in reads.items():
        bins, floor = rd[0], rd[1]
        gains = rd[2] if len(rd) > 2 else None
        bins = np.asarray(bins, dtype=float)
        keep = (np.abs(bins - t) > own) & (np.abs(bins + t) > own)
        bins = bins[keep]
        if not len(bins) or not (isinstance(floor, (int, float)) and floor > 0):
            continue
        fl = 10.0 * math.log10(float(floor))
        summed = name in LEAK_SUMMED
        if summed and gains is not None:
            gains = np.broadcast_to(np.asarray(gains, dtype=float), keep.shape)[keep]
            if not float(np.sum(gains)) > 0:
                continue
            # the bound and the exact leak, each bin's through the reading's own gain there, against the floor summed
            # through the same gains
            cut = fl - M.LEAK_MARGIN_DB + enbw_db
            bound = M.leak_bound(sp.window, sp.nfft, bins - t) + M.leak_bound(sp.window, sp.nfft, bins + t)
            if lv + 10.0 * math.log10(max(float(np.sum(bound * bound * gains)), 1e-300) / float(np.sum(gains))) <= cut:
                continue
            chk = M.leakage_limited(sp.window, sp.nfft, t, lv, bins, fl, scale="power", tone_phase=phase, combine="each")
            lk_w = float(np.sum(10.0 ** (chk.leak_db / 10.0) * gains))
            fl_w = 10.0 * math.log10(float(floor) * float(np.sum(gains)))
            if lk_w > 0 and 10.0 * math.log10(lk_w) > fl_w - M.LEAK_MARGIN_DB:
                out[name] = {"leakDbc": num(10.0 * math.log10(lk_w) - lv, 1), "floorDbc": num(fl_w - lv, 1), "per": "band"}
            continue
        # first a bound (measure.leak_bound, at least the tone's and its image's leak together, whatever the phase): a
        # bin it keeps under the floor less the margin cannot be limited, and a sum it keeps under the floors' sum less
        # the margin cannot be either. Those are left out, which leaves every flag and figure as the exact test gives
        # them (the exact leak over every THD+N bin was most of the leakage message's time at a million points)
        cut = fl - M.LEAK_MARGIN_DB + enbw_db
        bound = M.leak_bound(sp.window, sp.nfft, bins - t) + M.leak_bound(sp.window, sp.nfft, bins + t)
        if summed:
            if lv + 10.0 * math.log10(max(float(np.sum(bound * bound)), 1e-300) / len(bins)) <= cut:
                continue
        else:
            bins = bins[lv + 20.0 * np.log10(np.maximum(bound, 1e-300)) > cut]
            if not len(bins):
                continue
        chk = M.leakage_limited(sp.window, sp.nfft, t, lv, bins, fl, scale="power", tone_phase=phase,
                                combine="sum" if summed else "each")
        if chk.any:
            fl_r = chk.floor_total_db if summed else fl
            out[name] = {"leakDbc": num(float(chk.worst_db) - lv, 1), "floorDbc": num(fl_r - lv, 1),
                         "per": "band" if summed else "bin"}
    return out


def largest_tone(sp: M.Spectrum, fund_hz: float, fund_power: float, fund_half_hz: float) -> Optional[Tuple[float, float]]:
    """The largest tone in the spectrum where it is not the fundamental [design F4/F5 4]: (its frequency as fitted
    from the window's shape, measure.tone_offset; its power, its lobe summed round its peak bin, as the fundamental's
    is), for a line whose lobe holds more than the fundamental's. Lines are compared by the power of their lobes, not
    their tallest bins (a line half a bin off peaks 1.4 dB under its power through Hann), and looked for wherever
    their lobe clears the fundamental's own: fund_half_hz is the fundamental's half-width (its lobe, or the spread it
    was summed over), not THD+N's notch, which can hold a separate, stronger line. None where the fundamental is the
    largest. The method is the program's own."""
    lobe = M._LOBE.get(sp.window, 2)
    p = sp.pwr
    if len(p) < 2 * lobe + 4 or sp.bin_hz <= 0:
        return None
    # each bin's lobe summed (bins lobe + 1 .. len - lobe - 2, as the peak's search took them)
    c = np.concatenate(([0.0], np.cumsum(p)))
    ks = np.arange(lobe + 1, len(p) - lobe - 1)
    sums = c[ks + lobe + 1] - c[ks - lobe]
    if fund_hz:
        # a lobe that reaches into the fundamental's (its lobe or spread, a bin spare) is the fundamental's
        sums = np.where(np.abs(ks * sp.bin_hz - float(fund_hz)) <= max(float(fund_half_hz or 0.0), lobe * sp.bin_hz)
                        + (lobe + 1) * sp.bin_hz, -np.inf, sums)
    i = int(np.argmax(sums))
    if not sums[i] > fund_power:
        return None
    # the line's peak bin within that lobe, and its lobe round it, as the fundamental's is read
    k0 = int(ks[i])
    k = k0 - lobe + int(np.argmax(p[k0 - lobe:k0 + lobe + 1]))
    k = min(max(k, lobe + 1), len(p) - lobe - 2)
    pk = float(p[k - lobe:k + lobe + 1].sum())
    if not pk > fund_power:
        return None
    u = M.tone_offset(sp.amp, k, sp.window, sp.nfft)
    return (k + u) * sp.bin_hz, pk


def leak_summary(sp: M.Spectrum, tone_hz: float, flags: Dict[str, dict]) -> Optional[dict]:
    """The leakage message a channel's readings carry: None where none is limited; else the readings named, the window,
    the tone, the largest leak into a bin (dB under the tone) and the floor where it is, and the words."""
    return _leak_message(WINDOW_TITLES.get(sp.window, sp.window), tone_hz, flags)


def leak_kept(lk: Optional[dict], keep) -> Optional[dict]:
    """A channel's leakage message with only the readings `keep(name)` holds, as those that are withheld after it was
    made (a channel the generator didn't play into, a signal with no tone) carry none [design F4/F5 4]: the same
    message where every reading stays, None where none does."""
    if not lk:
        return lk
    each = lk.get("each") or {}
    flags = {k: v for k, v in each.items() if keep(k)}
    if len(flags) == len(each):
        return lk
    return _leak_message(lk.get("window"), lk.get("toneHz"), flags)


def _leak_message(title: str, tone_hz: float, flags: Dict[str, dict]) -> Optional[dict]:
    """leak_summary's message, the window named by its title."""
    if not flags:
        return None
    # the most limited: the largest leak over its floor (a band's sums and a bin's levels are not one scale)
    worst = max(flags, key=lambda k: flags[k]["leakDbc"] - flags[k]["floorDbc"])
    names = [reading_name(k) for k in flags]
    lk, fl = flags[worst]["leakDbc"], flags[worst]["floorDbc"]
    per = flags[worst].get("per", "bin")
    where = (f"leaks up to {W.sig(lk, 3)} dBc a bin into the bins read, where the floor is {W.sig(fl, 3)} dBc a bin"
             if per == "bin" else
             f"leaks {W.sig(lk, 3)} dBc in all into the bins {reading_name(worst)} reads, where the floor there sums to "
             f"{W.sig(fl, 3)} dBc")
    text = (f"{', '.join(names)}: {LEAK_WORDS}. Through {title} the {W.hz(float(tone_hz))} tone {where} (a leak within "
            f"{M.LEAK_MARGIN_DB:g} dB of the floor or over it counts). The readings are as measured; a window with lower "
            "side lobes, or the tone on a bin, reads them clear of it")
    return {"readings": list(flags), "window": title, "toneHz": num(float(tone_hz), 4), "leakDbc": lk, "floorDbc": fl,
            "per": per, "marginDb": M.LEAK_MARGIN_DB, "each": flags, "text": text}


def floor_per_bin(sp: M.Spectrum, bins: np.ndarray) -> float:
    """The noise floor read in those bins, V^2 a bin: their median over the median-to-mean factor."""
    bins = np.asarray(bins)
    if not len(bins):
        return 0.0
    return float(np.median(sp.pwr[bins])) / M._median_factor(sp.averages)


NOISE_STATS_MIN = 4                # a noise reading of this many blocks or more says how they spread


def block_stats(blocks: np.ndarray, fs: int, win: str, lo: float, hi: float, wt: str,
                starts: Optional[Sequence[int]] = None, segments: Optional[Sequence[int]] = None) -> Optional[dict]:
    """The noise of each block on its own, in the band and weighting, dBV: the highest, the lowest, the mean and the
    standard deviation of a succession of noise readings (Metzler, AMH p.17). Noise that comes and goes (pops,
    crackle, a hum that beats) spreads them; steady hiss doesn't. None for fewer than NOISE_STATS_MIN blocks.
    Overlapping blocks (live, at the Faster hop) share frames, so their readings are correlated: `overlap` is the
    shared fraction and `effective` the blocks' effective number of averages for one bin of the spectrum, from the
    window's own overlap correlation (measure.effective_averages_of, the one definition of [design F4/F5 5]),
    `independent` that rounded. It is a bin's count: the broadband readings here are more correlated where blocks
    overlap heavily (8 rectangular blocks at 87.5 %: 1.97 for a bin, about 1.5 for the band's noise, simulated), and
    no count for them is worked out."""
    if len(blocks) < NOISE_STATS_MIN:
        return None
    v = np.array([_band_rms(M.spectrum(b - b.mean(), fs, win), lo, hi, wt) for b in blocks])
    ok = np.isfinite(v)
    v = v[ok]
    if len(v) < NOISE_STATS_MIN:
        return None
    nfft = blocks.shape[1]
    hop = block_hop(starts, segments, nfft)
    if starts and len(starts) == len(ok):
        # each pair of the readings kept at its own separation (measure.effective_averages_at)
        segs = segments_of(starts, segments)            # a run's records, each restarting at the same frames, kept apart
        eff = M.effective_averages_at(M._applied(win, nfft)[0], [s for s, k in zip(starts, ok) if k],
                                      [s for s, k in zip(segs, ok) if k])
    else:
        eff = M.effective_averages_of(M._applied(win, nfft)[0], hop, int(len(v)))
    out = {"n": int(len(v)), "max": num(float(v.max()), 2), "min": num(float(v.min()), 2), "mean": num(float(v.mean()), 2),
           "sd": num(float(v.std(ddof=1)), 2), "overlap": num(1.0 - hop / nfft, 3) if hop < nfft else 0.0,
           "effective": num(eff, 3), "independent": max(1, int(round(eff)))}
    return out


def noise_detected(blocks: np.ndarray, fs: int, lo: float, hi: float, wt: str, kind: str,
                   starts: Optional[Sequence[int]] = None, segments: Optional[Sequence[int]] = None) -> Dict[str, Optional[float]]:
    """The noise as a quasi-peak or an average-responding meter reads it (Noise & hum's Detector), from the blocks
    rebuilt into the contiguous records they came from (contiguous_records), each through the band and the weighting:
    {"Mean", "Highest"} for the quasi-peak (its mean reading and the most it reached), {"Mean"} for the average; {} for
    RMS (the band's RMS is the reading). None in place of a record too short."""
    if kind not in ("Quasi-peak", "Average"):
        return {}
    recs = [M.band_signal(r, fs, lo, hi, wt) for r in contiguous_records(blocks, starts, segments)]
    reads = ("Mean", "Highest") if kind == "Quasi-peak" else ("Mean",)
    out = {}
    for rd in reads:
        v = M.detector_level_records(recs, fs, kind, rd)
        out[rd] = num(v, 3) if v is not None else None
    return out


def noise_input_text(s: dict) -> Optional[str]:
    """What the device's input saw while its noise was read, in words (Noise & hum's setting), None when not stated."""
    g = s.get("noise") or {}
    how = g.get("input", "Not stated")
    if how == "Shorted":
        return "the device's input shorted"
    if how == "Terminated":
        return f"the device's input terminated by {float(g.get('inputOhms') or 0):g} Ω"
    if how == "Generator, silent":
        pad = pad_db(s)
        return "the device's input on the analyzer's silent outputs (100 Ω a leg" + (f", through the {pad:g} dB attenuator" if pad else "") + ")"
    return None


def analyse_noise(raw: Raw, s: dict) -> dict:
    g = s["noise"]
    fs = raw.fs
    win = WINDOW_KEYS[g["win"]]
    lo, hi = band_of(g, fs)
    band_has_bins(g, fs, int(raw.arrays["L"].shape[1]))
    wt = weighting_of(g, s)
    sps, chans, hums = {}, {}, {}
    short = []                                             # channels whose record was too short for the quasi-peak meter
    wide_hi = min(80000.0, math.floor(0.45 * fs / 1000.0) * 1000.0)
    starts, segments = raw.meta.get("block_starts"), raw.meta.get("block_segments")    # where each block sits in its record
    mains_used: Dict[str, Optional[float]] = {}
    found: Dict[str, Optional[float]] = {}                 # the mains as the signal shows it, None where no multiple stands clear
    leak_in: Dict[str, tuple] = {}                         # per channel: the mains lines' mask and the density's bins
    for c in "LR":
        blocks = raw.arrays[c].astype(float)
        sp = M.average_spectra(list(blocks), fs, win, "power", exp_weights(g, len(blocks))) if len(blocks) > 1 else M.spectrum(blocks[0], fs, win)
        # live blocks at the Faster hop overlap: the noise statistics (the density's median, the hum gates, the spur
        # thresholds) take the Welch count, not N (the density read 0.5 dB low at 128k)
        effective_averages(sp, starts, segments, exp_weights(g, len(blocks)))
        sps[c] = sp
        rms = _band_rms(sp, lo, hi, wt)
        # the multiples sought at the mains as it is, not as the project says it (E5): measured from the spectrum where
        # a multiple stands clear, else the nominal
        found[c] = measured_mains(sp, float(g["mains"]))
        mains_here = found[c] or float(g["mains"])
        mains_used[c] = mains_here
        lines = hum_lines(sp, mains_here)
        # the largest line that stands clear; none where none does (the largest of three noise readings said "+5.7 dB
        # above the noise" on noise alone)
        big = max((l for l in lines if l["clear"]), key=lambda l: l["dbv"], default=None)
        # the mains lines' lobes and skirts, built once: the density's bins, the hiss and the leakage message below all
        # read the noise between the same lines (the program's own reuse)
        hm_skirts: list = []
        hm = _line_skirts(sp, mains_here, None, HUM_TOP_HZ, hm_skirts)
        d_bins = density_bins(sp, mains_here, mask=hm)   # the density's bins, read again by the leakage message below
        hs = hum_split(sp, mains_here, lo, hi, wt)
        hums[c] = hs
        total = 10 ** (rms / 10)
        hiss, covered = hiss_between(sp, mains_here, lo, hi, wt, (hm, hm_skirts)) if not hs.get("coarse") else (total, False)
        dets = noise_detected(blocks, fs, lo, hi, wt, g.get("detector", "RMS"), starts, segments)
        det = dets.get(g.get("qpRead", "Mean") if g.get("detector") == "Quasi-peak" else "Mean")
        read = det if det is not None else rms             # the figure the SNRs are taken from: the chosen meter's
        if g.get("detector") == "Quasi-peak" and det is None:
            short.append(c)
        chans[c] = {"rms": num(rms, 3), "unweighted": num(_band_rms(sp, lo, hi, "none"), 3), "a": num(_band_rms(sp, lo, hi, "A"), 3),
                    "c": num(_band_rms(sp, lo, hi, "C"), 3), "itu468": num(_band_rms(sp, lo, hi, "468"), 3),
                    "dc_mv": num(1000 * float(np.mean(blocks)), 3), "lines": lines,
                    # three bands, unweighted, whatever the page's own: the audio band, the same with hum left out, and wide
                    "oob": out_of_band(sp, hi, None, mains_here),
                    "bands": {"audio": num(_band_rms(sp, 20.0, min(20000.0, fs / 2), "none"), 2),
                              "noHum": num(_band_rms(sp, 400.0, min(20000.0, fs / 2), "none"), 2),
                              "wide": num(_band_rms(sp, 10.0, wide_hi, "none"), 2)},
                    # hum: every multiple of the mains that stands clear, together; hiss: the rest of the band
                    "hum": num(M.db_power(hs["power"]), 2) if hs["power"] > 0 else None, "hiss": num(M.db_power(hiss), 2) if hiss else None,
                    # why the hiss is a dash: the hum's skirts through this window cover the band
                    "hissCovered": bool(covered),
                    "humShare": num(hs["power"] / total, 4) if total > 0 else None, "humLines": hs["lines"],
                    # a kind only where hum is a real share of the band, or a line stands well clear: a hair of hum on hiss says nothing
                    "humKind": hum_kind(hs) if (total > 0 and hs["power"] / total >= 0.1) or any(l["above"] >= 15 for l in hs["lines"]) else None,
                    "humCoarse": bool(hs.get("coarse")),
                    "biggestLine": big, "snr": num(float(g["snrRef"]) - read, 3), "spurs": spurs(sp, None, mains_here),
                    "detected": det, "detectedMean": dets.get("Mean"), "detectedHighest": dets.get("Highest"),
                    "blocks": block_stats(blocks, fs, win, lo, hi, wt, starts, segments),
                    "density": noise_density(sp, float(g.get("extGain") or 0.0), mains_here, bins=d_bins)}
        leak_in[c] = (hm, d_bins)          # for the leakage message, made once the mains is settled (below)
    floors = own = settle = outs = None
    if "F6L" in raw.arrays:
        floors, own = {}, {}
        for r in ST.RANGES:
            if f"F{r}L" not in raw.arrays:
                continue
            fsp = {c: M.spectrum(raw.arrays[f"F{r}{c}"].astype(float), fs, "hann") for c in "LR"}
            floors[str(r)] = {c: num(_band_rms(fsp[c], lo, hi, wt), 2) for c in "LR"}
            # the same floors as a baseline keeps them: 20 Hz to 20 kHz, unweighted and A-weighted, whatever this run's band
            own[str(r)] = {c: {"flat": num(_band_rms(fsp[c], 20.0, min(20000.0, fs / 2), "none"), 2),
                               "a": num(_band_rms(fsp[c], 20.0, min(20000.0, fs / 2), "A"), 2)} for c in "LR"}
            if f"S{r}L" in raw.arrays:
                # how long the inputs took to settle after the change to this range, counted from the change: the
                # driver's wait, the time to the stream's start and the lead-in included (only the wait, before)
                settle = settle or {}
                at = (raw.meta.get("settle_since_s") or {}).get(str(r), raw.meta.get("settle_s"))
                settle[str(r)] = {c: num(settling_time(raw.arrays[f"S{r}{c}"], fs, float(at or 0.0)), 2) for c in "LR"}
    if raw.meta.get("output_ranges"):
        # the outputs' own noise per output range: what the inputs read with the outputs silent on that range (20 Hz to
        # 20 kHz, unweighted), and the outputs alone with the inputs' floor on the run's range taken off as powers, where
        # they stand a dB clear of it (None: under the inputs' floor)
        outs = {}
        base_floor = (own or {}).get(str(raw.meta["input_range"])) or {}
        for r in raw.meta["output_ranges"]:
            if f"O{r}L" not in raw.arrays:
                continue
            osp = {c: M.spectrum(raw.arrays[f"O{r}{c}"].astype(float), fs, "hann") for c in "LR"}
            outs[str(r)] = {}
            for c in "LR":
                tot = _band_rms(osp[c], 20.0, min(20000.0, fs / 2), "none")
                fl = (base_floor.get(c) or {}).get("flat")
                alone = 10 * math.log10(10 ** (tot / 10) - 10 ** (fl / 10)) if fl is not None and tot - fl >= 1.0 else None
                outs[str(r)][c] = {"total": num(tot, 2), "alone": num(alone, 2)}
    newest = int(raw.arrays["L"].shape[0]) - 1 if raw.meta.get("live") else 0           # live: the newest block, not the oldest
    first = {c: raw.arrays[c][newest].astype(float) for c in "LR"}
    # a project set to the other nominal: the mains read at 50 Hz while the project says 60 (or the reverse), and none at
    # the project's in either input, is said, and the hum read at the project's mains withheld where the other's lines
    # stand (it read "hiss, with no hum to speak of" on noise that was all 50 Hz hum); never applied silently
    other = OTHER_NOMINAL.get(float(g["mains"]))
    mains_checks = []
    if other is not None and all(found[c] is None for c in "LR"):
        seen = {c: measured_mains(sps[c], other, family=True) for c in "LR"}
        if not other_mains_held(raw.meta, float(g["mains"]), any(v is not None for v in seen.values())):
            seen = {c: None for c in "LR"}
        if any(v is not None for v in seen.values()):
            mo = next(v for v in seen.values() if v is not None)
            mains_checks.append({"level": "warn", "text": f"A line stands at {mo:.2f} Hz and none near {float(g['mains']):g} Hz: the mains here reads "
                                                         f"{other:g} Hz, where the project says {float(g['mains']):g}. Set Mains to {other:g} Hz (under Hum) "
                                                         "so its multiples are read as hum."})
        for c in "LR":
            if seen[c] is None:
                continue
            d_o = density_bins(sps[c], mains_used[c], other=seen[c])       # the density's bins now, the other's lines out
            leak_in[c] = (leak_in[c][0], d_o)
            chans[c].update({"hum": None, "hiss": None, "humShare": None, "humKind": None, "humLines": [], "lines": [], "biggestLine": None,
                             "humOther": num(seen[c], 3),     # the mains as the signal shows it, at the other nominal
                             "spurs": spurs(sps[c], None, mains_used[c], other=seen[c]),
                             "density": noise_density(sps[c], float(g.get("extGain") or 0.0), mains_used[c], other=seen[c],
                                                      bins=d_o)})
            hums[c] = dict(hums[c], lines=[])
    # the leakage message, from the readings that stand once the mains is settled and from the bins they were read
    # from: the hiss withheld under the other nominal carries none, and the density its final bins [design F4/F5 4;
    # design 0 rule 2]
    for c in "LR":
        sp, blocks = sps[c], raw.arrays[c]
        hm, d_bins = leak_in[c]
        # the leakage message [design F4/F5 4] where a tone stands clear in the band: the hiss and the noise density
        # against its leakage through the window at its fitted frequency (the band's own reading holds the whole tone,
        # leakage and all, so it is not one; nor is the hiss where the tone is not a mains line it leaves out). A flag:
        # the readings stay as read
        lk_msg = None
        # the largest tone in the capture [design F4/F5 4], not in the band summed: the density is read at fixed
        # frequencies whatever the band (a 40-80 Hz band lost the message on the 1 kHz density beside a 1000.37 Hz
        # tone). From 10 Hz or the window's lobe past DC, whichever is higher, but never above the band's own lower
        # edge (at 4096 points through Hann the lobe past DC reaches 35 Hz), to half the rate: a tone over 0.45 x the
        # rate is captured, and leaks into the bins read below it
        clear_t, hz_t, _ = peak_clear(sp, min(lo, max(FMIN, (M._LOBE.get(sp.window, 2) + 1) * sp.bin_hz)), fs / 2,
                                      by_lobe=True)
        if clear_t and hz_t:
            k_t, lob = int(round(hz_t / sp.bin_hz)), M._LOBE.get(sp.window, 2)
            f_t = (k_t + M.tone_offset(sp.amp, k_t, sp.window, sp.nfft)) * sp.bin_hz
            p_t = float(sp.pwr[max(k_t - lob, 1):k_t + lob + 1].sum())
            reads = {}
            if chans[c].get("hiss") is not None:
                # the bins the hiss sums (hiss_between's: the band less the mains lines' lobes and skirts); a tone in
                # them is in the hiss whole, its leakage with it, and moves it by nothing
                h_clear = (sp.f >= lo) & (sp.f <= hi) & ~hm & (sp.f > 0)
                if not h_clear[k_t]:
                    hb = np.flatnonzero(h_clear)
                    reads["hiss"] = (hb, floor_per_bin(sp, hb), M.weighting_gain(wt, sp.f[hb]))   # as the hiss weights them
            for key, m in d_bins.items():
                if ((chans[c].get("density") or {}).get("at") or {}).get(key) is not None:
                    b_ = np.flatnonzero(m)
                    reads["density:" + key] = (b_, floor_per_bin(sp, b_))
            ph_t = tone_phase(blocks[0], f_t, fs) if len(blocks) == 1 else None
            lk_msg = leak_summary(sp, f_t, leak_limited(sp, f_t, p_t, reads, ph_t))
        chans[c]["leakLimited"] = lk_msg
    cycle = mains_cycle({c: raw.arrays[c] for c in "LR"}, fs, float(g["mains"]), {c: hums[c]["lines"] for c in "LR"})
    for c in "LR":
        chans[c]["humPp"] = cycle["pp"].get(c) if cycle["locked"] else None
    res = {"meas": "noise", "fs": fs, "mainsHz": cycle["hz"] if cycle["locked"] else None, "bandsWide": [10.0, wide_hi], "band": [lo, hi], "weighting": g["weight"], "weightingUser": g.get("weightUser") == "On", "weightingUserName": user_curve_name(g, s), "window": g["win"],
            "averages": int(raw.arrays["L"].shape[0]), "inputRange": raw.meta["input_range"], "overloaded": raw.meta["overloaded"],
            "overloadedBlocks": raw.meta.get("overloaded_blocks"),
            **averaging_figures(sps["L"], int(raw.arrays["L"].shape[0])),      # [design F4/F5 5], as Level & distortion's
            "windowCosts": M.window_costs(win, sps["L"].nfft).to_json(),       # [design F4/F5 2]: the window in use, at its length
            "channels": chans, "floors": floors, "floorsOwn": own, "settleS": settle, "outputsOwn": outs, "mains": g["mains"],
            "mainsUsed": {c: num(v, 3) for c, v in mains_used.items()},        # the frequency the multiples were sought at, per channel
            "mainsFound": {c: num(v, 3) for c, v in found.items()},             # the mains as the signal shows it, null where no multiple stands clear
            "grade": g.get("grade", "Level"), "snrRef": float(g.get("snrRef") or 0.0),
            "loadOhms": raw.meta.get("load_ohms") or None,       # the load the run was made with: the window's watts use it
            "loadTolPct": load_tol_pct(s) or None,
            "densityOffsetDb": num(-10 * math.log10(M.enbw_at(win, sps["L"].nfft) * sps["L"].bin_hz), 3),
            "graph": {"spectrum": spectrum_graph(sps, fs, s.get("_zoom"), g.get("fscale") == "Linear"), "bands": band_graph(sps, fs, int(g.get("rta", 3)), g.get("rtaBase", "Base 10")),
                      "waveform": waveform_graph(first, fs, dc_removed=True),
                      "envelope": envelope_graph(first, fs),
                      "mains": cycle,
                      "spectrogram": spectrogram_graph(raw.arrays, fs, win, starts, segments)},
            "inputCondition": noise_input_text(s),
            # signal to noise against the device's rated output (Project page), as a spec states it: "S/N @ rated power"
            "rated": rated_text(s), "ratedDbv": num(rated_dbv(s), 3) if rated_dbv(s) is not None else None,
            "snrRated": {c: (num(rated_dbv(s) - (chans[c]["detected"] if chans[c].get("detected") is not None else chans[c]["rms"]), 2)
                             if rated_dbv(s) is not None and chans[c].get("rms") is not None else None) for c in "LR"},
            "detector": "RMS" if short else g.get("detector", "RMS"), "qpRead": g.get("qpRead", "Mean") if g.get("detector") == "Quasi-peak" and not short else None,
            "detectorAsked": g.get("detector", "RMS"),
            "summary": W.minus(
                (("S/N " + " / ".join("—" if chans[c].get("snr") is None else f"{chans[c]['snr']:.1f}" for c in "LR") + " dB against "
                  + snr_ref_words(float(g.get("snrRef") or 0.0), rated_dbv(s), rated_text(s)) + " · noise ")
                 if g.get("grade") == "S/N against the reference" else "Noise ")
                + ({"Quasi-peak": "(quasi-peak) ", "Average": "(average) "}.get(g.get("detector"), "") if all(chans[c].get("detected") is not None for c in "LR") else "")
                + " / ".join("—" if (v := chans[c]['detected'] if chans[c].get('detected') is not None else chans[c].get('rms')) is None
                             else f"{v:.1f}" for c in "LR") + " dBV"
                + (", " + noise_input_text(s) if noise_input_text(s) else "")),
            "checks": mains_checks + ([{"level": "bad", "text": "The input clipped: choose a higher input range."}] if raw.meta["overloaded"] else [])
            + ([{"level": "warn", "text": f"The quasi-peak meter needs 2 s of continuous record and this run's longest holds "
                                          f"{max(len(r) for r in contiguous_records(raw.arrays['L'], starts, segments)) / fs:.2f} s "
                                          "(FFT size x averages, each frame once): the noise figure, the SNRs and the limit read RMS instead."}] if short else [])
            + band_checks(g, fs) + out_of_band_checks(chans)}
    if xcorr_chosen("noise", s) and raw.arrays["L"].shape[0] > 1:
        xcorr_noise(res, raw, s, win, lo, hi, wt, sps, leak_in)
    return res


# -- Cross-correlation averaging (app.xcorr), Noise & hum: figures added beside an ordinary run of both inputs ----------
XCORR_WHY = {"levels differ": "the two inputs' levels differ", "phases differ": "the two inputs' shared part is not in phase",
             "reversed": "the two inputs' shared part is reversed (one input upside down)",
             "nothing on one input": "one input carries nothing",
             "no splitter": "this run was not made with the splitter acknowledged at its start",
             "overloaded": "an input overloaded", "too few": "too few bins and averages for a figure that holds",
             "not made": "the ordinary figure was not made"}
XCORR_REASONS = {"levels differ": "levels-differ", "phases differ": "phases-differ", "reversed": "phases-differ",
                 "nothing on one input": "levels-differ", "nothing shared stands clear": "nothing-shared",
                 "too poor to compare": "nothing-shared", "no splitter": "no-splitter"}
XCORR_LIVE_WORDS = "Cross-correlation is read when the run is made: continuous mode shows the ordinary average of each input."
XCORR_STEPS = ("Connect one output of the device to IN L and to IN R, with a splitter.", "Leave nothing else on the inputs.")
# what the splitter's stop leaves changed on the bench: a Test sequence asks for it back before its next ordinary step
XCORR_BACK = {"kind": "splitter", "text": "Take the splitter out and put the inputs back as the hookup has them, then Continue.",
              "done": "Done: inputs put back", "head": "put the inputs back as the hookup has them",
              "steps": ["Take the splitter out.", "Put the inputs back as the hookup has them."]}


def xcorr_chosen(meas: str, s: dict) -> bool:
    """Whether a run of `meas` is made with Cross-correlation: Noise & hum, the choice taken, more than one average, the
    analyzer's own inputs reading (not a converter project's digital source)."""
    g = (s or {}).get(meas) or {}
    return meas == "noise" and g.get("avgType") == XC.NAME and int(g.get("avg") or 1) > 1 and not ST.dac_digital(s)


def _xcorr_check_entry(member: dict) -> dict:
    """The check "One signal on both inputs" as the result's checks list holds it (id xcorr.same)."""
    ck = member.get("check") or {}
    oc, why = ck.get("outcome"), ck.get("reason") or ""
    fig = (f" (IN R against IN L over the band: {W.fixed(ck['levelDb'], 2, signed=True)} dB)"
           if ck.get("levelDb") is not None else "")
    figs = ["noise", "snr", "density:1000", "xnoise", "xsnr", "xdensity"]
    if oc == "agrees":
        return {"level": "ok", "id": "xcorr.same", "outcome": "noted", "reason": "agrees", "affects": [],
                "text": f"The signal agrees with the splitter acknowledged at the run's start: both inputs carry one signal{fig}."}
    if oc == "nothing to go by":
        more = (" (it stands clear, but too little to compare its phase)" if why == "too poor to compare" else "")
        return {"level": "warn", "id": "xcorr.same", "outcome": "cannot tell", "reason": "nothing-shared", "affects": figs,
                "text": f"Nothing the two inputs share stands clear enough of their own noise{more}{fig}, so the signal can't "
                        "show the splitter: the cross-correlated figures rest on the splitter acknowledged at the run's start."}
    if oc == "withheld":
        return {"level": "warn", "id": "xcorr.same", "outcome": "cannot tell", "reason": "no-splitter", "affects": figs,
                "text": "This run was not made with the splitter acknowledged at its start: the cross-correlated figures are "
                        "withheld; the ordinary figures of each input stand."}
    return {"level": "bad", "id": "xcorr.same", "outcome": "failed", "reason": XCORR_REASONS.get(why, "levels-differ"),
            "affects": figs, "text": f"The signal contradicts the splitter: {XCORR_WHY.get(why, why)}{fig}. The cross-correlated "
                                     "figures are withheld; the ordinary figures of each input stand."}


def _xcorr_fig(name: str, unit: str, fg: dict, greater: bool = False) -> dict:
    out = {"name": name, "unit": unit, "value": fg["value"], "sigma": fg["sigma"], "bound": fg["bound"],
           "power": fg["power"], "sd": fg["sd"], "dof": fg.get("dof"), "withheld": fg.get("withheld")}
    if greater and fg["bound"] == "<":
        out["bound"] = ">"
    return out


def _xcorr_trace(res: dict, x: XC.Cross) -> None:
    """The cross-spectrum's magnitude and the residual unshared noise alone would leave, as the spectrum's columns
    (Xmx, Xmn, Xav; Xres): one more trace and its dashed line."""
    sp = (res.get("graph") or {}).get("spectrum")
    if not isinstance(sp, dict) or "fmin" not in sp:
        return
    fmax = float(sp.get("fmax") or x.fs / 2)
    sp["Xmx"], sp["Xmn"], sp["Xav"] = columns(x.f, x.magnitude_db(), fmax, int(sp.get("cols") or COLS),
                                              float(sp.get("fmin") or FMIN), bool(sp.get("lin")))
    sp["Xres"] = columns(x.f, x.residual_db(), fmax, int(sp.get("cols") or COLS), float(sp.get("fmin") or FMIN),
                         bool(sp.get("lin")))[2]


def xcorr_noise(res: dict, raw: Raw, s: dict, win: str, lo: float, hi: float, wt: str, sps: dict, leak_in: dict) -> None:
    """Noise & hum's cross-correlated figures, added to its ordinary result in place: the noise over the band and
    through the weighting the page's RMS reading sums (band_bins), SNR against the page's reference from it, and the
    density at 1 kHz over the density's own bins with its scaling and referral (density_nv, density_input); each the
    real-part sum of the cross-spectrum with its standard deviation (app.xcorr). Made only from a run stamped as made
    with the splitter (the prompt at its start: meta xcorrSplit); withheld where an input overloaded, where the
    ordinary figure was not made, or where too few bins and averages are summed for a figure that holds. Live: a note."""
    g = s["noise"]
    if raw.meta.get("live"):
        res["xcorr"] = {"live": True, "words": XCORR_LIVE_WORDS}
        res["checks"].append({"level": "ok", "id": "xcorr.live", "outcome": "noted", "reason": "live", "affects": [], "text": XCORR_LIVE_WORDS})
        return
    stamp = raw.meta.get("xcorrSplit")
    blocks = int(raw.arrays["L"].shape[0])
    member = {"inputs": ["IN L", "IN R"], "averages": blocks, "kSigma": XC.K_SIGMA, "measuredAt": XC.MEASURED_SIGMA,
              "minDof": XC.MIN_DOF, "splitter": stamp if isinstance(stamp, dict) else None, "figures": {}}
    res["xcorr"] = member
    if not stamp:
        member.update(shown=False, restsOnHookup=False, withheld=XCORR_WHY["no splitter"], check={"outcome": "withheld", "reason": "no splitter"})
        res["checks"].insert(0, _xcorr_check_entry(member))
        return
    sp = sps["L"]
    eff = float(getattr(sp, "effective", None) or blocks)
    x = XC.Cross(list(raw.arrays["L"].astype(float)), list(raw.arrays["R"].astype(float)), float(raw.fs), win, eff)
    ck = XC.check_band(x, lo, hi)
    shown = ck["outcome"] in ("agrees", "nothing to go by")
    member.update(effectiveAverages=num(eff, 3), window=win, shown=shown, restsOnHookup=ck["outcome"] == "nothing to go by",
                  withheld=None if shown else XCORR_WHY.get(ck.get("reason"), ck.get("reason")),
                  check={k: ck.get(k) for k in ("outcome", "how", "levelDb", "phaseDeg", "coherence", "commonZ", "reason", "phaseTolDeg") if k in ck})
    res["checks"].insert(0, _xcorr_check_entry(member))
    _xcorr_trace(res, x)
    if not shown or len(x.f) != len(sp.f):
        return
    over = bool(res.get("overloaded") or res.get("overloadedBlocks"))
    L = res["channels"]["L"]

    def made(key: str, bins, gain, scale, unit: str, name: str, ordinary, greater: bool = False) -> dict:
        r = x.band(bins, gain)
        dof = r["bins"] * eff
        if over:
            fg = {"value": None, "sigma": None, "bound": None, "power": r["p"], "sd": r["sd"], "withheld": XCORR_WHY["overloaded"]}
        elif ordinary is None:
            fg = {"value": None, "sigma": None, "bound": None, "power": r["p"], "sd": r["sd"], "withheld": XCORR_WHY["not made"]}
        elif dof < XC.MIN_DOF:
            fg = {"value": None, "sigma": None, "bound": None, "power": r["p"], "sd": r["sd"], "withheld": XCORR_WHY["too few"]}
        else:
            fg = XC.figure(r["p"], r["sd"], scale)
        fg["dof"] = round(dof, 1)
        return _xcorr_fig(name, unit, fg, greater)

    band, gain = band_bins(x.f, lo, hi, wt)
    nf = made("noise", band, gain, None, "dBV", "Noise (band, weighting), RMS (cross-correlated)", L.get("rms"))
    member["figures"]["noise"] = nf
    ref = float(g.get("snrRef") or 0.0)
    sn = dict(nf, value=round(ref - nf["value"], 3) if nf["value"] is not None else None)
    if sn["bound"] == "<":
        sn["bound"] = ">"
    # (the page's own SNR is taken from the chosen meter's reading: beside a quasi-peak or average one this says RMS)
    sn["name"] = "SNR (cross-correlated)" if res.get("detector", "RMS") == "RMS" else "SNR, RMS noise (cross-correlated)"
    sn["unit"] = "dB"
    member["figures"]["snr"] = sn
    dm = (leak_in.get("L", (None, {}))[1] or {}).get("1000")
    if dm is not None:
        k = int(np.count_nonzero(dm))
        binhz = float(x.f[1])
        ordinary = ((L.get("density") or {}).get("at") or {}).get("1000")
        fg = made("density", dm, None, lambda p: 20 * math.log10(density_nv(p / max(k, 1), binhz)), "nV/√Hz",
                  "Noise spectral density at 1 kHz (cross-correlated)", ordinary)
        if fg["value"] is not None:
            fg["value"] = round(10 ** (fg["value"] / 20), 3)                       # nV/sqrt(Hz), as the ordinary one
            fg["input"] = num(density_input(fg["value"], float(g.get("extGain") or 0.0), 1000.0), 3)
        member["figures"]["density"] = fg
    t = member["figures"].get("noise")
    if t and t["value"] is not None:
        res["summary"] = W.minus(res["summary"] + f" · cross-correlated {'<' if t['bound'] else ''}{t['value']:.1f} dBV")


# -- Frequency response ----------------------------------------------------------------------------------------------------
def acquire_fr(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["fr"], wiring(s["path"])
    fs = qa.sample_rate
    chans = w["channels"]
    drive, dbv, gain = _drive_and_level(ctx, "fr", PROBE_HZ, chans)
    extra = {"drive": drive, "load_ohms": load_ohms(s)}
    if g["method"] == "Stepped":
        pts = distinct_bins(step_points(g, "fr"), fs, 32768)
        rng = g["range"]
        if rng != "Auto":
            _set_range(ctx, int(rng))
        _emphasis_top(ctx, "fr", dbv, max(pts))
        res = SW.frequency_sweep(qa, pts, dbv, n=32768, channels=chans, input_range="auto" if rng == "Auto" else int(rng),
                                 gain_guess_db=gain, dwell_s=float(g["dwell"]), keep_raw=True, should_stop=ctx.should_stop,
                                 stop_level_dbv=input_limit_dbv(s), stop_level_why=limit_words(s)[1], on_step=step_feed(ctx, first="gain"),
                                 levels=[dbv + e for e in emphasis_db(g, pts)] if g.get("emph") == "RIAA inv" else None,
                                 progress=lambda k, n, v: ctx.progress(k, n, f"{v:g} Hz"), prove=prove_of(s, PROBE_HZ if drive is not None else None))
        cancelled = bool(res.stopped and res.stopped.startswith("cancelled"))
        if cancelled and len(res.steps) < KEEP_STEPS:
            raise Cancelled(res.stopped)
        return _stepped_raw("fr", fs, res, dict({"method": "Stepped", "dbv": dbv, "channels": chans, "out_wiring": w["out"],
                                                 "in_wiring": w["in"], "cancelled": cancelled, "emph": g.get("emph", "None"), "emph_top": g.get("emphTop", "Unlimited"),
                                                 "stop_reason": res.stop_reason, "asked": [min(pts), max(pts)]}, **extra))
    f1, f2 = float(g["start"]), min(float(g["stop"]), fs * 0.49)
    periodic = g["method"] == "Noise" and g.get("periodic", "Periodic") == "Periodic"
    if periodic:
        nfft, navg = int(g["nfft"]), int(g["navg"])
        # navg noises, each played twice (settle, then read), and room for the analyzer's delay
        n = 2 * nfft * navg + SW.P.CHUNK_FRAMES
        n = -(-n // SW.P.CHUNK_FRAMES) * SW.P.CHUNK_FRAMES
        if n > MAX_FRAMES:
            raise MeasureError(f"block x averages x 2 is {n} frames; at most {MAX_FRAMES}: fewer averages or a smaller block")
        full, block, period = signals.periodic_noise(g["noise"], dbv, fs, nfft, f1, f2, navg, n)
    elif g["method"] == "Noise":
        nfft, navg = int(g["nfft"]), int(g["navg"])
        n = nfft * (navg + 1) // 2 + SW.P.CHUNK_FRAMES  # navg blocks overlapping by half, and room for the analyzer's delay
        n = -(-n // SW.P.CHUNK_FRAMES) * SW.P.CHUNK_FRAMES
        if n > MAX_FRAMES:
            raise MeasureError(f"block x averages is {n} frames; at most {MAX_FRAMES}")
        full, block = signals.noise(g["noise"], dbv, fs, n, f1, f2)
    else:
        n = int(g["len"])
        _emphasis_top(ctx, "fr", dbv, f2)
        full, block = signals.log_sweep(f1, f2, dbv, fs, n, fade_s=float(g["fade"]) / 1000.0,
                                        shape=(lambda f: emphasis_db(g, f)) if g.get("emph") == "RIAA inv" else None)
    what = "The noise" if g["method"] == "Noise" else "The sweep"

    def play():
        with acquiring(what.lower()):
            return qa.record_waveform(n, left=full if "L" in chans else None, right=full if "R" in chans else None)
    if g["range"] == "Auto" and drive is None:
        # at the generator's level the device's gain isn't known: a short piece of the stimulus on the top range finds
        # the range, rather than the whole of it played a range at a time up from the generator's level, each at a
        # level not known while the input clipped, and stops the run there where the whole would pass the limit
        rng = _fr_probe_range(ctx, g, dbv, f1, f2, n, chans, full, period if periodic else None)
    else:
        rng = _range_for(qa, g["range"], dbv + gain)
    while True:
        ctx.progress(0, 1, "Playing noise" if g["method"] == "Noise" else "Sweeping")
        _set_range(ctx, rng)
        rec = play()
        if not (rec.overloaded and g["range"] == "Auto" and rng < SW.P.INPUT_RANGES_DBV[-1]):
            break
        # clipped, so its level isn't known: played once more on the top range, which reads it (stopped there past the
        # limit), then on the range it needs; stopped at the clip where a part's rating holds the level
        stop_past_or_clipped(s, rec, fs, what, "play it again on a higher input range", reread=True)
        replaced(rec)
        rng = reread_on_top(ctx, play, rng, what)
        ctx.check()
    arrays = {"stim": (period if periodic else block).astype(np.float32), "L": rec.left.astype(np.float32), "R": rec.right.astype(np.float32)}
    stim_rms = float(np.sqrt(np.mean(np.asarray(block, dtype=float) ** 2)))        # the stimulus's own RMS: its peaks reach a sine's at the level
    extra["stim_rms_dbv"] = round(20 * math.log10(stim_rms), 3) if stim_rms > 0 else None
    sweeps = int(g.get("sweeps") or 1) if g["method"] == "Chirp" else 1
    over = rec.overloaded
    if sweeps > 1:
        # the same sweep again and again: the recordings' mean is what everything is worked out from (noise falls 3 dB
        # a doubling), and each one is kept, to compare them (the coherence)
        ls, rs = [rec.left.astype(np.float32)], [rec.right.astype(np.float32)]
        for k in range(1, sweeps):
            ctx.check()
            # not played again past the limit, nor after one that clipped, whose level isn't known
            stop_past_or_clipped(s, rec, fs, f"Sweep {k} of {sweeps}", "sweep again")
            ctx.progress(k, sweeps, f"Sweep {k + 1} of {sweeps}")
            with acquiring(f"sweep {k + 1} of {sweeps}"):
                rec = qa.record_waveform(n, left=full if "L" in chans else None, right=full if "R" in chans else None)
            over = over or rec.overloaded
            ls.append(rec.left.astype(np.float32))
            rs.append(rec.right.astype(np.float32))
        arrays.update(Ls=np.stack(ls), Rs=np.stack(rs))
        arrays["L"], arrays["R"] = arrays["Ls"].mean(axis=0), arrays["Rs"].mean(axis=0)
    extra = dict(extra, sweeps=sweeps)
    return Raw("fr", fs, arrays,
               dict({"method": g["method"], "f1": f1, "f2": f2, "dbv": dbv, "channels": chans, "input_range": qa.input_range,
                     "noise": g["noise"] if g["method"] == "Noise" else None, "nfft": int(g["nfft"]) if g["method"] == "Noise" else None,
                     "navg": int(g["navg"]) if g["method"] == "Noise" else None,
                     "fade_s": float(g["fade"]) / 1000.0 if g["method"] == "Chirp" else None,
                     "periodic": periodic,
                     "output_range": qa.output_range, "overloaded": over, "out_wiring": w["out"],
                     "in_wiring": w["in"], "emph": g.get("emph", "None") if g["method"] == "Chirp" else "None",
                     "emph_top": g.get("emphTop", "Unlimited") if g["method"] == "Chirp" else "Unlimited"}, **extra))


FR_PROBE_FRAMES = 32768         # the piece of a sweep or noise played on the top range to find an Auto range, at 48 kHz


def _fr_probe_range(ctx: Ctx, g: dict, dbv: float, f1: float, f2: float, n: int, chans: str, full: np.ndarray,
                    noises: Optional[np.ndarray] = None) -> int:
    """Auto, a Chirp or Noise response at the generator's level: a short piece read on the top input range, which it
    doesn't clip, gives the range its peak needs, and stops the run there, before the whole plays, where the whole
    would put more at the device's output than input_limit_dbv (read as the parts check after the run reads it), or
    where the piece itself does or clipped. Chirp: a short sweep over the same band at the same level and shape.
    Noise: a piece of `full`, the very noise the run plays, that holds its loudest fifth of a second; for Periodic
    noise (`noises`, count x period) it starts where one of its noises plays the second time, so its first period
    read is that noise round once more. A short sweep crosses each frequency too quickly to read what the whole will
    (an inverse-RIAA one 4 dB under, a sharp peak in the device's response rung up less), and through such a peak
    other stretches of a noise read louder than the piece: for a Chirp and Periodic noise the device's response read
    from the piece gives what the whole will put out (_whole_top). Plain noise has no response read from its piece:
    its piece alone is read. A sweep or noise whose level comes out higher after all is read again on the top range
    (reread_on_top)."""
    qa = ctx.qa
    s = ctx.settings
    fs = qa.sample_rate
    lead = signals.lead_frames(fs)
    m = min(n, FR_PROBE_FRAMES * max(1, fs // 48000))
    at = None
    if g["method"] == "Noise":
        if noises is not None:
            per = int(noises.shape[1])
            m = max(m, per)                            # a whole period read, after the lead-in settles the device
            starts = [lead + (2 * k + 1) * per for k in range(len(noises))]      # each noise's second time through
        else:
            starts = list(range(lead, lead + n - m + 1, SW.P.CHUNK_FRAMES))
        starts = [a for a in starts if a + m + lead <= len(full)] or [lead]
        at = _loudest_piece(full, fs, m, starts)
        x = np.array(full[at - lead:at + m + lead], dtype=float)
        what = "A short piece of the noise"
    else:
        x, _ = signals.log_sweep(f1, f2, dbv, fs, m, fade_s=float(g["fade"]) / 1000.0,
                                 shape=(lambda f: emphasis_db(g, f)) if g.get("emph") == "RIAA inv" else None)
        what = "A short sweep at the run's level"
    ctx.check()
    ctx.progress(0, 1, f"Setting the input range: {what[0].lower() + what[1:]} on {SW.P.INPUT_RANGES_DBV[-1]:+d} dBV")
    _set_range(ctx, SW.P.INPUT_RANGES_DBV[-1])

    def held(rec):
        """Raises where the run ends at this piece, the whole of it not played."""
        stop_past_or_clipped(s, rec, fs, what, "play the whole of it")
        # what the whole would reach, from the inputs that read the load (against the right input, IN R reads the device's)
        ins = [rec.left] + ([rec.right] if g.get("ref") != "Right input" else [])
        lim = input_limit_dbv(s)
        part, why = parts_limit(s)
        limit = why if part is not None and part <= lim + 1e-9 else f"the {lim:+.1f} dBV there that the analyzer's inputs allow"
        if g["method"] == "Chirp":
            # the short sweep crosses each frequency too quickly for its own RMS to stand for the whole, which dwells on
            # each: an inverse-RIAA one read 4 dB under the whole, and a sharp peak in the device's response (a resonance,
            # Q 8 at 60 Hz) rings up less in it, 3 dB less in its peak. The response the short sweep gives tells both
            top = _whole_top(full, x[lead:lead + m], ins, fs, n, m // 64, m - m // 4)
            noun = "sweep"
        elif noises is not None:
            per = int(noises.shape[1])
            j = (at - lead) // (2 * per)                    # the noise whose second time through the block starts with
            top = _whole_top(full, noises[j], [y[:per] for y in ins], fs, n, per // 2)
            noun = "noise"
        else:
            top = 0.0
        if top > 0 and 20 * math.log10(top) > lim + 0.1:
            v = recorded_top_dbv(ins, fs)
            raise MeasureError(W.minus(f"{what} put {W.volts(10 ** (v / 20), 4)} RMS at the device's output; the whole {noun}, worked "
                                       f"out from what the device made of it, would put {W.volts(top, 4)} RMS "
                                       f"({20 * math.log10(top):+.1f} dBV) there, more than {limit}: the run stopped there "
                                       f"rather than play the whole of it. Lower the level."))
    with acquiring(what[0].lower() + what[1:], counts=False, again=LO.passes(held)):
        rec = qa.record_waveform(m, left=x if "L" in chans else None, right=x if "R" in chans else None)
    held(rec)
    return auto_range(qa, _peak_as_sine_dbv(rec))


def _whole_top(full: np.ndarray, stim: np.ndarray, ys, fs: int, n: int, pre: int, keep: Optional[int] = None) -> float:
    """The highest RMS (top_rms, volts) that playing `full` (lead-in + n + tail frames) would put on any of the inputs
    `ys`, worked out from a piece of it: `stim`, and what each input read of it, as long. The device's response is
    their ratio at every frequency `stim` holds, taken as at the band's edges outside it (the steps from one noise to
    the next play there too, and a device that lifts the lows, a phono stage, lifts them). `pre`: how much of the
    response comes before its delay (a periodic stimulus's response is round and round; a sweep's starts at once).
    `keep`: frames of it kept from there, the rest taken off: a log sweep's harmonics come out of it as responses of
    their own ahead of the device's, which round the end would add the distortion again (a clipping amplifier's whole
    sweep was worked out 1.3 dB over what it read)."""
    X = np.fft.rfft(np.asarray(stim, dtype=float))
    held = np.flatnonzero(np.abs(X) > 1e-3 * float(np.abs(X).max()))
    if not len(held):
        return 0.0
    edge = np.clip(np.arange(len(X)), held[0], held[-1])
    L = len(stim)
    lead = (len(full) - n) // 2
    played = signals.fade_ends(full, fs)
    top = 0.0
    for y in ys:
        Y = np.fft.rfft(np.asarray(y, dtype=float)[:L], L)
        R = Y[held] / X[held]
        H = np.interp(edge, held, R.real) + 1j * np.interp(edge, held, R.imag)
        H[0] = 0.0
        h = np.roll(np.fft.irfft(H, L), pre)          # the response's own delay, and the analyzer's, inside it
        if keep is not None:
            h[keep:] = 0.0
        top = max(top, _top_rms(_convolved(played, h)[pre + lead:pre + lead + n], fs))
    return top


def _loudest_piece(x: np.ndarray, fs: int, m: int, starts) -> int:
    """Of the m-frame pieces of x starting at `starts`, the start of the one holding x's loudest fifth of a second, read
    as top_rms reads (Hann windows a quarter of one apart)."""
    from qa403.analyzer import REACH_WINDOW_S
    sq = np.asarray(x, dtype=float) ** 2
    win = max(16, int(REACH_WINDOW_S * fs))
    if len(starts) == 1 or sq.size < win or m < win:
        return int(starts[0])
    w = np.hanning(win + 2)[1:-1]
    pos, energy = [], []
    for off in range(0, win, max(1, win // 4)):
        k = (sq.size - off) // win
        if k:
            pos.append(off + win * np.arange(k))
            energy.append(sq[off:off + k * win].reshape(k, win) @ w)
    pos, energy = np.concatenate(pos), np.concatenate(energy)
    order = np.argsort(pos)
    pos, energy = pos[order], energy[order]
    best, at = -1.0, int(starts[0])
    for a in starts:
        i0, i1 = np.searchsorted(pos, a), np.searchsorted(pos, a + m - win, side="right")
        if i1 > i0:
            e = float(energy[i0:i1].max())
            if e > best:
                best, at = e, int(a)
    return at


def _convolved(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """x convolved with h (len(x) + len(h) - 1 frames), a few hundred thousand frames at a time."""
    L = len(h)
    B = max(1 << 18, 4 * L)
    N = 1 << int(math.ceil(math.log2(B + L - 1)))
    Hf = np.fft.rfft(h, N)
    out = np.zeros(len(x) + L - 1)
    for i in range(0, len(x), B):
        seg = x[i:i + B]
        y = np.fft.irfft(np.fft.rfft(seg, N) * Hf, N)[:len(seg) + L - 1]
        out[i:i + len(y)] += y
    return out


def _interp_phase(f, phase_deg, at, reach: float = 1.05):
    """A wrapped phase at frequency `at`: unwrapped first, interpolated, wrapped again. Interpolated as it stood, a
    crossing of +/-180 between two points read any value between (an inverting device read -85 degrees at a mark)."""
    f = np.asarray(f, dtype=float)
    if len(f) == 0:
        return None
    ph = np.degrees(np.unwrap(np.radians(np.asarray(phase_deg, dtype=float))))
    v = _interp(f, ph, at, reach)
    return None if v is None else float((v + 180.0) % 360.0 - 180.0)


def _interp(f, y, at, reach: float = 1.05):
    """y at frequency `at`, log-interpolated; a point up to 5 % beyond the ends takes the end's value (a stepped
    sweep's tones sit on FFT bins, so its first tone may be 20.5 Hz rather than 20)."""
    f, y = np.asarray(f), np.asarray(y)
    if len(f) == 0:
        return None
    if at < f[0]:
        if at * reach < f[0]:
            return None
        at = f[0]
    if at > f[-1]:
        if at > f[-1] * reach:
            return None
        at = f[-1]
    return float(np.interp(np.log(at), np.log(f), y))


def _read_hz(f, at, reach: float = 1.05) -> Optional[float]:
    """The frequency _interp reads for `at`: `at` itself inside the points, the end point when `at` lies up to `reach`
    beyond it (a stepped sweep's first tone at 20.5 Hz is what 'at 20 Hz' then reads), None further out."""
    if len(f) == 0:
        return None
    lo, hi = float(f[0]), float(f[-1])
    if at < lo:
        return lo if at * reach >= lo else None
    if at > hi:
        return hi if at <= hi * reach else None
    return float(at)


def _read_at(f, nominal) -> dict:
    """{str(nominal): the frequency read} for each reading named for a frequency the points don't reach, so the reading
    can name where it was taken; empty where they do (within 0.01 %)."""
    out = {}
    for hz in nominal:
        rh = _read_hz(f, hz)
        if rh is not None and abs(rh / hz - 1.0) > 1e-4:
            out[f"{hz:g}"] = num(rh, 4)
    return out


def _legendre_chi2(x):
    """Legendre's chi, the sum over odd n of x^n / n^2, for 0 <= x <= 1 (chi2(1) = pi^2 / 8): the series where it
    converges fast, Landen's identity chi2(x) + chi2((1 - x) / (1 + x)) = pi^2 / 8 - ln x ln((1 - x) / (1 + x)) / 2
    above 0.5."""
    x = np.clip(np.asarray(x, dtype=float), 0.0, 1.0)
    n = np.arange(1, 120, 2, dtype=float)

    def series(v):
        return np.sum(v[..., None] ** n / n ** 2, axis=-1)

    hi = x > 0.5
    out = series(np.where(hi, 0.0, x))
    y = (1.0 - x[hi]) / (1.0 + x[hi])
    with np.errstate(divide="ignore", invalid="ignore"):
        lny = np.where(y > 0, np.log(np.where(y > 0, y, 1.0)), 0.0)
    out[hi] = math.pi ** 2 / 8.0 - 0.5 * np.log(x[hi]) * lny - series(y)
    return out


def _bode_weight(u):
    """The integral from 0 to u of ln coth(|v| / 2) dv, Bode's gain-phase weight: odd in u, +/- pi^2 / 4 at +/- infinity."""
    u = np.asarray(u, dtype=float)
    return np.sign(u) * (math.pi ** 2 / 4.0 - 2.0 * _legendre_chi2(np.exp(-np.abs(u))))


def _bode_phase(f, gain_db, k: int) -> float:
    """The phase a minimum-phase response would have at point k, from its level by Bode's gain-phase integral: the
    level's slope across the whole sweep, weighted by ln coth(|u| / 2) with u = ln(f / f_k), so the slope near point k
    counts most (a slope of 20 dB a decade throughout is 90 degrees, a rising level a lead). Beyond the sweep's ends
    the slope of its outermost half octave (at least its two outermost points) is taken to go on. The slope at point k alone overstates a resonance: a
    +12 dB bell of Q 2 at 700 Hz falls 32 dB a decade at 1 kHz but lags only 35 degrees there. 0 without a level."""
    if gain_db is None:
        return 0.0
    f, g = np.asarray(f, dtype=float), np.asarray(gain_db, dtype=float)
    if len(f) < 2 or len(g) != len(f) or not 0 <= k < len(f) or not f[k] > 0:
        return 0.0
    ok = np.isfinite(g) & np.isfinite(f) & (f > 0)
    if ok.sum() < 2:
        return 0.0
    order = np.argsort(f[ok], kind="stable")
    u = np.log(f[ok][order] / f[k])
    a = g[ok][order] * math.log(10.0) / 20.0                  # nepers
    du = np.diff(u)
    keep = du > 0
    if not keep.any():
        return 0.0
    w = _bode_weight(u)
    total = float(np.sum(np.diff(a)[keep] / du[keep] * np.diff(w)[keep]))
    half = 0.5 * math.log(2.0)

    def end_slope(sel):
        if sel.sum() < 2 or np.ptp(u[sel]) <= 0:
            return 0.0
        return float(np.polyfit(u[sel], a[sel], 1)[0])

    total += end_slope(u <= max(u[0] + half, u[1])) * (float(w[0]) + math.pi ** 2 / 4.0)       # at least the end's two points
    total += end_slope(u >= min(u[-1] - half, u[-2])) * (math.pi ** 2 / 4.0 - float(w[-1]))
    return math.degrees(total / math.pi)


def _phase_delay(f, phase_deg, anchor_hz: float = 1000.0, gain_db=None) -> list:
    """Phase delay in microseconds, -phi / omega: how late each frequency's own cycle arrives. The phase is unwrapped
    and its 2 pi branch anchored at the reference frequency: the point nearest anchor_hz is taken as within a lag of
    three quarters of a cycle and a lead of a quarter of the phase a minimum-phase response would have there, judged
    from the level across the sweep (_bode_phase, Bode's gain-phase integral; 0 where the level is flat or not given:
    the slope at the reference alone put a bell, a notch or a resonant low-pass just below it a whole cycle late). So an inverting stage (its phase
    right at the cut) reads half a cycle late whatever a hair of phase or of noise does, and a high-pass whose phase
    leads by more than a quarter cycle at the reference (a 2nd-order one below its corner) reads as the lead it is: a
    fixed window put the cut at +90 degrees and read it a whole cycle late. Unlike group delay it counts a constant
    phase shift too: an inverting stage reads as half a cycle late at every frequency."""
    f = np.asarray(f, dtype=float)
    if len(f) == 0:
        return []
    ph = np.degrees(np.unwrap(np.radians(np.asarray(phase_deg, dtype=float))))
    k = int(np.argmin(np.abs(np.log(np.maximum(f, 1e-9) / anchor_hz))))
    est = _bode_phase(f, gain_db, k)
    ph = ph - 360.0 * np.floor((ph[k] - est + 270.0) / 360.0)
    return [float(v) for v in -ph / (360.0 * np.maximum(f, 1e-9)) * 1e6]


def _delays_of(p: dict, fs: int, included: bool, anchor_hz: float = 1000.0) -> Tuple[list, list]:
    """(group delay, phase delay), microseconds per band, for a channel's response p ({f, phase, gain, delay, fitted}; the gain in dB sets the phase delay's branch). The
    stored phase keeps the device's own share of the delay (fitted less the analyzer's, which was removed), and a
    delay left in the phase aliases once it exceeds 1/(2 df) between bands (1 ms: 500 Hz; a bare loop with the delay
    Included read 765 us at 20 kHz for 965, a 1 ms device -731 us of group delay). So both are read from the phase with
    every fitted delay taken out, and the delay is added back as time: the device's own, and the analyzer's when the
    phase is shown with it Included."""
    f = np.asarray(p["f"], dtype=float)
    ph = np.asarray(p["phase"], dtype=float)
    if len(f) == 0:
        return [], []
    own = (p["fitted"] - p["delay"]) if p.get("fitted") is not None and p.get("delay") is not None else 0.0     # frames
    followed = None
    if p.get("fitted") is None and p.get("sparse"):          # a stepped sweep: no fit, the delay found from the tones
        tau, followed = _sparse_delay(f, ph)
        own = tau * fs
    res = (ph + 360.0 * f * own / fs + 180.0) % 360.0 - 180.0
    back = own / fs * 1e6 + ((p["delay"] or 0.0) / fs * 1e6 if included else 0.0)
    gd, pd = [v + back for v in _group_delay(f, res)], [v + back for v in _phase_delay(f, res, anchor_hz, p.get("gain"))]
    if followed is not None and not followed.all():
        # where the phase turns too far between neighbouring tones to be followed: NaN, not an aliased figure; the
        # group delay beside such a step, the phase delay beyond the first one out from the reference
        k = int(np.argmin(np.abs(np.log(np.maximum(f, 1e-9) / anchor_hz))))
        for i in range(len(f)):
            if (i > 0 and not followed[i - 1]) or (i < len(f) - 1 and not followed[i]):
                gd[i] = float("nan")
            if not followed[min(i, k):max(i, k)].all():
                pd[i] = float("nan")
    return gd, pd


EDGE_NEAR = 1.005                  # a point this close to 20 Hz or 20 kHz is read as at it (a stepped tone on an FFT bin)
EDGE_GAP_OCT = 0.25                # the band's end is interpolated only between points no further apart than this (octaves)


def _edge_values(f, y) -> dict:
    """{edge: y there} for the band's ends (20 Hz, 20 kHz) that lie between two neighbouring points no more than
    EDGE_GAP_OCT apart (the noise method's lowest FFT bins are 1/5 octave apart at 20 Hz): there the interpolation is a
    reading of the curve. Across a wider gap (a stepped sweep's 18.3 and 23 kHz tones, a third of an octave apart,
    where the converters roll off) it would be a straight line to a point outside the band, so the end is left out."""
    f = np.asarray(f, dtype=float)
    out = {}
    if len(f) < 2:
        return out
    for edge in (20.0, 20000.0):
        j = int(np.searchsorted(f, edge))
        if 0 < j < len(f) and f[j] / f[j - 1] <= 2.0 ** EDGE_GAP_OCT * (1 + 1e-9):
            out[edge] = float(np.interp(np.log(edge), np.log(f[j - 1:j + 1]), np.asarray(y, dtype=float)[j - 1:j + 1]))
    return out


MARK_REACH = 1.05                  # a mark that can't be read between two points reads a point this close to it, named


def _mark_at(f, hz: float):
    """(where a reading at `hz` is taken, the two points it falls between when it can't be). Between two points further
    apart than EDGE_GAP_OCT, one of them outside 20 Hz - 20 kHz, the straight line is no reading of the curve (as for
    the band's ends, _edge_values: a stepped sweep's 18.3 and 23 kHz tones put -0.295 dB at 20 kHz on a flat wire,
    from the converters' roll-off at 23 kHz): there the reading is the point within MARK_REACH of `hz`, which it then
    names, or nothing. Elsewhere `hz` itself."""
    f = np.asarray(f, dtype=float)
    if len(f) < 2:
        return float(hz), None
    j = int(np.searchsorted(f, hz))
    if not 0 < j < len(f):
        return float(hz), None
    lo, hi = float(f[j - 1]), float(f[j])
    if min(hz / lo, hi / hz) <= EDGE_NEAR or hi / lo <= 2.0 ** EDGE_GAP_OCT * (1 + 1e-9) or (_in_band(lo) and _in_band(hi)):
        return float(hz), None
    near = lo if hz / lo <= hi / hz else hi
    if max(near / hz, hz / near) <= MARK_REACH:
        return near, None
    return None, [lo, hi]


def _in_band(x: float) -> bool:
    """A point read as inside 20 Hz - 20 kHz: inside it, or within EDGE_NEAR of an end."""
    return 20.0 / EDGE_NEAR <= x <= 20000.0 * EDGE_NEAR


def _flat_span(f) -> Optional[list]:
    """The part of 20 Hz - 20 kHz a response's points are read over, [lo, hi] Hz: an end itself where a point comes
    within 0.5 % of it, or where it lies between two points close enough to interpolate (_edge_values), else the first
    and last point inside. None: none."""
    f = [float(x) for x in f]
    inside = [x for x in f if _in_band(x)]
    if not inside:
        return None
    edges = _edge_values(f, f)
    lo = 20.0 if (20.0 in edges or abs(math.log(inside[0] / 20.0)) <= math.log(EDGE_NEAR)) else inside[0]
    hi = 20000.0 if (20000.0 in edges or abs(math.log(inside[-1] / 20000.0)) <= math.log(EDGE_NEAR)) else inside[-1]
    return [num(lo, 4), num(hi, 4)]


def _flat_lo_hi(chans: dict, judged) -> str:
    """The flatness as its two figures, lowest and highest against the reference over the channels judged ("-2.954 /
    +0.000"): a roll-off on one side is not a ± figure."""
    lo = min(chans[c]["flatMin"] for c in judged if chans[c]["flatMin"] is not None)
    hi = max(chans[c]["flatMax"] for c in judged if chans[c]["flatMax"] is not None)
    return f"{(lo or 0.0) + 0.0:+.3f} / {(hi or 0.0) + 0.0:+.3f}"


def _span_words(span) -> str:
    """'20 Hz – 20 kHz', or the part of it read: '21.4 Hz – 18.9 kHz'."""
    def hz(x):
        return f"{x / 1000:.3g} kHz" if x >= 1000 else f"{x:.3g} Hz"
    return f"{hz(span[0])} – {hz(span[1])}"


SPARSE_STEP_DEG = 120.0       # a stepped sweep's phase turning more than this between neighbouring tones can't be told from its alias


def _sparse_delay(f, phase_deg) -> Tuple[float, Optional[np.ndarray]]:
    """A response read at sparse tones (a stepped sweep), which no impulse response gives a delay for: (the delay in
    seconds that best explains the phase's slope, and for each interval between neighbouring tones whether the phase
    with that delay taken out turns under SPARSE_STEP_DEG there, so it can be followed). The phase is followed up from
    the lowest tone, each step taken on the branch nearest the slope so far (the median of the last three steps', so one
    jump doesn't set the next; a 0.5 ms device turns 180 degrees between the 4 and 5 kHz tones of an ISO third series,
    which a plain unwrap read as no turn at all), and the delay is the least-squares slope of that. (0, None) where the
    tones aren't in rising order."""
    f, ph = np.asarray(f, dtype=float), np.asarray(phase_deg, dtype=float)
    if len(f) < 2 or not np.all(np.diff(f) > 0):
        return 0.0, None
    u = np.empty(len(f))
    u[0], slopes = ph[0], []
    for i in range(1, len(f)):
        pred = u[i - 1] + (float(np.median(slopes[-3:])) if slopes else 0.0) * (f[i] - f[i - 1])
        u[i] = pred + ((ph[i] - pred + 180.0) % 360.0 - 180.0)
        slopes.append((u[i] - u[i - 1]) / (f[i] - f[i - 1]))
    tau = float(-np.polyfit(f, u, 1)[0] / 360.0) if len(f) >= 3 else float(-slopes[-1] / 360.0)
    res = (ph + 360.0 * f * tau + 180.0) % 360.0 - 180.0
    return tau, np.abs((np.diff(res) + 180.0) % 360.0 - 180.0) < SPARSE_STEP_DEG


def _phase_at(p: dict, at: float) -> Optional[float]:
    """A channel's wrapped phase at `at` (_interp_phase); for a stepped sweep's sparse tones, interpolated with the delay
    found from the tones taken out and put back, and None between two tones whose phase can't be followed."""
    if p.get("fitted") is not None or not p.get("sparse"):
        return _interp_phase(p["f"], p["phase"], at)
    f, ph = np.asarray(p["f"], dtype=float), np.asarray(p["phase"], dtype=float)
    tau, followed = _sparse_delay(f, ph)
    if followed is None:
        return _interp_phase(f, ph, at)
    j = int(np.searchsorted(f, at))
    if 0 < j < len(f) and not np.isclose(f[j], at, rtol=1e-9) and not followed[j - 1]:
        return None
    v = _interp_phase(f, (ph + 360.0 * f * tau + 180.0) % 360.0 - 180.0, at)
    return None if v is None else float((v - 360.0 * at * tau + 180.0) % 360.0 - 180.0)


def _group_delay(f, phase_deg) -> list:
    """Group delay in microseconds, -dphi/domega, from the phase unwrapped first: a phase that wraps through +/-180
    (an inverting stage does it at once) would otherwise read as a spike of tens of milliseconds."""
    f = np.asarray(f, dtype=float)
    ph = np.degrees(np.unwrap(np.radians(np.asarray(phase_deg, dtype=float))))
    out = []
    for i in range(len(f)):
        a, b = max(0, i - 1), min(len(f) - 1, i + 1)
        out.append(-(ph[b] - ph[a]) / 360.0 / (f[b] - f[a]) * 1e6 if f[b] > f[a] else 0.0)
    return out


PASSBAND = (100.0, 10000.0)        # the band whose median gain the corners are read against (a decade about 1 kHz)
LOOP_STEP_DEG = 90.0         # two neighbouring points further apart in phase than this: what lies between them isn't known
LOOP_STEP_OCT = 1.1          # ... nor between two further apart than this
LOOP_GAP_DB = 6.0            # beside a point that isn't trusted the gain isn't known either: from this far under 0 dB it may have passed it
LOOP_LEFT_DB = 20.0          # ... and where a point is missing, from this far
LOOP_POSITIVE_DEG = 30.0     # the phase this near an odd half turn at the largest gain, over 0 dB: the feedback is positive there
LOOP_SPARSE_N = 6            # fewer points an octave than this where the gain crosses 0 dB: the phase between them is said to be assumed
LOOP_LEAD_DEG = 90.0         # a phase further ahead than this of what the gain accounts for: which turn it is in is in doubt ...
LOOP_BEHIND_DEG = 135.0      # ... and further than this near an odd half turn, or 90 more anywhere: it is a turn behind
LOOP_DELAY_DEG = 180.0       # a delay that alone turns the phase at the largest gain by more than this hides whole turns
LOOP_READ_DEG = 0.15         # a phase margin the curve between the points is further off than this by its own test isn't given ...
LOOP_READ_DB = 0.05          # ... nor a gain margin further off than this
LOOP_FINE_OCT = 1 / 96       # points further apart than this are joined by the curve through them, not by a straight line
LOOP_CHATTER_DB = 0.1        # the gain has crossed 0 dB once it is this far on the other side: noise about 0 dB is no crossover
BRANCH_FIT_DEG = 20.0        # Loop inversion on Automatic: the phase over the gain's own may stray this far from a delay's ...
BRANCH_EDGE_DEG = 25.0       # ... read where the slopes beyond the sweep, over the range they may have, move it no more than this
BRANCH_CLEAR_DEG = 45.0      # ... and with any of those slopes it stays this near one reading, and no nearer than this to the other
DELAY_FIT_DEG = 10.0         # what falls behind the gain's own phase is a delay's where it strays from a line no more than this, or a tenth of its fall
BRANCH_RANGE_DB = 60.0       # the points this far under the largest gain and nearer are the ones read
IR_EDGE = 0.15                     # the impulse and step views roll off as a Gaussian, -3 dB at 0.15 x the rate (as the
                                   # square wave's stimulus does): a flat device's step doesn't overshoot
IR_TOP = 0.35                      # ... and no higher than this fraction of the sweep's top: past the sweep there is nothing,
                                   # and that hard edge rang (a bare wire swept to 23 kHz at 192 kHz read 7.6 % overshoot)


def ir_edge_hz(fs: int, f2: Optional[float]) -> float:
    """Where the impulse and step views' Gaussian sits, -3 dB: IR_EDGE x the rate, or IR_TOP x the sweep's top when the
    sweep stops lower than that."""
    edge = IR_EDGE * fs
    if f2:
        edge = min(edge, IR_TOP * float(f2))
    return float(edge)


def gate_length_needed(fs: int, f1: float, f2: float) -> int:
    """The shortest sweep (frames, from ST.FR_LEN) whose harmonic echoes can be gated out of the response at this rate:
    the H2 echo has to sit 0.2 s or more before the peak (measure._gate_harmonics keeps half that), which is a time, so
    the frames needed double with the rate. 0 when none of the lengths offered is long enough."""
    if not (f2 > f1 > 0):
        return 0
    need = 0.2 * fs * math.log(f2 / f1) / math.log(2) + 2 * SWEEP_MARGIN
    for n in ST.FR_LEN:
        if n >= need:
            return int(n)
    return 0


SWEEP_HARMONICS = (2, 3, 4, 5)


def _tukey(m: int, a: float = 0.2) -> np.ndarray:
    w = np.ones(m)
    t = max(1, int(a * m / 2))
    r = 0.5 - 0.5 * np.cos(np.pi * np.arange(t) / t)
    w[:t], w[-t:] = r, r[::-1]
    return w


SWEEP_NOISE_CLEAR_DB = 10.0     # a harmonic in a band that holds a single reading counts only this far over the noise
                                # there (through a phono stage at 0.5 mV, 3 dB let noise through as "THD" all over
                                # the bottom of the band); wider bands need less, down to 3 dB
SWEEP_WORST_CLEAR_DB = 6.0      # "Worst THD from the sweep" is taken from bands whose THD is this far over the floor
SWEEP_ARTEFACT_CLEAR_DB = 10.0  # a harmonic is read from the sweep only this far above what the sweep's own band edges
                                # leave in its window. The sweep starts and stops, and that rings ahead of the main
                                # response, where the harmonics are looked for: a short sweep's harmonic windows sit
                                # close to it, and near the bottom of the band the "harmonic" was that ringing (on the
                                # bench a 0.34 s sweep at 192 kHz read THD -55 dB at 23 Hz through cables alone).


def sweep_harmonics(h: np.ndarray, fs: int, length_s: float, f1: float, f2: float, f: List[float], gain_db: List[float],
                    per_octave: int, ideal: Optional[np.ndarray] = None, shape=None) -> dict:
    """Harmonics against frequency from one log sweep (Farina): its k-th harmonic's impulse response lands
    length x ln(k) / ln(f2/f1) before the main one. Each is cut out with a flat-topped window reaching halfway to its
    neighbours, and its spectrum at k x f, against the fundamental's at f, is that harmonic's level when the device was
    driven at f, in dB. `gain_db` is the device's gain as it was measured (nothing subtracted from it: a target curve
    is not the device's output). `shape`, where the sweep was not flat, gives its level against frequency in dB (the
    inverse RIAA curve): the harmonic at k x f was made while the sweep played at f's level and comes out of the
    deconvolution divided by k x f's, so that difference is put back.

    A stretch after the main response, as long as the harmonic's own window and windowed the same, gives the noise
    there (the band's own, or the mean of its neighbours a third of an octave either way where that is more: one
    narrow band's noise is a single draw). A harmonic counts where it stands clear of it: by 3 dB where the band is
    wide enough to hold many independent readings, by up to 10 dB (SWEEP_NOISE_CLEAR_DB) at the bottom of the
    band, where it holds one and noise alone reaches 3 dB over its own average one time in seven. Cut the same way,
    a steady line (mains hum) reads the same in both and is not taken for a harmonic. `h` is the ungated impulse response, time 0 at index 0. `ideal` is the same from
    the stimulus played into itself (a perfect wire): what it shows in a harmonic's window is the sweep's own doing,
    and a harmonic counts only SWEEP_ARTEFACT_CLEAR_DB above that, as the device passes it at k x f; the floor
    returned is the higher of the two."""
    n = len(h)
    rr = math.log(f2 / f1)
    top = max(SWEEP_HARMONICS)
    tk = {k: length_s * math.log(k) / rr for k in range(1, top + 2)}
    span = int(0.5 * (tk[top + 1] - tk[top]) * fs)
    nfft = 1 << int(math.ceil(math.log2(max(4 * n // 8, 1 << 16))))
    freqs = np.fft.rfftfreq(nfft, 1 / fs)
    edge = 2 ** (1 / (2 * per_octave))
    fa, ga = np.asarray(f, dtype=float), np.asarray(gain_db, dtype=float)
    lf = np.log(fa)
    # the harmonic k of f: the sweep's level at k x f over its level at f, and the device's gain at k x f
    back = {k: (np.asarray(shape(k * fa), dtype=float) - np.asarray(shape(fa), dtype=float)) if shape is not None else np.zeros(len(fa))
            for k in SWEEP_HARMONICS}
    gk = {k: np.interp(np.log(k * fa), lf, ga) for k in SWEEP_HARMONICS}

    def band_amp(H, centre):
        m = (freqs >= centre / edge) & (freqs < centre * edge)
        return float(np.sqrt(np.mean(np.abs(H[m]) ** 2))) if m.any() else None
    q0 = int(0.15 * fs)                                    # the floor: a quiet stretch well after the main response
    room = n - int(round(tk[top + 1] * fs)) - q0           # ... and before the place of the first harmonic not read

    def quiet_spec(m):
        """The quiet stretch cut as a harmonic's window of m samples is; where the response is too short to hold one
        that long, the longest it holds, scaled as noise scales with a window's length."""
        q = max(min(m, room), min(m, 2 * span))
        return np.fft.rfft(h[q0:q0 + q] * _tukey(q), nfft) * math.sqrt(m / q)
    out = {"f": [num(x, 4) for x in fa]}
    total = np.zeros(len(fa))
    hidden = np.zeros(len(fa))                             # what the harmonics not claimed could still hold, re the fundamental
    seen_any = np.zeros(len(fa), dtype=bool)
    floor_db = [None] * len(fa)
    own = [None] * len(fa)                                 # the sweep's own leavings where the second harmonic is read
    for k in SWEEP_HARMONICS:
        c = n - int(round(tk[k] * fs))
        lo, hi = int(0.5 * (tk[k + 1] - tk[k]) * fs), int(0.5 * (tk[k] - tk[k - 1]) * fs)
        idx = np.arange(c - lo, c + hi) % n
        Hk = np.fft.rfft(h[idx] * _tukey(len(idx)), nfft)
        Hn = quiet_spec(len(idx))
        Hi = np.fft.rfft(ideal[idx] * _tukey(len(idx)), nfft) if ideal is not None and len(ideal) == n else None
        vals = []
        # What the perfect wire shows in this window, band by band, re a gain of 1. Its spectrum has deep, narrow nulls
        # that the real thing (the same ringing through the analyzer's own response) doesn't share, so each band takes
        # the most of its neighbours a third of an octave either way: on the bench one band in a null still read -62 dB.
        arts = [band_amp(Hi, k * centre) if Hi is not None else None for centre in fa]
        reach = max(1, per_octave // 3)
        arts = [max((a for a in arts[max(0, i - reach):i + reach + 1] if a), default=None) for i in range(len(arts))]
        nzs = [band_amp(Hn, k * centre) for centre in fa]
        near = [[v * v for v in nzs[max(0, i - reach):i + reach + 1] if v] for i in range(len(nzs))]
        nzs = [None if not v else math.sqrt(max(v * v, sum(nb) / len(nb))) for v, nb in zip(nzs, near)]
        seconds = len(idx) / fs
        for i, centre in enumerate(fa):
            ref = ga[i] - back[k][i]                       # what a level in this window is read against
            if centre * k * edge > min(f2 * 0.95, 0.45 * fs):
                vals.append(None)
                continue
            amp, nz = band_amp(Hk, k * centre), nzs[i]
            art = arts[i]
            # how many independent readings the band holds in this window, and so how far over the noise counts
            held = max(1.0, k * centre * (edge - 1 / edge) * seconds)
            clear = max(2.0, 10 ** (SWEEP_NOISE_CLEAR_DB / 10) / math.sqrt(held))
            if k == SWEEP_HARMONICS[0]:
                floor_db[i] = num(20 * math.log10(nz) - ref, 2) if nz else None
                if art:
                    own[i] = 20 * math.log10(art) + gk[k][i] - ref
            if not amp or (nz and amp ** 2 < clear * nz ** 2):
                # under the noise gate: the harmonic may hold up to (clear - 1) x the noise there, a bound on it
                if nz:
                    hidden[i] += (clear - 1.0) * nz ** 2 / 10 ** (ref / 10)
                vals.append(None)
                continue
            if art and 10 * math.log10(amp ** 2) - gk[k][i] < 20 * math.log10(art) + SWEEP_ARTEFACT_CLEAR_DB:
                # under the artefact gate (over the noise, so this bound is the larger): up to what the gate lets through
                hidden[i] += max(0.0, art ** 2 * 10 ** ((gk[k][i] + SWEEP_ARTEFACT_CLEAR_DB) / 10) - (nz ** 2 if nz else 0.0)) / 10 ** (ref / 10)
                vals.append(None)
                continue
            p = amp ** 2 - (nz ** 2 if nz else 0.0)
            total[i] += p / 10 ** (ref / 10)
            seen_any[i] = True
            vals.append(num(10 * math.log10(p) - ref, 2))
        out[f"h{k}"] = vals
    out["floor"] = [fl if o is None else num(o, 2) if fl is None else num(max(fl, o), 2) for fl, o in zip(floor_db, own)]
    out["thd"] = [num(10 * math.log10(total[i]), 2) if seen_any[i] and total[i] > 0 else None for i in range(len(fa))]
    # a bound on THD: what was found plus what every harmonic not claimed could hide (H2 to H5 within the sweep). The
    # floor alone (H2's window noise) was shown as '<' before, and each harmonic can hide (clear - 1) x its noise: the
    # true bound sat about 9 dB over it
    out["bound"] = [num(10 * math.log10(total[i] + hidden[i]), 2) if total[i] + hidden[i] > 0 else None for i in range(len(fa))]
    return out


def _slope_phase(f, gain_db) -> dict:
    """The phase, degrees, that a loop's gain accounts for by its slope alone (Bode's relation between gain and phase:
    -90 degrees for each 20 dB a decade it falls, weighed by how near in frequency the slope is), at points an even step
    of log frequency apart: {u: log f, own, lo, hi, slopeLo, slopeHi}. Beyond the sweep the slopes at its ends, each
    fitted over an octave of it, are taken to go on for two decades; `lo` and `hi` are the phase that one unit more of
    slope there (20 dB a decade) would add."""
    lf, a = np.log(f), np.asarray(gain_db, dtype=float) * math.log(10) / 20
    span = float(lf[-1] - lf[0])
    m = max(12, int(math.ceil(span / (math.log(2) / 48))))              # 48 steps an octave
    u = np.linspace(lf[0], lf[-1], m + 1)
    h = float(u[1] - u[0])
    au = np.interp(u, lf, a)
    k, pad = max(3, min(m // 3, int(round(math.log(2) / h)))), int(round(math.log(100) / h))
    s_lo, s_hi = float(np.polyfit(u[:k + 1], au[:k + 1], 1)[0]), float(np.polyfit(u[-k - 1:], au[-k - 1:], 1)[0])
    lag = np.abs(np.arange(1 - m - 2 * pad, m + 2 * pad)) * h
    mid = len(lag) // 2
    lag[mid] = 1.0                                                      # (its own step: the mean over it, below)
    w = -np.log(np.tanh(lag / 2))
    w[mid] = math.log(4 / h) + 1
    n = m + 2 * pad

    def phase(d):
        return np.degrees(np.array([float(np.dot(d, w[n - 1 - i:2 * n - 1 - i])) for i in range(pad, pad + m)]) / math.pi)
    lo, hi, inside = np.zeros(n), np.zeros(n), np.zeros(n)
    lo[:pad], hi[pad + m:], inside[pad:pad + m] = h, h, np.diff(au)
    lo, hi = phase(lo), phase(hi)
    return {"u": (u[:-1] + u[1:]) / 2, "own": phase(inside) + s_lo * lo + s_hi * hi, "lo": lo, "hi": hi, "slopeLo": s_lo, "slopeHi": s_hi}


def _loop_steps(f, ph, missing=(), trusted=None) -> Tuple[np.ndarray, np.ndarray]:
    """For each step between neighbouring points of a loop's response, whether the phase is known all the way across it,
    and, where a point is missing from it or isn't trusted, so that its gain isn't known there either, from how far under
    0 dB it may have passed it (dB; 0 elsewhere). The phase isn't known where the two
    points are more than LOOP_STEP_DEG apart; where the turn nearest to the one the phase has been making (degrees per
    hertz, the median over the octave before) is another than the shortest (a delay seen by tones too far apart); where
    they are further apart than LOOP_STEP_OCT; where a frequency that was played has no point there (`missing`: a tone that
    clipped or was left out, a point that held no figure); or beside a point the run's own test doesn't trust."""
    f = np.asarray(f, dtype=float)
    d = (np.diff(np.asarray(ph, dtype=float)) + 180.0) % 360.0 - 180.0
    gone = np.zeros(len(d))
    if trusted is not None:
        t = np.asarray(trusted, dtype=bool)
        gone[~(t[:-1] & t[1:])] = LOOP_GAP_DB
    for hz in missing:
        i = int(np.searchsorted(f, hz)) - 1
        if 0 <= i < len(d) and f[i] < hz < f[i + 1]:
            gone[i] = LOOP_LEFT_DB
    ok = (np.abs(d) <= LOOP_STEP_DEG) & (np.diff(np.log2(f)) <= LOOP_STEP_OCT) & (gone == 0)
    df = np.diff(f)
    seen: List[Tuple[float, float]] = []                   # (Hz, degrees per hertz) of the steps known so far
    for i in range(len(ok)):
        near = [r for x, r in seen if x >= seen[-1][0] / 2] if seen else []
        if len(near) < 3:
            near = [r for _, r in seen[-3:]]
        if ok[i] and near and round((float(np.median(near)) * df[i] - d[i]) / 360.0) != 0:
            ok[i] = False
        if ok[i]:
            seen.append((float(f[i]), float(d[i] / df[i])))
            if len(seen) > 400:
                seen = [s for s in seen if s[0] >= seen[-1][0] / 2] or seen[-3:]
    return ok, gone


def _loop_finer(lf, g, ph, known, gone) -> Tuple[np.ndarray, ...]:
    """A loop's response with points put in between its own where these are more than LOOP_FINE_OCT apart, along the curve
    through the six nearest: the straight line between two tones 1/12 octave apart cuts a resonance's corner by degrees.
    (log Hz, dB, degrees, known, gone, and for each step how far off the curve may be, dB and degrees: how far it lies from
    the one through the four nearest). Only over a run of steps whose phase is known and that are no wider than
    1/LOOP_SPARSE_N octave: elsewhere nothing says how the curve runs, and the points are joined straight."""
    h = np.diff(lf)
    usable = known & (h <= math.log(2) / LOOP_SPARSE_N * 1.001)
    m = np.where(usable, np.ceil(h / (LOOP_FINE_OCT * math.log(2)) - 1e-6), 1).astype(int)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], usable.astype(int), [0]])))
    first, count = np.zeros(len(h), dtype=int), np.zeros(len(h), dtype=int)       # each step's run: its first point, its points
    for a, b in zip(edges[::2], edges[1::2]):
        first[a:b], count[a:b] = a, b - a + 1
    m[count < 5] = 1
    at = np.repeat(np.arange(len(h)), m)                   # the step each new step lies in
    k = np.concatenate([np.arange(n) for n in m]) if len(m) else at
    x = np.concatenate([lf[at] + h[at] * k / m[at], lf[-1:]])
    off_g, off_p = np.zeros(len(at)), np.zeros(len(at))
    inner = np.flatnonzero(k > 0)
    if not len(inner):
        return lf, g, ph, known, gone, off_g, off_p
    new = [np.append(y[at] + np.diff(y)[at] * k / m[at], y[-1]) for y in (g, ph)]
    i, v = at[inner], x[inner]

    def through(n):
        """The curve through n points about each step, the run's own (fewer where the run is shorter)."""
        got = np.zeros((2, len(v)))
        for size in np.unique(np.minimum(n, count[i])):
            on = np.minimum(n, count[i]) == size
            lo = np.clip(i[on] - (size // 2 - 1), first[i[on]], first[i[on]] + count[i[on]] - size)
            at_ = lo[:, None] + np.arange(size)
            xs = lf[at_]
            w = np.ones((len(lo), size))
            for a in range(size):
                for b in range(size):
                    if a != b:
                        w[:, a] *= (v[on] - xs[:, b]) / (xs[:, a] - xs[:, b])
            got[0, on], got[1, on] = (w * g[at_]).sum(axis=1), (w * ph[at_]).sum(axis=1)
        return got
    best, less = through(6), through(4)
    for y, b, l, off in ((new[0], best[0], less[0], off_g), (new[1], best[1], less[1], off_p)):
        y[inner] = b
        err = np.zeros(len(x))
        err[inner] = np.abs(b - l)
        off[:] = np.maximum(err[:-1], err[1:])
    return x, new[0], new[1], known[at], gone[at], off_g, off_p


def _loop_branch(f, g, ph, known, top) -> Tuple[Optional[bool], Optional[int], float, float]:
    """Whether a loop's response holds the loop's inversion, read from the response alone, where that can be told:
    (True, False or None; the half turns the phase starts from, None where that isn't told; how far it leads what the gain
    accounts for at the largest gain, the point `top`, degrees; the delay, s, whose phase what falls behind that is, 0 where
    it is none's).

    The phase less what the gain's slope accounts for (_slope_phase) is a delay's, or half a turn more. It is read over
    the longest stretch of points with the phase known between them, within BRANCH_RANGE_DB of the largest gain and away
    from the sweep's ends, where it hangs on slopes that were not swept: each end's may lie anywhere from half a unit
    under its own (or level) to half a unit over it (or level). It is told only where a delay and one of the two
    readings fit all of that stretch, whatever those slopes, and the other reading fits with none of them. A term that
    turns the phase and leaves the gain alone (a zero in the right half plane, an all-pass) mostly fits neither; one
    whose turning is all done under the sweep looks as an inversion does, and no reading of the response tells it."""
    pts = np.asarray(g) >= float(np.max(g)) - BRANCH_RANGE_DB
    lf = np.log(f)
    best, at = None, 0
    for i in range(len(f)):
        if i == len(f) - 1 or not (known[i] and pts[i] and pts[i + 1]):
            if best is None or lf[i] - lf[at] > lf[best[1]] - lf[best[0]]:
                best = (at, i)
            at = i + 1
    a, b = best if best else (0, len(f) - 1)
    s = _slope_phase(f, g)
    u, inside = s["u"], (s["u"] >= lf[a]) & (s["u"] <= lf[b])
    ends = {}
    for k in ("Lo", "Hi"):
        v = s["slope" + k]
        ends[k] = (min(v, 0.0) - 0.5 - v, 0.0, max(v, 0.0) + 0.5 - v)
    stray = s["lo"] * max(abs(x) for x in ends["Lo"]) + s["hi"] * max(abs(x) for x in ends["Hi"])
    read = inside & (stray <= BRANCH_EDGE_DEG)
    over = np.interp(u, lf, ph) - s["own"]
    # how far the phase leads, at the largest gain, that of a gain that is level past the ends where it falls there
    level = over + (min(s["slopeLo"], 0.0)) * s["lo"] + (min(s["slopeHi"], 0.0)) * s["hi"]
    lead = float(np.interp(lf[top], u, level))
    # a delay's own phase is a straight line against frequency: over all of the stretch, or over the three octaves about the
    # largest gain (a zero in the right half plane further down bends it there), where the stretch has one of them under it
    late, oct_ = 0.0, math.log(2)
    for part in (inside, inside & (np.abs(u - lf[top] + oct_ / 2) <= 1.5 * oct_) & (lf[top] - lf[a] >= oct_)):
        if part.sum() < 24:                                # (half an octave)
            continue
        y, hz_ = over[part], np.exp(u[part])
        per_hz, at_0 = np.polyfit(hz_, y, 1)
        if per_hz < 0 and float(np.percentile(np.abs(y - at_0 - per_hz * hz_), 95)) <= max(DELAY_FIT_DEG, 0.1 * float(np.ptp(y))):
            late = max(late, -float(per_hz) / 360.0)
    if read.sum() < 24:
        return None, None, lead, late
    x, hz = over[read], np.exp(u[read])

    def off(y, k):
        """How far y strays from k half turns and the delay that fits it best."""
        tau = max(0.0, float(np.dot(180.0 * k - y, hz) / np.dot(hz, hz)))
        return float(np.percentile(np.abs(y - 180.0 * k + tau * hz), 95))
    start = float(np.polyfit(hz, x, 1)[1])
    ks = range(int(math.floor(min(start, x.min()) / 180.0)) - 1, int(math.ceil(max(start, x.max()) / 180.0)) + 2)
    fits = [k for k in ks if off(x, k) <= BRANCH_FIT_DEG]
    if len(fits) != 1:
        return None, None, lead, late
    for dl in ends["Lo"]:
        for dh in ends["Hi"]:
            y = x - dl * s["lo"][read] - dh * s["hi"][read]
            if [k for k in ks if off(y, k) <= BRANCH_CLEAR_DEG] != fits:
                return None, None, lead, late
    return bool(fits[0] % 2), fits[0], lead, late


def loop_margins(f, gain_db, phase_deg, inversion: str = "auto", injection: bool = False, missing=(), trusted=None,
                 stepped: bool = False) -> dict:
    """A feedback loop's stability from its measured loop gain T: where |T| crosses 1 above and below its largest gain in
    the sweep (a valve amplifier's loop gain falls at both ends, through coupling capacitors and the output transformer's
    inductance below, its leakage and the valves' capacitances above), the phase margin there (how far the phase is from
    +/-180 degrees), the gain margins where the phase reaches it, and how close T comes to -1.

    Whether the measurement holds the loop's inversion (it reads -T) is known or chosen first and inferred last:
    `inversion` "included" or "excluded" is what a person set (fr.loopInversion); on "auto" an injection's is known from
    its hookup as the Guide gives it (what comes back, IN L, over what goes in, IN R: -T), unless the response plainly
    fits the other; a broken loop's is read from the response where that can be told (_loop_branch). `inversionFrom`
    says which: "set", "hookup" or "automatic". Where it can't be told (inversionUnclear) nothing that depends on it is
    given (None) and the phase stays as measured.

    Between neighbouring points the gain (dB) and the phase follow the curve through them against log frequency
    (_loop_finer; straight where the points are few). The rule, held everywhere:
    going out from the largest gain to each side with the phase followed, every pass of an odd half turn over 0 dB counts,
    with its direction. Where a side's passes cancel, a phase margin is the distance from a crossover's phase to the
    nearest odd half turn. Where they don't, the loop would oscillate, and a crossover past the half turn that was passed
    over 0 dB has the whole of what it is past it as its margin, negative (at -530 degrees -350, not -10). Below a sweep
    that starts over 0 dB no more passes are taken to lie than its phase there says.

    On each side every crossing in the sweep counts and each margin is the smallest:
      pm, crossHz, crossPhase, crossings (LOOP_CHATTER_DB: chatter about 0 dB doesn't count as crossovers, unless the
      phase passes an odd half turn in it or comes nearer to one there than at every other crossover; but it never hides a
      smaller margin: its crossings, and every point in it, may set pm, at the sweep's end too);
      gm, gmHz: how far the gain may rise before the loop oscillates, from the passes under 0 dB; negative where it would
      oscillate as it is: how far the gain must fall before it stops (gmBelow: it would, and the pass lies under the sweep);
      gmBeyond: passes over 0 dB that had not come back where the sweep ended over 0 dB: no gain margin;
      conditional, gmFall, gmFallHz: passes over 0 dB that cancel: how far the gain may fall before it oscillates.
    A sweep that ends over 0 dB hasn't seen its last crossover: no phase margin, pmAtMost (unrounded: a limit grades it)
    what those seen allow. Where the phase isn't known across a step (_loop_steps) that a side hangs on, nothing past it is
    counted anywhere, the side's margins are None and `unresolved` holds the step.

    positiveFeedback: at the largest gain, over 0 dB, the phase is within LOOP_POSITIVE_DEG of an odd half turn, and the
    response doesn't bear the reading out: the loop would oscillate, or the inversion is set the wrong way. A side that
    doesn't read negative then gives no margins. turnUnclear: the phase there is so far ahead of what the gain accounts for
    that it may be a turn further behind, in a sweep that starts over 0 dB: no margins. delayTurnsMs: the phase falls as a
    delay of so many ms would make it, which alone turns it by more than LOOP_DELAY_DEG at the largest gain, and the
    response doesn't tell the turn: no margins. `assumed` says in words what the margins rest on that no sweep shows;
    `stepped`: the points are the tones of a stepped sweep, and nothing was played between them."""
    f = np.asarray(f, dtype=float)
    g = np.asarray(gain_db, dtype=float)
    ph = np.asarray(phase_deg, dtype=float)
    keep = np.isfinite(f) & np.isfinite(g) & np.isfinite(ph) & (f > 0)       # an input that saw nothing reads -inf
    missing = [float(x) for x in missing] + [float(x) for x in f[~keep] if np.isfinite(x) and x > 0]
    trust = None if trusted is None else np.asarray(trusted, dtype=bool)[keep]
    f, g, ph = f[keep], g[keep], ph[keep]
    out = {"ok": False}
    if len(f) < 4:
        return out
    ph = np.degrees(np.unwrap(np.radians(ph)))
    known, gone = _loop_steps(f, ph, missing, trust)
    i0 = int(np.argmax(g if trust is None or not trust.any() else np.where(trust, g, -np.inf)))
    lf = np.log(f)
    told, half, lead, late = _loop_branch(f, g, ph, known, i0)
    if inversion in ("included", "excluded"):
        inverted, how = inversion == "included", "set"
    elif injection:
        inverted, how = (None if told is False else True), "hookup"
    else:
        inverted, how = told, "automatic"
    unclear, doubt = inverted is None, False
    hidden = not unclear and told is not inverted and g[i0] > 0 and 360.0 * late * float(f[i0]) > LOOP_DELAY_DEG
    if unclear or told is not inverted:                    # (told: the turn is the one the response fits)
        # the phase at the largest gain is taken to be within half a turn of 0 (`assumed` says so) ...
        odd = 180.0 if inverted else 0.0
        turns = math.ceil((float(ph[i0]) - odd - 180.0) / 360.0)
        p = float(ph[i0]) - odd - 360.0 * turns
        # ... but nothing in a loop leads its gain's own phase by much: where it would by far, it is a turn further behind,
        # and in between only a sweep from lower down tells (no matter where that starts under 0 dB: every pass is then seen)
        lead -= odd + 360.0 * turns
        if not unclear and (lead > LOOP_BEHIND_DEG + 90.0 or lead > LOOP_BEHIND_DEG and p >= 180.0 - LOOP_POSITIVE_DEG):
            turns += 1
        elif not unclear:
            doubt = lead > LOOP_LEAD_DEG and g[0] >= 0 and g[i0] > 0
        half = 2 * turns + (1 if inverted else 0)
    ph = ph - 180.0 * half                                 # T itself, not -T
    closest = {"dist": None, "hz": None, "peakingDb": None}
    sides: Dict[str, dict] = {}
    if not unclear:
        x, gx, px, knownx, gonex, off_g, off_p = _loop_finer(lf, g, ph, known, gone)
        fx = np.exp(x)
        sides = _loop_sides(fx, x, gx, px, knownx, gonex, off_g, off_p, int(np.argmin(np.abs(x - lf[i0]))))
        d, hz, step = _loop_closest(x, gx, px, knownx)
        if step is not None:
            closest["unresolved"] = [num(float(fx[step]), 4), num(float(fx[step + 1]), 4)]
        else:
            closest.update(dist=num(d, 4), hz=num(hz, 4), peakingDb=num(-20 * math.log10(max(d, 1e-9)), 2))
    t1, p1 = _interp(f, g, 1000.0), _interp(f, ph, 1000.0)
    j = int(np.searchsorted(f, 1000.0))
    at_1k = 0 < j < len(f) and (known[j - 1] or f[j] == 1000.0) or (j == 0 and f[0] == 1000.0)
    fb1 = abs(1 + 10 ** (t1 / 20) * np.exp(1j * math.radians(p1))) if t1 is not None and p1 is not None and at_1k and not unclear else None
    positive = (not unclear and told is not inverted and g[i0] > 0
                and abs(float(ph[i0]) % 360.0 - 180.0) <= LOOP_POSITIVE_DEG)
    if doubt or positive and not any((s.get(x) or 0) < 0 for s in sides.values() for x in ("pm", "gm")):
        # no pass bears it out: a figure would look comfortable on the wrong inversion or turn, so none is given
        why = {"turnUnclear" if doubt else "positiveFeedback": True}
        sides = {k: s if "unresolved" in s else dict(why) for k, s in sides.items()}
        if not doubt:                                      # (a whole turn changes nothing of these)
            closest, fb1 = dict({"dist": None, "hz": None, "peakingDb": None}, **why), None
    sparse = [s.pop("sparse", False) for s in sides.values()]
    if hidden:                                             # (which side a pass belongs to hangs on the turn)
        sides = {k: s if "unresolved" in s else {"delayTurnsMs": num(late * 1e3, 4)} for k, s in sides.items()}
    for k, end in (("hf", -1), ("lf", 0)):
        sides[k] = dict({"crossHz": None, "pm": None, "gmHz": None, "gm": None, "endHz": num(float(f[end]), 4),
                         "endDb": num(float(g[end]), 3)}, **sides.get(k, {}))
    out.update(ok=True, inverted=inverted, inversionFrom=how, peak={"hz": num(float(f[i0]), 4), "db": num(float(g[i0]), 3)},
               loop1k=num(t1, 3), feedback1k=num(20 * math.log10(fb1), 3) if fb1 else None,
               above=bool(np.max(g) >= 0), hf=sides["hf"], lf=sides["lf"], inversionUnclear=unclear, closest=closest,
               assumed=W.loop_assumed(how == "automatic", any(sparse), positive, not unclear, stepped,
                                      sorted({x for x in missing if f[0] < x < f[-1]}), late * 1e3 if hidden else None))
    if positive:
        out["positiveFeedback"] = True
    out["_phase"] = ph
    return out


def _loop_sides(f, lf, g, ph, known, gone, off_g, off_p, i0) -> dict:
    """loop_margins' two sides, {"hf": ..., "lf": ...}, for T itself: gain g (dB) and unwrapped phase ph (degrees), whole
    turns counted so that 0 is what the loop's gain alone accounts for; walked outward from the largest gain. off_g and
    off_p: how far off the curve may be over each step (_loop_finer); a figure it could move by more than LOOP_READ_DEG or
    LOOP_READ_DB is withheld, its step in `pmUnresolved` or `gmUnresolved`."""
    def off(seg, db: bool) -> float:
        """How far off a pass of an odd half turn (dB) or a crossover (degrees) read in this step may be."""
        dg, dp = abs(float(g[seg + 1] - g[seg])), abs(float(ph[seg + 1] - ph[seg]))
        a, b, da, db_ = (off_g[seg], off_p[seg], dg, dp) if db else (off_p[seg], off_g[seg], dp, dg)
        return float(a + (b * da / db_ if b > 0 and db_ > 0 else 0.0))
    turn_of = lambda p: math.floor((p + 180.0) / 360.0)       # noqa: E731  how often +/-180 degrees was passed on the way to p
    walked = {}
    # how many turns behind the loop is as its gain comes over 0 dB, the fewest down to there: those made before that, under 0 dB, do
    # no harm (0 where the sweep starts over 0 dB, or the phase can't be followed: they aren't seen)
    own, i = turn_of(ph[i0]), i0
    while i > 0 and known[i - 1] and g[i] >= 0:
        own, i = max(own, turn_of(ph[i])), i - 1
    own = min(0, max(own, turn_of(ph[i] + (ph[i + 1] - ph[i]) * g[i] / (g[i] - g[i + 1])))) if g[i] < 0 <= g[i0] else 0
    for k, step in (("hf", 1), ("lf", -1)):
        over = bool(g[i0] >= 0)
        base = own if over else turn_of(ph[i0])                # the turn a harmless loop is in: moved by each pass under 0 dB
        cross, touched, passes, lost, waiting, i = [], [], [], [], [], i0
        blind = None                                           # the first step it can't be followed past, over 0 dB
        # the points within LOOP_CHATTER_DB of 0 dB, but those beside one clean crossover: (degrees, Hz, base, how far off)
        about, stay, crossed = [], [], 0
        point = lambda j, base: (float(ph[j]), float(f[j]), base, float(min(off_p[max(j - 1, 0)], off_p[min(j, len(off_p) - 1)])))      # noqa: E731
        if abs(g[i0]) <= LOOP_CHATTER_DB:
            stay.append(point(i0, base))
        while 0 <= i + step < len(f):
            j = i + step
            seg = min(i, j)
            if not known[seg]:
                lost.append(seg)
                if max(g[i], g[j]) >= -gone[seg]:
                    blind = seg
                    break
            at = []
            if (g[i] >= 0) != (g[j] >= 0):
                at.append((g[i] / (g[i] - g[j]), None))
            a, b = turn_of(ph[i]), turn_of(ph[j])
            at += [((360.0 * n - 180.0 - ph[i]) / (ph[j] - ph[i]), 360.0 * n - 180.0) for n in range(min(a, b) + 1, max(a, b) + 1)]
            for t, limit in sorted(at, key=lambda x: x[0]):
                hz = float(np.exp(lf[i] + t * (lf[j] - lf[i])))
                if limit is None:
                    waiting.append((float(ph[i] + t * (ph[j] - ph[i])), hz, base, seg))
                    continue
                db, way = float(g[i] + t * (g[j] - g[i])), 1 if b > a else -1
                if (db >= 0) != over and waiting:              # a half turn passed there: no chatter, however near 0 dB
                    cross.append(waiting)
                    over, waiting = not over, []
                passes.append({"db": db, "hz": hz, "limit": limit, "down": -way * step, "seg": seg})
                if db < 0:
                    base += way
            last = not 0 <= j + step < len(f)
            if (g[j] >= 0) != over and (abs(g[j]) > LOOP_CHATTER_DB or last) and waiting:
                cross.append(waiting)
                over, waiting = not over, []
            elif (abs(g[j]) > LOOP_CHATTER_DB or last) and waiting:      # it came back, or the sweep ended before it did
                touched.append(waiting)
                waiting = []
            crossed += (g[i] >= 0) != (g[j] >= 0)
            if abs(g[j]) <= LOOP_CHATTER_DB:
                stay.append(point(j, base))
            else:
                about += stay if crossed != 1 else []
                stay, crossed = [], 0
            i = j
        about += stay                                          # (the sweep ended there)
        # how often the side goes round -1: the turns passed over 0 dB and not taken back, down in frequency's own sense;
        # below a sweep that starts over 0 dB the phase is taken to come back to its own turn over 0 dB
        end = 0 if k == "lf" and over else turn_of(ph[i])
        # a visit across 0 dB that came back within LOOP_CHATTER_DB is chatter, unless the loop comes nearer to oscillating
        # in it than at every crossover that counts
        least = lambda c: min(abs(p % 360.0 - 180.0) for p, _, _, _ in c)      # noqa: E731
        real = min(map(least, cross), default=360.0)
        cross += [[cell] for c in touched if least(c) < real - 1.0 for cell in c]
        walked[k] = {"cross": cross, "passes": passes, "lost": lost, "over": over, "round": (base - end) * step, "blind": blind,
                     "seen": [cell for c in cross + touched for cell in c], "about": about}
    out = {}
    for k, other in (("hf", "lf"), ("lf", "hf")):
        w, o = walked[k], walked[other]
        s: Dict[str, Any] = {}
        step_hz = lambda seg: [num(float(f[seg]), 4), num(float(f[seg + 1]), 4)]          # noqa: E731
        if w["blind"] is not None:
            out[k] = {"unresolved": step_hz(w["blind"])}
            continue
        # the passes over 0 dB at -180 degrees belong above the band and those at +180 below it, wherever the gain peaks; a
        # far side that can't be followed gives neither a pass nor a count
        mine = [p for x in ((k,) if o["blind"] is not None else ("hf", "lf")) for p in walked[x]["passes"]
                if p["db"] >= 0 and (p["limit"] < 0) == (k == "hf")]
        under = [p for p in w["passes"] if p["db"] < 0]
        unseen = o["blind"] is not None or walked["hf"]["over"]            # (what a sweep's end over 0 dB leaves open)
        total = w["round"] + (0 if o["blind"] is not None or (other == "hf" and o["over"]) else o["round"])
        if total < 0 and (unseen or walked["lf"]["over"]):
            total = 0                                          # (the passes that go with these lie where nothing was swept)
        if total < 0:
            out[k] = {"wrongWay": True}
            continue
        bad = total > 0 and w["round"] > 0 and not w["over"]   # the loop would oscillate, by this side's passes
        cells = [(p, hz, base, off(seg, False), seg) for p, hz, base, seg in w["seen"]]
        if cells:
            cells += [(p, hz, base, loose, max(0, min(int(np.searchsorted(f, hz)), len(f) - 2))) for p, hz, base, loose in w["about"]]
        near = [abs(p % 360.0 - 180.0) for p, _, _, _, _ in cells]
        if w["over"]:
            if near:
                s["pmAtMost"] = min(near)
        elif w["cross"]:
            cells = [((180.0 - abs(p - 360.0 * base) if bad else abs(p % 360.0 - 180.0)), hz, p, far, seg)
                     for p, hz, base, far, seg in cells]
            pm, hz, p, _, _ = min(cells)
            loose = [(x - 2 * far, seg) for x, _, _, far, seg in cells if far > LOOP_READ_DEG]
            if loose and min(loose)[0] <= pm:
                s["pmUnresolved"] = step_hz(min(loose)[1])
            else:
                s.update(crossHz=num(hz, 4), pm=num(pm, 2), crossPhase=num(p, 2), crossings=len(w["cross"]))
        s["sparse"] = any(lf[seg + 1] - lf[seg] > math.log(2) / LOOP_SPARSE_N * 1.001 for _, _, _, seg in w["seen"])
        net = sum(p["down"] for p in mine)
        if mine and (total == 0 or w["over"] and net <= 0):
            p = min(mine, key=lambda p: p["db"])
            s["conditional"] = True
            s.update({"gmUnresolved": step_hz(p["seg"])} if off(p["seg"], True) > LOOP_READ_DB else
                     {"gmFall": num(p["db"], 2), "gmFallHz": num(p["hz"], 4)})
        if mine and w["over"] and net > 0:
            s["gmBeyond"] = True                               # (whether they come back wasn't swept)
        elif bad:
            left = w["round"]
            for p in sorted(mine, key=lambda p: p["db"]):
                left -= p["down"]
                if left == 0:
                    s.update({"gmUnresolved": step_hz(p["seg"])} if off(p["seg"], True) > LOOP_READ_DB else
                             {"gm": num(-p["db"], 2), "gmHz": num(p["hz"], 4)})
                    break
            else:
                s.update({"gmUnresolved": step_hz(o["blind"])} if o["blind"] is not None else {"gmBelow": True})
        elif under or w["lost"]:
            rise = min(under, key=lambda p: -p["db"]) if under else None
            hid = max(w["lost"], key=lambda s_: max(g[s_], g[s_ + 1])) if w["lost"] else None
            if hid is not None and (rise is None or max(g[hid], g[hid + 1]) > rise["db"] or rise["seg"] == hid):
                s["gmUnresolved"] = step_hz(hid)
            elif rise is not None and off(rise["seg"], True) > LOOP_READ_DB:
                s["gmUnresolved"] = step_hz(rise["seg"])
            elif rise is not None:
                s.update(gm=num(-rise["db"], 2), gmHz=num(rise["hz"], 4))
        out[k] = s
    return out


def _loop_closest(lf, g, ph, known) -> Tuple[float, float, Optional[int]]:
    """How near T comes to -1, (distance, Hz, None): along the curve between the points too, its gain in dB and its phase
    straight against log frequency (a chord across two points far apart in phase cuts through where T never was). The
    third is a step whose phase isn't known and that may come nearer: the distance is then not known."""
    t = np.linspace(0.0, 1.0, 33)

    def along(i, t):
        return np.abs(1 + 10 ** ((g[i] + t * (g[i + 1] - g[i])) / 20) * np.exp(1j * np.radians(ph[i] + t * (ph[i + 1] - ph[i]))))
    i = np.flatnonzero(known)
    best = (float("inf"), 0.0)
    if len(i):
        d = np.abs(1 + 10 ** ((g[i, None] + t * (g[i + 1] - g[i])[:, None]) / 20)
                   * np.exp(1j * np.radians(ph[i, None] + t * (ph[i + 1] - ph[i])[:, None])))
        r, c = np.unravel_index(int(np.argmin(d)), d.shape)
        s = int(i[r])
        fine = np.linspace(t[max(0, c - 1)], t[min(32, c + 1)], 201)
        near = along(s, fine)
        q = int(np.argmin(near))
        best = (float(near[q]), float(math.exp(lf[s] + fine[q] * (lf[s + 1] - lf[s]))))
    for s in np.flatnonzero(~np.asarray(known)):
        lo, hi = sorted((g[s], g[s + 1]))
        least = 0.0 if lo <= 0 <= hi else abs(1 - 10 ** ((lo if lo > 0 else hi) / 20))      # whatever its phase does there
        if least < best[0]:
            return best[0], best[1], int(s)
    return best[0], best[1], None


def corners(f, gain, against: str = "Passband median", ref_hz: float = 1000.0) -> dict:
    """The -3 dB corners and the +/-1 dB band, against the passband's median gain (an amplifier's output transformer
    often peaks above its passband, so the median, not the peak; the passband is a decade centred on the reference
    frequency, 316 Hz to 3.16 kHz for 1 kHz) or the gain at the reference frequency. Read outward from the reference
    frequency, log-interpolated and held to the pair; a corner the sweep doesn't reach is its end, with beyond = true.
    (Walking out from a fixed 1 kHz against a fixed 100 Hz-10 kHz passband read an 80 Hz subwoofer filter's high corner
    at 1.08 kHz against a -88 dB 'passband'.)"""
    f, g = np.asarray(f, dtype=float), np.asarray(gain, dtype=float)
    out = {"ref": None, "against": against, "refHz": num(ref_hz, 4)}
    if len(f) < 3:
        return out
    mid = (f >= ref_hz / math.sqrt(10.0)) & (f <= ref_hz * math.sqrt(10.0))
    ref = float(np.median(g[mid] if mid.sum() >= 3 else g)) if against != "1 kHz" else _interp(f, g, ref_hz)
    if ref is None:
        return out
    i0 = int(np.argmin(np.abs(np.log(f / ref_hz))))
    out["ref"] = num(ref, 4)

    def walk(test, step):
        i = i0
        while 0 <= i + step < len(f):
            j = i + step
            if test(g[j]):
                a, b = g[i] - ref, g[j] - ref
                level = -3.0 if test is low3 else (1.0 if b > 0 else -1.0)
                t = (level - a) / (b - a) if b != a else 0.0
                t = min(1.0, max(0.0, t))              # held to the pair: a step that jumps past the level read beyond it
                return {"hz": num(float(np.exp(np.log(f[i]) + t * (np.log(f[j]) - np.log(f[i])))), 4), "beyond": False}
            i = j
        return {"hz": num(float(f[0] if step < 0 else f[-1]), 4), "beyond": True}

    def low3(v):
        return v < ref - 3.0

    def off1(v):
        return abs(v - ref) > 1.0
    out.update(lo3=walk(low3, -1), hi3=walk(low3, +1), lo1=walk(off1, -1), hi1=walk(off1, +1))
    return out


def _analyse_fr_ir(raw: Raw, played: str, g: Optional[dict] = None, zero_frames=None,
                   against_R: bool = False, ref_lag: Optional[float] = None) -> Tuple[dict, dict]:
    """The log sweep's impulse and step responses, per channel that played, time 0 at
    `zero_frames` (where the response arrives: the delay found, so a late device, anything digital or a loudspeaker's
    distance, isn't drawn outside the views and read as never settling; the analyzer's own delay where none is given):
    one number for both channels, or {channel: frames}, each channel's own.
    With `against_R`, `ref_lag` is how many whole frames L's response arrives after R's: L over R is then counted from
    where the device answers, not from where the signal reaches IN R (where the zero cancels in the ratio).
    Where the response is read against the RIAA curve these are too: a phono stage's own step never settles (its bass
    is 40 dB up on its treble), and its rise and overshoot would say nothing; against the curve they say how the stage
    differs from it. With `against_R` (the right input as the reference) L's are of L over R, as its readings are, and
    R's of the reference against the generator. The ungated response kept for the harmonics is the device's own."""
    g = g or {}
    riaa = (lambda f: M.riaa_complex(f, iec=str(g.get("target")).startswith("RIAA + IEC"))) if str(g.get("target", "")).startswith("RIAA") else None
    meta, fs = raw.meta, raw.fs
    stim = raw.arrays["stim"].astype(float)
    sweep = (meta["f1"], meta["f2"], len(stim) - 2 * SWEEP_MARGIN)
    own = loop_delay(raw) or 0.0
    zeros = zero_frames if isinstance(zero_frames, dict) else {"L": zero_frames, "R": zero_frames}
    ir, reads = {}, {}
    for c in "LR":
        if c not in played:
            continue
        zc = zeros.get(c)
        zero = float(zc) if zc is not None and np.isfinite(zc) else own
        y = raw.arrays[c].astype(float)
        against = riaa
        if against_R and c == "L":
            # the reference's own transfer function, on the same grid: L divided by it (and by the curve where the
            # target is RIAA) is the device's response alone, as the readings of L are. Its time 0 is L's less the
            # device's own delay (L's arrival over R's), so L over R starts where the device answers; with the same
            # time 0 the two cancelled and a late device's response sat its delay into the views
            lag = float(ref_lag) if ref_lag is not None and np.isfinite(ref_lag) else 0.0
            HR = np.fft.rfft(M.impulse_response(stim, raw.arrays["R"].astype(float), fs, zero - lag, sweep, taper=0.0))
            if riaa is not None:
                against = (lambda f, HR=HR: HR * riaa(f))
            else:
                against = (lambda f, HR=HR: HR)
        h = M.impulse_response(stim, y, fs, zero, sweep, gauss_f3=ir_edge_hz(fs, meta["f2"]), against=against)
        ir[c], reads[c] = ir_views(h, fs)
        reads[c]["_ungated"] = M.impulse_response(stim, y, fs, zero, None, taper=0.0)
    return ir, reads


def _cal_checks(cal: dict, meta: dict, fs: int, f_run=None) -> List[dict]:
    """What doesn't match between a stored loopback calibration and the run it is taken out of: the sample rate, the
    wiring, the input range, the span it was measured over (f_run: the run's frequencies); and a calibration shaped like
    a curve rather than a path."""
    out = []
    cf = cal.get("f") or []
    if f_run is not None and len(f_run) and len(cf) >= 2:
        c_lo, c_hi = _cal_span(cal)
        if float(f_run[0]) < c_lo or float(f_run[-1]) > c_hi:
            def hz(x):
                return f"{x / 1000:.3g} kHz" if x >= 1000 else f"{x:.3g} Hz"
            out.append({"level": "warn", "text": f"The calibration covers {hz(float(cf[0]))} – {hz(float(cf[-1]))}; this sweep runs "
                                                 f"{hz(float(f_run[0]))} – {hz(float(f_run[-1]))}: the response is shown only where the "
                                                 "calibration reaches (beyond it the path's own response would be left in). Store a "
                                                 "calibration over the span you sweep."})
    if cal.get("rate") and int(cal["rate"]) != int(fs):
        out.append({"level": "warn", "text": f"The calibration was made at {int(cal['rate']) // 1000} kHz and this run at {int(fs) // 1000} kHz: "
                                             "the analyzer's own response differs between rates. Store one at this rate."})
    if cal.get("outWiring") and cal.get("inWiring") and (cal["outWiring"] != meta.get("out_wiring") or cal["inWiring"] != meta.get("in_wiring")):
        out.append({"level": "warn", "text": f"The calibration was made with {cal['outWiring']} out, {cal['inWiring']} in; this run is "
                                             f"{meta.get('out_wiring')} out, {meta.get('in_wiring')} in. Store one with this wiring."})
    if cal.get("inputRange") is not None and meta.get("input_range") is not None and int(cal["inputRange"]) != int(meta["input_range"]):
        out.append({"level": "ok", "text": f"The calibration was read on the {int(cal['inputRange']):+d} dBV input range, this run on "
                                           f"{int(meta['input_range']):+d} dBV: the ranges' responses differ a little at the band's edges."})
    f = np.asarray(cal.get("f") or [], dtype=float)
    for c in "LR":
        if cal.get(c) and len(f) == len(cal[c]["gain"]) and len(f) > 2:
            g = np.asarray(cal[c]["gain"], dtype=float)
            lo, hi = (f >= 20) & (f <= 100), (f >= 10000) & (f <= 20000)
            if lo.any() and hi.any() and abs(float(np.median(g[lo])) - float(np.median(g[hi]))) > 12.0:
                out.append({"level": "warn", "text": f"The calibration's {c} channel differs by {abs(float(np.median(g[lo])) - float(np.median(g[hi]))):.0f} dB "
                                                     "between the bass and the treble: it looks like a curve (RIAA?), not a path. A calibration is "
                                                     "the loopback's own response, taken flat."})
                break
    return out


HEARD_IR_CLEAR_DB = 20.0          # a log sweep's input is heard when its impulse stands this far over its quiet stretch (noise: ~13)
HEARD_COH_MIN = 0.5                # noise: when its coherence over 20 Hz - 20 kHz averages at least this (noise alone: ~0)
HEARD_TONE_CLEAR_DB = 10.0         # stepped: when its tone stands this far over its band's noise at most of the tones


def _input_heard(raw: Raw, c: str, p: dict, steps: Optional[List[dict]] = None) -> bool:
    """Whether input c carries the signal the generator played, by the method's own test, so that a dead input (nothing
    connected, its device off) isn't divided by or quoted: a log sweep's impulse response peaks well over its quiet
    stretch, the noise method's coherence holds, a stepped sweep's tones stand over the band's noise. A reference 60 dB
    under the generator passes each by far."""
    meta, fs = raw.meta, raw.fs
    if steps is not None:
        snr = [st[c]["snr"] for st in steps if st.get(c) and st[c].get("snr") is not None]
        return bool(snr) and sum(v >= HEARD_TONE_CLEAR_DB for v in snr) > len(snr) / 2
    if meta.get("method") == "Noise":
        coh = [k for f, k in zip(p.get("f") or [], p.get("coh") or []) if 20.0 <= f <= 20000.0]
        return not coh or float(np.mean(coh)) >= HEARD_COH_MIN
    stim = raw.arrays["stim"].astype(float)
    h = M.impulse_response(stim, raw.arrays[c].astype(float), fs, loop_delay(raw) or 0.0, None, taper=0.0)
    n = len(h)
    k = int(np.argmax(np.abs(h)))
    q0 = min(int(0.15 * fs), n // 4)                   # the quiet stretch sweep_harmonics takes its floor from: well after
    quiet = h[(k + np.arange(q0, n // 2)) % n]         # the response, before the harmonics' echoes (at negative times)
    rms = float(np.sqrt(np.mean(quiet ** 2))) if len(quiet) else 0.0
    return rms <= 0.0 or 20 * math.log10(abs(h[k]) / rms) >= HEARD_IR_CLEAR_DB


SWEEP_CUT_RIPPLE = 16.0     # how long before a log sweep's record ends its cut ripples a band of 1/96 octave by 0.01 dB
                            # or more: this over the square root of the sweep's rate there (Hz/s) is the time, in s


def _sweep_late_cut(meta: dict, fitted: Optional[float], stim_len: int, fs: int, per_octave: int, fade_s: float) -> Optional[dict]:
    """Where a log sweep's record ended for a device that answers `fitted` frames after the generator (the analyzer's
    own delay in it): the sweep (signals.log_sweep) is followed by SWEEP_MARGIN silent frames, and the part of it that
    reaches the input after the record's last frame isn't recorded. None where it all was; else {"hz": the frequency
    the curve is kept below, "frames": the delay}. The record's hard end ripples the response below where the sweep
    then was, over a time that shrinks as the sweep's rate grows (a flat device 500 ms late at 48 kHz: 1.8 dB at 6 kHz,
    0.05 dB at 4.4 kHz, read with no smoothing), less after smoothing and less in the sweep's fade, where it played
    softer: the curve is kept below that, and a band's width below that again."""
    if fitted is None or not np.isfinite(fitted):
        return None
    length = stim_len - 2 * SWEEP_MARGIN
    f1, f2 = float(meta["f1"]), float(meta["f2"])
    if length <= 0 or not 0 < f1 < f2:
        return None
    t_end = length + SWEEP_MARGIN - float(fitted)        # the sweep's frame the record's last one heard
    if t_end >= length:
        return None
    t_end = max(t_end, 0.0)
    k, dur = math.log(f2 / f1), length / fs
    at = f1 * math.exp(k * t_end / length)                # where the sweep was
    m = min(int(fade_s * fs), length // 2)
    soft = 0.5 - 0.5 * math.cos(math.pi * (length - t_end) / m) if 0 < m and length - t_end < m else 1.0
    ripple = SWEEP_CUT_RIPPLE * math.sqrt(per_octave / 96.0) / math.sqrt(at * k / dur) * soft
    hz = at * math.exp(-k * ripple / dur) / 2 ** (1.0 / per_octave)
    return {"hz": hz, "frames": float(fitted)}


def _cal_span(cal: dict) -> Tuple[float, float]:
    """The frequencies a stored calibration answers for: its first and last points, with a hair either side so that the
    run it was stored from (read at the same points) keeps every one of them."""
    return float(cal["f"][0]) / 1.01, float(cal["f"][-1]) * 1.01


def _common_points(fa, fb) -> Tuple[List[int], List[int]]:
    """The indices into fa and fb of the frequencies both hold. The two inputs are read on one grid, but each can lose
    points of its own (a late device's cut, a calibration of one input only), and L over R or the pair's match is then
    formed where both were read, not refused."""
    fa, fb = np.asarray(fa, dtype=float), np.asarray(fb, dtype=float)
    ia, ib = [], []
    if not len(fa) or not len(fb):
        return ia, ib
    order = np.argsort(fb)
    for i, x in enumerate(fa):
        k = int(np.searchsorted(fb[order], x))
        for j in (k - 1, k):
            if 0 <= j < len(fb) and abs(fb[order[j]] - x) <= 1e-9 * max(abs(x), 1.0):
                ia.append(i)
                ib.append(int(order[j]))
                break
    return ia, ib


def _points_of(p: dict, idx: List[int]) -> dict:
    """A channel's response kept at the points idx: every per-point list with it."""
    n = len(p["f"])
    return dict(p, **{k: [v[i] for i in idx] for k, v in p.items() if isinstance(v, list) and len(v) == n})


def _loop_curve(p: dict, inputs: List[dict], steps: Optional[List[dict]], stepped: bool, left_out: Sequence[dict] = ()) -> dict:
    """A loop's response as its margins are read from it: its points, the frequencies played that have none (a tone that
    clipped the input, or gave no reading, and `left_out`: the steps the sweep itself left out, meta["missing"]), and which
    points the method's own test of a signal trusts on every input it is formed from (the coherence of noise or of several sweeps, a tone over the noise beside it: _input_heard's figures)."""
    f = [float(x) for x in p["f"]]
    out = {"f": f, "gain": p["gain"], "phase": p["phase"], "missing": [], "trusted": None}
    if stepped:
        out["missing"] = [float(st["f"]) for st in [*(steps or []), *left_out]
                          if st.get("f") and not any(abs(float(st["f"]) - x) <= 1e-9 * x for x in f)]
    tests = [dict(zip(q["f"], q["trust"])) for q in inputs if q.get("trust") is not None] + \
            [dict(zip(q["f"], [k >= HEARD_COH_MIN for k in q["coh"]])) for q in inputs if q.get("coh") is not None]
    if tests:
        out["trusted"] = [all(t.get(x, True) for t in tests) for x in p["f"]]
    return out


def analyse_fr(raw: Raw, s: dict, _loop_only: bool = False) -> dict:
    """`_loop_only`: the curves a feedback loop's margins are read from alone, {channel: {f, gain, phase, missing, trusted}}."""
    g = s["fr"]
    fs, meta = raw.fs, raw.meta
    stepped = meta["method"] == "Stepped"
    per = {}
    played = meta.get("channels") or "LR"
    # the right input as the reference listens at the device's input, and the left at its output, whether or not their
    # own outputs played: both are read (a Right-only stepped run left IN L unread, and its L over R was said unformable)
    reads = "LR" if g.get("ref") == "Right input" else played
    steps = None
    sweep_late = {}                     # a log sweep's inputs whose device answered the sweep's top after the record ended
    if stepped:
        steps = analyse_steps(raw, {"win": "Hann", "band": "10-24k", "weight": "None"}, "fr", read=reads)
        # a tone that overloaded the input reads the analyzer's clipping, not the device: no point of the curve (a check
        # says so); when every tone did, no point at all
        sound = [st for st in steps if not st.get("overloaded")]
        for c in "LR":
            pts = [st for st in sound if st[c] is not None]
            per[c] = {"f": [st["f"] for st in pts], "gain": [st[c]["gain"] for st in pts], "phase": [st[c]["phase"] if st[c]["phase"] is not None else 0.0 for st in pts],
                      "delay": loop_delay(raw), "fitted": None, "sparse": True,
                      "trust": [st[c].get("snr") is None or st[c]["snr"] >= HEARD_TONE_CLEAR_DB for st in pts]}
    elif meta["method"] == "Noise":
        n_oct = SMOOTH_PER_OCTAVE[g["smooth"]]
        lo, hi = max(meta["f1"] * 1.05, 2.0), meta["f2"] / 1.05
        stim = raw.arrays["stim"].astype(float)
        for c in "LR":
            if meta.get("periodic"):                  # one period of the noise kept: each period read whole, no window
                fr = M.periodic_noise_response(stim, raw.arrays[c].astype(float), fs, lo, hi, n_oct, delay_frames=loop_delay(raw) or 0.0)
            else:
                fr = M.noise_response(stim, raw.arrays[c].astype(float), fs, int(meta["nfft"]), lo, hi, n_oct,
                                      delay_frames=loop_delay(raw) or 0.0)
            per[c] = {"f": fr.f.tolist(), "gain": fr.gain_db.tolist(), "phase": fr.phase_deg.tolist(), "delay": fr.delay_frames,
                      "fitted": fr.fitted_delay_frames if np.isfinite(fr.fitted_delay_frames) else None, "gated": False, "coh": fr.coherence.tolist(),
                      "averages": fr.averages,
                      # [design F4/F5 5]: the cross-spectrum's blocks overlap by half (periodic noise: each period
                      # its own capture)
                      "overlapPct": num(100.0 * float(fr.overlap or 0.0), 1), "effectiveAverages": num(fr.effective_averages, 3)}
    else:
        n_oct = SMOOTH_PER_OCTAVE[g["smooth"]]
        lo, hi = max(meta["f1"] * 1.05, 2.0), meta["f2"] / 1.05
        stim = raw.arrays["stim"].astype(float)
        sweep = (meta["f1"], meta["f2"], len(stim) - 2 * SWEEP_MARGIN)
        for c in "LR":
            fr = M.frequency_response(stim, raw.arrays[c].astype(float), fs, lo, hi, n_oct, delay_frames=loop_delay(raw),
                                      sweep=sweep)
            per[c] = {"f": fr.f.tolist(), "gain": fr.gain_db.tolist(), "phase": fr.phase_deg.tolist(), "delay": fr.delay_frames,
                      "fitted": fr.fitted_delay_frames, "gated": fr.gated}
            if c + "s" in raw.arrays:      # several sweeps: how alike they were, per band
                cf, coh = M.repeat_coherence(stim, raw.arrays[c + "s"], fs, lo, hi, n_oct)
                # the repeatability of M sweeps expects gamma^2 + (1 - gamma^2) / M: turned into the coherence it estimates,
                # so the noise method's guidance holds for it (2 sweeps reading 0.95 meant gamma^2 0.90)
                m_sw = int(raw.arrays[c + "s"].shape[0])
                if m_sw > 1:
                    coh = np.clip((m_sw * np.asarray(coh) - 1.0) / (m_sw - 1), 0.0, 1.0)
                per[c]["coh"] = coh.tolist() if len(cf) == len(fr.f) else np.interp(np.log(fr.f), np.log(cf), coh).tolist()
        # the sweep's tail holds SWEEP_MARGIN silent frames: a device later than that (the analyzer's own delay counted
        # in) answered the top of the sweep after the recording stopped, and what the curve shows there is the cut, not
        # the device (a flat device 200 ms late read -3 dB at 14.3 kHz). The bands from a little below where the sweep
        # was at the record's end (_sweep_late_cut) are left out, and a check says so
        for c in reads:
            late = _sweep_late_cut(meta, per[c].get("fitted"), len(stim), fs, n_oct,
                                   float(meta["fade_s"]) if meta.get("fade_s") is not None else float(g.get("fade") or 0) / 1000.0)
            if late is None or not _input_heard(raw, c, per[c]):
                continue
            keep = [i for i, x in enumerate(per[c]["f"]) if x < late["hz"]]
            if len(keep) == len(per[c]["f"]):
                continue
            for key in ("f", "gain", "phase", "coh"):
                if per[c].get(key) is not None:
                    per[c][key] = [per[c][key][i] for i in keep]
            sweep_late[c] = late
    # a stored loopback calibration and a correction curve from a file, each taken out of the response
    fc = s.get("frCorrection") or {}
    corrected = {"cal": None, "curve": None}
    cal, curve = (fc.get("cal") if g.get("cal") == "On" else None), (fc.get("curve") if g.get("corr") == "On" else None)
    # the inputs whose path the curve belongs to: on both, it cancels out of L over R
    curve_on = {"IN L": "L", "IN R": "R"}.get(g.get("corrOn"), "LR")
    cal_emptied = set()                 # the inputs read, every point of which lay beyond the calibration's span
    for c in "LR":
        p = per[c]
        if not len(p["f"]):
            continue
        p["gainRaw"] = list(p["gain"])            # the gain as measured, before anything is taken out: the harmonics' reference
        if cal and cal.get(c):
            # only where the calibration was measured: beyond its ends subtract_curve would hold its end values and the
            # path's own response would be left in a curve called calibrated (a calibration to 23 kHz left a 30 kHz
            # roll-off reading 7.25 dB low at 80 kHz). The points beyond it leave the response: no figure there
            f_run = list(p["f"])
            c_lo, c_hi = _cal_span(cal)
            keep = [i for i, f in enumerate(f_run) if c_lo <= f <= c_hi]
            if len(keep) < len(f_run):
                for k, v in list(p.items()):
                    if isinstance(v, list) and len(v) == len(f_run):
                        p[k] = [v[i] for i in keep]
            if not keep and c in reads:
                cal_emptied.add(c)
            if len(p["f"]):
                gg, pp = M.subtract_curve(p["f"], p["gain"], p["phase"], cal["f"], cal[c]["gain"], cal[c]["phase"])
                p.update(gain=gg.tolist(), phase=pp.tolist())
            corrected["cal"] = {k: cal.get(k) for k in ("runId", "created", "rate", "wiring", "inputRange")}
            if "calChecks" not in corrected:
                corrected["calChecks"] = _cal_checks(cal, meta, fs, f_run)
        if curve and c in curve_on:
            pts = curve["points"]
            gg, pp = M.subtract_curve(p["f"], p["gain"], p["phase"], [q[0] for q in pts], [q[1] for q in pts],
                                      [q[2] for q in pts] if all(len(q) > 2 for q in pts) else None)
            p.update(gain=gg.tolist(), phase=pp.tolist())
            corrected["curve"] = curve.get("name")
            corrected["curveOn"] = g.get("corrOn") or "Both inputs"
        p["gainAbs"] = list(p["gain"])            # the gain against the generator, before a target curve is taken out
        if str(g.get("target", "")).startswith("RIAA"):
            # against the RIAA playback curve: what is left is how far the stage is from it, in gain and in phase
            rg, rp = M.riaa_response(p["f"], iec=str(g.get("target", "")).startswith("RIAA + IEC"))
            p.update(gain=(np.asarray(p["gain"], dtype=float) - rg).tolist(),
                     phase=((np.asarray(p["phase"], dtype=float) - rp + 180.0) % 360.0 - 180.0).tolist())
    # an input read for no reason (its channel didn't play and it isn't the reference) holds crosstalk and noise: no
    # gain, flatness, delay, coherence or graph of it, as a stepped sweep already keeps no points for it
    for c in "LR":
        if c not in reads:
            per[c] = dict(per[c], f=[], gain=[], phase=[], gainRaw=[], gainAbs=[], fitted=None)
            per[c].pop("coh", None)
    riaa = str(g.get("target", "")).startswith("RIAA")
    riaa_iec = str(g.get("target", "")).startswith("RIAA + IEC")
    chans = {}
    ref_hz = float(g.get("normHz") or 1000.0)          # flatness, the graph and the readings at chosen frequencies: against here
    try:
        marks = ST.parse_list(g.get("marks", ""), 1.0, 96000.0, "Hz", 12)
    except ValueError:
        marks = []
    # with the right input as the reference the device's response is L over R: everything read of the left channel
    # (flatness, corners, phase, delay, the marks, the summary and the verdict) is read of that, and the right channel's
    # readings are of the reference itself, against the generator. Only the graphs and the match followed before.
    rel_ref = g.get("ref") == "Right input"
    read = dict(per)
    fL, fR = per["L"]["f"], per["R"]["f"]
    # each input read is tested for the signal before it is divided by or quoted: a dead reference (nothing on IN R)
    # made every reading L over the right input's noise
    heard = {c: _input_heard(raw, c, per[c], steps) for c in "LR" if c in reads and len(per[c]["f"])}
    # L over R and the pair's match are formed at the frequencies both inputs were read at: a late device's cut or a
    # calibration of one input leaves one with fewer points, and L over R was refused for it (the check then asked about
    # the wiring, which was right)
    iL, iR = _common_points(fL, fR)
    pL, pR = _points_of(per["L"], iL), _points_of(per["R"], iR)
    fC = pL["f"]
    ref_missing = ref_why = None
    ref_wiring = True                   # whether the wiring is the likely reason, and the check asks about it
    if rel_ref:
        if not len(fR) and "R" in cal_emptied:
            if len(fL):                                # IN R was read, but nothing of it lies within the calibration's span
                ref_missing, ref_wiring = "the calibration covers none of IN R's frequencies", False
                ref_why = ref_missing
            # neither input has a point within it: nothing was read, and the calibration's check says why
        elif not len(fR):
            ref_missing = ref_why = "IN R wasn't read"
        elif not heard.get("R", True):
            r1 = _interp(fR, per["R"].get("gainAbs") or per["R"]["gain"], 1000.0)
            ref_missing = "IN R reads no signal"
            ref_why = ref_missing + (f" ({float(f'{r1:.3g}'):+g} dB against the generator at 1 kHz: its own noise)" if r1 is not None else "")
        elif len(fL) and not iL:
            ref_missing = ref_why = "the two inputs weren't read at the same frequencies"
    if rel_ref and ref_missing is None:
        dg = np.array(pL["gain"], dtype=float) - np.array(pR["gain"], dtype=float)
        dp = (np.array(pL["phase"], dtype=float) - np.array(pR["phase"], dtype=float) + 180.0) % 360.0 - 180.0
        if riaa and len(fC):                          # both had the curve taken out: put it back into the ratio
            rg, rp = M.riaa_response(fC, iec=riaa_iec)
            dg, dp = dg - rg, (dp - rp + 180.0) % 360.0 - 180.0
        # the delay the device adds is what L's fit holds over R's; the analyzer's own is the path's, as it was
        read["L"] = dict(pL, gain=dg.tolist(), phase=dp.tolist(), gainRaw=pL.get("gainRaw"),
                         gainAbs=(np.array(pL.get("gainAbs") or [], dtype=float) - np.array(pR.get("gainAbs") or [], dtype=float)).tolist(),
                         fitted=((per["L"]["delay"] or 0.0) + (per["L"]["fitted"] - per["R"]["fitted"])) if per["L"].get("fitted") is not None and per["R"].get("fitted") is not None else None)
    else:
        rel_ref = False
    if rel_ref and corrected.get("curve") and curve_on == "LR":
        # taken out of both inputs, the curve cancels in L over R: nothing of the device's response was corrected
        corrected["curveCancelled"], corrected["curve"] = corrected["curve"], None
    for c in "LR":
        p = read[c]
        g1 = _interp(p["f"], p["gain"], ref_hz)
        band = [(f, v) for f, v in zip(p["f"], p["gain"]) if _in_band(f)]
        # the band's ends themselves, where the curve reaches them between close points (a band centre seldom falls on
        # 20 Hz or 20 kHz: the lowest read -2.906 dB while the same table's 'At 20 Hz' read -3.020); never across a gap
        # as wide as a stepped sweep's, where a tone at 23 kHz, beyond the band, set the figure at 20 kHz
        span = None
        if len(p["f"]):
            band += list(_edge_values(p["f"], p["gain"]).items())
            span = _flat_span(p["f"])
        flat = (min(v for _, v in band) - g1, max(v for _, v in band) - g1) if band and g1 is not None else (None, None)
        gd, pd = _delays_of(p, fs, False, ref_hz)
        at = []
        g_abs = p.get("gainAbs") or p["gain"]       # against the generator (L over R), a target curve not taken out
        for hz in marks:
            rh, between = _mark_at(p["f"], hz)          # never a line across a wide gap out of the band: a near point, named, or nothing
            if rh is None:
                at.append({"hz": hz, "gain": None, "abs": None, "phase": None, "between": [num(between[0], 4), num(between[1], 4)]})
                continue
            ga, pa = _interp(p["f"], p["gain"], rh), _phase_at(p, rh)
            named = {"readHz": num(rh, 4)} if rh != hz else ({"readHz": _read_at(p["f"], [hz])[f"{hz:g}"]} if _read_at(p["f"], [hz]) else {})
            at.append(dict({"hz": hz, "gain": num(ga - g1, 4) if ga is not None and g1 is not None else None, "abs": num(_interp(p["f"], g_abs, rh), 4),
                            "phase": num(pa, 3)}, **named))
        chans[c] = {"playing": c in played, "gain1k": num(_interp(p["f"], g_abs, 1000.0)), "gainRef": num(_interp(p["f"], g_abs, ref_hz)), "at": at,
                    "flatMin": num(flat[0]), "flatMax": num(flat[1]), "flatSpan": span,
                    "phase20": num(_phase_at(p, 20.0), 3), "phase20k": num(_phase_at(p, 20000.0), 3),
                    # where the 20 Hz and 20 kHz readings were taken when no point lies there: a stepped sweep's end tone
                    "readAt": _read_at(p["f"], (20.0, 20000.0)),
                    "gd20us": num(_interp(p["f"], gd, 20.0), 2), "pd20kUs": num(_interp(p["f"], pd, 20000.0), 3),
                    "delayFrames": num(p["delay"], 4),
                    "delayMs": num(p["delay"] / fs * 1000, 5) if p["delay"] is not None else None,
                    "fittedDelayFrames": num(p.get("fitted"), 4), "gated": bool(p.get("gated")),
                    "extraDelayUs": num((p["fitted"] - p["delay"]) / fs * 1e6, 3)
                    if p.get("fitted") is not None and p["delay"] is not None else None,
                    "corners": corners(p["f"], p["gain"], g.get("bwRef", "Passband median"), ref_hz),
                    # what the readings are of: the device (L over R) or the reference itself, with the right input as reference
                    "readOf": ("L over R" if c == "L" else "the reference, against the generator") if rel_ref else "against the generator"}
        if p.get("effectiveAverages") is not None:     # noise [design F4/F5 5]: blocks averaged, overlap, effective averages
            chans[c].update({"averages": p.get("averages"), "overlapPct": p.get("overlapPct"), "effectiveAverages": p["effectiveAverages"]})
        if p.get("coh") is not None:                   # noise: how much of the output the input explains, in the band
            band = [(f, v, k) for k, (f, v) in enumerate(zip(p["f"], p["coh"])) if 20 <= f <= 20000]
            if band:
                mean = float(np.mean([b[1] for b in band]))
                # the lowest searched to the band's ends too, where the gap rule allows (_edge_values), as flatness is
                worst = min(band + [(e, v, None) for e, v in _edge_values(p["f"], p["coh"]).items()], key=lambda b: b[1])
                chans[c].update(cohMean=num(mean, 4), cohMin=num(worst[1], 4), cohMinAt=num(worst[0], 4))
    # an input the generator didn't play into has no response; the right input as the reference keeps its own, where it
    # carries the signal (one that reads none is its own noise against the generator: a check says so)
    # nor L over R, the device's own curve, where IN L heard the signal whichever output fed the device
    # (the channels whose readings are given, `channelsRead`: the window's tiles, the readings rows and the time views
    # go by these, so an L over R the headline and the verdict quote isn't shown as 'not playing')
    shown = "".join(c for c in "LR" if c in played or (c == "R" and "R" in reads and heard.get("R")) or (c == "L" and rel_ref and heard.get("L")))
    blank_unplayed(chans, shown, fr=True)
    rel = None
    # the pair's match and the phase between them only where both channels played (or R is the reference): with one
    # channel the other input holds crosstalk and noise, and a 'match' against it is no figure of the device
    pair = rel_ref or ("L" in played and "R" in played)
    if pair and len(fC) > 0:
        dg = np.array(pL["gain"]) - np.array(pR["gain"])
        # wrapped to +/-180, as the readings' are: a raw difference of two wrapped phases read +359.75 degrees for -0.25
        dp = (np.array(pL["phase"]) - np.array(pR["phase"]) + 180.0) % 360.0 - 180.0
        if rel_ref and riaa:                           # the L/R graph is the response: against the target, as the readings are
            rg, rp = M.riaa_response(fC, iec=riaa_iec)
            dg, dp = dg - rg, (dp - rp + 180.0) % 360.0 - 180.0
        rel = {"f": fC, "gain": dg.tolist(), "phase": dp.tolist()}
        r1 = _interp(fC, dg, 1000.0)
        # over the band's points and its ends where they are read between two near points (_edge_values), as the marks
        # at 20 Hz and 20 kHz are: the graph's last point inside can sit well short of 20 kHz
        # (a point just past an end, within EDGE_NEAR, counts as at it only where the end itself isn't read between two)
        edges = _edge_values(fC, dg)

        def inside(f):
            return 20 <= f <= 20000 or (_in_band(f) and (20.0 if f < 20 else 20000.0) not in edges)
        dev = ([abs(v - r1) for f, v in zip(fC, dg) if inside(f)] + [abs(v - r1) for v in edges.values()]) if r1 is not None else []
        # the largest difference itself, R-L with its sign, and where: a constant imbalance has no change from 1 kHz
        # (bandDevDb 0) but differs by its whole size across the band
        inb = [(f, -v) for f, v in zip(fC, dg) if inside(f)] + [(e, -v) for e, v in edges.items()]
        big = max(inb, key=lambda x: abs(x[1])) if inb else None
        match = {"at1kDb": num(-r1 if r1 is not None else None), "bandDevDb": num(max(dev) if dev else None),
                 "bandMaxDb": num(big[1]) if big else None, "bandMaxAt": num(big[0], 4) if big else None}
        # the phase between the two channels across the band, right less left: what a stereo spec quotes as "±2° 20 Hz -
        # 20 kHz", and what sets a stereo image; both channels have had the same delay taken out, so it is the device's
        rp = (-dp + 180.0) % 360.0 - 180.0
        # a stepped sweep's tones: read as each channel's phase is (_phase_at), the delay between the channels found
        # from the tones and taken out first, so a device with its own delay doesn't alias between them
        rpp = {"f": fC, "phase": rp.tolist(), "fitted": None, "sparse": stepped}
        inb = [(f, v) for f, v in zip(fC, rp) if inside(f)]
        for e in edges:                 # the band's ends, read as the marks are, where the gap rule allows
            pe = _phase_at(rpp, e)
            if pe is not None:
                inb.append((e, pe))
        if inb:
            fw, pw = max(inb, key=lambda x: abs(x[1]))
            match.update(phase1kDeg=num(_phase_at(rpp, 1000.0), 3), phase10kDeg=num(_phase_at(rpp, 10000.0), 3),
                         phase20kDeg=num(_phase_at(rpp, 20000.0), 3), phaseDevDeg=num(pw, 3), phaseDevAt=num(fw, 4))
    else:
        match = None
    # the series the graph shows, with the display settings applied
    graph = {}
    for c in "LR":
        p = per[c]
        f = np.asarray(p["f"])
        g1 = _interp(p["f"], p["gain"], ref_hz) or 0.0
        gain = np.asarray(p["gain"]) - (g1 if g["norm"] == "1 kHz" else 0.0)
        phase = np.asarray(p["phase"])
        tau = (p["delay"] or 0.0) / fs
        if g["delay"] == "Included":
            phase = ((phase - 360 * f * tau + 180) % 360 + 360) % 360 - 180
        gd, pd = _delays_of(p, fs, g["delay"] == "Included", ref_hz)       # from the phase with every delay out, the delay added as time
        graph[c] = {"f": [round(float(v), 3) for v in f], "gain": [round(float(v), 5) for v in gain],
                    "phase": [round(float(v), 4) for v in phase], "gd": [num(v, 3) for v in gd],
                    "pd": [num(v, 3) for v in pd]}           # null where a stepped sweep's phase can't be followed
        if p.get("coh") is not None:
            graph[c]["coh"] = [round(float(v), 4) for v in p["coh"]]
    if rel is not None and not ref_missing:          # never a curve named L over R divided by a reference that wasn't there
        r1 = _interp(rel["f"], rel["gain"], ref_hz) or 0.0
        # L over R's delay is what L's fit holds over R's; the analyzer's own cancels
        rel_p = {"f": rel["f"], "phase": rel["phase"], "gain": rel["gain"], "delay": 0.0, "sparse": stepped,
                 "fitted": (per["L"]["fitted"] - per["R"]["fitted"]) if per["L"].get("fitted") is not None and per["R"].get("fitted") is not None else None}
        rgd, rpd = _delays_of(rel_p, fs, False, ref_hz)
        graph["rel"] = {"f": [round(float(v), 3) for v in rel["f"]],
                        "gain": [round(float(v) - (r1 if g["norm"] == "1 kHz" else 0.0), 5) for v in rel["gain"]],
                        "phase": [round(float(v), 4) for v in rel["phase"]], "gd": [num(v, 3) for v in rgd],
                        "pd": [num(v, 3) for v in rpd]}
    loop = None
    src = {"L": ("L over R", rel)} if rel_ref and rel is not None else {c: (c, per[c]) for c in "LR" if c in played}
    left_out = [m for m in meta.get("missing") or [] if isinstance(m, dict)]       # the steps a stepped sweep left out
    if _loop_only:
        return {c: _loop_curve(p, [per[x] for x in (c if label == c else "LR")], steps, stepped, left_out) for c, (label, p) in src.items()} \
            if not ref_missing else {}
    if g.get("loop") != "On":
        # the response itself for the complex plane (Nyquist) and gain against phase (Nichols): against the generator,
        # the phase unwrapped
        graph["plane"] = {c: {"label": label, "f": [round(float(v), 3) for v in p["f"]], "gain": [round(float(v), 4) for v in p["gain"]],
                              "phase": [round(float(v), 3) for v in np.degrees(np.unwrap(np.radians(np.asarray(p["phase"], dtype=float))))]}
                          for c, (label, p) in src.items() if len(p["f"])}
    if g.get("loop") == "On" and not ref_missing:     # an injection without its reference: L against the generator is -T/(1+T)
        loop, graph["loop"] = {}, {}
        # the margins are read before the smoothing the graph is drawn with, on the finest bands: it rounds a resonance off,
        # and a crossover with it (1/24 octave: 27 degrees for 23)
        curves = analyse_fr(raw, dict(s, fr=dict(g, smooth="None")), _loop_only=True) if not stepped and g["smooth"] != "None" else \
            {c: _loop_curve(p, [per[x] for x in (c if label == c else "LR")], steps, stepped, left_out) for c, (label, p) in src.items()}
        for c, (label, p) in src.items():
            q = curves.get(c) or p
            lm = loop_margins(q["f"], q["gain"], q["phase"], g.get("loopInversion") or "auto", rel_ref, q.get("missing") or (), q.get("trusted"),
                              stepped=stepped)
            if not lm["ok"] or not len(p["f"]):
                continue
            fine = lm.pop("_phase")
            loop[c] = dict(lm, label=label)
            # the graph's own points on the turn the margins were read on
            fq = np.array([v for v, a, b in zip(q["f"], q["gain"], q["phase"]) if v > 0 and np.isfinite(a) and np.isfinite(b)], dtype=float)
            ph = np.asarray(p["phase"], dtype=float) - (180.0 if lm["inverted"] else 0.0)
            there = np.interp(np.log(np.maximum(np.asarray(p["f"], dtype=float), 1e-9)), np.log(fq), fine)
            ph = there + (ph - there + 180.0) % 360.0 - 180.0
            graph["loop"][c] = {"f": [round(float(v), 3) for v in p["f"]], "gain": [round(float(v), 4) for v in p["gain"]],
                                "phase": [round(float(v), 3) for v in ph]}
    stepFloor = stepOverFloor = None
    for c in chans:                                     # the time views' zero, per channel: a log sweep's only
        chans[c].update(irZeroMs=None, irDeviceMs=None)
    if meta["method"] == "Chirp":
        # the time views' zero, each channel's own: where its response arrives (the delay found in it), so a channel
        # later than the other is drawn and read from where it answers too; the analyzer's own where none was found
        # (an input that doesn't carry the signal). Their timing against each other is said as a figure (the graph's
        # hint), not shown as a shifted trace. Moved from the analyzer's own by whole frames, so the views keep its
        # sampling grid, as the flat device's floor is read on (a fraction of a frame moved a 51 us rise, 2.5 frames
        # at 48 kHz, by 4 us). L over R starts where the device answers: L's arrival over R's, in whole frames. Of every
        # channel whose readings are given (`shown`), not only those that played: the reference's arrival is found
        # whichever output fed it, and L over R is the device's whichever output fed the device
        own = loop_delay(raw) or 0.0
        found = {c: float(per[c]["fitted"]) for c in shown if heard.get(c) and per[c].get("fitted") is not None
                 and np.isfinite(per[c]["fitted"])}
        ir_zero = {c: own + (round(found[c] - own) if c in found else 0) for c in "LR" if c in shown}
        ref_lag = (round(found["L"] - found["R"]) if rel_ref and "L" in found and "R" in found else None)
        # (its own name: `reads`, the inputs read, is what the unheard check below goes over)
        ir, ir_reads = _analyse_fr_ir(raw, shown, g, ir_zero, against_R=rel_ref, ref_lag=ref_lag)
        for c in ir_zero:
            if rel_ref and c == "L":
                # L over R: no time after the generator; how far after the signal reaches IN R the device answers
                chans[c].update(irZeroMs=None, irDeviceMs=num(ref_lag / fs * 1000, 4) if ref_lag is not None else None)
            else:
                chans[c].update(irZeroMs=num(ir_zero[c] / fs * 1000, 5), irDeviceMs=num((ir_zero[c] - own) / fs * 1000, 4))
        graph["ir"] = ir
        # the sweep's spectrogram, from its recording: the sweep a rising line, each harmonic a line above it
        graph["spectrogram"] = sweep_spectrogram(raw, int(g.get("sgFrame", 2048)))
        harm = {}
        stim_len = (len(raw.arrays["stim"]) - 2 * SWEEP_MARGIN) / fs
        stim = raw.arrays["stim"].astype(float)
        ideal = M.impulse_response(stim, stim, fs, 0.0, None, taper=0.0)      # a perfect wire: the sweep's own leavings
        # the shape the sweep was played with, its cap too (left out, a capped curve's harmonics were corrected as if unlimited)
        meta_emph = {"emph": meta.get("emph") or "None", "emphTop": meta.get("emph_top") or "Unlimited"}
        for c, r in ir_reads.items():
            h_full = r.pop("_ungated")
            # against the device's gain as it was measured, before a calibration, a correction curve or a target curve
            # was taken out of the response (each of those moved every harmonic by its own gain)
            own_gain = per[c].get("gainRaw") or (np.asarray(per[c]["gain"], dtype=float) + (M.riaa_response(per[c]["f"], iec=riaa_iec)[0] if riaa else 0.0)).tolist()
            hm = sweep_harmonics(h_full, fs, stim_len, meta["f1"], meta["f2"], per[c]["f"], own_gain,
                                 SMOOTH_PER_OCTAVE[g["smooth"]], ideal,
                                 shape=(lambda x: emphasis_db(meta_emph, x)) if meta_emph["emph"] == "RIAA inv" else None)
            harm[c] = hm
            fa = np.asarray(hm["f"], dtype=float)
            def at(key, hz=1000.0):
                """The reading at hz, where the band there was read (not drawn across a gap from bands that were)."""
                seen = [i for i, v in enumerate(hm[key]) if v is not None]
                if not seen or hm[key][int(np.argmin(np.abs(fa - hz)))] is None:
                    return None
                return _interp(fa[seen], [hm[key][i] for i in seen], hz)
            r.update(sweepThd1k=num(at("thd"), 2), sweepH2_1k=num(at("h2"), 2), sweepH3_1k=num(at("h3"), 2))
            # what a harmonic at 1 kHz would have had to pass: "under -80 dB" says more than "none found"
            # the bound THD is under at 1 kHz: the harmonics found plus what each unseen one could hide. "under -72 dB"
            # says more than "none found", and more honestly than H2's floor alone did
            r["sweepFloor1k"] = hm["bound"][int(np.argmin(np.abs(fa - 1000.0)))] if len(fa) else None
            r["sweepThdBound1k"] = r["sweepFloor1k"]
            # the worst of some hundreds of bands is named only where it stands well clear of the floor there: the
            # largest of that many readings near the floor is the noise's luckiest draw, not the device's distortion
            band = [(x, v) for x, v, fl in zip(hm["f"], hm["thd"], hm["floor"])
                    if v is not None and 20 <= x <= 20000 and (fl is None or v >= fl + SWEEP_WORST_CLEAR_DB)]
            r["sweepThdMax"] = {"hz": max(band, key=lambda p: p[1])[0], "db": max(band, key=lambda p: p[1])[1]} if band else None
            chans[c].update(r)
        graph["harm"] = harm
        # what a perfectly flat device would read through the same band and roll-off: the floor for the step's rise
        stim = raw.arrays["stim"].astype(float)
        ideal = M.impulse_response(stim, np.roll(stim, int(round(loop_delay(raw) or 0.0))), fs, round(loop_delay(raw) or 0.0),
                                   gauss_f3=ir_edge_hz(fs, meta["f2"]))
        ideal_read = ir_views(ideal, fs)[1]
        stepFloor = ideal_read.get("stepRiseUs")
        stepOverFloor = ideal_read.get("stepOvershootPct")
    judged = "L" if rel_ref else played                 # the summary and the verdict: the device's response only
    stopped = meta.get("stopped") if stepped else None
    stop_cut = None                                     # what a stepped sweep's stop left unread that its points asked for
    if stopped:
        asked_hz = meta.get("asked") or [0.0, math.inf]
        got = [float(x) for c in judged for x in read[c]["f"]]
        top_hz = max(got) if got else None
        cut = []
        if asked_hz[0] <= ref_hz * EDGE_NEAR and asked_hz[1] >= ref_hz / EDGE_NEAR and any(chans[c]["gainRef"] is None for c in judged):
            cut.append(f"the reference frequency ({_span_words([ref_hz, ref_hz]).split(' – ')[0]})")
        end_hz = min(float(asked_hz[1]), 20000.0)
        if top_hz is not None and end_hz >= 20.0 and top_hz * EDGE_NEAR < end_hz:
            cut.append(f"the top asked for ({_span_words([end_hz, end_hz]).split(' – ')[0]})")
        if top_hz is None or cut:
            n_got = len(set(got))
            stop_cut = {"n": n_got, "read": _span_words([min(got), top_hz]) if n_got > 1 else _span_words([top_hz, top_hz]).split(" – ")[0] if n_got else None,
                        "short": " and ".join(cut) or "every frequency asked for"}
            for c in "LR":                              # a flatness over what the stop left is not the band's: none given, nor a verdict
                chans[c]["flatMin"] = chans[c]["flatMax"] = None
    devs = [max(abs(chans[c]["flatMin"] or 0), abs(chans[c]["flatMax"] or 0)) for c in judged if chans[c]["flatMin"] is not None]
    # no point of the response kept (a calibration whose span the run doesn't reach, every tone clipped): the summary
    # names no band, and the graphs say why in place of a drawing
    nothing_read = None
    if not any(len(read[c]["f"]) for c in judged) and not stop_cut:
        if cal_emptied and cal and len(cal.get("f") or []) >= 2:
            nothing_read = (f"Nothing read: the calibration covers {_span_words([float(cal['f'][0]), float(cal['f'][-1])])}, "
                            "and no frequency of this run lies within it")
        elif stepped and steps and all(st.get("overloaded") for st in steps):
            nothing_read = "Nothing read: every tone clipped the input"
        else:
            nothing_read = "Nothing read: no point of the response was kept"
    spans = [chans[c]["flatSpan"] for c in judged if chans[c].get("flatSpan")]
    flat_span = [max(x[0] for x in spans), min(x[1] for x in spans)] if spans else [20.0, 20000.0]
    unheard = {c: _interp(per[c]["f"], per[c]["gain"], 1000.0) for c in reads if c in heard and not heard[c]}
    if rel_ref:                                       # the device's gain is L over R, by the help's own words
        # but not where IN L heard nothing: L over R is then its noise over the reference, and the line below says so
        checks = [] if "L" in unheard else \
            loopback_check(s, _interp(read["L"]["f"], read["L"].get("gainAbs") or read["L"]["gain"], 1000.0), None, fs, at_hz=1000.0, label="L over R")
        checks += loopback_checks(s, {}, None, fs, 1000.0, {c: v for c, v in unheard.items() if c == "L"})
    else:                                             # each channel's own gain against the generator: the path's
        checks = loopback_checks(s, {c: _interp(per[c]["f"], per[c]["gain"], 1000.0) for c in played if len(per[c]["f"]) and c not in unheard},
                                 None if stepped else {c: per[c].get("fitted") for c in played}, fs, 1000.0,
                                 {c: v for c, v in unheard.items() if not (c == "R" and ref_missing)})    # the reference's own check says it
    if ref_missing:                                   # first: every reading below is of something else than was asked
        checks.insert(0, {"level": "bad", "text": f"L over R can't be formed: Reference is Right input, but {ref_why}, so the readings are of L against the generator"
                                                  + (" and the loop's margins aren't given" if g.get("loop") == "On" else "") + "."
                                                  + (" Is IN R on the device's input?" if ref_wiring else "")})
    checks += corrected.pop("calChecks", None) or []
    over = [st["f"] for st in steps if st.get("overloaded")] if stepped else []
    if meta.get("overloaded") or (over and len(over) == len(steps)):
        checks.append({"level": "bad", "text": "The input clipped during the sweep: choose a higher input range."})
    elif over:                                      # the tones that clipped, left out of the curve
        which = f"The tone at {W.hz(over[0])} clipped the input and is" if len(over) == 1 else \
            f"The {len(over)} tones from {W.hz(min(over))} clipped the input and are"
        checks.append({"level": "warn", "text": f"{which} left out of the flatness, the verdict and the curve: what it reads is the "
                                                "analyzer's input clipping, not the device. A higher input range reads it."})
    checks += proof_checks(meta, meas="fr")
    checks += louder_checks(meta, float(s["noise"]["mains"]))
    said = {}
    for c, late in sweep_late.items():                # a device later than the sweep's tail: its top wasn't recorded
        own_ms = (late["frames"] - (loop_delay(raw) or 0.0)) / fs * 1000
        said.setdefault((W.sig(own_ms), W.hz(late["hz"])), []).append(c)
    for (own, top), cs in said.items():
        checks.append({"level": "bad", "text": f"{' and '.join('IN ' + c for c in cs)}: the device's delay, {own} ms, with the analyzer's own, is "
                                               f"longer than the silence after the sweep ({W.sig(SWEEP_MARGIN / fs * 1000)} ms at {W.sig(fs / 1000)} kHz): "
                                               f"the top of its response arrived after the recording stopped, and the curve is left out above {top}."})
    if meta["method"] == "Noise":                     # a device so late that the record holds fewer blocks than asked
        asked = meta.get("navg") or (len(raw.arrays["stim"]) if meta.get("periodic") else None)
        said = {}
        for c in played:
            got = per[c].get("averages")
            if asked and got is not None and got < asked and heard.get(c, True) and per[c].get("fitted") is not None:
                own_ms = (per[c]["fitted"] - (loop_delay(raw) or 0.0)) / fs * 1000
                said.setdefault((W.sig(own_ms), got), []).append(c)
        for (own, got), cs in said.items():
            checks.append({"level": "warn", "text": f"{' and '.join('IN ' + c for c in cs)}: a device this late ({own} ms) leaves {got} of the {asked} "
                                                    "averages in the record: the rest of its response arrived after the recording stopped."})
    if stepped:                                     # where the tones are too far apart to follow the phase between them
        def _hzw(x):
            return f"{x / 1000:.3g} kHz" if x >= 1000 else f"{x:.3g} Hz"
        for c in (judged if rel_ref else played):
            fc = np.asarray(read[c]["f"], dtype=float)
            _, followed = _sparse_delay(fc, read[c]["phase"])
            if followed is not None and not followed.all():
                i = int(np.flatnonzero(~followed)[0])
                checks.append({"level": "warn", "text": f"{'L over R' if rel_ref else 'IN ' + c}: the phase turns more than a third of a cycle between "
                                                        f"the {_hzw(fc[i])} and {_hzw(fc[i + 1])} tones, even with the delay found from the tones taken out, "
                                                        "so it can't be followed there: the group delay beside such a step and the phase delay beyond it "
                                                        "are left out. More points per octave would follow it."})
    if meta["method"] == "Chirp" and not stepped and any(not per[c].get("gated") for c in played if len(per[c]["f"])):
        n_sw = len(raw.arrays["stim"])
        need = gate_length_needed(fs, float(meta["f1"]), float(meta["f2"]))
        checks.append({"level": "warn", "text": f"The sweep lasts {n_sw / fs:.2f} s at {fs // 1000} kHz: too short for the harmonics' echoes to be gated out of the "
                                                "response, so a distorting device's own harmonics ripple its low end (1 % H2 and H3: up to 0.3 dB peak to peak). "
                                                + (f"A length of {need // 1024}k or more gates them." if need else "A longer sweep would gate them.")})
    if g.get("cal") == "On" and not cal:
        checks.append({"level": "warn", "text": "Calibration is on but none is stored: measure the path without the device, "
                                                "then store that run as the calibration."})
    elif cal and cal.get("rate") and int(cal["rate"]) != int(fs):
        checks.append({"level": "warn", "text": f"The calibration was made at {int(cal['rate']) // 1000} kHz, this run at "
                                                f"{fs // 1000} kHz: the top of the band may not match."})
    if g.get("corr") == "On" and not curve:
        checks.append({"level": "warn", "text": "Correction is on but no curve is imported."})
    elif corrected.get("curveCancelled"):
        checks.append({"level": "warn", "text": "The correction curve, on both inputs, cancels in L over R: set it to the input whose path it belongs to."})
    if all(chans[c]["gainRef"] is None for c in played) and not (nothing_read and cal_emptied):
        asked = []
        if stopped:                                     # the tones asked for, not those kept, say whether it was inside
            try:
                asked = distinct_bins(step_points(g, "fr"), fs, 32768)
            except (MeasureError, KeyError, TypeError, ValueError):
                asked = []
        if asked and min(asked) * 0.999 <= ref_hz <= max(asked) * 1.001:
            checks.append({"level": "warn", "text": f"The sweep stopped before the reference frequency, {ref_hz:g} Hz: flatness has "
                                                    "nothing to read against."})
        else:
            checks.append({"level": "warn", "text": f"The reference frequency, {ref_hz:g} Hz, is outside the sweep: flatness has "
                                                    "nothing to read against."})
    if stopped:                                     # a stepped sweep stopped short (a limit, a cancel): it says why
        checks.append({"level": "warn", "text": "The sweep stopped early: " + stopped + "."
                       + (f" {'Only ' + stop_cut['read'] + ' was' if stop_cut['n'] else 'Nothing was'} read, short of {stop_cut['short']}: "
                          "no flatness is given." if stop_cut else "")})
    return {"meas": "fr", "fs": fs, "method": meta["method"], "level": meta["dbv"], "channelsPlayed": played, "channelsRead": shown, "refHz": ref_hz,
            "stopped": stopped, "stopReason": meta.get("stop_reason") if stopped else None,
            "inputRange": meta.get("input_range"), "overloaded": bool(meta.get("overloaded") or over), "channels": chans,
            # a stepped sweep's tones played, and of them those that clipped the input (no point of the curve)
            "tonesPlayed": len(steps) if stepped else None, "tonesClipped": len(over) if stepped else None,
            "match": match, "loop": loop, "graph": graph, "smoothing": g["smooth"] if not stepped else None, "corrected": corrected,
            "noise": meta.get("noise"), "nfft": meta.get("nfft"), "periodic": bool(meta.get("periodic")), "sweeps": meta.get("sweeps", 1),
            "stimulusRmsDbv": meta.get("stim_rms_dbv"),      # the level sets the stimulus's peak (as a sine's); this is its RMS
            "drive": meta.get("drive"), "loadOhms": meta.get("load_ohms") or None,
            "stepRiseFloorUs": stepFloor if not stepped else None,
            "irEdgeHz": num(ir_edge_hz(fs, meta.get("f2")), 1) if not stepped else None,     # the impulse and step views' Gaussian, -3 dB
            "stepOvershootFloorPct": stepOverFloor if not stepped else None,
            "target": (g.get("target") or "RIAA") if riaa else "Flat", "emphasis": meta.get("emph") or "None", "emphasisTop": meta.get("emph_top") or "Unlimited",
            "reference": "Right input" if rel_ref else "Generator",     # what the left channel's readings are against
            "referenceMissing": ref_missing,                # why the right input, chosen as the reference, couldn't be: a check says so
            "flatSpan": flat_span,                          # the part of 20 Hz - 20 kHz the flatness read: the sweep may not reach its ends
            "nothingRead": nothing_read,                    # why the response holds no point (the summary says it): None when it holds some
            "summary": (f"Stopped after {stop_cut['n']} point{'' if stop_cut['n'] == 1 else 's'}: no flatness" if stop_cut else nothing_read if nothing_read else
                        ("Within " if riaa else "Flat within ") + (f"{_flat_lo_hi(chans, judged)}" if devs else "±—") + " dB" + ((" of the RIAA + IEC curve" if riaa_iec else " of the RIAA curve") if riaa else "") + ", " + _span_words(flat_span))
            + (", L over R" if rel_ref and not nothing_read else "")
            + (f" · stopped early after the {_span_words([max(read[judged[0]]['f']), 0]).split(' – ')[0]} tone" if stopped and not stop_cut and len(read[judged[0]]["f"]) else "")
            + proof_note(meta),
            "retaken": list(meta.get("retaken") or []), "missing": list(meta.get("missing") or []),
            "checks": checks}


# -- stepped sweeps --------------------------------------------------------------------------------------------------------
POINT_READINGS = {"thdn": ("THD+N", "dB"), "thd": ("THD", "dB"), "gain": ("Gain", "dB"), "phase": ("Phase", "°"), "level": ("Level", "dBV"),
                  "xtalk": ("Crosstalk", "dB"), "imd": ("IMD", "dB")}


def step_feed(ctx: Ctx, unit: str = "Hz", trace: str = "", first: str = "thdn") -> Callable:
    """What a stepped sweep is given to call after each step (qa403.sweep on_step): the step handed on as a point of
    the growing curve, its readings with `first` leading (the one a graph shows unless asked for another)."""
    order = [first] + [k for k in ("thdn", "thd", "gain", "phase", "level") if k != first]

    def on_step(st) -> None:
        p = {"trace": trace, "x": num(st.freq_hz if unit == "Hz" else st.level_dbv, 4), "unit": unit}
        for c, r in st.readings.items():
            v = {"thdn": r.thdn_db, "thd": r.thd_db, "gain": r.gain_db, "phase": r.phase_deg, "level": r.fundamental_dbv}
            p[c] = {k: num(v[k], 3) for k in order}
        ctx.point(p)
    return on_step


def step_preview(raw: Raw, i: int, win: str = "Hann") -> dict:
    """One step of a stepped sweep as it was recorded: its spectrum and a triggered view of its waveform (with the
    residual), to see a step's harmonics, or clipping arriving, beside the sweep's curves."""
    steps = raw.meta.get("steps") or []
    if not 0 <= i < len(steps):
        raise IndexError(f"step {i + 1}: the run has {len(steps)}")
    st = steps[i]
    xs = {c: step_block(raw, c, i)[:int(st.get("n") or 0) or None] for c in "LR"}       # the step's first block
    w = WINDOW_KEYS.get(win, "hann")
    sps = {c: M.spectrum(x - x.mean(), raw.fs, w) for c, x in xs.items()}
    f0 = st.get("f")
    return {"i": i, "n": len(steps), "f": num(f0, 4), "dbv": num(st.get("dbv"), 3), "inputRange": st.get("input_range"),
            "overloaded": bool(st.get("overloaded")), "window": win, "fundamentalHz": num(f0, 4),
            "spectrum": spectrum_graph(sps, raw.fs), "waveform": scope_graph(xs, raw.fs, f0)}


FLOOR_CANCELLED = "cancelled during the noise floor: every step was measured, the floor is left out"


def stopped_check(stopped: str) -> str:
    """A stepped sweep's stop as its check says it: "The sweep stopped early: …", or, for a Stop in the noise floor
    after every step was measured, that alone (the sweep itself wasn't cut short)."""
    if stopped == FLOOR_CANCELLED:
        return "Stopped during the noise floor: every step was measured, the floor is left out."
    return "The sweep stopped early: " + stopped + "."


def add_floor(ctx: Ctx, raw: Raw, n: int) -> Raw:
    """After a sweep: the generator off, one block on each input range the sweep used ("fL", "fR", in the order of
    meta floor_ranges), for the noise-floor trace."""
    # per (input range, output range) the steps used (E3): the outputs' own noise follows their range (on a loopback
    # -112 dBV on -12, -98 on +18), so a floor read with the outputs resting on -12 dBV was 5 dB optimistic for a
    # 0 dBV sweep on the +8 range and 14 dB on +18, and generator noise read as distortion where the trace lifted away
    pairs = sorted({(int(st["input_range"]), st.get("output_range")) for st in raw.meta.get("steps", []) if st.get("input_range") is not None},
                   key=lambda p: (p[0], -999 if p[1] is None else p[1]))
    if not pairs:
        return raw
    fl, fr = [], []
    qa = ctx.qa
    pin = qa.output_pin
    try:
        for k, (r, out) in enumerate(pairs):
            ctx.check()
            ctx.progress(k, len(pairs), f"Noise floor: the generator off, input {r:+d} dBV" + (f", output on {int(out):+d} dBV" if out is not None else ""))
            _set_range(ctx, r)
            qa.output_pin = int(out) if out is not None else pin
            rec = qa.record(n)
            fl.append(rec.left.astype(np.float32))
            fr.append(rec.right.astype(np.float32))
        ctx.check()                                    # a Stop during the last block: as during any other
    except Cancelled:
        # a Stop with every step in hand keeps the sweep, cut short and with no verdict, as a Stop part-way does; the floor
        # pairs read so far are left out too: a missing pair would borrow another output range's floor, 5 to 14 dB off
        raw.meta["cancelled"] = True
        raw.meta["stopped"] = FLOOR_CANCELLED
        return raw
    finally:
        qa.output_pin = pin
    raw.arrays["fL"], raw.arrays["fR"] = np.stack(fl), np.stack(fr)
    raw.meta["floor_ranges"] = [r for r, _ in pairs]
    raw.meta["floor_pairs"] = [[r, out] for r, out in pairs]
    return raw


def floor_for(floors: dict, st: dict):
    """The generator-off floor for a step: the one read on its (input range, output range), else any on its input range."""
    r = int(st["input_range"]) if st.get("input_range") is not None else None
    if r is None:
        return None
    out = st.get("output_range")
    return floors.get((r, out)) or next((v for (ri, _), v in floors.items() if ri == r), None)


def sweep_floors(raw: Raw, lo: float, hi: float, win: str, wt: str) -> Dict[tuple, Dict[str, float]]:
    """{(input range, output range): {"L": dBV, "R": dBV}}: the noise read with the generator off, in the band and
    weighting (older runs: the output range None, one floor per input range)."""
    out: Dict[tuple, Dict[str, float]] = {}
    if "fL" not in raw.arrays:
        return out
    pairs = raw.meta.get("floor_pairs") or [[r, None] for r in (raw.meta.get("floor_ranges") or [])]
    for k, (r, o) in enumerate(pairs):
        key = (int(r), None if o is None else int(o))
        out[key] = {}
        for c in "LR":
            x = raw.arrays["f" + c][k].astype(float)
            out[key][c] = _band_rms(M.spectrum(x - x.mean(), raw.fs, win), lo, hi, wt)
    return out


def floors_of(raw: Raw, g: dict, s: Optional[dict] = None) -> Optional[List[dict]]:
    """[{range, outputRange, L, R}]: the generator-off noise, dBV, on each (input range, output range) the sweep used;
    None when it wasn't read. s: the settings, for the project's weighting curve where the weighting uses it."""
    lo, hi = band_of(g, raw.fs)
    fl = sweep_floors(raw, lo, hi, WINDOW_KEYS[g["win"]], weighting_of(g, s))
    return [{"range": r, "outputRange": o, "L": num(v["L"], 2), "R": num(v["R"], 2)}
            for (r, o), v in sorted(fl.items(), key=lambda kv: (kv[0][0], -999 if kv[0][1] is None else kv[0][1]))] or None


def _stepped_raw(meas: str, fs: int, res, meta: dict) -> Raw:
    """The steps' recordings: one row a step when they are all one length, else end to end (adaptive FFT sizes), each
    step's meta saying where its own starts ("at") and how long it is ("len")."""
    steps = []
    left, right = [], []
    at = 0
    for st in res.steps:
        l, r, start = st.raw
        left.append(l.astype(np.float32))
        right.append(r.astype(np.float32))
        steps.append({"set": st.set_value, "f": st.freq_hz, "dbv": st.level_dbv, "input_range": st.input_range,
                      "output_range": st.output_range, "tries": st.tries, "settled": st.settled, "overloaded": st.overloaded,
                      "retried": st.retried, "block_start": int(start), "n": int(st.n or len(l)), "avg": int(st.averages),
                      "at": at, "len": len(l), **({"regulated": st.regulated} if getattr(st, "regulated", None) else {}),
                      **({"spread": round(st.spread_db, 4)} if getattr(st, "spread_db", None) is not None else {})})
        at += len(l)
    if not steps and getattr(res, "missing", None):
        raise MeasureError(W.minus(f"Every point was left out: none held the tone asked for, even taken again with a longer dwell "
                                   f"(the first: {res.missing[0]['why']}). Is the device on and connected, and its output reaching the inputs?"))
    if not steps:
        raise MeasureError(res.stopped or "no steps measured")
    meta = dict(meta, steps=steps, stopped=res.stopped, retaken=list(getattr(res, "retaken", None) or []),
                top_dbv=getattr(res, "top_dbv", None), louder=list(getattr(res, "louder", None) or []),
                missing=[dict(m, why=W.minus(m["why"])) for m in (getattr(res, "missing", None) or [])])
    if len({len(x) for x in left}) == 1:
        return Raw(meas, fs, {"L": np.stack(left), "R": np.stack(right)}, meta)
    return Raw(meas, fs, {"L": np.concatenate(left), "R": np.concatenate(right)}, meta)


def prove_of(s: dict, gain_hz: Optional[float]) -> dict:
    """What a stepped sweep proves each step against (qa403.sweep's prove): the mains, whose hum is never taken for the
    strongest line, and where the gain it starts from was measured (the probe's frequency); None where the level is the
    generator's own, so nothing is expected of a step's level until one's tone is heard."""
    return {"mains": float(s["noise"]["mains"]), "gainHz": gain_hz}


def proof_note(meta: dict, unit: str = "Hz") -> str:
    """The summary's word on points a sweep left out ("" when none): not in the curve, so nothing is graded there."""
    _, out = W.retake_points(meta, unit)
    if not out:
        return ""
    return W.minus(f" · {W.retake(0, len(out))} ({W.where(out, unit, 3)}), not judged")


def _proof_cause(meas: str, unit: str) -> str:
    """What to look at on the bench when a sweep's points were left out, with the controls the measurement has."""
    if meas == "imd":
        return ("The second take played the pair half a second longer first, so check the hookup and the device: one slower "
                "still, a gate or an auto-mute that shuts it off at low levels, or a block dropped on the way.")
    has = "Dwell, or Settling" if meas in ("tvf", "tvl") else "Dwell"
    return (f"A device slower than the dwell (give it more {has}), "
            + ("a gate or an auto-mute that shuts it off at low levels, " if unit == "dBV" else "") + "or a block dropped on the way.")


def proof_checks(meta: dict, unit: str = "Hz", meas: str = "") -> List[dict]:
    """A sweep's retaken and left-out points as checks: the left-out ones a warning (the run is suspect), the retaken a note.
    meas: whose controls the advice names (tvf and tvl have Dwell and Settling; IMD neither)."""
    again, out = W.retake_points(meta, unit)
    checks = []
    if out:
        miss = meta.get("missing") or []
        said = [(f"{label}: " if unit != "Hz" else f"{W.WAY[m['driven']]}: " if m.get("driven") in W.WAY else "") + m["why"]
                for label, m in list(zip(out, miss))[:3]]
        checks.append(ck("warn", "sweep.points_left_out", W.minus(
            f"{W.retake(0, len(out))} of the curve: {'its block' if len(out) == 1 else 'their blocks'} didn't hold the tone "
            f"asked for, even taken again with a longer dwell ({'; '.join(said) + ('; …' if len(out) > 3 else '')}). "
            f"{_proof_cause(meas, unit)} No limit is graded where no point is kept."), "points-left-out", ["*"],
            at=[(m.get("dbv") if unit == "dBV" else m.get("f")) for m in (meta.get("missing") or []) if isinstance(m, dict)
                and (m.get("dbv") if unit == "dBV" else m.get("f")) is not None]))
    if again:
        checks.append(ck("ok", "sweep.points_retaken", W.minus(
            f"{W.retake(len(again), 0)}: {W.where(again, unit)}. The first block didn't hold the tone asked for, or not at the "
            "level the gain so far led to expect; the second, after a longer dwell, did, or read the tone as the first had (the "
            "device's own response: a steep slope, a notch), and is the one kept."), "point-retaken",
            at=[x for x in (meta.get("retaken") or []) if isinstance(x, (int, float))]))
    return checks


def louder_checks(meta: dict, mains: float, unit: str = "Hz") -> List[dict]:
    """A stepped sweep's kept steps whose tone was heard and held under a stronger line (meta's louder, from the sweep's
    proof): an ok check naming the loudest such line, with the tone's level on the same input beside it; and a warning
    where the lines sit on the other mains frequency's multiples and not the project's (50 Hz hum with Mains set to 60,
    or the reverse), whose hum is then not set aside. The warning says where the line sits, not that it is mains: a
    device's own line (a whistle at 450 Hz) can sit on a multiple too. A level sweep's steps are named as the page's
    axis and the retake notes name them: where the level was set at the output, by the output each step aimed at."""
    lou = [x for x in (meta.get("louder") or []) if isinstance(x, dict) and x.get("hz") is not None]
    if not lou:
        return []
    key = (lambda x: round(float(x["dbv"]), 4)) if unit == "dBV" else (lambda x: round(float(x["f"]), 3))
    pts = sorted({key(x) for x in lou})
    top = max(lou, key=lambda x: x["lineDbv"])
    if unit == "dBV":
        # by the output aimed at where the drive is in volts or watts, else the level at the device (retake_points' words)
        pts = W.retake_points({"drive": meta.get("drive"), "steps": meta.get("steps"), "retaken": pts}, "dBV")[0]
    where_ = W.where(pts, unit, 3)
    tone = (f", where the tone read {float(top['toneDbv']):.1f} dBV" if isinstance(top.get("toneDbv"), (int, float))
            and math.isfinite(top["toneDbv"]) else "")
    checks = [ck("ok", "sweep.louder_line", W.minus(
        f"At {len(pts)} step{'' if len(pts) == 1 else 's'} ({where_}) another line was stronger than the tone, at its "
        f"strongest {W.hz(top['hz'])} ({top['lineDbv']:.1f} dBV on IN {top['input']}{tone}); the tone was still heard clear "
        "of the noise beside it, read and kept."), "louder-line", at=sorted({key(x) for x in lou}))]
    other = OTHER_NOMINAL.get(float(mains))

    def on(hz_: float, m: float, b: float) -> bool:
        h = round(hz_ / m)
        return 1 <= h <= SW.PROVE_MAINS_ORDERS and abs(hz_ - h * m) <= b

    if other is not None:
        off = [x for x in lou if on(float(x["hz"]), other, float(x.get("binHz") or 1.0))
               and not on(float(x["hz"]), float(mains), float(x.get("binHz") or 1.0))]
        if off:
            m = max(off, key=lambda x: x["lineDbv"])
            n = int(round(float(m["hz"]) / other))
            at = f"{other:g} Hz" if n == 1 else f"the {_ordinal(n)} multiple of {other:g} Hz"
            checks.append(ck("warn", "sweep.louder_other_mains", W.minus(
                f"The line stronger than the tone, at {W.hz(m['hz'])}, sits on {at}, the other mains frequency, not on a "
                f"multiple of the {float(mains):g} Hz the Mains setting gives: if it is hum and the mains here is {other:g} Hz, "
                f"set Mains to {other:g} Hz under Noise & hum (its hum is then set aside, and hum checks read the right lines)."),
                "mains-other", at=sorted({key(x) for x in off})))
    return checks


def proof_unit(meas: str, results: dict) -> str:
    """What a sweep's points are told by: "dBV" for a level sweep (tvl, an IMD pair swept in level), else "Hz"."""
    return "dBV" if meas == "tvl" or (meas == "imd" and (results or {}).get("mode") == "Sweep") else "Hz"


def proof_line(results: dict, unit: str = "Hz") -> str:
    """The job log's one line on what a sweep retook and left out: "3 points retaken: 2 kHz, 5 kHz, 8 kHz"; "" for none."""
    again, out = W.retake_points(results, unit)
    parts = ([f"{W.retake(len(again), 0)}: {W.where(again, unit)}"] if again else []) + ([f"{W.retake(0, len(out))}: {W.where(out, unit)}"] if out else [])
    return W.minus(" · ".join(parts))


def step_block(raw: Raw, c: str, i: int) -> np.ndarray:
    """Step i's recording on channel c (every block of it, end to end)."""
    a = raw.arrays[c]
    if a.ndim == 2:
        return a[i].astype(float)
    st = raw.meta["steps"][i]
    return a[st["at"]:st["at"] + st["len"]].astype(float)


REGULATE_TOL_DB = 0.1             # a regulated sweep holds the output within this of its target ...
REGULATE_TRIES = 4                 # ... in at most this many readings a step


def acquire_tvf(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["tvf"], wiring(s["path"])
    band_of(g, qa.sample_rate)                         # a band the analysis can't read is refused before anything plays
    if g.get("source") == "Outside source":            # a record, CD, tape or DAC plays the tones: listen for them
        return _outside.acquire(ctx)
    top = qa.sample_rate * 0.45
    pts, ns = sweep_sizes([f for f in step_points(g, "tvf") if f <= top], qa.sample_rate, int(g["fft"]), g.get("fftMode") == "Adaptive")
    if not pts:
        raise MeasureError("no frequencies between Start frequency and Stop frequency" if g["pts"] != "Custom" else
                           f"the list holds no frequency up to {top / 1000:g} kHz, the top at this sample rate")
    rng = g["range"]
    drive, dbv, gain = _drive_and_level(ctx, "tvf", PROBE_HZ, w["channels"], found=False, careful=g.get("approach") == "Careful")
    _emphasis_top(ctx, "tvf", dbv, max(pts))
    if drive is not None:
        level_found(ctx)
    hold = drive is not None and g.get("regulate") == "On" and g.get("emph") != "RIAA inv"
    # where the sweep raises the generator after its level is set (level regulation, the Careful approach), every
    # acquisition is held as a level sweep's are, by what the input that doesn't play read in the one before
    # (app.idle.Watch, from the reading at the level set); one held ends the sweep there
    rises = drive is not None and (hold or g.get("approach") == "Careful")
    watch = _idle.Watch(qa, w["channels"], ctx.idle.get("last"), stop_exc=SW._StopNow) if rises else None
    step_no = [1]

    def label(k, n, v):
        step_no[0] = k + 1
        ctx.progress(k, n, f"{v:g} Hz")
    res = SW.frequency_sweep(watch or qa, pts, dbv, n=int(g["fft"]), channels=w["channels"], averages=int(g.get("avg") or 1), ns=ns,
                             levels=[dbv + e for e in emphasis_db(g, pts)] if g.get("emph") == "RIAA inv" else None,
                             regulate={"target": drive["targetDbv"], "tol": REGULATE_TOL_DB, "tries": REGULATE_TRIES} if hold else None,
                             input_range="auto" if rng == "Auto" else int(rng), gain_guess_db=gain, dwell_s=float(g["dwell"]),
                             settle_db=g["settle"], settle_floor_dbv=g.get("settleFloor"), settle_pick="median" if g.get("settleOn", "Keep the last").startswith("Keep the median") else "last", keep_raw=True,
                             should_stop=(lambda: ctx.should_stop() or watch.stop is not None) if watch else ctx.should_stop,
                             stop_level_dbv=input_limit_dbv(s), stop_level_why=limit_words(s)[1],
                             progress=label, on_step=step_feed(ctx),
                             prove=prove_of(s, PROBE_HZ if drive is not None else None),
                             careful=g.get("approach") == "Careful",
                             hold_offered=drive is not None and g.get("emph") != "RIAA inv")
    held_short = watch is not None and watch.stop is not None and not ctx.should_stop()
    if held_short:
        res.stopped, res.stop_reason = _idle.stop_words(f"step {step_no[0]}", *watch.stop), "level"
        if not res.steps:
            raise MeasureError(res.stopped[:1].upper() + res.stopped[1:] + ".")
    cancelled = bool(res.stopped and res.stopped.startswith("cancelled"))
    if cancelled and len(res.steps) < KEEP_STEPS:
        raise Cancelled(res.stopped)
    raw = _stepped_raw("tvf", qa.sample_rate, res, {"dbv": dbv, "channels": w["channels"], "out_wiring": w["out"],
                                                    "in_wiring": w["in"], "drive": drive, "load_ohms": load_ohms(s),
                                                    "cancelled": cancelled, "emph": g.get("emph", "None"),
                                                    **({"stopped": res.stopped, "stop_reason": "level", "heldShort": True}
                                                       if held_short else {})})
    return add_floor(ctx, raw, int(g["fft"])) if g.get("floor", "On") == "On" and not cancelled and not held_short else raw


def acquire_tvl(ctx: Ctx) -> Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["tvl"], wiring(s["path"])
    band_of(g, qa.sample_rate)                         # a band the analysis can't read is refused before the probe plays
    chans = w["channels"]
    f = float(g["freq"])
    drive = drive_of("tvl", s)
    gain, targets, note = 0.0, None, None
    own = g.get("plan") == "Custom"
    if drive is None:
        levels = level_list(g, "dBV") if own else step_points(g, "tvl")
        label = lambda k, n, v: ctx.progress(k, n, f"{v:+g} dBV")              # noqa: E731
    else:
        # The steps are output levels; each plays the generator level the probe's gain says reaches it, and the plan
        # ends at the ceiling.
        targets = ([round(_out_dbv(v, drive["by"], drive["loadOhms"] or 0.0), 4) for v in level_list(g, drive["unit"])] if own else
                   step_points({"from": drive["fromDbv"], "to": drive["targetDbv"], "step": g["step"]}, "tvl"))
        pr = probe_gain(ctx, drive["targetDbv"], f, chans)
        gain = max(pr["gainDb"].values())
        levels = [round(t - gain, 4) for t in targets]
        # a step within CEILING_TOL_DB above the ceiling plays at the ceiling; one further above is left out
        kept = [(t, h) for t, h in ((t, at_ceiling(lv, drive_ceiling(drive))) for t, lv in zip(targets, levels)) if h is not None]
        if not kept:
            drive_generator(drive, pr, targets[0])              # raises: even the first step is above the ceiling
        # each input that doesn't play, by what it read at the probe (app.idle): a first step that would pass the line is
        # refused before the level is said to be found; every acquisition after it is held by the one before (Watch)
        try:
            idle_hold(ctx, ctx.idle.get("probe"), kept[0][1],
                      f"the sweep's first step, {_out_value(kept[0][0], drive)} at the device's output,", "the probe")
        except MeasureError as e:
            raise probed(e, pr, drive.get("loadOhms")) from None
        level_found(ctx)
        if len(kept) < len(levels):
            top = kept[-1][0]
            note = (f"The sweep's last step aims at {_out_value(top, drive)}: the gain reads {gain:+.2f} dB, so a step "
                    f"further takes more than the {drive_ceiling(drive):+.1f} dBV ceiling at the device.")
        levels, targets = [h for _, h in kept], [t for t, _ in kept]
        drive.update(pr, generatorDbv=levels[-1], generatorFrom=levels[0], endsAtCeiling=note is not None)
        label = lambda k, n, v: ctx.progress(k, n, _out_value(v + gain, drive))  # noqa: E731
    stop = None if g["stopAt"] == "Off" else 20 * math.log10(float(g["stopAt"]) / 100)
    rng = g["range"]
    # each step's stop reading, and the refining's, read THD+N as the table does: the run's band, weighting and window
    # (the defaults, 20 Hz-20 kHz unweighted, couldn't see a 10 kHz tone's H3 and let a sweep play on into clipping)
    lo, hi = band_of(g, qa.sample_rate)
    how = dict(lo=lo, hi=hi, weighting=weighting_of(g, s), window_name=WINDOW_KEYS[g["win"]])
    # every acquisition the sweep makes (a sighting, a regulating try, a retake, a refining step) is held first by what the
    # inputs that don't play read in the one before (app.idle.Watch); one held ends the sweep there, as its own stop at a
    # level does, keeping what it measured
    watch = _idle.Watch(qa, chans, ctx.idle.get("probe") if drive is not None else None, stop_exc=SW._StopNow)
    step_no = [1]

    def numbered(k, n, v):
        step_no[0] = k + 1
        label(k, n, v)
    held_stop = lambda: ctx.should_stop() or watch.stop is not None          # noqa: E731
    res = SW.level_sweep(watch, levels, f, n=int(g["fft"]), channels=chans, averages=int(g.get("avg") or 1), **how,
                         input_range="auto" if rng == "Auto" else int(rng), gain_guess_db=gain, dwell_s=float(g["dwell"]),
                         settle_db=g["settle"], settle_floor_dbv=g.get("settleFloor"), settle_pick="median" if g.get("settleOn", "Keep the last").startswith("Keep the median") else "last", stop_thdn_db=stop, stop_level_dbv=input_limit_dbv(s), stop_level_why=limit_words(s)[1], keep_raw=True,
                         should_stop=held_stop, progress=numbered, on_step=step_feed(ctx, "dBV"), prove=prove_of(s, f if drive is not None else None))
    held_short = watch.stop is not None and not ctx.should_stop()
    if held_short:
        res.stopped, res.stop_reason = _idle.stop_words(f"step {step_no[0]}", *watch.stop), "level"
        if not res.steps:
            raise MeasureError(res.stopped[:1].upper() + res.stopped[1:] + ".")
        if drive is not None:
            # what it reached, not what it planned: the highest level a kept step played, and no ceiling note
            note = None
            drive.update(generatorDbv=round(max(st.level_dbv for st in res.steps), 4), endsAtCeiling=False)
    cancelled = bool(res.stopped and res.stopped.startswith("cancelled"))
    if cancelled and len(res.steps) < KEEP_STEPS:
        raise Cancelled(res.stopped)
    if targets is not None:
        # each step's output target by the level it played, not by its place in the plan: a level left out (its block
        # didn't hold the tone) would shift every later step's target by one; a left-out level keeps its own
        target_of = {round(lv, 4): t for lv, t in zip(levels, targets)}
        targets = [target_of.get(round(st.set_value, 4), round(st.level_dbv + gain, 4)) for st in res.steps]
    refined = 0
    # the step that stopped the sweep, and the refining steps played after it, by what they are: the table sorts them all
    # by level, and the worst THD+N short of the stop must know which they were
    import re
    said = re.search(r"\bstep (\d+)\b", res.stopped or "")
    stopper = res.steps[-1] if said and res.steps and not cancelled and int(said.group(1)) == len(res.steps) else None
    extra = []
    # no refining after an overload stop: what clipped there is the analyzer's input, and a mark bracketed by a clipped
    # step would put the device's clipping where the analyzer's is
    if drive is not None and not cancelled and len(res.steps) > 1 and res.stop_reason != "overload" and not held_short:
        # the output where THD+N first rises through 1, 3 and 10 %: read between two steps 2 dB apart it was always on
        # the optimistic side (hard clipping: +0.64 dB, 15.8 % in watts, at 1 %), yet quoted to three figures. Each
        # mark is refined by halving between the steps either side, to TVL_REFINE_DB, as maximum output does.
        def run_one(lv):
            r1 = SW.level_sweep(watch, [lv], f, n=int(g["fft"]), channels=chans, averages=int(g.get("avg") or 1), **how,
                                input_range="auto" if rng == "Auto" else int(rng), gain_guess_db=gain, dwell_s=float(g["dwell"]),
                                settle_db=g["settle"], settle_floor_dbv=g.get("settleFloor"), settle_pick="median" if g.get("settleOn", "Keep the last").startswith("Keep the median") else "last", stop_level_dbv=input_limit_dbv(s), stop_level_why=limit_words(s)[1], keep_raw=True, should_stop=held_stop,
                                prove=prove_of(s, f))
            res.retaken += r1.retaken                # a refining step proves its tone as the sweep's own steps do
            res.missing += r1.missing
            if r1.top_dbv is not None:               # and what it played reached the load
                res.top_dbv = r1.top_dbv if res.top_dbv is None else max(res.top_dbv, r1.top_dbv)
            return r1.steps[0] if r1.steps else None
        for c in chans:
            for pct in THDN_MARKS:
                thr = 20 * math.log10(pct / 100)
                for _ in range(TVL_REFINE_MAX):
                    ordered = sorted(res.steps, key=lambda st: st.level_dbv)
                    pair = None
                    for a, b in zip(ordered, ordered[1:]):
                        ra, rb = a.readings.get(c), b.readings.get(c)
                        if ra is None or rb is None or ra.thdn_db is None or rb.thdn_db is None or a.overloaded or b.overloaded:
                            continue
                        if ra.thdn_db <= thr < rb.thdn_db:
                            pair = (a, b)
                            break
                    if pair is None or pair[1].level_dbv - pair[0].level_dbv <= TVL_REFINE_DB:
                        break
                    ctx.check()
                    mid = round(0.5 * (pair[0].level_dbv + pair[1].level_dbv), 4)
                    ctx.progress(len(res.steps), len(res.steps) + 1, f"Refining {pct:g} % THD+N: {mid:+.2f} dBV")
                    st = run_one(mid)
                    if st is None:
                        break
                    res.steps.append(st)
                    extra.append(st)
                    refined += 1
                    if targets is not None:
                        targets.append(round(mid + gain, 4))
        if refined:
            order = sorted(range(len(res.steps)), key=lambda i: res.steps[i].level_dbv)
            res.steps = [res.steps[i] for i in order]
            if targets is not None:
                targets = [targets[i] for i in order]
            if stopper is not None:
                # "at step 9" was the order played; the table shows the steps by level, refining steps among them
                k = next(i for i, st in enumerate(res.steps) if st is stopper) + 1
                res.stopped = re.sub(r"\bstep \d+\b", f"step {k}", res.stopped)
        if watch.stop is not None and not ctx.should_stop():
            # held while refining (an input that doesn't play, app.idle): that is what the run says, and nothing more
            # is acquired (no noise floor)
            held_short = True
            res.stopped, res.stop_reason = _idle.stop_words("a refining step", *watch.stop), "level"
            stopper = None
    if targets is not None:
        for m in res.missing:                        # a left-out level by the output it aimed at, as the page reads levels
            m["target"] = target_of.get(round(m["dbv"], 4), round(m["dbv"] + gain, 4))
    raw = _stepped_raw("tvl", qa.sample_rate, res, {"f": f, "channels": chans, "out_wiring": w["out"],
                                                     "in_wiring": w["in"], "drive": drive, "load_ohms": load_ohms(s),
                                                     "stop_reason": res.stop_reason, "note": note, "cancelled": cancelled,
                                                     "refined": refined, **({"heldShort": True} if held_short else {})})
    if targets is not None:
        for st, t in zip(raw.meta["steps"], targets):
            st["target"] = t
    for st, m in zip(res.steps, raw.meta["steps"]):
        if any(st is x for x in extra):
            m["refine"] = True                       # played after the sweep, between two of its steps, to place a mark
        if st is stopper:
            m["stop"] = True                         # the step that stopped the sweep
    # (after a hold for an input that doesn't play nothing more is acquired: no noise floor)
    return add_floor(ctx, raw, int(g["fft"])) if g.get("floor", "On") == "On" and not cancelled and not held_short else raw


def _out_value(dbv: float, d: dict) -> str:
    """An output level in the drive's own unit: '2.83 V' or '1.00 W'."""
    if d["unit"] == "V":
        return f"{10 ** (dbv / 20):.3g} V"
    return f"{10 ** (dbv / 10) / d['loadOhms']:.3g} W"


def loop_delay(raw: Raw) -> Optional[float]:
    """The analyzer's own output-to-input delay, as stored with the run (older runs: the value in qa403.sweep)."""
    stored = (raw.meta.get("analyzer") or {}).get("loopbackDelayFrames")
    return float(stored) if stored is not None else LOOPBACK_DELAY_FRAMES.get(raw.fs)


def steps_calibration(cal: Optional[dict], raw: Raw) -> Optional[dict]:
    """The stored loopback calibration (frCorrection.cal) where it fits this stepped sweep: the same sample rate and
    wiring, both channels' curves there; else None (a mismatched one isn't applied: it would put the wrong path in)."""
    if not cal or not cal.get("f") or int(cal.get("rate") or 0) != int(raw.fs):
        return None
    meta = raw.meta
    if cal.get("outWiring") and cal.get("inWiring") and (cal["outWiring"] != meta.get("out_wiring") or cal["inWiring"] != meta.get("in_wiring")):
        return None
    if not any(cal.get(c) for c in "LR"):
        return None
    return cal


def analyse_steps(raw: Raw, g: dict, kind: str, read: Optional[str] = None) -> List[dict]:
    """Each step's readings, per input. `read` names the inputs to read (both are recorded whatever plays): the ones
    whose outputs played unless given; Frequency response gives the right input as well when it is the reference, which
    listens at the device's input whether or not its own output played."""
    fs = raw.fs
    win = WINDOW_KEYS[g["win"]]
    lo, hi = band_of(g, fs)
    wt = weighting_of(g)
    delay = loop_delay(raw)
    # the analyzer's own response (the stored loopback calibration, as Frequency response takes it out) comes out of
    # each step's gain and phase where it fits this run (D10): the stepped phase read +0.8 degrees at 20 Hz and -1.1 at
    # 20 kHz on a loopback, inside every device's figures
    cal = steps_calibration(g.get("_frCal"), raw) if not raw.meta.get("outside") else None
    played = raw.meta.get("channels") or "LR"
    heard = read or played
    load = float(raw.meta.get("load_ohms") or 0.0)
    floors = sweep_floors(raw, lo, hi, win, wt)
    resample = bool(raw.meta.get("outside")) and g.get("fit", "Resample") == "Resample"
    def every_hi(f0: float) -> float:
        # where the SNR's harmonics are sought to: every one in the band, and H2 to H10 to the analyzer's reach as THD's
        return max(hi, min(10 * f0, 0.45 * fs))

    out = []
    for i, st in enumerate(raw.meta["steps"]):
        row = {"set": st["set"], "f": num(st["f"], 4), "dbv": st["dbv"], "inputRange": st["input_range"],
               "outputRange": st["output_range"], "tries": st["tries"], "settled": st["settled"], "overloaded": st["overloaded"],
               "spread": st.get("spread"),
               "target": st.get("target"), "fft": st.get("n"), "averages": st.get("avg", 1)}
        for c in "LR":
            if c not in heard:
                row[c] = None
                continue
            x = step_block(raw, c, i)
            nk = int(st.get("n") or len(x))
            if resample:                              # a tone from outside: onto a bin, no window (tvf.fit)
                sp_r, fitd = resampled_reading([x - x.mean()], fs, float(st["f"]), window=win)
                fitd["window"] = g["win"]
                r = M.analyse_tone_spectrum(sp_r, float(fitd["toneHz"]), lo, hi, wt, 10, family=len(heard))
                r_all = M.analyse_tone_spectrum(sp_r, float(fitd["toneHz"]), lo, hi, wt, None, every_hi(float(fitd["toneHz"])),
                                                family=len(heard))
                row["fit"] = fitd
                sure = (M.analyse_tone_spectrum(sp_r, float(fitd["toneHz"]), lo, hi, wt, 10, family=len(heard) * len(raw.meta["steps"]))
                        if kind == "tvf" else None)
            else:
                # one spectrum (as SW.tone_reading takes it), read with each step gated for its channels, for the SNR with every
                # harmonic in the band sought and, for the sweep's worst-of readings, gated for the whole sweep
                sp_s = SW.step_spectrum(x, fs, nk, int(st.get("avg") or 1), win)
                r = M.analyse_tone_spectrum(sp_s, st["f"], lo, hi, wt, 10, family=len(heard))
                r_all = M.analyse_tone_spectrum(sp_s, st["f"], lo, hi, wt, None, every_hi(float(st["f"])), family=len(heard))
                sure = (M.analyse_tone_spectrum(sp_s, st["f"], lo, hi, wt, 10, family=len(heard) * len(raw.meta["steps"]))
                        if kind == "tvf" else None)
            ph = None if raw.meta.get("outside") else phase_against_generator(x[:nk], st["f"], fs, st["block_start"], delay)
            volts, watts = output_power(r.level_dbv, load)
            hs = [(h, v) for h, v in r.harmonics_dbc]
            high = [10 ** (v / 10) for h, v in hs if h >= 6 and v is not None and math.isfinite(v)]
            # the noise alone, against the tone: the band's residual less every harmonic that lies in it, which is what
            # the SNR is made of (THD+N less THD went wrong once THD counted harmonics above the band). THD counts H2 to H10;
            # the SNR leaves out all of them in the band (r_all): with only H2 to H10 out, a clipping device's H11 and up
            # read as noise rising 48 dB with the level, and the SNR 58.9 dB for a true 106.3
            snr = r_all.snr_db
            noise = -snr if snr is not None and math.isfinite(snr) and snr < 250 else None
            gain_c, ph_c = r.fundamental_dbv - (st["dbv"] or 0.0), ph
            if cal and cal.get(c):
                cg, cp = M.subtract_curve([st["f"]], [gain_c], [ph if ph is not None else 0.0], cal["f"], cal[c]["gain"], cal[c]["phase"])
                gain_c = float(cg[0])
                ph_c = float(cp[0]) if ph is not None else None
                row["calibrated"] = True
            row[c] = {"level": num(r.level_dbv), "fundamental": num(r.fundamental_dbv), "gain": num(gain_c, 5),
                      "gainRaw": num(r.fundamental_dbv - (st["dbv"] or 0.0), 5), "phaseRaw": num(ph, 4),
                      "phase": num(ph_c, 4), "thd": num(r.thd_db, 3), "thdn": num(r.thdn_db, 3), "snr": num(snr, 3),
                      "harmonicsUnread": bool(r.harmonics_unread),     # too few bins up: THD and SNR read nothing (THD+N too where H2 overlaps the tone)
                      "harmonicsBeside": bool(r.harmonics_beside or r_all.harmonics_beside),   # or a harmonic beside the tone's skirt (THD and/or SNR)
                      # the tone spread within the step's block (a gap, a change of tone part way, drift, wow): summed wider, and
                      # where its skirt stood past any notch or its harmonics reach halfway to each other, read nothing
                      "spreadHz": num(r.spread_hz, 3), "spreadOver": bool(r.spread_over or r_all.spread_over),
                      "spreadCrowded": bool(r.spread_crowded),
                      "thdFloor": num(r.thd_floor_db, 2), "thdBound": num(r.thd_bound_db, 2),
                      "h": [num(v, 2) for _, v in hs[:4]], "h6p": num(10 * math.log10(sum(high)), 2) if sum(high) > 0 else None,
                      "noise": num(noise, 2), "hAll": [[h, num(v, 2)] for h, v in hs], "volts": volts, "watts": watts,
                      "even": harmonic_groups(hs)["even"], "odd": harmonic_groups(hs)["odd"]}
            if sure is not None:
                # each step's harmonics are gated for its channels; the sweep's worst-of readings take only those that
                # clear the gate for every channel and step together (analyse_tvf), or one step in a hundred showed noise
                row[c]["_sure"] = [[h, num(v, 2)] for h, v in sure.harmonics_dbc]
            fl = (floor_for(floors, st) or {}).get(c)
            if fl is not None and math.isfinite(fl) and math.isfinite(r.fundamental_dbv):
                # the generator-off noise on this step's range, against its tone: the lowest THD+N it could read
                row[c].update(floor=num(fl - r.fundamental_dbv, 2), floorLevel=num(fl, 2))
        out.append(row)
    return out


def normalise_thd(steps: List[dict], c: str) -> None:
    """Frequency-normalised THD for each step: every harmonic raised (or lowered) by how much less (more) gain the
    device has at the harmonic's frequency than at the tone's, from the sweep's own gain curve, so a roll-off above the
    band (an output transformer's) doesn't flatter the distortion of the high tones. Harmonics above the sweep's top
    have no gain to correct by and aren't counted, nor those on a mains multiple (hMains, harmonics_on_mains); a step
    with none left reads None."""
    rows = [st for st in steps if st[c] is not None and st[c]["gain"] is not None and not st.get("overloaded")]   # a clipped input's gain isn't the device's
    if len(rows) < 2:
        return
    order = sorted(range(len(rows)), key=lambda i: rows[i]["f"])    # np.interp needs the frequencies increasing: a custom list
    fs_ = np.array([rows[i]["f"] for i in order], dtype=float)      # typed high to low, or an outside source's tones in the
    gs = np.array([rows[i][c]["gain"] for i in order], dtype=float)   # order heard, read 10 dB wrong before
    top = fs_.max() * 1.05
    def corrected(st, hs):
        total, each = 0.0, {}
        hum = set(st[c].get("hMains") or [])    # on a mains multiple: the hum there isn't the device's distortion
        for h, v in hs or []:
            fh = h * st["f"]
            if v is None or not math.isfinite(v) or fh > top or h in hum:
                continue
            corr = float(np.interp(math.log(fh), np.log(fs_), gs)) - st[c]["gain"]
            total += 10 ** ((v - corr) / 10)
            each[h] = v - corr
        return (num(10 * math.log10(total), 3) if each and total > 0 else None), each

    for st in rows:
        st[c]["thdNorm"], each = corrected(st, st[c].get("hAll"))
        st[c]["hNorm"] = [num(each.get(h), 2) for h in (2, 3, 4, 5)]      # H2..H5, each corrected the same way
        if "_sure" in st[c]:                     # the same from the harmonics the sweep as a whole vouches for (analyse_steps)
            st[c]["_thdNormSure"] = corrected(st, st[c]["_sure"])[0]


def _overload_left_out(steps: List[dict]) -> List[dict]:
    """Says which overloaded steps the frequency sweep's summaries and verdict leave out (none when every step did)."""
    over = [st["f"] for st in steps if st.get("overloaded")]
    if not over or len(over) == len(steps):
        return []
    which = f"The overloaded step at {W.hz(over[0])} is" if len(over) == 1 else f"The {len(over)} overloaded steps, from {W.hz(min(over))}, are"
    return [ck("warn", "tvf.overloaded_left_out", f"{which} left out of the worst and best THD+N, the gain's lowest and highest and the verdict: "
                                                  "what it reads is the analyzer's input clipping, not the device. The table keeps it.",
               "overload-left-out", at=over, outcome="noted")]


# Hum and a harmonic in the same bins add as amplitudes, not powers: hum m dB under the harmonic's reading can move it by
# anything from +20 log(1 + 10^(-m/20)) to 20 log(1 - 10^(-m/20)) dB, by their phases (+2.4 to -3.3 dB at 10 dB under,
# +0.83 to -0.92 at 20, +0.48 to -0.51 at 25). Hum this close or closer leaves the harmonic out (leaving out a harmonic the
# device does make errs by more than that); hum read under that but within HUM_MOVES_DB is counted, and a check says by
# how much it can have moved the reading.
HUM_MATTERS_DB = 10.0
HUM_MOVES_DB = 25.0


def hum_moves_db(margin_db: float) -> float:
    """The most a hum line margin_db under a harmonic, in the same bins, can move the harmonic's reading, dB (the fall,
    the larger of the two ways)."""
    a = 10 ** (-margin_db / 20)
    return float("inf") if a >= 1 else -20 * math.log10(1 - a)


def _hum_line_dbv(sp: M.Spectrum, mains: float, n: int, f0: Optional[float] = None) -> Optional[float]:
    """The level of the hum line at the mains' n-th multiple where it stands clear of the noise beside it (hum_lines' own
    test), dBV; None where it doesn't, or the bins are too coarse to read it apart."""
    lobe = M._LOBE.get(sp.window, 2)
    half = max(2.0, (lobe + 0.5) * sp.bin_hz)
    if _hum_coarse(sp, mains, lobe, half) or n * mains + half + (lobe + 2) * sp.bin_hz > 0.45 * sp.fs:
        return None
    ln = _line_at(sp, n * mains, lobe, _mains_mask(sp, mains, half, f0), half)
    if ln is None or ln["dbv"] is None:
        return None
    gate = M.harmonic_gate(sp.averages, lobe, HUM_POSITIONS * _searched(sp, half), HUM_FALSE / M.TAIL_ALLOWANCE, sp.window, ln["ring"])
    return float(ln["dbv"]) if ln["ratio"] >= gate else None


def _hum_seen_near(sp: M.Spectrum, mains: float, n: int, f0: float, orders: int) -> Optional[float]:
    """Hum near the mains' n-th multiple as a step's own spectrum shows it, where the tone's harmonics can't be told from
    it there: the loudest clear line on the nearest multiples (up to two either side, else the nearest further out) that
    neither the tone nor a harmonic it counts (to `orders`) falls on, dBV; None where none stands clear, or none is free."""
    lobe = M._LOBE.get(sp.window, 2)
    half = max(2.0, (lobe + 0.5) * sp.bin_hz)
    reach = _tone_reach(sp, half)
    def free(m):
        fm = m * mains
        k = min(orders, max(1, int(round(fm / f0))))
        return abs(fm - k * f0) > reach and fm + half + (lobe + 2) * sp.bin_hz <= 0.45 * sp.fs
    others = sorted((m for m in range(1, SW.PROVE_MAINS_ORDERS + 1) if m != n and free(m)), key=lambda m: (abs(m - n), m))
    if not others:
        return None
    d = max(2, abs(others[0] - n))
    seen = [v for m in others if abs(m - n) <= d for v in [_hum_line_dbv(sp, mains, m, f0)] if v is not None]
    return max(seen) if seen else None


def harmonics_on_mains(steps: List[dict], fs: int, mains: float, win: str, fft: int, raw: Optional[Raw] = None) -> None:
    """Each step's counted harmonics that fall on a mains multiple (to SW.PROVE_MAINS_ORDERS) where hum is seen there,
    stored as st[c]["hMains"] (only where there are any): the harmonic is searched for over 2 bins either side of where it
    should be and read over its window's lobe, so a hum line within 2 + 2 lobes of bins is read with it (H3, H6 and H9 of
    a 20.5 Hz tone read 60, 120 and 180 Hz of hum as -59 dB of THD on an amplifier whose own was -104). Hum is seen at a
    multiple where the generator-off floor block for the step's range shows a clear line there, or, without one, where the
    nearest multiples no harmonic falls on show one in the step's own spectrum (then also listed as st[c]["hMainsBeside"]:
    seen beside the multiple, not read on it); and it counts where it is no more than HUM_MATTERS_DB under the harmonic as
    read. Hum the floor block reads at the multiple under that, but within HUM_MOVES_DB, is counted with the harmonic and
    can move it (they add as amplitudes): st[c]["hMainsMoved"] lists those harmonics and st[c]["hMainsMovedDb"] the most
    it can have moved any of them. Elsewhere the harmonic is the device's and is counted: leaving out every
    harmonic near a multiple dropped H2 or H3 from a hum-free device's normalised THD at 32 and 63 Hz (-66.0 dB for
    -52.8). Without the recording (raw) no hum can be seen and none is left out."""
    if not mains or raw is None:
        return
    key = WINDOW_KEYS.get(win, win)
    lobe = M._LOBE.get(key, 2)
    pairs = raw.meta.get("floor_pairs") or [[r, None] for r in (raw.meta.get("floor_ranges") or [])]
    floor_at = {(int(r), None if o is None else int(o)): k for k, (r, o) in enumerate(pairs)} if "fL" in raw.arrays else {}
    floor_sp: Dict[tuple, M.Spectrum] = {}
    for i, st in enumerate(steps):
        within = (2 + 2 * lobe) * fs / float(st.get("fft") or fft)
        rng = st.get("inputRange")
        fk = None
        if rng is not None and floor_at:
            fk = floor_at.get((int(rng), st.get("outputRange")))
            if fk is None:
                fk = next((k for (ri, _), k in floor_at.items() if ri == int(rng)), None)
        own = None
        for c in "LR":
            x = st.get(c)
            if not x:
                continue
            hit, open_, moved, most = [], [], [], 0.0
            for h, v in x.get("hAll") or []:
                if v is None or not math.isfinite(v):
                    continue
                n = int(round(h * st["f"] / mains))
                if not (1 <= n <= SW.PROVE_MAINS_ORDERS and abs(h * st["f"] - n * mains) <= within):
                    continue
                if fk is not None:                     # the generator off: a line there is hum alone
                    if (fk, c) not in floor_sp:
                        b = raw.arrays["f" + c][fk].astype(float)
                        floor_sp[(fk, c)] = M.spectrum(b - b.mean(), fs, key)
                    hum = _hum_line_dbv(floor_sp[(fk, c)], mains, n)
                else:                                  # the multiples beside it the tone's harmonics leave free
                    if own is None or own[0] != c:
                        b = step_block(raw, c, i)
                        own = (c, SW.step_spectrum(b - b.mean(), fs, int(st.get("fft") or len(b)), int(st.get("averages") or 1), key))
                    hum = _hum_seen_near(own[1], mains, n, float(st["f"]), max(hh for hh, _ in x["hAll"]))
                fund = x.get("fundamental")
                if hum is not None and fund is not None and hum >= v + fund - HUM_MATTERS_DB:
                    hit.append(h)
                elif fk is None:
                    open_.append(h)                    # counted, though with no floor block hum there can't be ruled out
                elif hum is not None and fund is not None and hum >= v + fund - HUM_MOVES_DB:
                    moved.append(h)                    # counted, though the hum read there can move it
                    most = max(most, hum_moves_db(v + fund - hum))
            if hit:
                x["hMains"] = hit
                if fk is None:
                    x["hMainsBeside"] = hit            # seen on the multiples beside, not read on the harmonic's own
            if open_:
                x["hMainsCounted"] = open_
            if moved:
                x["hMainsMoved"] = moved
                x["hMainsMovedDb"] = num(most, 2)


def harmonic_out_of_band(st: dict, k: int, fs: int, band, win: str, fft: int) -> bool:
    """Whether a step's harmonic k is not wholly inside the band THD+N reads: below its lower edge, or its window's lobe
    and a bin more reaching past its top (h2_past_band's rule, for any order)."""
    lobe = M._LOBE.get(WINDOW_KEYS.get(win, win), 2)
    w = (lobe + 1) * fs / float(st.get("fft") or fft)
    lo, hi = float(band[0]), float(band[1])
    return k * st["f"] < lo or k * st["f"] + w > hi


def h2_past_band(st: dict, fs: int, top: float, win: str, fft: int) -> bool:
    """Whether a step's H2 is not wholly inside the band: its window's lobe and a bin more reach past the band's top,
    so THD+N counts none or only a part of it (at 10.0005 kHz with the band to 20 kHz: -59.7 dB, between -53.0 with H2
    and -106.7 without)."""
    lobe = M._LOBE.get(WINDOW_KEYS.get(win, win), 2)
    return 2 * st["f"] + (lobe + 1) * fs / float(st.get("fft") or fft) > top


def _thd_without(x: dict) -> Optional[float]:
    """A step's THD from its counted harmonics less those on the mains (hMains); None with none left."""
    hum = set(x.get("hMains") or [])
    p = sum(10 ** (v / 10) for h, v in x.get("hAll") or [] if h not in hum and v is not None and math.isfinite(v))
    return num(10 * math.log10(p), 3) if p > 0 else None


def _on_mains_words(steps: List[dict], played: str, key: str) -> str:
    """The steps whose harmonics st[c][key] lists, each named with its harmonics: "H3 at 20.5 and 39.6 Hz; H2 at 32.2 Hz"."""
    groups: Dict[tuple, List[float]] = {}
    for st in steps:
        hs = tuple(sorted({h for c in played for h in (st.get(c) or {}).get(key) or []}))
        if hs:
            groups.setdefault(hs, []).append(st["f"])
    def at(fs_):
        w = [W.hz(f) for f in fs_]
        return w[0] if len(w) == 1 else ", ".join(w[:-1]) + " and " + w[-1]
    return "; ".join(f"{SW._orders_words(hs)} at {at(fs_)}" for hs, fs_ in groups.items())


def harmonic_hum_checks(steps: List[dict], played: str) -> List[dict]:
    """The frequency sweep's twin of the level sweep's 'H3 falls on the mains': the steps whose counted harmonics fall on
    a mains multiple where hum was read (hMains), each named with the harmonics left out; and, with no generator-off
    floor to tell, those whose harmonics on a multiple are counted though hum there can't be ruled out (hMainsCounted)."""
    out = []
    on = [st for st in steps if any((st.get(c) or {}).get("hMains") for c in played)]
    # with no floor block for its range, a step's hum is seen on the multiples beside its harmonics', not read on them
    beside = [st for st in on if any((st.get(c) or {}).get("hMainsBeside") for c in played)]
    read = [st for st in on if not any(st is b for b in beside)]

    def left(group):
        first = any(st is steps[0] for st in group)
        # (named as the page shows them: the graph's view "THD, corrected for the response", and THD in "THD+N and THD")
        return ("so THD corrected for the response (each step's and the worst)" + (", and THD at the first step, leave" if first else " leaves")
                + " those harmonics out; THD (the THD+N and THD view) counts them" + (" at the other steps." if first else ", as measured."))
    if read:
        out.append(ck("warn", "sweep.harmonics_on_mains", f"Hum was read where the tone's harmonics fall on the mains' multiples ({_on_mains_words(read, played, 'hMains')}): "
                                                          "THD there reads it as distortion, " + left(read), "hum-in-harmonics", ["thd", "thdFirst"],
                      at=[st["f"] for st in read]))
    if beside:
        out.append(ck("warn", "sweep.harmonics_by_mains", f"Hum was seen on the mains' multiples beside those where the tone's harmonics fall ({_on_mains_words(beside, played, 'hMains')}), "
                                                          "with no noise-floor trace to read it on theirs: any hum there would read as distortion, " + left(beside)
                                                          + " With Noise-floor trace On the generator-off floor shows whether there is hum on them.",
                      "hum-in-harmonics", ["thd", "thdFirst"], at=[st["f"] for st in beside]))
    moved = [st for st in steps if any((st.get(c) or {}).get("hMainsMoved") for c in played)]
    if moved:
        most = max((st.get(c) or {}).get("hMainsMovedDb") or 0.0 for st in moved for c in played)
        out.append(ck("warn", "sweep.harmonics_hum_moved", f"The noise-floor trace read hum under the tone's harmonics where they fall on the mains' multiples ({_on_mains_words(moved, played, 'hMainsMoved')}): "
                                                           f"they are counted, but hum in a harmonic's own bins adds to it by phase, and can have moved those readings, "
                                                           f"and THD and THD corrected for the response with them, by up to {W.sig(most)} dB.",
                      "hum-in-harmonics", ["thd", "thdFirst"], at=[st["f"] for st in moved]))
    unsure = [st for st in steps if any((st.get(c) or {}).get("hMainsCounted") for c in played)]
    if unsure:
        out.append(ck("warn", "sweep.harmonics_hum_unsure", f"The tone's harmonics fall on the mains' multiples ({_on_mains_words(steps, played, 'hMainsCounted')}) and, "
                                                            "with no noise-floor trace, hum there can't be told from them: they are counted, and any hum there "
                                                            "reads as distortion. With Noise-floor trace On the generator-off floor shows whether there is hum.",
                      "hum-in-harmonics", ["thd", "thdFirst"], at=[st["f"] for st in unsure]))
    return out


def analyse_tvf(raw: Raw, s: dict) -> dict:
    g = s["tvf"]
    cal = steps_calibration((s.get("frCorrection") or {}).get("cal"), raw)
    steps = analyse_steps(raw, dict(g, _userWeighting=s.get("userWeighting"), _frCal=cal), "tvf")
    played = raw.meta.get("channels") or "LR"
    outside = raw.meta.get("outside")
    ref = _outside.rebase(steps, played, float(g.get("ref") or 1000.0)) if outside else None
    harmonics_on_mains(steps, raw.fs, float(s["noise"]["mains"]), g["win"], int(g["fft"]), raw)
    for c in played:
        if outside:
            continue                                   # an outside source's 'gain' is its own recorded level curve, not the device's
        normalise_thd(steps, c)
    chans = {}
    for c in "LR":
        rows = [st for st in steps if st[c] is not None]
        if not rows:
            chans[c] = None
            continue
        # an overloaded step's THD+N and gain are the analyzer's input clipping, not the device's: it stays in the table,
        # not the summaries (nor the verdict), as in the level sweep; unless every step overloaded
        sound = [st for st in rows if not st.get("overloaded")] or rows
        read = [st for st in sound if st[c]["thdn"] is not None] or None     # a step whose THD+N reads nothing (a dash) isn't the worst
        worst = max(read, key=lambda st: st[c]["thdn"]) if read else {c: {"thdn": None}, "f": None}
        # the best only from steps whose H2, its whole lobe, is inside the band: above, THD+N is the noise alone (16 kHz read
        # -106.7 dB on a device with -52.8 dB of THD at every frequency)
        seen = [st for st in read or [] if not h2_past_band(st, raw.fs, band_of(g, raw.fs)[1], g["win"], int(g["fft"]))]
        best = min(seen or read, key=lambda st: st[c]["thdn"]) if read else {c: {"thdn": None}, "f": None}
        gains = [st[c]["gain"] for st in sound]
        # the worst of the steps' normalised THD from the harmonics that clear the gate for the whole sweep: the worst of
        # eleven steps took noise for a harmonic in 7 sweeps of 10 from steps each gated for themselves (reports2-26)
        key = "_thdNormSure" if any("_thdNormSure" in st[c] for st in sound) else "thdNorm"
        norm = [st for st in sound if st[c].get(key) is not None]
        wn = max(norm, key=lambda st: st[c][key]) if norm else None
        # the graph's steps are each gated alone, and can stand over the reading (or show a point where it is a dash):
        # the highest of them is given beside it, with its step, where it does
        alone = [st for st in sound if st[c].get("thdNorm") is not None] if key == "_thdNormSure" else []
        wa = max(alone, key=lambda st: st[c]["thdNorm"]) if alone else None
        if wa is not None and wn is not None and wa[c]["thdNorm"] <= wn[c][key] + 0.05:
            wa = None
        left_out = rows[0][c].get("hMains")       # the first step's harmonics on the mains: its hum, not distortion
        chans[c] = {"worstThdn": worst[c]["thdn"], "worstAt": worst["f"], "bestThdn": best[c]["thdn"], "bestAt": best["f"],
                    "worstThdNorm": wn[c][key] if wn else None, "worstThdNormAt": wn["f"] if wn else None,
                    "worstThdNormStep": wa[c]["thdNorm"] if wa else None, "worstThdNormStepAt": wa["f"] if wa else None,
                    "gainMin": num(min(gains)), "gainMax": num(max(gains)), "phaseFirst": rows[0][c]["phase"],
                    "phaseLast": rows[-1][c]["phase"], "thdFirst": _thd_without(rows[0][c]) if left_out else rows[0][c]["thd"],
                    "thdFirstLeftOut": list(left_out) if left_out else None, "bestBlind": bool(read) and not seen}
    for st in steps:                             # the sweep-wide harmonics served the summaries; their THD stays for the graph
        for c in "LR":
            if st.get(c):
                st[c].pop("_sure", None)
                if "_thdNormSure" in st[c]:
                    st[c]["thdNormSweep"] = st[c].pop("_thdNormSure")
    worst = [chans[c]["worstThdn"] for c in played if chans.get(c) and chans[c]["worstThdn"] is not None]
    cal_used = cal if (cal and not outside) else None
    return {"meas": "tvf", "fs": raw.fs, "level": raw.meta["dbv"], "channelsPlayed": played, "steps": steps, "channels": chans,
            "calibration": None if not cal_used else {k: cal_used.get(k) for k in ("runId", "created", "rate", "wiring", "inputRange")},
            "outside": dict(outside, ref=ref, fit=g.get("fit", "Resample")) if outside else None,
            "drive": raw.meta.get("drive"), "loadOhms": raw.meta.get("load_ohms") or None,
            "stopped": raw.meta.get("stopped"), "window": g["win"], "band": list(band_of(g, raw.fs)), "weighting": g["weight"],
            "weightingUser": g.get("weightUser") == "On", "weightingUserName": user_curve_name(g, s),
            "floors": floors_of(raw, g, s),
            "summary": f"{len(steps)} {'tones heard' if outside else 'steps'} · worst THD+N " + (f"{max(worst):.1f}" if worst else "—") + " dB" + proof_note(raw.meta),
            "retaken": list(raw.meta.get("retaken") or []), "missing": list(raw.meta.get("missing") or []),
            "levelTop": num(raw.meta.get("top_dbv"), 2), "regulated": regulated_summary(raw.meta),
            "checks": (_outside.outside_checks(raw.meta, steps, g["win"] if g.get("fit", "Resample") == "Window" else "Kaiser 14") if outside else [])
            + ([ck("warn", "outside.rectangle", "Resampled onto bins and read with no window (Rectangle): the inputs' slow drift and hum, which don't repeat with "
                                                "the block, spread over the band. Hann or Blackman-Harris leak nothing of a tone on a bin and still taper them.",
                   "leakage", ["thd", "thdn"])]
               if outside and g.get("fit", "Resample") == "Resample" and g["win"] == "Rectangle" else [])
            + _sweep_checks(steps, played, float(s["noise"]["mains"]), band_of(g, raw.fs)[1], 0.45 * raw.fs,
                            settle_on=g.get("settleOn", "Keep the last"), fs=raw.fs, win=g["win"], fft=int(g["fft"]))
            + harmonic_hum_checks(steps, played)
            + sweep_hum_checks(steps, played, float(s["noise"]["mains"]), notch_hz(raw.fs, int((raw.meta["steps"][0].get("n") if raw.meta.get("steps") else 0) or g["fft"]), WINDOW_KEYS[g["win"]])) + regulated_checks(raw.meta, _limit_words(s))
            + ([ck("ok", "outside.no_normalised", "THD normalised to frequency isn't read for an outside source: the level curve here is the source's own "
                                                  "(a test record's bands are cut at the levels its sleeve gives), not the device's gain to correct the harmonics by.",
                   "outside-curve")] if outside else [])
            + ([ck("warn", "sweep.stopped", stopped_check(raw.meta["stopped"]),
                   "floor-stopped" if raw.meta["stopped"] == FLOOR_CANCELLED else "stopped-early")] if raw.meta.get("stopped") else [])
            + _overload_left_out(steps)
            + proof_checks(raw.meta, meas="tvf") + louder_checks(raw.meta, float(s["noise"]["mains"]))
            + ([ck("ok", "sweep.calibrated", "The analyzer's own response is taken out of each step's gain and phase: the stored loopback calibration "
                                             f"(run {cal_used.get('runId')}) at this rate and wiring; gainRaw and phaseRaw are the readings as made.",
                   "calibrated", ["gain", "phase"])] if cal_used else [])}


THDN_MARKS = (1, 3, 10)           # percent: where a level sweep set at the output reports the output it reached
TVL_REFINE_DB = 0.1                # ... each mark refined by halving between the steps either side until they are this close
TVL_REFINE_MAX = 6                 # ... in at most this many extra steps a mark (a 2 dB step needs five)
NM_BANDS = (20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500,
            3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000)      # third octaves, ISO 266
NM_CHANCE_DB = 1.0                 # a band counts toward the worst only where chance alone would move it less than this
NM_DRAWS = 4000                    # Monte Carlo draws behind the chance figures (seeded: the same answer every time)


def _window_kurtosis(win: str) -> float:
    """n sum(w^4) / (sum w^2)^2 for the window: the factor a windowed band power's variance carries over a plain sum of
    independent bins (Hann 1.94, Blackman-Harris 2.76; the ENBW, 1.5 and 2.0, is the wrong factor for a sum)."""
    w = M.window(win, 4096)
    return float(len(w) * np.sum(w ** 4) / np.sum(w ** 2) ** 2)


def nm_chance(sigmas: List[Optional[float]], steps: int) -> Tuple[List[Optional[float]], Optional[float]]:
    """What chance alone spreads the bands by, with no modulation at all: per band the 99th percentile of the spread
    (highest less lowest) of `steps` readings scattered by its sigma (dB), and the 99th percentile of the largest such
    spread over all the bands given, which is what the worst band is picked by. Monte Carlo, seeded."""
    idx = [i for i, s in enumerate(sigmas) if s is not None and s > 0]
    if not idx or steps < 2:
        return [None] * len(sigmas), None
    rng = np.random.default_rng(12345)
    x = rng.standard_normal((NM_DRAWS, steps, len(idx))) * np.array([sigmas[i] for i in idx])
    spread = x.max(axis=1) - x.min(axis=1)                 # draws x bands
    per = np.percentile(spread, 99, axis=0)
    out: List[Optional[float]] = [None] * len(sigmas)
    for j, i in enumerate(idx):
        out[i] = num(float(per[j]), 2)
    return out, num(float(np.percentile(spread.max(axis=1), 99)), 2)


def noise_bands(x: np.ndarray, fs: int, f0: float, n: int, avg: int, win: str) -> Tuple[List[Optional[float]], List[int]]:
    """The noise in each third-octave band (NM_BANDS), dBV, of a step's recording, the tone and every harmonic of it
    taken out: their bins (the window's main lobe and one more either side) left out, and the band's power read from its
    clean bins scaled to its whole width, so the band keeps its noise. (Filled with the median of the bins around, with
    a 40 Hz tone about half the bins, every band read about 1 dB low: a power spectrum's median is ln 2 of its mean.)
    Returns (the bands' levels, None where no bin falls in a band or above 0.45 fs; the bins x averages each was read
    from)."""
    x = np.asarray(x, dtype=float)
    blocks = [x[i * n:(i + 1) * n] for i in range(max(1, min(avg, len(x) // n)))] if n and len(x) >= n else [x]
    blocks = [b - b.mean() for b in blocks]
    sp = M.average_spectra(blocks, fs, win) if len(blocks) > 1 else M.spectrum(blocks[0], fs, win)
    p = sp.pwr
    lobe = M._LOBE.get(win, 2) + 1
    mask = np.zeros(len(p), dtype=bool)
    mask[:2] = True
    if f0 and f0 > 0:
        k0 = f0 / sp.bin_hz
        h = 1
        while h * f0 < fs / 2:
            k = int(round(h * k0))
            # centred on the local peak (within 2 bins), so a harmonic a hair off its expected bin is still taken out whole;
            # only where a line stands there (20 x the median round it): on noise alone the peak is the noisiest bin,
            # and centring on it took the high bins out and read the band 0.2 dB low
            a_, b_ = max(k - 2, 1), min(k + 3, len(p))
            if b_ > a_:
                j = a_ + int(np.argmax(p[a_:b_]))
                if p[j] > 20 * float(np.median(p[max(k - 24, 1):k + 25])):
                    k = j
            mask[max(k - lobe, 0):k + lobe + 1] = True
            h += 1
    clean = (~mask).astype(float)
    kept = np.where(mask, 0.0, p)
    levels, bins = [], []
    for fc in NM_BANDS:
        a, b = fc * 2 ** (-1 / 6), fc * 2 ** (1 / 6)
        sel = (sp.f >= a) & (sp.f < b)
        if b > 0.45 * fs or not (sel & ~mask).any():      # nothing of the band's own noise left to read (the tone fills it)
            levels.append(None)
            bins.append(0)
            continue
        # edge bins by their overlap; the clean bins' power over their share of the band's width
        width = band_power(sp.f, sp.bin_hz, np.ones(len(p)), a, b)[1]
        share = band_power(sp.f, sp.bin_hz, clean, a, b)[0]
        power = band_power(sp.f, sp.bin_hz, kept, a, b)[0] * width / share if share > 0 else 0.0
        levels.append(num(10 * math.log10(max(power, 1e-30)), 2))
        bins.append(int((sel & ~mask).sum()) * len(blocks))        # the bins the band's noise was read from (not the filled ones)
    return levels, bins


def noise_modulation(raw: Raw, steps: List[dict], g: dict, played: str) -> Optional[dict]:
    """Fielder's noise modulation from a level sweep: every step's noise by third-octave band (noise_bands), and per
    channel the spread of each band over the steps (highest less lowest, dB), what chance alone would spread it by
    (nm_chance: the 99th percentile of that spread for steady noise, from the band's sigma, 4.34 sqrt(kurtosis / bins)
    dB, the window's n sum w^4 / (sum w^2)^2 over the bins read), the band that spread most among those where chance
    stays under NM_CHANCE_DB, and how far that beats what chance allows the worst of them all (excessDb). Where the input
    range changed over the steps (rangesChanged) the analyzer's own floor moved with it, so excessDb is None and the worst
    band is marked judged false. None for fewer than two steps."""
    if len(steps) < 2:
        return None
    f0 = float(raw.meta.get("f") or 0.0)
    win = WINDOW_KEYS.get(g.get("win", "Hann"), "hann")
    out = {"f": list(NM_BANDS), "levels": [st["dbv"] for st in steps], "chanceDb": NM_CHANCE_DB,
           "ranges": sorted({int(st["inputRange"]) for st in steps if st.get("inputRange") is not None})}
    out["rangesChanged"] = len(out["ranges"]) > 1
    kurt = _window_kurtosis(win)
    for c in "LR":
        if c not in played:
            out[c] = None
            continue
        rows, bins = [], None
        for i, st in enumerate(steps):
            if st.get(c) is None:
                rows.append(None)
                continue
            # the tone as this step played it (bin-centred for its block), not as typed: masked at the typed frequency, the
            # harmonics from about H8 up fell outside the mask and were summed as noise (up to 40 dB of false modulation)
            f_step = float(raw.meta["steps"][i].get("f") or f0)
            lv, bins = noise_bands(step_block(raw, c, i), raw.fs, f_step, int(raw.meta["steps"][i].get("n") or 0),
                                   int(raw.meta["steps"][i].get("avg") or 1), win)
            rows.append(lv)
        spread = []
        for b in range(len(NM_BANDS)):
            vals = [r[b] for r in rows if r is not None and r[b] is not None]
            spread.append(num(max(vals) - min(vals), 2) if len(vals) >= 2 else None)
        n_steps = sum(1 for r in rows if r is not None)
        sigma = [4.343 * math.sqrt(kurt / bins[b]) if bins and bins[b] else None for b in range(len(NM_BANDS))]
        chance, _ = nm_chance(sigma, n_steps)
        ok = [b for b in range(len(NM_BANDS)) if spread[b] is not None and chance[b] is not None and chance[b] <= NM_CHANCE_DB]
        w = max(ok, key=lambda b: spread[b]) if ok else None
        worst = None
        if w is not None:
            _, chance_worst = nm_chance([sigma[b] if b in ok else None for b in range(len(NM_BANDS))], n_steps)
            worst = {"db": spread[w], "hz": NM_BANDS[w], "chanceDb": chance[w], "chanceWorstDb": chance_worst,
                     "excessDb": num(spread[w] - chance_worst, 2) if chance_worst is not None else None}
            if out["rangesChanged"]:
                # the analyzer's own floor stepped with the range, about 6 dB a range: the spread is no longer the device's
                # alone, so it isn't judged against chance (the spread stays, as data)
                worst["excessDb"], worst["judged"] = None, False
        out[c] = {"bands": rows, "spread": spread, "bins": bins, "chance": chance, "worst": worst,
                  "from": NM_BANDS[ok[0]] if ok else None}
    return out


def _out_of(row: dict, c: str, unit: str) -> Optional[float]:
    return row[c]["watts"] if unit == "W" else row[c]["volts"]


COLLAPSE_DB = 3.0                  # an output that falls this far while the level rises has collapsed (muting, protection, fold-back): no crossing


def _crossing(rows: List[dict], c: str, thr_db: float) -> Optional[float]:
    """The output level, dBV, where THD+N first rises through thr_db after a step under it (log-linear between the two
    steps); None if it never does, or if the output fell COLLAPSE_DB or more there (a muted output's THD+N is no
    distortion: interpolating into it put the mark 60 dB under the last clean output)."""
    below = False
    for a, b in zip(rows, rows[1:]):
        below = below or a[c]["thdn"] <= thr_db
        ya, yb = a[c]["thdn"], b[c]["thdn"]
        if below and ya <= thr_db < yb:
            xa, xb = a[c]["level"], b[c]["level"]
            if xb < xa - COLLAPSE_DB:
                return None
            return xa + (thr_db - ya) * (xb - xa) / (yb - ya)
    return None


def _crossing_why(rows: List[dict], c: str, thr_db: float) -> Optional[str]:
    """Why _crossing found no level: "over" when every step is already over thr_db (it was passed below the sweep's
    first step), "never" when THD+N never rises through it; None when it does."""
    if not rows or _crossing(rows, c, thr_db) is not None:
        return None
    return "over" if all(st[c]["thdn"] > thr_db for st in rows) else "never"


def _at_output(rows: List[dict], c: str, x_dbv: float) -> Optional[float]:
    """THD+N where the output is x_dbv, between the two steps either side of it; None outside the sweep."""
    for a, b in zip(rows, rows[1:]):
        xa, xb = a[c]["level"], b[c]["level"]
        if min(xa, xb) <= x_dbv <= max(xa, xb) and xb != xa:
            return num(a[c]["thdn"] + (x_dbv - xa) * (b[c]["thdn"] - a[c]["thdn"]) / (xb - xa), 3)
    return None


LINEAR_SKIP_TOP_DB = 3.0           # the reference for linearity leaves out the loudest few dB of a level sweep ...
LINEAR_SPAN_DB = 20.0              # ... and takes the 20 dB below that (or the middle half of a shorter sweep)


LINEAR_CLEAN_DB = 3.0              # ... among steps whose THD+N is within this of the sweep's lowest: away from clipping and noise


def linear_reference(rows: List[dict], c: str) -> float:
    """The gain a perfectly linear device would show: the median gain over the steps whose THD+N lies within
    LINEAR_CLEAN_DB of the sweep's lowest (the device at its cleanest: away from clipping above and noise below, as AMH
    fits it), overloaded steps left out; with fewer than three such, the stretch from LINEAR_SKIP_TOP_DB under the loudest
    step down LINEAR_SPAN_DB (a sweep run 16 dB past clipping took its reference from the clipped steps, and every clean
    step read +3 dB of 'expansion'); with fewer than three again, the middle half of the sweep."""
    clean = [st for st in rows if not st.get("overloaded") and st[c].get("thdn") is not None]
    if len(clean) >= 3:
        best = min(st[c]["thdn"] for st in clean)
        pick = [st for st in clean if st[c]["thdn"] <= best + LINEAR_CLEAN_DB]
        if len(pick) >= 3:
            return float(np.median([st[c]["gain"] for st in pick]))
    xs = [st["dbv"] for st in rows]
    top = max(xs)
    pick = [st for st in rows if top - LINEAR_SKIP_TOP_DB - LINEAR_SPAN_DB <= st["dbv"] <= top - LINEAR_SKIP_TOP_DB]
    if len(pick) < 3:
        k = len(rows)
        pick = sorted(rows, key=lambda st: st["dbv"])[k // 4: max(k // 4 + 1, 3 * k // 4)]
    return float(np.median([st[c]["gain"] for st in pick]))


def _stop_reach_checks(g: dict, f: float, fs: float, band_top: Optional[float] = None, fft: Optional[int] = None) -> List[dict]:
    """A level sweep's tone whose second or third harmonic lies out of reach, stop or no stop. THD sees harmonics to
    0.45 fs at most, THD+N to the band's top. Past 0.45 fs (8 kHz at 48 kHz: H3 at 24 kHz) neither sees it, and the THD+N
    stop could drive symmetrical clipping unseen: said, with the rate that reaches it. Past the band's top alone (10 kHz
    in 20 Hz - 20 kHz: H3 at 30 kHz) THD counts it and THD+N leaves it out: said, with the band that takes it in, and
    with the harmonics above it, which THD+N leaves out too. A harmonic whose window lobe and a bin more (fft, the steps'
    size) cross the band's top is on it: THD+N reads a part of it (H2 of 10.002 kHz at 192 kHz read -44.8 dB of THD+N,
    between -37.0 with it and about -113 without, where the check said THD+N left it out)."""
    stop = g.get("stopAt", "Off") != "Off"
    top = 0.45 * fs
    k = 2 if 2 * f > top else 3 if 3 * f > top else None
    if k is not None:
        rate = next((r for r in (96000, 192000) if r > fs and 0.45 * r >= k * f), None)
        seen = "distortion" if k == 2 else "symmetrical clipping, only even-order distortion"
        unseen = "distortion there can't be seen" if k == 2 else "symmetrical clipping can't be seen there, only even-order distortion"
        return [ck("warn", f"tvl.h{k}_beyond_reach", f"The {W.hz(f)} tone's {_ordinal(k)} harmonic, {W.hz(k * f)}, lies beyond {W.hz(top)}, the "
                                                     f"reach of THD and THD+N at this rate: " + (f"the THD+N stop couldn't see {seen}." if stop else f"{unseen}.")
                                                     + (f" {rate // 1000} kHz reaches it." if rate else ""), "beyond-reach", ["thd", "thdn"])]
    if band_top is None or band_top >= top:
        return []
    n = int(fft or g.get("fft") or 0)
    spill = (M._LOBE.get(WINDOW_KEYS.get(g.get("win", "Hann"), "hann"), 2) + 1) * fs / n if n else 0.0
    k = 2 if 2 * f + spill > band_top else 3 if 3 * f + spill > band_top else None
    if k is None:
        return []
    ok = [b for b in ("20-30k", "20-80k") if BAND_EDGES[b][1] >= k * f + spill and BAND_EDGES[b][1] > band_top]
    if k * f - spill <= band_top:                  # its lobe across the top: a part of it is in THD+N
        what = (f"The {W.hz(f)} tone's {_ordinal(k)} harmonic sits on the band's top, {W.hz(band_top)}: THD counts it (to {W.hz(top)}), "
                "THD+N reads only a part of it and leaves out those above it.")
    else:
        what = (f"The {W.hz(f)} tone's {_ordinal(k)} harmonic, {W.hz(k * f)}, and those above it lie beyond the band's top, "
                f"{W.hz(band_top)}: THD counts them (to {W.hz(top)}), THD+N leaves them out.")
    return [ck("warn", f"tvl.h{k}_past_band", what + (f" The {' or '.join(ok)} band takes it into THD+N." if ok else "")
                                                 + (" The stop watches THD too." if stop else ""), "past-band", ["thdn"])]


def _tvl_overload_left_out(steps: List[dict], unit: Optional[str]) -> List[dict]:
    """Says which overloaded steps the level sweep's summaries and verdict leave out (none when every step did), by the
    generator level each played; unit is the drive's ("V" or "W") for a sweep set at the output, else None."""
    over = [st["dbv"] for st in steps if st.get("overloaded")]
    if not over or len(over) == len(steps):
        return []
    lv = lambda x: W.fixed(x, 1) + " dBV"                                # noqa: E731
    at = f"at {lv(over[0])}" if len(over) == 1 else f"from {lv(min(over))}"
    at = f", the generator {at}," if unit else f" {at}"
    which = f"The overloaded step{at} is" if len(over) == 1 else f"The {len(over)} overloaded steps{at} are"
    what = (f"the worst THD+N, THD+N at 1 {unit}, the 1, 3 and 10 % marks, the largest output, the gain's largest change"
            if unit else "the worst THD+N, THD+N at 0, −10, −20 and −40 dBV, the gain's largest change")
    return [ck("warn", "tvl.overloaded_left_out", f"{which} left out of {what} and the verdict: what it reads is the analyzer's input "
                                                  "clipping, not the device. The table keeps it.", "overload-left-out", at=over, outcome="noted")]


def _short_of_stop(rows: List[dict], c: str, stop_dbv: float, stop_at: Any, marked: bool = True) -> List[dict]:
    """The steps a level sweep's worst THD+N short of a THD+N stop is taken over: those under the step that stopped it
    (stop_dbv, its generator level), less the refining steps whose watched figure (THD+N, or THD where that reads
    higher, as the stop watches them) is over the stop limit: played between the last step under the stop and the one
    that stopped it, they are mostly over the limit, and the loudest of them was taken for the device's worst. A
    refining step under the limit stays: it is short of the stop. So does every step of the sweep's own, over the limit
    or not: the stop lets a reading falling through noise or hum pass, and a channel over the limit all the way up is
    the one the worst figure is there to show. A run kept before its steps were marked (marked False) can't tell its
    refining steps: the run of steps at the top over the limit is left out instead, unless that leaves none."""
    try:
        lim = 20 * math.log10(float(stop_at) / 100)
    except (TypeError, ValueError):
        lim = None
    order = sorted((st for st in rows if st["dbv"] < stop_dbv - 1e-9), key=lambda st: st["dbv"])
    if lim is None:
        return order

    def over(st):
        v = [x for x in (st[c].get("thdn"), st[c].get("thd")) if x is not None]
        return bool(v) and max(v) > lim
    if marked:
        return [st for st in order if not (st.get("refine") and over(st))]
    k = len(order)
    while k and over(order[k - 1]):
        k -= 1
    return order[:k] or order


TVL_GAIN_HW95_DB = 0.1      # a level-sweep step counts toward the gain's largest change where its gain reads to this (95 %)


def _tvl_gain_clear(st: dict, c: str, lobe_bins: int, band_w: float, fs: float) -> bool:
    """Whether a level sweep's step reads its tone's gain to TVL_GAIN_HW95_DB (95 %) against the noise in the tone's own
    lobe: the band's noise (the step's `noise`, dBc) scaled to the lobe's bins, and the half-width 1.96 x 4.343 x
    sqrt(2 x noise/tone) dB that noise puts on the tone's level. About 42 dB of tone over its lobe's noise. A step with no
    noise reading counts."""
    nz, n = st[c].get("noise"), st.get("fft")
    if nz is None or not n or band_w <= 0:
        return True
    lobe_db = float(nz) + 10 * math.log10(lobe_bins * (fs / float(n)) / band_w)
    return 1.96 * 4.343 * math.sqrt(2 * 10 ** (lobe_db / 10)) <= TVL_GAIN_HW95_DB


def _tvl_departure_left_out(left: Dict[str, int], none: Dict[str, bool]) -> List[dict]:
    """Says how many steps the gain's largest change leaves out on each channel, their tone too near the noise in its
    own lobe (_tvl_gain_clear), and where it leaves out every step."""
    out = []
    for n, cs in sorted(((n, [c for c in left if left[c] == n]) for n in set(left.values()) if n), key=lambda t: t[1]):
        on = "" if len(cs) == len(left) else " on " + " and ".join(cs)
        if all(none[c] for c in cs):
            text = (f"The gain's largest change leaves out every step{on}: the tone stood too near the noise to read its "
                    "gain to 0.1 dB.")
        else:
            text = ("The gain's largest change leaves out " + ("one step" if n == 1 else f"{n} steps") + f"{on}: "
                    + ("its" if n == 1 else "their") + " tone stood too near the noise to read its gain to 0.1 dB.")
        out.append(ck("warn", "tvl.gain_near_noise", text, "gain-near-noise", ["gainDeparture"], outcome="noted"))
    return out


def analyse_tvl(raw: Raw, s: dict) -> dict:
    g = s["tvl"]
    steps = analyse_steps(raw, dict(g, _userWeighting=s.get("userWeighting")), "tvl")
    for st, m in zip(steps, raw.meta["steps"]):
        if m.get("refine"):
            st["refine"] = True                    # played after the sweep, between two of its steps, to place a mark
        if m.get("stop"):
            st["stop"] = True                      # the step that stopped the sweep
    # the step that stopped the sweep, by its generator level (runs kept before it was marked: the loudest, as it was)
    stop_dbv = next((st["dbv"] for st in steps if st.get("stop")), max((st["dbv"] for st in steps), default=None))
    marked = any(st.get("stop") or st.get("refine") for st in steps)      # a run kept before the steps carried these: not
    played = raw.meta.get("channels") or "LR"
    drive = raw.meta.get("drive")
    load = float(raw.meta.get("load_ohms") or 0.0)
    lobe_bins = 2 * M._LOBE.get(WINDOW_KEYS[g["win"]], 2) + 1
    band_lo, band_hi = band_of(g, raw.fs)
    band_w, fs_run = band_hi - band_lo, float(raw.fs)
    left_out = {}
    chans = {}
    for c in "LR":
        rows = [st for st in steps if st[c] is not None and st[c]["thdn"] is not None and st[c]["level"] is not None
                and st[c]["gain"] is not None]
        if not rows:
            chans[c] = None
            continue
        g0 = rows[0][c]["gain"]
        # Linearity: the gain (the tone alone, read selectively, so it holds down into the noise) against a reference
        # taken where the sweep is cleanest (linear_reference: THD+N within LINEAR_CLEAN_DB of its lowest), away from
        # clipping above and noise below, where a device is surest to be linear (Metzler, AMH pp.23-26, 129):
        # compression reads below 0, expansion above
        ref = linear_reference(rows, c)
        sound = [st for st in rows if not st.get("overloaded")] or rows       # overloaded steps stay in the table, not the summaries
        # the largest departure only over the steps whose tone stands clear of the noise in its own lobe, its gain read to
        # 0.1 dB (95 %): below that, the noise in the tone's bin reads as several dB of "change" on a linear device
        clear = [st for st in sound if _tvl_gain_clear(st, c, lobe_bins, band_w, fs_run)]
        left_out[c] = len(sound) - len(clear)
        dep = max(clear, key=lambda st: abs(st[c]["gain"] - ref)) if clear else None
        departure = num(dep[c]["gain"] - ref, 5) if dep else None
        for st in rows:
            st[c]["linDev"] = num(st[c]["gain"] - ref, 5)
        if drive:
            # Set at the output: the readings are by output level. The step that tripped the THD+N stop is over the
            # stop by definition, and so are most of the refining steps played after it below it, so the worst THD+N
            # (and the limit) stops short of it and leaves those out (_short_of_stop).
            unit = drive["unit"]
            body = _short_of_stop(sound, c, stop_dbv, g.get("stopAt"), marked) if raw.meta.get("stop_reason") == "thdn" and stop_dbv is not None else sound
            one = 0.0 if unit == "V" else 10 * math.log10(load)              # 1 V, or 1 W into the load
            marks, why = {}, {}
            for pct in THDN_MARKS:
                x = _crossing(sound, c, 20 * math.log10(pct / 100))
                marks[str(pct)] = None if x is None else output_power(x, load)[0 if unit == "V" else 1]
                why[str(pct)] = _crossing_why(sound, c, 20 * math.log10(pct / 100))   # a dash: over from the first step, or never reached
            outs = [_out_of(st, c, unit) for st in sound if _out_of(st, c, unit) is not None]
            chans[c] = {"outAt": marks, "outAtWhy": why, "outAtRefined": bool(raw.meta.get("refined")), "thdnAtOne": _at_output(sound, c, one), "maxOut": max(outs) if outs else None,
                        "worstTopThdn": max(st[c]["thdn"] for st in body) if body else None, "gainDeparture": departure, "gainFirst": g0,
                        "gainRef": num(ref, 5), "departureAt": dep["dbv"] if dep else None, "departureLeftOut": left_out[c],
                        "departureSteps": len(clear),
                        "dynamics": _dynamics.fit(rows, c)}
            continue
        def near(level):
            return min(sound, key=lambda st: abs(st["dbv"] - level))
        top = [st for st in sound if -20 <= st["dbv"] <= 0]           # the window the limit names; empty: the whole sweep, and said
        chans[c] = {"thdnAt": {str(lv): {"dbv": near(lv)["dbv"], "thdn": near(lv)[c]["thdn"], "at": abs(near(lv)["dbv"] - lv) <= 0.5} for lv in (0, -10, -20, -40)},
                    "worstTopThdn": max(st[c]["thdn"] for st in (top or sound)), "worstTopWindow": "-20 to 0 dBV" if top else "the whole sweep",
                    "gainDeparture": departure, "gainFirst": g0,
                    "gainRef": num(ref, 5), "departureAt": dep["dbv"] if dep else None, "departureLeftOut": left_out[c],
                        "departureSteps": len(clear),
                    "dynamics": _dynamics.fit(rows, c)}
    worst = [chans[c]["worstTopThdn"] for c in played if chans.get(c) and chans[c]["worstTopThdn"] is not None]
    if drive:
        unit = drive["unit"]
        at1 = [chans[c]["outAt"]["1"] for c in played if chans.get(c)]
        fmt = W.power if unit == "W" else W.volts
        # what the run is graded on first (the worst THD+N short of the stop), then where it reached 1 %
        over = "short of the stop" if raw.meta.get("stop_reason") == "thdn" else "over every step"
        # over 1 % from the first step: the largest output would read as if the device had stayed under 1 % up to it
        live = [c for c in played if chans.get(c)]
        past = [c for c in live if chans[c]["outAtWhy"]["1"] == "over"]
        summary = (f"{len(steps)} levels · " + (W.minus(f"worst THD+N {max(worst):.1f} dB {over} · ") if worst else "")
                   + ("1 % THD+N at " + " / ".join("—" if v is None else fmt(v) for v in at1)
                      if any(v is not None for v in at1) else
                      "over 1 % THD+N from the first step" + ("" if len(past) == len(live) else " on " + " and ".join(past))
                      if past else
                      "largest output " + " / ".join("—" if chans[c]["maxOut"] is None else fmt(chans[c]["maxOut"]) for c in played if chans.get(c))))
    else:
        # the worst figure first, then the window it is taken over: "worst THD+N −102.7 dB (−20 to 0 dBV)"
        window = next((chans[c]["worstTopWindow"] for c in played if chans.get(c)), "-20 to 0 dBV")
        summary = W.minus(f"{len(steps)} levels · worst THD+N " + (f"{max(worst):.1f} dB" if worst else "—") + f" ({window})")
    summary += proof_note(raw.meta, "dBV")
    checks = [ck("warn", cid, t, why, outcome="noted" if cid == "tvl.top_held" else None)
              for t, cid, why in ((raw.meta.get("note"), "tvl.top_held", "top-held"),
                                  (raw.meta.get("stopped"), "sweep.stopped",
                                   "floor-stopped" if raw.meta.get("stopped") == FLOOR_CANCELLED else "stopped-early")) if t]
    checks += proof_checks(raw.meta, "dBV", "tvl")
    checks += louder_checks(raw.meta, float(s["noise"]["mains"]), "dBV")
    # the tone as played (every step, refining ones too, plays the one bin nearest the frequency set: 17.6 Hz for 20 Hz
    # at 192 kHz on 32768 points), which the hum and reach checks are about, not the frequency typed
    f_played = float(steps[0]["f"]) if steps else float(raw.meta.get("f") or g["freq"])
    mains = float(s["noise"]["mains"])
    n0 = int((raw.meta["steps"][0].get("n") if raw.meta.get("steps") else 0) or g["fft"])
    checks += hum_checks(f_played, mains, notch_hz(raw.fs, n0, WINDOW_KEYS[g["win"]]))
    # steps that never settled, and a tone too few bins up for any harmonic (and so THD, THD+N or SNR) to be read: the
    # frequency sweep's own checks, worded for one tone; the harmonics' reach is the level sweep's own (_stop_reach_checks)
    checks += _sweep_checks(steps, played, mains, None, None, settle_on=g.get("settleOn", "Keep the last"), level_sweep=True,
                            generator=bool(drive))
    checks += _stop_reach_checks(g, f_played, raw.fs, band_of(g, raw.fs)[1], n0)
    checks += _tvl_overload_left_out(steps, drive["unit"] if drive else None)
    checks += _tvl_departure_left_out({c: left_out.get(c, 0) for c in played if chans.get(c)},
                                      {c: chans[c]["gainDeparture"] is None for c in played if chans.get(c)})
    bare = [c for c in played if drive and chans.get(c) and chans[c]["worstTopThdn"] is None]
    if bare:
        checks.append(ck("warn", "tvl.no_worst_below_stop", "No worst THD+N short of the stop on " + " and ".join(bare) + ": nothing was read below "
                         "the step that stopped the sweep, the refining steps over the stop limit aside.", "nothing-below-stop", ["worstTopThdn"]))
    nm = noise_modulation(raw, steps, g, played)
    if nm and len(nm["ranges"]) > 1:
        checks.append(ck("warn", "tvl.range_changed", "The input range changed over the sweep (" + ", ".join(f"{r:+d}" for r in nm["ranges"])
                         + " dBV): the analyzer's own noise floor moves with it, about 6 dB a range, and that reads as noise modulation, "
                         "so the Noise modulation view's figure may be the range change, not the device, and is not judged. For that view, set Analyzer input range (dBV) to the one "
                         "the loudest step needs, for every step.", "range-changed", ["noiseMod"]))
    return {"meas": "tvl", "noiseMod": nm, "fs": raw.fs, "freq": raw.meta["f"], "freqPlayed": num(f_played, 6), "channelsPlayed": played, "steps": steps, "channels": chans,
            "stopped": raw.meta.get("stopped"), "stopReason": raw.meta.get("stop_reason"), "window": g["win"],
            # the run's own plan, as it was made (the page's settings may have changed since): its step and its stop
            "stepDb": None if g.get("plan") == "Custom" else float(g["step"]), "stopAt": g["stopAt"],
            "band": list(band_of(g, raw.fs)), "weighting": g["weight"], "weightingUser": g.get("weightUser") == "On", "weightingUserName": user_curve_name(g, s), "drive": drive, "loadOhms": load or None,
            "floors": floors_of(raw, g, s), "summary": summary, "checks": checks, "levelTop": num(raw.meta.get("top_dbv"), 2),
            "retaken": list(raw.meta.get("retaken") or []), "missing": list(raw.meta.get("missing") or [])}


# -- the table the app uses --------------------------------------------------------------------------------------------------
ACQUIRE = {"thd": acquire_thd, "noise": acquire_noise, "fr": acquire_fr, "tvf": acquire_tvf, "tvl": acquire_tvl}
ANALYSE = {"thd": analyse_thd, "noise": analyse_noise, "fr": analyse_fr, "tvf": analyse_tvf, "tvl": analyse_tvl}
from . import zout as _zout  # noqa: E402  (they build on the helpers above)
from . import wave as _wave  # noqa: E402
from . import imd as _imd  # noqa: E402
from . import xtalk as _xtalk  # noqa: E402
from . import imp as _imp  # noqa: E402
from . import maxout as _maxout  # noqa: E402
from . import trend as _trend  # noqa: E402
from . import cmrr as _cmrr  # noqa: E402
from . import pop as _pop  # noqa: E402
from . import gen as _gen  # noqa: E402
ACQUIRE["zout"], ANALYSE["zout"] = _zout.acquire, _zout.analyse
ACQUIRE["imd"], ANALYSE["imd"] = _imd.acquire, _imd.analyse
ACQUIRE["xtalk"], ANALYSE["xtalk"] = _xtalk.acquire, _xtalk.analyse
ACQUIRE["imp"], ANALYSE["imp"] = _imp.acquire, _imp.analyse
ACQUIRE["wave"], ANALYSE["wave"] = _wave.acquire, _wave.analyse
ACQUIRE["maxout"], ANALYSE["maxout"] = _maxout.acquire, _maxout.analyse
ACQUIRE["trend"], ANALYSE["trend"] = _trend.acquire, _trend.analyse
ACQUIRE["cmrr"], ANALYSE["cmrr"] = _cmrr.acquire, _cmrr.analyse
ACQUIRE["pop"], ANALYSE["pop"] = _pop.acquire, _pop.analyse
from . import flutter as _flutter  # noqa: E402
from . import outside as _outside  # noqa: E402
from . import dynamics as _dynamics  # noqa: E402
ACQUIRE["wf"], ANALYSE["wf"] = _flutter.acquire, _flutter.analyse
ACQUIRE["gen"], ANALYSE["gen"] = _gen.acquire, _gen.analyse


def step_notes(meta: dict) -> Tuple[List[dict], str]:
    """What a recipe's step set up that its run says, from what the app kept with the recording (round three): each
    level held to the ceiling (meta heldToCeiling: "The level was held to the 0 dBV ceiling (asked 1.005 V, played
    1 V)"), so a gain read from it is never taken for one at the level asked; and a top the analyzer's inputs set, below
    what the recipe would allow (meta inputTop), where the sweep reached it (not stopped by its distortion stop or an
    overload, nor held lower by the ceiling, and its top step kept: one left out, its block not holding the tone, reached
    nothing): "sweep top 26.7 V (88.9 W): the analyzer's 40 V peak input; a divider in Signal path reaches further", as a
    check and as the summary's last words; and, for a run at every level's step recorded once and referred to each
    round's level (meta referred {round, run, meas}: R3's second pass, (a)), "The noise recorded in round 1 (run r0003),
    referred to this round's level", the summary ending "recorded in round 1". (checks, the summary's tail or "")."""
    checks: List[dict] = []
    held = [h for h in (meta.get("heldToCeiling") or []) if isinstance(h, dict)]
    for h in held:
        unit, asked, played = h.get("unit"), float(h.get("asked") or 0.0), float(h.get("played") or 0.0)
        if unit == "dBV":                              # said in volts, as the levels are typed: 1.005 V, 1 V
            asked_w, played_w = W.volts(10 ** (asked / 20), 4), W.volts(10 ** (played / 20), 4)
        else:
            asked_w, played_w = f"{W.sig(asked, 4)} {unit}", f"{W.sig(played, 4)} {unit}"
        what = "The level" + (f" ({h.get('label')})" if len(held) > 1 and h.get("label") else "")
        checks.append({"level": "ok", "id": "step.held_to_ceiling", "outcome": "noted", "affects": ["level"], "text": W.minus(f"{what} was held to the {W.sig(float(h.get('ceilingDbv') or 0.0))} dBV ceiling "
                                                      f"(asked {asked_w}, played {played_w}): a level within {CEILING_TOL_DB:g} dB "
                                                      "above the ceiling plays at it, and the readings are at the level played.")})
    tail = ""
    top = meta.get("inputTop")
    if (isinstance(top, dict) and not meta.get("stopped") and not meta.get("note") and not meta.get("cancelled")
            and _top_reached(meta, top)):
        level = W.volts(top.get("volts")) + (f" ({W.power(top['watts'])})" if top.get("watts") else "")
        divider = "a larger divider" if float(top.get("extDb") or 0.0) < 0 else "a divider"
        words = (f"{'sweep top' if top.get('sweep') else 'level'} {level}: the analyzer's {W.sig(float(top.get('peakV') or INPUT_PEAK_LIMIT_V))} V "
                 f"peak input; {divider} in Signal path reaches further")
        tail = " · " + words
        checks.append({"level": "ok", "id": "step.note", "outcome": "noted", "affects": [], "text": words[0].upper() + words[1:] + "."})
    ref = meta.get("referred")
    if isinstance(ref, dict) and ref.get("run"):
        r = int(ref.get("round") or 0) + 1
        what = "The noise recorded" if ref.get("meas") == "noise" else "The recording made"
        checks.append({"level": "ok", "id": "step.referred", "outcome": "noted", "affects": [], "text": f"{what} in round {r} (run {ref['run']}), referred to this round's level: the same "
                                              "recording, read with this round's settings."})
        tail += f" · recorded in round {r}"
    return checks, tail


def _top_reached(meta: dict, top: dict) -> bool:
    """Whether a sweep kept a step at its top (meta inputTop's volts at the device), by the output each kept step aimed
    at: a top step left out of the curve (its block didn't hold the tone) leaves the sweep's highest reading a step
    short of it. A setting that isn't a sweep's top, or a sweep whose steps carry no output target, is taken as reached."""
    if not top.get("sweep") or not top.get("volts"):
        return True
    aims = [float(st["target"]) for st in (meta.get("steps") or []) if isinstance(st, dict) and st.get("target") is not None]
    if not aims:
        return True
    return max(aims) >= 20 * math.log10(float(top["volts"])) - 0.05


def _with_parts_checks(fn):
    """An analysis, followed by the check of the bench's parts (parts_checks) and what a recipe's step set up
    (step_notes): whichever way a run comes to be analysed."""
    def analyse(raw, s):
        res = fn(raw, s)
        extra = parts_checks(res, s, raw_top_dbv(raw), (getattr(raw, "meta", None) or {}).get("reach"))
        notes, tail = step_notes(getattr(raw, "meta", None) or {})
        extra = extra + notes
        if extra:
            res["checks"] = list(res.get("checks") or []) + extra
        if tail and isinstance(res.get("summary"), str):
            res["summary"] += tail
        return res
    analyse.__name__, analyse.__doc__ = fn.__name__, fn.__doc__
    return analyse


ANALYSE = {k: _with_parts_checks(v) for k, v in ANALYSE.items()}


# -- the DAC measurements [design 12.4] ----------------------------------------------------------
# The five DAC-only measurements play digital codes to a DAC and nothing from the analyzer; the DAC-capable ones do the
# same when the dac group names a digital source. Their acquisition is app.dacsource's and their analysis
# app.dacanalyse's (imported when first used: both bring the dac package with them), which gives the generic result
# (results["generic"] == "dac"). The analogue parts checks and a recipe step's level notes are about what the
# analyzer's outputs played, so a generic result goes without them.
def is_digital_raw(raw: Any) -> bool:
    """Whether a Raw is a digital run's (its meta source "dac", as app.dacsource writes it)."""
    return (getattr(raw, "meta", None) or {}).get("source") == "dac"


def is_generic(results: Any) -> bool:
    """Whether a result is the generic one of a digital run (as app.dacanalyse returns it) [design 12.4]."""
    return isinstance(results, dict) and results.get("generic") == "dac"


def dac_run(meas: str, settings: dict) -> bool:
    """Whether `meas` with these settings plays digital codes to a DAC: a DAC-only measurement always, a DAC-capable
    one when the dac group names a digital source."""
    return meas in ST.DAC_ONLY or (meas in ST.DAC_CAPABLE and ST.dac_digital(settings))


def _dac_acquire(meas: str):
    def acquire(ctx: Ctx) -> Raw:
        from . import dacsource
        return dacsource.acquire(ctx, meas)
    acquire.__name__ = f"acquire_{meas}"
    return acquire


def _dac_analyse(meas: str):
    def analyse(raw: Raw, s: dict) -> dict:
        from . import dacanalyse
        return dacanalyse.analyse(raw, s)
    analyse.__name__ = f"analyse_{meas}"
    return analyse


def _or_digital_acquire(meas: str, fn):
    """A DAC-capable measurement's acquisition: app.dacsource's when the settings name a digital source."""
    digital = _dac_acquire(meas)

    def acquire(ctx: Ctx) -> Raw:
        return digital(ctx) if ST.dac_digital(ctx.settings) else fn(ctx)
    acquire.__name__, acquire.__doc__ = getattr(fn, "__name__", "acquire"), getattr(fn, "__doc__", None)
    return acquire


def _or_digital_analyse(meas: str, fn):
    """A DAC-capable measurement's analysis: app.dacanalyse's for a digital run's Raw, whatever the settings say now
    (a run is analysed as it was made)."""
    digital = _dac_analyse(meas)

    def analyse(raw: Raw, s: dict) -> dict:
        return digital(raw, s) if is_digital_raw(raw) else fn(raw, s)
    analyse.__name__, analyse.__doc__ = getattr(fn, "__name__", "analyse"), getattr(fn, "__doc__", None)
    return analyse


for _m in ST.DAC_CAPABLE:
    ACQUIRE[_m], ANALYSE[_m] = _or_digital_acquire(_m, ACQUIRE[_m]), _or_digital_analyse(_m, ANALYSE[_m])
for _m in ST.DAC_ONLY:
    ACQUIRE[_m], ANALYSE[_m] = _dac_acquire(_m), _dac_analyse(_m)
# every run counts the acquisitions that lost frames, and says what is missing from those it went on with (app.lost)
ACQUIRE = {k: LO.counted(k, v) for k, v in ACQUIRE.items()}
ANALYSE = {k: LO.told(v) for k, v in ANALYSE.items()}

# Live mode is not offered for a digital source at first [design 12.4]: live plays the analyzer's own tone and
# reads it block by block, which a DAC fed codes is not. The controller refuses it with these words (409
# dac_live_not_offered).
LIVE_DIGITAL_WORDS = ("Continuous mode isn't offered for a DAC fed from a digital source. The Signal source is {source}: "
                      "run the measurement once with Run, or choose Generator to use continuous mode.")


def live_digital_words(meas: str, settings: dict) -> Optional[str]:
    """Why `meas` can't go live with these settings, or None: a DAC run (dac_run) has no live mode [design 12.4]."""
    if not dac_run(meas, settings):
        return None
    from . import terms as _TM
    return LIVE_DIGITAL_WORDS.format(source=_TM.choice_label("dac", "source", (settings.get("dac") or {}).get("source") or ""))


# The level a DAC run plays at the device, for the ceiling check: nothing comes from the analyzer's outputs, so nothing
# is over any ceiling (the DAC's own level is in dBFS, and the DAC hookup is what is confirmed for it)
NOTHING_PLAYED_DBV = -math.inf


def needs_tone(meas: str, settings: dict) -> bool:
    if dac_run(meas, settings):                       # a DAC plays: the analyzer's outputs stay silent [design 12.4]
        return False
    if meas in ("noise", "pop"):
        return False
    if meas == "thd":
        return settings["thd"]["wave"] == "Sine"
    if meas == "trend":
        return settings["trend"]["signal"] == "Tone"
    if meas == "wf":                                  # the analyzer plays its own test tone only when asked to
        return settings["wf"]["source"] == "The analyzer"
    if meas == "tvf":                                 # an outside source plays the tones: the analyzer only listens
        return settings["tvf"].get("source") != "Outside source"
    return True


def peak_level(meas: str, settings: dict) -> float:
    """The largest level the measurement plays at the device, for the ceiling check before anything plays. Set at the
    device's output, that is the probe's until the probe has run (the engine checks the level it sets from it). A DAC
    run plays nothing from the analyzer: NOTHING_PLAYED_DBV."""
    if dac_run(meas, settings):
        return NOTHING_PLAYED_DBV
    g = settings[meas]
    if (meas in DRIVEN or meas == "wave") and g.get("drive", "Generator") != "Generator":
        return PROBE_MAX_DBV
    if meas == "wave":                                # a peak to peak level: the sine with the same peak
        return 20 * math.log10(g["vpp"] / (2 * math.sqrt(2)))
    if meas == "imd":                                 # set as the sine with the composite's peak
        return g["level"] if g["mode"] != "Sweep" else max(g["from"], g["to"])
    if meas == "thd":
        return g["level"]
    if meas == "tvl":
        return max(g["from"], g["to"])
    if meas == "maxout":                              # a search: as high as it may go, which the project's ceiling bounds
        return min(g["top"], ST.ceiling(settings))
    if meas in ("fr", "tvf") and g.get("emph") == "RIAA inv" and g.get("method", "") != "Noise":
        return g["level"] + float(emphasis_db(g, [float(g["stop"])])[0])      # the shaped sweep's loudest end
    return g["level"]


def limit_band(f, gain, ref_hz: float, lim: float) -> Optional[dict]:
    """{lo, hi}: the frequencies between which the response stays within +/- lim dB of its gain at ref_hz, read outward
    from there, log-interpolated at the crossing; each {hz, beyond}, beyond = still inside at the sweep's end."""
    f, g = np.asarray(f, dtype=float), np.asarray(gain, dtype=float)
    ref = _interp(f, g, ref_hz)
    if ref is None or len(f) < 3 or lim <= 0:
        return None
    i0 = int(np.argmin(np.abs(np.log(f / ref_hz))))

    def walk(step):
        i = i0
        while 0 <= i + step < len(f):
            j = i + step
            if abs(g[j] - ref) > lim:
                a, b = g[i] - ref, g[j] - ref
                level = lim if b > 0 else -lim
                t = min(1.0, max(0.0, (level - a) / (b - a))) if b != a else 0.0
                return {"hz": num(float(np.exp(np.log(f[i]) + t * (np.log(f[j]) - np.log(f[i])))), 4), "beyond": False}
            i = j
        return {"hz": num(float(f[0] if step < 0 else f[-1]), 4), "beyond": True}
    if abs(g[i0] - ref) > lim:                    # outside right beside the reference: no band to speak of
        return None
    return {"lo": walk(-1), "hi": walk(+1)}


FLAGS_KEPT = 6                         # a run's flags kept in its record's "flags" and the project's list


def run_flags(meas: str, results: dict) -> List[dict]:
    """What makes a run suspect, [{level: bad|warn, code, text}]: the checks its analysis raised (clipping, unsettled
    steps, a stop, a loopback where a device is named...) and, for a tone, a channel that reads none, channels more
    than 1 dB apart, or a level within 1 dB of clipping. Empty: nothing stands out. The first FLAGS_KEPT of
    run_flags_all."""
    return run_flags_all(meas, results)[:FLAGS_KEPT]


def run_flags_all(meas: str, results: dict) -> List[dict]:
    """Every flag of run_flags, uncut: a run keeps those past the first FLAGS_KEPT as its record's `flagsMore` (since
    0.31.0), so that one of them takes its place when one of the first becomes quiet (shown_flags)."""
    out: List[dict] = []

    def add(level, code, text):
        if not any(f["text"] == text for f in out):
            out.append({"level": level, "code": code, "text": text})

    def code_of(text):                                 # (a flag's code from its words, as it has always been read)
        low = text.lower()
        return ("no-signal" if "heard no tone" in low else "missing" if "left out of the curve" in low else
                "clipped" if "clipped" in low else "stopped" if "stopped" in low else "unsettled" if "settled" in low
                else "loopback" if "loopback" in low or "nothing is connected" in low else "check")

    if is_generic(results) and meas in ("tvf", "tvl", "xtalk", "noise", "imd", "trend"):
        # a digital sweep, Noise & hum, Intermodulation or Readings over time: the flags its page shows (app.present),
        # made by this version (never an earlier one's), each
        # its words and its code read from them as every flag's is, so the run history says what the page says
        try:
            from . import APP_VERSION
            from . import present as PR
            p = PR.present(meas, {"results": results, "verdict": None, "runId": None, "own": None, "appVersion": APP_VERSION})
            for f in (p or {}).get("flags") or []:
                text = str(f.get("text") or "")
                add("bad" if f.get("level") == "bad" else "warn", code_of(text), text)
            return out
        except Exception:                              # (a page that can't be built: the checks' own words, as before)
            out.clear()
    from dac import names as _NM
    from dac import text as _T
    read = _NM.quiet_lines(results)                    # (the two-ranges check as its evidence reads: an earlier run's too)
    for chk in _NM.without_retired_checks(meas, results).get("checks") or []:      # (a line taken out with what made it: unread)
        text = str(chk.get("text", ""))
        if _T.minus(text) in read:
            continue
        if chk.get("level") in ("bad", "warn"):
            add(chk["level"], code_of(text), text)
    if results.get("overloaded") and not any(f["code"] == "clipped" for f in out):
        add("bad", "clipped", "The input clipped: choose a higher input range.")
    d = results.get("drive") or {}
    # a level set at the device's output: what the trim reached, where it fell short or the output was clipping there
    if isinstance(d, dict) and d.get("shortDb") is not None and abs(d["shortDb"]) > TRIM_SHORT_DB:
        add("warn", "short", f"The level set at the device's output, {d.get('text', '')}, was not reached: the output read "
                             f"{d.get('achievedDbv'):+.2f} dBV, {d['shortDb']:.2f} dB {'short' if d['shortDb'] > 0 else 'over'} after "
                             f"{d.get('trimTries', 1)} trims " + ("(held short under the level limit: coming up on it carefully, the output "
                             "rose faster than the generator there)." if d.get("trimHeld") else
                             "(a limiter, a device compressing, or a gain that changes with level)."))
    if isinstance(d, dict) and d.get("thdnDb") is not None and d["thdnDb"] > TRIM_CLIP_THDN_DB:
        add("warn", "clipping", f"At {d.get('text', 'the level set')} the device's output reads {100 * 10 ** (d['thdnDb'] / 20):.3g} % THD+N: "
                                "it is clipping there.")
    ch = results.get("channels") or {}
    if meas in ("thd", "gen") and results.get("tone") and isinstance(ch.get("L"), dict):
        played = results.get("channelsPlayed") or (results.get("tone") or {}).get("channels") or "LR"
        ext = results.get("extDb") or [0.0, 0.0]               # the readings are at the device: the analyzer saw them plus this
        levels = {c: ch[c].get("fundamental") for c in "LR" if c in played and isinstance(ch.get(c), dict)}
        at_analyzer = {c: (v + ext["LR".index(c)] if v is not None else None) for c, v in levels.items()}
        heard = {}
        for c, v in levels.items():
            noise = ch[c].get("noiseLevel")
            # no tone: nothing stands 10 dB over the band's noise; or, with no noise reading, under -80 dBV at the analyzer
            heard[c] = v is not None and (v > noise + 10.0 if isinstance(noise, (int, float)) else at_analyzer[c] >= -80.0)
            if not heard[c]:
                add("warn", "no-signal", f"IN {c} reads no tone: is it connected?")
        vals = [v for c, v in levels.items() if heard.get(c)]
        if len(vals) == 2 and abs(vals[0] - vals[1]) > 1.0:
            add("warn", "imbalance", f"The channels differ by {abs(vals[0] - vals[1]):.1f} dB: a cable, a contact or a balance control?")
        rng = results.get("inputRange")
        if isinstance(rng, (int, float)) and not results.get("overloaded"):
            for c in levels:
                pk = ch[c].get("peakV")
                if pk and 20 * math.log10(abs(pk)) + ext["LR".index(c)] > rng + 3.01 - 1.0:
                    add("warn", "near-clip", f"IN {c} is within 1 dB of clipping on the {rng:+g} dBV range.")
    return out


def shown_flags(flags: Optional[List[dict]], results: Optional[dict], more: Optional[List[dict]] = None) -> List[dict]:
    """The flags a run kept, as they are shown now: those of a two-ranges check its evidence reads as quiet, or as
    confirmed (dac.names.quiet_lines), left out, and the place of each taken by the next of those it kept past them
    (`more`, its record's flagsMore: since 0.31.0), FLAGS_KEPT at most. A copy: the run's record and the project's list
    keep them as they were saved. Without its results (nothing to read the reason from): as kept. A run kept before
    0.31.0 has no flagsMore: one left out leaves its place empty, as before."""
    flags = list(flags or [])
    if not isinstance(results, dict) or not flags:
        return flags
    from dac import names as _NM
    from dac import text as _T
    quiet = set(_NM.quiet_lines(results))
    if not quiet:
        return flags
    return [f for f in flags + list(more or []) if _T.minus(str((f or {}).get("text") or "")) not in quiet][:max(FLAGS_KEPT, len(flags))]


def shown_checks_of_runs(flags: Optional[List[dict]], results: List[Optional[dict]]) -> List[dict]:
    """A sequence step's kept warnings, where the step made several runs, as shown (0.31.0: the last run alone was read):
    one is left out where a run's evidence reads it as quiet or confirmed (dac.names.quiet_lines) and no other of the
    step's runs raised it otherwise (its checks hold the line and its evidence does not read it so). A copy."""
    from dac import names as _NM
    from dac import text as _T
    quiet = [set(_NM.quiet_lines(r)) if isinstance(r, dict) else set() for r in results]
    held = [{_T.minus(str((c or {}).get("text") or "")) for c in (r.get("checks") or []) if isinstance(c, dict)}
            if isinstance(r, dict) else set() for r in results]
    out = []
    for f in flags or []:
        t = _T.minus(str((f or {}).get("text") or ""))
        if any(t in q for q in quiet) and not any(t in h and t not in q for h, q in zip(held, quiet)):
            continue
        out.append(f)
    return out


def quiet_flagged(flags: Optional[List[dict]]) -> bool:
    """Whether any of a run's kept flags may be a quiet outcome's (its check's family is one QUIET names): only such a
    run's record is read to show its flags (shown_flags)."""
    from dac import names as _NM
    fams = {f for f, _ in _NM.QUIET}
    return any(_NM.family(str((f or {}).get("text") or "").split(":")[0])[0] in fams for f in flags or [])


def ranked_flags(flags: List[dict]) -> List[dict]:
    """A run's flags as they are shown: what failed before every reservation, each kind in the order it was found (the
    film strip and the run line take the first). A copy: the run's record keeps them as it saved them."""
    return sorted(flags or [], key=lambda f: 0 if (f or {}).get("level") == "bad" else 1)


def tvl_worst_words(results: dict) -> str:
    """What a level sweep's worst THD+N (worstTopThdn) is taken over, as its verdict and readings name it: set at the
    output, every step, short of one that tripped a THD+N stop; else the window the channels say (−20 to 0 dBV, or the
    whole sweep when no step lies there)."""
    if results.get("drive"):
        return "Worst THD+N, short of the stop" if results.get("stopReason") == "thdn" else "Worst THD+N, every step"
    ch = results.get("channels") or {}
    window = next(((ch.get(c) or {}).get("worstTopWindow") for c in "LR" if (ch.get(c) or {}).get("worstTopWindow")), "-20 to 0 dBV")
    return W.minus("Worst THD+N, " + window)


def graded_channels(meas: str, results: dict) -> str:
    """The channels a run's figures are graded on: those that played (channelsPlayed, else the tone's channels, else
    both); every channel for a measurement that plays nothing (noise, pop, wow & flutter); L alone for a response read
    with the right input as the reference (R is then the reference itself, against the generator)."""
    if meas in ("noise", "pop", "wf"):
        return "LR"
    if meas == "fr" and (results or {}).get("reference") == "Right input":
        return "L"
    return (results or {}).get("channelsPlayed") or ((results or {}).get("tone") or {}).get("channels") or "LR"


def imd_judged(results: dict, c: str, lim: float) -> Tuple[Optional[float], Optional[str]]:
    """(the figure an IMD channel is graded by, or None; the words when it can't be graded). A reading with products
    under the noise lies between the seen sum (imd, a sweep's worst) and the most those products can add (imdMax,
    worstMax): graded by the top where that is under the limit, by the seen sum where that is over it, and left
    ungraded where the limit lies between, with words saying so. A sweep read all below the noise stays ungraded. An NPR
    a hum line fills (nprAtLeast: the IMD at most its figure) passes where that is under the limit and is ungraded
    where it is over; so does an NPR sweep whose worst is such a bound (worstAtMost), but that it fails where a step read
    as a figure (worstSeen) is already over the limit. A Multitone TD+N not given (imdNotGiven) isn't graded; a sweep with
    such steps (notGivenSteps) fails where a step given (worstSeen) is already over the limit, and is otherwise not judged.
    A sweep with none of the signal on the input at some steps (noSignalSteps) goes the same way: it fails where the
    steps read already fail, and is otherwise not judged, since a pass that skipped steps is no pass; with no step read,
    nothing came back on the channel."""
    r = ((results or {}).get("channels") or {}).get(c) or {}
    single = results.get("mode") == "Single"
    blank = 0 if single else int(r.get("noSignalSteps") or 0)
    lost = 0 if single else int(r.get("missingSteps") or 0)
    if blank or lost:
        n = sum(1 for st in (results.get("steps") or []) if st.get(c) is not None)
        if blank >= n:
            return None, f"{c}: nothing came back on it, so {c} is not judged."
        v = imd_judged({**results, "channels": {**results["channels"], c: {**r, "noSignalSteps": 0, "missingSteps": 0}}}, c, lim)[0]
        if v is not None and v > lim:
            return v, None                                # the steps read are over the limit already
        if not blank:
            # (N7) a step measured that gave nothing to know its IMD by (no figure, no bound): the worst isn't known
            return None, (f"{c}: {lost} of {max(n, lost)} steps gave no reading on this input, so the sweep's worst isn't "
                          f"known and {c} is not judged.")
        return None, (f"{c}: none of the signal played was on this input at {blank} of {n} steps, so the sweep's worst "
                      f"isn't known and {c} is not judged.")
    lo, hi = (r.get("imd"), r.get("imdMax")) if single else (r.get("worst"), r.get("worstMax"))
    from . import imd as I
    if single and r.get("imdNotGiven"):
        # Multitone TD+N not given (a hum line on a tone's bin): nothing to grade, and the words say why
        return None, f"{c}: TD+N isn't given ({I.not_given_words(r['imdNotGiven'])}), so {c} is not judged."
    if not single and r.get("notGivenSteps"):
        # a sweep with such steps: the worst is at least the worst given, so a limit that is already under it fails; else
        # whether the steps not given reach it can't be told (they are the quiet ones, where the hum is largest)
        if r.get("worstSeen") is not None and r["worstSeen"] > lim:
            return r["worstSeen"], None
        n = r["notGivenSteps"]
        return None, (f"{c}: TD+N isn't given at {n} step{'s' if n > 1 else ''} of the sweep ({I.not_given_words(r.get('notGivenWhy'))}): "
                      f"whether the worst is under the {lim:g} dB limit can't be told, so {c} is not judged.")
    # a line standing on its own (lineAlone) in a notch it fills is called a line, as the check and the tiles call it
    notches = (r.get("notches") or []) if single else [nt for st in (results.get("steps") or []) for nt in ((st.get(c) or {}).get("notches") or [])]
    line = "a line" if any(nt.get("lineAlone") for nt in notches if nt.get("nprAtLeast")) else "a hum line"
    if single and r.get("nprAtLeast") and lo is not None and r.get("npr") is not None:
        # NPR where a hum line fills the worst notch: the NPR is at least the figure (the IMD, -NPR, at most its own), so it
        # passes where that is already under the limit and can't be graded where it is over ('NPR > 48.5 dB' failed an
        # 80 dB limit though the device may well pass it)
        if lo <= lim:
            return lo, None
        return None, (f"{c}: {line} fills the worst notch, so the NPR is only known to be at least {r['npr']:.1f} dB: whether "
                      f"it reaches the {-lim:g} dB limit can't be told, so {c} is not judged.")
    if not single and r.get("worstAtMost") and lo is not None:
        # an NPR sweep whose worst step is such a bound: the worst IMD at most its figure, at least the worst figure read
        if lo <= lim:
            return lo, None
        if r.get("worstSeen") is not None and r["worstSeen"] > lim:
            return r["worstSeen"], None
        return None, (f"{c}: {line} fills the worst notch at the sweep's worst step, so its IMD is only known to be at most "
                      f"{lo:.1f} dB: whether the worst reaches the {lim:g} dB limit can't be told, so {c} is not judged.")
    if lo is None and not r.get("noSignal"):
        # (0.52.0, G3) nothing seen: under the level a product must pass to be seen (a sweep: the most its steps can be),
        # which settles the limit where it is under it, as Three-tone's totals grade a bound; else it can't be told
        b = r.get("bound") if single else (r.get("worstMax") if r.get("worstMax") is not None else r.get("unseenBound"))
        if b is None:
            return None, None
        if span_judged(None, b, most=lim, hi_open=True)[0] is True:
            return b, None
        return None, (f"{c}: {'IMD' if single else 'the worst IMD'} is only known to be under "
                      f"{math.ceil(b * 10 - 1e-9) / 10:.1f} dB (below the noise): whether it is under the {lim:g} dB "
                      f"limit can't be told, so {c} is not judged.")
    if lo is None or hi is None or hi <= lo:
        return lo, None
    ok, end = span_judged(lo, hi, most=lim)             # (0.52.0) the one rule: the whole range, a range the limit cuts not judged
    if ok is not None:
        return end, None
    up = math.ceil(hi * 10 - 1e-9) / 10
    return None, (f"{c}: {'IMD' if single else 'the worst IMD'} lies between {lo:.1f} and {up:.1f} dB (products under the noise "
                  f"can add up to the higher): whether it is under the {lim:g} dB limit can't be told, so {c} is not judged.")


def imd_at_least(results: dict, c: str, v: float) -> bool:
    """Whether the figure an IMD sweep's channel is graded by (imd_judged) is only a lower bound on its worst: the worst
    given (worstSeen) of a Multitone sweep whose TD+N isn't given at some steps, or of an NPR sweep whose worst is a
    bound (worstAtMost), or the worst of a sweep with none of the signal on the input at some steps (noSignalSteps). The worst is then at least that, and it is no reading to print bare (the report said 'Worst IMD
    -60.4 dB, FAIL by 9.6 dB' where the readings give no worst at all, only 'at least -60.4 dB')."""
    if (results or {}).get("mode") == "Single":
        return False
    r = ((results or {}).get("channels") or {}).get(c) or {}
    if r.get("noSignalSteps") or r.get("missingSteps"):
        return True                                       # a fail on the steps read: the steps with no signal are unknown
    return bool((r.get("notGivenSteps") or (r.get("worstAtMost") and r.get("worst") != v))
                and r.get("worstSeen") is not None and v == r["worstSeen"])


def imd_shown(results: dict, c: str) -> list:
    """An IMD channel's reading as the readings and the tiles show it: [the seen sum, the top] where products under the
    noise can add imd.RANGE_DB or more (imdMax, a sweep's worstMax), else [the figure]. A verdict's value is the figure
    it grades by (imd_judged: the top of such a range where that is under the limit), which is no reading to print
    bare: a range's top as "the IMD" disagreed with the window and claimed a figure nothing read."""
    from . import imd as I
    r = ((results or {}).get("channels") or {}).get(c) or {}
    single = results.get("mode") == "Single"
    lo, hi = (r.get("imd"), r.get("imdMax")) if single else (r.get("worst"), r.get("worstMax"))
    return [lo, hi] if lo is not None and hi is not None and hi - lo >= I.RANGE_DB else [lo]


def xtalk_judged(results: dict, c: str, lim: float):
    """(value, why, at_least) a Crosstalk channel is graded by against a limit of lim dB. A figure is graded as it reads.
    A bound (the worst given as '<': an uncounted tone's, readings none of which stands clear of the rest, or under the
    noise everywhere) proves a pass only where it is within the limit, and a fail only where the worst is already known
    to be over it (worstAtLeast, the highest counted reading's lower 99.9 % edge: the value is then only what the worst
    is at least); between the two the channel is not graded and `why` says so. A bound graded as a figure failed a flat
    leak 5 dB under the limit in 40 runs of 40 (its upper edge, whole dB rounded up, straddled the limit)."""
    r = ((results or {}).get("channels") or {}).get(c) or {}
    v = r.get("worst") if r.get("worst") is not None else r.get("under")      # none seen: it is under the floor's highest
    if v is None:
        return None, None, False
    if r.get("worst") is not None and not r.get("worstIsBound"):
        return v, None, False
    lo = r.get("worstAtLeast")
    ok, _end = span_judged(lo, v, most=lim, hi_open=True)          # (0.52.0) the one rule for a range or a bound
    if ok is True:
        return v, None, False
    if ok is False:
        return lo, None, True
    way = {"L": "L→R", "R": "R→L"}.get(c, c)
    return None, (f"{c}: the worst crosstalk {way} is only known to be under {math.ceil(v - 1e-9):.0f} dB"
                  + (f" and at least {math.floor(lo * 10 + 1e-9) / 10:.1f} dB" if lo is not None else "")
                  + f": whether it is under the {lim:g} dB limit can't be told, so {c} is not judged."), False


def partly_graded(v: Optional[dict]) -> Optional[Tuple[str, str]]:
    """A pass that covers some channels only (IMD, Crosstalk: a channel whose range straddles the limit is not graded,
    the verdict's unsure): (the channels it covers, "R"; the channels not judged, "L"), else None. A PASS that covers only
    the graded channel read as the run's, on the tile's chip, the report and a recipe's step alike."""
    if not v or not v.get("pass") or not v.get("unsure"):
        return None
    on = "".join(c for c in "LR" if c in (v.get("perChannel") or v.get("values") or {}))
    off = "".join(c for c in "LR" if c in v["unsure"])
    return (on, off) if on and off else None


def ungraded(meas: str, results: Optional[dict], limits: dict) -> Optional[Dict[str, str]]:
    """Where a limit is set and no channel is graded against it because each one's range straddles it (IMD, Crosstalk:
    the verdict is then None): {channel: the words saying why}, so the window says "Not judged" where the verdict would
    stand; else None (a verdict, no limit, or nothing to grade)."""
    lim = (limits or {}).get(meas)
    if meas not in ("imd", "xtalk") or lim is None or not results or verdict(meas, results, limits) is not None:
        return None
    played, ch, out = graded_channels(meas, results), results.get("channels") or {}, {}
    for c in "LR":
        if c in played and ch.get(c) is not None:
            why = (imd_judged(results, c, float(lim)) if meas == "imd" else xtalk_judged(results, c, float(lim)))[1]
            if why:
                out[c] = why
    return out or None


def verdict(meas: str, results: dict, limits: dict) -> Optional[dict]:
    """PASS/FAIL against the measurement's limit, per channel that played."""
    lim = limits.get(meas)
    if lim is None or results is None:
        return None
    if is_generic(results):                           # a DAC's figures carry their standing, never a grade [design 11.3]
        return None
    if meas in ("thd", "noise") and results.get("overloaded") is True:
        # the input clipped: the figures are the analyzer's clipped input, not the device's (window2-8), so there is
        # nothing of the device's to grade; no verdict, and never a pass
        return None
    ch = results.get("channels") or {}
    # a response read with the right input as the reference: the device is L over R, and the right channel's readings
    # are of the reference itself, against the generator; only the device is judged (as the summary is)
    rel_ref = meas == "fr" and results.get("reference") == "Right input"
    played = graded_channels(meas, results)
    vals = {}
    unsure: Dict[str, str] = {}                       # IMD, Crosstalk: channels whose range straddles the limit; any: a played channel that read nothing (noSignal); with the words
    shown: Dict[str, list] = {}                       # IMD: the reading graded, as the readings show it (imd_shown)
    exact_of: Dict[str, float] = {}                   # (0.52.0) THD+N as measured, where the run keeps it beside its rounding
    least: Dict[str, bool] = {}                       # IMD, Crosstalk: channels whose value is a lower bound (imd_at_least, xtalk_judged)
    upper: Dict[str, bool] = {}                       # Crosstalk: channels whose value is a bound, the worst under it (xtalk_judged)
    for c in "LR":
        r = ch.get(c)
        if r is None or c not in played:
            continue
        if r.get("noSignal") and not (meas == "imd" and results.get("mode") != "Single" and r.get("noSignalSteps")):
            # a played channel that read nothing (an input not connected): not graded, with the words, rather than a pass
            # on the other channel alone beside a check asking whether this one is connected. (An IMD sweep's noSignal
            # is its last step's: imd_judged goes by the steps, some of which may have read.)
            unsure[c] = f"{c}: nothing came back on it, so {c} is not judged."
            continue
        if meas == "thd":
            v = r.get("thdn")
            ex = (r.get("exact") or {}).get("thdn")
            if v is not None and isinstance(ex, (int, float)):
                exact_of[c] = float(ex)               # (0.52.0, G3) graded as measured, not as rounded
        elif meas == "noise":
            if results.get("grade") == "S/N against the reference":
                v = r.get("snr")                      # the S/N against noise.snrRef: the limit is a floor (C10)
            else:
                v = r.get("detected") if r.get("detected") is not None else r.get("rms")      # as the chosen meter reads it
        elif meas == "fr":
            v = None if r.get("flatMin") is None else max(abs(r["flatMin"]), abs(r["flatMax"]))
        elif meas == "tvf":
            v = r.get("worstThdn")
        elif meas == "wave":
            v = r.get("overshootPct") if results.get("shape") == "Square" else None
        elif meas == "imd":
            v, why = imd_judged(results, c, float(lim))
            if why:
                unsure[c] = why
            if v is not None and imd_at_least(results, c, v):
                least[c] = True                       # the worst is only known to be at least this (worstSeen)
            elif v is not None and r.get("imd" if results.get("mode") == "Single" else "worst") is None:
                upper[c] = True                       # (0.52.0) below the noise: the bound passed, the IMD under it
            elif v is not None:
                shown[c] = imd_shown(results, c)
        elif meas == "xtalk":
            v, why, at_least = xtalk_judged(results, c, float(lim))
            if why:
                unsure[c] = why
            if at_least:
                least[c] = True                       # the worst is only known to be at least this (worstAtLeast)
            elif v is not None and (r.get("worst") is None or r.get("worstIsBound")):
                upper[c] = True                       # a bound passed: the worst is only known to be under this
        elif meas == "pop":
            v = abs(r["peakV"]) if r.get("peakV") is not None else None
        elif meas == "wf":
            v = r.get("reading")
        else:
            v = r.get("worstTopThdn")
        if v is not None:
            vals[c] = v
    if not vals:
        return None
    ref_hz = float(results.get("refHz") or 1000.0)
    metric = {"thd": "THD+N", "noise": "Noise", "fr": "Deviation from " + (f"{ref_hz / 1000:g} kHz" if ref_hz >= 1000 else f"{ref_hz:g} Hz"),
              "tvf": "Worst THD+N",
              # the overshoot is the response to the stimulus's Gaussian edge at this rate, not to a step: a resonance
              # above about 0.15 x the rate is barely excited (a 60 kHz one reads nothing at 48 kHz), so the figure is named for it
              "wave": "Overshoot to a " + (f"{float(((results.get('stimulus') or {}).get('riseUs') or 0.0)):.0f} µs edge" if (results.get("stimulus") or {}).get("riseUs") else "band-limited edge"),
              "imd": "IMD" if results.get("mode") == "Single" else "Worst IMD", "xtalk": "Worst crosstalk", "pop": "Pop, peak",
              "wf": "Wow & flutter, " + str(results.get("how", "")),
              "tvl": tvl_worst_words(results)}[meas]
    floor_rule = meas == "noise" and results.get("grade") == "S/N against the reference"
    if floor_rule:
        metric = "S/N against " + snr_ref_words(float(results.get("snrRef") or 0.0), results.get("ratedDbv"), results.get("rated"))
    # (0.52.0, G3) graded on the figure as measured where the run keeps it; the value given is the rounded one the run
    # stores, unless its rounding puts it on the limit or on the other side of it: then the one graded, so the side shows
    for c, ex in exact_of.items():
        if c in vals and (vals[c] == lim or (vals[c] <= lim) != (ex <= lim)):
            vals[c] = ex
    passes = {c: ((exact_of.get(c, v) >= lim) if floor_rule else (exact_of.get(c, v) <= lim)) for c, v in vals.items()}
    out = {"metric": metric, "limit": lim, "values": vals, "pass": all(passes.values()), "perChannel": passes, "atLeast": floor_rule}
    if unsure:
        out["unsure"] = unsure
    if any(len(x) > 1 or x[0] != vals.get(c) for c, x in shown.items()):
        out["shown"] = shown                          # where a channel's reading isn't its value, bare
    if least:
        out["lowerBound"] = least                     # where a channel's value is only what its reading is at least
    if upper:
        out["upperBound"] = upper                     # where a channel's value is a bound its reading is under ('<')
    # what the figure was made under: the limit's own figure is only comparable with the same band, weighting and
    # averaging, and switching any of them flipped PASS/FAIL with no note
    under = {k: results.get(j) for k, j in (("band", "band"), ("weighting", "weighting"), ("averaging", "averaging"), ("detector", "detector")) if results.get(j) is not None}
    if under:
        out["under"] = under
        if meas in ("thd", "noise", "tvf", "tvl"):
            # the user's curve named where the figure went through it: two figures both "A-weighted" stood 5 dB apart
            wu, wn = under.get("weighting"), results.get("weightingUser") is True
            wt_words = ("through your curve" if wu == "User" or (wn and wu in (None, "None"))
                        else (({"A": "A-weighted", "C": "C-weighted"}.get(wu, f"{wu}-weighted") + (" + your curve" if wn else "")) if wu not in (None, "None") else None))
            bits = [(f"{under['band'][0]:g}–{under['band'][1] / 1000:g}k" if under["band"][1] >= 1000 else f"{under['band'][0]:g}–{under['band'][1]:g} Hz") if isinstance(under.get("band"), (list, tuple)) and len(under["band"]) == 2 else None,
                    wt_words,
                    under.get("detector") if under.get("detector") not in (None, "RMS") else None]
            bits = [b for b in bits if b]
            if bits:
                out["qualifier"] = ", ".join(bits)              # beside the metric, in words: the metric itself stays as it was
    if meas == "imd" and results.get("humInTdn") is not None:
        # a Multitone's IMD is its TD+N, with the device's hum counted or left out as imd.mtHum says: named beside it
        out["qualifier"] = "TD+N, hum " + ("included" if results["humInTdn"] else "left out")
    if meas == "fr":                              # where each channel stays inside the limit, outward from the reference
        gr = results.get("graph") or {}
        series = {"L": gr.get("rel")} if rel_ref else {c: gr.get(c) for c in vals}       # L over R: the device's own curve
        out["within"] = {c: limit_band(sr["f"], sr["gain"], ref_hz, float(lim)) for c, sr in series.items() if sr}
    return out
