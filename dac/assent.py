"""The "as sent" analysis of a PCM signal [design 5.1, T21, T22]: the signal read as the numbers it is, by the same
arithmetic the capture gets, so it can be laid over a measurement and its own lines are never read as the DAC's. The
analysis is the program's own.

- The spectrum of whole periods, with no window (dac.spectra.exact): every component sits on a bin of the period,
  nothing leaks. Per bin in dB re full scale: the RMS of the bin's line against a full-scale sine, so a sine of peak
  A (fraction of full scale) reads 20 log10 A dBFS in its bin.
- For a dithered signal the spectrum is the power average of `passes` passes, each with its own fresh dither
  (dac.model.PcmSignal.frames), as a measurement's power average sees it; a looped (undithered) signal repeats
  exactly, so one pass is all of it.
- Its own lines: every line that is not one of the signal's components (its `lines`) and stands above a floor:
  quantisation products of undithered signals, the J-test's built-in sidebands [Dunn & Dennis 1994 §2.6], a burst's
  gating. Lines are found in
  the coherent (vector) average of the passes, so dither averages away and only what repeats with the period stays.
  They carry role "own". An undithered tone's rounding error spread over most of a long period is no line: it is
  reported as a level per bin (own_spread_dbfs) and only what stands over it is listed.
- THD+N and noise in a band (AES17's passband, 20 Hz to 20 kHz, by default [AES17 3.4, 4.3]), with a weighting of
  dac.filters if asked, as dac.spectra.band_power reads any spectrum: THD+N is everything in the band that is not one
  of the signal's tones, against the tones' power; noise is everything in the band that is not one of the signal's
  components, in dBFS. [AES17 6.3.1] defines THD+N with a notch on the total output; on an exact spectrum the tone's
  own bins stand in for the notch.
  A gated signal (the polarity burst) has no THD+N; thdn_why says so, as it says why any THD+N is missing.

as_sent() gives AsSent; lines_at() complex amplitudes for vector subtraction; series() a trace for overlays;
report() the arithmetic of POST /dac/signal [design 12.6].
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _F
from dac import levels as _L
from dac import model as _M
from dac import spectra as _S

DEFAULT_BAND = (20.0, 20000.0)    # [AES17 3.4, 5.2.5]: the band of THD+N and noise, 20 Hz to the upper band-edge
# A line counts as the signal's own only above this far under a sine of one LSB peak. The exact spectrum's own
# arithmetic lies near 300 dB under full scale; the J-test's sidebands at 24 bits lie 37 dB under one LSB. This and the
# thresholds below are the program's choices.
OWN_FLOOR_UNDER_LSB_DB = 60.0
# For a dithered signal a line must also stand this far over the noise per bin of the coherent average: the largest
# of tens of thousands of bins of noise alone stands about 10 dB over their mean.
OWN_OVER_NOISE_DB = 20.0
OWN_MAX_LINES = 4096              # per channel: the strongest kept, the count of the rest recorded
# An undithered tone on co-prime cycles spreads its quantisation error over nearly every bin of its period: those
# are not lines but a floor. When more than this share of a looped signal's other bins (and at least
# OWN_SPREAD_MIN_BINS of them) stand over OWN_FLOOR_UNDER_LSB_DB, its spread is reported as a level per bin and a line
# must stand OWN_OVER_NOISE_DB over it, as over the noise of a dithered signal. A short period (the J-test's 192
# frames) keeps every line.
OWN_SPREAD_SHARE = 0.25
OWN_SPREAD_MIN_BINS = 1024
PASSES_MAX = 4096
# [design 5.3; AES17 6.2.8 a]: signals gated on and off. Their spectrum outside the tone is the gating's own, so a
# THD+N of them is no figure (a 5-in-25 burst would read +6 dB).
GATED_KINDS = frozenset({"polarity-burst"})


@lru_cache(maxsize=64)
def _median_over_mean(passes: int) -> float:
    """The median of the mean of `passes` independent exponentials (the power in a bin of noise, averaged over
    `passes` passes) over their mean: ln 2 for one pass, towards 1 for many (the gamma distribution of shape
    `passes`), by bisection on its distribution function. Plain statistics: the power of a bin of Gaussian noise is
    exponential, and the mean of p of them is gamma of shape p."""
    p = int(passes)
    k = np.arange(p, dtype=np.float64)
    lfact = np.concatenate(([0.0], np.cumsum(np.log(np.arange(1, p, dtype=np.float64)))))     # ln k!

    def cdf(x: float) -> float:                     # P(Gamma(p, 1) <= x) = 1 - e^-x sum_{k<p} x^k / k!
        lt = -x + k * math.log(x) - lfact
        m = float(lt.max())
        return 1.0 - math.exp(m) * float(np.sum(np.exp(lt - m)))

    lo, hi = 1e-12, p + 20.0 * math.sqrt(p) + 20.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if cdf(mid) < 0.5:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi) / p


def _noise_per_bin(pwr_rest: np.ndarray, passes: int) -> float:
    """The mean power per bin of one pass of noise, from the median of a power average of `passes` passes over the
    bins with no component (the median, so a few lines among them don't lift it)."""
    return float(np.median(pwr_rest)) / _median_over_mean(passes)


@dataclass
class AsSent:
    """One signal as sent: its spectrum, its own lines, THD+N and noise in the band asked, its figures and digest.

    `dbfs` is [bins, 2], column 0 left and 1 right, minus infinity in an empty bin. `thdn_db` and `noise_dbfs` are of
    `channel` (the first channel the signal drives); `by_channel` has both. None where there is no figure: no tone to
    hold THD+N against, or nothing at all in the band."""
    f: np.ndarray
    dbfs: np.ndarray
    own: List[_M.Line]
    thdn_db: Optional[float]
    noise_dbfs: Optional[float]
    figures: _M.LevelFigures
    digest: str
    channel: str = "L"
    by_channel: Dict[str, Dict[str, Optional[float]]] = field(default_factory=dict)
    band: Tuple[float, float] = DEFAULT_BAND
    weight: str = "none"
    passes: int = 1
    rate: int = 0
    period: int = 0
    own_dropped: Dict[str, int] = field(default_factory=dict)
    own_spread_dbfs: Dict[str, float] = field(default_factory=dict)   # per channel: a looped signal's spread error, per bin
    thdn_why: Optional[str] = None                                     # why thdn_db is None, in words

    def to_json(self) -> Dict[str, Any]:
        """The figures and own lines; the per-bin arrays are left out (series() carries them)."""
        return {"thdnDb": _fin(self.thdn_db), "thdnWhy": self.thdn_why, "noiseDbfs": _fin(self.noise_dbfs),
                "ownSpreadDbfs": {c: _fin(v) for c, v in self.own_spread_dbfs.items()}, "channel": self.channel,
                "byChannel": {c: {k: _fin(v) for k, v in d.items()} for c, d in self.by_channel.items()},
                "own": [l.to_json() for l in self.own], "ownDropped": dict(self.own_dropped),
                "figures": self.figures.to_json(), "digest": self.digest, "band": [float(self.band[0]),
                float(self.band[1])], "weighting": self.weight, "passes": int(self.passes), "rate": int(self.rate),
                "period": int(self.period), "bins": int(len(self.f))}


def _fin(v: Optional[float]) -> Optional[float]:
    return float(v) if v is not None and math.isfinite(float(v)) else None


def _db10(p: float) -> Optional[float]:
    return 10.0 * math.log10(p) if p > 0 and math.isfinite(p) else None


def _bins_of(sig, channel: str, roles: Optional[Sequence[str]] = None) -> List[int]:
    """The bins of the period the signal's own components (its lines, of the roles given) occupy on a channel."""
    out = []
    for l in sig.lines:
        if l.channel != channel or (roles is not None and l.role not in roles):
            continue
        if l.cycles > 0:
            out.append(int(l.cycles))
        else:
            u = l.freq * sig.period / sig.spec.rate
            if abs(u - round(u)) < 1e-6:
                out.append(int(round(u)))
    return out


def _driven(sig) -> List[str]:
    return [c for c in "LR" if c in sig.spec.channels]


def as_sent(sig, band: Tuple[float, float] = DEFAULT_BAND, weight: str = "none", passes: int = 1) -> AsSent:
    """The signal as the numbers it is (see the module's docstring). `passes` counts for dithered signals only."""
    if not isinstance(sig, _M.PcmSignal):
        raise ValueError("as_sent reads a PCM signal (dac.model.PcmSignal)")
    lo, hi = float(band[0]), float(band[1])
    if not (0.0 <= lo < hi):
        raise ValueError(f"a band runs from a lower to a higher frequency, not {lo!r} to {hi!r} Hz")
    if weight not in _F.WEIGHTINGS:
        raise ValueError(f"weighting {weight!r}: choose one of {', '.join(_F.WEIGHTINGS)}")
    if isinstance(passes, bool) or int(passes) != passes or not 1 <= int(passes) <= PASSES_MAX:
        raise ValueError(f"passes must be a whole number from 1 to {PASSES_MAX}, not {passes!r}")
    passes = 1 if sig.looped else int(passes)
    rate, n = int(sig.spec.rate), int(sig.period)
    fs = _L.full_scale(sig.spec.bits)

    pwr = np.zeros((n // 2 + 1, 2))
    coh = np.zeros((n // 2 + 1, 2), dtype=complex)
    spec0: Optional[_S.Spec] = None
    for p in range(passes):
        x = np.asarray(sig.codes if p == 0 else sig.frames(p * n, n), dtype=np.float64) / fs
        for c in range(2):
            sp = _S.exact(x[:, c], rate)
            spec0 = spec0 or sp
            pwr[:, c] += sp.pwr
        coh += np.fft.rfft(x, axis=0)
    pwr /= passes
    coh /= passes
    f = spec0.f
    with np.errstate(divide="ignore"):
        dbfs = 10.0 * np.log10(2.0 * pwr)

    # coherent amplitudes and phases (Line's convention: peak, cosine phase at frame 0)
    amp = 2.0 * np.abs(coh) / n
    amp[0] *= 0.5
    if n % 2 == 0:
        amp[-1] *= 0.5
    phase = np.angle(coh)

    own: List[_M.Line] = []
    dropped: Dict[str, int] = {}
    spread: Dict[str, float] = {}
    gated = sig.spec.kind in GATED_KINDS
    by: Dict[str, Dict[str, Optional[float]]] = {}
    floor_amp = 10.0 ** (-OWN_FLOOR_UNDER_LSB_DB / 20.0) / fs
    wname = None if weight == "none" else weight
    for c, name in enumerate("LR"):
        comp = set(_bins_of(sig, name))
        tones = set(_bins_of(sig, name, roles=("tone",)))
        thr = floor_amp
        rest = np.ones(len(f), dtype=bool)
        rest[list(b for b in comp if b < len(f))] = False
        n_rest = int(np.count_nonzero(rest))
        if not sig.looped and n_rest:
            # noise per bin of one pass, then that of the coherent average of `passes`
            noise_pwr = _noise_per_bin(pwr[rest, c], passes) / passes
            thr = max(thr, math.sqrt(2.0 * noise_pwr * 10.0 ** (OWN_OVER_NOISE_DB / 10.0)))
        elif (sig.looped and n_rest >= OWN_SPREAD_MIN_BINS
              and np.count_nonzero(rest & (amp[:, c] > floor_amp)) > OWN_SPREAD_SHARE * n_rest):
            # quantisation error spread over the period: its level per bin, taken as noise is, and lines stand over
            # it. Per bin it fills: a tone's error has the half-wave symmetry of the tone and leaves half the bins
            # empty, so the median of all of them would be nothing.
            spread_pwr = _noise_per_bin(pwr[rest & (amp[:, c] > floor_amp), c], 1)
            if spread_pwr > 0:
                spread[name] = 10.0 * math.log10(2.0 * spread_pwr)
                thr = max(thr, math.sqrt(2.0 * spread_pwr * 10.0 ** (OWN_OVER_NOISE_DB / 10.0)))
        cand = [k for k in np.nonzero(amp[:, c] > thr)[0].tolist() if k not in comp]
        if len(cand) > OWN_MAX_LINES:
            cand.sort(key=lambda k: -amp[k, c])
            dropped[name] = len(cand) - OWN_MAX_LINES
            cand = sorted(cand[:OWN_MAX_LINES])
        for k in cand:
            own.append(_M.Line(freq=float(f[k]), cycles=int(k), amp=float(amp[k, c]), phase=float(phase[k, c]),
                               channel=name, role="own", order=1))

        sp = replace(spec0, pwr=pwr[:, c].copy(), amp=np.sqrt(pwr[:, c] * spec0.nbw_bins), averages=passes,
                     effective_averages=float(passes))
        p_tone = float(sum(pwr[k, c] for k in tones if k < len(f)))
        no_tone = pwr[:, c].copy()
        no_tone[[k for k in tones if k < len(f)]] = 0.0
        no_comp = pwr[:, c].copy()
        no_comp[[k for k in comp if k < len(f)]] = 0.0
        p_dist = _S.band_power(replace(sp, pwr=no_tone), lo, min(hi, rate / 2.0), weight=wname)
        p_noise = _S.band_power(replace(sp, pwr=no_comp), lo, min(hi, rate / 2.0), weight=wname)
        thdn = _db10(p_dist / p_tone) if p_tone > 0 and not gated else None
        noise = _db10(2.0 * p_noise)
        by[name] = {"thdnDb": thdn, "noiseDbfs": noise}

    ch = (_driven(sig) or ["L"])[0]
    why = None
    if gated:
        why = "A gated tone has no THD+N: its spectrum beside the tone is the gating's own."
    elif by[ch]["thdnDb"] is None:
        why = "No tone to hold THD+N against." if not any(l.role == "tone" for l in sig.lines) else \
            "Nothing in the band to read."
    return AsSent(f=f, dbfs=dbfs, own=own, thdn_db=by[ch]["thdnDb"], noise_dbfs=by[ch]["noiseDbfs"],
                  figures=sig.figures, digest=sig.digest, channel=ch, by_channel=by, band=(lo, hi), weight=weight,
                  passes=passes, rate=rate, period=n, own_dropped=dropped, own_spread_dbfs=spread, thdn_why=why)


def lines_at(sig, freqs: Sequence[float], channel: str = "L") -> np.ndarray:
    """Complex amplitudes (fraction of full scale) of the signal as sent at the frequencies given, one period, for
    vector subtraction: the component there is |c| cos(2 pi f n / rate + arg c), so |c| is its peak and arg c its
    cosine phase at frame 0, as dac.model.Line has them. A looped signal is read from its codes; a dithered one from
    its ideal, which is the codes' expectation (triangular dither takes the quantiser's error to mean zero). A
    frequency off the period's bins is read at that frequency all the same (a single-bin transform)."""
    if channel not in ("L", "R"):
        raise ValueError(f"channel is 'L' or 'R', not {channel!r}")
    c = "LR".index(channel)
    fs = _L.full_scale(sig.spec.bits)
    src = sig.codes if sig.looped else sig.ideal
    x = np.asarray(src, dtype=np.float64)[:, c] / fs
    n = len(x)
    rate = float(sig.spec.rate)
    idx = np.arange(n, dtype=np.float64)
    out = np.zeros(len(freqs), dtype=complex)
    for i, fr in enumerate(freqs):
        fr = float(fr)
        if not (0.0 <= fr <= rate / 2.0):
            raise ValueError(f"a frequency from 0 Hz to half the rate, not {fr!r}")
        u = fr * n / rate
        if abs(u - round(u)) < 1e-9:
            k = int(round(u))
            ph = 2.0 * np.pi * ((k * np.arange(n, dtype=np.int64)) % n) / n
        else:
            ph = 2.0 * np.pi * fr * idx / rate
        X = np.sum(x * np.exp(-1j * ph))
        edge = fr == 0.0 or (n % 2 == 0 and abs(u - n / 2) < 1e-9)
        out[i] = X / n if edge else 2.0 * X / n
    return out


def series(a: AsSent, view: str, channel: str = "L") -> _M.Series:
    """The spectrum as sent as a trace of role "as sent", for laying over a measurement; an empty bin is None."""
    if channel not in ("L", "R"):
        raise ValueError(f"channel is 'L' or 'R', not {channel!r}")
    col = a.dbfs[:, "LR".index(channel)]
    y = [float(v) if math.isfinite(v) else None for v in col.tolist()]
    side = "left" if channel == "L" else "right"
    return _M.Series(key=f"asSent{channel}", label=f"As sent, {side}", view=view, x=[float(v) for v in a.f.tolist()],
                     y=y, x_unit="Hz", y_unit="dBFS", channel=channel, kind="line", log_x=False, role="as sent")


def own_series(a: AsSent, view: str, channel: str = "L") -> _M.Series:
    """The signal's own lines on a channel as stems of role "as sent", in dBFS, so none is read as the DAC's."""
    ls = [l for l in a.own if l.channel == channel]
    side = "left" if channel == "L" else "right"
    return _M.Series(key=f"asSentOwn{channel}", label=f"The signal's own lines, {side}", view=view,
                     x=[float(l.freq) for l in ls], y=[20.0 * math.log10(l.amp) for l in ls], x_unit="Hz",
                     y_unit="dBFS", channel=channel, kind="stem", log_x=False, role="as sent")


def report(spec_or_json, band: Tuple[float, float] = DEFAULT_BAND, weight: str = "none", passes: int = 1,
           max_own: int = 64) -> Dict[str, Any]:
    """The arithmetic of POST /dac/signal [design 12.6]: a signal description (a SignalSpec or its JSON) made by the
    library (its refusals included) and analysed as sent, no hardware. The signal's description, period, components, the
    four level figures, notes, rounding and digest, then THD+N, noise and the strongest `max_own` own lines."""
    from dac import signals as _signals
    s = spec_or_json if isinstance(spec_or_json, _M.SignalSpec) else _M.SignalSpec.from_json(dict(spec_or_json))
    sig = _signals.make(s)
    a = as_sent(sig, band=band, weight=weight, passes=passes)
    out = sig.to_json()
    aj = a.to_json()
    own = sorted(a.own, key=lambda l: -l.amp)
    aj["ownCount"] = len(a.own)
    aj["own"] = [dict(l.to_json(), dbfs=20.0 * math.log10(l.amp)) for l in own[:max(0, int(max_own))]]
    out["asSent"] = aj
    return out
