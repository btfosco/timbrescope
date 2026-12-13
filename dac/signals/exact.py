"""Signals defined by their codes, and noise and multitones [design 5.3, with 5.1 and 5.2].

Where each signal comes from (each is cited again at its constants and maker below):

- the J-test and its control: [Dunn & Dennis 1994, §2.6] and [Dunn AN-5 p. 32] for the codes, [Dunn AN-5 p. 131]
  for reading it against the same tone without the square wave;
- the word-length toggle: [AES17 6.7.3 b]; the sub-LSB tone, the low-level tone and the peaks-between family: the
  design's own definitions [design 5.3, 10.2 X6, X11, X12]; the low-bits signal: [Dunn AN-5 p. 137];
- the staircase: the Audio Precision 2700's Monotonicity waveform [AP 2700 pp. 113-114]; the tone on an offset: its
  Sine+Offset waveform [AP 2700 p. 106], with the offset in the form of [design errata, "The tone on an offset"];
- the slow offset sweep: [Norsworthy & Rich 1993, §VI] (a sine of 1 Hz or below, its peak from a few LSB to full
  scale, idle tones most apparent 20 to 60 dB under full scale);
- the headroom square wave and maximum-length sequence: [Dunn AN-5 pp. 98-101];
- the multitone, a tone of its own on each channel and phases that keep the crest low: [AES17 A.3.2, A.3.8];
- that signals defined by their codes are played undithered: [AP 2700 pp. 120-121] and [design 5.2]; that a plain
  tone on an exact sub-multiple of the rate piles its quantisation error on harmonics, so plain tones are moved to a
  co-prime bin: [MT-013 p. 6] and [design 5.1].

The rest (the loops clear of the mains, the noise's shaping, the levels by peak) is the program's own [design 5.1,
5.3, 9.1].

make(spec) builds a PcmSignal for every kind in KINDS here (the "exact" half of the library's table,
dac.signals.KINDS). The library's own make() dispatches here; this module can also be called directly.

Three families:

- **Defined by their codes**, never dithered whatever the spec says, because the exact codes are the point
  [design 5.2; AP 2700 pp. 120-121]: the J-test and its control, the word-length toggle, the sub-LSB tone, the low-bits
  signal, the undithered low-level tone, the staircase, the peaks-between-samples family, the headroom signals, the
  impulse and the square wave. Their codes repeat exactly (looped is True). Many sit on exact sub-multiples of the rate;
  that is how they are defined, so none is moved onto a co-prime bin except the plain tones (sub-LSB, low bits), which
  [design 5.1] allows to move [MT-013 p. 6]. An undriven channel of these carries all-zero codes, since dither alone on
  one channel would make the codes change from pass to pass.
- **Dithered at the device's word length when the spec says so** (spec.dither, TPDF by default): the tone on an
  offset and the slow offset sweep ([design 10.2 X8]: "the words are dithered at the DAC's full word length").
- **Noise and multitones**, on a period that keeps clear of the mains [design 5.1]: dac.grid.mains_clear_period with the
  length of the record the signal will be averaged over in step (`record_s`, required: one reading's 1.4 s allows
  only periods of under about 2 800 frames at 48 kHz). Their tones' cycles share no factor with the period [design 5.1].
- **Read by averaging in step with no line list** ([design 8.3]: the staircase, the impulse): their period too keeps
  clear of the mains in the record given as `record_s` (required). The staircase lengthens its stretch of zero; the
  impulse moves its interval to the nearest clear one and says so. The square waves have a line list ([design 8.3] fits
  it), so their period is left as defined.

Levels [design 9.1]: a signal that is not one sine is set by its peak, as the level of a sine with the same peak, except
noise, which [design 5.3] defines by its RMS level: spec.level is then dBFS RMS. The peak by formula of a signal defined
by its codes is its defined peak sample (the square's, the impulse's, the toggle's bit), and for the J-test and the
peaks-between family the peak of the tone they are defined as.

Everything is deterministic: the same spec gives the same codes. Noise draws from numpy's default_rng seeded from
the spec's seed with a spawn key of its own (NOISE_STREAM), apart from the dither's stream.
"""
from __future__ import annotations

import math
from fractions import Fraction
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import dither as _D
from dac import grid as _G
from dac import levels as _L
from dac import model as _M
from dac import text as _W
from dac import signals as _signals
from dac import thresholds as _T
from dac.errors import SignalRefused

KINDS: Tuple[str, ...] = ("jtest", "jtest-control", "toggle", "sublsb", "lowbits", "lowlevel-undithered", "staircase",
                          "offset-tone", "slow-sweep", "peaks-between", "headroom-square", "headroom-mls", "impulse",
                          "square", "noise", "multitone")

# Kinds whose peak between samples is defined to exceed full scale ([design 5.1] "no overs by accident",
# [design 10.2 X12]): never refused for it. The headroom signals exist to make a reconstruction filter's ringing pass
# full scale [Dunn AN-5 pp. 98-101]. The library's door (dac.signals) holds the one list; this module and the door must
# never disagree on it.
DEFINED_OVER = _signals.OVER_FULL_SCALE_KINDS

RULE = "nearest-even"                       # [design 5.2]: the quantiser rounds to nearest; stated with every signal
                                            # (a floor would differ by half an LSB of DC, [Dunn AN-5 p. 141])
ROUNDING = _D.RULE_WORDS[RULE]

# --- The J-test [design 5.3; Dunn & Dennis 1994, §2.6; Dunn AN-5 p. 32] -------------------------------------------
JTEST_CYCLE = 192                           # samples in one cycle: 250 Hz at 48 kHz [Dunn AN-5 p. 32]
# each four-sample group 24 times per half cycle, as [Dunn AN-5 p. 32] prints it. [Dunn & Dennis 1994, §2.6] prints
# "x 48" beside the same 192-sample cycle, which can't hold: 48 groups of four would be 192 samples per half cycle
JTEST_REPEATS = 24
JTEST_BITS = 24                             # the defined form; any other word length is an adaptation

# --- Word-length signals [design 5.3, 6.2] ----------------------------------------------------------------------------
TOGGLE_PATTERN = (1, 1, 0, 0)               # [AES17 6.7.3 b]: the last bit in use follows 1, 1, 0, 0
TOGGLE_MIN_BITS = 2                         # the sign bit alone (n_bits 1) is the lowest code: 1, 1, 0, 0 of it peaks
                                            # 1.63 dB over full scale between samples, so the toggle starts at bit 2
                                            # (the program's own bound; the clause starts at 12 bits)
SUBLSB_DBFS = -110.0                        # [design 5.3, 6.2]: the sub-LSB tone, 24-bit, no dither (the design's own)
SUBLSB_BITS = 24
TONE_HZ = _G.AES17_REF_HZ                   # 997 Hz [AES17 3.12.1], where a kind's tone has no other definition
LOWBITS_DEFAULT = 4                         # [design 5.3; Dunn AN-5 p. 137]: the lowest four bits
LOWBITS_MARGIN_LSB = 0.3                    # [Dunn AN-5 p. 137]: +-7.5 LSB on +7.8 LSB keeps every sample 0.3 LSB
                                            # inside the low bits; the generalisation to L bits is the program's own

# --- Low-level waveforms [design 5.3, 10.2 X6, X7, X8] ----------------------------------------------------------------
LOWLEVEL_DBFS = -90.31                      # [design 5.3, 10.2 X6]: 1 kHz at -90.31 dBFS, 1 LSB peak at 16 bits
                                            # (20 log10 of 1/32768): three levels of code
LOWLEVEL_HZ = 1000.0
LOWLEVEL_SHOW_LEVELS = 33                   # a note counts the waveform's levels of code up to this many
STAIRCASE_STEPS = 10                        # [design 5.3; AP 2700 pp. 113-114]: the ten lowest non-zero amplitudes
STAIRCASE_CYCLES = 5                        # ... five cycles of a square wave at each, then zero
STAIRCASE_HZ = 250.0                        # the square wave's frequency when no half period is given (an even number
                                            # of samples per period); a starting value: AP 2700 sets it by samples a
                                            # step
OFFSET_TONE_DBFS = -60.0                    # [design 5.3; AP 2700 p. 106]: a low-level sine; its level when none is
                                            # given
# [design 5.3, 10.2 X8; design errata, "The tone on an offset"]: an offset in the Audio Precision's terms, -1.0 to +1.0
# of full scale, common to both channels [AP 2700 p. 106]; the default run steps through these, and a tone given no
# offset sits on the first (centred on the transition into it, half an LSB under)
OFFSET_TONE_FRACTIONS = (0.5, 0.25, 0.125)
OFFSET_TONE_RANGE = (-1.0, 1.0)             # the param 'offset', fractions of full scale
OFFSET_TONE_TRIES = 16                      # 1 LSB steps an offset is lowered further if its true peak still passes
                                            # full scale
SLOW_SWEEP_HZ = 1.0                         # [design 5.3; Norsworthy & Rich 1993, §VI]: a sine of 1 Hz or slower stands
                                            # in for a moving offset
SLOW_SWEEP_UNDER_DBFS = -60.0               # [design 5.3, 10.2 X8]: the tone it is played under (the design's addition)
SLOW_SWEEP_UNDER_HZ = TONE_HZ
SLOW_SWEEP_LOW_LSB = 4.0                    # [design 5.3; Norsworthy & Rich 1993, §VI]: the sweep's peak steps from a
                                            # few LSB ...
SLOW_SWEEP_DENSE_DBFS = (-60.0, -20.0)      # ... to full scale, densest from -60 to -20 dBFS, where the paper finds
                                            # idle tones most apparent
SLOW_SWEEP_STEP_DB = 6.0                    # steps outside the dense span (slow_sweep_peaks): the program's own
SLOW_SWEEP_DENSE_STEP_DB = 2.0              # steps inside it: the program's own
SLOW_SWEEP_DEFAULT_DBFS = -40.0             # the slow sine's peak when no peak_lsb is given (inside the dense span)

# --- Peaks and headroom [design 5.3, 10.2 X11, X12] -------------------------------------------------------------------
PEAKS_DIVISOR = 4                           # [design 5.3, 10.2 X12; its review A]: a quarter of the rate at 45 degrees,
                                            # +3.01 dB between samples
HEADROOM_SQUARE_HZ = 1000.0                 # the headroom square's frequency when no half period is given
MLS_ORDER = 15                              # [design 5.3; Dunn AN-5 pp. 100-101]: a maximum-length sequence; its
                                            # length, 2**15 - 1 samples, is the program's choice
MLS_TAPS = (15, 14)                         # x**15 + x**14 + 1, a primitive polynomial (a textbook one): the register
                                            # visits every non-zero state
IMPULSE_INTERVAL_S = 0.05                   # one full-scale sample every 50 ms when no interval is given
SQUARE_HZ = 100.0                           # the square wave ([design 10.2 X11] step) when no half period or frequency
                                            # is given
SQUARE_DBFS = -6.0                          # its peak, as the level of a sine with the same peak, when no level is
                                            # given: a square's peak between samples passes its samples (Gibbs), so full
                                            # scale is refused

# --- Noise and multitones [design 5.3, 5.1, 10.2 X10, X17] ------------------------------------------------------------
NOISE_DBFS = -20.0                          # RMS level when none is given
NOISE_SIGMAS = 4.0                          # [design 5.3, its review 5.2]: Gaussian limited to four standard deviations
NOISE_SHAPING_PASSES = 8                    # clip-then-band-limit passes before the last clip, so clipping leaves
                                            # little outside the band (the program's own method)
NOISE_STREAM = 0x4E4F4953                   # "NOIS": the noise's spawn key, apart from the dither's
                                            # (dac.dither.DITHER_STREAM)
NOISE_CODES_SHOWN_DB = 0.05                 # the level asked is the noise's own RMS ([design 5.3], as a tone's level is
                                            # its amplitude); when the codes as sent (dither and rounding added) differ
                                            # from it by this much or more, the note gives both figures
MULTITONE_DBFS = -10.0                      # peak, as the level of a sine with the same peak, when none is given
MULTITONE_COUNT = 31                        # tones common to both channels when neither freqs nor count is given
MULTITONE_LO_HZ = _G.AES17_LOW_HZ
MULTITONE_HI_HZ = _T.UPPER_BAND_EDGE_HZ
MULTITONE_HI_FRACTION = 0.45                # ... and never past this fraction of the rate
MULTITONE_CREST_PASSES = 100               # rounds of clipping that lower the multitone's crest (low_crest_phases;
                                           # optimised phases as [AES17 A.3.2] suggests)
MULTITONE_CREST_CLIP = 1.4                  # ... clipping at this times the RMS each round
AVERAGED_PERIODS = 32                       # with no near_frames, the period is near record_s * rate / this, so a
                                            # mains-clear period exists (about 24 periods are needed in the record,
                                            # dac.grid): the program's own choice [design 5.1]


# ---------------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------------

def _max_code(bits: int) -> int:
    return (1 << (bits - 1)) - 1


def _dbfs_peak(level_db: float) -> float:
    """The peak, fraction of full scale, of a sine at `level_db` dBFS ([design 9.1; AES17 3.12.3]: a full-scale sine is
    0 dBFS)."""
    return 10.0 ** (float(level_db) / 20.0)


def _int_param(spec: _M.SignalSpec, name: str, default: Optional[int], lo: int = 1) -> int:
    v = spec.p(name, default)
    if isinstance(v, bool) or not isinstance(v, (int, np.integer)) or v < lo:
        raise ValueError(f"{spec.kind}: {name} must be a whole number of {lo} or more, not {v!r}")
    return int(v)


def _float_param(spec: _M.SignalSpec, name: str, default: Optional[float]) -> float:
    v = spec.p(name, default)
    if isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating)) or not math.isfinite(float(v)):
        raise ValueError(f"{spec.kind}: {name} must be a finite number, not {v!r}")
    return float(v)


def _bool_param(spec: _M.SignalSpec, name: str, default: bool) -> bool:
    v = spec.p(name, default)
    if not isinstance(v, bool):
        raise ValueError(f"{spec.kind}: {name} must be true or false, not {v!r}")
    return v


def _driven(spec: _M.SignalSpec) -> List[int]:
    return [c for c, name in enumerate("LR") if name in spec.channels]


def _hz(v: float) -> str:
    return _W.num(v, "Hz", n=6)


def _tone_loop(rate: int, freq: float) -> Tuple[int, int, float, Optional[str]]:
    """A loop for one plain tone [design 5.1]: (period, cycles, the frequency used, a note when it moved)."""
    period, cycles = _G.loop_length(rate, freq)
    used = _G.bin_freq(rate, period, cycles)
    note = None
    if abs(used - freq) > 1e-9 * freq:
        note = (f"{_hz(freq)} moved to {_hz(used)} so the tone falls on many codes "
                f"({cycles} cycles in {period} frames)")
    return period, cycles, used, note


def _exact_loop(rate: int, freq: float, what: str) -> Tuple[int, int]:
    """The shortest loop holding `freq` exactly, with no move: for tones defined at a frequency that is the point
    (the 1 kHz low-level tone). ValueError when no loop of under 2**20 frames does."""
    r = Fraction(float(freq)).limit_denominator(1 << 40) / rate
    if abs(float(r) * rate - freq) > 1e-9 * freq or r.denominator > (1 << 20) or not 0 < 2 * r < 1:
        raise ValueError(f"{what}: {_hz(freq)} has no loop of under {1 << 20} frames at {rate} Hz")
    return int(r.denominator), int(r.numerator)


def _dft_lines(x_lsb: np.ndarray, rate: int, bits: int, channel: str,
               role: Callable[[int], Tuple[str, int]], floor_lsb: float = 1e-9) -> List[_M.Line]:
    """Every line of one period of a signal defined by its codes, read exactly from its DFT (no window, the period
    being whole, [AES17 A.2]): bins above
    floor_lsb (peak, in LSBs), DC left out. role(k) gives (role, order) of bin k."""
    n = x_lsb.size
    X = np.fft.rfft(np.asarray(x_lsb, dtype=np.float64))
    fs = _L.full_scale(bits)
    out = []
    for k in range(1, X.size):
        nyq = (n % 2 == 0 and k == n // 2)
        amp = (abs(X[k]) if nyq else 2.0 * abs(X[k])) / n
        if amp <= floor_lsb:
            continue
        r, order = role(k)
        out.append(_M.Line(freq=_G.bin_freq(rate, n, k), cycles=k, amp=amp / fs, phase=float(np.angle(X[k])),
                           channel=channel, role=r, order=order))
    return out


def _lines_both(spec: _M.SignalSpec, period_lines: Callable[[str], List[_M.Line]]) -> Tuple[_M.Line, ...]:
    out: List[_M.Line] = []
    for c in _driven(spec):
        out.extend(period_lines("LR"[c]))
    return tuple(out)


def _tone_line(rate: int, period: int, cycles: int, amp_fs: float, phase: float, channel: str,
               role: str = "tone", order: int = 1) -> _M.Line:
    return _M.Line(freq=_G.bin_freq(rate, period, cycles), cycles=int(cycles), amp=float(amp_fs), phase=float(phase),
                   channel=channel, role=role, order=order)


def _refuse_over(spec: _M.SignalSpec, what: str, peak_fs: float) -> None:
    raise SignalRefused(
        "over_full_scale",
        f"{what} would reach {_W.db(20.0 * math.log10(peak_fs), 'dB FS peak', signed=True)}, over full scale; "
        f"lower its level", kind=spec.kind, peak=float(peak_fs))


def _undithered_notes(spec: _M.SignalSpec) -> List[str]:
    notes = ["Undithered: the codes are the signal (5.2)."]
    if spec.dither != "off":
        notes[0] = "Undithered whatever the spec asks: the codes are the signal (5.2)."
    if spec.channels != "LR" and spec.zero == "dither":
        notes.append("The undriven channel carries all-zero codes: dither alone on it would change the codes from pass "
                     "to pass, and this signal is defined by its codes.")
    return notes


# ---------------------------------------------------------------------------------------------------------------------
# Building a PcmSignal
# ---------------------------------------------------------------------------------------------------------------------

def _build(spec: _M.SignalSpec, period: int, ideal_mono: Optional[np.ndarray], *, dithered: bool,
           lines: Sequence[_M.Line], peak_formula: float, notes: Sequence[str], what: str,
           per_channel: Optional[Dict[int, np.ndarray]] = None) -> _M.PcmSignal:
    """The PcmSignal of one period: ideal_mono (LSBs) on every driven channel, or per_channel[c] for each. Dithered:
    pass 0 of the dither (dac.dither.pass_dither(seed, 0, ...)) added before quantising, exactly as
    PcmSignal.frames makes every later pass [design 5.2]. Undithered: the codes repeat exactly (looped). A signal whose
    true peak passes full scale is refused unless its kind is defined to [design 5.1, "No overs by accident"]."""
    bits = spec.bits
    period = int(period)
    if period < 1:
        raise ValueError(f"{what}: a period needs at least one frame")
    ideal = np.zeros((period, 2), dtype=np.float64)
    for c in _driven(spec):
        src = per_channel[c] if per_channel is not None else ideal_mono
        ideal[:, c] = np.asarray(src, dtype=np.float64)
    if dithered:
        d = np.asarray(_D.pass_dither(spec.seed, 0, period, 2), dtype=np.float64)
        q = _D.quantise(ideal + d, RULE)
        for c in range(2):
            if spec.zero == "codes" and "LR"[c] not in spec.channels:
                q[:, c] = 0                    # an undriven channel of all-zero codes gets no dither in any pass
    else:
        q = _D.quantise(ideal, RULE)
    lo, hi = -(1 << (bits - 1)), _max_code(bits)
    if q.size and (int(q.min()) < lo or int(q.max()) > hi):
        if spec.kind in DEFINED_OVER:
            raise ValueError(f"{what}: its samples do not fit a {bits}-bit word")
        _refuse_over(spec, what, max(abs(int(q.min())), abs(int(q.max()))) / _L.full_scale(bits))
    codes = q.astype(np.int32)
    figs = _M.LevelFigures(**_L.figures(None, codes, bits, peak_formula))
    if spec.kind not in DEFINED_OVER and figs.true_peak > 1.0 + 1e-12:
        _refuse_over(spec, what, figs.true_peak)
    return _M.PcmSignal(spec=spec, period=period, ideal=ideal, codes=codes, lines=tuple(lines), figures=figs,
                        looped=not dithered, notes=tuple(notes), rounding=ROUNDING, digest=_M.digest(spec, codes))


def _ignored_level(spec: _M.SignalSpec, notes: List[str]) -> None:
    if spec.level is not None:
        notes.append(f"The level asked ({_W.db(spec.level, 'dBFS')}) is not used: this signal's level is part of its "
                     f"definition.")


# ---------------------------------------------------------------------------------------------------------------------
# The J-test and its control
# ---------------------------------------------------------------------------------------------------------------------

def jtest_cycle(bits: int = JTEST_BITS, square: bool = True) -> np.ndarray:
    """One 192-sample cycle of the J-test as integer codes of a `bits`-bit word [design 5.3].

    24 bits: C00000, C00000, 400000, 400000 twenty-four times, then BFFFFF, BFFFFF, 3FFFFF, 3FFFFF twenty-four
    times (sign-extended: C00000 is -4194304) [Dunn AN-5 p. 32; Dunn & Dennis 1994, §2.6, whose "x 48" is read as
    24]. At other word lengths the same with 2**(bits-2) in place of 400000 (16 bits: C000, 4000, BFFF, 3FFF), which
    is the program's adaptation. square=False: the control, the same tone with no square wave [design 5.3;
    Dunn AN-5 p. 131 reads a J-test result against the plain tone's]."""
    if isinstance(bits, bool) or not isinstance(bits, (int, np.integer)) or not 3 <= bits <= 32:
        raise ValueError(f"the J-test needs a word of 3 to 32 bits, not {bits!r}")
    h = 1 << (int(bits) - 2)
    first = np.tile(np.array([-h, -h, h, h], dtype=np.int64), JTEST_REPEATS)
    second = first - 1 if square else first.copy()
    return np.concatenate([first, second])


def _jtest(spec: _M.SignalSpec) -> _M.PcmSignal:
    square = spec.kind == "jtest"
    bits, rate = spec.bits, spec.rate
    x = jtest_cycle(bits, square=square).astype(np.float64)
    name = "the J-test" if square else "the J-test's control"
    notes = _undithered_notes(spec)
    _ignored_level(spec, notes)
    notes.append(f"Defined in samples: a tone at a quarter of the rate ({_hz(rate / 4)}) at {_W.db(-3.0103, 'dBFS')}"
                 + (f", with a square wave of 1 LSB at {_hz(rate / JTEST_CYCLE)}" if square else ", no square wave")
                 + f"; {JTEST_CYCLE} samples a cycle.")
    if bits != JTEST_BITS:
        notes.append(f"The {bits}-bit form is an adaptation: the J-test is defined at {JTEST_BITS} bits.")
    tone_k = JTEST_CYCLE // 4

    def role(k: int) -> Tuple[str, int]:
        # the tone; every other line is the square wave's, the signal's own (its harmonics fall on the sidebands,
        # [design 10.2 X14])
        return ("tone", 1) if k == tone_k else ("own", k)

    lines = _lines_both(spec, lambda ch: _dft_lines(x, rate, bits, ch, role))
    fs = _L.full_scale(bits)
    tone_amp = math.sqrt(2.0) * (1 << (bits - 2)) / fs
    peak = tone_amp + (1.0 / fs if square else 0.0)
    return _build(spec, JTEST_CYCLE, x, dithered=False, lines=lines, peak_formula=peak, notes=notes, what=name)


# ---------------------------------------------------------------------------------------------------------------------
# Word-length signals
# ---------------------------------------------------------------------------------------------------------------------

def toggle_code(bits: int, n_bits: int) -> int:
    """The code with every bit zero but bit n_bits from the top (two's complement): 2**(bits - n_bits), n_bits from
    2 to bits [AES17 6.7.3 b: every bit zero but the last in use, which follows 1, 1, 0, 0]. The clause raises the
    word length from 12 bits; the sign bit (n_bits 1) is not offered, since its pattern would pass full scale between
    samples (the program's own bound)."""
    if isinstance(n_bits, bool) or not isinstance(n_bits, (int, np.integer)) or not TOGGLE_MIN_BITS <= n_bits <= bits:
        raise ValueError(f"the toggled bit must be {TOGGLE_MIN_BITS} to {bits} from the top, not {n_bits!r}")
    return 1 << (bits - int(n_bits))


def _toggle(spec: _M.SignalSpec) -> _M.PcmSignal:
    bits, rate = spec.bits, spec.rate
    n_bits = _int_param(spec, "n_bits", bits)
    v = toggle_code(bits, n_bits)
    x = np.array(TOGGLE_PATTERN, dtype=np.float64) * v
    notes = _undithered_notes(spec)
    _ignored_level(spec, notes)
    notes.append(f"Every bit zero but bit {n_bits} from the top, which follows 1, 1, 0, 0 (AES17 6.7.3 b): a tone at a "
                 f"quarter of the rate ({_hz(rate / 4)}) on a DC offset of half the bit.")
    lines = _lines_both(spec, lambda ch: _dft_lines(x, rate, bits, ch, lambda k: ("tone", 1)))
    return _build(spec, len(TOGGLE_PATTERN), x, dithered=False, lines=lines, peak_formula=abs(v) / _L.full_scale(bits),
                  notes=notes, what=f"the toggle of bit {n_bits}")


def _plain_tone(spec: _M.SignalSpec, amp_lsb: float, offset_lsb: float, what: str, notes: List[str],
                freq_default: float = TONE_HZ, dithered: bool = False, exact: bool = False) -> _M.PcmSignal:
    """One sine (phase: rising through its offset at frame 0) of amp_lsb peak on offset_lsb, on a loop of
    [design 5.1] (moved to a co-prime bin unless `exact`, [MT-013 p. 6])."""
    rate, bits = spec.rate, spec.bits
    freq = float(spec.freq) if spec.freq is not None else freq_default
    if exact:
        period, cycles = _exact_loop(rate, freq, what)
    else:
        period, cycles, _, moved = _tone_loop(rate, freq)
        if moved:
            notes.append(moved)
    n = np.arange(period, dtype=np.float64)
    phase = -math.pi / 2.0                    # a sine: cosine phase -90 degrees at frame 0
    x = offset_lsb + amp_lsb * np.cos(2.0 * math.pi * cycles * n / period + phase)
    fs = _L.full_scale(bits)
    lines = _lines_both(spec, lambda ch: [_tone_line(rate, period, cycles, amp_lsb / fs, phase, ch)])
    return _build(spec, period, x, dithered=dithered, lines=lines, peak_formula=(abs(offset_lsb) + amp_lsb) / fs,
                  notes=notes, what=what)


def _sublsb(spec: _M.SignalSpec) -> _M.PcmSignal:
    level = SUBLSB_DBFS if spec.level is None else float(spec.level)
    amp = _dbfs_peak(level) * _L.full_scale(spec.bits)
    if amp < 0.5:
        raise ValueError(f"a tone at {_W.db(level, 'dBFS')} is under half an LSB of a {spec.bits}-bit word: no codes")
    notes = _undithered_notes(spec)
    notes.append(f"{_W.db(level, 'dBFS')}, {_W.num(amp, 'LSB')} peak: under one LSB of a 16-bit word (6.2).")
    if spec.bits != SUBLSB_BITS:
        notes.append(f"The sub-LSB tone is defined at {SUBLSB_BITS} bits; this is the same level in a {spec.bits}-bit word.")
    return _plain_tone(spec, amp, 0.0, "the sub-LSB tone", notes)


def lowbits_shape(low_bits: int) -> Tuple[float, float]:
    """(peak, offset) in LSBs of the low-bits sine [Dunn AN-5 p. 137]: +-7.5 LSB on +7.8 LSB for four bits, so every
    sample lies from 0.3 to 15.3 LSB; generally (the program's own generalisation) a peak of (2**L - 1) / 2 on the
    peak plus 0.3."""
    amp = ((1 << int(low_bits)) - 1) / 2.0
    return amp, amp + LOWBITS_MARGIN_LSB


def _lowbits(spec: _M.SignalSpec) -> _M.PcmSignal:
    low = _int_param(spec, "low_bits", LOWBITS_DEFAULT)
    if low >= spec.bits:
        raise ValueError(f"lowbits: {low} low bits leave nothing above them in a {spec.bits}-bit word")
    offset = _bool_param(spec, "offset", True)
    amp, off = lowbits_shape(low)
    notes = _undithered_notes(spec)
    _ignored_level(spec, notes)
    if offset:
        notes.append(f"A sine of ±{_W.num(amp)} LSB on an offset of +{_W.num(off)} LSB: every sample from "
                     f"{_W.num(off - amp)} to {_W.num(off + amp)} LSB, every bit above the lowest {low} zero.")
    else:
        notes.append(f"A sine of ±{_W.num(amp)} LSB with no offset: the pair of the signal on its offset.")
    return _plain_tone(spec, amp, off if offset else 0.0, "the low-bits signal", notes)


# ---------------------------------------------------------------------------------------------------------------------
# Low-level waveforms
# ---------------------------------------------------------------------------------------------------------------------

def _lowlevel(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [design 5.3, 10.2 X6]: the undithered low-level tone, 1 kHz on an exact loop (never moved: its frequency is part
    # of its definition)
    fs = _L.full_scale(spec.bits)
    levels = spec.p("levels")
    notes = _undithered_notes(spec)
    if levels is not None:
        if spec.level is not None:
            raise ValueError("lowlevel-undithered: give the level or the number of code levels, not both")
        if isinstance(levels, bool) or not isinstance(levels, (int, np.integer)) or levels < 3 or levels % 2 == 0:
            raise ValueError(f"lowlevel-undithered: levels is an odd number of codes of 3 or more, not {levels!r}")
        amp = (int(levels) - 1) / 2.0
        level = 20.0 * math.log10(amp / fs)
    else:
        level = LOWLEVEL_DBFS if spec.level is None else float(spec.level)
        amp = _dbfs_peak(level) * fs
    if amp < 0.5:
        raise ValueError(f"a tone at {_W.db(level, 'dBFS')} is under half an LSB of a {spec.bits}-bit word: no codes")
    n_levels = 2 * int(math.floor(amp + 0.5)) + 1
    notes.append(f"{_W.db(level, 'dBFS', n=4)} at {spec.bits} bits, {_W.num(amp, 'LSB')} peak"
                 + (f": the waveform takes {n_levels} levels of code." if n_levels <= LOWLEVEL_SHOW_LEVELS else "."))
    freq = float(spec.freq) if spec.freq is not None else LOWLEVEL_HZ
    if any(abs(freq - u) < 1e-9 for u in _T.USB_FRAME_HZ):
        notes.append(f"{_hz(freq)} is also a USB frame rate: interference at that rate averages in step with the tone.")
    return _plain_tone(spec, amp, 0.0, "the low-level tone", notes, freq_default=LOWLEVEL_HZ, exact=True)


def _half_period(spec: _M.SignalSpec, default_hz: float) -> int:
    if spec.p("half_period_frames") is not None:
        return _int_param(spec, "half_period_frames", None)
    f = float(spec.freq) if spec.freq is not None else default_hz
    if not 0.0 < f < spec.rate / 2.0:
        raise ValueError(f"{spec.kind}: a square wave's frequency must lie above 0 Hz and below half the rate")
    return max(1, int(round(spec.rate / (2.0 * f))))


def _record_s(spec: _M.SignalSpec, what: str) -> float:
    """record_s, the seconds a signal read by averaging in step is averaged over: required [design 5.1, 8.3], since the
    period that keeps clear of the mains depends on it."""
    if spec.p("record_s") is None:
        raise ValueError(f"{what}: record_s, the seconds the period will be averaged over in step, is required for a "
                         f"period clear of the mains (5.1)")
    return _float_param(spec, "record_s", None)


def _record_clear_period(rate: int, at_least: int, record_s: float, what: str) -> int:
    """The first period from at_least frames up that keeps clear of the mains in a record of record_s [design 5.1]."""
    for n in range(at_least, 2 * at_least + 1):
        if _G.mains_clear(rate, n, record_s=record_s):
            return n
    raise ValueError(f"{what}: no period of {at_least} to {2 * at_least} frames keeps clear of the mains in a record "
                     f"of {_W.num(record_s, 's')}; a longer record, or a shorter square wave (half_period_frames), "
                     f"allows one")


def _staircase(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [AP 2700 pp. 113-114; design 5.3, 10.2 X7]: five cycles of a square wave at each of the ten lowest non-zero
    # amplitudes, then zero, undithered. The stretch of zero is lengthened so the period keeps clear of the mains (the
    # program's own addition, [design 5.1])
    h = _half_period(spec, STAIRCASE_HZ)
    step = 2 * h * STAIRCASE_CYCLES
    cycle = np.concatenate([np.ones(h), -np.ones(h)])
    parts = [np.tile(cycle * a, STAIRCASE_CYCLES) for a in range(1, STAIRCASE_STEPS + 1)]
    least = step * (STAIRCASE_STEPS + 1)                  # the zero part at least as long as one step
    notes = _undithered_notes(spec)
    _ignored_level(spec, notes)
    record_s = _record_s(spec, "the staircase")
    # [design 8.3]: read as its average over periods, so the period keeps clear of the mains [design 5.1]; the zero part
    # takes the rest
    period = _record_clear_period(spec.rate, least, record_s, "the staircase")
    x = np.concatenate(parts + [np.zeros(period - step * STAIRCASE_STEPS)])
    notes.append(f"{STAIRCASE_CYCLES} cycles of a square wave of {2 * h} samples ({_hz(spec.rate / (2 * h))}) at each "
                 f"of ±1 to ±{STAIRCASE_STEPS} LSB, then {period - step * STAIRCASE_STEPS} frames of zero: a period of "
                 f"{period} frames, clear of the mains in a record of {_W.num(record_s, 's')} averaged in step.")
    return _build(spec, period, x, dithered=False, lines=(), peak_formula=STAIRCASE_STEPS / _L.full_scale(spec.bits),
                  notes=notes, what="the staircase")


def offset_limits(bits: int, amp_lsb: float, dithered: bool) -> Tuple[float, float]:
    """(lowest, highest) DC offset in LSBs that a sine of amp_lsb peak can sit on in a `bits`-bit word with every
    sample inside the codes (sine plus offset limited to full scale, never clipped: [AP 2700 p. 106; design errata,
    "The tone on an offset"]): the highest code less
    the peak, less the dither's 1 LSB peak when dithered, so that no pass of the dither rounds past it either."""
    top = float(_max_code(bits))
    d = 1.0 if dithered else 0.0
    return -(top + 1.0) + amp_lsb + d, top - amp_lsb - d


def offset_param_lsb(spec: _M.SignalSpec) -> Tuple[float, str]:
    """The offset an offset-tone spec asks, in LSBs, and how it was given: 'offset' (fractions of full scale, -1.0
    to +1.0, the form of [AP 2700 p. 106] and [design errata, "The tone on an offset"]), 'offset_lsb' (LSBs, as the
    plans name their parts), or the default (the first of
    OFFSET_TONE_FRACTIONS, half an LSB under it so the tone is centred on the transition into it). Both is refused."""
    fs = _L.full_scale(spec.bits)
    if spec.p("offset") is not None and spec.p("offset_lsb") is not None:
        raise ValueError("offset-tone: give the offset in fractions of full scale (offset) or in LSBs (offset_lsb), "
                         "not both")
    if spec.p("offset") is not None:
        f = _float_param(spec, "offset", None)
        lo, hi = OFFSET_TONE_RANGE
        if not lo <= f <= hi:
            raise ValueError(f"offset-tone: the offset is {_W.num(lo)} to +{_W.num(hi)} of full scale, not {f!r}")
        return f * fs, "offset"
    if spec.p("offset_lsb") is not None:
        return _float_param(spec, "offset_lsb", None), "offset_lsb"
    # the transition into half of full scale (0x3FFFFF to 0x400000 at 24 bits), where every bit but the sign
    # changes: a major transition in two's complement and offset binary alike ([AP 2700 p. 106]: a low tone at a major
    # bit-switching point of a ladder converter). The greatest, at zero (-1 to 0), is
    # where every plain low-level tone already sits.
    return OFFSET_TONE_FRACTIONS[0] * fs - 0.5, "default"


def _major_transition(offset: float, amp: float, bits: int) -> Tuple[int, int]:
    """(c, bits changing) of the transition from code c - 1 to c with the most bits changing among those the tone
    crosses: the c with the most trailing zeros between its lowest and highest codes (the one nearest the offset where
    the tone spans a single code). The program's own reading of "a major bit transition" [AP 2700 p. 106]."""
    lo, hi = int(round(offset - amp)), int(round(offset + amp))
    c = math.floor(offset) + 1
    for p in range(bits - 1, -1, -1):
        m = -((-(lo + 1)) // (1 << p)) * (1 << p)          # the first multiple of 2**p above lo
        if m <= hi:
            c = m
            break
    return c, bin(((c - 1) ^ c) & ((1 << bits) - 1)).count("1")


def _code(c: int) -> str:
    return str(int(c)).replace("-", "−")


def _fs_words(lsb: float, bits: int) -> str:
    """An offset as a signed fraction of full scale, its LSBs beside it."""
    f = lsb / _L.full_scale(bits)
    return f"{'+' if f >= 0 else ''}{_W.num(f)} of full scale ({_W.num(lsb, 'LSB', n=8)})"


def _offset_tone(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [design 5.3, 10.2 X8; AP 2700 p. 106; design errata, "The tone on an offset"]: a low-level sine on a DC offset,
    # sine plus offset held inside full scale, dithered at the word length when asked
    bits = spec.bits
    level = OFFSET_TONE_DBFS if spec.level is None else float(spec.level)
    amp = _dbfs_peak(level) * _L.full_scale(bits)
    asked, _how = offset_param_lsb(spec)
    dithered = spec.dither == "tpdf"
    lo, hi = offset_limits(bits, amp, dithered)
    offset = min(max(asked, lo), hi) if lo <= hi else asked     # a tone too large for any offset is refused by _build
    moved = None
    if offset != asked:
        moved = (f"The offset asked, {_fs_words(asked, bits)}, with the tone's peak"
                 + (" and the dither's 1 LSB" if dithered else "") + " would pass full scale: lowered to "
                 + "{}, the largest that fits.")
    last: Optional[Exception] = None
    for _ in range(OFFSET_TONE_TRIES):
        c, flips = _major_transition(offset, amp, bits)
        notes = [f"A tone at {_W.db(level, 'dBFS')} on a DC offset of {_fs_words(offset, bits)}, common to both "
                 f"channels: it crosses the transition from code {_code(c - 1)} to {_code(c)}, where "
                 + ("one bit changes." if flips == 1 else f"{flips} bits change.")]
        if moved:
            notes.append(moved.format(_fs_words(offset, bits)))
        notes.append("Dithered (TPDF) at the word length." if dithered else "Undithered.")
        try:
            return _plain_tone(spec, amp, offset, "the tone on an offset", notes, dithered=dithered)
        except SignalRefused as e:
            # the samples fit but the true peak between them passes full scale: one LSB further in, with the note
            if e.code != "over_full_scale" or lo > hi or offset == 0.0:
                raise
            last = e
            step = min(1.0, abs(offset))
            offset = offset - step if offset > 0 else offset + step
            moved = moved or (f"The offset asked, {_fs_words(asked, bits)}, with the tone's peak would pass full scale "
                              f"between samples: lowered to " + "{}, the largest that fits.")
    raise last  # type: ignore[misc]


def slow_sweep_peaks(bits: int, under_tone: bool = False, dither: bool = True) -> List[float]:
    """The slow sine's peaks, LSBs, for the sweep of [design 5.3, 10.2 X8]: from SLOW_SWEEP_LOW_LSB up in 6 dB steps,
    in 2 dB steps from -60 to -20 dBFS, in 6 dB steps above, and last the largest peak that keeps the signal (with
    the -60 dBFS tone and the dither, as asked) inside full scale. The span, a few LSB to full scale and densest from
    -60 to -20 dBFS, is [Norsworthy & Rich 1993, §VI]'s; the steps are the program's own."""
    fs = _L.full_scale(bits)
    top = _max_code(bits) - (_dbfs_peak(SLOW_SWEEP_UNDER_DBFS) * fs if under_tone else 0.0) - (1.0 if dither else 0.0)
    top -= 0.5                                            # half an LSB of rounding to spare
    lo_db = 20.0 * math.log10(SLOW_SWEEP_LOW_LSB / fs)
    top_db = 20.0 * math.log10(top / fs)
    d0, d1 = SLOW_SWEEP_DENSE_DBFS
    below = []
    v = d0 - SLOW_SWEEP_STEP_DB
    while v > lo_db + 1e-9:
        below.append(v)
        v -= SLOW_SWEEP_STEP_DB
    dbs = [lo_db] + below[::-1]
    dbs += [d0 + i * SLOW_SWEEP_DENSE_STEP_DB for i in range(int(round((d1 - d0) / SLOW_SWEEP_DENSE_STEP_DB)) + 1)]
    v = d1 + SLOW_SWEEP_STEP_DB
    while v < top_db - 1e-9:
        dbs.append(v)
        v += SLOW_SWEEP_STEP_DB
    out = [10.0 ** (x / 20.0) * fs for x in dbs if lo_db - 1e-9 <= x < top_db - 1e-9]
    out.append(top)
    return out


def _coprime_near(cycles: int, period: int) -> int:
    for d in range(period):
        for c in ((cycles,) if d == 0 else (cycles - d, cycles + d)):
            if 1 <= c and 2 * c < period and math.gcd(c, period) == 1:
                return c
    raise ValueError("no co-prime cycle count")


def _slow_sweep(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [Norsworthy & Rich 1993, §VI; design 5.3, 10.2 X8]: a sine of 1 Hz or slower standing in for a DC level that
    # moves, alone or under a -60 dBFS tone, dithered at the full word length
    rate, bits = spec.rate, spec.bits
    fs = _L.full_scale(bits)
    f = float(spec.freq) if spec.freq is not None else SLOW_SWEEP_HZ
    if not 0.0 < f <= SLOW_SWEEP_HZ:
        raise ValueError(f"slow-sweep: the slow sine is {_hz(SLOW_SWEEP_HZ)} or slower, not {f!r} Hz")
    period = int(round(rate / f))
    notes: List[str] = []
    _ignored_level(spec, notes)                     # the sweep's step is peak_lsb; the tone under it is fixed at
                                                    # -60 dBFS
    used = rate / period
    if abs(used - f) > 1e-9 * f:
        notes.append(f"The slow sine moved from {_hz(f)} to {_hz(used)}: one cycle in {period} frames.")
    peak_lsb = _float_param(spec, "peak_lsb", _dbfs_peak(SLOW_SWEEP_DEFAULT_DBFS) * fs)
    if peak_lsb <= 0.0:
        raise ValueError("slow-sweep: peak_lsb must be above zero")
    under = _bool_param(spec, "under_tone", False)
    dithered = spec.dither == "tpdf"
    n = np.arange(period, dtype=np.float64)
    phase = -math.pi / 2.0
    x = peak_lsb * np.cos(2.0 * math.pi * n / period + phase)
    peak = peak_lsb
    tone_lines: List[Tuple[int, float]] = []
    if under:
        want = int(round(SLOW_SWEEP_UNDER_HZ * period / rate))
        k = _coprime_near(want, period)
        if k != want or abs(k * rate / period - SLOW_SWEEP_UNDER_HZ) > 1e-9:
            notes.append(f"The tone under the sweep moved from {_hz(SLOW_SWEEP_UNDER_HZ)} to "
                         f"{_hz(_G.bin_freq(rate, period, k))} so it falls on many codes.")
        a = _dbfs_peak(SLOW_SWEEP_UNDER_DBFS) * fs
        x = x + a * np.cos(2.0 * math.pi * k * n / period + phase)
        peak += a
        tone_lines.append((k, a))
    notes.insert(0, f"A slow sine of {_W.num(peak_lsb, 'LSB')} peak ({_W.db(20 * math.log10(peak_lsb / fs), 'dBFS')}) "
                    f"standing in for a moving offset" + (f", under a tone at {_W.db(SLOW_SWEEP_UNDER_DBFS, 'dBFS')}"
                                                          if under else "") + ".")
    notes.append(f"Dithered (TPDF) at the full word length, {bits} bits." if dithered else
                 "Undithered: 10.2 X8 asks for dither at the full word length.")

    def lines(ch: str) -> List[_M.Line]:
        out = [_tone_line(rate, period, k, a / fs, phase, ch) for k, a in tone_lines]
        out.append(_tone_line(rate, period, 1, peak_lsb / fs, phase, ch))
        return out

    return _build(spec, period, x, dithered=dithered, lines=_lines_both(spec, lines), peak_formula=peak / fs,
                  notes=notes, what="the slow offset sweep")


# ---------------------------------------------------------------------------------------------------------------------
# Peaks between samples, headroom, impulse and square
# ---------------------------------------------------------------------------------------------------------------------

def _peaks_between(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [design 5.3, 10.2 X12; its review A]: a tone at 1/d of the rate with its crest midway between two samples, its
    # peak 20 log10(1 / cos(pi / d)) over its largest sample: +3.01, +1.25 and +0.69 dB at a quarter, a sixth and an
    # eighth of the rate
    rate, bits = spec.rate, spec.bits
    d = _int_param(spec, "divisor", PEAKS_DIVISOR, lo=1)
    if d < 4 or d % 2:
        # an odd divisor puts one sample on the opposite crest, above the highest code: it can't be built
        raise ValueError(f"peaks-between: divisor is an even number of 4 or more (4, 6, 8 ...), not {d}")
    fs = _L.full_scale(bits)
    mc = _max_code(bits)
    phase = math.pi / d                     # the crest midway between two samples
    if spec.level is None:
        amp = mc / math.cos(phase)          # the largest samples on the highest code (at a quarter of the rate every
                                            # sample; at a sixth or an eighth only the largest)
    else:
        amp = _dbfs_peak(spec.level) * fs
    n = np.arange(d, dtype=np.float64)
    x = amp * np.cos(2.0 * math.pi * n / d + phase)
    over = 20.0 * math.log10(1.0 / math.cos(phase))
    notes = _undithered_notes(spec)
    notes.append(f"A tone at 1/{d} of the rate ({_hz(rate / d)}) with its crest midway between two samples: its peak "
                 f"is {_W.db(over, 'dB', signed=True)} over its largest sample"
                 + (", which is on the highest code: defined to exceed full scale between samples." if spec.level is None
                    else "."))
    lines = _lines_both(spec, lambda ch: [_tone_line(rate, d, 1, amp / fs, phase, ch)])
    return _build(spec, d, x, dithered=False, lines=lines, peak_formula=amp / fs, notes=notes,
                  what=f"the tone at 1/{d} of the rate")


def _square_lines(x: np.ndarray, spec: _M.SignalSpec) -> Tuple[_M.Line, ...]:
    def role(k: int) -> Tuple[str, int]:
        # [design 5.1, "As sent"]: the square's own odd harmonics are the signal's, never to be read as the DAC's
        # distortion
        return ("tone", 1) if k == 1 else ("own", k)
    return _lines_both(spec, lambda ch: _dft_lines(x, spec.rate, spec.bits, ch, role))


def _fraction(spec: _M.SignalSpec) -> float:
    f = _float_param(spec, "fraction", 1.0)
    if not 0.0 < f <= 1.0:
        raise ValueError(f"{spec.kind}: fraction is a peak of over 0 and up to 1 of full scale, not {f!r}")
    return f


def _headroom_square(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [Dunn AN-5 pp. 98-99; design 5.3, 10.2 X12]: a square wave whose ringing through a reconstruction filter passes
    # full scale by design
    f = _fraction(spec)
    h = _half_period(spec, HEADROOM_SQUARE_HZ)
    a = min(int(round(f * _L.full_scale(spec.bits))), _max_code(spec.bits))
    x = np.concatenate([np.full(h, float(a)), np.full(h, float(-a))])
    notes = _undithered_notes(spec)
    _ignored_level(spec, notes)
    notes.append(f"A square wave of {2 * h} samples ({_hz(spec.rate / (2 * h))}) at ±{a} ({_W.num(f)} of full scale): "
                 f"a reconstruction filter's ringing takes it over its samples, by design.")
    return _build(spec, 2 * h, x, dithered=False, lines=_square_lines(x, spec), peak_formula=a / _L.full_scale(spec.bits),
                  notes=notes, what="the headroom square wave")


def mls_bits(order: int = MLS_ORDER, taps: Tuple[int, int] = MLS_TAPS) -> np.ndarray:
    """One period (2**order - 1) of a maximum-length sequence as 0/1 (uint8), from a Fibonacci shift register
    with feedback taps `taps` (x**15 + x**14 + 1 by default), started with every stage at one. A textbook generator;
    the sequence's use for headroom is [Dunn AN-5 pp. 100-101]."""
    n = (1 << order) - 1
    state = n
    out = np.empty(n, dtype=np.uint8)
    t0, t1 = taps[0] - 1, taps[1] - 1
    for i in range(n):
        out[i] = state & 1
        fb = ((state >> (order - 1 - t0)) ^ (state >> (order - 1 - t1))) & 1
        state = (state >> 1) | (fb << (order - 1))
    return out


def _headroom_mls(spec: _M.SignalSpec) -> _M.PcmSignal:
    f = _fraction(spec)
    a = min(int(round(f * _L.full_scale(spec.bits))), _max_code(spec.bits))
    b = mls_bits()
    x = np.where(b == 1, float(a), float(-a))
    notes = _undithered_notes(spec)
    _ignored_level(spec, notes)
    notes.append(f"A maximum-length sequence of {b.size} samples, each ±{a} ({_W.num(f)} of full scale): after a "
                 f"reconstruction filter its peaks reach about 2.3 times the sample amplitude [Dunn pp.97-101].")
    # the note above is text shown to the user and keeps its old citation; the 2.3 times is [Dunn AN-5 p. 101]
    return _build(spec, b.size, x, dithered=False, lines=(), peak_formula=a / _L.full_scale(spec.bits), notes=notes,
                  what="the headroom sequence")


def _impulse(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [design 5.3, 10.2 X11]: one full-scale sample repeated at a short interval, optionally on an offset of a few LSB
    # so a DAC that mutes on silence stays awake (the design's own signal)
    bits = spec.bits
    asked = _int_param(spec, "interval_frames", max(2, int(round(IMPULSE_INTERVAL_S * spec.rate))), lo=2)
    record_s = _record_s(spec, "the impulse")
    # [design 8.3]: read as its average over periods, so the interval keeps clear of the mains [design 5.1]
    interval = _G.mains_clear_period(spec.rate, near_frames=asked, record_s=record_s)
    off = spec.p("offset_lsb", 0)
    if isinstance(off, bool) or not isinstance(off, (int, np.integer)):
        raise ValueError(f"impulse: offset_lsb is a whole number of LSBs, not {off!r}")
    mc = _max_code(bits)
    x = np.full(interval, float(off))
    x[0] = float(mc)
    notes = _undithered_notes(spec)
    _ignored_level(spec, notes)
    notes.append(f"One full-scale sample (code {mc}) every {interval} frames ({_W.num(1000.0 * interval / spec.rate, 'ms')})"
                 + (f", on an offset of {int(off)} LSB so a DAC that mutes on silence stays awake." if off else "."))
    notes.append((f"The interval moved from {asked} to {interval} frames so it" if interval != asked else
                  "The interval") + f" keeps clear of the mains in a record of {_W.num(record_s, 's')} averaged in step.")
    return _build(spec, interval, x, dithered=False, lines=(), peak_formula=mc / _L.full_scale(bits), notes=notes,
                  what="the impulse")


def _square(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [design 5.3, 10.2 X11]: a square wave of an even number of samples per period, its peak set as the level of a
    # sine with the same peak [design 9.1]
    h = _half_period(spec, SQUARE_HZ)
    level = SQUARE_DBFS if spec.level is None else float(spec.level)
    fs = _L.full_scale(spec.bits)
    a = int(round(_dbfs_peak(level) * fs))
    if a < 1:
        raise ValueError(f"square: {_W.db(level, 'dBFS')} is under one LSB of a {spec.bits}-bit word")
    x = np.concatenate([np.full(h, float(a)), np.full(h, float(-a))])
    notes = _undithered_notes(spec)
    notes.append(f"A square wave of {2 * h} samples ({_hz(spec.rate / (2 * h))}) at ±{a}, its peak "
                 f"{_W.db(20 * math.log10(a / fs), 'dB FS peak')}.")
    return _build(spec, 2 * h, x, dithered=False, lines=_square_lines(x, spec), peak_formula=a / fs, notes=notes,
                  what="the square wave")


# ---------------------------------------------------------------------------------------------------------------------
# Noise and multitones
# ---------------------------------------------------------------------------------------------------------------------

def _averaged_period(spec: _M.SignalSpec, what: str) -> Tuple[int, float]:
    record_s = _record_s(spec, what)
    near = spec.p("near_frames")
    if near is None:
        near = max(16, int(record_s * spec.rate / AVERAGED_PERIODS))
    else:
        near = _int_param(spec, "near_frames", None, lo=2)
    return _G.mains_clear_period(spec.rate, near_frames=int(near), record_s=record_s), record_s


def _noise_stream(seed: int, ch: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence(int(seed), spawn_key=(NOISE_STREAM, int(ch))))


def _clip_scale(x: np.ndarray, target: float, limit: float) -> np.ndarray:
    """a * x clipped to +-limit, with a chosen so the RMS is exactly `target` (bisection: the clipped RMS grows
    with a). Clipping last keeps every sample inside the limit. The program's own method."""
    def rms_at(a: float) -> float:
        return float(np.sqrt(np.mean(np.clip(a * x, -limit, limit) ** 2)))
    lo = target / float(np.sqrt(np.mean(x * x)))
    hi = lo
    while rms_at(hi) < target:
        hi *= 1.01
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if rms_at(mid) < target:
            lo = mid
        else:
            hi = mid
    return np.clip(hi * x, -limit, limit)


def _noise(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [design 5.3, its review 5.2]: Gaussian noise defined by its RMS level and limited to four standard deviations,
    # periodic for response work [design 5.1, 10.2 X10]; shaped by clipping and band-limiting in turn (the program's
    # own way of meeting both)
    rate, bits = spec.rate, spec.bits
    dist = spec.p("dist", "gaussian4")
    if dist != "gaussian4":
        raise ValueError(f"noise: the distribution offered is 'gaussian4' (Gaussian limited to four standard "
                         f"deviations), not {dist!r}")
    periodic = _bool_param(spec, "periodic", True)
    lo_hz = _float_param(spec, "lo_hz", 0.0)
    hi_hz = _float_param(spec, "hi_hz", rate / 2.0)
    independent = _bool_param(spec, "independent", False)
    level = NOISE_DBFS if spec.level is None else float(spec.level)
    fs = _L.full_scale(bits)
    sigma = _dbfs_peak(level) / math.sqrt(2.0) * fs        # RMS in LSBs: dBFS against a full-scale sine [AES17 3.12.3]
    limit = NOISE_SIGMAS * sigma
    if limit > _max_code(bits):
        _refuse_over(spec, f"noise at {_W.db(level, 'dBFS')} RMS, limited to four standard deviations,", limit / fs)
    notes = []
    if periodic:
        period, record_s = _averaged_period(spec, "periodic noise")
        notes.append(f"Periodic over {period} frames, clear of the mains in a record of {_W.num(record_s, 's')} "
                     f"averaged in step.")
    else:
        rs = spec.p("record_s")
        record_s = _T.ACQUISITION_S_DEFAULT if rs is None else _float_param(spec, "record_s", None)
        period = int(math.ceil(record_s * rate))
        notes.append(f"Not periodic within {_W.num(record_s, 's')}: it repeats after {period} frames.")
    k = np.arange(period // 2 + 1)
    f = k * float(rate) / period
    band = (k >= 1) & (2 * k < period) & (f >= lo_hz) & (f <= hi_hz)
    nb = int(band.sum())
    if nb == 0:
        raise ValueError(f"noise: no bin of a {period}-frame period lies from {_hz(lo_hz)} to {_hz(hi_hz)}")
    per: Dict[int, np.ndarray] = {}
    for c in (_driven(spec) if independent else [0]):
        rng = _noise_stream(spec.seed, c)
        X = np.zeros(k.size, dtype=np.complex128)
        X[band] = rng.standard_normal(nb) + 1j * rng.standard_normal(nb)
        x = np.fft.irfft(X, period)
        for _ in range(NOISE_SHAPING_PASSES):
            s = float(np.sqrt(np.mean(x * x)))
            Y = np.fft.rfft(np.clip(x, -NOISE_SIGMAS * s, NOISE_SIGMAS * s))
            Y[~band] = 0.0
            x = np.fft.irfft(Y, period)
        per[c] = _clip_scale(x, sigma, limit)
    if not independent:
        per = {c: per[0] for c in _driven(spec)}
    dithered = spec.dither == "tpdf"
    notes.insert(0, f"Gaussian noise at {_W.db(level, 'dBFS')} RMS, limited to four standard deviations, from "
                    f"{_W.num(f[band][0], 'Hz', n=5)} to {_W.num(f[band][-1], 'Hz', n=5)}"
                    + ("; each channel its own." if independent and len(per) > 1 else "."))
    notes.append("Dithered (TPDF)." if dithered else "Undithered.")
    sig = _build(spec, period, None, dithered=dithered, lines=(), peak_formula=limit / fs, notes=notes,
                 what="the noise", per_channel=per)
    sent = sig.figures.rms_dbfs
    if sent is not None and math.isfinite(sent) and abs(sent - level) >= NOISE_CODES_SHOWN_DB:
        # the dither and the rounding add to a low noise's RMS: say what the codes carry beside the noise's own level
        sig.notes = (sig.notes[0] + f" The codes as sent, with {'dither and ' if dithered else ''}rounding, are at "
                     f"{_W.db(sent, 'dBFS')} RMS.",) + tuple(sig.notes[1:])
    return sig


def low_crest_phases(bins: Sequence[int], period: int) -> np.ndarray:
    """Phases for equal tones on `bins` of a `period`-frame loop that keep the crest low: Schroeder's phases
    (-pi i (i - 1) / count; M. R. Schroeder, "Synthesis of low-peak-factor signals and binary sequences with low
    autocorrelation", IEEE Trans. Inf. Theory, 1970), then MULTITONE_CREST_PASSES rounds of clipping
    the sum at MULTITONE_CREST_CLIP times its RMS and taking the phases back from the clipped sum, keeping the best seen
    (the clipping rounds are the program's own). Deterministic: no random start. [AES17 A.3.2] names optimised phases
    as a common property of a multitone."""
    ks = np.asarray(bins, dtype=np.int64)
    count = ks.size
    i = np.arange(count, dtype=np.float64)
    ph = -np.pi * i * (i - 1.0) / count
    rms = math.sqrt(count / 2.0)

    def synth(p: np.ndarray) -> np.ndarray:
        Xs = np.zeros(period // 2 + 1, dtype=np.complex128)
        Xs[ks] = np.exp(1j * p) * period / 2.0
        return np.fft.irfft(Xs, period)

    best, best_ph = math.inf, ph
    for _ in range(MULTITONE_CREST_PASSES):
        x = synth(ph)
        crest = float(np.abs(x).max())
        if crest < best:
            best, best_ph = crest, ph.copy()
        lim = MULTITONE_CREST_CLIP * rms
        ph = np.angle(np.fft.rfft(np.clip(x, -lim, lim))[ks])
    return np.mod(best_ph, 2.0 * np.pi)


def _coprime_bin(x: float, period: int, taken, lo: int = 1, hi: Optional[int] = None) -> Optional[int]:
    """The bin nearest x (in bins of the period) from lo to hi whose cycles share no factor with the period [design 5.1]
    and that is not taken; None when there is none."""
    hi = (period - 1) // 2 if hi is None else min(hi, (period - 1) // 2)
    base = int(round(x))
    d = 0
    while base - d >= lo or base + d <= hi:
        for c in ((base,) if d == 0 else sorted((base - d, base + d), key=lambda c: abs(c - x))):
            if lo <= c <= hi and c not in taken and math.gcd(c, period) == 1:
                return c
        d += 1
    return None


def _multitone_bins(spec: _M.SignalSpec, period: int, notes: List[str]) -> List[int]:
    """The common tones' bins, every one co-prime with the period ([design 5.1]: a tone's cycles share no factor with
    the loop, so its samples fall on many codes)."""
    rate = spec.rate
    top = min(MULTITONE_HI_HZ, MULTITONE_HI_FRACTION * rate)
    freqs = spec.p("freqs")
    if freqs is not None:
        if not isinstance(freqs, tuple) or not freqs:
            raise ValueError(f"multitone: freqs is a list of frequencies, not {freqs!r}")
        ks: List[int] = []
        nearest: List[int] = []
        for fr in freqs:
            fr = float(fr)
            kk = int(round(fr * period / rate))
            if not 1 <= kk or 2 * kk >= period:
                raise ValueError(f"multitone: {_hz(fr)} is not inside the band of a {period}-frame period")
            if kk in nearest:
                raise ValueError(f"multitone: two frequencies fall on one bin ({_hz(_G.bin_freq(rate, period, kk))})")
            nearest.append(kk)
            kc = _coprime_bin(fr * period / rate, period, ks)
            if kc is None:
                raise ValueError(f"multitone: no free bin near {_hz(fr)} shares no factor with a {period}-frame period")
            used = _G.bin_freq(rate, period, kc)
            if abs(used - fr) > 1e-9 * fr:
                notes.append(f"{_hz(fr)} moved to the bin at {_hz(used)}, whose cycles share no factor with the period.")
            ks.append(kc)
        return sorted(ks)
    count = _int_param(spec, "count", MULTITONE_COUNT, lo=1)
    lo_k = max(1, int(math.ceil(MULTITONE_LO_HZ * period / rate)))
    hi_k = int(math.floor(top * period / rate))
    cands = [k for k in range(lo_k, hi_k + 1) if math.gcd(k, period) == 1]     # [design 5.1]: co-prime bins only
    if len(cands) < count + 2:
        raise ValueError(f"multitone: a {period}-frame period has too few bins for {count} tones from "
                         f"{_hz(MULTITONE_LO_HZ)} to {_hz(top)}")
    ca = np.asarray(cands, dtype=np.float64)
    idx: List[int] = []
    for w in np.geomspace(lo_k, hi_k, count):
        i = int(np.argmin(np.abs(ca - w)))
        idx.append(max(i, (idx[-1] + 1) if idx else 0))
    if idx[-1] > len(cands) - 1:                            # crowded at the bottom: spread down from the top
        for j in range(len(idx) - 1, -1, -1):
            idx[j] = min(idx[j], len(cands) - 1 - (len(idx) - 1 - j))
    return [cands[i] for i in idx]


def _unique_bins(spec: _M.SignalSpec, period: int, common: List[int], notes: List[str]) -> Tuple[int, int]:
    """One bin for each channel, among none of the common tones [AES17 A.3.2, A.3.8]: given by `unique` (two
    frequencies, left then right) or the log midpoints of the two gaps nearest 1 kHz with room (the program's own
    placing; A.3.8 places such tones in close pairs, mostly high in the band)."""
    rate = spec.rate
    u = spec.p("unique")
    if u is not None:
        if not isinstance(u, tuple) or len(u) != 2:
            raise ValueError("multitone: unique is two frequencies, the left channel's then the right's")
        ks = []
        for fr in u:
            kk = int(round(float(fr) * period / rate))
            if kk in common or not 1 <= kk or 2 * kk >= period:
                raise ValueError(f"multitone: {_hz(float(fr))} is not a free bin of the period")
            kc = _coprime_bin(float(fr) * period / rate, period, set(common) | set(ks))
            if kc is None:
                raise ValueError(f"multitone: no free bin near {_hz(float(fr))} shares no factor with the period")
            used = _G.bin_freq(rate, period, kc)
            if abs(used - float(fr)) > 1e-9 * float(fr):
                notes.append(f"{_hz(float(fr))} moved to the bin at {_hz(used)}, whose cycles share no factor with the "
                             f"period.")
            ks.append(kc)
        if ks[0] == ks[1]:
            raise ValueError("multitone: the two channels' own tones must differ")
        return ks[0], ks[1]
    ref = TONE_HZ * period / rate
    gaps = []
    for a, b in zip(common, common[1:]):
        m = _coprime_bin(math.sqrt(a * b), period, (), lo=a + 1, hi=b - 1)      # a co-prime bin inside the gap
        if m is not None:
            gaps.append((abs(math.log(math.sqrt(a * b) / ref)), a, m))
    gaps.sort()
    if len(gaps) < 2:
        raise ValueError("multitone: no room between the tones for a tone unique to each channel")
    chosen = sorted(gaps[:2], key=lambda g: g[1])
    return chosen[0][2], chosen[1][2]


def _multitone(spec: _M.SignalSpec) -> _M.PcmSignal:
    # [AES17 A.3; design 5.3, 10.2 X17]: equal tones on co-prime bins of one period, common to both channels, with a
    # tone unique to each channel; its peak set as the level of a sine with the same peak [design 9.1]
    rate, bits = spec.rate, spec.bits
    fs = _L.full_scale(bits)
    period, record_s = _averaged_period(spec, "the multitone")
    notes: List[str] = []
    common = _multitone_bins(spec, period, notes)
    uL, uR = _unique_bins(spec, period, common, notes)
    level = MULTITONE_DBFS if spec.level is None else float(spec.level)
    peak = _dbfs_peak(level)
    n = np.arange(period, dtype=np.float64)
    chans = {0: sorted(common + [uL]), 1: sorted(common + [uR])}
    unit: Dict[int, np.ndarray] = {}
    phases: Dict[int, np.ndarray] = {}
    for c, ks in chans.items():
        ph = low_crest_phases(ks, period)
        X = np.zeros(period // 2 + 1, dtype=np.complex128)
        X[np.array(ks)] = np.exp(1j * ph) * period / 2.0       # unit peak each, cosine phase ph at frame 0
        unit[c] = np.fft.irfft(X, period)
        phases[c] = ph
    driven = _driven(spec)
    unit_peak = max(_L.true_peak(unit[c]) for c in driven)
    a = peak / unit_peak                                      # each tone's peak, fraction of full scale
    per = {c: unit[c] * a * fs for c in driven}

    def lines(ch: str) -> List[_M.Line]:
        c = "LR".index(ch)
        return [_tone_line(rate, period, kk, a, float(p), ch) for kk, p in zip(chans[c], phases[c])]

    dithered = spec.dither == "tpdf"
    names = {0: "left", 1: "right"}
    own = "; ".join(f"the {names[c]} channel's own tone {_hz(_G.bin_freq(rate, period, (uL, uR)[c]))}" for c in driven)
    notes.insert(0, f"{len(common)} tones on both channels from {_hz(_G.bin_freq(rate, period, common[0]))} to "
                    f"{_hz(_G.bin_freq(rate, period, common[-1]))}, each {_W.db(20 * math.log10(a), 'dB FS peak')}; "
                    f"{own}. Peak {_W.db(level, 'dBFS')} as the level of a sine with the same peak.")
    notes.append(f"Period {period} frames, clear of the mains in a record of {_W.num(record_s, 's')} averaged in step; "
                 f"phases chosen to keep the crest low.")
    notes.append("Dithered (TPDF)." if dithered else "Undithered.")
    return _build(spec, period, None, dithered=dithered, lines=_lines_both(spec, lines), peak_formula=peak,
                  notes=notes, what="the multitone", per_channel=per)


# ---------------------------------------------------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------------------------------------------------

_MAKERS: Dict[str, Callable[[_M.SignalSpec], _M.PcmSignal]] = {
    "jtest": _jtest, "jtest-control": _jtest, "toggle": _toggle, "sublsb": _sublsb, "lowbits": _lowbits,
    "lowlevel-undithered": _lowlevel, "staircase": _staircase, "offset-tone": _offset_tone,
    "slow-sweep": _slow_sweep, "peaks-between": _peaks_between, "headroom-square": _headroom_square,
    "headroom-mls": _headroom_mls, "impulse": _impulse, "square": _square, "noise": _noise, "multitone": _multitone,
}


def make(spec: _M.SignalSpec) -> _M.PcmSignal:
    """The PcmSignal of a spec whose kind is one of KINDS [design 5.3]. ValueError for a bad spec; SignalRefused
    ("over_full_scale") for a signal whose peak would pass full scale, except the kinds defined to (DEFINED_OVER);
    SignalRefused ("unknown_kind") for a kind this module doesn't make."""
    if not isinstance(spec, _M.SignalSpec):
        raise ValueError("make needs a SignalSpec")
    if spec.fmt != "pcm":
        raise ValueError(f"{spec.kind}: the exact signals are PCM, not {spec.fmt!r}")
    maker = _MAKERS.get(spec.kind)
    if maker is None:
        raise SignalRefused("unknown_kind", f"There is no signal of the kind {spec.kind!r} here.", kind=spec.kind)
    return maker(spec)
