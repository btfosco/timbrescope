"""A simulated DAC on its own clock [design 13.1, 12.9]. The model is the program's own; where a behaviour imitates
something a source describes, the source is named beside it.

The DAC keeps time by its own clock: at analyzer time t (seconds since the program started) its time is

    tau(t) = t (1 + ppm 1e-6) + drift 1e-6 t^2 / 2 + wander(t) + jitter(t)

with wander a slow random walk (a few sinusoids of the frequency offset, random phases from the seed, RMS
`wander_ppm`, all below `wander_hz`) and jitter a sinusoid of peak J at f_j plus white timing noise. Sinusoidal jitter
of peak J puts a sideband each side of a tone at f, 20 log10(pi f J) dB under it, which is [Dunn 1992, 3.2, eq. 1] with
its peak-to-peak J_pp = 2 J.

A played signal is split in two [design 13.1]. Its ideal lines (given to play() in closed form) are computed at
the analyzer's instants as sums of sinusoids, A |H(f)| cos(2 pi f tau + phase + arg H(f)), together with their
images at k x rate +- f weighted by the filter, kept below half the analyzer's rate (the analyzer's own filter taken
as ideal, but for a smooth fall over the top 2 % of its band: dac.sim.interp.analyzer_cut). Only the difference
between the codes and those lines sampled at the DAC's frames (dither, rounding, a path's faults) goes through the
simulator's own interpolator (dac.sim.interp), evaluated at tau(t) x rate; that interpolator applies the same filter
response and the same cut, so a signal given with no lines (noise) comes out with the same filter. Before a play
starts and after it stops the frames are silence, so there the difference is minus the lines: the output starts and
stops as a band-limited DAC's does, with the lines exact throughout.

The gain error (gain_error_db, a function of a line's level in dBFS) belongs to the declared lines: each takes the
gain its level gets, through the edges too. A signal played with no lines has no level to key it on and takes none.

White jitter (jitter_rms_s) is timing noise of that RMS in 0 to half the DAC's rate, white at the analyzer's
instants, so the same density continues above half the DAC's rate when the analyzer runs faster.

The output stage is a fixed sequence of private stages (_reconstruct, _nonlinear, the list `extra_stages`,
_add_noise, the list `final_stages`) with `code_stages` applied to codes as they are fetched; further behaviours
append to those lists.

The further behaviours of [design 13.1], each off unless set, each reported in truth:

- headroom_db: an interpolator that saturates on peaks between samples [design X12]. The reconstructed waveform is held
  at full scale plus that headroom; with headroom_mode "wrap" it wraps round instead, the sign inverting as an
  overflowing accumulator's does [Dunn AN-5 pp. 98-99]. The hold acts on the continuous waveform, not on the analyzer's
  instants: the span (with CLIP_PAD samples of context each side) is raised to at least CLIP_FINE_HZ by a
  Kaiser-windowed sinc, held there, and only what the hold changed is band-limited to half the analyzer's rate and taken
  back to its instants (a real analyzer's anti-alias filter: the products don't fold back). So the same DAC reads the
  same compression and products at any capture rate; where nothing is held the output is unchanged.
- volume_db: a volume control on the output (a property: a sink may change it while playing, and a change clears
  the volts cache so a span read again takes the new level).
- idle_tone {"base_hz", "dbfs", "hz_per_lsb"}: a tone on each channel whose frequency follows that channel's slow DC
  offset, |base_hz + hz_per_lsb x the offset| (a real tone: a negative figure is the same tone), the offset in LSBs of
  the playing word, taken once per block of IDLE_BLOCK frames by a zero-phase low-pass of the codes (IDLE_DC_*: the slow
  offset sweep of [design 5.3], 1 Hz or slower, passes within 0.005 dB; 18 Hz and above, any tone played with it, is
  more than 135 dB down, so a tone under the sweep does not move it). Its phase runs on from block to block. It is an
  analogue-side tone, so the analyzer's cut applies: above half the analyzer's rate it is not seen (no alias). Idle
  tones that move with a DC level are as Dunn shows them [Dunn AN-5 pp. 107-108]. Optional keys make it the spread
  pattern [design T29] asks for, whose lines stand under a spectrum's floor while its waveform and autocorrelation do
  not: "harmonics" K and "from_harmonic" k0 (both 1 by default: the sine) make it the harmonics k f of that frequency
  for k = k0 to K, each at "dbfs", their phases k times the tone's: in closed form sum_k cos(k phi), a band-limited
  pattern repeating at the tone's frequency, its power spread over K - k0 + 1 lines; "from_lsb" and "to_lsb" make it
  sound only while the channel's offset (signed, as the block's frequency takes it) lies between them, as a DAC whose
  idle tone shows only over a narrow span of offsets [Dunn AN-5 pp. 107-108]. idle_tone_lines(dc) gives the law: the
  lines at an offset.
- mute_after: the output falls silent (the DAC's own noise too) once that many frames of all-zero codes on both channels
  have passed, as DACs that mute on digital zero do [Dunn AN-5 p. 106] (one common chip after 1024 by default: Texas
  Instruments PCM512x data sheet SLAS763C, named in [design 18]), and wakes on the first
  non-zero code; dither keeps it awake. Counted afresh from the start of each play, which starts awake; with nothing
  playing (before the first play) it is silent. A DoP stream never has all-zero words, so it never mutes here.
- dsd {"accepts", "level_db", "filter_hz"}: a stream played with carrier "dop" to a DAC that accepts DoP is unpacked
  (dac.files.dop) and followed frame by frame with dac.files.dop.lock_states. While locked its DSD bits are decoded
  through the DAC's own low-pass (a zero-phase fifth-order Butterworth magnitude at filter_hz, 30 dB per octave, the
  slope of the SA-CD measuring filter and post-filter [SA-CD Part 2 D.1, E.2]; 50 kHz by default) and taken down to the
  carrier rate, with 0 dB SA-CD (a sine of peak half the full modulation [SA-CD Part 2 D.2]) reaching PCM full scale
  less level_db's offset (0 dB by the Scarlet Book's recommendation [SA-CD Part 2 E.1], about -6 dB on many DACs
  [design 9.2]). Not locked (no DoP support, or a lost marker until 32 good ones have passed [DoP 1.1 §4]) the words
  play as PCM: the hiss of [design 4.4]. A stream played with carrier "dsd-file" is DSD's own bits, as a player that
  sends no DoP hands them over: decoded in the same way, sixteen bits to a frame, with nothing to lock to; a DAC that
  takes no DSD stays silent on it. The demo's file player plays a file so where it is too fast for DoP (app.dacplayer).
  A DoP stream's lines are its DSD lines, so the whole of it goes through the
  interpolator; truth gives the lines as decoded, and "dop_lock" the frames of the latest DoP play where the receiver
  locked and lost lock, as far as the renders have reached (frames fetched only for the filter's look-ahead are not
  reported until a render reaches them).

- player {"idle", "under_dbfs", "sideband"}: the DAC is fed by a player that converts what it plays (a long
  linear-phase oversampling filter, then a one-bit modulator). The filter is LONG_PASS_EDGE to LONG_STOP_EDGE of the
  rate, so a tone 50 Hz under half the rate comes through and its image does not; "idle" [(Hz, dBFS), ...] are
  the modulator's own idle tones, sounding only while the codes' RMS is under under_dbfs
  (PLAYER_IDLE_UNDER_DBFS); "sideband" (Hz, dB) is a pair of lines that far either side of each of the signal's, that
  far under it. The program's own model of a kind of player, not of any product.

They run in this order: the saturating interpolator, the volume control, the idle tone (an analogue-side tone, so
the volume leaves it), the player's own tones, the DAC's noise, the mute.

It shares no machinery with the analysis (dac.clock) [design 13.1], and never imports the app.
"""
from __future__ import annotations

import functools
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import text as _text
from dac import thresholds as _T
from dac.files import dop as _dop
from dac.sim import interp
from dac.sink.base import dop_carrier_rate

FILTERS = ("sharp", "slow", "minimum", "none")
_LONG = "a converting player's long filter"      # not a DAC's own: only with SimulatedDac's player

# The reconstruction filters' shapes, in fractions of the DAC's rate [design 13.1]: the simulator's own models of a
# sharp, a slow, a minimum-phase and no filter, set by these figures (none is a particular DAC's).
SHARP_PASS_EDGE = 0.4535       # flat to here (20 kHz at 44.1 kHz)
SHARP_STOP_EDGE = 0.5          # 100 dB down from half the rate (an S-curve in dB between)
STOP_DB = -100.0
LONG_PASS_EDGE = 0.4988        # a converting player's long filter: flat to here ...
LONG_STOP_EDGE = 0.5011        # ... and LONG_STOP_DB down from here (50 Hz past half of 44.1 or 48 kHz)
LONG_STOP_DB = -160.0
PLAYER_IDLE_UNDER_DBFS = -93.0   # its modulator's idle tones sound under signals weaker than this (RMS)
SLOW_3DB_AT = 0.45             # the slow filter's half-power point
SLOW_ORDER = 10                # its fall in dB goes as (u / 0.45)^10: -3.25 dB at 0.4535, -22 dB at 0.55
NOISE_BAND_HZ = 19980.0        # 20 Hz to 20 kHz: the band the noise levels are stated in, as qa403/fake.py has it
WANDER_PARTS = 4               # sinusoids making the wander
WANDER_LOW = 0.1               # the slowest wander sinusoid, as a fraction of wander_hz
NOISE_BLOCK = 1 << 16          # analyzer samples per block of noise drawn from its own seeded generator
NL_PAD = 32                    # analyzer samples each side kept for band-limiting the nonlinearity's products
NL_BETA = 10.0                 # the Kaiser window of that band-limiting filter
KEEP_SEGMENTS = 8              # plays remembered, so a render may reach back over a switch
KEEP_BITS_SEGMENTS = 2         # ... of a DSD file's own bits: the one playing and the one before (each may be 0.2 GB)
DSD_BITS = "dsd-file"          # the carrier of a DSD stream's own bits (dac.sink.base.CARRIERS)
HEADROOM_MODES = ("clip", "wrap")   # what the saturating interpolator does beyond its headroom [design X12]
IDLE_BLOCK = 2048              # frames per step of the idle tone's frequency (43 ms at 48 kHz)
IDLE_DC_SPAN_S = 0.5           # the DC offset's low-pass: a Kaiser-windowed sinc this long, centred on each block,
IDLE_DC_CUT_HZ = 8.0           # cut here: 1 Hz passes within 0.005 dB, 18 Hz and above are more than 135 dB down
IDLE_DC_BETA = 14.0
CLIP_FINE_HZ = 3.072e6         # the saturating interpolator holds the waveform on a grid at least this fine
CLIP_PAD = 64                  # analyzer samples of context each side, and the half width of its two filters
CLIP_BETA = 12.0               # their Kaiser window
CLIP_GUARD_DB = -6.0           # a span whose samples stay this far under the headroom has no peak between them there
DSD_FILTER_ORDER = 5           # the DSD path's own low-pass: 30 dB per octave [SA-CD Part 2 D.1, E.2]
DOP_CUT_FROM = 0.75            # the DSD decimation's cut falls from this fraction of half the carrier rate to nothing
DOP_WORD_BITS = _T.DOP_WORD_BITS   # a DoP word: an 8-bit marker over 16 DSD bits [DoP 1.1 §2; design 4.4]
DOP_PAD_WORDS = 256            # DoP words decoded beyond each side of a fetch (the low-pass's reach; > 32 for lock)
DOP_PAD_TO_HZ = 768000         # up to this carrier (DSD256's); above it as many times more as keep it as long in time
CHANNELS = ("L", "R")
_NP_PER_DB = math.log(10.0) / 20.0

# streams of the seeded generators
_S_WANDER, _S_NOISE_L, _S_NOISE_R, _S_JITTER = 1, 2, 3, 4


# ---------------------------------------------------------------------------------------------------------- filters

def _sharp_db(a: np.ndarray) -> np.ndarray:
    """0 dB to 0.4535 of the rate, then an S-curve in dB (two parabolas meeting half way, smooth at both ends) to
    100 dB down at half the rate, and 100 dB down beyond."""
    z = np.clip((a - SHARP_PASS_EDGE) / (SHARP_STOP_EDGE - SHARP_PASS_EDGE), 0.0, 1.0)
    fall = np.where(z <= 0.5, 2 * z * z, 1 - 2 * (1 - z) ** 2)
    return STOP_DB * fall


def _x2logx(x: np.ndarray) -> np.ndarray:
    ax = np.abs(x)
    return np.where(ax > 0, x * x * np.log(np.where(ax > 0, ax, 1.0)), 0.0)


def _minimum_phase(u: np.ndarray) -> np.ndarray:
    """The minimum phase of the sharp magnitude, in closed form: minus the Hilbert transform of ln|H|, the textbook
    relation between the magnitude and phase of a minimum-phase response.

    ln|H| is the stop band's constant plus g, a piecewise quadratic of compact support (the passband's 100 dB in
    nepers falling by the S-curve). Its Hilbert transform is (1 / 2 pi) sum_k dc_k (u - v_k)^2 ln|u - v_k| over the
    knots v_k where g'' jumps by dc_k (the polynomial terms cancel because g has compact support); the constant's
    is zero. The minimum phase is minus that transform."""
    c = -STOP_DB * _NP_PER_DB
    w = SHARP_STOP_EDGE - SHARP_PASS_EDGE
    j = 4 * c / (w * w)
    mid = SHARP_PASS_EDGE + w / 2
    knots = ((SHARP_PASS_EDGE, -j), (mid, 2 * j), (SHARP_STOP_EDGE, -j),
             (-SHARP_STOP_EDGE, j), (-mid, -2 * j), (-SHARP_PASS_EDGE, j))
    hil = sum(dc * _x2logx(u - v) for v, dc in knots) / (2 * math.pi)
    return -hil


def response_u(name: str, u) -> np.ndarray:
    """The filter's complex response at u = frequency over the DAC's rate (either sign, any size: images too)."""
    if name == _LONG:                      # a converting player's (SimulatedDac's player), linear phase
        z = np.clip((np.abs(np.asarray(u, dtype=float)) - LONG_PASS_EDGE) / (LONG_STOP_EDGE - LONG_PASS_EDGE), 0.0, 1.0)
        return 10.0 ** (LONG_STOP_DB / 20.0 * np.where(z <= 0.5, 2 * z * z, 1 - 2 * (1 - z) ** 2)) + 0j
    if name not in FILTERS:
        raise ValueError(f"unknown filter {name!r}; one of {', '.join(FILTERS)}")
    u = np.asarray(u, dtype=float)
    if name == "none":                     # zero-order hold: sin x / x and half a frame's delay (textbook)
        return np.sinc(u) * np.exp(-1j * np.pi * u)
    a = np.abs(u)
    if name == "slow":
        db = np.maximum(STOP_DB, -10 * math.log10(2.0) * (a / SLOW_3DB_AT) ** SLOW_ORDER)
    else:
        db = _sharp_db(a)
    mag = 10.0 ** (db / 20.0)
    if name == "minimum":
        return mag * np.exp(1j * _minimum_phase(u))
    return mag + 0j                        # linear phase, its delay taken as zero


def filter_response(name: str, f_hz, rate: float) -> np.ndarray:
    """The filter's complex response at f_hz for a DAC running at `rate`."""
    return response_u(name, np.asarray(f_hz, dtype=float) / float(rate))


def _plan(name: str, rate: int, fs: int) -> interp.Plan:
    return interp.cached_plan(("dac.sim", name), lambda u: response_u(name, u), fs / (2.0 * rate))


# ---------------------------------------------------------------------------------------------------------- plays

@dataclass
class _Segment:
    """One play: frames 0.. of `frames` from analyzer time start_s, on the DAC's clock."""
    rate: int
    bits: int
    frames: Callable[[int, int], np.ndarray]
    lines: Tuple[Tuple[float, float, float, str], ...]
    start_s: float
    tau0: float                      # the DAC's (smooth) time at start_s
    end: Optional[int]               # frames played before it stopped (None: still playing)
    carrier: str
    closed: Dict[int, tuple] = field(default_factory=dict)   # per analyzer rate: the lines and images to sum

    @property
    def scale(self) -> float:
        return float(2 ** (self.bits - 1))


@dataclass
class _Span:
    """What one render works on, handed to every stage."""
    fs: int
    t0_s: float
    n: int
    t: np.ndarray                    # the analyzer's instants, absolute (for jitter and noise)
    rel: np.ndarray                  # the same instants since t0_s (for timing: nothing large is added to them)
    k0: int
    interior: np.ndarray             # analyzer samples where the output is a play's lines plus a small rest
    parts: List[_Segment]            # plays whose output is their lines somewhere in the span (see interior)
    pad: int = 0                     # samples of context each side of what render() returns (the saturation's)


def _normal_blocks(seed: int, stream: int, fs: int, k0: int, n: int) -> np.ndarray:
    """Standard normal values for analyzer samples k0..k0+n, each block of NOISE_BLOCK from its own generator, so
    a span gives the same values however the renders are cut."""
    out = np.empty(n)
    k = k0
    while k < k0 + n:
        b = k // NOISE_BLOCK
        rng = np.random.default_rng([seed, stream, fs, b + (1 << 40)])
        block = rng.standard_normal(NOISE_BLOCK)
        lo = k - b * NOISE_BLOCK
        take = min(NOISE_BLOCK - lo, k0 + n - k)
        out[k - k0:k - k0 + take] = block[lo:lo + take]
        k += take
    return out


def _channel_index(channel: str) -> int:
    c = str(channel).strip().upper()
    for prefix in ("IN ", "OUT "):
        if c.startswith(prefix):
            c = c[len(prefix):]
    c = {"LEFT": "L", "RIGHT": "R"}.get(c, c)
    if c not in CHANNELS:
        raise ValueError(f"channel must be 'L' or 'R', not {channel!r}")
    return CHANNELS.index(c)


class SimulatedDac:
    """A DAC with its own clock and output stage [design 13.1]. See the module's docstring for the model."""

    def __init__(self, *, name: str = "Simulated DAC", full_scale_v: float = 2.0, ppm: float = 0.0,
                 drift_ppm_per_s: float = 0.0, wander_ppm: float = 0.0, wander_hz: float = 0.05, seed: int = 1,
                 filter: str = "sharp", noise_v: float = 0.0, a2: float = 0.0, a3: float = 0.0,
                 gain_error_db: Optional[Callable[[float], float]] = None,
                 jitter_sine: Optional[Tuple[float, float]] = None, jitter_rms_s: float = 0.0,
                 channel_gain_db: Tuple[float, float] = (0.0, 0.0),
                 mute_after: Optional[int] = None, headroom_db: Optional[float] = None, headroom_mode: str = "clip",
                 idle_tone: Optional[Dict[str, float]] = None, volume_db: float = 0.0,
                 dsd: Optional[Dict[str, Any]] = None, player: Optional[Dict[str, Any]] = None):
        if filter not in FILTERS:
            raise ValueError(f"unknown filter {filter!r}; one of {', '.join(FILTERS)}")
        if not full_scale_v > 0:
            raise ValueError("full_scale_v must be positive")
        if wander_ppm and not wander_hz > 0:
            raise ValueError("wander_hz must be positive")
        if noise_v < 0 or jitter_rms_s < 0 or wander_ppm < 0:
            raise ValueError("noise_v, jitter_rms_s and wander_ppm cannot be negative")
        if gain_error_db is not None and not callable(gain_error_db):
            raise ValueError("gain_error_db must be a callable of the level in dBFS, or None")
        if jitter_sine is not None:
            peak, hz = jitter_sine
            if peak < 0 or not hz > 0:
                raise ValueError("jitter_sine is (peak seconds >= 0, frequency Hz > 0)")
            jitter_sine = (float(peak), float(hz))
        if len(tuple(channel_gain_db)) != 2:
            raise ValueError("channel_gain_db is (left dB, right dB)")
        self.name = str(name)
        self.full_scale_v = float(full_scale_v)
        self.ppm = float(ppm)
        self.drift_ppm_per_s = float(drift_ppm_per_s)
        self.wander_ppm = float(wander_ppm)
        self.wander_hz = float(wander_hz)
        self.seed = int(seed)
        self.filter = filter
        self.noise_v = float(noise_v)
        self.a2 = float(a2)
        self.a3 = float(a3)
        self.gain_error_db = gain_error_db
        self.jitter_sine = jitter_sine
        self.jitter_rms_s = float(jitter_rms_s)
        self.channel_gain_db = tuple(float(g) for g in channel_gain_db)
        self.now_s = 0.0
        # Further behaviours hook in here: code_stages(codes [n, 2] int, first_frame, segment) -> codes, applied in
        # order to every fetch (dac.sim.faults puts the path's faults there); extra_stages(dac, volts [n, 2], span) ->
        # volts, applied in order after the nonlinearity and before the noise. `faults` and `behaviours` are reported
        # in truth.
        self.code_stages: List[Callable[[np.ndarray, int, Any], np.ndarray]] = []
        self.extra_stages: List[Callable[["SimulatedDac", np.ndarray, _Span], np.ndarray]] = []
        self.faults: List[Any] = []
        self.behaviours: Dict[str, Any] = {}
        self._segments: List[_Segment] = []
        self._cache: Optional[Tuple[Tuple[int, float, int], np.ndarray]] = None
        # the further behaviours of [design 13.1]: stages that do nothing while their setting is off
        if mute_after is not None and (isinstance(mute_after, bool) or int(mute_after) != mute_after
                                       or mute_after < 1):
            raise ValueError("mute_after is a whole number of frames, 1 or more, or None")
        if headroom_db is not None and not (math.isfinite(float(headroom_db)) and headroom_db >= 0):
            raise ValueError("headroom_db is dB over full scale, 0 or more, or None")
        if headroom_mode not in HEADROOM_MODES:
            raise ValueError(f"headroom_mode is one of {', '.join(HEADROOM_MODES)}")
        self.mute_after = None if mute_after is None else int(mute_after)
        self.headroom_db = None if headroom_db is None else float(headroom_db)
        self.headroom_mode = headroom_mode
        self.volume_db = float(volume_db)
        self.idle_tone = _check_idle(idle_tone)
        self.dsd = _check_dsd(dsd)
        self._dop_log: Dict[str, Any] = {"lost": set(), "locked": set(), "reach": -1}
        self.extra_stages += [_saturate, _volume, _idle]
        self.player = None if player is None else dict(player)
        if self.player is not None:
            self.filter = _LONG
            self.extra_stages.append(_player_tones)
        self.final_stages: List[Callable[["SimulatedDac", np.ndarray, _Span], np.ndarray]] = [_mute]
        rng = np.random.default_rng([self.seed, _S_WANDER])
        hz = self.wander_hz * rng.uniform(WANDER_LOW, 1.0, WANDER_PARTS)
        ph = rng.uniform(0.0, 2 * math.pi, WANDER_PARTS)
        amp = self.wander_ppm * math.sqrt(2.0 / WANDER_PARTS)        # each part's peak, ppm: their sum has RMS wander_ppm
        self._wander = tuple((float(h), float(amp), float(p)) for h, p in zip(hz, ph)) if self.wander_ppm else ()

    @property
    def volume_db(self) -> float:
        """The output's volume control in dB."""
        return self._volume_db

    @volume_db.setter
    def volume_db(self, db: float) -> None:
        db = float(db)
        if not math.isfinite(db):
            raise ValueError("volume_db must be a finite number of dB")
        self._volume_db = db
        self._cache = None                       # a span read again takes the new level

    # -------------------------------------------------------------------------------------------------- the clock

    def _wander_s(self, t) -> np.ndarray:
        """The wander's time error: the integral of its frequency offset, zero at t = 0."""
        t = np.asarray(t, dtype=float)
        w = np.zeros_like(t)
        for hz, amp, ph in self._wander:
            w = w + amp * 1e-6 * (np.sin(2 * math.pi * hz * t + ph) - math.sin(ph)) / (2 * math.pi * hz)
        return w

    def dac_time(self, t_s) -> np.ndarray:
        """The DAC's smooth time (no jitter) at analyzer time t_s: offset, drift and wander."""
        t = np.asarray(t_s, dtype=float)
        return t * (1 + self.ppm * 1e-6) + self.drift_ppm_per_s * 1e-6 * t * t / 2 + self._wander_s(t)

    def ppm_at(self, t_s) -> np.ndarray:
        """The DAC's frequency offset in ppm at analyzer time t_s (offset, drift and wander together)."""
        t = np.asarray(t_s, dtype=float)
        w = np.zeros_like(t)
        for hz, amp, ph in self._wander:
            w = w + amp * np.cos(2 * math.pi * hz * t + ph)
        return self.ppm + self.drift_ppm_per_s * t + w

    def _since(self, seg: _Segment, t0: float, rel) -> np.ndarray:
        """The DAC's smooth time since a play started at the analyzer instants t0 + rel. The time since the start is
        formed as (t0 - start) + rel, never from an absolute instant, so it keeps its precision however long the
        program has run; only the small drift and wander terms use the absolute time."""
        s0 = seg.start_s
        rel = np.asarray(rel, dtype=float)
        d = (float(t0) - s0) + rel
        t = float(t0) + rel
        return (d * (1 + self.ppm * 1e-6 + self.drift_ppm_per_s * 1e-6 * (t + s0) / 2)
                + (self._wander_s(t) - self._wander_s(s0)))

    def _sine_jitter(self, t: np.ndarray):
        if self.jitter_sine is None or not self.jitter_sine[0]:
            return 0.0
        peak, hz = self.jitter_sine
        return peak * np.sin(2 * math.pi * hz * t)

    def _white_jitter_sigma(self, rate: int, fs: int) -> float:
        """jitter_rms_s is the RMS of the white timing noise in 0 to half the DAC's rate; drawn at the analyzer's
        instants it keeps that density, so the RMS over the analyzer's whole band is sqrt(fs / rate) times it."""
        return self.jitter_rms_s * math.sqrt(fs / float(rate))

    # -------------------------------------------------------------------------------------------------- playing

    def play(self, *, rate: int, bits: int, frames: Callable[[int, int], np.ndarray],
             lines: Sequence[Tuple[float, float, float, str]], start_s: float, length: Optional[int] = None,
             carrier: str = "pcm") -> None:
        """Play frames(start, n) (int codes [n, 2] in units of `bits`) from analyzer time start_s, at `rate` on the
        DAC's clock. `lines` (freq_hz, amp_fs, phase_rad, channel) are the signal's ideal lines: cosines of peak
        amp_fs (fraction of full scale) and phase at frame 0. `length` frames, or until stop(). A play replaces the
        one before. Any carrier plays its frames as PCM here, but for a DSD stream's own bits (carrier DSD_BITS):
        there `rate` is the DSD rate, `bits` 1, and frames(start, n) gives n samples of 0 and 1, `length` of them. DoP
        words at a carrier rate DoP is not sent at are refused (dac.sink.base.dop_carrier_rate)."""
        rate = int(rate)
        bits = int(bits)
        if rate <= 0:
            raise ValueError("rate must be positive")
        if not 1 <= bits <= 32:
            raise ValueError("bits must be 1 to 32")
        if not callable(frames):
            raise ValueError("frames must be a callable frames(start, n)")
        if length is not None and int(length) < 0:
            raise ValueError("length cannot be negative")
        carrier = str(carrier)
        dop_lines = dsd_lines = None
        if carrier == "dop":
            if bits < DOP_WORD_BITS:
                raise ValueError("DoP words are 24 bits; a stream of fewer bits can't carry them")
            dop_carrier_rate(_dop.dsd_rate_of_carrier(rate))
            # a DoP stream's lines are its DSD lines (amplitudes of full modulation), not the PCM the words make
            dop_lines, lines = list(lines), ()
            self._dop_log = {"lost": set(), "locked": set(), "reach": -1}     # frames of this play
            if self.dsd is not None and self.dsd["accepts"]:
                frames = _DopDecoder(self, frames, rate, bits)
        elif carrier == DSD_BITS:
            if bits != 1 or rate % _dop.BITS_PER_WORD:
                raise ValueError(f"a DSD stream's own bits are 1 bit at a DSD rate, not {bits} bits at {rate} Hz")
            dsd_lines, lines = list(lines), ()
            rate, bits, samples = rate // _dop.BITS_PER_WORD, DOP_WORD_BITS, length
            length = None if samples is None else -(-int(samples) // _dop.BITS_PER_WORD)
            frames = (_BitsDecoder(self, frames, rate, samples) if self.dsd is not None and self.dsd["accepts"] else
                      lambda start, n: np.zeros((n, 2)))
        norm = []
        for ln in lines:
            f, a, ph, ch = ln
            f, a, ph = float(f), float(a), float(ph)
            if not 0.0 <= f <= rate / 2.0:
                raise ValueError(f"a line at {f} Hz is outside 0 to half the rate ({rate / 2} Hz)")
            norm.append((f, a, ph, CHANNELS[_channel_index(ch)]))
        self._stop_all(start_s)
        seg = _Segment(rate=rate, bits=bits, frames=frames, lines=tuple(norm), start_s=float(start_s),
                       tau0=float(self.dac_time(start_s)), end=None if length is None else int(length),
                       carrier=str(carrier))
        self._segments.append(seg)
        del self._segments[:-KEEP_SEGMENTS]
        old = [s for s in self._segments if s.carrier == DSD_BITS][:-KEEP_BITS_SEGMENTS]
        self._segments = [s for s in self._segments if not any(s is o for o in old)]
        self._cache = None
        if dop_lines is not None:
            self.behaviours["dop"] = self._dop_truth(dop_lines, rate)
        else:
            self.behaviours.pop("dop", None)
        if dsd_lines is not None:
            self.behaviours["dsd_bits"] = self._dsd_truth(dsd_lines, rate, "This DAC takes no DSD: it stays silent")
        else:
            self.behaviours.pop("dsd_bits", None)

    def _stop_all(self, at_s: float) -> None:
        for seg in self._segments:
            played = int(math.ceil(float(self._since(seg, at_s, 0.0)) * seg.rate))
            played = max(played, 0)
            end = played if seg.end is None else min(seg.end, played)
            if end != seg.end:
                seg.__dict__.pop("_idle", None)  # the idle tone's offset looks ahead: worked out again past the stop
            seg.end = end

    def stop(self, at_s: float) -> None:
        """Stop playing at analyzer time at_s: frames from then on are silence."""
        self._stop_all(at_s)
        self._cache = None

    # -------------------------------------------------------------------------------------------------- rendering

    def _gain(self, amp: float) -> float:
        if self.gain_error_db is None or amp <= 0:
            return 1.0
        return 10.0 ** (float(self.gain_error_db(20 * math.log10(amp))) / 20.0)

    def _closed_terms(self, seg: _Segment, fs: int):
        """Per line and image below half the analyzer's rate: (channel, cycles per frame, amplitude, phase)."""
        got = seg.closed.get(fs)
        if got is not None:
            return got
        band_u = fs / (2.0 * seg.rate)
        top = fs / 2.0
        terms = []
        for f, amp, ph, ch in seg.lines:
            if amp == 0:
                continue
            a = amp * self._gain(abs(amp))
            c = CHANNELS.index(ch)
            k = 0
            while k * seg.rate - f < top:
                # the line itself, then the images either side of each multiple of the rate (the one below has
                # the phase reversed: cos(2 pi (k rate - f) n / rate - phase) is the same sequence)
                pairs = ((f, ph),) if k == 0 else ((k * seg.rate - f, -ph), (k * seg.rate + f, ph))
                for fi, phi in pairs:
                    cut = float(interp.analyzer_cut(fi / seg.rate, band_u)) if fi >= 0 else 0.0
                    if cut > 0:
                        h = complex(response_u(self.filter, fi / seg.rate)) * cut
                        if abs(h) > 0:
                            terms.append((c, fi / seg.rate, a * abs(h), phi + math.atan2(h.imag, h.real)))
                k += 1
        got = seg.closed[fs] = tuple(terms)
        return got

    def _closed(self, seg: _Segment, q: np.ndarray, fs: int) -> np.ndarray:
        """The lines and their images in closed form at frame positions q (fractions of full scale)."""
        out = np.zeros((len(q), 2))
        for c, cyc, a, ph in self._closed_terms(seg, fs):
            out[:, c] += a * np.cos(2 * math.pi * np.mod(cyc * q, 1.0) + ph)
        return out

    def _ideal_frames(self, seg: _Segment, a: int, b: int, gain: bool = False) -> np.ndarray:
        """The ideal lines at frames a..b (fractions of full scale), as the codes approximate them; with `gain`, each
        line times its gain error's gain (the lines as the closed form plays them)."""
        n = np.arange(a, b, dtype=float)
        out = np.zeros((b - a, 2))
        for f, amp, ph, ch in seg.lines:
            g = self._gain(abs(amp)) if gain else 1.0
            if g:
                out[:, CHANNELS.index(ch)] += g * amp * np.cos(2 * math.pi * np.mod(f / seg.rate * n, 1.0) + ph)
        return out

    def _fetch(self, seg: _Segment, a: int, n: int) -> np.ndarray:
        codes = np.asarray(seg.frames(a, n))
        if codes.shape != (n, 2):
            raise ValueError(f"frames({a}, {n}) gave shape {codes.shape}, not ({n}, 2)")
        for stage in self.code_stages:
            codes = np.asarray(stage(codes, a, seg))
        return codes.astype(float) / seg.scale

    def _peaks(self) -> np.ndarray:
        """Each channel's full-scale peak in volts."""
        return self.full_scale_v * math.sqrt(2.0) * 10.0 ** (np.asarray(self.channel_gain_db) / 20.0)

    def _reconstruct(self, span: _Span) -> np.ndarray:
        """Stage 1: the lines in closed form plus the remainder through the interpolator, in volts [n, 2]."""
        out = np.zeros((span.n, 2))
        white = None
        if self.jitter_rms_s:
            white = _normal_blocks(self.seed, _S_JITTER, span.fs, span.k0, span.n)
        sine = self._sine_jitter(span.t)
        for seg in self._segments:
            jit = sine if white is None else sine + white * self._white_jitter_sigma(seg.rate, span.fs)
            q = (self._since(seg, span.t0_s, span.rel) + jit) * seg.rate
            plan = _plan(self.filter, seg.rate, span.fs)
            end = math.inf if seg.end is None else seg.end
            lo = int(math.floor(q.min())) - plan.back
            hi = int(math.ceil(q.max())) + plan.ahead
            a, b = max(lo, 0), int(min(hi + 1, end))
            log = getattr(seg.frames, "log", None)
            shown = q[span.pad:span.n - span.pad]
            if log is not None and len(shown):   # a DoP decoder: the receiver's log is reported as far as this
                log["reach"] = max(log["reach"], min(int(math.floor(shown.max())), int(min(end, 1 << 62)) - 1))
            if b <= a:
                continue
            if seg.carrier == DSD_BITS:          # decoded a block at a time: a second of DSD1024 is 1.6 GB as numbers
                out += interp.interpolate_blocks(lambda i, j, s=seg: self._fetch(s, i, j - i), a, b, 2, q, plan)
                continue
            codes = self._fetch(seg, a, b - a)
            if not seg.lines:
                out += interp.interpolate(codes, a, q, plan)
                continue
            # The lines in closed form at every instant, and through the interpolator what the frames differ from
            # them by: inside the play the codes less the lines, outside it (silence) minus the lines as the closed
            # form plays them (with their gain), so nothing steps where the play starts or stops.
            rest = -self._ideal_frames(seg, lo, hi + 1, gain=self.gain_error_db is not None)
            rest[a - lo:b - lo] = codes - self._ideal_frames(seg, a, b)
            out += interp.interpolate(rest, lo, q, plan) + self._closed(seg, q, span.fs)
            # where the play covers the filter's reach, the output is its lines (within NEAR_TOL) plus a small rest
            near = (np.floor(q) - plan.near_back >= 0) & (np.ceil(q) + plan.near_ahead <= end - 1)
            if near.any():
                span.interior |= near
                span.parts.append(seg)
        return out * self._peaks()[None, :]

    def _law(self, v: np.ndarray) -> np.ndarray:
        p = self.full_scale_v * math.sqrt(2.0)
        return self.a2 * v * v / p + self.a3 * v * v * v / (p * p)

    def _nonlinear(self, v: np.ndarray, span: _Span) -> np.ndarray:
        """Stage 2: y = v + a2 v^2 / P + a3 v^3 / P^2, P the full-scale peak. Products of the closed-form lines are
        worked out at three times the analyzer's rate and band-limited to half its rate, so they don't fold back
        (the analyzer's filter taken as ideal); the small rest's products are taken as they fall."""
        if not (self.a2 or self.a3):
            return v
        y = v + self._law(v)
        if not span.parts:
            return y
        fs, n, pad = span.fs, span.n, NL_PAD
        rel3 = (np.arange(3 * (n + 2 * pad)) / 3.0 - pad) / fs
        lines3 = np.zeros((len(rel3), 2))
        sine = self._sine_jitter(span.t0_s + rel3)
        for seg in span.parts:
            q3 = (self._since(seg, span.t0_s, rel3) + sine) * seg.rate
            lines3 += self._closed(seg, q3, fs)
        lines3 *= self._peaks()[None, :]
        prod = self._law(lines3)
        m = np.arange(-3 * pad, 3 * pad + 1)
        h = np.sinc(m / 3.0) * np.kaiser(len(m), NL_BETA)
        h /= h.sum()
        for c in range(2):
            band = np.convolve(prod[:, c], h, mode="valid")[::3][:n]
            raw = prod[3 * pad::3, c][:n]
            y[span.interior, c] += (band - raw)[span.interior]
        return y

    def _add_noise(self, v: np.ndarray, span: _Span) -> np.ndarray:
        """Last stage: the output's own white noise, noise_v RMS in 20 Hz to 20 kHz, at the analyzer's rate."""
        if not self.noise_v:
            return v
        sigma = self.noise_v * math.sqrt((span.fs / 2.0) / NOISE_BAND_HZ)
        for c, stream in enumerate((_S_NOISE_L, _S_NOISE_R)):
            v[:, c] += sigma * _normal_blocks(self.seed, stream, span.fs, span.k0, span.n)
        return v

    def render(self, fs: int, t0_s: float, n: int) -> Tuple[np.ndarray, np.ndarray]:
        """Volts at the analyzer's instants t0_s + k / fs, k = 0..n-1, both channels."""
        fs, n = int(fs), int(n)
        if fs <= 0 or n < 0:
            raise ValueError("fs must be positive and n not negative")
        t0_s = float(t0_s)
        # the saturating interpolator needs context either side: its filters reach CLIP_PAD samples, twice over
        pad = 2 * CLIP_PAD if self.headroom_db is not None else 0
        tp, m = t0_s - pad / fs, n + 2 * pad
        rel = np.arange(m) / fs
        span = _Span(fs=fs, t0_s=tp, n=m, t=tp + rel, rel=rel, k0=int(round(t0_s * fs)) - pad,
                     interior=np.zeros(m, dtype=bool), parts=[], pad=pad)
        v = self._reconstruct(span)
        v = self._nonlinear(v, span)
        for stage in self.extra_stages:
            v = np.asarray(stage(self, v, span), dtype=float)
        v = self._add_noise(v, span)
        for stage in self.final_stages:
            v = np.asarray(stage(self, v, span), dtype=float)
        v = v[pad:pad + n]
        self.now_s = t0_s + n / fs
        self._cache = ((fs, t0_s, n), v)
        return v[:, 0].copy(), v[:, 1].copy()

    def volts(self, channel: str, fs: int, t0_s: float, n: int) -> np.ndarray:
        """One channel of render(); the two channels of one span cost one render (the analyzer's source hook)."""
        c = _channel_index(channel)
        key = (int(fs), float(t0_s), int(n))
        if self._cache is None or self._cache[0] != key:
            self.render(*key)
        return self._cache[1][:, c].copy()

    @property
    def truth(self) -> Dict[str, Any]:
        """Every value set, and what is playing."""
        seg = self._segments[-1] if self._segments else None
        return {
            "name": self.name, "full_scale_v": self.full_scale_v, "ppm": self.ppm,
            "drift_ppm_per_s": self.drift_ppm_per_s, "wander_ppm": self.wander_ppm, "wander_hz": self.wander_hz,
            "wander_parts": [{"hz": h, "peak_ppm": a, "phase_rad": p} for h, a, p in self._wander],
            "seed": self.seed, "filter": self.filter, "noise_v": self.noise_v, "a2": self.a2, "a3": self.a3,
            "gain_error_db": self.gain_error_db, "jitter_sine": self.jitter_sine, "jitter_rms_s": self.jitter_rms_s,
            "channel_gain_db": self.channel_gain_db,
            "jitter_rms_band": "0 Hz to half the DAC's rate (white at the analyzer's instants, so the same density "
                               "continues above it)",
            "gain_error_applies_to": "the declared lines, by each line's level",
            "play": None if seg is None else {
                "rate": seg.rate, "bits": seg.bits, "start_s": seg.start_s, "end_frames": seg.end,
                "carrier": seg.carrier, "lines": list(seg.lines)},
            "faults": list(self.faults), "behaviours": dict(self.behaviours),
            "extra_stages": [getattr(s, "__name__", repr(s)) for s in self.extra_stages],
            "final_stages": [getattr(s, "__name__", repr(s)) for s in self.final_stages],
            "mute_after": self.mute_after, "headroom_db": self.headroom_db, "headroom_mode": self.headroom_mode,
            "idle_tone": None if self.idle_tone is None else dict(self.idle_tone), "volume_db": self.volume_db,
            **({} if self.player is None else {"player": dict(self.player)}),
            "dsd": None if self.dsd is None else dict(self.dsd),
            "dop_lock": {k + "_at": sorted(f for f in self._dop_log[k] if f <= self._dop_log["reach"])
                         for k in ("lost", "locked")},
            "mute_rule": None if self.mute_after is None else (
                f"silent once {self.mute_after} frames of all-zero codes on both channels have passed; awake on "
                "any non-zero code"),
            "idle_tone_rule": None if self.idle_tone is None else (
                f"|base_hz + hz_per_lsb x each channel's DC offset|, stepped every {IDLE_BLOCK} frames; the offset "
                f"by a zero-phase low-pass of the codes over {_text.num(IDLE_DC_SPAN_S, 's')} (cut at "
                f"{_text.num(IDLE_DC_CUT_HZ, 'Hz')}: 1 Hz "
                "passes, 18 Hz and above more than 135 dB down); not seen above the analyzer's cut"
                + _idle_pattern_words(self.idle_tone)),
        }

    # ------------------------------------------------------------------------- further behaviours [design 13.1]

    def idle_tone_hz(self, dc_lsb: float) -> float:
        """The idle tone's frequency for a DC offset of dc_lsb (LSBs of the playing word): a real tone, so a negative
        figure is the same tone at its size."""
        if self.idle_tone is None:
            raise ValueError("this DAC has no idle tone")
        return abs(self.idle_tone["base_hz"] + self.idle_tone["hz_per_lsb"] * float(dc_lsb))

    def idle_tone_lines(self, dc_lsb: float) -> List[float]:
        """The law of the idle tone [design T29]: the frequencies of its lines at a DC offset of dc_lsb, k x
        idle_tone_hz for k = its from_harmonic (1 unless given) to its harmonics, each at its "dbfs" (before the
        analyzer's cut); none outside its span of offsets."""
        if self.idle_tone is None:
            raise ValueError("this DAC has no idle tone")
        if not _idle_sounds(self.idle_tone, float(dc_lsb)):
            return []
        f = self.idle_tone_hz(dc_lsb)
        return [k * f for k in range(int(self.idle_tone.get("from_harmonic", 1)),
                                     int(self.idle_tone.get("harmonics", 1)) + 1)]

    def _codes_raw(self, seg: _Segment, a: int, n: int) -> np.ndarray:
        """The codes of frames a..a+n as the DAC takes them (code_stages applied), zeros outside the play."""
        out = np.zeros((n, 2))
        end = math.inf if seg.end is None else seg.end
        lo, hi = max(a, 0), int(min(a + n, end))
        if hi > lo:
            codes = np.asarray(seg.frames(lo, hi - lo))
            for stage in self.code_stages:
                codes = np.asarray(stage(codes, lo, seg))
            out[lo - a:hi - a] = codes
        return out

    def _active(self, span: _Span):
        """For each play, the analyzer instants of the span where it is the one playing (the latest play started by
        then) and its frame positions there (the smooth clock)."""
        owner = np.full(span.n, -1)
        for i, seg in enumerate(self._segments):
            owner[span.t >= seg.start_s] = i
        out = []
        for i, seg in enumerate(self._segments):
            mask = owner == i
            if mask.any():
                out.append((seg, mask, self._since(seg, span.t0_s, span.rel[mask]) * seg.rate))
        return out, owner < 0

    def _idle_dc(self, seg: _Segment, j0: int, j1: int) -> np.ndarray:
        """Each channel's DC offset (LSBs of the playing word) at the centres of blocks j0..j1-1 [j1 - j0, 2]: the
        codes through a zero-phase Kaiser-windowed low-pass (IDLE_DC_*), so a tone played with the offset does not
        leak into it, as it would into a plain block mean (a 2048-frame mean lets 997 Hz through at -42 dB)."""
        half, w = _idle_kernel(seg.rate)
        lo = j0 * IDLE_BLOCK + IDLE_BLOCK // 2 - half
        m = (j1 - j0 - 1) * IDLE_BLOCK + 2 * half + 1
        x = self._codes_raw(seg, lo, m)
        nfft = interp._pow2(m + len(w) - 1)
        y = np.fft.irfft(np.fft.rfft(x, nfft, axis=0) * np.fft.rfft(w, nfft)[:, None], nfft, axis=0)
        return y[2 * half + np.arange(j1 - j0) * IDLE_BLOCK]

    def _idle_phase(self, seg: _Segment, q: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The idle tone's phase, frequency (Hz, its size) and the DC offset it follows (LSB, signed) per channel
        [len(q), 2] at frame positions q of a play."""
        tone = self.idle_tone
        state = seg.__dict__.setdefault("_idle", {"dc": np.zeros((0, 2)), "phi": np.zeros((1, 2))})
        b = np.floor(np.maximum(q, 0.0) / IDLE_BLOCK).astype(np.int64)
        need = int(b.max()) + 1 if len(b) else 0
        have = len(state["dc"])
        if need > have:
            dc = self._idle_dc(seg, have, need)
            hz = tone["base_hz"] + tone["hz_per_lsb"] * dc       # signed: the phase runs on through zero
            steps = 2 * math.pi * hz * IDLE_BLOCK / seg.rate
            phi = np.mod(state["phi"][-1][None, :] + np.cumsum(steps, axis=0), 2 * math.pi)
            state["dc"] = np.concatenate([state["dc"], dc])
            state["phi"] = np.concatenate([state["phi"], phi])
        dc = state["dc"][b]
        hz = tone["base_hz"] + tone["hz_per_lsb"] * dc
        frac = (np.maximum(q, 0.0) - b * IDLE_BLOCK)[:, None]
        return state["phi"][b] + 2 * math.pi * hz * frac / seg.rate, np.abs(hz), dc

    def _dop_truth(self, lines, rate: int) -> Dict[str, Any]:
        return {"carrier_rate": int(rate), **self._dsd_truth(lines, rate, (
            "The DoP words play as PCM: a hiss near −50 dBFS, the test tone about 54 dB under full "
            "scale and a marker tone at half the carrier rate"))}

    def _dsd_truth(self, lines, rate: int, otherwise: str) -> Dict[str, Any]:
        """What a DSD stream of `lines` plays as, `rate` frames of sixteen bits a second; `otherwise` in words where the
        DAC takes no DSD."""
        decoded = self.dsd is not None and self.dsd["accepts"]
        out: Dict[str, Any] = {"dsd_rate": _dop.dsd_rate_of_carrier(rate), "decoded": decoded,
                               "lines": [tuple(ln) for ln in lines]}
        if decoded:
            g = _dsd_gain(self.dsd)
            out["lines_as_decoded"] = [
                (float(f), float(a) * g * float(_dsd_response(self.dsd, f, rate)), float(ph), str(ch))
                for f, a, ph, ch in lines]
        else:
            out["words"] = otherwise
        return out


def capture(dac: SimulatedDac, fs: int, t0_s: float, n: int, *, analyzer_noise_dbv: float = -116.0,
            seed: int = 1) -> Tuple[np.ndarray, np.ndarray]:
    """dac.render plus a white analyzer floor at analyzer_noise_dbv in 20 Hz to 20 kHz: tests of dac without the
    app. The floor is drawn per analyzer sample from the seed, so consecutive spans continue."""
    left, right = dac.render(fs, t0_s, n)
    if analyzer_noise_dbv is None:
        return left, right
    sigma = 10.0 ** (analyzer_noise_dbv / 20.0) * math.sqrt((fs / 2.0) / NOISE_BAND_HZ)
    k0 = int(round(float(t0_s) * fs))
    left = left + sigma * _normal_blocks(seed, 101, int(fs), k0, int(n))
    right = right + sigma * _normal_blocks(seed, 102, int(fs), k0, int(n))
    return left, right


# Roles of lines that are never in the codes as sent (the DAC's images, interference the analysis looks for): play()
# would otherwise add them in closed form and take them off the codes, leaving a phantom wherever the two differ.
NOT_IN_CODES = ("image", "mains", "usb")


def lines_of(sig) -> List[Tuple[float, float, float, str]]:
    """A signal's lines (anything with .lines of objects with freq, amp, phase, channel and optionally role) in
    play()'s form: only those in the codes as sent (a role in NOT_IN_CODES is left out)."""
    return [(float(ln.freq), float(ln.amp), float(ln.phase), str(ln.channel)) for ln in sig.lines
            if getattr(ln, "role", "tone") not in NOT_IN_CODES]


# ------------------------------------------------------------------------------- further behaviours [design 13.1]

def _check_idle(idle) -> Optional[Dict[str, float]]:
    if idle is None:
        return None
    if not isinstance(idle, dict) or set(idle) - set(IDLE_KEYS) or not {"base_hz", "dbfs"} <= set(idle):
        raise ValueError("idle_tone is {'base_hz', 'dbfs', 'hz_per_lsb'} (hz_per_lsb 0 if left out), and optionally "
                         "'harmonics' and 'from_harmonic' (whole numbers, 1 or more: the highest and lowest "
                         "harmonic sounding) and 'from_lsb', 'to_lsb' (the span of offsets it sounds in)")
    out = {"base_hz": float(idle["base_hz"]), "dbfs": float(idle["dbfs"]),
           "hz_per_lsb": float(idle.get("hz_per_lsb", 0.0))}
    if not all(math.isfinite(v) for v in out.values()) or out["base_hz"] < 0:
        raise ValueError("idle_tone's values must be finite, base_hz 0 or more")
    # the optional keys are kept only when given, so the truth of a plain idle tone stays as it was
    for key in ("harmonics", "from_harmonic"):
        if key in idle:
            k = idle[key]
            if isinstance(k, bool) or not isinstance(k, (int, np.integer)) or k < 1:
                raise ValueError(f"idle_tone's {key} is a whole number, 1 or more")
            out[key] = int(k)
    if out.get("from_harmonic", 1) > out.get("harmonics", 1):
        raise ValueError("idle_tone's from_harmonic must not be above its harmonics")
    for key in ("from_lsb", "to_lsb"):
        if key in idle:
            x = float(idle[key])
            if not math.isfinite(x):
                raise ValueError(f"idle_tone's {key} must be finite")
            out[key] = x
    if out.get("from_lsb", -math.inf) > out.get("to_lsb", math.inf):
        raise ValueError("idle_tone's from_lsb must not be above its to_lsb")
    return out


IDLE_KEYS = ("base_hz", "dbfs", "hz_per_lsb", "harmonics", "from_harmonic", "from_lsb", "to_lsb")


def _idle_sounds(tone: Dict[str, float], dc):
    """Whether the idle tone sounds at an offset dc (LSB, signed; a number or an array): inside its span of offsets,
    or everywhere when it has none."""
    lo, hi = tone.get("from_lsb", -math.inf), tone.get("to_lsb", math.inf)
    return (np.asarray(dc) >= lo) & (np.asarray(dc) <= hi)


def _idle_pattern_words(tone: Dict[str, float]) -> str:
    """The idle tone's optional keys in words, for its rule in truth."""
    out = ""
    k_hi, k_lo = int(tone.get("harmonics", 1)), int(tone.get("from_harmonic", 1))
    if k_hi > 1 or k_lo > 1:
        out += (f"; its harmonics {k_lo} to {k_hi} of that frequency, each at {_text.num(tone['dbfs'], 'dBFS')}, "
                "their phases k times the tone's (a band-limited pulse train)")
    if "from_lsb" in tone or "to_lsb" in tone:
        lo = _text.num(tone["from_lsb"], "LSB") if "from_lsb" in tone else "any offset"
        hi = _text.num(tone["to_lsb"], "LSB") if "to_lsb" in tone else "any offset"
        out += f"; sounding only while the offset lies from {lo} to {hi}"
    return out


def _check_dsd(dsd) -> Optional[Dict[str, Any]]:
    if dsd is None:
        return None
    if not isinstance(dsd, dict) or set(dsd) - {"accepts", "level_db", "filter_hz"} or "accepts" not in dsd:
        raise ValueError("dsd is {'accepts': bool, 'level_db': 0.0 or -6.0, 'filter_hz': Hz}")
    out = {"accepts": bool(dsd["accepts"]), "level_db": float(dsd.get("level_db", 0.0)),
           "filter_hz": float(dsd.get("filter_hz", 50000.0))}
    if not math.isfinite(out["level_db"]) or not out["filter_hz"] > 0:
        raise ValueError("dsd's level_db must be finite and filter_hz positive")
    return out


def _dsd_gain(dsd: Dict[str, Any]) -> float:
    """Fraction of PCM full scale per unit of full modulation: 0 dB SA-CD (a sine of peak 0.5 [SA-CD Part 2 D.2])
    reaches PCM full scale less the level offset [SA-CD Part 2 E.1; design 9.2]."""
    return 10.0 ** (dsd["level_db"] / 20.0) / _T.DSD_SACD_REF_AMP


def _dsd_response(dsd: Dict[str, Any], f_hz, carrier_rate: int) -> np.ndarray:
    """The DSD path's gain at f_hz: the DAC's own low-pass, a Butterworth magnitude of DSD_FILTER_ORDER
    [SA-CD Part 2 D.1, E.2], and the decimation's cut to the carrier rate (real; the cut is the simulator's own smooth
    step)."""
    f = np.abs(np.asarray(f_hz, dtype=float))
    butter = 1.0 / np.sqrt(1.0 + (f / dsd["filter_hz"]) ** (2 * DSD_FILTER_ORDER))
    half = carrier_rate / 2.0
    z = np.clip((f - DOP_CUT_FROM * half) / ((1 - DOP_CUT_FROM) * half), 0.0, 1.0)
    with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
        a = np.where(z > 0, np.exp(-1.0 / np.where(z > 0, z, 1.0)), 0.0)
        b = np.where(z < 1, np.exp(-1.0 / np.where(z < 1, 1.0 - z, 1.0)), 0.0)
        cut = np.where(z <= 0, 1.0, np.where(z >= 1, 0.0, b / (a + b)))
    return butter * cut


def _decode_dsd(dsd: Dict[str, Any], x: np.ndarray, rate: int) -> np.ndarray:
    """DSD as numbers (1 and -1, 0 where there is none) [16 m, 2] through the DSD path's low-pass and level, at the
    carrier rate `rate` [m, 2], in fractions of full scale."""
    spec = np.fft.rfft(x, axis=0)
    f = np.arange(spec.shape[0]) * float(_dop.dsd_rate_of_carrier(rate)) / len(x)
    spec *= (_dsd_response(dsd, f, rate) * _dsd_gain(dsd))[:, None]
    return np.fft.irfft(spec, len(x), axis=0)[::_dop.BITS_PER_WORD]


def _dop_pad(rate: int) -> int:
    """Words decoded beyond each side of a fetch at the carrier `rate`: DOP_PAD_WORDS up to DOP_PAD_TO_HZ."""
    return max(DOP_PAD_WORDS * -(-int(rate) // DOP_PAD_TO_HZ), _T.DOP_LOCK_MARKERS + 1)


class _DopDecoder:
    """A DoP stream as a DAC that accepts DoP plays it: frames(a, n) gives, per carrier frame, the decoded DSD while
    the receiver is locked and the word itself as PCM while it is not, in units of the stream's word (floats)."""

    def __init__(self, dac: SimulatedDac, frames: Callable[[int, int], np.ndarray], rate: int, bits: int):
        self.dac, self.frames, self.rate, self.bits = dac, frames, int(rate), int(bits)
        self.log = dac._dop_log          # this play's: the receiver's changes, and how far the renders reached
        self.__name__ = "dop decoder"

    def __call__(self, a: int, n: int) -> np.ndarray:
        pad = _dop_pad(self.rate)
        w0, m = a - pad, n + 2 * pad
        raw = np.zeros((m, 2), dtype=np.int64)
        lo = max(w0, 0)
        if a + n + pad > lo:
            got = np.asarray(self.frames(lo, a + n + pad - lo), dtype=np.int64)
            raw[lo - w0:, :got.shape[1]] = got
        words = raw >> (self.bits - DOP_WORD_BITS)               # arithmetic: the signed 24-bit words [DoP 1.1 §2]
        lock = _dop.lock_states(words)
        marked = _dop.frame_marked(words)
        # the receiver's changes of state within this fetch, by the play's frame number
        i = np.arange(pad, pad + n)
        lost = i[(i > 0) & ~lock[i] & lock[np.maximum(i - 1, 0)]]
        got_lock = i[(i > 0) & lock[i] & ~lock[np.maximum(i - 1, 0)]]
        self.log["lost"].update(int(k + w0) for k in lost)
        self.log["locked"].update(int(k + w0) for k in got_lock)
        pcm = words.astype(float) / float(1 << (DOP_WORD_BITS - 1))
        dsd = self.dac.dsd
        out = pcm
        if lock[pad:pad + n].any():
            bits, _ = _dop.unpack(words)
            x = 2.0 * bits.astype(float) - 1.0                  # a 1 bit is a rising output [SA-CD Part 2 E.4]
            x[~np.repeat(marked, _dop.BITS_PER_WORD)] = 0.0     # no DSD where no DoP: the decoder hears nothing
            out = np.where(lock[:, None], _decode_dsd(dsd, x, self.rate), pcm)
        return out[pad:pad + n] * float(1 << (self.bits - 1))


class _BitsDecoder:
    """A DSD stream's own bits as a DAC that accepts DSD plays them: frames(a, n) gives the decoded DSD at `rate`, a
    sixteenth of the DSD rate, as _DopDecoder does while its receiver is locked. `bits_of(start, n)` gives the bits
    [n, channels], `samples` how many there are (None: no end); before and after them there is no DSD."""

    def __init__(self, dac: SimulatedDac, bits_of: Callable[[int, int], np.ndarray], rate: int, samples: Optional[int]):
        self.dac, self.bits_of, self.rate, self.samples = dac, bits_of, int(rate), samples

    def __call__(self, a: int, n: int) -> np.ndarray:
        pad, k = _dop_pad(self.rate), _dop.BITS_PER_WORD
        s0, s1 = (a - pad) * k, (a + n + pad) * k
        lo, hi = max(s0, 0), s1 if self.samples is None else min(s1, int(self.samples))
        x = np.zeros((s1 - s0, 2))
        if hi > lo:
            got = np.asarray(self.bits_of(lo, hi - lo))
            x[lo - s0:hi - s0, :got.shape[1]] = 2.0 * got.astype(float) - 1.0
        return _decode_dsd(self.dac.dsd, x, self.rate)[pad:pad + n] * float(1 << (DOP_WORD_BITS - 1))


@functools.lru_cache(maxsize=8)
def _idle_kernel(rate: int) -> Tuple[int, np.ndarray]:
    """The idle tone's DC low-pass at a DAC rate: (half length in frames, taps summing to 1)."""
    half = int(round(IDLE_DC_SPAN_S * rate / 2.0))
    m = np.arange(-half, half + 1)
    w = np.sinc(2.0 * IDLE_DC_CUT_HZ * m / rate) * np.kaiser(2 * half + 1, IDLE_DC_BETA)
    return half, w / w.sum()


@functools.lru_cache(maxsize=8)
def _clip_kernel(r: int) -> np.ndarray:
    """A Kaiser-windowed sinc cut at half the analyzer's rate, at r times that rate, CLIP_PAD analyzer samples each
    side. Zero at every other multiple of r, so raising by it passes the analyzer's samples through unchanged."""
    m = np.arange(-r * CLIP_PAD, r * CLIP_PAD + 1)
    return np.sinc(m / float(r)) * np.kaiser(len(m), CLIP_BETA)


def _conv_same(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """x convolved with the odd-length, centred h, as long as x (by FFT)."""
    nfft = interp._pow2(len(x) + len(h) - 1)
    y = np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(h, nfft), nfft)
    k = len(h) // 2
    return y[k:k + len(x)]


def _saturate(dac: SimulatedDac, v: np.ndarray, span: _Span) -> np.ndarray:
    """[design X12]: the interpolator holds the waveform at full scale plus its headroom, or wraps beyond it (a filter
    that clips, or one that wraps and changes the signal's sign [Dunn AN-5 pp. 98-99]). The hold acts
    on the waveform raised to a fine grid; what it changes is band-limited to half the analyzer's rate and added at
    the analyzer's instants, so the products don't fold back into the capture."""
    if dac.headroom_db is None:
        return v
    lim = dac._peaks() * 10.0 ** (dac.headroom_db / 20.0)
    if not np.any(np.abs(v) > lim[None, :] * 10.0 ** (CLIP_GUARD_DB / 20.0)):
        return v
    r = max(1, int(math.ceil(CLIP_FINE_HZ / span.fs)))
    h = _clip_kernel(r)
    out = v.copy()
    for c in range(v.shape[1]):
        up = np.zeros(len(v) * r)
        up[::r] = v[:, c]
        fine = _conv_same(up, h)
        if dac.headroom_mode == "wrap":
            held = np.mod(fine + lim[c], 2 * lim[c]) - lim[c]
        else:
            held = np.clip(fine, -lim[c], lim[c])
        change = held - fine
        if change.any():
            out[:, c] += _conv_same(change, h / h.sum())[::r]
    return out


def _volume(dac: SimulatedDac, v: np.ndarray, span: _Span) -> np.ndarray:
    """The output's volume control."""
    return v if not dac.volume_db else v * 10.0 ** (dac.volume_db / 20.0)


def _idle(dac: SimulatedDac, v: np.ndarray, span: _Span) -> np.ndarray:
    """The idle tone, following each channel's slow DC offset [design T29; Dunn AN-5 pp. 107-108], through the
    analyzer's cut (an analogue tone: above half the analyzer's rate it is filtered off, not aliased). With "harmonics"
    K, its first K harmonics at the same level, each through the cut at its own frequency; with "from_lsb"/"to_lsb",
    only where the offset lies in that span."""
    tone = dac.idle_tone
    if tone is None:
        return v
    amp = 10.0 ** (tone["dbfs"] / 20.0) * dac._peaks()[None, :]
    k_hi = int(tone.get("harmonics", 1))
    k_lo = int(tone.get("from_harmonic", 1))
    active, _ = dac._active(span)
    for seg, mask, q in active:
        phase, hz, dc = dac._idle_phase(seg, q)
        if k_hi > k_lo and k_hi * float(np.max(hz, initial=0.0)) < (1.0 - interp.TAPER) * span.fs / 2.0:
            out = _harmonic_band(phase, k_lo, k_hi)    # every line inside the cut's flat part: the closed form
        else:
            out = np.zeros_like(phase)
            for k in range(k_lo, k_hi + 1):
                cut = interp.analyzer_cut(k * hz / span.fs, 0.5)
                if not np.any(cut):
                    break                   # every higher harmonic is past the cut as well
                out += cut * np.cos(k * phase)
        if "from_lsb" in tone or "to_lsb" in tone:
            out *= _idle_sounds(tone, dc)
        v[mask] += amp * out
    return v


def _player_tones(dac: SimulatedDac, v: np.ndarray, span: _Span) -> np.ndarray:
    """A converting player's own tones: a pair of lines either side of each of the signal's, and its modulator's idle
    tones in the blocks of IDLE_BLOCK frames whose
    codes' RMS is under under_dbfs (read from the codes: a file is played with no lines declared)."""
    p = dac.player
    peaks = dac._peaks()
    limit = 10.0 ** (float(p.get("under_dbfs", PLAYER_IDLE_UNDER_DBFS)) / 10.0) / 2.0     # (the power of a sine there)
    active, _ = dac._active(span)
    for seg, mask, q in active:
        t = q / seg.rate
        if p.get("sideband"):
            off, db = p["sideband"]
            v[mask] *= 1.0 + 2.0 * 10.0 ** (db / 20.0) * np.cos(2 * math.pi * off * t)[:, None]
        if p.get("idle"):
            block = np.floor(np.maximum(q, 0.0) / IDLE_BLOCK).astype(np.int64)
            j0, j1 = int(block.min()), int(block.max()) + 1
            codes = dac._codes_raw(seg, j0 * IDLE_BLOCK, (j1 - j0) * IDLE_BLOCK) / seg.scale
            weak = np.mean(codes.reshape(j1 - j0, IDLE_BLOCK, 2) ** 2, axis=1) < limit
            for hz, dbfs in p["idle"]:
                tone = 10.0 ** (dbfs / 20.0) * np.cos(2 * math.pi * hz * t)
                v[mask] += peaks[None, :] * tone[:, None] * weak[block - j0]
    return v


def _harmonic_band(phase: np.ndarray, k_lo: int, k_hi: int) -> np.ndarray:
    """sum of cos(k phase) for k = k_lo to k_hi, in closed form: cos((k_lo + k_hi) phase / 2) sin(m phase / 2) /
    sin(phase / 2) with m = k_hi - k_lo + 1 lines (m where sin(phase / 2) is nought). The phase is first brought to
    within half a turn of nought, which leaves the sum as it was (a whole turn changes the three factors' signs by
    k_lo + k_hi, m and 1 turns of a half, an even count in all)."""
    m = k_hi - k_lo + 1
    p = np.mod(np.asarray(phase, dtype=float) + math.pi, 2.0 * math.pi) - math.pi
    s = np.sin(p / 2.0)
    near = np.abs(s) < 1e-12
    ratio = np.where(near, float(m), np.sin(m * p / 2.0) / np.where(near, 1.0, s))
    return np.cos((k_lo + k_hi) * p / 2.0) * ratio


def _mute(dac: SimulatedDac, v: np.ndarray, span: _Span) -> np.ndarray:
    """A mute on silence: zero volts once mute_after frames of all-zero codes on both channels have passed
    [Dunn AN-5 p. 106]."""
    if dac.mute_after is None:
        return v
    k = dac.mute_after
    active, idle = dac._active(span)
    silent = idle.copy()                         # before any play the DAC has had nothing but silence
    for seg, mask, q in active:
        if seg.carrier in ("dop", DSD_BITS):     # DoP words are never all zero, nor is a DSD stream
            continue
        f = np.floor(np.maximum(q, 0.0)).astype(np.int64)
        lo, hi = max(int(f.min()) - k, 0), int(f.max()) + 1
        codes = dac._codes_raw(seg, lo, hi - lo)
        idx = np.arange(lo, hi)
        nz = np.any(codes != 0, axis=1)
        # a play starts awake (frame -1 counts as non-zero); before `lo` nothing matters, as only runs of more than
        # k frames from lo on can mute
        last = np.maximum.accumulate(np.where(nz, idx, -1 if lo == 0 else -(1 << 62)))
        muted = (idx - last) > k                 # this frame and the k before it all zero
        silent[mask] = muted[f - lo]
    v[silent] = 0.0
    return v
