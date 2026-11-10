"""Measurements on a recorded block: spectrum, level, THD, THD+N, SNR, noise.

The arithmetic matches QuantAsylum's application: run on the application's own saved samples it gives the
application's THD to 0.1 dB (tube-bench captures/2026-11-09_qa403_usb_trial/summary.txt). Conventions: levels in dBV
(0 dBV = 1 V RMS), the band 20 Hz-20 kHz unless given, DC removed before analysis."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

# Half-width, in bins, of a bin-centred tone's main lobe per window; harmonics and the fundamental are summed over it.
_LOBE = {"rect": 1, "bartlett": 2, "hamming": 2, "hann": 2, "blackmanharris": 4, "flattop": 5}
WINDOWS = tuple(_LOBE)                       # the first five are QuantAsylum's list; Blackman-Harris is ours


def window(name: str, n: int) -> np.ndarray:
    """Periodic windows (the FFT convention)."""
    k = 2 * np.pi * np.arange(n) / n
    if name == "hann":
        return 0.5 - 0.5 * np.cos(k)
    if name == "flattop":
        a = (0.21557895, 0.41663158, 0.277263158, 0.083578947, 0.006947368)
        return a[0] - a[1] * np.cos(k) + a[2] * np.cos(2 * k) - a[3] * np.cos(3 * k) + a[4] * np.cos(4 * k)
    if name == "rect":
        return np.ones(n)
    if name == "bartlett":
        return 1 - np.abs(2 * np.arange(n) / n - 1)
    if name == "hamming":
        return 0.54 - 0.46 * np.cos(k)
    if name == "blackmanharris":
        return 0.35875 - 0.48829 * np.cos(k) + 0.14128 * np.cos(2 * k) - 0.01168 * np.cos(3 * k)
    raise ValueError(f"window {name!r}: choose one of {WINDOWS}")


@dataclass
class Spectrum:
    f: np.ndarray            # Hz
    amp: np.ndarray          # volts RMS that a bin-centred tone in this bin would have
    pwr: np.ndarray          # volts squared per bin: sums over a band give the band's power
    fs: int
    window: str

    @property
    def bin_hz(self) -> float:
        return float(self.f[1])


def spectrum(x: np.ndarray, fs: int, window_name: str = "hann") -> Spectrum:
    x = np.asarray(x, dtype=float)
    n = len(x)
    w = window(window_name, n)
    mag = np.abs(np.fft.rfft((x - x.mean()) * w)) / (n / 2) / np.sqrt(2)
    return Spectrum(np.fft.rfftfreq(n, 1 / fs), mag / w.mean(), mag ** 2 / np.mean(w ** 2), fs, window_name)


def dbv(volts: float) -> float:
    return 20 * np.log10(volts) if volts > 0 else float("-inf")


def db_power(ratio: float) -> float:
    return 10 * np.log10(ratio) if ratio > 0 else float("-inf")


def band_power(s: Spectrum, lo: float = 20.0, hi: float = 20000.0) -> float:
    m = (s.f >= lo) & (s.f <= hi)
    return float(s.pwr[m].sum())


def c_weighting(f: np.ndarray) -> np.ndarray:
    """IEC 61672 C-weighting as a power gain (0 dB at 1 kHz): nearly flat from 31.5 Hz to 8 kHz, so unlike A it keeps
    hum in the reading."""
    f2 = np.asarray(f, dtype=float) ** 2
    rc = (12194.0 ** 2 * f2) / ((f2 + 20.6 ** 2) * (f2 + 12194.0 ** 2))
    return (rc * 10 ** (0.06 / 20)) ** 2


def weighting_gain(name: str, f: np.ndarray) -> np.ndarray:
    if name == "none":
        return np.ones_like(np.asarray(f, dtype=float))
    if name == "A":
        return a_weighting(f)
    if name == "C":
        return c_weighting(f)
    raise ValueError(f"weighting {name!r}: choose none, A or C")


def average_spectra(blocks, fs: int, window_name: str = "hann", mode: str = "power") -> Spectrum:
    """One spectrum from several equal blocks. "power" averages the bins' power: the noise floor keeps its level but
    the grass gets steadier, about sqrt(n) less scatter. "sync" averages the blocks in time first: anything repeating
    with the block (the analyzer's own tone and its harmonics, bin-centred) stays and random noise falls by 10*log10(n)
    dB, which can lift harmonics out of the noise. Sync needs the stimulus locked to the blocks, as the analyzer's own
    generator is."""
    blocks = [np.asarray(b, dtype=float) for b in blocks]
    if not blocks or any(len(b) != len(blocks[0]) for b in blocks):
        raise ValueError("average_spectra needs one or more blocks of equal length")
    if mode == "sync":
        return spectrum(np.mean(blocks, axis=0), fs, window_name)
    if mode != "power":
        raise ValueError(f"mode {mode!r}: choose power or sync")
    specs = [spectrum(b, fs, window_name) for b in blocks]
    pwr = np.mean([sp.pwr for sp in specs], axis=0)
    amp = np.sqrt(np.mean([sp.amp ** 2 for sp in specs], axis=0))
    return Spectrum(specs[0].f, amp, pwr, fs, window_name)


def a_weighting(f: np.ndarray) -> np.ndarray:
    """IEC 61672 A-weighting as a power gain (0 dB at 1 kHz)."""
    f2 = np.asarray(f, dtype=float) ** 2
    ra = (12194.0 ** 2 * f2 * f2) / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2))
                                     * (f2 + 12194.0 ** 2))
    return (ra * 10 ** (2.0 / 20)) ** 2


@dataclass
class ToneResult:
    level_dbv: float                       # RMS over the band, with the whole fundamental even at a band edge
    peak_dbv: float                        # the strongest bin, as a tone level
    freq_hz: float
    thd_db: float
    thdn_db: float
    snr_db: float
    harmonics_dbc: List[Tuple[int, float]] = field(default_factory=list)   # (order, dBc), 2 .. up to the band edge
    fundamental_dbv: float = float("nan")  # the fundamental alone (its main lobe): what a gain or response reading uses

    @property
    def thd_pct(self) -> float:
        return 100 * 10 ** (self.thd_db / 20)

    @property
    def thdn_pct(self) -> float:
        return 100 * 10 ** (self.thdn_db / 20)


def analyse_tone(x: np.ndarray, fs: int, f0: float, lo: float = 20.0, hi: float = 20000.0,
                 window_name: str = "hann", weighting: str = "none", max_harmonic: Optional[int] = None) -> ToneResult:
    """THD: harmonics 2, 3 ... up to `hi` (or `max_harmonic`, if lower), each summed over its main lobe, against the
    fundamental. THD+N: everything in the band outside +/-10 Hz (or the main lobe, if wider) of the fundamental. SNR:
    the same with the harmonics left out. `lo` and `hi` are the band filters (for example 22 Hz and 22 kHz); weighting
    "A" or "C" weights everything, fundamental included, before the sums (the usual way to quote a weighted THD+N)."""
    return analyse_tone_spectrum(spectrum(x, fs, window_name), f0, lo, hi, weighting, max_harmonic)


def analyse_tone_spectrum(s: Spectrum, f0: float, lo: float = 20.0, hi: float = 20000.0, weighting: str = "none",
                          max_harmonic: Optional[int] = None) -> ToneResult:
    """analyse_tone on a spectrum already taken, for example an averaged one (average_spectra)."""
    window_name = s.window
    if weighting != "none":
        g = weighting_gain(weighting, s.f)
        s = Spectrum(s.f, s.amp * np.sqrt(g), s.pwr * g, s.fs, s.window)
    lobe = _LOBE[window_name]
    band = (s.f >= lo) & (s.f <= hi)
    ipk = np.flatnonzero(band)[np.argmax(s.amp[band])]
    k0 = int(round(f0 / s.bin_hz))
    a = max(k0 - lobe - 1, 1)                     # near DC a wide window's search would start below bin 1
    k0 = a + int(np.argmax(s.amp[a:k0 + lobe + 2]))

    def lobe_power(k):
        return float(s.pwr[max(k - lobe, 1):k + lobe + 1].sum())

    p1 = lobe_power(k0)
    top = int(hi / (k0 * s.bin_hz))
    orders = range(2, (min(top, max_harmonic) if max_harmonic else top) + 1)
    if k0 <= 2 * lobe:
        # The fundamental is so few bins up that H2's lobe overlaps its own: no harmonic can be told apart from the
        # fundamental (a 17.6 Hz tone in an 8k FFT read THD -7.8 dB before this). THD reads nothing; THD+N stands.
        orders = range(0)
    harmonics = [(h, lobe_power(h * k0)) for h in orders]
    ph = sum(p for _, p in harmonics)
    half = max(10.0, (lobe + 1) * s.bin_hz)
    # The band filters limit the noise, not the tone: the fundamental counts in full even when its lobe crosses a band
    # edge (a 20.5 Hz tone read with a 20 Hz edge lost two Hann bins, 0.8 dB, before this).
    notch = (np.abs(s.f - s.f[k0]) <= half) & (s.f > 0)
    pn = float(s.pwr[notch].sum())
    rest = float(s.pwr[band & ~notch].sum())
    return ToneResult(level_dbv=db_power(pn + rest), peak_dbv=dbv(float(s.amp[ipk])), freq_hz=float(s.f[ipk]),
                      thd_db=db_power(ph / p1), thdn_db=db_power(rest / pn),
                      snr_db=db_power(pn / max(rest - ph, 1e-30)),
                      harmonics_dbc=[(h, db_power(p / p1)) for h, p in harmonics], fundamental_dbv=db_power(p1))


@dataclass
class NoiseLine:
    freq_hz: float
    level_dbv: float
    above_noise_db: float                  # against the median of the bins within 30 Hz


@dataclass
class NoiseResult:
    rms_dbv: float
    a_weighted_dbv: float
    dc_v: float
    lines: List[NoiseLine] = field(default_factory=list)


def analyse_noise(x: np.ndarray, fs: int, lo: float = 20.0, hi: float = 20000.0, mains_hz: float = 60.0,
                  window_name: str = "hann") -> NoiseResult:
    """RMS noise over the band, unweighted and A-weighted, the DC offset, and the mains lines (1st to 3rd)."""
    x = np.asarray(x, dtype=float)
    s = spectrum(x, fs, window_name)
    band = (s.f >= lo) & (s.f <= hi)
    lines = []
    for h in (1, 2, 3):
        f = h * mains_hz
        near = np.abs(s.f - f) <= 2.0
        around = (np.abs(s.f - f) <= 30.0) & (np.abs(s.f - f) > 3.0)
        if not near.any() or not around.any():
            continue
        level = dbv(float(s.amp[near].max()))
        floor = float(np.median(20 * np.log10(np.maximum(s.amp[around], 1e-15))))
        lines.append(NoiseLine(f, level, level - floor))
    return NoiseResult(rms_dbv=db_power(float(s.pwr[band].sum())),
                       a_weighted_dbv=db_power(float((s.pwr * a_weighting(s.f))[band].sum())),
                       dc_v=float(x.mean()), lines=lines)


@dataclass
class FrequencyResponse:
    f: np.ndarray                  # Hz, log-spaced band centres
    gain_db: np.ndarray            # response / stimulus
    phase_deg: np.ndarray          # after removing the measured delay
    delay_frames: float            # output-to-input delay: whole frames from the impulse response, plus the fraction
                                   # from the phase slope


def frequency_response(stimulus: np.ndarray, response: np.ndarray, fs: int, f_lo: float = 20.0,
                       f_hi: float = 20000.0, per_octave: int = 24) -> FrequencyResponse:
    """Gain and phase of `response` against `stimulus` (same length, the stimulus a sweep that fits inside it), by
    deconvolution, averaged over 1/`per_octave`-octave bands. The delay is removed from the phase: whole frames from
    the peak of the impulse response, then the fraction of a frame from the slope of the remaining phase between
    100 Hz and 10 kHz (on the QA403 the delay is 46.3 frames; the 0.3 alone would read as -47 degrees at 20 kHz)."""
    stimulus = np.asarray(stimulus, dtype=float)
    response = np.asarray(response, dtype=float)
    if len(stimulus) != len(response):
        raise ValueError("stimulus and response differ in length")
    n = len(stimulus)
    X, Y = np.fft.rfft(stimulus), np.fft.rfft(response - response.mean())
    f = np.fft.rfftfreq(n, 1 / fs)
    strong = np.abs(X) > np.abs(X).max() * 1e-3
    H = np.where(strong, Y / np.where(strong, X, 1), 0)
    delay = int(np.argmax(np.abs(np.fft.irfft(H, n))[: n // 2]))
    H = H * np.exp(2j * np.pi * f * delay / fs)
    fit = strong & (f >= 100) & (f <= min(10000, 0.4 * fs))
    if fit.sum() > 10:
        ph = np.unwrap(np.angle(H[fit]))
        frac = -float(np.sum(ph * f[fit]) / (2 * np.pi * np.sum(f[fit] ** 2))) * fs
        if abs(frac) < 1:
            H = H * np.exp(2j * np.pi * f * frac / fs)
            delay = delay + frac
    edges = f_lo * 2 ** (np.arange(int(np.log2(f_hi / f_lo) * per_octave) + 2) / per_octave)
    centres, gain, phase = [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (f >= a) & (f < b) & strong
        if m.sum() == 0:
            continue
        h = H[m].mean()
        centres.append(np.sqrt(a * b))
        gain.append(20 * np.log10(np.abs(h)))
        phase.append(np.degrees(np.angle(h)))
    return FrequencyResponse(np.array(centres), np.array(gain), np.array(phase), delay)
