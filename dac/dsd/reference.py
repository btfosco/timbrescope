"""The reference 1-bit modulator loops: THE definition [design 5.5, Decision 10, T28].

This module is the definition that the compiled loops of ``dac.native`` must reproduce bit for bit. Everything that
decides a bit is done here in plain Python floats (IEEE 754 doubles, round to nearest), one operation at a time, in
the order written below. A compiled version must evaluate the same expressions in the same order, in double
precision, with no fused multiply-add (compile with ``-ffp-contract=off``) and no reassociation (no ``-ffast-math``).
Where a sum is written ``a + b + c`` it means ``(a + b) + c``.

Units. The quantiser's two outputs are ``+step/2`` and ``-step/2`` (the two central levels of a mid-riser quantiser,
[Lipshitz & Vanderkooy 2001, Fig. 2, p.3]); ``half = step * 0.5``. The bit written is 1 for ``+step/2`` and 0 for
``-step/2`` (a one means plus [design 5.4]: a one gives a rising output [SA-CD Part 2 E.4]). The quantiser gives
``+step/2`` for an input of exactly zero (``q >= 0.0``, so ``-0.0`` gives plus too): the program's own choice, since
neither source says what happens at exactly zero.

Dither (both loops). Rectangular, its peak-to-peak amount ``pp`` in steps [design 5.5 "Dither"; the amounts the
literature gives are in the design's companion rationale, R3]. ``amp = pp * step`` is computed once. The generator is
SplitMix64 (``splitmix64_uniform``) started with ``state = seed & (2**64 - 1)``; for each sample, in sample order, it
is called once and ``d = amp * (u - 0.5)``. When ``pp == 0.0`` the generator is never called and ``d = 0.0``. The
dither is added at the quantiser, inside the loop, so it is shaped like the quantisation error, as in the dithered
noise shaper of [Lipshitz & Vanderkooy 2001, Fig. 1, p.2].

SplitMix64 is Steele, Lea and Flood's generator (OOPSLA 2014), written out
here in full so that the compiled loop can match it bit for bit; taking the top 53 bits as a uniform number is the
usual conversion to a double. All arithmetic modulo 2**64:

    state = state + 0x9E3779B97F4A7C15
    z = state
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9
    z = (z ^ (z >> 27)) * 0x94D049BB133111EB
    z = z ^ (z >> 31)
    u = (z >> 11) * 2**-53                     (exact: a 53-bit integer times a power of two; 0 <= u < 1)

ErrorFeedbackLoop: the dithered error-feedback noise shaper of [Lipshitz & Vanderkooy 2001, Fig. 1, p.2], in which
the seventh-order referee is printed (p.4; dac.dsd.referees). H is run as a cascade of second-order sections because
the direct form goes wrong at high order [design 5.5; Vanderkooy & Lipshitz I p.3]. The loop holds ``e_prev`` (the
previous sample's error, 0.0 at the start) and, per section, two transposed-direct-form-II states ``s1``, ``s2`` (all
0.0 at the start). For each sample ``x``, in order:

    1. u = e_prev                                   the one-sample delay in front of H
    2. for each section (b0, b1, b2, a1, a2), in the order given:
           out = b0 * u + s1
           s1  = b1 * u - a1 * out + s2             i.e. ((b1 * u) - (a1 * out)) + s2
           s2  = b2 * u - a2 * out                  i.e. (b2 * u) - (a2 * out)
           u   = out
    3. h = gain * u                                 H applied to the past errors
    4. d = the dither above
    5. w = x - h + d                                i.e. (x - h) + d: the quantiser's input
    6. y = +half if w >= 0.0 else -half
    7. e = y - w + d                                i.e. (y - w) + d, so the dither is part of the error and shaped
       e_prev = e

so that ``y = x + (1 - H) e`` [Lipshitz & Vanderkooy 2001, p.2]: the noise transfer function is ``1 - H``, the
signal transfer function 1. A first-order section is written with ``b2 = a2 = 0.0`` and goes through the same three
lines.

ChainLoop (a feed-forward chain of integrators [Reiss 2008, eq. 28, p.55], extended with resonator feedback ``g`` and a
clipper per state [design 5.5]; clipping integrators are [Reefman & Janssen 2004, §3.1, Fig. 11, pp.172-173]). States
``s[1..N]`` (N = len(c)), all 0.0 at the start; ``s[N+1]`` is taken as absent. For each sample ``x``:

    1. v = c1 * s1 + c2 * s2 + ... + cN * sN       summed left to right from k = 1, each product first
    2. d = the dither above
    3. q = v + d                                    the quantiser's input
    4. y = +half if q >= 0.0 else -half
    5. for k = N down to 2:
           t = s[k] + s[k-1]                        s[k-1] still holds its value from the previous sample
           if g[k] != 0.0:  t = t - g[k] * s[k+1]   s[k+1] already holds its value for this sample
           s[k] = t, then clipped (below)
    6. t = s1 + b0 * x - y                          i.e. (s1 + (b0 * x)) - y
       if g[1] != 0.0:  t = t - g[1] * s2           s2 already updated
       s1 = t, then clipped

Clipping a state: if ``s[k] > clip[k]`` it becomes ``clip[k]``, if ``s[k] < -clip[k]`` it becomes ``-clip[k]``, and
either way ``clips[k]`` counts one. An empty ``clip`` (or ``inf``) means no clipper.

Updating in place from N down to 1 is the same as updating every integrator from the previous sample's values (a chain
of delaying integrators), which is how [Reiss 2008, eq. 28] writes it: s1(n+1) = s1(n) + x(n) - y(n) and sk(n+1) =
s(k-1)(n) + sk(n). It gives Reiss's design its published behaviour: bounded at a DC input of 0.7 of full modulation,
oscillating and growing at 0.9, running away at 1.1 [Reiss 2008, Fig. 18, p.61], with a noise transfer function whose
corner is at 80 kHz at 2.8224 MHz [Reiss 2008, p.55]. The 0.77 that paper reports is where its signal to noise drops
sharply (Fig. 11, p.55), not a DC limit. The DC tests alone do not tell this order from the one that updates s1 first
and feeds each new value up the chain (both are bounded at 0.7, unbounded from 0.75 and stuck at plus at 1.1); the noise
transfer function's corner near 80 kHz does (-0.5 dB here, -7.5 dB in the other order). The resonator term (feedback
over two integrators, as in the seventh-order loop of Reefman and Nuijten, AES paper 5396, 2001, Fig. 2, p.2) is placed
by this program [design 5.5]: it uses the state below it as already updated (``s[k+1]`` new), so a pair of states with
feedback ``g`` has its poles on the unit circle at ``cos(theta) = 1 - g/2``, and the noise transfer function's zeros lie
on the unit circle at ``f = rate * theta / (2 pi)``. ``g[N]`` must be 0.

Counts (both loops), taken after each sample's updates:

    overloads    samples with ``abs(quantiser input) > step``: where a multi-level quantiser would have needed a
                 third level [Lipshitz & Vanderkooy 2001, p.3, fact 1; Vanderkooy & Lipshitz I p.6; design 5.5].
                 In the error-feedback loop the quantiser's input is on the output's scale by construction. In a
                 chain the sign quantiser does not care how ``c`` is scaled, so the count
                 means a third level only when ``c`` is scaled so that ``q`` is on the scale of the outputs
                 (+-step/2), as the loop's own linear model has it; a profile states that scaling
    q_max        the largest ``abs(quantiser input)``
    max_state    the largest ``abs`` of any state (section states s1, s2 for the error-feedback loop, after the
                 sample's update; the chain's s[k] after clipping)
    clips        per state of a chain loop (an empty list for the error-feedback loop, which has no clippers)
    state_trace_max
                 the largest state magnitude in each block of ``TRACE_BLOCK`` samples (the last block may be short):
                 the watch on the filter's state over a whole stream [design 5.5 "Whole-stream stability"]. A block
                 at whose end a state is not a number has infinity as its largest, and so does max_state: a state
                 that is not a number stays so (each state's update takes in itself, or the loop's output that it
                 feeds), and no comparison would keep it (the program's own rule)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

MASK64 = 0xFFFFFFFFFFFFFFFF
SPLITMIX_GAMMA = 0x9E3779B97F4A7C15
SPLITMIX_MUL1 = 0xBF58476D1CE4E5B9
SPLITMIX_MUL2 = 0x94D049BB133111EB
TWO_POW_M53 = 2.0 ** -53

# Samples per entry of ModResult.state_trace_max (part of the definition: the compiled loop uses the same).
TRACE_BLOCK = 4096


def splitmix64_uniform(state: int) -> Tuple[int, float]:
    """One step of SplitMix64: the next state and a uniform number in [0, 1) with 53 random bits."""
    state = (state + SPLITMIX_GAMMA) & MASK64
    z = state
    z = ((z ^ (z >> 30)) * SPLITMIX_MUL1) & MASK64
    z = ((z ^ (z >> 27)) * SPLITMIX_MUL2) & MASK64
    z = z ^ (z >> 31)
    return state, (z >> 11) * TWO_POW_M53


def _any_nan(*states) -> bool:
    """Whether any state is not a number (state_trace_max's rule, in the module docstring)."""
    return any(v != v for a in states for v in a)


def _finite(name: str, v) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, not {v!r}")
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, not {f}")
    return f


@dataclass(frozen=True)
class Dither:
    """Rectangular dither at the quantiser: ``pp`` peak-to-peak in steps, from SplitMix64 started at ``seed``."""
    pp: float = 0.0
    seed: int = 1

    def __post_init__(self):
        pp = _finite("dither pp", self.pp)
        if pp < 0.0:
            raise ValueError(f"dither pp must be zero or more, not {pp}")
        if not isinstance(self.seed, (int, np.integer)) or isinstance(self.seed, bool):
            raise ValueError(f"dither seed must be an integer, not {self.seed!r}")
        object.__setattr__(self, "pp", pp)
        object.__setattr__(self, "seed", int(self.seed))


@dataclass(frozen=True)
class ErrorFeedbackLoop:
    """The form of [Lipshitz & Vanderkooy 2001, Fig. 1, p.2]: w = x - (H e) + d; y = +step/2 if w >= 0 else
    -step/2; e = y - w + d.

    ``sos``: sections (b0, b1, b2, a1, a2) of H after its one-sample delay, in powers of z^-1 with a0 = 1, applied in
    the order given, each in transposed direct form II; ``gain`` multiplies their output.

    It has no clippers (its ``clips`` is always empty), so it cannot meet the rule of clipping integrators, the later
    ones first [design 5.5; Reefman & Janssen 2004, §3.1, p.173]: it is here for the published referee. A profile
    that needs clippers is a ChainLoop.
    """
    sos: Tuple[Tuple[float, ...], ...]
    gain: float
    step: float = 1.0

    def __post_init__(self):
        if len(self.sos) == 0:
            raise ValueError("an error-feedback loop needs at least one section")
        secs = []
        for i, s in enumerate(self.sos):
            if len(s) != 5:
                raise ValueError(f"section {i} must be (b0, b1, b2, a1, a2), not {len(s)} numbers")
            secs.append(tuple(_finite(f"section {i} coefficient", v) for v in s))
        object.__setattr__(self, "sos", tuple(secs))
        object.__setattr__(self, "gain", _finite("gain", self.gain))
        step = _finite("step", self.step)
        if step <= 0.0:
            raise ValueError(f"step must be positive, not {step}")
        object.__setattr__(self, "step", step)

    @property
    def n_states(self) -> int:
        return 2 * len(self.sos)


@dataclass(frozen=True)
class ChainLoop:
    """A feed-forward chain of integrators with resonator feedback and a clipper per state.

    ``c``: feed-forward from each state to the quantiser. ``g``: resonator feedback into state k from state k+1 (0: none;
    the last must be 0). ``clip``: the clip level per state (inf: none); later states clip first by having lower
    levels [Reefman & Janssen 2004, §3.1, p.173]. ``b0``: the input's gain into the first integrator. Outputs are
    +-step/2. The per-sample order of updates is in this module's docstring and is the definition.
    """
    c: Tuple[float, ...]
    g: Tuple[float, ...] = ()
    clip: Tuple[float, ...] = ()
    b0: float = 1.0
    step: float = 2.0

    def __post_init__(self):
        n = len(self.c)
        if n == 0:
            raise ValueError("a chain loop needs at least one integrator")
        object.__setattr__(self, "c", tuple(_finite("c", v) for v in self.c))
        g = tuple(_finite("g", v) for v in self.g) if len(self.g) else (0.0,) * n
        if len(g) != n:
            raise ValueError(f"g must have one value per state ({n}), not {len(g)}")
        if g[-1] != 0.0:
            raise ValueError("the last state has no state after it, so its g must be 0")
        object.__setattr__(self, "g", g)
        if len(self.clip):
            clip = []
            for v in self.clip:
                f = float(v)
                if math.isnan(f) or f <= 0.0:
                    raise ValueError(f"a clip level must be positive (inf for none), not {v!r}")
                clip.append(f)
            clip = tuple(clip)
        else:
            clip = (math.inf,) * n
        if len(clip) != n:
            raise ValueError(f"clip must have one value per state ({n}), not {len(clip)}")
        object.__setattr__(self, "clip", clip)
        object.__setattr__(self, "b0", _finite("b0", self.b0))
        step = _finite("step", self.step)
        if step <= 0.0:
            raise ValueError(f"step must be positive, not {step}")
        object.__setattr__(self, "step", step)

    @property
    def order(self) -> int:
        return len(self.c)


def chain_linear_step(loop: ChainLoop, s, x: float, y: float) -> np.ndarray:
    """Steps 5 and 6 of the ChainLoop update above, without the clippers: the states after one sample, from the
    states ``s`` (s1..sN as a vector), the input ``x`` and the quantiser's output ``y``.

    The same operations in the same order as ``run()``, which writes them out inline for speed. A test replays
    ``run()``'s outputs through this function and requires identical quantiser inputs, and dac.dsd.ntf builds its
    state-space matrices from it, so the noise transfer function and the loop cannot drift apart.
    """
    s = np.array(s, dtype=np.float64)
    n = loop.order
    if s.shape != (n,):
        raise ValueError(f"a chain loop of order {n} has {n} states, not an array of shape {s.shape}")
    g = loop.g
    ext = [float(v) for v in s] + [0.0]     # ext[n]: the absent state after the last
    for k in range(n - 1, 0, -1):
        t = ext[k] + ext[k - 1]
        if g[k] != 0.0:
            t = t - g[k] * ext[k + 1]
        ext[k] = t
    t = ext[0] + loop.b0 * float(x) - float(y)
    if g[0] != 0.0:
        t = t - g[0] * ext[1]
    ext[0] = t
    return np.asarray(ext[:n], dtype=np.float64)


@dataclass
class ModResult:
    """One channel's bits and the loop's counts (see the module docstring for each count's definition)."""
    bits: np.ndarray                    # uint8 [n], 1 for +step/2
    clips: List[int]                    # per state of a chain loop; [] for an error-feedback loop
    overloads: int                      # samples with |quantiser input| > step
    max_state: float
    q_max: float
    state_trace_max: Optional[np.ndarray] = None   # largest state magnitude per TRACE_BLOCK samples
    q: Optional[np.ndarray] = field(default=None, repr=False)   # the quantiser input per sample, when asked for


def _as_input(x) -> List[float]:
    a = np.asarray(x, dtype=np.float64)
    if a.ndim != 1:
        raise ValueError(f"the modulator runs one channel: x must be one-dimensional, not of shape {a.shape}")
    if a.size and not np.all(np.isfinite(a)):
        raise ValueError("the modulator's input must be finite")
    return a.tolist()


def run(x: np.ndarray, loop, dither: Dither = Dither(), *, keep_q: bool = False) -> ModResult:
    """Run one channel through ``loop`` from the zero state (plain Python; the definition).

    ``keep_q`` also returns the quantiser's input per sample (for the histogram gap and DC sweeps of checks 1 and 6,
    [design 5.5]).
    """
    if not isinstance(dither, Dither):
        raise ValueError("dither must be a Dither")
    xs = _as_input(x)
    if isinstance(loop, ErrorFeedbackLoop):
        return _run_error_feedback(xs, loop, dither, keep_q)
    if isinstance(loop, ChainLoop):
        return _run_chain(xs, loop, dither, keep_q)
    raise ValueError(f"unknown loop type {type(loop).__name__}")


def _run_error_feedback(xs: Sequence[float], loop: ErrorFeedbackLoop, dither: Dither, keep_q: bool) -> ModResult:
    n = len(xs)
    step = loop.step
    half = step * 0.5
    gain = loop.gain
    secs = loop.sos
    ns = len(secs)
    s1 = [0.0] * ns
    s2 = [0.0] * ns
    rng = dither.seed & MASK64
    pp = dither.pp
    amp = pp * step
    use_d = pp != 0.0
    gamma, m1, m2, mask = SPLITMIX_GAMMA, SPLITMIX_MUL1, SPLITMIX_MUL2, MASK64

    bits = bytearray(n)
    qs = [0.0] * n if keep_q else None
    trace = []
    e_prev = 0.0
    overloads = 0
    q_max = 0.0
    max_state = 0.0
    block_max = 0.0
    idx = range(ns)
    for i in range(n):
        u = e_prev
        for j in idx:
            b0, b1, b2, a1, a2 = secs[j]
            out = b0 * u + s1[j]
            s1[j] = b1 * u - a1 * out + s2[j]
            s2[j] = b2 * u - a2 * out
            u = out
        h = gain * u
        if use_d:
            # SplitMix64, written out (identical to splitmix64_uniform) for speed
            rng = (rng + gamma) & mask
            z = rng
            z = ((z ^ (z >> 30)) * m1) & mask
            z = ((z ^ (z >> 27)) * m2) & mask
            z = z ^ (z >> 31)
            d = amp * ((z >> 11) * TWO_POW_M53 - 0.5)
        else:
            d = 0.0
        w = xs[i] - h + d
        if w >= 0.0:
            y = half
            bits[i] = 1
        else:
            y = -half
        e_prev = y - w + d
        aw = -w if w < 0.0 else w
        if aw > q_max:
            q_max = aw
        if aw > step:
            overloads += 1
        if keep_q:
            qs[i] = w
        m = max(max(s1), -min(s1), max(s2), -min(s2))
        if m > block_max:
            block_max = m
        if (i + 1) % TRACE_BLOCK == 0:
            if _any_nan(s1, s2):
                block_max = math.inf
            trace.append(block_max)
            if block_max > max_state:
                max_state = block_max
            block_max = 0.0
    if n % TRACE_BLOCK:
        if _any_nan(s1, s2):
            block_max = math.inf
        trace.append(block_max)
        if block_max > max_state:
            max_state = block_max
    return ModResult(bits=np.frombuffer(bytes(bits), dtype=np.uint8).copy(), clips=[], overloads=overloads,
                     max_state=float(max_state), q_max=float(q_max),
                     state_trace_max=np.asarray(trace, dtype=np.float64),
                     q=np.asarray(qs, dtype=np.float64) if keep_q else None)


class ChainRun:
    """A ChainLoop run in pieces: the definition of what is carried from one stretch of the input to the next, so that
    a long run need not be held whole. Call `piece(x, last)` with each stretch in turn (any lengths), `last` on the
    final one: the states, the dither generator, the counts, the sample index and the block of the trace under way go
    on from piece to piece, and the bits, trace and counts are those of `run` over the whole input."""

    def __init__(self, loop: ChainLoop, dither: Dither = Dither()):
        if not isinstance(loop, ChainLoop):
            raise ValueError("a run in pieces needs a ChainLoop")
        if not isinstance(dither, Dither):
            raise ValueError("dither must be a Dither")
        self.loop, self.dither = loop, dither
        self.s = [0.0] * (loop.order + 1)
        self.clips = [0] * loop.order
        self.rng = dither.seed & MASK64
        self.index = 0
        self.overloads = 0
        self.q_max = self.max_state = self.block_max = 0.0
        self.trace: List[float] = []
        self.ended = False

    def piece(self, x, last: bool = False) -> np.ndarray:
        """The bits (uint8) of the next stretch of the input."""
        return self._piece(_as_input(x), last, None)

    def _piece(self, xs: Sequence[float], last: bool, qs: Optional[List[float]]) -> np.ndarray:
        if self.ended:
            raise ValueError("the run has ended")
        bits = _chain_piece(self, xs, qs)
        if last:
            if self.index % TRACE_BLOCK:
                if _any_nan(self.s):
                    self.block_max = math.inf
                self.trace.append(self.block_max)
                if self.block_max > self.max_state:
                    self.max_state = self.block_max
            self.ended = True
        return np.frombuffer(bytes(bits), dtype=np.uint8).copy()

    def result(self, bits: Optional[np.ndarray], q: Optional[np.ndarray] = None) -> ModResult:
        """The run's ModResult, once it has ended, with the bits the caller gathered (or None)."""
        if not self.ended:
            raise ValueError("the run has not ended")
        return ModResult(bits=bits, clips=list(self.clips), overloads=self.overloads,
                         max_state=float(self.max_state), q_max=float(self.q_max),
                         state_trace_max=np.asarray(self.trace, dtype=np.float64), q=q)


def _run_chain(xs: Sequence[float], loop: ChainLoop, dither: Dither, keep_q: bool) -> ModResult:
    r = ChainRun(loop, dither)
    qs: Optional[List[float]] = [0.0] * len(xs) if keep_q else None
    bits = r._piece(xs, True, qs)
    return r.result(bits, np.asarray(qs, dtype=np.float64) if keep_q else None)


def _chain_piece(r: ChainRun, xs: Sequence[float], qs: Optional[List[float]]) -> bytearray:
    loop, dither, keep_q = r.loop, r.dither, qs is not None
    n = len(xs)
    order = loop.order
    step = loop.step
    half = step * 0.5
    c = loop.c
    g = loop.g
    clip = loop.clip
    b0 = loop.b0
    s = r.s                          # s[0..order-1] the states; s[order] the absent state after the last (0.0)
    clips = r.clips
    rng = r.rng
    pp = dither.pp
    amp = pp * step
    use_d = pp != 0.0
    gamma, m1, m2, mask = SPLITMIX_GAMMA, SPLITMIX_MUL1, SPLITMIX_MUL2, MASK64
    down = list(range(order - 1, 0, -1))     # k = N..2 as 0-based indices N-1..1
    has_g = [gv != 0.0 for gv in g]
    has_clip = [not math.isinf(cl) for cl in clip]
    any_clip = any(has_clip)
    cidx = range(order)

    bits = bytearray(n)
    trace = r.trace
    at = r.index
    overloads = r.overloads
    q_max = r.q_max
    max_state = r.max_state
    block_max = r.block_max
    for i in range(n):
        v = c[0] * s[0]
        for k in cidx[1:]:
            v = v + c[k] * s[k]
        if use_d:
            rng = (rng + gamma) & mask
            z = rng
            z = ((z ^ (z >> 30)) * m1) & mask
            z = ((z ^ (z >> 27)) * m2) & mask
            z = z ^ (z >> 31)
            d = amp * ((z >> 11) * TWO_POW_M53 - 0.5)
        else:
            d = 0.0
        q = v + d
        if q >= 0.0:
            y = half
            bits[i] = 1
        else:
            y = -half
        for k in down:
            t = s[k] + s[k - 1]
            if has_g[k]:
                t = t - g[k] * s[k + 1]
            if any_clip and has_clip[k]:
                cl = clip[k]
                if t > cl:
                    t = cl
                    clips[k] += 1
                elif t < -cl:
                    t = -cl
                    clips[k] += 1
            s[k] = t
        t = s[0] + b0 * xs[i] - y
        if has_g[0]:
            t = t - g[0] * s[1]
        if any_clip and has_clip[0]:
            cl = clip[0]
            if t > cl:
                t = cl
                clips[0] += 1
            elif t < -cl:
                t = -cl
                clips[0] += 1
        s[0] = t
        aq = -q if q < 0.0 else q
        if aq > q_max:
            q_max = aq
        if aq > step:
            overloads += 1
        if keep_q:
            qs[i] = q
        m = max(max(s), -min(s))
        if m > block_max:
            block_max = m
        at += 1
        if at % TRACE_BLOCK == 0:
            if _any_nan(s):
                block_max = math.inf
            trace.append(block_max)
            if block_max > max_state:
                max_state = block_max
            block_max = 0.0
    r.rng, r.index, r.overloads = rng, at, overloads
    r.q_max, r.max_state, r.block_max = q_max, max_state, block_max
    return bits
