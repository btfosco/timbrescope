"""Crosstalk against frequency: each output alone steps through the band, and the other channel's input is read at the
same tone: L→R with only the left playing, then R→L. Capacitance between the channels' wiring and a shared power
supply make it rise with frequency, so one reading at 1 kHz (Level & distortion) doesn't tell the whole story.

The victim channel's input should be driven by nothing (its device input shorted or terminated), with both device
outputs loaded as in use. The victim's reading is its tone's lobe power less the noise beside it (as a harmonic is
read), and a reading not clear of that floor (need) is reported as under it, with a bound given: at the analyzer's own
-130 dB that a loopback was once said to read; the unit tested reads -123 dB flat to 3 kHz and -112 at 20 kHz, coherent leaks
that stand above the noise, so Analyzer baseline keeps the loopback curve and device points are given their margin over it."""
from __future__ import annotations

import functools
import math
from typing import Dict, List, Optional

import numpy as np

from qa403 import measure as M
from qa403 import sweep as SW
from qa403.acquisitions import acquiring, replaced

from . import engine as E
from .settings import wiring

WINDOW = "hann"
SEEN = 7.0                     # the sweep's least gate (a band's power, the floor off, 7 x its floor), and the live graph's check
                               # that the driven input holds its tone; tone by tone the reading's gate is need()
TONE_FALSE = 1e-3              # tone by tone (Crosstalk, CMRR, Level & distortion's crosstalk): noise alone counts a tone in at most
                               # one measurement in a thousand, all its tones together. A fixed 7 x the floor (9 dB) let noise through
                               # once in 1,300 tones at the lowest bins and once in 10,000 above bin 22: 0.3 % of default runs, 0.5 %
                               # at FFT 8192, 6 an octave, 0.7 % at FFT 32768, 6 an octave (3,000 runs each on noise alone)
BOUND_Z = 3.09                 # an uncounted tone's bound: the floor x (1 + need) widened for the floor estimate's own scatter, to
                               # its 99.9 % point (on noise and a leak near the gate the truth stood over it in under 0.02 % of blocks;
                               # without it in up to 9 %)
PRECISE_DB = 17.0              # a counted reading less than this over its floor prints to whole dB: under it the reading's own
                               # 95 % scatter is over +/-1.2 dB (+/-2 dB at 10 dB over)


def _tone(x: np.ndarray, f: float, fs: int):
    """(power, floor power) of the tone at f in x, volts squared: the lobe's power less the noise beside it."""
    sp = M.spectrum(x, fs, WINDOW)
    lobe = M._LOBE[WINDOW]
    k = int(round(f / sp.bin_hz))
    raw = float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
    noise = (2 * lobe + 1) * M._local_noise(sp.pwr, k, lobe) / M._median_factor(sp.averages)
    return max(raw - noise, 0.0), noise


def floor_bins(f: float, fs: int, n: int) -> int:
    """How many bins _tone's floor (measure._local_noise: 16 each side of the lobe) takes at f on an n-point record:
    fewer at the lowest bins, whose low side stops at bin 1 (and at the top, at Nyquist)."""
    lobe, span = M._LOBE[WINDOW], 16
    k, top = int(round(f / (fs / n))), n // 2 + 1
    low = max(0, max(1, k - lobe - 1) - max(1, k - lobe - 1 - span))
    high = max(0, min(top, k + lobe + 2 + span) - min(top, k + lobe + 2))
    return low + high


@functools.lru_cache(maxsize=None)
def _need(noise_bins: int, tests: int) -> float:
    from . import imd                                  # (imported here: imd imports engine, which imports this module)
    lobe = M._LOBE[WINDOW]
    nu = round(M.lobe_dof(WINDOW, 2 * lobe + 1, 1), 6)
    one_sided = sum(M.bin_correlation(WINDOW, d) ** 2 for d in range(0, 9))
    return imd._median_gate(round(TONE_FALSE / max(1, tests), 12), nu, round(max(1.0, noise_bins / one_sided), 4)) - 1.0


def need(f: float, fs: int, n: int, tests: int) -> float:
    """How many times its floor a tone read by _tone (its power, the floor off) must stand to count, with `tests` such
    tones read in the measurement: noise alone then counts one in at most TONE_FALSE of measurements. The floor is the
    median of the bins beside the lobe, whose low tail is what lets noise through (the median of exponential bins,
    imd._median_gate: on Hann noise 1.0 to 1.1 times the rate asked with 32 bins, 0.3 to 0.9 times with 16 to 22, where
    measure.harmonic_gate's lognormal floor let 1.3 to 3.2 times through). For 30 tones (15 each way): 8.3 x (9.7 dB
    with the floor) at 32 bins, 15.6 x (12.2 dB) at bin 3, whose floor has 16."""
    return _need(floor_bins(f, fs, n), max(1, int(tests)))


_tone_need = need                  # (analyse's loops name each reading's gate `need`)


@functools.lru_cache(maxsize=None)
def _allowance(noise_bins: int) -> float:
    s = M.noise_rel_sd(WINDOW, max(1, noise_bins), 1)
    return math.exp(BOUND_Z * math.sqrt(math.log(1.0 + s * s)))


def allowance(f: float, fs: int, n: int) -> float:
    """What an uncounted tone's bound (the floor x (1 + need)) is widened by for the floor's own scatter: the floor is
    the median of the bins beside it, one spectrum's worth, and reads low as often as high (2.5 x, 4 dB, at 32 bins)."""
    return _allowance(floor_bins(f, fs, n))


def places(pv: float, nv: float) -> int:
    """Decimal places a counted reading carries: whole dB under PRECISE_DB over its floor, else 0.1 dB."""
    return 1 if nv > 0 and pv >= nv * 10 ** (PRECISE_DB / 10) else 0


SWEEP_PER_OCTAVE = 6           # the log sweep method reads this many bands to the octave
SWEEP_GATE = (0.010, 0.040)    # and only what arrives from 10 ms before the sweep to 40 ms after it: most noise stays out
SWEEP_GATE_LOW = (0.010, 0.160)  # the bands under SWEEP_LOW_HZ through a gate four times as long: 50 ms resolves 20 Hz, no better
SWEEP_LOW_HZ = 100.0
SWEEP_FALSE = 1e-4             # a band counts where noise alone would pass about this often, for its independent readings
SWEEP_REST_S = 1.0             # silence before each sweep, for an input just driven to settle (see acquire_sweep, settled) ...
SWEEP_REST_CAP_S = 8.0         # ... at least; the unit's own settling on the range where known, up to this


def _both_play(s: dict) -> None:
    """Crosstalk plays each output in turn: refused, before anything plays, where the hookup confirmed names one."""
    if wiring(s["path"])["channels"] != "LR":
        raise E.MeasureError(E.XTALK_ONE_CHANNEL)


def _levels(ctx: E.Ctx):
    """Each direction's level, {L, R}: (drive record, generator level, gain guess). Set at the device's output, each
    output is probed and trimmed alone, as it then plays, so each driven output gets the level set (one generator level
    for both drove a right channel with 6 dB less gain 6 dB under it); both are found before anything is recorded,
    so a level one output can't reach is refused before the other's sweep. Else the generator's level, the same both
    ways."""
    if E.drive_of("xtalk", ctx.settings) is None:
        one = E._drive_and_level(ctx, "xtalk", E.PROBE_HZ, "LR")
        return {"L": one, "R": one}
    out = {c: E._drive_and_level(ctx, "xtalk", E.PROBE_HZ, c, found=False) for c in "LR"}
    E.level_found(ctx)
    return out


def _drive_meta(lv: dict) -> dict:
    """The meta's levels: dbv and drive as L→R's (as runs before each direction had its own read them; drive's gainDb
    and probeOutDbv hold both channels, each read with its own output alone), dbvs and drives per direction."""
    drive = lv["L"][0]
    if drive is not None and lv["R"][0] is not drive:
        drive = dict(drive, gainDb={**lv["L"][0]["gainDb"], **lv["R"][0]["gainDb"]},
                     probeOutDbv={**lv["L"][0].get("probeOutDbv", {}), **lv["R"][0].get("probeOutDbv", {})})
    return {"dbv": lv["L"][1], "drive": drive, "dbvs": {c: lv[c][1] for c in "LR"},
            "drives": {c: lv[c][0] for c in "LR"} if lv["L"][0] is not None else None}


def acquire_sweep(ctx: E.Ctx) -> E.Raw:
    """One log sweep on each output alone, both inputs recorded."""
    s, qa = ctx.settings, ctx.qa
    _both_play(s)
    g, w = s["xtalk"], wiring(s["path"])
    fs, n = qa.sample_rate, int(g["len"])
    f1, f2 = float(g["start"]), min(float(g["stop"]), fs * 0.49)
    if not f1 < f2:
        raise E.MeasureError("Start frequency must be below Stop frequency")
    lv = _levels(ctx)
    # each output's sweep at its own level; the bands are read against L→R's (stim), and R→L's recording, played at its
    # own level, carries the difference itself, so the readings stay against what each output played
    sweeps = {c: E.signals.log_sweep(f1, f2, lv[c][1], fs, n) for c in "LR"}
    if g["range"] == "Auto" and lv["L"][0] is None:
        rng = _probe_range(ctx, lv)                    # at the generator's level the gain isn't known: a short tone finds it
    else:
        rng = E._range_for(qa, g["range"], max(lv[c][1] + lv[c][2] for c in "LR"))
    arrays, over = {"stim": sweeps["L"][1].astype(np.float32)}, False
    while True:
        E._set_range(ctx, rng)
        # where Auto can go a range up, a sweep that clips is played once more on the top range, which reads its level,
        # and both are swept again on the range its level needs; elsewhere (a pinned range, or Auto at the top) a clip whose
        # level can't be read stops the run before anything more plays at it (_stop_past_limit), and the right sweep,
        # the last, is recorded and its clip said in a check: stopping after the first with no word left the second
        # unread, and the analysis failed looking for it
        up = g["range"] == "Auto" and rng < SW.P.INPUT_RANGES_DBV[-1]
        over, again, recs = False, None, []
        for k, drv in enumerate("LR"):
            ctx.check()
            ctx.progress(k, 2, f"{drv} driven: sweeping")
            # The input that listens may have been driven a moment ago (by the sweep before this one, or by whatever ran
            # before this measurement), and a signal's onset through the analyzer's 0.4 Hz input coupling leaves a
            # decaying step that takes seconds to go: on the bench it read as crosstalk of -83 dB at 31 Hz, R to L, where
            # tone by tone reads -123 dB. So each sweep has SWEEP_REST_S of silence played ahead of it, and what is left
            # of the settling is fitted and taken out of the recording before it is read (settled).
            own = E.unit_settle_s(qa)                    # this unit's own settling on the range, where known (E2)
            rest_s = max(SWEEP_REST_S, min(SWEEP_REST_CAP_S, own)) if own is not None else SWEEP_REST_S
            pre = int(math.ceil(rest_s * fs / 2048)) * 2048
            full = sweeps[drv][0]
            x = np.concatenate([np.zeros(pre), full]) if pre else full
            with acquiring(_swept(drv)):
                rec = qa.record_waveform(n + pre, left=x if drv == "L" else None, right=x if drv == "R" else None)
            if pre:
                rec = rec.part(pre)
            recs.append(rec)
            arrays[drv + "L"], arrays[drv + "R"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
            over = over or bool(rec.overloaded)
            # the level set at the generator, through a gain not known beforehand, may pass what the load's rating, a
            # divider or the inputs allow, and a clipped recording reads less than the output was: before anything more
            # plays (the right sweep, or this one again on the top range) a sweep past the limit, or one that clipped
            # where it can't be read again, stops the run (the parts check after the run says so where it was the last)
            if drv == "L" or (rec.overloaded and up):
                _stop_past_limit(s, rec, fs, drv, climb=up)
            if rec.overloaded and up:
                again = drv
                break
        if again is None:
            break
        drv = again
        replaced(*recs)                                  # both are swept again
        ctx.progress(0, 2, f"{drv} driven: clipped, read again on the {SW.P.INPUT_RANGES_DBV[-1]:+d} dBV range")
        with acquiring(_swept(drv)):
            rng = E.reread_on_top(ctx, lambda: qa.record_waveform(n, left=sweeps[drv][0] if drv == "L" else None,
                                                                   right=sweeps[drv][0] if drv == "R" else None),
                                  rng, f"The sweep on the {'left' if drv == 'L' else 'right'} output")
    return E.Raw("xtalk", fs, arrays, {"method": "Sweep", "restS": round(pre / fs, 2), **_drive_meta(lv), "f1": f1, "f2": f2, "input_range": qa.input_range,
                                       "overloaded": over, "load_ohms": E.load_ohms(s), "out_wiring": w["out"],
                                       "in_wiring": w["in"], "channels": "LR"})


def _swept(drv: str) -> str:
    return f"the sweep on the {'left' if drv == 'L' else 'right'} output"


PROBE_FRAMES = 8192             # the tone each output plays alone on the top range before a sweep at the generator's level


def _probe_range(ctx: E.Ctx, lv: dict) -> int:
    """Auto, at the generator's level (the device's gain not known): each output alone plays a short tone at E.PROBE_HZ
    at its sweep's level, read on the top input range, which it doesn't clip. Stopped there, before any sweep plays,
    where the tone put more at the device's output than E.input_limit_dbv; else the range the larger peak needs. The
    range was found by sweeping before, a range at a time up from the generator's level, each full sweep played at a
    level not known while the input clipped (three sweeps at 2.5 W into a load rated for 1 W). A sweep's level away from the tone may be higher:
    one that clips after all is played once more on the top range to read its level (E.reread_on_top), or stopped where
    a part's rating holds the level (_stop_past_limit)."""
    s, qa = ctx.settings, ctx.qa
    E._set_range(ctx, SW.P.INPUT_RANGES_DBV[-1])
    peak = None
    for k, drv in enumerate("LR"):
        ctx.progress(k, 2, f"{drv} driven: a tone at {E.PROBE_HZ:g} Hz for the input range")
        with acquiring(counts=False):
            rec = E._record_tone(ctx, PROBE_FRAMES, E.PROBE_HZ, lv[drv][1], drv, False)
        _stop_past_limit(s, rec, qa.sample_rate, drv, probe=True)
        pk = E._peak_as_sine_dbv(rec)
        peak = pk if peak is None else max(peak, pk)
    return E.auto_range(qa, peak)


def _stop_past_limit(s: dict, rec, fs: int, drv: str, climb: bool = False, probe: bool = False) -> None:
    """Raises where the sweep on output `drv` put more at the device's output than the bench's parts or the analyzer's
    inputs allow (E.input_limit_dbv), or clipped, so that its level isn't known, rather than play another sweep at that
    level (E.stop_past_or_clipped). `climb`: Auto takes a sweep that clipped again on the top range, which reads it
    (E.reread_on_top), except where a part's rating holds the level; `probe`: the recording is _probe_range's tone,
    before any sweep."""
    side = "left" if drv == "L" else "right"
    what = f"The tone at {E.W.hz(E.PROBE_HZ)} on the {side} output" if probe else f"The sweep on the {side} output"
    then = ("sweep either output" if probe else "sweep it again on a higher input range" if rec.overloaded and climb
            else "sweep the right output too" if drv == "L" else "sweep both again on a higher input range")
    E.stop_past_or_clipped(s, rec, fs, what, then, reread=climb)


SETTLING_TAUS = (0.2, 0.35, 0.5, 0.7, 1.0, 1.5, 3.0)          # seconds: the slow decays taken out of a recording by settled()


def settled(y: np.ndarray, fs: int) -> np.ndarray:
    """y less whatever in it is only an input settling: its mean, a drift, and decaying steps with time constants from
    0.2 to 3 s, fitted together by least squares. A stream starting or stopping, a range relay, the signal before:
    each leaves a few millivolts' step at an input, and through the 4.7 uF coupling it dies away over seconds. That is
    30 dB or more above the crosstalk being looked for, and at the bottom of the band it was read as crosstalk on the
    bench however long the sweep waited. A sweep's own content is at 20 Hz and up: the fit takes under a twentieth of a
    steady 31.5 Hz tone with it (0.4 dB), and less the higher the frequency."""
    y = np.asarray(y, dtype=float)
    t = np.arange(len(y)) / fs
    basis = np.stack([np.ones_like(t), t / t[-1]] + [np.exp(-t / tau) for tau in SETTLING_TAUS], axis=1)
    # fitted at the full rate (the normal equations: milliseconds): on every 16th sample with no anti-alias filter the
    # sweep's own content aliased into the slow basis, and floors at 22-50 Hz read -111 to -117 dB where an exact fit
    # reads -140, hiding a leak of -106 to -113 dB
    g = basis.T @ basis
    coef = np.linalg.solve(g + 1e-12 * np.trace(g) / g.shape[0] * np.eye(g.shape[0]), basis.T @ y)
    return y - basis @ coef


def _gated_bands(stim: np.ndarray, y: np.ndarray, fs: int, f1: float, f2: float, floor_windows: int = 0, gate=SWEEP_GATE):
    """(band centres, power per band, independent readings per band, floor per band) of y's response to stim (volts
    squared per volt squared played), from the part of its impulse response inside SWEEP_GATE. The floor is the same
    reading with the gate moved away from the response, to `floor_windows` places across the middle half of the
    record, averaged: the noise the gate lets in, from the same recording."""
    n = len(stim)
    X, Y = np.fft.rfft(stim), np.fft.rfft(settled(y, fs))
    f = np.fft.rfftfreq(n, 1 / fs)
    strong = np.abs(X) > np.abs(X).max() * 1e-3
    h = np.fft.irfft(np.where(strong, Y / np.where(strong, X, 1), 0), n)
    a, b = int(gate[0] * fs), int(gate[1] * fs)
    w = np.zeros(n)
    w[:b] = 1.0
    w[n - a:] = 1.0
    t = max(2, a // 2)
    w[b - t:b] = 0.5 + 0.5 * np.cos(np.pi * (np.arange(t) + 1) / (t + 1))
    w[n - a:n - a + t] = 0.5 - 0.5 * np.cos(np.pi * (np.arange(t) + 1) / (t + 1))
    lo, hi = f1 * 1.05, f2 / 1.05
    edges = lo * 2 ** (np.arange(int(np.log2(hi / lo) * SWEEP_PER_OCTAVE) + 2) / SWEEP_PER_OCTAVE)
    masks = [(e0, e1, (f >= e0) & (f < e1) & strong) for e0, e1 in zip(edges[:-1], edges[1:])]
    masks = [(e0, e1, m) for e0, e1, m in masks if m.sum()]

    def bands(shift):
        P = np.abs(np.fft.rfft(np.roll(h, -shift) * w)) ** 2
        return np.array([float(P[m].mean()) for _, _, m in masks])
    floor = None
    if floor_windows:
        floor = np.mean([bands(n // 4 + k * (n // 2) // floor_windows) for k in range(floor_windows)], axis=0).tolist()
    return ([float(np.sqrt(e0 * e1)) for e0, e1, _ in masks], bands(0).tolist(),
            [max(1.0, (e1 - e0) * sum(gate)) for e0, e1, _ in masks],             # one independent reading per 1/gate Hz
            floor)


FLOOR_WINDOWS = 16
ARRIVAL_CLEAR = 1e3            # the driven input's impulse response peaks this many times its median power or it has no arrival


def _arrival(stim: np.ndarray, y: np.ndarray, fs: int) -> Optional[float]:
    """When y's response to stim peaks, seconds after the sweep (negative: before it, or so late it wrapped round the
    record): None where nothing in it stands clear of the rest (an input that heard no sweep)."""
    n = len(stim)
    X, Y = np.fft.rfft(stim), np.fft.rfft(settled(y, fs))
    strong = np.abs(X) > np.abs(X).max() * 1e-3
    e = np.fft.irfft(np.where(strong, Y / np.where(strong, X, 1), 0), n) ** 2
    k = int(np.argmax(e))
    if not e[k] > ARRIVAL_CLEAR * float(np.median(e)):
        return None
    return (k if k < n // 2 else k - n) / fs


def _in_gate(t: Optional[float], gate) -> bool:
    """Whether a response peaking at t falls where the gate reads it in full: from its start to where its closing taper
    (half its lead, as _gated_bands shapes it) begins. The taper fades the driven input and the leak alike only where
    they have one shape: a capacitive leak (-70 dB at 1 kHz) read 1.5 dB high at 112 Hz 36 ms late, 8.7 dB at 38 ms and
    19 dB at 356 Hz at 39 ms, so a response there is not read (and the words give the gate as ending where this cut is).
    True where there is no arrival to place."""
    return t is None or -gate[0] <= t <= gate[1] - gate[0] / 2


def _sweep_directions(raw: E.Raw) -> Dict[str, tuple]:
    """Per direction, what the stepped analysis reads tone by tone: (f, the driven input's power, the listening
    input's less its floor, the floor, how many times the floor a reading must be to count, the driven input's own
    floor, how many times its floor a band with no neighbour must be to count), each per band, as powers against the
    sweep played. A band holding few independent readings scatters widely, so it must stand further above the floor to
    count: about 1 chance in 10,000 of noise passing, whatever the band. And "arrival": {L, R}, when each driven input's
    response peaked (_arrival), the bands whose gate missed it not heard."""
    fs, meta = raw.fs, raw.meta
    stim = raw.arrays["stim"].astype(float)
    out, arrival = {}, {}
    for drv, vic in (("L", "R"), ("R", "L")):
        # the driven input's floor too: a band whose driven input holds nothing over it (a dead channel, or a device
        # whose response arrives after the gate) has no tone to read the other input against
        f, pd, dof, nd = _gated_bands(stim, raw.arrays[drv + drv].astype(float), fs, meta["f1"], meta["f2"], FLOOR_WINDOWS)
        _, pv, _, nv = _gated_bands(stim, raw.arrays[drv + vic].astype(float), fs, meta["f1"], meta["f2"], FLOOR_WINDOWS)
        # the bands under SWEEP_LOW_HZ through the longer gate: the 50 ms one resolves 20 Hz but no better, and a
        # supply-coupled leak read +2.7/-1.7 dB across 22-63 Hz through it
        fL, pdL, dofL, ndL = _gated_bands(stim, raw.arrays[drv + drv].astype(float), fs, meta["f1"], meta["f2"], FLOOR_WINDOWS, gate=SWEEP_GATE_LOW)
        _, pvL, _, nvL = _gated_bands(stim, raw.arrays[drv + vic].astype(float), fs, meta["f1"], meta["f2"], FLOOR_WINDOWS, gate=SWEEP_GATE_LOW)
        if len(fL) == len(f):
            low = [i for i in range(len(f)) if f[i] < SWEEP_LOW_HZ]
            for i in low:
                pd[i], pv[i], nv[i], dof[i], nd[i] = pdL[i], pvL[i], nvL[i], dofL[i], ndL[i]
        nv = [float(np.mean(nv[max(0, i - 2):i + 3])) for i in range(len(nv))]       # noise is smooth across frequency
        nd = [float(np.mean(nd[max(0, i - 2):i + 3])) for i in range(len(nd))]
        # a device slow enough (a DSP stage, a converter loop) puts its response past the gate: the gate then holds only
        # its edge and the noise, so a band read through a gate that missed the response has no tone in it to read
        # against (its driven floor is taken as unbounded, so it is not heard)
        t = arrival[drv] = _arrival(stim, raw.arrays[drv + drv].astype(float), fs)
        for i in range(len(f)):
            if not _in_gate(t, SWEEP_GATE_LOW if (f[i] < SWEEP_LOW_HZ and len(fL) == len(f)) else SWEEP_GATE):
                nd[i] = math.inf
        # how far over its floor a band must stand to count: the quantile at SWEEP_FALSE of a band's power on noise
        # (chi-squared with two degrees of freedom per independent complex reading) over its floor (the mean of
        # 5 FLOOR_WINDOWS such bands, whose scatter is in), SEEN at least. The old 1 + 10 / d^0.75 was said to give
        # 1 in 10,000 whatever the band; its tail ran from 6e-6 at the bottom to 1e-14 above 3 kHz, and the
        # Wilson-Hilferty quantile at d degrees of freedom asked 12.1 dB of a one-reading band where 9.6 is the tail
        gate = lambda false, d: max(SEEN, M.ratio_gate(false, 2.0 * max(1, int(round(d))), round(1.0 / math.sqrt(5.0 * FLOOR_WINDOWS * max(1, int(round(d)))), 6)))
        need = [gate(SWEEP_FALSE, d) for d in dof]
        # a band with no neighbour to stand clear with it (a span of one band) meets alone the rate the neighbour rule
        # gives two together: SWEEP_FALSE squared
        need_lone = [gate(SWEEP_FALSE ** 2, d) for d in dof]
        out[drv + vic] = (f, pd, [max(p - q, 0.0) for p, q in zip(pv, nv)], nv, need, nd, need_lone)
    out["arrival"] = arrival                           # {L, R}: when each driven input's response peaked, seconds (or None)
    return out


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    _both_play(s)
    g, w = s["xtalk"], wiring(s["path"])
    if g.get("method") == "Sweep":
        return acquire_sweep(ctx)
    fs, n = qa.sample_rate, int(g["fft"])
    pts = E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between Start frequency and Stop frequency")
    # a tone whose lobe meets a mains multiple's would read the device's own hum as leak: moved to the nearest bin clear
    # of every multiple (MAINS_CLEAR_BINS), or left out where no bin between its neighbours is
    pts, moved, dropped = E.off_mains(pts, fs, n, float(s["noise"]["mains"]), float(g["start"]), float(g["stop"]))
    if not pts:
        raise E.MeasureError(f"Every tone between Start frequency and Stop frequency lies within {E.MAINS_CLEAR_BINS} bins of a multiple of the mains at this "
                             "FFT size, where the device's own hum would read as leak: choose a larger FFT.")
    lv = _levels(ctx)
    drive = lv["L"][0]
    rng = "auto" if g["range"] == "Auto" else int(g["range"])
    arrays, meta_steps = {}, {}
    retaken, retaken_by, missing = [], [], []

    def feed(st, drv):
        # the point as it is measured: the other input's tone against the driven one's, or the floor it is under
        x = {"L": st.raw[0].astype(float), "R": st.raw[1].astype(float)}
        other = "R" if drv == "L" else "L"
        pd, nd = _tone(x[drv] - x[drv].mean(), st.freq_hz, fs)
        pv, nv = _tone(x[other] - x[other].mean(), st.freq_hz, fs)
        if pd > SEEN * nd:                             # the driven input holds the tone (as analyse asks): else no point
            ctx.point({"trace": f"{drv}→{other}", "x": E.num(st.freq_hz, 4), "unit": "Hz",
                       drv: {"xtalk": E.num(M.db_power(max(pv, nv) / pd), 2), "level": E.num(M.db_power(pd), 3)}})
    for k, drv in enumerate("LR"):
        res = SW.frequency_sweep(qa, pts, lv[drv][1], n=n, channels=drv, input_range=rng, gain_guess_db=lv[drv][2], dwell_s=float(g["dwell"]),
                                 keep_raw=True, should_stop=ctx.should_stop, stop_level_dbv=E.input_limit_dbv(s), stop_level_why=E.limit_words(s)[1],
                                 on_step=lambda st, drv=drv: feed(st, drv),
                                 progress=lambda i, m, v, k=k, drv=drv: ctx.progress(i + k * m, 2 * m, f"{drv} driven: {v:g} Hz"),
                                 prove=E.prove_of(s, E.PROBE_HZ if drive is not None else None))    # the driven input proves the tone
        if res.stopped:
            raise E.Cancelled(res.stopped) if res.stopped.startswith("cancelled") else E.MeasureError(res.stopped)
        if not res.steps:
            raise E.MeasureError(E.W.minus(f"Every tone on the {'left' if drv == 'L' else 'right'} output was left out: none held the tone asked for, "
                                            f"even taken again (the first: {res.missing[0]['why'] if res.missing else 'nothing measured'})."))
        retaken += res.retaken
        retaken_by += [drv] * len(res.retaken)          # the output driven: L→R or R→L, as the words say it
        missing += [dict(m, driven=drv, why=E.W.minus(m["why"])) for m in res.missing]
        arrays[drv + "L"] = np.stack([st.raw[0].astype(np.float32) for st in res.steps])
        arrays[drv + "R"] = np.stack([st.raw[1].astype(np.float32) for st in res.steps])
        meta_steps[drv] = [{"f": st.freq_hz, "input_range": st.input_range, "overloaded": st.overloaded} for st in res.steps]
    return E.Raw("xtalk", fs, arrays, {**_drive_meta(lv), "steps": meta_steps, "load_ohms": E.load_ohms(s),
                                       "out_wiring": w["out"], "in_wiring": w["in"], "channels": "LR", "moved": moved, "dropped": dropped,
                                       "mains": float(s["noise"]["mains"]),
                                       "retaken": retaken, "retakenDriven": retaken_by, "missing": missing})


def _up(v: float) -> str:
    """A '<' bound in whole dB, rounded up (outward): -129.7 is '< -129', never the tighter -130."""
    t = f"{math.ceil(v - 1e-9):.0f}"
    return "0" if t == "-0" else t


def none_clear_words(w: dict) -> str:
    """The words beside a worst given as a bound because no one reading stands clear of the rest (noneClear): near the
    floor, each reading scatters about +/-2 dB; higher, by the worst reading's own spread."""
    k = w.get("counted") or 1
    most = f"the largest of {k} readings, each" if k > 1 else "one reading,"
    if w.get("nearFloor") or w.get("spread") is None:
        return f"near the floor: {most} within about ±2 dB"
    return f"no one tone stands clear: {most} within about ±{w['spread']:.1f} dB"


def analyse(raw: E.Raw, s: dict) -> dict:
    fs, meta = raw.fs, raw.meta
    out: Dict[str, dict] = {}
    swept = _sweep_directions(raw) if meta.get("method") == "Sweep" else None
    # the stimulus kept's power (L→R's sweep): the bands are against it, and R→L's, played at its own level (dbvs), carry
    # the difference in their recording, so both read against what their output played
    played = 10 ** (meta["dbv"] / 10) if swept else 1.0
    mains = float(meta.get("mains") or s["noise"]["mains"])
    other: Dict[str, dict] = {}                        # stepped: where the listening input hums at the other nominal's multiples
    for drv, vic in (("L", "R"), ("R", "L")):
        f, db, floor, levels, dps = [], [], [], [], []
        if swept:
            readings = [(fc, pd * played, pv * played, nv * played, need, nd * played, lone)
                        for fc, pd, pv, nv, need, nd, lone in zip(*swept[drv + vic])]
            widen = [1.0] * len(readings)
        else:
            readings, widen = [], []
            # the gate for every tone read, both ways (need): noise alone counts one in at most TONE_FALSE of runs
            tests = sum(len(meta["steps"][c]) for c in "LR")
            m = raw.arrays[drv + vic].shape[1]
            for i, st in enumerate(meta["steps"][drv]):
                pd, nd = _tone(raw.arrays[drv + drv][i].astype(float), st["f"], fs)
                pv, nv = _tone(raw.arrays[drv + vic][i].astype(float), st["f"], fs)
                g = _tone_need(st["f"], fs, m, tests)
                readings.append((st["f"], pd, pv, nv, g, nd, g))
                widen.append(allowance(st["f"], fs, m))
            # what the listening input holds at each tone in every other step (a hum line's skirt): a reading that
            # doesn't stand need x over it is the device's own hum as much as leak, and is given as a bound
            spectra = E.step_spectra(raw.arrays[drv + vic], fs, WINDOW)
            steady = E.steady_lobes(spectra, [st["f"] for st in meta["steps"][drv]], fs, M._LOBE[WINDOW])
            # and what the mains' own lines put in each tone's lobe through the window's skirt, read from the lines
            # themselves: a run of fewer steps than the steady test needs still tells the hum from leak
            skirt = E.hum_skirts(spectra, [st["f"] for st in meta["steps"][drv]], fs, mains, WINDOW)
            # the input humming at the other nominal's multiples (Mains set to 60 on a 50 Hz device): the tones beside
            # those lines read that hum, and are given as bounds whatever they read
            found = E.other_mains(spectra, fs, mains, WINDOW)
            if found:
                other[drv + vic] = found
        # the driven input must hold the tone (or the sweep's response) clear of its own floor by the same gate: where it
        # doesn't (a channel that gives nothing, or a response that arrived after the sweep's gate) the other input's
        # reading against it is noise over noise, and nothing is said there, neither a figure nor a bound
        heard = [pd > 0 and pd > need * nd for fc, pd, pv, nv, need, nd, _ in readings]
        own = [h and pv > need * nv for h, (fc, pd, pv, nv, need, nd, _) in zip(heard, readings)]
        clear = list(own)
        if swept and len(readings) > 1:
            # Crosstalk is smooth from one band to the next (a stray capacitance, a shared ground), and noise isn't: a
            # band of the sweep counts only if a neighbour stands clear too. On the bench a lone band near the mains
            # frequency now and then stood 11 dB over its floor and became the "worst" figure, 26 dB over what tone by
            # tone reads there.
            clear = [ok and ((i > 0 and own[i - 1]) or (i + 1 < len(own) and own[i + 1])) for i, ok in enumerate(own)]
        elif swept:
            # one band alone (a span under about a third of an octave) has no neighbour: it meets alone the rate the
            # rule gives two bands together
            clear = [h and pv > lone * nv for h, (fc, pd, pv, nv, need, nd, lone) in zip(heard, readings)]
        # stepped: a tone whose reading the input's steady hum beside it accounts for counts no more (a bound, at least
        # its reading: the hum is in it, so the leak is no more than it)
        hummed = set() if swept else {i for i, (fc, pd, pv, nv, need, nd, _) in enumerate(readings)
                                      if clear[i] and (E.on_steady(pv, nv, steady[i], need) or skirt[i] * need > pv)}
        off = set() if swept else {i for i in E.other_mains_hits(other.get(drv + vic), [r[0] for r in readings], fs) if heard[i]}
        clear = [ok and i not in hummed and i not in off for i, ok in enumerate(clear)]
        bound = []                                     # what an uncounted reading is under: the floor with the threshold on it
        unheard, lone_f = [], []
        for i, ((fc, pd, pv, nv, need, nd, _), hd, mine, seen) in enumerate(zip(readings, heard, own, clear)):
            f.append(E.num(fc, 4))
            if not hd:
                unheard.append(E.num(fc, 4))
            if mine and not seen and i not in hummed and i not in off:
                lone_f.append(E.num(fc, 4))            # clear of its floor, but no neighbour was
            db.append(E.num(M.db_power(pv / pd), 2) if seen else None)
            # the places it is printed to: tone by tone, whole dB where it stands under PRECISE_DB over its floor
            dps.append((1 if swept else places(pv, nv)) if seen else None)
            floor.append(E.num(M.db_power(nv / pd), 1) if hd and nv > 0 else None)
            # a leak counts only `need` times the floor over it (its power, the floor off), so one that doesn't count can
            # still be floor x (1 + need): the floor alone understated the bound by 5-6 dB (10.8 in the sweep's low bands).
            # A band that stood clear of its floor but was dropped for want of a neighbour may hold more than that: its
            # own reading with the noise's most at that rate added in amplitude, so a bound is never under the reading
            # it bounds. Tone by tone the floor is the median of 32 bins of one spectrum, which reads low as often as
            # high: widened for that (allowance), the truth stood over it in up to 9 % of tones near the gate
            top = nv * (1.0 + need) * widen[i]
            if mine and not seen:
                top = max(top, (math.sqrt(pv) + math.sqrt(need * nv)) ** 2)
            if i in hummed or i in off:
                top = max(top, pv)
            bound.append(E.num(M.db_power(top / pd), 1) if hd and nv > 0 else None)
            levels.append(E.num(M.db_power(pd), 3) if pd > 0 else None)
        vals = [v for v in db if v is not None]
        unc = [b for v, b in zip(db, bound) if v is None and b is not None]          # bounds where nothing counted

        def at(hz):
            """Read between the tones either side (log frequency), or the bound there if either is under it."""
            if not f or hz < f[0] / 1.05 or hz > f[-1] * 1.05:
                return None
            j = int(np.searchsorted(f, hz))
            pair = [i for i in (j - 1, j) if 0 <= i < len(f)]
            if len(pair) == 2 and any(f[pair[0]] < x < f[pair[1]] for x in meta.get("dropped") or []):
                return None                            # a tone asked for between them was left out (off the mains): not read
            if any(f[i] in unheard for i in pair):
                return None                            # a tone beside the mark whose driven input held nothing: not read
            if any(db[i] is None for i in pair):
                # the uncounted tone's bound, and the counted one's reading (not its bound, which sits far under it): the
                # crosstalk between them is no more than the larger
                fl = [bound[i] if db[i] is None else db[i] for i in pair if (bound[i] if db[i] is None else db[i]) is not None]
                # mixed: one of the two counted, so the bound may be that tone's reading, well over the noise: the words
                # beside it say a tone beside the mark is under the noise, not that the leak at the mark is
                # hum: a tone beside the mark is a bound because the input's hum was in its reading, not because nothing
                # came through there
                return {"hz": hz, "db": None, "floor": max(fl) if fl else None, "bound": True,
                        "mixed": any(db[i] is not None for i in pair),
                        "hum": any(db[i] is None and (i in hummed or i in off) for i in pair)}
            return {"hz": hz, "db": E.num(E._interp(f, [v if v is not None else -999 for v in db], hz), 2), "floor": None,
                    "dp": min(dps[i] for i in pair)}      # printed no finer than the coarser of its two tones
        # the worst: the worse of the worst counted reading and the highest uncounted bound, and which it is
        wi = int(np.argmax([v if v is not None else -999 for v in db])) if vals else None
        bi = int(np.argmax([b if (v is None and b is not None) else -999 for v, b in zip(db, bound)])) if unc else None
        near = None                                    # tone by tone: the counted readings' 99.9 % upper edge, where no one stands clear
        least = None                                   # what the worst is at least: the highest counted reading's lower edge
        spread = None                                  # the worst reading's own 95 % scatter, dB
        if wi is not None and not swept:
            m = raw.arrays[drv + vic].shape[1]
            cnt = [i for i, v in enumerate(db) if v is not None]

            def edge(i, tests, sign):
                """Tone i's reading with the lobe's noise at its 99.9 % point (need for `tests` tones) added (sign +1)
                or taken off (-1) in amplitude, dB re its driven tone (None where taking it off leaves nothing)."""
                fc, pd, pv, nv = readings[i][:4]
                a = math.sqrt(pv) + sign * math.sqrt(_need(floor_bins(fc, fs, m), tests) * nv)
                return M.db_power(a * a / pd) if a > 0 else None
            up1 = {i: edge(i, 1, 1) for i in cnt}
            upn = {i: edge(i, len(cnt), 1) for i in cnt}
            lon = {i: edge(i, len(cnt), -1) for i in cnt}
            least = max((x for x in lon.values() if x is not None), default=None)
            pv, nv = readings[wi][2:4]
            # the worst reading's own 95 % scatter: the lobe's noise in phase with the leak, 1.96 sd, in amplitude
            spread = 20 * math.log10(1 + 1.96 * math.sqrt(nv / (2 * pv))) if pv > 0 else math.inf
            # the worst stands clear where its lower edge is over every other reading's upper edge (all the tones at once:
            # noise alone breaks that once in 1000 runs): no other tone can be the worst
            alone = lon[wi] is not None and all(upn[j] < lon[wi] for j in cnt if j != wi)
            if dps[wi] == 0 or (not alone and spread >= 0.05):
                # the largest of readings that each scatter (about +/-2 dB under PRECISE_DB over their floor) is the leak
                # plus the largest noise excursion: on a flat leak 12 dB over the floor 1.5 dB high, 15 dB over 1.2 dB,
                # 20 dB over 0.6 dB, at a frequency that is only where the noise added. Given as a bound: the highest of
                # the readings' upper 99.9 % edges (each the lobe's noise at most need (one test) x the floor, added in
                # amplitude), whole dB rounded up. A worst that stands clear of the rest, or whose own 95 % scatter is
                # under what it is printed to (0.05 dB, about 47 dB over its floor), is no such maximum: given as it reads
                near = float(math.ceil(max(up1.values()) - 1e-9))
        if near is not None and (bi is None or near >= bound[bi]):
            worst = {"hz": f[wi], "db": near, "bound": True, "noneClear": True, "nearFloor": dps[wi] == 0,
                     "spread": E.num(math.ceil(spread * 10 - 1e-9) / 10, 1), "reading": db[wi], "counted": len(vals)}
        elif wi is not None and near is None and (bi is None or db[wi] >= bound[bi]):
            worst = {"hz": f[wi], "db": db[wi], "bound": False, "dp": dps[wi]}
        elif wi is not None or ((lone_f or hummed or off) and bi is not None):
            # something counted, but an uncounted tone's bound stands higher; or nothing counted, but a band stood over
            # its floor alone, or read the hum beside it, so the direction isn't "below the noise": its bound (at least its
            # reading) is the worst
            worst = {"hz": f[bi], "db": bound[bi], "bound": True}
        else:
            worst = None                               # nothing counted anywhere: below the noise, under boundMax
        def tone(i):
            """The tone at an end of the series: its reading, or the bound it is under."""
            if db[i] is not None:
                return {"hz": f[i], "db": db[i], "floor": None, "dp": dps[i]}
            if f[i] in unheard:
                return None                            # its driven input held no tone: not read
            return {"hz": f[i], "db": None, "floor": bound[i], "bound": True}
        if swept:
            least = max(vals) if vals else None         # a band's reading is no maximum of scattered tones: as it reads
        out[drv + vic] = {"f": f, "db": db, "floor": floor, "bound": bound, "driven": levels,
                          # the least the worst can be: the highest counted reading's lower 99.9 % edge (all the tones at
                          # once), a band's own reading by sweep; None with nothing counted
                          "worstAtLeast": E.num(least, 2) if least is not None else None,
                          "dp": dps,                   # per tone, the places its reading is printed to (None: not counted)
                          "at1k": at(1000.0), "at10k": at(10000.0), "at20k": at(20000.0),
                          # tone by tone: the series' first and last tones, named by the result's ends
                          "atLo": tone(0) if f and not swept else None, "atHi": tone(-1) if f and not swept else None,
                          "worst": worst, "counted": len(vals),
                          "boundMax": max(unc) if unc else None,
                          "floorBest": min((x for x in floor if x is not None), default=None),
                          # where the driven input held no tone (nothing is said there), and the sweep's bands that
                          # stood clear of their floor with no neighbour that did (given as bounds, at their own reading)
                          "unheard": unheard, "lone": lone_f,
                          # stepped: tones whose reading the input's steady hum beside them accounts for (given as bounds)
                          "hum": [f[i] for i in sorted(hummed)],
                          # stepped: tones beside a line of the other nominal's hum (mainsOther), given as bounds
                          "mainsOther": [f[i] for i in sorted(off)]}
    checks = []
    clipped = bool(meta.get("overloaded")) if swept else any(st["overloaded"] for drv in "LR" for st in meta["steps"][drv])
    if clipped:
        checks.append(E.ck("bad", "xtalk.clipped", "The input clipped: choose a higher input range.", "clipped", ["*"]))
    arrival = (swept or {}).get("arrival") or {}
    unread, late = {}, {}                              # a direction with nothing said of it, or (sweep) nothing above 100 Hz
    for d, drv, side in (("LR", "L", "left"), ("RL", "R", "right")):
        D, way = out[d], d[0] + "→" + d[1]
        if not D["unheard"]:
            continue
        hi = [x for x in D["f"] if x >= SWEEP_LOW_HZ]
        whole = len(D["unheard"]) == len(D["f"])
        if whole:
            unread[d] = "all"
        elif swept and hi and all(x in D["unheard"] for x in hi):
            unread[d] = "high"
        t = arrival.get(drv)
        if swept and not _in_gate(t, SWEEP_GATE):
            # the response came, but outside the gate: said as it is, with the time it took
            late[d] = f"{E.W.seconds(t)} after it played, past" if t > 0 else "outside"
            there = "" if whole else f" above {SWEEP_LOW_HZ:g} Hz" if unread.get(d) == "high" else " at " + E.W.hz(min(D["unheard"])) + " to " + E.W.hz(max(D["unheard"]))
            # the gate as it reads: in full to where its taper begins (_in_gate), the taper said apart
            ms = lambda x: f"{x * 1000:g} ms"
            checks.append(E.ck("bad" if d in unread else "warn", "xtalk.late",
                               f"The sweep on OUT {drv} reached IN {drv} {late[d]} the sweep's gate ({ms(SWEEP_GATE[0])} before to "
                               f"{ms(SWEEP_GATE[1] - SWEEP_GATE[0] / 2)} after the sweep; the fade to {ms(SWEEP_GATE[1])} after it would "
                               f"misread it): nothing is said of {way}{there}" + (", and no figure is graded" if d in unread else "")
                               + ". A device this slow (a DSP stage, a converter loop) is read by the Stepped method.",
                               "too-late", ["worst:" + way], at=list(D["unheard"])))
        elif whole:
            checks.append(E.ck("bad", "xtalk.unheard", f"IN {drv} heard no tone when OUT {drv} played: nothing is said of {way}. "
                                                       f"Is the device's {side} channel connected and working?", "unheard", ["worst:" + way],
                               at=list(D["unheard"])))
        elif d in unread:
            checks.append(E.ck("bad", "xtalk.unheard", f"IN {drv} heard no tone above {SWEEP_LOW_HZ:g} Hz when OUT {drv} played: "
                                                       f"nothing is said of {way} there, and no figure is graded.", "unheard", ["worst:" + way],
                               at=list(D["unheard"])))
        else:
            lo, top = min(D["unheard"]), max(D["unheard"])
            span = E.W.hz(lo) if lo == top else f"{E.W.hz(lo)} to {E.W.hz(top)}"
            checks.append(E.ck("warn", "xtalk.unheard_some", f"IN {drv} heard no tone when OUT {drv} played at {span} "
                                                             f"({len(D['unheard'])} of {len(D['f'])} {'bands' if swept else 'tones'}): "
                                                             f"nothing is said of {way} there.", "not-heard-there", ["worst:" + way],
                               at=list(D["unheard"])))
    for d in ("LR", "RL"):
        # by sweep, when the driven input's response came outside the gate, seconds after the sweep: its unheard bands
        # missed the response, not the tone (null otherwise)
        out[d]["late"] = arrival.get(d[0]) if d in late else None
    for d in unread:
        # the direction's worst and highest bound would be over what was read, not the band: neither is given
        out[d]["worst"], out[d]["boundMax"], out[d]["worstAtLeast"] = None, None, None
    lone = sum(len(out[d]["lone"]) for d in ("LR", "RL"))
    if lone:
        checks.append(E.ck("warn", "xtalk.lone_bands", f"{lone} band{'s' if lone > 1 else ''} stood over the floor with no neighbour that did: given "
                                                       "as bounds at their own reading, not figures (a narrow span or a sharp resonance: the "
                                                       "Stepped method reads them tone by tone).", "lone-bands",
                           at=sorted({x for d in ("LR", "RL") for x in out[d]["lone"]})))
    if all(out[d]["counted"] == 0 and not out[d]["unheard"] and not out[d]["hum"] and not out[d]["mainsOther"] for d in ("LR", "RL")) and not lone:
        checks.append(E.ck("ok", "xtalk.below_floor", "No crosstalk clear of the floor either way: the channels are separated better "
                                                      "than the analyzer can read at this level.", "below-floor"))
    checks += E.mains_move_checks(meta, "leak")
    found = other.get("LR") or other.get("RL")
    if found:
        lines = sorted({ln for d in ("LR", "RL") if d in other for ln, h in zip(other[d]["lines"], other[d]["bins"])
                        if any(abs(x / (fs / other[d]["n"]) - h) < E.MAINS_CLEAR_BINS for x in out[d]["mainsOther"])})
        checks.append(E.ck("warn", "mains.other", E.other_mains_text(found, mains, lines, "leak"), "mains-other",
                           at=sorted({x for d in ("LR", "RL") for x in out[d]["mainsOther"]})))
    hum = sorted({x for d in ("LR", "RL") for x in out[d]["hum"]})
    if hum:
        checks.append(E.ck("warn", "xtalk.hum_bounds", (
            f"{len(hum)} tone{'s' if len(hum) > 1 else ''} read no more than the hum beside "
            f"{'them' if len(hum) > 1 else 'it'} puts there: given as bounds at {'their' if len(hum) > 1 else 'its'} own reading, not as leak: "
            + ", ".join(E.W.hz(x) for x in hum[:6]) + (", …" if len(hum) > 6 else "") + "."), "hum-bound", at=hum))

    def fmt(d):
        w = out[d]["worst"]
        if d in unread:
            where = "" if unread[d] == "all" else f" above {SWEEP_LOW_HZ:g} Hz"
            why = (f"the sweep reached IN {d[0]} {late[d]} the gate" if d in late
                   else f"IN {d[0]} heard no tone" + (" there" if where else ""))
            return f"not read{where} ({why})"
        if w is None:
            return "below the noise" + (f" (< {_up(out[d]['boundMax'])} dB)" if out[d]["boundMax"] is not None else "")
        hz = float(f"{w['hz']:.3g}")                               # 20.5 Hz is said in hertz, 12.6 kHz in kilohertz
        where = f"{hz / 1000:g} kHz" if hz >= 1000 else f"{hz:g} Hz"
        # a bound in whole dB, rounded up (outward); a reading to the places it carries
        if w.get("noneClear") or w.get("nearFloor"):
            # the largest of readings none of which stands clear of the rest: a bound at its upper edge, no one tone named
            return f"< {_up(w['db'])} dB ({none_clear_words(w)})"
        return (f"< {_up(w['db'])} dB at {where} (a bound: nothing counted stands over it)" if w["bound"]
                else f"{w['db']:.{w.get('dp', 1)}f} dB at {where}")
    def under(d):
        return out[d]["boundMax"] if out[d]["counted"] == 0 and d not in unread else None
    summary = "Crosstalk, worst: L→R " + fmt("LR") + " · R→L " + fmt("RL") + E.proof_note(meta)
    drives = meta.get("drives") or None
    dr = (drives or {}).get("R") or {}
    # each direction's level set at the output: L→R's is the run's drive, which the checks after the run read; R→L's
    # falling short is said here
    if dr.get("shortDb") is not None and abs(dr["shortDb"]) > E.TRIM_SHORT_DB:
        checks.append(E.ck("warn", "xtalk.drive_short", E.W.minus(
            f"R→L: the level set at the device's output, {dr.get('text', '')}, was not reached on the right output: it read "
            f"{dr.get('achievedDbv'):+.2f} dBV, {abs(dr['shortDb']):.2f} dB {'short' if dr['shortDb'] > 0 else 'over'}."), "drive-short"))
    lims = s.get("limits") or {}
    if lims.get("on") and lims.get("xtalk") is not None:
        # a bound that straddles the limit settles nothing: the verdict leaves that channel ungraded
        # (engine.xtalk_judged), and says why here
        for c, d in (("L", "LR"), ("R", "RL")):
            if d in unread:
                continue
            w = out[d]["worst"]
            why = E.xtalk_judged({"channels": {c: {"worst": (w or {}).get("db"), "worstIsBound": bool((w or {}).get("bound")),
                                                   "under": under(d), "worstAtLeast": out[d]["worstAtLeast"]}}},
                                 c, float(lims["xtalk"]))[1]
            if why:
                checks.append(E.ck("warn", "xtalk.limit_straddled", why, "bound-straddles-limit", ["worst:" + d[0] + "→" + d[1]]))
    checks += E.proof_checks(meta, meas="xtalk")
    return {"meas": "xtalk", "fs": fs, "method": "Sweep" if swept else "Stepped", "restS": meta.get("restS"),
            "level": meta["dbv"], "drive": meta.get("drive"), "loadOhms": meta.get("load_ohms") or None,
            # each direction's generator level and, set at the output, its drive record (runs kept before: none)
            "levels": {"LR": (meta.get("dbvs") or {}).get("L", meta["dbv"]), "RL": (meta.get("dbvs") or {}).get("R", meta["dbv"])},
            "drives": {"LR": drives["L"], "RL": drives["R"]} if drives else None,
            "channelsPlayed": "LR", "directions": out, "summary": summary, "checks": checks, "moved": meta.get("moved") or [], "dropped": meta.get("dropped") or [],
            "mainsOther": {d: {"hz": other[d]["other"], "lines": other[d]["lines"]} for d in other} or None,
            "overloaded": clipped,                     # an input clipped: what it read of the level is less than the output was
            "retaken": list(meta.get("retaken") or []), "retakenDriven": list(meta.get("retakenDriven") or []),
            "missing": list(meta.get("missing") or []),
            "ends": None if swept else E.series_ends(out["LR"]["f"] or out["RL"]["f"], s["xtalk"]),
            # worst: the worse of what counted and the highest uncounted bound (the verdict judges it); under: where nothing
            # counted, the crosstalk is below the highest bound
            # (a direction whose driven input held no tone, or by sweep none above 100 Hz, is not graded: None both)
            "channels": {c: {"worst": (out[d]["worst"] or {}).get("db"), "worstIsBound": bool((out[d]["worst"] or {}).get("bound")),
                             "under": under(d), "worstAtLeast": out[d]["worstAtLeast"]}
                         for c, d in (("L", "LR"), ("R", "RL"))}}
