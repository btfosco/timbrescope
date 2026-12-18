"""The inputs that don't play (0.42.0): an input whose channel doesn't play can still be fed, and fed more than the playing
one (a bridged or split output, more gain to it, a preamp before it). Wherever the program raises a level from a quiet
reading, each such input (the "idle" input) is held to the line before the louder level plays, by what it read at the
level played last:

    predicted peak = (rise in drive) x (what the stimulus puts there now) + (everything else there, once)

- "What the stimulus puts there now": for each line of the stimulus (a tone; each tone of a pair or a multitone; each
  line of a burst or a square wave, however weak), its amplitude at that input read from the bins of the line's main
  lobe in a Hann-weighted spectrum of the whole recording, at the frequency actually played: the largest of those bins
  against the lobe's own shape, raised by how far they disagree (a foreign tone near the line leaks into them unevenly,
  so it can add to the figure but not hide the line). The lines' amplitudes are summed as if every peak coincided.
- "Everything else there": the peak of what is left of the recording once the stimulus's lines are taken out of it (each
  line fitted at its frequency, its amplitude and phase from the same Hann-weighted reading, and subtracted sample by
  sample), its mean kept in, counted once and never scaled. The recording is the lines plus that residual, so after
  the rise it is at most the rise times the lines' amplitudes plus the residual's peak; a foreign tone inside a line's
  lobe is counted with the line, scaled.
- No magnitude is ever subtracted from another. A level is held only where it is louder than the one read; a reading that can't be read
  (empty, not finite, the wrong length, or clipped on that input) lets nothing louder play.

The holds only add refusals and stops: with HOLDS off, every run plays as 0.41.0 played it. What they leave to the
driver's own stop is said in docs/api.md ("Since 0.42.0")."""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

from qa403 import protocol as P
from qa403.analyzer import INPUT_PEAK_LIMIT_V, OVERLOAD_FRACTION

HOLDS = True             # the holds on the inputs that don't play; False plays as 0.41.0 did (a test's switch)
BAND_BINS = 4            # a line's band: its nearest bin and this many either side (Hann's main lobe and its neighbours)
CORE = 0.2               # the bins of the band a line itself fills: its lobe at this share of its peak or more
SPREAD = 0.5             # how much of the disagreement between those bins is added to the largest (see the module's note)
LINE_FLOOR = 1e-5        # a component of a played waveform down to -100 dB under its strongest counts as a line


def idle_of(chans: str) -> str:
    """The inputs that don't play while `chans` ("L", "R" or "LR") do: '' when both play."""
    return "".join(c for c in "LR" if c not in (chans or "LR"))


def sine_peak(dbv: float) -> float:
    """The peak of a sine of `dbv` (dBV RMS at the device): the stimulus's peak a tone's level stands for."""
    return math.sqrt(2) * 10 ** (float(dbv) / 20)


def _valid(x, n: Optional[int]) -> Optional[np.ndarray]:
    """A recording that can be read: finite, not empty, and `n` frames where a length was asked for."""
    if x is None:
        return None
    x = np.asarray(x, dtype=float)
    if x.ndim != 1 or not x.size or (n is not None and x.size != int(n)) or not bool(np.all(np.isfinite(x))):
        return None
    return x


def _clipped(qa, rec, c: str, x_in: np.ndarray) -> bool:
    """Did input `c` itself reach full scale in `rec` (x_in: its volts at the analyzer's input)? From the calibration where
    the driver gives one, else the block's own overload flag (either input)."""
    try:
        adc = qa.calibration.adc_db[rec.input_range][0 if c == "L" else 1]
        full = OVERLOAD_FRACTION * 10 ** (adc / 20) * 10 ** ((rec.input_range - 6) / 20)
        return float(np.max(np.abs(x_in))) >= full * (1 - 1e-9)
    except Exception:                                    # (no calibration to read it by)
        return bool(getattr(rec, "overloaded", False))


_KERNELS: Dict[Tuple[int, float], np.ndarray] = {}


def _kernel(m: int, delta: float) -> np.ndarray:
    """|Hann-weighted spectrum| over a line's band, for a unit sine `delta` bins off its nearest bin, on m frames."""
    key = (int(m), round(float(delta), 3))
    if key not in _KERNELS:
        k_ref = m // 4
        t = np.arange(m)
        x = np.sin(2 * np.pi * (k_ref + key[1]) * t / m)
        X = np.abs(np.fft.rfft(np.hanning(m) * x))
        if len(_KERNELS) > 256:
            _KERNELS.clear()
        _KERNELS[key] = X[k_ref - BAND_BINS:k_ref + BAND_BINS + 1]
    return _KERNELS[key]


def line_amplitudes(x: np.ndarray, fs: float, lines: Iterable[float]) -> np.ndarray:
    """Each line's amplitude in `x` (volts peak, as x is): the bins of its main lobe read against the lobe's own shape at
    the frequency played, the largest of them raised by SPREAD of how far they disagree."""
    x = np.asarray(x, dtype=float)
    m = x.size
    lines = [float(f) for f in lines if f is not None and math.isfinite(float(f)) and 0 < float(f) < fs / 2]
    if not lines or m < 2 * BAND_BINS + 2:
        return np.zeros(len(lines))
    X = np.abs(np.fft.rfft(np.hanning(m) * x))
    pos = np.array(lines) * m / float(fs)
    k0 = np.round(pos).astype(int)
    delta = np.round(pos - k0, 3)
    out = np.zeros(len(lines))
    for d in np.unique(delta):
        ker = _kernel(m, float(d))
        core = np.nonzero(ker >= CORE * ker.max())[0]
        sel = np.nonzero(delta == d)[0]
        idx = k0[sel][:, None] + (core - BAND_BINS)[None, :]
        ok = (idx >= 0) & (idx < X.size)
        ratios = np.where(ok, X[np.clip(idx, 0, X.size - 1)], 0.0) / ker[core][None, :]
        hi = np.max(np.where(ok, ratios, -np.inf), axis=1)
        lo = np.min(np.where(ok, ratios, np.inf), axis=1)
        out[sel] = np.where(np.isfinite(hi), hi + SPREAD * (hi - np.where(np.isfinite(lo), lo, hi)), 0.0)
    return out


def _fitted(x: np.ndarray, fs: float, lines: List[float]) -> np.ndarray:
    """The stimulus's lines as `x` holds them, sample by sample: each line's amplitude and phase from its Hann-weighted
    projection at its own frequency (a line on a bin, from the spectrum; where lines stand closer than 2 bins, a comb, from
    the unweighted spectrum, which doesn't spread one line into the next)."""
    m = x.size
    y = np.zeros(m)
    lines = [float(f) for f in lines if f is not None and math.isfinite(float(f)) and 0 < float(f) < fs / 2]
    if not lines:
        return y
    pos = np.array(lines) * m / float(fs)
    k0 = np.round(pos).astype(int)
    on_bin = np.abs(pos - k0) < 1e-6
    ks = np.unique(k0[on_bin])
    ks = ks[(ks > 0) & (ks < m // 2)]
    if ks.size:
        w = np.hanning(m)
        Xw = np.fft.rfft(w * x)
        gap = np.diff(ks) if ks.size > 1 else np.array([], dtype=int)
        near = np.minimum(np.r_[gap, m], np.r_[m, gap]) < 2
        Y = np.zeros(m // 2 + 1, dtype=complex)
        Y[ks] = Xw[ks] * m / w.sum()
        if near.any():
            Y[ks[near]] = np.fft.rfft(x)[ks[near]]
        y += np.fft.irfft(Y, m)
    t = np.arange(m)
    w = None
    for f in np.array(lines)[~on_bin]:
        w = np.hanning(m) if w is None else w
        e = np.exp(-2j * np.pi * f * t / fs)
        c = 2 * np.dot(w * x, e) / w.sum()
        y += np.real(c * np.conj(e))
    return y


def waveform_lines(block, fs: float) -> List[float]:
    """The lines of a played waveform `block` (one block of it, as recorded): every peak of its Hann-weighted spectrum down
    to LINE_FLOOR under the strongest, at its bin."""
    b = np.asarray(block, dtype=float)
    if b.size < 8 or not np.all(np.isfinite(b)):
        return []
    X = np.abs(np.fft.rfft(np.hanning(b.size) * b))
    top = float(X.max()) if X.size else 0.0
    if top <= 0:
        return []
    k = np.arange(1, X.size - 1)
    peak = (X[k] >= X[k - 1]) & (X[k] >= X[k + 1]) & (X[k] >= LINE_FLOOR * top)
    return [float(i) * fs / b.size for i in k[peak]]


def look(qa, rec, chans: str, peak: float, lines: Iterable[float], n: Optional[int] = None) -> dict:
    """What each input that doesn't play took in `rec`, played with a stimulus of `peak` volts peak at the device whose
    lines are `lines` (Hz, as played): {"peak", "inputs": {input: (what the stimulus put there, the peak of the rest), volts at
    the analyzer's input; None where it can't be read}, "bad": the inputs whose samples can't be read at all (empty, not
    finite, the wrong length: such a block is never kept)}."""
    ext = dict(zip("LR", getattr(qa, "ext_db", (0.0, 0.0)) or (0.0, 0.0)))
    lines = list(lines)
    inputs: Dict[str, Optional[Tuple[float, float]]] = {}
    bad: List[str] = []
    same = rec is not None and len(getattr(rec, "left", ())) == len(getattr(rec, "right", ()))
    for c in idle_of(chans):
        x = _valid(getattr(rec, "left" if c == "L" else "right", None), n) if same else None
        if x is None:
            inputs[c] = None
            bad.append(c)
            continue
        x_in = x * 10 ** (float(ext.get(c, 0.0)) / 20)
        if _clipped(qa, rec, c, x_in):
            inputs[c] = None
            continue
        a = float(np.sum(line_amplitudes(x_in, rec.fs, lines)))
        inputs[c] = (a, float(np.max(np.abs(x_in - _fitted(x_in, rec.fs, lines)))))
    return {"peak": float(peak), "inputs": inputs, "bad": bad}


def figure(seen: Optional[dict], peak: float) -> Optional[Tuple[str, Optional[float]]]:
    """Before a stimulus of `peak` volts peak at the device plays, by what the inputs that don't play read in `seen`
    (look): the first input it would put past the line, with the predicted volts there (None: its reading can't be read),
    or None where none would or the level is no louder than the one read."""
    if not HOLDS or not seen or not seen.get("inputs") or not seen.get("peak"):
        return None
    k = float(peak) / float(seen["peak"])
    if not k > 1 + 1e-12:
        return None
    for c in sorted(seen["inputs"]):
        v = seen["inputs"][c]
        if v is None:
            return c, None
        fig = k * v[0] + v[1]
        if fig > INPUT_PEAK_LIMIT_V:
            return c, fig
    return None


def unknown(seen: Optional[dict]) -> Optional[str]:
    """The first input in `seen` whose reading can't be read."""
    for c in sorted((seen or {}).get("inputs") or {}):
        if seen["inputs"][c] is None:
            return c
    return None


# -- words ---------------------------------------------------------------------------------------------------------------

def volts(v: float) -> str:
    """A figure past the line, said so that it reads past it: 40.03 V rather than 40.0 V."""
    return f"{v:.0f}" if v >= 999.5 else f"{v:.2f}" if v < INPUT_PEAK_LIMIT_V + 0.05 else f"{v:.1f}"


def unknown_words(c: str, quietest: str = "the probe") -> str:
    return (f"Timbrescope could not measure the level at IN {c}, so it cannot tell how much the test signal would put on "
            f"that input. Nothing louder than {quietest} was played.")


def refusal(what: str, c: str, v: Optional[float], quietest: str = "the probe") -> str:
    """A refusal: `what` ("20 V RMS at the device's output") would put `v` volts peak on IN c (None: not measured)."""
    if v is None:
        return unknown_words(c, quietest)
    return (f"{what[:1].upper()}{what[1:]} would put about {volts(v)} V peak on IN {c}. The limit is "
            f"{INPUT_PEAK_LIMIT_V:g} V peak. OUT {c} is off, but the signal still reaches IN {c}. Lower the level, or fit a "
            f"divider before IN {c} and enter its gain as Probe / preamp gain on the Signal path page. Nothing louder than "
            f"{quietest} was played.")


def stop_words(what: str, c: str, v: Optional[float]) -> str:
    """A sweep's or search's stop, as their stops are worded ("step 7 would put about ...")."""
    if v is None:
        return f"the level at IN {c} could not be measured, so nothing louder was played"
    return (f"{what} would put about {volts(v)} V peak on IN {c}, above the {INPUT_PEAK_LIMIT_V:g} V peak limit (OUT {c} is "
            f"off, but the signal still reaches IN {c})")


class Held(Exception):
    """Raised by Watch before a louder level would pass the line on an input that doesn't play (or follow a reading that
    can't be read): nothing was played. (input, volts or None)."""

    def __init__(self, c: str, v: Optional[float]):
        super().__init__(c, v)
        self.c, self.v = c, v


class Watch:
    """The analyzer as a measurement that steps its level sees it, with every acquisition held first by what the inputs
    that don't play read in the one before (figure) and read after (look): one that would pass the line, or follow a
    reading that can't be read, isn't played (on_held is called, then the sweep's own stop is raised). A block whose
    samples on such an input can't be read at all is not returned (nothing keeps it). `seen`: a reading to start from
    (the probe's); `played`: the loudest stimulus played, volts peak at the device."""

    def __init__(self, qa, chans: str, seen: Optional[dict] = None, stop_exc=None):
        self._qa, self.chans = qa, chans
        self.seen = seen if idle_of(chans) else None
        self.stop: Optional[Tuple[str, Optional[float]]] = None
        self.played: Optional[float] = None
        self._stop_exc = stop_exc

    def __getattr__(self, name):
        return getattr(self._qa, name)

    @property
    def active(self) -> bool:
        return HOLDS and bool(idle_of(self.chans))

    def _raise(self):
        if self._stop_exc is not None:
            raise self._stop_exc()
        raise Held(*self.stop)

    def _hold(self, peak: float) -> None:
        hit = figure(self.seen, peak) if self.active else None
        if hit is not None:
            self.stop = hit
            self._raise()

    def _after(self, rec, peak: float, lines, n: Optional[int]):
        self.played = peak if self.played is None else max(self.played, peak)
        if not self.active:
            return rec
        self.seen = look(self._qa, rec, self.chans, peak, lines, n)
        if self.seen["bad"]:
            # samples that can't be read: not returned (nothing keeps them), and nothing louder plays after them
            self.stop = (self.seen["bad"][0], None)
            self._raise()
        return rec

    def record(self, n, tone_hz=None, tone_dbv=None, **kw):
        if tone_hz is None or tone_dbv is None:
            return self._qa.record(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        peak = sine_peak(tone_dbv)
        self._hold(peak)
        rec = self._qa.record(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        return self._after(rec, peak, [getattr(rec, "tone_hz", None) or tone_hz], n)

    def record_waveform(self, n, left=None, right=None, lines=None, **kw):
        played = [np.asarray(x, dtype=float) for x in (left, right) if x is not None]
        peak = max((float(np.max(np.abs(x))) for x in played if x.size), default=0.0)
        if peak <= 0:
            return self._qa.record_waveform(n, left=left, right=right, **kw)
        self._hold(peak)
        rec = self._qa.record_waveform(n, left=left, right=right, **kw)
        if lines is None:
            from qa403 import signals
            lead = signals.lead_frames(rec.fs)
            src = played[0]
            lines = waveform_lines(src[lead:lead + n] if src.size >= lead + n else src[-n:], rec.fs)
        return self._after(rec, peak, lines, None if kw.get("keep_all") else n)
