"""Wow and flutter: how far the speed of a turntable or a tape transport wanders, read from a steady test tone it
plays (a test record's or a test tape's, 3150 Hz for IEC 386 / DIN 45507, 3000 Hz for NAB and JIS).

The tone is taken out of the recording around its own frequency, its instantaneous frequency found from the phase of
its analytic signal, and the frequency's departure from its mean, as a fraction of it, is the speed's (Metzler, Audio
Measurement Handbook, pp.46-50: "peak wow and flutter in percent is defined as the peak frequency deviation stated as
a percentage of the recorded signal frequency"). That departure is read four ways:

  weighted, through the curve all the standards share (a peak at 4 Hz, where a wavering pitch is heard most, falling
  6 dB an octave either side and faster below 0.5 Hz), and unweighted (0.3 to 200 Hz);
  as a peak, by the handbook's "two sigma" value: the level the departure exceeds only 5 % of the time; and as an RMS.

IEC/DIN quote the weighted peak; NAB and JIS an average-responding, RMS-calibrated meter's reading (Audio Precision's
System Two manual: NAB "specifies an average response (RMS calibrated)", JIS a similar, slower detector; the AMH's table
calls both "rms"). Beside them: wow (0.5 to 6 Hz) and flutter (6 to 200 Hz),
unweighted RMS; the slow drift (under 0.5 Hz); the speed error, the mean frequency against the test tone's; and the
spectrum of the speed's departure, whose lines name the part that turns: a line at f Hz comes from something going
round f times a second (a platter at 33 1/3 rpm: 0.556 Hz; a capstan, a pinch roller, an idler, by their size).

The analyzer can play the tone itself, with a flutter of its own added (frequency modulation at a chosen rate and
depth), to check the reading through cables: a loopback plays it straight back. Otherwise nothing plays and the
analyzer listens to the record or tape; the input range is found from what arrives.
"""
from __future__ import annotations

import functools
import math
from typing import Dict, List, Optional

import numpy as np

from . import engine as E
from . import idle as _idle
from . import words as W
from .settings import wiring
from qa403 import measure as M
from qa403.errors import NotArmed

BLOCK = 8192
EDGE_S = 0.3                        # the demodulated record's ends (the filters settling) aren't read
DEC_HZ = 1000.0                     # the speed's departure is kept at about this rate: it is read to 200 Hz
INST_BAND_HZ = 250.0                # ... band-limited to this first, so the thinning neither aliases nor droops
PEAK_UP = 4                         # the two-sigma peak is read on the band's output upsampled this many times: 1 kHz samples miss crests
UNWEIGHTED = (0.3, 200.0)           # the unweighted reading's band
WOW = (0.5, 6.0)                    # wow and flutter, unweighted RMS, as they are commonly split
FLUTTER = (6.0, 200.0)
DRIFT = (0.05, 0.5)                 # drift: the slow part
TONE_SMOOTH_S = 0.05                # where the tone is: its envelope smoothed over 50 ms ...
TONE_WITHIN = 0.5                   # ... within 6 dB of its usual level
LOOP_S = 2.0                        # the analyzer's own test tone repeats every 2 s: whole cycles of the tone and the flutter
FLUTTER_RATES = (0.5, 1.0, 2.0, 4.0, 10.0, 20.0)
GRAPH_POINTS = 2000
STAT_EDGE_S = 0.5                   # and the filtered bands' first and last half second aren't counted
LINE_FALSE = 5e-4                   # a line is named when noise alone would stand as high once in 2000 channels read, so once in
                                    # a thousand measurements with both inputs read (ruling: 0.1 % per measurement)
LINE_ENBW_BINS = 3.77               # (the flat-top window's noise bandwidth: its bins are this many to one independent one)
LINE_FLOOR_BINS = 100               # over its own floor: the median of the bins round it, this many either side ...
LINE_FLOOR_OCT = 1 / 6              # ... or a sixth of an octave, whichever is wider (hiss reads as speed noise rising with frequency)
LINE_MIN_PCT = 1e-4                 # and is over a millionth of the speed: below that is the bench, not a part that turns
LINE_APART_BINS = 5.5               # and is further from a line already named than the flat-top window's main lobe (5 bins)

# The weighting all the wow-and-flutter standards share (IEC 60386, DIN 45507, CCIR 409, AES6), dB against frequency:
# 0 dB at 4 Hz, about 6 dB an octave either side, and faster under 0.5 Hz. These are the values as commonly tabulated;
# they have not been checked here against the standard's own text, and the 4 Hz point (0 dB) is the one the check uses.
WEIGHTING = [(0.1, -48.0), (0.2, -30.6), (0.315, -19.7), (0.4, -15.0), (0.63, -8.4), (0.8, -6.0), (1.0, -4.2), (1.6, -1.8),
             (2.0, -0.9), (4.0, 0.0), (6.3, -0.9), (10.0, -2.1), (20.0, -5.9), (40.0, -10.4), (63.0, -14.2), (100.0, -17.3),
             (200.0, -23.0)]


def weighting_db(f: np.ndarray) -> np.ndarray:
    """The weighting's response, dB, straight lines between its points against log frequency; falling 18 dB an octave
    under 0.1 Hz and 6 dB an octave over 200 Hz."""
    f = np.maximum(np.asarray(f, dtype=float), 1e-6)
    lf = np.log10(f)
    xs = np.log10([p[0] for p in WEIGHTING])
    ys = np.array([p[1] for p in WEIGHTING])
    out = np.interp(lf, xs, ys)
    out = np.where(f < WEIGHTING[0][0], ys[0] - 18.0 * np.log2(WEIGHTING[0][0] / f), out)
    out = np.where(f > WEIGHTING[-1][0], ys[-1] - 6.0 * np.log2(f / WEIGHTING[-1][0]), out)
    return out


def test_tone(fs: int, carrier: float, dbv: float, rate: float, depth_pct: float) -> np.ndarray:
    """One loop (LOOP_S) of the tone at `carrier` Hz, its frequency swinging +/- depth_pct % at `rate` Hz: whole cycles of
    both, so it plays round and round without a break."""
    n = int(round(LOOP_S * fs))
    t = np.arange(n) / fs
    beta = (carrier * depth_pct / 100.0) / rate if depth_pct > 0 else 0.0
    return math.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * carrier * t + beta * np.sin(2 * np.pi * rate * t))


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["wf"], wiring(s["path"])
    fs = qa.sample_rate
    dur = float(g["duration"])
    plays = g["source"] == "The analyzer"
    carrier = float(g["carrier"])
    need = int(math.ceil(dur * fs / BLOCK)) * BLOCK
    if need > E.MAX_FRAMES:
        raise E.MeasureError(f"{dur:g} s at {fs // 1000} kHz is more than the {E.MAX_FRAMES} frames a run may hold: listen for less")
    if plays:
        # the quiet first reading (0.45.0, app.idle): the test tone 40 dB lower on the top range, both inputs read,
        # before anything plays at its level; a steady tone in a short record, a swinging one whole (one loop), with the
        # steady tone the automatic range plays first
        lv = float(g["level"])
        loop = test_tone(fs, carrier, lv, float(g["rate"]), float(g["depth"]))
        z = np.zeros_like(loop)
        lr = (loop if "L" in w["channels"] else z, loop if "R" in w["channels"] else z)
        swings = float(g["depth"]) > 0
        sine = test_tone(fs, carrier, lv, float(g["rate"]), 0.0)
        also = [(sine if "L" in w["channels"] else z, sine if "R" in w["channels"] else z, [carrier])] if swings and g["range"] == "Auto" else []
        E.quiet_loop(ctx, f"Wow & flutter's test tone at {W.minus(f'{lv:g}')} dBV", lv, w["channels"], lr[0], lr[1],
                     _idle.loop_lines(loop, fs) if swings else [carrier], whole=swings, also=also)
    ctx.progress(0, need, "Finding the input range")
    if g["range"] == "Auto":                          # by the peaks of what arrives, or of the analyzer's own tone
        rng = E._auto_measure_range(ctx, carrier if plays else None, float(g["level"]) if plays else None, w["channels"], True)
    else:
        rng = int(g["range"])
    E._set_range(ctx, rng)
    kw = {}
    if plays:
        x = test_tone(fs, carrier, float(g["level"]), float(g["rate"]), float(g["depth"]))
        z = np.zeros_like(x)
        kw = dict(waveform=(x if "L" in w["channels"] else z, x if "R" in w["channels"] else z), waveform_hz=carrier, tone_dbv=float(g["level"]))
    ls, rs, got, over, cancelled = [], [], 0, False, False
    with qa.live(block=BLOCK, queue_blocks=256, **kw) as sess:
        skip = 2 if plays else 0                       # the first blocks: the tone fading in
        while got < need:
            if ctx.should_stop():
                cancelled = True
                break
            past = getattr(qa, "input_over", None)
            if past is not None and plays:
                # a block read past what the analyzer's inputs take: the stream has silenced the analyzer's tone, and the
                # run ends here rather than read the speed of silence (as every other run does: NotArmed)
                raise NotArmed(past["words"])
            blk = sess.next_block()
            if blk is None:
                break
            if skip:
                skip -= 1
                continue
            ls.append(blk.left.astype(np.float32))
            rs.append(blk.right.astype(np.float32))
            got += BLOCK
            over = over or bool(blk.overloaded)
            ctx.progress(min(got, need), need, f"Listening, {got / fs:.0f} of {dur:.0f} s")
        dropped = int(sess.stats.dropped)
    if dropped:
        raise E.MeasureError(f"{dropped} block(s) of the recording were lost while it streamed: the speed can't be read across a gap. "
                             "Run it again, with less else running on the computer.")
    if got < 2 * fs:
        if cancelled:
            raise E.Cancelled("cancelled")
        raise E.MeasureError("less than two seconds recorded: wow and flutter need longer")
    return E.Raw("wf", fs, {"L": np.concatenate(ls), "R": np.concatenate(rs)},
                 {"input_range": qa.input_range, "overloaded": over, "cancelled": cancelled, "asked": dur, "plays": plays,
                  "carrier": carrier, "rate": float(g["rate"]) if plays else None, "depth": float(g["depth"]) if plays else None,
                  "channels": w["channels"] if plays else "LR", "in_wiring": w["in"]})


def _band(x: np.ndarray, fs: float, lo: float, hi: float, weighted: bool = False, soft_lo: bool = False) -> np.ndarray:
    """x through a band (and the weighting), zero-phase, by FFT. soft_lo: the lower edge as a fourth-order high-pass
    (the unweighted reading's: a brick wall at 0.3 Hz on the mirrored record read slow wow 3.5-4.7 % high on 10 s)."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / fs)
    if soft_lo and lo > 0:
        r = (np.maximum(f, 1e-9) / lo) ** 4                         # fourth-order: 0.5 Hz wow passes within 0.1 dB, the brick wall's ring is gone
        g = (r / np.sqrt(1 + r ** 2)) * (f <= hi)
    else:
        g = ((f >= lo) & (f <= hi)).astype(float)
    if weighted:
        g = g * 10 ** (weighting_db(f) / 20)
    return np.fft.irfft(X * g, len(x))


def unweighted_gain(f: float) -> float:
    """The unweighted band's gain at f Hz (0.3 to 200 Hz, its lower edge the fourth-order roll-off of _band)."""
    if f > UNWEIGHTED[1]:
        return 0.0
    r = (max(f, 1e-9) / UNWEIGHTED[0]) ** 4
    return float(r / math.sqrt(1 + r * r))


PEAKS = {"2σ (95th percentile)": "p95", "2 × standard deviation": "2sd", "Highest peak": "max",
         "Quasi-peak meter (IEC 60386 Method 2)": "qp"}                                              # wf.peak
# the quasi-peak indicator of IEC 60386 / DIN 45507, AES6-2008's "Method 2" (deprecated there in favour of the 2-sigma
# statistic, which is "p95"): a peak-to-peak rectifier with a short charging and a long discharging time constant, read
# at its maximum. Fitted to AES6 6.2.3.1's calibration through this app's weighting: a 4 Hz sine's reading as the
# reference, then unidirectional pulses once a second with the sine's peak-to-peak deviation read 21 / 62 / 90 / 100 %
# (+/-3, 6, 6, 4) of it at 10 / 30 / 60 / 100 ms, and between 100 ms pulses the indicator falls to 36-44 %. With a 40 ms
# charge and a 0.8 s discharge on the weighted signal itself this reads 22.7 / 60.0 / 90.5 / 105.3 % and falls to 42 %:
# the 100 ms pulse reads 5 % high because the weighting here undershoots after a pulse where the standard's network is
# gentler; the rest is inside the tolerances. No filter of its own ahead of the rectifier (the weighting is the only
# frequency response): a steady sine reads its weighted peak within 0.5 dB from 2 to 100 Hz.
QP_CHARGE_S = 0.040
QP_DECAY_S = 0.8
FLUTTER_BANDS = {"Flutter to 200 Hz (IEC, AMH)": (6.0, 200.0), "Flutter to 100 Hz (AES6)": (6.0, 100.0)}   # wf.split
# the peak statistic in use, as the readings, the tile and the result's `peakHow` name it (weightedPeak, unweightedPeak)
PEAK_WORDS = {"p95": "peak (2σ)", "2sd": "peak (2 × SD)", "max": "highest peak", "qp": "quasi-peak"}


def _upsampled(d: np.ndarray) -> np.ndarray:
    """The band's output upsampled PEAK_UP times: at 1 kHz samples the crests of 100-200 Hz flutter fell between
    samples (5-7 % low). By zero-padding its spectrum, which takes d as one period of something that repeats: _channel
    hands it the whole mirrored band output, whose ends meet, and crops after (a cropped stretch, whose ends don't
    meet, rang at them: a pure sine's highest peak read up to 22 % over its peak)."""
    d = np.asarray(d, dtype=float)
    if len(d) < 16:
        return d
    D = np.fft.rfft(d)
    up = np.zeros(len(d) * PEAK_UP // 2 + 1, dtype=complex)
    up[:len(D)] = D
    return np.fft.irfft(up, len(d) * PEAK_UP) * PEAK_UP


def _qp_raw(d: np.ndarray, fd: float) -> float:
    """The quasi-peak detector's maximum indication before calibration (quasi_peak scales it so a 4 Hz sine reads its
    peak, AES6 6.1.3)."""
    d = np.asarray(d, dtype=float)
    if len(d) < 4 or fd <= 0:
        return 0.0
    ac = math.exp(-1.0 / (fd * QP_CHARGE_S))
    ad = math.exp(-1.0 / (fd * QP_DECAY_S))
    pos = neg = 0.0
    best = 0.0
    for v in d:
        pd, nd = pos * ad, neg * ad
        pos = pd + (v - pd) * (1 - ac) if v > pd else pd
        neg = nd + (v - nd) * (1 - ac) if v < nd else nd
        ind = 0.5 * (pos - neg)
        if ind > best:
            best = ind
    return float(best)


@functools.lru_cache(maxsize=8)
def _qp_sine_cal(fd_key: int) -> float:
    """What the raw detector reads for a 4 Hz sine of unit peak at this sample rate (the charge lags the sine): the
    calibration AES6 6.1.3 asks for divides it out, so a sine reads its peak."""
    fd = float(fd_key)
    t = np.arange(int(6 * fd)) / fd
    return _qp_raw(np.sin(2 * np.pi * 4.0 * t), fd) or 1.0


def quasi_peak(d: np.ndarray, fd: float) -> float:
    """The quasi-peak meter's maximum reading (QP_CHARGE_S, QP_DECAY_S above): a peak-to-peak rectifier, its
    indication half the peak-to-peak, calibrated so a 4 Hz sine reads its peak (AES6 6.1.2, 6.1.3), read at its maximum
    (6.2.3.2)."""
    if fd <= 0:
        return 0.0
    return _qp_raw(d, fd) / _qp_sine_cal(int(round(fd)))


def peak_stat(d: np.ndarray, how: str = "p95", fd: float = 1000.0, up: Optional[np.ndarray] = None) -> float:
    """The departure's peak, four ways: "p95", the value its size exceeds 5 % of the time (AES6-2008 Method 1, the
    preferred one: the threshold exceeded for 5 % of the interval, 2 sigma for a Gaussian, 0.997 of a sine's peak; what
    Virtins reads); "2sd", twice its standard deviation (the QA401's); "max", the highest peak in the record, which a
    once-a-turn dip reads in full where the percentile hides it (0.2 % for 20 ms every 1.8 s reads 0.004 % at the
    percentile); "qp", the quasi-peak meter of IEC 60386 / DIN 45507 (AES6 Method 2) at its maximum. The first three on
    the band upsampled PEAK_UP times (`up`, when the caller has upsampled it where it repeats, as _channel does; else
    d itself as if it repeated); the meter on the band as it is (fd samples a second)."""
    if how == "qp":
        return quasi_peak(d, fd)
    d = _upsampled(d) if up is None else np.asarray(up, dtype=float)
    if how == "2sd":
        return 2.0 * float(np.std(d))
    if how == "max":
        return float(np.max(np.abs(d))) if len(d) else 0.0
    return float(np.percentile(np.abs(d), 95.0))


def two_sigma(d: np.ndarray) -> float:
    """The 95th-percentile peak (peak_stat "p95"), as before."""
    return peak_stat(d, "p95")


def demodulate(x: np.ndarray, fs: int, carrier: float) -> Optional[dict]:
    """The tone's frequency against time: {hz (its mean), level (dBV), dev (the departure from the mean, a fraction),
    fd (its sample rate)}, edges left out; None when no tone near `carrier` stands out."""
    x = np.asarray(x, dtype=float)
    x = x - x.mean()
    n = len(x)
    # the whole record, its power spectra averaged over stretches of 2^18 frames: a run that starts with the arm
    # lowering or a tape's leader found no tone when only the first 2^18 frames (5.5 s at 48 kHz) were looked at
    seg = 1 << 18
    if n > seg:
        sp = M.average_spectra([x[i:i + seg] for i in range(0, n - seg + 1, seg)], fs, "hann", "power")
    else:
        sp = M.spectrum(x, fs, "hann")
    near = (sp.f > 0.8 * carrier) & (sp.f < 1.2 * carrier)
    if not near.any():
        return None
    k = int(np.flatnonzero(near)[int(np.argmax(sp.amp[near]))])
    fc = float(sp.f[k])
    level = M.dbv(float(sp.amp[k]))
    noise = float(np.median(sp.amp[near]))
    if not sp.amp[k] > 30 * noise:
        return None
    X = np.fft.fft(x)
    f = np.fft.fftfreq(n, 1 / fs)
    half = min(600.0, 0.4 * fc)
    z = np.fft.ifft(np.where((f > fc - half) & (f < fc + half), 2 * X, 0))
    ph = np.unwrap(np.angle(z))
    inst = np.diff(ph) * fs / (2 * np.pi)
    step = max(1, int(round(fs / DEC_HZ)))
    m = len(inst) // step
    # band-limited before it is thinned (a brick wall at INST_BAND_HZ), then every step-th sample: averaged over blocks it
    # drooped as a sinc, -0.57 dB at 199 Hz, where every standard keeps a 200 Hz post-discriminator bandwidth
    Fi = np.fft.rfft(inst[: m * step])
    fk = np.fft.rfftfreq(m * step, 1 / fs)
    inst = np.fft.irfft(Fi * (fk <= INST_BAND_HZ), m * step)
    fi = inst[::step][:m]
    fd = fs / step
    # only where the tone is: its envelope, smoothed over 50 ms, within 6 dB of its usual level (the 90th percentile);
    # the longest such stretch is read, so silence before or after it (the end of a record's band) doesn't count
    env = np.abs(z[: m * step]).reshape(m, step).mean(axis=1)
    w = max(1, int(TONE_SMOOTH_S * fd))
    env = np.convolve(env, np.ones(w) / w, mode="same")
    # the threshold follows the tone, not the record's 90th percentile (which is the hiss when the tone fills under a
    # tenth of the record: 5 s of tone in a minute's listen read 5 % of flutter from the hiss)
    on = env > TONE_WITHIN * max(float(np.percentile(env, 90)), 0.5 * float(env.max()))
    edges = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
    runs = list(zip(edges[::2], edges[1::2]))
    a, b = max(runs, key=lambda r: r[1] - r[0]) if runs else (0, m)
    e = int(EDGE_S * fd)
    fi = fi[a + e: b - e]
    if len(fi) < int(1.0 * fd):
        return None
    mean = float(fi.mean())
    # the tone's level: the RMS of the band-passed analytic signal over the stretch read (one Hann bin read 1.4 dB low
    # between bins and up to 12 dB low with wow, the carrier's power sitting in its FM sidebands); the bin only found it
    seg = np.abs(z[(a + e) * step:(b - e) * step])
    if len(seg):
        level = 20 * math.log10(max(math.sqrt(float(np.mean(seg ** 2)) / 2.0), 1e-12))
    return {"hz": mean, "level": level, "dev": (fi - mean) / mean, "fd": fd,
            "tone": {"from": round(a / fd, 2), "to": round(b / fd, 2), "of": round(m / fd, 2)}}


def line_clear(searched: int, floor_bins: Optional[int] = None) -> float:
    """How many times its floor (a median) a line must stand when `searched` bins of the flat-top spectrum are looked
    at: the size noise alone exceeds in one measurement in 1 / LINE_FALSE. A noise bin's size is Rayleigh distributed,
    exceeding x times the true median with probability 2^(-x^2), so over N independent bins (the bins searched over the
    window's noise bandwidth) x = sqrt(log2(N / LINE_FALSE)): about 4.6 for 30 s, 4.9 for 120 s. With `floor_bins`, the
    floor is the median of that many bins, itself uncertain, and the clearance is raised to hold the same rate over its
    spread (the median of K Rayleigh values, K the bins over the noise bandwidth): about 5.3 for 200 bins at 30 s, where
    the median of 29 (20 either side, less the line's own lobe) needs 12.8 (taken as if exact, it named a line in
    3.5 % of records of white noise)."""
    n_eff = max(float(searched) / LINE_ENBW_BINS, 1.0)
    if floor_bins is None:
        return math.sqrt(2 * math.log(n_eff / LINE_FALSE)) / math.sqrt(2 * math.log(2))
    return _clear_over(int(round(n_eff)), max(1, int(round(floor_bins / LINE_ENBW_BINS))))


@functools.lru_cache(maxsize=512)
def _clear_over(n_eff: int, k: int) -> float:
    """The c for which noise alone stands over c times the median of k other noise bins with probability
    LINE_FALSE / n_eff (Rayleigh sizes of unit scale: P = E[exp(-(c M)^2 / 2)], M the sample median, whose density is
    the Beta((k+1)/2, (k+1)/2) order statistic's)."""
    p = LINE_FALSE / max(n_eff, 1)
    a = (k + 1) / 2.0
    m = np.linspace(1e-3, 5.0, 8000)
    cdf = -np.expm1(-m * m / 2)
    lp = (a - 1) * (np.log(np.maximum(cdf, 1e-300)) - m * m / 2) + np.log(m) - m * m / 2
    wt = np.exp(lp - lp.max())
    wt /= wt.sum()
    lo, hi = 1.0, 100.0
    for _ in range(50):
        c = (lo + hi) / 2
        lo, hi = (c, hi) if float(np.sum(wt * np.exp(-(c * m) ** 2 / 2))) > p else (lo, c)
    return hi


def _line_floor(S: np.ndarray, i: int, bin_hz: float, top: int):
    """The spectrum's floor round bin i and how many bins it is the median of: the bins within LINE_FLOOR_BINS or
    LINE_FLOOR_OCT either side of it (bins 1 to top), leaving out the line's own main lobe (LINE_APART_BINS either side)."""
    f = i * bin_hz
    lo = max(1, min(i - LINE_FLOOR_BINS, int(math.floor(f * 2 ** -LINE_FLOOR_OCT / bin_hz))))
    hi = min(top, max(i + LINE_FLOOR_BINS, int(math.ceil(f * 2 ** LINE_FLOOR_OCT / bin_hz))))
    j = np.arange(lo, hi + 1)
    j = j[np.abs(j - i) > LINE_APART_BINS]
    return (float(np.median(S[j])), len(j)) if len(j) else (0.0, 0)


def _sine(t: np.ndarray, hz: float, a: float, b: float) -> np.ndarray:
    return a * np.sin(2 * np.pi * hz * t) + b * np.cos(2 * np.pi * hz * t)


def _fit_lines(d: np.ndarray, t: np.ndarray, hzs: List[float], bin_hz: float, rounds: int = 4):
    """d fitted by least squares as a straight line and a sine at each of hzs together: (c0, c1, [(hz, a, b), ...]),
    d ~ c0 + c1 t + sum(a sin(2 pi hz t) + b cos(2 pi hz t)). Each frequency is refined from where the spectrum put it
    (Gauss-Newton, a few rounds, at most half a bin a round): a sine fitted a twentieth of a bin off leaves a residue that
    a short run reads as drift."""
    hz = [float(f) for f in hzs]
    if len(d) < 4 + 2 * len(hz):
        hz = []
    for _ in range(rounds if hz else 0):
        cols = [np.ones_like(t), t]
        for f in hz:
            s_, c_ = np.sin(2 * np.pi * f * t), np.cos(2 * np.pi * f * t)
            cols += [s_, c_, t * c_, t * s_]
        c = np.linalg.lstsq(np.stack(cols, 1), d, rcond=None)[0]
        for j in range(len(hz)):
            a, b, p, q = c[2 + 4 * j: 6 + 4 * j]
            # d/dw (a sin wt + b cos wt) = t (a cos wt - b sin wt): p = a dw, q = -b dw
            dw = (p * a - q * b) / max(a * a + b * b, 1e-30)
            hz[j] += float(np.clip(dw / (2 * np.pi), -0.5 * bin_hz, 0.5 * bin_hz))
    cols = [np.ones_like(t), t] + [g(2 * np.pi * f * t) for f in hz for g in (np.sin, np.cos)]
    c = np.linalg.lstsq(np.stack(cols, 1), d, rcond=None)[0] if len(d) >= len(cols) else np.zeros(len(cols))
    return float(c[0]), float(c[1]), [(f, float(c[2 + 2 * j]), float(c[3 + 2 * j])) for j, f in enumerate(hz)]


def sig(v: float, n: int = 4) -> Optional[float]:
    """v to n significant figures: the figures run from tenths of a percent down to millionths."""
    v = float(v)
    return float(f"{v:.{n}g}") if math.isfinite(v) else None


def _channel(x: np.ndarray, fs: int, carrier: float, nominal: float, peak: str = "p95", flutter_band=FLUTTER) -> Optional[dict]:
    dm = demodulate(x, fs, carrier)
    if dm is None:
        return None
    d, fd = dm["dev"], dm["fd"]
    t = np.arange(len(d)) / fd
    dd = d - np.polyval(np.polyfit(t, d, 1), t)       # a straight line taken off first, for the spectrum
    n = len(dd)
    pct = lambda v: sig(100.0 * v)                     # noqa: E731
    # the speed's departure, as a spectrum: each line's peak size, %, against its frequency
    # through a flat-top window, so a line between two bins reads its own size (a Hann window read 10 % low there)
    k = np.arange(len(dd)) * 2 * np.pi / max(len(dd) - 1, 1)
    win = 0.21557895 - 0.41663158 * np.cos(k) + 0.277263158 * np.cos(2 * k) - 0.083578947 * np.cos(3 * k) + 0.006947368 * np.cos(4 * k)
    S = np.abs(np.fft.rfft(dd * win)) * 2 / win.sum()
    fs_ = np.fft.rfftfreq(len(dd), 1 / fd)
    keep = (fs_ >= 0.2) & (fs_ <= 200.0)
    lines, found = [], []
    if keep.sum() > 2:
        idx = np.flatnonzero(keep)
        apart = LINE_APART_BINS * fd / len(dd)
        # each against its own floor, and as far over it as the bins searched call for (one false line in 2000 channels
        # read): against the whole span's median at 4 times, hiss (whose speed noise rises with frequency) named
        # a line near 200 Hz on every steady tone under about 55 dB over it
        top = int(np.searchsorted(fs_, 0.96 * INST_BAND_HZ))          # the floor may look past 200 Hz, short of the band's edge
        peaks = [i for i in idx[1:-1] if S[i] >= S[i - 1] and S[i] >= S[i + 1] and S[i] * 100.0 >= LINE_MIN_PCT]
        floors = {i: _line_floor(S, int(i), fd / len(dd), top) for i in peaks}
        peaks = [i for i in peaks if floors[i][1] and S[i] > line_clear(len(idx), floors[i][1]) * floors[i][0]]
        for i in sorted(peaks, key=lambda i: -S[i]):
            if len(lines) >= 4:
                break
            if all(abs(fs_[i] - L["hz"]) > max(apart, 0.1 * L["hz"]) for L in lines):
                # the frequency read between the bins: the record's transform on a fine grid a bin either side, through a
                # Hann window (the flat-top's flat top, which keeps the size right, has no one place to find)
                bin_ = fd / len(dd)
                grid = np.linspace(fs_[i] - bin_, fs_[i] + bin_, 41)
                tt = np.arange(len(dd)) / fd
                mag = np.abs(np.exp(-2j * np.pi * np.outer(grid, tt)) @ (dd * np.hanning(len(dd))))
                found.append(float(grid[int(np.argmax(mag))]))
                lines.append({"hz": sig(found[-1]), "pct": pct(float(S[i]))})
    # the drift and the named lines fitted together: the drift is the straight line alone (fitted alone it took in part
    # of a partial turn of a platter's wow, up to 0.03 % of drift for none), and the lines are taken out before the bands
    # are filtered and put back as sines through each band's gain, so no band reads a line's leakage at the record's
    # ends (a 0.556 Hz wow leaked into the drift band, 0.5 Hz away; the mirror's turn at the ends read a slow sine's
    # highest peak 9 % high) and the RMS of each holds a line's own power, not that of a partial cycle
    tc = t - (t[0] + t[-1]) / 2 if n else t
    c0, c1, fits = _fit_lines(d, tc, found, fd / max(n, 1))
    trend = c0 + c1 * tc
    dd = d - trend                                    # the steady drift taken off before the bands are read
    res = dd - sum((_sine(tc, *L) for L in fits), np.zeros(n))
    # filtered mirrored, so the record's two ends meet without a step for the filters to ring on (read straight, a pure
    # 1 Hz wow showed flutter of 5 % of itself); what is left of the ringing is in the half seconds not counted
    ext = np.concatenate([res, res[::-1]])
    e = int(STAT_EDGE_S * fd) if n > int((2 * STAT_EDGE_S + 1.0) * fd) else 0
    tk, tk_up = tc[e: n - e], tc[e] + np.arange((n - 2 * e) * PEAK_UP) / (fd * PEAK_UP)
    wgain = lambda f: float(10 ** (weighting_db([f])[0] / 20)) if f <= 200.0 else 0.0              # noqa: E731
    brick = lambda lo, hi: (lambda f: 1.0 if lo <= f <= hi else 0.0)                                # noqa: E731
    put = lambda gain, tt: sum((gain(L[0]) * _sine(tt, *L) for L in fits), np.zeros(len(tt)))      # noqa: E731
    power = lambda r, gain: float(np.mean(r ** 2)) + sum(gain(L[0]) ** 2 * (L[1] ** 2 + L[2] ** 2) / 2 for L in fits) if len(r) else 0.0  # noqa: E731

    def band(lo, hi, weighted=False, soft=False, gain=None):
        """The band's output over the stretch counted, its RMS, and (for the peaks) its copy upsampled where it repeats."""
        full = _band(ext, fd, lo, hi, weighted, soft)
        r = full[e: n - e]
        return r + put(gain, tk), math.sqrt(max(power(r, gain), 0.0)), full
    # the weighted and unweighted bands over the whole mirrored record (which repeats: its ends meet), upsampled there for
    # the peaks and then cropped; upsampled after the crop, the stretch's two ends rang
    w, w_rms, w_full = band(0.0, 200.0, True, gain=wgain)
    u, u_rms, u_full = band(UNWEIGHTED[0], UNWEIGHTED[1], False, True, gain=unweighted_gain)
    w_up = _upsampled(w_full)[e * PEAK_UP: (n - e) * PEAK_UP] + put(wgain, tk_up)
    u_up = _upsampled(u_full)[e * PEAK_UP: (n - e) * PEAK_UP] + put(unweighted_gain, tk_up)
    wstat = lambda how: peak_stat(w, how, fd, w_up)    # noqa: E731
    ustat = lambda how: peak_stat(u, how, fd, u_up)    # noqa: E731
    wow_rms, fl_rms, dr_rms = (band(*b, gain=brick(*b))[1] for b in (WOW, tuple(flutter_band), DRIFT))
    every = max(1, len(w) // GRAPH_POINTS)
    # the speed error over a whole number of the strongest slow line's periods (the platter's): over a partial cycle of
    # 0.2 % wow it scattered +/-0.008 % with the start phase; and no finer than the wow's residue allows
    hz_mean, tol = dm["hz"], None
    slow = [L for L in lines if L["hz"] <= 10.0]
    if slow:
        per = fd / slow[0]["hz"]
        whole = int(len(d) // per) * int(per) if per >= 1 else len(d)
        if whole >= per:
            hz_mean = float(dm["hz"] * (1.0 + np.mean(d[:whole])))
            tol = slow[0]["pct"] / (2 * math.pi * max(1.0, len(d) / per))      # the residue of a sine averaged over whole periods, at most
    return {"carrierHz": E.num(hz_mean, 6), "level": E.num(dm["level"], 2),
            "speedErrorPct": E.num(100.0 * (hz_mean - nominal) / nominal, 3),
            "speedErrorTolPct": E.num(tol, 3) if tol is not None else None,
            "weightedPeak": pct(wstat(peak)), "weightedRms": pct(w_rms),
            # every peak statistic, whatever the headline's: the percentile, twice the SD, the highest, the quasi-peak meter
            "weightedPeakP95": pct(wstat("p95")), "weightedPeak2sd": pct(wstat("2sd")), "weightedPeakMax": pct(wstat("max")),
            "weightedPeakQp": pct(wstat("qp")),
            "unweightedPeakP95": pct(ustat("p95")), "unweightedPeak2sd": pct(ustat("2sd")), "unweightedPeakMax": pct(ustat("max")),
            "unweightedPeakQp": pct(ustat("qp")),
            "flutterBand": [float(flutter_band[0]), float(flutter_band[1])],
            # the NAB meter: average-responding, scaled so a sine reads its RMS (pi / 2 sqrt 2 times the rectified mean)
            "weightedAvg": pct(float(np.mean(np.abs(w))) * math.pi / (2 * math.sqrt(2))), "tone": dm["tone"],
            "unweightedPeak": pct(ustat(peak)), "unweightedRms": pct(u_rms),
            "wowRms": pct(wow_rms), "flutterRms": pct(fl_rms),
            "driftRms": pct(dr_rms), "driftPct": pct(float(trend[-1] - trend[0])),
            "lines": lines, "seconds": E.num(len(w) / fd, 2),
            "_graph": {"dt": every / fd, "weighted": [sig(100.0 * v) for v in w[::every]],
                       "unweighted": [sig(100.0 * v) for v in u[::every]],
                       "spectrum": {"f": [E.num(float(v), 4) for v in fs_[keep]], "pct": [sig(100.0 * float(v)) for v in S[keep]]}}}


def pct_text(v: Optional[float]) -> str:
    """A percentage as the window shows it: three decimals down to 0.01 %, four to 0.001 %, then two significant figures."""
    if v is None:
        return "—"
    a = abs(v)
    return f"{v:.3f}" if a >= 0.01 else f"{v:.4f}" if a >= 0.001 else W.sig(v, 2).replace(W.MINUS, "-")      # never 5e-05


HEADLINE = {"IEC/DIN": ("weightedPeak", "weighted, peak (2σ)"), "NAB": ("weightedAvg", "weighted, average"),
            "JIS": ("weightedAvg", "weighted, average (JIS)"), "Unweighted": ("unweightedPeak", "unweighted, peak (2σ)")}


def analyse(raw: E.Raw, s: dict) -> dict:
    g, meta, fs = s["wf"], raw.meta, raw.fs
    carrier = float(meta.get("carrier") or g["carrier"])
    nominal = carrier                                  # the speed error: against the test tone's own frequency
    std = g.get("standard", "IEC/DIN")
    key, how = HEADLINE.get(std, HEADLINE["IEC/DIN"])
    peak = PEAKS.get(g.get("peak"), "p95")
    if key.endswith("Peak"):
        how = how.replace("peak (2σ)", {"p95": "peak (2σ, 95th percentile: AES6 Method 1)", "2sd": "peak (2 × SD)", "max": "highest peak",
                                        "qp": "quasi-peak meter maximum (IEC 60386 Method 2)"}[peak])
    fband = FLUTTER_BANDS.get(g.get("split"), FLUTTER)
    chans: Dict[str, Optional[dict]] = {}
    graph: Dict[str, dict] = {}
    for c in "LR":
        r = _channel(raw.arrays[c].astype(float), fs, carrier, nominal, peak, fband)
        if r is not None:
            graph[c] = r.pop("_graph")
            r["reading"] = r[key]
        chans[c] = r
    heard = [c for c in "LR" if chans[c]]
    checks: List[dict] = []
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    if not heard:
        checks.append({"level": "bad", "text": f"No steady tone near {carrier:g} Hz on either input: play the test record's or tape's "
                                               "wow-and-flutter band (3150 Hz, or 3000 Hz), or have the analyzer play its own."})
    for c in heard:
        tn = chans[c].get("tone") or {}
        if tn and tn["to"] - tn["from"] < 0.95 * tn["of"]:
            checks.append({"level": "ok", "text": f"IN {c}: the tone was there from {tn['from']:g} to {tn['to']:g} s of the {tn['of']:g} s "
                                                  "recorded: only that stretch was read."})
            break
    # the two test tones offered (wf.carrier) are 4.76 % apart: the other one heard is named, not taken for the speed
    other = {3150.0: 3000.0, 3000.0: 3150.0}.get(nominal)
    for c in heard:
        if other and abs(float(chans[c]["carrierHz"]) / other - 1) < 0.005:
            checks.append({"level": "warn", "text": f"IN {c}'s tone reads {chans[c]['carrierHz']:.1f} Hz: the record's tone looks like {other:g} Hz, not the "
                                                    f"{nominal:g} Hz chosen (or the deck runs {abs(chans[c]['speedErrorPct']):.2f} % "
                                                    f"{'slow' if chans[c]['speedErrorPct'] < 0 else 'fast'}). Set Carrier frequency to {other:g} Hz."})
        elif abs(chans[c]["speedErrorPct"]) > 5:
            checks.append({"level": "warn", "text": f"IN {c}'s tone is at {chans[c]['carrierHz']:.5g} Hz, {chans[c]['speedErrorPct']:+.2f} % from "
                                                    f"{nominal:g} Hz: the speed is far off, or the test tone isn't {nominal:g} Hz (set it under Carrier frequency)."})
    if meta.get("plays") and meta.get("depth"):
        # the swing through the headline's own band: the weighting, or the unweighted band's edge
        unw = key.startswith("unweighted")
        wdep = meta['depth'] * (unweighted_gain(float(meta['rate'])) if unw else 10 ** (float(weighting_db([meta['rate']])[0]) / 20))
        # what the headline's own statistic reads for a sine of that depth: a peak statistic by its sine factor, the
        # average-responding (NAB, JIS) and RMS meters a sine's RMS
        factor = {"p95": 0.997, "2sd": math.sqrt(2), "max": 1.0, "qp": 1.0}[peak] if key.endswith("Peak") else 1 / math.sqrt(2)
        checks.append({"level": "ok", "text": f"The analyzer played {carrier:g} Hz swinging ±{meta['depth']:g} % at {meta['rate']:g} Hz: "
                                              f"a check reads about {wdep * factor:.3g} % {'unweighted' if unw else 'weighted'} as the {how.split(', ', 1)[-1]} "
                                              f"({'a sine’s ' + format(factor, '.3g') + ' of its peak' if key.endswith('Peak') else 'a sine’s RMS'}), {wdep / math.sqrt(2):.3g} % as RMS."})
    stopped = "cancelled" if meta.get("cancelled") else None
    if stopped:                                        # a Stop: what was read is kept, with no verdict (as pop, trend and gen)
        read_s = len(raw.arrays["L"]) / fs
        counted = min((float(chans[c]["seconds"]) for c in heard if chans[c].get("seconds") is not None), default=None)
        checks.append({"level": "warn", "text": f"Stopped early: {read_s:.3g} s of the {float(meta.get('asked') or g['duration']):.3g} s asked were read"
                                                + (f" ({counted:.3g} s counted)" if counted is not None else "") + "; no verdict."
                                                + (" AES6 asks for 5 s or more of measuring time: this reading is short of it."
                                                   if counted is None or counted < 5 else "")})
    # reported with the sign, as AES6-2008 clause 5 has it: a peak, not a peak-to-peak, value
    summary = ("W&F ±" + " / ±".join("—" if not chans[c] else pct_text(chans[c]["reading"]) for c in "LR") + f" % ({std}, {how})"
               if heard else "No test tone found")
    return {"meas": "wf", "fs": fs, "carrier": carrier, "nominal": nominal, "standard": std, "how": how, "plays": bool(meta.get("plays")),
            "peak": g.get("peak", "2σ (95th percentile)"), "peakHow": PEAK_WORDS[peak], "split": g.get("split", "Flutter to 200 Hz (IEC, AMH)"), "flutterBand": list(fband),
            "inputRange": meta.get("input_range"), "overloaded": bool(meta.get("overloaded")), "channels": chans,
            "graph": graph, "summary": summary, "checks": checks, "stopped": stopped,
            "asked": E.num(float(meta["asked"]), 3) if meta.get("asked") is not None else None}
