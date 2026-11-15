"""Stepped sweeps: the generator steps through a list of frequencies or levels and every step is measured as a steady
tone. Slower than a log sweep (chirp), but each point also gives THD, THD+N and SNR; a device gets time to settle at
every step (output transformers, coupling capacitors, limiters); and a level sweep can stop before the device clips.
The same idea as the APx500's stepped sweeps and QuantAsylum's AMP FR+, THD vs Frequency and THD vs Level tests.

Levels are at the device, as everywhere in this package, and the caller arms the output after the hookup check; a
sweep that would go above the ceiling is refused before anything plays."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from . import protocol as P
from .errors import AboveCeiling, NotArmed
from .measure import analyse_tone, analyse_tone_spectrum, average_spectra, window

# The analyzer's own output-to-input delay, frames, by sample rate, removed from phase readings so a straight loopback
# reads 0 degrees. 48 kHz: 46.3035 (L) and 46.3037 (R) frames from the log sweeps of 9 Nov 2026
# (captures/2026-11-09_balanced_stereo); the stepped sweep of 10 Nov agrees with it to 0.02 degrees up to 20 kHz, where
# the rounded 46.30 left 0.5 degrees. 96 and 192 kHz: log sweeps through the app on the same balanced loopback, 10 Nov
# 2026 (captures/2026-11-10_app_api_hw), 46.4911 / 46.4915 and 46.8361 / 46.8370 frames, L / R; the same sweep read
# 46.3035 / 46.3037 at 48 kHz. Another rate reads phase None unless the caller passes delay_frames.
LOOPBACK_DELAY_FRAMES = {48000: 46.3036, 96000: 46.4913, 192000: 46.8366}
RANGE_HEADROOM_DB = 3.0          # auto-ranging keeps the expected level this far below the input range
STOP_FALLING_DB = 0.5            # a level sweep's THD+N stop lets a step pass that reads this much under the step before ...
STOP_FALLING_MIN_DB = 0.1        # ... or half the level step, whichever is less (noise falls about a dB a dB: 0.25 dB steps fell under 0.5)
SWEEP_HARMONICS_COUNTED = 10     # a step's THD counts H2 to H10, as the stepped analysis does


def points(start: float, stop: float, n: Optional[int] = None, per_octave: Optional[float] = None,
           step: Optional[float] = None, spacing: str = "log") -> np.ndarray:
    """A sweep's set points, start and stop included. Give n (total points); per_octave (log spacing, frequency); or
    step (linear spacing, for example 2 dB in a level sweep)."""
    if sum(v is not None for v in (n, per_octave, step)) != 1:
        raise ValueError("give exactly one of n, per_octave or step")
    if spacing not in ("log", "linear"):
        raise ValueError("spacing is 'log' or 'linear'")
    if per_octave is not None:
        if spacing != "log" or start <= 0 or stop <= 0:
            raise ValueError("points per octave needs log spacing and positive frequencies")
        n = max(2, int(round(abs(math.log2(stop / start)) * per_octave)) + 1)
    if step is not None:
        if spacing != "linear" or step <= 0:
            raise ValueError("a fixed step needs linear spacing and a positive step")
        k = int(math.floor(abs(stop - start) / step + 1e-9))
        v = start + np.sign(stop - start) * step * np.arange(k + 1)
        return v if math.isclose(v[-1], stop) else np.append(v, stop)
    if n < 2:
        raise ValueError("a sweep needs at least two points")
    if spacing == "log":
        if start <= 0 or stop <= 0:
            raise ValueError("log spacing needs positive start and stop")
        return np.geomspace(start, stop, n)
    return np.linspace(start, stop, n)


def auto_range(expected_dbv: float, headroom_db: float = RANGE_HEADROOM_DB) -> int:
    """The most sensitive input range that keeps `expected_dbv` headroom_db below full scale (+42 dBV at most)."""
    for r in P.INPUT_RANGES_DBV:
        if expected_dbv + headroom_db <= r:
            return r
    return P.INPUT_RANGES_DBV[-1]


@dataclass
class Reading:
    level_dbv: float                 # RMS in the band, fundamental included
    fundamental_dbv: float
    gain_db: float                   # fundamental against the generator level at the device
    phase_deg: Optional[float]       # against the generator, the analyzer's own delay removed; None if not known
    thd_db: float
    thdn_db: float
    snr_db: float
    harmonics_dbc: List[Tuple[int, float]] = field(default_factory=list)


@dataclass
class Step:
    set_value: float                 # the frequency (Hz) or level (dBV) asked for
    freq_hz: float                   # as played: bin-centred for the block
    level_dbv: float                 # generator level at the device
    input_range: int
    output_range: Optional[int]
    readings: Dict[str, Reading]     # by input, "L" and/or "R"
    overloaded: bool = False
    retried: bool = False            # an overload moved the input up a range and the step was measured again
    tries: int = 1                   # acquisitions the step took once the range was right (settling repeats them)
    settled: Optional[bool] = None   # with settling asked for: whether two readings in a row agreed; else None
    raw: Optional[Tuple[np.ndarray, np.ndarray, int]] = None   # keep_raw: (IN L, IN R, block_start), for re-analysis
    n: int = 0                       # the step's FFT size; the recording holds `averages` blocks of it, end to end
    averages: int = 1
    regulated: Optional[dict] = None  # a regulated sweep: {"tries", "held", "capped"}: how the output was held at the target
    spread_db: Optional[float] = None  # settling: how far apart the tries' fundamentals were, the largest on any input


@dataclass
class SweepResult:
    variable: str                    # "frequency" or "level"
    steps: List[Step]
    stopped: Optional[str] = None    # why it ended early, if it did
    stop_reason: Optional[str] = None   # "cancelled", "overload", "thdn" or "level"

    def series(self, channel: str, name: str) -> np.ndarray:
        """One reading across the steps, e.g. series("L", "thdn_db"); NaN where a value is missing."""
        out = []
        for s in self.steps:
            r = s.readings.get(channel)
            v = None if r is None else getattr(r, name)
            out.append(np.nan if v is None else float(v))
        return np.array(out)

    @property
    def x(self) -> np.ndarray:
        return np.array([s.freq_hz if self.variable == "frequency" else s.level_dbv for s in self.steps])

    @property
    def unsettled(self) -> List[int]:
        """Indexes of the steps that asked to settle and didn't."""
        return [i for i, s in enumerate(self.steps) if s.settled is False]

    def to_dict(self) -> dict:
        d = asdict(self)
        for st in d["steps"]:
            st.pop("raw", None)
        return d


def phase_against_generator(x: np.ndarray, freq_hz: float, fs: int, block_start: int,
                            delay_frames: Optional[float], phase0: float = 0.0) -> Optional[float]:
    """Phase of the tone in x against the tone the generator played (sin(2 pi f k / fs + phase0) at output frame k of
    the stream; phase0 is 0 for single acquisitions, LiveBlock.tone_phase for live ones), with the analyzer's own delay
    removed. Wrapped to -180..180 degrees."""
    if delay_frames is None:
        return None
    w = window("hann", len(x))
    k = np.arange(len(x))
    rot = np.exp(-2j * np.pi * freq_hz * k / fs)
    meas = np.sum(x * w * rot)
    ref = np.sum(np.sin(2 * np.pi * freq_hz * (block_start + k) / fs + phase0) * w * rot)
    deg = math.degrees(np.angle(meas / ref)) + 360.0 * freq_hz * delay_frames / fs
    return (deg + 180.0) % 360.0 - 180.0


ADAPT_BINS = 32                    # adaptive FFT size: the tone on this bin or higher, so its harmonics stand apart
ADAPT_MAX = 262144


def adaptive_n(freq_hz: float, fs: int, n_min: int) -> int:
    """The FFT size for a step at freq_hz: n_min, doubled until the tone sits on bin ADAPT_BINS or higher."""
    n = int(n_min)
    while n * freq_hz / fs < ADAPT_BINS and n < ADAPT_MAX:
        n *= 2
    return n


def tone_reading(x: np.ndarray, fs: int, f0: float, n: int, averages: int = 1, **kw):
    """analyse_tone on a step's recording: one block of n frames, or `averages` of them end to end, their spectra's
    power averaged (the noise reads steadier; the tone is bin-centred for n, so every block sees it alike)."""
    if averages <= 1 or len(x) < 2 * n:
        return analyse_tone(x[:n] if n else x, fs, f0, **kw)
    win = kw.pop("window_name", "hann")
    sp = average_spectra(np.asarray(x[:n * averages], dtype=float).reshape(averages, n), fs, win)
    return analyse_tone_spectrum(sp, f0, kw.get("lo", 20.0), kw.get("hi", 20000.0), kw.get("weighting", "none"),
                                 kw.get("max_harmonic"), kw.get("harm_hi"))


def _fundamentals(rec, channels: str) -> List[float]:
    """Each measured input's fundamental, dBV: what settling compares from one acquisition to the next."""
    return [analyse_tone(rec.left if c == "L" else rec.right, rec.fs, rec.tone_hz).fundamental_dbv for c in channels]


def _check_plan(qa, levels: Iterable[float]) -> None:
    if qa.ceiling_dbv is None:
        raise NotArmed("arm the output after the hookup check before a sweep")
    top = max(levels)
    if top > qa.ceiling_dbv + 1e-9:
        raise AboveCeiling(f"the sweep goes to {top:+.1f} dBV at the device, above the {qa.ceiling_dbv:+.1f} dBV "
                           f"ceiling; nothing was played")


def _sweep(qa, variable: str, plan: Sequence[Tuple[float, float, float]], *, n: int, channels: str,
           input_range, gain_guess_db: float, dwell_s: float, lo: float, hi: float, window_name: str,
           weighting: str, delay_frames: Optional[float], stop_thdn_db: Optional[float],
           settle_db: Optional[float] = None, settle_tries: int = 5, keep_raw: bool = False,
           stop_level_dbv: Optional[float] = None, should_stop=None, progress=None, averages: int = 1,
           ns: Optional[Sequence[int]] = None, on_step=None, regulate: Optional[dict] = None,
           settle_floor_dbv: Optional[float] = None, settle_pick: str = "last") -> SweepResult:
    """regulate: {"target": dBV at the inputs, "tol": dB, "tries": n}: at each step the generator is moved by what the
    first measured input reads short of the target, until it is within tol or the tries run out, never past the
    ceiling (the analyzer "adjusts its generator output level so as to maintain constant the measured input level on
    one channel": Metzler, AMH p.139); the gain carried from one step to the next starts the next."""
    if channels not in ("L", "R", "LR"):
        raise ValueError("channels is 'L', 'R' or 'LR'")
    if averages < 1 or (ns is not None and len(ns) != len(plan)):
        raise ValueError("averages is 1 or more, and ns has one FFT size per step")
    if settle_db is not None and (settle_db <= 0 or settle_tries < 2):
        raise ValueError("settling needs a positive tolerance and at least two tries")
    _check_plan(qa, [lvl for _, _, lvl in plan])
    delay = LOOPBACK_DELAY_FRAMES.get(qa.sample_rate) if delay_frames is None else delay_frames
    auto = input_range == "auto"
    if not auto:
        qa.set_input_range(int(input_range))
    steps: List[Step] = []
    stopped = reason = None
    expected = None
    worst_hist = []                                  # (level, worst THD+N) of the steps so far, for the stop's trend
    worst_before = None
    for k, (set_value, freq, lvl) in enumerate(plan):
        if should_stop is not None and should_stop():
            stopped, reason = f"cancelled before step {k + 1} of {len(plan)}", "cancelled"
            break
        if stop_level_dbv is not None:
            # The level at the inputs this step should reach, from the step before (the first: the gain guess).
            ahead = lvl + gain_guess_db if expected is None else expected + (lvl - steps[-1].level_dbv)
            if ahead > stop_level_dbv + 1e-9:
                stopped, reason = (f"step {k + 1} would put about {ahead:+.1f} dBV on the inputs, above the "
                                   f"{stop_level_dbv:+.1f} dBV this sweep may reach"), "level"
                break
        if progress is not None:
            progress(k, len(plan), set_value)
        if auto:
            want = regulate["target"] if regulate is not None else lvl + gain_guess_db if expected is None else expected + (lvl - steps[-1].level_dbv)
            r = auto_range(want + max(getattr(qa, "ext_db", (0.0, 0.0))))   # at the analyzer, after anything before it
            if r != qa.input_range:
                qa.set_input_range(r)
        nk = int(ns[k]) if ns is not None else n

        def record():
            if averages == 1:
                return qa.record(nk, tone_hz=freq, tone_dbv=lvl, channels=channels, dwell_s=dwell_s)
            return qa.record(nk * averages, tone_hz=freq, tone_dbv=lvl, channels=channels, dwell_s=dwell_s, centre_n=nk)
        if regulate is not None and steps:
            # start where the step before needed: the same output, so the generator less that step's gain
            lvl = min(regulate["target"] - steps[-1].readings[channels[0]].gain_db, qa.ceiling_dbv)
        rec = record()
        retried = False
        while rec.overloaded and auto and qa.input_range < P.INPUT_RANGES_DBV[-1]:
            qa.set_input_range(P.INPUT_RANGES_DBV[P.INPUT_RANGES_DBV.index(qa.input_range) + 1])
            rec = record()
            retried = True
        reg = None
        if regulate is not None and not rec.overloaded:
            reg = {"tries": 1, "held": False, "capped": False}
            while True:
                out = _fundamentals(rec, channels[0])[0]
                err = regulate["target"] - out
                if abs(err) <= regulate["tol"]:
                    reg["held"] = True
                    break
                if reg["tries"] >= regulate["tries"] or (err > 0 and lvl >= qa.ceiling_dbv - 1e-9):
                    reg["capped"] = err > 0 and lvl >= qa.ceiling_dbv - 1e-9
                    break
                lvl = min(lvl + err, qa.ceiling_dbv)
                if auto:
                    r = auto_range(regulate["target"] + max(getattr(qa, "ext_db", (0.0, 0.0))))
                    if r != qa.input_range:
                        qa.set_input_range(r)
                rec = record()
                while rec.overloaded and auto and qa.input_range < P.INPUT_RANGES_DBV[-1]:
                    qa.set_input_range(P.INPUT_RANGES_DBV[P.INPUT_RANGES_DBV.index(qa.input_range) + 1])
                    rec = record()
                reg["tries"] += 1
                if rec.overloaded:
                    break
        tries, settled, spread = 1, None, None
        if settle_db is not None and not rec.overloaded:
            # Settling, as the APx500 does it: measure again until two readings in a row agree on every measured
            # input's fundamental within settle_db, up to settle_tries acquisitions; keep the last one.
            settled = False
            before = _fundamentals(rec, channels)
            seen = [before]
            recs = [rec]
            while tries < settle_tries:
                rec = record()
                tries += 1
                recs.append(rec)
                if rec.overloaded:
                    break
                now = _fundamentals(rec, channels)
                seen.append(now)
                # a reading under the floor isn't held to the tolerance (APx's Floor: at -115 dBV, 0.05 dB on noise never
                # settles and the step timed out; such a step counts as settled on its noise)
                if all(abs(a - b) <= settle_db or (settle_floor_dbv is not None and max(a, b) < settle_floor_dbv) for a, b in zip(before, now)):
                    settled = True
                    break
                before = now
            spread = max((max(v[i] for v in seen) - min(v[i] for v in seen)) for i in range(len(seen[0]))) if len(seen) > 1 else 0.0
            if not settled and settle_pick == "median" and len(recs) > 2 and not rec.overloaded:
                # AMH p.56's safety valve, by the try nearest the middle: the tries' mean fundamentals, the one nearest
                # their median kept (the last try is no better than any other once it never settled)
                means = [sum(v) / len(v) for v in seen]
                med = sorted(means)[len(means) // 2]
                rec = recs[min(range(len(means)), key=lambda i: abs(means[i] - med))]
        readings = {}
        for c in channels:
            x = rec.left if c == "L" else rec.right
            t = tone_reading(x, rec.fs, rec.tone_hz, nk, averages, lo=lo, hi=hi, window_name=window_name, weighting=weighting,
                             max_harmonic=SWEEP_HARMONICS_COUNTED)          # H2-H10, as the analysis counts them (the search read every harmonic to 0.45 fs)
            readings[c] = Reading(t.level_dbv, t.fundamental_dbv, t.fundamental_dbv - lvl,
                                  phase_against_generator(x[:nk], rec.tone_hz, rec.fs, rec.block_start, delay),
                                  t.thd_db, t.thdn_db, t.snr_db, t.harmonics_dbc)
        steps.append(Step(float(set_value), float(rec.tone_hz), float(lvl), rec.input_range, rec.output_range,
                          readings, rec.overloaded, retried, tries, settled,
                          (rec.left.copy(), rec.right.copy(), rec.block_start) if keep_raw else None, nk, averages, reg,
                          None if spread is None else float(spread)))
        if on_step is not None:
            on_step(steps[-1])                     # each step as it is measured, for whoever draws the sweep while it runs
        expected = max(r.level_dbv for r in readings.values())
        if rec.overloaded:
            stopped, reason = f"the input overloaded on its +{qa.input_range} dBV range at step {len(steps)}", "overload"
            break
        if stop_thdn_db is not None:
            worst = max(r.thdn_db for r in readings.values())
            # Above the limit ends the sweep, unless it is on its way down: a sweep that starts in a device's hum and
            # hiss reads high at first and falls as the level rises (10 mW into 8 ohms with 3 mV of hum is 1 %), and
            # used to end at its first step. The first step may be over, and so may any step at least STOP_FALLING_DB
            # under the one before; distortion that is level or rising over the limit is the device's, and stops it.
            # falling: against the step before by half the level step (a tenth of a dB at least), or, once three steps are
            # in, by the trend of the last four (a noisy reading scatters about as much as a small step: 0.25 dB steps in
            # a device's noise ended the sweep at step 9 on one step's scatter)
            half_step = 0.5 * abs(float(lvl) - float(steps[-1].level_dbv)) if steps else STOP_FALLING_DB
            worst_hist.append((float(lvl), float(worst)))
            recent = worst_hist[-4:]
            trend_falling = False
            if len(recent) >= 3 and (recent[-1][0] - recent[0][0]) > 0:
                slope = np.polyfit([a for a, _ in recent], [b for _, b in recent], 1)[0]      # dB of THD+N per dB of level
                trend_falling = slope < -0.4                                                 # noise falls about a dB a dB; distortion rises
            falling = len(steps) == 1 or trend_falling or (worst_before is not None and worst < worst_before - min(STOP_FALLING_DB, max(STOP_FALLING_MIN_DB, half_step)))
            if worst > stop_thdn_db and not (variable == "level" and falling):
                stopped, reason = (f"THD+N reached {worst:.1f} dB ({100 * 10 ** (worst / 20):.2g} %), above the "
                                   f"{stop_thdn_db:.1f} dB stop limit, at step {len(steps)}"), "thdn"
                break
            worst_before = worst
        if stop_level_dbv is not None and expected > stop_level_dbv + 1e-9:
            stopped, reason = (f"the inputs reached {expected:+.1f} dBV at step {len(steps)}, above the "
                               f"{stop_level_dbv:+.1f} dBV this sweep may reach"), "level"
            break
    return SweepResult(variable, steps, stopped, reason)


def frequency_sweep(qa, freqs: Sequence[float], level_dbv: float, *, n: int = 32768, channels: str = "L",
                    input_range="auto", gain_guess_db: float = 0.0, dwell_s: float = 0.0, lo: float = 20.0,
                    hi: float = 20000.0, window_name: str = "hann", weighting: str = "none",
                    delay_frames: Optional[float] = None, stop_thdn_db: Optional[float] = None,
                    settle_db: Optional[float] = None, settle_tries: int = 5, keep_raw: bool = False,
                    stop_level_dbv: Optional[float] = None, should_stop=None, progress=None, averages: int = 1,
                    ns: Optional[Sequence[int]] = None, on_step=None, levels: Optional[Sequence[float]] = None,
                    regulate: Optional[dict] = None, settle_floor_dbv: Optional[float] = None, settle_pick: str = "last") -> SweepResult:
    """Step the generator through `freqs` at `level_dbv` (at the device; or at `levels`, one for each frequency, for a
    generator shaped across the band) and measure each step: level, gain and phase
    against the generator, THD, THD+N, SNR and harmonics, per input. input_range "auto" picks each step's range
    from the step before (gain_guess_db for the first) and moves up a range and repeats a step that overloads.
    settle_db measures each step again until two readings in a row agree within it (up to settle_tries).
    stop_level_dbv ends the sweep after a step that put more than that on the inputs (a device with more gain at
    some frequencies than where it was set). averages records that many blocks per step and averages their spectra's
    power; ns gives each step its own FFT size (see adaptive_n). on_step is called with each Step as it is measured."""
    if levels is not None and len(levels) != len(freqs):
        raise ValueError("levels has one level per frequency")
    plan = [(f, f, level_dbv if levels is None else float(levels[i])) for i, f in enumerate(freqs)]
    return _sweep(qa, "frequency", plan, n=n, channels=channels, input_range=input_range,
                  gain_guess_db=gain_guess_db, dwell_s=dwell_s, lo=lo, hi=hi, window_name=window_name,
                  weighting=weighting, delay_frames=delay_frames, stop_thdn_db=stop_thdn_db,
                  settle_db=settle_db, settle_tries=settle_tries, settle_floor_dbv=settle_floor_dbv, settle_pick=settle_pick, keep_raw=keep_raw,
                  stop_level_dbv=stop_level_dbv, should_stop=should_stop, progress=progress, averages=averages, ns=ns,
                  on_step=on_step, regulate=regulate)


def level_sweep(qa, levels: Sequence[float], freq_hz: float, *, n: int = 32768, channels: str = "L",
                input_range="auto", gain_guess_db: float = 0.0, dwell_s: float = 0.0, lo: float = 20.0,
                hi: float = 20000.0, window_name: str = "hann", weighting: str = "none",
                delay_frames: Optional[float] = None, stop_thdn_db: Optional[float] = None,
                settle_db: Optional[float] = None, settle_tries: int = 5, keep_raw: bool = False,
                stop_level_dbv: Optional[float] = None, should_stop=None, progress=None,
                averages: int = 1, on_step=None, settle_floor_dbv: Optional[float] = None, settle_pick: str = "last") -> SweepResult:
    """Step the generator through `levels` (dBV at the device) at `freq_hz`. stop_thdn_db ends the sweep at the first
    step whose THD+N is above it (for example -20 dB, 10 %), so a device isn't driven on into hard clipping.
    stop_level_dbv ends it before a step expected to put more than that on the inputs (from the step before, or
    gain_guess_db for the first), or after one that did. settle_db measures each step again until two readings in a
    row agree within it (up to settle_tries)."""
    plan = [(lvl, freq_hz, lvl) for lvl in levels]
    return _sweep(qa, "level", plan, n=n, channels=channels, input_range=input_range,
                  gain_guess_db=gain_guess_db, dwell_s=dwell_s, lo=lo, hi=hi, window_name=window_name,
                  weighting=weighting, delay_frames=delay_frames, stop_thdn_db=stop_thdn_db,
                  settle_db=settle_db, settle_tries=settle_tries, settle_floor_dbv=settle_floor_dbv, settle_pick=settle_pick, keep_raw=keep_raw,
                  stop_level_dbv=stop_level_dbv, should_stop=should_stop, progress=progress, averages=averages,
                  on_step=on_step)
