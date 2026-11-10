"""Measurements on a recorded block: spectrum, level, THD, THD+N, SNR, noise.

The arithmetic matches QuantAsylum's application: run on the application's own saved samples it gives the
application's THD to 0.1 dB (tube-bench captures/2026-11-09_qa403_usb_trial/summary.txt). Conventions: levels in dBV
(0 dBV = 1 V RMS), the band 20 Hz-20 kHz unless given, DC removed before analysis."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple

import numpy as np

# Half-width, in bins, of a bin-centred tone's main lobe per window; harmonics and the fundamental are summed over it.
_LOBE = {"hann": 2, "flattop": 5, "rect": 1}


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
    raise ValueError(f"window {name!r}: choose hann, flattop or rect")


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


def a_weighting(f: np.ndarray) -> np.ndarray:
    """IEC 61672 A-weighting as a power gain (0 dB at 1 kHz)."""
    f2 = np.asarray(f, dtype=float) ** 2
    ra = (12194.0 ** 2 * f2 * f2) / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2))
                                     * (f2 + 12194.0 ** 2))
    return (ra * 10 ** (2.0 / 20)) ** 2


@dataclass
class ToneResult:
    level_dbv: float                       # RMS over the band
    peak_dbv: float                        # the strongest bin, as a tone level
    freq_hz: float
    thd_db: float
    thdn_db: float
    snr_db: float
    harmonics_dbc: List[Tuple[int, float]] = field(default_factory=list)   # (order, dBc), 2 .. up to the band edge

    @property
    def thd_pct(self) -> float:
        return 100 * 10 ** (self.thd_db / 20)

    @property
    def thdn_pct(self) -> float:
        return 100 * 10 ** (self.thdn_db / 20)


def analyse_tone(x: np.ndarray, fs: int, f0: float, lo: float = 20.0, hi: float = 20000.0,
                 window_name: str = "hann", weighting: str = "none") -> ToneResult:
    """THD: harmonics 2, 3 ... up to `hi`, each summed over its main lobe, against the fundamental. THD+N: everything
    in the band outside +/-10 Hz (or the main lobe, if wider) of the fundamental. SNR: the same with the harmonics
    left out. `lo` and `hi` are the band filters (for example 22 Hz and 22 kHz); weighting "A" weights everything,
    fundamental included, by the A curve before the sums (the usual way to quote an A-weighted THD+N)."""
    s = spectrum(x, fs, window_name)
    if weighting == "A":
        s = Spectrum(s.f, s.amp * np.sqrt(a_weighting(s.f)), s.pwr * a_weighting(s.f), s.fs, s.window)
    elif weighting != "none":
        raise ValueError(f"weighting {weighting!r}: choose none or A")
    lobe = _LOBE[window_name]
    band = (s.f >= lo) & (s.f <= hi)
    total = float(s.pwr[band].sum())
    ipk = np.flatnonzero(band)[np.argmax(s.amp[band])]
    k0 = int(round(f0 / s.bin_hz))
    k0 = k0 - (lobe + 1) + int(np.argmax(s.amp[k0 - lobe - 1:k0 + lobe + 2]))

    def lobe_power(k):
        return float(s.pwr[max(k - lobe, 1):k + lobe + 1].sum())

    p1 = lobe_power(k0)
    orders = range(2, int(hi / (k0 * s.bin_hz)) + 1)
    harmonics = [(h, lobe_power(h * k0)) for h in orders]
    ph = sum(p for _, p in harmonics)
    half = max(10.0, (lobe + 1) * s.bin_hz)
    notch = band & (np.abs(s.f - s.f[k0]) <= half)
    pn = float(s.pwr[notch].sum())
    return ToneResult(level_dbv=db_power(total), peak_dbv=dbv(float(s.amp[ipk])), freq_hz=float(s.f[ipk]),
                      thd_db=db_power(ph / p1), thdn_db=db_power((total - pn) / pn),
                      snr_db=db_power(pn / max(total - pn - ph, 1e-30)),
                      harmonics_dbc=[(h, db_power(p / p1)) for h, p in harmonics])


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
