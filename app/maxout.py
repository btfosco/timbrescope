"""Maximum output: how much a device puts out before its distortion reaches a figure you name (1 % THD+N, say).

The generator's level is raised a step at a time until the distortion passes the target, then closed in on by halving,
so the device is never driven far past it. What comes out there is the maximum output (volts, and watts into the load
named on the Project page); what went in is the input it takes to get there: the device's sensitivity.

Three ways to run it:

  One frequency     the search at one tone.
  Across frequency  the same search at each frequency of a list: the output a device can give against frequency, its
                    power bandwidth (a regulated sweep: the distortion is held, the level is what is read).
  Burst             after CEA-2006 / CEA-490-A dynamic power: the search with a steady tone, then again with a tone
                    20 dB down and one burst of 20 cycles at full level in the middle of each acquisition (about 210
                    cycles 20 dB down before it at 1 kHz, from silence; the standards repeat 20 cycles in every 500).
                    An amplifier whose supply sags under a steady load gives more for the 20 cycles of a burst (20 ms
                    at 1 kHz); the difference is its dynamic headroom. The burst is found where it came back (a device
                    may delay it), and both searches play the burst's frequency (a whole number of frames a cycle).

The level at the device's input never passes the ceiling: a device that hasn't reached the target by then says so.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from qa403 import signals
from qa403 import sweep as SW
from qa403.acquisitions import acquiring, replaced

from . import engine as E
from . import idle as _idle
from . import lost as LO
from . import words as W
from .settings import CEILING_DBV, WINDOW_KEYS, ceiling, wiring

COARSE_DB = 3.0                # the climb to the target
RESOLUTION_DB = 0.1            # then halving until the two sides are this close
FLOOR_DBV = -80.0              # a search that starts above the target steps down no lower than this
BURST_ON, BURST_PERIOD, BURST_DOWN_DB = 20, 500, 20.0      # CEA-2006: 20 cycles on in 500, 20 dB down between (the app plays one burst an acquisition)
BURST_SKIP = 2                 # cycles left out at each end of the burst when it is read (the edges)
BURST_SEEK_S = 0.1             # the burst is looked for this long after the analyzer's own delay: a device's own delay (DSP, class D)
BURST_STEP_DB = 6.0            # the burst found stands at least this far over the tone before it, else it isn't read (a dash)
# The search also stops when a channel's gain has fallen this far under its largest value at that frequency: compression,
# which catches clipping the metric can't see (a harmonic beyond its reach) and is Audio Precision's alternative
# criterion for maximum output.
CONFIRM_DROP_DB = 0.5           # ... and says so when the output had fallen this much
CONFIRM_HOLD_S = 5.0            # the confirmation pass holds the level found at least this long before reading it again (C6)
CONFIRM_METRIC_DB = 1.0         # ... and the metric held, read again, may stand this far over the target before the level found isn't confirmed
COMPRESS_DB = 1.0
OTHER_FIRST_DB = 1.0       # the other channel this far higher at the top when a limit stopped both: the limit was its
COLLAPSE_DB = E.COLLAPSE_DB     # an output that falls this far while the level rises has collapsed (muting, protection): no crossing
AT_MOST = ("compression", "THD floor")    # a point's `why` that makes its figure an upper bound on the maximum
# what a point's figure is (its `bound`): the maximum ("eq"), an upper bound on it ("le": compression, THD's floor), a
# lower bound ("ge": a limit, the input range or a collapsing output stopped the search), or no figure ("none")
BOUNDS = ("eq", "le", "ge", "none")
UNDER_FLOOR = -300.0
FLOOR_GATE = 10.0               # times THD's floor's power a reading over the target must keep clear of to count where the floor hides the target (_stands_clear)
FLOOR_HID = "THD's floor hid the target"    # a point's `why` where THD's floor lay over the target at the highest level under it
NEAR_FLOOR = "THD near its floor"   # a point's `why` where the level read over the target doesn't stand clear of a floor near the target
NO_SIGNAL = {"reached": False, "dbv": None, "volts": None, "watts": None, "genDbv": None, "gain": None, "why": "no signal", "bound": "none"}           # THD with no harmonic above its floor (-inf as read): under any target, a bound, not an unknown


def reach_hz(g: dict, fs: int) -> float:
    """The highest frequency at which the metric can see a harmonic: THD+N's band top, or 0.45 fs for THD."""
    return E.band_of(g, fs)[1] if g["metric"] == "THD+N" else 0.45 * fs


def blind(f: float, reach: float) -> Optional[str]:
    """None when H2 and H3 are within reach, "odd" when only H3 is out (symmetrical clipping unseen), "all" when H2 is."""
    return "all" if 2 * f > reach else "odd" if 3 * f > reach else None


def _metric(reading, metric: str) -> float:
    return _judge(reading, metric)[0]


def _judge(reading, metric: str) -> Tuple[float, str]:
    """(the metric in dB, what judged it): THD+N, or THD; where THD can't be resolved (NaN or None: the tone within two
    lobes of DC for the FFT size, harmonics_unread) the step is judged by THD+N instead, and says so, rather than reading
    -300 dB and climbing to the top (20 dB past clipping, 'THD 1e-13 %'). THD at -inf is no harmonic standing above its
    floor: a reading under the floor, so under the target as far as the search goes, and judged by THD (judged by THD+N
    it let a noisy device's noise steer a search set to ignore it, and named a cause, 'too close to DC', that wasn't so)."""
    v = reading.thdn_db if metric == "THD+N" else reading.thd_db
    if v is not None and math.isfinite(v):
        return v, metric
    if metric == "THD" and v is not None and v == -math.inf:
        return UNDER_FLOOR, metric
    if metric == "THD" and reading.thdn_db is not None and math.isfinite(reading.thdn_db):
        return reading.thdn_db, "THD+N"
    return -300.0, metric


def _readable(reading, metric: str) -> bool:
    """Whether the metric, or THD+N standing in for THD, read a figure at this step (not a dash). THD under its floor
    (-inf: no harmonic above it) is a reading: a bound."""
    if metric == "THD" and reading.thd_db is not None and reading.thd_db == -math.inf:
        return True
    return any(v is not None and math.isfinite(v) for v in ((reading.thdn_db if metric == "THD+N" else reading.thd_db), reading.thdn_db))


def _step_value(x: dict, key: str, target_db: float) -> Tuple[float, bool]:
    """A step's metric for one channel as the analysis read it (x: the step's channel), and whether it is a bound. THD
    unresolved (harmonicsUnread: the tone too few bins up) is stood in for by THD+N, as the search judged it; THD with no
    harmonic above its floor, or none further above it than the floor itself where the floor lies over the target
    (_under_floor), is under that floor (thdFloor, a bound; -300 dB with none): not unknown, and not a reading either side
    of the target."""
    if key == "thd" and x.get(key) is None and x.get("harmonicsUnread"):
        return (x["thdn"] if x.get("thdn") is not None else -300.0), False
    if key == "thd" and _under_floor(x.get(key), x.get("thdFloor"), target_db):
        return (x["thdFloor"] if x.get("thdFloor") is not None else UNDER_FLOOR), True
    return (x[key] if x.get(key) is not None else -300.0), False


def _thd_floor(st, c: str, fs: int, lo: float, hi: float, win: str, wt: str) -> Optional[float]:
    """THD's floor (dB, the harmonics' floors summed) for input c at a step kept with its recording, read as the sweep
    read the step; None where it can't be had."""
    if st.raw is None:
        return None
    x = st.raw[0] if c == "L" else st.raw[1]
    sp = SW.step_spectrum(x, fs, st.n, st.averages, win)
    return E.M.analyse_tone_spectrum(sp, st.freq_hz, lo, hi, wt, SW.SWEEP_HARMONICS_COUNTED).thd_floor_db


def _under_floor(thd: Optional[float], floor: Optional[float], target_db: float) -> bool:
    """Whether THD as read can't be told from its floor where that floor lies over the target: nothing counted (-inf,
    None), or what was counted no more than the floor (a noise bin standing clear of its own floor by chance read THD
    -57 dB under a -51 dB floor, 'over' a -60 dB target, and stopped the search 21 dB under the device's maximum). Such
    a step is under the target as far as the search goes; the analysis says where that leaves the maximum unknown."""
    if thd is None or not math.isfinite(thd):
        return thd is None or thd == -math.inf
    return floor is not None and floor > target_db and thd <= floor


def _burst_under_floor(thd: Optional[float], floor: Optional[float], target_db: float) -> bool:
    """_under_floor for the burst, whose THD is its harmonics' bins as they are, noise and all (read_burst): with the
    noise its floor says those bins hold taken off, what is left is no more than that floor, and the floor lies over the
    target (nothing read, None, is under it too). Its harmonics can't be told from the noise there: judged by THD as read,
    a burst whose noise fell as the level rose climbed both outputs 12 dB past where the other channel crossed."""
    if floor is None or not floor > target_db:
        return False
    return thd is None or 10 ** (thd / 10) - 10 ** (floor / 10) <= 10 ** (floor / 10)


def _floor_stop(lv: float, first: Tuple[float, float], seen, target_db: float) -> bool:
    """Whether the search climbing to `lv`, a channel's THD there its floor alone and that floor over the target, goes
    no further (gate-b9-n3): where its floor rose back over the target above a level read clear under it (`seen`: the
    levels it was), or where the climb has passed the level the floor would have come under the target by, falling as
    the level rises from the first level it lay over it (`first`: (that level, its floor dB)), and one step more."""
    lv0, fl0 = first
    return any(l0 < lv - 1e-9 for l0 in seen) or lv > lv0 + (fl0 - target_db) + COARSE_DB + 1e-9


def _compressed(st, c: str) -> Optional[float]:
    """How far channel c's gain had fallen at a step (dB) where that marked it compressed, else None. `compressed` is
    kept per channel ({c: dB}); a run kept before that has one figure for the step, the larger drop, applied to both."""
    v = st.get("compressed") if isinstance(st, dict) else getattr(st, "compressed", None)
    if isinstance(v, dict):
        return v.get(c)
    return v or None


def _own_falls(seq: List[dict], gain) -> List[dict]:
    """A run kept before `compressed` was each channel's own holds one figure a step, the larger channel's drop, and read
    as both channels' it charged one channel's fall to the other ('at most 3.14 W, the gain fell 1.3 dB' for a channel
    whose gain read +20.00 dB at every level). Each channel's fall is worked out again from its own gains as kept, in
    the order the levels were played (as acquire did): the steps of `seq` (one search's, in order; dicts with "dbv" and
    "compressed") get {channel: dB} in place of the figure. `gain(step, c)` is the channel's gain there, dB, or None.
    A step where neither channel's own gains show the fall keeps its figure, for both: nothing kept says whose it was.
    Returns the steps it gave {channel: dB} (a run of one figure a step), apart from those the run kept that way."""
    seen: Dict[str, list] = {}
    made = []
    for st in seq:
        drops = {}
        for c in "LR":
            gn = gain(st, c)
            if gn is not None:
                drops[c] = _drop(seen.setdefault(c, []), st["dbv"], gn)
        v = st.get("compressed")
        if v and not isinstance(v, dict):
            own = {c: round(d, 3) for c, d in drops.items() if d >= COMPRESS_DB}
            if own:
                st["compressed"] = own
                made.append(st)
    return made


def _silent(thdn: Dict[str, Optional[float]], heard: Dict[str, list], lv: float) -> set:
    """The channels left out of the search at the level `lv` for having no signal: THD+N (dB, None for nothing read) at
    or over 0 dB, the residual at least the fundamental, where another channel reads a tone (under 0 dB), and no signal
    at any lower level either (`heard`: the levels each channel read a tone at; this level's join it). A channel with a
    signal lower down that loses it higher is a collapse, not silence, and stays in. A dead or unconnected input read
    THD+N +30 dB, over the target at every level, and the search judged by the worse channel came down to the floor."""
    tone = {c for c, v in thdn.items() if v is not None and math.isfinite(v) and v < 0}
    out = {c for c in thdn if tone and c not in tone and not any(l0 < lv - 1e-9 for l0 in heard.get(c, ()))}
    for c in tone:
        heard.setdefault(c, []).append(lv)
    return out


def _clean(st, metric: str, target_db: float) -> bool:
    """Whether every channel with a signal read under the target at a step (as the search judged it)."""
    judged = getattr(st, "judged", None) or {c: _metric(r, metric) for c, r in st.readings.items()}
    return all(v <= target_db for c, v in judged.items() if c not in (getattr(st, "silent", None) or ()))


def _drop(seen: list, lv: float, gain: float) -> float:
    """How far `gain` at the level `lv` lies under the largest gain read at a lower level (0 with none lower); `seen`
    holds (level, gain) as read, and this reading joins it."""
    below = [gn for l0, gn in seen if l0 < lv - 1e-9]
    seen.append((lv, gain))
    return max(0.0, max(below) - gain) if below else 0.0


TIE_DB = 0.05              # the At most and the ceiling this close: both set the top of the search, and both are named


def limit_reason(s: dict) -> Tuple[str, str]:
    """What stops a search below the generator's limit, short and in full: the analyzer's inputs (behind whatever gain
    sits before them), or the bench's own parts where they come first (the load's power rating, a divider's own limit)."""
    lim = E.INPUT_LIMIT_DBV - max(E.ext_db(s))
    part, words = E.parts_limit(s)
    if part is None or part >= lim:
        return "the inputs' limit", ""
    return ("the divider's limit" if "divider" in words else "the load's rating"), words


def top_reason(s: dict) -> Tuple[float, str]:
    """The top of the search, dBV at the device, and which bound set it, in words: the At most typed, the project's
    ceiling, or what the outputs can give (on a tie the harder one is named: the outputs, then the ceiling, the At most
    then named beside it within TIE_DB). The words up to the first comma are the short form (a point's `why`)."""
    g = s["maxout"]
    out, ceil, mine = E.output_limit_dbv(s), ceiling(s), float(g["top"])
    top = min(mine, ceil, out)
    if out <= top + 1e-9:
        pin = (s.get("analyzer") or {}).get("outRange")
        held = ([f"the output range pinned at {float(pin):g} dBV"] if pin not in (None, "Auto") else []) + \
               (["the attenuator after them"] if E.pad_db(s) > 0 else [])
        return top, f"what the outputs can give, {top:.1f} dBV at the device" + (" (" + " and ".join(held) + ")" if held else "")
    if abs(ceil - mine) <= TIE_DB:
        # both at the top: raising one alone goes no further, so the words name the other too
        return top, f"the project's ceiling, {ceil:.1f} dBV, with the At most you set at {mine:.1f} dBV too: raise both to go further"
    if ceil <= top + 1e-9:
        return top, f"the project's ceiling, {ceil:.1f} dBV"
    return top, f"the At most you set, {mine:.1f} dBV"


def read_as(g: dict, fs: int) -> dict:
    """The band, weighting and window a run's search judged its levels by (re-reading it with others may move where the
    metric crosses the target)."""
    lo, hi = E.band_of(g, fs)
    return {"band": [lo, hi], "weighting": g.get("weight", "None") + (" with the user curve" if g.get("weightUser") == "On" else ""),
            "window": g.get("win", "Hann")}


def _read_as_words(ra: dict) -> str:
    w = ra.get("weighting") or "None"
    return (f"the {W.hz(ra['band'][0])} to {W.hz(ra['band'][1])} band, " + ("no weighting" if w == "None" else f"weighting {w}")
            + f", the {ra.get('window')} window")


BURST_MOVE = 0.05              # Burst mode refuses a tone its whole frames a cycle move further than this from the one asked


def burst_unfit(f: float, fs: int) -> Optional[str]:
    """Why Burst mode can't play `f` at the rate fs (None when it can): a whole number of frames a cycle, 8 at least,
    moves it more than BURST_MOVE. The words name the nearest it can play."""
    fb, _ = burst_frequency(f, fs)
    if abs(fb / f - 1) <= BURST_MOVE:
        return None
    near = sorted({fs / max(8, math.floor(fs / f)), fs / max(8, math.ceil(fs / f))})
    names = " and ".join(W.hz(v) for v in near)
    return (f"Burst mode plays a whole number of samples a cycle, 8 at least: at {W.hz(fs)} the nearest to {W.hz(f)} "
            + (f"are {names}. Choose one" if len(near) > 1 else f"is {names}. Choose it")
            + (", or a higher sample rate." if fs < 192000 else "."))


def frequencies(g: dict, fs: int) -> List[float]:
    if g["mode"] == "Burst":
        # the steady search plays the burst's own frequency, so the headroom compares like with like
        why = burst_unfit(float(g["freq"]), fs)
        if why:
            raise E.MeasureError(why)
        return E.distinct_bins([burst_frequency(float(g["freq"]), fs)[0]], fs, int(g["fft"]))
    if g["mode"] != "Across frequency":
        return [float(g["freq"])]
    pts = E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf")
    pts = [f for f in pts if f <= 0.45 * fs]
    if pts and pts[0] <= 1000.0 <= pts[-1] and not any(abs(math.log(f / 1000.0)) < math.log(1.02) for f in pts):
        pts = sorted(pts + [1000.0])                   # the half-power reference: always among the points (800 Hz stood in for it)
    return E.distinct_bins(pts, fs, int(g["fft"]))


def _search(measure, start: float, top: float, target_db: float, progress) -> Tuple[List, Optional[str]]:
    """Raise the level from `start` by COARSE_DB until measure(level) passes target_db, then halve the gap. measure
    returns (step, worst metric dB, why to stop or None). Returns (the steps taken, why it stopped short or None).
    Over the target at the very first level, one step up tells noise from distortion: noise or hum falls as the level
    rises (the level sweep's stop has the same exemption), distortion doesn't. Falling by half the step or more, the
    search climbs on; else the maximum lies below the start and the search comes down to it. (It came down whatever
    the cause before: a low 'Start at' in a device's hum reached -80 dBV and reported 'over the target at every level'.)"""
    steps: List = []

    def probe(lv):
        st, worst, stop = measure(lv)
        if st is not None:
            steps.append(st)
            progress(lv, worst)
        return st, worst, stop
    lo = hi = None
    lv = min(start, top)
    st, worst, stop = probe(lv)
    if st is None or stop:
        return steps, stop
    if worst <= target_db:
        lo = lv
    else:
        hi, prev = lv, worst
        while lv < top - 1e-9:
            lv2 = min(lv + COARSE_DB, top)
            st, w2, stop = probe(lv2)
            if st is None or stop:
                return steps, stop
            if w2 <= target_db:                      # under one step up: the first level was noise; the maximum lies above
                lo, hi, lv = lv2, None, lv2
                break
            if w2 < prev - 0.5 * COARSE_DB:          # still over, but falling with the level: noise, not distortion
                hi, lv, prev = None, lv2, w2
                continue
            hi = lv2 if hi is None else hi           # rising or level while over: distortion, and the maximum is below the start
            break
        if lo is None and hi is None:
            return steps, "ceiling"                  # at the top, still over and still falling: the metric's floor
    if lo is None:                                   # over at the start and rising from there: come down to find it
        lv = min(start, top)
        while lo is None and lv - COARSE_DB >= FLOOR_DBV:
            lv -= COARSE_DB
            st, worst, stop = probe(lv)
            if st is None or stop:
                return steps, stop
            if worst > target_db:
                hi = lv
            else:
                lo = lv
        if lo is None:
            return steps, "floor"
    while hi is None:                                # climb from under
        if lo >= top - 1e-9:
            return steps, "ceiling"
        lv = min(lo + COARSE_DB, top)
        st, worst, stop = probe(lv)
        if st is None or stop:
            return steps, stop
        if worst > target_db:
            hi = lv
        else:
            lo = lv
    while hi - lo > RESOLUTION_DB:
        mid = round((lo + hi) / 2, 3)
        st, worst, stop = probe(mid)
        if st is None or stop:
            return steps, stop
        if worst > target_db:
            hi = mid
        else:
            lo = mid
    return steps, None


def _narrow(measure, levels: List[Tuple[float, bool]], target_db: float, progress) -> Tuple[List, Optional[str]]:
    """One channel crossed the target inside a step the search took judged by the other (the main search halved its way
    down on the worse channel only): halve the gap between the highest level it read under the target, below the lowest
    it read over at, and that level, judged by it alone, until the two are RESOLUTION_DB apart. `levels` holds (dBV,
    over) as that channel read them. Every level played lies between two already played. Returns (the steps, why it
    stopped short or None). R, 1.5 dB less gain than L, crossed between -7.5 and -6 dBV and was read across that 1.5 dB
    step: 0.21 dB over its true maximum."""
    over = [lv for lv, o in levels if o]
    if not over:
        return [], None
    hi = min(over)
    under = [lv for lv, o in levels if not o and lv < hi]
    if not under:
        return [], None
    lo, steps = max(under), []
    while hi - lo > RESOLUTION_DB:
        mid = round((lo + hi) / 2, 3)
        st, worst, stop = measure(mid)
        if st is None or stop:
            return steps, stop
        steps.append(st)
        progress(mid, worst)
        if worst > target_db:
            hi = mid
        else:
            lo = mid
    return steps, None


def burst_frequency(f: float, fs: int) -> Tuple[float, int]:
    """(the burst's frequency, frames per cycle): the nearest to f with a whole number of frames in a cycle, so the
    burst's 20 cycles are read exactly."""
    spc = max(8, int(round(fs / f)))
    return fs / spc, spc


def burst_wave(fs: int, n: int, spc: int, dbv: float) -> Tuple[np.ndarray, int]:
    """(lead-in + n + tail frames of the burst signal with its peak level `dbv` RMS as a sine, the frame within the
    block where the burst starts): the tone 20 dB down throughout, at full level for BURST_ON cycles from a zero
    crossing near the block's middle. Its peak between samples is held to the sine's: the burst's edges ring past it
    (by 0.6 % at 10 kHz, 8 frames a cycle at 48 kHz), and scaled on its samples it was refused at the ceiling."""
    lead = signals.lead_frames(fs)
    t = np.arange(2 * lead + n) - lead
    a = math.sqrt(2) * 10 ** (dbv / 20)
    x = a * 10 ** (-BURST_DOWN_DB / 20) * np.sin(2 * np.pi * t / spc)
    s0 = (n // 2 // spc) * spc
    on = (t >= s0) & (t < s0 + BURST_ON * spc)
    x[on] *= 10 ** (BURST_DOWN_DB / 20)
    x = signals.fade_ends(x, fs)
    tp = signals.played_peak(x)
    return (x * (a / tp) if tp > a else x), s0


def find_burst(x: np.ndarray, s0: int, spc: int, delay: float, fs: int) -> Tuple[int, Optional[float]]:
    """(the frame where the burst starts in the recording `x`, how far it stands over the tone before it, dB; None when
    there was nothing to compare). The burst played from frame s0 of the block comes back the analyzer's own delay
    `delay` later, plus any delay the device has of its own (a DSP or class-D amplifier, a digital stage), which the
    loopback figure can't know. The fundamental's amplitude over one cycle is taken from every frame; the burst starts
    where BURST_ON cycles of it hold the most, looked for from the analyzer's delay to BURST_SEEK_S later (or as far as
    the block allows)."""
    x = np.asarray(x, dtype=float)
    guess = max(0, s0 + int(round(delay)))
    hi = min(guess + int(round(BURST_SEEK_S * fs)), len(x) - BURST_ON * spc)
    if hi < guess:
        return guess, None
    z = x * np.exp(-2j * np.pi * np.arange(len(x)) / spc)
    cs = np.concatenate([[0], np.cumsum(z)])
    env = np.abs(cs[spc:] - cs[:-spc]) * 2 / spc
    lags = np.arange(guess, hi + 1)
    sums = env[lags[:, None] + (np.arange(BURST_ON) * spc)[None, :]].sum(axis=1)
    start = int(lags[int(np.argmax(sums >= sums.max() * (1 - 1e-9)))])     # the first of a tie: the burst starts on a zero crossing
    on = float(np.mean(env[start + BURST_SKIP * spc:start + (BURST_ON - BURST_SKIP) * spc:spc]))
    off = env[max(0, start - 12 * spc):max(0, start - 2 * spc):spc]
    if not len(off) or not float(np.mean(off)) > 0 or not on > 0:
        return start, None
    return start, 20 * math.log10(on / float(np.mean(off)))


def burst_at(x: np.ndarray, s0: int, spc: int, delay: float, fs: int) -> dict:
    """The burst found in the recording and read there (read_burst), with `start` (its frame in the recording) and
    `stepDb` (how far it stood over the tone before it). With no 20 dB step to be seen (under BURST_STEP_DB), nothing is
    read: level, THD and THD+N None, `placed` False."""
    start, step = find_burst(x, s0, spc, delay, fs)
    placed = step is not None and step >= BURST_STEP_DB
    r = read_burst(x, s0, spc, start - s0) if placed else {"level": None, "thd": None, "thdn": None, "thdFloor": None}
    return dict(r, start=start, stepDb=None if step is None else round(step, 2), placed=placed)


def read_burst(x: np.ndarray, s0: int, spc: int, delay: float) -> dict:
    """The burst as it came back: its level (the fundamental's RMS, dBV), THD and THD+N in dB, from the cycles between
    the edges (BURST_SKIP left out each end), which hold a whole number of periods: every harmonic on its own bin. THD is
    the harmonics' bins as they are, noise and all; `thdFloor` (dB, None with no noise to be read) is that noise: for each
    harmonic the bins between it and its neighbours (their median, as a mean), summed, against the fundamental."""
    a = s0 + int(round(delay)) + BURST_SKIP * spc
    cycles = BURST_ON - 2 * BURST_SKIP
    seg = np.asarray(x[a:a + cycles * spc], dtype=float)
    if len(seg) < cycles * spc:
        return {"level": None, "thd": None, "thdn": None, "thdFloor": None}
    X = np.fft.rfft(seg - seg.mean()) / len(seg) * 2
    p = np.abs(X) ** 2 / 2
    p1 = float(p[cycles])
    if p1 <= 0:
        return {"level": None, "thd": None, "thdn": None, "thdFloor": None}
    harm = float(p[2 * cycles::cycles].sum())
    rest = float(p[1:].sum()) - p1
    noise = 0.0
    for k in range(2 * cycles, len(p), cycles):
        between = np.concatenate([p[k - cycles + 1:k], p[k + 1:k + cycles]])
        if len(between):
            noise += float(np.median(between)) / math.log(2)        # one spectrum's bins: their median is ln 2 of their mean
    return {"level": E.num(10 * math.log10(p1), 3), "thd": E.num(10 * math.log10(harm / p1), 2) if harm > 0 else None,
            "thdn": E.num(10 * math.log10(max(rest, 1e-30) / p1), 2),
            "thdFloor": E.num(10 * math.log10(noise / p1), 2) if noise > 0 else None}


def acquire(ctx: E.Ctx) -> E.Raw:
    g, w = ctx.settings["maxout"], wiring(ctx.settings["path"])
    # every trial the searches play (steady and burst, a confirmation, each frequency) is held first by what each input
    # that doesn't play read at the trial before, the bound carried from one to the next (app.idle.Watch): a trial that
    # would pass the line isn't played, and the search stops there for that reason ("unplayed")
    ctx = dataclasses.replace(ctx, qa=_idle.Watch(ctx.qa, w["channels"], sticky=False))
    s, qa = ctx.settings, ctx.qa
    fs, n, chans = qa.sample_rate, int(g["fft"]), w["channels"]
    metric, target_db = g["metric"], 20 * math.log10(float(g["target"]) / 100.0)
    lo, hi = E.band_of(g, fs)
    win, wt = WINDOW_KEYS[g["win"]], E.weighting_of(g, s)
    # the At most typed, the project's ceiling (the search climbs to it with the gain known at each step), and no further
    # than the outputs can give (a pinned range, an attenuator after them): the lowest, and which it was, said if it stops it
    top, top_why = top_reason(s)
    freqs = frequencies(g, fs)
    if not freqs:
        raise E.MeasureError("no frequencies between Start frequency and Stop frequency")
    reach = reach_hz(g, fs)
    blinds = {f: blind(f, reach) for f in freqs}
    skipped = [f for f in freqs if blinds[f] == "all"]
    if skipped and g["mode"] != "Across frequency":
        raise E.MeasureError(f"at {freqs[0]:g} Hz the second harmonic ({2 * freqs[0]:g} Hz) lies beyond the reach of {metric} "
                             f"({reach:g} Hz): distortion there can't be seen. Use 96 or 192 kHz with the 20 Hz – 30 kHz or 20 Hz – 80 kHz band.")
    freqs = [f for f in freqs if blinds[f] != "all"]
    if not freqs:
        raise E.MeasureError(f"no frequency between Start frequency and Stop frequency has its second harmonic within the reach of {metric} ({reach:g} Hz)")
    limit = E.input_limit_dbv(s)
    limit_why, limit_words = limit_reason(s)
    all_steps, groups, gain = [], [], 0.0
    blocks: Dict[float, int] = {}                     # the FFT size each frequency was read with (the time a level plays)
    judged_by_thdn: List[float] = []                  # frequencies where THD couldn't be resolved and THD+N judged
    silent: List[List[str]] = []                      # by frequency: the channels with no signal at any level
    start = float(g["startLevel"])
    confirms: List[dict] = []
    stops: List[dict] = []                            # by frequency: why each channel's search stopped (None: it crossed the target)
    floor_stops: List[dict] = []                      # by frequency: the level (dBV) each channel's search stopped at on its THD floor
    held_past: List[dict] = []                        # by frequency: {channel: [the other channel, the level it crossed at]} for a search held one step past it
    for k, f in enumerate(freqs):
        ctx.check()
        state = {"gain": gain, "gains": {}, "by_thdn": False, "heard": {}, "silent": set(), "blind": {}, "seen": {}, "top": None}
        # the FFT grows with the frequency as the stepped sweeps' adaptive size does: THD needs the tone clear of DC, and
        # so does THD+N, which reads nothing (a dash) with the tone too few bins up for its harmonics to be told apart
        nf = SW.adaptive_n(f, fs, n)
        blocks[f] = nf

        def measure(lv, judge=None, f=f, state=state, k=k, nf=nf):
            """One level: (the step, the metric to judge by, why to stop). `judge` names one channel to judge by (the
            other's search, once the first has crossed); None judges by the worse of the two."""
            if ctx.should_stop():
                raise E.Cancelled("cancelled")
            try:
                res = SW.level_sweep(qa, [lv], f, n=nf, channels=chans, input_range="auto" if g["range"] == "Auto" else int(g["range"]),
                                     gain_guess_db=state["gain"], lo=lo, hi=hi, window_name=win, weighting=wt, keep_raw=True,
                                     stop_level_dbv=limit, stop_level_why=E.limit_words(s)[1], dwell_s=float(g.get("hold", 0) or 0))     # the tone held before it is read (C6)
            except _idle.Held:
                return None, None, "unplayed"      # an input that doesn't play would pass the line (app.idle)
            if not res.steps:
                return None, None, "level"         # the next step would pass what the inputs may take
            st = res.steps[0]
            state["gain"] = max(r.gain_db for r in st.readings.values())
            judged = {c: _judge(r, metric) for c, r in st.readings.items()}
            blind = set()                          # channels whose THD here is its floor alone, that floor over the target
            for c, r in st.readings.items():
                if metric != "THD" or judged[c][1] != "THD":
                    continue
                fl = _thd_floor(st, c, fs, lo, hi, win, wt)
                # THD over the target but no further over its floor than noise can stand: under the floor (_under_floor)
                if _under_floor(r.thd_db, fl, target_db):
                    if judged[c][0] > target_db:
                        judged[c] = (UNDER_FLOOR, "THD")
                    if fl is not None and fl > target_db:
                        blind.add(c)
                        state["blind"].setdefault(c, (lv, fl))
                elif judged[c][0] <= target_db:
                    state["seen"].setdefault(c, []).append(lv)      # read clear under the target: THD seen there
            st.judged = {c: v for c, (v, _) in judged.items()}
            st.blind = sorted(blind)
            # a channel with no signal here and lower down is left out of the search: it can't steer the other's
            mute = _silent({c: r.thdn_db for c, r in st.readings.items()}, state["heard"], lv)
            st.silent = sorted(mute)
            state["silent"] |= mute
            if any(not _readable(r, metric) for c, r in st.readings.items() if c not in mute):
                # neither the metric nor THD+N read anything (a tone too few FFT bins up): the search can't watch the
                # distortion, so it goes no higher (judged at -300 dB it climbed until the gain fell)
                raise E.MeasureError(f"at {f:g} Hz {metric} reads nothing on an FFT of {nf} points (the tone is too low for this FFT size "
                                     "to tell its harmonics apart), so the search can't watch it: a larger FFT per step reads it")
            if any(by != metric for c, (_, by) in judged.items() if c not in mute):
                state["by_thdn"] = True
            # the backstop: a channel whose gain has fallen COMPRESS_DB under its largest reading at a lower level is
            # compressing, so the level counts as over the target whatever the metric read. Only lower levels: a gain
            # that rises with the level (expansion, crossover distortion) read first at the top is not a fall
            drops = {}
            for c, r in st.readings.items():
                if c not in mute:                  # a silent channel's 'gain' is its noise against the level: no gain
                    drops[c] = _drop(state["gains"].setdefault(c, []), lv, r.gain_db)
            # each channel's own: one channel's fall said nothing of the other's (R, 6 dB lower in gain, read 'at most
            # 1.09 W' and L's 1.01 dB fall where it gives 3.69 W)
            st.compressed = {c: round(d, 3) for c, d in drops.items() if d >= COMPRESS_DB}
            on = [judge] if judge in judged else list(judged)
            on = [c for c in on if c not in mute] or on
            worst = max(judged[c][0] for c in on)
            if max((drops.get(c, 0.0) for c in on), default=0.0) >= COMPRESS_DB:
                worst = max(worst, target_db + 1e-6)
            # no further on THD's floor alone (gate-b9-n3): where it lies over the target the search can't see the crossing,
            # and climbing on judged by it drives the device on blind. It climbs while the floor may yet come under the
            # target (a low start: the floor falls as the level rises), as far as the floor at the first such level lay
            # over the target and one step more, never once it has risen back over the target above a level read clear
            # under it; then it stops, and the result says so (FLOOR_HID)
            higher = state["top"] is None or lv > state["top"] + 1e-9           # a climb, not a halving between levels tried
            state["top"] = lv if state["top"] is None else max(state["top"], lv)
            for c in on:
                if higher and c in blind and c not in mute and worst <= target_db and \
                        _floor_stop(lv, state["blind"][c], state["seen"].get(c, ()), target_db):
                    st.floor_stop = True
            # each level tried, as the search goes: the distortion it read against the generator's level
            ctx.point(dict({"trace": f"{f:g} Hz", "x": E.num(lv, 3), "unit": "dBV"},
                           **{c: {"thdn" if metric == "THD+N" else "thd": E.num(judged[c][0], 2) if judged[c][0] > UNDER_FLOOR else None,
                                  "level": E.num(r.fundamental_dbv, 3)}
                              for c, r in st.readings.items()}))
            return st, worst, ("overload" if st.overloaded else "level" if res.stop_reason == "level" else
                               "thd floor" if getattr(st, "floor_stop", False) else None)

        def progress(lv, worst, k=k, f=f):
            ctx.progress(k, len(freqs), f"{f:g} Hz at {lv:+.1f} dBV: {metric} " + (f"{100 * 10 ** (worst / 20):.3g} %" if worst > UNDER_FLOOR else "under its floor"))
        steps, why = _search(measure, start, top, target_db, progress)
        whys: Dict[str, Optional[str]] = {c: why for c in chans}
        # the channels the search stopped on, blind on THD's floor (gate-b9-n3), at the level it stopped at: both outputs
        # play, so the other channel's own search goes no higher (_others)
        held = {c: steps[-1].level_dbv for c in (getattr(steps[-1], "blind", None) or ())} if why == "thd floor" and steps else {}
        past: Dict[str, Tuple[str, float]] = {}
        steps += _others(measure, steps, chans, metric, target_db, top, progress, why, whys, held, past)
        stops.append(_unplayed_named(whys, qa))
        floor_stops.append(held)
        held_past.append({c: [d, round(lv, 3)] for c, (d, lv) in past.items()})
        if g.get("confirm") == "On" and steps:
            # the level found measured once more, held for `hold` (or CONFIRM_HOLD_S) first: a supply that sags or a
            # stage that heats shows less the second time, and the result says by how much (C6)
            under = [st for st in steps if _clean(st, metric, target_db)]
            if under:
                found = max(under, key=lambda st: st.level_dbv)
                ctx.progress(k, len(freqs), f"{f:g} Hz: confirming {found.level_dbv:+.1f} dBV")
                hold0 = g.get("hold", 0)
                g_conf = dict(g, hold=max(float(hold0 or 0), CONFIRM_HOLD_S))
                try:
                    res2 = SW.level_sweep(qa, [found.level_dbv], f, n=nf, channels=chans, input_range="auto" if g["range"] == "Auto" else int(g["range"]),
                                          gain_guess_db=state["gain"], lo=lo, hi=hi, window_name=win, weighting=wt, keep_raw=False,
                                          stop_level_dbv=limit, stop_level_why=E.limit_words(s)[1], dwell_s=float(g_conf["hold"]))
                except _idle.Held:                 # held for an input that doesn't play: not confirmed (app.idle)
                    res2 = SW.SweepResult("level", [])
                if res2.steps:
                    st2 = res2.steps[0]
                    confirms.append({"f": f, "level": found.level_dbv, "holdS": float(g_conf["hold"]),
                                     "first": {c: {"fundamental": r.fundamental_dbv, "metric": _metric(r, metric)} for c, r in found.readings.items()},
                                     "again": {c: {"fundamental": r.fundamental_dbv, "metric": _metric(r, metric)} for c, r in st2.readings.items()}})
        gain = state["gain"]
        if state["by_thdn"]:
            judged_by_thdn.append(f)
        silent.append(sorted(c for c in state["silent"] if not state["heard"].get(c)))     # no signal at any level
        for st in steps:
            all_steps.append(st)
            groups.append(k)
        if steps and g["mode"] == "Across frequency":        # the next frequency starts a little under where this one ended
            under = [st.level_dbv for st in steps if _clean(st, metric, target_db)]
            start = max(FLOOR_DBV, (max(under) if under else min(st.level_dbv for st in steps)) - 2 * COARSE_DB)
        if why == "unplayed" and not steps and not all_steps and getattr(qa, "stop", None):
            # an input that doesn't play held the search's first level here (app.idle)
            raise E.MeasureError(_idle.refusal(f"the search's first level at {f:g} Hz", *qa.stop, quietest="the level before it"))
        if why in ("overload", "level") and not steps:
            raise E.MeasureError("the first level already puts more on the inputs than they may take: start lower")
    if not all_steps:
        raise E.MeasureError("nothing measured")
    raw = E._stepped_raw("maxout", fs, SW.SweepResult("level", all_steps), {
        "mode": g["mode"], "metric": metric, "target": float(g["target"]), "freqs": freqs, "channels": chans, "top": top,
        "asked_hz": float(g["freq"]) if g["mode"] != "Across frequency" else None,
        "limit_why": limit_why, "limit_words": limit_words, "blocks": [blocks.get(f, n) for f in freqs],
        "hold_s": float(g.get("hold", 0) or 0), "confirms": confirms,
        "out_wiring": w["out"], "in_wiring": w["in"], "load_ohms": E.load_ohms(s), "reach_hz": reach,
        "skipped": skipped, "blind_odd": [f for f in freqs if blinds[f] == "odd"], "judged_by_thdn": judged_by_thdn,
        "silent": silent, "stops": stops, "floor_stops": floor_stops, "held_past": held_past, "top_why": top_why, "read_as": read_as(g, fs)})
    for st, grp, src in zip(raw.meta["steps"], groups, all_steps):
        st["grp"] = grp
        if getattr(src, "compressed", None):
            st["compressed"] = src.compressed
    if g["mode"] == "Burst":
        _acquire_burst(ctx, raw, gain, target_db, top, limit)
    return raw


def _unplayed_named(whys: Dict[str, Optional[str]], qa) -> Dict[str, Optional[str]]:
    """A search's stops with "unplayed" (an input that doesn't play held it, app.idle) naming that input and the volts
    it would have taken at full precision (rounded up only when said): "unplayed R 45.2130771", or "unplayed R" where its level couldn't be measured."""
    held = getattr(qa, "stop", None)
    if not held:
        return whys
    c, v = held
    said = f"unplayed {c}" + (f" {repr(float(v))}" if v is not None else "")     # full precision: rounded up when said
    return {k: (said if w == "unplayed" else w) for k, w in whys.items()}


def _crossed_first(steps: List, others: List[str], crossed) -> Optional[Tuple[str, float]]:
    """(channel, level) where the first of `others` crossed the target in `steps`: its lowest level read over it
    (crossed(channel, step)) above a level it read under. An over at the start that fell as the level rose (noise or
    hum) is no crossing. None where none of them has crossed."""
    x = None
    for d in others:
        lvs = [(st.level_dbv, crossed(d, st)) for st in steps if d in st.readings]
        xd = min((lv for lv, o in lvs if o and any(not o2 and l2 < lv for l2, o2 in lvs)), default=None)
        if xd is not None and (x is None or xd < x[1]):
            x = (d, xd)
    return x


def _others(measure, steps: List, chans: str, metric: str, target_db: float, top: float, progress, why: Optional[str],
            whys: Optional[Dict[str, Optional[str]]] = None, held: Optional[Dict[str, float]] = None,
            past: Optional[Dict[str, Tuple[str, float]]] = None) -> List:
    """The search went on judged by the worse channel: once it has crossed the target the other may not have (L clipping
    2.5 dB first left R 'more than 24.9 W: the inputs' limit', true 26.2 W). For each channel that hasn't crossed, and
    wasn't stopped by a limit, search again judged by it alone, from the highest level it read under at. Returns the
    further steps; `whys` gets each such channel's own reason to stop (that search's, or "ceiling" already at the top).

    Both outputs play in each search, so one channel's search goes no higher than the level another channel's search
    stopped at on its THD floor (`held`: {channel: dBV}, the main search's, and each further search's joins it): climbing
    on drove the blind channel 6 dB past its stop, its THD unseen (gate-b10-n1). Held there short of the target, that
    channel's reason is "held".

    Once another channel has crossed the target, a channel whose THD is its floor alone, that floor over the target, goes
    no further than one COARSE_DB step past that crossing (`past`, given {channel: (the other channel, the level it
    crossed at)} for each channel so held, its reason "held"): its own search, judged by that floor, played both outputs
    on 12.5 dB past where the other reached the target with nothing seen (gate-b11-n3). A channel with a harmonic clear
    of its floor there climbs on to its own crossing."""
    more: List = []
    held = {} if held is None else held
    if len(chans) < 2 or why in ("overload", "level", "unplayed", "ceiling", "floor") or not steps:
        return more

    def crossed(c, st):
        if _compressed(st, c) and c in st.readings:
            return True
        r = st.readings.get(c)
        v = (getattr(st, "judged", None) or {}).get(c)            # as the search judged it (a floor taken into account)
        return r is not None and (v if v is not None else _judge(r, metric)[0]) > target_db
    for c in chans:
        if any(crossed(c, st) for st in steps):
            # crossed inside a step the search took judged by the other: closed in on judged by it alone
            got = steps + more
            extra, w = _narrow(lambda lv, c=c: measure(lv, judge=c),
                               [(st.level_dbv, crossed(c, st)) for st in got if c in st.readings], target_db, progress)
            more += extra
            if w and whys is not None:
                whys[c] = w
            continue
        if why == "thd floor" and c in (getattr(steps[-1], "blind", None) or ()):
            continue                                  # stopped on its own floor alone: no further for it either
        if not any(c in st.readings and c not in (getattr(st, "silent", None) or ()) and st.readings[c].thdn_db is not None
                   and math.isfinite(st.readings[c].thdn_db) and st.readings[c].thdn_db < 0 for st in steps):
            continue                                  # no signal at any level: nothing to search for
        under = [st.level_dbv for st in steps if c in st.readings and not crossed(c, st)]
        cap = min((lv for d, lv in held.items() if d != c), default=None)
        top_c = top if cap is None or cap >= top else cap
        if not under or max(under) >= top_c - 1e-9:
            if under and whys is not None:
                whys[c] = "ceiling" if top_c >= top else "held"
            continue
        last: dict = {}

        def run(lv, c=c, last=last):
            """One level of c's own search; the level a held climb stopped at, read last, isn't played again."""
            if last and abs(lv - last["lv"]) < 1e-9:
                return last.pop("got")
            got = measure(lv, judge=c)
            last.clear()
            last.update(lv=lv, got=got)
            return got
        x = _crossed_first(steps + more, [d for d in chans if d != c], crossed)
        extra, w = [], None
        if x is not None and max(under) >= x[1] + COARSE_DB - 1e-9 and \
                c in (getattr(max(steps + more, key=lambda st: st.level_dbv), "blind", None) or ()):
            w = "held"                                # already played that far, its floor alone there: no further
            if past is not None:
                past[c] = x
        elif x is not None and max(under) < x[1] + COARSE_DB - 1e-9 and x[1] + COARSE_DB < top_c - 1e-9:
            # another channel has crossed the target: one step past that crossing and no further where c's THD is its
            # floor alone there (gate-b11-n3); with a harmonic clear of its floor it climbs on to its own crossing
            extra, w = _search(run, max(under), x[1] + COARSE_DB, target_db, progress)
            if w == "ceiling" and extra and c in (getattr(extra[-1], "blind", None) or ()):
                w = "held"
                if past is not None:
                    past[c] = x
            elif w == "ceiling" and extra:
                ext, w = _search(run, extra[-1].level_dbv, top_c, target_db, progress)
                extra += [st for st in ext if all(st is not e for e in extra)]
        else:
            extra, w = _search(run, max(under), top_c, target_db, progress)
        if w == "ceiling" and top_c < top:
            w = "held"
        if w == "thd floor" and extra:
            held[c] = extra[-1].level_dbv
        if whys is not None:
            whys[c] = w
        more += extra
    return more


class _BurstRead:
    """A channel's burst as the search's helpers read a step's reading (_others: its THD+N, for a signal)."""
    def __init__(self, thdn: Optional[float]):
        self.thdn_db = thdn


class _BurstStep:
    """One burst played, as the search's helpers read a step (_search, _others, _crossed_first)."""
    def __init__(self, lv: float, readings: dict, judged: dict, blind: list, silent: list, compressed: dict):
        self.level_dbv, self.readings, self.judged, self.blind, self.silent = lv, readings, judged, blind, silent
        self.compressed, self.floor_stop = compressed, False


def _acquire_burst(ctx: E.Ctx, raw: E.Raw, gain: float, target_db: float, top: float, limit: float) -> None:
    """The same search with the CEA-2006 burst: its recordings go in raw.arrays bL, bR, their levels in meta bursts."""
    s, qa = ctx.settings, ctx.qa
    g = s["maxout"]
    fs, chans = qa.sample_rate, raw.meta["channels"]
    f, spc = burst_frequency(float(g["freq"]), fs)
    n = 1 << int(math.ceil(math.log2(max(16384, 2 * BURST_ON * spc + 4096))))
    delay = SW.LOOPBACK_DELAY_FRAMES.get(fs) or 0.0
    metric = g["metric"]
    bl, br, meta = [], [], []
    gains: Dict[str, list] = {}
    heard: Dict[str, list] = {}
    silent: set = set()
    key = "thdn" if metric == "THD+N" else "thd"
    state = {"blind": {}, "seen": {}, "top": None}

    def measure(lv, judge=None):
        """One burst: (the step, the metric to judge by, why to stop), the step as the steady search's (level_dbv,
        readings, judged, blind, silent, compressed), so the search and the other channel's (_others) are the same."""
        if ctx.should_stop():
            raise E.Cancelled("cancelled")
        if lv + gain > limit + 1e-9:
            return None, None, "level"
        x, s0 = burst_wave(fs, n, spc, lv)
        rng = E.auto_range(qa, lv + gain + 1.0) if g["range"] == "Auto" else int(g["range"])
        while True:
            E._set_range(ctx, rng)
            try:
                # (taken again for a loss as any other: the rest between two bursts, the tone 20 dB down, is in the block)
                with acquiring(f"burst, {LO.tone_words(f, lv)}"):
                    rec = qa.record_waveform(n, left=x if "L" in chans else None, right=x if "R" in chans else None)
            except _idle.Held:
                return None, None, "unplayed"      # an input that doesn't play would pass the line (app.idle)
            if not (rec.overloaded and g["range"] == "Auto" and rng < SW.P.INPUT_RANGES_DBV[-1]):
                break
            replaced(rec)
            rng = SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(rng) + 1]
        # the burst where it came back: the analyzer's delay and the device's own (found, not assumed)
        found = {c: burst_at(rec.left if c == "L" else rec.right, s0, spc, delay, fs) for c in chans}
        reads = {c: {k: v for k, v in found[c].items() if k in ("level", "thd", "thdn")} for c in chans}
        mute = _silent({c: r["thdn"] for c, r in reads.items()}, heard, lv)       # no signal: left out, as in the steady search
        silent.update(mute)
        on = [judge] if judge in reads else list(reads)
        on = [c for c in on if c not in mute] or on
        # THD None in the burst: no harmonic power at all, or nothing read (a segment too short or silent, whose THD+N
        # reads nothing either): under the target, as the analysis reads it. THD whose harmonics can't be told from the
        # noise in their bins, that noise over the target, is under its floor (_burst_under_floor): under the target as
        # far as the search goes, and the channel blind there, as in the steady search. A channel with no 20 dB step to
        # be found in it (its output didn't rise with the burst: squashed far past clipping) is over the target: the
        # search doesn't climb on a burst it couldn't read
        judged, blind = {}, set()
        for c in chans:
            v = reads[c][key]
            if not found[c]["placed"] and c not in mute:
                judged[c] = target_db + 1e-6
            elif key == "thd" and found[c]["placed"] and _burst_under_floor(v, found[c].get("thdFloor"), target_db):
                judged[c] = UNDER_FLOOR
                blind.add(c)
                state["blind"].setdefault(c, (lv, found[c]["thdFloor"]))
            else:
                judged[c] = v if v is not None else -300.0
                if key == "thd" and v is not None and v <= target_db:
                    state["seen"].setdefault(c, []).append(lv)          # read clear under the target: THD seen there
        worst = max(judged[c] for c in on)
        drops = {}                                    # the compression backstop, as in the steady search
        for c, r in reads.items():
            if r["level"] is not None and c not in mute:
                drops[c] = _drop(gains.setdefault(c, []), lv, r["level"] - lv)
        bl.append(rec.left.astype(np.float32))
        br.append(rec.right.astype(np.float32))
        meta.append({"dbv": lv, "s0": s0, "spc": spc, "input_range": qa.input_range, "overloaded": rec.overloaded,
                     "reads": {c: dict(reads[c]) for c in reads},
                     # where each channel's burst was found (frame in the recording) and how far it stood over the tone before it
                     "found": {c: {"start": found[c]["start"], "stepDb": found[c]["stepDb"], "placed": found[c]["placed"]} for c in chans},
                     **({"compressed": {c: round(d, 3) for c, d in drops.items() if d >= COMPRESS_DB}}
                        if any(d >= COMPRESS_DB for d in drops.values()) else {})})
        if max((drops.get(c, 0.0) for c in on), default=0.0) >= COMPRESS_DB:
            worst = max(worst, target_db + 1e-6)
        st = _BurstStep(lv, {c: _BurstRead(reads[c]["thdn"]) for c in chans}, judged, sorted(blind), sorted(mute),
                        meta[-1].get("compressed") or {})
        # no further on THD's floor alone, as in the steady search (gate-b9-n3)
        higher = state["top"] is None or lv > state["top"] + 1e-9
        state["top"] = lv if state["top"] is None else max(state["top"], lv)
        for c in on:
            if higher and c in blind and c not in mute and worst <= target_db and \
                    _floor_stop(lv, state["blind"][c], state["seen"].get(c, ()), target_db):
                st.floor_stop = True
        return st, worst, ("overload" if rec.overloaded else "thd floor" if st.floor_stop else None)

    def progress(lv, worst):
        ctx.progress(1, 2, f"Burst at {lv:+.1f} dBV: {metric} " + (f"{100 * 10 ** (worst / 20):.3g} %" if worst > UNDER_FLOOR else "under its floor"))
    # the steady search ended near the target: the burst starts a little under it
    steady = [st["dbv"] for st in raw.meta["steps"]]
    got, why = _search(measure, max(FLOOR_DBV, max(steady) - 2 * COARSE_DB), top, target_db, progress)
    bstops: Dict[str, Optional[str]] = {c: why for c in chans}
    # the other channel, as in the steady search, with its holds (_others): no higher than where a channel's search
    # stopped on its THD floor, and a channel on its floor alone no further than a step past where the other crossed
    held = {c: got[-1].level_dbv for c in got[-1].blind} if why == "thd floor" and got else {}
    past: Dict[str, Tuple[str, float]] = {}
    _others(measure, got, chans, metric, target_db, top, progress, why, bstops, held, past)
    bstops = _unplayed_named(bstops, qa)
    if not bl and why == "unplayed":
        raw.meta["burst_stops"] = bstops               # held before its first burst: said, with nothing played
    if bl:
        raw.arrays["bL"], raw.arrays["bR"] = np.stack(bl), np.stack(br)
        raw.meta["bursts"] = meta
        raw.meta["burst_hz"] = f
        raw.meta["burst_silent"] = sorted(c for c in silent if not heard.get(c))
        raw.meta["burst_stops"] = bstops
        raw.meta["burst_floor_stops"] = held
        raw.meta["burst_held_past"] = {c: [d, round(lv, 3)] for c, (d, lv) in past.items()}


def _other_first(pt: dict, c: str, levels: List[Tuple[float, Dict[str, float]]], limit_why: str, ext: Tuple[float, float]) -> None:
    """Both channels played and the search stopped on a limit (`why` limit_why, or the input range) with channel c under
    its target: the limit was the other channel's where, at the highest level played, the other stood OTHER_FIRST_DB or
    more higher (at the device for a limit on its output, at the analyzer's input for the input range). Then c's figure
    is only more than its last level, and the words say whose limit it was: 'the inputs' limit' for R alone read as R's
    own inputs reached, 6 dB under it. `levels` is [(generator dBV, {channel: output dBV})]."""
    if not pt or pt.get("reached") or pt.get("bound") != "ge" or pt.get("why") not in (limit_why, "the input range"):
        return
    o = "R" if c == "L" else "L"
    both = [(g, lv) for g, lv in levels if lv.get(c) is not None and lv.get(o) is not None]
    if not both:
        return
    _, lv = max(both, key=lambda x: x[0])
    rng = pt["why"] == "the input range"
    gap = (lv[o] + ext["LR".index(o)] - lv[c] - ext["LR".index(c)]) if rng else lv[o] - lv[c]
    if gap < OTHER_FIRST_DB:
        return
    pt["why"] = f"IN {o} reached its limit first"
    pt["otherFirst"] = o
    pt["whyMore"] = (f"the analyzer's input clipped on IN {o} first, {gap:.1f} dB higher than IN {c}" if rng else
                     f"IN {o} reached {limit_why} first, {gap:.1f} dB higher than IN {c}") + \
        f", so IN {c}'s own maximum is more than the figure given, how much more isn't known"


def _other_fell(seq: List[dict], c: str, made: List[dict], went: Optional[float]) -> Optional[Tuple[str, float, float]]:
    """Where, among one search's steps `seq` (dicts with "dbv" and "compressed" as _own_falls left them), the gain fell for
    the other channel and not for c: (that channel, dBV, dB) at the lowest such level, or None. Only a step _own_falls
    split (`made`: a run kept with one figure a step, whose fall stopped both searches) and only at c's highest level
    played (`went`, dBV): a run kept with each channel's own figure let c's search go on alone past the other's fall, and
    one that did was stopped by something else ('stopped where IN L's gain fell' for an IN R played 12 dB higher)."""
    o = "R" if c == "L" else "L"
    hit = [st for st in seq if any(st is m for m in made) and went is not None and st["dbv"] >= went - 1e-9
           and isinstance(st.get("compressed"), dict) and c not in st["compressed"] and st["compressed"].get(o)]
    if not hit:
        return None
    st = min(hit, key=lambda st: st["dbv"])
    return o, float(st["dbv"]), float(st["compressed"][o])


def _crossing(rows: List[dict], key: str, target_db: float) -> Optional[dict]:
    """Where the metric rises through the target, between the highest level that read under it and the lowest above
    that which read over: {out, gen} in dBV, log-linear between the two. None if it never does. A row marked "bound"
    read under its floor (r[key] the floor): under the target as the search judged it, but where that floor lies over
    the target at the highest level read under it (_hidden) the crossing isn't measured, and {floor: that row, over: the
    lowest level past the last one read clear under the target whose reading stands clear of its floor (_stands_clear),
    or None} is returned instead, whether the levels read over the target lie above that row or below it. A compressed
    level is over the target as the search judged it (the gain's fall), so it is never the highest level under it.

    Where THD's floor lies under the target but near it (_near_floor) the level read over it next above the last one
    under it counts only where it stands clear of that floor (_stands_clear): noise in the harmonics' bins put a THD
    whose truth was 4 dB under the target 1.5 dB over it, and 'reached 90 mW' was given for 250 mW. Where it doesn't,
    {near: the last level read under the target, over: that level} is returned: the crossing lies above, how far isn't known."""
    rows = sorted(rows, key=lambda r: r["gen"])
    under = [r for r in rows if r[key] is not None and (r[key] <= target_db or r.get("bound"))]
    over = [r for r in rows if r[key] is not None and r[key] > target_db and not r.get("bound")]
    seen = [r for r in under if not r.get("compressed")]
    if seen and _hidden(max(seen, key=lambda r: r["gen"]), key, target_db):
        # the floor hides the target at the highest level under it, whatever was read over it above or below: at most the
        # lowest level over the target past the last one read clear under it, where its reading stands clear of its floor
        a = max(seen, key=lambda r: r["gen"])
        clear = [r["gen"] for r in seen if not _hidden(r, key, target_db)]
        sure = [r for r in over if (not clear or r["gen"] > max(clear)) and _stands_clear(r, key, target_db)]
        return {"floor": a, "over": min(sure, key=lambda r: r["gen"]) if sure else None}
    if not under or not over:
        return None
    a = max(under, key=lambda r: r["gen"])
    above = [r for r in over if r["gen"] > a["gen"]]
    if not above:
        return None
    b = min(above, key=lambda r: r["gen"])
    if b["out"] < a["out"] - COLLAPSE_DB:
        return None                                  # the output collapsed (muting, protection): its metric is no distortion
    if _near_floor(b, target_db) and not _stands_clear(b, key, target_db):
        return {"near": a, "over": b}                # over the target by no more than noise near its floor can put it
    t = (target_db - a[key]) / (b[key] - a[key]) if b[key] != a[key] else 0.0
    t = min(1.0, max(0.0, t))
    # never under an output already read under the target: an output that fell a little past the clean level is no
    # lower maximum (the device gave that much cleanly)
    out = max(a["out"] + t * (b["out"] - a["out"]), max(r["out"] for r in under))
    return {"out": out, "gen": a["gen"] + t * (b["gen"] - a["gen"])}


def _hidden(r: dict, key: str, target_db: float) -> bool:
    """Whether a row read under THD's floor where that floor lies over the target: neither side of the target known."""
    return bool(r.get("bound")) and r[key] is not None and r[key] > target_db


def _stands_clear(r: dict, key: str, target_db: float) -> bool:
    """Whether a row read over the target is over it whatever noise its harmonics' bins held: with FLOOR_GATE times its
    THD floor's power (the row's "floor") taken off, it still reads over the target. The noise only adds to THD: read
    0.8 dB over its floor, 'over' a 0.1 % target, a device whose THD was 0.08 % there gave 'at most 159 mW' for 250 mW.
    A row with no floor known (THD+N, a burst) is taken as read."""
    fl = r.get("floor")
    if fl is None:
        return True
    return 10 ** (r[key] / 10) - FLOOR_GATE * 10 ** (fl / 10) > 10 ** (target_db / 10)


def _near_floor(r: dict, target_db: float) -> bool:
    """Whether a row's THD floor (its "floor") lies within FLOOR_GATE of the target in power (10 dB) or over it: noise
    in the harmonics' bins can then put a THD under the target over it. A row with no floor known is taken as read."""
    fl = r.get("floor")
    return fl is not None and FLOOR_GATE * 10 ** (fl / 10) >= 10 ** (target_db / 10)


def _collapse(rows: List[dict], key: str, target_db: float) -> Optional[Tuple[dict, dict]]:
    """The first level (by generator level) whose output fell COLLAPSE_DB or more under the highest output read under the
    target at a lower level (muting, protection, fold-back), with that clean level: (clean, fallen), or None."""
    rows = sorted(rows, key=lambda r: r["gen"])
    for i, b in enumerate(rows):
        clean = [r for r in rows[:i] if r["gen"] < b["gen"] and r[key] is not None and (r[key] <= target_db or r.get("bound"))]
        if clean:
            a = max(clean, key=lambda r: r["out"])
            if b["out"] < a["out"] - COLLAPSE_DB:
                return a, b
    return None


def _point(rows: List[dict], key: str, target_db: float, load: float, top: float, limit_why: str = "the inputs' limit",
           stop: Optional[str] = None, recorded: bool = False, top_why: Optional[str] = None, reread: Optional[str] = None,
           held: Optional[Tuple[str, float]] = None, floor_at: Optional[float] = None, alone: bool = True,
           past: Optional[Tuple[str, float]] = None, other_fell: Optional[Tuple[str, float, float]] = None) -> dict:
    """One channel at one frequency: the maximum output, or how far it got, with its `bound` (BOUNDS). A row with
    "compressed" set is a level where the gain had fallen COMPRESS_DB under its largest: the search stopped there, and the
    maximum is at most that. A row with "overloaded" set is the analyzer's input clipping, not the device: left out. A
    level whose output collapsed is no crossing: the levels from it up are left out. `stop` is why the search stopped
    (as _search gives it; `recorded` false for a run kept before it was recorded: then guessed from the levels),
    `top_why` what set its top, `reread` the band, weighting and window it ran with where the run is read now with others.
    `held` (channel, dBV): another channel's floor stop that held this one's search (its stop "held"); `floor_at` the
    level this channel's own search stopped at on its floor (the run's floor_stops; None in a run kept before), and
    `alone` whether it was played alone: a floor stop is said to have held only where nothing played above it. `past`
    (channel, dBV): with its stop "held", the other channel that had crossed the target and the level it crossed at,
    this one's search held one step past it on its THD floor alone (the run's held_past). `other_fell` (channel, dBV,
    dB): in a run kept before the stop was recorded, the other channel's own gain fall (_own_falls) at that level, where
    that search, judging both by the larger fall, stopped (_other_fell)."""
    went = max((r["gen"] for r in rows), default=None)       # the highest level played, as this channel read it
    clipped = any(r.get("overloaded") for r in rows)
    rows = [r for r in rows if not r.get("overloaded")]
    fell = _collapse(rows, key, target_db)
    if fell is not None:
        rows = [r for r in rows if r["gen"] < fell[1]["gen"]]
    x = _crossing(rows, key, target_db)
    squashed = [r for r in rows if r.get("compressed")]
    if x is not None and "floor" in x and squashed and (x.get("over") is None or
                                                        min(r["gen"] for r in squashed) < x["over"]["gen"]):
        # the floor hid the target, but the gain had fallen: the device was compressing or clipping there, so its maximum
        # is at most that level's output whatever THD did under its floor (a clipping device at 8 kHz, its third harmonic
        # out of THD's reach, gave a dash where the gain's fall bounds it at 248 mW)
        r = min(squashed, key=lambda r: r["gen"])
        v, wt = E.output_power(r["out"], load)
        return {"reached": False, "dbv": E.num(r["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(r["gen"], 3),
                "gain": E.num(r["out"] - r["gen"], 3), "at": None, "compressedDb": E.num(r["compressed"], 2),
                "why": "compression", "bound": "le", "floorDb": E.num(x["floor"][key], 2), "floorGenDbv": E.num(x["floor"]["gen"], 3)}
    if x is not None and "near" in x:
        # read over the target next, but no further over a floor near it than noise can put a THD under it: the maximum
        # is more than the last level read under the target (noise only adds to THD: that reading is true), how much more
        # isn't known
        a, b = x["near"], x["over"]
        v, wt = E.output_power(a["out"], load)
        return {"reached": False, "dbv": E.num(a["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(a["gen"], 3),
                "gain": E.num(a["out"] - a["gen"], 3), "at": None if a.get("bound") else E.num(a[key], 2),
                "why": NEAR_FLOOR, "bound": "ge", "nearDb": E.num(b[key], 2), "nearGenDbv": E.num(b["gen"], 3),
                "floorDb": E.num(b["floor"], 2)}
    if x is not None and "floor" in x:
        # THD under its floor at the highest level read under the target, the floor over the target: whether THD passed
        # the target there or below isn't known, nor is that level's output a lower bound ('more than 196 mW: the inputs'
        # limit' where levels under it had read over the target). A level past the last one read clear under the target
        # whose reading stands clear of its floor over the target bounds it from above (at most that); a reading over the
        # target near its floor doesn't (_stands_clear), and then the last level read clear under the target is a lower
        # bound (more than that), and with none the maximum isn't known at all
        hid = x["floor"]
        if x.get("over") is not None:
            r = x["over"]
            v, wt = E.output_power(r["out"], load)
            return {"reached": False, "dbv": E.num(r["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(r["gen"], 3),
                    "gain": E.num(r["out"] - r["gen"], 3), "at": E.num(r[key], 2), "floorDb": E.num(hid[key], 2),
                    "floorGenDbv": E.num(hid["gen"], 3), "why": "THD floor", "bound": "le"}
        floor = {"floorDb": E.num(hid[key], 2), "floorGenDbv": E.num(hid["gen"], 3), "why": FLOOR_HID}
        if stop == "thd floor" and (alone or (floor_at is not None and went is not None and went <= floor_at + 0.05)):
            # the search stopped climbing on the floor alone (acquire), and nothing played above that level: with two
            # channels played a run kept before the other's search was held to it (gate-b10-n1) may have played higher
            floor["floorStop"] = True
        if stop == "held" and past:
            # held one step past where the other channel crossed the target, its THD its floor alone (acquire, _others)
            floor["heldPast"] = {"channel": past[0], "genDbv": E.num(past[1], 3)}
        clear = [r for r in rows if r[key] is not None and r[key] <= target_db]
        if not clear:
            return dict(NO_SIGNAL, **floor)
        a = max(clear, key=lambda r: r["gen"])
        v, wt = E.output_power(a["out"], load)
        return dict({"reached": False, "dbv": E.num(a["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(a["gen"], 3),
                     "gain": E.num(a["out"] - a["gen"], 3), "at": None if a.get("bound") else E.num(a[key], 2), "bound": "ge"}, **floor)
    if x is None and squashed:
        r = min(squashed, key=lambda r: r["gen"])
        v, wt = E.output_power(r["out"], load)
        return {"reached": False, "dbv": E.num(r["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(r["gen"], 3),
                "gain": E.num(r["out"] - r["gen"], 3), "at": E.num(r[key], 2) if r[key] > -299 and not r.get("bound") else None,
                "compressedDb": E.num(r["compressed"], 2), "why": "compression", "bound": "le"}
    if x is not None:
        v, wt = E.output_power(x["out"], load)
        return {"reached": True, "dbv": E.num(x["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(x["gen"], 3),
                "gain": E.num(x["out"] - x["gen"], 3), "bound": "eq"}
    if fell is not None and not all(r[key] is not None and r[key] > target_db and not r.get("bound") for r in rows):
        # the output collapsed above the last clean level: the maximum is more than that, how much more unknown
        a, b = fell
        v, wt = E.output_power(a["out"], load)
        return {"reached": False, "dbv": E.num(a["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(a["gen"], 3),
                "gain": E.num(a["out"] - a["gen"], 3), "at": None if a.get("bound") else E.num(a[key], 2),
                "why": "the output collapsed", "bound": "ge",
                "collapse": {"genDbv": E.num(b["gen"], 3), "fromDbv": E.num(a["out"], 3), "toDbv": E.num(b["out"], 3)}}
    best = max(rows, key=lambda r: r["gen"]) if rows else None
    if best is None:
        return {"reached": False, "dbv": None, "volts": None, "watts": None, "genDbv": None, "gain": None, "why": "not measured", "bound": "none"}
    v, wt = E.output_power(best["out"], load)
    over = best[key] is not None and best[key] > target_db and not best.get("bound")     # a floor is no reading over it
    more = None                                    # the reason in full, for the checks (`why` is short: a tile's line)
    if over:
        why = "over the target at every level tried"
    elif stop == "overload" or (clipped and not recorded):
        why = "the input range"                    # the analyzer's input clipped at the next level: not the device
    elif not recorded and best["gen"] >= top - 0.05:
        # a run kept before the stop was recorded: what set its top where the settings still give that top (analyse),
        # else only that the search reached its top (it was the At most or the ceiling as often as the outputs)
        why, more = (top_why.split(",")[0], top_why) if top_why else ("the top of the search", None)
    elif not recorded and other_fell:
        # a run kept before: its search stopped where the other channel's gain fell (the step's one compression figure,
        # the larger drop, stopped both), not on a limit ('IN L reached the inputs' limit first' where L stood 8 dB under it)
        why = f"stopped where IN {other_fell[0]}'s gain fell"
        o, me = other_fell[0], "L" if other_fell[0] == "R" else "R"
        more = (f"the search stopped at {other_fell[1]:.1f} dBV in, where IN {o}'s gain fell {other_fell[2]:.1f} dB "
                f"(IN {me}'s had not): in a run saved from before each channel's search went on alone, that stopped both; "
                f"IN {me}'s own maximum is more than the figure given, how much more isn't known")
    elif not recorded:
        why = limit_why                            # a run kept before the stop was recorded: guessed from the levels
    elif stop == "ceiling":
        why, more = (top_why.split(",")[0], top_why) if top_why else ("the top of the search", None)
    elif stop == "level":
        why = limit_why
    elif stop and stop.startswith("unplayed"):
        # an input that doesn't play (0.42.0, app.idle): "unplayed R 45.2130771" (the figure at full precision) or "unplayed R" (its level not measured)
        bits = stop.split()
        c = bits[1] if len(bits) > 1 else "R"
        if len(bits) > 2:
            why = f"IN {c} could exceed {E.INPUT_PEAK_LIMIT_V:g} V peak"
            more = (f"the next level would have put about {_idle.volts(float(bits[2]))} V peak on IN {c}, going by what it read "
                    f"at the level before; the limit is {E.INPUT_PEAK_LIMIT_V:g} V peak")
        else:
            why = f"IN {c} could not be measured"
            more = f"the level at IN {c} could not be measured, so nothing louder was played"
    elif stop == "held" and held:
        # both outputs play: the other channel's search had stopped on its THD floor, and this one went no higher (acquire)
        why = f"held where IN {held[0]}'s search stopped"
        more = (f"the search went no higher than {held[1]:.1f} dBV in, where IN {held[0]}'s search stopped on its THD floor: "
                f"both outputs play, and climbing on would have driven IN {held[0]} on without seeing where its THD passed the target")
    elif stop == "held" and past:
        # held one step past where the other channel crossed, on its THD floor alone (acquire); read now it isn't that
        why = f"held past where IN {past[0]} crossed"
        more = (f"the search went no further than one 3 dB step past {past[1]:.1f} dBV in, where IN {past[0]} reached the "
                "target, as this channel's THD was its floor alone there")
    elif stop is None and reread:
        # the search crossed the target as it read the levels; read now with another band, weighting or window they don't
        why = "not reached as read now"
        more = f"not at the levels tried, read with the band, weighting and window set now; the search ran with {reread}"
    else:
        why = "not reached at the levels tried"
    out = {"reached": False, "dbv": E.num(best["out"], 3), "volts": v, "watts": wt, "genDbv": E.num(best["gen"], 3),
           "gain": E.num(best["out"] - best["gen"], 3), "at": None if best.get("bound") else E.num(best[key], 2),
           "why": why, "bound": "none" if over else "ge"}
    if more:
        out["whyMore"] = more
    return out


def analyse(raw: E.Raw, s: dict) -> dict:
    g, meta, fs = s["maxout"], raw.meta, raw.fs
    steps = E.analyse_steps(raw, dict(g, _userWeighting=s.get("userWeighting")), "tvl")
    played = meta.get("channels") or "LR"
    load = float(meta.get("load_ohms") or 0.0)
    metric, target = meta["metric"], float(meta["target"])      # the search was steered by these: they belong to the run
    target_db = 20 * math.log10(target / 100.0)
    key = "thdn" if metric == "THD+N" else "thd"
    freqs = meta["freqs"]
    limit_why = meta.get("limit_why") or "the inputs' limit"
    stops, top_why = meta.get("stops"), meta.get("top_why")      # why each search stopped, as it stopped (None: a run kept before)
    if top_why is None and meta.get("top") is not None:
        # a run kept before its top's reason was recorded: the settings' reason, where they still give the run's top
        t_now, w_now = top_reason(s)
        top_why = w_now if abs(t_now - float(meta["top"])) <= TIE_DB else None
    ra = meta.get("read_as")
    now = read_as(g, fs)
    reread = _read_as_words(ra) if ra and (ra.get("weighting") != now["weighting"] or ra.get("window") != now["window"] or
                                           any(abs(a - b) > 1e-6 for a, b in zip(ra.get("band") or [], now["band"]))) else None

    def why_of(rec, c, fsk=None, hp=None):
        """How channel c's search stopped (`rec` the run's stops at a frequency, `fsk` its floor_stops there: {channel: dBV},
        `hp` its held_past there: {channel: [the other channel, dBV]})."""
        others = sorted(((lv, d) for d, lv in (fsk or {}).items() if d != c))
        return {"stop": (rec or {}).get(c), "recorded": rec is not None, "top_why": top_why, "reread": reread,
                "held": (others[0][1], others[0][0]) if others else None, "floor_at": (fsk or {}).get(c), "alone": len(played) == 1,
                "past": tuple((hp or {}).get(c)) if (hp or {}).get(c) else None}
    floor_stops = meta.get("floor_stops")                       # a run kept before it was recorded has none
    held_past = meta.get("held_past")                           # nor this
    for st, m in zip(steps, meta["steps"]):
        st["grp"] = m.get("grp", 0)
        if m.get("compressed"):
            st["compressed"] = m["compressed"]

    def _gain(st, c):
        r = st.get(c)
        return None if not r or r.get("level") is None or st.get("dbv") is None else r["level"] - st["dbv"]
    made = []                                   # the steps given each channel's own fall (a run kept with one figure a step)
    for k in range(len(freqs)):
        made += _own_falls([st for st in steps if st["grp"] == k], _gain)
    points = []
    for k, f in enumerate(freqs):
        grp = [st for st in steps if st["grp"] == k]
        row = {"f": E.num(f, 4), "played": E.num(grp[0]["f"], 4) if grp else None, "L": None, "R": None}    # as asked; as played (bin-centred)
        for c in played:
            if c in ((meta.get("silent") or [])[k:k + 1] or [[]])[0]:
                row[c] = dict(NO_SIGNAL)            # no signal at any level: nothing to give, a dash
                continue
            # THD unresolved at a step (harmonicsUnread): its THD+N judged it, as the search was (meta judged_by_thdn
            # says where); THD with no harmonic over its floor: the floor, a bound (_step_value)
            rows = [dict(zip((key, "bound"), _step_value(st[c], key, target_db)), gen=st["dbv"], out=st[c]["level"],
                         compressed=_compressed(st, c), overloaded=bool(st.get("overloaded")),
                         floor=st[c].get("thdFloor") if key == "thd" else None)
                    for st in grp if st[c] is not None and st[c]["level"] is not None]
            row[c] = _point(rows, key, target_db, load, float(meta.get("top", CEILING_DBV)), limit_why,
                            **why_of(stops[k] if stops and k < len(stops) else None, c,
                                     floor_stops[k] if floor_stops and k < len(floor_stops) else None,
                                     held_past[k] if held_past and k < len(held_past) else None),
                            other_fell=_other_fell(grp, c, made, max((r["gen"] for r in rows), default=None))
                            if len(played) == 2 else None)
        if len(played) == 2:
            levels = [(st["dbv"], {c: (st[c] or {}).get("level") for c in played}) for st in grp]
            for c in played:
                _other_first(row[c], c, levels, limit_why, E.ext_db(s))
        points.append(row)
    main = min(range(len(points)), key=lambda i: abs(math.log(points[i]["f"] / float(g["freq"])))) if meta["mode"] != "Across frequency" \
        else min(range(len(points)), key=lambda i: abs(math.log(points[i]["f"] / 1000.0)))
    chans: Dict[str, Optional[dict]] = {}
    rated = E.rated_dbv(s)
    # a rating in watts into another load than the one connected: every comparison with it is of the rating's voltage
    # (50 W into 8 Ω is 20 V), so the words name that voltage and the rating (81 W into 4 Ω is −0.9 dB on the rated 20 V)
    rated_load = E.rated_load(s) if rated is not None and (s.get("session") or {}).get("ratedUnit", "W") in ("W", "mW") else None
    rated_by_volts = bool(rated_load) and abs(rated_load - load) > 1e-6
    rated_v = 10 ** (rated / 20) if rated is not None else None
    rated_ref = f"the rated {W.volts(rated_v)}" if rated_by_volts else None
    for c in "LR":
        if c not in played:
            chans[c] = None
            continue
        ch = dict(points[main][c], hz=points[main]["f"])
        if rated is not None and ch.get("dbv") is not None and ch.get("reached"):
            # above the rated output (or under it): the margin. Only for a maximum found: one only known to be more
            # than a figure (or at most one) has no margin to give
            ch["againstRatedDb"] = E.num(ch["dbv"] - rated, 2)
        if meta["mode"] == "Across frequency":
            # on the frequencies played (bin-centred: 20 Hz plays 17.6 Hz at 96 kHz on a 16k FFT), the reference's named
            got = [((p["played"] or p["f"]), p[c]["dbv"], _status(p[c])) for p in points if p[c] and _status(p[c])]
            ch["refHz"] = points[main]["played"] or points[main]["f"]
            ch["bandwidth"] = _half_power(got, ch["dbv"] if ch["reached"] else None, ch["refHz"])
            # power bandwidth as it is specified: where the maximum output falls to half the rated power (Metzler, AMH)
            ch["ratedBandwidth"] = _half_power(got, rated, ch["refHz"]) if rated is not None else None
            ch["reachedAt"] = sum(1 for _, _, st in got if st == "reached")
        chans[c] = ch
    burst = None
    if "bL" in raw.arrays:
        delay = E.loop_delay(raw) or 0.0
        rows = {c: [] for c in played}
        starts: Dict[int, List[int]] = {}            # by burst: where it was found in each channel's recording
        delays: List[float] = []                     # the device's own delay, frames, wherever a burst was found
        kept = [dict(b) for b in meta["bursts"]]     # a run kept before: each channel's own fall from its own levels
        made_b = _own_falls(kept, lambda b, c: None if ((b.get("reads") or {}).get(c) or {}).get("level") is None
                   else b["reads"][c]["level"] - b["dbv"])
        for i, b in enumerate(kept):
            for c in played:
                r = burst_at(raw.arrays["b" + c][i], b["s0"], b["spc"], delay, fs)
                starts.setdefault(i, []).append(r["start"])
                if r["placed"]:
                    delays.append(r["start"] - b["s0"] - delay)
                if r["level"] is not None:
                    # THD whose harmonics can't be told from the noise in their bins, that noise over the target: the
                    # floor, a bound, as the search judged it (_burst_under_floor); else as read, with its floor
                    fl = r.get("thdFloor") if key == "thd" else None
                    under = key == "thd" and _burst_under_floor(r[key], fl, target_db)
                    rows[c].append({"gen": b["dbv"], "out": r["level"], key: fl if under else r[key] if r[key] is not None else -300.0,
                                    "bound": under, "floor": fl,
                                    "compressed": _compressed(b, c), "overloaded": bool(b.get("overloaded"))})
        b0 = meta["bursts"][0]
        burst = {"hz": E.num(meta.get("burst_hz"), 3), "cyclesOn": BURST_ON, "cyclesPeriod": BURST_PERIOD, "downDb": BURST_DOWN_DB,
                 # what played: one burst an acquisition, after this many cycles 20 dB down (faded in from silence)
                 "cyclesBefore": int((signals.lead_frames(fs) + b0["s0"]) // b0["spc"]),
                 "steps": [{"dbv": b["dbv"], "inputRange": b["input_range"], "overloaded": b["overloaded"]} for b in meta["bursts"]],
                 # how much later than the analyzer's own delay the burst came back: the device's own (DSP, class D), ms
                 "deviceDelayMs": E.num(1000.0 * float(np.median(delays)) / fs, 3) if delays else None}
        last = len(meta["bursts"]) - 1
        s0, spc = meta["bursts"][last]["s0"], meta["bursts"][last]["spc"]
        at = int(round(s0 + delay + float(np.median(delays)))) if delays else min(starts[last])     # where it came back
        a, b_ = max(0, at - 4 * spc), at + (BURST_ON + 4) * spc
        burst["waveform"] = {"dt": 1.0 / fs, "t0": (a - at) / fs,
                             **{c: [E.num(float(v), 5) for v in raw.arrays["b" + c][last][a:b_]] for c in played}}
        for c in played:
            p = dict(NO_SIGNAL) if c in (meta.get("burst_silent") or []) else \
                _point(rows[c], key, target_db, load, float(meta.get("top", CEILING_DBV)), limit_why,
                       **why_of(meta.get("burst_stops"), c, meta.get("burst_floor_stops"), meta.get("burst_held_past")),
                       other_fell=_other_fell(kept, c, made_b, max((r["gen"] for r in rows[c]), default=None))
                       if len(played) == 2 else None)
            if len(played) == 2:
                _other_first(p, c, [(b["dbv"], {d: (b["reads"].get(d) or {}).get("level") for d in played}) for b in meta["bursts"]],
                             limit_why, E.ext_db(s))
            if chans[c]["reached"] and p["reached"]:
                p["headroomDb"] = E.num(p["dbv"] - chans[c]["dbv"], 2)
            if rated is not None and p["reached"]:
                p["headroomRatedDb"] = E.num(p["dbv"] - rated, 2)       # dynamic headroom as the standards set it: against rated
            chans[c]["burst"] = p
    def fmt(ch):
        """A channel's maximum in words: the figure; 'at most' it where the gain's fall stopped the search before the
        target (the figure is a ceiling on it); 'more than' it where a limit stopped the search (the ceiling, the inputs);
        no figure where the device was over the target at every level tried (there is no maximum to give)."""
        if ch is not None and ch.get("why") == "no signal":
            return "no signal"
        if ch is None or ch["dbv"] is None:
            return "—"
        bound = ch.get("bound") or ("eq" if ch["reached"] else "le" if ch.get("why") in AT_MOST else
                                    "none" if str(ch.get("why", "")).startswith("over") else "ge")
        if bound == "none":
            return "over the target at every level"
        v = W.power(ch["watts"]) if load > 0 else W.volts(ch["volts"])
        return {"eq": "", "le": "at most ", "ge": "more than "}[bound] + v
    across = meta["mode"] == "Across frequency"
    # across frequency the figure is the one at 1 kHz: said, so it doesn't read as the whole band's (recipes-5)
    # Burst mode plays the burst's own frequency, a whole number of frames a cycle: named where it isn't the one asked
    asked = meta.get("asked_hz")
    moved = meta["mode"] == "Burst" and asked and abs(points[main]["f"] / float(asked) - 1) > 0.005
    summary = f"Maximum output at {target:g} % {metric}{' at ' + W.hz(points[main]['f']) if across or moved else ''}: " + " / ".join(fmt(chans[c]) for c in played)
    if all(chans[c] and chans[c]["reached"] and chans[c].get("genDbv") is not None for c in played):
        # the input that gives it: a phono stage's overload is quoted so (recipes-8)
        summary += " · input for it " + " / ".join(W.volts(10 ** (chans[c]["genDbv"] / 20)) for c in played)
    fell = [chans[c]["compressedDb"] for c in played if chans[c] and chans[c].get("why") == "compression" and chans[c].get("compressedDb") is not None]
    if fell:
        drops = sorted({W.sig(v) for v in fell}, key=float)
        # "before" the target only where THD was seen under it: under a floor over the target it wasn't
        blind_ = any(chans[c] and chans[c].get("why") == "compression" and chans[c].get("floorDb") is not None for c in played)
        summary += f" (the gain fell {' / '.join(drops)} dB{'' if blind_ else f' before {target:g} %'})"
    if rated is not None and all(chans[c].get("againstRatedDb") is not None and chans[c]["reached"] for c in played):
        margins = " / ".join(W.fixed(chans[c]["againstRatedDb"], 1, signed=True) for c in played)
        summary += f" · {margins} dB against " + (f"{rated_ref} ({E.rated_text(s)})" if rated_by_volts else "rated")
    if burst and all(chans[c]["burst"].get("headroomDb") is not None for c in played):
        summary += " · headroom " + " / ".join(W.fixed(chans[c]["burst"]["headroomDb"], 1, signed=True) for c in played) + " dB"
    if across:
        def band(bw, ref_hz):
            """A power bandwidth in words; an edge at the end of what was measured is 'or lower' / 'or higher'; one
            where a limit or a point only at most a figure ended the walk 'or beyond (unknown)'; one read off such a
            point lies no further out ('or higher' at the low end, 'or lower' at the high)."""
            if not bw:
                return None
            if bw.get("underAtRef"):
                return (f"more than 3 dB under {rated_ref} at {W.hz(ref_hz)} already" if rated_by_volts else
                        f"under half the rated power at {W.hz(ref_hz)} already")
            lo, hi = bw.get("lo"), bw.get("hi")
            if not lo or not hi:
                return None

            def edge(e, out, back):
                return W.hz(e["hz"]) + (" or beyond (unknown)" if e.get("unknown") else f" or {out}" if e.get("beyond") else
                                        f" or {back}" if e.get("atMost") else "")
            return f"{edge(lo, 'lower', 'higher')} to {edge(hi, 'higher', 'lower')}"
        key_bw = "ratedBandwidth" if rated is not None else "bandwidth"
        bands = [band(chans[c].get(key_bw), points[main]["f"]) for c in played]
        if all(bands):
            summary += (" · power bandwidth " + (bands[0] if len(set(bands)) == 1 else " / ".join(bands))
                        + ((f" (−3 dB against {rated_ref})" if rated_by_volts else " (−3 dB against the rated output)") if rated is not None else f" (−3 dB against its maximum at {W.hz(points[main]['f'])})"))
        if meta.get("skipped"):
            summary += f" · left out: {W.where(meta['skipped'], most=8)} (beyond the reach of {metric})"
    checks = []
    for c in played:
        if chans[c].get("why") == "compression" and chans[c].get("floorDb") is not None:
            fl = chans[c]["floorDb"]
            checks.append({"level": "warn", "text": f"IN {c}: at {chans[c]['hz']:g} Hz the gain had fallen {chans[c]['compressedDb']:g} dB under "
                                                    f"its largest value: the device is compressing or clipping, and the search stopped there. "
                                                    f"THD's floor ({W.pct_of_db(fl)}) lay above the {target:g} % target at the highest level "
                                                    f"read under it ({chans[c]['floorGenDbv']:.1f} dBV in) with no harmonic clear of it, so "
                                                    "whether THD passed the target lower down isn't known. Its maximum output is at most the "
                                                    "figure given; a larger FFT lowers the floor."})
        elif chans[c].get("why") == "compression":
            checks.append({"level": "warn", "text": f"IN {c}: at {chans[c]['hz']:g} Hz the gain had fallen {chans[c]['compressedDb']:g} dB under "
                                                    f"its largest value before {metric} reached {target:g} %: the device is compressing or "
                                                    f"clipping where the distortion figure can't see it, and the search stopped there. "
                                                    f"Its maximum output is at most the figure given."})
        elif chans[c].get("why") == "no signal":
            pass                                        # said once below, with every frequency it holds for
        elif chans[c].get("why") == "THD floor":
            fl = chans[c].get("floorDb")
            checks.append({"level": "warn", "text": f"IN {c}: at {chans[c]['hz']:g} Hz THD's floor ({W.pct_of_db(fl)}) lay above the "
                                                    f"{target:g} % target at the highest level with no harmonic clear of it: the "
                                                    "harmonics can't be seen down to the target there, so where THD passed it isn't "
                                                    "known, and the search climbed on judged by that floor, so the device may have been "
                                                    "driven past where it did. Its maximum output is at most the figure given; a larger "
                                                    "FFT lowers the floor."})
        elif chans[c].get("why") == FLOOR_HID:
            fl = chans[c].get("floorDb")
            # how far the levels played went past that level: said, as the device may have passed the target. With two
            # channels played the other's own search may have set those levels, so no judge is named; the sentence on the
            # search stopping there is given where nothing played above where it stopped (floorStop, _point)
            went = max((st["dbv"] for st in steps if st["grp"] == main and st[c] is not None), default=None)
            hp = chans[c].get("heldPast")
            past = (f"The search played on to {went:.1f} dBV in, so the device may have been driven "
                    "past where THD passed the target. ") if went is not None and went > chans[c]["floorGenDbv"] + 0.05 else ""
            checks.append({"level": "warn", "text": f"IN {c}: at {chans[c]['hz']:g} Hz THD's floor ({W.pct_of_db(fl)}) lay above the "
                                                    f"{target:g} % target at the highest level read under it ({chans[c]['floorGenDbv']:.1f} dBV in) "
                                                    "with no harmonic clear of it, so whether THD passed the target there isn't known, "
                                                    "nor is a level read over the target near that floor (noise in the harmonics' bins adds to THD). "
                                                    + past + ("The search stopped climbing there rather than drive the device on without seeing "
                                                       "where THD passed the target. " if chans[c].get("floorStop") else "")
                                                    + (f"Its search went no further than one 3 dB step past where IN {hp['channel']} reached the "
                                                       f"target ({hp['genDbv']:.1f} dBV in), rather than drive the device on judged by that floor alone. "
                                                       if hp else "")
                                                    + ("Its maximum output is more than the figure given, the last level read under the "
                                                       "target, and how much more isn't known" if chans[c].get("dbv") is not None else
                                                       "No level read clear under the target, so its maximum output isn't known")
                                                    + "; a larger FFT lowers the floor, or a higher target stands above it."})
        elif chans[c].get("why") == NEAR_FLOOR:
            checks.append({"level": "warn", "text": f"IN {c}: at {chans[c]['hz']:g} Hz THD read {W.pct_of_db(chans[c]['nearDb'])} at "
                                                    f"{chans[c]['nearGenDbv']:.1f} dBV in, over the {target:g} % target, but its floor there "
                                                    f"({W.pct_of_db(chans[c]['floorDb'])}) lies near the target, and noise in the harmonics' "
                                                    "bins adds to THD by that much and more: where THD passed the target isn't known. Its "
                                                    "maximum output is more than the figure given, the last level read under the target, and "
                                                    "how much more isn't known; a larger FFT lowers the floor."})
        elif chans[c].get("why") == "the output collapsed" and chans[c].get("collapse"):
            cl = chans[c]["collapse"]
            checks.append({"level": "warn", "text": f"IN {c}: above {chans[c]['genDbv']:.1f} dBV in, the output fell from {cl['fromDbv']:.1f} to "
                                                    f"{cl['toDbv']:.1f} dBV (muting, protection or fold-back): the maximum is more than "
                                                    f"{fmt(chans[c])[len('more than '):]}, the last clean output."})
        elif chans[c].get("why") == "the input range":
            checks.append({"level": "warn", "text": f"IN {c}: the analyzer's input clipped above {chans[c]['dbv']:.1f} dBV out: the maximum "
                                                    f"is more than {fmt(chans[c])[len('more than '):]}; a higher input range reads it."})
        elif not chans[c]["reached"]:
            at = chans[c].get("at")
            if chans[c].get("why") == limit_why and meta.get("limit_words"):
                # a part of the bench stopped it: named in full
                checks.append({"level": "warn", "text": f"IN {c} didn't reach {target:g} % {metric}: the search stopped short of "
                                                        f"{meta['limit_words']}" + (f"; {metric} {100 * 10 ** (at / 20):.3g} % at the highest level."
                                                                                   if at is not None else ".")})
                continue
            checks.append({"level": "warn", "text": f"IN {c} didn't reach {target:g} % {metric}: {chans[c].get('whyMore') or chans[c].get('why', '')}"
                                                    + (f" ({metric} {100 * 10 ** (at / 20):.3g} % at the highest level)."
                                                       if at is not None else ".")})
    no_signal = {c: [f for f, sl in zip(freqs, meta.get("silent") or []) if c in sl] for c in played}
    no_signal = {c: v for c, v in no_signal.items() if v}
    for c in played:
        if no_signal.get(c) or c in (meta.get("burst_silent") or []):
            at = (f" at {W.where(no_signal[c], most=8)}" if across and no_signal.get(c) else "") + \
                 (" in the burst" if not no_signal.get(c) else "")
            checks.append({"level": "warn", "text": f"IN {c}: no signal at any level tried{at} (its fundamental stayed under its own "
                                                    "noise): is that channel connected and working?"})
    reach = meta.get("reach_hz")
    if meta.get("skipped"):
        checks.append({"level": "warn", "text": ", ".join(f"{f:g} Hz" for f in meta["skipped"]) + (" was" if len(meta["skipped"]) == 1 else " were")
                                                + f" left out: the second harmonic lies beyond the reach of {metric} ({reach:g} Hz), so "
                                                "distortion there can't be seen. 96 or 192 kHz with the 20 Hz – 30 kHz or 20 Hz – 80 kHz band reaches it."})
    if meta.get("blind_odd"):
        fo = meta["blind_odd"]
        checks.append({"level": "warn", "text": (f"At {fo[0]:g} Hz" if len(fo) == 1 else f"At {len(fo)} frequencies from {min(fo):g} Hz")
                                                + f" the third harmonic lies beyond the reach of {metric} ({reach:g} Hz): symmetrical clipping "
                                                "(push-pull, solid-state) can't be seen there, only the compression backstop catches it."})
    if meta.get("judged_by_thdn"):
        jf = meta["judged_by_thdn"]
        checks.append({"level": "warn", "text": (f"At {jf[0]:g} Hz" if len(jf) == 1 else f"At {len(jf)} frequencies from {min(jf):g} Hz")
                                                + " THD couldn't be resolved (the tone sits too close to DC for the FFT at this rate), so the "
                                                "search was judged by THD+N there."})
    if any(st["overloaded"] for st in steps):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    hold_s = float(meta.get("hold_s") or 0.0)
    confirms = []
    for cf in meta.get("confirms") or []:
        drops = {c: E.num(cf["first"][c]["fundamental"] - cf["again"][c]["fundamental"], 2) for c in cf["again"] if c in cf["first"]}
        confirms.append({"f": E.num(cf["f"], 4), "level": E.num(cf["level"], 2), "holdS": cf["holdS"],
                         "dropDb": drops, "metricAgain": {c: E.num(v["metric"], 2) for c, v in cf["again"].items()}})
        worst_drop = max(drops.values(), default=0.0)
        # what the measurement is about is the distortion at the level found: a clipped tone's fundamental moves far
        # less than its clip level (1 dB of sag moves it about 0.2 dB), so the held metric is judged too
        held = {c: float(v["metric"]) for c, v in cf["again"].items() if v.get("metric") is not None}
        worst_held = max(held.values()) if held else None
        at = f"{cf['holdS']:g} s at {cf['level']:+.1f} dBV ({cf['f']:g} Hz)"
        # the held metric was read as the run was taken, with its band, weighting and window: read now with others, the
        # result no longer finds what the search did, so the words name the reading they judge
        as_run = f" (both read with {reread}, as the search ran)" if reread else ""
        if worst_drop is not None and worst_drop >= CONFIRM_DROP_DB:
            checks.append({"level": "warn", "text": f"Held {at} the output had fallen {worst_drop:.2f} dB: "
                                                    "a supply sagging or a stage heating. The maximum found is a short-term figure; hold longer to rate it."})
        if worst_held is not None and worst_held > target_db + CONFIRM_METRIC_DB:
            checks.append({"level": "warn", "text": f"Held {at} {metric} read {W.pct_of_db(worst_held)} against the {target:g} % found{as_run}: the held "
                                                    "maximum is lower than the " + ("level the search found" if reread else "short-term figure")
                                                    + " (a supply sagging or a stage heating). Raise Dwell time to rate it."})
        elif worst_drop is not None and worst_drop < CONFIRM_DROP_DB:
            checks.append({"level": "ok", "text": f"Confirmed: held {at} the output read within "
                                                  f"{max(abs(v) for v in drops.values()) if drops else 0:.2f} dB of the search's reading"
                                                  + (f" and {metric} {W.pct_of_db(worst_held)}" + (f" (read with {reread}, as the search ran)" if reread else "")
                                                     + "." if worst_held is not None else ".")})
    if hold_s <= 0:
        lead = 2 * signals.lead_frames(fs)
        ns = sorted({int(b) for b in (meta.get("blocks") or [int(g["fft"])])})
        span = f"{(ns[0] + lead) / fs:.2f} s" if len(ns) == 1 else f"{(ns[0] + lead) / fs:.2f} to {(ns[-1] + lead) / fs:.2f} s"
        checks.append({"level": "ok", "text": f"Short-term: each level played about {span}, one block of it read. A supply that "
                                              "sags or an output stage that heats shows less held longer: Dwell time (a setting a script or a sequence's step sets) holds the "
                                              "tone that long first (the FTC rates after five minutes at full power)."})
    else:
        checks.append({"level": "ok", "text": f"Each level was held {hold_s:g} s before it was read."})
    return {"meas": "maxout", "fs": fs, "mode": meta["mode"], "metric": metric, "target": target, "targetDb": E.num(target_db, 3),
            "holdS": hold_s, "shortTerm": hold_s <= 0, "confirms": confirms,
            "judgedByThdn": meta.get("judged_by_thdn") or [], "noSignal": no_signal,
            "channelsPlayed": played, "loadOhms": load or None,
            # the rating's voltage and the load it is into; ratedByVolts where that load isn't the one connected, so the
            # comparisons with it are of voltage and name it
            "ratedVolts": E.num(rated_v, 4) if rated_v is not None else None, "ratedVoltsText": W.volts(rated_v) if rated_v is not None else None,
            "ratedLoad": rated_load or None, "ratedByVolts": rated_by_volts, "freq": points[main]["f"], "askedHz": asked, "points": points, "steps": steps,
            "channels": chans, "burst": burst, "window": g["win"], "band": list(E.band_of(g, fs)), "weighting": g["weight"],
            "summary": summary, "checks": checks}


def _status(pt: dict) -> Optional[str]:
    """What a frequency's point says for the half-power walk, by its bound: "reached" (a maximum: "eq"), "atmost" (at
    most that: the gain's fall or THD's floor stopped the search, "le"), "over" (over the target at every level: below
    any edge, "none"), "limit" (a limit stopped the search short: more than that, unknown beyond, "ge"), None (not
    measured, no signal)."""
    b = pt.get("bound")
    if b is not None:
        if b in ("eq", "le"):
            return ("reached" if b == "eq" else "atmost") if pt.get("dbv") is not None else None
        if b == "ge":
            return "limit"
        return "over" if str(pt.get("why") or "").startswith("over") else None
    if pt.get("reached") or pt.get("why") in AT_MOST:
        return ("reached" if pt.get("reached") else "atmost") if pt.get("dbv") is not None else None
    why = pt.get("why") or ""
    if why.startswith("over"):
        return "over"
    if why.endswith("limit") or why == "the load's rating":
        return "limit"
    return None


def _half_power(got: List[Tuple], ref_dbv: Optional[float], ref_hz: float = 1000.0) -> Optional[dict]:
    """The frequencies between which the maximum output stays within 3 dB (half the power) of its value at the
    reference (1 kHz's own, or the rated output), read outward from 1 kHz: {lo, hi}, each {hz, beyond} or None, and
    `underAtRef` when the output at 1 kHz is already 3 dB under the reference (nothing to read outward from: a flat
    20 dBV maximum against a 26 dBV rating gave lo = hi = 800 Hz before). `got` holds (f, dBV, status) per frequency
    (or (f, dBV): reached): a frequency over the target at every level lies below any edge, so the edge is placed
    between it and its neighbour (`over`); where a limit stopped the search the walk ends there, `beyond` and
    `unknown`. A point only known to be at most a figure ("atmost") is no reference; one 3 dB or more under the
    reference settles the edge, which then lies at most that far out (`atMost`: the true edge is nearer the reference);
    one less far under ends the walk unknown, as a limit does (its true maximum may lie past the 3 dB). The
    interpolation is held to the pair (a slight slope gave 1.5e21 Hz)."""
    if ref_dbv is None or len(got) < 3:
        return None
    pts = [(p[0], p[1], p[2] if len(p) > 2 else "reached") for p in got]
    pts.sort(key=lambda p: p[0])
    f = np.array([p[0] for p in pts])
    y = np.array([p[1] if p[1] is not None else np.nan for p in pts])
    st = [p[2] for p in pts]
    reached = [i for i in range(len(f)) if st[i] == "reached" and np.isfinite(y[i])]
    if not reached:
        return None
    i0 = min(reached, key=lambda i: abs(math.log(f[i] / ref_hz)))
    if y[i0] < ref_dbv - 3.0:
        return {"lo": None, "hi": None, "underAtRef": True, "refDbv": E.num(ref_dbv, 3), "atRefDbv": E.num(float(y[i0]), 3)}

    def walk(step):
        i = i0
        while 0 <= i + step < len(f):
            j = i + step
            if st[j] == "limit" or (st[j] == "atmost" and not (np.isfinite(y[j]) and y[j] <= ref_dbv - 3.0)):
                # the search was stopped there, or the point is only at most a figure not 3 dB under: the edge may lie
                # there or beyond, unknown
                return {"hz": E.num(float(f[i]), 4), "beyond": True, "unknown": True}
            if st[j] == "over":                          # over the target at every level: below the edge, so it lies between
                return {"hz": E.num(float(math.sqrt(f[i] * f[j])), 4), "beyond": False, "over": True}
            if st[j] not in ("reached", "atmost") or not np.isfinite(y[j]):
                i = j
                continue
            if y[j] < ref_dbv - 3.0 or st[j] == "atmost":
                a, b = y[i] - ref_dbv, y[j] - ref_dbv
                t = (-3.0 - a) / (b - a) if b != a else 1.0
                t = min(1.0, max(0.0, t))
                e = {"hz": E.num(float(np.exp(np.log(f[i]) + t * (np.log(f[j]) - np.log(f[i])))), 4), "beyond": False}
                if st[j] == "atmost":
                    e["atMost"] = True                   # the true maximum there is lower still: the edge lies no further out
                return e
            i = j
        return {"hz": E.num(float(f[0] if step < 0 else f[-1]), 4), "beyond": True}
    return {"lo": walk(-1), "hi": walk(+1)}
