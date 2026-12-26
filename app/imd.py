"""Intermodulation distortion: two tones at once, and the products a nonlinear device makes between them, which a
single tone's harmonics can miss (they fall where nothing else does, often inside the band).

  SMPTE (RP120)  60 Hz + 7 kHz, 4:1    the sidebands 7 kHz ± n x 60 Hz out to about ±750 Hz, as Audio Precision's SMPTE
                                       reads them (n = 1..12, orders 2-13; n = 1..14 or 15 with a 50 Hz low tone, as it
                                       plays on the bins), against the 7 kHz tone; imd.maxOrder "RP 120 (to 400 Hz)" reads
                                       the pairs to 400 Hz that RP 120-2005 gives its meter (orders 2-7 at 60 Hz)
  DIN (45403)    250 Hz + 8 kHz, 4:1   the same, around 8 kHz, its first two sideband pairs (d2 and d3)
  CCIF (ITU-R)   19 + 20 kHz, 1:1      d2 at 1 kHz (f2 - f1) and d3 at 18 and 21 kHz (2f1 - f2, 2f2 - f1), against both
                                       tones' RMS sum

Analyzers differ in two conventions, so both are settings, stored with every run and named in its results. How an
order's products add (imd.sum): "Voltages", the default, adds an order's two products as voltages and the orders as
powers: the modulation depth RP120 describes, what QuantAsylum's application does from release 1.198 and what a
demodulating analyzer reads; "Powers" adds every product as a power (3.01 dB lower for an equal pair; this app before
November 2026, QuantAsylum before 1.198). What difference products are read against (imd.ccifRef): "Both, RMS", the
default, sqrt(V1^2 + V2^2), as QuantAsylum's ITU test has it; "Both tones", V1 + V2, as Audio Precision's DFD (IEC
60268) and REW have it (3.01 dB lower; AP's CCIF is against one tone, 6.02 dB higher than that); "One tone" (3.01 dB higher). The nine products of DIM always add as powers.

The level is the composite's peak, given as the sine with the same peak (as the APx500 sets it): the ceiling is a
peak, and a two-tone signal at "0 dBV" peaks where a 0 dBV sine does. Every product is read like a harmonic, its lobe's
power less the noise beside it, and none is claimed within 6 dB of the floor (seen_gate: the gate rises with the
number of products read, the channels and the steps of a sweep, about 9 to 12 dB). IMD is the products' sum against the reference tone (each counted only
that far clear of its floor, so a clean device reads as below the noise, with a bound: the
detection threshold summed the way the reading is); d2 and d3 are the second- and third-order products alone. Both tones are bin-centred for the block.
A sweep steps the level (by the generator, or at the device's output from a probe of the gain) and can stop at an IMD
limit, as the level sweep does at THD+N.

Two more signals fill the band, more like music than two tones:

  Multitone      31 tones about a third of an octave apart, 20 Hz to 20 kHz (or 61 or 121, six or twelve to an octave:
                 imd.mtDensity), equal in level, their phases by Newman's rule
                 (crest factor 10-15 dB with the FFT size, rate and density; each run reports its own), each on a bin twice an odd
                 number (2, 6, 10 ... ). A sum or difference of two such
                 bins is a multiple of 4: the second-order products land there; three of them land on bins twice an
                 odd number again, between the tones: the third-order products. No product of any order reaches an
                 odd bin, so the odd bins hold the noise alone, read while the signal plays (Metzler, AMH p.75,
                 FASTTEST). TD+N is the gaps' mean power spread over the whole band, against the tones' total; the
                 two kinds of gap split it by order, and the odd bins say how much of it is noise. Each tone's own
                 level gives the response at a glance.
  NPR            pink noise across the band with three notches a sixth of an octave wide (250 Hz, 1 and 4 kHz): what a
                 nonlinear device puts back into them is distortion, all orders at once. The noise power ratio is the
                 noise's density beside the notch over the density inside it.

Both repeat exactly once per FFT block, and the analyzer's converters share a clock, so a rectangular window puts each
frequency in its own bin: nothing leaks from the signal into the gaps. In a sweep, "IMD" is TD+N, or -NPR at the
worst notch."""
from __future__ import annotations

import functools
import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from qa403 import measure as M
from qa403 import signals
from qa403 import sweep as SW
from qa403.acquisitions import acquiring, replaced
from qa403.errors import NotArmed

from . import engine as E
from . import idle as _idle
from . import words as W
from .settings import SCHEMA, wiring

STANDARDS = {"SMPTE": (60.0, 7000.0, 4.0), "DIN": (250.0, 8000.0, 4.0), "CCIF": (19000.0, 20000.0, 1.0),
             "DIM30": (3150.0, 15000.0, 4.0), "DIM100": (3150.0, 15000.0, 4.0)}     # a square and a sine, 4:1 peak to peak
DIM = {"DIM30": 30000.0, "DIM100": 100000.0}     # the square's single-pole roll-off
DIM_PRODUCTS = 9                                 # the sine against the square's 1st to 9th harmonic: 0.75 to 13.35 kHz
DIM_MIN_RATE = 96000
PERIODIC = ("Multitone", "NPR")      # signals that repeat once per block, read with a rectangular window
PERIODIC_SETTLE_S = 2.5              # and played at least this long before the block that is read (see acquire) ...
PERIODIC_SETTLE_CAP_S = 8.0          # ... or the unit's own settling on the range, up to this
BAND = (20.0, 20000.0)
MULTI_TONES = 31                     # Multitone at its default density, three tones to an octave over 20 Hz to 20 kHz
MT_DENSITIES = (3, 6, 12)            # imd.mtDensity: tones to an octave; three, the default, is the usual minimum for a sparse multitone
MT_OCTAVE_WORDS = {3: "a third", 6: "a sixth", 12: "a twelfth"}
NPR_NOTCHES = (250.0, 1000.0, 4000.0)
NPR_WIDTH = 1 / 6                    # octaves
NPR_MAINS_BINS = 4                   # bins either side of a mains multiple left out of a notch's power
NPR_HUM_OVER_DB = 10.0               # ... and the notch marked humIn where those bins hold this much more than the rest, and
                                     # stand clear of them by the F gate for NPR_HUM_FALSE across every notch and channel (with
                                     # one or two bins left, 10 dB alone passed on noise in one clean run in seven)
NPR_MIN_CLEAR = 4                    # a notch with fewer bins than this clear of the multiples can't have its hum told from distortion
NPR_HUM_FALSE = 0.001                # and the NPR then a bound the device's NPR lies under this often at most (npr_bound_factor)
WINDOW = "blackmanharris"
SIDEBANDS = 4                  # "4 pairs" and a pair of your own read by sidebands: f2 +/- n x f1 up to n = 4 (2nd to 5th order)
MAX_TONE_BIN_HZ = 1.5          # multitone: bins coarser than this put the lowest tones in equal steps (192 kHz on 32k: 13 tones 23.4 Hz apart)
IMD_FALSE = 0.001              # a measurement of a clean device shows a noise-made product this often, every product, channel and
                               # step of a sweep counted together (the gate is set from it per test: at 1 % a block and channel
                               # a clean default sweep showed a noise-made figure in a third to a half of runs)
SEEN = 3.0                     # a product counts when its power, the floor taken off, is at least 3 x the floor's (6 dB above), or more
                               # with eight products to read, 3 dB lets the noise pass for one too often
RANGE_DB = 0.5                 # a reading with products under the noise is a range (the seen sum to imdMax) when they can add this
                               # much or more; less, and the figure stands alone
HARMONICS_AVOIDED = 10         # a product within a lobe of m x f1 or m x f2, m up to this, is a tone's own harmonic, not IMD
NOISE_SPAN = 16                # the noise beside a product: the median of twice this many clean bins beside its lobe, at least


def _top(fs: int) -> float:
    return min(BAND[1], 0.45 * fs)


def mt_density(g: Optional[dict]) -> int:
    """Multitone: the tones to an octave imd.mtDensity asks for (3, 6 or 12; 3 where unset, as a run from before the setting)."""
    try:
        d = int((g or {}).get("mtDensity", 3))
    except (TypeError, ValueError):
        return 3
    return d if d in MT_DENSITIES else 3


MT_BY_COUNT = "Number of tones"      # imd.mtSpacing: the tones' number typed (imd.mtCount), not their density


def mt_count(g: Optional[dict]) -> Optional[int]:
    """Multitone: the number of tones imd.mtCount asks for where imd.mtSpacing is "Number of tones"; None where the
    tones are set by Tones per octave (the default, and a run from before the setting)."""
    g = g or {}
    if g.get("mtSpacing") != MT_BY_COUNT:
        return None
    try:
        return max(2, int(round(float(g.get("mtCount") or 31))))
    except (TypeError, ValueError):
        return None


def mt_tone_count(fs: int, density: int = 3, count: Optional[int] = None) -> int:
    """How many tones the multitone's targets hold: `count` where typed; else `density` to an octave from 20 Hz to the
    top of the band, both ends in (31 at three to an octave, 61 at six, 121 at twelve over 20 Hz to 20 kHz)."""
    if count:
        return int(count)
    if density == 3:
        return MULTI_TONES
    return int(round(density * math.log2(_top(fs) / BAND[0]))) + 1


def periodic_plan(std: str, fs: int, n: int, density: int = 3, count: Optional[int] = None) -> dict:
    """The bins the signal fills, and for NPR the notches: {"bins", "notches": [[centre Hz, first bin, last bin]]}.
    Multitone: `density` tones to an octave (imd.mtDensity), also given as "density". Each tone is on a bin twice an odd
    number, so two neighbours are 4 bins apart at the least: where the bins are coarser than the spacing asks (the low
    end, on a small FFT or a high rate) the lowest tones fall in equal steps of 4 bins from the sixth bin up, and the
    count stays. `count` (imd.mtCount): that many tones spread on a log scale over the same band, by the same rules, the
    plan then also given "count" (whether they fit the band: mt_most)."""
    hz = fs / n
    if std == "Multitone":
        ks, pushed = [], 0
        for f in np.geomspace(BAND[0], _top(fs), mt_tone_count(fs, density, count)):
            k = 4 * int(round((f / hz - 2) / 4)) + 2      # twice an odd number: no product of any order lands on an odd bin
            k = max(k, 6)
            if not ks or k > ks[-1]:
                ks.append(k)
            else:
                ks.append(ks[-1] + 4)
                pushed = ks[-1]
        # "pushedTo": the highest tone the coarse bins put off its own target (0 with none)
        if count:
            return {"bins": ks, "notches": [], "count": int(count), "pushedTo": pushed}
        return {"bins": ks, "notches": [], "density": int(density), "pushedTo": pushed}
    k0, k1 = int(math.ceil(BAND[0] / hz)), int(math.floor(_top(fs) / hz))
    notches = []
    out = np.ones(k1 + 1, dtype=bool)
    out[:k0] = False
    for fc in NPR_NOTCHES:
        a, b = int(math.ceil(fc * 2 ** (-NPR_WIDTH / 2) / hz)), int(math.floor(fc * 2 ** (NPR_WIDTH / 2) / hz))
        if b - a < 2:
            raise E.MeasureError(f"the FFT is too short for NPR's notch at {fc:g} Hz: choose a larger FFT size")
        notches.append([fc, a, b])
        out[a:b + 1] = False
    return {"bins": [int(k) for k in np.nonzero(out)[0]], "notches": notches}


def _mt_top_bin(fs: int, n: int) -> int:
    """The bin the band's top tone takes (periodic_plan's rule: the nearest bin twice an odd number)."""
    return max(6, 4 * int(round((_top(fs) / (fs / n) - 2) / 4)) + 2)


def _mt_fits(fs: int, n: int, count: int) -> bool:
    """Whether `count` tones placed as periodic_plan places them stay within the band: none pushed past the bin the
    band's top takes."""
    return periodic_plan("Multitone", fs, n, count=count)["bins"][-1] <= _mt_top_bin(fs, n)


MT_SHARE = 10                    # a typed multitone takes at most one in this many of the bins a tone may take in the band


@functools.lru_cache(maxsize=32)
def mt_most(fs: int, n: int) -> int:
    """The most tones a typed multitone fits at this rate and FFT size: one in MT_SHARE of the bins a tone may take in
    the band (twice an odd number, from the sixth bin to the band's top: 3413 at 48 kHz on 32k, so 341), and no more than
    periodic_plan places with the last at or under the band's top. Every such bin taken (3411 tones), the odd-order
    products land on tones: a purely cubic device read Odd orders and TD tens of dB low; at one in ten it reads within
    0.2 dB of the same device with 31 tones (tests/test_imd_mtcount_fix.py)."""
    slots = (_mt_top_bin(fs, n) - 6) // 4 + 1
    lo, hi = 2, max(2, slots // MT_SHARE)
    if not _mt_fits(fs, n, lo):
        return 0
    while lo < hi:                      # (the fit only fails past a count: more tones push the last one further up)
        mid = (lo + hi + 1) // 2
        if _mt_fits(fs, n, mid):
            lo = mid
        else:
            hi = mid - 1
    return lo


MT_TOO_MANY_WORDS = ("{count} tones don't fit between 20 Hz and {top} at this FFT size and rate: at most {most} do. More "
                     "would leave too few gaps between the tones for the distortion to be read. Choose a larger FFT size "
                     "for more, or type {most} or fewer.")


def mt_refusal(fs: int, n: int, count: Optional[int]) -> Optional[str]:
    """Why a typed number of tones can't be played (None: it can): more than mt_most fit."""
    if not count:
        return None
    most = mt_most(int(fs), int(n))
    if count <= most:
        return None
    return MT_TOO_MANY_WORDS.format(count=int(count), top=W.hz(_top(fs)), most=most)


def periodic_wave(std: str, plan: dict, n: int, seed: int = 7) -> Tuple[np.ndarray, np.ndarray]:
    """One block of the signal, peaking at 1 V, and the RMS volts each of its bins carries at that scale. Multitone:
    equal tones, phases from Newman's rule (pi k^2 / N): a crest factor of 10-14 dB with the size and rate, like music's; clip-and-restore
    rounds don't lower it for tones spread over three decades. NPR: pink noise (1/sqrt f), random phases."""
    ks = np.asarray(plan["bins"])
    mag = np.ones(len(ks)) if std == "Multitone" else 1 / np.sqrt(ks.astype(float))
    if std == "Multitone":
        i = np.arange(len(ks))
        ph = np.pi * i ** 2 / len(ks)
    else:
        ph = np.random.default_rng(seed).uniform(0, 2 * np.pi, len(ks))
    spec = np.zeros(n // 2 + 1, dtype=complex)
    spec[ks] = mag * np.exp(1j * ph)
    x = np.fft.irfft(spec, n)
    peak = signals.true_peak_of(x)                # the block repeats: its true peak, not its largest sample
    x = x / peak
    rms_bins = np.abs(np.fft.rfft(x)[ks]) / (n / 2) / np.sqrt(2)
    return x, rms_bins


MT_FALSE = 0.001                 # Multitone: a clean device shows noise-made products (a stretch's or the band's td, even or odd)
                                 # this often, every test on both channels counted together; at SEEN alone a one-bin stretch
                                 # passed noise 2 to 8 % of the time, and 19 to 47 % of clean runs showed a stretch with products
MT_NOISE_BINS = 16               # a stretch's noise is read from this many odd bins at least, its neighbours' taken in as needed


def f_tail(x: float, m: int, q: int) -> float:
    """The chance that the mean of `m` rectangular bins of noise stands `x` times the mean of `q` others or more: each
    bin's power is exponential (two degrees of freedom) and the bins of one block independent, so the ratio is F(2m, 2q),
    whose tail is sum over j < m of C(q + j - 1, j) a^q (1 - a)^j, a = q / (q + m x)."""
    if x <= 0:
        return 1.0
    m, q = max(1, int(m)), max(1, int(q))
    a = q / (q + m * x)
    la, lb = math.log(a), math.log1p(-a)
    # the binomial coefficients' logs by their running sum, as an array: a Multitone band at FFT 262144 has m near
    # 27000, and a term at a time in Python took a second or more for each gate the bisection reads
    j = np.arange(1, m, dtype=float)
    logc = np.concatenate(([0.0], np.cumsum(np.log((q + j - 1) / j))))
    return float(min(1.0, math.fsum(np.exp(logc + q * la + np.arange(m) * lb))))


@functools.lru_cache(maxsize=4096)
def f_gate(p: float, m: int, q: int) -> float:
    """The ratio of means (m bins over q bins of noise) that noise alone passes with chance `p`: f_tail's inverse."""
    lo, hi = 1.0, 2.0
    while f_tail(hi, m, q) > p and hi < 1e12:
        lo, hi = hi, hi * 2
    for _ in range(60):
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if f_tail(mid, m, q) > p else (lo, mid)
    return hi


@functools.lru_cache(maxsize=1024)
def npr_bound_factor(q: int, p: float = NPR_HUM_FALSE) -> float:
    """How many times the mean of `q` rectangular bins of noise the noise's own power per bin can be, but with chance `p`:
    the mean of q exponential bins (Gamma(q)/q) falls under 1/x of its expectation with chance p. A notch read from its
    few far bins alone gives the NPR as a bound with this margin (one bin read alone lies 30 dB under its power once in
    1000, two 13 dB under: with 1 or 2 bins the plain reading as a bound stood 20 dB over the notch's real NPR)."""
    q = max(1, int(q))

    def below(x):                                   # P(Gamma(q, 1) / q < x)
        t = q * x
        return 1.0 - math.fsum(math.exp(-t + j * math.log(t) - math.lgamma(j + 1)) for j in range(q))
    lo, hi = 1e-12, 1.0
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if below(mid) < p else (lo, mid)
    return 1.0 / lo


def _mt_gate(n_tests: int, m: int, q: int) -> float:
    """How many times the noise per bin the mean of `m` product bins must stand to count, read against `q` noise bins:
    MT_FALSE across `n_tests`, and never less than SEEN clear as before. Where SEEN clear already passes noise less
    often than that (a wide band: its F quantile is near 1), the quantile isn't sought."""
    p = round(MT_FALSE / max(1, n_tests), 15)
    if f_tail(1.0 + SEEN, int(m), int(q)) <= p:
        return 1.0 + SEEN
    return max(1.0 + SEEN, f_gate(p, int(m), int(q)))


def segments(p: np.ndarray, ks, sig: float, hz: float, channels: int = 2, hum_bins: Optional[np.ndarray] = None,
             skip: Optional[np.ndarray] = None, hum: Optional[List[Tuple[float, float]]] = None, hum_in: bool = True,
             per_tone: bool = False) -> List[dict]:
    """Multitone distortion against frequency: for each stretch between neighbouring tones, its gap bins read apart.
    Products land on the even bins (multiples of 4: even orders; twice an odd number: odd orders), the noise alone on
    the odd ones; the noise per bin is taken from the odd bins of the stretch and its two neighbours (further ones too, until
    MT_NOISE_BINS are held), and taken off. Each
    tdn and noise are the mean power per bin scaled to the stretch's whole width (as TD+N is to the band); td, even and
    odd are the products less the noise summed over the bins they can occupy (so td + noise = tdn and even + odd = td;
    scaled to the width they read 3 and 6 dB high before); against the tones' total `sig`, dB: tdn (every gap bin),
    noise, td (null unless the products' mean stands clear of the noise's by the F gate for MT_FALSE across every stretch's
    td, even and odd and the band's, on `channels`: about 18 times for one bin, never under SEEN clear), even and odd (td
    split by order; null when not clear or with no such bin). `hum_bins`: a mask of the bins a hum line that couldn't be
    taken out reaches (hum_out); a stretch holding any has td, even and odd null and "hum" true (and tdn and noise null
    too with `hum_in` false: they hold it). `skip`: a mask of bins left out of every figure (beside a hum line taken out,
    where its fit is too unsure to read products or noise); a stretch with product bins among them has td null, and even
    or odd null where it lost bins of that kind, and "hum" true (the products there aren't all read). `hum`: the hum lines taken out, [(bin, volts squared)]: with
    `hum_in` each is counted in the tdn and noise of the stretch it lies in, as TD+N counts it (a line whose level isn't
    known, volts squared None: those are then null).
    `per_tone`: each tone but the first and last read over its band from the tone before it to the tone after (its two
    stretches), against that tone's own power rather than the tones' total: the band and reference of IEC 60268-21's
    relative multi-tone distortion as Klippel's manual of it gives them (the unexcited lines from tone i-1 to tone i+1,
    over the fundamental at tone i; tdn is that figure, everything but the tones, the hum as `hum_in` says). Its tdn and
    noise are then the mean per bin times the band's gap bins, as the standard sums the lines, not scaled to its width;
    "hz" is the tone's frequency and "tone" its level (dBV). The bands overlap: they don't add up as the stretches do."""
    ks = [int(k) for k in ks]
    gaps = [np.arange(a + 1, b) for a, b in zip(ks[:-1], ks[1:])]
    # the product bins left out (beside a hum line taken out): products are summed over the bins they can occupy, and
    # those on a bin left out are lost (the stretch beside a 60 Hz line read 7 dB low), so a figure missing any is null
    lost = [g[skip[g] & (g % 2 == 0)] if skip is not None else g[:0] for g in gaps]
    if skip is not None:
        gaps = [g[~skip[g]] for g in gaps]
    quiet = [g[g % 2 == 1] for g in gaps]
    out = []

    span = 2 if per_tone else 1                                  # the stretches read together: one, or a tone's two
    reads = [(i, i + span) for i in range(len(gaps) - span + 1)]
    n_tests = (len(reads) * 3 + 3) * max(1, int(channels))      # each stretch's td, even and odd, and the band's
    for i, j in reads:
        ref = float(p[ks[i + 1]]) if per_tone else sig

        def db(v):
            return E.num(M.db_power(v / ref), 2) if v > 0 and ref > 0 else None
        g = np.concatenate(gaps[i:j])
        # the width the mean is scaled to: a stretch's whole width (so the stretches add to the band's TD+N); a tone's
        # band, the gap bins between its neighbours
        w = (ks[j] - ks[i] - 1 - (j - i - 1)) if per_tone else ks[j] - ks[i]
        a, b = max(i - 1, 0), j + 1
        while sum(len(x) for x in quiet[a:b]) < MT_NOISE_BINS and (a > 0 or b < len(quiet)):
            a, b = max(a - 1, 0), min(b + 1, len(quiet))
        q = np.concatenate(quiet[a:b])
        nq = float(p[q].mean()) if len(q) else 0.0
        # the hum lines taken out that lie in it, counted back where hum is in TD+N
        mine = [pw for nu, pw in (hum or []) if ks[i] < nu < ks[j]] if hum_in else []
        hp = sum(pw for pw in mine if pw is not None)
        ev, od = g[g % 4 == 0], g[g % 4 == 2]
        prod = np.concatenate((ev, od))
        row = {"lo": E.num(ks[i] * hz, 4), "hi": E.num(ks[j] * hz, 4),
               "hz": E.num((ks[i + 1] if per_tone else math.sqrt(ks[i] * ks[j])) * hz, 4),
               "tdn": db(float(p[g].mean()) * w + hp) if len(g) else None, "noise": db(nq * w + hp), "td": None, "even": None, "odd": None}
        if any(pw is None for pw in mine):
            row["tdn"] = row["noise"] = None              # a line in it whose level isn't known, to be counted here
        if per_tone:
            row["tone"] = E.num(M.db_power(ref), 3) if ref > 0 else None
        if hum_bins is not None and len(g) and bool(hum_bins[g].any()):
            row["hum"] = True                   # a hum line's skirt the fit couldn't take out: no products told from it here
            if not hum_in:
                row["tdn"] = row["noise"] = None          # and the hum is in what is left: not to be left out of it here
        elif len(prod):
            gone = np.concatenate(lost[i:j])
            if len(gone):
                row["hum"] = True               # products beside a hum line, on bins its fit can't read: not all told here
            mp = float(p[prod].mean())
            if mp > _mt_gate(n_tests, len(prod), len(q)) * nq and not len(gone):
                row["td"] = db((mp - nq) * len(prod))
            for key, bins, r4 in (("even", ev, 0), ("odd", od, 2)):
                if len(bins) and float(p[bins].mean()) > _mt_gate(n_tests, len(bins), len(q)) * nq and not (gone % 4 == r4).any():
                    row[key] = db(float(p[bins].sum()) - nq * len(bins))
        out.append(row)
    return out


def _peak_as_sine(X: np.ndarray, bins, n: int) -> Optional[float]:
    """dBV: the sine with the true peak of the signal on `bins` alone, rebuilt from the block's own transform (the block
    repeats, so each bin holds its tone or line exactly; the noise and the products left out). The output's peak, not
    the played crest factor added to the measured RMS: a device's phase and response change the crest factor (0.8 dB
    through a one-pole all-pass at 1 kHz)."""
    keep = np.zeros(len(X), dtype=complex)
    ks = np.asarray(bins, dtype=int)
    ks = ks[(ks > 0) & (ks < len(X))]
    keep[ks] = X[ks]
    peak = signals.true_peak_of(np.fft.irfft(keep, n))
    return M.dbv(peak / math.sqrt(2)) if peak > 0 else None


MT_HUM_FALSE = 0.001             # Multitone: a mains multiple is taken for a hum line where noise alone would pass its gate this
                                 # often, every multiple tested counted together
MT_HUM_NEAR = 3                  # the usable bins either side of a multiple read to find its line
MT_HUM_FIT = 64                  # and those either side of a line its fit reads: the rectangular window's skirt reaches far
MT_HUM_PIN_DB = 2.0              # a line, or the hum's total, whose level the fit leaves wider than this either way (two
                                 # standard deviations, dB) isn't given: its level is not known (wider, the fit's linear
                                 # estimate no longer holds: the demo single-ended amp on 32768 points read 2.8 to 3.2 dB
                                 # low against a stated 2.3 to 2.5 dB, in 4 of 6 runs; those within 1.4 dB held)
MT_HUM_UNSURE = 0.05             # a bin is left out where the fit's variance there is over this fraction of the noise's


def _rect_kernel(d: np.ndarray, n: int) -> np.ndarray:
    """numpy's rfft of exp(i 2 pi nu m / n) over one block, at bin k, d = k - nu: the rectangular window's exact kernel."""
    d = np.asarray(d, dtype=float)
    s = np.sin(np.pi * d / n)
    small = np.abs(s) < 1e-12
    w = np.sin(np.pi * d) / np.where(small, 1.0, s)
    w = np.where(small, float(n), w)
    return np.exp(-1j * np.pi * d * (n - 1) / n) * w


def _line_model(nu: float, k: np.ndarray, n: int) -> Tuple[np.ndarray, np.ndarray]:
    """A real sine at `nu` bins, X[k] = c W(k - nu) + conj(c) W(k + nu), as two real columns: X = a A + b B, c = a + ib."""
    w1, w2 = _rect_kernel(k - nu, n), _rect_kernel(k + nu, n)
    return w1 + w2, 1j * (w1 - w2)


def _fit_lines(y: np.ndarray, k: np.ndarray, nus: List[float], n: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Least squares of real sines at `nus` (bins) to the values `y` of bins `k`: their complex amplitudes c (c = A/2
    e^(i phi) for A cos(...)), the residual on those bins, and the covariance of (Re c, Im c, ...) per unit variance of a
    bin's real or imaginary part."""
    cols = []
    for nu in nus:
        cols.extend(_line_model(nu, k, n))
    A = np.stack(cols, axis=1)
    Ar = np.concatenate((A.real, A.imag))
    sol = np.linalg.lstsq(Ar, np.concatenate((y.real, y.imag)), rcond=None)[0]
    return sol[0::2] + 1j * sol[1::2], y - A @ sol, np.linalg.pinv(Ar.T @ Ar)


def _line_at(c: complex, nu: float, k: np.ndarray, n: int) -> np.ndarray:
    a, b = _line_model(nu, k, n)
    return c.real * a + c.imag * b


MT_HUM_STEP = 0.25               # the grid a line's frequency is first searched on (bins): the fit's cost on the odd bins has a
                                 # dip about every 2 bins (7 within the search of a 720 Hz line on 65536 points), so golden
                                 # section over the whole search stopped on a wrong one; the grid finds the deepest, golden
                                 # section then refines it within a step either side


def _line_costs(y: np.ndarray, k: np.ndarray, nus: np.ndarray, n: int) -> np.ndarray:
    """The residual power of the least-squares fit of one real sine at each of `nus` (bins) to the values `y` of bins
    `k` (as _fit_lines with one line, for many trial frequencies at once)."""
    nus = np.asarray(nus, dtype=float)[:, None]
    w1, w2 = _rect_kernel(k[None, :] - nus, n), _rect_kernel(k[None, :] + nus, n)
    a, b = w1 + w2, 1j * (w1 - w2)

    def dot(u, v):
        return np.sum(u.real * v.real + u.imag * v.imag, axis=1)
    aa, ab, bb, ya, yb = dot(a, a), dot(a, b), dot(b, b), dot(a, y[None, :]), dot(b, y[None, :])
    det = aa * bb - ab * ab
    ok = det > 1e-12 * np.maximum(aa * bb, 1e-300)
    proj = np.where(ok, (bb * ya * ya - 2 * ab * ya * yb + aa * yb * yb) / np.where(ok, det, 1.0), 0.0)
    return float(np.sum(np.abs(y) ** 2)) - proj


def _line_search(y: np.ndarray, k: np.ndarray, a: float, b: float, n: int) -> float:
    """The frequency (bins) within [a, b] at which one real sine fits `y` on bins `k` best: the deepest dip on a grid of
    MT_HUM_STEP, refined by golden section within a step either side of it."""
    grid = np.linspace(a, b, max(3, int(math.ceil((b - a) / MT_HUM_STEP)) + 1))
    i = int(np.argmin(_line_costs(y, k, grid, n)))
    lo, hi = grid[max(0, i - 1)], grid[min(len(grid) - 1, i + 1)]
    g = (math.sqrt(5) - 1) / 2

    def cost(nu):
        return float(_line_costs(y, k, np.array([nu]), n)[0])
    c, d = hi - g * (hi - lo), lo + g * (hi - lo)
    fc, fd = cost(c), cost(d)
    for _i in range(48):
        if hi - lo < 1e-7:
            break
        if fc < fd:
            hi, d, fd = d, c, fc
            c = hi - g * (hi - lo)
            fc = cost(c)
        else:
            lo, c, fc = c, d, fd
            d = lo + g * (hi - lo)
            fd = cost(d)
    return (lo + hi) / 2


def _line_ratio(P: np.ndarray, k_use: np.ndarray, nu: float) -> Tuple[float, int, int]:
    """The usable bins within MT_HUM_NEAR of `nu` against those within MT_HUM_FIT (their median, as a mean of exponential
    powers): the ratio, and how many bins each side of it holds."""
    near = k_use[np.abs(k_use - nu) <= MT_HUM_NEAR]
    region = k_use[np.abs(k_use - nu) <= MT_HUM_FIT]
    if len(near) < 2 or len(region) < 8:
        return 0.0, len(near), len(region)
    floor = float(np.median(P[region])) / math.log(2)
    return (float(P[near].mean()) / floor if floor > 0 else math.inf), len(near), len(region)


def hum_out(X: np.ndarray, n: int, fs: int, mains: Optional[float], usable: np.ndarray,
            top_hz: float = E.HUM_TOP_HZ) -> Tuple[np.ndarray, List[dict], np.ndarray, Optional[float]]:
    """A periodic signal's block, its rectangular transform `X`, with the device's hum lines taken out. A hum line is not
    periodic in the block: through the rectangular window its skirt spreads over hundreds of bins, the gaps' among them,
    and read as products or noise as the FFT size happens to place it. Each multiple of the mains up to `top_hz` is tested
    on the `usable` bins (those holding neither tone nor product): the bins within MT_HUM_NEAR of it against the median of
    those within MT_HUM_FIT, by the F gate for MT_HUM_FALSE across the multiples tested. The lines found are fitted by
    least squares on the usable bins within MT_HUM_FIT of each, with the window's exact kernel for a real sine, each
    line's frequency searched (on a grid, then golden section) within 0.5 Hz times its multiple of the nominal with the others' fits
    taken off, then all together (a loud line's skirt still reaches a quiet one's bins far off). Every line's kernel is
    then taken off X at every bin. Returns (X without them, [{hz, dbv, power, nu, left, free, upper}], unsure): `free` true
    where the line's own level is wider than MT_HUM_PIN_DB either way (two standard deviations; its dbv null, its power
    between 0 and `upper`, and given as half that); `left` true where the
    line still stands over the gate after the fit (the mains further off than the search covers; its hz is then the
    multiple's nominal, its dbv null); `unsure` a mask of the
    bins where the fit's own uncertainty is over MT_HUM_UNSURE of the noise per bin (beside a line whose peak falls on a
    bin the fit can't read, its error there is several times the noise), to be left out; and the standard deviation of the
    lines' total in dB, from the fit (from the odd bins alone a line's frequency and level go together: 0.5 dB with a
    -80 dBV line over a device's -130 dBV a bin) of the lines that aren't free, or None with none."""
    lines: List[dict] = []
    unsure = np.zeros(len(X), dtype=bool)
    if not mains or mains <= 0 or not np.any(usable):
        return X, lines, unsure, None
    hz = fs / n
    k_use = np.nonzero(usable)[0]
    mults = [h for h in range(1, int(top_hz / mains) + 1) if k_use[0] - MT_HUM_NEAR <= h * mains / hz <= k_use[-1] + MT_HUM_NEAR]
    if not mults:
        return X, lines, unsure, None
    p_false = round(MT_HUM_FALSE / len(mults), 15)
    found: Dict[int, float] = {}
    amps: Dict[int, complex] = {}
    R = X
    kall = np.arange(len(X))

    def window(nus):
        return np.unique(np.concatenate([k_use[np.abs(k_use - nu) <= MT_HUM_FIT] for nu in nus]))
    for _ in range(3):                                   # a quieter line beside a loud one shows once the loud one is out
        P = np.abs(R) ** 2
        new = []
        for h in mults:
            if h in found:
                continue
            ratio, m, q = _line_ratio(P, k_use, h * mains / hz)
            if m >= 2 and ratio > f_gate(p_false, m, q):
                new.append(h)
        if not new:
            break
        for h in new:
            found[h] = h * mains / hz
        hs = sorted(found)
        kk = window([found[h] for h in hs])
        cs = _fit_lines(X[kk], kk, [found[h] for h in hs], n)[0]
        amps = {h: complex(c) for h, c in zip(hs, cs)}
        # each line's frequency in turn, the others' fits taken off, searched on the residual
        for _pass in range(2):
            for h in hs:
                kw = window([found[h]])
                if len(kw) < 4:
                    continue
                y = X[kw] - sum((_line_at(amps[j], found[j], kw, n) for j in hs if j != h), np.zeros(len(kw), dtype=complex))

                found[h] = _line_search(y, kw, (h * mains - 0.5 * h) / hz, (h * mains + 0.5 * h) / hz, n)
                amps[h] = complex(_fit_lines(y, kw, [found[h]], n)[0][0])
        # all together, and every line taken off at every bin
        nus = [found[h] for h in hs]
        cs = _fit_lines(X[kk], kk, nus, n)[0]
        amps = {h: complex(c) for h, c in zip(hs, cs)}
        R = X - sum((_line_at(amps[h], found[h], kall, n) for h in hs), np.zeros(len(X), dtype=complex))
    if not found:
        return X, lines, unsure, None
    # the fit's own uncertainty, its frequencies' with its amplitudes' (they go together: from the odd bins alone a line's
    # frequency moves its level), from the Jacobian of every line's (Re c, Im c, nu), per unit variance of a bin's real
    # or imaginary part
    def jac(k):
        cols = []
        for h in hs:
            a, b = _line_model(found[h], k, n)
            dn = (_line_at(amps[h], found[h] + 1e-4, k, n) - _line_at(amps[h], found[h] - 1e-4, k, n)) / 2e-4
            cols += [a, b, dn]
        return np.stack(cols, axis=1)
    J = jac(kk)
    cov = np.linalg.pinv(np.concatenate((J.real, J.imag)).T @ np.concatenate((J.real, J.imag)))
    # each bin near a line: the fit's variance there against the noise's (half of it in each part)
    near = np.unique(np.concatenate([np.arange(max(0, int(nu - MT_HUM_FIT)), min(len(X), int(nu + MT_HUM_FIT) + 1)) for nu in nus]))
    Mk = jac(near)
    var = (np.einsum("ij,jk,ik->i", Mk.real, cov, Mk.real) + np.einsum("ij,jk,ik->i", Mk.imag, cov, Mk.imag)) / 2
    unsure[near[var > MT_HUM_UNSURE]] = True
    # the lines' total power and its standard deviation, the noise per part from the residual on the fit's bins
    s2 = float(np.mean(np.abs(R[kk]) ** 2)) / 2 * len(kk) / max(1, len(kk) - 1.5 * len(hs))

    def sd_of(which):
        grad = np.zeros(3 * len(hs))
        for i, h in enumerate(hs):
            if h in which:
                grad[3 * i], grad[3 * i + 1] = 4 * amps[h].real, 4 * amps[h].imag
        tot = sum(2 * abs(amps[h]) ** 2 for h in which)
        return 10 / math.log(10) * math.sqrt(max(0.0, float(grad @ cov @ grad) * s2)) / tot if tot > 0 else None
    # each line's own level, two standard deviations in dB: a line within a few hundredths of a bin of an even bin falls
    # almost wholly on it, the odd bins the fit reads hardly see it, and its level is free (a -88 dBV line at 60 Hz, 0.08
    # bins from bin 82, was fitted on that bin at -61.8 dBV, "± 229.5 dB"). Such a line is `free`, its dbv null, and its
    # power bounded instead by what the bins within 2 of it hold, the other lines taken off (nine tenths of a line's
    # power at the least, wherever it falls), twice that for what products or noise there might cancel: `upper`, and
    # half of that its power
    free = {h for h in hs if (sd_of({h}) or math.inf) * 2 > MT_HUM_PIN_DB}
    sd_db = sd_of(set(hs) - free)
    Rp = X - sum((_line_at(amps[h], found[h], kall, n) for h in hs if h not in free), np.zeros(len(X), dtype=complex))
    P = np.abs(R) ** 2
    for h in hs:
        ratio, m, q = _line_ratio(P, k_use, found[h])
        left = bool(m >= 2 and ratio > f_gate(p_false, m, q))
        pw = 2 * abs(amps[h]) ** 2                       # c = A/2 for a sine A cos(...): its RMS volts squared
        ln = {"hz": E.num(h * mains if left else found[h] * hz, 4), "dbv": E.num(M.db_power(pw), 3) if pw > 0 and not left and h not in free else None,
              "power": pw if not left else 0.0, "nu": found[h], "left": left, "free": bool(h in free and not left)}
        if ln["free"]:
            kb = kall[np.abs(kall - found[h]) <= 2]
            ln["upper"] = 2 * float(np.sum(np.abs(Rp[kb] / (n / 2)) ** 2 / 2)) / 0.9
            ln["power"] = ln["upper"] / 2
        lines.append(ln)
    return R, lines, unsure, sd_db


def _hum_on_tones(X: np.ndarray, n: int, ks, usable: np.ndarray, lines: List[dict], hz: float) -> float:
    """Multitone: how much of the power of `lines` (hum_out's, left in or with their level free) falls on the tones' bins
    `ks`, volts squared. Each line's frequency and level are found again, as one sine searched within MT_HUM_FIT / 2
    bins of where hum_out had it (a left line's multiple, as it is further off than hum_out searches; a free line's fit,
    which a line beyond the search also pulls there) and fitted on the `usable` bins within MT_HUM_FIT of that; its
    share on the tones' bins is its kernel's there. Infinite where too few bins are usable to fit it."""
    if not lines:
        return 0.0
    kall = np.arange(len(X))
    k_use = np.nonzero(usable)[0]
    tone = np.zeros(len(X), dtype=bool)
    tone[np.asarray(ks, dtype=int)] = True
    total = 0.0
    for ln in lines:
        c0 = float(ln["hz"]) / hz                          # a left line's hz is its multiple's nominal
        kw = k_use[np.abs(k_use - c0) <= MT_HUM_FIT]
        if len(kw) < 8:
            return math.inf
        nu = _line_search(X[kw], kw, c0 - MT_HUM_FIT / 2, c0 + MT_HUM_FIT / 2, n)
        c = complex(_fit_lines(X[kw], kw, [nu], n)[0][0])
        pw = 2 * abs(c) ** 2
        m = np.abs(_line_at(c, nu, kall, n)) ** 2
        tot = float(m.sum())
        total += pw * float(m[tone].sum()) / tot if tot > 0 else pw
    return total


NOT_GIVEN = {"humOnTone": "a hum line on or beside a tone’s bin", "humLeft": "a hum line left in, the hum left out"}


def not_given_words(code: Optional[str]) -> Optional[str]:
    """Why a Multitone step's TD+N isn't given (its imdNotGiven), in words; None where it is given or below the noise.
    The window's tiles say it the same way (tiles.js notGiven)."""
    return NOT_GIVEN.get(code, "not given") if code else None


def npr_decimals(bins: Optional[int]) -> int:
    """The decimals an NPR notch's figure is printed to: the notch's mean over `bins` bins of one rectangular block
    lies within 1.96 x 4.34 / sqrt(bins) dB of its power 19 times in 20 (1.5 to 2.6 dB for the 11 to 31 bins of the 250
    Hz notch at 48 kHz on 32k): 0.1 dB where that is under 1 dB (73 bins or more), else whole dB, and whole dB where the
    bins aren't known. The tiles do the same (tiles.js nprDp)."""
    return 1 if bins and 1.96 * 4.343 / math.sqrt(bins) < 1.0 else 0


def npr_worst_decimals(ch: dict) -> int:
    """The decimals of a channel's worst notch (the one its `npr` is): that notch's own (npr_decimals)."""
    ns = [x for x in (ch or {}).get("notches") or [] if x.get("npr") is not None]
    return npr_decimals(min(ns, key=lambda x: x["npr"]).get("bins")) if ns else 0


def _reach(ln: dict, segs: List[dict], hz: float) -> dict:
    """A hum line left in: its frequency and the stretches its skirt reaches, from the lowest to the highest."""
    lo, hi = (ln["nu"] - MT_HUM_FIT) * hz, (ln["nu"] + MT_HUM_FIT) * hz
    on = [x for x in segs if x.get("hum") and x["lo"] <= hi and x["hi"] >= lo]
    return {"hz": ln["hz"], "lo": min((x["lo"] for x in on), default=None), "hi": max((x["hi"] for x in on), default=None)}


def hum_in_tdn(g: dict) -> bool:
    """Multitone: whether the device's hum counts in TD+N, the noise and the SNR (imd.mtHum: "Included", the default,
    as THD+N counts everything but the tone in its band; "Left out", for hum that comes from the bench rather than the
    device). TD, even and odd never hold it."""
    return (g or {}).get("mtHum", "Included") != "Left out"


NPR_MAINS_SPAN = 0.01                # NPR: the hum's own fundamental is searched within this fraction of the mains either side
                                     # (hum_out searches 0.5 Hz times a line's multiple: 1 % on 50 Hz; a mains off its nominal
                                     # put the lines of a series 10 to 20 bins off the multiples by 4 kHz, where nothing looked)
NPR_FAMILY_STEP = 0.5                # and on a grid that moves the highest multiple fitted this many bins a step
NPR_FAMILY_SMOOTH = 2                # NPR: the order of the smooth term a family's lines are told from (_npr_family_lines)


def _npr_family(X: np.ndarray, n: int, fs: int, mains: float, notches: list, p_false: float) -> Tuple[float, List[bool], float]:
    """NPR: the fundamental of a family of lines near `mains` (a hum series: every line on a multiple of one frequency,
    which a mains off its nominal moves off the nominal's multiples), from the notches' bins, which hold nothing played:
    at each trial within NPR_MAINS_SPAN, one line on every multiple within a notch or one multiple beside it, fitted on its
    bins together, the trial that leaves least in them all; and for each notch whether its lines there stand clear of
    what is left by the F gate for `p_false` across every notch and the trials' spread at its highest multiple (else
    noise alone). Returns (the fundamental, the nominal where no notch's lines stand clear; per notch, clear; what the
    lines leave in the notches, volts squared summed)."""
    hz = fs / n
    sets = []
    for _fc, a, b in notches:
        k = np.arange(a, b + 1)
        sets.append((k, X[a:b + 1], float(np.sum(np.abs(X[a:b + 1]) ** 2))))

    def mults(f, k):
        lo, hi = max(1, int(math.ceil((k[0] * hz - 1.5 * f) / f))), int(math.floor((k[-1] * hz + 1.5 * f) / f))
        hs = list(range(lo, hi + 1))
        return hs if hs and len(k) - len(hs) >= 4 else []

    def left(f, upto=None):
        out = []
        for k, y, e in sets[:upto]:
            hs = mults(f, k)
            out.append((float(np.sum(np.abs(_fit_lines(y, k, [h * f / hz for h in hs], n)[1]) ** 2)), len(hs)) if hs else (e, 0))
        return out
    top = max((max(mults(mains, k), default=1) for k, _y, _e in sets), default=1)
    lo, hi = mains * (1 - NPR_MAINS_SPAN), mains * (1 + NPR_MAINS_SPAN)
    tries = max(1.0, (hi - lo) * top / hz) * max(1, len(notches))
    gate = round(p_false / tries, 15)
    # on a grid fine enough for the highest multiple of each notch in turn, from the lowest, over the notches so far: a
    # notch whose lines stand clear narrows the search to a step either side of its best for the next (the 4 kHz notch's
    # multiples move a bin for every hundredth of a hertz, too fine a grid to lay over the whole span)
    a_, b_ = lo, hi
    for i in range(len(sets)):
        hs = mults(mains, sets[i][0])
        if not hs:
            continue
        grid = np.linspace(a_, b_, max(3, int(math.ceil((b_ - a_) * max(hs) / (NPR_FAMILY_STEP * hz))) + 1))
        costs = [sum(r for r, _m in left(f, i + 1)) for f in grid]
        j = int(np.argmin(costs))
        r, m = left(grid[j], i + 1)[i]
        e, q = sets[i][2], len(sets[i][0]) - m
        if m and r > 0 and (e - r) / m / (r / q) > f_gate(gate, m, q):
            a_, b_ = grid[max(0, j - 1)], grid[min(len(grid) - 1, j + 1)]
    g = (math.sqrt(5) - 1) / 2
    for _i in range(30):
        if b_ - a_ < 1e-7:
            break
        c, d = b_ - g * (b_ - a_), a_ + g * (b_ - a_)
        if sum(r for r, _m in left(c)) < sum(r for r, _m in left(d)):
            b_ = d
        else:
            a_ = c
    f = (a_ + b_) / 2
    clear, rest = [], left(f)
    for (k, _y, e), (r, m) in zip(sets, rest):
        q = len(k) - m
        clear.append(bool(m and r > 0 and (e - r) / m / (r / q) > f_gate(gate, m, q)))
    return (f if any(clear) else mains), clear, sum(r for r, _m in rest)


def _npr_family_lines(X: np.ndarray, n: int, fs: int, f: float, notches: list, p_false: float) -> int:
    """NPR: how many multiples of `f` within the notches (or a multiple beside one) stand clear on their own: the lines
    on them fitted together on each notch's bins with a smooth term for the skirts of lines further off (a polynomial of
    order NPR_FAMILY_SMOOTH times e^(i pi k / n), as _npr_hum fits them: a far line's skirt alone, fitted by the
    multiples of the 1 and 4 kHz notches, had four of them stand clear), each one against the rest left out, by the F gate
    for `p_false` across every multiple tried; and only in the notches the fit leaves clean (where a line still stands
    once it is out, the misfit, not the noise, sets how clear each stood). A family of hum lines has two or more; one line
    on its own, near a multiple by chance, one."""
    hz = fs / n
    sets = []
    for _fc, a, b in notches:
        k = np.arange(a, b + 1)
        lo, hi = max(1, int(math.ceil((k[0] * hz - 1.5 * f) / f))), int(math.floor((k[-1] * hz + 1.5 * f) / f))
        hs = list(range(lo, hi + 1))
        if hs and len(k) - len(hs) - (NPR_FAMILY_SMOOTH + 1) >= 4:
            sets.append((k, X[a:b + 1], hs))
    tries = sum(len(hs) for _k, _y, hs in sets)
    if not tries:
        return 0
    gate = round(p_false / tries, 15)
    count = 0
    for k, y, hs in sets:
        g = np.exp(1j * np.pi * k / n)
        V = np.polynomial.chebyshev.chebvander((k - (k[0] + k[-1]) / 2) / max(1.0, (k[-1] - k[0]) / 2), NPR_FAMILY_SMOOTH)
        smooth = [g * V[:, i] for i in range(NPR_FAMILY_SMOOTH + 1)] + [1j * g * V[:, i] for i in range(NPR_FAMILY_SMOOTH + 1)]

        def left(nus):
            A = np.stack([col for nu in nus for col in _line_model(nu, k, n)] + smooth, axis=1)
            sol = np.linalg.lstsq(np.concatenate((A.real, A.imag)), np.concatenate((y.real, y.imag)), rcond=None)[0]
            return y - A @ sol
        nus = [h * f / hz for h in hs]
        res = left(nus)
        whole = np.array(X, dtype=complex)
        whole[k] = res
        if _npr_line_left(whole, n, int(k[0]), int(k[-1]), p_false) is not None:
            continue
        r1 = float(np.sum(np.abs(res) ** 2))
        q = len(k) - len(hs) - (NPR_FAMILY_SMOOTH + 1)
        for j in range(len(nus)):
            r0 = float(np.sum(np.abs(left(nus[:j] + nus[j + 1:])) ** 2))
            if r1 > 0 and (r0 - r1) / (r1 / q) > f_gate(gate, 1, q):
                count += 1
    return count


def _npr_line_left(R: np.ndarray, n: int, a: int, b: int, p_false: float) -> Optional[float]:
    """NPR: the frequency (bins) of a line still standing in a notch's bins a..b of `R` (the transform with the
    hum taken out): the one sine that fits them best, its frequency searched within a bin and a half of the notch's
    strongest pair of bins, where it stands clear of what is left by the F gate for `p_false` over four trials a bin (a
    searched frequency is more than one test); else None."""
    k = np.arange(a, b + 1)
    if len(k) < 6:
        return None
    y = R[k]
    pw = np.abs(y) ** 2
    top = a + int(np.argmax(pw[:-1] + pw[1:])) + 0.5
    nu = _line_search(y, k, max(float(a), top - 1.5), min(float(b), top + 1.5), n)
    r0, r1 = float(np.sum(np.abs(y) ** 2)), float(_line_costs(y, k, np.array([nu]), n)[0])
    q = len(k) - 1
    return nu if r1 > 0 and (r0 - r1) / (r1 / q) > f_gate(round(p_false / (4 * len(k)), 15), 1, q) else None


NPR_SMOOTH_MAX = 6                   # NPR: the highest order of the polynomial the skirts of the lines beyond a notch are fitted by
NPR_BESIDE = 4                       # NPR: mains multiples within this many notch widths beside a notch are fitted on its bins


def _npr_hum(X: np.ndarray, n: int, fs: int, mains: float, notches: list) -> Tuple[np.ndarray, np.ndarray, List[List[dict]], dict]:
    """NPR: the device's hum lines taken out of the block's transform `X`. A notch's own bins hold nothing played, only
    the device's products and noise besides any hum, so the lines are fitted there: those inside a notch found and their
    frequency refined by hum_out (on every notch's bins); every other multiple of the mains, in the notch or outside it
    (their own bins hold the played noise; their skirt alone falls in the notch) up to E.HUM_TOP_HZ or NPR_BESIDE notch
    widths past it, at the multiple itself, added one at a time, the one that lowers what is left most while it stands
    clear of it by the F gate for MT_HUM_FALSE across the multiples tried. Each notch's lines are then fitted together
    on its bins. Those inside it are taken out of every bin; those outside, `far`, only out of the notch's own bins:
    across a notch the skirts of lines beyond it are nearly alike, so one fitted there stands for several and its level
    isn't its own (under a hum series one at 360 Hz was fitted at -38 dBV where it was -65, and taken out of the other
    notches, read them 30 dB low), and lines beyond reach a notch whatever their distance (a -60 dBV line at 50 Hz,
    270 bins off, read the 250 Hz notch 92 dB where the device gives 114, and a hum series 84 dB). Returns (X without
    them, hum_out's unsure mask, per notch [{hz, dbv, power, nu, left, far}]: a line hum_out left isn't taken out; a far
    line's dbv is null, and {fundamental, other, otherIn}). The lines are on the multiples of the hum's own fundamental
    (_npr_family), not the nominal's: a series on 50.15 Hz, its far lines fitted at 200 and 300 Hz, read the 250 Hz notch
    20 dB low with nothing said. `other`: the other nominal (60 Hz for 50, 50 for 60) where its family stands clear in a
    notch once these lines are out (otherIn, per notch): a 50 Hz series with Mains set to 60 read as an NPR of 36 dB."""
    hz = fs / n
    nominal = mains
    inn = np.zeros(len(X), dtype=bool)
    for _fc, a, b in notches:
        inn[a:b + 1] = True
    other = E.OTHER_NOMINAL.get(round(float(mains), 6))
    # (looked for only where some notch holds a line at all: on a clean device the search costs a second a channel)
    lined = any(_npr_line_left(X, n, a, b, MT_HUM_FALSE) is not None for _fc, a, b in notches)
    mains, _clear, rest = _npr_family(X, n, fs, mains, notches, MT_HUM_FALSE) if lined else (mains, [], math.inf)
    _f, seen_other, rest_other = _npr_family(X, n, fs, other, notches, MT_HUM_FALSE) if other and lined else (None, [], math.inf)
    # (the other mains named only for a family: two or more of its multiples standing clear on their own, as docs/api.md
    # says; one device line near a multiple of it by chance, -80 dBV at 1020 Hz with Mains 50, was called 60 Hz hum)
    if any(seen_other) and _npr_family_lines(X, n, fs, _f, notches, MT_HUM_FALSE) < 2:
        seen_other = []
    if any(seen_other) and rest_other < rest:
        mains = nominal                                  # the other mains' family fits the notches better: not this one's
    top = max(b for _fc, _a, b in notches) * hz + mains
    _R, found, unsure, _sd = hum_out(X, n, fs, mains, inn, top)
    tried = []
    for _fc, a, b in notches:
        w = b - a + 1
        tried.append([h for h in range(1, int(max((b + NPR_BESIDE * w) * hz, E.HUM_TOP_HZ) / mains) + 1)
                      if not any(abs(ln["nu"] - h * mains / hz) < MT_HUM_NEAR for ln in found)])
    total = sum(len(t) for t in tried)
    p_false = round(MT_HUM_FALSE / total, 15) if total else 1.0
    kall = np.arange(len(X))
    fits: List[List[Tuple[dict, complex]]] = [[] for _ in notches]
    per: List[List[dict]] = [[] for _ in notches]
    for _pass in range(2):           # a loud line beside one notch reaches the others: each is read with the others' lines out
        for i, ((_fc, a, b), cands) in enumerate(zip(notches, tried)):
            w = b - a + 1
            k = np.arange(a, b + 1)
            y = X[k] - sum((_line_at(c, ln["nu"], k, n) for j in range(len(notches)) if j != i for ln, c in fits[j] if not ln.get("far")),
                           np.zeros(len(k), dtype=complex))
            mine = [dict(ln) for ln in found if a - NPR_BESIDE * w <= ln["nu"] <= b + NPR_BESIDE * w]
            fit = [ln for ln in mine if not ln["left"]]

            def rss(nus):
                return float(np.sum(np.abs(_fit_lines(y, k, nus, n)[1]) ** 2)) if nus else float(np.sum(np.abs(y) ** 2))
            cands = list(cands)
            # the multiples added one at a time; then the lines hum_out found in the notch have their frequency searched
            # again with those beside it taken off (hum_out reads the notches' bins alone, where the skirts of lines
            # beside one pulled a line's frequency off, and the 250 Hz notch read 84 dB under a hum series where the device
            # gives 115), and the multiples tried again against what is left
            for _round in range(3):
                added = False
                while cands and len(k) - len(fit) - 1 >= 4:
                    base = [ln["nu"] for ln in fit]
                    r0 = rss(base)
                    best, score = None, 0.0
                    for h in cands:
                        r1 = rss(base + [h * mains / hz])
                        ratio = (r0 - r1) / (r1 / (len(k) - len(fit) - 1)) if r1 > 0 else math.inf
                        if ratio > f_gate(p_false, 1, len(k) - len(fit) - 1) and ratio > score:
                            best, score = h, ratio
                    if best is None:
                        break
                    cands.remove(best)
                    nu = best * mains / hz
                    fit.append({"hz": E.num(best * mains, 4), "nu": nu, "left": False,
                                "far": bool(nu < a or nu > b)})
                    mine.append(fit[-1])
                    added = True
                if not added and _round:
                    break
                if not any(ln.get("far") is not None for ln in fit):
                    break
                for ln in fit:
                    if ln.get("far") is not None:
                        continue
                    cs = _fit_lines(y, k, [x["nu"] for x in fit], n)[0]
                    yo = y - sum((_line_at(complex(c), x["nu"], k, n) for c, x in zip(cs, fit) if x is not ln), np.zeros(len(k), dtype=complex))
                    h = max(1, int(round(ln["nu"] * hz / mains)))
                    ln["nu"] = _line_search(yo, k, (h * mains - 0.5 * h) / hz, (h * mains + 0.5 * h) / hz, n)
                    ln["hz"] = E.num(ln["nu"] * hz, 4)
            fits[i] = []
            if fit:
                cs = _fit_lines(y, k, [ln["nu"] for ln in fit], n)[0]
                for c, ln in zip(cs, fit):
                    pw = 2 * abs(complex(c)) ** 2                    # c = A/2 for a sine A cos(...): its RMS volts squared
                    # (a far line's level, fitted on the notch alone, may stand for several lines beyond: not given)
                    ln.update(power=pw, dbv=E.num(M.db_power(pw), 3) if pw > 0 and not ln.get("far") else None)
                    fits[i].append((ln, complex(c)))
            per[i] = mine
    R = X - sum((_line_at(c, ln["nu"], kall, n) for f in fits for ln, c in f if not ln.get("far")), np.zeros(len(X), dtype=complex))
    for (_fc, a, b), f in zip(notches, fits):
        k = np.arange(a, b + 1)
        R[k] -= sum((_line_at(c, ln["nu"], k, n) for ln, c in f if ln.get("far")), np.zeros(len(k), dtype=complex))
    # what the lines beyond a notch leave in it, fitted lines or not: across the notch their skirts sum to
    # e^(i pi k / n) times a function of k with its poles outside the notch (each kernel W(k - nu) is e^(i pi k / n) times a
    # constant over sin(pi (k - nu) / n)), smooth there, so a low-order polynomial in k, fitted on the notch's bins with
    # its own lines (their levels fitted again with it). The orders added while each stands clear of what is left by the
    # F gate for MT_HUM_FALSE across the notches and orders: the far lines fitted one at a time stood for the series
    # beyond only roughly, and under a series on 50.15 Hz the 250 Hz notch read 22 dB low. Each order takes a bin's
    # degrees of freedom (smooth, per notch: how many).
    smooth = [0] * len(notches)
    p_sm = round(MT_HUM_FALSE / (len(notches) * (NPR_SMOOTH_MAX + 1)), 15)
    for i, (_fc, a, b) in enumerate(notches):
        k = np.arange(a, b + 1)
        own = [(ln, c) for ln, c in fits[i] if not ln.get("far")]
        top_p = min(NPR_SMOOTH_MAX, (len(k) - len(own)) // 3 - 1)
        if top_p < 0:
            continue
        y = R[k] + sum((_line_at(c, ln["nu"], k, n) for ln, c in own), np.zeros(len(k), dtype=complex))
        g = np.exp(1j * np.pi * k / n)
        V = np.polynomial.chebyshev.chebvander((k - (a + b) / 2) / max(1.0, (b - a) / 2), top_p)
        nus = [ln["nu"] for ln, _c in own]

        def solve(p_, nus=nus):
            cc = [col for nu in nus for col in _line_model(nu, k, n)]
            cc += [g * V[:, j] for j in range(p_ + 1)] + [1j * g * V[:, j] for j in range(p_ + 1)]
            if not cc:
                return np.zeros(0), y
            A = np.stack(cc, axis=1)
            sol = np.linalg.lstsq(np.concatenate((A.real, A.imag)), np.concatenate((y.real, y.imag)), rcond=None)[0]
            return sol, y - A @ sol
        # each of the notch's own lines has its frequency searched again within half a bin, with the polynomial
        # (the skirts beyond pulled it off: what was left of a -64 dBV line at 250.75 Hz stood 25 dB over the notch)
        for _pass in range(2):
            for j in range(len(nus)):
                def cost(nu, j=j):
                    return float(np.sum(np.abs(solve(top_p, nus[:j] + [nu] + nus[j + 1:])[1]) ** 2))
                lo_, hi_ = nus[j] - 0.5, nus[j] + 0.5
                gr = (math.sqrt(5) - 1) / 2
                for _i in range(20):
                    c1, d1 = hi_ - gr * (hi_ - lo_), lo_ + gr * (hi_ - lo_)
                    if cost(c1) < cost(d1):
                        hi_ = d1
                    else:
                        lo_ = c1
                nus[j] = (lo_ + hi_) / 2
        best, (sol, res) = -1, solve(-1)
        for p_ in range(top_p + 1):
            s2, r2 = solve(p_)
            e0, e1, q = float(np.sum(np.abs(res) ** 2)), float(np.sum(np.abs(r2) ** 2)), len(k) - len(own) - (p_ + 1)
            if q >= 2 and e1 > 0 and (e0 - e1) / (p_ - best) / (e1 / q) > f_gate(p_sm, p_ - best, q):
                best, sol, res = p_, s2, r2
        # where lines beyond the notch were fitted on its bins, the polynomial is kept at its highest order whether or not
        # it stands clear: their skirts are the sum of the whole series beyond, which the lines fitted stand for only
        # roughly, and what they leave is spread thin over the notch, under the gate (under a 50 Hz series at -60 dBV
        # the 250 Hz notch at 48 kHz on 32k read 3 dB low, with nothing said, every run). The bins it takes are counted
        # back (lev, below), so a polynomial fitted to noise alone moves the reading only by its scatter
        if best < top_p and any(ln.get("far") for ln, _c in fits[i]):
            best, (sol, res) = top_p, solve(top_p)
        if best < 0:
            continue
        smooth[i] = best + 1
        R[k] = res
        for j, (ln, _c) in enumerate(own):
            pw = 2 * (sol[2 * j] ** 2 + sol[2 * j + 1] ** 2)
            ln.update(nu=nus[j], hz=E.num(nus[j] * hz, 4), power=pw, dbv=E.num(M.db_power(pw), 3) if pw > 0 else None)
    # each notch's degrees of freedom the fits took, bin by bin: the diagonal of the fit's projection (its leverage), each
    # line's two parts and its frequency, the lines beyond (or the polynomial that took their place). They sum to the
    # parameters fitted, but fall mostly on the bins beside a line, which are left out as unsure: counted as whole bins
    # off the bins read, the noise was scaled up 1 to 1.5 dB too far and the notch read that much low
    lev = []
    for i, (_fc, a, b) in enumerate(notches):
        k = np.arange(a, b + 1)
        cols = []
        for ln, c in fits[i]:
            if ln.get("far") and smooth[i]:
                continue
            cols.extend(_line_model(ln["nu"], k, n))
            if not ln.get("far"):
                cols.append((_line_at(c, ln["nu"] + 1e-4, k, n) - _line_at(c, ln["nu"] - 1e-4, k, n)) / 2e-4)
        if smooth[i]:
            g = np.exp(1j * np.pi * k / n)
            V = np.polynomial.chebyshev.chebvander((k - (a + b) / 2) / max(1.0, (b - a) / 2), smooth[i] - 1)
            cols += [g * V[:, j] for j in range(smooth[i])] + [1j * g * V[:, j] for j in range(smooth[i])]
        h = np.zeros(len(k))
        if cols:
            A = np.stack(cols, axis=1)
            Q = np.linalg.qr(np.concatenate((A.real, A.imag)))[0]
            q2 = np.sum(Q ** 2, axis=1)
            h = (q2[:len(k)] + q2[len(k):]) / 2          # per bin, of its two parts: a bin's share of a whole one
        lev.append(h)
    f_other, other_in, _r = _npr_family(R, n, fs, other, notches, MT_HUM_FALSE) if any(seen_other) else (None, [False] * len(notches), 0.0)
    if any(other_in) and _npr_family_lines(R, n, fs, f_other, notches, MT_HUM_FALSE) < 2:
        other_in = [False] * len(notches)
    return R, unsure, per, {"fundamental": mains, "other": other if any(other_in) else None, "otherIn": other_in, "smooth": smooth,
                            "lev": lev}


def analyse_periodic(x: np.ndarray, fs: int, std: str, plan: dict, played_rms: np.ndarray, crest_db: float,
                     mains: Optional[float] = None, channels: int = 2, hum_in: bool = True) -> dict:
    """TD+N and the tones' levels (Multitone), or the NPR in each notch, from one block of a signal that repeats once
    per block: a rectangular window, so each bin holds only what is at its own frequency. Multitone: the device's hum
    lines are taken out before the gaps are read; `hum_in` counts them back in TD+N and the noise (imd.mtHum
    "Included", as THD+N counts everything but the tone in its band), else they are left out of those too. TD, even and
    odd never hold it. Both TD+N figures are given: imdHum, imdNoHum."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    hz = fs / n
    X = np.fft.rfft(x - x.mean())
    ks = np.asarray(plan["bins"])
    k0, k1 = int(math.ceil(BAND[0] / hz)), int(math.floor(_top(fs) / hz))
    hum_lines: List[dict] = []
    if std == "Multitone":
        # the device's hum lines, fitted on the odd gap bins (no tone or product there) and taken out of every bin: through
        # the rectangular window a line's skirt reached the gaps and read as even orders, odd orders or noise as the FFT
        # size placed it (the demo push-pull amp's 120 Hz ripple read as -70 dB of distortion)
        b0 = np.arange(k0, k1 + 1)
        g0 = b0[~np.isin(b0, ks)]
        usable = np.zeros(len(X), dtype=bool)
        usable[g0[g0 % 2 == 1]] = True
        X0 = X
        X, hum_lines, unsure, hum_sd = hum_out(X, n, fs, mains, usable)
    p = np.abs(X / (n / 2)) ** 2 / 2                                  # volts squared per bin
    sig = float(p[ks].sum())
    out = {"d2": None, "d3": None, "floor": None, "tone1": None, "tone2": None, "products": [],
           "rms": E.num(M.db_power(sig), 3) if sig > 0 else None,
           "level": E.num(_peak_as_sine(X, plan["bins"], n), 3) if sig > 0 else None}
    if std == "Multitone":
        band = np.arange(k0, k1 + 1)
        gap = band[~np.isin(band, ks)]
        # a line that couldn't be taken out (the mains further off than the fit searches): the bins its skirt reaches are
        # left out of the products and the noise beside them, and their stretches say so
        tone_hum = False
        hum_bins = np.zeros(len(p), dtype=bool)
        for ln in hum_lines:
            if ln["left"]:
                hum_bins[max(0, int(math.floor(ln["nu"] - MT_HUM_FIT))):int(math.ceil(ln["nu"] + MT_HUM_FIT)) + 1] = True
        gap = gap[~unsure[gap]]
        gap_all = gap
        gap = gap[~hum_bins[gap]]
        # second order on multiples of 4, third between the tones (twice an odd number), and the odd bins: noise alone
        even, odd, quiet = gap[gap % 4 == 0], gap[gap % 4 == 2], gap[gap % 2 == 1]
        nb = len(band)

        def tdn(bins):
            return E.num(M.db_power(float(p[bins].mean()) * nb / sig), 3) if len(bins) and sig > 0 else None
        nq = float(p[quiet].mean()) if len(quiet) else 0.0            # the noise per bin with the signal on

        def alone(bins):
            """The products on `bins` alone, the noise taken off, summed over the bins they can occupy (not scaled to the
            band as the noise is: so TD + N = TD+N and even + odd = TD), against the tones; None unless they stand
            clear of the noise by the gate the stretches use (SEEN at least: pure noise showed 'distortion alone' in 17
            of 40 runs before there was one)."""
            if not len(bins) or sig <= 0:
                return None
            mp = float(p[bins].mean())
            gate = _mt_gate((len(ks) * 3) * max(1, int(channels)), len(bins), len(quiet))
            return E.num(M.db_power((mp - nq) * len(bins) / sig), 3) if mp > gate * nq else None
        # the hum lines taken out, their total (a line that couldn't be taken out is still in the gaps it reaches: in
        # gap_all, not in gap)
        hp_out = sum(ln["power"] for ln in hum_lines)
        # the total's level known within MT_HUM_PIN_DB (two standard deviations), else not given, nor what counts it: a
        # line almost on a bin of its own (an even one, where products land) is hardly seen by the odd bins the fit reads
        # (a free line, its power between 0 and its upper bound: the total is the middle of the range they leave, and its
        # uncertainty that range's half in dB with the other lines' two standard deviations)
        lo_p = sum(ln["power"] for ln in hum_lines if not ln["free"])
        hum_pm = 2 * hum_sd if hum_sd is not None else None
        if any(ln["free"] for ln in hum_lines) and hum_pm is not None and lo_p > 0:
            hum_pm += max(10 * math.log10(hp_out / lo_p), 10 * math.log10((2 * hp_out - lo_p) / hp_out))
        hum_unread = bool(hp_out > 0 and not any(ln["left"] for ln in hum_lines) and (hum_pm is None or hum_pm > MT_HUM_PIN_DB))
        hp_in = hp_out if hum_in else 0.0
        nz = nq * nb + hp_in
        # a line left in: its skirt reaches far past the bins left out (a -80 dBV line at 61.3 Hz on 60 Hz mains read the
        # noise 10 dB high), so the noise isn't given, nor TD+N with the hum left out
        any_left = any(ln["left"] for ln in hum_lines)
        no_noise = (hum_in and hum_unread) or any_left
        out.update(noise=E.num(M.db_power(nz / sig), 3) if nz > 0 and sig > 0 and not no_noise else None,
                   noiseDbv=E.num(M.db_power(nz), 3) if nz > 0 and not no_noise else None, td=alone(gap[gap % 2 == 0]))
        gains = [M.db_power(float(p[k]) / float(r) ** 2) if p[k] > 0 else None for k, r in zip(ks, played_rms)]
        ref = gains[int(np.argmin(np.abs(ks * hz - 1000.0)))]
        rel = [g - ref for g in gains if g is not None and ref is not None]
        # the hum's total, unless a line couldn't be taken out (its level then unknown)
        hp = sum(ln["power"] for ln in hum_lines) if not any(ln["left"] for ln in hum_lines) and not hum_unread else 0.0
        # (a line whose own level isn't known: the stretch it lies in can't count it)
        lines_out = [(ln["nu"], None if ln["free"] else ln["power"]) for ln in hum_lines if not ln["left"]]
        segs = segments(p, ks, sig, hz, channels, hum_bins if hum_bins.any() else None, unsure if unsure.any() else None,
                        lines_out, hum_in)
        # and each tone's band against the tone (imd.mtRef "The tone in each band")
        bands = segments(p, ks, sig, hz, channels, hum_bins if hum_bins.any() else None, unsure if unsure.any() else None,
                         lines_out, hum_in, per_tone=True)
        left = [ln for ln in hum_lines if ln["left"]]
        out.update(hum={"dbv": E.num(M.db_power(hp), 3) if hp > 0 else None, "db": E.num(M.db_power(hp / sig), 3) if hp > 0 and sig > 0 else None,
                        "pm": E.num(hum_pm, 2) if hp > 0 and hum_pm is not None else None,
                        "lines": [{"hz": ln["hz"], "dbv": ln["dbv"]} for ln in hum_lines], "unread": hum_unread} if mains else None,
                   humLeft=[_reach(ln, segs, hz) for ln in left])
        # TD+N both ways: with the hum (everything in the gaps, and the lines taken out counted back) and without it
        with_hum = (float(p[gap_all].mean()) * nb + hp_out) if len(gap_all) else None
        if hum_unread or any_left:
            # the hum's level not known, or a line left in (its fit, taken off, is at the wrong frequency, and its power
            # isn't counted back: a -80 dBV line at 61.3 Hz read TD+N 12 dB low): the gaps as they were, the hum in them
            # wherever its skirt fell (a line almost on a bin of its own holds nearly all its power there)
            p0 = np.abs(X0 / (n / 2)) ** 2 / 2
            g0 = band[~np.isin(band, ks)]
            with_hum = float(p0[g0].mean()) * nb if len(g0) else None
            # unless such a line lies on a tone's bin, or so near one that much of its power falls there: then the gaps
            # don't hold it, and TD+N with the hum isn't given (a -70 dBV line at 61.6 Hz on 32k, within half a bin of
            # the 61.5 Hz tone, read TD+N -72.7 dB where the line alone is -52.2, and passed a -70 dB limit)
            on_tone = _hum_on_tones(X0, n, ks, usable, [ln for ln in hum_lines if ln["left"] or ln["free"]], hz)
            if with_hum and on_tone > 0 and 10 * math.log10((with_hum + on_tone) / with_hum) > MT_HUM_PIN_DB / 2:
                with_hum, tone_hum = None, True
        imd_hum = E.num(M.db_power(with_hum / sig), 3) if with_hum and sig > 0 else None
        imd_no = tdn(gap) if not any_left else None
        # TD+N not given (a third state, beside a figure and below the noise): with the hum counted, where a line left lies
        # on or beside a tone's bin; with it left out, where a line is left in. Every place a step's TD+N goes says so
        # (not_given_words), and nothing grades or bounds it as though it were below the noise
        not_given = ("humOnTone" if hum_in and tone_hum else "humLeft" if not hum_in and any_left else None) if sig > 0 and len(gap_all) else None
        out.update(imd=imd_hum if hum_in else imd_no, imdHum=imd_hum, imdNoHum=imd_no, humOnTone=tone_hum, imdNotGiven=not_given, even=alone(even), odd=alone(odd), segments=segs, bands=bands,
                   tones=[{"hz": E.num(k * hz, 4), "dbv": E.num(M.db_power(float(p[k])), 3) if p[k] > 0 else None,
                           "gain": E.num(g, 4)} for k, g in zip(ks, gains)],
                   gain1k=E.num(ref, 4), flatMin=E.num(min(rel), 4) if rel else None, flatMax=E.num(max(rel), 4) if rel else None)
        # the tones on this input at all: their mean power per bin MT_SIGNAL_OVER times the odd bins' (noise alone) at the
        # least. An input with nothing on it read 'TD+N 3030 %' and a response of -10.9 / +13.4 dB, noise against noise
        odd_bins = g0[g0 % 2 == 1]
        nb_odd = float(p[odd_bins].mean()) if len(odd_bins) else 0.0
        if not float(p[ks].mean()) > MT_SIGNAL_OVER * nb_odd:
            out.update(noSignal=True, imd=None, imdHum=None, imdNoHum=None, imdNotGiven=None, humOnTone=False, td=None, even=None,
                       odd=None, noise=None, segments=[], bands=[], gain1k=None, flatMin=None, flatMax=None,
                       tones=[dict(t, gain=None) for t in out["tones"]])
    else:
        rows, blank = [], []
        played = np.zeros(len(p), dtype=bool)
        played[ks] = True
        # a device's hum lines aren't periodic in the block: through the rectangular window a line's skirt fills a notch
        # (and reaches the others), read as distortion (a -90 dBV line at 240 Hz read the 250 Hz notch 36 dB low). The
        # notches' own bins hold nothing played, only the device's products and noise besides any hum: the lines in them
        # are fitted there and taken out of every bin (hum_out), and those within a notch's width beside one at the
        # multiple itself (their skirt alone falls in the notch)
        pr, unsure, per, fam = p, np.zeros(len(p), dtype=bool), [[] for _ in plan["notches"]], None
        if mains:
            R, unsure, per, fam = _npr_hum(X, n, fs, mains, plan["notches"])
            pr = np.abs(R / (n / 2)) ** 2 / 2
        for (fc, a, b), mine in zip(plan["notches"], per):
            # bins within NPR_MAINS_BINS of a mains multiple (either side): where no line was taken out of the notch, they
            # are left out of its power, so a line too weak to fit isn't read; on 50 Hz mains 250 Hz, 950-1050 Hz and
            # 3800-4200 Hz, on 60 Hz 240 Hz, 960 and 1020 Hz, and 3780-4200 Hz
            width = b - a + 1
            keep = np.ones(width, dtype=bool)
            if mains:
                for k in range(a, b + 1):
                    if abs(k * hz - round(k * hz / mains) * mains) <= NPR_MAINS_BINS * hz and round(k * hz / mains) >= 1:
                        keep[k - a] = False
            taken = [ln for ln in mine if not ln["left"]]
            pn = pr[a:b + 1]
            hum_unknown = False
            # fewer than NPR_MIN_CLEAR bins clear of the multiples (a small notch on coarse bins): what lies near them
            # can't be tested against the rest (with one bin clear a line's whole skirt passed for noise, and a line 3 Hz
            # off 240 Hz read the 250 Hz notch 59 dB where the device gives 124, with nothing said), so hum there can't
            # be told from distortion, whether or not a line was taken out
            hum_unknown = bool(mains and (~keep).any() and int(keep.sum()) < NPR_MIN_CLEAR)
            if taken:
                # a line taken out: every bin is read but those where the fit is too unsure (beside a line's peak)
                read = ~unsure[a:b + 1]
                if not read.any():
                    read = np.ones(width, dtype=bool)
            elif keep.any() and not hum_unknown:
                read = keep
            else:
                # every bin, or all but a few, lies near a multiple: all are read
                read = np.ones(width, dtype=bool)
            # (each line fitted on the notch's bins takes degrees of freedom from them, the bins beside it most: what is
            # left is scaled back up by the share of the bins read the fits left, _npr_hum's lev)
            sm = fam["smooth"][len(rows)] if fam else 0
            lev = fam["lev"][len(rows)] if fam else np.zeros(width)
            inside = float(pn[read].sum()) / max(1.0, float(read.sum()) - float(lev[read].sum()))
            # a line still there (none could be fitted, or the fit left it, and its bins near a multiple stand
            # NPR_HUM_OVER_DB over the notch's far bins and clear of them by the F gate): the hum fills the notch, not
            # distortion, and the NPR is at least the figure read from the far bins, given with the margin noise on so few
            # bins can take a reading under its power (npr_bound_factor): a clean 250 Hz notch at 192 kHz on 32k, read from
            # one bin, was said to be 'at least 143.8 dB' where it reads about 124
            m_near, q_far = int((~keep).sum()), int(keep.sum())
            near_hum = bool(m_near and not hum_unknown and float(pn[~keep].mean()) > max(
                10 ** (NPR_HUM_OVER_DB / 10), f_gate(round(NPR_HUM_FALSE / (len(plan["notches"]) * max(1, int(channels))), 15), m_near, q_far))
                * float(pn[keep].mean()))
            # (or a line found in or beside it that the fit left: the mains further off than it searches)
            # (or the other mains' family standing clear in it, Mains set to the wrong one: its lines aren't taken out)
            on_other = bool(fam and fam["otherIn"][len(rows)])
            # (or a line still standing in it once the hum is out, wherever it lies: one sine, its frequency searched across
            # the notch, standing clear of what is left by the F gate for NPR_HUM_FALSE across every notch and channel and
            # four trials a bin: a -80 dBV line at 246 Hz on 60 Hz mains, past what the fits search, read the 250 Hz notch
            # 52 dB where the device gives 115, with nothing said)
            stray = _npr_line_left(R, n, a, b, round(NPR_HUM_FALSE / (len(plan["notches"]) * max(1, int(channels))), 15)) if mains else None
            at_least = near_hum or any(ln["left"] for ln in mine) or on_other or stray is not None
            if at_least:
                inside *= npr_bound_factor(max(1, int(read.sum()) - len(taken)))
            # (lone: the line named is one standing on its own, found where it stands, which the fits didn't take: it may be
            # hum, it may not, and it is called a line)
            hum_hz, lone = None, False
            if at_least:
                left = [ln for ln in mine if ln["left"]]
                if left:
                    # (the line itself where it still stands clear: a line left lies further from the multiple than the
                    # fit searches, and a line alone at 245 Hz on 60 Hz mains, the fundamental moved to 60.6 Hz by it,
                    # was named as the multiple, 242.4 Hz)
                    hum_hz, lone = (E.num(stray * hz, 1), True) if stray is not None else (left[0]["hz"], False)
                elif on_other:
                    hum_hz = E.num(max(1, round(fc / fam["other"])) * fam["other"], 4)
                elif stray is not None and not near_hum:
                    hum_hz, lone = E.num(stray * hz, 1), True
                else:
                    mults = sorted({int(round(k * hz / mains)) for k in range(a, b + 1) if not keep[k - a]})
                    hum_hz = E.num(max(mults, key=lambda h: float(pr[[k for k in range(a, b + 1) if round(k * hz / mains) == h and not keep[k - a]]].mean())) * mains, 4)
            hp = sum(ln["power"] for ln in taken if not ln.get("far"))
            # The noise's density beside the notch: what was played within a notch's width either side of it. The noise
            # is pink, so the whole band's mean density (which this used) is 10.8 dB under what is played at 250 Hz and
            # 1.3 dB over it at 4 kHz, and the ratio was off by as much.
            near = np.zeros(len(p), dtype=bool)
            near[max(a - width, 0):a] = True
            near[b + 1:b + 1 + width] = True
            near &= played
            dens = float(p[near].mean()) if near.any() else 0.0
            # what was played beside the notch against what lies in it: under NPR_SIGNAL_OVER times, the two can't be told
            # apart (an input with nothing on it read 'NPR -1.87 dB', noise against noise)
            blank.append(not dens > NPR_SIGNAL_OVER * float(p[a:b + 1].mean()))
            rows.append({"hz": E.num(fc, 4), "npr": E.num(10 * math.log10(dens / inside), 2) if inside > 0 and dens > 0 else None,
                         "densBeside": dens, "mainsBinsOut": int((~read).sum()), "bins": int(read.sum()),
                         "humIn": bool(mine or at_least or sm), "humDbv": E.num(M.db_power(hp), 3) if hp > 0 and not at_least else None,
                         "humHz": hum_hz, "nprAtLeast": at_least, "humUnknown": hum_unknown, "nearBins": int((~keep).sum()),
                         "humOther": on_other, "lineAlone": lone})
        nprs = [r["npr"] for r in rows if r["npr"] is not None]
        worst = min((r for r in rows if r["npr"] is not None), key=lambda r: r["npr"], default=None)
        bound = bool(worst and worst["nprAtLeast"])
        out.update(imd=E.num(-min(nprs), 3) if nprs else None, npr=E.num(min(nprs), 2) if nprs else None, notches=rows,
                   nprAtLeast=bound, imdAtMost=bound, humOtherMains=fam["other"] if fam else None)
        if blank and all(blank):
            # the noise played can't be told from what lies in its notches, at every notch: no signal on this input, or a
            # device that fills them entirely
            out.update(noSignal=True, imd=None, npr=None, nprAtLeast=False, imdAtMost=False,
                       notches=[dict(r, npr=None, nprAtLeast=False) for r in rows])
    out.setdefault("noSignal", False)
    return out


MT_SIGNAL_OVER = 10.0           # Multitone: the tones' mean power per bin over the odd bins' (noise alone), the least that is a signal
NPR_SIGNAL_OVER = 2.0           # NPR: the noise played beside a notch over the notch's own mean, the least that tells them apart (3 dB)


XTALK_SEEN = 8.0                # a tone in the listening channel counts 9 dB clear of the noise round it at the least; the gate
                                # is the F quantile of one bin over the bins round it for XTALK_FALSE across every tone both ways
XTALK_FALSE = 0.001             # (about 14 times, 11.5 dB, over 24 bins: at 8 times one clean run in 16 showed a counted tone)
XTALK_CLEAR = 1000.0            # and the worst is a figure only 30 dB clear of it, where one bin's noise moves it under half a
                                # decibel: nearer, the noise added to the leak and the largest of 31 such readings stood 1 to 8 dB
                                # over the leak (8 dB at 2 dB clear, 3 at 10, 1 at 20), so it is said as a bound, no more than that
XTALK_MARGIN = 10.0             # that bound leaves room for one bin's noise either way: its power up to 10 times what is expected
                                # there (a bin exceeds that once in about 22 000). The largest reading alone was no bound: where
                                # a few tones lead, noise pulled the leading one under its leak (1.2 dB under, in 19 of 60 runs)


def _bins(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return np.abs(np.fft.rfft(x - x.mean()) / (len(x) / 2)) ** 2 / 2          # volts squared per bin, rectangular


def multitone_extras(raw: E.Raw, plan: dict, played: str, mains: float = 0.0, hum_in: bool = True) -> dict:
    """From the blocks after a multitone at one level: {"crosstalk": {LR, RL: {f, db, floor, worst}}, "snr": {L, R},
    "noiseOff": {L, R}, "humOff": {L, R}}. Crosstalk: the listening input's level at each tone against the driven one's, null unless its bin
    stands clear of the noise round it by the gate for XTALK_FALSE (about 11.5 dB). SNR: the tones' total over the noise in the band with
    nothing playing, the hum in it (the `mains`' multiples that stand clear, humOff, dBV) counted with `hum_in` and taken off without,
    as it is from the gaps."""
    fs, out = raw.fs, {}
    ks = np.asarray(plan["bins"])
    n = raw.arrays["L"].shape[-1]
    hz = fs / n
    k0, k1 = int(math.ceil(BAND[0] / hz)), int(math.floor(_top(fs) / hz))
    if "qL" in raw.arrays:
        out["snr"], out["noiseOff"], out["snrSine"], out["humOff"] = {}, {}, {}, {}
        for c in "LR":
            # the silent block isn't periodic: read through a Hann window, as any noise reading is. Rectangular, the input's
            # slow drift as it settles after the tones stop leaked into the band and read 4 to 8 dB over the analyzer's floor
            q = raw.arrays["q" + c].astype(float)
            sp = M.spectrum(q - q.mean(), fs, "hann")
            nd = E._band_rms(sp, BAND[0], _top(fs), "none")
            # the hum counted or taken off as it is in the gaps with the tones playing, so the two noises compare like with like
            hp = float(E.hum_split(sp, mains, BAND[0], _top(fs), "none")["power"]) if mains else 0.0
            noise = max(0.0, 10 ** (nd / 10) - (0.0 if hum_in else hp)) if math.isfinite(nd) else 0.0
            out["humOff"][c] = E.num(M.db_power(hp), 2) if hp > 0 else None
            sig = float(_bins(raw.arrays[c][0])[ks].sum())
            out["noiseOff"][c] = E.num(M.db_power(noise), 2) if noise > 0 else None
            out["snr"][c] = E.num(M.db_power(sig / noise), 2) if c in played and sig > 0 and noise > 0 else None
            # the SNR a sine with the multitone's peak would have (the level tile is that sine's): the tones' RMS sits
            # crest - 3.01 dB under it, 7 to 11 dB (AMH p.97: multitone results have no obvious reference)
            crest = raw.meta.get("crestDb")
            out["snrSine"][c] = E.num(M.db_power(sig / noise) + float(crest) - 10 * math.log10(2), 2) if out["snr"][c] is not None and crest is not None else None
    if "xLL" in raw.arrays:
        out["crosstalk"] = {}
        for drv, vic in (("L", "R"), ("R", "L")):
            pd, pv = _bins(raw.arrays["x" + drv + drv]), _bins(raw.arrays["x" + drv + vic])
            # the driven input with none of the tones on it (as analyse_periodic tests it): nothing to set the leak against
            # (an input not connected read 'R→L < 12 dB, below the noise')
            b0 = np.arange(k0, k1 + 1)
            odd_bins = b0[~np.isin(b0, ks) & (b0 % 2 == 1)]
            if len(odd_bins) and not float(pd[ks].mean()) > MT_SIGNAL_OVER * float(pd[odd_bins].mean()):
                none = [None] * len(ks)
                out["crosstalk"][drv + vic] = {"f": [E.num(k * hz, 4) for k in ks], "db": none, "floor": list(none), "bound": list(none),
                                               "worst": None, "floorWorst": None, "noSignal": True}
                continue
            f, db, floor, bound, clear = [], [], [], [], []
            for k in ks:
                # the noise round the tone in the listening channel: the bins either side that hold no tone
                near = [j for j in range(k - 12, k + 13) if j != k and j > 0 and j not in set(ks.tolist())]
                nz = float(pv[near].mean()) if near else 0.0
                f.append(E.num(k * hz, 4))
                need = max(XTALK_SEEN, f_gate(round(XTALK_FALSE / (2 * len(ks)), 15), 1, len(near))) if near else XTALK_SEEN
                seen = pd[k] > 0 and pv[k] > need * nz
                # the tone's power less the noise expected in its bin, as the Crosstalk page reads it
                db.append(E.num(M.db_power((pv[k] - nz) / pd[k]), 2) if seen else None)
                floor.append(E.num(M.db_power(nz / pd[k]), 1) if pd[k] > 0 and nz > 0 else None)
                # the most the tone's leak can be, counted or not: its bin's amplitude with one bin's noise (XTALK_MARGIN
                # times the expected power) added in phase, rounded up. An uncounted tone's bin can sit under its leak as a
                # counted one's can, its noise against it: the threshold alone (the noise 9 dB up) stood up to 1.4 dB under
                # the leak, in 24 of 300 runs where a leak peaked in a noise hump
                bound.append(math.ceil(10 * M.db_power((math.sqrt(pv[k]) + math.sqrt(XTALK_MARGIN * nz)) ** 2 / pd[k])) / 10
                             if pd[k] > 0 and nz > 0 else None)
                clear.append(seen and pv[k] - nz > XTALK_CLEAR * nz)
            got = [(v, f[i], clear[i]) for i, v in enumerate(db) if v is not None]
            unc = [(b, f[i]) for i, (v, b) in enumerate(zip(db, bound)) if v is None and b is not None]
            w, u = (max(got) if got else None), (max(unc) if unc else None)
            if w is not None:
                # the worst: the largest of the readings well clear of the noise (figures) and the bounds of every other
                # tone; a figure only where a figure is largest. A bound names the tone that sets it, the one that could
                # hold the most: where the noise is higher at another tone than at the one leaking most, that is not where
                # the leak leads, so the words say "a bound set at", never that the worst tone is there
                cand = [(v, f[i], False) for i, v in enumerate(db) if v is not None and clear[i]]
                cand += [(b, f[i], True) for i, b in enumerate(bound) if b is not None and not clear[i]]
                top = max(cand, key=lambda c: (c[0], not c[2]))
                worst = {"db": top[0], "hz": top[1], "bound": top[2]}
            else:
                worst = None                               # nothing counted: under floorWorst
            out["crosstalk"][drv + vic] = {"f": f, "db": db, "floor": floor, "bound": bound, "worst": worst,
                                           "floorWorst": u[0] if u is not None else None, "noSignal": False}
    return out


def tones(std: str, fs: int, n: int, g: Optional[dict] = None) -> Tuple[float, float, float]:
    if std in PERIODIC:
        return BAND[0], _top(fs), 1.0
    if std == THREE:                              # the first two of three (three_tones gives all three)
        hz, _rel = three_tones(fs, n, g)
        return hz[0], hz[1], 1.0
    f1, f2, ratio = (float(g["f1"]), float(g["f2"]), float(g["ratio"])) if std == "Custom" and g else STANDARDS[std]
    if std == "SMPTE" and g and g.get("lowTone") == "Off the mains" and g.get("_mains"):
        # SMPTE's 60 Hz sits on 60 Hz mains: the device's own supply ripple on the high tone lands exactly on the
        # sidebands and reads as IMD, and hum adds to the low tone. Off the mains: 50 Hz there (60 Hz on 50 Hz mains)
        f1 = 50.0 if abs(float(g["_mains"]) - 60.0) < 1.0 else 60.0
    return signals.bin_centred(f1, fs, n), signals.bin_centred(f2, fs, n), ratio


STD_MAX_ORDER_HZ = 750.0        # SMPTE as Audio Precision reads it: every sideband pair out to about 750 Hz (AP: 40-750 Hz)
RP120_MAX_ORDER_HZ = 400.0      # SMPTE RP 120-2005 clause 3: a meter sensitive to modulating frequencies of about 10 to 400 Hz
RP120_ORDERS = "RP 120 (to 400 Hz)"     # the imd.maxOrder choice that reads SMPTE's pairs to RP120_MAX_ORDER_HZ


def standard_max_order(std: str, kind: str, f1: Optional[float] = None, reach_hz: float = STD_MAX_ORDER_HZ) -> int:
    """The order count the chosen standard itself implies: SMPTE, every AM sideband pair to reach_hz from the high tone
    (STD_MAX_ORDER_HZ, as Audio Precision's SMPTE reads them: orders 2-13 at 60 Hz; RP120_MAX_ORDER_HZ, as RP 120-2005
    gives its meter: orders 2-7); DIN and IEC 60268-3, d2 + d3; CCIF and other difference tones, d3; anything else,
    the four pairs (orders 2-5) the app read before."""
    if kind == "Difference":
        return 3
    if std == "SMPTE":
        f = float(f1) if f1 else STANDARDS["SMPTE"][0]
        return max(2, int(math.floor(reach_hz / f)) + 1)
    if std == "DIN":
        return 3
    return SIDEBANDS + 1


def spec(std: str, g: Optional[dict] = None, kind: Optional[str] = None, f1: Optional[float] = None) -> dict:
    """How a two-tone recording is read: {kind, max_order, ref}. kind: "Sidebands" (a low tone modulating a high one:
    products at f2 +/- n f1, against f2) or "Difference" (two close tones: products at multiples of f2 - f1 and beside
    the pair). max_order: the standard's own (standard_max_order: SMPTE 13, or 15 or 16 with a 50 Hz low tone as it plays on the bins, or with
    RP120_ORDERS 7, or 8 or 9 at 50 Hz; DIN and difference tones 3; other sidebands 5) unless the settings say more or fewer. ref, for difference tones: "rms" (both tones, the root of their squares' sum), "both" (their voltages
    summed) or "one" tone. sum: "volts" (an order's products add as voltages, the orders as powers) or "power" (all as
    powers)."""
    g = g or {}
    if std in DIM:
        return {"kind": "DIM", "max_order": 3, "ref": "one", "sum": "power"}
    if std == THREE:                              # every product as a power, against the RMS sum or the loudest tone
        return {"kind": THREE, "max_order": three_max_order(g), "ref": REFS.get(g.get("ccifRef", "Both, RMS"), "rms"), "sum": "power"}
    kind = kind or ("Difference" if std == "CCIF" else g.get("kind", "Sidebands") if std == "Custom" else "Sidebands")
    mo = g.get("maxOrder", "Standard")
    if mo in ("Standard", None):
        max_order = standard_max_order(std, kind, f1)
    elif mo == RP120_ORDERS:        # RP 120's reach is SMPTE's alone: any other standard reads its own
        max_order = standard_max_order(std, kind, f1, RP120_MAX_ORDER_HZ)
    elif isinstance(mo, str) and mo.startswith("4 pairs"):
        max_order = SIDEBANDS + 1
    else:
        max_order = int(mo)
    summing = {"Powers": "power", "AM only (RP120)": "am"}.get(g.get("sum", "Voltages"), "volts")
    return {"kind": kind, "max_order": max_order,
            "ref": "one" if kind != "Difference" else REFS.get(g.get("ccifRef", "Both, RMS"), "rms"),
            "sum": summing}


REFS = {"Both, RMS": "rms", "Both tones": "both", "One tone": "one"}
REF_TEXT = {"rms": "both tones, their RMS sum", "both": "both tones, their voltages summed", "one": "one tone"}
SUM_TEXT = {"volts": "an order's products added as voltages, the orders as powers", "power": "every product added as a power",
            "am": "each order's pair read as amplitude modulation of the high tone (as RP120's demodulator does; the FM part left out)"}


def dim_unit(fs: int, n: int, f1: float, f2: float, corner: float) -> Tuple[np.ndarray, float]:
    """(one block of the DIM signal with its peak at 1, the composite's peak over the sine's peak in dB): a square at
    f1 through a single-pole low-pass at `corner`, built from its odd harmonics below 0.45 x the rate, and a sine at f2
    a quarter of the square's size (4:1 peak to peak, the square before its roll-off). Both bin-centred, so the block
    repeats. The peak is the one between samples (signals.true_peak_of, the block read as the loop it is): scaled by
    its largest sample, the block ran up to 0.002 dB over it, and a level at the ceiling was refused."""
    t = np.arange(n) / fs
    sq = np.zeros(n)
    k = 1
    while k * f1 < 0.45 * fs:
        x = k * f1 / corner
        sq += 4 / (np.pi * k) * np.sin(2 * np.pi * k * f1 * t - math.atan(x)) / math.sqrt(1 + x * x)
        k += 2
    x = sq + 0.25 * np.sin(2 * np.pi * f2 * t)
    peak = float(signals.true_peak_of(x))         # the block repeats: its true peak, not its largest sample
    return x / peak, 20 * math.log10(peak / 0.25)


def amplitudes(level_dbv: float, ratio: float) -> Tuple[float, float]:
    """Each tone's peak volts for a composite peaking where a sine of level_dbv does."""
    peak = math.sqrt(2) * 10 ** (level_dbv / 20)
    return peak * ratio / (ratio + 1), peak / (ratio + 1)


def rms_ratio(g: dict, fs: int) -> float:
    """What plays, its RMS over the RMS of the sine with the same peak (the level, set as 'peak as a sine'): the power a
    load takes is the level's times this squared. Two tones, sqrt(a1^2 + a2^2) / (a1 + a2): 0.7071 at 1:1 (CCIF: the
    pair is 3.01 dB under the level), 0.8246 at 4:1 (SMPTE, DIN). DIM's square and sine, a multitone and NPR from the
    signal itself, as acquire builds it at the rate fs and the FFT size imd.fft (rms x sqrt 2 over its true peak): DIM's
    square puts more into the load than the level says (above 1), a multitone far less. Raises MeasureError where acquire
    would (NPR's notches on too short an FFT)."""
    std = g["std"]
    if std in PERIODIC or std in DIM:
        return _signal_rms_ratio(std, int(fs), int(g["fft"]), mt_density(g) if std == "Multitone" else 3,
                                 mt_count(g) if std == "Multitone" else None)
    if std == THREE:                              # three tones: sqrt(sum a_i^2) / sum a_i (equal: 0.577, 4.77 dB under)
        rel = three_tones(int(fs), int(g.get("fft") or 65536), g)[1]
        return math.sqrt(sum(r * r for r in rel)) / sum(rel)
    r = float(g["ratio"]) if std == "Custom" else STANDARDS[std][2]
    return math.sqrt(r * r + 1) / (r + 1)


@functools.lru_cache(maxsize=16)
def _signal_rms_ratio(std: str, fs: int, n: int, density: int = 3, count: Optional[int] = None) -> float:
    if std in DIM:
        f1, f2, _ = STANDARDS[std]
        fs = max(fs, DIM_MIN_RATE)                # a lower rate is refused before it plays: the figure at the least it takes
        unit, _ = dim_unit(fs, n, signals.bin_centred(f1, fs, n), signals.bin_centred(f2, fs, n), DIM[std])
    else:
        if count and mt_refusal(fs, n, count):
            raise E.MeasureError(mt_refusal(fs, n, count))
        unit, _ = periodic_wave(std, periodic_plan(std, fs, n, density, count), n)
    return float(np.sqrt(np.mean(np.asarray(unit) ** 2)) * math.sqrt(2) / signals.true_peak_of(unit))


CLEAR_BINS = 2 * M._LOBE[WINDOW] + 1   # how far (bins of the FFT used) a product must lie from a tone, a harmonic or another
                                       # product to be read apart: _read sums +/-4 bins round the largest of three, and a
                                       # bin-centred tone's Blackman-Harris lobe reaches 4 bins. A clean pair read by
                                       # sidebands (the low tone n bins) read -17 dB at 7 bins, -39 dB at 8, nothing at 9.
                                       # 12 x fs / 65536 Hz before: 6 bins on a 32k FFT, and a clean loopback read 1 to 28 %
OLD_N = 65536                          # products() without n: bins of this size (old callers and tests only)


def _coeff_words(a: int, b: int) -> str:
    """a f1 + b f2 as written: "2 f1 − f2", "f2 − f1", "f2 + 3 f1" (the positive term first)."""
    terms = [(c, nm) for c, nm in ((a, "f1"), (b, "f2")) if c]
    terms.sort(key=lambda t: t[0] < 0)
    out = []
    for i, (c, nm) in enumerate(terms):
        t = nm if abs(c) == 1 else f"{abs(c)} {nm}"
        out.append((t if c > 0 else "−" + t) if i == 0 else (" + " if c > 0 else " − ") + t)
    return "".join(out)


def _all_products(std: str, f1: float, f2: float, kind: Optional[str] = None, max_order: Optional[int] = None) -> List[tuple]:
    """(name, Hz, order, (a, b)) of every product up to max_order, Hz = a f1 + b f2. A difference that comes out below
    zero is the line at its positive frequency, so it is folded there ((k + 1) f1 - k f2 below zero is the line at
    k f2 - (k + 1) f1: 600 Hz + 1.7 kHz's 2 f1 - f2 is a line at 500 Hz, which was left out and d3 read 6 dB low)."""
    sp = spec(std, None, kind)
    kind, top = sp["kind"], int(max_order or sp["max_order"])
    out = []
    if kind == "DIM":                             # the 15 kHz sine against the square's k-th harmonic
        # the square has odd harmonics only: with k odd the product is the sine against one of them, second order;
        # with k even it needs two of them (k = a + b), third order. Keyed k + 1 before, a pure square law read as
        # 'd2, d4, d6, d8, d10' and the readings' d2 and d3 were one product each
        for k in range(1, DIM_PRODUCTS + 1):
            out.append((f"sine − {k}× square" if k * f1 < f2 else f"{k}× square − sine", f2 - k * f1, 2 if k % 2 else 3, (-k, 1)))
    elif kind == "Difference":
        for m in range(2, top + 1):
            k = m // 2
            if m % 2 == 0:                        # even: k (f2 - f1)
                out.append((f"d{m}", k * (f2 - f1), m, (-k, k)))
            else:                                 # odd: (k + 1) of one tone less k of the other, either side of the pair
                out += [(f"d{m} low", (k + 1) * f1 - k * f2, m, (k + 1, -k)), (f"d{m} high", (k + 1) * f2 - k * f1, m, (-k, k + 1))]
    else:
        for n in range(1, top):
            out += [(f"{n + 1}, −{n}×", f2 - n * f1, n + 1, (-n, 1)), (f"{n + 1}, +{n}×", f2 + n * f1, n + 1, (n, 1))]
    return [(nm, -f, o, (-a, -b)) if f < 0 else (nm, f, o, (a, b)) for nm, f, o, (a, b) in out]


def _screened(std: str, f1: float, f2: float, fs: int, kind: Optional[str], max_order: Optional[int],
              avoid_harmonics: bool, n: Optional[int]) -> List[tuple]:
    """(name, Hz, order, (a, b), why) of every product up to max_order: why None for one that can be read; "band" for
    one too near DC or above 0.45 fs; else what it lies on: "the lower tone", another product's name, or "the upper
    tone's 3rd harmonic". Near is under CLEAR_BINS bins of the FFT used (half a bin allowed for the bin-centring)."""
    hz = fs / (n or OLD_N)
    clear = (CLEAR_BINS - 0.5) * hz
    allp = _all_products(std, f1, f2, kind, max_order)
    # 0 Hz is held off as a tone is, CLEAR_BINS bins: twice that before, carried over from 2 x 12 x fs / 65536 Hz, put d2
    # 13 to 17 bins up on a 32k FFT out of the band, where it reads in full (the pair's spacing is refused under CLEAR_BINS)
    inband = [p for p in allp if (CLEAR_BINS - 0.5) * hz <= p[1] < 0.45 * fs]
    out = []
    for p in allp:
        name, f = p[0], p[1]
        why = None
        if p not in inband:
            why = "band"
        elif abs(f - f1) < clear:
            why = "the lower tone"
        elif abs(f - f2) < clear:
            why = "the upper tone"
        else:
            near = [q for q in inband if q[0] != name and abs(q[1] - f) < clear]
            if near:
                why = min(near, key=lambda q: abs(q[1] - f))[0]
            elif avoid_harmonics:
                hit = _harmonic_hit(f, f1, f2, clear)
                if hit:
                    why = f"the {'lower' if hit[0] == 0 else 'upper'} tone's {E._ordinal(hit[1])} harmonic"
        out.append(p + (why,))
    return out


def products(std: str, f1: float, f2: float, fs: int, kind: Optional[str] = None, max_order: Optional[int] = None,
             avoid_harmonics: bool = True, n: Optional[int] = None) -> List[Tuple[str, float, int]]:
    """(name, Hz, order) of the products read, up to max_order: within the band (CLEAR_BINS bins clear of 0 Hz, under
    0.45 fs), CLEAR_BINS bins of the n-point FFT used clear of both tones and of every other product, and
    (avoid_harmonics) of the tones' own harmonics, which are not intermodulation. A difference below zero is read at
    its positive frequency. n: the FFT the block is read with (65536 when not given: old callers and tests only)."""
    return [(nm, f, o) for nm, f, o, _c, why in _screened(std, f1, f2, fs, kind, max_order, avoid_harmonics, n) if why is None]


def product_clashes(std: str, f1: float, f2: float, fs: int, n: int, kind: Optional[str] = None,
                    max_order: Optional[int] = None) -> List[dict]:
    """[{name, hz, order, on, formula}] of the products of the orders read that products() leaves out for lying on a
    tone ("the lower tone"), on another product (its name) or on a tone's harmonic ("the lower tone's 4th harmonic");
    not those left out for leaving the band."""
    return [{"name": nm, "hz": f, "order": o, "on": why, "formula": _coeff_words(*c)}
            for nm, f, o, c, why in _screened(std, f1, f2, fs, kind, max_order, True, n) if why not in (None, "band")]


def _harmonic_hit(f: float, f1: float, f2: float, clear: float) -> Optional[Tuple[int, int]]:
    """(0 for the lower tone or 1 for the upper, m) where f lies within `clear` Hz of m x that tone, m from 2 to
    HARMONICS_AVOIDED; None when it lies on neither."""
    for i, base in enumerate((f1, f2)):
        m = round(f / base)
        if 2 <= m <= HARMONICS_AVOIDED and abs(f - m * base) < clear:
            return i, m
    return None


def _on_harmonic(f: float, f1: float, f2: float, lobe: float) -> bool:
    """Whether f lies within `lobe` Hz (the clearance: CLEAR_BINS bins of the FFT used) of m x f1 or m x f2, m from 2
    to HARMONICS_AVOIDED."""
    return _harmonic_hit(f, f1, f2, lobe) is not None


def mains_orders(std: str, f1: float, f2: float, fs: int, n: int, kind: Optional[str], max_order: Optional[int],
                 mains: float) -> List[Tuple[int, float]]:
    """[(order, offset Hz)] of the sideband orders read whose offset from the high tone, (order - 1) x f1, lies within
    a lobe (and a bin) of a multiple of the mains: where a device's supply ripple (twice the mains and its harmonics)
    or hum on the high tone lands, read as IMD. With 13 orders read that is not only a low tone on the mains: 300 and
    600 Hz are multiples of 50 Hz and of 60 Hz, and 12 x 49.8 Hz lies 2.4 Hz from 600."""
    if not mains or kind != "Sidebands":
        return []
    tol = (M._LOBE[WINDOW] + 1) * fs / n
    out = []
    for order in sorted({o for _, _, o in products(std, f1, f2, fs, kind, max_order, n=n)}):
        off = (order - 1) * f1
        m = round(off / mains)
        if m >= 1 and abs(off - m * mains) <= tol:
            out.append((order, off))
    return out


def _nth(n: int) -> str:
    """20th, 21st, 22nd: a multiple of the mains as a check names it (first to sixth in words)."""
    if n <= 6:
        return E._ordinal(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def low_tone_on_mains(f1: float, fs: int, n: int, kind: Optional[str], mains: float) -> Optional[int]:
    """The multiple of the mains (1 = the mains itself, up to E.HUM_TOP_HZ) a low tone read by its sidebands lies on,
    within a lobe and a bin (2 Hz at the least); None where it lies on none. The device's supply ripple on the high
    tone lands on the sidebands there and reads as IMD: SMPTE's 60 Hz on 60 Hz mains, DIN's 250 Hz on 50 Hz mains, a
    Custom pair's 50 Hz on 50 Hz mains (the SMPTE-only check let the last two by)."""
    if not mains or kind != "Sidebands" or not n or f1 > E.HUM_TOP_HZ:
        return None
    tol = max(2.0, (M._LOBE[WINDOW] + 1) * fs / n)
    m = int(round(f1 / mains))
    return m if m >= 1 and abs(f1 - m * mains) <= tol else None


def products_on_mains(std: str, pairs: List[Tuple[float, float]], fs: int, n: int, kind: Optional[str],
                      max_order: Optional[int], mains: float) -> List[Tuple[str, float, int]]:
    """[(name, Hz, multiple)] of the products read (of any pair played) that lie within a lobe and a bin of a multiple of
    the mains, up to E.HUM_TOP_HZ (a rectifier's buzz reaches this far): a hum or buzz line there is read as the product.
    CCIF's d2 (1000.5 Hz) lies 0.67 bins from 20 x 50 Hz, and a -110 dBV line at 1 kHz read as d2 -101 dB. A property of
    the pair and the mains, said whether or not a line stands there."""
    if not mains or not n:
        return []
    tol = (M._LOBE[WINDOW] + 1) * fs / n
    out, seen = [], set()
    for a, b in pairs:
        for nm, f, _o in products(std, float(a), float(b), fs, kind, max_order, n=n):
            m = int(round(f / mains))
            if f <= E.HUM_TOP_HZ and m >= 1 and abs(f - m * mains) <= tol and (nm, m) not in seen:
                seen.add((nm, m))
                out.append((nm, f, m))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Three-tone intermodulation (imd.std "Three-tone")
# ---------------------------------------------------------------------------------------------------------------------
# Three sine tones at once, typed in rising order (imd.tf1, tf2, tf3: the lower, middle and upper tone, f1, f2 and f3),
# equal by default (imd.tl2, tl3: the middle and upper tone in dB against the lower). The defaults are R. Cordell's in-band three-tone test ("A Fully In-Band Multitone Test for Transient
# Intermodulation Distortion", J. Audio Eng. Soc., 1981): 9 kHz, 10.05 kHz and 20 kHz, whose low products fall near
# 1 kHz. Every product of orders 2 and 3 is read on its own: second order f_i + f_j and f_i - f_j; third order 2 f_i + f_j
# and 2 f_i - f_j, and the triple beats f_1 + f_2 + f_3, f_3 - f_2 - f_1 and the like. A product that lies on a tone, a
# tone's harmonic, another product or a mains multiple, or outside the band, can't be read alone: it is listed with the
# reason and left out of every total. The totals add their products as powers (the summation setting is for pairs of
# sidebands round a carrier, which three tones don't make). No standard fixes a reference for three tones: the three
# tones' RMS sum (imd.ccifRef "Both, RMS", the default) or one tone, the loudest as played (the upper when they are equal).
THREE = "Three-tone"
THREE_DEFAULT = (9000.0, 10050.0, 20000.0)          # Cordell (1981): the products f2 - f1 and f3 - f2 - f1 near 1 kHz
THREE_KEYS = ("tf1", "tf2", "tf3")
THREE_CLASSES = ("d2", "d3", "beat")                 # second order; third order (2 f_i +/- f_j and the beats); the beats
THREE_TOTALS = ("imd", "d2", "d3", "beat")           # the totals: every product read, each order, the triple beats alone
THREE_TONE_NAMES = ("the lower tone", "the middle tone", "the upper tone")      # f1, f2, f3 as the page names them
REF3_TEXT = {"rms": "the three tones, their RMS sum", "both": "the three tones, their voltages summed"}


def three_tones(fs: int, n: int, g: Optional[dict] = None) -> Tuple[List[float], List[float]]:
    """([f1, f2, f3] as played, bin-centred for the block as every IMD tone is; [1, r2, r3] the tones' amplitudes
    against tone 1's, from imd.tl2 and imd.tl3 in dB)."""
    g = g or {}
    hz = [signals.bin_centred(float(g.get(k, d) if g.get(k) is not None else d), fs, n) for k, d in zip(THREE_KEYS, THREE_DEFAULT)]
    rel = [1.0] + [10 ** (float(g.get(k) or 0.0) / 20) for k in ("tl2", "tl3")]
    return hz, rel


def three_amplitudes(level_dbv: float, rel: List[float]) -> List[float]:
    """Each tone's peak volts for a composite peaking where a sine of level_dbv does (the level as every IMD signal's:
    the sine with the same peak)."""
    peak = math.sqrt(2) * 10 ** (level_dbv / 20)
    tot = float(sum(rel))
    return [peak * r / tot for r in rel]


def three_max_order(g: Optional[dict]) -> int:
    """The highest order read: 2 where Maximum IMD order says 2, else 3 (Standard: orders 2 and 3; three tones' higher
    orders aren't read)."""
    mo = (g or {}).get("maxOrder", "Standard")
    return 2 if str(mo) == "2" else 3


def three_ref_tone(rel: List[float]) -> int:
    """The index of the tone a one-tone reference reads against: the loudest as played, the upper where they are equal."""
    top = max(rel)
    return max(i for i, r in enumerate(rel) if r >= top * (1 - 1e-9))


def three_ref_text(ref: str, rel: List[float]) -> str:
    """The reference in words, as the cards' sub-line and the report say it."""
    if ref == "one":
        k = three_ref_tone(rel)
        return THREE_TONE_NAMES[k] + (", the loudest as played" if max(rel) > min(rel) * (1 + 1e-9) else " (the three equal as played)")
    return REF3_TEXT.get(ref, REF3_TEXT["rms"])


def three_formula(c: Tuple[int, int, int]) -> str:
    """a f1 + b f2 + c f3 as written: the positive terms first, the higher tone first ("f3 − f2 − f1", "2 f1 − f2")."""
    terms = [(c[i], f"f{i + 1}") for i in (2, 1, 0) if c[i]]
    terms.sort(key=lambda t: t[0] < 0)
    out = []
    for i, (k, nm) in enumerate(terms):
        t = nm if abs(k) == 1 else f"{abs(k)} {nm}"
        out.append((t if k > 0 else "−" + t) if i == 0 else (" + " if k > 0 else " − ") + t)
    return "".join(out)


def _three_all(hz: List[float], top: int) -> List[Tuple[str, float, int, str, Tuple[int, int, int]]]:
    """(formula, Hz, order, class, coefficients) of every product of orders 2 to `top` of three tones: each combination
    a f1 + b f2 + c f3 with |a| + |b| + |c| the order and two tones or more in it (one tone alone is its harmonic), taken
    at its positive frequency. Class: "d2" (second order), "beat" (f1 +/- f2 +/- f3), "d3" (any other third order and
    above)."""
    out, seen = [], set()
    for order in range(2, top + 1):
        for a in range(-order, order + 1):
            for b in range(-(order - abs(a)), order - abs(a) + 1):
                for c in {order - abs(a) - abs(b), -(order - abs(a) - abs(b))}:
                    co = (a, b, c)
                    if sum(1 for v in co if v) < 2:
                        continue
                    f = a * hz[0] + b * hz[1] + c * hz[2]
                    if f < 0 or (f == 0 and next(v for v in co if v) < 0):
                        co, f = (-a, -b, -c), -f
                    if co in seen:
                        continue
                    seen.add(co)
                    cls = "d2" if order == 2 else "beat" if order == 3 and all(co) else "d3"
                    out.append((three_formula(co), f, order, cls, co))
    return sorted(out, key=lambda p: (p[2], p[1]))


THREE_ON = {"band": "outside the band", "tone": "on a tone", "harmonic": "on a tone's harmonic", "product": "on another product",
            "image": "on an image of a tone"}      # (image: a DAC's, where the caller names its tones' images, 0.50.0)
THREE_SCREEN_ORDER = 3           # every product of orders 2 and 3 is screened for, whatever order is read


def _three_harmonics(hz: List[float], fs: int) -> List[Tuple[int, int, float]]:
    """(tone index, multiple, Hz) of every harmonic of each tone, the 2nd up, below half the rate."""
    return [(i, m, m * t) for i, t in enumerate(hz) if t > 0 for m in range(2, int(0.5 * fs / t) + 1) if m * t < 0.5 * fs]


def three_mains_multiple(f: float, fs: int, n: int, mains: float) -> Optional[int]:
    """The multiple of the mains (up to E.HUM_TOP_HZ) a product at f lies on, None where none: within the clearance a
    product's reading takes (CLEAR_BINS bins less a half: the read sums a lobe of 4 bins either side of a peak it seeks a
    bin either way, so a hum line 6 to 8 bins off still adds to it)."""
    if not mains:
        return None
    m = int(round(f / mains))
    return m if m >= 1 and m * mains <= E.HUM_TOP_HZ and abs(f - m * mains) < (CLEAR_BINS - 0.5) * fs / n else None


def three_products(hz: List[float], fs: int, n: int, top: int = 3, mains: float = 0.0, band_hz: Optional[float] = None,
                   images: Optional[Sequence[Tuple[float, str]]] = None) -> List[dict]:
    """[{name, formula, hz, order, cls, on, why, mains}] of every product of orders 2 to `top` (three_tones' frequencies,
    as played, so a product is checked where it falls after the tones move to their bins): `on` None for one read
    alone, else what keeps it from being read alone, checked in this order: "band" (within CLEAR_BINS bins of 0 Hz or at
    0.45 of the rate and above), "tone" (within CLEAR_BINS bins of a tone), "harmonic" (of any harmonic of a tone below
    half the rate), "product" (of any other product of orders 2 and 3, whatever `top` is, anywhere from 0 Hz to half the
    rate: one outside the band or of an order not read still adds its lobe); `why` the same in words. `mains`: the
    multiple of the mains a product read alone lies on (three_mains_multiple), None where none, and `hum` that in words:
    it is read, kept in the totals and marked, as CCIF's 1 kHz product is.

    For a DAC (0.50.0), band_hz: the band's top where it is not 0.45 of fs (a DAC's grid runs faster than the capture
    it was made from: the capture's own reach); images: (Hz, words) of each image of a tone the DAC's filter leaves
    (j rate +- a tone), a product within the same clearance of one marked "image" with those words, checked after the
    harmonics. Neither given: as for an analogue run."""
    b = fs / n
    clear = (CLEAR_BINS - 0.5) * b
    top_hz = 0.45 * fs if band_hz is None else float(band_hz)
    allp = _three_all(hz, top)
    screen = [p for p in _three_all(hz, max(top, THREE_SCREEN_ORDER)) if 0 <= p[1] < 0.5 * fs]
    harms = _three_harmonics(hz, fs)
    out = []
    for nm, f, o, cls, co in allp:
        on, why, hum = None, None, None
        if not (clear <= f < top_hz):
            on, why = "band", "outside the band"
        else:
            near = [i for i, t in enumerate(hz) if abs(f - t) < clear]
            if near:
                on, why = "tone", f"on {THREE_TONE_NAMES[near[0]]}"
            else:
                hit = next(((i, m) for i, m, h in sorted(harms, key=lambda x: (x[1], x[0])) if abs(f - h) < clear), None)
                im = min((x for x in images or () if abs(f - float(x[0])) < clear), key=lambda x: abs(f - float(x[0])), default=None)
                if hit:
                    on, why = "harmonic", f"on {THREE_TONE_NAMES[hit[0]]}'s {E._ordinal(hit[1])} harmonic"
                elif im is not None:
                    on, why = "image", str(im[1])
                else:
                    other = [q for q in screen if q[0] != nm and abs(q[1] - f) < clear]
                    if other:
                        on, why = "product", "on " + min(other, key=lambda q: (abs(q[1] - f), q[2]))[0]
                    else:
                        hum = three_mains_multiple(f, fs, n, mains)
        out.append({"name": nm, "formula": nm, "hz": f, "order": o, "cls": cls, "coeff": list(co), "on": on, "why": why,
                    "mains": hum, "hum": f"on the {_nth(hum)} multiple of the {mains:g} Hz mains" if hum else None})
    return out


def _three_mask(sp: M.Spectrum, hz: List[float], top: int, images: Sequence[float] = ()) -> np.ndarray:
    """The bins holding a known component of three tones: the tones, every product MASK_ORDERS_OVER orders past the
    highest read (9 at least), the tones' harmonics, each with its lobe and a bin either side (_known_mask's rule for
    tones that aren't sidebands)."""
    half = M._LOBE[WINDOW] + 1
    mask = np.zeros(len(sp.pwr), dtype=bool)
    fr = list(hz) + [p[1] for p in _three_all(hz, max(9, top + MASK_ORDERS_OVER))]
    fr += [h for _i, _m, h in _three_harmonics(hz, 2 * float(sp.f[-1]))] + [float(f) for f in images]
    fr = np.asarray(fr, dtype=float)
    ks = np.rint(fr[(fr > 0) & (fr < sp.f[-1])] / sp.bin_hz).astype(int)
    for d in range(-half, half + 1):
        idx = ks + d
        mask[idx[(idx >= 0) & (idx < len(mask))]] = True
    return mask


def three_lines(hz: List[float], top: int = 3) -> List[float]:
    """Where a three-tone signal and its products put lines (for the mains check's avoid list): the tones, their
    harmonics and every product read or past it."""
    return list(hz) + [m * t for t in hz for m in range(2, HARMONICS_AVOIDED + 1)] + [p[1] for p in _three_all(hz, max(9, top + MASK_ORDERS_OVER))]


def analyse_three_block(x: np.ndarray, fs: int, hz: List[float], rel: List[float], how: Optional[dict] = None) -> dict:
    """One block's three-tone reading. how: max_order (2 or 3), ref ("rms": the three tones' RMS sum, "both": their
    voltages summed, "one": the loudest tone, three_ref_tone), mains (products on its multiples aren't read alone), family
    (the blocks the measurement reads in all, for seen_gate), and for a DAC band_hz and images (three_products; the
    images masked as known lines too). Each total ("imd": every product read; "d2", "d3": an
    order's; "beat": the triple beats) is the power sum of its products seen, with imdMax (those under the noise each at
    its detection threshold) and bound (every product's threshold: what a total of nothing is under), as the two-tone
    reading gives them."""
    how = how or {}
    top = 2 if int(how.get("max_order") or 3) <= 2 else 3
    ref_kind = how.get("ref", "rms")
    sp = M.spectrum(x, fs, WINDOW)
    images = list(how.get("images") or ())
    mask = _three_mask(sp, hz, top, [f for f, _w in images])
    reads = [_read(sp, f, mask) for f in hz]
    pw = [r[0] for r in reads]
    no_signal = any(not (p > seen_gate(3, sp.averages, sp.window, u) * nz) for p, nz, u in reads)
    if ref_kind == "one":
        ref = pw[three_ref_tone(rel)]
    elif ref_kind == "both":
        ref = sum(math.sqrt(p) for p in pw) ** 2
    else:
        ref = sum(pw)
    prods = three_products(hz, fs, len(x), top, float(how.get("mains") or 0.0), how.get("band_hz"), images or None)
    readable = [p for p in prods if p["on"] is None]
    n_tests = len(readable) * max(1, int(how.get("family") or 1))
    acc = {k: {"seen": 0.0, "top": 0.0, "bound": 0.0, "read": 0, "unseen": 0} for k in THREE_TOTALS}
    rows, floor, gate_top = [], 0.0, 0.0

    def db(p):
        return E.num(M.db_power(p / ref), 3) if ref > 0 and p > 0 else None
    for p in prods:
        row = {k: p[k] for k in ("name", "formula", "order", "cls", "coeff", "on", "why", "mains", "hum")}
        row["hz"] = E.num(p["hz"], 3)
        if p["on"] is not None:
            rows.append(dict(row, dbc=None, dbv=None, floorDbc=None, boundDbc=None, seenDb=None))
            continue
        pn, noise, used = _read(sp, p["hz"], mask)
        g = seen_gate(n_tests, sp.averages, sp.window, used)
        gate_top = max(gate_top, g)
        seen = pn > g * noise
        floor += noise
        for k in ("imd", "d2" if p["order"] == 2 else "d3") + (("beat",) if p["cls"] == "beat" else ()):
            a = acc[k]
            a["read"] += 1
            a["bound"] += g * noise
            if seen:
                a["seen"] += pn
                a["top"] += pn
            else:
                a["unseen"] += 1
                a["top"] += g * noise
        rows.append(dict(row, dbc=E.num(M.db_power(pn / ref), 2) if seen and ref > 0 else None,
                         dbv=E.num(M.db_power(pn), 2) if seen else None,
                         floorDbc=E.num(M.db_power(noise / ref), 1) if ref > 0 and noise > 0 else None,
                         # (under the noise: what it lies below is the detection threshold, g times the noise, not the noise)
                         boundDbc=E.num(M.db_power(g * noise / ref), 3) if not seen and ref > 0 and noise > 0 else None,
                         seenDb=E.num(10 * math.log10(1 + g), 1)))
    totals = {}
    for k, a in acc.items():
        totals[k] = {"imd": db(a["seen"]), "imdMax": db(a["top"]) if a["unseen"] and a["read"] else None,
                     "bound": db(a["bound"]), "productsRead": a["read"], "productsSeen": a["read"] - a["unseen"]}
    level = M.dbv(sum(math.sqrt(2 * p) for p in pw)) - M.dbv(math.sqrt(2)) if all(p > 0 for p in pw) else None
    out = {"imd": totals["imd"]["imd"], "imdMax": totals["imd"]["imdMax"], "bound": totals["imd"]["bound"], "floor": db(floor),
           "productsRead": totals["imd"]["productsRead"], "productsSeen": totals["imd"]["productsSeen"],
           "d2": totals["d2"]["imd"], "d3": totals["d3"]["imd"], "beat": totals["beat"]["imd"], "totals": totals,
           "orders": {str(o): totals[f"d{o}"]["imd"] for o in range(2, top + 1)},
           "orderBounds": {str(o): totals[f"d{o}"]["bound"] for o in range(2, top + 1)},
           "summing": "power", "seenDb": E.num(10 * math.log10(1 + gate_top), 1) if readable else None, "amfm": None,
           "tone1": E.num(M.db_power(pw[0]), 3) if pw[0] > 0 else None, "tone2": E.num(M.db_power(pw[1]), 3) if pw[1] > 0 else None,
           "tone3": E.num(M.db_power(pw[2]), 3) if pw[2] > 0 else None, "refDb": E.num(M.db_power(ref), 3) if ref > 0 else None,
           "level": E.num(level, 3), "products": rows, "noSignal": no_signal}
    if no_signal:
        # a tone missing on this input: every ratio would be noise against noise
        blank = {"imd": None, "imdMax": None, "bound": None, "productsSeen": 0}
        out.update(imd=None, imdMax=None, bound=None, floor=None, d2=None, d3=None, beat=None, productsSeen=0,
                   totals={k: dict(v, **blank) for k, v in totals.items()},
                   orders={o: None for o in out["orders"]}, orderBounds={o: None for o in out["orderBounds"]},
                   products=[dict(r, dbc=None, dbv=None, floorDbc=None, boundDbc=None) for r in rows])
    return out


def three_floor_power(x: np.ndarray, fs: int, hz: List[float], top: int = 3, mains: float = 0.0) -> float:
    """From a block recorded with the generator off: the noise power (volts squared) in the lobes of the products a
    three-tone reading counts, summed (floor_power's rule for a pair)."""
    x = np.asarray(x, dtype=float)
    sp = M.spectrum(x - x.mean(), fs, WINDOW)
    lobe = M._LOBE[WINDOW]
    tot = 0.0
    for p in three_products(hz, fs, len(x), top, mains):
        if p["on"] is None:
            k = int(round(p["hz"] / sp.bin_hz))
            tot += float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
    return tot


def three_mains_words(hits: List[dict], mains: float, marks: str = "a run at one level marks") -> str:
    """The run's warning for the products read alone that lie on a mains multiple (three_products' rows with `mains`):
    read, counted and marked, as CCIF's 1 kHz product is."""
    hits = sorted(hits, key=lambda p: p["hz"])
    items = [f"{p['name']} ({p['hz']:.1f} Hz, the {_nth(p['mains'])}{' multiple' if i == 0 else ''})" for i, p in enumerate(hits)]
    many = len(items) > 1
    listed = ", ".join(items[:-1]) + " and " + items[-1] if many else items[0]
    return (f"Three-tone's {listed} {'lie on multiples' if many else 'lies on a multiple'} of the "
            f"{mains:g} Hz mains: a hum or buzz line there reads as the product. "
            f"{'They are' if many else 'It is'} read and counted in the totals; {marks} "
            f"{'them' if many else 'it'} in its products table.")


THREE_LOWEST_HZ = 20.0           # the lower tone at least this, and CLEAR_BINS bins from 0 Hz (three_refusal)


def three_refusal(hz: List[float], fs: int, n: int, top: int = 3, mains: float = 0.0) -> Optional[str]:
    """Why three tones can't be measured as typed (None: they can), before anything plays: a tone at 0.45 of the rate or
    above; the lower tone under 20 Hz or under CLEAR_BINS bins from 0 Hz (its lobe meets its own image there: at 192 kHz
    on 32k a tone on bin 2 read 1.5 % low, and the inputs' protection, which predicts the next step from it, as much);
    two tones closer than CLEAR_BINS bins (their lobes would overlap); or no product that can be read alone."""
    names = [t[0].upper() + t[1:] for t in THREE_TONE_NAMES]
    for i, f in enumerate(hz):
        if f >= 0.45 * fs:
            return (f"{names[i]} ({W.hz(f)}) lies above what {W.hz(fs)} reads (0.45 of the rate): choose a lower frequency, "
                    "or a higher sample rate on the Analyzer page.")
    b = fs / n
    if hz[0] < THREE_LOWEST_HZ - 0.5 * b or round(hz[0] / b) < CLEAR_BINS:       # (20 Hz typed plays on the bin nearest it)
        least = max(THREE_LOWEST_HZ, CLEAR_BINS * b)
        return (f"The lower tone ({W.hz(hz[0])}) lies too near 0 Hz to be read whole: it must be at least "
                f"{W.hz(THREE_LOWEST_HZ)} and {CLEAR_BINS} bins up ({W.hz(least)} at this FFT size and rate). Choose a higher "
                "frequency" + (", or a larger FFT size." if CLEAR_BINS * b > THREE_LOWEST_HZ else "."))
    for i in range(3):
        for j in range(i + 1, 3):
            if abs(hz[i] - hz[j]) < (CLEAR_BINS - 0.5) * b:
                return (f"{names[i]} and {THREE_TONE_NAMES[j]} lie closer than {CLEAR_BINS} bins ({W.hz(CLEAR_BINS * b)} at this "
                        "FFT size): move them apart, or choose a larger FFT size.")
    if not any(p["on"] is None for p in three_products(hz, fs, n, top, mains)):
        return ("None of these three tones' products can be read alone: each falls on a tone, a harmonic or another "
                "product, or outside the band. Move the tones.")
    return None


OTHER_FAMILY_ORDERS = 6          # the other mains nominal's family is looked for at its multiples 1 to this
OTHER_FAMILY_FALSE = 1e-3        # a multiple counts where noise alone would pass its gate this often, every block and place together


def _family_lines(pwr: np.ndarray, fs: int, n: int, base: float, avoid: List[float], shared: float, gate: float) -> List[float]:
    """[Hz] of the multiples of `base` standing `gate` over the noise beside them, 1 to OTHER_FAMILY_ORDERS, in
    one Blackman-Harris power spectrum; a multiple within two lobes of anything in `avoid` (a tone, a tone's harmonic, a
    product) or of a multiple of `shared` (the other nominal: 300 Hz is both) is not tested."""
    hz = fs / n
    lobe = M._LOBE[WINDOW]
    clear = []
    for m in range(1, OTHER_FAMILY_ORDERS + 1):
        f = m * base
        k = int(round(f / hz))
        if k - lobe - 18 < 1 or k + lobe + 18 >= len(pwr):
            continue
        if any(abs(f - x) < 2 * lobe * hz for x in avoid) or abs(f - round(f / shared) * shared) < 2 * lobe * hz:
            continue
        raw = float(pwr[k - lobe:k + lobe + 1].sum())
        noise = (2 * lobe + 1) * M._local_noise(pwr, k, lobe) / M._median_factor(1)
        if noise > 0 and raw / noise >= gate:
            clear.append(f)
    return clear


def other_family(blocks: List[Tuple[np.ndarray, List[float]]], fs: int, mains: float) -> Optional[dict]:
    """The Mains setting against the recording: {"other", "lines": [Hz]} where a block shows the other nominal's family
    (50 Hz for 60, 60 for 50) and not the set one's: two or more of the other's multiples (1 to OTHER_FAMILY_ORDERS, each
    two lobes or more from every tone, tone harmonic and product given with the block, and off the multiples the two
    share) stand over the noise beside them while none of the set nominal's do. blocks: [(samples, frequencies to
    avoid)]; a generator-off block avoids nothing. None where no block shows it (a clean loopback: none)."""
    other = E.OTHER_NOMINAL.get(round(float(mains or 0.0), 6))
    if not other or not blocks:
        return None
    gate = M.harmonic_gate(1, M._LOBE[WINDOW], positions=OTHER_FAMILY_ORDERS * len(blocks), false=OTHER_FAMILY_FALSE,
                           window_name=WINDOW, noise_bins=32)
    for x, avoid in blocks:
        x = np.asarray(x, dtype=float)
        n = len(x)
        if n < 1024:
            continue
        pwr = M.spectrum(x - x.mean(), fs, WINDOW).pwr
        clear = _family_lines(pwr, fs, n, other, avoid, mains, gate)
        if len(clear) >= 2 and not _family_lines(pwr, fs, n, mains, avoid, other, gate):
            return {"other": other, "lines": clear}
    return None


def other_family_text(found: dict, mains: float, std: str) -> str:
    """The warning for other_family: the recording's mains against the setting, and what follows the setting."""
    other = found["other"]
    follows = ("the low tone Away from mains and the mains checks follow it" if std == "SMPTE"
               else "NPR's notches and the mains checks follow it" if std == "NPR"
               else "the hum taken out and the mains checks follow it" if std == "Multitone"
               else "the mains checks follow it")
    return (f"Lines stand at {other:g} Hz multiples ({', '.join(f'{f:g}' for f in found['lines'])} Hz) and none at {mains:g} Hz: "
            f"the mains here reads {other:g} Hz, where Mains says {mains:g}. Set Mains to {other:g} Hz (under Hum): {follows}.")


def is_range(r: dict) -> bool:
    """Whether a reading is given as a range: a figure from the products seen, with those under the noise able to add
    RANGE_DB or more (imdMax)."""
    return r.get("imd") is not None and r.get("imdMax") is not None and r["imdMax"] - r["imd"] >= RANGE_DB


def seen_gate(n_tests: int, averages: int = 1, window_name: str = WINDOW, noise_bins: int = 2 * NOISE_SPAN) -> float:
    """How many times its floor a product's net power must stand to count: SEEN at least, or the quantile that lets
    noise alone pass in IMD_FALSE of measurements across every test made (`n_tests`: the products read, times the
    channels and the steps of a sweep), less one (the test is on the power with the floor taken off). The lobe and the
    floor estimate's scatter are in (measure.ratio_gate), the latter from the `noise_bins` clean bins the product's noise
    was read from (_read). At 1 % a block and channel, a lognormal floor and the scatter of 32 bins assumed where the
    noise came from 8 to 16, a clean device showed a noise-made product in 2 % of single runs and a third to a half of
    default sweeps. More than 2 x NOISE_SPAN bins never lowers the gate: the model holds at 32 (checked on noise, 0.9
    to 1 times the rate asked) but under-rates the scatter of a median of more (1.3 to 1.5 times at 64 bins, up to 2.6
    at 128), and at 48 kHz on 65k most of SMPTE's products read 63, so a clean device showed a noise-made product in
    0.18 % of blocks for 0.1 %; a median of more bins only scatters less, so the 32-bin gate holds for them."""
    lobe = M._LOBE[window_name]
    noise_bins = min(max(1, int(noise_bins)), 2 * NOISE_SPAN)
    false = round(IMD_FALSE / max(1, n_tests), 12)
    nu = round(M.lobe_dof(window_name, 2 * lobe + 1, max(1, averages)), 6)
    if max(1, averages) == 1:
        # one spectrum: the floor is the median of exponential bins, whose low tail (what lets noise through) is far
        # heavier than measure.ratio_gate's lognormal at these rates: it let 2 to 2.5 times IMD_FALSE through
        one_sided = sum(M.bin_correlation(window_name, d) ** 2 for d in range(0, 9))
        g = _median_gate(false, nu, round(max(1.0, noise_bins / one_sided), 4))
    else:
        g = M.ratio_gate(false, nu, round(M.noise_rel_sd(window_name, noise_bins, max(1, averages)), 6))
    return max(SEEN, g - 1.0)


_MEDIAN_Z = np.linspace(-40.0, 25.0, 651)          # the median's quantile u = 1 / (1 + e^-z), from far down its low tail


@functools.lru_cache(maxsize=None)
def _median_gate(false: float, nu: float, m: float) -> float:
    """How many times its floor estimate a lobe's power (chi-squared with nu degrees of freedom, over nu) reads with
    noise alone this seldom, the estimate being the median of m independent exponential bins over ln 2: m is the clean
    bins over the window's correlation (the one-sided sum measure.noise_rel_sd uses). The median's quantile u is
    Beta((m + 1) / 2, (m + 1) / 2), integrated over; checked against Monte Carlo on Blackman-Harris spectra (32 bins
    beside the lobe, 1 % to 0.004 %): 0.91 to 0.97 times the rate asked; with 8 or 16 bins it lets through less, with
    64 or more it lets through more (1.3 to 2.6 times), so seen_gate never asks it for more than 32."""
    a = (m + 1) / 2
    u = 1.0 / (1.0 + np.exp(-_MEDIAN_Z))
    w = np.exp(a * np.log(u) + a * np.log1p(-u) - (2 * math.lgamma(a) - math.lgamma(2 * a)))   # Beta density x du/dz
    y = -np.log1p(-u) / math.log(2.0)              # the median over the mean it estimates

    def tail(g: float) -> float:
        h = np.array([M.chi2_tail(nu, g * float(v)) if nu * g * v < 1400 else 0.0 for v in y])
        return float(np.trapezoid(w * h, _MEDIAN_Z))
    lo, hi = 1.0, 1e5
    while hi / lo > 1 + 1e-6:
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if tail(mid) > false else (lo, mid)
    return float(math.sqrt(lo * hi))


def _read(sp: M.Spectrum, f: float, mask: Optional[np.ndarray] = None) -> Tuple[float, float, int]:
    """(power less the noise beside it, the noise in the lobe, the clean bins that noise is the median of) at f: volts
    squared. `mask` marks the bins that hold a
    known component (the tones, every product, their harmonics): the noise is the median of the clean bins beside the
    lobe, 2 x NOISE_SPAN of them in all, the window widened until it holds them (with the low tone 10 bins wide the
    neighbouring sidebands filled a fixed window and read as noise: sidebands 70 dB clear read 'below the noise'). The
    count is the one seen_gate's scatter term assumes: stopped at a quarter of it (12 bins between SMPTE's masked
    sidebands at 192 kHz on 32k), the floor scattered more than the gate allows and a clean device read a noise-made
    product in 6.6 % of runs, not 1 %. The count is returned for seen_gate: where even the widest window holds fewer,
    the gate rises; where the widened window holds more (63 for most of SMPTE's products at 48 kHz on 65k), it stays
    the 32-bin gate."""
    lobe = M._LOBE[WINDOW]
    k = int(round(f / sp.bin_hz))
    a = max(k - 1, 1)
    k = a + int(np.argmax(sp.amp[a:k + 2]))
    raw = float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
    used = 2 * NOISE_SPAN                         # _local_noise's ring: 16 bins either side
    if mask is None:
        per_bin = M._local_noise(sp.pwr, k, lobe)
    else:
        per_bin = 0.0
        span = NOISE_SPAN
        for _ in range(5):
            lo_a, lo_b = max(1, k - lobe - 1 - span), max(1, k - lobe - 1)
            hi_a, hi_b = min(len(sp.pwr), k + lobe + 2), min(len(sp.pwr), k + lobe + 2 + span)
            idx = np.concatenate([np.arange(lo_a, lo_b), np.arange(hi_a, hi_b)])
            idx = idx[~mask[idx]]
            if len(idx) >= 2 * NOISE_SPAN or span >= 16 * NOISE_SPAN:
                per_bin = float(np.median(sp.pwr[idx])) if len(idx) else M._local_noise(sp.pwr, k, lobe)
                used = len(idx) or used
                break
            span *= 2
    noise = (2 * lobe + 1) * per_bin / M._median_factor(sp.averages)
    return max(raw - noise, 0.0), noise, used


MASK_ORDERS_OVER = 7           # the known-component mask takes the products this many orders past the highest read


def _known_mask(sp: M.Spectrum, std: str, f1: float, f2: float, fs: int, kind: Optional[str],
                max_order: Optional[int] = None) -> np.ndarray:
    """The bins holding a known component: the two tones, the products, and the tones' harmonics, each with its lobe
    and a bin either side. Sidebands: every f2 +/- n f1 in the record, whatever the order read, since a device makes
    them past the orders read and the noise window widens until it finds clean bins (masked only to a few orders past
    the highest read, at 192 kHz on 32k the window found them on the unmasked sidebands of higher order, and products
    60 dB over the true floor read 'below the noise'). With the low tone too few bins wide for that margin, each
    sideband's mask narrows to leave the bins halfway between: both tones are bin-centred, so every sideband sits on a
    bin and the window's leakage ends within its lobe. Other kinds: the products MASK_ORDERS_OVER orders past the
    highest read, 9 at least."""
    lobe = M._LOBE[WINDOW]
    half = lobe + 1
    mask = np.zeros(len(sp.pwr), dtype=bool)
    top = int(max_order or spec(std, None, kind)["max_order"])
    kind = spec(std, None, kind)["kind"]
    if kind == "Sidebands" and f1 > 0:
        step = int(round(f1 / sp.bin_hz))                 # the sidebands' spacing in bins
        half = min(lobe + 1, max(lobe - 1, (step - 2) // 2))
        reach = int(math.ceil(max(f2, sp.f[-1] - f2) / f1))
        fr = [f1, f2] + [f2 + j * f1 for j in range(-reach, reach + 1) if j]
    else:
        # every product's line, folded below zero, those too near a tone or one another among them (each is a line
        # the noise beside a product must not take in)
        fr = [f1, f2] + [p[1] for p in _all_products(std, f1, f2, kind, max(9, top + MASK_ORDERS_OVER))]
    fr += [m * f1 for m in range(2, HARMONICS_AVOIDED + 1)] + [m * f2 for m in range(2, HARMONICS_AVOIDED + 1)]
    fr = np.asarray(fr, dtype=float)
    ks = np.rint(fr[(fr > 0) & (fr < sp.f[-1])] / sp.bin_hz).astype(int)
    for d in range(-half, half + 1):
        idx = ks + d
        mask[idx[(idx >= 0) & (idx < len(mask))]] = True
    return mask


def analyse_block(x: np.ndarray, fs: int, std: str, f1: float, f2: float, kind: Optional[str] = None,
                  max_order: Optional[int] = None, ref: str = "one", peak_over_tone2_db: Optional[float] = None,
                  summing: str = "volts", family: int = 1) -> dict:
    """One block's two-tone reading. `family`: how many blocks the measurement reads in all (the channels times the
    steps of a sweep), so that seen_gate holds IMD_FALSE across the whole measurement, not each block."""
    how = spec(std, None, kind)
    kind = how["kind"]
    sp = M.spectrum(x, fs, WINDOW)
    mask = _known_mask(sp, std, f1, f2, fs, kind, max_order)
    p1, n1, u1 = _read(sp, f1, mask)
    p2, n2, u2 = _read(sp, f2, mask)
    # the tones on this input at all: each one's net power over its lobe's noise by the gate a product must clear (two
    # tests). With one missing (DIM: the sine), every ratio would be noise against noise: an input with nothing on it
    # read 'IMD < 844 %' against tones of -160 dBV, so its ratios are left out (noSignal); the tones' levels stay
    def tone_gate(p, nz, used):
        return p > seen_gate(2, sp.averages, sp.window, used) * nz
    no_signal = not tone_gate(p2, n2, u2) or (kind != "DIM" and not tone_gate(p1, n1, u1))
    # against the high tone (sidebands and DIM), or for difference tones: both tones' RMS sum, their voltages summed,
    # or one of the pair
    ref = (p2 if kind != "Difference" else p1 + p2 if ref == "rms" else (math.sqrt(p1) + math.sqrt(p2)) ** 2 if ref == "both" else p1)
    rows, total, by_order, floor, amps = [], 0.0, {}, 0.0, {}
    net, bound_amps, bound_pow = {}, {}, 0.0          # per order: each product's net power (seen or not); the detection threshold
    bound_pows: Dict[int, float] = {}                 # per order: the products' detection thresholds, as powers
    caps: Dict[int, list] = {}                        # per order: (net power, seen, detection threshold) of each product
    prods = products(std, f1, f2, fs, kind, max_order, n=len(x))
    n_tests, gate_top = len(prods) * max(1, int(family)), 0.0
    for name, f, order in prods:
        p, noise, used = _read(sp, f, mask)
        seen_x = seen_gate(n_tests, sp.averages, sp.window, used)       # each product's own: its noise from `used` clean bins
        gate_top = max(gate_top, seen_x)
        seen = p > seen_x * noise                     # clearly above the floor: only those count
        floor += noise
        net.setdefault(order, []).append((p, seen))
        caps.setdefault(order, []).append((p, seen, seen_x * noise))
        bound_amps[order] = bound_amps.get(order, 0.0) + math.sqrt(seen_x * noise)
        bound_pows[order] = bound_pows.get(order, 0.0) + seen_x * noise
        bound_pow += seen_x * noise
        if seen:
            total += p
            by_order[order] = by_order.get(order, 0.0) + p
        rows.append({"name": name, "hz": E.num(f, 3), "order": order,
                     "dbc": E.num(M.db_power(p / ref), 2) if seen and ref > 0 else None,
                     "dbv": E.num(M.db_power(p), 2) if seen else None,
                     "floorDbc": E.num(M.db_power(noise / ref), 1) if ref > 0 and noise > 0 else None,
                     "seenDb": E.num(10 * math.log10(1 + seen_x), 1)})

    if summing == "am" and kind != "Sidebands":
        summing = "power"                             # AM only needs sidebands round a carrier: other kinds add as powers
    volts = summing == "volts" and kind != "DIM"
    # an order's pair added as phasors (as voltages, or AM only's |u + conj l|) can reach the voltage sum of its
    # products' thresholds: that is the bound a reading of nothing is under; added as powers, the thresholds' power sum
    pairs = summing in ("volts", "am") and kind != "DIM"
    if volts:
        # an order's two products add as voltages, the orders as powers; in an order with one product seen, the
        # unseen partner adds its net power (what is there, down to nothing), rather than nothing at all: dropped, the
        # pair read 2-3 dB low
        for o, lst in net.items():
            if any(seen for _, seen in lst):
                amps[o] = sum(math.sqrt(max(p, 0.0)) for p, _ in lst)
        by_order = {o: a * a for o, a in amps.items()}
        total = sum(by_order.values())
    # the bound a reading of nothing is under: the detection threshold of every product, summed as the reading is
    bound = sum(a * a for a in bound_amps.values()) if pairs else bound_pow
    # and each order's own: what an order with nothing of it seen is under ("< −121 dB" for d2, one "<" an order)
    order_bound = {o: (bound_amps[o] ** 2 if pairs else bound_pows[o]) for o in bound_amps}

    def db(p):
        return E.num(M.db_power(p / ref), 3) if ref > 0 and p > 0 else None
    level = M.dbv(math.sqrt(2 * p1) + math.sqrt(2 * p2)) - M.dbv(math.sqrt(2)) if p1 > 0 and p2 > 0 else None
    if peak_over_tone2_db is not None:
        # a composite that isn't two sines (DIM's square and sine): the block repeats, so its peak is rebuilt from the
        # square's odd harmonics and the sine as recorded (the played peak ratio added to the sine's level was the
        # output's peak only through a flat device)
        n, b = len(x), fs / len(x)
        k1, k2 = int(round(f1 / b)), int(round(f2 / b))
        bins = (list(range(k1, int(0.45 * fs / b), 2 * k1)) if k1 > 0 else []) + [k2]
        level = _peak_as_sine(np.fft.rfft(np.asarray(x, dtype=float) - float(np.mean(x))), bins, n) if p2 > 0 else None
    # sidebands: the products split into AM and FM, from the orders with a sideband clear of the noise. The split
    # |u + conj l|, |u - conj l| holds with the lower one near nothing: a single sideband is AM and FM of equal size (AM
    # and PM in quadrature cancel one side). Taking only orders whose pair both stood clear dropped such an order, and
    # AM only read it 'below the noise' 100 dB over its floor
    split = None
    if kind == "Sidebands":
        heard = sorted({r["order"] for r in rows if r["dbc"] is not None})
        split = am_fm(x, fs, f1, f2, heard, mask, family)
    if summing == "am" and kind == "Sidebands":
        # AM only, as SMPTE RP120 defines it (percentage amplitude modulation of the high tone, read by a demodulator)
        # and as Audio Precision's SMPTE reads it: the AM part of each order with a sideband heard, the orders summed as
        # powers. An order's AM part counts where it stands over that order's bound (the voltage sum of its products'
        # thresholds); else the order reads under that bound. Pure phase modulation reads nothing here where the
        # voltage sum read it in full
        am_orders = (split or {}).get("orders") or {}
        am_pow = {int(o): 10 ** (v["am"] / 10) * ref for o, v in am_orders.items() if v.get("am") is not None}
        am_pow = {o: v for o, v in am_pow.items() if v > order_bound.get(o, 0.0)}
        total = sum(am_pow.values())
        by_order = am_pow
    # the most the reading can be: the products left unseen were under their gates, so each is at most its detection
    # threshold. The seen sum alone (the "imd") is the least; with many small products under the noise it read 3 to 7
    # dB under the device's IMD, given as the IMD. Summed as the reading sums: within an order as voltages and the
    # orders as powers; or all as powers; AM only, an order not counted at most its own bound. None when nothing was
    # left out; with nothing seen, the bound
    unseen = sum(1 for lst in caps.values() for _, s_, _ in lst if not s_)
    if summing == "am" and kind == "Sidebands":
        left = [o for o in order_bound if o not in by_order]
        top_pow = total + sum(order_bound[o] for o in left) if left else None
    elif not unseen:
        top_pow = None
    elif volts:
        top_pow = sum(sum(math.sqrt(max(p, 0.0)) if s_ else math.sqrt(t) for p, s_, t in lst) ** 2 for lst in caps.values())
    else:
        top_pow = total + sum(t for lst in caps.values() for _, s_, t in lst if not s_)
    out = {"amfm": split, "imd": db(total), "imdMax": db(top_pow) if top_pow is not None else None,
           "productsSeen": len(prods) - unseen, "d2": db(by_order.get(2, 0.0)), "d3": db(by_order.get(3, 0.0)), "floor": db(floor), "bound": db(bound),
           "summing": summing, "seenDb": E.num(10 * math.log10(1 + gate_top), 1) if prods else None, "productsRead": len(prods),
           "orders": {str(o): db(by_order.get(o, 0.0)) for o in sorted({o for _, _, o in prods})},
           "orderBounds": {str(o): db(order_bound.get(o, 0.0)) for o in sorted({o for _, _, o in prods})},
           "tone1": E.num(M.db_power(p1), 3) if p1 > 0 else None, "tone2": E.num(M.db_power(p2), 3) if p2 > 0 else None,
           "level": E.num(level, 3), "products": rows, "noSignal": no_signal}
    if no_signal:
        # no tone to read against: no ratio, bound or floor is a reading of the device
        out.update(amfm=None, imd=None, imdMax=None, d2=None, d3=None, floor=None, bound=None, productsSeen=0,
                   orders={o: None for o in out["orders"]}, orderBounds={o: None for o in out["orderBounds"]},
                   products=[dict(r, dbc=None, dbv=None, floorDbc=None) for r in rows])
    return out


def am_fm(x: np.ndarray, fs: int, f1: float, f2: float, orders: List[int], mask: Optional[np.ndarray] = None,
          family: int = 1) -> Optional[dict]:
    """Sidebands split into AM and FM (Cabot): with both tones on bins, the record's transform (no window) gives each
    sideband's exact phasor; against the high tone's phase, amplitude modulation makes the lower sideband the conjugate
    of the upper (l = conj u) and frequency modulation its negative (l = -conj u). Per order n (the pair f2 -/+ (n-1) f1):
    AM = |u + conj l|, FM = |u - conj l|, against the high tone's amplitude; summed over `orders` (those with a
    sideband clear of the noise; one sideband alone is AM and FM of equal size) as powers.

    Each part, per order and summed, is tested against the noise in its bins: a part that isn't there is the noise of
    its two bins, which moved 20 dB from run to run and was printed to 0.1 dB. The noise per bin, sigma2, is the median
    of |X|^2 over the clean bins beside the sidebands (`mask`: the known components, from the same transform's bins)
    over ln 2; under noise alone |u +/- conj l|^2 is exponential with mean 2 sigma2, a part summed over r orders
    chi-squared with 2r degrees of freedom. A part counts where it stands over that law's quantile at
    IMD_FALSE / (2 parts x orders x `family`); else it is None and amBound / fmBound give the threshold, dB against the
    high tone. Returns {am, fm: dB against the high tone, None with no order given or under the noise; amBound, fmBound;
    orders: {n: {am, fm, amBound, fmBound}}}."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    X = np.fft.rfft(x - x.mean())
    b = fs / n
    k1, k2 = int(round(f1 / b)), int(round(f2 / b))
    if not (0 < k1 < k2 < len(X)) or abs(X[k2]) == 0:
        return None
    c = X[k2]
    c2 = abs(c) ** 2
    rot = np.conj(c) / abs(c)                       # the high tone's phase taken off every sideband
    pairs = []
    for order in orders:
        m = order - 1
        ku, kl = k2 + m * k1, k2 - m * k1
        if 0 < kl and ku < len(X):
            pairs.append((order, ku, kl))
    if not pairs:
        return {"am": None, "fm": None, "amBound": None, "fmBound": None, "orders": {}}
    # the noise per bin, from the clean bins beside the sidebands read (the mask's bins are the transform's: both are
    # rfft of the same record; without it, every multiple of the low tone's spacing round the high tone is left out)
    if mask is None or len(mask) != len(X):
        mask = np.zeros(len(X), dtype=bool)
        for j in range(-(k2 // k1) - 1, (len(X) - k2) // k1 + 2):
            for d in (-1, 0, 1):
                k = k2 + j * k1 + d
                if 0 <= k < len(X):
                    mask[k] = True
        mask[:2] = True
    span, idx = NOISE_SPAN, np.array([], dtype=int)
    while True:
        near = sorted({k for _, ku, kl in pairs for kc in (ku, kl) for k in range(kc - span, kc + span + 1)
                       if 0 < k < len(X) and not mask[k]})
        idx = np.asarray(near, dtype=int)
        if len(idx) >= 2 * NOISE_SPAN * len(pairs) or span >= 16 * NOISE_SPAN:
            break
        span *= 2
    sigma2 = float(np.median(np.abs(X[idx]) ** 2)) / math.log(2) if len(idx) else 0.0
    p_false = IMD_FALSE / (2 * len(pairs) * max(1, int(family)))

    def gate(r):
        """The power (|X|^2) a part summed over r orders stands over by noise alone with probability p_false."""
        lo, hi = 0.0, 1.0
        while M.chi2_tail(2 * r, hi) > p_false:
            hi *= 2
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if M.chi2_tail(2 * r, mid) > p_false else (lo, mid)
        return sigma2 * 2 * r * hi                  # chi2_tail takes chi-squared over its degrees of freedom

    def db(p):
        return 10 * math.log10(max(p / c2, 1e-30))
    one = gate(1)
    am2 = fm2 = 0.0
    per = {}
    for order, ku, kl in pairs:
        u, l = X[ku] * rot, X[kl] * rot
        a = abs(u + np.conj(l)) ** 2
        f = abs(u - np.conj(l)) ** 2
        per[str(order)] = {"am": E.num(db(a), 2) if a > one else None, "fm": E.num(db(f), 2) if f > one else None,
                           "amBound": None if a > one else E.num(db(one), 2), "fmBound": None if f > one else E.num(db(one), 2)}
        am2 += a
        fm2 += f
    top = gate(len(pairs))
    return {"am": E.num(db(am2), 3) if am2 > top else None, "fm": E.num(db(fm2), 3) if fm2 > top else None,
            "amBound": None if am2 > top else E.num(db(top), 3), "fmBound": None if fm2 > top else E.num(db(top), 3),
            "orders": per}


def floor_power(x: np.ndarray, fs: int, std: str, f1: float, f2: float, pplan: Optional[dict], kind: Optional[str] = None,
                max_order: Optional[int] = None, mains: Optional[float] = None, hum_in: bool = True, tones3: Optional[list] = None) -> float:
    """From a block recorded with the generator off: the noise power (volts squared) a reading would count as
    products. Two tones: the lobes at the product frequencies, summed. Multitone: the gaps' mean, scaled to the band,
    as TD+N is. NPR: the fullest notch's mean, scaled to the bins the noise plays in. Both read the block through Hann. Against the step's reference
    (the high tone; the signal's RMS) it is the lowest reading that step could give. `mains`: Multitone, the hum lines on
    its multiples left out of the gaps first, and their total counted back with `hum_in`, as the reading
    takes them (a line on a tone's bin was missed by the gaps and the line sat under the reading)."""
    x = np.asarray(x, dtype=float)
    if std == THREE and tones3:
        return three_floor_power(x, fs, list(tones3), int(max_order or 3), float(mains or 0.0))
    if pplan is None:
        sp = M.spectrum(x - x.mean(), fs, WINDOW)
        lobe = M._LOBE[WINDOW]
        tot = 0.0
        for _, f, _o in products(std, f1, f2, fs, kind, max_order, n=len(x)):
            k = int(round(f / sp.bin_hz))
            tot += float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
        return tot
    n = len(x)
    hz = fs / n
    # the block isn't periodic (the generator is off): read through Hann, scaled to noise power per bin. With no window
    # the inputs' slow drift after the signal stops (AC-coupled inputs) leaked across the band and the line read 22 to
    # 26 dB over the readings it should lie under
    sp = _off_spectrum(x, fs)
    p = sp.pwr
    ks = np.asarray(pplan["bins"])
    if std == "Multitone":
        band = np.arange(int(math.ceil(BAND[0] / hz)), int(math.floor(_top(fs) / hz)) + 1)
        gap = band[~np.isin(band, ks)]
        hp = 0.0
        if mains:
            # the hum lines counted from the Hann bins, as the multitone's silent block counts them, and their skirts
            # left out of the gaps' mean
            hp = float(E.hum_split(sp, mains, BAND[0], _top(fs), "none")["power"]) if hum_in else 0.0
            clear = gap[~E._line_skirts(sp, mains, None, E.HUM_TOP_HZ)[gap]]
            gap = clear if len(clear) else gap
        return float(p[gap].mean()) * len(band) + hp
    return max(float(p[a:b + 1].mean()) for _, a, b in pplan["notches"]) * len(ks)


def _off_spectrum(x: np.ndarray, fs: int) -> M.Spectrum:
    """A block recorded with the generator off, through Hann: its pwr is noise power per bin (the window's power taken
    out), so means over bins compare with the rectangular bins of the periodic signal read beside it."""
    x = np.asarray(x, dtype=float)
    return M.spectrum(x - x.mean(), fs, "hann")


def npr_floor_db(x_off: np.ndarray, fs: int, pplan: Optional[dict], notches: List[dict]) -> Optional[float]:
    """The lowest IMD (-NPR) an NPR step could read from a block recorded with the generator off: in each notch the
    noise's mean power per bin against the density played beside that notch (`densBeside`, from the step's own
    reading), the worst notch's. The generator-off block is read through Hann (it isn't periodic); `densBeside` is the
    played noise's own density, periodic in its block, and stays rectangular."""
    if not pplan or not notches:
        return None
    p = _off_spectrum(np.asarray(x_off, dtype=float), fs).pwr
    worst = None
    for (fc, a, b), row in zip(pplan["notches"], notches):
        dens = row.get("densBeside")
        if dens is None or b >= len(p):
            continue
        inside = float(p[a:b + 1].mean())
        if inside <= 0 or dens <= 0:
            continue
        v = -10 * math.log10(dens / inside)          # IMD = -NPR
        worst = v if worst is None or v > worst else worst
    return worst


def read_block(x, fs, std, f1, f2, pplan, played_rms, crest, how: Optional[dict] = None) -> dict:
    if std in PERIODIC:
        return analyse_periodic(x, fs, std, pplan, played_rms, crest, (how or {}).get("mains"), (how or {}).get("channels", 2),
                                (how or {}).get("hum_in", True))
    how = how or {}
    if std == THREE:
        return analyse_three_block(x, fs, list(how["tones3"][0]), list(how["tones3"][1]), how)
    return analyse_block(x, fs, std, f1, f2, how.get("kind"), how.get("max_order"), how.get("ref", "one"), how.get("peak_db"),
                         how.get("sum", "volts"), how.get("family", 1))


def plan(s: dict) -> Tuple[Optional[dict], List[float], List[Optional[float]]]:
    """(drive, generator levels, output targets) before the probe: levels for the generator, targets for the output."""
    g = s["imd"]
    drive = E.drive_of("imd", s)
    if g["mode"] != "Sweep":
        return drive, [float(g["level"])] if drive is None else [], [None] if drive is None else [drive["targetDbv"]]
    if drive is None:
        return None, E.step_points({"from": g["from"], "to": g["to"], "step": g["step"]}, "tvl"), []
    return drive, [], E.step_points({"from": drive["fromDbv"], "to": drive["targetDbv"], "step": g["step"]}, "tvl")


def pairs_across(g: dict, std: str, f1: float, f2: float, how: dict, fs: int, n: int) -> List[Tuple[float, float, float]]:
    """Against frequency: [(the frequency a point is drawn at, f1, f2)], bin-centred. A difference pair keeps its spacing
    and steps its centre; a sideband pair keeps its low tone and steps the upper one. Points whose tones or products
    leave the band, or fall on one another, are left out."""
    pts = E.step_points({"start": g["fStart"], "stop": g["fStop"], "pts": g["fPts"], "spacing": "Log"}, "tvf")
    out, seen = [], set()
    for fc in pts:
        if how["kind"] == "Difference":
            d = f2 - f1
            a, b = signals.bin_centred(fc - d / 2, fs, n), signals.bin_centred(fc + d / 2, fs, n)
        else:
            a, b = f1, signals.bin_centred(fc, fs, n)
        if a < 10.0 or b >= 0.45 * fs or b - a < 20.0 * fs / n or (a, b) in seen:
            continue
        if how["kind"] == "Sidebands" and b < 4 * a:      # the sidebands must stand clear of the low tone's own harmonics
            continue
        # a product on a tone's own harmonic (DIN's 249.76 Hz x 4 at the 1 kHz point) reads the harmonic as IMD, and one
        # on a tone or on another product can't be read apart from it (CCIF's 1 kHz point: d3's lower product, folded
        # to 499 Hz, on the 500 Hz tone; 2.5 kHz: d2 and d3's lower product 8 bins apart at 48 kHz on 32k): the
        # upper tone is nudged a few bins off the collision, or the point left out
        nudged = _clear_of_harmonics(std, a, b, fs, n, how)
        if nudged is None:
            continue
        a, b = nudged
        if (a, b) in seen or not products(std, a, b, fs, how["kind"], min(how["max_order"], 3), n=n) \
                or product_clashes(std, a, b, fs, n, how["kind"], min(how["max_order"], 3)):
            continue
        seen.add((a, b))
        out.append((float(fc), a, b))
    return out


def _clear_of_harmonics(std: str, a: float, b: float, fs: int, n: int, how: dict, tries: Optional[int] = None) -> Optional[Tuple[float, float]]:
    """(f1, f2) with the upper tone moved by whole bins, the nearest first, until no product up to the standard's order
    lies on a harmonic of either tone, on a tone or on another product (product_clashes); None when none within `tries`
    bins (2 x CLEAR_BINS + 2 unless given) is clear."""
    hz = fs / n
    if tries is None:
        tries = 2 * CLEAR_BINS + 2
    for k in [0] + [s * i for i in range(1, tries + 1) for s in (1, -1)]:
        bb = b + k * hz
        if bb <= a or bb >= 0.45 * fs:
            continue
        # clear when nothing of the orders read lies on a harmonic, a tone or another product at this upper tone
        if not product_clashes(std, a, bb, fs, n, how["kind"], how["max_order"]):
            return a, bb
    return None


def _product_words(name: str, formula: str = "") -> str:
    """A product as the refusals and checks name it: "d2 (f2 − f1)", "d3's lower product (2 f1 − f2)", "the third-order
    upper sideband (f2 + 2 f1)"; without the formula when none is given."""
    tail = f" ({formula})" if formula else ""
    if name.startswith("d"):
        o, _, side = name.partition(" ")
        return f"{o}'s {'lower' if side == 'low' else 'upper'} product{tail}" if side else f"{o}{tail}"
    if "," in name:
        o = int(name.split(",")[0])
        return f"the {E._ordinal(o)}-order {'lower' if '−' in name else 'upper'} sideband{tail}"
    return f"the product {name}"


def _and(items: List[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _spacing_bins(std: str, g: dict, kind: str, fs: int, n: int, mains: float) -> Tuple[int, float]:
    """(bins, Hz) of what separates a pair's first products from its tones at an n-point FFT: the lower tone for
    sidebands, the tones' spacing for difference tones (each tone bin-centred for that FFT, as it plays)."""
    a, b, _ = tones(std, fs, n, dict(g, _mains=mains))
    gap = a if kind == "Sidebands" else b - a
    return int(round(gap / (fs / n))), gap


def _refuse_unreadable_pair(std: str, g: dict, f1: float, f2: float, how: dict, fs: int, n: int, mains: float) -> None:
    """MeasureError for a pair whose products can't be read apart: (a) the lower tone (sidebands) or the tones' spacing
    (difference tones) under CLEAR_BINS bins of the FFT, so the first products sit inside a tone's own lobe (a clean
    loopback read 1 to 28 % IMD); (b) at one level or against level, two products of different orders on one line (10
    + 15 kHz: f2 - f1 and 2 f1 - f2 are both 5 kHz, read as d2 and again as d3). Against frequency each point is moved
    or left out instead (pairs_across)."""
    kind = how["kind"]
    bins, gap = _spacing_bins(std, g, kind, fs, n, mains)
    if bins < CLEAR_BINS:
        sizes = [int(v) for v in SCHEMA["imd"]["fft"].choices]
        bigger = next((m for m in sorted(sizes) if m > n and _spacing_bins(std, g, kind, fs, m, mains)[0] >= CLEAR_BINS), None)
        at = f"at {fs / 1000:g} kHz on {n} points"
        if kind == "Sidebands":
            what = (f"The lower tone ({W.hz(gap)}) spans only {bins} FFT bins {at}, so its first sidebands lie {bins} bins from "
                    f"the upper tone and can't be read apart from its lobe ({CLEAR_BINS} bins are needed).")
        else:
            what = (f"The tones are only {bins} FFT bins apart ({W.hz(gap)}) {at}, so the products beside the pair lie {bins} "
                    f"bins from a tone and can't be read apart from its lobe ({CLEAR_BINS} bins are needed).")
        if bigger:     # a lower rate only where there is one: 48 kHz is the analyzer's lowest
            fix = f" Choose an FFT of {bigger} points or more" + (", or a lower rate." if fs > min(SW.P.SAMPLE_RATES) else ".")
        elif fs > min(SW.P.SAMPLE_RATES):
            fix = " Choose a lower rate, or " + ("a higher lower tone." if kind == "Sidebands" else "tones further apart.")
        else:
            fix = " Choose " + ("a higher lower tone." if kind == "Sidebands" else "tones further apart.")
        raise E.MeasureError(what + fix)
    if g.get("mode") == "Frequency":
        return
    def on_products(cs):
        return [c for c in cs if not c["on"].startswith("the ")]      # on another product, not on a tone or a harmonic
    every = product_clashes(std, f1, f2, fs, n, kind, how["max_order"])
    clash = on_products(every)
    if not clash:
        return
    a = clash[0]
    b = next(c for c in every if c["name"] == a["on"])                # within CLEAR_BINS of a: left out too, for some cause
    lo, hi = sorted((a, b), key=lambda c: c["order"])
    ok = next((m for m in (9, 7, 5, 3, 2) if m < how["max_order"] and not on_products(product_clashes(std, f1, f2, fs, n, kind, m))), 2)
    raise E.MeasureError(f"For {W.hz(f1)} + {W.hz(f2)}, {_product_words(lo['name'], lo['formula'])} and "
                         f"{_product_words(hi['name'], hi['formula'])} both fall at {W.hz(lo['hz'])}: one line can't be read as "
                         f"two orders. Move a tone (pairs in a ratio of small whole numbers, such as 2:3, do this), or read up "
                         f"to the {E._ordinal(ok)} order only (Maximum IMD order).")



def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["imd"], wiring(s["path"])
    fs, n = qa.sample_rate, int(g["fft"])
    chans = w["channels"]
    std = g["std"]
    f1, f2, ratio = tones(std, fs, n, dict(g, _mains=float(s["noise"]["mains"])))
    how = spec(std, g, f1=f1)
    if std == "Multitone":
        # the steps read as the sweep runs (its stop) take the hum as analyse() does
        how.update(mains=float(s["noise"]["mains"]), hum_in=hum_in_tdn(g))
    three = None                                         # Three-tone: ([f1, f2, f3] as played, [1, r2, r3])
    if std == THREE:
        three = three_tones(fs, n, g)
        how.update(tones3=three, mains=float(s["noise"]["mains"]))
        if g["mode"] == "Frequency":
            raise E.MeasureError("Three tones have no rule for moving together across the band: measure at one level, or against level.")
        why3 = three_refusal(three[0], fs, n, how["max_order"], how["mains"])
        if why3:
            raise E.MeasureError(why3)
    pplan, unit, unit_rms, crest = None, None, None, None
    pre_rolls: List[float] = []
    if std in PERIODIC:
        cnt = mt_count(g) if std == "Multitone" else None
        if cnt and mt_refusal(fs, n, cnt):
            raise E.MeasureError(mt_refusal(fs, n, cnt))           # before anything plays
        pplan = periodic_plan(std, fs, n, mt_density(g) if std == "Multitone" else 3, cnt)
        unit, unit_rms = periodic_wave(std, pplan, n)
        crest = 20 * math.log10(1.0 / float(np.sqrt(np.mean(unit ** 2))))
    if std not in PERIODIC and std not in DIM and std != THREE:
        _refuse_unreadable_pair(std, g, f1, f2, how, fs, n, float(s["noise"]["mains"]))
    if std == "CCIF" and len(products(std, f1, f2, fs, n=n)) < 3:
        raise E.MeasureError(f"CCIF's 21 kHz product needs a higher sample rate than {fs // 1000} kHz.")
    dim_db = None
    if std in DIM:
        if fs < DIM_MIN_RATE:
            raise E.MeasureError(f"DIM's square wave needs harmonics far above the audio band: a sample rate of {DIM_MIN_RATE // 1000} kHz or "
                                 f"more, not {fs // 1000} kHz. Change it on the Analyzer page.")
        unit, dim_db = dim_unit(fs, n, f1, f2, DIM[std])
        how = dict(how, peak_db=dim_db)
    if std == "Custom" and not products(std, f1, f2, fs, how["kind"], how["max_order"], n=n):
        raise E.MeasureError("None of this pair's products can be read: they fall on the tones themselves or above the band. "
                             "Move the tones apart, or choose the other kind of product.")
    drive, levels, targets = plan(s)
    gain, note = 0.0, None
    if drive is not None:
        pr = E.probe_gain(ctx, drive["targetDbv"], E.PROBE_HZ, chans)
        gain = max(pr["gainDb"].values())
        levels = [round(t - gain, 4) for t in targets]
        # a step within E.CEILING_TOL_DB above the ceiling plays at the ceiling; one further above is left out
        kept = [(t, h) for t, h in ((t, E.at_ceiling(lv, E.drive_ceiling(drive))) for t, lv in zip(targets, levels)) if h is not None]
        if not kept:
            E.drive_generator(drive, pr, targets[0])        # raises: above the ceiling
        # each input that doesn't play, by what it read at the probe (app.idle): a first step that would pass the line is
        # refused before the level is said to be found (by the probe's 1 kHz tone: see docs/api.md); every block after it
        # is held by the one before (the Watch below)
        try:
            t0 = kept[0][0]
            first = (E.imd_out_text(10 ** (t0 / 20) if drive["by"] == "Output volts" else 10 ** (t0 / 10) / (drive["loadOhms"] or 1.0),
                                    drive["by"], drive["loadOhms"] or 0.0) + " at the device's output")
            E.idle_hold(ctx, ctx.idle.get("probe"), kept[0][1], first if len(kept) == 1 else f"the sweep's first step, {first},",
                        "the probe")
        except E.MeasureError as e:
            raise E.probed(e, pr, drive.get("loadOhms")) from None
        E.level_found(ctx)
        if len(kept) < len(levels):
            note = (f"The sweep ends short of the target: the gain reads {gain:+.2f} dB, so the next step takes more than "
                    f"the {E.drive_ceiling(drive):+.1f} dBV ceiling at the device.")
        levels, targets = [h for _, h in kept], [t for t, _ in kept]
        drive.update(pr, generatorDbv=levels[-1], generatorFrom=levels[0])
    stop = None if g["stopAt"] == "Off" or g["mode"] != "Sweep" else 20 * math.log10(float(g["stopAt"]) / 100)
    across = None
    if g["mode"] == "Frequency":
        if std in PERIODIC:
            raise E.MeasureError("Multitone and NPR fill the band already: against frequency is for two tones.")
        across = pairs_across(g, std, f1, f2, how, fs, n)
        if len(across) < 2:
            raise E.MeasureError("Fewer than two frequencies fit between Start frequency and Stop frequency with this pair: widen the span.")
        levels, targets = [levels[0]] * len(across), ([targets[0]] * len(across) if drive else targets)
    lead = signals.lead_frames(fs)
    t = (np.arange(2 * lead + n) - lead) / fs
    rng = None
    blocks_l, blocks_r, steps, stopped = [], [], [], None
    expect, expect_lv, expect_rms = None, None, None
    rms_db = 20 * math.log10(rms_ratio(g, fs))          # what plays, its RMS against its level (peak as a sine)
    in_lim = E.INPUT_LIMIT_DBV - max(E.ext_db(s))        # the inputs' limit at the device: a peak, as the level is
    part, part_why = E.parts_limit(s)                    # the load's rating and a divider's: an RMS
    cancelled = False
    # A swept pair proves each of its tones held, as a stepped sweep's tone does (qa403.sweep.prove_tone): either tone
    # may be the strongest line, each heard, and against frequency each near what its gain so far leads to expect. A
    # multitone, NPR and DIM's square aren't a pair of tones to prove. ref: per (input, tone) the gain and where read;
    # floor: the noise beside that tone at the last step kept; before: the pair played last (the probe's tone at first).
    prove = E.prove_of(s, E.PROBE_HZ if drive is not None else None) if g["mode"] != "Single" and pplan is None and dim_db is None else None
    n_tones = 3 if three else 2                    # the tones each block proves (Three-tone: each of the three)
    ref: Dict[tuple, Tuple[float, float]] = {(c, j): (gain, E.PROBE_HZ) for c in chans for j in range(n_tones)} if prove and prove["gainHz"] else {}
    floor: Dict[tuple, float] = {}
    before = (E.PROBE_HZ,) * n_tones if prove and prove["gainHz"] else (None,) * n_tones
    retaken: List[float] = []
    missing: List[dict] = []
    worst_hist: List[Tuple[float, float]] = []     # (level, worst IMD) of each step kept since the last dash or step left out: the IMD stop's trend
    seen: List[dict] = []                          # each step kept, as read on the fly ({dbv, overloaded, L, R}): where 1 % is bracketed
    # every block played is held first by what the inputs that don't play read in the block before (the probe's, at
    # first), at each line of what plays (app.idle.Watch): one that would pass the line isn't played (Held)
    watch = _idle.Watch(qa, chans, ctx.idle.get("probe") if drive is not None else None)
    held_stop = False

    def lines_of(f1, f2):
        """What plays, as steady tones: the pair's two, a multitone's bins; NPR's noise and DIM's square and sine (None)
        are read by the block's own peak (app.idle.look's peak mode)."""
        if pplan is not None:
            return [k * fs / n for k in pplan["bins"]] if std == "Multitone" else None
        if three:
            return list(three[0])                  # three steady tones, charged as a pair's are: their peaks summed
        return None if dim_db is not None else [f1, f2]

    def tone_list(lv, f1, f2):
        """[(Hz, peak volts)] of the tones played at level lv: the pair's two, or the three."""
        if three:
            return list(zip(three[0], three_amplitudes(lv, three[1])))
        a1, a2 = amplitudes(lv, ratio)
        return [(f1, a1), (f2, a2)]

    def wave(lv, f1, f2, tt):
        """The tones at level lv, sample by sample at the times tt."""
        return sum(a * np.sin(2 * np.pi * f * tt) for f, a in tone_list(lv, f1, f2))

    def take(x, pre, lv, f1, f2):
        """The block of the tones at level lv, `pre` frames of the signal played ahead of it, the input range moved up while it overloads; None
        when a Stop cut its tone short (the step is dropped, the sweep ends cancelled as a Stop between steps ends it).
        Raises _idle.Held, nothing played, where an input that doesn't play would pass the line."""
        nonlocal rng
        while True:
            try:
                def goes_on(rec):
                    """No louder at the inputs than the sweep may reach, and not where its IMD stop ends it."""
                    reads = reads_of(rec.part(pre), lv, f1, f2)
                    if max((r["level"] for r in reads if r["level"] is not None), default=-math.inf) > in_lim + 1e-9:
                        return False
                    return not over_stop(reads, lv, not steps and not missing)[1]
                with acquiring(again=goes_on, what=W.minus(f"{'multitone' if pplan else f'{W.hz(f1)} and {W.hz(f2)}'}, {W.sig(round(lv, 2), 4)} dBV")):
                    rec = watch.record_waveform(n + pre, left=x if "L" in chans else None, right=x if "R" in chans else None,
                                                lines=lines_of(f1, f2))
            except NotArmed:
                if ctx.should_stop():
                    return None
                raise
            if pre:
                rec = rec.part(pre)
            if not (rec.overloaded and g["range"] == "Auto" and qa.input_range < SW.P.INPUT_RANGES_DBV[-1]):
                return rec
            replaced(rec)
            rng = SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(qa.input_range) + 1]
            E._set_range(ctx, rng)

    def reads_of(rec, lv, f1, f2):
        """What each input reads of a block at level lv, gated as analyse() gates it, across the steps and channels."""
        return [read_block(b, fs, std, f1, f2, pplan, unit_rms * math.sqrt(2) * 10 ** (lv / 20) if pplan else None, crest,
                           dict(how, family=len(levels) * len(chans)))
                for c, b in (("L", rec.left), ("R", rec.right)) if c in chans]

    def over_stop(reads, lv, first):
        """(the worst IMD of the inputs' readings at level lv, whether it ends the sweep). `first`: at the sweep's own first step.
        Over the limit ends the sweep unless the reading is on its way down, as the level sweep's THD+N stop has it:
        a multitone or NPR sweep that starts quietly reads the analyzer's noise against a small signal (4 % at
        -80 dBV on a loopback) and falls a dB a dB as the level rises. The first step may be over, and so may a step
        reading under the one before by half the level step (SW.STOP_FALLING_DB at most, SW.STOP_FALLING_MIN_DB at
        least), or one where the last four steps fall more than 0.4 dB a dB; distortion level or rising stops it.
        The first step is the sweep's own first level (a reading after steps that read a dash or were left out
        isn't, though it be the first kept), and the step before is the
        one right before: after a dash there is none to fall from, and a sweep from a dash played on into clipping."""
        worst = max((r["imd"] for r in reads if r["imd"] is not None), default=None)
        if stop is None or worst is None:
            return worst, False
        before_w = worst_hist[-1] if worst_hist else None
        recent = (worst_hist + [(float(lv), float(worst))])[-4:]
        trend = (len(recent) >= 3 and recent[-1][0] - recent[0][0] > 0
                 and np.polyfit([a for a, _ in recent], [b for _, b in recent], 1)[0] < -0.4)
        falling = first or trend or before_w is not None and worst < before_w[1] - min(
            SW.STOP_FALLING_DB, max(SW.STOP_FALLING_MIN_DB, 0.5 * abs(float(lv) - before_w[0])))
        return worst, bool(worst > stop and not falling)

    def pair_proof(rec, lv, f1, f2):
        """Why the block doesn't hold both tones (None: it does, or can't be told), and each (input, tone)'s proof."""
        why, proofs = None, {}
        tl = tone_list(lv, f1, f2)
        for c in chans:
            sp = M.spectrum(rec.left if c == "L" else rec.right, fs, WINDOW)
            for j, (f, a) in enumerate(tl):
                other = tuple(h for k, (h, _a) in enumerate(tl) if k != j)
                dbv = M.dbv(a / math.sqrt(2))
                r = ref.get((c, j))
                octs = abs(math.log2(f / r[1])) if r is not None and across else 0.0
                p = SW.prove_tone(sp, f, None if r is None else dbv + r[0], SW.PROVE_TOL_DB + SW.PROVE_SLOPE_DB_OCT * octs,
                                  prove["mains"], level_test=bool(across), others=other,
                                  heard_tol_db=SW.PROVE_TOL_DB + SW.PROVE_SLOPE_DB_OCT * min(octs, SW.PROVE_HEARD_OCT),
                                  floor=floor.get((c, j)), before=before[j])
                proofs[(c, j)] = p
                if p.why and why is None:
                    why = (f"IN {c}: " if len(chans) > 1 else "") + p.why
        return why, proofs
    for i, lv in enumerate(levels):
        if ctx.should_stop():
            if len(steps) < E.KEEP_STEPS:
                raise E.Cancelled("cancelled")
            cancelled, stopped = True, f"cancelled before step {i + 1} of {len(levels)}"     # kept, as far as it got
            break
        if across:
            _, f1, f2 = across[i]
        ctx.progress(i, len(levels), (f"{std}: {f1:g} and {f2:g} Hz" if across else f"{std} at {lv:+.1f} dBV")
                     + (f" ({E._out_value(targets[i], drive)} out)" if drive else ""))
        ahead = (lv + gain) if expect is None else expect + (lv - expect_lv)
        # the level is the sine's with the same peak, held to the analyzer's inputs (a peak); the load's rating and a
        # divider's are held to the RMS of what plays, rms_db under it (a 1:1 pair 3.01 dB), or as the last block read
        ahead_rms = (ahead + rms_db) if expect_rms is None else expect_rms + (lv - expect_lv)
        if ahead > in_lim + 1e-9:
            stopped = (f"the next step would put about {SW._where_level(qa, ahead, chans)}, above the {in_lim:+.1f} dBV "
                       f"this sweep may reach there, set by the {E.INPUT_PEAK_LIMIT_V:g} V peak this app drives the analyzer's inputs to")
            break
        if part is not None and ahead_rms > part + 1e-9:
            stopped = (f"the next step would put an RMS of about {SW._where_level(qa, ahead_rms, chans)} ({ahead:+.1f} dBV "
                       f"peak as a sine), above the {part:+.1f} dBV this sweep may reach there, set by {part_why}")
            break
        want = E.auto_range(qa, ahead) if g["range"] == "Auto" else int(g["range"])
        if want != rng:
            E._set_range(ctx, want)
            rng = want
        pre = 0
        if pplan is not None or dim_db is not None:           # one block repeated: its peak where a sine's at lv is
            # A multitone or noise is read with no window, so everything in the block has to repeat with it. What doesn't
            # is the start: the tones' onset through the analyzer's AC-coupled inputs (0.4 Hz) leaves a decaying step
            # that takes seconds to go, and on the bench it stood 38 dB over the noise at 20 to 50 Hz and read as a
            # TD+N of -72 dB through cables alone. So whole blocks are played first, PERIODIC_SETTLE_S of them, and the
            # last one is the one read.
            # the pre-roll: PERIODIC_SETTLE_S at least, or this unit's own settling on the range in use as Check the
            # analyzer timed it (E2), at most PERIODIC_SETTLE_CAP_S
            own = E.unit_settle_s(qa)
            pre_s = max(PERIODIC_SETTLE_S, min(PERIODIC_SETTLE_CAP_S, own)) if own is not None else PERIODIC_SETTLE_S
            pre = int(math.ceil(pre_s * fs / n)) * n if pplan is not None else 0
            pre_rolls.append(round(pre / fs, 2))
            x = np.resize(unit * math.sqrt(2) * 10 ** (lv / 20), len(t) + pre)
        else:
            x = wave(lv, f1, f2, t)
        try:
            rec = take(x, pre, lv, f1, f2)
        except _idle.Held as h:
            stopped, held_stop = _idle.stop_words(f"step {i + 1}" if len(levels) > 1 else "the level", h.c, h.v), True
            break
        if rec is None:
            if len(steps) < E.KEEP_STEPS:
                raise E.Cancelled("cancelled")
            cancelled, stopped = True, f"cancelled during step {i + 1} of {len(levels)}"
            break
        if prove is not None and not rec.overloaded:
            why, proofs = pair_proof(rec, lv, f1, f2)
            if why is not None:
                # the block didn't hold the pair: once more, the tones played RETAKE_DWELL_S longer first; kept if it
                # holds them, or both takes read the tones alike (the device's own response), else left out
                replaced(rec)
                extra = int(math.ceil(SW.RETAKE_DWELL_S * fs / SW.P.CHUNK_FRAMES)) * SW.P.CHUNK_FRAMES
                tr = (np.arange(len(t) + extra) - lead - extra) / fs
                try:
                    rec = take(wave(lv, f1, f2, tr), extra, lv, f1, f2)
                except _idle.Held as h:
                    stopped, held_stop = _idle.stop_words(f"step {i + 1}" if len(levels) > 1 else "the level", h.c, h.v), True
                    break
                if rec is None:
                    if len(steps) < E.KEEP_STEPS:
                        raise E.Cancelled("cancelled")
                    cancelled, stopped = True, f"cancelled during step {i + 1} of {len(levels)}"
                    break
                first = proofs
                why, proofs = pair_proof(rec, lv, f1, f2) if not rec.overloaded else (None, {})
                if why is not None and not SW.takes_agree(first, proofs):
                    replaced(rec)
                    missing.append({"f": float(across[i][0] if across else f2), "dbv": float(lv), "why": W.minus(why),
                                    **({"target": targets[i]} if drive else {})})
                    before = tuple(f for f, _a in tone_list(lv, f1, f2))
                    worst_hist.clear()         # nor is a step kept after it compared with one kept before it
                    continue                   # left out: not in the curve, nor the stops that follow it
                retaken.append(float(across[i][0]) if across else float(lv))
            tl = tone_list(lv, f1, f2)
            for (c, j), p in proofs.items():
                if p.heard:
                    ref[(c, j)] = (p.dbv - M.dbv(tl[j][1] / math.sqrt(2)), tl[j][0])
                if p.why is None or p.kind == "level":
                    floor[(c, j)] = p.noise
            before = tuple(f for f, _a in tl)
        blocks_l.append(rec.left.astype(np.float32))
        blocks_r.append(rec.right.astype(np.float32))
        steps.append({"dbv": lv, "target": targets[i] if drive else None, "input_range": qa.input_range,
                      "overloaded": rec.overloaded, **({"f": across[i][0], "f1": f1, "f2": f2} if across else {})})
        reads = reads_of(rec, lv, f1, f2)              # the points drawn as the sweep runs, gated as analyse() gates them
        seen.append({"dbv": lv, "overloaded": rec.overloaded, **dict(zip([c for c in "LR" if c in chans], reads))})
        levels_seen = [r["level"] for r in reads if r["level"] is not None]
        # and the block's RMS, which the load's rating is in: a level is the sine's with the same peak, and DIM's square
        # wave puts 0.5 dB more power into the load than that says
        rms_top = E.recorded_top_dbv([b for c, b in (("L", rec.left), ("R", rec.right)) if c in chans], fs)
        levels_seen += [rms_top] if rms_top is not None and levels_seen else []
        expect, expect_lv = (max(levels_seen) if levels_seen else ahead), lv
        expect_rms = rms_top if rms_top is not None and len(levels_seen) > 1 else expect + rms_db
        seen[-1].update(top=expect, topRms=expect_rms)     # what the step put out, as the next step's stop reads it
        if len(levels) > 1:                           # a sweep: the point as it is measured
            ctx.point(dict({"trace": "", "x": E.num(across[i][0] if across else lv, 4), "unit": "Hz" if across else "dBV"},
                           **{c: {"imd": E.num(r["imd"], 2), "level": E.num(r["level"], 3)} for c, r in zip([c for c in "LR" if c in chans], reads)}))
        if rec.overloaded:
            stopped = f"the input overloaded on its +{qa.input_range} dBV range at step {len(steps)}"
            break
        worst, ends = over_stop(reads, lv, i == 0)
        if worst is None:
            # a dash: what this step read isn't known, so a reading after it is neither falling from it nor the first
            worst_hist.clear()
        elif stop is not None:
            worst_hist.append((float(lv), float(worst)))
            if ends:
                pct = f"{100 * 10 ** (worst / 20):.2g} %"
                read = (f"NPR fell to {-worst:.1f} dB (IMD {worst:.1f} dB, {pct})" if std == "NPR" else
                        f"{'TD+N' if std == 'Multitone' else 'IMD'} reached {worst:.1f} dB ({pct})")
                stopped = f"{read}, above the {stop:.1f} dB stop, at step {len(steps)}"
                break
    refined = 0
    if g["mode"] == "Sweep" and len(steps) > 1 and not cancelled and not held_stop and not any(st["overloaded"] for st in steps):
        # The level where IMD reaches 1 % was read on a chord across the step either side (CCIF on the default 2 dB step
        # 7.5 % low in watts at the knee): it is refined by halving between the two steps that bracket it, to
        # E.TVL_REFINE_DB, as the level sweep's THD+N marks are. Each extra step plays between two levels already played,
        # and is played and proved as a step is. Between two levels is not under every limit the sweep was held to: a
        # gain that rose past the sweep's prediction can have put the upper step past the load's rating or the inputs'
        # limit (the sweep stopped after it). So no extra step plays under a step that passed either, and each is held
        # to the sweep's own stops, its output read from the steps either side (the higher of the two: a gain rising or
        # falling with level puts the step between under one of them).
        thr = 20 * math.log10(0.01)
        for c in chans:
            for _ in range(E.TVL_REFINE_MAX):
                b = _bracket_1pct(seen, c, thr)
                if isinstance(b, str) or seen[b[1]]["dbv"] - seen[b[0]]["dbv"] <= E.TVL_REFINE_DB + 1e-9:
                    break
                if ctx.should_stop():
                    # (N9) one cause, the cancel: its words start so wherever it is graded again (an earlier stop of the
                    # sweep said beside it, never in its place)
                    cancelled, stopped = True, _refine_cancelled(stopped)
                    break
                lo_lv, hi_lv = seen[b[0]]["dbv"], seen[b[1]]["dbv"]
                mid = round(0.5 * (lo_lv + hi_lv), 4)
                ctx.progress(len(steps), len(steps) + 1, f"Refining 1 % IMD: {mid:+.2f} dBV")
                lo_st, hi_st = seen[b[0]], seen[b[1]]
                if hi_st["top"] > in_lim + 1e-9 or part is not None and hi_st["topRms"] > part + 1e-9:
                    break                          # the step above passed a limit: nothing more plays near it
                peak = max(hi_st["top"] - (hi_lv - mid), lo_st["top"] + (mid - lo_lv))
                peak_rms = max(hi_st["topRms"] - (hi_lv - mid), lo_st["topRms"] + (mid - lo_lv))
                if peak > in_lim + 1e-9 or part is not None and peak_rms > part + 1e-9:
                    break                          # the step between would pass one: the bracket as the sweep gave it
                tops = [r["level"] for k, r in seen[b[1]].items() if k in ("L", "R") and r and r.get("level") is not None]
                ahead = (max(tops) - (hi_lv - mid)) if tops else mid + gain
                want = E.auto_range(qa, ahead) if g["range"] == "Auto" else int(g["range"])
                if want != rng:
                    E._set_range(ctx, want)
                    rng = want
                pre = 0
                if pplan is not None or dim_db is not None:
                    own = E.unit_settle_s(qa)
                    pre_s = max(PERIODIC_SETTLE_S, min(PERIODIC_SETTLE_CAP_S, own)) if own is not None else PERIODIC_SETTLE_S
                    pre = int(math.ceil(pre_s * fs / n)) * n if pplan is not None else 0
                    x = np.resize(unit * math.sqrt(2) * 10 ** (mid / 20), len(t) + pre)
                else:
                    x = wave(mid, f1, f2, t)
                try:
                    rec = take(x, pre, mid, f1, f2)
                except _idle.Held as h:
                    # held for an input that doesn't play: the bracket as the sweep gave it, the hold what the run
                    # says, and nothing more acquired
                    stopped, held_stop = _idle.stop_words("a refining step", h.c, h.v), True
                    break
                if rec is None:
                    cancelled, stopped = True, _refine_cancelled(stopped)
                    break
                if rec.overloaded:
                    replaced(rec)
                    break                          # not kept: the bracket stays as the sweep's own steps give it
                if prove is not None:
                    why, proofs = pair_proof(rec, mid, f1, f2)
                    if why is not None:
                        replaced(rec)
                        break                      # the pair didn't hold: not kept, the bracket as it was
                if pre:
                    pre_rolls.append(round(pre / fs, 2))
                reads = reads_of(rec, mid, f1, f2)
                blocks_l.append(rec.left.astype(np.float32))
                blocks_r.append(rec.right.astype(np.float32))
                steps.append({"dbv": mid, "target": round(mid + gain, 4) if drive else None, "input_range": qa.input_range, "overloaded": False})
                seen.append({"dbv": mid, "overloaded": False, **dict(zip([ch for ch in "LR" if ch in chans], reads))})
                got = [r["level"] for r in reads if r["level"] is not None]
                rms_top = E.recorded_top_dbv([bl for ch, bl in (("L", rec.left), ("R", rec.right)) if ch in chans], fs)
                top = max(got + ([rms_top] if rms_top is not None else [])) if got else peak
                seen[-1].update(top=top, topRms=rms_top if rms_top is not None and got else top + rms_db)
                ctx.point(dict({"trace": "", "x": E.num(mid, 4), "unit": "dBV"},
                               **{ch: {"imd": E.num(r["imd"], 2), "level": E.num(r["level"], 3)} for ch, r in zip([ch for ch in "LR" if ch in chans], reads)}))
                refined += 1
            if cancelled or held_stop:
                break
        if refined:
            # the table and the graph by level, the extra steps among the sweep's own; "at step 9" renumbered to match
            import re
            stopper = steps[len(steps) - refined - 1] if stopped and re.search(r"\bat step \d+\b", stopped) else None
            order = sorted(range(len(steps)), key=lambda i: steps[i]["dbv"])
            steps = [steps[i] for i in order]
            blocks_l = [blocks_l[i] for i in order]
            blocks_r = [blocks_r[i] for i in order]
            if stopper is not None:
                stopped = re.sub(r"\bat step \d+\b", f"at step {next(i for i, st in enumerate(steps) if st is stopper) + 1}", stopped)
    if held_stop and steps and drive is not None:
        # cut short for an input that doesn't play: what it reached, not what it planned, and no ceiling note
        drive["generatorDbv"], note = max(st["dbv"] for st in steps), None
    if held_stop and not steps:
        raise E.MeasureError(stopped[:1].upper() + stopped[1:] + ".")
    if not steps and missing:
        raise E.MeasureError(f"Every step was left out: none held the pair of tones asked for, even taken again (the first: {missing[0]['why']}).")
    if not steps:
        raise E.MeasureError(stopped or "nothing measured")
    raw = E.Raw("imd", fs, {"L": np.stack(blocks_l), "R": np.stack(blocks_r)},
                {"std": std, "f1": f1, "f2": f2, "ratio": ratio, "kind": how["kind"], "mode": g["mode"], "steps": steps, "channels": chans,
                 "plan": pplan, "unitRms": [float(v) for v in unit_rms] if pplan else None, "crestDb": crest, "dimPeakDb": dim_db,
                 "preRollS": max(pre_rolls) if pre_rolls else None,
                 "drive": drive, "load_ohms": E.load_ohms(s), "stopped": stopped, "note": note,
                 "out_wiring": w["out"], "in_wiring": w["in"], "cancelled": cancelled, "retaken": retaken, "missing": missing,
                 "refined": refined, **({"heldShort": True} if held_stop else {}),
                 **({"tones3": {"hz": [float(f) for f in three[0]], "rel": [float(r) for r in three[1]]}} if three else {})})
    if std == "Multitone" and g["mode"] == "Single" and g.get("mtExtra", "On") == "On" and not cancelled and not stopped:
        # crosstalk at every tone, from the multitone on one output alone, each way; and the noise with nothing playing
        x = np.resize(unit * math.sqrt(2) * 10 ** (levels[-1] / 20), len(t))
        if chans == "LR":
            for k, drv in enumerate("LR"):
                ctx.check()
                ctx.progress(k, 3, f"Multitone on {drv} alone: crosstalk")
                with acquiring(f"multitone, {'left' if drv == 'L' else 'right'} output alone"):
                    rec = qa.record_waveform(n, left=x if drv == "L" else None, right=x if drv == "R" else None)
                raw.arrays["x" + drv + "L"], raw.arrays["x" + drv + "R"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
        ctx.check()
        ctx.progress(2, 3, "The noise, with nothing playing")
        rec = qa.record(n)
        raw.arrays["qL"], raw.arrays["qR"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
    if across:
        raw.meta["f1"], raw.meta["f2"] = tones(std, fs, n, dict(g, _mains=float(s["noise"]["mains"])))[:2]     # the pair as set; each step carries its own
    return (E.add_floor(ctx, raw, n) if g["mode"] != "Single" and g.get("floor", "On") == "On" and not cancelled
            and not held_stop else raw)


def one_product_checks(std: str, f1: float, f2: float, fs: int, n: int, how: dict) -> List[dict]:
    """Warnings for the orders read from fewer products than they have: a product on a tone, on a tone's harmonic or
    on another product is left out (product_clashes), and its order is the sum of the rest (one of an equal pair
    gone: 6.02 dB low added as voltages, 3.01 as powers), or not read at all. So is one left out for lying under
    CLEAR_BINS bins from 0 Hz or above 0.45 fs: dropped with no word, an order read from the rest said nothing."""
    lost = product_clashes(std, f1, f2, fs, n, how["kind"], how["max_order"])
    edge, top = (CLEAR_BINS - 0.5) * fs / n, 0.45 * fs
    band = [{"name": nm, "hz": f, "order": o, "formula": _coeff_words(*c)}
            for nm, f, o, c, why in _screened(std, f1, f2, fs, how["kind"], how["max_order"], True, n) if why == "band"]
    if not lost and not band:
        return []
    read = products(std, f1, f2, fs, how["kind"], how["max_order"], n=n)
    volts = how.get("sum", "volts") != "power" and how["kind"] != "DIM"
    out = []
    for o in sorted({c["order"] for c in lost + band}):
        mine = [c for c in lost if c["order"] == o]
        out_of = [c for c in band if c["order"] == o]
        kept = [p for p in read if p[2] == o]
        ons = list(dict.fromkeys(c["on"] if c["on"].startswith("the ") else _product_words(c["on"]) for c in mine))

        def at(cs):
            return (f"{'its product' if len(cs) == 1 else 'its products'} at "
                    + _and([f"{W.hz(c['hz'])} ({c['formula']})" for c in cs]) + f" {'lies' if len(cs) == 1 else 'lie'} ")
        parts = [at(mine) + "on " + _and(ons)] if mine else []
        under = [c for c in out_of if c["hz"] < edge]
        over = [c for c in out_of if c["hz"] >= edge]
        parts += [at(under) + f"under {W.hz(edge)}, too near 0 Hz to be read"] if under else []
        parts += [at(over) + f"above {W.hz(top)}, the top of the band read"] if over else []
        gone = _and(parts)
        mine = mine + out_of
        one = len(mine) == 1
        if kept:
            whole = len(kept) + len(mine)
            low = (20 if volts else 10) * math.log10(whole / len(kept))
            fr = (f"one product alone ({W.hz(kept[0][1])})" if len(kept) == 1 else
                  f"{len(kept)} of its {whole} products")
            out.append({"level": "warn", "text": f"d{o} is read from {fr}: {gone}, so d{o} leaves {'it' if one else 'them'} out and "
                                                 f"reads low ({low:.1f} dB low where the products are equal)."})
        else:
            out.append({"level": "warn", "text": f"d{o} isn't read for this pair: {gone}" + (
                f", and can't be read apart from {'it' if len(ons) == 1 else 'them'}." if ons else ".")})
    return out



def _bracket_1pct(steps: List[dict], c: str, thr: float = -40.0):
    """Where IMD on channel c first rises through thr (dB) in a sweep's steps (each {dbv, overloaded, c: a block's read}):
    (lo, hi) indices into steps, the last step under thr and the first over it that follows; or "never" (no step over
    after one under) or "over" (no step under: over from the first step). A step read below the noise is under where
    its bound (else its floor) is; one whose bound is over thr, or with no level, or whose input overloaded, is neither:
    the crossing may lie anywhere across it."""
    order = sorted(range(len(steps)), key=lambda i: steps[i]["dbv"])
    lo, under_seen = None, False
    for i in order:
        st, r = steps[i], steps[i].get(c)
        if r is None or r.get("level") is None or st.get("overloaded"):
            continue
        if r.get("imd") is not None:
            if r["imd"] > thr:
                if lo is not None:
                    return lo, i
                continue
            lo, under_seen = i, True
        else:
            b = r.get("bound") if r.get("bound") is not None else r.get("floor")
            if b is not None and b <= thr:
                lo, under_seen = i, True
    return "never" if under_seen else "over"


REFINE_CANCELLED = "cancelled while refining where IMD reaches 1 %"     # (a sweep cut short there: no verdict anywhere)


def _refine_cancelled(stopped: Optional[str]) -> str:
    """(N9) A sweep's `stopped` once a cancel came while the 1 % point was refined: the cancel's words first, an earlier
    stop of the sweep said after them; said once, whichever channel was refining."""
    if isinstance(stopped, str) and stopped.startswith(REFINE_CANCELLED):
        return stopped
    return REFINE_CANCELLED + (f" (the sweep had stopped: {stopped})" if stopped else "")


def _crossing_1pct(steps: List[dict], c: str, thr: float = -40.0, load: float = 0.0) -> Tuple[Optional[dict], Optional[str]]:
    """The output level where IMD first rises through thr: ({dbv, volts, watts, between}, None), or (None, "never" or
    "over"). Read log-linear between the two steps either side when both have a figure and nothing lies between them;
    else the two steps' levels, `between` ([{dbv, volts, watts}, ...], the point null): never a line drawn across a step
    that read below the noise, nor from a noise-made figure far below."""
    b = _bracket_1pct(steps, c, thr)
    # (a Multitone step whose TD+N isn't given, imdNotGiven, may lie either side of thr: where one lies under the step the
    # rise was found at, or the sweep has no rise at all, the level isn't read: "notGiven". A sweep whose quiet steps
    # weren't given said 'over 1 % from the first step')
    if any((st.get(c) or {}).get("imdNotGiven") and (isinstance(b, str) or st["dbv"] < steps[b[1]]["dbv"]) for st in steps):
        return None, "notGiven"
    if isinstance(b, str):
        return None, b
    a, z = steps[b[0]][c], steps[b[1]][c]
    xa, xb = a["level"], z["level"]
    if xb < xa - E.COLLAPSE_DB:                  # the output fell away: a muted output's IMD is no distortion
        return None, "never"
    gap = [st for st in steps if steps[b[0]]["dbv"] < st["dbv"] < steps[b[1]]["dbv"]]
    if a["imd"] is not None and not gap:
        x = xa + (thr - a["imd"]) * (xb - xa) / (z["imd"] - a["imd"])
        v, wt = E.output_power(x, load)
        return {"dbv": E.num(x, 3), "volts": v, "watts": wt, "between": None}, None
    ends = []
    for x in (xa, xb):
        v, wt = E.output_power(x, load)
        ends.append({"dbv": E.num(x, 3), "volts": v, "watts": wt})
    return {"dbv": None, "volts": None, "watts": None, "between": ends}, None


def _npr_clear_size(fs: int, n: int, fc: float, mains: float) -> str:
    """Words naming the smallest FFT size, from `n` up, that leaves at least half the notch at `fc`, and NPR_MIN_CLEAR
    bins, clear of the bins within NPR_MAINS_BINS of a mains multiple."""
    for size in (32768, 65536, 131072, 262144):
        if size <= n:
            continue
        hz = fs / size
        a, b = int(math.ceil(fc * 2 ** (-NPR_WIDTH / 2) / hz)), int(math.floor(fc * 2 ** (NPR_WIDTH / 2) / hz))
        clear = sum(1 for k in range(a, b + 1) if not (abs(k * hz - round(k * hz / mains) * mains) <= NPR_MAINS_BINS * hz and round(k * hz / mains) >= 1))
        if b >= a and clear * 2 >= b - a + 1 and clear >= NPR_MIN_CLEAR:
            return f"; {size} points or more leave bins clear"
    return "; a lower rate leaves bins clear"


def analyse(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    std, f1, f2 = meta["std"], meta["f1"], meta["f2"]
    how = spec(std, s["imd"], meta.get("kind"), f1)      # the kind as measured; the order and reference as set now
    how["mains"] = float((s.get("noise") or {}).get("mains") or 0.0)      # NPR: the mains' multiples are left out of a notch
    how["hum_in"] = hum_in_tdn(s["imd"])                                    # Multitone: the hum counted in TD+N and the noise
    t3 = meta.get("tones3") if std == THREE else None                       # Three-tone: the tones as played, their levels
    if t3:
        how["tones3"] = (list(t3["hz"]), list(t3["rel"]))
    if meta.get("dimPeakDb") is not None:
        how["peak_db"] = float(meta["dimPeakDb"])
    played = meta.get("channels") or "LR"
    # the products' gate holds across the whole measurement: every channel and step read (a step re-read counts the sweep)
    how["family"] = max(1, len(meta["steps"]) * len([c for c in "LR" if c in played]))
    how["channels"] = max(1, len([c for c in "LR" if c in played]))     # Multitone: its gates hold across the channels read
    load = float(meta.get("load_ohms") or 0.0)
    franges = [int(r) for r in meta.get("floor_ranges") or []]
    off: Dict[tuple, float] = {}                         # the generator off, where a step's products fall: volts squared

    def floor_of(rng, c, a, b):
        if rng not in franges:
            return None
        key = (rng, c, a, b)
        if key not in off:
            off[key] = floor_power(raw.arrays["f" + c][franges.index(rng)].astype(float), fs, std, a, b, meta.get("plan"), how["kind"], how["max_order"],
                                   how["mains"], how["hum_in"], tones3=t3["hz"] if t3 else None)
        return off[key]
    steps = []
    f1_set, f2_set = f1, f2
    for i, st in enumerate(meta["steps"]):
        f1, f2 = st.get("f1", f1_set), st.get("f2", f2_set)
        row = {"dbv": st["dbv"], "target": st.get("target"), "inputRange": st["input_range"], "overloaded": st["overloaded"]}
        if "f" in st:
            row.update(f=E.num(st["f"], 4), f1=E.num(f1, 4), f2=E.num(f2, 4))
        for c in "LR":
            if c not in played:
                row[c] = None
                continue
            pp = meta.get("plan")
            r = read_block(raw.arrays[c][i].astype(float), fs, std, f1, f2, pp,
                           np.asarray(meta["unitRms"]) * math.sqrt(2) * 10 ** (st["dbv"] / 20) if pp else None, meta.get("crestDb"), how)
            r["volts"], r["watts"] = E.output_power(r["level"], load)
            ref = r["rms"] if pp else r.get("refDb") if t3 else r["tone1"] if how["kind"] == "Difference" else r["tone2"]
            if not pp and how["kind"] == "Difference" and r["tone1"] is not None and r["tone2"] is not None:
                # the floor line against the same reference as the reading (it sat 3 dB high under 'Both, RMS': referred
                # to one tone while the IMD was referred to both)
                if how["ref"] == "both":
                    ref = 20 * math.log10(10 ** (r["tone1"] / 20) + 10 ** (r["tone2"] / 20))
                elif how["ref"] == "rms":
                    ref = 10 * math.log10(10 ** (r["tone1"] / 10) + 10 ** (r["tone2"] / 10))
            po = floor_of(int(st["input_range"]), c, f1, f2)
            if r.get("noSignal"):
                r["floorOff"] = None                      # nothing played on this input to hold the floor against
            elif franges and std == "NPR" and r.get("notches"):
                # each notch's generator-off power against the density played beside it, the worst: the line used the
                # band's mean density, 1.3 dB off for a white floor and 10.8 where the floor sat in the 250 Hz notch
                offs = npr_floor_db(raw.arrays["f" + c][franges.index(int(st["input_range"]))].astype(float), fs, meta.get("plan"), r["notches"])
                r["floorOff"] = E.num(offs, 2) if offs is not None else None
            elif franges:
                r["floorOff"] = E.num(M.db_power(po) - ref, 2) if po and ref is not None else None
            row[c] = r
        steps.append(row)
    chans: Dict[str, Optional[dict]] = {}

    def step_top(x):
        """The most a step's IMD can be: imdMax where products were left under the noise, the figure where none were,
        the bound (else the floor) where nothing was seen."""
        if x.get("imdMax") is not None:
            return x["imdMax"]
        if x.get("imd") is not None:
            return x["imd"]
        return x.get("bound") if x.get("bound") is not None else x.get("floor")
    for c in "LR":
        every = [st for st in steps if st[c] is not None]
        if not every:
            chans[c] = None
            continue
        last = every[-1][c]
        # the steps with none of the signal on this input (noSignal) are no reading of the device: left out of the worst,
        # the best and the 1 % point
        blank = sum(1 for st in every if st[c].get("noSignal"))
        every = [st for st in every if not st[c].get("noSignal")]
        rows = [st for st in every if st[c]["imd"] is not None and st[c]["level"] is not None]
        extra = {k: last[k] for k in ("even", "odd", "noise", "noiseDbv", "td", "tones", "segments", "gain1k", "flatMin", "flatMax", "npr", "nprAtLeast", "humOtherMains", "notches", "rms", "orders", "orderBounds", "hum", "humLeft",
                                      "imdHum", "imdNoHum", "humOnTone", "imdNotGiven", "bands",
                                      "totals", "beat", "tone3", "refDb") if k in last}
        chans[c] = {**extra, "amfm": last.get("amfm"), "imd": last["imd"], "floor": last["floor"], "bound": last.get("bound"), "d2": last["d2"], "d3": last["d3"], "tone1": last["tone1"],
                    "summing": last.get("summing"), "seenDb": last.get("seenDb"), "productsRead": last.get("productsRead"),
                    "imdMax": last.get("imdMax"), "productsSeen": last.get("productsSeen"),
                    "tone2": last["tone2"], "level": last["level"], "volts": last["volts"], "watts": last["watts"],
                    "products": last["products"], "worst": max((st[c]["imd"] for st in rows), default=None),
                    "best": min((st[c]["imd"] for st in rows), default=None), "levelAt1pct": None,
                    "noSignal": bool(last.get("noSignal")), "noSignalSteps": blank}
        # the steps read below the noise: each is under its own bound, so all of them under the largest (not the last
        # step's, which is the loudest's and the lowest: a sweep from -50 dBV stated '< 0.0005 % at worst' where its
        # quietest step's bound was 0.05 %); null when none, or when one of them has no bound
        # (N7) a step measured that gave nothing to know its IMD by: no figure (or one without its level, which the worst
        # leaves out) and no bound or floor either. The worst and the best are then not known, only the steps read's
        lost = sum(1 for st in every if not st[c].get("imdNotGiven")
                   and ((st[c]["imd"] is None and step_top(st[c]) is None) or (st[c]["imd"] is not None and st[c]["level"] is None)))
        if lost:
            chans[c]["missingSteps"] = lost
        under = [st[c].get("bound") if st[c].get("bound") is not None else st[c].get("floor") for st in every if st[c]["imd"] is None]
        chans[c]["unseenBound"] = max(under) if under and all(b is not None for b in under) else None
        # each step lies under its top: the most its products can add (imdMax: those under the noise at their gates), or
        # its bound when nothing was seen. The worst is under the largest top (it generalises unseenBound); the best is a
        # figure only where every step read one that is no range, else it is under the smallest top: taken as the least
        # seen figure, a quiet step's partial sum or a noise-made product was named the best beside louder steps read
        # below the noise
        tops = [step_top(st[c]) for st in every]
        chans[c]["worstMax"] = max(tops) if tops and all(t is not None for t in tops) else None
        # NPR: a step whose worst notch a hum line fills is a bound, its IMD (-NPR) at most its figure: the worst is then
        # at most the largest such figure, and at least the largest figure read (worstSeen, null with none); a sweep's
        # worst of '-59.0 dB' made of such bounds failed an 80 dB limit though the device may well pass it
        bounds = [st[c]["imd"] for st in rows if st[c].get("imdAtMost")]
        seen = [st[c]["imd"] for st in rows if not st[c].get("imdAtMost")]
        chans[c]["worstAtMost"] = bool(bounds and (not seen or max(bounds) > max(seen)))
        chans[c]["worstSeen"] = max(seen) if seen else None
        if not all(st[c]["imd"] is not None and not is_range(st[c]) for st in every):
            chans[c]["best"] = None
            chans[c]["bestUnder"] = min((t for t in tops if t is not None), default=None)
        else:
            chans[c]["bestUnder"] = None
        chans[c]["bestAtMost"] = False
        if bounds and chans[c]["best"] is not None:
            # (and the best: a step that is such a bound may lie under any figure read, so the best is at most the least
            # of them all, bound or figure: bestAtMost)
            chans[c]["best"], chans[c]["bestUnder"], chans[c]["bestAtMost"] = None, min(min(bounds), chans[c]["best"]), True
        # Multitone: steps whose TD+N isn't given (imdNotGiven): not below the noise, not known at all. The worst is then
        # at least the worst given (worstSeen: a limit it is over already fails), and neither it nor the best is given:
        # the steps left out are the quiet ones, where the hum is largest against the tones, and a sweep's worst taken
        # from the others alone passed a limit they would fail
        missing = [st for st in every if st[c].get("imdNotGiven")]
        chans[c]["notGivenSteps"] = len(missing)
        if missing:
            given = [st[c]["imd"] for st in rows]
            chans[c].update(worst=None, best=None, bestUnder=None, bestAtMost=False, worstAtMost=False, worstMax=None, unseenBound=None,
                            worstSeen=max(given) if given else None, notGivenWhy=missing[0][c]["imdNotGiven"],
                            notGivenAt=[st["dbv"] for st in missing])
        if meta["mode"] == "Frequency" and rows and not missing:
            wst = max(rows, key=lambda st: st[c]["imd"])
            chans[c]["worstAt"] = wst.get("f")
        if len(every) > 1 and meta["mode"] != "Frequency":
            # every step, those read below the noise among them (under 1 % where their bound is): a sweep from below the
            # noise to 10 % one step later read 'not reached', and a noise-made figure far below drew the line from it
            x, why = _crossing_1pct(every, c, 20 * math.log10(0.01), load)
            chans[c]["levelAt1pct"] = dict(x, refined=int(meta.get("refined") or 0)) if x else None
            chans[c]["levelAt1pctWhy"] = why
    f1, f2 = f1_set, f2_set
    # (a sweep the check of an input that doesn't play cut to one step is still a sweep: 0.42.0)
    single = meta["mode"] == "Single" or (len(steps) == 1 and not meta.get("heldShort"))
    graph = {}
    if single and steps:
        sps = {c: M.spectrum(raw.arrays[c][0].astype(float), fs, "rect" if std in PERIODIC else WINDOW) for c in "LR"}
        graph["spectrum"] = E.spectrum_graph(sps, fs, s.get("_zoom"))
    on = [c for c in played if chans.get(c)]
    def pct(v, bound=None, why=None):
        """The figure as a percentage; nothing seen: under the bound the tile and the readings give (else the floor);
        not given (`why`, an imdNotGiven code): says so, never 'below the noise'."""
        if why:
            return "not given (" + not_given_words(why) + ")"
        if v is None:
            return "below the noise" + (f" (< {W.pct_of_db(bound)})" if bound is not None else "")
        return W.pct_of_db(v)

    def single_of(ch):
        """A single reading in words: a range where products under the noise can add RANGE_DB or more."""
        if ch.get("noSignal"):
            return "—"
        if is_range(ch):
            return W.pct_of_db(ch["imd"]).replace(" %", "") + " to " + W.pct_of_db(ch["imdMax"])
        return pct(ch["imd"], ch["bound"] if ch.get("bound") is not None else ch["floor"], ch.get("imdNotGiven"))

    def worst_of(ch):
        """A sweep's worst, in words: under the largest bound of its steps below the noise when none was seen; with one
        seen, the most the steps can be beside it (worstMax: a step below the noise, or the products under the noise in
        a step read) where that stands RANGE_DB or more over the worst read."""
        v, ub = ch["worst"], ch.get("worstMax") if ch.get("worstMax") is not None else ch.get("unseenBound")
        if ch.get("noSignalSteps") and v is None and ub is None and not ch.get("notGivenSteps"):
            return "—"                                    # no step with the signal on this input
        if ch.get("notGivenSteps"):
            # (TD+N not given at some steps: the worst isn't known, only at least the worst given)
            return (f"not given ({not_given_words(ch.get('notGivenWhy'))} at {ch['notGivenSteps']} step{'s' if ch['notGivenSteps'] > 1 else ''}"
                    + (f"; at least {W.pct_of_db(ch['worstSeen'])}" if ch.get("worstSeen") is not None else "") + ")")
        if v is not None and ch.get("worstAtMost"):
            return "< " + W.pct_of_db(v)                  # NPR: a hum line fills the worst step's notch
        if v is None:
            return pct(None, ub)
        return pct(v) + (f" (< {W.pct_of_db(ub)} with what is under the noise)" if ub is not None and ub - v >= RANGE_DB else "")
    if std == "NPR" and single:
        # a hum line filling the worst notch: its NPR is at least the figure; to the decimals its bins allow
        summary = "NPR " + " / ".join(("> " if chans[c].get("nprAtLeast") else "") + f"{chans[c]['npr']:.{npr_worst_decimals(chans[c])}f}" if chans[c].get("npr") is not None else "—" for c in on) + " dB, worst notch"
    else:
        summary = (f"{std} {'TD+N' if std == 'Multitone' else 'IMD'} " + " / ".join(
            (single_of(chans[c]) if single else worst_of(chans[c])) for c in on)
                   + ("" if single else " at worst"))
    off_mains = None
    if std == "SMPTE" and (s.get("imd") or {}).get("lowTone") == "Off the mains":
        # the low tone and the mains it was chosen to miss: a Mains setting the bench contradicts shows here (49.8 Hz,
        # chosen for 60 Hz mains, plays onto 50 Hz mains), even where that family hides under the low tone's harmonics
        off_mains = 60 if abs(float(f1_set) - 50.0) < 2.0 else 50
        summary += f" (low tone {float(f1_set):.1f} Hz, off the {off_mains} Hz mains set under Hum)"
    checks = [{"level": "warn", "text": t} for t in (meta.get("note"), meta.get("stopped")) if t]
    unit = "dBV" if meta["mode"] == "Sweep" else "Hz"          # a swept pair's points: by level, or by frequency
    summary += E.proof_note(meta, unit)
    checks += E.proof_checks(meta, unit, "imd")
    if std == "Multitone" and meta.get("plan") and raw.arrays["L"].shape[-1] > 0:
        bin_hz = fs / raw.arrays["L"].shape[-1]
        dens = int(meta["plan"].get("density") or 3)
        cnt = meta["plan"].get("count")                 # a typed number of tones (imd.mtCount), not a density
        # a tone the coarse bins put off its own target (a plan from before pushedTo was kept: by the bin width, as then)
        coarse = meta["plan"]["pushedTo"] > 0 if "pushedTo" in meta["plan"] else bin_hz > MAX_TONE_BIN_HZ
        if coarse:
            # the FFT size that keeps the spacing at this rate (the smallest offered), or none of them
            fit = next((m for m in SCHEMA["imd"]["fft"].choices if not periodic_plan("Multitone", fs, int(m), dens, cnt)["pushedTo"]), None)
            if cnt:
                how_fine = (f"{fit // 1024}k at {W.hz(fs)}." if fit else
                            f"no FFT size offered does at {W.hz(fs)}: a lower rate does, or fewer tones.")
            elif dens == 3:
                how_fine = "1.5 Hz bins or finer, as 32k at 48 kHz gives."
            elif fit:
                how_fine = f"{fit // 1024}k at {W.hz(fs)}."
            else:
                how_fine = f"no FFT size offered does at {W.hz(fs)}: a lower rate does, or fewer tones to an octave."
            ks = meta["plan"]["bins"]
            pushed = meta["plan"].get("pushedTo") or 0
            upto = f" up to {W.hz(pushed * bin_hz)}" if (dens != 3 or cnt) and pushed else ""
            apart = "logarithmically spaced" if cnt else f"{MT_OCTAVE_WORDS[dens]} of an octave apart"
            checks.append({"level": "warn", "text": f"The bins are {bin_hz:.{1 if bin_hz >= 1 else 2}f} Hz wide at this FFT size and rate, and the tones must sit on bins twice an odd number "
                                                    f"({4 * bin_hz:.1f} Hz apart at the least, the lowest on the sixth bin): the lowest tones then fall in equal steps{upto} rather than {apart}, "
                                                    f"the band starts at {ks[0] * bin_hz:.1f} Hz rather than 20 Hz, some targets share a bin, "
                                                    "and the response and the products read coarsely there. A larger FFT "
                                                    "(or a lower rate) spaces them: " + how_fine})
    mains = float((s.get("noise") or {}).get("mains") or 0.0)
    if std == "Multitone":
        said: Dict[str, List[str]] = {}
        for c in on:
            # (TD+N with the hum not given where a line left lies on or beside a tone's bin: the gaps don't hold it)
            gaps_words = (" TD+N with the hum isn't given either: the line lies on or beside a tone's bin, so the gaps don't hold it."
                          if chans[c].get("humOnTone") else None)
            for ln in chans[c].get("humLeft") or []:
                where = (f"the stretches from {W.hz(ln['lo'])} to {W.hz(ln['hi'])} are" if ln["lo"] is not None else "the gaps it reaches are")
                said.setdefault(f"a hum line near {W.hz(ln['hz'])} couldn't be taken out (the mains further from {mains:g} Hz than the fit "
                                f"searches): {where} left out of TD and the even and odd orders; its skirt reaches further, so the noise "
                                "with the tones playing and TD+N with the hum left out aren't given"
                                + ((", TD+N is read from the gaps as they are, the hum in them," if how["hum_in"] and not gaps_words else "")
                                   + " and the hum isn't given." + (gaps_words or "")), []).append(c)
            h = chans[c].get("hum") or {}
            if h.get("unread"):
                said.setdefault("a hum line lies almost on a bin of its own, one where products land, so the odd bins its fit reads "
                                "hardly see it: the hum's level isn't known, so it isn't given"
                                + ((", nor the noise with the tones playing, which counts it;" if how["hum_in"] else ";")
                                   + (gaps_words if gaps_words and not chans[c].get("humLeft") else
                                      " TD+N is read from the gaps as they are, the hum in them." if how["hum_in"] else
                                      " TD+N with the hum is read from the gaps as they are.")), []).append(c)
            if not single and chans[c].get("notGivenSteps"):
                at = chans[c].get("notGivenAt") or []
                said.setdefault(f"TD+N isn't given at {W.fixed(at[0], 1) + ' dBV' if len(at) == 1 else str(len(at)) + ' steps, from ' + W.fixed(min(at), 1) + ' to ' + W.fixed(max(at), 1) + ' dBV'} "
                                f"({not_given_words(chans[c].get('notGivenWhy'))}): the worst and the best aren't given, nor where TD+N "
                                "reaches 1 % if such a step lies under it, and a limit is graded only where a step given is already over it.",
                                []).append(c)
        checks += [{"level": "warn", "text": " and ".join(cs) + ": " + t} for t, cs in said.items()]
    if std == "NPR" and meta.get("plan") and raw.arrays["L"].shape[-1] > 0:
        said = {}
        n_fft = raw.arrays["L"].shape[-1]
        for c in on:
            for nt in chans[c].get("notches") or []:
                if nt.get("nprAtLeast") and nt.get("npr") is not None:
                    # (a line standing on its own, not where the hum's fits look, is called a line: it may not be hum)
                    t = (f"the {W.hz(nt['hz'])} notch holds a {'' if nt.get('lineAlone') else 'hum '}line"
                         + (f" near {W.hz(nt['humHz'])}" if nt.get("humHz") is not None else "")
                         + f": its NPR is at least {nt['npr']:.1f} dB; " + ("that line" if nt.get("lineAlone") else "the hum") + ", not distortion, fills it.")
                elif nt.get("humUnknown") and not nt.get("humOther"):
                    near = nt.get("nearBins")
                    t = (f"at {W.hz(fs)} on {n_fft} points the {W.hz(nt['hz'])} notch is {nt['bins']} bins, "
                         + ("every one" if near is None or near >= nt["bins"] else f"all but {nt['bins'] - near}") + f" within {NPR_MAINS_BINS} of a "
                         f"{mains:g} Hz multiple: hum there can't be told from distortion" + _npr_clear_size(fs, n_fft, float(nt["hz"]), mains) + ".")
                else:
                    continue
                said.setdefault(t, []).append(c)
            other = chans[c].get("humOtherMains")
            if other:
                # Mains set to one nominal where the notches hold the other's family (the model: louder_checks)
                said.setdefault(f"the notches hold hum on {other:g} Hz mains, not the {mains:g} Hz the Mains setting gives, and "
                                f"it isn't taken out: the notches it fills are given as bounds. If the mains here is {other:g} Hz, "
                                "set it under Noise & hum.", []).append(c)
        checks += [{"level": "warn", "text": " and ".join(cs) + ": " + t} for t, cs in said.items()]
    n_blk = raw.arrays["L"].shape[-1]
    on_m = low_tone_on_mains(float(f1), fs, n_blk, how["kind"], mains) if std not in PERIODIC and not t3 else None
    if on_m:
        # every pair read by its sidebands (SMPTE, DIN, a Custom pair: the headphone recipe's 50 Hz + 7 kHz on 50 Hz mains)
        where = "the mains frequency" if on_m == 1 else f"the {_nth(on_m)} multiple of the {mains:g} Hz mains"
        cure = ("SMPTE low tone: Off the mains plays 50 Hz instead" if std == "SMPTE" and on_m == 1 and abs(mains - 60.0) < 1.0
                else "a low tone off the mains' multiples avoids it")
        checks.append({"level": "warn", "text": f"The low tone ({float(f1):.1f} Hz) sits on {where}: the device's own supply ripple on the high tone "
                                                f"lands exactly on the sidebands and reads as IMD, and hum adds to the low tone. {cure[0].upper() + cure[1:]}; "
                                                "Level & distortion at the high tone's frequency shows the ripple sidebands by themselves."})
    if mains and std not in PERIODIC and not t3 and n_blk > 0:
        pairs = list(dict.fromkeys((float(st.get("f1", f1_set)), float(st.get("f2", f2_set))) for st in meta["steps"])) or [(float(f1), float(f2))]
        for nm, f, m in products_on_mains(std, pairs, fs, n_blk, how["kind"], how["max_order"], mains):
            what = _product_words(nm)
            whose = f"{std}'s {what}" if std in STANDARDS else f"The pair's {what}"
            reads = nm.split(" ")[0] if nm.startswith("d") else "that product"
            checks.append({"level": "warn", "text": f"{whose} ({f:.1f} Hz) lies on the {_nth(m)} multiple of the {mains:g} Hz mains: "
                                                    f"a hum or buzz line there reads as {reads}."})
    if t3 and mains and n_blk > 0:
        # Three-tone: a product read alone on a mains multiple is read, counted and marked, as CCIF's 1 kHz product is
        hits = [p for p in three_products(list(t3["hz"]), fs, n_blk, how["max_order"], mains) if p["on"] is None and p["mains"]]
        if hits:
            checks.append({"level": "warn", "text": three_mains_words(hits, mains)})
    if mains and n_blk > 0:
        # the Mains setting against the recording (RULINGS 5): the other nominal's family standing where the set one's doesn't
        blocks = []
        for i, st in enumerate(meta["steps"]):
            a, b = float(st.get("f1", f1_set)), float(st.get("f2", f2_set))
            if t3:
                blocks += [(raw.arrays[c][i], three_lines(list(t3["hz"]), how["max_order"])) for c in on]
            elif std not in PERIODIC:
                avoid = [m * a for m in range(1, HARMONICS_AVOIDED + 1)] + [m * b for m in range(1, HARMONICS_AVOIDED + 1)]
                avoid += [p[1] for p in _all_products(std, a, b, how["kind"], how["max_order"])]
                blocks += [(raw.arrays[c][i], avoid) for c in on]
        for key in ("fL", "fR", "qL", "qR"):            # the generator off: a sweep's floor, the blocks after a multitone
            if key in raw.arrays and key[1] in played:
                xs = raw.arrays[key]
                blocks += [(x, []) for x in (xs if xs.ndim > 1 else [xs])]
        found = other_family(blocks, fs, mains)
        if found:
            checks.append({"level": "warn", "text": other_family_text(found, mains, std)})
    if not on_m and mains and std not in PERIODIC and not t3 and n_blk > 0:      # Multitone and NPR have no sidebands
        hit = mains_orders(std, float(f1), float(f2), fs, raw.arrays["L"].shape[-1], how["kind"], how["max_order"], mains)
        if hit:
            ords = ", ".join(str(o) for o, _ in hit[:-1]) + (" and " if len(hit) > 1 else "") + str(hit[-1][0])
            offs = ", ".join(f"{off:.1f}" for _, off in hit)
            checks.append({"level": "warn", "text": f"Order{'s' if len(hit) > 1 else ''} {ords} of the sidebands ({offs} Hz from the high tone) "
                                                    f"{'lie' if len(hit) > 1 else 'lies'} on a multiple of the {mains:g} Hz mains: the device's own supply "
                                                    "ripple or hum on the high tone lands there and reads as IMD. A pass with the high tone alone shows "
                                                    "the ripple sidebands by themselves."})
    if std not in PERIODIC and not t3 and meta["mode"] != "Frequency" and raw.arrays["L"].shape[-1] > 0:
        checks += one_product_checks(std, float(f1), float(f2), fs, raw.arrays["L"].shape[-1], how)
    for c in on:
        # an input with none of the signal played on it: its readings would be noise against noise
        k = chans[c].get("noSignalSteps") or 0
        if k:
            n_c = len([st for st in steps if st[c] is not None])
            at = "" if k >= n_c else f" at {k} of {n_c} steps"
            checks.append({"level": "bad", "text": f"IN {c}: none of the signal played is on this input{at} (is it connected?): "
                                                   f"{'their' if at else 'its'} readings are left out."})
    if any(st["overloaded"] for st in steps):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    lims = s.get("limits") or {}
    if lims.get("on") and lims.get("imd") is not None:
        # the limit between the seen sum and the most the products under the noise can add: the verdict leaves that
        # channel ungraded (engine.imd_judged), and says why here
        for c in on:
            why = E.imd_judged({"mode": "Single" if single else meta["mode"], "channels": chans, "steps": steps}, c, float(lims["imd"]))[1]
            if why and "nothing came back" not in why:    # (no step read: the check above has said so)
                checks.append({"level": "warn", "text": why})
    extras = multitone_extras(raw, meta["plan"], played, mains, how["hum_in"]) if std == "Multitone" and single and meta.get("plan") else {}
    for c in on:
        if "snr" in extras:
            # the SNR of the sine the level tile gives (the output's peak): the SNR plus the output's own crest factor less
            # 3.01 dB, level - rms; the played crest factor where the level can't be had
            snr, lvl, rm = extras["snr"][c], chans[c].get("level"), chans[c].get("rms")
            if chans[c].get("noSignal"):
                snr = None                                # no tones on this input to set over the noise
            sine = E.num(snr + lvl - rm, 2) if snr is not None and lvl is not None and rm is not None else None if snr is None else (extras.get("snrSine") or {}).get(c)
            chans[c].update(snr=snr, noiseOff=extras["noiseOff"][c], humOff=extras["humOff"][c], snrSine=sine)
    if std in PERIODIC and meta.get("plan") and meta["plan"].get("bins") and raw.arrays["L"].shape[-1] > 0:
        # the band as played, not as asked: the lowest tone is on the sixth bin at the least (35.2 Hz at 192 kHz on 32k)
        f1, f2 = (k * fs / raw.arrays["L"].shape[-1] for k in (meta["plan"]["bins"][0], meta["plan"]["bins"][-1]))
    return {"meas": "imd", "fs": fs, "std": std, "f1": E.num(f1, 4), "f2": E.num(f2, 4), "ratio": meta["ratio"], "preRollS": meta.get("preRollS"),
            "crosstalk": extras.get("crosstalk"), "offMains": off_mains,
            "kind": None if std in PERIODIC else how["kind"], "maxOrder": None if std in PERIODIC else how["max_order"],
            **({"f3": E.num(t3["hz"][2], 4), "tones3": {"hz": [E.num(f, 4) for f in t3["hz"]], "relDb": [E.num(20 * math.log10(r), 2) for r in t3["rel"]]},
                "refTone": three_ref_tone(list(t3["rel"])) + 1 if how["ref"] == "one" else None} if t3 else {}),
            "reference": None if std in PERIODIC else three_ref_text(how["ref"], list(t3["rel"])) if t3 else (REF_TEXT[how["ref"]] if how["kind"] == "Difference"
                                                       else "the 15 kHz sine" if how["kind"] == "DIM" else "the upper tone"),
            "summing": None if std in PERIODIC else SUM_TEXT["power" if how["sum"] == "am" and how["kind"] != "Sidebands" else how["sum"]],
            "crestDb": E.num(meta.get("crestDb"), 2), "tonesN": len(meta["plan"]["bins"]) if std == "Multitone" and meta.get("plan") else None,
            "mtDensity": int(meta["plan"].get("density") or 3) if std == "Multitone" and meta.get("plan") and not meta["plan"].get("count") else None,
            # (a typed number of tones: a key of that result alone, no other result gains one)
            **({"mtCount": int(meta["plan"]["count"])} if std == "Multitone" and meta.get("plan") and meta["plan"].get("count") else {}),
            "humInTdn": how["hum_in"] if std == "Multitone" else None,
            "mode": "Single" if single else meta["mode"], "channelsPlayed": played, "drive": meta.get("drive"),
            "loadOhms": load or None, "level": steps[0]["dbv"] if steps else None, "steps": steps, "channels": chans,
            "stopped": meta.get("stopped"), "graph": graph, "summary": summary, "checks": checks,
            "overloaded": any(st["overloaded"] for st in steps),    # an input clipped: its level reads less than the output was
            "retaken": list(meta.get("retaken") or []), "missing": list(meta.get("missing") or [])}
