"""A DSD signal's description to a 1-bit stream, and DoP feeds of it [design 4.4, 5.4, 5.5, 9.2, Decision 10].

render(spec, seconds=...) makes the DsdStream of a SignalSpec with fmt "dsd". How a stream is laid out, corrected and
checked is the program's own, from the design's rules; the sources of the pieces are cited where each is used.

1. The signal is described as the PCM library describes it, on the grid of the PCM family of the DSD rate (44.1 kHz
   for 2.8224, 5.6448 and 11.2896 MHz; 48 kHz for 3.072, 6.144 and 12.288 MHz), so its components fall on bins of a
   period that keeps averaging in step possible and that a decimated reading at the family's rate holds whole
   [design 5.1; 5.5 "It doesn't repeat"]. The period at the DSD rate is that period times the rate's multiple (64,
   128 or 256).
2. One period of the input is computed directly at the DSD rate in double precision, as a sum of sines on the
   period's bins (no interpolation filter [design 5.5 "Input to the modulator"]), each component divided beforehand
   by the loop's signal transfer at its frequency (the linear model's STF [Reiss 2008, eq. 23, p.54];
   dac.dsd.ntf.stf_of). The polarity burst is gated at the DSD rate itself.
3. The stream: the silence pattern (every byte the same, four ones and four zeros [DSDIFF 1.5 §1.2, "Silence
   Pattern"]) for at least LEAD_S (so that a DoP receiver locks [design 4.4; DoP 1.1 §4]), the signal faded in over at
   most DSD_FADE_S (a raised cosine, the program's choice of shape), the signal for `seconds`, the fade out, the
   pattern again [design 5.5 "Start and stop"]. The modulator runs ONCE over the whole of the faded signal, from the
   zero state, never looped [design 5.5 "It doesn't repeat", "Starting state"]. Every section is a whole number of the
   rate's multiple of its family (64, 128 or 256 samples), so the stream packs into DoP words [DoP 1.1 §2] and DSDIFF
   bytes [DSDIFF 1.5 §1.2], the tail's pattern starts on a byte, and the signal proper starts on a sample of the
   decimated stream.
4. The level is read, not assumed [design 5.5 "Level accuracy"; Reefman & Janssen 2004, report version, p.9, Fig. 8:
   a loop's signal transfer is not flat near its corner, a feed-forward loop's peaking by about 6 dB]: the decoded
   level of the signal's lines is read from the first driven channel's stream with dac.dsd.figures (decimated, whole
   periods, every line on a bin) and the input is adjusted ONCE by what is left over, then every channel is made
   again. A signal whose lines don't stand CORRECT_OVER_FLOOR_DB clear of the noise keeps the linear model's
   correction alone, and says so.
5. Refusals: a signal whose peak, as the level of a sine with the same peak [design 9.1], is above the profile's
   measured highest level is refused (SignalRefused "above_profile_level"); a stream in which an early integrator
   clipped ("void") or whose filter state passed MOD_STATE_WATCH_TIMES the profile's own largest, or grew steadily on
   either channel (dac.dsd.checks.steady_growth, as check 7 reads it), is not issued (SignalRefused "unstable") unless
   allow_unstable is given (the profiles' own checks need to see such runs) [design 5.5 "Whole-stream stability",
   15.2].
6. The stream's own figures are dac.dsd.figures.stream_figures over the signal proper (between lead and tail), with
   the peak modulation also read over the whole stream; the digest is dac.model.digest over the spec and the bits.
7. With cache_dir, the bits are kept in cache_dir (np.savez, packed) under a name made from the request (the spec,
   the seconds, the profile's definition and RENDER_VERSION) and hold the digest; a cached stream whose bits no
   longer give its digest is made again [design Decision 10: rendered streams cached by digest]. A cached stream that
   failed the stability counts (kept when allow_unstable was given) is refused like a new one to a caller without it.

Levels [design 5.4, 9.2]. A DSD level is in dB SA-CD, 0 dB SA-CD a sine of peak 0.5 of full modulation [SA-CD Part 2
D.2]; a signal that is not one sine takes the level of a sine with the same peak (as [design 9.1] for PCM), except
noise, whose level is its own RMS as the level of a sine with that RMS. Defaults: a sine 1 kHz ([design 9.2]'s
reference) at 0 dB SA-CD; pairs and the polarity signals at 0 dB SA-CD; the multitone at -10 and noise at -20 dB
SA-CD, as their PCM defaults.

Channels. A driven channel carries the signal; an undriven one carries the modulator fed zero (spec.zero "dither",
the stream's idle noise) or the silence pattern itself (spec.zero "codes"). Each channel's dither comes from its own
SplitMix64 seed, made from the spec's seed and the channel (CHANNEL_SEED_KEY), so the two channels' noise is not
the same (the program's own derivation of seeds).

Lines (DsdStream.lines) are the components as decoded after the correction, amplitudes in fractions of full
modulation, phases at the first sample of the signal proper (sample `lead`), which is frame 0 of the period.

dop_feed(stream) gives the DoP words of the whole stream (dac.files.dop.pack: marker and 16 DSD bits a word, oldest
first [DoP 1.1 §2], the carrier's rate raised for the higher DSD rates [DoP 1.1 §3, solution 1]), markers unbroken
from the first sample of the lead to the last of the tail [design 4.4], as a Feed of 24-bit codes that carries
.carrier "dop" and .signal the stream (as dac.sink.base's feeds carry "pcm" and their PcmSignal).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import levels as _L
from dac import model as _M
from dac import spectra as _SP
from dac import text as _X
from dac import thresholds as _T
from dac.dsd import checks as _C
from dac.dsd import figures as _F
from dac.dsd import ntf as _NT
from dac.dsd import pieces as _PC
from dac.dsd import profiles as _P
from dac.dsd.modulate import modulate
from dac.dsd.reference import ChainLoop, Dither, MASK64
from dac.errors import SignalRefused
from dac.files import dop as _DOP

RENDER_VERSION = 4                 # part of every cache name: a change to how streams are made or judged bumps it
                                   # (2: the watch reads steady growth, so streams kept before are judged again;
                                   # 3: the figures kept with a stream take a pair's or a multitone's own lines out
                                   # of its noise, and read the line floor's density per hertz;
                                   # 4: the level correction and the tone's figure are read at a decimated rate whose
                                   # flat pass band holds the tone, and the figures take the tone out of the band
                                   # by the share of it the band holds)
KINDS = ("sine", "pair", "multitone", "zero", "silence", "polarity-burst", "polarity-two-tone", "noise")   # design 5.5
FAMILY_RATES = (44100, 48000)      # [design 5.1, 5.5]: the PCM families whose grids the DSD rates' periods are
                                   # chosen on
LEAD_S = 0.5                       # [design 4.4]: the silence pattern for at least half a second, so a DoP receiver
                                   # locks (it needs 32 consecutive markers [DoP 1.1 §4]; the half second is the
                                   # design's)
FRAME = 16                         # every section a whole number of DoP words (16 bits [DoP 1.1 §2]), so DSDIFF bytes
                                   # (8 bits [DSDIFF 1.5 §1.2]) too [design 4.4]
PCM_HELPER_DBFS = -20.0            # the level the PCM description is made at: under any lowering near full scale
                                   # (the program's own choice; only the shape is used)
DEFAULT_DB_SACD = {"sine": 0.0, "pair": 0.0, "polarity-burst": 0.0, "polarity-two-tone": 0.0,
                   "multitone": -10.0, "noise": -20.0}     # [design 9.2]: 0 dB SA-CD [SA-CD Part 2 D.2] is the DSD
                                                           # reference; the others as PCM's
DEFAULT_SINE_HZ = 1000.0           # [design 9.2; SA-CD Part 2 E.1]: the DSD reference output is read at 1 kHz
CORRECT_OVER_FLOOR_DB = 40.0       # [design 5.5 "Level accuracy"]: a line read for the level correction stands this far
                                   # over the in-band floor (the figure is the program's own)
CHANNEL_SEED_KEY = b"dsd-dither"   # each channel's dither seed: sha256 of this, the spec's seed and the channel
                                   # (the program's own)
CACHE_PREFIX = "dsd-"


# ---------------------------------------------------------------------------------------------------------------------
# Rates, seeds, levels
# ---------------------------------------------------------------------------------------------------------------------

def family_rate(rate: int) -> int:
    """The PCM family rate of a DSD rate: 44100 for the multiples of 2.8224 MHz, 48000 for those of 3.072 MHz."""
    rate = int(rate)
    # (the rates whose loops are being measured have a family too, for the scripts that measure them; choose_profile
    # makes no stream there)
    if rate not in _T.DSD_RATES and not any(rate == r for _, r in _P.DESIGNS_TO_MEASURE):
        raise ValueError(f"a DSD rate is one of {', '.join(str(r) for r in _T.DSD_RATES)} Hz, not {rate}")
    for fam in FAMILY_RATES:
        if rate % fam == 0:
            return fam
    raise ValueError(f"{rate} Hz is in no PCM family")


def channel_seed(seed: int, channel: int) -> int:
    """The SplitMix64 seed of one channel's dither: independent per channel, the same for the same spec."""
    h = hashlib.sha256(CHANNEL_SEED_KEY + b"\0" + str(int(seed)).encode() + b"\0" + str(int(channel)).encode())
    return int.from_bytes(h.digest()[:8], "little") & MASK64


def _peak_db(spec: _M.SignalSpec, kind: str, level_db: float, unit_peak_over_rms: Optional[float]) -> float:
    """The signal's peak as the level of a sine with the same peak [design 9.1], dB SA-CD."""
    if kind == "noise":
        # noise is set by its RMS as the level of a sine with that RMS: its peak is crest / sqrt(2) times that sine's
        return level_db + 20.0 * math.log10(unit_peak_over_rms / math.sqrt(2.0))
    return level_db


# ---------------------------------------------------------------------------------------------------------------------
# The signal at the DSD rate
# ---------------------------------------------------------------------------------------------------------------------

class _Plan:
    """One period of each driven channel's input at the DSD rate (peak by formula 1), its lines at that unit scale."""

    def __init__(self):
        self.period = 0                              # DSD samples
        self.waves: Dict[int, np.ndarray] = {}       # channel -> one period, unit peak, before the STF division
        self.lines: List[Tuple[int, int, float, float, str, int]] = []   # (channel, cycles, amp, phase, role, order)
        self.tone_hz: Optional[float] = None         # the tone the figures read THD+N against
        self.peak_over_rms = 1.0                     # noise: its crest factor (peak by formula over RMS)
        self.notes: List[str] = []
        self.pcm_spec: Optional[_M.SignalSpec] = None


def _pcm_helper(spec: _M.SignalSpec, fam: int, seconds: float) -> _M.SignalSpec:
    params = dict(spec.params)
    if spec.kind in ("multitone", "noise") and "record_s" not in params:
        # the period is kept clear of the mains over the record it will be averaged across: the signal's own length
        params["record_s"] = float(seconds)
    freq = spec.freq
    if spec.kind == "sine" and freq is None:
        freq = DEFAULT_SINE_HZ
    return _M.SignalSpec(kind=spec.kind, rate=fam, bits=24, channels=spec.channels, level=PCM_HELPER_DBFS,
                         freq=freq, params=params, dither="off", zero="codes", seed=spec.seed, fmt="pcm")


def _plan(spec: _M.SignalSpec, rate: int, seconds: float) -> _Plan:
    from dac import signals as _S

    plan = _Plan()
    fam = family_rate(rate)
    mult = rate // fam
    driven = [c for c, name in enumerate("LR") if name in spec.channels]
    pspec = _pcm_helper(spec, fam, seconds)
    plan.pcm_spec = pspec
    sig = _S.module_of(spec.kind).make(pspec)
    N = int(sig.period)
    P = N * mult
    plan.period = P
    pf = float(sig.figures.peak_formula)
    if not pf > 0:
        raise ValueError(f"the {spec.kind} signal has no peak to set a level by")
    plan.notes.extend(sig.notes)
    plan.notes.append(f"Described on the {_X.num(fam, 'Hz', n=5)} grid: a period of {N} frames there, {P} samples at "
                      f"{_X.num(rate / 1e6, 'MHz', n=5)}.")
    if spec.kind == "polarity-burst":
        from dac.signals import tones as _TN
        ln = sig.lines[0]
        k = int(ln.cycles)                       # 25 M cycles for M bursts per loop: read, never assumed
        on, total = _TN.POLARITY_ON_CYCLES, _TN.POLARITY_ON_CYCLES + _TN.POLARITY_OFF_CYCLES
        i = np.arange(P, dtype=np.int64)
        ph = ((k * i) % P).astype(np.float64) / P
        wave = np.cos(2.0 * np.pi * ph - np.pi / 2.0)     # a positive-going zero crossing at sample 0
        wave = np.where((k * i) % (total * P) < on * P, wave, 0.0)
        X = np.fft.rfft(wave)[k] * 2.0 / P                # the line the period carries in its bin (dac.model.Line)
        for c in driven:
            plan.waves[c] = wave
            plan.lines.append((c, k, float(abs(X)), float(np.angle(X)), ln.role, int(ln.order)))
        return plan
    if spec.kind == "noise":
        fs = _L.full_scale(24)
        for c in driven:
            Xp = np.fft.rfft(np.asarray(sig.ideal[:, c], dtype=np.float64)) / (pf * fs)
            if N % 2 == 0:
                Xp[-1] = 0.0                              # the band never reaches the PCM half rate [design 5.3]
            X = np.zeros(P // 2 + 1, dtype=np.complex128)
            X[:Xp.size] = Xp * mult
            plan.waves[c] = np.fft.irfft(X, P)
        # the crest (peak by formula over RMS) of the first driven channel: the PCM library sets every channel's RMS
        # alike, so it holds for the other too
        plan.peak_over_rms = 1.0 / float(np.sqrt(np.mean(plan.waves[driven[0]] ** 2)))
        return plan
    # sums of sines: every line of the PCM description, at its cycles in the period, unit peak by formula
    by_ch: Dict[int, list] = {c: [] for c in driven}
    for ln in sig.lines:
        c = "LR".index(ln.channel)
        if c in by_ch:
            by_ch[c].append(ln)
    for c in driven:
        X = np.zeros(P // 2 + 1, dtype=np.complex128)
        for ln in by_ch[c]:
            a = float(ln.amp) / pf
            X[int(ln.cycles)] += a * P / 2.0 * np.exp(1j * float(ln.phase))
            plan.lines.append((c, int(ln.cycles), a, float(ln.phase), ln.role, int(ln.order)))
        plan.waves[c] = X                                 # kept as a spectrum: the STF division acts per bin
    if spec.kind == "sine":
        plan.tone_hz = float(sig.lines[0].freq)
    return plan


def _unit_period(plan: _Plan, c: int, loop, rate: int, kind: str) -> np.ndarray:
    """One period of channel c's input at unit peak, each component divided by the loop's signal transfer at its
    frequency (the linear model [Reiss 2008, eq. 23]; the measured correction follows in render)."""
    P = plan.period
    w = plan.waves[c]
    if kind == "polarity-burst":
        # a gated tone reaches every bin up to half the DSD rate: its level is corrected by the transfer at its tone
        k = plan.lines[0][1]
        return w / abs(complex(_NT.stf_of(loop, np.array([k * float(rate) / P]), rate)[0]))
    X = np.fft.rfft(w) if kind == "noise" else np.array(w, copy=True)
    k = np.nonzero(X)[0]
    if k.size:
        X[k] = X[k] / _NT.stf_of(loop, k * float(rate) / P, rate)
    return np.fft.irfft(X, P)


# ---------------------------------------------------------------------------------------------------------------------
# Layout, modulation, the correction
# ---------------------------------------------------------------------------------------------------------------------

def _sections(rate: int, seconds: float) -> Tuple[int, int, int]:
    """(silence lead, fade, signal) in samples, each a whole number of the rate's multiple of its PCM family (64, 128
    or 256 samples, themselves whole DoP words [DoP 1.1 §2]): the signal proper then starts on a sample of the
    decimated stream. The lead and the fade are [design 4.4, 5.5 "Start and stop"]."""
    unit = max(FRAME, rate // family_rate(rate))
    lead = int(math.ceil(LEAD_S * rate / unit)) * unit
    fade = int(math.floor(_T.DSD_FADE_S * rate / unit)) * unit          # at most DSD_FADE_S
    sig = int(math.ceil(seconds * rate / unit)) * unit
    return lead, fade, sig


def _envelope(fade: int, n_sig: int) -> np.ndarray:
    up = 0.5 - 0.5 * np.cos(np.pi * (np.arange(fade) + 0.5) / fade) if fade else np.zeros(0)
    return np.concatenate([up, np.ones(n_sig), up[::-1]])


class _Input:
    """A channel's whole input, given a stretch at a time (a dac.dsd.pieces.Source): the unit period repeated, its frame
    0 at the first sample after the fade in, times `scale` and the envelope. `n` is its length. A stretch is the same
    numbers as that part of the whole."""

    def __init__(self, unit: np.ndarray, scale: float, fade: int, n_sig: int):
        self.unit, self.scale, self.fade, self.n_sig = unit, scale, fade, n_sig
        self.up = _envelope(fade, 0)[:fade]
        self.n = n_sig + 2 * fade

    def __call__(self, start: int, stop: int) -> np.ndarray:
        env = np.ones(stop - start)
        end = self.fade + self.n_sig                      # where the fade out starts
        a, b = start, min(stop, self.fade)
        if a < b:
            env[a - start:b - start] = self.up[a:b]
        a, b = max(start, end), stop
        if a < b:
            env[a - start:b - start] = self.up[::-1][a - end:b - end]
        idx = np.arange(start - self.fade, stop - self.fade, dtype=np.int64) % self.unit.size
        return self.unit[idx] * (self.scale * env)


def _modulated(source, n: int, loop, dither: Dither):
    """One channel's run of the n samples `source` gives: whole when they are one piece, else in pieces
    (dac.dsd.pieces), the same bits, counts and trace."""
    if n <= _PC.PIECE_SAMPLES or not isinstance(loop, ChainLoop):
        return modulate(source(0, n), loop, dither)
    return _PC.modulate(source, n, loop, dither)


def _read_lines(bits_sig: np.ndarray, rate: int, period: int, lines) -> Optional[Tuple[float, float, str]]:
    """(the decoded amplitude over the asked, power-weighted over the lines; the weakest line's margin over the
    in-band floor, dB; how the spectrum was taken) from one channel's signal proper, read with dac.dsd.figures:
    whole periods with every line on a bin ("exact"), or, when the stream holds no whole period, one flat-top block
    with each line's lobe summed ("windowed"). None when there is nothing to read. The decimated rate is chosen so
    that its flat pass band holds every line as well as the band: a line in the decimator's transition band (21,609
    Hz at 44.1 kHz) would read low there, and the correction would then raise the level sent [design 5.5 "Level
    accuracy"]."""
    top = max([_T.UPPER_BAND_EDGE_HZ] + [float(k) * rate / period for k, _ in lines])
    # a long stream's first decimator stages are run in pieces: the same reading, without the stream as floats
    y, ry = _PC.reduced(bits_sig, rate, top, period) if len(bits_sig) > _PC.PIECE_SAMPLES else (bits_sig, rate)
    sp, how = _F.in_band_spectrum(y, ry, period=period // (rate // ry), band=(20.0, top))
    band = (sp.f >= 20.0) & (sp.f <= _T.UPPER_BAND_EDGE_HZ)
    if not np.any(band):
        return None
    floor = float(np.median(sp.pwr[band]))
    lobe = 0 if how == "exact" else _SP.LOBE_BINS[sp.window_name]
    num = den = 0.0
    worst = math.inf
    for k, amp in lines:
        f = float(k) * rate / period
        if f >= sp.fs / 2.0:
            continue
        if how == "exact":
            b = int(round(f / sp.bin_hz))
            p = float(sp.pwr[b])
        else:
            p = _SP.line_power(sp, f)
        got = math.sqrt(2.0 * p)
        num += got * amp
        den += amp * amp
        fl = floor * (2 * lobe + 1)
        worst = min(worst, 10.0 * math.log10(p / fl) if (p > 0 and fl > 0) else (math.inf if p > 0 else -math.inf))
    if den <= 0:
        return None
    return num / den, worst, how


# ---------------------------------------------------------------------------------------------------------------------
# The cache
# ---------------------------------------------------------------------------------------------------------------------

def _request_name(spec: _M.SignalSpec, seconds: float, prof: "_P.Profile") -> str:
    h = hashlib.sha256()
    h.update(spec.key().encode())
    h.update(b"\0" + repr(float(seconds)).encode())
    h.update(b"\0" + _P.fingerprint(prof).encode())
    h.update(b"\0" + str(RENDER_VERSION).encode())
    return CACHE_PREFIX + h.hexdigest()[:40] + ".npz"


def _to_json_lines(lines: Sequence[_M.Line]) -> list:
    return [l.to_json() for l in lines]


def _load(path: Path, spec: _M.SignalSpec) -> Optional[_M.DsdStream]:
    try:
        with np.load(path, allow_pickle=False) as z:
            n = int(z["n"])
            packed = z["packed"]
            meta = json.loads(str(z["meta"]))
        bits = np.unpackbits(packed, axis=0, count=n)
    except MemoryError:
        raise                             # (the file is there: made again, the stream would need more memory still)
    except Exception:
        return None
    if _M.digest(spec, bits) != meta.get("digest"):
        return None                       # damaged or not this stream: made again
    return _M.DsdStream(spec=spec, profile=meta["profile"], rate=int(meta["rate"]), bits=bits, lead=int(meta["lead"]),
                        tail=int(meta["tail"]), period=int(meta["period"]),
                        lines=tuple(_M.Line.from_json(d) for d in meta["lines"]), counts=meta["counts"],
                        figures=meta["figures"], digest=meta["digest"])


def _save(path: Path, st: _M.DsdStream) -> None:
    meta = {"profile": st.profile, "rate": int(st.rate), "lead": int(st.lead), "tail": int(st.tail),
            "period": int(st.period), "lines": _to_json_lines(st.lines), "counts": _M._plain(st.counts),
            "figures": _M._plain(st.figures), "digest": st.digest}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".part-", suffix=".npz")
    try:
        with os.fdopen(fd, "wb") as f:
            np.savez(f, n=np.int64(st.bits.shape[0]), packed=np.packbits(st.bits, axis=0), meta=np.array(json.dumps(meta)))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------------------------------------------------

def _check(spec: _M.SignalSpec, seconds: float) -> None:
    if not isinstance(spec, _M.SignalSpec):
        raise ValueError("render needs a SignalSpec")
    if spec.fmt != "dsd":
        raise ValueError(f"render makes DSD streams: the spec's fmt must be 'dsd', not {spec.fmt!r}")
    family_rate(spec.rate)
    if spec.bits != 1:
        raise ValueError(f"a DSD stream is 1 bit, not {spec.bits}")
    if spec.kind not in KINDS:
        raise SignalRefused("unknown_kind", f"There is no DSD signal of the kind “{spec.kind}”; the kinds are "
                            f"{', '.join(KINDS)}.", kind=spec.kind)
    s = float(seconds)
    if not (math.isfinite(s) and s > 0):
        raise ValueError(f"seconds must be a positive number, not {seconds!r}")


def choose_profile(spec: _M.SignalSpec, peak_db: Optional[float]) -> "_P.Profile":
    """spec.profile when given; otherwise the quiet profile when the signal's peak is within its highest level, and
    the high-level one above it."""
    if spec.profile is not None:
        return _P.profile(spec.profile, spec.rate)
    quiet = _P.profile("quiet", spec.rate)
    if peak_db is None or peak_db <= quiet.highest_db_sacd:
        return quiet
    return _P.profile("high-level", spec.rate)


def render(spec: _M.SignalSpec, *, seconds: float, cache_dir: Optional[Path] = None,
           allow_unstable: bool = False) -> _M.DsdStream:
    """The DsdStream of `spec` (fmt "dsd"): see the module's docstring. SignalRefused "above_profile_level" above the
    profile's measured highest level, "unstable" for a stream that fails the whole-stream watch (unless
    allow_unstable), "unknown_kind" for a kind not made as DSD; ValueError for a description that makes no sense."""
    _check(spec, seconds)
    seconds = float(seconds)
    rate = int(spec.rate)
    kind = spec.kind
    choose_profile(spec, None)                 # a loop that is not measured yet is refused before anything is made
    plan = None if kind in ("zero", "silence") else _plan(spec, rate, seconds)
    level = spec.level if spec.level is not None else DEFAULT_DB_SACD.get(kind)
    peak_db = None if plan is None else _peak_db(spec, kind, float(level), plan.peak_over_rms)
    prof = choose_profile(spec, peak_db)
    if peak_db is not None and peak_db > prof.highest_db_sacd + 1e-9:
        raise SignalRefused(
            "above_profile_level",
            f"The signal's peak, {_X.db(peak_db, 'dB SA-CD', signed=True)} as the level of a sine with the same peak, "
            f"is above the {prof.name} profile's measured highest level at this rate, "
            f"{_X.db(prof.highest_db_sacd, 'dB SA-CD', signed=True)}; lower it or choose another profile.",
            level=float(peak_db), highest=float(prof.highest_db_sacd), profile=prof.name, rate=rate)
    path = None
    if cache_dir is not None:
        path = Path(cache_dir) / _request_name(spec, seconds, prof)
        if path.exists():
            got = _load(path, spec)
            if got is not None:
                # a stream kept when allow_unstable was given is still not issued to a caller who didn't give it
                _refuse_unstable(got.counts, prof, rate, allow_unstable)
                return got
    st = _make(spec, seconds, prof, plan, level, peak_db, allow_unstable)
    if path is not None:
        _save(path, st)
    return st


def _refuse_unstable(counts: Dict[str, Any], prof, rate: int, allow_unstable: bool) -> None:
    """[design 5.5 "Whole-stream stability"]: a stream that failed (an early clip, or past the watch) is not issued."""
    if (counts["void"] or not counts["watch"]["ok"]) and not allow_unstable:
        why = ("its filter state grew steadily" if counts["watch"].get("growth") else
               "its filter state passed the watch")
        raise SignalRefused(
            "unstable",
            f"The {prof.name} profile's loop did not stay stable through this stream "
            f"({'an early integrator clipped' if counts['void'] else why}): "
            f"it is not issued.", profile=prof.name, rate=rate)


def _prepared(spec, prof, plan, level, fade, n_sig, run, correction, notes):
    """(each driven channel's unit period, the scale, the gain, the runs that stand as made) for _make: the level
    corrected once from the first driven channel's stream [design 5.5 "Level accuracy"], `correction` and `notes`
    filled as the stream's figures and notes carry them. `run(source, c)` is channel c's modulator, `source` an
    _Input."""
    rate = int(spec.rate)
    kind = spec.kind
    loop = prof.loop
    driven = [c for c, name in enumerate("LR") if name in spec.channels]
    scale = 0.0 if plan is None else _L.amp_of_sacd(float(level))
    if kind == "noise" and plan is not None:
        # noise's level is its RMS as the level of a sine with that RMS: the unit wave's peak is its crest
        scale = _L.amp_of_sacd(float(level)) / math.sqrt(2.0) * plan.peak_over_rms
    units = {} if plan is None else {c: _unit_period(plan, c, loop, rate, kind) for c in driven}
    period = 0 if plan is None else plan.period
    gain = 1.0
    results: Dict[int, Any] = {}
    if plan is not None and plan.lines:
        # [design 5.5 "Level accuracy"]: read the decoded level once on the first driven channel and adjust the
        # input
        c0 = driven[0]
        r0 = run(_Input(units[c0], scale, fade, n_sig), c0)
        lines0 = [(k, a * scale) for (c, k, a, ph, role, order) in plan.lines if c == c0]
        read = _read_lines(r0.bits[fade:fade + n_sig], rate, period, lines0)
        correction["linearDb"] = float(-20.0 * math.log10(abs(complex(_NT.stf_of(
            loop, np.array([plan.lines[0][1] * rate / period]), rate)[0]))))
        if read is not None and read[1] >= CORRECT_OVER_FLOOR_DB:
            ratio = read[0]
            gain = 1.0 / ratio
            correction["measuredDb"] = float(20.0 * math.log10(ratio))
            correction["appliedDb"] = float(20.0 * math.log10(gain))
            correction["how"] = read[2]
            if gain == 1.0:
                results[c0] = r0
            del r0
        else:
            correction["measuredDb"] = None
            correction["appliedDb"] = 0.0
            results[c0] = r0
            why = ("there is nothing in the band to read" if read is None else
                   f"its lines stand under {_X.num(CORRECT_OVER_FLOOR_DB, 'dB')} over the noise")
            notes.append(f"The level is corrected by the loop's signal transfer alone (the linear model): {why}.")
    return units, scale, gain, results


def channel_source(spec: _M.SignalSpec, *, seconds: float, channel: int = 0, prof: Any = None) -> _Input:
    """The input render() gives channel `channel`'s modulator for `spec` (a driven channel of a signal with a plan), as
    a source a stretch at a time (dac.dsd.pieces.Source, its length `.n`): faded in and out, divided by the loop's
    signal transfer and corrected by the level read from the stream, exactly as render() makes it, with the same
    dither seeds. `prof` is the profile (by default the one render() would choose); no level limit is applied. The
    profiles' highest levels are measured on it, so that each is measured with the signal as used [design 5.5 "The
    modulators": "measured with all of them as used"]."""
    _check(spec, seconds)
    seconds = float(seconds)
    rate = int(spec.rate)
    if spec.kind in ("zero", "silence") or "LR"[channel] not in spec.channels:
        raise ValueError(f"channel {channel} carries no planned signal in this spec")
    plan = _plan(spec, rate, seconds)
    level = spec.level if spec.level is not None else DEFAULT_DB_SACD.get(spec.kind)
    if prof is None:
        prof = choose_profile(spec, _peak_db(spec, spec.kind, float(level), plan.peak_over_rms))
    _, fade, n_sig = _sections(rate, seconds)

    def run(x: _Input, c: int):
        return _modulated(x, x.n, prof.loop, Dither(prof.dither.pp, channel_seed(spec.seed, c)))

    units, scale, gain, _ = _prepared(spec, prof, plan, level, fade, n_sig, run, {}, [])
    return _Input(units[channel], scale * gain, fade, n_sig)


def channel_input(spec: _M.SignalSpec, *, seconds: float, channel: int = 0, prof: Any = None) -> np.ndarray:
    """channel_source's whole input in one array."""
    x = channel_source(spec, seconds=seconds, channel=channel, prof=prof)
    return x(0, x.n)


def _make(spec, seconds, prof, plan, level, peak_db, allow_unstable) -> _M.DsdStream:
    rate = int(spec.rate)
    kind = spec.kind
    lead_s, fade, n_sig = _sections(rate, seconds)
    n_mod = fade + n_sig + fade
    total = lead_s + n_mod + lead_s
    bits = np.empty((total, 2), dtype=np.uint8)
    pattern = _DOP.silence_bits(lead_s, 1)[:, 0]
    bits[:lead_s] = pattern[:, None]
    bits[lead_s + n_mod:] = pattern[:, None]
    loop = prof.loop
    driven = [c for c, name in enumerate("LR") if name in spec.channels]
    counts_ch: Dict[str, Dict[str, Any]] = {}
    notes: List[str] = [] if plan is None else list(plan.notes)
    correction: Dict[str, Any] = {}
    lines_out: List[_M.Line] = []
    period = 0

    def run(x, c: int):
        return _modulated(x, n_mod, loop, Dither(prof.dither.pp, channel_seed(spec.seed, c)))

    if kind == "silence":
        bits[lead_s:lead_s + n_mod] = _DOP.silence_bits(n_mod, 1)
        period = 8
        notes.append("The silence pattern itself, four ones and four zeros a byte (SB Annex A); no modulator runs.")
    else:
        units, scale, gain, results = _prepared(spec, prof, plan, level, fade, n_sig, run, correction, notes)
        period = 0 if plan is None else plan.period
        for c in range(2):
            if c in results:
                continue
            if c in driven and plan is not None:
                results[c] = run(_Input(units[c], scale * gain, fade, n_sig), c)
            elif c not in driven and spec.zero == "codes":
                results[c] = None             # the silence pattern on an undriven channel
            else:
                results[c] = run(lambda a, b: np.zeros(b - a), c)
        del units
        for c in range(2):
            r = results.pop(c)
            if r is None:
                bits[lead_s:lead_s + n_mod, c] = _DOP.silence_bits(n_mod, 1)[:, 0]
                continue
            bits[lead_s:lead_s + n_mod, c] = r.bits
            early = list(r.clips[:prof.early])
            # [design 5.5 "Whole-stream stability", 15.2]: steady growth of the state, read as check 7 reads it
            gr = _C.steady_growth(r.state_trace_max) if r.state_trace_max is not None else None
            counts_ch["LR"[c]] = {"clips": [int(v) for v in r.clips], "overloads": int(r.overloads),
                                  "maxState": float(r.max_state), "qMax": float(r.q_max),
                                  "void": bool(any(v > 0 for v in early)),
                                  "growth": bool(gr is not None and gr["growth"])}
        if plan is not None:
            for (c, k, a, ph, role, order) in plan.lines:
                lines_out.append(_M.Line(freq=float(k) * rate / period, cycles=int(k), amp=float(a * scale),
                                         phase=float(ph), channel="LR"[c], role=role, order=int(order)))
        if kind == "zero":
            notes.append("The modulator fed zero: the stream's own idle noise.")
    counts = _counts(counts_ch, prof)
    _refuse_unstable(counts, prof, rate, allow_unstable)
    lead = lead_s + fade
    tail = fade + lead_s
    # a signal of several lines (a pair, a multitone, the polarity two-tone) has no one tone to read against: its
    # lines are named per channel so that the noise figure doesn't count them [design 5.5 "Every stream's own
    # figures"]; a gated burst's lines are not its whole signal, so it is left as it was
    lines_hz = None
    if plan is not None and plan.tone_hz is None and kind != "polarity-burst" and plan.lines:
        lines_hz = [[float(k) * rate / period for (c, k, a, ph, role, order) in plan.lines if c == ch]
                    for ch in range(2)]
    figs = _F.stream_figures(bits[lead:total - tail], rate, tone_hz=None if plan is None else plan.tone_hz,
                             period=period if period and period <= n_sig else 0, lines_hz=lines_hz)
    whole = max(_PC.modulation_peak(bits[:, c]) for c in range(2))
    figs["peakModulationWhole"] = whole
    figs["limitsOk"]["peakModulation"] = bool(figs["limitsOk"]["peakModulation"] and whole <= _T.DSD_MOD_LIMIT + 1e-12)
    figs["levelCorrection"] = correction
    figs["profile"] = {"name": prof.name, "highestDbSacd": prof.highest_db_sacd, "snrDb": prof.snr_db}
    figs["levelDbSacd"] = None if level is None or plan is None else float(level)
    figs["peakDbSacd"] = peak_db
    figs["renderNotes"] = notes
    return _M.DsdStream(spec=spec, profile=prof.name, rate=rate, bits=bits, lead=int(lead), tail=int(tail),
                        period=int(period), lines=tuple(lines_out), counts=counts, figures=figs,
                        digest=_M.digest(spec, bits))


def _counts(per: Dict[str, Dict[str, Any]], prof) -> Dict[str, Any]:
    """The stream's counts (DsdStream.counts, dac.model): clips per state and overloads over both channels, the
    largest state, void when an early integrator clipped, and the watch on the filter state ([design 5.5, 15.2]:
    MOD_STATE_WATCH_TIMES the profile's largest, or steady growth on either channel)."""
    order = prof.loop.order
    clips = [sum(p["clips"][k] for p in per.values()) for k in range(order)]
    max_state = max((p["maxState"] for p in per.values()), default=0.0)
    limit = _T.MOD_STATE_WATCH_TIMES * prof.max_state
    growth = bool(any(p.get("growth") for p in per.values()))
    return {"clips": clips, "overloads": int(sum(p["overloads"] for p in per.values())), "maxState": float(max_state),
            "void": bool(any(p["void"] for p in per.values())),
            "watch": {"limit": float(limit), "growth": growth, "ok": bool(max_state <= limit and not growth)},
            "earlyStates": int(prof.early),
            "channels": per}


# ---------------------------------------------------------------------------------------------------------------------
# DoP
# ---------------------------------------------------------------------------------------------------------------------

def _array_feed_class():
    from dac.sink import base as _B
    return _B.ArrayFeed


def dop_feed(stream: _M.DsdStream):
    """A Feed of the stream's DoP words (24-bit codes [DoP 1.1 §2], markers unbroken from the first sample of the lead
    to the last of the tail [design 4.4]), played once; it carries .carrier "dop", .signal the stream, .bits 24 and
    .carrier_rate. A stream too fast for DoP is refused (dac.sink.base.dop_carrier_rate)."""
    if not isinstance(stream, _M.DsdStream):
        raise ValueError(f"a DoP feed is made from a DsdStream, not {type(stream).__name__}")
    from dac.sink.base import dop_carrier_rate
    carrier_rate = dop_carrier_rate(int(stream.rate))
    words = _DOP.pack(stream.bits, 0)
    feed = _array_feed_class()(words, _T.DOP_WORD_BITS, loop=False)
    feed.carrier = "dop"
    feed.signal = stream
    feed.carrier_rate = carrier_rate
    return feed
