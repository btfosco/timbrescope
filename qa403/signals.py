"""Test signals for the outputs. A tone is placed on an FFT bin centre (so its level reads exactly with any window)
and faded in and out inside the lead-in and tail, so the outputs start and end at zero: no click, and no voltage left
on the output when streaming stops."""
from __future__ import annotations

import math
from typing import Optional, Tuple

import numpy as np

FADE_S = 0.010


MIN_PERIOD_FRAMES = 256               # a bin-centred tone must take at least this many frames to repeat (AES17 picks 997 Hz for the same reason)


def bin_centred(freq_hz: float, fs: int, n: int) -> float:
    """The frequency moved onto a bin of an n-frame block, and off a bin whose tone would repeat within
    MIN_PERIOD_FRAMES frames (bin k repeats every n / gcd(n, k) frames: 3 kHz at 48 kHz on a 32k block is bin 2048,
    16 frames a cycle, so a converter's readings rest on a handful of codes and its distortion reads as a few spurs).
    Such a tone goes to the neighbouring bin whose period is longer (an odd bin of a power-of-two block never repeats
    short of the block). A frequency already on a long-period bin is kept: the same frequency centred again for a
    record of several blocks (bin k of the block is bin m k of the record) still has the block's period."""
    step = fs / n
    k = max(1, int(round(freq_hz / step)))
    period = lambda kk: n // math.gcd(n, kk)                                       # noqa: E731
    if period(k) < min(MIN_PERIOD_FRAMES, n):
        near = [kk for kk in (k - 1, k + 1) if kk >= 1]
        k = min(near, key=lambda kk: (-period(kk), abs(kk * step - freq_hz)))
    return k * step


def lead_frames(fs: int) -> int:
    """Lead-in and tail around the analysed block: 2048 frames at 48 kHz (43 ms), scaled with the sample rate, so the
    1 ms output-to-input latency and the 10 ms fade both finish before the block starts."""
    return 2048 * max(1, fs // 48000)


def tone(freq_hz: float, dbv: float, fs: int, n: int, fade_s: float = FADE_S,
         extra_lead: int = 0, centre_n: Optional[int] = None) -> Tuple[np.ndarray, float]:
    """A sine of `dbv` (RMS) across lead-in + extra_lead + n + tail frames; returns (volts, the frequency used, which is
    bin-centred for the n-frame block, or for blocks of centre_n frames when n holds several to average). extra_lead
    is a dwell: the tone plays that much longer before the block."""
    lead = lead_frames(fs)
    f = bin_centred(freq_hz, fs, centre_n or n)
    total = lead + extra_lead + n + lead
    x = np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f * np.arange(total) / fs)
    m = min(int(fade_s * fs), lead // 2)
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
    x[:m] *= ramp
    x[-m:] *= ramp[::-1]
    return x, f


def fade_ends(x: np.ndarray, fs: int, fade_s: float = FADE_S) -> np.ndarray:
    """A copy of x faded in and out over the first and last fade_s (inside the lead-in and tail), so any waveform
    starts and ends at zero."""
    y = np.array(x, dtype=float)
    m = min(int(fade_s * fs), lead_frames(fs) // 2, len(y) // 2)
    if m > 0:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
        y[:m] *= ramp
        y[-m:] *= ramp[::-1]
    return y


def silence(fs: int, n: int) -> np.ndarray:
    return np.zeros(lead_frames(fs) + n + lead_frames(fs))


NOISE_CREST = 4.5                     # noise peaks are held to 4.5 x its RMS (13 dB); a sine's are 1.41 x (3 dB)
PEAK_OVERSAMPLE = 8                   # the true peak of a periodic signal: its samples interpolated this many times over
PEAK_REFINE_WITHIN = 0.97              # ... and every crest of that copy within 3 % of its largest (an 8x copy reads a crest
                                      # under its top by 1.9 % at most) looked between, finer ...
PEAK_REFINE_CANDIDATES = 256          # ... at most this many of them
NOISE_CLIP_ROUNDS = 4                 # the noise clipped on an oversampled copy and band-limited back this many times


def _oversampled(x: np.ndarray, times: int) -> np.ndarray:
    """x interpolated `times` over by zero-padding its spectrum (exact for a signal periodic in its length)."""
    n = len(x)
    X = np.fft.rfft(x)
    Y = np.zeros(n * times // 2 + 1, dtype=complex)
    Y[:len(X)] = X
    if n % 2 == 0:
        Y[len(X) - 1] *= 0.5
    return np.fft.irfft(Y, n * times) * times


def true_peak_of(x: np.ndarray, periodic: bool = True) -> float:
    """The waveform's own peak magnitude, between its samples: a sampled signal's largest sample reads under its true
    peak (by up to 3 dB for a tone at a quarter of the rate), so a stimulus scaled to its samples can overshoot the
    ceiling and its output range after reconstruction. Periodic signals (a loop, a block that repeats) are interpolated
    exactly by zero-padding their spectrum; anything else by band-limited interpolation round its largest samples (and
    the ends of its flat runs), a loop over 2^21 frames read round its seam that way."""
    x = np.asarray(x, dtype=float)
    if len(x) < 16:
        return float(np.max(np.abs(x))) if len(x) else 0.0
    if periodic and len(x) <= (1 << 21):
        return _periodic_peak(x)
    from .measure import true_peak
    return float(true_peak(x, periodic=periodic)[0])


def _periodic_peak(x: np.ndarray) -> float:
    """A periodic signal's peak between its samples: its samples interpolated PEAK_OVERSAMPLE times over (exact at those
    points), then each crest of that copy near its largest looked between with a band-limited interpolation, a sixteenth
    of its spacing apart and then a sixteenth of that, the copy read round and round. The 8x copy alone read white noise
    to 20 kHz at 48 kHz 0.28 % under its peak, under the ceiling check's own estimate, so a loop scaled by it was refused."""
    from .measure import sinc_at
    y = _oversampled(x, PEAK_OVERSAMPLE)
    a = np.abs(y)
    top = float(a.max())
    if top <= 0:
        return float(np.max(np.abs(x)))
    loc = np.flatnonzero((a >= np.roll(a, 1)) & (a >= np.roll(a, -1)) & (a >= top * PEAK_REFINE_WITHIN))
    loc = loc[np.argsort(-a[loc], kind="stable")][:PEAK_REFINE_CANDIDATES]
    reach = 64                                       # sinc_at's: the copy is extended that far round each end
    pad = reach + 2
    ext = np.concatenate([y[-pad:], y, y[:pad]])
    off = np.arange(-16, 17) / 16.0
    p = loc[:, None] + pad + off[None, :]            # a sample of the copy either side, a sixteenth apart
    v = np.abs(sinc_at(ext, p.ravel(), reach=reach)).reshape(p.shape)
    at = p[np.arange(len(loc)), np.argmax(v, axis=1)]
    p2 = at[:, None] + off[None, :] / 16.0          # then a sixteenth either side of the best, a 256th apart
    v2 = np.abs(sinc_at(ext, p2.ravel(), reach=reach))
    return float(max(top, float(v.max()), float(v2.max()), float(np.max(np.abs(x)))))


PLAYED_SILENCE = 4096                 # played_peak: frames of silence after the buffer when it is read as a loop


def played_peak(x: np.ndarray) -> float:
    """The peak, between samples too, of a buffer played once from silence into silence: the larger of the ceiling
    check's own estimate (true_peak_of, not periodic) and the buffer with PLAYED_SILENCE frames of silence after it
    read as a loop (_periodic_peak, finer, and it reads the crests at the ends, where a waveform starting or stopping
    off zero rings). A stimulus held to its peak by this both passes the check and stays under the ceiling."""
    x = np.asarray(x, dtype=float)
    tp = true_peak_of(x, periodic=False)
    if 16 <= len(x) and len(x) + PLAYED_SILENCE <= (1 << 21):
        tp = max(tp, _periodic_peak(np.concatenate([x, np.zeros(PLAYED_SILENCE)])))
    return float(tp)

def noise(kind: str, dbv: float, fs: int, n: int, f_lo: float, f_hi: float, seed: Optional[int] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Gaussian noise for a frequency response: "Pink" (equal energy per octave, falling 3 dB an octave) or "White"
    (equal per hertz), only between f_lo and f_hi, scaled so its peaks reach a sine's at `dbv` and no further: its RMS
    is then 10 dB under `dbv` (a sine's crest factor is 3 dB, this noise's 13). Returns (the whole buffer, lead-in and
    tail included; the n-frame block the analysis uses), like log_sweep."""
    lead = lead_frames(fs)
    total = n + 2 * lead
    if not 0 < f_lo < f_hi:
        raise ValueError("noise band: f_lo must be below f_hi")
    rng = np.random.default_rng(seed)
    f = np.fft.rfftfreq(total, 1 / fs)
    shape = ((f >= f_lo) & (f <= f_hi)).astype(float)
    if kind == "Pink":
        shape = shape / np.sqrt(np.maximum(f, f_lo))
    x = np.fft.irfft((rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f))) * shape, total)
    x = x / np.sqrt(np.mean(x ** 2))
    # Clipped at its samples alone, the noise's reconstruction overshot them by up to 1.6 dB (the clipped corners ring),
    # so it is clipped on an oversampled copy and band-limited back, twice, then held at its true peak
    for _ in range(NOISE_CLIP_ROUNDS):
        y = _oversampled(x, PEAK_OVERSAMPLE)
        y = np.clip(y, -NOISE_CREST, NOISE_CREST)
        Y = np.fft.rfft(y) / PEAK_OVERSAMPLE
        x = np.fft.irfft(Y[:total // 2 + 1], total)
    x = x * np.sqrt(2) * 10 ** (dbv / 20) / NOISE_CREST
    tp = true_peak_of(x, periodic=False)
    want = np.sqrt(2) * 10 ** (dbv / 20)
    if tp > want:
        x = x * (want / tp)
    return x, x[lead:lead + n].copy()


PERIODIC_CREST = 3.2                  # periodic noise's crest is brought down to this (10 dB) over its fixed spectrum ...
PERIODIC_CREST_ROUNDS = 6             # ... in this many rounds of clip-and-restore


def periodic_noise(kind: str, dbv: float, fs: int, period: int, f_lo: float, f_hi: float, count: int, n: int,
                   seed: Optional[int] = None, tries: int = 4) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Periodic random noise, as a two-channel FFT analyzer plays it: `count` noises, each `period` frames long and
    played twice over, the first time for the device to settle and the second to be read. Each has every bin of a
    period-long FFT between f_lo and f_hi at the same level ("White") or falling 3 dB an octave ("Pink"), with random
    phases, and nothing between the bins: read a period at a time with no window, it leaks nowhere and its spectrum
    is exact. A new noise for each reading lets what isn't the response (hum, noise, distortion) average out, which
    the same noise every period would not do for hum nearly in step with it. Of `tries` draws for each, the one with
    the lowest crest factor is kept, scaled so its peaks reach a sine's at `dbv` and no further (no clipping: that
    would put energy between the bins); the buffer as played, its steps from one noise to the next included, is then
    held to that peak too (played_peak). Returns (the whole buffer, lead-in and tail included, n frames between them
    from the first period on; the n-frame block the analysis uses; the noises, count x period)."""
    if not 0 < f_lo < f_hi:
        raise ValueError("noise band: f_lo must be below f_hi")
    rng = np.random.default_rng(seed)
    f = np.fft.rfftfreq(period, 1 / fs)
    mag = ((f >= f_lo) & (f <= f_hi)).astype(float)
    if kind == "Pink":
        mag = mag / np.sqrt(np.maximum(f, f_lo))
    peak = np.sqrt(2) * 10 ** (dbv / 20)
    noises = np.empty((count, period))
    for k in range(count):
        best = None
        for _ in range(max(1, tries)):
            x = np.fft.irfft(mag * np.exp(2j * np.pi * rng.random(len(f))), period)
            # the crest brought down to PERIODIC_CREST over the fixed spectrum: clipped in time, the magnitudes restored
            # (the phases are what change), a few times over: the noises of one run then share one RMS within a few
            # tenths of a dB (they differed by 1.1-1.6 dB, so a level-dependent device saw a varying drive)
            for _ in range(PERIODIC_CREST_ROUNDS):
                rms = float(np.sqrt(np.mean(x ** 2)))
                x = np.clip(x, -PERIODIC_CREST * rms, PERIODIC_CREST * rms)
                X = np.fft.rfft(x)
                x = np.fft.irfft(mag * np.exp(1j * np.angle(X)), period)
            crest = float(true_peak_of(x) / np.sqrt(np.mean(x ** 2)))
            if best is None or crest < best[0]:
                best = (crest, x)
        noises[k] = best[1] / true_peak_of(best[1]) * peak        # the loop's true peak reaches the sine's, not its samples
    lead = lead_frames(fs)
    body = np.repeat(noises, 2, axis=0).ravel()                     # each noise twice: settle, then read
    full = np.zeros(n + 2 * lead)
    m = min(len(body), n + lead)
    full[lead:lead + m] = body[:m]
    # the lead-in already the first noise, in step (round and round when the lead-in is longer than a period, 4096
    # frames at 192 kHz: left silent, the noise started off zero there, and a step rings past the peak)
    full[:lead] = noises[0][np.arange(-lead, 0) % period]
    # where one noise gives way to the next, and where the buffer stops, the waveform steps and rings past the noises'
    # own peaks (by 5 %, 0.45 dB, at one step of a pink draw of 4096 frames x 16); the whole is held so its peaks stay
    # at the sine's
    tp = played_peak(fade_ends(full, fs))            # as played: record_waveform fades the ends
    if tp > peak:
        full *= peak / tp
        noises *= peak / tp
    return full, full[lead:lead + n].copy(), noises


def log_sweep(f1: float, f2: float, dbv: float, fs: int, n: int, margin: int = 2048,
              fade_s: float = 0.005, shape=None) -> Tuple[np.ndarray, np.ndarray]:
    """An exponential sine sweep from f1 to f2 at `dbv` (RMS), placed inside the analysed block with `margin` silent
    frames at each end, so the response (1 ms late) stays inside the block. Returns (the whole buffer, lead-in and
    tail included; the block's own stimulus, n frames, for deconvolution). shape: a function of frequency giving a
    gain in dB, applied to the sweep as it passes each frequency (the inverse RIAA curve, for a phono stage's input);
    `dbv` is then the level where the shape is 0 dB."""
    lead = lead_frames(fs)
    length = n - 2 * margin
    if length <= 0 or not 0 < f1 < f2 < fs / 2:
        raise ValueError("sweep does not fit: check n, margin, f1 and f2")
    t = np.arange(length) / fs
    T = length / fs
    k = np.log(f2 / f1)
    sweep = np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f1 * T / k * (np.exp(t * k / T) - 1))
    if shape is not None:
        sweep = sweep * 10 ** (np.asarray(shape(f1 * np.exp(t * k / T)), dtype=float) / 20)
    m = min(int(fade_s * fs), length // 2)
    if m > 0:                                     # no fade at all is allowed: the sweep then starts abruptly
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
        sweep[:m] *= ramp
        sweep[-m:] *= ramp[::-1]
    block = np.zeros(n)
    block[margin:margin + length] = sweep
    full = np.concatenate([np.zeros(lead), block, np.zeros(lead)])
    return full, block


# -- any signal, as one loop to play round and round (QA403.live(waveform=...)) ------------------------------------------------
LOOP_KINDS = ("Sine", "Square", "Triangle", "Sawtooth", "Two tones", "White noise", "Pink noise", "Burst", "AM", "FM")


def loop_wave(kind: str, fs: int, n: int, f: float = 1000.0, f2: float = 7000.0, ratio: float = 1.0, on: int = 10,
              period: int = 100, down_db: Optional[float] = None, mod_hz: float = 100.0, depth: float = 50.0,
              deviation: float = 100.0, seed: int = 11, noise_top_hz: Optional[float] = None) -> Tuple[np.ndarray, Optional[float]]:
    """(one loop of the signal with its peak at 1, its fundamental in Hz or None). Tones are bin-centred for an
    n-frame block and the loop is n frames, so it repeats exactly once a block; a burst's loop is one burst period
    (`on` cycles at full level in every `period`, `down_db` lower between, None: silent between), a whole number of
    frames to the cycle. Square, triangle and sawtooth are built from their harmonics below 0.45 x the rate, so they
    don't alias. Noise is every bin from 20 Hz to 0.45 x the rate with random phases: white, or pink (3 dB an octave
    down), the same each time round. AM: `depth` percent at `mod_hz`; FM: `deviation` Hz at `mod_hz`. Two tones: f and
    f2, the first `ratio` times the second."""
    t = np.arange(n) / fs
    fc = bin_centred(f, fs, n)
    top = 0.45 * fs
    hz: Optional[float] = fc
    if kind == "Sine":
        x = np.sin(2 * np.pi * fc * t)
    elif kind in ("Square", "Triangle", "Sawtooth"):
        x = np.zeros(n)
        k = 1
        while k * fc < top:
            if kind == "Square" and k % 2:
                x += np.sin(2 * np.pi * k * fc * t) / k
            elif kind == "Triangle" and k % 2:
                x += (-1) ** ((k - 1) // 2) * np.sin(2 * np.pi * k * fc * t) / (k * k)
            elif kind == "Sawtooth":
                x += (-1) ** (k + 1) * np.sin(2 * np.pi * k * fc * t) / k
            k += 1
    elif kind == "Two tones":
        x = ratio * np.sin(2 * np.pi * fc * t) + np.sin(2 * np.pi * bin_centred(f2, fs, n) * t)
    elif kind in ("White noise", "Pink noise"):
        if noise_top_hz:
            top = min(top, float(noise_top_hz))     # the band's top: at 192 kHz white noise to 0.45 fs put 77 % of its power above 20 kHz
        rng = np.random.default_rng(seed)
        ks = np.arange(max(1, int(math.ceil(20.0 * n / fs))), int(top * n / fs) + 1)
        spec = np.zeros(n // 2 + 1, dtype=complex)
        spec[ks] = np.exp(2j * np.pi * rng.random(len(ks))) * (1.0 if kind == "White noise" else 1 / np.sqrt(ks))
        x = np.fft.irfft(spec, n)
        hz = None
    elif kind == "Burst":
        spc = max(4, int(round(fs / f)))           # a whole number of frames to the cycle
        hz = fs / spc
        k = np.arange(period * spc)
        x = np.sin(2 * np.pi * k / spc) * np.where(k < on * spc, 1.0, 0.0 if down_db is None else 10 ** (-abs(down_db) / 20))
    elif kind == "AM":
        fm = bin_centred(mod_hz, fs, n)
        x = (1 + depth / 100.0 * np.sin(2 * np.pi * fm * t)) * np.sin(2 * np.pi * fc * t)
    elif kind == "FM":
        fm = bin_centred(mod_hz, fs, n)
        x = np.sin(2 * np.pi * fc * t - deviation / fm * np.cos(2 * np.pi * fm * t))
    else:
        raise ValueError(f"signal {kind!r}: one of {', '.join(LOOP_KINDS)}")
    peak = true_peak_of(x)                        # the loop repeats exactly: its peak between samples is known exactly
    return (x / peak if peak > 0 else x), hz


def read_wav(path, max_seconds: float = 120.0) -> Tuple[np.ndarray, np.ndarray, int]:
    """(left, right, sample rate) from a WAVE file, as fractions of full scale: PCM 16, 24 or 32 bits, or 32-bit float;
    one channel goes to both. At most max_seconds of it."""
    import struct
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAVE file")
    pos, fmt, body = 12, None, None
    while pos + 8 <= len(data):
        tag, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if tag == b"fmt ":
            fmt = struct.unpack("<HHIIHH", data[pos + 8:pos + 24])
            if fmt[0] == 0xFFFE and size >= 26:    # extensible: the real format is in the sub-format's first two bytes
                fmt = (struct.unpack("<H", data[pos + 32:pos + 34])[0],) + fmt[1:]
        elif tag == b"data":
            body = data[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)
    if fmt is None or body is None:
        raise ValueError("no fmt or data chunk")
    code, chans, rate, _, _, bits = fmt
    if chans < 1 or chans > 8:
        raise ValueError(f"{chans} channels")
    if code == 3 and bits == 32:
        x = np.frombuffer(body[:len(body) // 4 * 4], dtype="<f4").astype(float)
    elif code == 1 and bits == 16:
        x = np.frombuffer(body[:len(body) // 2 * 2], dtype="<i2").astype(float) / 32768.0
    elif code == 1 and bits == 32:
        x = np.frombuffer(body[:len(body) // 4 * 4], dtype="<i4").astype(float) / 2147483648.0
    elif code == 1 and bits == 24:
        b = np.frombuffer(body[:len(body) // 3 * 3], dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(float) / 8388608.0
    else:
        raise ValueError(f"format {code}, {bits} bits: PCM 16, 24 or 32 bits or 32-bit float")
    x = x[:len(x) // chans * chans].reshape(-1, chans)[:int(max_seconds * rate)]
    return x[:, 0].copy(), x[:, 1 if chans > 1 else 0].copy(), int(rate)
