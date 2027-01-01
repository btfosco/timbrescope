"""The eight checks on every DSD modulator profile, and the cross-checks of a stream's figures [design 5.5 "Checks on
every profile", "Cross-checks", "Whole-stream stability"; design T28].

Every check ends in one of the words of dac.model.WORDS: "confirmed", "cannot tell" or "failed" (never "passed"), with
its figures. ``run_all(profile, quick)`` runs them all; ``quick=True`` is the short form the tests use, ``quick=False``
the full form the profiles' own record was made with (PROFILE_CHECKS below, remade by the scripts in
scripts/dac_profiles/). What each check looks for comes from the publications cited with it (the design's companion
rationale, R1, gathers them); how each is tested and judged is the program's own.

1. No repeating output: from the zero state, a second or more each of silence, DCs of 0.5, 0.6 and 0.7 of full
   modulation (all three on every profile; one above the profile's highest level as a peak, Profile.highest_amp, is run
   and said so, and what it shows there gives "cannot tell", not "failed") and small rational DCs. A limit cycle's mean
   equals its DC input [Reefman et al. 2003, eq. 8], and its comb reaches the audio band only when its period passes 128
   bits at DSD64 [Reiss & Sandler 2004, p.6]. Repetition is looked for on the bits (dac.dsd.patterns.repetition, then
   every period that repeats) for P to four times 128 bits times the DSD multiple, and the quantiser input's histogram
   for an empty gap round zero [Vanderkooy & Lipshitz I §9, p.10] (patterns.empty_gap on the reference loop's q, from
   one period after a found cycle's start). A run in which an early integrator clipped is unstable and counted with
   them.
2. The idle tone where it should be: DCs that put its lines on bins; the whole spectrum is searched, and every line
   found must be at a predicted frequency (all the multiples of (1 + the input) x half the rate, folded), the line
   near half the rate among them [Vanderkooy & Lipshitz I §6, p.5; Reefman & Janssen 2002, p.3; Table 2, p.6]; each
   size recorded, since no theory predicts their sizes [Reiss 2008, p.58].
3. A level sweep: a bin-centred sine from -63 to 0 dB SA-CD at several starting phases, in records of 64 of its
   periods (two copies of a 32-period repeat): harmonics fall with level and no line stands anywhere in the band
   but the harmonics and the bin either side of each, where no such repeat puts a line (a pattern of any length,
   not only a power of two, puts lines at fractions of the tone's frequency, between the record's bins as often as
   on them). An undithered loop can lock a sine into a pattern up
   to 16 signal periods long [Vanderkooy & Lipshitz III §3, p.6].
4. Noise against level, from silence to the highest level, and the in-band spectra at 0 and -100 dB SA-CD laid over
   each other (a 1-bit loop's noise moves with the signal [Lipshitz & Vanderkooy 2001, p.7, Figs. 13-14]); the noise
   at 0 dB SA-CD is held to the profile's stated signal to noise.
5. The error as a waveform after decimation: its peak-to-peak over RMS against noise's, and its autocorrelation over a
   few thousand lags (whitened first, so the shaped floor's own correlation does not read as a pattern); an
   autocorrelation shows the periodicity of idle noise that a spectrum hides [Norsworthy & Rich 1993, §III, eq. 4,
   Figs. 9 and 11], and is used so on a modulator's output there [§X, Figs. 45, 52].
6. The quantiser's input against a finely swept DC: a pattern shows as a band, an empty gap round zero in a slice
   or a slice held on a few values (after Angus's diagrams of a modulator's quantiser input against its DC input, AES
   paper 5692, 2002, pp.12-13, Figs. 40-50).
7. The counts over a long run at the highest level, as long at every rate as the profiles were measured over
   (10 s): clips, overloads, the largest state, and the watch (four times the largest state seen at the highest
   level, or any steady growth) [design 5.5 "Whole-stream stability", 15.2].
8. The noise transfer function's acceptance (dac.dsd.ntf.accept_loop) [Gerzon & Craven 1989, Theorem 1, p.6] and
   its zero at DC [design 5.5].

Cross-checks: the in-band noise against a model from the loop filter after Harpe, Reefman and Janssen (AES paper
5845, 2003, §3.1, eqs. 7-16), its quantiser's effective gain (which carries the level) and density read from the
stream's spectrum beside the band, the source's eq. 16 with the level and the power near half the rate given beside
it; the signal to noise against the linear model's pure differencing shaper of the loop's order and band [Reiss
2008, eq. 20, 24, 26], a reference that a loop with its zeros spread over the band may pass (a figure above it is
reported, not failed); the stream's mean equal to the DC asked [Reiss 2008, eq. 31, 32].

A published referee (dac.dsd.referees) is checked through ``referee(loop, rate)``, a Profile with no measured
figures: the checks that need one (the watch, the stated signal to noise) say "cannot tell" for that part.

Numbers here that are not in the design are the program's own, each named once with "assumption" (a judgement the
bench may set) or "the program's own" (a record length or seed) beside it; the scripts that remake PROFILE_CHECKS and
PROFILE_FINDINGS are in scripts/dac_profiles/ (see its README).
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import levels as _L
from dac import spectra as _S
from dac import text as _X
from dac import thresholds as _T
from dac.dsd import figures as _F
from dac.dsd import ntf as _N
from dac.dsd import patterns as _PT
from dac.dsd import pieces as _PC
from dac.dsd import profiles as _P
from dac.dsd import reference as _R
from dac.dsd.modulate import modulate
from dac.dsd.reference import ChainLoop, Dither, ErrorFeedbackLoop
from dac.model import WORDS, PathCheck, Series

# --- Constants (each once, with its design section; "assumption" where the design gives no figure) --------------------

KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "cross")
NAMES = {"1": "no repeating output", "2": "the idle tone where it should be", "3": "a level sweep",
         "4": "noise against level", "5": "the error as a waveform", "6": "the quantiser's input against a swept DC",
         "7": "the counts over a long run", "8": "the noise transfer function's acceptance",
         "cross": "the stream's cross-checks"}
SEVERITY = {"confirmed": 0, "not shown": 1, "cannot tell": 2, "failed": 3}

FALSE_ALARM = 1e-3           # assumption: the chance that noise alone reads as a line anywhere in one check's tests
                             # (check 5's limit is worked out from it too, but noise goes over that one more often:
                             # CHECK5_NOISE_OVER)
LINE_MIN_DB = 1.0            # assumption: however many averages, a line stands at least this far over the floor
FLOOR_BINS = 32              # bins either side a local floor is the median of (as dac.dsd.figures' FLOOR_BINS)
FLOOR_DOUBT_SD = 3.0         # a line's threshold allows for this many of the floor's own standard deviations
                             # (assumption)
BAND_HZ = (20.0, _T.UPPER_BAND_EDGE_HZ)   # [design 5.5]: the audio band of the in-band figures
TONE_PERIOD_DSD64 = 2048     # checks 3-5: the bin-centred tone's period at the DSD64 rates (1378.125 Hz, 1500 Hz);
                             # the same frequency at higher rates (the period times the DSD multiple)
FADE_PERIODS = 16            # a tone is faded in over this many periods (11.6 ms at DSD64, within DSD_FADE_S) ...
SETTLE_PERIODS = 32          # ... of the periods run from the zero state before a record is read

# Check 1 [design 5.5, check 1]
CHECK1_DC_FIXED = (0.5, 0.6, 0.7)    # [design 5.5, check 1], fractions of full modulation; run on every profile,
                                     # those above highest_amp said so
# assumption: [design 5.5]'s "small rational DC values" named none; dyadic ones (short cycles allowed) and one that
# is not
CHECK1_DC_SMALL = (1.0 / 1024, -1.0 / 256, 1.0 / 64, 1.0 / 16, 1.0 / 6)
CHECK1_SECONDS = 1.0                 # [design 5.5, check 1]: a second or more each
REPEAT_PERIOD_PER_MULTIPLE = 512     # [design 5.5, check 1]: P to beyond 128 bits times the DSD multiple (a comb
                                     # reaches the audio band beyond 128 bits [Reiss & Sandler 2004, p.6]): four
                                     # times it, combs down to rate / 512 (5.5 kHz at DSD64), the referee's 328-bit
                                     # cycle [Lipshitz & Vanderkooy 2001, p.4] inside
GAP_MAX_SAMPLES = 1 << 21            # the reference loop's q (plain Python) is read over at most this many samples
GAP_MIN_SAMPLES = 1024               # fewer quantiser inputs than this after a cycle's first period: read from
                                     # the cycle's start
STRETCHES_NAMED = 4                  # a period with this many repeating stretches or fewer has each one's place and
                                     # length in the text; more are summed up there, every one kept in the figures
                                     # (the program's own choice)

# Check 2 [design 5.5, check 2]
CHECK2_DC = (0.25, 0.5, -0.125, 1.0 / 1024)   # assumption: dyadic DCs, so every predicted line falls on a bin of a
                                     # power-of-two block; the last puts lines in the audio band (1.38 kHz at DSD64)
IDLE_HARMONICS = 8                   # multiples of (1 + the input) x half the rate looked at [Vanderkooy & Lipshitz
                                     # I §6, p.5] (assumption: how many)
IDLE_HALF_MULTIPLES = 8              # multiples of (the input) x half the rate looked at: half the spacing
                                     # Vanderkooy and Lipshitz found, which is Norsworthy's (I §6, p.5) (assumption:
                                     # how many)
IDLE_BIN_HZ = 200.0                  # Hann blocks of the power of two giving bins this fine (as figures' ABOVE_BIN_HZ)
IDLE_ON_BIN_TOL = 1                  # [design 5.5, check 2; T28]: a line seen is within this many bins of its
                                     # prediction
CHECK2_SECONDS = 1.0                 # the program's own (check 1's second)

# Check 3 [design 5.5, check 3]
CHECK3_LEVELS_DB = tuple(float(v) for v in range(-63, 1))   # [design 5.5, check 3]: fine steps from -63 to 0 dB
                                                            # SA-CD, here 1 dB
CHECK3_PHASES_DEG = (0.0, 45.0, 90.0, 135.0)                # [design 5.5, check 3]: several starting phases
CHECK3_REPEAT = 32                   # [design 5.5, check 3]: records long enough to show a 32-period repeat (twice the
                                     # longest pattern of [Vanderkooy & Lipshitz III §3, p.6])
CHECK3_PERIODS = 2 * CHECK3_REPEAT   # two copies of such a repeat in every record (the program's own)
CHECK3_FIGURES_TO = 4                # up to this multiple (DSD256) check 3 reads with the decimator every figure uses
CHECK3_REJECT_DB = 200.0             # above it, with one that puts what folds into the band this far down: a loop's noise
                                     # at its zeros falls as the rate rises, until what the figures' decimator folds in
                                     # stands over it there, in lumps that look like lines
FRACTION_NAME_BINS = 0.25           # a line is named as a fraction of the tone's frequency within this many bins
                                     # (assumption)
HARMONIC_RISE_DB = 3.0               # assumption: a harmonic seen this far over its level at a higher level "rises"

# Check 4 [design 5.5, check 4]
# the program's own steps over [design 5.5, check 4]'s range, silence to the highest level (both also run)
CHECK4_LEVELS_DB = (-140.0, -120.0, -100.0, -80.0, -60.0, -40.0, -20.0, -10.0, -6.0, -3.0, 0.0)  # and the highest
CHECK4_PERIODS = 1024               # the program's own
SNR_AGREE_DB = 1.0                   # assumption: the noise at 0 dB SA-CD against the profile's stated snr_db
SPECTRUM_BANDS_PER_OCTAVE = 6        # the laid-over spectra are drawn in sixth-octave bands (the program's own)

# Check 5 [design 5.5, check 5]
CHECK5_LEVELS_DB = (None, -60.0, 0.0)   # silence, a low tone and 0 dB SA-CD (the program's own)
CHECK5_SAMPLES = 1 << 16             # decimated samples of each error record (the program's own)
CHECK5_LAGS = 4096                   # [design 5.5, check 5]: a few thousand lags
CHECK5_NOISE_OVER = 0.007            # how often white noise itself goes over check 5's limit, a record: 282 of 40,000
                                     # records at the 44.1 kHz family's band and 149 of 20,000 at the 48 kHz family's
                                     # (31 December 2026), not once in 1/FALSE_ALARM as the limit was worked out for.
                                     # The whitening, a running mean over the spectrum, leaves noise its largest
                                     # values at lags of about 1000 to 2000
UNIFORM_PP_OVER_RMS_DB = 20.0 * math.log10(2.0 * math.sqrt(3.0))   # [design 5.5, check 5]: 10.8 dB for uniform noise
                                                                  # (peak-to-peak 2a over RMS a / sqrt(3))
PP_TOL_DB = 3.0                      # assumption: the error's peak-to-peak over RMS within this of Gaussian noise's
GAUSS_SEED = 5                       # the Gaussian noise the error is compared with (fixed, so the check repeats;
                                     # the program's own)
WHITEN_BINS = 129                    # the error's spectrum is divided by its running mean over this many bins
                                     # (assumption)
ACF_FROM_LAG = 8                     # lags read from here on (the whitened band's own lobe is narrower) (assumption)

# Check 6 [design 5.5, check 6]: the slices are the program's own
CHECK6_SLICES = 256
CHECK6_SLICE_SAMPLES = 4096          # up to DSD256; above it both follow the rate from there (check6_samples), so
                                     # that a slice, and the settling in it, lasts as long as at DSD256
CHECK6_LEAD_SAMPLES = 4096           # the DC is brought from zero to the sweep's start over this many samples
CHECK6_SETTLE_SHARE = 0.25           # the DC is swept in fine steps, each held for a slice (a pattern needs a held
                                     # input to form; a continuous ramp smeared an undithered first-order loop's bands
                                     # away), and the first quarter of each slice, the step's settling, is not read

# Check 7 [design 5.5, check 7, "Whole-stream stability", 15.2]
CHECK7_SECONDS = 10.0                # a long run, as the profiles' highest levels were measured (profiles.RUN_S;
                                     # the program's own)
LONG_RUN_MAX_SAMPLES = 1 << 27       # the most samples of input held at once, made in place, 8 bytes each: 1 GB holds
                                     # 10.9 s of DSD256. A longer run goes through the loop in pieces
                                     # (dac.dsd.pieces), the state carried on and one trace over the whole
CHECK7_TONE_HZ = 1000.0              # the sine the profiles' highest levels and max_state were measured with
GROWTH_SEGMENTS = 8                  # [design 15.2] "any steady growth": the state's largest value in each of 8
                                     # segments ...
GROWTH_FACTOR = 2.0                  # ... rising at every segment and by this factor overall (assumption)
GROWTH_SKIP_SHARE = 1.0 / 8          # the start-up (fade-in from the zero state) is not read for growth (assumption)

# Cross-checks [design 5.5 "Cross-checks"]
CROSS_LEVELS_DB = (-60.0, 0.0)       # and the highest level
CROSS_PERIODS = 256                  # the program's own
NOISE_MODEL_TOL_DB = 1.0            # assumption: the model's in-band noise against the stream's. The source's 0.1 dB
                                     # (Harpe, Reefman and Janssen, AES paper 5845, §3.2: 111.8 dB modelled, 111.9
                                     # simulated) is for one trellis loop at one level; a plain 1-bit loop's gain
                                     # moves with the signal over each cycle, which one k does not hold
NOISE_FIT_TOL_DB = 0.6               # assumption: the stream's noise shaped as the declared loop's at one gain, RMS in
                                     # dB over the fit's sub-bands (a loop bent from the declared one fits worse)
NOISE_FIT_HZ = (25000.0, 200000.0)   # the model's gain and density are read here: out of the band, beside it
                                     # (assumption)
NOISE_FIT_BANDS = 24                 # log-spaced sub-bands, each read as its median (assumption)
GAIN_RANGE = (0.1, 100.0)            # the quantiser's effective gain is looked for in here; a fit at an end fails
                                     # (assumption)
HALF_RATE_SHARE = 0.02               # the source's residual power P_r (AES 5845, eq. 11): within this share of half
                                     # the rate (as figures') (assumption)
MEAN_TOL = 1e-4                      # [design 5.5; Reiss 2008, eq. 32]: the stream's mean equals the DC asked within
                                     # this (assumption: the tolerance)
CROSS_MEAN_SECONDS = 1.0             # the program's own

# The quick forms (tests). Noise is read over 256 periods even here: the loops' noise is still settling after the
# fade (the quiet DSD64 loop at 3.072 MHz read 1.0 dB high over 64 periods, 0.2 dB over 128, 0.0 over 256).
QUICK = {"samples1": 1 << 15, "samples2": 1 << 18, "levels3": (-63.0, -42.0, -21.0, 0.0), "phases3": (0.0, 90.0),
         "levels4": (-100.0, 0.0), "periods4": 256, "samples5": 1 << 14, "lags5": 2048, "slices6": 16,
         "slice6": 2048, "samples7": 1 << 18, "periods_x": 256, "mean_x": 1 << 20}


# --- What is checked --------------------------------------------------------------------------------------------------

@dataclass
class Outcome:
    """One check's word, in plain words, with its figures (JSON-able) and any traces for a graph."""
    key: str
    name: str
    word: str
    detail: str
    figures: Dict[str, Any] = field(default_factory=dict)
    series: List[Series] = field(default_factory=list)

    def __post_init__(self):
        if self.word not in WORDS:
            raise ValueError(f"a check ends in one of {WORDS}, not {self.word!r}")

    def check(self) -> PathCheck:
        """As a PathCheck (dac.model), for a Result's checks."""
        return PathCheck(f"DSD profile check {self.key}: {self.name}", self.word, self.detail, dict(self.figures))

    def to_json(self) -> Dict[str, Any]:
        return {"key": self.key, "name": self.name, "word": self.word, "detail": self.detail,
                "figures": _plain(self.figures), "series": [s.to_json() for s in self.series]}


def _plain(v):
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    return v


def worst(words: Sequence[str]) -> str:
    """The worst of several words: failed, then cannot tell, then not shown, then confirmed (the program's own
    order)."""
    ws = list(words)
    if not ws:
        return "cannot tell"
    return max(ws, key=lambda w: SEVERITY[w])


def referee(loop, rate: int = 2822400, *, name: str = "referee", dither: Dither = Dither(),
            highest_db_sacd: float = 0.0) -> _P.Profile:
    """A published referee (or any loop) as a Profile with no measured figures [design 5.5 "Published designs as
    referees"]: no watch base, no stated signal to noise, no early states. Its DC inputs are bounded by
    highest_db_sacd as every profile's are."""
    if not isinstance(loop, (ChainLoop, ErrorFeedbackLoop)):
        raise ValueError(f"a loop of dac.dsd.reference, not {type(loop).__name__}")
    return _P.Profile(name=name, rate=int(rate), loop=loop, dither=dither, highest_db_sacd=float(highest_db_sacd),
                      snr_db=float("nan"), about=f"The loop {name}, checked as a referee.", early=0, max_state=0.0)


def _profile(profile) -> _P.Profile:
    if isinstance(profile, _P.Profile):
        return profile
    if isinstance(profile, (tuple, list)) and len(profile) == 2:
        return _P.profile(profile[0], int(profile[1]))
    raise ValueError(f"a DSD profile (dac.dsd.profiles.Profile or (name, rate)), not {profile!r}")


def order(loop) -> int:
    """The loop's order: its noise transfer function's poles."""
    if isinstance(loop, ChainLoop):
        return loop.order
    return int(len(_N.ntf_zpk(loop)[1]))


def multiple(rate: int) -> int:
    """The DSD multiple: 1 at 2.8224 and 3.072 MHz, 2 at twice those, 4 at four times."""
    rate = int(rate)
    for fam in (44100, 48000):
        if rate % (64 * fam) == 0:
            m = rate // (64 * fam)
            if m >= 1 and m & (m - 1) == 0:
                return m
    raise ValueError(f"{rate} Hz is not a DSD rate of the 44.1 or 48 kHz family")


def _half(p: _P.Profile) -> float:
    """Full modulation in the loop's own units (its outputs are +-step/2)."""
    return float(p.loop.step) * 0.5


def _dither(p: _P.Profile, i: int) -> Dither:
    """The profile's dither, its seed moved on by i, so every run of a check is its own."""
    return Dither(p.dither.pp, int(p.dither.seed) + int(i))


def _tone_period(p: _P.Profile) -> int:
    return TONE_PERIOD_DSD64 * multiple(p.rate)


def _tone(p: _P.Profile, level_db: Optional[float], periods: int, phase_deg: float = 0.0) -> np.ndarray:
    """The bin-centred tone (or silence for None) for SETTLE_PERIODS + periods of its period, in loop units, faded in
    over FADE_PERIODS as every stream is [design 5.5 "Start and stop"]: a loop with a zero at DC keeps the offset an
    abrupt start leaves in its state [Vanderkooy & Lipshitz IV §1], and at low levels that offset puts lines on the
    tone's harmonics that no stream has."""
    per = _tone_period(p)
    n = (SETTLE_PERIODS + int(periods)) * per
    if level_db is None:
        return np.zeros(n)
    amp = _L.amp_of_sacd(float(level_db)) * _half(p)
    x = amp * np.sin(2.0 * np.pi * np.arange(n) / per + math.radians(phase_deg))
    nf = FADE_PERIODS * per
    x[:nf] *= 0.5 - 0.5 * np.cos(np.pi * (np.arange(nf) + 0.5) / nf)      # as dac.dsd.render's fade
    return x


def _check3_reject_db(rate: int) -> float:
    """How far down the readings of checks 3 and 5 put what folds into the band: the figures' own rejection up to
    DSD256, and CHECK3_REJECT_DB above it."""
    return CHECK3_REJECT_DB if multiple(rate) > CHECK3_FIGURES_TO else _F.REJECT_DB


def _decimated_record(bits: np.ndarray, p: _P.Profile, periods: int,
                      reject_db: float = _F.REJECT_DB) -> Tuple[np.ndarray, float]:
    """The last `periods` whole periods of the tone after decimating to the audio band (the record's ends dropped)."""
    rate = int(p.rate)
    fo = _F.out_rate_for(rate, BAND_HZ[1])
    m = rate // fo
    per = _tone_period(p)
    if per % m:
        raise ValueError("the tone's period is not a whole number of decimated samples")
    u = per // m
    y = _F.decimate(bits, rate, fo, reject_db=reject_db)
    e = _F.edge_samples(rate, fo, reject_db=reject_db)
    need = int(periods) * u
    stop = len(y) - e
    if stop - need < e:
        raise ValueError("the run is too short for its record")
    return y[stop - need:stop], float(fo)


def _norm_isf(p: float) -> float:
    """The standard normal's upper quantile: z with P(Z > z) = p (bisection on erfc; standard numerics)."""
    if not 0.0 < p < 1.0:
        raise ValueError("a probability between 0 and 1")
    lo, hi = -40.0, 40.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if 0.5 * math.erfc(mid / math.sqrt(2.0)) > p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def seen_ratio(averages: float, tests: int, false_alarm: float = FALSE_ALARM,
               neighbours: int = 2 * FLOOR_BINS) -> float:
    """How far over the floor's mean (as a power ratio) a bin must stand to be a line: noise alone reaches it in any
    of `tests` bins with probability `false_alarm`. One spectrum's bin is exponential (the ratio ln(tests / p)); an
    average of K is a gamma of shape K, its quantile by Wilson and Hilferty's cube-root approximation (1931; no local
    copy). The floor itself is a median of `neighbours` bins, whose own scatter (about 1 / sqrt(neighbours K) of it)
    would let noise through more often than asked: the ratio is raised by three of those. Never under LINE_MIN_DB.
    The test as a whole is the program's own."""
    p = float(false_alarm) / max(1, int(tests))
    k = float(averages)
    if k <= 1.0:
        r = -math.log(p)
    else:
        z = _norm_isf(p)
        r = (1.0 - 1.0 / (9.0 * k) + z * math.sqrt(1.0 / (9.0 * k))) ** 3
        r = max(r, 1.0)
    r *= 1.0 + FLOOR_DOUBT_SD / math.sqrt(max(1, int(neighbours)) * max(1.0, k))
    return max(r, 10.0 ** (LINE_MIN_DB / 10.0))


def _median_share(averages: float) -> float:
    k = float(averages)
    if k <= 1.0:
        return math.log(2.0)
    return max(math.log(2.0), (1.0 - 1.0 / (9.0 * k)) ** 3)


def _floors(pwr: np.ndarray, masked: np.ndarray, guard: int, averages: float) -> np.ndarray:
    """Each bin's local floor (mean per bin): the median of FLOOR_BINS bins either side beyond `guard`, the masked
    bins (lines) left out, over the median's share of the mean."""
    a = np.where(masked, np.nan, np.asarray(pwr, dtype=float))
    n = len(a)
    pad = FLOOR_BINS + guard
    ap = np.concatenate([np.full(pad, np.nan), a, np.full(pad, np.nan)])
    win = np.lib.stride_tricks.sliding_window_view(ap, 2 * pad + 1)
    sides = np.concatenate([win[:, :FLOOR_BINS], win[:, -FLOOR_BINS:]], axis=1)
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nanmedian(sides, axis=1)
    return med[:n] / _median_share(averages)


def _db(x: Optional[float]) -> Optional[float]:
    if x is None or not (x > 0) or not math.isfinite(x):
        return None
    return 10.0 * math.log10(x)


def _r(v, n=3):
    """A figure rounded for the record (None stays None)."""
    if v is None:
        return None
    f = float(v)
    if not math.isfinite(f):
        return None
    return round(f, n)


def _hz(f: float) -> str:
    return _X.num(f, "Hz") if abs(f) < 1000 else _X.num(f / 1000.0, "kHz")


# --- Check 1: no repeating output ------------------------------------------------------------------------------------

def dc_values(p: _P.Profile) -> List[float]:
    """Check 1's DC inputs (fractions of full modulation): silence, all three fixed ones of [design 5.5, check 1]
    (whatever the profile's highest level; check 1 says which lie above it), the small ones."""
    p = _profile(p)
    top = p.highest_amp
    vals = [0.0] + list(CHECK1_DC_FIXED) + [v for v in CHECK1_DC_SMALL if abs(v) <= top]
    return vals


def _all_periods(bits: np.ndarray, max_p: int) -> List[Dict[str, int]]:
    """Every period P (to max_p) with a stretch that counts as a repetition by patterns.repetition's rule (its
    REPEAT_MIN_LENGTH and REPEAT_MIN_COPIES): {"period", "start", "length", "recurrences", "spacing"} for the longest
    stretch at each, the median spacing of their starts, and "stretches", every one's {"start", "length"} in the order
    of the stream. Run only once repetition() has found one, so a stream that repeats is reported in full ([design 5.5, check
    1]: each with its length, its place and the spacing of its recurrences)."""
    b = np.asarray(bits).astype(np.uint8, copy=False)
    kept: List[Dict[str, int]] = []
    # the bits each kept period's stretches cover: a cycle of P also matches itself at 2P, 3P, ... over the same
    # bits, so a stretch at a multiple counts only for the bits a kept divisor's stretches leave unexplained (a
    # separate cycle at the multiple, elsewhere in the stream, is kept with its own place) (the program's own rule)
    covered: Dict[int, np.ndarray] = {}         # eight bits to a byte
    runs = _PT.ShiftRuns(b)
    for per in range(1, min(int(max_p), b.size - 1) + 1):
        need = max(_PT.REPEAT_MIN_LENGTH, (_PT.REPEAT_MIN_COPIES - 1) * per)
        if b.size - per < need:
            break
        starts, lengths = runs.at(per, need)
        if not starts.size:
            continue
        divs = [covered[k] for k in covered if per % k == 0]
        if divs:
            seen = np.unpackbits(np.bitwise_or.reduce(divs), count=b.size).astype(bool)
            left = np.array([int(np.count_nonzero(~seen[s:s + n])) for s, n in zip(starts, lengths)])
            mine = left >= need
            if not np.any(mine):
                continue
            starts, lengths = starts[mine], lengths[mine]
        i = int(np.argmax(lengths))
        spacing = int(np.median(np.diff(starts))) if starts.size > 1 else 0
        kept.append({"period": per, "start": int(starts[i]), "length": int(lengths[i]),
                     "recurrences": int(starts.size), "spacing": spacing,
                     "stretches": [{"start": int(s), "length": int(n)} for s, n in zip(starts, lengths)]})
        cov = np.zeros(b.size, dtype=bool)
        for s, n in zip(starts, lengths):
            cov[s:s + n + per] = True
        covered[per] = np.packbits(cov)
    return kept


def check1_no_repetition(profile, quick: bool = False, *, dcs: Optional[Sequence[float]] = None,
                         samples: Optional[int] = None) -> Outcome:
    """[design 5.5, check 1]. For each DC (silence first): the bits from the zero state, a repetition looked for on
    them; the reference loop's quantiser input over (up to GAP_MAX_SAMPLES of) the same run, the gap round zero
    judged from one period after a found cycle's start [Vanderkooy & Lipshitz I §9, p.10], and its bits held to the
    compiled ones [design T28]. A cycle's comb is at rate / period [Reiss & Sandler 2004, p.6]; a cycle that slips
    and recurs makes a line at rate / spacing (as Perez Gonzalez and Reiss, AES paper 7108, 2007, §3.2, found)."""
    p = _profile(profile)
    n = int(samples) if samples else (QUICK["samples1"] if quick else int(round(CHECK1_SECONDS * p.rate)))
    vals = list(dc_values(p) if dcs is None else dcs)
    top = p.highest_amp
    for v in vals:
        if not -1.0 < float(v) < 1.0:
            raise ValueError(f"a DC input is a fraction of full modulation inside (-1, 1), not {v}")
    max_p = REPEAT_PERIOD_PER_MULTIPLE * multiple(p.rate)
    rows = []
    bad = []
    above = []
    for i, dc in enumerate(vals):
        x = np.full(n, float(dc) * _half(p))
        dith = _dither(p, i)
        r = modulate(x, p.loop, dith)
        rep = _PT.repetition(r.bits, max_p)
        periods = _all_periods(r.bits, max_p) if rep is not None else []
        early = [int(v) for v in r.clips[:p.early]]
        void = bool(any(v > 0 for v in early))
        q_from = 0
        if rep is not None:
            q_from = rep["start"] + rep["period"]
        m = min(n, q_from + GAP_MAX_SAMPLES)
        if rep is not None and m - q_from < GAP_MIN_SAMPLES:
            q_from = rep["start"]
        rr = _R.run(x[:m], p.loop, dith, keep_q=True)
        same = bool(np.array_equal(rr.bits, r.bits[:m]))
        gap = _PT.empty_gap(rr.q[q_from:m])
        mean = float(2.0 * np.mean(r.bits) - 1.0)
        over = bool(abs(float(dc)) > top + 1e-12)
        row = {"dc": float(dc), "samples": n, "repetition": rep, "periods": periods, "gap": _r(gap["gap"], 9),
               "gapExpected": _r(gap["expected"]), "gapEmpty": bool(gap["empty"]), "gapFrom": int(q_from),
               "gapSamples": int(m - q_from), "referenceSameBits": same, "meanDc": mean,
               "aboveHighest": over, "void": void, "earlyClips": int(sum(early))}
        for pr_ in [rep] + periods if rep is not None else []:
            pr_["combHz"] = float(p.rate) / pr_["period"]
            pr_["recurrenceHz"] = float(p.rate) / pr_["spacing"] if pr_["spacing"] else None
        if rep is not None:
            row["combHz"] = rep["combHz"]
            row["recurrenceHz"] = rep["recurrenceHz"]
        rows.append(row)
        if rep is not None or gap["empty"] or not same or void:
            (above if over else bad).append(row)
    figs = {"dcs": rows, "maxPeriod": max_p, "samples": n, "seconds": n / float(p.rate),
            "highestAmp": _r(top, 4), "aboveHighest": [r_["dc"] for r_ in rows if r_["aboveHighest"]]}

    def _what(b):
        what = []
        if b["void"]:
            what.append(f"the loop went unstable (an early integrator clipped {b['earlyClips']} times)")
        for pr_ in b["periods"] or ([b["repetition"]] if b["repetition"] else []):
            per = pr_["period"]
            st = pr_.get("stretches") or []
            if 1 < len(st) <= STRETCHES_NAMED:
                where = " and ".join(f"from sample {s['start']} for {s['length'] + per} bits" for s in st)
            elif len(st) > STRETCHES_NAMED:
                where = (f"from sample {st[0]['start']} to sample {st[-1]['start'] + st[-1]['length'] + per}, the "
                         f"longest from sample {pr_['start']} for {pr_['length'] + per} bits")
            else:
                where = f"from sample {pr_['start']} for {pr_['length'] + per} bits"
            gaps = np.diff([s["start"] for s in st])
            if gaps.size and gaps.min() != gaps.max():
                every = f", recurring every {int(gaps.min())} to {int(gaps.max())} bits"
            else:
                every = f", recurring every {pr_['spacing']} bits" if pr_["spacing"] else ""
            what.append(f"a {per}-bit cycle {where} ({pr_['recurrences']} stretch"
                        f"{'es' if pr_['recurrences'] != 1 else ''}{every}), a comb at {_hz(pr_['combHz'])}")
        if b["gapEmpty"]:
            what.append(f"an empty gap round zero in the quantiser input ({_X.num(b['gapExpected'])} samples "
                        f"expected in it)")
        if not b["referenceSameBits"]:
            what.append("the compiled loop's bits differ from the reference's")
        return f"DC {_X.num(b['dc'], n=4)}: " + "; ".join(what)

    over_dcs = [r_ for r_ in rows if r_["aboveHighest"]]
    over_note = ""
    if over_dcs:
        clean = [r_ for r_ in over_dcs if r_ not in above]
        over_note = (f" DC {', '.join(_X.num(r_['dc'], n=4) for r_ in over_dcs)} "
                     f"{'lies' if len(over_dcs) == 1 else 'lie'} above the profile's highest "
                     f"level as a peak ({_X.num(top, n=3)} of full modulation), measured with a sine"
                     + (f"; {', '.join(_X.num(r_['dc'], n=4) for r_ in clean)} showed nothing there" if clean else "")
                     + ".")
    gap_note = (f" The gap was read on the reference loop over at most {_X.num(GAP_MAX_SAMPLES / p.rate, 's')} of "
                f"each run.")
    if bad:
        return Outcome("1", NAMES["1"], "failed",
                       "Repeating output found. " + " · ".join(_what(b) for b in bad) + "." + over_note
                       + (" Above it: " + " · ".join(_what(b) for b in above) + "." if above else ""), figs)
    if above:
        # [design 5.5, check 1] lists 0.5, 0.6 and 0.7 for every profile; a DC above the profile's highest level
        # would be refused as a signal, so what it shows there can't be held against the profile, nor passed over:
        # whether a profile must hold such a DC is not settled by the design, so the word is "cannot tell"
        return Outcome("1", NAMES["1"], "cannot tell",
                       f"No repetition of {max_p} bits or less on the DC inputs within the profile's highest level; "
                       f"above it (peak {_X.num(top, n=3)} of full modulation): " + " · ".join(_what(b) for b in above)
                       + ". Whether the profile must hold that DC is not settled." + gap_note, figs)
    return Outcome("1", NAMES["1"], "confirmed",
                   f"No repetition of {max_p} bits or less on {len(vals)} DC inputs ({_X.num(n / p.rate, 's')} "
                   f"each, from the zero state), and no empty gap round zero in the quantiser input." + over_note
                   + gap_note, figs)


# --- Check 2: the idle tone ------------------------------------------------------------------------------------------

def idle_lines(dc: float, rate: float) -> List[float]:
    """The idle tone's predicted lines [design 5.5, check 2] for a DC input (fraction of full modulation): the
    multiples of (1 + dc) x half the rate folded into 0..half the rate, whose first is the idle tone's fundamental at
    (1 - |dc|) x half the rate [Vanderkooy & Lipshitz I §6, p.5] (the design names no last multiple: for a dyadic dc,
    a / 2^k with a odd, they are every multiple of the rate over 2^(k+1), so all of them are listed; otherwise the
    first IDLE_HARMONICS), and the multiples of |dc| x half the rate, folded (the same set for a dyadic dc): half the
    spacing of the series of [Vanderkooy & Lipshitz I §6, p.5], which is the spacing they note Norsworthy reported."""
    fs = float(rate)
    out = []
    try:
        count = 1 << (_dyadic_power(dc) + 1)
    except ValueError:
        count = IDLE_HARMONICS
    for k in range(1, max(count, IDLE_HARMONICS) + 1):
        out.append(k * (1.0 + float(dc)) * fs / 2.0)
    for m in range(1, IDLE_HALF_MULTIPLES + 1):
        out.append(m * abs(float(dc)) * fs / 2.0)
    folded = []
    for f in out:
        g = f % fs
        if g > fs / 2.0:
            g = fs - g
        folded.append(g)
    res = []
    for g in sorted(folded):
        if not res or abs(g - res[-1]) > 1e-6 * fs:
            res.append(g)
    return res


def _dyadic_power(dc: float) -> int:
    """The k with dc * 2^k a whole number (dc a dyadic fraction), for blocks that put the lines on bins."""
    for k in range(0, 31):
        v = float(dc) * (1 << k)
        if v == round(v):
            return k
    raise ValueError(f"check 2 takes dyadic DCs (a whole number over a power of two), not {dc}")


def check2_idle_tone(profile, quick: bool = False, *, dcs: Optional[Sequence[float]] = None,
                     samples: Optional[int] = None) -> Outcome:
    """[design 5.5, check 2]. Each DC's stream, read over the full band in Hann blocks of a power of two that puts every
    predicted line (idle_lines: all multiples, folded) on a bin, divided by the loop's own noise shape. The whole
    spectrum is searched: every peak that stands over its local floor by what noise would reach once in 1/FALSE_ALARM
    checks is a line, and must lie within IDLE_ON_BIN_TOL bins of a prediction (failed otherwise). The line near half
    the rate, (1 - |dc|) x half the rate, is the idle tone's own (dither does not remove it [Reefman and Nuijten, AES
    paper 5396, 2001, p.3]), so it is looked for at every DC: where it is seen its place is held to the prediction and
    its size recorded, where it is not its size is recorded as a bound (a quarter step of dither at DSD256 puts it under
    the floor of a one-second run), unless a bin at it clears the threshold over the wide floor without being taken
    as a line, and the detail names those DCs. Confirmed when it is seen at its prediction at one DC
    or more and no line is out of place; cannot tell when it is seen at none, since then no line of the idle tone was
    placed at all."""
    p = _profile(profile)
    n = int(samples) if samples else (QUICK["samples2"] if quick else int(round(CHECK2_SECONDS * p.rate)))
    vals = [v for v in (CHECK2_DC if dcs is None else dcs) if abs(v) <= p.highest_amp + 1e-12]
    if not vals:
        return Outcome("2", NAMES["2"], "cannot tell", "No DC of the check is within the profile's highest level.", {})
    rate = float(p.rate)
    nfft0 = 1 << int(math.ceil(math.log2(rate / IDLE_BIN_HZ)))
    runs = []
    for i, dc in enumerate(vals):
        k = _dyadic_power(dc)
        nfft = max(nfft0, 1 << (k + 1))
        while nfft > n // 4 and nfft > (1 << (k + 1)):
            nfft >>= 1
        x = np.full(n, float(dc) * _half(p))
        r = modulate(x, p.loop, _dither(p, i))
        y = r.bits.astype(np.float64) * 2.0 - 1.0
        sp = _S.power_average(y, rate, nfft, "hann", 0.5, detrend="none")
        runs.append((dc, sp, idle_lines(dc, rate)))
    tests = sum(len(sp.pwr) for _, sp, _ in runs)
    lobe = _S.LOBE_BINS["hann"]
    rows, off, missing, halves = [], [], [], []
    for dc, sp, lines in runs:
        thr = seen_ratio(sp.effective_averages, tests)
        nb = len(sp.pwr)
        # The search runs on the spectrum over the loop's own noise shape (|NTF|^2 seen through the Hann window's
        # power kernel, 1:4:1 over three bins): in band the shaped floor has notches at the NTF's zeros and humps
        # between them, which over a raw floor read as lines.
        shape = np.abs(_N.ntf_of(p.loop, sp.f, rate)) ** 2
        shape = np.convolve(np.concatenate([[shape[1]], shape, [shape[-2]]]), [1 / 6, 4 / 6, 1 / 6], "valid")
        shape = np.maximum(shape, float(np.max(shape)) * 1e-30)
        raw = sp.pwr
        w = raw / shape
        # the DC itself and its lobe are the input, not a line of the idle tone
        dc_mask = np.zeros(nb, dtype=bool)
        dc_mask[:lobe + 1] = True
        fl = _floors(w, dc_mask, lobe, sp.effective_averages)
        ok = ~dc_mask & np.isfinite(fl) & (fl > 0)
        left = np.concatenate([[-np.inf], w[:-1]])
        right = np.concatenate([w[1:], [-np.inf]])
        # a line is narrow: a Hann window keeps a line on a bin within its lobe, so it also stands that far over the
        # bins just beyond the lobe (a slow hump of the shaped floor, a fraction of a dB over the wide floor in a
        # spectrum of hundreds of averages, does not)
        idx = np.arange(nb)
        near = 0.25 * sum(w[np.clip(idx + d, 0, nb - 1)] for d in (-(lobe + 2), -(lobe + 1), lobe + 1, lobe + 2))
        found = np.flatnonzero(ok & (w >= thr * np.where(ok, fl, np.inf)) & (w >= thr * near)
                               & (w >= left) & (w >= right))
        pred_bins = np.array(sorted({int(round(f / sp.bin_hz)) for f in lines}))
        half_hz = (1.0 - abs(float(dc))) * rate / 2.0
        half_bin = int(round(half_hz / sp.bin_hz))
        half_seen = None
        for kk in found:
            j = int(np.argmin(np.abs(pred_bins - kk))) if pred_bins.size else -1
            b = int(pred_bins[j]) if j >= 0 else None
            lo, hi = max(0, kk - lobe), min(nb - 1, kk + lobe)
            row = {"dc": float(dc), "foundHz": float(sp.f[kk]), "binHz": sp.bin_hz, "seen": True,
                   "predictedHz": float(b * sp.bin_hz) if b is not None else None,
                   "offsetBins": int(kk - b) if b is not None else None,
                   "dbSacd": _r(_F.db_sacd(float(np.sum(raw[lo:hi + 1])))),
                   "overFloorDb": _r(_db(w[kk] / fl[kk])), "thresholdDb": _r(_db(thr)),
                   "nearHalfRate": bool(abs(kk - half_bin) <= IDLE_ON_BIN_TOL)}
            rows.append(row)
            if b is None or abs(kk - b) > IDLE_ON_BIN_TOL:
                off.append(row)
            elif row["nearHalfRate"]:
                half_seen = row
        bound = None
        # a bin at the prediction that clears the threshold over the wide floor but was not taken as a line (a
        # stronger line a few bins away raised the bins beside it, or it is not a peak) holds power over the bound:
        # no bound is given then (the program's own rule)
        held = any(ok[b] and w[b] >= thr * fl[b]
                   for b in range(max(0, half_bin - IDLE_ON_BIN_TOL), min(nb, half_bin + IDLE_ON_BIN_TOL + 1)))
        if half_seen is None and not held and 0 <= half_bin < nb and math.isfinite(fl[half_bin]) and fl[half_bin] > 0:
            # what the line could be and not be seen: the threshold over the floor there, back on the raw scale,
            # over the window's noise bandwidth
            bound = _r(_F.db_sacd(float(thr * fl[half_bin] * shape[half_bin] * sp.nbw_bins)))
        halves.append({"dc": float(dc), "predictedHz": half_hz, "seen": half_seen is not None,
                       "dbSacd": half_seen["dbSacd"] if half_seen else None, "underDbSacd": bound})
        if half_seen is None:
            missing.append(float(dc))
    figs = {"lines": rows, "nearHalfRate": halves, "samples": n, "dcs": [float(v) for v, _, _ in runs],
            "falseAlarm": FALSE_ALARM, "binsSearched": tests}
    if off:
        o = off[0]
        where = (f"nearest prediction {_hz(o['predictedHz'])}, {o['offsetBins']} bins away"
                 if o["predictedHz"] is not None else "no prediction")
        return Outcome("2", NAMES["2"], "failed",
                       f"{len(off)} line(s) away from every predicted idle-tone frequency, e.g. DC "
                       f"{_X.num(o['dc'], n=4)}: a line at {_hz(o['foundHz'])}, {_X.num(o['overFloorDb'], 'dB')} over "
                       f"the floor ({where}).", figs)
    unseen = "; ".join(f"DC {_X.num(h['dc'], n=4)}: under {_X.num(h['underDbSacd'], 'dB SA-CD')}"
                       if h["underDbSacd"] is not None else f"DC {_X.num(h['dc'], n=4)}"
                       for h in halves if not h["seen"])
    if len(missing) == len(runs):
        return Outcome("2", NAMES["2"], "cannot tell",
                       f"The idle tone's line near half the rate was not seen at any DC ({unseen}), so no line of it "
                       f"was placed; no line lies away from a prediction.", figs)
    return Outcome("2", NAMES["2"], "confirmed",
                   f"{len(rows)} idle-tone lines over {len(runs)} DC inputs, the whole spectrum searched: each within "
                   f"{IDLE_ON_BIN_TOL} bin of a predicted frequency, the line near half the rate seen at its "
                   f"prediction at {len(runs) - len(missing)} of {len(runs)} DCs"
                   + (f" (not seen: {unseen})" if missing else "") + "; their sizes are recorded, not predicted.", figs)


# --- Reading an exact in-band record ---------------------------------------------------------------------------------

def _in_band(rec: np.ndarray, fo: float, periods: int, tests_harm: int, tests_frac: int = 0,
             fraction: int = 0, tone: bool = True, shape=None) -> Dict[str, Any]:
    """An exact spectrum of whole periods of the tone (or of silence, tone False): tone at bin `periods`, harmonics
    at its multiples; the noise in the band without the tone and the seen harmonics; with `fraction`, the bins at
    multiples of the tone's frequency over `fraction` (not its harmonics) looked at for lines. With `shape` (the
    loop's |NTF|^2 as a function of frequency) each bin's floor is the local shaped floor [design 5.5, "Every
    stream's own figures"]: the median of its neighbours over their shape, times the shape at the bin, so a
    harmonic at a zero of the noise transfer function is not judged against its neighbours' higher floor."""
    sp = _S.exact(rec, fo)
    k = np.arange(len(sp.pwr))
    band = (sp.f >= BAND_HZ[0]) & (sp.f <= BAND_HZ[1])
    harm_bins = (k % periods == 0) & (k > 0)
    mask = harm_bins.copy()
    mask[0] = True
    if shape is not None:
        sh = np.asarray(shape(sp.f), dtype=float)
        sh = np.maximum(sh, float(np.max(sh)) * 1e-30)
        fl = _floors(sp.pwr / sh, mask, 0, 1.0) * sh
    else:
        fl = _floors(sp.pwr, mask, 0, 1.0)
    if not tone:
        return {"sp": sp, "tonePower": 0.0, "harmonics": [], "noisePower": float(np.sum(sp.pwr[band])),
                "floors": fl, "band": band, "harmBins": np.zeros(len(k), dtype=bool)}
    tone_p = float(sp.pwr[periods]) if periods < len(sp.pwr) else 0.0
    thr_h = seen_ratio(1.0, max(1, tests_harm))
    harms = []
    unseen_p = 0.0
    for h in range(2, 64):
        kb = h * periods
        if kb >= len(sp.pwr) or sp.f[kb] > BAND_HZ[1]:
            break
        pw = float(sp.pwr[kb])
        floor = float(fl[kb]) if math.isfinite(fl[kb]) else None
        seen = bool(floor is not None and floor > 0 and pw >= thr_h * floor)
        if not seen:
            unseen_p += pw        # a harmonic under the floor is part of the noise, as in dac.dsd.figures
        harms.append({"h": h, "dbSacd": _F.db_sacd(pw) if seen else None,
                      "boundDbSacd": None if seen or not floor else _F.db_sacd(thr_h * floor), "seen": seen})
    noise_p = float(np.sum(sp.pwr[band & ~harm_bins])) + unseen_p
    out = {"sp": sp, "tonePower": tone_p, "harmonics": harms, "noisePower": noise_p, "floors": fl,
           "band": band, "harmBins": harm_bins}
    if fraction:
        out.update(_fraction_lines(rec, fo, periods, tests_frac, fraction, shape))
    return out


def _of_tone(ratio: float, periods: int, most: int) -> str:
    """A line's frequency over the tone's as the fraction with the smallest denominator (up to `most`) within
    FRACTION_NAME_BINS of a bin of the record (of 1 / periods of the tone's frequency), else as a decimal: a pattern
    of P periods puts its lines at multiples of 1/P."""
    for q in range(1, int(most) + 1):
        a = int(round(ratio * q))
        if a > 0 and abs(a / q - ratio) <= FRACTION_NAME_BINS / periods + 1e-12:
            g = math.gcd(a, q)
            return f"{a // g}/{q // g}"
    return f"{ratio:.4f}"


def _fraction_lines(rec: np.ndarray, fo: float, periods: int, tests: int, most: int, shape=None) -> Dict[str, Any]:
    """Lines anywhere in the band that are not the tone's harmonics ([design 5.5, check 3]: no lines at fractions of the
    tone's frequency; patterns up to 16 periods long [Vanderkooy & Lipshitz III §3, p.6]). The record is whole periods,
    so the tone and its harmonics lie on the bins of multiples of `periods` and are taken off there exactly; what is
    left is windowed with a four-term Blackman-Harris (side lobes 92 dB down [Heinzel 2002, §C.6]), so a line between
    bins, from a pattern whose length is not a power of two, keeps its height, and every bin in the band is searched
    against its local floor but those nearer a harmonic than a repeat of `most` periods puts a line. With `shape` (a
    function of frequency: the loop's |NTF|^2, which the decimator leaves as it is in band) the spectrum is first
    divided by it, seen through the window's power kernel: the shaped floor's notches and steep sides would otherwise
    read as lines against a local median."""
    X = np.fft.rfft(np.asarray(rec, dtype=float))
    k = np.arange(len(X))
    X[(k % periods == 0)] = 0.0
    res = np.fft.irfft(X, len(rec))
    win = "blackmanharris"
    lobe = _S.LOBE_BINS[win]
    sp = _S.power_average(res, fo, len(res), win, 0.0, detrend="none")
    kk = np.arange(len(sp.pwr))
    band = (sp.f >= BAND_HZ[0]) & (sp.f <= BAND_HZ[1])
    harm = kk % periods == 0                                  # the harmonic bins taken off
    near_h = np.zeros(len(kk), dtype=bool)
    for c in np.flatnonzero(harm):
        near_h[max(0, c - lobe):c + lobe + 1] = True          # ... and their window's lobe, left out of the floors
    w = sp.pwr
    if shape is not None:
        wn = _S.window(win, len(res))
        ker = np.abs(np.fft.fft(wn)) ** 2
        ker = np.concatenate([ker[-lobe:], ker[:lobe + 1]])
        ker = ker / ker.sum()
        sh = np.asarray(shape(np.abs(sp.f[0] + (np.arange(-lobe, len(kk) + lobe)) * sp.bin_hz)), dtype=float)
        sh = np.convolve(sh, ker[::-1], "valid")
        w = sp.pwr / np.maximum(sh, float(np.max(sh)) * 1e-30)
    fl = _floors(w, near_h, lobe, 1.0)
    # every bin but the harmonics' own and the one either side of each is searched [design 5.5, check 3]. A repeat of
    # up to `most` periods puts its lines at multiples of 1/most of the tone's frequency, never nearer a harmonic than
    # periods / most bins (two here), where a pattern's line (31/32 of the tone, two bins under it in 64 periods) can
    # stand. A harmonic taken off at its bin is taken off whole only if it holds still over the record: one that
    # wanders in size or phase leaves its wander in the bins either side, which is the harmonic, not a pattern, and
    # stands far over the floor where the loop's noise is lowest (the tenth harmonic of 1.5 kHz beside the zero
    # at 14.8 kHz of the quiet DSD128 loop). Those bins are left out (the program's own)
    beside = int(max(1, periods // max(1, int(most)))) - 1
    off = np.abs((kk + periods // 2) % periods - periods // 2)   # each bin's distance from the nearest harmonic
    look = band & (off > beside) & np.isfinite(fl)
    thr = seen_ratio(1.0, max(1, tests))
    left = np.concatenate([[-np.inf], w[:-1]])
    right = np.concatenate([w[1:], [-np.inf]])
    # a bin over a floor of nothing at all (a stream gone into a fixed pattern) is a line too
    hit = look & (w > 0) & (w >= thr * np.where(look, fl, np.inf)) & (w >= left) & (w >= right)
    lines = []
    for j in np.flatnonzero(hit):
        lo, hi = max(0, j - lobe), min(len(sp.pwr) - 1, j + lobe)
        # the line's place between bins, from a parabola through the log power of its peak and the bins beside it
        # (the usual quadratic peak interpolation; within about a tenth of a bin for this window, as measured here),
        # so a fraction is named from where the line is
        delta = 0.0
        if 0 < j < len(sp.pwr) - 1 and sp.pwr[j - 1] > 0 and sp.pwr[j + 1] > 0:
            a_, b_, c_ = (math.log(float(sp.pwr[j + d])) for d in (-1, 0, 1))
            den = a_ - 2.0 * b_ + c_
            delta = 0.5 * (a_ - c_) / den if den < 0 else 0.0
        ratio = (float(j) + max(-0.5, min(0.5, delta))) / periods
        lines.append({"hz": float(sp.f[j]), "ratio": ratio, "ofTone": _of_tone(ratio, periods, most),
                      "dbSacd": _F.db_sacd(float(np.sum(sp.pwr[lo:hi + 1]))),
                      "overFloorDb": _db(w[j] / fl[j]) if fl[j] > 0 else None})
    return {"fractionBins": int(np.count_nonzero(look)), "fractionLines": lines}


def _shape_of(p: _P.Profile):
    """The loop's |NTF|^2 as a function of frequency: the shape of its noise, which the decimator leaves as it is in
    band (for the local shaped floor of _in_band and _fraction_lines)."""
    def shape(f):
        return np.abs(_N.ntf_of(p.loop, f, p.rate)) ** 2
    return shape


def _band_count(p: _P.Profile, periods: int) -> Tuple[int, int]:
    """(harmonics in band, bins in band searched for other lines) of the tone's record of `periods` periods: every
    bin of the record in the band is searched, as many as the record's bins less the harmonics' and those beside them
    that _fraction_lines leaves out (nearer a harmonic than a repeat of CHECK3_REPEAT periods puts a line)."""
    per = _tone_period(p)
    f0 = p.rate / per
    nh = max(0, int(BAND_HZ[1] // f0) - 1)
    step = f0 / periods
    nf = int(BAND_HZ[1] // step) - int(BAND_HZ[0] // step) - nh
    beside = max(1, int(periods) // CHECK3_REPEAT) - 1
    k = np.arange(int(BAND_HZ[1] // step) + 1)
    off = np.abs((k + periods // 2) % periods - periods // 2)
    nf -= int(np.count_nonzero((k * step >= BAND_HZ[0]) & (k * step <= BAND_HZ[1]) & (off >= 1) & (off <= beside)))
    return nh, nf


# --- Check 3: a level sweep ------------------------------------------------------------------------------------------

def check3_level_sweep(profile, quick: bool = False, *, levels: Optional[Sequence[float]] = None,
                       phases: Optional[Sequence[float]] = None) -> Outcome:
    """[design 5.5, check 3]. A bin-centred sine (period TONE_PERIOD_DSD64 times the multiple) at each level and
    starting phase, read in band over CHECK3_PERIODS whole periods after SETTLE_PERIODS: no line anywhere in the band
    but the tone's harmonics (_fraction_lines: a line at any fraction of the tone's frequency, on a bin or between), and
    no harmonic seen at a level more than HARMONIC_RISE_DB over its level (or bound) at any higher level. A line is seen
    where noise would reach it once in 1/FALSE_ALARM sweeps."""
    p = _profile(profile)
    lv = list(QUICK["levels3"] if quick and levels is None else (CHECK3_LEVELS_DB if levels is None else levels))
    ph = list(QUICK["phases3"] if quick and phases is None else (CHECK3_PHASES_DEG if phases is None else phases))
    lv = [v for v in lv if v <= p.highest_db_sacd + 1e-9]
    nh, nf = _band_count(p, CHECK3_PERIODS)
    runs = len(lv) * len(ph)

    def shape(f):
        return np.abs(_N.ntf_of(p.loop, f, p.rate)) ** 2

    by_level: Dict[float, Dict[int, Dict[str, Any]]] = {}
    fractions = []
    i = 0
    for L in lv:
        by_level[L] = {}
        for phi in ph:
            x = _tone(p, L, CHECK3_PERIODS, phi)
            r = modulate(x, p.loop, _dither(p, 300 + i))
            i += 1
            rec, fo = _decimated_record(r.bits, p, CHECK3_PERIODS, _check3_reject_db(p.rate))
            ib = _in_band(rec, fo, CHECK3_PERIODS, runs * nh, runs * nf, CHECK3_REPEAT, shape=shape)
            for fl_ in ib["fractionLines"]:
                fractions.append(dict(fl_, levelDbSacd=L, phaseDeg=phi))
            for hm in ib["harmonics"]:
                # each level keeps, over its phases, the largest seen reading, or failing one the largest bound
                cur = by_level[L].get(hm["h"])
                if hm["seen"]:
                    if cur is None or not cur["seen"] or hm["dbSacd"] > cur["value"]:
                        by_level[L][hm["h"]] = {"value": hm["dbSacd"], "seen": True}
                elif hm["boundDbSacd"] is not None:
                    if cur is None or (not cur["seen"] and hm["boundDbSacd"] > cur["value"]):
                        by_level[L][hm["h"]] = {"value": hm["boundDbSacd"], "seen": False}
    rises = []
    for a in lv:
        for h, ha in by_level[a].items():
            if not ha["seen"]:
                continue
            for b in lv:
                if b <= a:
                    continue
                hb = by_level[b].get(h)
                if hb is not None and ha["value"] > hb["value"] + HARMONIC_RISE_DB:
                    rises.append({"h": h, "atDbSacd": a, "dbSacd": ha["value"], "higherDbSacd": b,
                                  "thereDbSacd": hb["value"], "thereSeen": hb["seen"]})
    seen_h = [{"levelDbSacd": L, "h": h, "dbSacd": _r(v["value"])} for L in lv for h, v in by_level[L].items()
              if v["seen"]]
    xs = [float(L) for L in lv]
    series = []
    for h in (2, 3):
        ys = [(_r(by_level[L][h]["value"]) if (h in by_level[L] and by_level[L][h]["seen"]) else None) for L in lv]
        series.append(Series(key=f"dsdSweepH{h}", label=f"Harmonic {h} against level", view="dsdChecks", x=xs,
                             y=ys, x_unit="dB SA-CD", y_unit="dB SA-CD", kind="points"))
    figs = {"levelsDbSacd": xs, "phasesDeg": [float(v) for v in ph], "periods": CHECK3_PERIODS,
            "toneHz": p.rate / _tone_period(p), "fractionLines": [_plain(f) for f in fractions[:50]],
            "fractionLinesCount": len(fractions), "harmonicsSeen": seen_h, "rises": rises,
            "fractionBinsPerRecord": nf, "falseAlarm": FALSE_ALARM}
    if fractions or rises:
        what = []
        if fractions:
            f = fractions[0]
            what.append(f"{len(fractions)} line(s) at fractions of the tone's frequency (e.g. {f['ofTone']} of it, "
                        f"{_hz(f['hz'])}, at {_X.num(f['levelDbSacd'], 'dB SA-CD')}, {_X.num(f['overFloorDb'], 'dB')} "
                        f"over the floor)")
        if rises:
            r_ = rises[0]
            what.append(f"harmonic {r_['h']} larger at {_X.num(r_['atDbSacd'], 'dB SA-CD')} than at "
                        f"{_X.num(r_['higherDbSacd'], 'dB SA-CD')}")
        return Outcome("3", NAMES["3"], "failed", "; ".join(what) + ".", figs, series)
    return Outcome("3", NAMES["3"], "confirmed",
                   f"{len(lv)} levels from {_X.num(min(lv), 'dB SA-CD')} to {_X.num(max(lv), 'dB SA-CD')} at "
                   f"{len(ph)} phases: no line at a fraction of the tone's frequency in records of "
                   f"{CHECK3_PERIODS} periods, and no harmonic rises as the level falls ({len(seen_h)} harmonic "
                   f"readings stood over the floor).", figs, series)


# --- Check 4: noise against level ------------------------------------------------------------------------------------

def _density_series(ib: Dict[str, Any], key: str, label: str) -> Series:
    sp = ib["sp"]
    lo, hi = BAND_HZ
    nb = int(math.ceil(math.log2(hi / lo) * SPECTRUM_BANDS_PER_OCTAVE))
    edges = lo * 2.0 ** (np.arange(nb + 1) / SPECTRUM_BANDS_PER_OCTAVE)
    use = ib["band"] & ~ib["harmBins"]
    xs, ys = [], []
    for a, b in zip(edges[:-1], edges[1:]):
        sel = use & (sp.f >= a) & (sp.f < b)
        xs.append(float(math.sqrt(a * b)))
        if np.any(sel):
            d = float(np.mean(sp.pwr[sel])) / sp.bin_hz
            ys.append(_r(_F.db_sacd(d), 2))
        else:
            ys.append(None)
    return Series(key=key, label=label, view="dsdChecks", x=xs, y=ys, x_unit="Hz", y_unit="dB SA-CD in 1 Hz",
                  log_x=True)


def check4_noise_vs_level(profile, quick: bool = False, *, levels: Optional[Sequence[float]] = None) -> Outcome:
    """[design 5.5, check 4]. The in-band noise (tone and seen harmonics taken out) from silence to the highest level,
    as a trace, and the in-band noise spectra at 0 and -100 dB SA-CD laid over each other. Confirmed when every level
    was read and the noise at 0 dB SA-CD gives the profile's stated signal to noise within SNR_AGREE_DB; failed when it
    doesn't; cannot tell for a loop with no stated figure (a referee)."""
    p = _profile(profile)
    periods = QUICK["periods4"] if quick else CHECK4_PERIODS
    lv = list(QUICK["levels4"] if quick and levels is None else (CHECK4_LEVELS_DB if levels is None else levels))
    lv = sorted({float(v) for v in lv if v <= p.highest_db_sacd + 1e-9} | {float(p.highest_db_sacd)})
    nh, _ = _band_count(p, periods)
    rows = []
    spectra = {}
    for i, L in enumerate([None] + lv):
        x = _tone(p, L, periods)
        r = modulate(x, p.loop, _dither(p, 400 + i))
        rec, fo = _decimated_record(r.bits, p, periods)
        ib = _in_band(rec, fo, periods, (len(lv) + 1) * nh, tone=L is not None, shape=_shape_of(p))
        nz = _F.db_sacd(ib["noisePower"])
        tone = _F.db_sacd(ib["tonePower"]) if L is not None else None
        rows.append({"levelDbSacd": L, "noiseDbSacd": _r(nz), "toneDbSacd": _r(tone),
                     "snrDb": _r(tone - nz) if (tone is not None and nz is not None) else None,
                     "clips": [int(v) for v in r.clips], "overloads": int(r.overloads)})
        if L in (0.0, -100.0):
            spectra[L] = ib
    series = [Series(key="dsdNoiseVsLevel", label="In-band noise against level", view="dsdChecks",
                     x=[float(rw["levelDbSacd"]) for rw in rows[1:]], y=[rw["noiseDbSacd"] for rw in rows[1:]],
                     x_unit="dB SA-CD", y_unit="dB SA-CD")]
    for L, ib in sorted(spectra.items()):
        series.append(_density_series(ib, f"dsdNoiseSpectrum{int(L)}",
                                      f"In-band noise with a tone at {_X.num(L, 'dB SA-CD')}"))
    noises = [rw["noiseDbSacd"] for rw in rows if rw["noiseDbSacd"] is not None]
    figs = {"levels": rows, "periods": periods, "toneHz": p.rate / _tone_period(p),
            "silenceNoiseDbSacd": rows[0]["noiseDbSacd"],
            "spreadDb": _r(max(noises) - min(noises)) if noises else None, "statedSnrDb": _r(p.snr_db)}
    at0 = next((rw for rw in rows if rw["levelDbSacd"] == 0.0), None)
    if 0.0 in spectra and -100.0 in spectra:
        n0 = _F.db_sacd(spectra[0.0]["noisePower"])
        n100 = _F.db_sacd(spectra[-100.0]["noisePower"])
        figs["noise0MinusNoise100Db"] = _r(n0 - n100) if (n0 is not None and n100 is not None) else None
    if any(rw["noiseDbSacd"] is None for rw in rows):
        return Outcome("4", NAMES["4"], "cannot tell", "The noise could not be read at every level.", figs, series)
    if at0 is None or not math.isfinite(p.snr_db):
        return Outcome("4", NAMES["4"], "cannot tell",
                       f"Noise read at {len(rows)} levels (spread {_X.num(figs['spreadDb'], 'dB')}); there is no "
                       f"stated signal to noise to hold it to.", figs, series)
    diff = at0["snrDb"] - p.snr_db
    figs["snrDifferenceDb"] = _r(diff)
    if abs(diff) > SNR_AGREE_DB:
        return Outcome("4", NAMES["4"], "failed",
                       f"Signal to noise at 0 dB SA-CD reads {_X.num(at0['snrDb'], 'dB')}, not the stated "
                       f"{_X.num(p.snr_db, 'dB')}.", figs, series)
    return Outcome("4", NAMES["4"], "confirmed",
                   f"Noise read from silence ({_X.num(rows[0]['noiseDbSacd'], 'dB SA-CD')}) to "
                   f"{_X.num(lv[-1], 'dB SA-CD', signed=True)} (spread {_X.num(figs['spreadDb'], 'dB')}); signal to "
                   f"noise at 0 dB SA-CD {_X.num(at0['snrDb'], 'dB')} against the stated {_X.num(p.snr_db, 'dB')}.",
                   figs, series)


# --- Check 5: the error as a waveform --------------------------------------------------------------------------------

def gaussian_pp_over_rms_db(n: int) -> float:
    """Peak-to-peak over RMS (dB) of n samples of Gaussian noise (fixed seed): what the error is compared with."""
    g = np.random.default_rng(GAUSS_SEED).standard_normal(int(n))
    g = g - g.mean()
    return 20.0 * math.log10(float(np.ptp(g)) / float(np.sqrt(np.mean(g * g))))


def whitened_acf(err: np.ndarray, fs: float, lags: int) -> Tuple[np.ndarray, np.ndarray, float]:
    """The error's autocorrelation over lags 0..lags after whitening in band (its spectrum divided by its running mean
    over WHITEN_BINS, nothing outside 20 Hz to 20 kHz), the same for white noise in that band (what to expect), and
    the band's share of the bins (for the noise's own scatter)."""
    x = np.asarray(err, dtype=float)
    n = len(x)
    m = 2 * n
    X = np.fft.rfft(x, m)
    f = np.fft.rfftfreq(m, 1.0 / fs)
    band = (f >= BAND_HZ[0]) & (f <= BAND_HZ[1])
    s = X.real ** 2 + X.imag ** 2
    w = WHITEN_BINS
    c = np.concatenate([[0.0], np.cumsum(np.where(band, s, 0.0))])
    cn = np.concatenate([[0], np.cumsum(band.astype(np.int64))])
    lo = np.clip(np.arange(len(s)) - w // 2, 0, len(s))
    hi = np.clip(np.arange(len(s)) + w // 2 + 1, 0, len(s))
    cnt = np.maximum(cn[hi] - cn[lo], 1)
    sm = (c[hi] - c[lo]) / cnt
    W = np.where(band & (sm > 0), X / np.sqrt(np.where(sm > 0, sm, 1.0)), 0.0)
    r = np.fft.irfft(W.real ** 2 + W.imag ** 2, m)[:lags + 1]
    r0 = np.fft.irfft(band.astype(float), m)[:lags + 1]
    r = r / r[0] if r[0] > 0 else r
    r0 = r0 / r0[0] * (1.0 - np.arange(lags + 1) / n)
    return r, r0, float(np.count_nonzero(band)) / len(band)


def check5_error_waveform(profile, quick: bool = False) -> Outcome:
    """[design 5.5, check 5; Norsworthy & Rich 1993, §III, eq. 4, Figs. 9 and 11 for the autocorrelation]. For
    silence, a tone at -60 dB SA-CD and one at 0 dB SA-CD: the decimated output less its mean and the tone (taken off on
    its bin; the record is whole periods; its harmonics stay, as part of the error), as a waveform. Its peak-to-peak over RMS against Gaussian noise's of the
    same length (and the 10.8 dB of uniform noise, for reference), within PP_TOL_DB; its whitened autocorrelation over
    the lags against what white noise in the band gives, no lag (from ACF_FROM_LAG) further from it than a limit. The
    limit is worked out for 1/FALSE_ALARM with every lag alike and by itself; white noise put through the same reading
    goes over it in about 7 of 1000 records (CHECK5_NOISE_OVER), and a check reads three. So one record a little over it
    does not show a pattern: a pattern comes back at the same lag with another dithering."""
    p = _profile(profile)
    nd = QUICK["samples5"] if quick else CHECK5_SAMPLES
    lags = QUICK["lags5"] if quick else CHECK5_LAGS
    per = _tone_period(p)
    fo = _F.out_rate_for(p.rate, BAND_HZ[1])
    u = per // (p.rate // fo)
    periods = int(math.ceil(nd / u))
    rows, series, bad = [], [], []
    gauss = gaussian_pp_over_rms_db(periods * u)
    z = _norm_isf(FALSE_ALARM / (2.0 * lags))
    for i, L in enumerate(CHECK5_LEVELS_DB):
        x = _tone(p, L, periods)
        r = modulate(x, p.loop, _dither(p, 500 + i))
        # (above DSD256 by the deeper decimator, as check 3: whitening lifts the loop's noise at its zeros to the rest of
        # the band's, and there what the figures' decimator folds in stands over it)
        rec, fo = _decimated_record(r.bits, p, periods, _check3_reject_db(p.rate))
        # the record is whole periods: the tone lies on bin `periods` and is taken off there, with the mean; the rest,
        # its harmonics included, is the error (an error of harmonics alone is the most correlated kind [Norsworthy &
        # Rich 1993, §VII]), which is what this check reads for a pattern
        X = np.fft.rfft(rec)
        X[0] = 0.0
        if L is not None:
            X[periods] = 0.0
        e = np.fft.irfft(X, len(rec))
        rms = float(np.sqrt(np.mean(e * e)))
        ppr = 20.0 * math.log10(float(np.ptp(e)) / rms) if rms > 0 else None
        ac, ac0, share = whitened_acf(e, fo, lags)
        dev = np.abs(ac - ac0)[ACF_FROM_LAG:]
        j = int(np.argmax(dev))
        thr = z / math.sqrt(len(e) * share)
        row = {"levelDbSacd": L, "samples": int(len(e)), "ppOverRmsDb": _r(ppr), "gaussianDb": _r(gauss),
               "uniformDb": _r(UNIFORM_PP_OVER_RMS_DB), "acfLargest": _r(float(dev[j]), 5),
               "acfAtLag": int(j + ACF_FROM_LAG), "acfLimit": _r(thr, 5)}
        rows.append(row)
        if ppr is None or abs(ppr - gauss) > PP_TOL_DB or dev[j] > thr:
            bad.append(row)
        step = max(1, (lags + 1) // 1024)
        xs = [float(v) for v in range(0, lags + 1, step)]
        ys = [_r(float(ac[k]), 5) for k in range(0, lags + 1, step)]
        lab = "silence" if L is None else _X.num(L, "dB SA-CD")
        series.append(Series(key=f"dsdErrorAcf{i}", label=f"Autocorrelation of the error, whitened ({lab})",
                             view="dsdChecks", x=xs, y=ys, x_unit="samples", y_unit=""))
    figs = {"inputs": rows, "lags": lags, "outRate": float(fo), "falseAlarm": FALSE_ALARM}
    if bad:
        b = bad[0]
        lab = "silence" if b["levelDbSacd"] is None else _X.num(b["levelDbSacd"], "dB SA-CD")
        if b["ppOverRmsDb"] is None:
            return Outcome("5", NAMES["5"], "failed",
                           f"The error with {lab} is nothing at all in the band: the stream has gone into a fixed "
                           f"pattern, with no noise.", figs, series)
        return Outcome("5", NAMES["5"], "failed",
                       f"The error with {lab}: peak-to-peak over RMS {_X.num(b['ppOverRmsDb'], 'dB')} against noise's "
                       f"{_X.num(b['gaussianDb'], 'dB')}, its autocorrelation off noise's by up to "
                       f"{_X.num(b['acfLargest'])}, at lag {b['acfAtLag']} (limit {_X.num(b['acfLimit'])}).", figs, series)
    return Outcome("5", NAMES["5"], "confirmed",
                   f"The decimated error of {len(rows)} inputs is noise-like: peak-to-peak over RMS within "
                   f"{_X.num(PP_TOL_DB, 'dB')} of Gaussian noise's {_X.num(gauss, 'dB')} (uniform noise's is "
                   f"{_X.num(UNIFORM_PP_OVER_RMS_DB, 'dB')}), and no repeating pattern in its autocorrelation to "
                   f"{lags} lags.", figs, series)


# --- Check 6: the quantiser's input against a swept DC ---------------------------------------------------------------

def check6_samples(rate: int, quick: bool = False) -> Tuple[int, int]:
    """Check 6's (slice, lead) in samples: the same number at every rate to DSD256, above it in proportion to the rate
    (the program's own)."""
    k = max(1, multiple(rate) // 4)
    return (QUICK["slice6"] if quick else CHECK6_SLICE_SAMPLES) * k, CHECK6_LEAD_SAMPLES * k


def check6_quantiser_vs_dc(profile, quick: bool = False) -> Outcome:
    """[design 5.5, check 6; after Angus, AES paper 5692, 2002, pp.12-13]. The DC brought from zero to minus the highest
    level as a peak, then swept to plus it in fine steps, each held for a slice; the reference loop's quantiser input in
    each slice (after its first CHECK6_SETTLE_SHARE) judged for an empty gap round zero (patterns.empty_gap): a pattern
    shows as a band, a gap. The gap is read on the slice's values other than exact zeros: a zero is one value, and one
    sample at zero in an otherwise empty space round zero leaves that space empty. A slice whose input takes fewer
    distinct values than patterns.GAP_NEIGHBOURS is a band too, whatever its gap: it sits on a few lines (a value fixed
    at zero, or a short cycle with zero among its values), and the gap's reading of the density near zero needs that
    many values to be one (the program's own)."""
    p = _profile(profile)
    ns = QUICK["slices6"] if quick else CHECK6_SLICES
    sl, n_lead = check6_samples(p.rate, quick)
    top = p.highest_amp * _half(p)
    lead = np.linspace(0.0, -top, n_lead, endpoint=False)
    steps = np.linspace(-top, top, ns)
    x = np.concatenate([lead, np.repeat(steps, sl)])
    r = _R.run(x, p.loop, _dither(p, 600), keep_q=True)
    q = r.q[n_lead:] / _half(p)
    skip = int(sl * CHECK6_SETTLE_SHARE)
    rows = []
    empty = []
    for s in range(ns):
        qs = q[s * sl + skip:(s + 1) * sl]
        # an exact zero is one value, one line, not samples in the space round zero: the gap is read on the rest, so
        # a single zero cannot stand for a space that is otherwise empty (the program's own)
        nz = qs[qs != 0.0]
        g = _PT.empty_gap(nz if nz.size else qs)
        values = int(np.unique(qs).size)
        dc = float(steps[s]) / _half(p)
        row = {"dc": _r(dc, 5), "gapExpected": _r(g["expected"]), "empty": bool(g["empty"]), "values": values,
               "band": bool(g["empty"] or values < _PT.GAP_NEIGHBOURS),
               "q01": _r(float(np.percentile(qs, 1)), 4), "q99": _r(float(np.percentile(qs, 99)), 4)}
        rows.append(row)
        if row["band"]:
            empty.append(row)
    xs = [rw["dc"] for rw in rows]
    series = [Series(key="dsdQuantiserLow", label="Quantiser input, 1st percentile", view="dsdChecks", x=xs,
                     y=[rw["q01"] for rw in rows], x_unit="of full modulation", y_unit="of full modulation"),
              Series(key="dsdQuantiserHigh", label="Quantiser input, 99th percentile", view="dsdChecks", x=xs,
                     y=[rw["q99"] for rw in rows], x_unit="of full modulation", y_unit="of full modulation"),
              Series(key="dsdQuantiserGap", label="Samples a flat spread would put in the gap round zero",
                     view="dsdChecks", x=xs, y=[rw["gapExpected"] for rw in rows], x_unit="of full modulation",
                     y_unit="samples")]
    figs = {"slices": rows, "sliceSamples": sl, "spanDc": _r(p.highest_amp, 5), "overloads": int(r.overloads),
            "clips": [int(v) for v in r.clips]}
    if empty:
        return Outcome("6", NAMES["6"], "failed",
                       f"{len(empty)} of {ns} slices of the sweep leave an empty gap round zero in the quantiser input "
                       f"or hold it on fewer than {_PT.GAP_NEIGHBOURS} values (first at a DC of "
                       f"{_X.num(empty[0]['dc'], n=4)}): a pattern.", figs, series)
    return Outcome("6", NAMES["6"], "confirmed",
                   f"The quantiser input fills the space round zero, over {_PT.GAP_NEIGHBOURS} values or more, in all "
                   f"{ns} slices of a DC swept from {_X.num(-p.highest_amp, n=3)} to {_X.num(p.highest_amp, n=3)} of "
                   f"full modulation: no band round zero.", figs, series)


# --- Check 7: the counts over a long run -----------------------------------------------------------------------------

def steady_growth(trace: np.ndarray) -> Optional[Dict[str, Any]]:
    """[design 15.2] "any steady growth" of the filter state: the trace (largest state per block) after its start-up cut
    into GROWTH_SEGMENTS; steady growth when each segment's largest value is above the one before and the last is
    GROWTH_FACTOR or more times the first. None when the trace is too short to tell."""
    t = np.asarray(trace, dtype=float)
    skip = int(math.ceil(len(t) * GROWTH_SKIP_SHARE))
    t = t[skip:]
    if len(t) < GROWTH_SEGMENTS:
        return None
    segs = np.array_split(t, GROWTH_SEGMENTS)
    m = np.array([float(np.max(s)) for s in segs])
    rising = bool(np.all(np.diff(m) > 0))
    factor = float(m[-1] / m[0]) if m[0] > 0 else math.inf
    return {"segmentMax": [float(v) for v in m], "rising": rising, "factor": factor,
            "growth": bool(rising and factor >= GROWTH_FACTOR)}


def long_run_samples(rate: int, quick: bool = False) -> int:
    """Check 7's run: CHECK7_SECONDS at every rate (the length the profiles were measured over), the quick form's
    QUICK samples in tests."""
    return QUICK["samples7"] if quick else int(round(CHECK7_SECONDS * int(rate)))


def check7_counts(profile, quick: bool = False, *, dc: Optional[float] = None,
                  samples: Optional[int] = None) -> Outcome:
    """[design 5.5, check 7, 15.2]. A long run at the highest level (a CHECK7_TONE_HZ sine faded in over DSD_FADE_S, or
    a DC when asked): clips per state, quantiser overloads, the largest filter state, a void run (an early integrator
    clipped), the watch (MOD_STATE_WATCH_TIMES times the profile's largest state at its highest level) and steady
    growth. Failed (unstable) on a state gone to infinity or to not a number, a void run, a state over the watch or
    steady growth; confirmed otherwise."""
    p = _profile(profile)
    rate = int(p.rate)
    n = int(samples) if samples else long_run_samples(rate, quick)
    fade = min(int(round(_T.DSD_FADE_S * rate)), n // 8)
    # the input, made in place (no second array of its length): the run is as long at every rate as the profiles'
    # highest levels were measured over
    up = 0.5 - 0.5 * np.cos(np.pi * np.arange(fade) / fade) if fade > 0 else np.zeros(0)
    if dc is None:
        what = f"a {_X.num(CHECK7_TONE_HZ, 'Hz')} sine at {_X.num(p.highest_db_sacd, 'dB SA-CD', signed=True)}"
    else:
        what = f"a DC of {_X.num(float(dc), n=3)} of full modulation"

    def source(start: int, stop: int) -> np.ndarray:
        x = np.arange(start, stop, dtype=np.float64)
        if dc is None:
            x *= 2.0 * np.pi * CHECK7_TONE_HZ / rate
            np.sin(x, out=x)
            x *= p.highest_amp * _half(p)
        else:
            x.fill(float(dc) * _half(p))
        if start < fade:
            x[:fade - start] *= up[start:stop]
        return x
    if n <= LONG_RUN_MAX_SAMPLES:
        r = modulate(source(0, n), p.loop, _dither(p, 700))
    else:
        if not isinstance(p.loop, ChainLoop):
            raise ValueError(f"a run of {n} samples is longer than check 7 holds in memory ({LONG_RUN_MAX_SAMPLES}), "
                             f"and only a chain loop goes on from piece to piece")
        r = _PC.modulate(source, n, p.loop, _dither(p, 700), keep_bits=False,
                         piece=min(_PC.PIECE_SAMPLES, LONG_RUN_MAX_SAMPLES))
    early = [int(v) for v in r.clips[:p.early]]
    void = bool(any(v > 0 for v in early))
    base = float(p.max_state) if (p.max_state and math.isfinite(p.max_state) and p.max_state > 0) else None
    limit = _T.MOD_STATE_WATCH_TIMES * base if base is not None else None
    watch_ok = None if limit is None else bool(r.max_state <= limit)
    gr = steady_growth(r.state_trace_max) if r.state_trace_max is not None else None
    # a state gone to infinity or to not a number (which the loops keep as infinity) is a loop that ran away,
    # whatever the watch and the growth rule say (the program's own rule)
    runaway = bool(not math.isfinite(r.max_state) or (r.state_trace_max is not None
                                                       and not np.all(np.isfinite(r.state_trace_max))))
    secs = n / float(rate)
    figs = {"samples": n, "seconds": secs, "input": "dc" if dc is not None else "sine", "dc": dc,
            "levelDbSacd": None if dc is not None else p.highest_db_sacd, "clips": [int(v) for v in r.clips],
            "earlyStates": int(p.early), "void": void, "overloads": int(r.overloads),
            "overloadsPerS": r.overloads / secs, "maxState": float(r.max_state), "qMax": float(r.q_max),
            "watchBase": base, "watchLimit": limit, "watchOk": watch_ok,
            "stateOverBase": (float(r.max_state) / base) if base else None, "growth": gr, "runaway": runaway}
    unstable = []
    if runaway:
        unstable.append("the filter's state went to infinity or to not a number")
    if void:
        unstable.append(f"an early integrator clipped ({sum(early)} clips on states 1 to {p.early})")
    if watch_ok is False and not runaway:
        unstable.append(f"the largest state {_X.num(r.max_state)} went over the watch ({_X.num(limit)})")
    if gr is not None and gr["growth"]:
        unstable.append(f"the state grew steadily (by {_X.num(gr['factor'])} times over the run)")
    counts = (f"{sum(int(v) for v in r.clips)} clips, {r.overloads} quantiser overloads, largest state "
              f"{_X.num(r.max_state)}")
    if unstable:
        return Outcome("7", NAMES["7"], "failed",
                       f"Unstable over {_X.num(secs, 's')} of {what}: " + "; ".join(unstable) + f" ({counts}).", figs)
    if watch_ok is None or gr is None:
        return Outcome("7", NAMES["7"], "cannot tell",
                       f"Over {_X.num(secs, 's')} of {what}: {counts}; "
                       + ("there is no measured largest state to watch against." if watch_ok is None else
                          "the run is too short to judge growth."), figs)
    return Outcome("7", NAMES["7"], "confirmed",
                   f"Stable over {_X.num(secs, 's')} of {what}: {counts} ({_X.num(figs['stateOverBase'])} times the "
                   f"largest seen at the highest level; the watch is at {_X.num(_T.MOD_STATE_WATCH_TIMES)} times), "
                   f"no early clip, no steady growth.", figs)


# --- Check 8: acceptance ---------------------------------------------------------------------------------------------

def check8_acceptance(profile, quick: bool = False) -> Outcome:
    """[design 5.5, check 8] and the plain profiles' rules: the noise transfer function accepted
    (dac.dsd.ntf.accept_loop: leading coefficient 1, poles inside, zeros on or inside, mean log magnitude zero
    [Gerzon & Craven 1989, Theorem 1, p.6]) and a zero exactly at DC [design 5.5; Vanderkooy & Lipshitz I p.8]."""
    p = _profile(profile)
    ok, reasons = _N.accept_loop(p.loop)
    zeros, poles, lead = _N.ntf_zpk(p.loop)
    pole_max = float(np.max(np.abs(poles))) if len(poles) else None
    if pole_max is not None and pole_max >= 1.0 - _N.UNIT_CIRCLE_TOL:
        # refused for its poles: the response on the unit circle (at DC, or over the grid) may not exist (a pole on
        # the circle makes it singular), so the refusal is the outcome and nothing past it is evaluated
        figs = {"accepted": bool(ok), "reasons": list(reasons), "dcZero": None, "leading": float(lead),
                "zerosMaxRadius": float(np.max(np.abs(zeros))) if len(zeros) else None,
                "polesMaxRadius": pole_max, "meanLogNtf": _N.mean_log_ntf(zeros, poles, lead),
                "order": order(p.loop), "hinf": None}
        return Outcome("8", NAMES["8"], "failed", "The noise transfer function is refused: " + "; ".join(reasons) + ".",
                       figs)
    dc0 = _N.has_dc_zero(p.loop)
    f = np.linspace(0.0, p.rate / 2.0, 4097)
    hinf = float(np.max(np.abs(_N.ntf_of(p.loop, f, p.rate))))
    figs = {"accepted": bool(ok), "reasons": list(reasons), "dcZero": bool(dc0), "leading": float(lead),
            "zerosMaxRadius": float(np.max(np.abs(zeros))) if len(zeros) else None,
            "polesMaxRadius": float(np.max(np.abs(poles))) if len(poles) else None,
            "meanLogNtf": _N.mean_log_ntf(zeros, poles, lead), "order": order(p.loop), "hinf": hinf}
    why = list(reasons) + ([] if dc0 else ["it has no zero exactly at DC"])
    if why:
        return Outcome("8", NAMES["8"], "failed", "The noise transfer function is refused: " + "; ".join(why) + ".",
                       figs)
    return Outcome("8", NAMES["8"], "confirmed",
                   f"The noise transfer function (order {figs['order']}) is accepted: leading coefficient 1, poles "
                   f"inside the unit circle (largest radius {_X.num(figs['polesMaxRadius'], n=4)}), zeros on or inside "
                   f"it, mean log magnitude zero, and a zero exactly at DC; its largest gain is {_X.num(hinf)}.",
                   figs)


# --- Cross-checks ----------------------------------------------------------------------------------------------------

def ntf_at_gain(loop, f, rate: float, gain: float) -> np.ndarray:
    """The loop's noise transfer function with its quantiser at an effective gain k: 1 / (1 + k L), L = 1 / NTF - 1
    the loop filter (k 1 is the NTF as designed). The quantiser's gain as a model of a 1-bit loop is Vanderkooy and
    Lipshitz's [Vanderkooy & Lipshitz III §2]; this form of it is the program's own."""
    n1 = _N.ntf_of(loop, f, rate)
    return 1.0 / (1.0 + float(gain) * (1.0 / n1 - 1.0))


def _shape_integral(loop, rate: float, gain: float, lo: float, hi: float) -> float:
    """The integral of |NTF_k|^2 from lo to hi (Hz): Gauss-Legendre on a log grid, since the band's zeros make it vary
    over many decades (standard numerics)."""
    nodes, weights = np.polynomial.legendre.leggauss(64)
    edges = np.geomspace(max(float(lo), 1e-3), float(hi), 65)
    tot = 0.0
    for a, b in zip(edges[:-1], edges[1:]):
        f = 0.5 * (b - a) * (nodes + 1.0) + a
        tot += 0.5 * (b - a) * float(np.sum(weights * np.abs(ntf_at_gain(loop, f, rate, gain)) ** 2))
    return tot


def noise_model(p: _P.Profile, bits: np.ndarray, level_db: Optional[float]) -> Dict[str, Any]:
    """[design 5.5]'s model of the in-band noise, after Harpe, Reefman and Janssen (AES paper 5845, 2003, §3.1, eqs.
    7-16): the output's noise is a white density shaped by the loop filter, out of a total fixed by the level. For a
    plain loop (the source's is a trellis loop, whose shape is 1 / |H|^2 with no quantiser gain) the shape is |NTF_k|^2,
    the noise transfer function at the 1-bit quantiser's effective gain k, which falls as the level rises: so k and the
    density are read from the stream's own spectrum between NOISE_FIT_HZ (out of the band, beside it), as the shape that
    fits it best over NOISE_FIT_BANDS sub-bands, and the in-band noise is that density times |NTF_k|^2 integrated over
    the band. The fit's scatter (its RMS in dB over the sub-bands) says how far the stream's noise is shaped as the
    declared loop's.

    Beside it, for the record, the source's own eq. 16 with k as fitted: P_N = (1 - A^2 / 2 - P_r) times the band's
    share of |NTF_k|^2, P_r the power within HALF_RATE_SHARE of half the rate over what the shape puts there. For a
    plain loop much of the output's power near half the rate is not shaped noise, and eq. 16 reads several dB off;
    it is not judged."""
    rate = float(p.rate)
    ab = _F.above_band_spectrum(bits, int(p.rate))
    lo, hi = NOISE_FIT_HZ
    edges = np.geomspace(lo, hi, NOISE_FIT_BANDS + 1)
    fc, dens = [], []
    share = _median_share(ab.effective_averages)
    for a, b in zip(edges[:-1], edges[1:]):
        sel = (ab.f >= a) & (ab.f < b)
        if np.count_nonzero(sel) < 3:
            continue
        dens.append(float(np.median(ab.pwr[sel])) / share / ab.bin_hz)
        fc.append(math.sqrt(a * b))
    fc, dens = np.array(fc), np.array(dens)
    out = {"fitHz": [lo, hi], "fitBands": int(len(fc)), "gain": None, "fitRmsDb": None, "predictedDbSacd": None,
           "gainAtEdge": None, "sourceEq16DbSacd": None, "residualNearHalfRate": None}
    if len(fc) < 3 or not np.all(dens > 0):
        return out
    ld = np.log(dens)

    def scatter(lk):
        lr = ld - np.log(np.abs(ntf_at_gain(p.loop, fc, rate, math.exp(lk))) ** 2)
        return float(np.var(lr)), float(np.mean(lr))

    grid = np.linspace(math.log(GAIN_RANGE[0]), math.log(GAIN_RANGE[1]), 241)
    vals = [scatter(g)[0] for g in grid]
    j = int(np.argmin(vals))
    a_, b_ = grid[max(0, j - 1)], grid[min(len(grid) - 1, j + 1)]
    for _ in range(60):                                  # golden section between the grid's neighbours (standard)
        c1, c2 = b_ - 0.618034 * (b_ - a_), a_ + 0.618034 * (b_ - a_)
        if scatter(c1)[0] < scatter(c2)[0]:
            b_ = c2
        else:
            a_ = c1
    lk = 0.5 * (a_ + b_)
    var, mean = scatter(lk)
    k = math.exp(lk)
    w = math.exp(mean)
    band = _shape_integral(p.loop, rate, k, BAND_HZ[0], BAND_HZ[1])
    pred = w * band
    out.update({"gain": k, "fitRmsDb": 10.0 / math.log(10.0) * math.sqrt(var), "predictedDbSacd": _F.db_sacd(pred),
                "gainAtEdge": bool(j in (0, len(grid) - 1)), "densityDbSacdHz": _F.db_sacd(w)})
    amp = 0.0 if level_db is None else _L.amp_of_sacd(float(level_db))
    total = _shape_integral(p.loop, rate, k, 1e-3, rate / 2.0)
    top_lo = (1.0 - HALF_RATE_SHARE) * rate / 2.0
    p_top = float(np.sum(ab.pwr[ab.f >= top_lo]))
    p_r = p_top - w * _shape_integral(p.loop, rate, k, top_lo, rate / 2.0)
    eq16 = (1.0 - amp * amp / 2.0 - p_r) * band / total
    out.update({"residualNearHalfRate": p_r, "sourceEq16DbSacd": _F.db_sacd(eq16) if eq16 > 0 else None})
    return out


def cross_checks(profile, quick: bool = False, *, dcs: Optional[Sequence[float]] = None) -> Outcome:
    """[design 5.5 "Cross-checks"]. (a) At -60 dB SA-CD, 0 dB SA-CD and the highest level, the in-band noise against
    the model (noise_model): within NOISE_MODEL_TOL_DB, with the stream's noise shaped as the loop's within
    NOISE_FIT_TOL_DB and the quantiser's gain found inside GAIN_RANGE; failed otherwise. (b) The signal to noise
    against dac.dsd.ntf.linear_ceiling_db for the loop's order, rate and band at the tone's amplitude [Reiss 2008, eq.
    20, 24, 26]: the pure differencing shaper's figure, a reference and not a bound on every loop of that order
    (under the same model, zeros spread over the band give more: 183.7 dB against 165.8 dB at fifth order, DSD64,
    20 kHz, the program's own computation), so a figure above it says cannot tell, never failed. (c) For check 1's
    DCs, the stream's mean equal to the DC asked within MEAN_TOL [Reiss 2008, eq. 31, 32; Reefman et al. 2003, eq. 8]; a DC above the profile's highest level that misses it says cannot tell (as
    check 1)."""
    p = _profile(profile)
    periods = QUICK["periods_x"] if quick else CROSS_PERIODS
    nm = QUICK["mean_x"] if quick else int(round(CROSS_MEAN_SECONDS * p.rate))
    lv = sorted({float(v) for v in CROSS_LEVELS_DB if v <= p.highest_db_sacd + 1e-9} | {float(p.highest_db_sacd)})
    nh, _ = _band_count(p, periods)
    k = order(p.loop)
    model_rows, ceiling_rows = [], []
    for i, L in enumerate(lv):
        x = _tone(p, L, periods)
        dith = _dither(p, 800 + i)
        r = modulate(x, p.loop, dith)
        rec, fo = _decimated_record(r.bits, p, periods)
        ib = _in_band(rec, fo, periods, len(lv) * nh, shape=_shape_of(p))
        nz = _F.db_sacd(ib["noisePower"])
        tone = _F.db_sacd(ib["tonePower"])
        mdl = noise_model(p, r.bits[SETTLE_PERIODS * _tone_period(p):], L)
        diff = None if (nz is None or mdl["predictedDbSacd"] is None) else mdl["predictedDbSacd"] - nz
        ok = (diff is not None and abs(diff) <= NOISE_MODEL_TOL_DB and mdl["fitRmsDb"] <= NOISE_FIT_TOL_DB
              and not mdl["gainAtEdge"])
        model_rows.append({"levelDbSacd": L, "noiseDbSacd": _r(nz), "modelDbSacd": _r(mdl["predictedDbSacd"]),
                           "differenceDb": _r(diff), "quantiserGain": _r(mdl["gain"], 4),
                           "fitRmsDb": _r(mdl["fitRmsDb"]), "gainAtEdge": mdl["gainAtEdge"],
                           "densityDbSacdHz": _r(mdl.get("densityDbSacdHz")),
                           "sourceEq16DbSacd": _r(mdl["sourceEq16DbSacd"]),
                           "residualNearHalfRate": _r(mdl["residualNearHalfRate"], 5),
                           "ok": None if diff is None else bool(ok)})
        amp = _L.amp_of_sacd(L)
        ceil = _N.linear_ceiling_db(k, int(p.rate), BAND_HZ[1], amp)
        snr = None if (tone is None or nz is None) else tone - nz
        ceiling_rows.append({"levelDbSacd": L, "snrDb": _r(snr), "ceilingDb": _r(ceil),
                             "under": None if snr is None else bool(snr < ceil)})
    vals = list(dc_values(p) if dcs is None else dcs)
    mean_rows = []
    for i, dc in enumerate(vals):
        r = modulate(np.full(nm, float(dc) * _half(p)), p.loop, _dither(p, 900 + i))
        mean = float(2.0 * np.mean(r.bits) - 1.0)
        mean_rows.append({"dc": float(dc), "meanDc": mean, "error": mean - float(dc), "samples": nm,
                          "ok": bool(abs(mean - float(dc)) <= MEAN_TOL),
                          "aboveHighest": bool(abs(float(dc)) > p.highest_amp + 1e-12)})
    w_model = ("cannot tell" if any(rw["ok"] is None for rw in model_rows) else
               "failed" if not all(rw["ok"] for rw in model_rows) else "confirmed")
    # above the pure differencing reference is no fault by itself (see (b)): it can't be judged from that model
    w_ceiling = "cannot tell" if any(not rw["under"] for rw in ceiling_rows) else "confirmed"
    w_mean = ("failed" if not all(rw["ok"] for rw in mean_rows if not rw["aboveHighest"]) else
              "cannot tell" if not all(rw["ok"] for rw in mean_rows) else "confirmed")
    figs = {"model": {"word": w_model, "levels": model_rows, "tolDb": NOISE_MODEL_TOL_DB, "fitTolDb": NOISE_FIT_TOL_DB,
                      "fitHz": list(NOISE_FIT_HZ)},
            "ceiling": {"word": w_ceiling, "levels": ceiling_rows, "order": k, "bandHz": BAND_HZ[1]},
            "mean": {"word": w_mean, "dcs": mean_rows, "tol": MEAN_TOL}}
    word = worst([w_model, w_ceiling, w_mean])
    worst_model = max((abs(rw["differenceDb"]) for rw in model_rows if rw["differenceDb"] is not None), default=None)
    worst_fit = max((rw["fitRmsDb"] for rw in model_rows if rw["fitRmsDb"] is not None), default=None)
    worst_mean = max(abs(rw["error"]) for rw in mean_rows) if mean_rows else None
    best_margin = min((rw["ceilingDb"] - rw["snrDb"] for rw in ceiling_rows if rw["snrDb"] is not None),
                      default=None)
    over = [rw["dc"] for rw in mean_rows if rw["aboveHighest"] and not rw["ok"]]
    detail = (f"In-band noise against the loop's model: {w_model} (largest difference {_X.num(worst_model, 'dB')}, "
              f"tolerance {_X.num(NOISE_MODEL_TOL_DB, 'dB')}; the noise shaped as the loop's within "
              f"{_X.num(worst_fit, 'dB')} RMS, tolerance {_X.num(NOISE_FIT_TOL_DB, 'dB')}); signal to noise under the "
              f"order-{k} pure differencing shaper's (a reference: a loop with its zeros spread over the band can "
              f"pass it): {w_ceiling} ("
              + (f"closest {_X.num(best_margin, 'dB')} under it" if best_margin is None or best_margin >= 0 else
                 f"up to {_X.num(-best_margin, 'dB')} above it")
              + f"); the stream's mean "
              f"equal to the DC asked: {w_mean} (largest error {_X.num(worst_mean)} of full modulation over "
              f"{nm} samples"
              + (f"; DC {', '.join(_X.num(v, n=4) for v in over)}, above the profile's highest level, missed it"
                 if over else "") + ").")
    return Outcome("cross", NAMES["cross"], word, detail, figs)


# --- All of them -----------------------------------------------------------------------------------------------------

CHECKS = {"1": check1_no_repetition, "2": check2_idle_tone, "3": check3_level_sweep, "4": check4_noise_vs_level,
          "5": check5_error_waveform, "6": check6_quantiser_vs_dc, "7": check7_counts, "8": check8_acceptance,
          "cross": cross_checks}


def run_all(profile, quick: bool = False, *, only: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Every check of [design 5.5] on a profile (a Profile, or (name, rate)): {"profile", "rate", "quick", "word" (the
    worst), "words" {key: word}, "outcomes" [Outcome]}. quick: the short forms (tests); otherwise the full forms."""
    p = _profile(profile)
    keys = list(KEYS if only is None else only)
    outs = []
    for k in keys:
        if k not in CHECKS:
            raise ValueError(f"a check is one of {', '.join(KEYS)}, not {k!r}")
        outs.append(CHECKS[k](p, quick))
    words = {o.key: o.word for o in outs}
    return {"profile": p.name, "rate": int(p.rate), "quick": bool(quick), "word": worst(list(words.values())),
            "words": words, "outcomes": outs}


def to_json(result: Dict[str, Any]) -> Dict[str, Any]:
    """run_all's result as JSON."""
    d = {k: v for k, v in result.items() if k != "outcomes"}
    d["outcomes"] = [o.to_json() for o in result["outcomes"]]
    return d


# --- The profiles' own record (a full run's words, remade by the scripts in scripts/dac_profiles/) -------------------

PROFILE_CHECKS_DATE = "24 November 2026; above DSD256, 31 December 2026"
PROFILE_CHECKS_HOW = ("The full forms (run_all(profile, quick=False)), one process each, on the compiled loop and the "
                      "reference. The twelve profiles to DSD256: first on 23 November, after the DSD128 and DSD256 quiet "
                      "loops were given a quarter step of dither and measured again, and again on 24 November, "
                      "after that day's changes to checks 1 to 8, the cross-checks and the profiles' measured "
                      "levels. The second run gave every word and finding below (check 1's findings on the quiet "
                      "DSD64 loops are its own, with every stretch's span and the range of their spacings) but one: "
                      "check 3 on the quiet DSD128 loop of the 48 kHz family found one line, one bin under the "
                      "tone's 10th harmonic (14976.6 Hz, a tone at −50 dB SA-CD, 14.3 dB over the floor). It was "
                      "the harmonic's own wander over the record, left beside its bin where the loop's noise is "
                      "lowest (its zero at 14.8 kHz), not a pattern: a record 8 times as long of the same run shows "
                      "no line there. Check 3 now leaves out the bin either side of each harmonic, where no repeat "
                      "of up to 32 periods puts a line, and its full form, run again on all twelve, gives the "
                      "words below. Every profile at DSD128 and DSD256, and the high-level DSD64 loop of the 48 kHz "
                      "family, passes all of them as recorded. The two quiet DSD64 loops (0.1 step of dither) and "
                      "the high-level DSD64 loop of the 44.1 kHz family (0.15 step) do not: check 3 finds odd "
                      "harmonics of a tone "
                      "between about −60 and −25 dB SA-CD (the idle tone swept by the signal) over the "
                      "floor and over their levels at higher levels, and the in-band noise at −60 dB SA-CD is "
                      "not shaped as the loop's (the cross-check's fit); both go with a quarter step of dither "
                      "[1-bit N], which these filters do not bear at the levels 5.5 asks of them. Check 1 cannot tell "
                      "on the quiet DSD64 loops: at DC 0.7, above their highest level, they go unstable and repeat. "
                      "The eight profiles above DSD256 were checked the same way on 31 December, checks 3 and 5 with "
                      "a deeper decimator (CHECK3_REJECT_DB), because what the other one folds into the band is over "
                      "these loops' noise at their zeros, and check 6 on records twice as many samples long at DSD512 "
                      "and four times at DSD1024 (check6_samples), so that each step is held as long as at DSD256. "
                      "Check 2 cannot tell on any of the eight: with a "
                      "quarter step of dither the idle tone's line is under the noise of the run at every DC. "
                      "Check 5 fails on the high-level DSD1024 loop of the 44.1 kHz family, by one lag a little over "
                      "the limit in one of its three records. That limit was worked out for one false alarm in 1000 "
                      "records, and white noise goes over it in about 7 of 1000 (CHECK5_NOISE_OVER). The word stands "
                      "as the check gave it, and its finding gives the counts. The other checks confirm all eight.")
PROFILE_CHECKS: Dict[Tuple[str, int], Dict[str, str]] = {
    ('quiet', 2822400): {'1': 'cannot tell', '2': 'confirmed', '3': 'failed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'failed'},
    ('quiet', 3072000): {'1': 'cannot tell', '2': 'confirmed', '3': 'failed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'failed'},
    ('quiet', 5644800): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('quiet', 6144000): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('quiet', 11289600): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('quiet', 12288000): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 2822400): {'1': 'confirmed', '2': 'confirmed', '3': 'failed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'failed'},
    ('high-level', 3072000): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 5644800): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 6144000): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 11289600): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 12288000): {'1': 'confirmed', '2': 'confirmed', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('quiet', 22579200): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('quiet', 24576000): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('quiet', 45158400): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('quiet', 49152000): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 22579200): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 24576000): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 45158400): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'failed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
    ('high-level', 49152000): {'1': 'confirmed', '2': 'cannot tell', '3': 'confirmed', '4': 'confirmed',
        '5': 'confirmed', '6': 'confirmed', '7': 'confirmed', '8': 'confirmed', 'cross': 'confirmed'},
}

# What was measured beside the full run about a finding, 31 December 2026: said after the check's own words in
# PROFILE_FINDINGS. The other ditherings are other seeds at the same level and length, on the Linux machine.
PROFILE_FINDINGS_MORE: Dict[Tuple[Tuple[str, int], str], str] = {
    (("high-level", 45158400), "5"):
        "With 1000 other ditherings at 0 dB SA-CD, 2 records went over the limit, each at another lag (1364 and 1479); "
        "with 1000 each, 5 did on the high-level loop at 49152000 Hz and 6 on the one at 11289600 Hz. White noise goes "
        "over it in 282 of 40,000 records (7 in 1000).",
}

# Every word but confirmed in PROFILE_CHECKS, with what the full run saw, and what PROFILE_FINDINGS_MORE adds to it.
PROFILE_FINDINGS: Dict[Tuple[Tuple[str, int], str], str] = {
    (('quiet', 2822400), '1'):
        "No repetition of 512 bits or less on the DC inputs within the profile's highest level; above it "
        '(peak 0.629 of full modulation): DC 0.7: the loop went unstable (an early integrator clipped '
        '6253673 times); a 160-bit cycle from sample 35473 for 2786927 bits (1 stretch), a comb at 17.6 kHz; '
        'an empty gap round zero in the quantiser input (1650 samples expected in it). Whether the profile '
        'must hold that DC is not settled. The gap was read on the reference loop over at most 0.743 s of '
        'each run.',
    (('quiet', 2822400), '3'):
        'Harmonics 3, 5, 7, 9, 11, 13 of a low tone stand over the floor (up to −130 dB SA-CD, tones from −57 '
        'to −26 dB SA-CD) and are larger there than at higher levels: harmonic 3 larger at −56 dB SA-CD than '
        'at −44 dB SA-CD.',
    (('quiet', 2822400), 'cross'):
        "In-band noise against the loop's model: failed (largest difference 0.35 dB, tolerance 1 dB; the "
        "noise shaped as the loop's within 2.27 dB RMS, tolerance 0.6 dB); signal to noise under the order-7 "
        "pure differencing shaper's (a reference: a loop with its zeros spread over the band can pass it): "
        "confirmed (closest 90 dB under it); the stream's mean equal to the DC asked: confirmed "
        '(largest error 0.00000921 of full modulation over 2822400 samples).',
    (('quiet', 3072000), '1'):
        "No repetition of 512 bits or less on the DC inputs within the profile's highest level; above it "
        '(peak 0.667 of full modulation): DC 0.7: the loop went unstable (an early integrator clipped '
        '5271598 times); a 167-bit cycle from sample 701426 to sample 3072000, the longest from sample '
        '709423 for 808 bits (4216 stretches, recurring every 497 to 1000 bits), a comb at 18.4 kHz; a '
        '333-bit cycle from sample 709757 to sample 3068897, the longest from sample 709757 for 1140 bits '
        '(525 stretches, recurring every 1000 to 21500 bits), a comb at 9.23 kHz; a 500-bit cycle from '
        'sample 701426 to sample 3072000, the longest from sample 823590 for 21474 bits (419 stretches, '
        'recurring every 1500 to 21500 bits), a comb at 6.14 kHz. Whether the profile must hold that DC is '
        'not settled. The gap was read on the reference loop over at most 0.683 s of each run.',
    (('quiet', 3072000), '3'):
        'Harmonics 3, 5, 7, 9, 11, 13 of a low tone stand over the floor (up to −130 dB SA-CD, tones from −57 '
        'to −25 dB SA-CD) and are larger there than at higher levels: harmonic 3 larger at −55 dB SA-CD than '
        'at −44 dB SA-CD.',
    (('quiet', 3072000), 'cross'):
        "In-band noise against the loop's model: failed (largest difference 0.382 dB, tolerance 1 dB; the "
        "noise shaped as the loop's within 2.27 dB RMS, tolerance 0.6 dB); signal to noise under the order-7 "
        "pure differencing shaper's (a reference: a loop with its zeros spread over the band can pass it): "
        "confirmed (closest 94.5 dB under it); the stream's mean equal to the DC asked: confirmed "
        '(largest error 0.000000000000000111 of full modulation over 3072000 samples).',
    (('high-level', 2822400), '3'):
        'Harmonics 3, 5, 7, 9, 11, 13 of a low tone stand over the floor (up to −110 dB SA-CD, tones from −51 '
        'to −37 dB SA-CD) and are larger there than at higher levels: harmonic 3 larger at −49 dB SA-CD than '
        'at −45 dB SA-CD.',
    (('high-level', 2822400), 'cross'):
        "In-band noise against the loop's model: failed (largest difference 0.187 dB, tolerance 1 dB; the "
        "noise shaped as the loop's within 0.698 dB RMS, tolerance 0.6 dB); signal to noise under the order-5 "
        "pure differencing shaper's (a reference: a loop with its zeros spread over the band can pass it): "
        "confirmed (closest 61.6 dB under it); the stream's mean equal to the DC asked: confirmed "
        '(largest error 0.000000354 of full modulation over 2822400 samples).',
    (('quiet', 22579200), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −35.8 dB SA-CD; DC "
        '0.5: under −36.7 dB SA-CD; DC −0.125: under −35.4 dB SA-CD; DC 0.0009766: under −35.4 dB SA-CD), so '
        'no line of it was placed; no line lies away from a prediction.',
    (('quiet', 24576000), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −35.8 dB SA-CD; DC "
        '0.5: under −36.8 dB SA-CD; DC −0.125: under −35.5 dB SA-CD; DC 0.0009766: under −35.5 dB SA-CD), so '
        'no line of it was placed; no line lies away from a prediction.',
    (('quiet', 45158400), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −39 dB SA-CD; DC 0.5:"
        ' under −40 dB SA-CD; DC −0.125: under −38.7 dB SA-CD; DC 0.0009766: under −38.7 dB SA-CD), so no '
        'line of it was placed; no line lies away from a prediction.',
    (('quiet', 49152000), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −39 dB SA-CD; DC 0.5:"
        ' under −40.1 dB SA-CD; DC −0.125: under −38.8 dB SA-CD; DC 0.0009766: under −38.8 dB SA-CD), so no '
        'line of it was placed; no line lies away from a prediction.',
    (('high-level', 22579200), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −35.8 dB SA-CD; DC "
        '0.5: under −36.8 dB SA-CD; DC −0.125: under −35.6 dB SA-CD; DC 0.0009766: under −35.6 dB SA-CD), so '
        'no line of it was placed; no line lies away from a prediction.',
    (('high-level', 24576000), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −35.9 dB SA-CD; DC "
        '0.5: under −36.9 dB SA-CD; DC −0.125: under −35.7 dB SA-CD; DC 0.0009766: under −35.7 dB SA-CD), so '
        'no line of it was placed; no line lies away from a prediction.',
    (('high-level', 45158400), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −39 dB SA-CD; DC 0.5:"
        ' under −40 dB SA-CD; DC −0.125: under −38.7 dB SA-CD; DC 0.0009766: under −38.8 dB SA-CD), so no '
        'line of it was placed; no line lies away from a prediction.',
    (('high-level', 45158400), '5'):
        "The error with 0 dB SA-CD: peak-to-peak over RMS 18.7 dB against noise's 18.5 dB, its "
        "autocorrelation off noise's by up to 0.0216, at lag 1423 (limit 0.0212). "
        'With 1000 other ditherings at 0 dB SA-CD, 2 '
        'records went over the limit, each at another lag (1364 and 1479); with 1000 each, 5 did on the '
        'high-level loop at 49152000 Hz and 6 on the one at 11289600 Hz. White noise goes over it in 282 of '
        '40,000 records (7 in 1000).',
    (('high-level', 49152000), '2'):
        "The idle tone's line near half the rate was not seen at any DC (DC 0.25: under −39.1 dB SA-CD; DC "
        '0.5: under −40.1 dB SA-CD; DC −0.125: under −38.8 dB SA-CD; DC 0.0009766: under −38.8 dB SA-CD), so '
        'no line of it was placed; no line lies away from a prediction.',
}
