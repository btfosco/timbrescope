"""Proving the path, on every run [design 6]: the read-back of [design 6.1], the checks by measurement of [design 6.2]
and the sentence of [design 6.4].

The path checks are the program's own [design 6]: no standard asks a DAC's path to be proved this way. What they
borrow is cited where it is used: the word-length toggle is [AES17 6.7.3 b] (read in a narrow band, not the
clause's band-pass filter of [AES17 5.2.9]); the third way's truncation table is [design Appendix B], from
[Dunn AN-5 pp. 124-125, 137]; the predictor over the raw samples is the method of an open-source analyzer the design
studied (Phonalyser, [design 6.2, 18]; no publication); the de-emphasis curve is the 50/15 µs emphasis of the
Compact Disc (IEC 60908), which [AES17 4.4] asks to be stated; the DoP tone's level is 0 dB SA-CD,
whose recommended analogue level equals the CD's full scale [SA-CD Part 2 E.1; design 9.2].

Each check ends in one of four words, `dac.model.WORDS`: "confirmed", "not shown", "cannot tell", "failed". Nothing
here says "passed". Only "failed" stops a measurement; the other three are printed with every result. A check that
found nothing says "not shown" or "cannot tell" and never "confirmed" on no evidence [design T14].

What each check reads:

    readback            the device's own read-back against the conditions of [design 6.1] (dac.sink.base.conditions)
    rate                the rate-check tone (50 Hz under half the rate) and its image: 100 Hz above it where a
                        converter at the signal's rate puts it (samples repeated into a converter at a multiple of the
                        rate put it there too), elsewhere when the path resampled; the 997 Hz reference beside it
    level               the full-scale output of each channel against the maker's figure and that channel's earlier
                        runs (a balance setting moves one channel)
    wordlength_toggle   the toggle of [AES17 6.7.3 b], a bit at a time, read in one bin at the tone (a narrow band,
                        labelled)
    sublsb              the sub-LSB tone at -110 dBFS: clean (no harmonics, at its level), distorted, gone, a square
                        wave, or present over a 16-bit dither
    dither_way          the truncation table of [design Appendix B] read as a decision: which of the five rules a
                        path rounds by
    continuity          the stream's flags, each period against the periods beside it, the block report, a
                        predictor over the raw samples, and the smallest slip the record could have shown wherever
                        in the tone's cycle it lands (one_frame_spike)
    channels            the guided check of [design 12.3]: a quiet tone on the left only, then the right, each on its
                        own input
    dop                 the decoded DSD tone at its expected level (0 or -6 dB offset, [design 9.2]) and its noise and
                        THD+N against the stream's own as sent; a hiss is "not locked"
    deemphasis          a response 0.37 dB down at 1 kHz and 9.49 dB down at 20 kHz (the 50/15 µs curve, worked out
                        from its two time constants) is a player's de-emphasis

Lines are read from a part's grid record [design 8.2] where it holds whole periods: there every line of the signal sits
on a bin of one exact DFT, read without a window [AES17 A.2], which is the least-squares fit at that frequency. The
noise a line is judged against is the mean power of the bins round it (their median over ln 2, the median of an
exponential distribution, so a few other lines don't move it). A line is seen at LINE_SEEN_DB over that noise, but
called gone only where it would stand LINE_GONE_DB over it: in between, and for a level that noise could have moved
(NOISE_K), the answer is "cannot tell", never "failed" [design T14]. These thresholds are the program's own.
Without a grid (a capture alone) a four-term Blackman-Harris window is used and the peak is searched near the line.

The procedures `path.*` live here too. The registry finds them as functions of this module by name, so
`rate`, `level`, `sublsb`, `continuity`, `channels`, `dop` and `deemphasis` each answer two calls: with a check's own
arguments they return a PathCheck, and given a MeasInput alone they return a Result (one PathCheck in
`checks`, its figures as readings). `toggle` and `dither` are the procedures of wordlength_toggle and dither_way.
"""
from __future__ import annotations

import dataclasses
import math
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from dac import dither as _D
from dac import filters as _F
from dac import spectra as _S
from dac import text as _X
from dac import thresholds as _T
from dac.checkvalues import B as _B
from dac.clock import blocks as _BK
from dac.clock import fit as _FIT
from dac.model import (NOT_MEASURED, ClockFit, DsdStream, MeasInput, Part, PathCheck, Reading, Result,
                       check_why, dash as _dash)

# ---------------------------------------------------------------------------------------------------------------------
# Named values. Those of [design 6.2] that [design 15.2] gives (LEVEL_CONFIRM_*, TOGGLE_DROP_DB, WORDLEN_FROM_BITS)
# live in dac.thresholds; the rest are this module's own, each with its section, and where the design gives no value
# it is said to be an assumption: a starting value of the program's own, for the bench to confirm.

LEVEL_CONFIRM_MAKER_DB = _T.LEVEL_CONFIRM_MAKER_DB     # [design 6.2] level, starting value [design 15.2]
LEVEL_CONFIRM_EARLIER_DB = _T.LEVEL_CONFIRM_EARLIER_DB  # [design 6.2] level, starting value [design 15.2]
LEVEL_EARLIER_DOUBT_DB = _T.LEVEL_EARLIER_DOUBT_TIMES * _T.LEVEL_REPEAT_MINUTES_DB   # [design 6.2, 7.3; design 15.2,
                               # the row for 7.2 item 3]: against an earlier run, a difference past
                               # LEVEL_CONFIRM_EARLIER_DB but within three times what a reading repeats to over minutes
                               # (0.3 dB) is "cannot tell"; only one past it is "failed" [design 0, rule 2]
L1_SAME_DB = 0.5               # [design 6.2, 9.1] level: an L1 within this of the earlier run's is the same L1 (an
                               # assumption: L1 is read between ladder steps; a gain change of more before a limit in
                               # the path moves it by as much)
LEVEL_SAME_DRIVE_DB = 0.01     # [design 6.2, 9.1] level: a 997 Hz tone of a later run played within this of the earlier
                               # run's L1 is the reference at the same drive, its output that run's L2 (a fifth of
                               # LEVEL_CONFIRM_EARLIER_DB, the program's own: a drive apart moves the output as much)
FULL_SCALE_SLACK_DB = 0.01     # a level within this of 0 dBFS is full scale (as aes17's ladder takes its top step)
TOGGLE_DROP_DB = _T.TOGGLE_DROP_DB                     # [design 6.2]: a bit in use drops the tone by 3 to 9 dB. The
                                                       # 3 dB is [AES17 6.7.3 b]'s; the clause sets no upper bound,
                                                       # and 9 dB is the design's [design 6.2, its review J]
WORDLEN_FROM_BITS = _T.WORDLEN_FROM_BITS               # [design 6.2; AES17 6.7.3 b]: the toggle starts here (12 bits)

LINE_SEEN_DB = 10.0            # [design 6.2]: a line is seen when it stands this far over the mean noise of its bin.
                               # [design 15.2] gives no value: an assumption, the same as DSD_SEEN_OVER_FLOOR_DB of
                               # [design 5.5] (a lone bin of noise exceeds its mean by 10 dB with probability e^-10)
LINE_GONE_DB = LINE_SEEN_DB + 10.0   # [design 6.2, T14]: a line is called gone (or a harmonic present beyond doubt)
                               # only when it would stand this far over the mean noise of its bin; between the two
                               # thresholds the answer is "cannot tell". An expected line near LINE_SEEN_DB reads under
                               # it about half the time on noise alone, and a DAC's own noise is no fault. An assumption
                               # ([design 15.2] gives no value): a line expected 20 dB over its bin's noise reads under
                               # 10 dB with probability e^-47
NOISE_K = 4.0                  # [design 6.2] toggle, sub-LSB: noise of up to this many times its RMS amplitude can move
                               # a line s (power) over its bin's noise by -20 log10(1 - K / sqrt(s)) dB (probability
                               # e^-16); a level outside a tolerance by less than that is "cannot tell". An assumption
SEARCH_SEEN_DB = 20.0          # [design 6.2] rate: a line found by searching thousands of bins (an image "elsewhere")
                               # must stand this far over its noise (e^-100 per bin), an assumption likewise
SEARCH_SKIRT_DB = -92.0 + 6.0  # ... and over the skirt of the tone and its expected images: the four-term
                               # Blackman-Harris window's highest sidelobe, 92 dB under its line, falling 6 dB per octave
                               # [Heinzel 2002, BH92], taken from the main lobe's edge (LOBE_BINS) outwards, with 6 dB
                               # for noise on it (the program's own margin): a peak under that may be their skirt
RATE_PRODUCT_ORDER = 5         # [design 6.2] rate: the products of the tone and its images taken as expected, to this
                               # order (k R +- h ft, h up to it), where a non-linear analogue stage puts them; the
                               # program's own choice (a full-level tone's fourth- and fifth-order products can still
                               # stand over a 0.7 Hz bin's noise)
RATE_PARTNER_TOL_DB = 10.0     # [design 6.2, 8.3] rate: a line on a multiple of the USB frame rate is taken for a
                               # resampled image only with its partner (_partner_seen) within this of the level the
                               # tone's image puts it at; the program's own tolerance (the simulated resamplers' partners
                               # fall within 2.3 dB of it)
USB_CLOCK_PPM = 100.0          # [design 8.3] rate: the USB frame-rate lines are on a third clock; on the DAC's time a
                               # multiple of 1 kHz or 8 kHz is read up to this many parts in a million of it away (two
                               # ordinary crystals of 50 ppm each). The program's own figure, not a USB tolerance
NOISE_SPAN_BINS = 256         # the noise round a line: this many bins either side ...
NOISE_GUARD_BINS = _S.LOBE_BINS["blackmanharris"] + 2   # ... leaving out this many next to the line (the window's lobe
                               # and two more)
HARMONICS_READ = 7             # [design 6.2, Appendix B]: harmonics 2 to 7 read from the N + 1 tone (the table names
                               # 2 to 6)
TONE_SHIFT_TOL_DB = 0.3        # [design Appendix B] read as a decision: the tone's shift (0, -2.0, +2.0, -2.6 dB)
                               # matches within this; -2.0 and -2.6 are 0.6 apart. An assumption, set from the simulated
                               # rules
SQUARE_THIRD_DBC = 20.0 * math.log10(1.0 / 3.0)   # [design 6.2]: a square wave's third harmonic, 9.54 dB under its
                               # fundamental (its Fourier series: 1/3); the floored sub-LSB tone's is 9.6 dB lower,
                               # checkvalues "sublsb_floored"
SQUARE_TOL_DB = 1.5            # ... matched within this (an assumption; the clean sub-LSB tone's is far under)
PULSE_HARMONIC_DBC = -30.0     # [design 6.2; Dunn AN-5 p. 137] low-bits pair: pulses carry harmonics within this of
                               # their fundamental; the low-bits
                               # sine delivered intact carries none near it (an assumption)
INTACT_TOL_DB = 1.0            # ... and "intact" is the tone at its sent level within this (an assumption)
DITHER16_MARGIN_DB = 3.0       # [design 6.2] sub-LSB: idle noise within this of a 16-bit dithered word's (or above it)
                               # is "raised to the 16-bit level" (an assumption)
CHANNEL_APART_DB = 20.0        # [design 12.3]: the quiet tone stands this far over the other input on its own (an
                               # assumption: a DAC's crosstalk is far under it, a swap or a mix to mono far over)
PREDICT_TIMES = 30.0           # [design 6.2] continuity: the predictor's residual spikes this many robust deviations
                               # over its median (an assumption: Gaussian noise never reaches it)
PREDICT_MARGIN = 5.0           # [design 7.3] smallest slip: a slip's spike must stand this many deviations more, so
                               # that the noise on the very sample of the spike can't pull it under PREDICT_TIMES (an
                               # assumption)
SLIP_PHASES = 64               # [design 7.3] smallest slip: where in the tone's cycle a one-frame slip lands, tried at
                               # this many phases, then twice more round the worst (a slip at a crest shows least)
SLIP_KERNEL_FRAMES = 16        # ... the DAC's reconstruction taken as a windowed sinc this many frames either side (the
                               # most band-limited, so the smallest spike a DAC's filter gives: an assumption)
DSD_PCM_OFFSETS_DB = (0.0, -6.0)   # [design 9.2]: the DSD-to-PCM offset, 0 dB by the Scarlet Book's recommendation
                               # [SA-CD Part 2 E.1], about -6 dB on many DACs (the design's survey); the decoded DoP
                               # tone is at its expected level within DOP_MATCH_DB of either
DOP_HISS_TONE_DBFS = -54.0     # [design 4.4]: a DoP stream played as PCM: the test tone about 54 dB under full
                               # scale ...
DOP_HISS_20K_DBFS = -56.0      # ... in a hiss of about -56 dBFS in 20 kHz at DSD64 (printed, not judged). The design's
                               # figure, under check: it reads about -60 dBFS in simulation [design errata, "Two figures
                               # under check"]
BURST_TIMES = 10.0             # [design 6.2] continuity and DoP: a short block whose power is this many times the
                               # median block's (an assumption)
BURST_BLOCK_S = 0.001          # ... blocks of about a millisecond
BURST_EDGE_BLOCKS = 2          # ... the blocks at each end of a record are not judged (the record's own edges)
BLOCK_TRIED_FROM = "would have shown at every place tried: "   # [design 7.3] continuity: where dac.clock.blocks'
                               # confirmed text names the places it tried and what it leaves out; the words after it are
                               # carried into the continuity text for a record nothing else covers
BLOCK_TRIED_WORDS = "the places it names only, none within half a block of the blocks' ends"   # ... and, where that
                               # text has no such words, these (dac.clock.blocks' own scope)
PERIOD_SAME_PLACE_MIN = 5      # [design 6.2] continuity: with this many differences of successive periods or more, a
                               # block is also held against the same place in the others (a one-off change stands in two
                               # at most, so the median of five or more is not moved by it)
PREDICT_OWN_UNDER_DB = 40.0    # [design 6.2] continuity: the predictor follows a sine, so it runs only on a record
                               # whose sent signal's own lines (a square's harmonics) lie together this far under its
                               # tone; a square's edges read as splices (an assumption: smooth harmonics this low raise
                               # the residual's deviation, never a spike)
PERIOD_SLIP_FAILS_S = 100e-9   # [issue 7] continuity, the player stated as converting the files: a flagged period block fails
                               # unless a slip of this many seconds is ruled out as its cause; and a tone that is shifted for
                               # good by as much fails, flagged or not. A time, not a share of the file's frame, as the size of
                               # a disturbance in time does not follow the rate. It is under one transport frame or sample of
                               # any stream a player sends today (0.33 us: DSD2048 in 32-bit frames, or PCM at 3.072 MHz)
PERIOD_FIT_CYCLES = 5          # ... the difference of two periods is fitted over this many cycles of the lowest line either
                               # side of the flagged blocks, and no less than this many blocks: enough cycles that a
                               # constant and a slow trend are told from the tone's own slope
PERIOD_FIT_SIGMAS = 4.0        # ... what the fit's noise could hide is added to the slip it finds, this many deviations of it
PERIOD_FIT_STEP_GAIN = 20.0    # ... a step of DC where the slip would lie is taken as there from this gain in n ln(residual)
SLIP_SEEN_TIMES = 6.0             # ... a slip beside a change of DC is there from so many times what the record's noise makes of none
SLIP_SEEN_PLACES = 8              # ... held against so many other stretches of the record at least
DC_STEP_NEAR = 16              # ... and what the search for splices flags is a step of DC and no splice where the samples this near to
DC_STEP_OVER = 0.25            # it go from the one level to the other, no further past either than this share of the step (a
DC_STEPS_MOST = 8              # filter's ringing), and the tone goes on after it with no slip; this many steps in a record at most
SHIFT_PIECE_S = 0.010          # ... and the tone's timing is then followed through the record in pieces of about this long, of
SHIFT_PIECES_MOST = 400        # whole cycles, no more than this many (longer ones in a long record),
SHIFT_PLACES_LEAST = 20        # with this many other places at least to hold a step in it against
SHIFT_TIMES = 6.0              # ... a step is a lasting shift over this many times the largest at the other places
                               # (tests/test_converting_player_trials.py: its false alarms and its misses)
SHIFT_SHOWS_TIMES = 14.0       # ... and one of this many times it is said to show: found 99 times in 100 (the same trials; one
                               # of 8 times is missed 1 time in 4, as noise can take from it what it adds elsewhere)
SHIFT_SECOND = 0.4             # ... a second step this share of the first, elsewhere, is fitted with it: the two would hide
                               # each other
SHIFT_NEAR_PIECES = 3          # ... places this many pieces from it or nearer are not "other"
SHIFT_ALONE_TIMES = 6.0        # a piece off the median of the five round it by this many robust deviations of the change from
                               # one piece to the next is a moment's disturbance, not a shift, and is left out
DOP_MATCH_DB = 1.0             # [design 6.2 DoP, 4.2]: the decoded tone's THD+N and noise match the stream's own within
                               # this (an assumption)
DOP_UNLOCKED_THDN_DB = -30.0   # [design 4.4]: a DoP stream played as PCM is a hiss near -50 dBFS with the tone about
                               # 54 dB under full scale; a decoded tone whose THD+N is worse than this is in such a hiss
                               # (an assumption)
DOP_LOCK_ELSEWHERE_FROM_DB = -20.0   # [design 4.4, 6.2] path.dop: another DSD capture's tone, dB SA-CD, from which
                               # its THD+N tells a whole record out of lock (DOP_UNLOCKED_THDN_DB); a quieter one is looked
                               # at for bursts only. The quietest tone path.dop judges itself (dsd:t20); a locked tone of
                               # -60 dB SA-CD on a DAC of 100 dB comes near DOP_UNLOCKED_THDN_DB (an assumption)
DOP_BURST_FROM_HZ = 25000.0    # a moment out of lock is a burst of that hiss: read in the band with the tone's lines
                               # taken off on the grid, or (a capture alone) above this, where a fade leaves nothing
CONTINUITY_TOP_SHARE = 0.45    # [design 6.2] continuity: a tone over this share of the rate (the rate-check tone) has
                               # its image near it, so neither the predictor nor one tone's clock fit describes it: not
                               # judged
PILOT_HUM_NEAR_HZ = 50.0      # [design 7.3, 8.5] pilots: the lines on other clocks within this of the pilot are fitted
                               # beside it (the 1 kHz USB line 3 Hz from 997 Hz); those further off are apart from it
                               # over a pilot's second and move its phase by nothing that matters (an assumption)
DEEMPH_MIN_DB = 0.3            # [design 6.2] de-emphasis: only frequencies where 50/15 us de-emphasis is this far down
                               # tell (this and the next two are the program's own)
DEEMPH_TOL_DB = 1.0            # ... a response within this (RMS over those frequencies) of a curve is that curve
DEEMPH_APART = 3.0             # ... and this many times nearer one curve than the other
_PREDICT_SD = 1.4826           # the median absolute deviation of a Gaussian, as a standard deviation (1 / 0.6745, a
                               # textbook constant)
_LN2 = math.log(2.0)

ROUTE_SENTENCES = {
    "direct": "Path checked for rate, word length, level and continuity.",
    "files": "Path checked for rate and word length only.",
}
CONVERTED_SENTENCE = "The player converts the files: the path's sample rate and word length are reported, not judged."
_ROUTES = {"audio device": "direct", "device": "direct", "simulated": "direct", "direct": "direct",
           "test files": "files", "files": "files"}

_PCM_CHANNELS = ("L", "R")


# ---------------------------------------------------------------------------------------------------------------------
# Reading lines and noise from a part

class _Rec:
    """One channel of a part as a spectrum: exact (rect, whole periods of a grid record) or windowed (four-term
    Blackman-Harris). Amplitudes are peak volts; noise() is the mean of a line's power (peak volts squared) where
    there is no line, read from the bins round it."""

    def __init__(self, part: Part, channel: str):
        g = part.grid
        if g is not None and len(g.left):
            x = g.left if channel == "L" else g.right
            fs = float(g.fs)
            self.exact = int(g.periods) >= 1 and int(g.period) > 0
            self.source = "grid"
        else:
            c = part.capture
            x = c.left if channel == "L" else c.right
            fs = float(c.fs)
            self.exact = False
            self.source = "capture"
        self.x = np.asarray(x, dtype=np.float64)
        self.fs = fs
        self.n = len(self.x)
        self.channel = channel
        self._X = None
        self._Xw = None
        self._wsum = None

    # spectra, made when first asked for
    def X(self) -> np.ndarray:
        if self._X is None:
            self._X = np.fft.rfft(self.x)
        return self._X

    def Xw(self) -> np.ndarray:
        if self._Xw is None:
            w = _S.window("blackmanharris", self.n)
            self._wsum = float(np.sum(w))
            self._Xw = np.fft.rfft(self.x * w)
        return self._Xw

    @property
    def bin_hz(self) -> float:
        return self.fs / self.n

    def _on_bin(self, f: float) -> Optional[int]:
        k = f * self.n / self.fs
        kr = int(round(k))
        if self.exact and abs(k - kr) <= 1e-6 * max(1.0, abs(k)) and 0 <= kr < len(self.X()):
            return kr
        return None

    def amp(self, f: float, windowed: bool = False) -> float:
        """Peak volts of the line at f (0 outside the record's band); windowed: read on the windowed spectrum even
        where the record is exact."""
        if not 0 <= f < self.fs / 2.0:
            return 0.0
        k = None if windowed else self._on_bin(f)
        if k is not None:
            X = self.X()
            return float(abs(X[k]) * (1.0 if k == 0 else 2.0) / self.n)
        Xw = self.Xw()
        kc = int(round(f * self.n / self.fs))
        lo, hi = max(kc - 2, 0), min(kc + 3, len(Xw))
        if hi <= lo:
            return 0.0
        mag = np.abs(Xw)
        j = lo + int(np.argmax(mag[lo:hi]))
        peak = float(mag[j])
        if 0 < j < len(mag) - 1 and mag[j - 1] > 0 and mag[j + 1] > 0 and peak > 0:
            # the peak between bins by a parabola through the log magnitudes (within 0.03 dB for this window): a
            # textbook interpolation, the error figure the program's own
            a, b, c = math.log(mag[j - 1]), math.log(peak), math.log(mag[j + 1])
            den = a - 2.0 * b + c
            if den < 0:
                q = 0.5 * (a - c) / den
                peak = math.exp(b - 0.25 * (a - c) * q)
        return 2.0 * peak / self._wsum

    def noise(self, f: float, windowed: bool = False) -> float:
        """The mean power (peak volts squared) a line would read at f from noise alone (windowed: as amp's)."""
        exact = not windowed and self._on_bin(f) is not None
        X = self.X() if exact else self.Xw()
        norm = float(self.n) if exact else self._wsum
        kc = int(round(f * self.n / self.fs))
        lo, hi = max(kc - NOISE_SPAN_BINS, 1), min(kc + NOISE_SPAN_BINS + 1, len(X))
        idx = np.arange(lo, hi)
        idx = idx[np.abs(idx - kc) > NOISE_GUARD_BINS]
        if not len(idx):
            return float("inf")
        p = np.abs(X[idx]) ** 2
        p = p[p > 0]
        if not len(p):
            return 0.0
        return float(4.0 * np.median(p) / _LN2 / norm ** 2)

    def over_noise_db(self, f: float) -> float:
        a, nz = self.amp(f), self.noise(f)
        if a <= 0:
            return -math.inf
        if nz <= 0:
            return math.inf
        return 10.0 * math.log10(a * a / nz)

    def seen(self, f: float, db: float = LINE_SEEN_DB) -> bool:
        return self.over_noise_db(f) >= db

    def level_slack_db(self, f: float) -> float:
        """How far noise alone could have moved the line's level at f, in dB (NOISE_K); infinite for a line too weak
        to say."""
        over = self.over_noise_db(f)
        if not math.isfinite(over):
            return 0.0 if over > 0 else math.inf
        root = 10.0 ** (over / 20.0)
        return -20.0 * math.log10(1.0 - NOISE_K / root) if root > NOISE_K else math.inf

    def would_see(self, amp_v: float, f: float, db: float = LINE_SEEN_DB) -> bool:
        """Whether a line of amp_v peak volts at f would stand db over this record's noise there."""
        nz = self.noise(f)
        return amp_v > 0 and (nz <= 0 or 10.0 * math.log10(amp_v * amp_v / nz) >= db)

    def band_power(self, lo: float, hi: float, lines: Sequence[float] = ()) -> float:
        """Mean-square volts in [lo, hi] with the bins of the given lines left out (exact records); a windowed power
        average with the lines' lobes taken off otherwise."""
        if self.exact:
            X = self.X()
            k = np.arange(len(X))
            f = k * self.fs / self.n
            m = (f >= lo) & (f <= hi) & (k > 0)
            for fl in lines:
                m &= np.abs(f - fl) > 0.5 * self.bin_hz
            return float(2.0 * np.sum(np.abs(X[m]) ** 2) / self.n ** 2)
        sp = self._windowed()
        p = _S.band_power(sp, lo, hi)
        for fl in lines:
            if lo <= fl <= hi:
                p -= _S.line_power(sp, fl)
        return max(float(p), 0.0)

    def _windowed(self):
        n = 1 << int(math.floor(math.log2(max(self.n, 2))))
        n = min(n, 1 << 16)
        return _S.power_average(self.x, self.fs, n, window="hft248d", detrend="none")

    def strongest(self, lo: float, hi: float, avoid: Sequence[float], avoid_hz: float) -> Tuple[float, float, float]:
        """(Hz, peak volts, dB over its noise) of the strongest windowed peak in [lo, hi] away from `avoid`. A peak is
        a local maximum of the windowed spectrum (a bin on the falling slope of a line beside the band, or of one of
        `avoid`, is that line's skirt), read on that spectrum alone: an exact record's rectangular bins carry a strong
        line's leakage far from it, which the window does not, so the two are not mixed (the program's own rule)."""
        Xw = self.Xw()
        mag = np.abs(Xw)
        k = np.arange(len(Xw))
        f = k * self.fs / self.n
        m = (f >= lo) & (f <= hi) & (k > 0) & (k < len(Xw) - 1)
        for a in avoid:
            m &= np.abs(f - a) > avoid_hz
        if np.any(m):
            ks = k[m]
            ks = ks[(mag[ks] > mag[ks - 1]) & (mag[ks] >= mag[ks + 1])]
        if not np.any(m) or not len(ks):
            return (math.nan, 0.0, -math.inf)
        j = int(ks[np.argmax(mag[ks])])
        fj = j * self.fs / self.n
        a, nz = self.amp(fj, windowed=True), self.noise(fj, windowed=True)
        db = -math.inf if a <= 0 else (math.inf if nz <= 0 else 10.0 * math.log10(a * a / nz))
        return (fj, a, db)


def _db(x: float) -> float:
    return 20.0 * math.log10(x) if x > 0 else -math.inf


def _tone_lines(sent, channel: Optional[str] = None) -> List[Any]:
    """The sent signal's tone lines (role "tone", amplitude over 0), on a channel when named."""
    out = []
    for ln in getattr(sent, "lines", ()) or ():
        if getattr(ln, "role", "tone") == "tone" and float(ln.amp) > 0 and float(ln.freq) > 0:
            if channel is None or ln.channel == channel:
                out.append(ln)
    return out


def _driven(part: Part) -> List[str]:
    ch = getattr(part.spec, "channels", "LR")
    return [c for c in _PCM_CHANNELS if c in ch]


def _main_line(part: Part, channel: str):
    ls = _tone_lines(part.sent, channel)
    if not ls:
        return None
    return max(ls, key=lambda ln: float(ln.amp))


# A player the person runs that converts the files before the DAC (dac.conversion: oversampling, sample-rate conversion,
# PCM to DSD), as they state it: the checks of what reaches the DAC bit for bit then read the player and the DAC
# together, so they are given and not judged ("not shown", with the reason CONVERTS); a fault is still a fault
CONVERTED = "Resampled or converted"            # dac.conversion's value (app.settings.DAC_CONVERSIONS)
LOST = "acquisition-lost-here"                  # the reason's code of a check of a record that may have lost frames
LOST_WORDS = "This check is not judged: part of a recording that it uses may be missing."
LAST_CHECK = "last DAC check"                    # ... beside the parts' names: the levels carried from that run
LOST_LEVELS_WORDS = ("This check is not judged. It uses levels from the last DAC check, and part of a recording in that check "
                     "may be missing.")
CONVERTS = "player-converts"                    # the reason's code (dac.names.REASONS)
CONVERTED_WORD_WORDS = ("The player converts the files, so this check measures the player's output, not the word length the "
                        "DAC receives.")
CONVERTED_DOP_WORDS = ("The player converts the files, so this check measures the player and the DAC together, not the "
                       "DAC's own decoding of the stream.")
CONVERTED_BLOCK_WORDS = "so the flagged block may be a disturbance or the effect of the player's own tones."   # (after why: player_tones)
CONVERTED_RATE_WORDS = "The player resamples the files, as set under Player conversion:"      # (then what was seen)
BLOCK_MOVE_TIMES = 2.0         # how many times what the other lines and the noise can do to one block a flag may be and
                               # still be theirs (_block_moves). A block is read against others that they move too, at
                               # most the other way, so twice; the seven flags a bench met with a converting player's
                               # idle tones needed 1.8 at the most (its sub-LSB tone's step of 71 us)
NEAR_BLOCKS = 2.0              # a line this many times 1 / T from the tone, T a block's length, or nearer counts in full:
                               # the fit's main lobe and its first side lobe, the program's own
NEAR_MOST = 12                 # lines looked for there, at most
HUM_OFF_HZ = 0.3               # a line this near one on another clock is that one's, which the block check takes off
SETTLING_LEVEL_DB = 1.0        # a level change no larger than this, with a step below one frame, in a record's first or last
                               # block: a converting player's long filter still settling


def converting(dac: Optional[Mapping[str, Any]]) -> bool:
    """Whether a run's DAC settings state a player that converts the files: dac.conversion, which stands only for test
    files the person plays (the program's own players play each file as written)."""
    d = dac or {}
    return (d.get("source") == "Test files" and d.get("player") == "I play them" and d.get("conversion") == CONVERTED)


def _not_judged(pc: PathCheck, said: str, read: Optional[str] = None) -> PathCheck:
    """A path check given and not judged, the player converting the files: its figures as read, `said` before what it
    read, "not shown" with the reason CONVERTS whatever its word was. read: what was observed (levels, lines, noise), in
    place of the check's own words where those say what the DAC received (_toggle_read, _sublsb_read, _dither_read,
    _dop_read)."""
    return PathCheck(pc.name, "not shown", f"{said} {pc.detail if read is None else read}".strip(),
                     dict(pc.figures, converting=True), reason=CONVERTS)


def lost_check(pc: PathCheck, parts: Sequence[str]) -> PathCheck:
    """A check made of the recordings of `parts`, which may have lost frames as the analyzer captured them
    (qa403.analyzer.Recording.losses): given and not judged, whatever its word was; its figures as read. LAST_CHECK
    among `parts` and nothing else: only the levels it is held against are the last DAC check's, made of such a one."""
    return PathCheck(pc.name, "not shown", f"{LOST_LEVELS_WORDS if set(parts) == {LAST_CHECK} else LOST_WORDS} {pc.detail}".strip(),
                     dict(pc.figures or {}, lostIn=list(parts)), reason=LOST)


def _by_channel(figs: Mapping[str, Any], read: Callable[[Mapping[str, Any]], str]) -> str:
    """read() of each channel's figures as _each_channel keeps them: once where the channels agree, else each named."""
    chans = figs.get("channels")
    if not isinstance(chans, Mapping) or not chans:
        return read(figs)
    each = {ch: read(x) for ch, x in chans.items()}
    return next(iter(each.values())) if len(set(each.values())) == 1 else " ".join(f"{ch}: {t}" for ch, t in each.items())


def _toggle_read(figs: Mapping[str, Any]) -> str:
    """What the toggles showed at the output, with nothing said of a word length: how far each fell from the one before,
    the first that did not, and the noise of the last record read."""
    def one(x: Mapping[str, Any]) -> str:
        lv = {int(k): float(v) for k, v in (x.get("levelsDb") or {}).items() if v is not None}
        last, noise = x.get("lastToggleSeen"), {int(k): float(v) for k, v in (x.get("noiseDbfs") or {}).items()}
        if last is None or last not in lv:
            why = str(x.get("why") or "none of the bit toggles could be measured")
            return f"{why[:1].upper()}{why[1:]}." if not lv else f"The toggle of bit {min(lv)} is not above the noise."
        falls = [lv[k - 1] - lv[k] for k in range(min(lv) + 1, last + 1)]
        lo, hi = (_X.db(f(falls)) if falls else "" for f in (min, max))
        out = (f"The toggle of bit {last} was detected" if not falls else
               f"The toggles of bits {min(lv)} to {last} were detected, each {lo if lo == hi else f'{lo} to {hi}'} below the one before")
        if last + 1 in lv:
            out += f". The level at bit {last + 1} is {_X.db(lv[last] - lv[last + 1])} below that at bit {last}"
        if noise:
            out += f". The noise in the record of bit {max(noise)} is {_X.db(noise[max(noise)], 'dBFS')} from 20 Hz to 20 kHz"
        return out + "."
    band = str(figs.get("band") or "").removeprefix("narrow band: ")
    usb = str(figs.get("usbNote") or "")
    return (_by_channel(figs, one) + (f" Measured in {band}." if band else "") + (f" {usb[:1].upper()}{usb[1:]}." if usb else ""))


def _sublsb_read(w: Mapping[str, Any]) -> str:
    """What the sub-LSB tone came out as on one channel (_sub_way's figures): its level, its harmonics and the noise."""
    sent, way = f"The sub-LSB tone sent at {_X.db(w['sentDbfs'], 'dBFS')}", w.get("way")
    if way == "gone":
        return f"{sent} was not detected, although at that level it should be well above the noise."
    if way == "under the noise":
        return f"{sent} can't be seen over the noise" + (f": {w['why']}." if "why" in w else ".")
    out = sent + (f" came out at {_X.db(w['toneDbfs'], 'dBFS')}" if "toneDbfs" in w else " came through")
    if way == "square":
        return f"{out}, its third harmonic {_X.db(-w['thirdDbc'])} lower."
    each = ", ".join(f"{_ordinal(int(h))} {_X.db(v, 'dBc')}" for h, v in (w.get("harmonicsDbc") or {}).items())
    out += f" with harmonics over the noise ({each})" if each else " with no harmonic over the noise"
    return out + (f"; the noise is {_X.db(w['noiseDbfs'], 'dBFS')} in 20 Hz to 20 kHz." if "noiseDbfs" in w else ".")


def _dither_read(figs: Mapping[str, Any]) -> str:
    """What the low-level tones came out as on one channel (_dither_way_ch's figures), and no rule of rounding named."""
    seen = dict(figs.get("seen") or {})
    if seen.get("sublsb") == _SUB_DITHERED:
        seen["sublsb"] = "present"
    said = _dither_words(seen, dict(figs))
    return f"{said[:1].upper()}{said[1:]}."


def _dop_read(pc: PathCheck) -> str:
    """What the DSD tones came out as (the figures of _dop, with _lock_elsewhere's): the tone, its THD+N and noise beside
    the stream's own, and any hiss; nothing of a lock or of a decoding."""
    f, parts = pc.figures, []
    for ch, x in (f.get("channels") or {}).items():
        if x.get("bursts"):
            parts.append(f"{ch}: a burst of hiss {_time(x['bursts'][0])} into the record")
            continue
        if x.get("thdnDb") is None:
            parts.append(f"{ch}: no tone at {_hz(x['toneHz'])}")
            continue
        level = (_X.db(x["toneDbfs"], "dBFS") if x.get("toneDbfs") is not None else
                 _X.db(_db(x["toneV"] / math.sqrt(2.0)), "dBV"))
        own = "; ".join(f"{n} {_X.db(x[k])}" for n, k in (("THD+N", "ownThdnDb"), ("noise", "ownNoiseDb")) if x.get(k) is not None)
        parts.append(f"{ch}: the tone at {level}{' in a hiss' if x['thdnDb'] > DOP_UNLOCKED_THDN_DB else ''}, THD+N "
                     f"{_X.db(x['thdnDb'])}, noise {_X.db(x['noiseDb'])}" + (f" (the stream as sent: {own})" if own else ""))
    out = "; ".join(parts) + "."
    if f.get("judgedOn"):
        lost = [re.split(r": (?:the DAC lost lock|not locked)", str(t))[0] for t in f.get("lockLostElsewhere") or []]
        looked = list(f.get("lockLookedAt") or [])
        out += f" Measured on {f['judgedOn']}" + (f"; hiss in {', '.join(looked)}: {'; '.join(lost) if lost else 'none'}" if looked else "") + "."
    return out


def _dop_converted(pc: PathCheck) -> PathCheck:
    """The DoP check where the player is stated as converting the files: what was read (_dop_read), not judged; a tone
    that is not there, or a hiss, still fails, as a reading of the player and the DAC."""
    if pc.word != "failed":
        return _not_judged(pc, CONVERTED_DOP_WORDS, _dop_read(pc))
    return PathCheck(pc.name, "failed", f"{CONVERTED_DOP_WORDS} {_dop_read(pc)}", dict(pc.figures, converting=True),
                     reason="dsd-hiss")


def _hz(f: float) -> str:
    return _X.num(f, "Hz", n=4) if f < 999.5 else _X.num(f / 1000.0, "kHz", n=4)


def _time(t: float) -> str:
    """A time in the unit that reads best: 7.92 ns, 20.8 µs, 2.21 ms, 1.4 s."""
    a = abs(t)
    if a < 1e-6:
        return _X.num(t * 1e9, "ns")
    if a < 1e-3:
        return _X.num(t * 1e6, "µs")
    if a < 1.0:
        return _X.num(t * 1e3, "ms")
    return _X.num(t, "s")


def _ordinal(n: int) -> str:
    return {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh"}.get(n, f"harmonic {n}")


def _worst(words: Sequence[str]) -> str:
    order = {"failed": 3, "cannot tell": 2, "not shown": 1, "confirmed": 0}
    return max(words, key=lambda w: order[w]) if words else "not shown"


def _channel_of(part: Part, ch: Optional[str]) -> str:
    """ch where the part drives it, else the part's first driven channel."""
    driven = _driven(part)
    return ch if ch in driven else driven[0]


def _each_channel(pcs: Sequence[Tuple[str, PathCheck]]) -> PathCheck:
    """One check made on each driven channel, as one [design 6.2]: its word the worst of theirs, so a fault on one
    channel alone is not hidden by the other and "confirmed" needs every channel's evidence [design T14]. The figures
    are the worst channel's, with each channel's own (and its word) under "channels"; the detail is the one sentence
    where the channels agree, else each channel's, named. The program's own way of joining them."""
    if len(pcs) == 1:
        return pcs[0][1]
    word = _worst([pc.word for _, pc in pcs])
    base = next(pc for _, pc in pcs if pc.word == word)
    figs = dict(base.figures)
    figs["channels"] = {ch: dict(pc.figures, word=pc.word) for ch, pc in pcs}
    details = list(dict.fromkeys(pc.detail for _, pc in pcs))
    detail = details[0] if len(details) == 1 else " ".join(f"{ch}: {pc.detail}" for ch, pc in pcs)
    return PathCheck(base.name, word, detail, figs)


def full_scale_v(part: Part, channel: Optional[str] = None) -> Optional[float]:
    """The RMS volts of a full-scale sine [AES17 3.12.1] as this part shows it: its strongest tone's volts over the
    tone's level as sent (fraction of full scale). None when no tone is sent or seen. On the direct route at full scale
    this is L2; from a lower tone it assumes the DAC is linear up to full scale."""
    chans = [channel] if channel else _driven(part)
    for ch in chans:
        ln = _main_line(part, ch)
        if ln is None:
            continue
        r = _Rec(part, ch)
        if not r.seen(float(ln.freq)):
            continue
        return r.amp(float(ln.freq)) / float(ln.amp) / math.sqrt(2.0)
    return None


def full_scale_per_channel(part: Part) -> Dict[str, float]:
    """full_scale_v for each driven channel whose tone is seen: {"L": V, "R": V}. A balance setting moves one channel
    only [design 6.1, 13.1], so the level check holds each against its figures."""
    out = {}
    for ch in _driven(part):
        v = full_scale_v(part, ch)
        if v:
            out[ch] = v
    return out


def _l16_dbfs(rate: int) -> float:
    """A 16-bit TPDF-dithered word's idle noise in 20 Hz to 20 kHz, dBFS: the -93.32 dB to half the rate of
    [design Appendix B] (6.02 N - 3.01) in the share of the band; -94.12 dBFS at 48 kHz, -93.75 at 44.1 kHz as
    [design Appendix B] has them (and as [Dunn AN-5 p. 110]'s table does, to within its rounding)."""
    top = min(_T.UPPER_BAND_EDGE_HZ, rate / 2.0)
    return -float(_B["tpdf_sine_snr_16_db"]) + 10.0 * math.log10((top - 20.0) / (rate / 2.0))


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.1] Set, then read back

def readback(rb, req, device) -> PathCheck:
    """[design 6.1]: the read-back against every condition (the rate, an integer format wide enough, volume at unity and
    unmuted, sole use, the transport). On the test-file route there is no read-back (rb None): "not shown"
    [design 4.3]. The program's own check."""
    name = "readback"
    if rb is None:
        return PathCheck(name, "not shown",
                         "No read-back on this route: a player's rate, volume and processing can't be read (4.3).",
                         {"route": "files"})
    from dac.sink import base as _base
    failed = _base.conditions(device, req, rb)
    figs = {"readback": rb.to_json(), "failed": [{"condition": c, "words": w} for c, w in failed]}
    if failed:
        return PathCheck(name, "failed", " ".join(w for _, w in failed), figs)
    rate = rb.rate
    words = (f"Read back with the stream running: {_X.num(float(rate), 'Hz', n=7)}, {rb.physical} integer "
             f"{int(rb.width)} bits, volume at unity and unmuted where the device exposes them, sole use held, "
             f"transport {rb.transport or 'as listed'}.")
    return PathCheck(name, "confirmed", words, figs)


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] Rate

def _ratecheck(ratecheck: Part, reference: Optional[Part | Mapping[str, Optional[Part]]], converts: bool = False) -> PathCheck:
    """[design 6.2] rate on every driven channel, each with the reference read on that same channel (none where the
    reference does not drive it; a mapping gives each channel a reference of its own), joined as _each_channel does: a
    channel resampled, or with neither tone nor reference, is not hidden by the other, and "confirmed" needs both.
    converts: the player is stated as converting the files (converting), so what the rate-check tone shows is reported and
    not judged (_rate_converted)."""
    pcs = [(ch, _ratecheck_ch(ratecheck, reference.get(ch) if isinstance(reference, Mapping) else reference, ch, converts))
           for ch in _driven(ratecheck)]
    if converts:
        pcs = [(ch, _rate_converted(pc)) for ch, pc in pcs]
    pc = _each_channel(pcs)
    if pc.reason is None and pc.word != "confirmed":     # (the joined check: the reason its deciding channel gives)
        pc.reason = next((p.reason for _, p in pcs if p.word == pc.word), None)
    return pc


def _rate_converted(pc: PathCheck) -> PathCheck:
    """The rate check of one channel where the player is stated as converting the files: with the tone through, what it
    shows is reported and not judged, an image missing or elsewhere being the conversion stated. A tone (or the
    reference) that did not come through, or a capture that does not reach them, is said and judged as without a
    conversion: the files are then not reaching the DAC as they should."""
    f = pc.figures
    if not f.get("toneSeen"):
        return pc
    tone = f"the tone at {_hz(f['toneHz'])}"
    if f.get("toneDbRe997") is not None:
        tone += f" reads {_X.db(f['toneDbRe997'], signed=True)} against the reference at {_hz(f['referenceHz'])}"
    else:
        tone += " came through"
    at = f.get("displacedHz") or max((d for d in f.get("displaced") or [] if d["overNoiseDb"] >= LINE_GONE_DB),
                                     key=lambda d: d["overNoiseDb"], default={}).get("hz")
    if f.get("imageSeen") and at is None and pc.word == "failed":
        # its own image, and a stronger line at no rate's image place
        out = PathCheck(pc.name, pc.word, f"{CONVERTED_RATE_WORDS} a line at {_hz(f['elsewhereHz'])} is "
                                          f"stronger than the rate-check tone's image at {_hz(f['imageHz'])} ({tone}).", f)
    elif f.get("imageSeen") and at is None:
        said = pc.detail[:1].lower() + pc.detail[1:]
        out = PathCheck(pc.name, pc.word, f"No resampling detected, although Player conversion is set to "
                                          f"{CONVERTED}: {said}", f)
    elif at is not None:
        out = PathCheck(pc.name, pc.word, f"{CONVERTED_RATE_WORDS} an image of the rate-check tone at "
                                          f"{_hz(at)}, where a converter at another rate puts it ({tone}).", f)
    else:
        others = _image_words([(f["laterImageHz"], f["laterImageV"])] if f.get("laterImageHz") else [],
                              [(d["hz"], d["overNoiseDb"]) for d in f.get("displaced") or []])
        out = PathCheck(pc.name, pc.word, f"{CONVERTED_RATE_WORDS} no image of the rate-check tone detected at "
                                          f"{_hz(f['imageHz'])}{'; ' + others if others else ''} ({tone}).", f)
    return _not_judged(out, "")


def _ref_channel(reference: Optional[Part], ch: str) -> Optional[str]:
    """The reference's channel that answers for ch: ch itself where the reference drives it, else none."""
    return ch if reference is not None and ch in _driven(reference) else None


def _usb_tol(f: float, guard: float) -> float:
    """How far from a multiple f of a USB frame rate its line may lie on the DAC's time: the guard and USB_CLOCK_PPM of
    f, the USB lines being on a third clock [design 8.3]."""
    return guard + USB_CLOCK_PPM * 1e-6 * abs(f)


def _usb_line(rec: "_Rec", m: float, expected: Sequence[float] = (), guard: float = 0.0) -> Tuple[float, float]:
    """(Hz, peak volts) of the strongest windowed bin within two bins and USB_CLOCK_PPM of m, where a USB frame-rate
    line at m on its own clock lies on the DAC's time [design 8.3], leaving out the bins within the guard of an
    expected line (the DAC's own, read there by the rate check itself)."""
    mag = np.abs(rec.Xw())
    half = 2.0 + USB_CLOCK_PPM * 1e-6 * m / rec.bin_hz
    lo = max(int(math.ceil(m / rec.bin_hz - half)), 1)
    hi = min(int(math.floor(m / rec.bin_hz + half)), len(mag) - 2)
    ks = np.arange(lo, hi + 1)
    for e in expected:
        ks = ks[np.abs(ks * rec.bin_hz - e) > guard]
    if not len(ks):
        return m, 0.0
    j = int(ks[np.argmax(mag[ks])])
    return j * rec.bin_hz, rec.amp(j * rec.bin_hz, windowed=True)


def _usb_comb(rec: "_Rec", lo: float, top: float, expected: Sequence[float], guard: float) -> List[float]:
    """Where the lines of a USB frame-rate comb lie in [lo, top] (Hz on the DAC's time), the expected images left out:
    at each multiple of 1 kHz, the line read within USB_CLOCK_PPM of it (_usb_line), where it does not stand
    LINE_SEEN_DB over the stronger of the lines at the multiples either side; and at a multiple of 8 kHz that stands
    over those, where it does not stand so over the lines at the multiples of 8 kHz either side. A USB frame-rate comb,
    which is not the DAC's [design 8.3], stands at every multiple of its rate, on its own clock, and an image at its
    place alone. The places with nothing on them are among these too. The program's own reading of [design 8.3] for
    the rate check: a resampled image at such a place (26.0 kHz for 44.1 kHz material at 48 kHz) still stands over the
    multiples beside it."""
    step = float(_T.USB_FRAME_HZ[0])
    out = []
    for m in np.arange(math.ceil(lo / step) * step, top, step):
        m = float(m)
        # an expected line on or near the multiple is left out of the reading (_usb_line): the comb's line, on its own
        # clock, may still stand beside it
        f_m, a = _usb_line(rec, m, expected, guard)
        for st in _T.USB_FRAME_HZ:
            st = float(st)
            if abs(m / st - round(m / st)) > 1e-9:
                continue
            beside = [q for q in (m - st, m + st)
                      if 0 < q < rec.fs / 2.0 and not any(abs(q - e) <= _usb_tol(q, guard) for e in expected)]
            if not beside:
                continue
            b = max(_usb_line(rec, q)[1] for q in beside)
            if b > 0 and (a <= 0 or 20.0 * math.log10(a / b) < LINE_SEEN_DB):
                out.append(f_m)
                break
    return out


def _on_usb(f: float, guard: float) -> bool:
    """f within _usb_tol of a multiple of the USB frame rate (1 kHz; 8 kHz's multiples are among them) [design 8.3]."""
    step = float(_T.USB_FRAME_HZ[0])
    m = round(f / step) * step
    return abs(f - m) <= _usb_tol(m, guard)


def _partner_seen(rec: "_Rec", f: float, sides: Sequence[float], ratio: float, top: float) -> bool:
    """Whether a line at f, taken for an image of the tone through a converter at another rate, has the partner that
    converter must put beside it where the DAC's own image of the tone (at the signal's rate) came through it: that
    image carried over the same way, at f + each of `sides` (the offset of the image from the tone, the sign as f's
    tone), standing over its noise within RATE_PARTNER_TOL_DB of the line's level times `ratio` (the image's amplitude
    over the tone's). A line on a multiple of the USB frame rate without it is no proof of resampling [design 6.2,
    8.3]; the program's own reading."""
    a = rec.amp(f)
    for pf in (f + s for s in sides):
        if not 0.0 < pf < top or not rec.seen(pf) or not a > 0.0 or not ratio > 0.0:
            continue
        if abs(20.0 * math.log10(rec.amp(pf) / (a * ratio))) <= RATE_PARTNER_TOL_DB:
            return True
    return False


def _displaced(rec: "_Rec", rate: int, ft: float, lo: float, top: float, expected: Sequence[float],
               guard: float, comb: Sequence[float] = (),
               left_out: Optional[List[float]] = None, partner: Optional[Tuple[float, float]] = None,
               unproven: Optional[List[Tuple[float, float]]] = None) -> List[Tuple[float, float]]:
    """(Hz, dB over its noise) of each place where a converter at another rate of the program's (k R' +- the tone, R'
    in dac.sink.files.PCM_RATES, not a multiple of the signal's rate) puts the tone's image, in [lo, top] and clear of
    the expected images, where a line stands LINE_SEEN_DB over its noise there [design 6.2, "Rate": "elsewhere if the
    path resampled (at 26.0 kHz for 44.1 kHz material resampled to 48 kHz)"]. Each is read where it falls, not found by
    a search, so the threshold of a single line applies. The candidates are the program's own. A place within _usb_tol
    of `comb` (_usb_comb: a USB frame-rate line no higher than those beside it [design 8.3]) is not counted; where a
    line stands over the noise there, its place goes into left_out.

    partner, where the DAC's own image of the tone is seen: (the image's offset from the tone, its amplitude over the
    tone's). A place on a multiple of the USB frame rate then counts only with _partner_seen, comb or not; without it,
    one in the comb goes into left_out as before, and any other into `unproven` as (Hz, the partner's place), a line
    that is no proof of resampling [design 6.2, 8.3]."""
    out = []
    for f, s in _other_rates_places(rate, ft):
        if not lo <= f < top or any(abs(f - e) <= guard for e in expected):
            continue
        db = rec.over_noise_db(f)
        if db >= LINE_SEEN_DB:
            if partner is not None and _on_usb(f, guard):
                if _partner_seen(rec, f, (s * partner[0],), partner[1], top):
                    out.append((f, db))
                    continue
                if not any(abs(f - m) <= _usb_tol(f, guard) for m in comb):
                    if unproven is not None and all(u[0] != f for u in unproven):
                        unproven.append((f, f + s * partner[0]))
                    continue
            if any(abs(f - m) <= _usb_tol(f, guard) for m in comb):
                if left_out is not None and f not in left_out:
                    left_out.append(f)
                continue
            out.append((f, db))
    return sorted(set(out))


def _image_place(f: float, rate: int, ft: float, guard: float) -> bool:
    """Whether f is where a converter at one of the program's rates (dac.sink.files.PCM_RATES, the signal's own among
    them) puts an image of the tone ft, k R +- ft, within guard: the places _displaced reads."""
    from dac.sink.files import PCM_RATES              # here: dac.sink.files imports the runner, which imports this
    return any(abs(f - (k * r + s * ft)) <= guard for r in set(PCM_RATES) | {rate} for k in range(1, 8) for s in (-1, 1))


def _other_rates_places(rate: int, ft: float) -> List[Tuple[float, float]]:
    """(Hz, the sign of the tone in it) of each place where a converter at another of the program's rates puts the image
    of a tone at ft: k R' +- ft, R' in dac.sink.files.PCM_RATES and not a multiple of the signal's rate [design 6.2]."""
    from dac.sink.files import PCM_RATES              # here: dac.sink.files imports the runner, which imports this
    return [(k * other + s * ft, s) for other in PCM_RATES if other % rate for k in range(1, 8) for s in (-1.0, 1.0)]


def _ratecheck_ch(ratecheck: Part, reference: Optional[Part], ch: str, converts: bool = False) -> PathCheck:
    """_ratecheck_read, saying which places of a converter at another rate were left out as USB frame-rate lines."""
    pc = _ratecheck_read(ratecheck, reference, ch, converts)
    out = pc.figures.get("displacedLeftOut")
    if not out:
        return pc
    hz = ", ".join(_hz(f) for f in out)
    return PathCheck(pc.name, pc.word,
                     f"{pc.detail} A line at {hz}, where a converter at another rate would put an image, lies on a "
                     f"multiple of the USB frame rate and stands less than {_X.db(LINE_SEEN_DB)} over the stronger of "
                     f"the lines at the multiples beside it: a USB frame-rate line, not the DAC's (8.3), so it is not "
                     f"taken for an image.", pc.figures, reason=pc.reason, reasons=pc.reasons)


def _later_images(rec: "_Rec", rate: int, ft: float, top: float) -> List[Tuple[float, float]]:
    """(Hz, peak volts) of each image of the tone ft round a multiple of the rate from the second on, k R - ft, that
    stands well over the noise (LINE_GONE_DB) under `top`."""
    return [(k * rate - ft, rec.amp(k * rate - ft)) for k in range(2, 8)
            if k * rate - ft < top and rec.seen(k * rate - ft, LINE_GONE_DB)]


def _image_words(later: Sequence[Tuple[float, float]], displaced: Sequence[Tuple[float, float]]) -> str:
    """The lines that may be an image of the rate-check tone where its first image is not seen, in words: the strongest
    of _later_images, and the strongest of _displaced under LINE_GONE_DB; "" with neither."""
    out = []
    if later:
        out.append(f"an image around a higher multiple of the sample rate was detected at "
                   f"{_hz(max(later, key=lambda q: q[1])[0])}")
    if displaced:
        out.append(f"a line at {_hz(max(displaced, key=lambda q: q[1])[0])}, just above the noise, may be the image "
                   f"from a converter at another sample rate")
    return "; ".join(out)


def _ratecheck_read(ratecheck: Part, reference: Optional[Part], ch: str, converts: bool = False) -> PathCheck:
    # [design 6.2] rate, the program's own check: the rate-check tone 50 Hz under half the rate [design 5.3, its review
    # G] and its image 100 Hz above it when the DAC runs at the signal's rate; the tone's level against 997 Hz is a
    # reading of the filter
    name = "rate"
    ln = _main_line(ratecheck, ch)
    if ln is None:
        raise ValueError("the rate-check part carries no tone")
    rate = int(ratecheck.spec.rate)
    ft = float(ln.freq)
    rec = _Rec(ratecheck, ch)
    # [design 7.1]: a capture is read to dac.filters' usable share of its rate (86.4 kHz at 192 kHz); past that the
    # analyzer's own filter, not the DAC's, decides what is seen, so neither the tone nor its image is judged there
    top = rec.fs / 2.0
    if ratecheck.capture is not None:
        top = min(top, _F.CAPTURE_USABLE_SHARE * float(ratecheck.capture.fs))
    f_img = rate - ft
    if ft >= top or f_img >= top:
        return _beyond_reach(ratecheck, reference, ft, f_img, top, ch)
    a_t = rec.amp(ft)
    tone_seen = rec.seen(ft)
    # where the DAC's own images of the tone fall when it runs at the signal's rate, with the products of the tone and
    # its images that a non-linear analogue stage makes, to RATE_PRODUCT_ORDER: an order-n product of lines at
    # k R +- ft lies at k R +- h ft, h <= n, and h = 0 is a multiple of the rate (the sum of the tone and its first
    # image, or the clock's own feedthrough)
    expected = sorted({abs(k * rate + s * h * ft) for k in range(0, 8) for s in (1, -1)
                       for h in range(0, RATE_PRODUCT_ORDER + 1) if 0 < abs(k * rate + s * h * ft) < top})
    img_seen = f_img < top and rec.seen(f_img)
    a_img = rec.amp(f_img) if f_img < top else 0.0
    # anything else standing out above half the rate: the image of a path that resampled. A USB frame-rate comb line
    # is not the DAC's [design 8.3], and is not taken for one
    guard = max(4.0 * rec.bin_hz, 2.0)
    comb = _usb_comb(rec, rate / 2.0 + guard, top, expected, guard)
    else_hz, else_a, else_db = rec.strongest(rate / 2.0 + guard, top, list(expected) + comb, guard)
    lobe = float(_S.LOBE_BINS["blackmanharris"])
    skirt = max((rec.amp(e) * 10.0 ** ((SEARCH_SKIRT_DB - 20.0 * math.log10(max(abs(else_hz - e) / rec.bin_hz, lobe)
                                                                            / lobe)) / 20.0)
                 for e in expected), default=0.0) if math.isfinite(else_hz) else 0.0
    elsewhere = math.isfinite(else_hz) and else_db >= SEARCH_SEEN_DB and else_a > skirt
    # [design 6.2; design 0, rule 2]: where a converter at another rate would put the image, read at its place. A line
    # there well over the noise (LINE_GONE_DB) is a displaced image even beside the expected one (a resampler with a
    # wide transition band keeps part of the tone's own image); one between the thresholds is a doubt
    left_out: List[float] = []
    # [design 6.2, 8.3]: where the DAC's own image is seen, a line on a multiple of the USB frame rate is taken for a
    # resampled image only with the partner that image puts beside it (_partner_seen)
    partner = (f_img - ft, a_img / a_t) if tone_seen and img_seen and a_t > 0.0 else None
    unproven: List[Tuple[float, float]] = []
    displaced = (_displaced(rec, rate, ft, rate / 2.0 + guard, top, expected, guard, comb, left_out, partner,
                            unproven)
                 if tone_seen else [])
    moved = [q for q in displaced if q[1] >= LINE_GONE_DB]
    if (elsewhere and partner is not None and _on_usb(else_hz, guard)
            and not _partner_seen(rec, else_hz, (partner[0], -partner[0]), partner[1], top)):
        # a line over the DAC's own image on a USB multiple, without its partner, is no proof either: a doubt, below
        if all(abs(u[0] - else_hz) > guard for u in unproven):
            unproven.append((else_hz, else_hz - partner[0]))
        elsewhere = False

    figs: Dict[str, Any] = {"toneHz": ft, "imageHz": f_img, "toneV": a_t, "imageV": a_img,
                            "toneSeen": bool(tone_seen), "imageSeen": bool(img_seen)}
    if left_out:
        figs["displacedLeftOut"] = sorted(left_out)
    ref_seen = None
    rel = None
    rch = _ref_channel(reference, ch)
    if rch is not None:
        rln = _main_line(reference, rch)
        if rln is not None:
            rr = _Rec(reference, rch)
            ref_seen = rr.seen(float(rln.freq))
            figs["referenceHz"] = float(rln.freq)
            figs["referenceSeen"] = bool(ref_seen)
            if ref_seen:
                scale = rr.amp(float(rln.freq)) / float(rln.amp)
                if tone_seen:
                    rel = _db(a_t / float(ln.amp) / scale)
                    figs["toneDbRe997"] = rel
                else:
                    bound = math.sqrt(rec.noise(ft) * 10 ** (LINE_SEEN_DB / 10.0))
                    figs["toneDbRe997Under"] = _db(bound / float(ln.amp) / scale)
    if elsewhere:
        figs["elsewhereHz"] = else_hz
        figs["elsewhereV"] = else_a

    ref_w = f"the reference at {_hz(figs['referenceHz'])}" if "referenceHz" in figs else "the reference"
    tone_words = (f"the rate-check tone at {_hz(ft)} reads {_X.db(rel, signed=True)} against {ref_w}"
                  if rel is not None else
                  (f"the rate-check tone at {_hz(ft)} is under the noise, "
                   f"{_X.bound('<', figs['toneDbRe997Under'], 'dB')} against {ref_w}"
                   if "toneDbRe997Under" in figs else f"the rate-check tone at {_hz(ft)}"))
    if displaced:
        figs["displaced"] = [{"hz": f, "overNoiseDb": db} for f, db in displaced]
    if not tone_seen and ref_seen is False:
        # (whatever else stands there: a muted DAC's spur, or the tone itself at another speed, is no image of it)
        return PathCheck(name, "failed",
                         f"Neither the rate-check tone at {_hz(ft)} nor the 997 Hz reference came through.", figs,
                         reason="nothing-through" if elsewhere else None)

    def usb_too(f: float) -> str:
        # [design 8.3; design 0, rule 2]: a line at another rate's place that is a USB multiple as well, with no image of
        # the DAC's own to look for its partner by (_partner_seen): it fails the check, and is not called proof
        if img_seen or not _on_usb(f, guard):
            return ""
        figs["usbLineHz"] = f
        return (f" This frequency is also a multiple of the USB frame rate. There is no image at {_hz(f_img)} to compare "
                f"the line with, so it may be a USB frame-rate line.")
    at_place = elsewhere and _image_place(else_hz, rate, ft, guard)
    if elsewhere and not img_seen and not moved and not at_place:
        # no image was seen, and the strongest other line is at no rate's image place for this tone: said as seen, with
        # any line that may be an image (one round a multiple of the rate, one between the thresholds) before a cause
        figs["unexplained"] = True
        later = _later_images(rec, rate, ft, top) if tone_seen else []
        if converts and later:                         # (for _rate_converted's words)
            figs["laterImageHz"], figs["laterImageV"] = max(later, key=lambda q: q[1])
        others = _image_words(later, displaced)
        return PathCheck(name, "failed",
                         f"No image of the rate-check tone detected at {_hz(f_img)}"
                         + (f"; {others}" if others else ": the path filtered or resampled the signal")
                         + f" (the tone at {_hz(ft)}"
                         + (f" reads {_X.db(rel, signed=True)} against {ref_w}" if rel is not None else
                            " is under the noise" if not tone_seen else " came through")
                         + f"). The strongest other line, at {_hz(else_hz)}, "
                         + (f"is {_X.db(_db(a_t / else_a))} {'below' if a_t >= else_a else 'above'} the tone and "
                            if tone_seen else "")
                         + "is not at the image frequency of any PCM sample rate.", figs, reason="image-filtered")
    if at_place and (not img_seen or else_a > a_img):
        return PathCheck(name, "failed",
                         f"The rate-check tone's image sits at {_hz(else_hz)}, not at {_hz(f_img)}: the path "
                         f"resampled the signal ({tone_words}).{usb_too(else_hz)}", figs)
    if elsewhere and img_seen and else_a > a_img:
        # at no such place, and over the image that is there: a failure still, but what put the line there is not known
        # [design 0, rule 2]
        figs["unexplained"] = True
        return PathCheck(name, "failed",
                         f"There is a line at {_hz(else_hz)} that is stronger than the rate-check tone's image at "
                         f"{_hz(f_img)} ({tone_words}). {_hz(else_hz)} is not an image frequency for the signal's rate "
                         f"or for any other standard rate. The path resampled the signal to some other rate, or "
                         f"another signal is present.", figs)
    if moved:
        f_m = max(moved, key=lambda q: q[1])[0]
        figs["displacedHz"] = f_m
        beside = f", beside one at {_hz(f_img)}" if img_seen else f", not at {_hz(f_img)}"
        return PathCheck(name, "failed",
                         f"An image of the rate-check tone sits at {_hz(f_m)}, where a converter at another rate puts "
                         f"it{beside}: the path resampled the signal ({tone_words}).{usb_too(f_m)}", figs)
    if tone_seen and img_seen and displaced:
        # [design 6.2; design 0, rule 2]: the expected image is there, but so is a line just over the noise where a
        # converter at another rate would put one: not confirmed on the one while the other stands
        odd = max(displaced, key=lambda q: q[1])[0]
        return PathCheck(name, "cannot tell",
                         f"The image of the rate-check tone sits at {_hz(f_img)}, where a converter at the signal's "
                         f"rate puts it, but a line at {_hz(odd)}, where a converter at another rate would put one, "
                         f"stands just over the noise ({tone_words}): a resampled path's image, or the noise; the two "
                         f"can't be told apart here.", figs)
    if tone_seen and img_seen and unproven:
        # [design 6.2, 8.3]: a line on a multiple of the USB frame rate where a resampled image could fall, without the
        # partner a resampler puts beside it: a USB frame-rate line or a resampled image; not confirmed while it stands
        u_f, u_p = max(unproven, key=lambda q: rec.amp(q[0]))
        figs["usbLineHz"] = u_f
        return PathCheck(name, "cannot tell",
                         f"The image of the rate-check tone sits at {_hz(f_img)}, where a converter at the signal's "
                         f"rate puts it, and a line at {_hz(u_f)} stands over the noise on a multiple of the USB frame "
                         f"rate, where a converter at another rate could put an image; but the line a resampled path "
                         f"puts beside it, the image at {_hz(f_img)} carried over, at {_hz(u_p)}, is not seen at the "
                         f"level the tone's image puts it ({tone_words}): a USB frame-rate line (8.3), or the image of "
                         f"a path that resampled; the two can't be told apart here.", figs)
    if tone_seen and img_seen and elsewhere:
        # [design 6.2; design 0, rule 2]: the expected image is there, and a line weaker than it stands well over the
        # noise above half the rate where no converter at the signal's rate puts one (nor one at another of the
        # program's rates): an image of a path that resampled to some other rate, or another signal. Seen, it is
        # not set aside
        return PathCheck(name, "cannot tell",
                         f"The image of the rate-check tone sits at {_hz(f_img)}, where a converter at the signal's "
                         f"rate puts it, but a line at {_hz(else_hz)} stands over the noise where no converter at the "
                         f"signal's rate puts one ({tone_words}): the image of a path that resampled, or another "
                         f"signal; the two can't be told apart here.", figs)
    if tone_seen and img_seen:
        # what the image shows is where it falls; a path that repeats each sample into a converter at a multiple of
        # the rate leaves the same image, so the converter's own rate, and where the filter sits, are not stated
        return PathCheck(name, "confirmed",
                         f"The image of the rate-check tone sits {_hz(f_img - ft)} above it, at {_hz(f_img)}, where a "
                         f"converter at the signal's rate, {_X.num(rate, 'Hz', n=6)}, puts it, and no image of a "
                         f"resampled signal was seen ({tone_words}; a reading of the filtering in the path). The "
                         f"image does not show the converter's own rate: samples repeated into a converter at a "
                         f"multiple of the rate leave the same image.", figs)
    if not tone_seen:
        return PathCheck(name, "cannot tell",
                         f"The tone is missing while the reference is present: {tone_words}. A filter in the path "
                         f"that stops at or below half the rate removes it, the DAC's or one before it, so where its "
                         f"image falls can't be seen."
                         if ref_seen else f"The rate-check tone at {_hz(ft)} is under the noise and no reference was "
                         f"read.", figs)
    # [design 6.2]: the first image is missing but one round a multiple of the rate stands out: a DAC that oversamples
    # inside and removes the first image looks so, and so does a path that resampled to that multiple (48 kHz material
    # at 96 kHz puts the DAC's image at 96 - 24 kHz, which is also 2 x 48 - 24 kHz). The two can't be told apart.
    later = _later_images(rec, rate, ft, top)
    if later:
        f2, a2 = max(later, key=lambda q: q[1])
        figs.update(laterImageHz=f2, laterImageV=a2)
        return PathCheck(name, "cannot tell",
                         f"The rate-check tone came through with no image at {_hz(f_img)} but one at {_hz(f2)} "
                         f"({tone_words}): a DAC that oversamples inside and removes its first image, or a path that "
                         f"resampled to a multiple of {_X.num(rate, 'Hz', n=6)}; the two look the same.", figs)
    return PathCheck(name, "not shown",
                     f"The rate-check tone came through but no image of it was seen ({tone_words}): a DAC that "
                     f"filters sharply, or resamples inside, shows none.", figs)


def _reach_rate(need_hz: float) -> Optional[int]:
    """The lowest of the analyzer's capture rates (dac.sink.files.CAPTURE_RATES) whose usable share reaches need_hz,
    or None."""
    from dac.sink.files import CAPTURE_RATES          # here: dac.sink.files imports the runner, which imports this
    for fs in sorted(CAPTURE_RATES):
        if _F.CAPTURE_USABLE_SHARE * fs > need_hz:
            return int(fs)
    return None


def _beyond_reach(ratecheck: Part, reference: Optional[Part], ft: float, f_img: float, top: float,
                  ch: str) -> PathCheck:
    """[design 6.2] rate, [design 7.1]: the rate-check tone or its image lies past what this capture is read to. Nothing
    about the DAC's filter can be said from it: "cannot tell", naming the capture rate that reaches both. Only a
    reference that did not come through either still fails the check (nothing reached the analyzer)."""
    name = "rate"
    fs = float(ratecheck.capture.fs) if ratecheck.capture is not None else 2.0 * top
    figs: Dict[str, Any] = {"toneHz": ft, "imageHz": f_img, "reachHz": top, "captureHz": fs, "beyondReach": True}
    ref_seen = None
    rch = _ref_channel(reference, ch)
    if rch is not None:
        rln = _main_line(reference, rch)
        if rln is not None:
            ref_seen = _Rec(reference, rch).seen(float(rln.freq))
            figs["referenceHz"] = float(rln.freq)
            figs["referenceSeen"] = bool(ref_seen)
    need = max(ft, f_img)
    better = _reach_rate(need)
    figs["reachingCaptureHz"] = better
    past = (f"the rate-check tone at {_hz(ft)}" if ft >= top else f"the image of the rate-check tone at {_hz(f_img)}")
    reach = (f"The capture at {_X.num(fs / 1000.0, 'kHz', n=4)} is read to {_hz(top)} (7.1), and {past} lies past "
             f"that, so neither it nor where its image falls can be seen")
    could = (f"; a capture at {_X.num(better / 1000.0, 'kHz', n=4)} reaches both"
             + (" (where the 384 kHz sample rate is allowed, 12.8)" if better >= 384000 else "")
             if better is not None else "; no capture rate of the analyzer reaches both")
    if ref_seen is False:
        return PathCheck(name, "failed",
                         f"The reference at {_hz(figs['referenceHz'])} did not come through. {reach}{could}.", figs)
    return PathCheck(name, "cannot tell", f"{reach}{could}. This says nothing of the DAC's filter.", figs)


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] Level

def _db2(d: float) -> str:
    """A level difference to two decimals, as the tolerances of [design 15.2] need: "0.00 dB", "−0.50 dB",
    "+1.20 dB"."""
    t = f"{d:+.2f}"
    if float(t) == 0:
        return "0.00 dB"
    return _X.minus(t) + " dB"


def _per_channel(v) -> Dict[str, float]:
    """A level figure as {channel: volts}: one figure for both channels is held under ""."""
    if v is None:
        return {}
    if isinstance(v, Mapping):
        return {str(k): float(x) for k, x in v.items()
                if x is not None and math.isfinite(float(x)) and float(x) > 0}
    v = float(v)
    return {"": v} if v > 0 and math.isfinite(v) else {}


_SAME = object()


def _earlier_word(d: float) -> str:
    """The word for a difference d (dB) from the same DAC's earlier run [design 6.2, level]: "confirmed" within
    LEVEL_CONFIRM_EARLIER_DB; "cannot tell" within LEVEL_EARLIER_DOUBT_DB, three times what a reading repeats to over
    minutes [design 7.3, 15.2]; "failed" past it [design 0, rule 2]."""
    if abs(d) <= LEVEL_CONFIRM_EARLIER_DB:
        return "confirmed"
    return "cannot tell" if abs(d) <= LEVEL_EARLIER_DOUBT_DB else "failed"


def _earlier_within(d: float) -> str:
    """The words in brackets after a difference d from the earlier run, as _earlier_word judges it."""
    w = _earlier_word(d)
    if w == "confirmed":
        return f"within {_X.db(LEVEL_CONFIRM_EARLIER_DB)}"
    if w == "cannot tell":
        return (f"outside {_X.db(LEVEL_CONFIRM_EARLIER_DB)} but within {_X.db(LEVEL_EARLIER_DOUBT_DB)}, three times "
                f"the {_X.db(_T.LEVEL_REPEAT_MINUTES_DB)} the analyzer's readings repeat to over minutes (7.3): it "
                f"can't be told from the reading's own spread")
    return f"outside {_X.db(LEVEL_CONFIRM_EARLIER_DB)}, and past the {_X.db(LEVEL_EARLIER_DOUBT_DB)} a reading's spread allows"


def _level(l2_v, maker_v: Optional[float], earlier_v, *, now_l2_v: Any = _SAME,
           missing: Optional[Mapping[str, bool]] = None,
           gains: Optional[Mapping[str, Tuple[float, float]]] = None,
           l1s: Optional[Tuple[Optional[float], Optional[float]]] = None,
           now_why: Optional[str] = None, ranges: Optional[Mapping[str, Tuple[Optional[str], str]]] = None,
           gain_ranges: Optional[Mapping[str, Tuple[Optional[str], str]]] = None) -> PathCheck:
    """l2_v and earlier_v are volts, or {channel: volts}: each channel is judged against the maker's figure and
    against that channel's earlier run (a balance setting moves one channel only), and fails on either.

    now_l2_v, where given: this run's L2 by channel on the earlier run's own basis (the RMS output at L1 of
    aes17.max_levels [design 9.1]), which the earlier run's L2 is held against in place of l2_v, the output at full
    scale held against the maker's figure: two outputs at different drive are never compared [design 6.2, 9.1].
    missing: the driven channels whose full-scale tone was not seen, each True where it would have stood well over
    the noise (LINE_GONE_DB): that channel "failed", else "cannot tell"; never left out [design 6.2, T14].
    An earlier run's L2 given with now_l2_v holding none for that channel is a comparison that could not be made: "cannot
    tell", said, never left out as if there were no earlier run [design 6.2; design 0, rule 2]; now_why, where given,
    is why this run has none (a break in the stream: this run's levels are read before the clock's gate, handover
    decision 8), said in place of the usual reason.

    gains: {channel: (this run's gain, the earlier run's), dB(V/FS)}, each at a linear drive (aes17.max_levels' gain,
    from t20 [design 9.1]), held against each other as the earlier L2 is: the output at L1 alone does not show a gain
    change before a limit in the path, which moves L1 and leaves the output there as it was. l1s: (this run's L1, the
    earlier run's), dBFS; where no gain was compared, an L1 moved by more than L1_SAME_DB beside an earlier L2 held
    against is "cannot tell" for that reason [design 6.2, 9.1].

    ranges: {channel: (reason, words)} where this run's level and the earlier L2 were not read on one input range known to
    be the same (_on_earlier). Reason None: the characterised step between the two was applied, and the words name it. Else
    they are held against each other as read, which can show a level that moved but not one that didn't, so "cannot tell",
    for that reason, where it would be "confirmed" (that channel's earlierOk None). gain_ranges: the same of the two gains
    (gainOk None)."""
    name = "level"
    l2 = _per_channel(l2_v)
    missing = dict(missing or {})
    if not l2 and not missing:
        return PathCheck(name, "not shown", "The full-scale output was not measured in this run.", {}).why("not-measured")
    earlier = _per_channel(earlier_v)
    now = l2 if now_l2_v is _SAME else _per_channel(now_l2_v)
    maker = float(maker_v) if maker_v is not None and maker_v > 0 else None
    figs: Dict[str, Any] = {"l2V": l2.get("L", l2.get("", next(iter(l2.values())))) if l2 else None}
    if maker is not None:
        figs["makerV"] = maker
    per: Dict[str, Dict[str, Any]] = {}
    parts, words, unjudged = [], [], []
    members: List[Tuple[str, str, Optional[str]]] = []           # (channel, word, reason) beside each word

    def add(ch: str, word: str, code: Optional[str]) -> None:
        words.append(word)
        members.append((ch or "LR", word, None if word == "confirmed" else code))
    worst_maker, worst_earlier = None, None
    for ch in [c for c in _PCM_CHANNELS if c in missing]:
        gone = bool(missing[ch])
        per[ch] = {"l2V": None, "seen": False, "gone": gone}
        add(ch, "failed" if gone else "cannot tell", "channel-gone" if gone else "channel-unseen")
        parts.append(f"{ch} not seen over the noise" + (", where it would stand well over it: that channel's output "
                                                         "is gone" if gone else ", and can't be judged"))
    for ch, v in l2.items():
        e = earlier.get(ch, earlier.get(""))
        if e is None and ch == "" and earlier:
            e = float(np.mean(list(earlier.values())))
        vn = v if now_l2_v is _SAME else now.get(ch, now.get(""))
        if vn is None and ch == "" and now:
            vn = min(now.values())
        info: Dict[str, Any] = {"l2V": v}
        said = []
        if vn is None and e is not None:
            # nothing of this run on the earlier run's basis: the earlier L2 was given but can't be held against it
            info.update(earlierV=e, earlierL2Missing=True)
            add(ch, "cannot tell", "no-l2-now")
            said.append(f"no L2 at L1 from this run ({now_why or 'no ladder, or none it gives'}) to hold against "
                        f"this DAC's earlier run's L2 {_X.num(e, 'V', n=4)}")
            e = None
        if maker is not None:
            d = _db(v / maker)
            ok = abs(d) <= LEVEL_CONFIRM_MAKER_DB
            info.update(makerDb=d, makerOk=bool(ok))
            add(ch, "confirmed" if ok else "failed", "level-moved")
            said.append(f"{_db2(d)} against the maker's {_X.num(maker, 'V')} "
                        f"({'within' if ok else 'outside'} {_X.db(LEVEL_CONFIRM_MAKER_DB)})")
            if worst_maker is None or abs(d) > abs(worst_maker):
                worst_maker = d
        if e is not None:
            d = _db(vn / e)
            ok, word, code = abs(d) <= LEVEL_CONFIRM_EARLIER_DB, _earlier_word(d), "in-doubt-band"
            unknown, across = (ranges or {}).get(ch, (None, ""))
            if word == "confirmed" and unknown:
                ok, word, code = None, "cannot tell", unknown
            info.update(earlierV=e, earlierDb=d, earlierOk=ok if ok is None else bool(ok))
            add(ch, word, "level-moved" if word == "failed" else code)
            what = "" if now_l2_v is _SAME else f"L2 at L1 {_X.num(vn, 'V', n=4)}, "
            if now_l2_v is not _SAME:
                info["nowL2V"] = vn
            said.append(f"{what}{_db2(d)} against this DAC's earlier run's {'L2 ' if what else ''}"
                        f"{_X.num(e, 'V', n=4)} ({_earlier_within(d)}"
                        f"{'; ' + across if across else ''})")
            if worst_earlier is None or abs(d) > abs(worst_earlier):
                worst_earlier = d
        g = (gains or {}).get(ch, (gains or {}).get(""))
        if g is not None and info.get("earlierL2Missing") is None:
            d = float(g[0]) - float(g[1])
            ok, word, code = abs(d) <= LEVEL_CONFIRM_EARLIER_DB, _earlier_word(d), "in-doubt-band"
            unknown, across = (gain_ranges or {}).get(ch, (None, ""))
            if word == "confirmed" and unknown:
                ok, word, code = None, "cannot tell", unknown
            info.update(gainDb=d, gainOk=ok if ok is None else bool(ok))
            add(ch, word, "level-moved" if word == "failed" else code)
            said.append(f"gain {_db2(d)} against the earlier run's {_X.num(float(g[1]), 'dB(V/FS)', n=4)} "
                        f"({_earlier_within(d)}{'; ' + across if across else ''})")
        per[ch] = info
        lead = f"{ch} " if ch else ""
        parts.append(f"{lead}{_X.num(v, 'V', n=4)}" + (": " + ", ".join(said) if said else ""))
        if not said:
            unjudged.append(len(parts) - 1)
    l1_moved = None
    if (l1s and None not in l1s and any("earlierOk" in i for i in per.values())
            and not any("gainOk" in i for i in per.values())
            and abs(float(l1s[0]) - float(l1s[1])) > L1_SAME_DB):
        # the same output at another L1: a gain change before a limit in the path, which the output at L1 does not show
        # [design 6.2, 9.1]; with no gain at a linear drive to hold against, "cannot tell"
        l1_moved = float(l1s[0]) - float(l1s[1])
        add("", "cannot tell", "l1-moved")
    if words and unjudged:
        # a channel held against nothing is not confirmed by the other channel's comparison [design 6.2, T14]
        add("", "not shown", "no-reference")
        for i in unjudged:
            parts[i] += ": no earlier run of this channel to hold it against"
    if any(ch for ch in per):
        figs["channels"] = per

    def all_ok(key: str) -> Optional[bool]:
        # over every channel: False where one is off, None (not known) where one was not compared, never True for it
        got = [i.get(key) for i in per.values()]
        return False if False in got else None if None in got else True
    if worst_maker is not None:
        figs.update(makerDb=worst_maker, makerOk=all_ok("makerOk"))
    if worst_earlier is not None:
        figs.update(earlierV=next((i["earlierV"] for i in per.values() if "earlierV" in i), None),
                    earlierDb=worst_earlier, earlierOk=all_ok("earlierOk"))
    head = "Full-scale output " + "; ".join(parts)
    if l1_moved is not None:
        figs.update(l1Dbfs=float(l1s[0]), earlierL1Dbfs=float(l1s[1]))
        head += (f"; but L1 is at {_X.db(float(l1s[0]), 'dBFS')} against the earlier run's "
                 f"{_X.db(float(l1s[1]), 'dBFS')}: the same output at another L1 is what a gain change before a limit "
                 f"in the path leaves, and no gain at a linear drive from the earlier run was given to show it")
    if not words:
        return PathCheck(name, "not shown",
                         f"{head}; no maker's figure and no earlier run to hold it against, so a volume control "
                         f"already in the path would not show.", figs).why("no-reference")
    w = _worst(words)
    if w == "failed":
        bal = len(per) == 2 and len({False not in (i.get("makerOk"), i.get("earlierOk"), i.get("gainOk"))
                                     and not i.get("gone")
                                     for i in per.values()}) == 2
        tail = (": a balance setting, or a level change on one channel, in the path." if bal else
                ": a volume or level change in the path.")
    elif w == "cannot tell":
        tail = ": a channel not seen can't be judged." if any(not i.get("gone", True) for i in per.values()
                                                             if i.get("seen") is False) else "."
    else:
        tail = "."
    return PathCheck(name, w, head + tail, figs).why(*check_why(w, members))


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] Word length, by the standard's method (the toggle)

def _usb_multiple(f: float, bin_hz: float) -> Optional[float]:
    """The multiple of the USB frame rate (1 kHz; 8 kHz's multiples are among them) that a line at f lies within a few
    bins (MAINS_CLEAR_BINS, [design 5.1]'s "a few") and USB_CLOCK_PPM of, or None [design 5.1, 8.3]."""
    step = float(_T.USB_FRAME_HZ[0])
    m = round(f / step) * step
    return m if m > 0 and abs(f - m) <= _usb_tol(m, _T.MAINS_CLEAR_BINS * bin_hz) else None


def _line_explains(m1: float, m2: float, d1: float, d2: float) -> bool:
    """Whether two toggles read at m1 then m2 (peak volts), each moved by up to d1, d2 (peak volts) of what is not the
    DAC's own (its noise and a line in the bin), may have fallen by TOGGLE_DROP_DB as the DAC played them: the falls
    the two could have had meet it. The program's own bound [design 8.3; design 0, rule 2]."""
    most = math.inf if m2 - d2 <= 0 else _db((m1 + d1) / (m2 - d2))
    least = -math.inf if m1 - d1 <= 0 else _db((m1 - d1) / (m2 + d2))
    return least <= TOGGLE_DROP_DB[1] and most >= TOGGLE_DROP_DB[0]


def wordlength_toggle(parts: Mapping[int, Part], bits: int, idle: Sequence[Part] = ()) -> PathCheck:
    """[AES17 6.7.3 b], the toggling LSB method: the toggle of bit n, n raised a bit at a time; a bit is in use when
    the tone falls by between TOGGLE_DROP_DB from the bit before. Departures from the clause, each the design's
    [design 6.2]: the drop must also be no more than 9 dB (the clause asks only that it be 3 dB or more); and the tone
    is read in one bin at a quarter of the rate, a narrow band labelled as such, where the clause names the standard
    band-pass filter [AES17 5.2.9] centred on half the folding frequency, so the reading carries that departure
    [design 10.1, the row for 5.2.9; design errata E4]. figures["bitsInUse"]: the bits shown in use (the kept word for
    a path that shortens it), counting a bit only where the noise also rules out a shorter word dithered [design 6.2];
    None when the toggles don't start at 12 bits or the 12-bit toggle is not seen. figures["bitsByCriterion"]: the bits
    in use by the clause's criterion alone, the toggles' fall; where it is more than bitsInUse, a path dithered to
    bitsInUse bits reads the same, and the word is not "confirmed".

    idle: the same check's toneless records (digital zero). The toggle's tone lies at a quarter of the rate, which at
    48 and 96 kHz is a multiple of a USB frame rate (12 kHz, 24 kHz), whose line is on a third clock and not the DAC's
    [design 8.3], and the clause's pattern can't be moved clear of it as [design 5.1] keeps averaged signals clear.
    Where the tone lies within a few bins and USB_CLOCK_PPM of such a multiple, the line there is read in the idle
    records (_usb_line), and a fall it and the noise can explain (_line_explains) is "cannot tell", never "failed", so
    the count by the clause's criterion is not taken past it; nor is a toggle credited that would not stand over its
    bin's noise with the line taken off, since the line could stand in for a bit that is not there. figures["usbLine"]
    and the detail say the toggle's bin may include that line. With no idle record the line is not read, and said so.

    figures["channelsPlayed"]: the channels the toggles drove; a count from one of them is that channel's, and the
    detail says the other was not played."""
    name = "word length (toggle)"
    keys = sorted(int(k) for k in parts)
    if not keys:
        return PathCheck(name, "not shown", f"No toggle was played: {NOT_MEASURED}.", {"bitsInUse": None})
    first = parts[keys[0]]
    words, shown, per = [], [], {}
    crits, by_crit = [], []
    doubted = False                      # a toggle a USB line could stand in for, on any channel: no count is found
    band = None
    usb_m, usb_db = None, {}             # the USB frame-rate multiple near the tone; the line read there, by channel
    for ch in _driven(first):
        # the count starts unknown: the clause first sets the word length to 12 bits [AES17 6.7.3 b], so a seen toggle
        # of bit 12 is the baseline, and each bit after it is credited only by its own drop from the bit before
        levels, slack, word, in_use, why = {}, {}, None, None, ""
        # [design 6.2; design 0, rule 2]: a toggle seen shows a bit kept only where the record's noise rules out a
        # shorter word dithered: TPDF dither keeps the toggles' mean, so a path that dithers to W bits shows every later
        # toggle falling by 6 dB in a narrow band, and only its noise, that of a W-bit dithered word at least, gives it
        # away. kept: the last bit so shown; dithered_at: the first toggle seen that such a dither explains
        kept, dithered_at, scale, noise = None, None, None, {}
        doubt = None                         # the first toggle a USB line could stand in for, in words
        fell = None                          # the last toggle seen to fall as it should, credited or not
        amps, sds, line_v = {}, {}, None     # each toggle's peak volts and its bin's noise (RMS); the USB line's volts
        if keys[0] != WORDLEN_FROM_BITS:               # over 12 or under it: either way no 12-bit baseline
            word, why = "not shown", (f"the toggles start at bit {keys[0]}, not at the {WORDLEN_FROM_BITS} bits the "
                                      f"method starts from")
        for i, k in enumerate(keys if word is None else ()):
            p = parts[k]
            ln = _main_line(p, ch)
            if ln is None:
                raise ValueError(f"the toggle of bit {k} carries no tone on {ch}")
            r = _Rec(p, ch)
            f = float(ln.freq)
            a = r.amp(f)
            seen = r.seen(f)
            band = band or {"hz": f, "binHz": r.bin_hz}
            if not i:
                # [design 8.3]: a USB frame-rate line in the toggle's bin, read where the check has no tone
                usb_m = _usb_multiple(f, r.bin_hz)
                if usb_m is not None:
                    got = [_usb_line(_Rec(q, ch), usb_m)[1] for q in idle if ch in _driven(q)]
                    line_v = max(got) if got else None
            amps[k], sds[k] = a, math.sqrt(max(r.noise(f), 0.0))
            levels[k] = _db(a) if a > 0 else None
            if i and k != keys[i - 1] + 1:
                word, why = "not shown", f"bit {keys[i - 1] + 1} was not played"
                break
            slack[k] = r.level_slack_db(f) if seen else math.inf
            if not seen:
                # gone only where the toggle would stand well clear of the noise (LINE_GONE_DB): near the
                # threshold a line that is there reads under it about half the time [design T14]
                expect = (10 ** (levels[keys[i - 1]] / 20.0) / 2.0) if i else None
                if expect is not None and r.would_see(expect, f, LINE_GONE_DB):
                    word, why = "failed", f"the toggle of bit {k} is gone where it should stand over the noise"
                    if _usb_explains(keys[i - 1], k, amps, sds, line_v):
                        word, why = "cannot tell", why + _usb_words(usb_m, line_v, scale)
                else:
                    word, why = "cannot tell", f"the toggle of bit {k} is under the DAC's noise"
                break
            if not i:
                scale = a / float(ln.amp)                  # peak volts of full scale, from the 12-bit toggle
            if i:
                drop = levels[keys[i - 1]] - levels[k]
                if not TOGGLE_DROP_DB[0] <= drop <= TOGGLE_DROP_DB[1]:
                    # outside 3 to 9 dB by more than noise could have moved the two levels: failed; else unsure
                    room = slack[keys[i - 1]] + slack[k]
                    beyond = TOGGLE_DROP_DB[0] - drop if drop < TOGGLE_DROP_DB[0] else drop - TOGGLE_DROP_DB[1]
                    said = (f"the toggle of bit {k} falls {_X.db(drop)} from bit {k - 1}'s, outside "
                            f"{_X.num(TOGGLE_DROP_DB[0])} to {_X.db(TOGGLE_DROP_DB[1])}")
                    if beyond > room and _usb_explains(keys[i - 1], k, amps, sds, line_v):
                        word, why = "cannot tell", said + _usb_words(usb_m, line_v, scale)
                    elif beyond > room:
                        word, why = "failed", said
                    else:
                        word, why = "cannot tell", said + ", by less than the DAC's noise could move it"
                    break
            # [design 8.3; design 0, rule 2]: the line at its worst, in phase with the toggle
            if line_v and not r.would_see(a - line_v, f):
                lv = f" ({_X.db(_db(line_v / scale), 'dBFS')} where the check plays no tone)" if scale else ""
                doubt = doubt or (f"the toggle of bit {k} is not clearly above the USB frame-rate line at "
                                  f"{_hz(usb_m or 0.0)}{lv} in the same bin. That line does not come from the DAC and "
                                  f"could look like the toggle")
            fell = k
            if i and dithered_at is None and scale:
                noise[k] = _toggle_noise_dbfs(r, f, scale)
            if doubt:
                continue                # not credited, nor any after it; a later toggle that fails still fails the check
            if i:
                if dithered_at is None and scale:
                    if noise[k] >= _dithered_word_dbfs(k - 1, int(p.spec.rate)) - DITHER16_MARGIN_DB:
                        dithered_at = k
            in_use = k
            if dithered_at is None:
                kept = k
        if doubt and word != "failed":
            word, why = "cannot tell", doubt
        doubted = doubted or doubt is not None
        if word is None:
            word = "confirmed" if keys[-1] >= bits else "not shown"
            why = "" if word == "confirmed" else f"the toggles stop at bit {keys[-1]} of {bits}"
        # the word and the count by the clause's criterion alone, the toggles' fall [AES17 6.7.3 b; design 6.2]
        crits.append(word)
        by_crit.append(in_use)
        # a later toggle that fails leaves the dither's ambiguity standing: the path fails, but the bits shown kept are
        # still only those before the toggles the dither explains [design 6.2; design 0, rule 2]
        if dithered_at is not None:
            w_bits = dithered_at - 1
            dw = (f"the toggles past bit {w_bits} are seen (to bit {in_use}), but the noise of bit {dithered_at}'s "
                  f"record, {_X.db(noise[dithered_at], 'dBFS')} in 20 Hz to 20 kHz, is within "
                  f"{_X.num(DITHER16_MARGIN_DB, 'dB')} of that of a {w_bits}-bit word with TPDF dither "
                  f"({_X.db(_dithered_word_dbfs(w_bits, int(first.spec.rate)), 'dBFS')}) or above it: a path that "
                  f"dithers to {w_bits} bits keeps the toggles' mean and reads the same")
            why = dw + (f"; and {why}" if why else "")
            if word == "confirmed":
                word = "cannot tell"
        words.append(word)
        # the bits shown kept; where a shorter word's dither explains the later toggles, the last bit before them
        shown.append(in_use if dithered_at is None else kept)
        per[ch] = {"bitsInUse": shown[-1], "bitsByCriterion": in_use, "lastToggleSeen": fell, "word": word,
                   "why": why,
                   "levelsDb": {str(k): v for k, v in levels.items()},
                   "noiseDbfs": {str(k): v for k, v in noise.items()}, "ditheredFrom": dithered_at}
        if usb_m is not None:
            usb_db[ch] = _db(line_v / scale) if line_v and scale else None
            per[ch]["usbLineDbfs"] = usb_db[ch]
    word = _worst(words)
    bits_in_use = min(shown) if shown and None not in shown else None
    last_seen = [per[c]["lastToggleSeen"] for c in per]
    # the smallest count is the path's word length only where every channel's count is the length found; beside a
    # channel whose count is only what was shown before the noise or the last toggle, it is a lower bound
    # [AES17 6.7.3 b, 3.7, 5.1.3; design errata E8]
    # [design 6.2]: nor where a channel's later toggles are what a shorter word's dither explains
    found = (bits_in_use is not None and not doubted and all(w in ("confirmed", "failed") for w in words)
             and all(per[c]["ditheredFrom"] is None for c in per))
    # [AES17 6.7.3 b; design 6.2]: the count by the clause's criterion, found on the same terms but for the dither's
    # ambiguity, which the width the noise proves (bitsInUse) beside it states; never a dash for that ambiguity alone
    by_criterion = min(by_crit) if by_crit and None not in by_crit else None
    criterion_found = by_criterion is not None and not doubted and all(w in ("confirmed", "failed") for w in crits)
    narrow = (f"one bin of {_X.num(band['binHz'], 'Hz')} at {_hz(band['hz'])}" if band else "one bin at the tone")
    figs = {"bitsInUse": bits_in_use, "bitsInUseFound": found, "bitsByCriterion": by_criterion,
            "bitsByCriterionFound": criterion_found, "bits": int(bits), "channels": per, "channelsPlayed": list(per),
            "lastToggleSeen": min(last_seen) if last_seen and None not in last_seen else None,
            "band": f"narrow band: {narrow}",
            "departure": "AES17 5.2.9: read in a narrow band at the tone, not through the standard's band-pass filter"}
    usb_w = ""
    if usb_m is not None:
        read = [v for v in usb_db.values() if v is not None]
        figs["usbLine"] = {"hz": usb_m, "dbfs": max(read) if read else None, "read": bool(read)}
        figs["usbNote"] = (f"the toggle's bin may include the USB frame-rate line at {_hz(usb_m)} (8.3)"
                           + (f", read at {_X.db(max(read), 'dBFS')} where the check plays no tone" if read else
                              ", not read: no toneless record was played with the toggles"))
        usb_w = f" {figs['usbNote'][:1].upper()}{figs['usbNote'][1:]}."
    distinct = list(dict.fromkeys(per[c]["why"] for c in per if per[c]["why"]))
    whys = (distinct[0] if len(distinct) == 1 else
            "; ".join(f"{c}: {per[c]['why']}" for c in per if per[c]["why"]))
    if word == "confirmed":
        detail = (f"Every bit from {keys[0]} to {bits} is in use: each toggle falls by about 6 dB from the one before, "
                  f"over noise lower than any shorter word's with TPDF dither (read in {narrow}).")
    elif bits_in_use is None:
        detail = f"No bits shown in use of {bits}: {whys} (read in {narrow})."
    elif word == "failed" and found:
        detail = f"{bits_in_use} bits in use of {bits}: {whys} (read in {narrow})."
    elif criterion_found and by_criterion > bits_in_use:
        detail = (f"{by_criterion} bits in use of {bits} by the standard's criterion, each toggle falling by about "
                  f"6 dB from the one before; the noise proves {bits_in_use} of them kept: {whys} (read in {narrow}).")
    elif word == "failed":
        detail = (f"At least {bits_in_use} of {bits} bits are in use. More could not be confirmed on every channel: "
                  f"{whys} (read in {narrow}).")
    else:
        detail = f"{bits_in_use} bits shown in use of {bits}; beyond that {whys} (read in {narrow})."
    if len(per) == 1:
        one = next(iter(per))
        detail += f" The toggles were played on channel {one} only. Channel {'R' if one == 'L' else 'L'} was not tested."
    return PathCheck(name, word, detail + usb_w, figs)


def _usb_explains(k1: int, k2: int, amps: Mapping[int, float], sds: Mapping[int, float],
                  line_v: Optional[float]) -> bool:
    """Whether the USB frame-rate line read beside the toggles (line_v, peak volts; None: none read), with each bin's
    noise (NOISE_K times its RMS), can explain the fall from toggle k1 to toggle k2 (_line_explains) [design 8.3]."""
    if not line_v:
        return False
    return _line_explains(amps[k1], amps[k2], NOISE_K * sds[k1] + line_v, NOISE_K * sds[k2] + line_v)


def _usb_words(usb_m: Optional[float], line_v: Optional[float], scale: Optional[float]) -> str:
    """The words after a fall the USB frame-rate line can explain."""
    lv = f" ({_X.db(_db(line_v / scale), 'dBFS')} where the check plays no tone)" if line_v and scale else ""
    return (f", by less than the USB frame-rate line at {_hz(usb_m or 0.0)}{lv} in the toggle's bin, not the DAC's "
            f"own (8.3), could move it")


def _dithered_word_dbfs(word: int, rate: int) -> float:
    """The idle noise of a TPDF-dithered word of `word` bits in 20 Hz to 20 kHz, dBFS: _l16_dbfs's 16-bit figure moved
    by 20 lg 2 dB a bit (6.02 N - 3.01 dB under full scale to half the rate [design Appendix B])."""
    return _l16_dbfs(rate) - 20.0 * math.log10(2.0) * (int(word) - 16)


def _toggle_noise_dbfs(r: "_Rec", f: float, scale: float) -> float:
    """A toggle record's noise in 20 Hz to 20 kHz, dBFS (re a full-scale sine of `scale` peak volts), the toggle's line
    left out (its pattern 1, 1, 0, 0 has no other line in the band)."""
    pn = r.band_power(20.0, min(_T.UPPER_BAND_EDGE_HZ, r.fs / 2.0), [f])
    return 10.0 * math.log10(max(pn, 1e-300) / (scale * scale / 2.0))


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] Word length, a second way (the sub-LSB tone)

def _sub_way(part: Part, fs_v: Optional[float], ch: Optional[str] = None,
             unplaced: Tuple[str, str] = ("", "")) -> Dict[str, Any]:
    """What the sub-LSB tone came out as on channel ch (the first driven when None): "clean", "square", "dithered",
    "gone" or "under the noise" (the outcomes of [design 6.2]'s second way, from its review J; the program's own reading
    of them). unplaced: (the reason's code, words) where fs_v could not be put on this capture's input range (_saved_on):
    the tone's level is then as read, and not shown to be right."""
    ch = _channel_of(part, ch)
    ln = _main_line(part, ch)
    if ln is None:
        raise ValueError("the sub-LSB part carries no tone")
    r = _Rec(part, ch)
    f, sent = float(ln.freq), float(ln.amp)
    out: Dict[str, Any] = {"sentDbfs": _db(sent), "toneHz": f}
    a = r.amp(f)
    if r.seen(f):
        h3 = r.amp(3.0 * f)
        third = _db(h3 / a) if h3 > 0 else -math.inf
        out["thirdDbc"] = third
        if fs_v:
            out["toneDbfs"] = _db(a / (fs_v * math.sqrt(2.0)))
        if r.seen(3.0 * f) and abs(third - SQUARE_THIRD_DBC) <= SQUARE_TOL_DB:
            out["way"] = "square"
            return out
        # "clean" means no harmonics: a path that keeps fewer than 24 bits (19 to 22, by any rule) leaves the tone
        # there but distorted. A harmonic well clear of the noise is that; one just over it is "cannot tell".
        harm, limits = {}, {}
        for h in range(2, HARMONICS_READ + 1):
            fh = h * f
            if fh >= min(r.fs / 2.0, _T.UPPER_BAND_EDGE_HZ):
                break
            if r.seen(fh):
                harm[h] = r.over_noise_db(fh)
            elif 0 < r.noise(fh) < math.inf:
                # a harmonic not seen is under the level that would have stood LINE_SEEN_DB over its bin's noise
                limits[h] = LINE_SEEN_DB + 10.0 * math.log10(r.noise(fh) / (a * a))
        out["harmonicsOverNoiseDb"] = {str(h): v for h, v in harm.items()}
        out["harmonicLimitsDbc"] = {str(h): v for h, v in limits.items()}
        out["harmonicsDbc"] = {str(h): _db(r.amp(h * f) / a) for h in harm}
        lines = [h * f for h in range(1, HARMONICS_READ + 1)]
        pn = r.band_power(20.0, min(_T.UPPER_BAND_EDGE_HZ, r.fs / 2.0), lines)
        noise = _db(sent) + 10.0 * math.log10(max(pn, 1e-300) / (a * a / 2.0)) if pn > 0 else -math.inf
        out["noiseDbfs"] = noise
        out["l16Dbfs"] = _l16_dbfs(int(part.spec.rate))
        if any(v >= LINE_GONE_DB for v in harm.values()):
            out["way"] = "distorted"
        elif harm:
            out["way"] = "faint harmonics"
        elif noise >= out["l16Dbfs"] - DITHER16_MARGIN_DB:
            out["way"] = "dithered"
        elif "toneDbfs" in out and abs(out["toneDbfs"] - out["sentDbfs"]) > INTACT_TOL_DB:
            # clean at -110 dBFS [design 6.2]: a tone moved from its level by more than noise could move it is not
            # clean
            far = abs(out["toneDbfs"] - out["sentDbfs"]) - INTACT_TOL_DB > r.level_slack_db(f)
            out["way"] = "wrong level" if far else "level unsure"
        else:
            # "clean" is at its level too: a channel with no full scale of its own has none to be held against, nor has one
            # whose full scale was read on another range, the step between them not known
            out["way"] = "clean" if "toneDbfs" in out and not unplaced[0] else "level not known"
            if "toneDbfs" in out and unplaced[0]:
                out.update(rangeWhy=unplaced[0], why=unplaced[1])
        return out
    if fs_v:
        # gone only where the tone would stand well clear of the noise; nearer, "under the noise" [design T14]
        out["way"] = "gone" if r.would_see(sent * fs_v * math.sqrt(2.0), f, LINE_GONE_DB) else "under the noise"
    else:
        out["way"] = "under the noise"
        out["why"] = "the DAC's full-scale output is not known, so the tone's place against the noise is not known"
    return out


def _sublsb(part: Part, full_scale_v: Optional[float | Mapping[str, Optional[float]]] = None,
            unplaced: Optional[Mapping[str, Tuple[str, str]]] = None) -> PathCheck:
    """[design 6.2]'s second way on every driven channel: a fault confined to one channel is that channel's verdict,
    and the check confirms only where every driven channel does (_each_channel). full_scale_v: one figure for every
    channel, or {channel: volts}, each channel's own (a balance moves one channel only [design 6.1, 13.1]). unplaced: by
    channel, _sub_way's."""
    def own(ch: str) -> Optional[float]:
        return full_scale_v.get(ch) if isinstance(full_scale_v, Mapping) else full_scale_v
    return _each_channel([(ch, _sublsb_ch(part, own(ch), ch, (unplaced or {}).get(ch, ("", "")))) for ch in _driven(part)])


def _sublsb_ch(part: Part, full_scale_v: Optional[float], ch: str, unplaced: Tuple[str, str] = ("", "")) -> PathCheck:
    name = "word length (sub-LSB tone)"
    w = _sub_way(part, full_scale_v, ch, unplaced)
    way = w["way"]
    sent = _X.db(w["sentDbfs"], "dBFS")
    if way == "clean":
        # [design 6.2] reads a clean tone as a true 24-bit path; the tone alone does not show that. A path that dithers
        # to a shorter word keeps the tone at its level with no harmonics (TPDF dither keeps the signal's mean), and
        # its noise, for 20 bits 24 dB under a 16-bit word's [design Appendix B], is no higher than a good DAC's own;
        # rounding in the last bit or two leaves harmonics under any DAC's noise. So the check says what it saw and no
        # word length, and never "confirmed" (the program's own reading)
        out = f" came out at {_X.db(w['toneDbfs'], 'dBFS')}"
        lim = w.get("harmonicLimitsDbc") or {}
        # an upper bound, rounded up so that it holds its figure (-24.6 dBc reads "under -24 dBc")
        under = (f" (each under {_X.num(max(lim.values()), 'dBc', n=2, toward=_X.TOWARD['<'])})" if lim else "")
        # what the tone did show, and what it can't [design 6.2, Appendix B]: a path that rounds, floors or truncates
        # toward zero to a short word leaves it gone, a square wave or distorted, and one that dithers to W bits has
        # noise of a W-bit word with TPDF dither at least; the longest such word the noise rules out, by the margin the
        # toggle uses (DITHER16_MARGIN_DB; the program's own reading), each bit 20 lg 2 dB under the 16-bit word's
        # (_dithered_word_dbfs)
        step = 20.0 * math.log10(2.0)
        ruled = 16
        while (ruled + 1 < SUBLSB_BITS
               and w["noiseDbfs"] < w["l16Dbfs"] - step * (ruled + 1 - 16) - DITHER16_MARGIN_DB):
            ruled += 1
        w = dict(w, ditherRuledOutToBits=ruled)
        longer = ("a path that dithers to a longer word, its noise under this, or shortens the word by a bit or two "
                  "by any rule, its harmonics under the noise" if ruled + 1 < SUBLSB_BITS else
                  "a path that shortens the word by a bit or two by any rule, its harmonics under the noise")
        return PathCheck(name, "cannot tell",
                         f"The sub-LSB tone sent at {sent}{out} with no harmonic over the noise{under}, the noise at "
                         f"{_X.db(w['noiseDbfs'], 'dBFS')} in the band. That shows the path does not round, floor or "
                         f"truncate toward zero to a short word (the tone would be gone, a square wave or distorted), "
                         f"nor dither to 16 bits: the noise is under that of a 16-bit word with TPDF dither "
                         f"({_X.db(w['l16Dbfs'], 'dBFS')}), and of any word of {ruled} bits or fewer so dithered. "
                         f"It can't show {longer}: that reads the same, so the tone does not show that every bit is "
                         f"kept.", w)
    if way == "level not known":
        return PathCheck(name, "cannot tell",
                         f"The sub-LSB tone sent at {sent} came through with no harmonic above the noise, but its level "
                         f"can't be checked: "
                         + (w["why"] if "why" in w else "this channel's own full-scale output is not known in this run") + ".", w)
    if way == "square":
        lvl = f" near {_X.db(w['toneDbfs'], 'dBFS')}" if "toneDbfs" in w else ""
        return PathCheck(name, "failed",
                         f"The sub-LSB tone came out as a square wave{lvl}, its third harmonic "
                         f"{_X.db(-w['thirdDbc'])} lower: the path floors to a shorter word.", w)
    if way in ("distorted", "faint harmonics"):
        each = ", ".join(f"{_ordinal(int(h))} {_X.db(w['harmonicsDbc'][h], 'dBc')} "
                         f"({_X.db(w['harmonicsOverNoiseDb'][h])} over the noise)" for h in w["harmonicsDbc"])
        if way == "distorted":
            return PathCheck(name, "failed",
                             f"The sub-LSB tone at {sent} comes out distorted: the path keeps fewer than 24 bits "
                             f"(harmonics {each}).", w)
        return PathCheck(name, "cannot tell",
                         f"The sub-LSB tone at {sent} came through with harmonics just over the noise ({each}): a "
                         f"path that keeps a little under 24 bits, or the noise.", w)
    if way in ("wrong level", "level unsure"):
        lvl = (f"The sub-LSB tone came out at {_X.db(w['toneDbfs'], 'dBFS')}, not at the {sent} it was sent at "
               f"(within {_X.db(INTACT_TOL_DB)})")
        if way == "wrong level":
            return PathCheck(name, "failed", lvl + ": the path changes the lowest bits.", w)
        return PathCheck(name, "cannot tell", lvl + ", by less than the noise could move it.", w)
    if way == "gone":
        return PathCheck(name, "failed",
                         f"The sub-LSB tone at {sent} is gone where it would stand well over the noise: the path "
                         f"rounds, or truncates toward zero, to a shorter word.", w)
    if way == "dithered":
        return PathCheck(name, "cannot tell",
                         f"The sub-LSB tone is present with the idle noise at {_X.db(w['noiseDbfs'], 'dBFS')}, the "
                         f"level of a 16-bit dithered word ({_X.db(w['l16Dbfs'], 'dBFS')}): reduced with dither, or "
                         f"the DAC's own noise is that high.", dict(w, way="reduced with dither"))
    return PathCheck(name, "cannot tell", f"The sub-LSB tone at {sent} can't be seen over the noise"
                     + (f": {w['why']}." if "why" in w else "."), w)


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] Word length, a third way ([design Appendix B]'s table as a decision)

def _harmonics(r: _Rec, f: float, scale: Optional[float]) -> Dict[int, Optional[float]]:
    """The harmonics 2..HARMONICS_READ seen, with their levels in dBFS when a scale (peak volts of full scale) is
    known."""
    out = {}
    for h in range(2, HARMONICS_READ + 1):
        fh = h * f
        if fh >= min(r.fs / 2.0, _T.UPPER_BAND_EDGE_HZ * 2):
            break
        if r.seen(fh):
            out[h] = _db(r.amp(fh) / scale) if scale else None
    return out


def _parity(h: Mapping[int, Any]) -> str:
    even = any(k % 2 == 0 for k in h)
    odd = any(k % 2 == 1 for k in h)
    return "both" if even and odd else "even" if even else "odd" if odd else "none"


def _lowbits_way(part: Part, scale: Optional[float], ch: Optional[str] = None) -> Dict[str, Any]:
    ch = _channel_of(part, ch)
    ln = _main_line(part, ch)
    if ln is None:
        raise ValueError("the low-bits part carries no tone")
    r = _Rec(part, ch)
    f, sent = float(ln.freq), float(ln.amp)
    out: Dict[str, Any] = {"toneHz": f}
    if not r.seen(f):
        # silence only where the sine would stand well clear of the noise (LINE_GONE_DB), as for the sub-LSB tone
        if scale and not r.would_see(sent * scale, f, LINE_GONE_DB):
            out["way"] = "under the noise"
        else:
            out["way"] = "silence"
        return out
    a = r.amp(f)
    # harmonics counted only where they stand over the noise: a weak sine's harmonic bins hold noise alone
    harm = max((r.amp(h * f) for h in range(2, 6) if r.seen(h * f)), default=0.0)
    out["harmonicDbc"] = _db(harm / a) if harm > 0 else -math.inf
    if scale:
        out["levelDbReSent"] = _db(a / (sent * scale))
    if out["harmonicDbc"] >= PULSE_HARMONIC_DBC:
        out["way"] = "pulses"
    elif scale and abs(out["levelDbReSent"]) <= INTACT_TOL_DB:
        out["way"] = "intact"
    elif scale:
        out["way"] = "pulses"
    else:
        out["way"] = "intact"
    return out


_SUB_DITHERED = "reduced with dither"   # [design 6.2]'s outcome of the second way, as the third way records it

SUBLSB_BITS = 24               # [design 5.3, 6.2]: the sub-LSB tone is defined at 24 bits (dac.signals.exact's
                               # "sublsb")


def dither_way(n1: Optional[Part], n: Optional[Part], lowbits_offset: Optional[Part], lowbits_plain: Optional[Part],
               sub: Optional[Part], *, full_scale_v: Optional[float | Mapping[str, Optional[float]]] = None,
               stream_bits: Optional[int] = None) -> PathCheck:
    """The third way of [design 6.2], [design Appendix B] read as a decision (the program's own; the signals are
    [Dunn AN-5 pp. 124-125, 137]'s): the tone dithered for N + 1 bits (n1) against the same tone
    dithered for N (n): which harmonics appear, even or odd, and whether its level moves; whether each member of the
    low-bits pair comes out as silence or pulses; whether the sub-LSB tone survives as a square wave. figures["rule"]
    is the one rule of dac.dither.RULES all of them agree with, or None. Read with many averages: the parts' grid
    records hold whole periods, so every line is read coherently in one bin. stream_bits: the word length of the
    stream the parts were played in; where it leaves no room for the test (a 16-bit stream can't carry the 17-bit
    word that asks whether all 16 bits are kept, and no sub-LSB tone), "cannot tell" says so and what would show it,
    and nothing is made up. Read on every driven channel, and joined as _each_channel does: a path that rounds one
    channel alone fails, and "confirmed" needs both. full_scale_v: one figure for every channel, or {channel: volts},
    each channel's own (a balance moves one channel only [design 6.1, 13.1]), or {channel: {part's name: volts}}, each on
    the input range that part was read on."""
    given = [p for p in (n1, n, lowbits_offset, lowbits_plain, sub) if p is not None]
    chans = [c for c in _PCM_CHANNELS if any(c in _driven(p) for p in given)] or [_PCM_CHANNELS[0]]
    own = full_scale_v if isinstance(full_scale_v, Mapping) else dict.fromkeys(chans, full_scale_v)
    return _each_channel([(ch, _dither_way_ch(n1, n, lowbits_offset, lowbits_plain, sub, own.get(ch), stream_bits, ch))
                          for ch in chans])


def _dither_way_ch(n1: Optional[Part], n: Optional[Part], lowbits_offset: Optional[Part],
                   lowbits_plain: Optional[Part], sub: Optional[Part],
                   full_scale_v: Optional[float | Mapping[str, float]],
                   stream_bits: Optional[int], ch: str) -> PathCheck:
    """dither_way on channel ch. A signal not played on ch is not read for it: another channel's evidence is never
    credited to ch."""
    name = "word length (dither)"
    n1, n, lowbits_offset, lowbits_plain, sub = (p if p is not None and ch in _driven(p) else None
                                                 for p in (n1, n, lowbits_offset, lowbits_plain, sub))
    figs: Dict[str, Any] = {"rule": None}
    scale = None
    if n is not None:
        ln = _main_line(n, _channel_of(n, ch))
        r = _Rec(n, _channel_of(n, ch))
        if ln is not None and r.seen(float(ln.freq)):
            scale = r.amp(float(ln.freq)) / float(ln.amp)
            figs["nHarmonics"] = sorted(_harmonics(r, float(ln.freq), scale))
            figs["nToneDbfs"] = _db(float(ln.amp))

    def scale_of(p: Part) -> Optional[float]:
        """Peak volts of full scale for a signal: by the N-bit tone of this check, else as given for that part."""
        v = full_scale_v.get(p.name) if isinstance(full_scale_v, Mapping) else full_scale_v
        return scale if scale is not None else v * math.sqrt(2.0) if v else None
    feats: Dict[str, Any] = {}
    nb = None
    if n1 is not None:
        c1 = _channel_of(n1, ch)
        ln = _main_line(n1, c1)
        r = _Rec(n1, c1)
        nb = n1.spec.p("n_bits", n1.spec.bits)
        if ln is not None and r.seen(float(ln.freq)):
            f = float(ln.freq)
            to = scale_of(n1)
            h = _harmonics(r, f, to)
            figs["harmonics"] = {str(k): v for k, v in h.items()}
            feats["harmonics"] = _parity(h)
            if to:
                feats["shift"] = _db(r.amp(f) / (float(ln.amp) * to))
    if lowbits_offset is not None:
        w = _lowbits_way(lowbits_offset, scale_of(lowbits_offset), ch)
        figs["offset"] = w
        if w["way"] in ("silence", "pulses", "intact"):
            feats["offset"] = w["way"]
    if lowbits_plain is not None:
        w = _lowbits_way(lowbits_plain, scale_of(lowbits_plain), ch)
        figs["plain"] = w
        if w["way"] in ("silence", "pulses", "intact"):
            feats["plain"] = w["way"]
    if sub is not None:
        to = scale_of(sub)
        w = _sub_way(sub, to / math.sqrt(2.0) if to else None, ch)
        figs["sublsb"] = w
        # [design 6.2]: present over the idle noise of a 16-bit dithered word is "reduced with dither", its own outcome:
        # not "present", which no shortening of the word explains
        got = {"square": "square", "gone": "gone", "clean": "present", "dithered": _SUB_DITHERED}.get(w["way"])
        if got is not None:
            feats["sublsb"] = got
    figs["seen"] = dict(feats)
    # a sub-LSB tone over a 16-bit dither's noise tells no rule of Appendix B apart (each row has it square or gone, or
    # present over a low noise) and shows no word kept: it is left out of the match and of what is known
    dithered = feats.get("sublsb") == _SUB_DITHERED

    table = _B["truncation"]
    matches = []
    for rule in _D.RULES:
        row = table[rule]
        ok = True
        for key, want in (("harmonics", row["harmonics"]), ("offset", row["offset"]), ("plain", row["plain"]),
                          ("sublsb", row["sublsb"])):
            if key in feats and feats[key] != want and not (key == "sublsb" and dithered):
                ok = False
        if "shift" in feats and abs(feats["shift"] - row["tone_shift_db"]) > TONE_SHIFT_TOL_DB:
            ok = False
        if ok:
            matches.append(rule)
    read_all = set(feats) >= {"harmonics", "shift", "offset", "plain", "sublsb"}
    known = read_all and not dithered
    figs["matches"] = matches
    nw = f"{nb}" if nb is not None else "N"
    seen_words = _dither_words(feats, figs)
    if known and len(matches) == 1:
        rule = matches[0]
        figs["rule"] = rule
        return PathCheck(name, "failed",
                         f"The path keeps {nw} bits by the rule “{_D.RULE_WORDS[rule]}” (Appendix B): {seen_words}.",
                         figs)
    if (feats.get("harmonics") == "none" and "shift" in feats and abs(feats["shift"]) <= TONE_SHIFT_TOL_DB
            and feats.get("offset") == "intact" and feats.get("plain") == "intact"
            and feats.get("sublsb") == "present"):
        return PathCheck(name, "confirmed",
                         f"No rounding to {nw} bits shown: {seen_words}.", figs)
    why = ("some signals could not be read" if not read_all else
           "the signals agree with no rule of Appendix B" if not matches else
           f"they agree with more than one rule ({', '.join(_D.RULE_WORDS[m] for m in matches)})")
    if not read_all:
        room = _no_room(n1, sub, stream_bits)
        if room:
            figs["noRoom"] = True
            why = room
    if dithered:
        # [design 6.2], the second way's "reduced with dither": dither keeps the mean of every signal, so a path that
        # dithers to a shorter word leaves the tone, its level and the low-bits pair as they were, and only the noise
        # shows it; a DAC whose own noise is that high reads the same
        sw = figs["sublsb"]
        figs["ditherFloor"] = True
        floor_w = (f"the sub-LSB tone sits over idle noise at {_X.db(sw['noiseDbfs'], 'dBFS')}, the level of a 16-bit "
                   f"dithered word ({_X.db(sw['l16Dbfs'], 'dBFS')}): a path that dithers to a shorter word keeps the "
                   f"other signals' mean levels and reads the same as one that keeps every bit, or the DAC's own noise "
                   f"is that high, and the two can't be told apart")
        why = floor_w if read_all else f"{floor_w}; and {why}"
    return PathCheck(name, "cannot tell", f"{seen_words}; {why}.", figs)


def _nth(n: int) -> str:
    """17th, 21st, 22nd, 23rd."""
    n = int(n)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _no_room(n1: Optional[Part], sub: Optional[Part], stream_bits: Optional[int]) -> Optional[str]:
    """Why a stream of stream_bits can't carry [design 6.2]'s third way in full, in words, or None where it can (or the
    word length is not known). The test needs a tone dithered for one bit more than the word it asks about: in a stream
    of B bits the most it can ask is whether the path keeps B - 1, and the sub-LSB tone needs 24 bits."""
    if not stream_bits:
        return None
    b = int(stream_bits)
    full = n1 is not None and int(n1.spec.bits) >= b
    no_sub = sub is None and b < SUBLSB_BITS
    if not (full or no_sub):
        return None
    out = []
    if full:
        out.append(f"a {b}-bit stream can't carry this test: it needs a tone dithered for one bit more than the word "
                   f"it asks about, and this stream has no room for a {_nth(b + 1)} bit, so these signals ask only whether "
                   f"the path keeps {int(n1.spec.p('n_bits', b - 1))} bits")
    if no_sub:
        out.append(f"{'and ' if full else ''}the sub-LSB tone is defined at {SUBLSB_BITS} bits"
                   f"{'' if full else f' and a {b}-bit stream has no room for it'}")
    return (", ".join(out) + f". Whether the path keeps all {b} bits is shown by the same check on a {SUBLSB_BITS}-bit "
            f"stream, or by the toggle check (word length (toggle)), which reads every bit to the stream's last")


def _dither_words(feats: Dict[str, Any], figs: Dict[str, Any]) -> str:
    out = []
    h = feats.get("harmonics")
    if h is not None:
        levels = figs.get("harmonics", {})
        each = ", ".join(f"{k}: {_X.db(v, 'dBFS')}" if v is not None else str(k) for k, v in levels.items())
        out.append("the N + 1 tone shows no harmonics" if h == "none" else
                   f"the N + 1 tone shows {h} harmonics ({each})")
    if "shift" in feats:
        out.append(f"its level {_X.db(feats['shift'], signed=True)} against the N-bit tone's")
    if "offset" in feats:
        out.append(f"the low-bits sine on its offset: {feats['offset']}")
    if "plain" in feats:
        out.append(f"with no offset: {feats['plain']}")
    if "sublsb" in feats:
        out.append(f"the sub-LSB tone: {'a square wave' if feats['sublsb'] == 'square' else feats['sublsb']}")
    if figs.get("nHarmonics"):
        out.append(f"the N-bit tone shows harmonics {figs['nHarmonics']}")
    return "; ".join(out) if out else "nothing could be read"


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] Dropouts and data errors

def predictor(x: np.ndarray, *, times: float = PREDICT_TIMES) -> Dict[str, Any]:
    """[design 6.2]: each sample of a sine follows from the two before, x[n] = c x[n-1] - x[n-2] with c = 2 cos(w)
    (the sine's recurrence, a textbook identity), the predictor of the open-source analyzer Phonalyser that the design
    cites (no publication; [design 18]). c is fitted by least squares (so no clock is needed); a splice of a few
    samples shows as a residual spike far over the residual's median absolute deviation (the threshold the program's
    own, PREDICT_TIMES). {"flagged": [sample index, ...], "spikeTimes",
    "residualSd" (robust), "c"}."""
    x = np.asarray(x, dtype=np.float64)
    if len(x) < 16:
        raise ValueError("the predictor needs at least 16 samples")
    a, b, m = x[2:], x[:-2], x[1:-1]
    den = float(np.dot(m, m))
    c = float(np.dot(a + b, m) / den) if den > 0 else 2.0
    e = a + b - c * m
    med = float(np.median(e))
    sd = _PREDICT_SD * float(np.median(np.abs(e - med)))
    dev = np.abs(e - med)
    if sd <= 0:
        flagged = np.nonzero(dev > 0)[0]
    else:
        flagged = np.nonzero(dev > times * sd)[0]
    peak = float(np.max(dev) / sd) if sd > 0 else (math.inf if np.any(dev > 0) else 0.0)
    return {"flagged": [int(i) + 2 for i in flagged[:64]], "count": int(len(flagged)), "residualSd": sd, "c": c,
            "peakTimes": peak}


def one_frame_spike(freq: float, rate: float, fs: float) -> float:
    """The predictor's smallest residual spike, per volt of the tone's peak, from one frame repeated (or dropped) at
    `rate` in a tone at `freq`, captured at `fs`: the least over where in the tone's cycle the slip lands and where
    the capture's samples fall. A slip where the sine is steepest is a step of A w T and shows most; at a crest the
    step starts from nothing and shows only as a bend, about A w T (w / fs), often tens of times less. The DAC's
    reconstruction is taken as a windowed sinc (SLIP_KERNEL_FRAMES), its smallest-spike case. The program's own
    method [design 7.3, "The smallest slip the record could have shown"]."""
    w = 2.0 * math.pi * float(freq)
    ratio = float(fs) / float(rate)
    K = SLIP_KERNEL_FRAMES
    n = np.arange(int(math.floor(-4 * ratio)), int(math.ceil(8 * ratio)) + 3)
    offs = np.array([0.0, 0.25, 0.5, 0.75])
    t = ((n[None, :] + offs[:, None]) / ratio).ravel()                  # capture instants, in frames
    m = np.arange(-K - 8, K + 16)                                       # the frames that reach them
    u = t[:, None] - m[None, :]
    h = np.where(np.abs(u) < K, np.sinc(u) * (0.42 + 0.5 * np.cos(np.pi * u / K) + 0.08 * np.cos(2 * np.pi * u / K)),
                 0.0)                                                   # Blackman-windowed sinc (textbook)
    c = 2.0 * math.cos(w / float(fs))
    shape = (len(offs), len(n))

    def worst(phis: np.ndarray) -> np.ndarray:
        # the error a repeat of frame 0 leaves: frame m >= 1 carries s[m - 1] in place of s[m]
        ph = phis[:, None]
        steady = np.sin(w * (m - 1) / rate + ph) - np.sin(w * m / rate + ph)
        out = []
        for err in (np.where(m[None, :] >= 1, steady, 0.0), steady):
            y = (err @ h.T).reshape(len(phis), *shape)
            out.append(np.max(np.abs(y[..., 2:] + y[..., :-2] - c * y[..., 1:-1]), axis=2))
        # what the shifted sine leaves by itself (the kernel's imperfect images of it) is taken off: the record's own
        # deviation already holds it, so only the step's spike can stand out
        spike = np.maximum(out[0] - out[1], 0.0)
        return np.min(spike, axis=1)                                    # per phase: the least over the offsets

    phis = np.linspace(0.0, 2.0 * math.pi, SLIP_PHASES, endpoint=False)
    step = phis[1] - phis[0]
    best = worst(phis)
    for _ in range(2):                                                  # twice more round the worst phase
        p0 = phis[int(np.argmin(best))]
        phis = p0 + np.linspace(-step, step, SLIP_PHASES)
        step = phis[1] - phis[0]
        best = worst(phis)
    return float(np.min(best))


def _bursts(x: np.ndarray, fs: float, *, band: Optional[Tuple[float, float]] = None) -> Dict[str, Any]:
    """Short blocks whose power stands BURST_TIMES over the median block's: a moment of something else (a dropout's
    gap, a hiss). band: judged in (lo, hi) Hz only, the record tapered at its ends first. The program's own check
    [design 6.2]."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    if band is not None:
        lo, hi = float(band[0]), min(float(band[1]), 0.45 * fs)
        taper = np.ones(n)
        m = max(1, n // 40)
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
        taper[:m], taper[n - m:] = ramp, ramp[::-1]
        X = np.fft.rfft((x - np.mean(x)) * taper)
        f = np.arange(len(X)) * fs / n
        X[(f < lo) | (f > hi)] = 0.0
        x = np.fft.irfft(X, n)
    blk = max(16, int(round(BURST_BLOCK_S * fs)))
    k = n // blk
    edge = BURST_EDGE_BLOCKS + (int(math.ceil(n / 40 / blk)) if band is not None else 0)
    if k < 2 * edge + 3:
        return {"flagged": [], "blocks": int(k)}
    p = np.mean(x[:k * blk].reshape(k, blk) ** 2, axis=1)[edge:k - edge]
    base = float(np.median(p))
    if base <= 0:
        hits = np.nonzero(p > 0)[0]
    else:
        hits = np.nonzero(p > BURST_TIMES * base)[0]
    return {"flagged": [float((i + edge + 0.5) * blk / fs) for i in hits[:64]], "blocks": int(k),
            "worstTimes": float(np.max(p) / base) if base > 0 else math.inf}


def _without_lines(x: np.ndarray, fs: float, freqs: Sequence[float]) -> np.ndarray:
    """x less its lines at freqs, fitted by least squares over the whole record (the grid's frequencies are exact)."""
    t = np.arange(len(x)) / fs
    cols = []
    for f in freqs:
        ph = 2.0 * np.pi * ((f * t) % 1.0)
        cols += [np.cos(ph), np.sin(ph)]
    if not cols:
        return x - np.mean(x)
    A = np.stack(cols + [np.ones(len(x))], axis=1)
    coef, *_ = np.linalg.lstsq(A, x, rcond=None)
    return x - A @ coef


def _least_shift(caught, start: float, most: float) -> Optional[float]:
    """The least shift, in frames, that `caught` answers for, looked for from `start` (under which none can be) in steps of
    SLIP_STEP, so over by a step at most and never under, `most` itself the last tried; None where none is."""
    s = start
    while s < most:
        if caught(s):
            return s
        s *= SLIP_STEP
    return most if start <= most and caught(most) else None


SLIP_STEP = 1.05                # the program's own ...
SLIP_AT = (0.25, 0.5, 0.75)     # ... as are the places in a period (shares of it) a slip is tried at, and the most of the
SLIP_PERIODS = 16               # record's periods it is tried in, spread evenly


@dataclasses.dataclass
class _PeriodBlocks:
    """The blocks the period comparison [design 6.2] is made of: a channel's record x at fs, P periods of L samples, each
    difference of two in k blocks of blk samples (pos: the block each place of a period lies in), `many` differences
    read together where a period is shorter than a block (group: which row each difference is in; first, size: each row's
    first difference and how many it holds). p[row, block] is the power, judged the blocks that are looked at. p is None
    where there are too few blocks to compare."""
    x: np.ndarray
    fs: float
    P: int
    L: int
    blk: int
    rows: int
    k: int
    many: int
    pos: Optional[np.ndarray] = None
    p: Optional[np.ndarray] = None
    group: Optional[np.ndarray] = None
    first: Optional[np.ndarray] = None
    size: Optional[np.ndarray] = None
    judged: Optional[np.ndarray] = None

    def held_against(self, p: np.ndarray) -> Tuple[float, np.ndarray]:
        """(the median block, what each block is held against)."""
        base = float(np.median(p[self.judged]))
        here = np.median(p, axis=0) if self.rows >= PERIOD_SAME_PLACE_MIN else np.zeros(self.k)
        return base, np.broadcast_to(np.maximum(base, here)[None, :], p.shape)

    def over(self, base: float, ref: np.ndarray) -> np.ndarray:
        """The blocks (row, block) that stand over it."""
        return np.argwhere(self.judged & (self.p > (ref if base <= 0 else BURST_TIMES * ref)))

    def mean_period(self) -> np.ndarray:
        return self.x[:self.P * self.L].reshape(self.P, self.L).mean(axis=0)

    def moved_by(self, y: np.ndarray, samples: float) -> np.ndarray:
        """The power that a shift of that many samples gives each place's block, from the mean period y less itself shifted."""
        kk = np.fft.rfftfreq(self.L) * self.L
        moved = np.fft.irfft(np.fft.rfft(y) * np.exp(-2j * math.pi * kk * samples / self.L), n=self.L)
        one = np.bincount(self.pos, weights=(y - moved) ** 2, minlength=self.k) / np.bincount(self.pos, minlength=self.k)
        # (periods shorter than a block: a slip's shift over one period's worth of places, split at worst evenly between two
        # groups)
        return one if self.many == 1 else one / (2.0 * float(np.max(self.size)))


def _period_blocks(part: Part, ch: str) -> Optional[_PeriodBlocks]:
    """The blocks of _period_bursts for one channel; None without two whole periods on the grid."""
    g = part.grid
    if g is None or int(g.periods) < 2 or int(g.period) <= 0:
        return None
    x = np.asarray(g.left if ch == "L" else g.right, dtype=np.float64)
    P, L = int(g.periods), int(g.period)
    d = np.diff(x[:P * L].reshape(P, L), axis=0)
    rows = P - 1
    fs = float(g.fs)
    blk = max(16, int(round(BURST_BLOCK_S * fs)))
    k = max(1, L // blk)                  # blocks per period; the last takes the period's remainder
    many = max(1, blk // L)               # differences read together as one block (a period shorter than a block)
    n_d = rows
    rows = max(1, n_d // many)            # the last group takes the remainder
    if rows * k < 2 * BURST_EDGE_BLOCKS + 3:
        return _PeriodBlocks(x, fs, P, L, blk, rows, k, many)
    pos = np.minimum(np.arange(L) // blk, k - 1)
    p = np.stack([np.bincount(pos, weights=row ** 2, minlength=k) for row in d]) / np.bincount(pos, minlength=k)
    group = np.minimum(np.arange(n_d) // many, rows - 1)
    if many > 1:
        p = np.stack([np.bincount(group, weights=p[:, j], minlength=rows) for j in range(k)], axis=1) \
            / np.bincount(group, minlength=rows)[:, None]
    first = np.arange(rows) * many        # each group's first difference
    size = np.bincount(group, minlength=rows)
    judged = np.ones(rows * k, dtype=bool)
    judged[:BURST_EDGE_BLOCKS] = False
    judged[rows * k - BURST_EDGE_BLOCKS:] = False
    judged = judged.reshape(rows, k)
    return _PeriodBlocks(x, fs, P, L, blk, rows, k, many, pos, p, group, first, size, judged)


def _period_bursts(part: Part, ch: str) -> Optional[Dict[str, Any]]:
    """[design 6.2]: each period against the others. Successive periods are differenced, so a one-off change (a dropout,
    a repeat, a splice, and the shift they leave after them) stands in one or two differences only; each block of a
    difference is held against the median block and, with PERIOD_SAME_PLACE_MIN differences or more, against the same
    place in the other differences. What every period carries at the same place (an impulse resampled from a capture
    rate near the DAC's, whose error depends on where the grid falls) is then not taken for a departure. A period
    shorter than a block (a tone at a quarter of the rate: four frames) is judged over as many successive differences as
    make a block: alone, a difference of four frames is a power read from four samples of noise, and among some 67,000
    of them at 192 kHz one stood ten times over the median on a clean simulated DAC. The program's own check:
    [design 6.2] asks for "each period of the signal against the mean of all periods"."""
    b = _period_blocks(part, ch)
    if b is None:
        return None
    x, fs, P, L, blk, rows, k, many = b.x, b.fs, b.P, b.L, b.blk, b.rows, b.k, b.many
    if b.p is None:
        return {"flagged": [], "blocks": int(rows * k)}
    pos, p, group, first, size, judged, n_d = b.pos, b.p, b.group, b.first, b.size, b.judged, P - 1
    base, ref = b.held_against(p)
    hits = b.over(base, ref)
    starts = np.arange(k) * blk
    ends = np.append(starts[1:], L)
    # difference i is period i + 1 less period i: a departure is placed in the later period (a group of them: at its
    # middle)
    flagged = sorted(float(((first[i] + size[i] / 2.0 + 0.5) * L + (starts[j] + ends[j]) / 2.0) / fs)
                     for i, j in hits)[:64]
    worst = float(np.max(np.where(judged, p / np.maximum(ref, 1e-300), 0.0))) if base > 0 else math.inf
    out = {"flagged": flagged, "blocks": int(rows * k), "worstTimes": worst}
    # The smallest slip the comparison could show (the figure of [design 7.3], for a record no tone fit judges). A slip
    # of s frames shifts what follows it by s, so the difference of the periods either side of it holds, at each place,
    # the mean period less itself shifted by s; with every place shown in one of the two differences, the place where
    # that stands highest over its reference decides. Shifted exactly, the mean period being periodic, by one frame of the
    # DAC's rate; for a tone under half the rate the difference is at most (pi / 2 times the shift) squared of that, so none
    # under 2 / pi / sqrt(that) shows. The least that does is never worked out in proportion: slips are tried from there up
    # (_least_shift), each by the check itself, every median taken again with the slip's own blocks among them: in a record of
    # three periods they are half of them, and in one of six they may be what raises the median past the slip
    rate = float(getattr(part.spec, "rate", 0) or 0)
    if rate > 0 and np.any(judged):
        y = b.mean_period()
        place = np.maximum(np.max(np.where(judged, ref, 0.0), axis=0), max(base, 1e-30) * 1e-6)

        def times_for(frames: float) -> float:
            times = b.moved_by(y, frames * (fs / rate)) / (BURST_TIMES * place)
            times[~np.any(judged, axis=0)] = 0.0
            return float(np.max(times))
        best = out["oneFrameTimes"] = times_for(1)
        _, frame_dsd = _frame_of(part)
        if frame_dsd:
            # a DSD record is held to one DoP carrier frame [DoP 1.1 §2]: the figure is for that, the one for a DSD
            # sample (from which the smallest slip is worked out) beside it under its own name
            out.update(oneDsdSampleTimes=best, oneFrameTimes=times_for(frame_dsd), frameDsdSamples=frame_dsd)

        # the differences a slip falls between: spread over those whose blocks are all judged, and one where it is split
        # between two groups of them; the middle one alone where there are none
        whole = judged.all(axis=1)[group]
        tried = np.nonzero(whole[:-1] & whole[1:])[0]
        mid = int(first[min((rows - 1) // 2 + 1, rows - 1)]) - 1 if rows > 1 else 0
        tried = sorted({int(tried[j]) for j in np.linspace(0, len(tried) - 1, min(len(tried), SLIP_PERIODS)).astype(int)}
                       | {max(mid, 0)}) if len(tried) else [max(mid, 0)]
        # (a period's lines within 120 dB of its strongest are shifted, the rest showing nothing; and the blocks are summed cut
        # where a slip is tried, once for every place: a few hundred shifts of a long period are tried where none is caught)
        Y, count = np.fft.rfft(y), np.bincount(pos, minlength=k)
        lines = np.nonzero(np.abs(Y) > 1e-6 * np.max(np.abs(Y)))[0]
        cuts = np.unique(np.concatenate([starts, [c for q in SLIP_AT if (c := math.ceil(q * L)) < L]]).astype(int))

        def caught(frames: float) -> bool:
            """Whether a slip of that many frames trips the check by itself, no help from the noise it adds to, wherever it is
            tried."""
            d_y = np.zeros(len(Y), dtype=complex)
            d_y[lines] = Y[lines] * (1.0 - np.exp(-2j * math.pi * lines * frames * (fs / rate) / L))
            cut = np.add.reduceat(np.fft.irfft(d_y, n=L) ** 2, cuts)
            for q in SLIP_AT:
                after = cuts >= q * L
                parts = [np.bincount(pos[cuts], weights=cut * m, minlength=k) / count for m in (after, ~after)]
                for i in tried:
                    slip = np.zeros(p.shape)
                    # the period it falls in against the one before, and the one after against it
                    for j, one in zip((i, i + 1), parts):
                        if j < n_d:
                            slip[group[j]] += one / size[group[j]]
                    med, r = b.held_against(p + slip)
                    if not np.any(judged & (slip > (BURST_TIMES * r if med > 0 else r))):
                        return False
            return True
        least = _least_shift(caught, 2.0 / math.pi / math.sqrt(best), 0.5 * L * rate / fs) if best > 0 else None
        out["smallestSlipS"] = None if least is None else least / rate
    return out


def _dc_step(x: np.ndarray, fs: float, freq: float, n: int) -> Optional[Tuple[int, float, np.ndarray]]:
    """The step of DC at sample n that the search for splices flagged there [issue 7]: (its place, volts, x without it), or None
    where it is more than that. A constant, a trend and the tone are fitted over PERIOD_FIT_CYCLES either side, with a step
    of DC and a change of the tone at the place, the samples nearest to it left out. The tone's change says how large a slip
    there could be: PERIOD_SLIP_FAILS_S or more, and it is not a step of DC alone."""
    reach = int(math.ceil(max(PERIOD_FIT_CYCLES / freq, PERIOD_FIT_CYCLES * BURST_BLOCK_S) * fs))
    w0, w1 = max(0, n - reach), min(len(x), n + reach)
    k = np.arange(w0, w1)
    if min(n - w0, w1 - n) < max(fs / freq, 3 * DC_STEP_NEAR):
        return None
    u, ph = (k - n) / float(reach), 2.0 * math.pi * ((freq * (k - n) / fs) % 1.0)
    level = np.stack([np.ones(len(k)), u, u * u, np.cos(ph), np.sin(ph)], axis=1)
    after = (k >= n).astype(float)[:, None]
    A = np.concatenate([level, level[:, [0, 3, 4]] * after], axis=1)
    far = np.abs(k - n) > DC_STEP_NEAR
    c, *_ = np.linalg.lstsq(A[far], x[k][far], rcond=None)
    rest = x[k] - A @ c
    sd = math.sqrt(max(float(np.mean(rest[far & side] ** 2)) for side in (k < n, k > n)))
    spread = float(np.linalg.eigvalsh(np.linalg.pinv(A[far].T @ A[far])[-2:, -2:])[-1])
    amp, volts = float(np.hypot(c[3], c[4])), float(c[5])
    if amp <= 0 or volts == 0:
        return None
    most = _shift_size((float(np.hypot(c[6], c[7])) + PERIOD_FIT_SIGMAS * sd * math.sqrt(max(spread, 0.0))) / amp, freq)
    way = (x[k] - level @ c[:5])[~far] / volts
    past = DC_STEP_OVER + PERIOD_FIT_SIGMAS * sd / abs(volts)
    if most is None or most >= PERIOD_SLIP_FAILS_S or np.min(way) < -past or np.max(way) > 1.0 + past:
        return None
    y = x.copy()
    y[n:] -= volts
    y[k[~far]] = (level @ c[:5])[~far]
    return n, volts, y


def _dc_steps(x: np.ndarray, fs: float, freq: float) -> Optional[List[Dict[str, float]]]:
    """The steps of DC that are all that the search for splices flags in x, [{"volts", "atS"}], or None: a splice is there."""
    found: List[Dict[str, float]] = []
    while len(found) <= DC_STEPS_MOST:
        flagged = predictor(x)["flagged"]
        if not flagged:
            return found
        got = _dc_step(x, fs, freq, flagged[0])
        if got is None:
            return None
        n, volts, x = got
        found.append({"volts": volts, "atS": n / fs})
    return None


def _shift_size(rho: float, freq: float) -> Optional[float]:
    """The least shift, in seconds, that makes a tone less itself shifted rho times as large as the tone: the difference of a
    tone and its copy a phase p later is 2 sin(p / 2) of it, whichever way it moves. None over twice (no shift does)."""
    return 2.0 * math.asin(0.5 * rho) / (2.0 * math.pi * freq) if rho <= 2.0 else None


class _PeriodFit:
    """What a slip would leave in the differences of successive periods (b.x[n + L] less b.x[n]), fitted to them round some
    flagged blocks [issue 7]. A slip at sample p shifts what follows it, so that the L differences from p - L on hold the
    signal less itself shifted, and no others do; at a record's ends fewer are there. With it are fitted what a drifting
    offset leaves: a constant, a slope and a curvature over the whole window, and a step where the slip lies. The slip's own
    waveform is, for one tone, that tone at both phases, which any shift either way is made of; for more lines, the
    signal's lines less themselves shifted by PERIOD_SLIP_FAILS_S either way."""

    def __init__(self, part: Part, ch: str, b: _PeriodBlocks):
        lines = [ln for ln in getattr(part.sent, "lines", ()) or () if ln.channel == ch and float(ln.amp) > 0 and float(ln.freq) > 0]
        self.b, self.x = b, b.x
        self.n = (b.P - 1) * b.L
        mean = np.fft.rfft(b.mean_period())
        own = [k for k in (int(round(float(ln.freq) * b.L / b.fs)) for ln in lines) if 0 < k < len(mean)]
        self.low = min(float(ln.freq) for ln in lines)
        one = _one_tone(part, ch)
        self.freq = float(one.freq) if one is not None else None
        if self.freq is not None:
            self.amp = 2.0 * abs(mean[int(round(self.freq * b.L / b.fs))]) / b.L
        else:
            kept = np.zeros_like(mean)
            kept[own] = mean[own]
            turn = 2j * math.pi * np.arange(len(kept)) * PERIOD_SLIP_FAILS_S * b.fs / b.L
            to = lambda sign: kept * (np.exp(-sign * turn) - 1.0)                              # noqa: E731
            up, down = (np.fft.irfft(to(sign), n=b.L) for sign in (1, -1))
            self.waves = (up - down) / 2.0, (up + down) / 2.0
            # (the signal's own power over a block, moved by the bound: the least of the two ways)
            self.block = np.minimum(*(np.bincount(b.pos, weights=w ** 2, minlength=b.k) / np.bincount(b.pos, minlength=b.k)
                                      for w in (up, down)))

    def _wave(self, w0: int, w1: int) -> Tuple[np.ndarray, np.ndarray]:
        n = np.arange(w0, w1)
        if self.freq is None:
            return tuple(w[n % self.b.L] for w in self.waves)
        ph = 2.0 * np.pi * ((self.freq * n / self.b.fs) % 1.0)
        return np.cos(ph), np.sin(ph)

    def elsewhere(self, long: int, w0: int, w1: int) -> Optional[float]:
        """What the slip's waveform finds by chance, as the power sum of one of its two phases, in stretches of `long` samples
        of the differences outside w0 to w1, their median; None for fewer than SLIP_SEEN_PLACES. The noise near the tone is
        not that of a whole block: the bench's rises towards low frequencies."""
        at = [p for p in range(0, self.n - long + 1, long) if p + long <= w0 or p >= w1]
        if long < 8 or len(at) < SLIP_SEEN_PLACES:
            return None
        u, got = np.linspace(-1.0, 1.0, long), []
        for p in at[::max(1, len(at) // 100)]:
            d = self.x[p + self.b.L:p + self.b.L + long] - self.x[p:p + long]
            only = np.stack([np.ones(long), u, u * u], axis=1)
            Q, _ = np.linalg.qr(np.concatenate([only, np.stack(self._wave(p, p + long), axis=1)], axis=1))
            got.append(float(np.sum((Q[:, 3:].T @ d) ** 2)))
        return float(np.median(got)) / (2.0 * math.log(2.0))

    def round(self, first: int, last: int) -> Dict[str, Any]:
        """The fit round the flagged samples first to last (exclusive) of the differences: {"slipS": the slip at the place that
        fits best (None: no shift makes as much), "mostS": the largest that any place in reach of them leaves room for
        (None as well), "left": the window's differences less what only an offset explains, "from": where it begins, "dc":
        what was taken off, "cycles": how much of the lowest line the best place shows, "hereS": the largest slip at the places
        that fit nearly as well as the best, "seen": whether the slip found is over what noise makes of none, there and in the record's other stretches}."""
        b, L = self.b, self.b.L
        reach = int(math.ceil(max(PERIOD_FIT_CYCLES * b.fs / self.low, PERIOD_FIT_CYCLES * b.blk)))
        w0, w1 = max(0, first - reach), min(self.n, last + reach)
        m = w1 - w0
        t = self.x[w0 + L:w1 + L] - self.x[w0:w1]
        u = np.linspace(-1.0, 1.0, m)
        cols = np.stack([np.ones(m), u, u * u, *self._wave(w0, w1), t])
        # (every sum a place needs is the difference of two running sums)
        run = np.zeros((6, 6, m + 1))
        for i in range(6):
            for j in range(i, 6):
                run[i, j, 1:] = run[j, i, 1:] = np.cumsum(cols[i] * cols[j])
        whole = run[:, :, m]

        def at(p: np.ndarray) -> Dict[str, np.ndarray]:
            """Every place in p (samples of the record), without a step of DC and with one: the better of the two kept."""
            lo, hi = np.maximum(p - L, w0) - w0, np.minimum(p, w1) - w0
            part = np.moveaxis(run[:, :, hi] - run[:, :, lo], 2, 0)
            big = np.zeros((len(p), 6, 6))
            big[:, :3, :3] = whole[:3, :3]
            pick = [0, 3, 4]
            big[:, :3, 3:] = part[:, :3][:, :, pick]
            big[:, 3:, :3] = np.swapaxes(big[:, :3, 3:], 1, 2)
            big[:, 3:, 3:] = part[:, pick][:, :, pick]
            y = np.concatenate([np.repeat(whole[None, :3, 5], len(p), axis=0), part[:, pick, 5]], axis=1)
            out = None
            inside = np.minimum(hi - lo, m - (hi - lo)) >= max(b.blk // 4, 4)
            for idx, can in (([0, 1, 2, 4, 5], np.ones(len(p), bool)), ([0, 1, 2, 3, 4, 5], inside)):
                M = big[:, idx][:, :, idx]
                scale = np.sqrt(np.maximum(np.einsum("nii->ni", M), 1e-300))
                both = scale[:, :, None] * scale[:, None, :]
                inv = np.linalg.pinv(M / both, rcond=1e-10, hermitian=True) / both
                c = np.einsum("nij,nj->ni", inv, y[:, idx])
                rss = np.maximum(whole[5, 5] - np.einsum("ni,ni->n", c, y[:, idx]), 0.0)
                full = np.zeros((len(p), 6))
                full[:, idx] = c
                got = {"c": full, "rss": rss, "cov": inv[:, -2:, -2:], "gram": part[:, 3:5, 3:5]}
                if out is None:
                    out = got
                else:
                    take = can & (m * np.log(np.maximum(out["rss"], 1e-300) / np.maximum(rss, 1e-300)) > PERIOD_FIT_STEP_GAIN)
                    for key in out:
                        out[key] = np.where(take.reshape((-1,) + (1,) * (out[key].ndim - 1)), got[key], out[key])
            return dict(out, p=p, lo=lo, hi=hi)

        # the places a slip in reach of the flagged samples would lie at: where the differences that show it end, or begin
        st = max(1, min(b.blk // 16, int(b.fs / self.low / 32)))
        ends, begins = np.arange(first + 1, w1 + 1, st), np.arange(w0, last, st) + L
        places = np.unique(np.concatenate([ends, begins, [min(w1, w0 + L)]]))
        places = places[(places > first) & (places - L < last) & (places < b.P * L)]
        f = at(places)
        best = int(places[int(np.argmin(f["rss"]))])
        near = np.arange(max(best - st, first + 1), min(best + st, last + L - 1, b.P * L - 1) + 1)
        g = at(near)
        f = {key: np.concatenate([f[key], g[key]]) for key in f}
        i = int(np.argmin(f["rss"]))

        def left_of(i: int) -> Tuple[np.ndarray, np.ndarray]:
            """(the window's differences less the fit at place i, the offset's own part of it: what the slip's waveform can't
            stand for)."""
            on = np.zeros(m)
            on[f["lo"][i]:f["hi"][i]] = 1.0
            V = cols[3:5] * on
            N = np.stack([cols[0], cols[1], cols[2], on])
            dc = f["c"][i][:4] @ N
            own = V @ dc
            dc_only = dc - np.linalg.lstsq(V @ V.T, own, rcond=None)[0] @ V
            return t - dc - f["c"][i][4:] @ V, dc_only
        rest, dc = left_of(i)
        # the noise the fit has to stand against: the noisiest block's, not the window's
        cuts = np.arange(0, m, b.blk)
        noise = float(np.max(np.add.reduceat(rest ** 2, cuts)[:max(1, m // b.blk)] / np.diff(np.append(cuts, m))[:max(1, m // b.blk)]))
        a = f["c"][:, 4:]
        close = m * np.log(np.maximum(f["rss"], 1e-300) / max(float(f["rss"][i]), 1e-300)) <= PERIOD_FIT_STEP_GAIN
        if self.freq is not None:
            size = np.sqrt(np.sum(a * a, axis=1))
            sd = np.sqrt(noise * np.maximum(np.linalg.eigvalsh(f["cov"])[:, -1], 0.0))
            rho, most = size / max(self.amp, 1e-300), (size + PERIOD_FIT_SIGMAS * sd) / max(self.amp, 1e-300)
            slip = _shift_size(float(rho[i]), self.freq)
            worst = _shift_size(float(np.max(most)), self.freq)
            here = _shift_size(float(np.max(most[close])), self.freq)
        else:
            # (in shares of the bound's own power over the same samples)
            unit = np.sqrt(np.maximum(f["gram"][:, 0, 0], 1e-300))
            size = np.sqrt(np.maximum(np.einsum("ni,nij,nj->n", a, f["gram"], a), 0.0)) / unit
            most = size + PERIOD_FIT_SIGMAS * math.sqrt(2.0 * noise) / unit
            slip, worst = float(size[i]) * PERIOD_SLIP_FAILS_S, float(np.max(most)) * PERIOD_SLIP_FAILS_S
            rho, here = size, float(np.max(most[close])) * PERIOD_SLIP_FAILS_S
        seen = bool(2.0 * rho[i] > most[i])
        if seen:
            usual = self.elsewhere(int(f["hi"][i] - f["lo"][i]), w0, w1)
            seen = usual is not None and float(a[i] @ f["gram"][i] @ a[i]) > SLIP_SEEN_TIMES ** 2 * usual
        return {"slipS": slip, "mostS": worst, "hereS": here, "seen": seen, "left": t - dc, "from": w0, "dc": dc,
                "cycles": float(f["hi"][i] - f["lo"][i]) * self.low / b.fs}


UNSIZED_WORDS = "its signal is not made of steady tones"


def _period_size(part: Part, ch: str) -> Dict[str, Any]:
    """What the flagged blocks of _period_bursts are, the player stated as converting the files [issue 7]: a slip, a change of
    DC, or neither. {"hits" (how many blocks are still over the usual once what only a drifting or stepping offset explains
    is taken off: none, and the record is not flagged), "flagged" (their places, as _period_bursts has them), "slipS" (the
    slip the fit finds, the largest over the flagged places, None: no shift makes as much, or its size is not known),
    "mostS" (the largest slip that could be there: what the fit finds and its noise could hide, never under the real one but
    by the fit's own chance), "why" (what keeps a slip of PERIOD_SLIP_FAILS_S from being ruled out, or None), "count",
    "blockS", "at" (where the first lies: the seconds into the record in the later of the two periods compared, and in the
    earlier one unless the difference after it shows which it is), "largestAt" (the block furthest over, or None where it is the
    first), "times" (the block furthest over, as worstTimes has it, the offset taken off), "spans" ((from, to) in the record, a
    flagged block each: where a slip that made it would lie), "dc" ({"volts": the later period's offset less the earlier one's,
    "atS": the places it may lie at}, or None)}.

    A signal with no line to go by (an impulse), or one gated on and off, whose slip would not show in its silence, has no
    size, and what is left of a signal of several lines counts as a slip whole."""
    from dac.assent import GATED_KINDS
    b = _period_blocks(part, ch)
    base, ref = b.held_against(b.p)
    hits = b.over(base, ref)
    starts, t = np.arange(b.k) * b.blk, 1.0 / b.fs
    ends = np.append(starts[1:], b.L)

    def places(i: int, j: int) -> List[float]:
        """The later of the two periods' place, and the earlier one's unless the next difference shows which it is."""
        later = float(((b.first[i] + b.size[i] / 2.0 + 0.5) * b.L + (starts[j] + ends[j]) / 2.0) * t)
        return [later] if b.many > 1 or (i + 1, j) in at_hits else [later - b.L * t, later]

    def samples(i: int, j: int) -> Tuple[int, int]:
        """The differences one block holds: from, to."""
        if b.many > 1:
            return int(b.first[i] * b.L), int((b.first[i] + b.size[i]) * b.L)
        return int(b.first[i] * b.L + starts[j]), int(b.first[i] * b.L + ends[j])
    out: Dict[str, Any] = {"slipS": None, "mostS": None, "why": UNSIZED_WORDS, "dc": None}
    lined = any(ln.channel == ch and float(ln.amp) > 0 and float(ln.freq) > 0 for ln in getattr(part.sent, "lines", ()) or ())
    if lined and getattr(part.spec, "kind", None) not in GATED_KINDS:
        fit = _PeriodFit(part, ch, b)
        power, kept, found = b.p.copy(), [], []
        todo = [(int(i), int(j)) for i, j in hits]
        while todo:
            # (flagged blocks close to each other are fitted together)
            a = samples(*todo[0])[0]
            here = [h for h in todo if samples(*h)[1] - a <= PERIOD_FIT_CYCLES * b.blk] or todo[:1]
            todo = todo[len(here):]
            got = fit.round(a, samples(*here[-1])[1])
            still = False
            for i, j in here:
                c0, c1 = (n - got["from"] for n in samples(i, j))
                power[i, j] = float(np.mean(got["left"][c0:c1] ** 2))
                over = power[i, j] > (float(ref[i, j]) if base <= 0 else BURST_TIMES * float(ref[i, j]))
                kept += [(i, j)] if over else []
                still |= bool(over)
                v = float(np.mean(got["dc"][c0:c1]))
                if not over and (out["dc"] is None or abs(v) > abs(out["dc"]["volts"])):
                    out["dc"] = {"volts": v, "atS": (i, j)}
                if over and fit.freq is None:
                    s = PERIOD_SLIP_FAILS_S * math.sqrt(power[i, j] / max(float(fit.block[j]), 1e-300))
                    got["slipS"], got["mostS"] = max(got["slipS"], s), max(got["mostS"], s)
            if not still and out["dc"] and (got["hereS"] is None or got["hereS"] >= PERIOD_SLIP_FAILS_S):
                # (the offset explains the blocks, but a slip beside it is found, or may be: neither is dropped with it)
                if got["seen"]:
                    kept += here
                    got["mostS"], still = got["hereS"], True
                else:
                    out["beside"] = max(out.get("beside") or 0.0, math.inf if got["hereS"] is None else got["hereS"])
            if still:
                found.append(got)
                if got["mostS"] is None or got["mostS"] >= PERIOD_SLIP_FAILS_S:
                    # (it fails: the blocks not looked at yet stay flagged as they are)
                    kept += todo
                    break
        hits = np.array(kept, dtype=int).reshape(-1, 2)
        out["why"] = None
        if found:
            worst = max(found, key=lambda g: math.inf if g["mostS"] is None else g["mostS"])
            sizes = [g["slipS"] for g in found]
            out.update(slipS=None if None in sizes else max(sizes), mostS=worst["mostS"])
            if out["slipS"] is not None and out["slipS"] < PERIOD_SLIP_FAILS_S and not (out["mostS"] or math.inf) < PERIOD_SLIP_FAILS_S:
                # (under two cycles of the lowest tone show the slip: at either end of the record, or anywhere in a record
                # whose period is itself that short)
                out["why"] = ("a period of this record is shorter than two cycles of its lowest tone"
                              if worst["cycles"] < 2.0 and b.L * fit.low / b.fs < 2.0 else
                              "it is too close to the start or end of the record" if worst["cycles"] < 2.0 else
                              "the tone is too weak compared with the rest of the difference between the periods")
        b.p = power
    at_hits = {(int(i), int(j)) for i, j in hits}
    if out["dc"]:
        out["dc"]["atS"] = places(*out["dc"]["atS"])
    spans = []
    for i, j in hits:
        # period d + 1 less period d: a slip in the earlier one shows up to where it lies, one in the later from there on
        a, z = samples(int(i), int(j))
        spans.append((a * t, min(z + b.L, b.P * b.L) * t))
    out.update(hits=int(len(hits)), count=int(len(hits)), blockS=b.blk * t, spans=spans, flagged=[], at=[], largestAt=None,
               times=float(np.max(np.where(b.judged, b.p / np.maximum(ref, 1e-300), 0.0))) if base > 0 else math.inf)
    if len(hits):
        first = tuple(int(v) for v in hits[0])
        over = [float(b.p[i, j] / ref[i, j]) if ref[i, j] > 0 else math.inf for i, j in hits]
        top = tuple(int(v) for v in hits[int(np.argmax(over))])
        out.update(at=places(*first), largestAt=places(*top) if top != first else None,
                   flagged=sorted(places(int(i), int(j))[-1] for i, j in hits)[:64])
    return out


def _lasting_shift(part: Part, ch: str, spans: Sequence[Tuple[float, float]] = (), asked: Sequence[float] = ()) -> Dict[str, Any]:
    """Whether the tone is shifted for good at some place of the record, as it is after a dropout, a repeat or a splice and
    not after a disturbance that passes [issue 7]. The tone's timing is read in pieces of about SHIFT_PIECE_S, of whole
    cycles; a constant, a slope and a curvature (what a clock's offset and drift leave, dac.clock.fit) and one step are fitted
    to it by least squares, the step at every place between two pieces in turn, then finer round the best. The place where the
    step stands highest over the fit's own noise is held against the other places with that step taken off, so a real shift
    does not hide itself in what it is held against: over SHIFT_TIMES the largest there it is a shift. Where another step
    stands elsewhere (nearly as large, where the first alone is no shift), the two are fitted together and each is held against
    the places away from both. A
    piece whose timing stands alone against the five round it is left out, but not the record's first or last: a slip there
    leaves no more than that piece to tell of it.

    {"available": False, "why"} where the record can't show it, else {"available": True, "shifted", "shiftS" (the step at
    that place, later being positive), "atS", "times" (how many times the largest elsewhere), "places" (how many others),
    "second" ({"shiftS", "atS"} of the other step, or None), "wouldShowS" (the least step that shows in most cases, wherever in `spans`
    it lay, or anywhere in the record's middle nine tenths without them; None where some place in them can't show one, with
    "why"), "at" (the step fitted at each of `asked`: {"atS", "stepS", "wouldShowS"})}. The tone's phase knows a shift only
    to whole cycles: one of whole cycles is not seen, and a larger one reads less by them."""
    ln = _one_tone(part, ch)
    if ln is None:
        return {"available": False, "why": "its signal is not one steady tone"}
    g, f = part.grid, float(ln.freq)
    x, fs = np.asarray(g.left if ch == "L" else g.right, dtype=np.float64), float(g.fs)
    cycles = max(1, int(round(max(SHIFT_PIECE_S, len(x) / fs / SHIFT_PIECES_MOST) * f)))
    m = int(round(cycles * fs / f))
    N = int(math.ceil(len(x) / m))
    short = {"available": False, "why": "it is too short"}
    if m < 8 or N < 3 or m > len(x):
        return short
    at = np.round(np.linspace(0, len(x) - m, N)).astype(int)         # (they cover the record, ends and all)
    th = 2.0 * np.pi * f / fs * np.arange(m)
    c = np.linalg.pinv(np.stack([np.cos(th), np.sin(th), np.ones(m)], axis=1)) @ np.stack([x[a:a + m] for a in at], axis=1)
    # (the first piece and the last are never left out below, so an offset that steps or drifts in them is fitted with their tone)
    v = np.linspace(-1.0, 1.0, m)
    for i in (0, N - 1):
        best = math.inf
        for p in range(m // 20, m, max(1, m // 20)):
            A = np.stack([np.cos(th), np.sin(th), np.ones(m), v, v * v, (np.arange(m) >= p).astype(float)], axis=1)
            y = x[at[i]:at[i] + m]
            got, *_ = np.linalg.lstsq(A, y, rcond=None)
            left_over = float(np.sum((y - A @ got) ** 2))
            if left_over < best:
                best, c[:, i] = left_over, got[:3]
    z = (c[0] - 1j * c[1]) * np.exp(-2j * np.pi * ((f * at / fs) % 1.0))
    if not np.min(np.abs(z)) > 0:
        return {"available": False, "why": "its tone does not last for the whole record"}
    late = -np.unwrap(np.angle(z / z[N // 2])) / (2.0 * np.pi * f)
    alone = np.abs(late - np.array([np.median(late[max(0, i - 2):i + 3]) for i in range(N)]))
    ok = alone <= SHIFT_ALONE_TIMES * _PREDICT_SD * float(np.median(np.abs(np.diff(late)))) + 1e-18
    a, b = (np.array(spans, dtype=float).T * fs if len(spans) else (np.zeros(0), np.zeros(0)))
    # (a slip near the record's end leaves no more than the last piece to tell of it, one near its start no more than the first)
    ok[0] = ok[-1] = True
    u = np.linspace(-1.0, 1.0, N)
    if np.count_nonzero(ok) < 5:
        return short
    Q, _ = np.linalg.qr(np.stack([np.ones(N), u, u * u], axis=1)[ok])
    left = late[ok] - Q @ (Q.T @ late[ok])

    def step_at(places: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """A step of one at each place (samples), what the drift can't follow of it, and its size."""
        H = np.clip((at[:, None] + m - places[None, :]) / m, 0.0, 1.0)[ok]
        H = H - Q @ (Q.T @ H)
        return H, np.sqrt(np.sum(H * H, axis=0))
    places = at[1:].astype(float)
    H, size = step_at(places)
    seen = size > 1e-3
    size = np.where(seen, size, 1.0)
    index = np.arange(N - 1)

    def highest(rest: np.ndarray, among: np.ndarray) -> Tuple[int, np.ndarray, float, float]:
        """The place where a step stands highest in rest: its number, the step there, its size, and where, to a tenth of a
        piece (a step within a piece leaves that piece's timing between)."""
        n = int(np.argmax(np.where(among, np.abs(H.T @ rest) / size, -1.0)))
        fine = places[n] + m * np.linspace(-1.0, 1.0, 21)
        fine = fine[(fine > at[0]) & (fine < at[-1] + m)]
        F, wide = step_at(fine)
        k = int(np.argmax(np.where(wide > 1e-3, np.abs(F.T @ rest) / np.maximum(wide, 1e-3), 0.0)))
        return n, F[:, k], float(wide[k]), float(fine[k])

    def away(*which: int) -> np.ndarray:
        return seen & np.all([np.abs(index - n) > SHIFT_NEAR_PIECES for n in which], axis=0)
    n1, step1, wide1, at1 = highest(left, seen)
    if np.count_nonzero(away(n1)) < SHIFT_PLACES_LEAST or wide1 <= 1e-3:
        return short
    s1 = float(step1 @ left) / wide1 ** 2
    rest = left - s1 * step1
    ref = max(float(np.max(np.abs(H.T @ rest / size)[away(n1)])), 1e-18)
    times, others, second = abs(s1) * wide1 / ref, away(n1), None
    n2, step2, wide2, at2 = highest(rest, away(n1))
    s2 = float(step2 @ rest) / wide2 ** 2 if wide2 > 1e-3 else 0.0
    if (times > SHIFT_TIMES or abs(s2) * wide2 >= SHIFT_SECOND * abs(s1) * wide1) and np.count_nonzero(away(n1, n2)) >= SHIFT_PLACES_LEAST:
        both = np.stack([step1, step2], axis=1)
        (p1, p2), *_ = np.linalg.lstsq(both, left, rcond=None)
        clear = max(float(np.max(np.abs(H.T @ (left - both @ np.array([p1, p2])) / size)[away(n1, n2)])), 1e-18)
        if min(abs(p1) * wide1, abs(p2) * wide2) > SHIFT_TIMES * clear:
            ref, others, second = clear, away(n1, n2), {"shiftS": float(p2), "atS": at2 / fs}
            s1, times = float(p1), abs(p1) * wide1 / clear
    # (a step in the first two pieces or the last two, which little but the end one tells of: what an offset that moves in it leaves in its timing, some
    # nanoseconds, can't be told from a slip as small, so it counts from PERIOD_SLIP_FAILS_S on)
    small_end = lambda v, t: abs(v) < PERIOD_SLIP_FAILS_S and not at[1] + m < t < at[-2]     # noqa: E731
    if second and small_end(s1, at1):
        (s1, at1), second = (second["shiftS"], second["atS"] * fs), {"shiftS": s1, "atS": at1 / fs}
    out = {"available": True, "shifted": bool(times > SHIFT_TIMES and not small_end(s1, at1)), "shiftS": s1, "atS": at1 / fs, "times": float(times),
           "places": int(np.count_nonzero(others)), "second": second, "wouldShowS": None}
    # (the least a step's size comes to between two of its places, at every tenth of a piece)
    fine = np.arange(at[0], at[-1] + m, m / 10.0)
    if len(spans):
        inside = np.any((fine[:, None] > a[None]) & (fine[:, None] < b[None]), axis=1)
        fine = np.unique(np.concatenate([a, b, fine[inside]]))
    else:
        fine = fine[(fine > 0.05 * len(x)) & (fine < 0.95 * len(x))]
    least = float(np.min(step_at(fine)[1]))
    if least > 1e-3:
        out["wouldShowS"] = SHIFT_SHOWS_TIMES * ref / least
    else:
        out["why"] = "the tone's timing could not be read everywhere the slip could be"
    if len(asked):
        F, wide = step_at(np.array(asked, dtype=float) * fs)
        out["at"] = [{"atS": float(t), "stepS": float(v / q ** 2) if q > 1e-3 else None,
                      "wouldShowS": float(SHIFT_SHOWS_TIMES * ref / q) if q > 1e-3 else None}
                     for t, v, q in zip(asked, F.T @ left, wide)]
    return out


def _small_words(ch: str, size: Mapping[str, Any], shift: Mapping[str, Any]) -> str:
    """What flagged period blocks that no slip of PERIOD_SLIP_FAILS_S made are said to be, with the largest slip that could be
    there and what the tone's timing shows (dac.names._FINDINGS knows it by its first words)."""
    n, shows = size["count"], shift.get("wouldShowS")
    much = f", by {'up to ' * (n != 1)}{_X.num(size['times'])} times the usual power" if math.isfinite(size["times"]) else ""
    where = lambda at: " or ".join(dict.fromkeys(_time(t) for t in at))                     # noqa: E731
    first, top = where(size["at"]), where(size["largestAt"] or ())
    said = (f"Successive periods differ in {n} block{'s' * (n != 1)} of about {_time(round(size['blockS'], 4))}{much}. "
            f"The {'first ' * (n != 1)}block is {first} into the record ({ch})"
            f"{f', and the largest difference is at {top}' if top and top != first else ''}. "
            f"Any slip there is estimated at {_time(size['mostS'])} or less. A slip of {_time(PERIOD_SLIP_FAILS_S)} or more would fail the check.")
    if not shift.get("available") or shows is None:
        return f"{said} This record could not be tested for a lasting shift, because {shift.get('why')}."
    return f"{said} No lasting shift of the tone was found. A shift of {_time(shows)} or more would show in most cases."


def _dc_words(ch: str, dc: Mapping[str, Any]) -> str:
    """A change of DC between two periods, or a step of it (one place), as the record's row says it (dac.names._FINDINGS)."""
    v = abs(float(dc["volts"]))
    k, unit = (1e3, "mV") if v >= 1e-3 else (1e6, "\u00b5V")
    if isinstance(dc["atS"], float):
        return f"the DC offset changes by {_X.num(v * k, unit)} {_time(dc['atS'])} into the record ({ch})"
    places = list(dict.fromkeys(_time(t) for t in dc["atS"]))
    return (f"the DC offset changes by {_X.num(v * k, unit)} between two periods, "
            f"at {'either ' * (len(places) > 1)}{' or '.join(places)} into the record ({ch})")


def _predictor_span(part: Part, ch: str) -> Optional[np.ndarray]:
    """The raw capture samples the part's grid covers (the whole capture less its ends without a grid)."""
    c = part.capture
    x = np.asarray(c.left if ch == "L" else c.right, dtype=np.float64)
    g = part.grid
    if g is not None and len(g.left):
        k0, k1 = (float(v) for v in g.fit.capture_frame(np.array([g.start_t, g.start_t + len(g.left) / g.fs])))
        a, b = max(int(math.ceil(k0)), 0), min(int(math.floor(k1)), len(x))
        if b - a >= 64:
            return x[a:b]
    edge = min(256, len(x) // 8)
    return x[edge:len(x) - edge] if len(x) - 2 * edge >= 64 else None


def _one_tone(part: Part, ch: str):
    """The sine the predictor may follow on this channel: one tone frequency, and the sent signal's own lines together
    at least PREDICT_OWN_UNDER_DB under it, and not gated (timed_as_sine). None otherwise."""
    if not timed_as_sine(part):
        return None
    freqs = {round(float(ln.freq), 6) for ln in _tone_lines(part.sent, ch)}
    if len(freqs) != 1:
        return None
    ln = _main_line(part, ch)
    own = sum(float(o.amp) ** 2 for o in (getattr(part.sent, "lines", ()) or ())
              if getattr(o, "role", "") == "own" and o.channel == ch and float(o.amp) > 0)
    if ln is None or own > float(ln.amp) ** 2 * 10.0 ** (-PREDICT_OWN_UNDER_DB / 10.0):
        return None
    return ln


NOT_A_SINE_WORDS = ("its signal is not a sine (a square's own harmonics within {db} of its tone, or a tone gated on and "
                    "off), so the block check's tone fit, made for a sine, does not judge it: its pilots and its "
                    "periods do")


# [design 7.3, 8.5; design errata E19]: on the test-file route the pilots either side of a part lie in separate records,
# and the time between records is not known there, so the second pilot's phase can't be held against the first's
FILE_PILOTS_WORDS = ("its pilot tones, the one in the file's header and the closing one, time the DAC's clock but are in "
                     "separate recordings, and the time between those is not known on the test-file route, so their "
                     "phases can't show a slip, or a clock that moved between them and came back")
# [design 8.5]: what two pilots round a record can't show, said where continuity names the records timed by them
PILOTS_LIMIT_WORDS = _BK.PILOTS_LIMIT_WORDS


def timed_as_sine(part: Part) -> bool:
    """Whether a part's signal is a sine as the block check [design 7.3] and the clock's gate [design 8.4] take one: a
    tone line on some driven channel, and on every such channel the sent signal's own lines (a square's harmonics, role
    "own") together at least PREDICT_OWN_UNDER_DB under its strongest tone. A square, the headroom forms, the impulse,
    the sequence and noise are not; a J-test (its 1-LSB square some 140 dB down) and a pair are. Read as a sine, a
    100 Hz square at 44.1 kHz gave its continuity "failed" and called a clean clock steered. A gated tone (the polarity
    burst, dac.assent.GATED_KINDS) is not either: its edges are the signal's, and its line is an average. The program's
    own rule; signals with no tone to time go to the pilots [design 8.5]."""
    from dac.assent import GATED_KINDS
    if getattr(part.spec, "kind", None) in GATED_KINDS:
        return False
    sent = part.sent
    any_tone = False
    for ch in _driven(part):
        ln = _main_line(part, ch)
        if ln is None:
            continue
        any_tone = True
        own = sum(float(o.amp) ** 2 for o in (getattr(sent, "lines", ()) or ())
                  if getattr(o, "role", "") == "own" and o.channel == ch and float(o.amp) > 0)
        if own > float(ln.amp) ** 2 * 10.0 ** (-PREDICT_OWN_UNDER_DB / 10.0):
            return False
    return any_tone


def _judged_by_measurement(part: Part, ch: str) -> bool:
    """Whether a part's record is judged by the period comparison and the predictor: not when its strongest tone lies
    over CONTINUITY_TOP_SHARE of the rate (its image is near it)."""
    ln = _main_line(part, ch)
    return ln is None or float(ln.freq) <= CONTINUITY_TOP_SHARE * float(part.spec.rate)


def _weak_scatter_s(part: Part) -> Optional[float]:
    """The predicted scatter between blocks of the part's timed tone, as its block report gives it [design 7.3], where
    it is over WEAK_TONE_SCATTER_S, too weak to time [design 8.5]; None where it can be timed, or where the part has no
    block report to say (the noise round a strong tone in the record itself carries the window's skirt and any slip's
    own error, so it is not read for this)."""
    rep = part.blocks if isinstance(part.blocks, Mapping) and timed_as_sine(part) else None
    pred = _finite(rep.get("predictedS")) if rep else None
    return pred if pred is not None and pred > _T.WEAK_TONE_SCATTER_S else None


def _set_aside(part: Part) -> Optional[str]:
    """Why the program itself leaves a record that could not show a slip of one frame out of continuity's word, or
    None. [design 7.3, 8.5; design errata E19] time a tone too weak to time, and so one the program does not time, by
    the pilots either side of it; a plan that played none round such a record chose not to time it. Such a record is
    named, not held against the run: one with no pilots played round it whose tone on every driven channel is either
    over CONTINUITY_TOP_SHARE of the rate (the rate-check tone, beside its own image) or too weak to time by its block
    report (_weak_scatter_s); and a DSD record with no tone on any driven channel (digital zero, DSD silence), which
    [design 8.5] would time by pilots that no plan can ask for round a DSD stream [not-built item 25]. A record played
    between pilots, one whose tone could be timed or has no block report to say, a PCM record with no tone at all
    (its plan asks for pilots), or one whose block check found a departure, still holds the run at "cannot tell".
    The program's own rule."""
    meta = getattr(part.capture, "meta", None) or {}
    if meta.get("pilots") or meta.get("closingPilot") or meta.get("pilotFit"):
        return None
    rep = part.blocks if isinstance(part.blocks, Mapping) else None
    if rep and rep.get("word") == "cannot tell" and any(fl.get("kind") == "departure" for fl in rep.get("flagged") or ()
                                                        if isinstance(fl, Mapping)):
        return None
    high, weak = [], []
    for ch in _driven(part):
        ln = _main_line(part, ch)
        if ln is None:
            continue
        if not _judged_by_measurement(part, ch):
            high.append(float(ln.freq))
            continue
        sc = _weak_scatter_s(part)
        if sc is None:
            return None
        weak.append(sc)
    if not high and not weak:
        # [design 8.5; not-built item 25]: a DSD stream is never played between pilots, so its toneless records
        # (digital zero, DSD silence) are named, not held; a PCM one had pilots asked for and holds the run
        if getattr(part.spec, "fmt", None) == "dsd":
            return ("it carries no tone to time, and pilots round a DSD stream, which would time it (8.5), are not "
                    "built, so none was played round it")
        return None
    why = []
    if high:
        why.append(f"its tone at {_hz(max(high))} lies over {_X.num(CONTINUITY_TOP_SHARE, n=2)} of the rate, beside "
                   f"its own image, where the program times nothing")
    if weak:
        why.append(f"its tone is too weak to time, its predicted scatter between blocks {_time(min(weak))}, over the "
                   f"{_time(_T.WEAK_TONE_SCATTER_S)} of 8.5")
    return "; ".join(why) + ", and no pilots were played round it (7.3, 8.5)"


def _frame_of(part: Part) -> Tuple[float, int]:
    """(seconds, DSD samples) of the frame a slip is counted in [design 7.3]: one frame of the DAC's rate for PCM; for
    a DSD stream, which is carried over DoP (the one transport offered [design 4.4]), one carrier frame, the sixteen
    DSD samples a channel each DoP word holds [DoP 1.1 §2], the least a transport can drop or repeat (0 for PCM)."""
    rate = float(part.spec.rate)
    if getattr(part.spec, "fmt", None) == "dsd":
        from dac.files import dop as _DOP          # here, as dac.sink.files is: kept out of this module's imports
        return float(_DOP.BITS_PER_WORD) / rate, int(_DOP.BITS_PER_WORD)
    return 1.0 / rate, 0


def unread_ends(ends: Sequence[float]) -> str:
    """The ends of a record its block check did not read, (start, end) in seconds, in words: "first 400 µs and last
    700 µs" [design 7.3; dac.clock.blocks.BlockReport.unread_s]."""
    return " and ".join(f"{w} {_time(v)}" for w, v in zip(("first", "last"), ends) if v > 0)


def _block_tried_words(nb: int) -> str:
    """Where the block check tries a slip in a record of nb blocks, in its own words (dac.clock.blocks' confirmed
    text) [design 7.3]: for a block report that measured its smallest slip against a frame shorter than the one
    continuity counts in (_frame_of), whose words then do not say it."""
    k = len(_BK._slip_blocks(nb))
    tried = ("each block" if k == nb else f"each of {k} of the {nb} blocks (the {_BK.SLIP_EDGE_BLOCKS} at either end "
                                          f"and {_BK.SLIP_INNER_BLOCKS} spread between)")
    return (f"{len(_BK.SLIP_PLACES)} places evenly in {tried}, and between neighbouring places where a slip needs the "
            f"most, none within half a block of the blocks' ends")


def _status_flags(status) -> Tuple[int, int, bool]:
    if status is None:
        return 0, 0, False
    if isinstance(status, Mapping):
        return int(status.get("underruns", 0) or 0), int(status.get("overloads", 0) or 0), True
    return int(getattr(status, "underruns", 0) or 0), int(getattr(status, "overloads", 0) or 0), True


def pilot_phases(part: Part) -> Optional[Dict[str, Any]]:
    """[design 7.3, 8.5; design errata E19]: the two pilots' phases of a part played between pilots (dac.run's capture:
    meta "pilots" with the
    pilots' "spans" in capture frames, their "hz" and the "signalFrames" between them, and meta "pilotFit"), each read
    against the pilots' clock fit by least squares over its span, with the lines on other clocks fitted beside it
    [design 8.3].
    The second pilot continues the first's samples as sent, after the signal's frames, so on the fit's clock it lands
    2 pi f signalFrames / rate behind the first: {"phase1", "phase2", "predicted" (that advance, negative), "hz",
    "rate", "scatterS" (the fit's sigma), "channel"}, the phases of the channel where the pilots stand highest. None
    when the part carries no pilots' fit."""
    c = part.capture
    meta = getattr(c, "meta", None) or {}
    pil = meta.get("pilots") or {}
    spans, fj = pil.get("spans"), meta.get("pilotFit")
    if fj is None or not isinstance(pil, Mapping) or not spans or len(spans) != 2:
        return None
    hz, n_sig = pil.get("hz"), pil.get("signalFrames")
    if not hz or n_sig is None:
        return None
    try:
        fit = fj if isinstance(fj, ClockFit) else ClockFit.from_json(fj)
    except (KeyError, TypeError, ValueError):
        return None
    fs = int(c.fs)
    rate = int(fit.rate)
    f = float(hz)
    spans = [(int(a), int(b)) for a, b in spans]
    n = len(c.left)
    if not all(0 <= a < b <= n for a, b in spans):
        return None
    # the channel where the pilots stand highest (the quieter of the two pilots decides)
    ch = max(_PCM_CHANNELS, key=lambda q: min(float(np.std(np.asarray(c.left if q == "L" else c.right)[a:b]))
                                              for a, b in spans))
    x = np.asarray(c.left if ch == "L" else c.right, dtype=np.float64)
    zs = []
    for a, b in spans:
        k = np.arange(a, b, dtype=np.float64)
        cyc = fit.dac_time(k) * f
        th = 2.0 * np.pi * (cyc - np.floor(cyc))
        cols = [np.cos(th), np.sin(th), np.ones(len(k))]
        for h in _FIT.interference_hz(fs, b - a, [f * fit.a[1]]):
            if abs(h - f) <= PILOT_HUM_NEAR_HZ:
                ph = 2.0 * np.pi * ((h * k / fs) % 1.0)
                cols += [np.cos(ph), np.sin(ph)]
        coef, *_ = np.linalg.lstsq(np.stack(cols, axis=1), x[a:b], rcond=None)
        zs.append(complex(coef[0], -coef[1]))              # A e^(i phase) of A cos(theta + phase)
    if not min(abs(z) for z in zs) > 0:
        return None
    z1, z2 = zs
    return {"phase1": math.atan2(z1.imag, z1.real), "phase2": math.atan2(z2.imag, z2.real),
            "predicted": -2.0 * math.pi * f * float(n_sig) / rate, "hz": f, "rate": rate,
            "scatterS": float(fit.sigma_s) if math.isfinite(float(fit.sigma_s)) else None, "channel": ch}


def _pilots_check(part: Part) -> Optional[Dict[str, Any]]:
    """dac.clock.blocks.pilot_slip on the part's two pilots (pilot_phases), or None without them [design 7.3, 8.5]."""
    ph = pilot_phases(part)
    if ph is None:
        return None
    out = _BK.pilot_slip(ph["phase1"], ph["phase2"], ph["predicted"], ph["hz"], int(part.spec.rate),
                         scatter_s=ph["scatterS"])
    out["channel"] = ph["channel"]
    return out


def pilots_check(part: Part) -> Optional[Dict[str, Any]]:
    """The pilots' check of one record as the continuity check reads it (dac.clock.blocks.pilot_slip's dict, with the
    channel), or None when the record was not played between timed pilots [design 7.3, 8.5; design errata E19]."""
    return _pilots_check(part)


BLOCK_FLAG = "the block check flagged a block"        # a record's flag where its block check failed


def _continuity(parts: Sequence[Part], status=None) -> PathCheck:
    """The continuity check as kept: its words a short sentence with counts (each record's finding is a row of its
    evidence, dac.names.continuity_rows), its reason and each record's beside its word."""
    return _short_continuity(_continuity_long(parts, status))


def _short_continuity(pc: PathCheck) -> PathCheck:
    """A continuity check said in counts, never its records listed in prose; its reason and each record's (what
    kept it, or that record, from confirmed) set beside its word. A failed check keeps its words: they name the
    record that broke and what broke it."""
    f = pc.figures or {}
    parts = f.get("parts") or {}
    n = len(parts)
    checked, nc, nt = list(f.get("checked") or []), list(f.get("notChecked") or []), list(f.get("notTimed") or [])
    dep, aside = list(f.get("pilotDeparts") or []), list(f.get("setAside") or [])
    doubt = [lb for lb, x in parts.items() if isinstance(x, Mapping) and lb not in dep and lb not in aside
             and not x.get("playerTones") and not x.get("smallDeparture") and not x.get("slipUnseen") and (
        (x.get("pilots") or {}).get("word") == "cannot tell" or x.get("blocks") == "cannot tell")]
    each: Dict[str, Any] = {}
    for lb, x in parts.items():
        if isinstance(x, Mapping) and x.get("flags"):
            each[lb] = ["flagged"]
    for code, labels in (("pilots-depart", dep), ("set-aside", aside), ("untimed", nt), ("coarse-slip", nc),
                         ("pilots-unclear", doubt), ("player-tones", list(f.get("playerTones") or [])),
                         ("small-departure", list(f.get("smallDepartures") or [])),
                         ("slip-unseen", list(f.get("slipUnseen") or [])),
                         (LOST, list(f.get("lostIn") or []))):
        for lb in labels:
            if lb not in each or "flagged" not in each[lb]:
                each.setdefault(lb, []).append(code)       # every reason a record has, kept
    each = {lb: v[0] if len(v) == 1 else v for lb, v in each.items()}
    if pc.word == "failed":
        # what failed: a record's own flags, else the stream's report of underruns or overloads alone
        return pc.why("flagged" if "flagged" in each.values() else "stream-reported", each)
    if pc.word == "confirmed":
        return pc
    slip = f.get("smallestSlipS")
    bits = []
    if checked:
        bits.append(f"no dropout, repeat or splice in {len(checked)} of {n} records"
                    + (f", the smallest slip they could show {_time(slip)}" if slip else ""))
    else:
        bits.append(f"nothing flagged in {n} record{'s' * (n != 1)}")
    if f.get("lostIn"):
        bits.append(f"{len(f['lostIn'])} not judged, because part of the recording may be missing")
    for k, what in ((len(nc), "could not show a slip of one frame"), (len(nt), "could show no slip at all"),
                    (len(dep), "lie between pilots that depart from where they were expected"),
                    (len(doubt), "have pilots or a block check that could not tell"),
                    (len(aside), "is not judged for continuity" if len(aside) == 1 else "are not judged for continuity")):
        if k:
            bits.append(f"{k} {what}")
    tones = list(f.get("playerTones") or [])
    if tones:
        bits.append(f"{len(tones)} {'has' if len(tones) == 1 else 'have'} a disturbed block or the player's own tones")
    few = list(f.get("smallDepartures") or [])
    if few:
        bits.append(f"{len(few)} {'has' if len(few) == 1 else 'have'} a small difference between periods")
    if f.get("slipUnseen"):
        bits.append(f"{len(f['slipUnseen'])} could not show a slip of {_time(PERIOD_SLIP_FAILS_S)}")
    if f.get("leftOut"):
        bits.append(f"{len(f['leftOut'])} left out of the run")
    detail = bits[0][:1].upper() + bits[0][1:] + ("; " + "; ".join(bits[1:]) if bits[1:] else "") + "."
    # the check's reason: the one its records share, else "several" (each record keeps its own); a record set aside keeps
    # no run from confirmed, so it is no reason beside a lost one
    held = {c for v in each.values() for c in (v if isinstance(v, list) else [v])}
    code = (LOST if held - {"set-aside"} == {LOST} else "untimed" if pc.word == "not shown" else next(iter(held)) if len(held) == 1 else "several" if held
            else "partial-records")
    return dataclasses.replace(pc, detail=detail).why(code, each)


def _block_moves(part: Part) -> Optional[Dict[str, Any]]:
    """How far what else a record holds can move one block of its block check, read in the record itself: {"levelDb",
    "stepS" (BLOCK_MOVE_TIMES of what one block may be off, a block being read against others that may be off the other
    way), "ratio", and what they are worked out from, dB re 1 V RMS: "toneDbv", the lines close to the tone ("near", each
    {"hz", "dbv"}), the strongest other line anywhere in 20 Hz to 20 kHz ("lineHz", "lineDbv"), "noiseDbv" (in one block),
    "channel"}; None where it can't be read.

    A block's tone is a sine fitted by least squares over the block, with no window (dac.clock.blocks). A line of
    amplitude ratio a against the tone turns against it from block to block, and moves the block's level by up to 20 log10(1
    + a) dB and its phase by up to asin(a), asin(a) / (2 pi f) in time. A line within NEAR_BLOCKS / T of the tone (T a
    block's length) counts in full; one further off with what the fit lets through at most, 1 / (pi d T) at d Hz from it;
    the noise with its scatter over one block, n / (S sqrt(2T)). The ratios are added. The lines are read in the blocks
    the check did not flag (in all of them where it flagged more than half: no one event), the signal's own tones taken
    off block by block, so neither a slip nor a dropout passes for a line; those on other clocks [design 8.3], which the
    check takes off itself, are left out. The program's own."""
    b, c = part.blocks or {}, part.capture
    f, block_s, density, ts = (b.get(k) for k in ("freqHz", "blockS", "densityVRtHz", "tS"))
    if c is None or not f or not block_s or not ts:
        return None
    f, T = float(f), float(block_s)
    chans = [ch for ch in _driven(part) if any(abs(float(ln.freq) - f) < 1e-6 for ln in _tone_lines(part.sent, ch))]
    ch = b.get("channel") if b.get("channel") in chans else chans[0] if chans else None
    if ch is None:
        return None
    a, z = (getattr(c, "meta", None) or {}).get("signalSpan") or (0, len(c.left))
    x = np.asarray(c.left if ch == "L" else c.right, dtype=np.float64)[int(a):int(z)]
    fs, on_clock, n = float(c.fs), part.grid.fit.a[1] if part.grid is not None else 1.0, len(x)
    ft, blk = f * on_clock, int(round(T * fs))
    flagged = {int(fl["block"]) for fl in b.get("flagged") or () if isinstance(fl, Mapping) and fl.get("block") is not None}
    flagged = flagged if 2 * len(flagged) <= len(ts) else set()
    at = [int(round(float(t) * fs - (blk - 1) / 2.0)) for i, t in enumerate(ts) if i not in flagged]
    at = [s for s in at if 0 <= s <= n - blk]
    if not at:
        return None
    # the signal's own tones off each block, the block check's own fit
    others = sorted({float(ln.freq) for ln in _tone_lines(part.sent, ch) if abs(float(ln.freq) - f) > 1e-6})
    th = 2.0 * math.pi * np.outer(np.arange(blk) / fs, np.array([f] + others) * on_clock)
    M = np.concatenate([np.cos(th), np.sin(th), np.ones((blk, 1))], axis=1)
    got = np.stack([x[s:s + blk] for s in at], axis=1)
    coef, *_ = np.linalg.lstsq(M, got, rcond=None)
    rest = (got - M @ coef).T
    hum = np.array(_FIT.interference_hz(fs, n, [ft]) or [-1e9])
    # close to the tone: the remainder turned down to it, 2 ms at a time, and its lines found one by one, each as it comes
    # through the same fit (less its own mean over a block), the strongest first
    dec = max(1, int(round(0.002 * fs)))
    m, dur = blk // dec, max(at) + blk - min(at)
    turn = np.exp(-2j * math.pi * ft * np.arange(m * dec) / fs)
    ph0 = np.exp(-2j * math.pi * ft * np.array(at) / fs)
    y = 2.0 * (rest[:, :m * dec] * turn).reshape(len(at), m, dec).mean(axis=2) * ph0[:, None]
    tt = (np.array(at)[:, None] + (np.arange(m) + 0.5) * dec - 0.5) / fs
    res_hz, reach = fs / dur, NEAR_BLOCKS / T
    off = np.arange(0.3 / T, reach, 0.1 * res_hz)
    off = np.concatenate([-off[::-1], off])
    raw = np.exp(2j * math.pi * off[:, None, None] * tt[None])
    mean = raw.mean(axis=2)
    E = (raw - mean[:, :, None]).reshape(len(off), -1)
    y = (y - y.mean(axis=1, keepdims=True)).ravel()
    size, left, picked, amps = np.sum(np.abs(E) ** 2, axis=1), y, [], np.zeros(0)
    free = np.ones(len(off), dtype=bool)
    while len(picked) < NEAR_MOST and np.any(free):
        power = np.where(free, np.abs(E.conj() @ left) ** 2 / size, 0.0)
        j = int(np.argmax(power))
        if not power[j] > 10.0 ** (SEARCH_SEEN_DB / 10.0) * float(np.mean(np.abs(left) ** 2)):
            break
        picked.append(j)
        free &= np.abs(off - off[j]) > res_hz
        amps, *_ = np.linalg.lstsq(E[picked].T, y, rcond=None)
        left = y - E[picked].T @ amps
    tone_b = (coef[0] - 1j * coef[1 + len(others)]) * ph0 - (amps @ mean[picked] if picked else 0.0)
    tone = float(np.median(np.abs(tone_b)))
    if not tone > 0:
        return None
    near = [(ft + float(off[j]), float(abs(v))) for j, v in zip(picked, amps) if np.min(np.abs(hum - ft - off[j])) > HUM_OFF_HZ]
    # further off: each line standing out of the remainder's spectrum
    whole, kept = np.zeros(n), np.zeros(n)
    for s, r in zip(at, rest):
        whole[s:s + blk], kept[s:s + blk] = r, 1.0
    w = _S.window("hann", n)
    mag = 2.0 * np.abs(np.fft.rfft(whole * w)) / float(np.sum(kept * w))
    hz = np.arange(len(mag)) * fs / n
    ok = (hz >= 20.0) & (hz <= min(_T.UPPER_BAND_EDGE_HZ, 0.45 * fs))
    floor = float(np.median(mag[ok])) if np.any(ok) else math.inf
    ok[1:-1] &= (mag[1:-1] >= mag[:-2]) & (mag[1:-1] > mag[2:])
    ok &= (mag > floor * 10.0 ** (SEARCH_SEEN_DB / 20.0)) & (np.abs(hz - ft) > reach)
    sent = [float(ln.freq) * on_clock for ln in part.sent.lines if ln.channel == ch and float(ln.amp) > 0]
    for g in sent + list(hum):
        ok &= np.abs(hz - g) > HUM_OFF_HZ + 4.0 * fs / n
    far = [(float(hz[k]), float(mag[k])) for k in np.flatnonzero(ok)]
    noise = float(density or 0.0) / math.sqrt(T)                  # V RMS in one block
    ratio = (sum(v for _, v in near) + sum(v / (math.pi * abs(h - ft) * T) for h, v in far)) / tone + noise / tone
    dbv = lambda v: _db(v / math.sqrt(2.0))                       # noqa: E731
    line = max(near + far, key=lambda q: q[1], default=(None, 0.0))
    return {"levelDb": BLOCK_MOVE_TIMES * 20.0 * math.log10(1.0 + ratio),
            "stepS": BLOCK_MOVE_TIMES * math.asin(min(ratio, 1.0)) / (2.0 * math.pi * f), "ratio": ratio, "channel": ch,
            "toneDbv": dbv(tone), "lineHz": line[0], "lineDbv": dbv(line[1]) if line[1] > 0 else None,
            "noiseDbv": _db(noise) if noise > 0 else None, "near": [{"hz": h, "dbv": dbv(v)} for h, v in near]}


def _lasting_step(b: Mapping[str, Any], block: int) -> float:
    """The lasting step in time (s) at a block of a block report, from every block's timing: a constant, a slope (a fit
    made from the record takes part of a step into its ratio) and a step there, by least squares. 0 where fewer than two
    blocks lie on either side."""
    d = [_finite(v) for v in b.get("deviationsS") or ()]
    i = np.arange(len(d), dtype=float)
    if None in d or not 2 <= block <= len(d) - 3:
        return 0.0
    A = np.stack([np.ones(len(d)), i, np.where(i > block, 1.0, np.where(i == block, 0.5, 0.0))], axis=1)
    return float(np.linalg.lstsq(A, np.array(d), rcond=None)[0][2])


def player_tones(part: Part) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Where the player is stated as converting the files (converting) and the block check flags this record, whether
    every flag may be the player's own doing, which nothing here tells from a disturbed block: (why, in words, or None: the
    record is then judged as ever; what _block_moves read, or None). A flag may be where
    - what else is in the record explains it: its level change and its time step are both within _block_moves'; or
    - it is a level flag (a gap) in the record's first or last block, with a time step below one frame and a level change
      within the same or SETTLING_LEVEL_DB: a player's long filter still settles there, and frames lost or played twice
      are whole ones.
    A level flag of the check's own compares a block with the few round it and gives no step of its own, so its level is
    also taken against the whole record's, and its step as _lasting_step has it: a slip or a drop among blocks that the
    lines move alike does not pass for one of them. One flag that is neither has the whole record judged as ever. A record with no tone is not asked: the block check
    follows a tone, and runs on none."""
    b = part.blocks
    if not (isinstance(b, Mapping) and b.get("word") == "failed" and timed_as_sine(part)):
        return None, None
    flags = [fl for fl in b.get("flagged") or () if isinstance(fl, Mapping) and fl.get("kind") in _BK.HARD_KINDS]
    got = _block_moves(part)
    if not flags or got is None:
        return None, got
    frame_s, last, moved, settling = _frame_of(part)[0], len(b.get("tS") or ()) - 1, False, []
    for fl in flags:
        n, levels = int(fl.get("block") or 0), b.get("levelDb") or ()
        level = max(abs(float(fl.get("levelDb") or 0.0)), abs(_finite(levels[n]) or 0.0) if n < len(levels) else 0.0)
        step = abs(float(fl["stepS"]) if fl.get("stepS") is not None else _lasting_step(b, n))
        if level <= got["levelDb"] and step <= got["stepS"]:
            moved = True
        elif (fl["kind"] == "gap" and fl.get("block") in (0, last) and step < frame_s
              and level <= max(got["levelDb"], SETTLING_LEVEL_DB)):
            settling.append("start" if fl["block"] == 0 else "end")
        else:
            return None, got
    said = []
    if moved:
        said.append(f"The other lines and the noise in this record can shift a block by up to {_X.db(got['levelDb'])} and "
                    f"{_time(got['stepS'])} from its neighbours, {CONVERTED_BLOCK_WORDS}")
    if settling:
        said.append(f"The player's filter is still settling at the record's {' and '.join(dict.fromkeys(settling))}, so a "
                    f"timing step of less than one frame there is not judged.")
    return " ".join(said), got


def _periods_judged(part: Part, frame_s: float, info: Dict[str, Any], flags: Dict[str, List[str]],
                    sizes: Mapping[str, Dict[str, Any]], timed: bool) -> List[str]:
    """One record's periods and its tone's timing where the player is stated as converting the files (converting) [issue 7]:
    sizes has what each flagged channel's blocks are (_period_size). A flag that a change of DC explains is none, and the
    change is noted. Blocks that a slip of PERIOD_SLIP_FAILS_S or more could have made fail, as every flag does with a player
    that converts nothing, and so do smaller ones in a record whose tone, on either channel, is shifted for good
    (_lasting_shift). Any other is a doubt, said with its size: the list returned. A lasting shift of PERIOD_SLIP_FAILS_S or
    more fails without a flagged block too (timed: whether the record's timing may be asked, so not where the player's own
    tones move it): one in the middle of a record of two periods moves most of its blocks, and none stands out; a smaller
    one is then a doubt. A failure goes into flags, and each channel's figures into info["periods"]."""
    periods, said = info.get("periods") or {}, []
    for ch, size in sizes.items():
        pb = periods[ch]
        if size["dc"]:
            pb["dcChange"] = size["dc"]
            info.setdefault("notes", []).append(_dc_words(ch, size["dc"]))
            if size.get("beside") and not size["hits"]:
                pb["judged"] = "cannot tell"
                said.append(f"Successive periods differ because the DC offset changes {' or '.join(dict.fromkeys(_time(t) for t in size['dc']['atS']))} "
                            f"into the record ({ch}). A slip of {_time(PERIOD_SLIP_FAILS_S)} or more near it can't be ruled out, because "
                            "the tone is too weak compared with the noise there.")
        if size["why"] != UNSIZED_WORDS:
            pb["flagged"], pb["worstTimes"] = size["flagged"], size["times"]
    sizes = {ch: size for ch, size in sizes.items() if size["hits"]}
    if not sizes and not timed:
        return said
    spans = [s for size in sizes.values() for s in size["spans"]]
    asked = sorted({t for size in sizes.values() for t in size["at"]})
    shifts = {ch: _lasting_shift(part, ch, spans, asked) for ch in periods}
    # (the largest step of each channel: where two were fitted together, either may be it)
    steps = {ch: max([s, s.get("second") or s], key=lambda v: abs(v["shiftS"])) for ch, s in shifts.items() if s.get("shifted")}
    moved = [ch for ch, v in steps.items() if sizes or abs(v["shiftS"]) >= PERIOD_SLIP_FAILS_S]
    little = [ch for ch, size in sizes.items() if size["mostS"] is not None and size["mostS"] < PERIOD_SLIP_FAILS_S]
    for ch, pb in periods.items():
        pb["lastingShift"] = shifts[ch]
        if ch not in sizes:
            continue
        size, doubt = sizes[ch], ch in little and not moved
        pb.update(slipS=size["slipS"], slipMostS=size["mostS"], frameS=frame_s, judged="cannot tell" if doubt else "failed")
        if doubt:
            said.append(_small_words(ch, size, shifts[ch]))
        else:
            why = f", and a slip of {_time(PERIOD_SLIP_FAILS_S)} or more there can't be ruled out, because {size['why']}" if size["why"] else ""
            flags.setdefault(f"a period departs from the periods beside it {_time(pb['flagged'][0])} into the record{why}", []).append(ch)
    if moved and (little or not sizes):
        # (said where a size alone would have left a doubt: a larger slip's shift is known only to whole cycles of the tone)
        s = steps[max(moved, key=lambda ch: shifts[ch]["times"])]
        flags.setdefault(f"from {_time(s['atS'])} into the record, the tone is shifted by {_time(abs(s['shiftS']))}", []).extend(moved)
    if not sizes and not moved:
        # (a smaller shift is no slip for certain, but it is found: the record is not passed over)
        for ch, s in steps.items():
            periods[ch]["judged"] = "cannot tell"
            said.append(f"Successive periods differ. From {_time(s['atS'])} into the record ({ch}), the tone stays shifted by "
                        f"{_time(abs(s['shiftS']))}. A shift of less than {_time(PERIOD_SLIP_FAILS_S)} fails the check only if single blocks "
                        "also stand out, because a clock can shift that much without losing a sample.")
    return said


def _slip_unseen(info: Mapping[str, Any], sine: bool) -> Optional[str]:
    """Why a record of a converting player in which nothing is flagged could not have shown what fails, a slip of
    PERIOD_SLIP_FAILS_S: neither its periods nor its tone's timing could, on any channel; None where one could."""
    periods = list((info.get("periods") or {}).values())
    seen = [float(v) for pb in periods for v in (pb.get("smallestSlipS"), (pb.get("lastingShift") or {}).get("wouldShowS")) if v]
    if seen and min(seen) <= PERIOD_SLIP_FAILS_S:
        return None
    said = [f"it could not show a slip of {_time(PERIOD_SLIP_FAILS_S)}"]
    why = next((s["why"] for pb in periods for s in [pb.get("lastingShift") or {}] if s.get("why")), None)
    if why or not periods or not sine:
        why = why or ("it holds fewer than two periods" if not periods else "its signal is not one steady tone")
        said.append(f"It could not be tested for a lasting shift, because {why}")
    if seen:
        said.append(f"The smallest slip it could show is about {_time(min(seen))}")
    return ". ".join(said)                                 # (its last full stop is the caller's, where it stands in a text)


def _continuity_long(parts: Sequence[Part], status=None, converts: bool = False) -> PathCheck:
    # [design 6.2] dropouts and data errors, the program's own check: the stream's flags, the block report of
    # [design 7.3], the pilots of [design 8.5] (a part with no tone strong enough to time, [design errata E19]), each
    # period against the others, and the predictor; the smallest slip the records could show beside them [design 7.3]
    name = "continuity"
    under, over, have_status = _status_flags(status)
    figs: Dict[str, Any] = {"underruns": under, "overloads": over, "parts": {}}
    where = status.get("where") if isinstance(status, Mapping) else None
    failed_words: List[str] = []

    def counts(u: int, o: int) -> str:
        return f"{u} underrun{'s' * (u != 1)} and {o} overload{'s' * (o != 1)}"
    if where:
        figs["statusFrom"] = where
        failed_words.append("the stream reported " + "; ".join(f"{counts(u, o)} after {lb}" for lb, u, o in where))
    elif under or over:
        failed_words.append(f"the stream reported {counts(under, over)}")
    checked, not_checked, slips = [], [], []
    by_pilots: List[str] = []            # parts timed by their pilots [design 7.3, 8.5]
    by_periods: List[str] = []           # parts whose periods could show a slip, no tone fit judging them [design 6.2]
    pilot_doubts: List[str] = []         # parts whose pilots depart by what is not whole frames
    block_doubts: List[str] = []         # parts whose block check could not tell [design 7.3]
    pilot_departs: List[str] = []        # parts whose pilots depart by what is not whole frames: their own records,
                                         # read inside the pilots' span, can't clear it [design 7.3; design errata E19]
    not_timed: List[str] = []            # records with no smallest slip at all: nothing in them was checked
    tones: Dict[str, str] = {}           # records whose flagged block a converting player's own tones may be: why (player_tones)
    unseen: Dict[str, str] = {}          # ... and those that could not have shown a slip as small as fails with it: why
    small: Dict[str, str] = {}           # records of a converting player whose flagged periods are too small for a slip: said
    by_blocks: Dict[str, Tuple[str, bool]] = {}   # records whose slip quoted rests on their block check: what it tried,
                                         # and whether nothing else could show one frame [design 7.3]
    lost: List[str] = []                 # records that may have lost frames as they were captured: a break there would be
                                         # the capture's, not the stream's
    set_aside: Dict[str, str] = {}       # records the program itself does not time, no pilots played: why (_set_aside)
    dop_frames: Dict[str, float] = {}    # DSD records, held to one DoP carrier frame: that frame (_frame_of)
    unread: Dict[str, str] = {}          # the ends of a record its block check did not read, in words [design 7.3]
    # every record: a part's own, one range up and its first range read again [design 7.2 items 2, 3]
    for label, part in _records(parts):
        info: Dict[str, Any] = {}
        frame_s, frame_dsd = _frame_of(part)
        if (getattr(part.capture, "meta", None) or {}).get("losses"):
            figs["parts"][label] = {"flags": [], "smallestSlipS": None, "frameS": frame_s, "lost": True}
            lost.append(label)
            continue
        slip = math.inf
        flags: Dict[str, List[str]] = {}      # what was found -> the channels it was found on
        blocks = part.blocks
        block_tried = None                    # the block check's own words on where it tried a slip, where it set one
        block_slip = math.inf                 # the smallest slip the block check could show, where it confirms
        other_slip = math.inf                 # ... and the smallest the pilots, the predictor or the periods could
        if isinstance(blocks, Mapping) and not timed_as_sine(part):
            # a square's blocks are read as a sine's (its fundamental) by the analysis; that reading is kept with the
            # part but does not decide its continuity (timed_as_sine)
            info["blocksNotUsed"] = NOT_A_SINE_WORDS.format(db=_X.num(PREDICT_OWN_UNDER_DB, "dB"))
        elif isinstance(blocks, Mapping):
            bw = blocks.get("word")
            ends = [_finite(v) or 0.0 for v in blocks.get("unreadS") or ()]
            if len(ends) == 2 and max(ends) > 0:
                info["unreadS"] = ends
                unread[label] = unread_ends(ends)
            if bw == "failed":
                flags.setdefault(BLOCK_FLAG, [])
            s = blocks.get("smallestSlipS", blocks.get("smallest_slip_s"))
            s = float(s) if s is not None and math.isfinite(float(s)) else None
            # only a block check that confirms showed the slip it could show: one that cannot tell (blocks off the fit
            # that no slip explains, or a smallest slip over a frame) gives none, so the record's periods may still
            # show one, and it is said [design 7.3]
            # [design 7.3; DoP 1.1 §2]: a block check that could not tell only because its smallest slip is over the
            # frame it was given (one DSD sample), and nothing else, confirms against the frame counted here
            own_frame = _finite(blocks.get("frameS"))
            over_own = (bw == "cannot tell" and s is not None and not blocks.get("flagged") and own_frame is not None
                        and own_frame < s <= frame_s)
            if s is not None and (bw == "confirmed" or over_own):
                slip = min(slip, s)
                block_slip = s
                bt = str(blocks.get("text") or "")
                at = bt.find(BLOCK_TRIED_FROM)
                block_tried = (bt[at + len(BLOCK_TRIED_FROM):].strip().rstrip(".") if at >= 0
                               else _block_tried_words(int(blocks.get("blocks") or 0)) if over_own
                               else BLOCK_TRIED_WORDS)
                if over_own:
                    info["blocksOverOwnFrame"] = True
            elif bw == "cannot tell":
                bt = str(blocks.get("text") or "").strip().rstrip(".")
                bt = bt[len("Cannot tell: "):] if bt.startswith("Cannot tell: ") else "the block check could not tell"
                block_doubts.append(f"{label}: {bt}")
                info.setdefault("doubts", []).append(f"the block check can't tell: {bt}")
            info["blocks"] = bw
        # the last bullet of [design 7.3], [design 8.5; design errata E19]: a part played between two pilots is timed by
        # them too, the second pilot's phase
        # against where the first predicts it (the signal between may carry no tone strong enough to time)
        pc_p = _pilots_check(part)
        if pc_p is not None:
            info["pilots"] = {k: pc_p[k] for k in ("word", "text", "departureS", "frames", "wholeFrames", "thresholdS",
                                                   "smallestSlipS", "frameS", "channel")}
            by_pilots.append(label)
            if pc_p["word"] == "failed":
                flags.setdefault(f"the pilots show a slip between them: {pc_p['text'][len('Failed: '):].rstrip('.')}",
                                 [])
            elif pc_p["departs"]:
                pilot_doubts.append(f"{label}: {pc_p['text'][len('Cannot tell: '):].rstrip('.')}")
                info.setdefault("doubts", []).append(f"the pilots can't tell: {pc_p['text'][len('Cannot tell: '):].rstrip('.')}")
                pilot_departs.append(label)
            else:
                slip = min(slip, float(pc_p["smallestSlipS"]))
                other_slip = min(other_slip, float(pc_p["smallestSlipS"]))
        else:
            # played between pilots that could not be timed (the runner keeps meta "pilots" with its "why", and no
            # "pilotFit"): the part had pilots, so "none was played between pilots" would be false; it can't tell
            pil = (getattr(part.capture, "meta", None) or {}).get("pilots")
            if isinstance((getattr(part.capture, "meta", None) or {}).get("closingPilot"), Mapping):
                # the test-file route: the file's header pilot and its closing pilot time the clock (app.dacsource),
                # but are not in the part's record, nor in one record together
                info["pilots"] = {"word": "cannot tell", "text": f"Cannot tell: {FILE_PILOTS_WORDS}."}
                pilot_doubts.append(f"{label}: {FILE_PILOTS_WORDS}")
                info.setdefault("doubts", []).append(f"the pilots can't tell: {FILE_PILOTS_WORDS}")
            elif isinstance(pil, Mapping) and pil:
                why = str(pil.get("why") or "their phases could not be read from the record").strip().rstrip(".")
                words = f"the pilots around it were played but could not be timed ({why[:1].lower()}{why[1:]})"
                info["pilots"] = {"word": "cannot tell", "text": f"Cannot tell: {words}."}
                pilot_doubts.append(f"{label}: {words}")
                info.setdefault("doubts", []).append(f"the pilots can't tell: {words}")
        by_tones, margin = player_tones(part) if converts else (None, None)
        if margin is not None:
            info["blockMoves"] = margin                # (why the flag was judged, or was not)
        if by_tones:
            # the player is stated as converting the files: the block flagged here can't be told from its own tones
            flags.pop(BLOCK_FLAG, None)
            seen = "; ".join(str(fl.get("words") or "").strip() for fl in part.blocks.get("flagged") or ()
                             if isinstance(fl, Mapping)).replace("; ", ", ")
            info["blocks"] = "cannot tell"
            info["playerTones"] = True
            info["doubts"] = [f"{by_tones} {seen[:1].upper()}{seen[1:]}".strip()] + info.get("doubts", [])
            tones[label] = by_tones
        sine = timed_as_sine(part)
        by_period = math.inf             # the smallest slip the period comparison could show on any channel
        sizes: Dict[str, Dict[str, Any]] = {}     # the player stated as converting: each flagged channel's size as a slip
        for ch in _driven(part):
            if not _judged_by_measurement(part, ch):
                info.setdefault("notJudged", []).append(ch)
                continue
            pb = _period_bursts(part, ch)
            if pb is not None:
                info.setdefault("periods", {})[ch] = pb
                if pb["flagged"] and converts:
                    sizes[ch] = _period_size(part, ch)
                elif pb["flagged"]:
                    flags.setdefault(f"a period departs from the periods beside it "
                                     f"{_time(pb['flagged'][0])} into the record", []).append(ch)
                elif pb.get("smallestSlipS") is not None:
                    by_period = min(by_period, float(pb["smallestSlipS"]))
            ln = _one_tone(part, ch)
            if ln is not None:
                x = _predictor_span(part, ch)
                r = _Rec(part, ch)
                if x is not None and r.seen(float(ln.freq)):
                    pr = predictor(x)
                    info.setdefault("predictor", {})[ch] = pr
                    dc = _dc_steps(x, float(part.capture.fs), float(ln.freq)) if pr["flagged"] and converts else None
                    if dc:
                        pr["dcSteps"] = dc
                    elif pr["flagged"]:
                        flags.setdefault(f"the predictor finds a splice near capture frame {pr['flagged'][0]}",
                                         []).append(ch)
                    # The smallest slip shown is set by the worst place for it, a crest of the tone, where one frame
                    # leaves only a bend in the residual (one_frame_spike); a smaller slip leaves a spike smaller in
                    # proportion. PREDICT_MARGIN more deviations, so the noise on that sample can't hide it.
                    a = r.amp(float(ln.freq))
                    spike = a * one_frame_spike(float(ln.freq), 1.0 / frame_s, float(part.capture.fs))
                    if spike > 0 and pr["residualSd"] > 0:
                        need = (PREDICT_TIMES + PREDICT_MARGIN) * pr["residualSd"]
                        slip = min(slip, frame_s * need / spike)
                        other_slip = min(other_slip, frame_s * need / spike)
                        info.setdefault("oneFrameSpikeTimes", {})[ch] = spike / pr["residualSd"]
        small_said = _periods_judged(part, frame_s, info, flags, sizes, sine and not by_tones) if converts else []
        for ch, pr in (info.get("predictor") or {}).items():
            said = ((info.get("periods") or {}).get(ch) or {}).get("dcChange")
            for dc in pr.get("dcSteps") or ():
                if not said or min(abs(dc["atS"] - t) for t in said["atS"]) > 2 * BURST_BLOCK_S:
                    info.setdefault("notes", []).append(_dc_words(ch, dc))
        for ch in sizes:
            pb = info["periods"][ch]
            if not pb["flagged"] and pb.get("smallestSlipS") is not None:
                by_period = min(by_period, float(pb["smallestSlipS"]))
        if small_said:
            info["smallDeparture"] = True
            info["doubts"] = small_said + info.get("doubts", [])
            small[label] = " ".join(small_said)
        # [design 6.2, 7.3]: a part no tone fit judges (a square, the headroom forms, an impulse: not a sine) is judged
        # by its pilots and its periods, and so is one nothing else could time; the periods' figure counts beside the
        # pilots'
        if math.isfinite(by_period) and (not sine or not math.isfinite(slip)):
            info["periodsSmallestSlipS"] = by_period
            slip = min(slip, by_period)
            other_slip = min(other_slip, by_period)
            if by_period <= frame_s:
                by_periods.append(label)
        info["smallestSlipS"] = slip if math.isfinite(slip) else None
        info["frameS"] = frame_s
        if frame_dsd:
            info["frameDsdSamples"] = frame_dsd
            dop_frames[label] = frame_s
        found = [w + (f" ({', '.join(chs)})" if chs else "") for w, chs in flags.items()]
        info["flags"] = found
        figs["parts"][label] = info
        if found:
            failed_words.append(f"{label}: " + "; ".join(found))
        if (by_tones or small_said) and not found:
            continue                         # (its word is "cannot tell", whatever slip its periods could show)
        if converts and not found and math.isfinite(slip) and slip <= frame_s and (why := _slip_unseen(info, sine)):
            info["slipUnseen"] = True
            info["doubts"] = [why] + info.get("doubts", [])
            unseen[label] = why
            continue
        aside = None if found or (math.isfinite(slip) and slip <= frame_s) else _set_aside(part)
        if aside:
            # [design 7.3, 8.5; design errata E19]: a record the program itself does not time, and played without the
            # pilots that would, is named and left out of the run's word; it is not a record that could have been
            # timed and was not
            info["setAside"] = aside
            set_aside[label] = aside
        elif math.isfinite(slip):
            slips.append(slip)
            (checked if slip <= frame_s else not_checked).append(label)
            # [design 7.3]: the block check's words on what it tried go with the record wherever the slip quoted rests
            # on it, that is wherever no other witness could show a slip as small; "alone" where none could show one
            # frame
            if block_tried and slip <= frame_s and block_slip < other_slip:
                by_blocks[label] = (block_tried, other_slip > frame_s)
        else:
            # nothing in this record could show a slip of any size: it was not checked, and a run that holds it is
            # not confirmed on its other records [design 7.3; design errata E19]
            not_timed.append(label)
    smallest = min(slips) if slips else None
    figs["smallestSlipS"] = smallest
    figs["checked"] = checked
    figs["notChecked"] = not_checked
    figs["byPilots"] = by_pilots
    figs["byPeriods"] = by_periods
    figs["notTimed"] = not_timed
    figs["pilotDeparts"] = pilot_departs
    figs["byBlocksAlone"] = [lb for lb, (_, alone) in by_blocks.items() if alone]
    figs["slipByBlocks"] = list(by_blocks)
    figs["setAside"] = list(set_aside)
    if tones:
        figs["playerTones"] = list(tones)
    if small:
        figs["smallDepartures"] = list(small)
    if unseen:
        figs["slipUnseen"] = list(unseen)
    if lost:
        figs["lostIn"] = list(lost)
    # [design 7.3; DoP 1.1 §2]: which frame a DSD record was held to, said
    held = [lb for lb in dop_frames if lb not in set_aside]
    dop_w = ""
    if held:
        fr = max(dop_frames[lb] for lb in held)
        dop_w = (f" The DSD recording{'s' * (len(held) != 1)} ({', '.join(held)}) {'are' if len(held) != 1 else 'is'} "
                 f"checked for a slip of one DoP frame, 16 DSD samples ({_time(fr)}), the least that DoP can drop or "
                 f"repeat (DoP 1.1), not of one DSD sample.")
    if failed_words:
        # (why each record was left out is in its row and its figures)
        aside_w = f" Not judged for continuity: {', '.join(set_aside)}." if set_aside else ""
        return PathCheck(name, "failed", "Continuity: " + "; ".join(failed_words) + "." + aside_w + dop_w, figs)
    slip_words = f"the smallest slip these records could show is {_time(smallest)}" if smallest else ""
    # timed by its pilots only where they could show a slip of one frame themselves [design 7.3]
    timed = [p for p in by_pilots if p in checked and p not in pilot_departs
             and (figs["parts"][p]["pilots"].get("smallestSlipS") or math.inf) <= figs["parts"][p]["frameS"]]
    pilots_w = f"; timed with the pilot tones around them: {', '.join(timed)}" if timed else ""
    limit_w = f" {PILOTS_LIMIT_WORDS}." if timed else ""       # (after the result, a sentence of its own)
    periods_w = (f"; checked by their periods (6.2), no tone fit judging them: "
                 f"{', '.join(p for p in by_periods if p in checked)}" if any(p in checked for p in by_periods) else "")
    # [design 7.3; dac.clock.blocks]: the block check vouches only for the places it tried, none within half a block
    # of the blocks' ends; where the slip quoted for a record rests on it, its words go with the result
    blocks_w = "".join(f"; {lb} checked by its block check alone, which tried a slip at {w}" if alone else
                       f"; {lb}'s smallest slip is its block check's, which tried a slip at {w}"
                       for lb, (w, alone) in by_blocks.items())
    # [design 7.3]: the ends its block check left unread, said for every record checked, whatever showed the slip
    # quoted; not where the pilots time the whole stretch, nor again where the block check's own words said it
    blocks_w += "".join(f"; the block check did not read {lb}'s {w}" for lb, w in unread.items()
                        if lb in checked and lb not in timed and "not read" not in by_blocks.get(lb, ("",))[0])
    tones_w = "".join(f" {lb}: {w[:1].lower()}{w[1:]}" for lb, w in list(tones.items()) + list(small.items()))
    tones_w += "".join(f" {lb}: {w}." for lb, w in unseen.items())
    doubt_w = limit_w + tones_w + ((f" The pilots can't tell for {'; '.join(pilot_doubts)}." if pilot_doubts else "")
               + (f" The block check can't tell for {'; '.join(block_doubts)}." if block_doubts else ""))
    plain = [lb for lb in not_timed if not any(d.startswith(lb + ": ") for d in pilot_doubts + block_doubts)]
    nothing_w = (f" Nothing could show a slip in {', '.join(plain)}: no tone to time, no pilots round it and no "
                 f"periods to compare." if plain else "")
    nothing_w += ("".join(f" Not judged for continuity: {lb}, {why}." for lb, why in set_aside.items()))
    if lost:
        nothing_w += f" Not judged, because part of the recording may be missing: {', '.join(lost)}."
    # a set-aside record's block check that could not tell is said, but does not hold the run's word
    block_doubts_held = [d for d in block_doubts if not any(d.startswith(lb + ": ") for lb in set_aside)]
    rest = (f" ({', '.join(not_checked)} could not show a slip of one frame)" if not_checked else "")
    # [design 7.3]: a record that could not show a slip of one frame answers "cannot tell", so a run that holds one is
    # not confirmed on its other records
    if checked and not not_timed and not not_checked and not pilot_departs and not tones and not small and not unseen and not lost:
        flagw = "" if have_status else "; no stream flags on this route"
        return PathCheck(name, "confirmed",
                         f"No dropout, repeat or splice in {', '.join(checked)}{rest}; {slip_words}{pilots_w}{periods_w}{blocks_w}"
                         f"{flagw}."
                         f"{doubt_w}{nothing_w}{dop_w}", figs)
    if checked:
        # [design 6.2, 7.3; design errata E19]: a pilot departure is cleared only by evidence over the same stretch; a
        # record's periods and predictor read its grid's span alone, not the ends between it and the pilots
        buts = (["not every record could show a slip"] if not_timed or not_checked or tones or small or unseen or lost else []) + (
            [f"the pilots round {', '.join(pilot_departs)} depart from where the first predicts the second, and "
             f"{'that record' if len(pilot_departs) == 1 else 'those records'}' own periods and samples, read "
             f"inside the pilots' span, can't clear what lies between them and the pilots"] if pilot_departs else [])
        return PathCheck(name, "cannot tell",
                         f"No dropout, repeat or splice in {', '.join(checked)}{rest}; {slip_words}{pilots_w}"
                         f"{periods_w}{blocks_w}; but {' and '.join(buts)}.{doubt_w}{nothing_w}{dop_w}", figs)
    if slips:
        # the frame each record was held to: a DSD record's is one DoP frame [design 7.3; DoP 1.1 §2]
        dsd = [lb for lb in not_checked if lb in dop_frames]
        frame_w = ("one frame of the DAC's rate" if not dsd else
                   "one DoP frame (16 DSD samples)" if len(dsd) == len(not_checked) else
                   "one frame (PCM: one sample period at the DAC's rate; DSD: one DoP frame of 16 DSD samples)")
        return PathCheck(name, "cannot tell",
                         f"Nothing flagged, but {slip_words}, more than {frame_w}.{doubt_w}"
                         f"{nothing_w}{dop_w}", figs)
    if pilot_doubts or block_doubts_held or tones or small or unseen:
        return PathCheck(name, "cannot tell", f"Nothing flagged.{doubt_w}{nothing_w}{dop_w}", figs)
    if lost and len(lost) == len(figs["parts"]):
        return PathCheck(name, "not shown", LOST_WORDS, figs)
    return PathCheck(name, "not shown", "Nothing flagged, and no record here could have shown a slip: none carries a "
                                        "tone strong enough to time, none was played between pilots, and none "
                                        f"repeats often enough for its periods to show one.{doubt_w}{nothing_w}"
                                        f"{dop_w}", figs)


# ---------------------------------------------------------------------------------------------------------------------
# [design 12.3] Left, then right

def _channels(left_only: Optional[Part], right_only: Optional[Part]) -> PathCheck:
    # [design 12.3]: the guided check, the program's own
    name = "channels"
    figs: Dict[str, Any] = {}
    words, parts = [], []
    for want, part in (("L", left_only), ("R", right_only)):
        side = "left" if want == "L" else "right"
        if part is None:
            words.append("not shown")
            parts.append(f"the {side} tone was not played")
            continue
        ln = _main_line(part, want) or _main_line(part, "L") or _main_line(part, "R")
        if ln is None:
            raise ValueError(f"the {side}-only part carries no tone")
        f = float(ln.freq)
        other = "R" if want == "L" else "L"
        ro, rx = _Rec(part, want), _Rec(part, other)
        own, cross = ro.amp(f), rx.amp(f)
        so, sx = ro.seen(f), rx.seen(f)
        apart = _db(own / cross) if own > 0 and cross > 0 else (math.inf if own > 0 else -math.inf)
        figs[side] = {"ownV": own, "otherV": cross, "apartDb": apart if math.isfinite(apart) else None,
                      "ownSeen": bool(so), "otherSeen": bool(sx)}
        if so and (not sx or apart >= CHANNEL_APART_DB):
            words.append("confirmed")
            parts.append(f"the {side} tone on the {side} input"
                         + (f", {_X.db(apart)} over the other" if sx else ", nothing on the other"))
        elif sx and (not so or -apart >= CHANNEL_APART_DB):
            words.append("failed")
            parts.append(f"the {side} tone came out on the {'right' if want == 'L' else 'left'} input")
        elif so and sx:
            words.append("failed")
            parts.append(f"the {side} tone came out on both inputs ({_X.db(apart, signed=True)} apart): mixed")
        else:
            words.append("cannot tell")
            parts.append(f"the {side} tone can't be seen on either input")
    w = _worst(words)
    swapped = (figs.get("left", {}).get("otherSeen") and figs.get("right", {}).get("otherSeen")
               and words == ["failed", "failed"])
    tail = ": the channels are swapped" if swapped and "mixed" not in " ".join(parts) else ""
    return PathCheck(name, w, "; ".join(parts).capitalize() + tail + ".", figs)


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] DoP

_DOP_HEADS = {"confirmed": "The DAC decodes the DoP stream: ", "failed": "DoP failed: ", "not shown": "DoP: ",
              "cannot tell": "DoP: "}


DOP_SILENT_PARTS = ("dsd:silence", "dsd:zero")   # [design 10.3 S4]: the DSD records with no tone, on which the DoP check
                                                 # reads the floor beside the decoded noise


def dop_silent(inp: MeasInput) -> List[Part]:
    """The run's DSD records with no tone, for the DoP check and S11 alike."""
    return [inp.part(n) for n in DOP_SILENT_PARTS if inp.has(n)]


def _dop_floor(p: Part, ch: str, tone: float, own_tone_sacd: Optional[float], own_noise: float,
               noise: float) -> Optional[Dict[str, Any]]:
    """[design 6.2 DoP, 10.3 S4] The floor a silent DSD record shows on channel ch in 20 Hz to 20 kHz, the DAC's and the
    analyzer's own, read as _dop reads the decoded noise (the same window and band). What the record's own stream leaves
    in the band is taken off (the modulator fed zero leaves its own noise there; the silence pattern carries nothing in
    the band), scaled to volts by the decoded tone (mean-square volts) against its level as sent. Then the stream's own
    noise beside the tone (own_noise, dB re the tone) and that floor added as powers, and the decoded noise (noise, dB re
    the tone) against the sum. None where the record can't be read on ch or its stream's own noise is not known. The
    program's own comparison: it shows whether the noise over the stream's own is more than the floor, never that the
    stream's own noise arrived."""
    if p.capture.overloaded or not isinstance(p.sent, DsdStream):
        return None
    r = _Rec(p, ch)
    figs = p.sent.figures or {}
    left = ((figs.get("channels") or {}).get(ch) or figs).get("noiseDbSacd")
    if getattr(p.spec, "kind", None) != "silence" and (left is None or own_tone_sacd is None):
        return None
    taken = tone * 10.0 ** ((float(left) - own_tone_sacd) / 10.0) if left is not None and own_tone_sacd is not None else 0.0
    floor = max(_S.band_power(r._windowed(), 20.0, min(_T.UPPER_BAND_EDGE_HZ, r.fs / 2.0)) - taken, 0.0)
    total = 10.0 * math.log10(10.0 ** (own_noise / 10.0) + floor / tone)
    return {"record": p.name, "floorDb": 10.0 * math.log10(floor / tone) if floor > 0 else None,
            "floorDbv": 10.0 * math.log10(floor) if floor > 0 else None, "rangeDbv": p.capture.input_range,
            "sumDb": total, "overSumDb": noise - total}


def _dop_floor_words(fl: Mapping[str, Any], tone_range: Optional[int]) -> str:
    """The comparison of _dop_floor in words."""
    floor = _X.db(fl["floorDbv"], "dBV") if fl["floorDbv"] is not None else "no higher than its own stream's noise"
    on = (f", on the {_X.num(fl['rangeDbv'], 'dBV', signed=True)} range (the tone's: "
          f"{_X.num(tone_range, 'dBV', signed=True)})" if fl["rangeDbv"] != tone_range else "")
    d = float(fl["overSumDb"])
    said = ("the noise floor explains it" if d <= DOP_MATCH_DB else "the noise floor does not explain all of it")
    return (f"the noise floor measured with {fl['record']} (the DAC's and the analyzer's) is {floor}{on}. With the stream's "
            f"own noise added (as powers) it is {_X.db(fl['sumDb'])}. The decoded noise differs from that by {_db2(d)}: {said}")


def _own_words(name: str, got: float, own: Optional[float]) -> str:
    """One decoded figure against the stream's own as sent, by itself [design 6.2 DoP]."""
    if own is None:
        return f"{name} {_X.db(got)}, the stream's own {name} not known"
    tol = _X.num(DOP_MATCH_DB, "dB")
    how = (f"more than {tol} above the stream's own {_X.db(own)}" if got - own > DOP_MATCH_DB else
           f"more than {tol} below the stream's own {_X.db(own)}" if own - got > DOP_MATCH_DB else
           f"within {tol} of the stream's own {_X.db(own)}")
    return f"{name} {_X.db(got)}, {how}"


def _dop(part: Part, stream: Optional[DsdStream] = None,
         full_scale_v: Optional[float | Mapping[str, float]] = None, silent: Sequence[Part] = (),
         estimated: Optional[Mapping[str, str]] = None, unplaced: Optional[Mapping[str, str]] = None) -> PathCheck:
    """[design 6.2] DoP: confirmed only when the decoded tone is at its expected level (0 dB SA-CD reaching PCM full
    scale less the DSD-to-PCM offset, 0 or about -6 dB, [design 9.2; SA-CD Part 2 E.1]) and its noise and THD+N match
    the stream's own as sent; the level and the match are each read and said. The level needs the PCM full-scale
    output (full_scale_v, volts RMS; one figure for every channel, or {"L": V, "R": V}, each channel's own, since a
    balance moves one channel only [design 6.1, 13.1]): without it, "not shown". "Locked" is said only where the level
    is the witness [design 4.4]. The program's own check; a stream out of lock is the hiss of [design 4.4]. What it
    shows is decoding, level, noise and distortion, never that every payload bit arrived: a payload inverted with its
    markers kept [DoP 1.1 §2] decodes to the same powers, the output only changing polarity. silent: the run's DSD
    records with no tone (DOP_SILENT_PARTS): where the decoded noise is over the stream's own, the floor each shows is
    said beside it (_dop_floor; figures "floors") and the word stays, since a floor hides whether the stream's own noise
    arrived. estimated: {channel: where its full scale came from} for each figure not measured at full scale (a gain read
    lower down, or a figure given): a DAC that puts out less at full scale than its gain makes would read the same, so it
    places the tone but is no witness: "cannot tell", never "confirmed" (figures "fullScaleMeasured" False). unplaced:
    {channel: _saved_on's code} for one measured at full scale, but on an input range whose step to this capture's is not
    known (figures "rangeWhy"): its words are in `estimated` too, and it confirms no more than an estimate."""
    name = "dop"
    stream = stream if stream is not None else part.sent
    if not isinstance(stream, DsdStream):
        raise ValueError("the DoP check needs the DsdStream as sent")
    if isinstance(full_scale_v, Mapping):
        fs_by = {str(c): float(v) for c, v in full_scale_v.items() if v and float(v) > 0}
    else:
        one = float(full_scale_v) if full_scale_v and full_scale_v > 0 else None
        fs_by = {c: one for c in _PCM_CHANNELS} if one else {}
    # "fullScaleV": the first channel's figure (the one figure when one was given); each channel's own in its entry
    figs: Dict[str, Any] = {"channels": {}, "fullScaleV": next((fs_by[c] for c in _PCM_CHANNELS if c in fs_by), None)}
    words, parts = [], []
    own_all = stream.figures or {}
    for ch in _PCM_CHANNELS:
        lns = [ln for ln in stream.lines if ln.channel == ch and getattr(ln, "role", "tone") == "tone"
               and float(ln.amp) > 0]
        if not lns:
            continue
        ln = max(lns, key=lambda q: float(q.amp))
        f = float(ln.freq)
        r = _Rec(part, ch)
        own = (own_all.get("channels") or {}).get(ch) or own_all
        own_thdn, own_noise = own.get("thdnDb"), None
        if own.get("noiseDbSacd") is not None and own.get("toneDbSacd") is not None:
            own_noise = float(own["noiseDbSacd"]) - float(own["toneDbSacd"])
        sp = r._windowed()
        tone = _S.line_power(sp, f)
        top = min(_T.UPPER_BAND_EDGE_HZ, r.fs / 2.0)
        band = _S.band_power(sp, 20.0, top)
        harm = sum(_S.line_power(sp, h * f) for h in range(2, 11) if h * f < top)
        # where the decoded tone should sit against PCM full scale, for each offset of [design 9.2; SA-CD Part 2 E.1]
        sacd_db = _db(float(ln.amp) / _T.DSD_SACD_REF_AMP)
        fs_v = fs_by.get(ch)
        info: Dict[str, Any] = {"toneHz": f, "ownThdnDb": own_thdn, "ownNoiseDb": own_noise,
                                "expectedDbfs": [sacd_db + o for o in DSD_PCM_OFFSETS_DB], "fullScaleV": fs_v}
        guess = (estimated or {}).get(ch) if fs_v else None
        if fs_v:
            info["fullScaleMeasured"] = guess is None or bool((unplaced or {}).get(ch))
            if (unplaced or {}).get(ch):
                info["rangeWhy"] = unplaced[ch]
        top_band = min(_T.UPPER_BAND_EDGE_HZ, 0.45 * r.fs)
        if r.source == "grid":
            res = _without_lines(r.x, r.fs, [h * f for h in range(1, 11) if h * f < top_band])
            bur = _bursts(res, r.fs, band=(20.0, top_band))
        elif r.fs >= 2.5 * DOP_BURST_FROM_HZ:
            bur = _bursts(r.x, r.fs, band=(DOP_BURST_FROM_HZ, 0.45 * r.fs))
        else:
            bur = {"flagged": []}
        info["bursts"] = bur["flagged"]
        if tone <= 0 or not r.seen(f):
            words.append("failed")
            parts.append(f"{ch}: no decoded tone at {_hz(f)}")
            figs["channels"][ch] = info
            continue
        thdn = 10.0 * math.log10(max(band - tone, 1e-300) / tone)
        noise = 10.0 * math.log10(max(band - tone - harm, 1e-300) / tone)
        info.update(thdnDb=thdn, noiseDb=noise, toneV=math.sqrt(2.0 * tone))
        rest = max(band - tone - harm, 1e-300)
        if fs_v:
            info["toneDbfs"] = 10.0 * math.log10(tone / fs_v ** 2)
            info["hissDbfs"] = 10.0 * math.log10(rest / fs_v ** 2)
            tone_w = f"the tone at {_X.db(info['toneDbfs'], 'dBFS')}"
            hiss_w = f"noise {_X.db(info['hissDbfs'], 'dBFS')} in 20 Hz to 20 kHz"
        else:
            tone_w = f"the tone at {_X.db(10.0 * math.log10(tone), 'dBV')}"
            hiss_w = (f"noise {_X.db(10.0 * math.log10(rest), 'dBV')} in 20 Hz to 20 kHz (the full-scale output is "
                      f"not known, so neither against full scale)")
        figs["channels"][ch] = info
        if bur["flagged"]:
            # a hiss that comes and goes: lock lost for a moment (a whole record out of lock has no bursts)
            words.append("failed")
            parts.append(f"{ch}: a burst of hiss {_time(bur['flagged'][0])} into the record: the DAC lost "
                         f"lock for a moment")
            continue
        if thdn > DOP_UNLOCKED_THDN_DB:
            words.append("failed")
            parts.append(f"{ch}: the tone sits in a hiss, THD+N {_X.db(thdn)}, {tone_w}, {hiss_w}: not locked "
                         f"(4.4 has the tone about {_X.db(DOP_HISS_TONE_DBFS, 'dBFS')} and the hiss about "
                         f"{_X.db(DOP_HISS_20K_DBFS, 'dBFS')} in 20 kHz at DSD64)")
            continue
        matched = (own_thdn is not None and own_noise is not None and abs(thdn - own_thdn) <= DOP_MATCH_DB
                   and abs(noise - own_noise) <= DOP_MATCH_DB)
        # the level is read whether or not the noise matches: it is the witness of lock [design 4.4, 6.2]
        at_level = None
        if fs_v:
            offs = [(o, info["toneDbfs"] - (sacd_db + o)) for o in DSD_PCM_OFFSETS_DB]
            o, d = min(offs, key=lambda q: abs(q[1]))
            info["offsetDb"] = info["toneDbfs"] - sacd_db
            at_level = abs(d) <= DOP_MATCH_DB
        by_guess = bool(at_level and guess)      # where the estimate puts it, which shows no more than the estimate does
        if by_guess:
            at_level = None
        level_w = (f"the level of the decoded tone can't be confirmed: {guess}" if by_guess else
                   f"the decoded tone's level against PCM full scale is not known (no full-scale output in this run), "
                   f"so its expected level is not shown" if at_level is None else
                   f"{tone_w} is {_db2(info['offsetDb'])} from 0 dB SA-CD's place at full scale, neither 0 nor about "
                   f"−6 dB (9.2)")
        if not matched:
            words.append("cannot tell" if at_level is False else "not shown")
            not_w = "so the check can't show that the decoded noise and distortion are only the stream's own"
            # "locked" only where the tone is at its expected level; elsewhere it is decoded (not the hiss of 4.4)
            lk = "locked" if at_level else "decoded"
            # each figure by itself: one may be over the stream's own and the other under it or not known. Under it: no
            # noise the DAC or the analyzer adds does that. Over it, what raised it is not shown, at the expected level
            # or not: a DSD bit lost on the way under kept markers raises it as the DAC's or the analyzer's own noise
            # would [design 4.2; DoP 1.1 §2]
            cmp_w = f"{_own_words('THD+N', thdn, own_thdn)}, and {_own_words('noise', noise, own_noise)}, {not_w}"
            if own_noise is not None and noise - own_noise > DOP_MATCH_DB:
                own_tone = _finite(own.get("toneDbSacd"))
                fls = [fl for q in silent
                       if (fl := _dop_floor(q, ch, tone, own_tone, own_noise, noise)) is not None]
                if fls:
                    info["floors"] = fls
                    cmp_w += "; " + "; ".join(_dop_floor_words(fl, part.capture.input_range) for fl in fls)
            parts.append(f"{ch}: {lk}, {cmp_w}" + ("" if at_level else f"; and {level_w}"))
            continue
        match_w = (f"THD+N {_X.db(thdn)} and noise {_X.db(noise)} against the stream's own "
                   f"{_X.db(own_thdn)} and {_X.db(own_noise)}")
        if at_level is None:
            words.append("cannot tell" if by_guess else "not shown")
            parts.append(f"{ch}: {match_w}, but {level_w}")
            continue
        if at_level:
            words.append("confirmed")
            parts.append(f"{ch}: {tone_w}, where a DSD-to-PCM offset of {_db2(o)} puts it; {match_w}")
        else:
            words.append("cannot tell")
            parts.append(f"{ch}: {match_w}, but {level_w}")
    if not words:
        raise ValueError("the DSD stream carries no tone")
    w = _worst(words)
    return PathCheck(name, w, _DOP_HEADS[w] + "; ".join(parts) + ".", figs)


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.2] De-emphasis left on (read in every frequency sweep of a converter, on either route)

def _deemphasis(response_db: Mapping[float, float]) -> PathCheck:
    # [design 6.2] de-emphasis left on, the program's own check: the response against the 50/15 µs curve
    # (dac.filters.deemphasis_db; the Compact Disc's emphasis, IEC 60908) and against flat
    name = "de-emphasis"
    pts = sorted((float(f), float(v)) for f, v in dict(response_db).items()
                 if v is not None and math.isfinite(float(v)) and float(f) > 0)
    if len(pts) < 2:
        return PathCheck(name, "not shown", "Too few points of the response to tell.", {})
    f0, v0 = pts[0]
    ref = float(_F.deemphasis_db(f0))
    fs = np.array([f for f, _ in pts[1:]])
    meas = np.array([v - v0 for _, v in pts[1:]])
    model = _F.deemphasis_db(fs) - ref
    m = np.abs(model) >= DEEMPH_MIN_DB
    figs = {"points": {str(f): float(v) for f, v in zip(fs, meas)}, "referenceHz": f0,
            "deemphasisDb": {str(f): float(v) for f, v in zip(fs, model)}}
    if not np.any(m):
        return PathCheck(name, "not shown",
                         f"No point of the response is where 50/15 µs de-emphasis would show (from about 1 kHz up).",
                         figs)
    e_de = float(np.sqrt(np.mean((meas[m] - model[m]) ** 2)))
    e_flat = float(np.sqrt(np.mean(meas[m] ** 2)))
    figs.update(rmsFromDeemphasisDb=e_de, rmsFromFlatDb=e_flat)
    at = ", ".join(f"{_X.db(v, signed=True)} at {_hz(f)}" for f, v in zip(fs[m], meas[m]))
    if e_de <= DEEMPH_TOL_DB and e_flat >= DEEMPH_APART * e_de:
        return PathCheck(name, "failed",
                         f"The response follows 50/15 µs de-emphasis ({at}): the player applies it.", figs)
    if e_flat <= DEEMPH_TOL_DB and e_de >= DEEMPH_APART * e_flat:
        return PathCheck(name, "confirmed", f"No de-emphasis: the response is flat where it would show ({at}).", figs)
    return PathCheck(name, "cannot tell",
                     f"The response ({at}) is neither flat nor 50/15 µs de-emphasis: the DAC's own filter, or "
                     f"something else in the path.", figs)


# ---------------------------------------------------------------------------------------------------------------------
# [design 6.4] The sentence every result carries

def sentence(route: str, converts: bool = False) -> str:
    """[design 6.4, 4.3]: what every result says the path was checked for. The direct route ("Audio device", or a sink's
    kind "device" or "simulated"): rate, word length, level and continuity; the test-file route ("Test files", "files"):
    rate and word length only, and neither where the player is stated as converting the files (converts). Level and
    continuity are read on test files too, each in its own check with its own word; the sentence leaves them out there
    because no check shows a player's volume or equaliser."""
    key = _ROUTES.get(str(route).strip().lower())
    if key is None:
        raise ValueError(f"no path sentence for the route {route!r}: 'Audio device' or 'Test files'")
    return CONVERTED_SENTENCE if converts and key == "files" else ROUTE_SENTENCES[key]


# ---------------------------------------------------------------------------------------------------------------------
# The procedures path.*: each takes a MeasInput and gives a Result with one PathCheck

_REFERENCE_PARTS = ("t20", "t0", "t1", "t6", "left", "right")


def _not_measured(procedure: str, check: str, key: str, label: str, unit: str, what: str) -> Result:
    pc = PathCheck(check, "not shown", f"{what}: {NOT_MEASURED}.", {}).why("not-measured")
    return Result(procedure, readings=[_dash(key, label, unit, NOT_MEASURED)], checks=[pc],
                  summary=f"{check}: not shown ({NOT_MEASURED})")


def _result(procedure: str, pc: PathCheck, readings: Sequence[Reading] = ()) -> Result:
    return Result(procedure, readings=list(readings), checks=[pc], record={"path": {pc.name: pc.to_json()}},
                  summary=f"{pc.name}: {pc.word}. {pc.detail}")


def _fig_reading(key: str, label: str, value: Optional[float], unit: str, why: str, **kw) -> Reading:
    if value is None or not math.isfinite(float(value)):
        return _dash(key, label, unit, why, **{k: v for k, v in kw.items() if k in ("channel", "notes")})
    return Reading(key=key, label=label, value=float(value), unit=unit, **kw)


def _dac_settings(inp: MeasInput) -> Dict[str, Any]:
    return dict((inp.settings or {}).get("dac") or {})


def _l2(inp: MeasInput) -> Optional[float]:
    """The run's one L2, else the full scale its full-scale part shows, volts RMS."""
    return _l2_from(inp)[0]


def scale_words(what: str, level_dbfs: Optional[float]) -> Tuple[str, bool]:
    """(where a PCM full scale came from, in words, whether it was measured): a figure read at full scale
    (FULL_SCALE_SLACK_DB) is one; from a lower level it is an estimate, since a DAC may put out less at full scale than its
    gain there makes; and so it is where the level is not known (None: an L2 whose L1 the record does not hold)."""
    if level_dbfs is None:
        return f"PCM full scale estimated from {what} (the maximum input level is not known)", False
    if abs(float(level_dbfs)) <= FULL_SCALE_SLACK_DB:
        return f"PCM full scale from {what}", True
    return f"PCM full scale estimated from {what} at {_X.db(float(level_dbfs), 'dBFS')}{NOT_AT_FULL_SCALE}", False


# (a clause: how the level was put on the tone's range can follow it)
NOT_AT_FULL_SCALE = ", not at full scale, where the DAC's output may be lower"


def _part_scale(inp: MeasInput, nm: str, ch: Optional[str]) -> Tuple[Optional[float], str, bool]:
    """(volts RMS, where from, measured) of full scale by this run's tone nm; (None, "", False) where it shows none."""
    p = inp.part(nm) if inp.has(nm) else None
    v = full_scale_v(p, ch) if p is not None else None
    if not v:
        return None, "", False
    return (v, *scale_words("this run's tone", _db(float(_main_line(p, _channel_of(p, ch)).amp))))


def _l2_from(inp: MeasInput, ch: Optional[str] = None, l1: Optional[float] = None, use_l2: bool = True,
             on: Optional[Part] = None) -> Tuple[Optional[float], str, bool, str, Tuple[str, ...]]:
    """(volts RMS, where from, whether measured at full scale, _saved_on's code for `on`, the part whose tone is held
    against it, and the names of the parts it was read from, _carried's for a level of the record): channel ch's own L2
    where the record has it (aes17.max_levels' "l2VByChannel"), else channel ch's own full scale where a full-scale part shows it: a balance
    moves one channel only [design 6.1, 13.1]; else the run's one figure, but for a channel only where the record holds
    no L2 by channel: it is then another channel's. l1: L1 in dBFS, by whose distance under full scale an L2 figure is
    raised (None: not known, so it is not raised, and is no measured full scale); use_l2 False: an L2 figure is not used.
    The parts' figures are left as read."""
    by = (inp.record or {}).get("l2VByChannel") if ch else None
    by = _per_channel(by) if isinstance(by, Mapping) else {}
    l2, key = by.get(ch) or None, ch
    if not l2:
        for nm in (("ladder:0", "t0") if ch else ()):
            got = _part_scale(inp, nm, ch)
            if got[0]:
                return (*got, "", (nm,))
        l2, key = float(inp.l2_v) if inp.l2_v and not by else None, ""
    if l2 and use_l2:
        words, measured = scale_words("L2 of the DAC check", l1)
        v, how, why = _saved_on(inp, l2 * 10.0 ** (-(l1 or 0.0) / 20.0), on, key)
        return v, words + how, measured, why, _carried(inp)
    return next(((*got, "", (nm,)) for nm in ("ladder:0", "t0") for got in [_part_scale(inp, nm, ch)] if got[0]),
                (None, "", False, "", ()))


def _carried(inp: MeasInput, gain: bool = False) -> Tuple[str, ...]:
    """The parts the L2 in the run's record was read from (gain: the gain there): the last DAC check's (LAST_CHECK), or
    this run's where its own aes17.max_levels has run (the record then holds LEVELS_NOW)."""
    return _levels_read(inp, gain) if isinstance((inp.record or {}).get(LEVELS_NOW), Mapping) else (LAST_CHECK,)


def _levels_read(inp: MeasInput, gain: bool = False) -> Tuple[str, ...]:
    """The parts aes17.max_levels reads this run's gain from (the record's "gainSource", else t20, else the ladder's lowest
    step), and, but for the gain alone, the ladder's: L1, and so L2, is found on every step, each held against that gain."""
    rec, steps = inp.record or {}, [n for n in inp.parts if n.startswith("ladder:")]
    src = rec.get("gainSource") if isinstance(rec.get(LEVELS_NOW), Mapping) else None      # (else an earlier check's)
    own = src.get("part") if isinstance(src, Mapping) else None
    if not own:
        own = "t20" if inp.has("t20") else min(steps, key=lambda n: float(n.split(":")[1]), default=None)
    return tuple(dict.fromkeys(([] if gain else steps) + ([str(own)] if own else [])))


def _scale_from(inp: MeasInput, ch: Optional[str] = None,
                on: Optional[Part] = None) -> Tuple[Optional[float], str, bool, str, Tuple[str, ...]]:
    """(the full-scale output, volts RMS, channel ch's where a part shows it (ch None: the first driven channel's), as the
    scale of a tone well under full scale [AES17 3.12.1; design 9.1]; where it came from in words; whether it was measured
    at full scale; for a level the DAC check saved, why it could not be put on the input range of `on`, the part whose
    tone is held against it (_saved_on's code, "" where it could); and the names of the parts it was read from, as
    _l2_from has them). First the gain at a linear drive: the device check's (_gain_scale), else this run's t20; these
    hold whatever the DAC does at L1. Then as _l2_from finds it, with L2, the output at L1 [design 9.1], raised by L1's distance under
    0 dBFS (L1 not known: no measured full scale; L1 only a bound: L2 is at no known level and is not used); then the
    other reference tones."""
    rec = inp.record or {}
    v, words, why, of = _gain_scale(inp, ch, on)
    if v:
        return v, words, False, why, of
    got = _part_scale(inp, "t20", ch)
    if got[0]:
        return (*got, "", ("t20",))
    l1 = inp.l1_dbfs if inp.l1_dbfs is not None else _finite(rec.get("l1Dbfs"))
    got = _l2_from(inp, ch, l1, use_l2=l1 is not None or rec.get("l1UnderDbfs") is None, on=on)
    if got[0]:
        return got
    return next(((*got, "", (nm,)) for nm in _REFERENCE_PARTS for got in [_part_scale(inp, nm, ch)] if got[0]),
                (None, "", False, "", ()))


def gain_scale_words(inp: MeasInput) -> str:
    """The words for a full scale estimated from the device check's gain, with the level and the input range that gain was
    read at where the record holds them: "gainSource", {"part", "levelDbfs", "inputRange"} (t20, or the ladder's lowest
    step where t20 was not read), else the range the gain is on, "gainBasisRange", dBV. Not saved, not claimed."""
    src = (inp.record or {}).get("gainSource")
    src = src if isinstance(src, Mapping) else {}
    at, rng = _finite(src.get("levelDbfs")), _finite(src.get("inputRange"))
    if rng is None:
        rng = _finite((inp.record or {}).get("gainBasisRange"))
    return ("PCM full scale estimated from the gain the DAC check measured"
            + (f" at {_X.db(at, 'dBFS')}" if at is not None else " at a low level (not saved)")
            + (f" on the {_X.num(int(rng), 'dBV', signed=int(rng) > 0)} input range" if rng is not None else "")
            + NOT_AT_FULL_SCALE)


def _gain_scale(inp: MeasInput, ch: Optional[str] = None,
                on: Optional[Part] = None) -> Tuple[Optional[float], str, str, Tuple[str, ...]]:
    """Full scale's output, volts RMS, by the device check's gain at a linear drive (record "gainDbVfsByChannel", the
    -20 dBFS tone scaled up 20 dB [design 9.1]) on channel ch (None: the first channel it has), put on the input range of
    `on`, the part whose tone is held against it; where it came from; _saved_on's code; and the names of the parts it was
    read from (_carried). (None, "", "", ()) without one.
    The one way a tone is held against the saved gain."""
    gains = _gains((inp.record or {}).get("gainDbVfsByChannel"))
    g = gains.get(ch) if ch else next((gains[c] for c in _PCM_CHANNELS if c in gains), None)
    if g is None:
        return None, "", "", ()
    v, how, why = _saved_on(inp, 10.0 ** (g / 20.0), on, None)
    return v, gain_scale_words(inp) + how, why, _carried(inp, gain=True)


def held_against(name: str, inp: MeasInput) -> Tuple[str, ...]:
    """What path check `name` (S11's lock is the DoP check's) takes its full scale, its reference or its levels from,
    beside the signals it judges: names of this run's parts, and LAST_CHECK where the last DAC check's levels are used;
    each as the check itself finds it, channel by channel. () for one that uses none. For path.level it is all the check
    reads."""
    out: List[str] = []
    dac = _dac_settings(inp)
    if name == "path.rate" and inp.has("ratecheck"):
        refs = [n for n in _REFERENCE_PARTS if inp.has(n)][:1 if converting(dac) else None]
        out = [n for ch in _driven(inp.part("ratecheck")) for n in [r for r in refs if ch in _driven(inp.part(r))][:1]]
    elif name == "path.level":
        out = _level_held(inp)
    elif name == "path.toggle":
        # the records with no tone, only where a USB frame-rate line can lie at the toggle's tone
        steps = {int(k.split(":", 1)[1]): p for k, p in inp.parts_like("toggle:").items()}
        p = steps[min(steps)] if steps and min(steps) == WORDLEN_FROM_BITS else None
        for ch in _driven(p) if p is not None else ():
            ln = _main_line(p, ch)
            if ln is not None and _usb_multiple(float(ln.freq), _Rec(p, ch).bin_hz) is not None:
                out += [n for n in ("zero", "zero:codes") if inp.has(n) and ch in _driven(inp.part(n))]
    elif name == "path.sublsb" and inp.has("sublsb"):
        out = [n for ch in _driven(inp.part("sublsb")) for n in _scale_from(inp, ch, inp.part("sublsb"))[4]]
    elif name == "path.dither":
        given, own = [inp.part(n) for n in _DITHER_PARTS if inp.has(n)], inp.parts.get("n")
        for ch in _PCM_CHANNELS:
            ln = _main_line(own, ch) if own is not None and ch in _driven(own) else None
            if ln is not None and _Rec(own, ch).seen(float(ln.freq)):
                continue                               # (the check's own N-bit tone is the scale there)
            out += [n for p in given if p is not own and ch in _driven(p) for s in [_scale_from(inp, ch, p)] if not s[3] for n in s[4]]
    elif name in ("path.dop", "dsd.s11_lock"):
        cands = _dop_tones(inp)
        if cands:
            read = _dop_scale(inp, cands[0])[4]
            out = [n for ch in _PCM_CHANNELS if any(ln.channel == ch for ln in _tone_lines(cands[0].sent)) for n in read[ch]]
    return tuple(dict.fromkeys(out))


def _level_held(inp: MeasInput) -> List[str]:
    """held_against for path.level, as _proc_level reads them: the full-scale part (else L2 of the record); and where there
    is an earlier check's L2, that check and what this run's levels are read from: its ladder and its gain, or the tone it
    played at that check's L1."""
    rec = inp.record or {}
    dl = rec.get("dacLevels") if isinstance(rec.get("dacLevels"), Mapping) else {}
    out = [n for n in ("ladder:0", "t0", "lvl:0") if inp.has(n)
           and any(_main_line(inp.part(n), ch) is not None for ch in _driven(inp.part(n)))][:1] or list(_l2_from(inp)[4])
    earlier = rec.get("earlierL2V") if rec.get("earlierL2V") is not None else dl.get("l2V")
    if _per_channel(earlier) if isinstance(earlier, Mapping) else earlier:
        out.append(LAST_CHECK)
        if _levels_now(inp):
            out += _levels_read(inp)
        else:
            out += [n for n in [_l2_at_drive(inp, _finite(dl.get("l1Dbfs")))[2]] if n]
    return out


def dop_looked_at(figs: Mapping[str, Any]) -> Optional[List[str]]:
    """The records a DoP check read, as its figures name them (_records): the one judged, those looked at for lock lost, and
    those with no tone whose floor it gives. None where it names none."""
    if not figs.get("judgedOn"):
        return None
    floors = [fl["record"] for info in (figs.get("channels") or {}).values() for fl in info.get("floors") or []]
    return [figs["judgedOn"], *(figs.get("lockLookedAt") or []), *(figs.get("lockLookedAtFurther") or []), *floors]


def _proc_rate(inp: MeasInput) -> Result:
    proc = "path.rate"
    if not inp.has("ratecheck"):
        return _not_measured(proc, "rate", "rateCheckToneDb", "Rate-check tone against 997 Hz", "dB",
                             "The rate-check tone")
    rc, converts = inp.part("ratecheck"), converting(_dac_settings(inp))
    # each channel beside the first reference that drives it: "left" and "right" are one channel each [design 6.2]; with a
    # player that converts the files, where the tone is reported and not judged, the run's first reference alone, as in 0.62.0
    refs = [inp.part(n) for n in _REFERENCE_PARTS if inp.has(n)]
    pc = _ratecheck(rc, {ch: next((p for p in refs if ch in _driven(p)), None) for ch in _driven(rc)} if not converts else
                    next(iter(refs), None), converts)
    f = pc.figures
    if "toneDbRe997" in f:
        rd = Reading("rateCheckToneDb", "Rate-check tone against 997 Hz (a reading of the filter)",
                     f["toneDbRe997"], "dB")
    elif "toneDbRe997Under" in f:
        rd = Reading("rateCheckToneDb", "Rate-check tone against 997 Hz (a reading of the filter)",
                     f["toneDbRe997Under"], "dB", bound="<")
    else:
        rd = _dash("rateCheckToneDb", "Rate-check tone against 997 Hz", "dB", "no 997 Hz reference was read")
    res = _result(proc, pc, [rd])
    if pc.word == "confirmed":
        # [design 6.2 "Rate"]: the image shows that the signal reached the converter at its own rate, not the rate the
        # converter runs at; the first words of the summary claim no more
        res.summary = f"{pc.name}: {RATE_CONFIRMED_SCOPE}. {pc.detail}"
    return res


RATE_CONFIRMED_SCOPE = "the signal's sample rate through the path is confirmed; the converter's own clock is not checked"


def _missing_channels(part: Part, seen: Mapping[str, float], maker_v: Optional[float], earlier) -> Dict[str, bool]:
    """The driven channels of a full-scale part whose tone was not seen: True where the tone, at the level the maker's
    figure, the channel's earlier L2 or the other channel's output puts it, would stand LINE_GONE_DB over that
    channel's noise (gone beyond doubt), else False [design 6.2, T14]."""
    out: Dict[str, bool] = {}
    for ch in _driven(part):
        if ch in seen:
            continue
        ln = _main_line(part, ch)
        if ln is None:
            continue
        e = _per_channel(earlier)
        v = maker_v or e.get(ch) or e.get("") or next(iter(seen.values()), None)
        out[ch] = bool(v) and _Rec(part, ch).would_see(float(v) * math.sqrt(2.0) * float(ln.amp), float(ln.freq),
                                                      LINE_GONE_DB)
    return out


def _l2_at_l1(inp: MeasInput) -> Optional[Dict[str, float]]:
    """This run's L2 by channel as aes17.max_levels reads it from the ladder (the RMS output at L1 [AES17 6.2.6;
    design 9.1]), the basis of an earlier run's L2; None without a ladder or where it gives none."""
    return _levels_now(inp).get("l2")


def _finite(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _gains(v) -> Dict[str, float]:
    """A gain in dB(V/FS) as {channel: dB}: one figure for both channels is held under ""."""
    if isinstance(v, Mapping):
        return {str(k): f for k, x in v.items() if (f := _finite(x)) is not None}
    f = _finite(v)
    return {"": f} if f is not None else {}


LEVELS_NOW = "levelsNow"


def _levels_now(inp: MeasInput) -> Dict[str, Any]:
    """This run's levels as aes17.max_levels reads them from the ladder [AES17 6.2.6; design 9.1]: {"l2": L2 by
    channel or None, "l1": L1 in dBFS or None, "gain": {channel: dB(V/FS)} at a linear drive (t20), "basis": the input
    range each channel's L2 is on (aes17.L2_BASIS_RECORD), "gainBasis": the one the gain is on}; {} without a
    ladder or where it gives nothing. Where the run's record carries LEVELS_NOW (app.dacanalyse: this run's
    aes17.max_levels as a break in the stream left it, before the clock's gate, handover decision 8 [design 8.4,
    7.3]), those, never the procedure run again without them, with "why" the reason a level a break took away is
    missing."""
    kept = (inp.record or {}).get(LEVELS_NOW)
    if isinstance(kept, Mapping):
        return {"l2": _per_channel(kept.get("l2")) or None, "l1": _finite(kept.get("l1")),
                "gain": {k: v for k, v in _gains(kept.get("gain")).items() if k}, "why": kept.get("why"),
                "basis": kept.get("basis"), "gainBasis": kept.get("gainBasis")}
    if not inp.parts_like("ladder:"):
        return {}
    from dac.meas import aes17 as _A17            # here: dac.meas imports this module through its registry
    try:
        res = _A17.max_levels(inp)
    except Exception:                             # noqa: BLE001  no L2 from this run: nothing to hold the earlier one to
        return {}
    gain = {r.channel: float(r.value) for r in res.readings
            if r.key == "gainDbVfs" and r.channel and not r.is_dash and _finite(r.value) is not None}
    return {"l2": _per_channel((res.record or {}).get("l2VByChannel")) or None,
            "l1": _finite((res.record or {}).get("l1Dbfs")), "gain": gain,
            "basis": (res.record or {}).get(_A17.L2_BASIS_RECORD), "gainBasis": (res.record or {}).get(_A17.GAIN_BASIS_RECORD)}


def _range_said(r) -> str:
    return _X.num(int(r), "dBV", signed=int(r) > 0)


def _as_read_words(now: Any, saved: bool, basis: Any) -> Tuple[str, str]:
    """Why a level of this run (read on range `now`, None for more than one) and the earlier run's (on `basis`; saved: its
    check saved that) are held against each other as read: (the reason's code, the words)."""
    here = "measured on more than one input range" if now is None else f"measured on the {_range_said(now)} input range"
    if not saved:
        return "range-not-saved", (f"{here}. The earlier DAC check was made with an earlier version, which did not save its "
                                   f"input range, so this check can't confirm that the level is unchanged. Run the DAC check "
                                   f"again")
    return "range-step-unknown", (
        f"{here}, and the earlier run's on {'more than one range' if basis is None else f'the {_range_said(basis)} range'}"
        f". The step between these ranges is not characterised, so this check can't confirm that the level is unchanged")


def _across(rng: int, basis: int, step: float) -> str:
    """The characterised step between two input ranges, as applied to a level saved on `basis` and one read on `rng`."""
    return (f"{_X.db(step, signed=True)} correction for the characterised step between the {_range_said(basis)} and "
            f"{_range_said(rng)} input ranges")


def _saved_on(inp: MeasInput, v: float, part: Optional[Part], key: Optional[str]) -> Tuple[float, str, str]:
    """[design 7.2 item 7]: a level the DAC check saved (v volts: its gain's, key None; else the L2 of channel key, or "" for
    the run's) put on the input range `part` was read on, so that a tone of that capture can be held against it: (volts,
    how, in words to follow what it is, and the reason's code where it could not be put there, "" where it could). As it
    is where no capture is given."""
    if part is None:
        return v, "", ""
    from dac.meas import aes17 as _A17            # here: dac.meas imports this module through its registry
    rec, rng = inp.record or {}, int(part.capture.input_range)
    if key is None:
        g = _finite(rec.get(_A17.GAIN_BASIS_RECORD))
        rec, key = {_A17.L2_BASIS_RECORD: {} if g is None else {"": int(g)}}, ""
    step, basis = _A17.l2_step_db(rec, _A17._Ctx(inp).char, rng, key), _A17.l2_basis_of(rec, key)
    if step is None and not _A17.l2_basis_saved(rec, key):
        return v, (", from a DAC check made with an earlier version, which did not save its input range (run the DAC check "
                   "again)"), "range-not-saved"
    if step is None:
        return v, (f", while this tone was measured on the {_range_said(rng)} input range. The step between the "
                   + (f"ranges used for that level and the {_range_said(rng)} range" if basis is None else
                      f"{_range_said(basis)} and {_range_said(rng)} ranges") + " is not characterised"), "range-step-unknown"
    return (v * 10.0 ** (step / 20.0),
            "" if rng == basis else f", corrected for this tone's input range: {_across(rng, basis, step)}", "")


def _on_earlier(inp: MeasInput, vals: Mapping[str, float], now: Any,
                earlier: Any) -> Tuple[Dict[str, float], Dict[str, Tuple[Optional[str], str]]]:
    """[design 7.2 item 7]: this run's levels by channel (dB) put on the input range the earlier check's are on, by the
    characterised steps between the two, and for each channel whose two ranges differ, or are not known, what was done, as
    _level takes it (ranges): (None, the step applied), or why it is as read. now, earlier: {channel, or "" for one that
    holds for all: the range, or None for more than one}; an earlier range not saved is not known."""
    from dac.meas import aes17 as _A17            # here: dac.meas imports this module through its registry
    char = _A17._Ctx(inp).char
    now, earlier = (dict(x) if isinstance(x, Mapping) else {} for x in (now, earlier))
    out, said = {}, {}
    for ch, v in vals.items():
        n, key = now.get(ch, now.get("")), ch if ch in earlier else ""
        step = None if n is None else _A17.l2_step_db({_A17.L2_BASIS_RECORD: earlier}, char, int(n), key)
        out[ch] = float(v) - (step or 0.0)
        if step is None:
            said[ch] = _as_read_words(n, key in earlier, earlier.get(key))
        elif int(n) != int(earlier[key]):
            said[ch] = None, _across(int(n), int(earlier[key]), step)
    return out, said


def _l2_at_drive(inp: MeasInput, l1_dbfs: Optional[float]
                 ) -> Tuple[Optional[Dict[str, float]], Dict[str, Tuple[Optional[str], str]], Optional[str]]:
    """[design 6.2, 9.1]: in a run with no ladder, this run's L2 by channel on the earlier run's basis, from a 997 Hz
    tone played at the earlier run's L1 (within LEVEL_SAME_DRIVE_DB; t0 first): its RMS output through the low-pass, as
    aes17.max_levels reads the output at L1, put on the input range the earlier L2 is on (record "l2BasisRange") by the
    characterised steps between the two (_on_earlier). None where no such tone was played or read. Beside it, what
    _on_earlier says of the ranges, and the name of the tone's part."""
    if l1_dbfs is None:
        return None, {}, None
    from dac.meas import aes17 as _A17            # here: dac.meas imports this module through its registry
    ctx = _A17._Ctx(inp)
    for nm in sorted(inp.parts, key=lambda n: (n != "t0", n)):
        p = inp.part(nm)
        sp = p.spec
        if (getattr(sp, "kind", None) != "sine" or sp.level is None or sp.freq is None
                or abs(float(sp.level) - float(l1_dbfs)) > LEVEL_SAME_DRIVE_DB
                or abs(float(sp.freq) - _A17.REF_HZ) > 1.0):
            continue
        out: Dict[str, float] = {}
        for ch in _driven(p):
            try:
                out[ch] = _A17._db10(_A17._thdn(ctx, p, ch)["total"])
            except _A17._Dash:
                continue
        if out:
            by = (inp.record or {}).get(_A17.L2_BASIS_RECORD)
            by = {ch: by[k] for ch in out if (k := _A17._l2_key(ctx, ch)) in by} if isinstance(by, Mapping) else {}
            out, said = _on_earlier(inp, out, {"": p.capture.input_range}, by)
            return {ch: 10.0 ** (v / 20.0) for ch, v in out.items()}, said, nm
    return None, {}, None


def _proc_level(inp: MeasInput) -> Result:
    proc = "path.level"
    s = _dac_settings(inp)
    maker = s.get("fullScaleV") or None
    rec = inp.record or {}
    earlier = rec.get("earlierL2V")
    if earlier is None and isinstance(rec.get("dacLevels"), Mapping):
        earlier = rec["dacLevels"].get("l2V")
    # each channel's own figure where a full-scale part was played (a balance setting moves one channel only); a
    # driven channel whose tone is not seen is kept, as missing [design 6.2]; the level sweep's lvl:0 is 997 Hz at L1
    # as thd's t0 is
    l2: Any = None
    missing: Dict[str, bool] = {}
    for nm in ("ladder:0", "t0", "lvl:0"):
        if inp.has(nm):
            part = inp.part(nm)
            l2 = full_scale_per_channel(part) or None
            missing = _missing_channels(part, l2 or {}, float(maker) if maker else None, earlier)
            if l2 or missing:
                break
    if not l2 and not missing:
        l2 = _l2(inp)
    if isinstance(earlier, Mapping):
        earlier = _per_channel(earlier) or None
    elif earlier:
        earlier = float(earlier)
    # [design 6.2, 9.1]: the earlier run's L2 is the RMS output at its L1 (aes17.max_levels); this run's is read the
    # same way from its own ladder, never the output at full scale, which is the maker's figure's to hold against
    lv = _levels_now(inp) if earlier else {}
    now, across = lv.get("l2"), {}
    if earlier and not lv:
        # no ladder in this run: a 997 Hz tone it played at the earlier run's L1 gives L2 on the same basis, so a later
        # run's level is held against the earlier one wherever it played the reference at that drive [design 6.2]
        dl0 = rec.get("dacLevels") if isinstance(rec.get("dacLevels"), Mapping) else {}
        now, across, _ = _l2_at_drive(inp, _finite(dl0.get("l1Dbfs")))
    # [design 6.2, 9.1]: the gain at a linear drive and L1 against the earlier check's, where the record carries them
    # (its "dacLevels")
    dl = rec.get("dacLevels") if isinstance(rec.get("dacLevels"), Mapping) else {}
    e_gain = _gains(dl.get("gainDbVfsByChannel")) or _gains(dl.get("gainDbVfs"))
    n_gain, gain_across = lv.get("gain") or {}, {}
    if now and lv:
        # both checks' levels rest on the input ranges their ladders were read on, each saved with its own
        step, across = _on_earlier(inp, dict.fromkeys(now, 0.0), lv.get("basis"), dl.get("l2BasisRange"))
        now = {c: v * 10.0 ** (step[c] / 20.0) for c, v in now.items()}
    if n_gain and e_gain:
        n_gain, gain_across = _on_earlier(inp, n_gain, {"": lv.get("gainBasis")},
                                          {"": dl["gainBasisRange"]} if dl.get("gainBasisRange") is not None else None)
    gains = {ch: (n_gain[ch], e_gain.get(ch, e_gain.get(""))) for ch in n_gain
             if e_gain.get(ch, e_gain.get("")) is not None}
    l1s = (lv.get("l1"), _finite(dl.get("l1Dbfs"))) if lv else None
    pc = _level(l2, float(maker) if maker else None, earlier or None, now_l2_v=now, missing=missing,
                gains=gains or None, l1s=l1s, now_why=lv.get("why"), ranges=across, gain_ranges=gain_across)
    if isinstance(l2, Mapping) or missing:
        got = dict(l2 or {}) if isinstance(l2, Mapping) else {}
        rds = [_fig_reading("fullScaleV", "Full-scale output", got[ch], "V", NOT_MEASURED, channel=ch) if ch in got
               else _dash("fullScaleV", "Full-scale output", "V", "the tone was not seen over the noise on this channel",
                          channel=ch)
               for ch in _PCM_CHANNELS if ch in got or ch in missing]
    else:
        rds = [_fig_reading("fullScaleV", "Full-scale output", l2, "V", NOT_MEASURED)]
    return _result(proc, pc, rds)


def toggle(inp: MeasInput) -> Result:
    """path.toggle: wordlength_toggle over the parts toggle:<n>, with the parts zero and zero:codes as its toneless
    records."""
    proc = "path.toggle"
    ps = inp.parts_like("toggle:")
    if not ps:
        return _not_measured(proc, "word length (toggle)", "bitsInUse", "Bits in use (toggle)", "bits",
                             "The toggle signals")
    parts = {int(k.split(":", 1)[1]): v for k, v in ps.items()}
    bits = int(_dac_settings(inp).get("bits") or max(p.spec.bits for p in parts.values()))
    # the same check's toneless records, where a USB frame-rate line at the toggle's tone is read [design 8.3]
    pc = wordlength_toggle(parts, bits, [p for nm, p in inp.parts_like("zero").items() if nm in ("zero", "zero:codes")])
    converts = converting(_dac_settings(inp))
    read = _toggle_read(pc.figures) if converts else ""
    if converts:
        pc = _not_judged(pc, CONVERTED_WORD_WORDS, read)
    # a count that is only a lower bound on some channel is no count: a dash that says how far it was shown
    # [AES17 6.7.3 b; design errata E8]
    n = pc.figures.get("bitsInUse")
    # the dash's reason is the check's own on each channel (the start, a gap, the noise, the toggles stopping short, a
    # shorter word's dither) [design 0, rule 2]
    per = pc.figures.get("channels") or {}
    said = list(dict.fromkeys(c["why"] for c in per.values() if c.get("why")))
    whys = said[0] if len(said) == 1 and all(c.get("why") for c in per.values()) else "; ".join(f"{ch}: {c['why']}" for ch, c in per.items() if c.get("why"))
    if n is None:
        why = f"no bits shown in use: {whys}" if whys else "no toggle could be read"
    else:
        why = (f"at least {n} bits shown in use: {whys}" if whys else
               f"at least {n} bits shown in use, the count past that not found on every channel")
    if converts:                                       # (what was read, and nothing of the word it was dithered to)
        why = f"a bit count was not found for every channel: {read[:1].lower()}{read[1:].rstrip('.')}"
    # [design 6.2; AES17 6.7.3 b]: the count by the clause's criterion wherever it was found; where the noise proves
    # fewer bits kept, the width it proves is said beside it (a path dithered to that width reads the same); where the
    # two are the same count and it is a lower bound on a channel, the count is one too, each channel's said
    c = pc.figures.get("bitsByCriterion")
    by_c = pc.figures.get("bitsByCriterionFound") and c is not None and n is not None
    proven = ((f"the noise proves {n} bits kept: a path dithered to {n} bits would read the same",)
              if by_c and c > n and not converts else ())
    least = by_c and c == n and not pc.figures.get("bitsInUseFound")
    if least and converts:
        by_c = least = False                           # (a count found only so far on a channel: what was read is said)
    if least:
        from dac import names as _NM               # here: dac.names reads this module too
        proven = ("by channel, " + ", ".join(f"{ch}: {_NM.toggle_count_words(x)} bits" for ch, x in per.items()),)
    rd = _fig_reading("bitsInUse", "Bits in use (toggle, narrow band)",
                      c if by_c else (n if pc.figures.get("bitsInUseFound") else None), "bits", why,
                      channel=next(iter(per)) if len(per) == 1 else "",       # one channel's count is that channel's
                      bound=">" if least else None,
                      departures=(pc.figures["departure"],), notes=(pc.figures["band"],) + proven
                      + ((pc.figures["usbNote"],) if pc.figures.get("usbNote") else ())
                      + ((CONVERTED_WORD_WORDS,) if converts else ()))
    return _result(proc, pc, [rd])


def _proc_sublsb(inp: MeasInput) -> Result:
    proc = "path.sublsb"
    if not inp.has("sublsb"):
        return _not_measured(proc, "word length (sub-LSB tone)", "subLsbToneDbfs", "Sub-LSB tone", "dBFS",
                             "The sub-LSB tone")
    # each channel's own full scale [design 6.1, 13.1]: a balance moves one channel only, and is the level check's
    # ... and put on the input range the tone was read on [design 7.2 item 7]
    p = inp.part("sublsb")
    scale = {ch: _scale_from(inp, ch, p) for ch in _driven(p)}
    pc = _sublsb(p, {ch: s[0] for ch, s in scale.items()}, {ch: (s[3], f"it is compared with the {s[1]}") for ch, s in scale.items() if s[3]})
    converts = converting(_dac_settings(inp))
    if converts:
        pc = _not_judged(pc, CONVERTED_WORD_WORDS, _by_channel(pc.figures, _sublsb_read))
    rd = _fig_reading("subLsbToneDbfs", "Sub-LSB tone as it came out", pc.figures.get("toneDbfs"), "dBFS",
                      "the tone is not seen, or the full-scale output is not known",
                      notes=((CONVERTED_WORD_WORDS,) if converts else ())
                      + tuple(dict.fromkeys(f"compared without a correction with the {s[1]}" for s in scale.values() if s[3])))
    return _result(proc, pc, [rd])


_DITHER_PARTS = ("n1", "n", "lowbits:offset", "lowbits:plain", "sublsb")


def dither(inp: MeasInput) -> Result:
    """path.dither: dither_way over n1, n, lowbits:offset, lowbits:plain and sublsb."""
    proc = "path.dither"
    names = _DITHER_PARTS
    if not any(inp.has(nm) for nm in names):
        return _not_measured(proc, "word length (dither)", "ditherRule", "Rounding rule of the path", "",
                             "The low-level signals of the dither check")
    got = [inp.parts.get(nm) for nm in names]
    bits = _dac_settings(inp).get("bits")
    # each signal's scale on the input range it was read on, none where the step to it is not known [design 7.2 item 7]
    scale = {ch: {p.name: s[0] for p in got if p is not None for s in [_scale_from(inp, ch, p)] if not s[3]}
             for ch in _PCM_CHANNELS}
    pc = dither_way(*got, full_scale_v=scale,
                    stream_bits=int(bits) if bits else None)
    if converting(_dac_settings(inp)):
        pc = _not_judged(pc, CONVERTED_WORD_WORDS, _by_channel(pc.figures, _dither_read))
    return _result(proc, pc)


def record_label(name: str, which: str) -> str:
    """The name of a part's record: its own ("" for `which`), the one "up" a range, or the one read "again"."""
    return name + {"": "", "up": " one range up", "again": " read again"}[which]


def _records(parts) -> List[Tuple[str, Part]]:
    """Each record of the parts, named: a part's own, then one range up and the first range read again
    [design 7.2 items 2, 3], each a record of its own."""
    out = []
    for p in parts:
        if p is None:
            continue
        out.append((p.name, p))
        if p.up is not None:
            out.append((record_label(p.name, "up"), p.up))
        if p.again is not None:
            out.append((record_label(p.name, "again"), p.again))
    return out


def _captures_status(parts) -> Optional[Dict[str, Any]]:
    """The stream's underruns and overloads as the runner left them in each capture's meta["status"] (the stream's
    counts so far in that play when that capture was taken): the most any capture saw, and "where", [record, underruns,
    overloads] for each capture whose counts are not zero. None when no capture has a status. The counts start again
    with each signal played, so an underrun in one play shows only in that play's captures [design 6.2]."""
    seen, under, over, where = False, 0, 0, []
    for label, p in _records(parts):
        st = (getattr(p.capture, "meta", None) or {}).get("status")
        if not st:
            continue
        u, o, have = _status_flags(st)
        seen, under, over = seen or have, max(under, u), max(over, o)
        if u or o:
            where.append([label, u, o])
    return {"underruns": under, "overloads": over, "where": where} if seen else None


LEFT_OUT_CHECK_WORDS = ("{parts} {were} left out of the run (not heard), so {it} could not be checked: the check "
                        "holds for the records it read, not for the run.")


def left_out_check(pc: PathCheck, gone: Sequence[str]) -> PathCheck:
    """A path check that did not see the parts `gone` (left out of the run): it names them, keeps them in its figures
    ("leftOut"), and a "confirmed" for the records it read is "cannot tell" for the run [design 6.2, 4.3]."""
    import dataclasses as _dc
    gone = list(dict.fromkeys(str(g) for g in gone))
    words = LEFT_OUT_CHECK_WORDS.format(parts=", ".join(gone), were="was" if len(gone) == 1 else "were",
                                        it="it" if len(gone) == 1 else "they")
    figs = dict(pc.figures or {})
    figs["leftOut"] = gone
    word = "cannot tell" if pc.word == "confirmed" else pc.word
    out = _dc.replace(pc, word=word, detail=f"{pc.detail.rstrip()} {words}".strip(), figures=figs)
    # the parts never heard are members of their own; what kept a confirmed check from confirmed is they
    out.reasons = dict(pc.reasons or {}, **{g: "left-out" for g in gone})
    codes = {c for v in out.reasons.values() for c in (v if isinstance(v, list) else [v])}
    out.reason = (pc.reason if pc.word == "failed" or pc.reason == CONVERTS else next(iter(codes)) if len(codes) == 1 else "several")
    return out


def _proc_continuity(inp: MeasInput) -> Result:
    proc = "path.continuity"
    if not inp.parts:
        return _not_measured(proc, "continuity", "smallestSlipNs", "Smallest slip the records could show", "ns",
                             "No record")
    st = (inp.record or {}).get("status")
    caps = _captures_status(inp.parts.values())
    if st is None:
        st = caps
    elif caps is not None and caps["where"]:
        # the run's status is its last play's alone: the captures' own show the plays before it. Each is named, and
        # the counts are the most one status showed, not a sum (a part and its reading again share one play's counts)
        u, o, _ = _status_flags(st)
        st = {"underruns": max(u, caps["underruns"]), "overloads": max(o, caps["overloads"]),
              "where": caps["where"] + ([["the run's last play", u, o]] if u or o else [])}
    pc = _continuity_long(list(inp.parts.values()), st, converting(_dac_settings(inp)))
    long_detail = pc.detail
    pc = _short_continuity(pc)
    gone = [str(x.get("name")) for x in ((inp.record or {}).get("leftOut") or []) if isinstance(x, Mapping)]
    if gone:
        # [design 4.3]: a part left out of the run (never heard) was not checked: the run as a whole is not shown
        # clear, whatever its other records show
        pc = left_out_check(pc, gone)
    slip = pc.figures.get("smallestSlipS")
    # the dash's reason is the check's own: "none was played between pilots" only where that is so
    why = "no record carries a tone strong enough to time, and none was played between pilots"
    if pc.word != "not shown":
        why = long_detail.removeprefix("Continuity: ").removeprefix("Nothing flagged.").strip().rstrip(".")
        why = why.removeprefix("The pilots can't tell for ") or "nothing in the records could show a slip"
    rd = _fig_reading("smallestSlipNs", "Smallest slip the records could show", None if slip is None else slip * 1e9,
                      "ns", why)
    # [SA-CD Part 2 D.3.1]: the figure is that of the record it is the smallest in, whose DSD stream over its limit is said
    from dac.meas.dsd import _peak_marked              # here: dac.meas.dsd imports this module
    by = pc.figures.get("parts") or {}
    if any(isinstance(p.blocks, Mapping) and p.blocks.get("bandLimitHz") for _, p in _records(inp.parts.values())):
        rd = dataclasses.replace(rd, notes=tuple(rd.notes) + (_BK.BAND_LIMIT_WORDS.format(
            edge=_X.num(_T.UPPER_BAND_EDGE_HZ / 1000.0, "kHz")),))
    rds = [rd]
    _peak_marked(rds, 0, [p for p in inp.parts.values() if slip is not None and any(
        lb in (*pc.figures.get("checked", ()), *pc.figures.get("notChecked", ()))
        and (by.get(lb) or {}).get("smallestSlipS") == slip for lb, _ in _records([p]))])
    return _result(proc, pc, rds)


def _proc_channels(inp: MeasInput) -> Result:
    proc = "path.channels"
    if not (inp.has("left") or inp.has("right")):
        return _not_measured(proc, "channels", "channelsApartDb", "Quiet tone over the other input", "dB",
                             "The left and right tones")
    pc = _channels(inp.parts.get("left"), inp.parts.get("right"))
    rds = []
    for side, ch in (("left", "L"), ("right", "R")):
        info = pc.figures.get(side, {})
        v = info.get("apartDb")
        if v is not None:
            rds.append(Reading("channelsApartDb", "Quiet tone over the other input", v, "dB", channel=ch))
        else:
            why = (f"the {side} tone was not played" if not info else
                   f"the {side} tone was seen on neither input" if not info.get("ownSeen") else
                   f"nothing of the {side} tone on the other input")
            rds.append(_dash("channelsApartDb", "Quiet tone over the other input", "dB", why, channel=ch))
    return _result(proc, pc, rds)


def _dop_scale(inp: MeasInput, on: Part) -> Tuple[Dict[str, float], Dict[str, str], Dict[str, str], Dict[str, str],
                                                  Dict[str, Tuple[str, ...]]]:
    """PCM full scale's output by channel for the DoP check on the part `on`, volts RMS on that capture's input range, how
    each was found or why not; for each channel whose figure was not measured at full scale, or could not be put on that
    range, those words again (_dop never confirms on one); and for the latter _saved_on's code: as S11
    reads it (dac.meas.dsd's reading: this run's pcm:t0, played on the same stream; else the device check's L2 where L1
    is full scale, else its gain, else its L2 raised by L1, else as given) [design 4.4, 10.3 S11], so path.dop and S11
    hold the decoded tone against the same figure. A pcm:t0 that cannot be read (an overloaded capture, a tone not found
    or not over its noise) withholds the
    figure there, as in S11; no earlier figure stands in for it. Each channel's own: a balance moves one channel only
    [design 6.1, 13.1], and one the record holds no level for is not given the other's. Without pcm:t0 and without
    those, the full-scale output this run's PCM parts show (_scale_from), with that as its source. Last, by channel, the
    names of the parts the figure was read from, a pcm:t0 that withholds it among them."""
    from dac.meas import dsd as _DSD               # here: dac.meas.dsd imports this module
    fs_by: Dict[str, float] = {}
    how: Dict[str, str] = {}
    est: Dict[str, str] = {}
    unplaced: Dict[str, str] = {}
    of: Dict[str, Tuple[str, ...]] = {}
    for ch in _PCM_CHANNELS:
        v, how[ch], measured, why, of[ch] = _DSD._pcm_fs_v(inp, ch, on)
        if not v and not inp.has("pcm:t0"):
            v, src, measured, why, of[ch] = _scale_from(inp, ch, on)
            how[ch] = src if v else how[ch]
        if v:
            fs_by[ch] = v
            if not measured or why:
                est[ch] = how[ch]
            if measured and why:
                unplaced[ch] = why
    return fs_by, how, est, unplaced, of


def _lock_elsewhere(pc: PathCheck, chosen: Part, others: Sequence[Part],
                    fs_by: Mapping[str, float], converts: bool = False) -> PathCheck:
    """pc, the DoP check on `chosen`, with the run's other DSD tone captures looked at for lock lost [design 4.4, 6.2],
    each part's own and its further ones (one range up, the first range read again [design 7.2 items 2, 3]; an
    overloaded one is not looked at; figures "lockLookedAtFurther"), those of `chosen` among them:
    single tones at or under 0 dB SA-CD [SA-CD Part 2 D.2] only, louder ones (where a modulator may overload) left
    out. A burst of hiss (lock lost for a moment) fails it in any of them; no decoded tone, or the tone in a hiss (a
    whole record out of lock), only in a tone at DOP_LOCK_ELSEWHERE_FROM_DB or over, as _dop judges them; the detail
    names the capture judged and those looked at, and for what. The program's own way of stating what the result
    covers. converts: the player is stated as converting the files (converting): each part's own capture alone is looked
    at, as in 0.62.0, whose words name no other."""
    looked, further, lost, bursts_only = [], [], [], []
    own = {id(p) for p in others}
    others = [dataclasses.replace(p, name=label) if id(p) not in own else p
              for label, p in _records([chosen, *others])
              if p is not chosen and (id(p) in own or not (converts or p.capture.overloaded))]
    for p in others:
        if getattr(p.spec, "kind", None) != "sine" or any(
                float(ln.amp) > _T.DSD_SACD_REF_AMP for ln in p.sent.lines if getattr(ln, "role", "tone") == "tone"):
            continue
        try:
            other = _dop(p, None, fs_by)
        except ValueError:
            continue
        (looked if id(p) in own else further).append(p.name)
        top = max(float(ln.amp) for ln in p.sent.lines if getattr(ln, "role", "tone") == "tone")
        whole = _db(top / _T.DSD_SACD_REF_AMP) >= DOP_LOCK_ELSEWHERE_FROM_DB
        if not whole:
            bursts_only.append(p.name)
        for ch, info in other.figures.get("channels", {}).items():
            # each way _dop fails a channel: a burst of hiss, no decoded tone, the tone in a hiss (a whole record out
            # of lock has no bursts) [design 4.4]
            if info.get("bursts"):
                lost.append(f"{p.name} {ch}: a burst of hiss {_time(info['bursts'][0])} into the record: the DAC "
                            f"lost lock for a moment")
            elif not whole:
                continue
            elif info.get("thdnDb") is None:
                lost.append(f"{p.name} {ch}: no decoded tone at {_hz(info['toneHz'])}")
            elif info["thdnDb"] > DOP_UNLOCKED_THDN_DB:
                lost.append(f"{p.name} {ch}: the tone sits in a hiss, THD+N {_X.db(info['thdnDb'])}: not locked")
    word = "failed" if lost else pc.word
    if looked or further:
        full = [n for n in looked + further if n not in bursts_only]
        what = ([f"{', '.join(full)} looked at for lock lost only"] if full else []) + (
            [f"{', '.join(bursts_only)} {'' if full else 'looked at '}for bursts of hiss only (too quiet for its "
             f"THD+N to tell a hiss)"] if bursts_only else [])
        tail = f"; {', '.join(what)}: " + ("; ".join(lost) if lost else "none")
    elif not others:
        tail = ", the only DSD tone captured"
    else:
        tail = f"; the other DSD tone captures ({', '.join(p.name for p in others)}) not looked at"
    scope = f" Judged on {chosen.name}{tail}."
    return PathCheck(pc.name, word, _DOP_HEADS[word] + pc.detail[len(_DOP_HEADS[pc.word]):] + scope,
                     dict(pc.figures, judgedOn=chosen.name, lockLookedAt=looked, lockLookedAtFurther=further,
                          lockLostElsewhere=lost))


def _dop_tones(inp: MeasInput) -> List[Part]:
    """The run's DSD tones, the one the DoP check judges first."""
    cands = [p for p in inp.parts.values() if isinstance(p.sent, DsdStream) and _tone_lines_dsd(p.sent)]
    order = {"dsd:t20": 0, "dsd:t0": 1}
    return sorted(cands, key=lambda p: order.get(p.name, 2))


def _proc_dop(inp: MeasInput) -> Result:
    proc = "path.dop"
    cands = _dop_tones(inp)
    if not cands:
        return _not_measured(proc, "dop", "dopThdnDb", "Decoded DSD tone's THD+N", "dB", "A DSD tone over DoP")
    # PCM full scale as S11 reads it, each channel's own [design 4.4, 10.3 S11; design 6.1, 13.1]
    chosen = cands[0]
    fs_by, how, est, unplaced, _ = _dop_scale(inp, chosen)
    converts = converting(_dac_settings(inp))
    pc = _lock_elsewhere(_dop(chosen, None, fs_by, dop_silent(inp), est, unplaced), chosen, cands[1:], fs_by, converts)
    held = [f"{ch}, {how[ch]}" for ch in pc.figures.get("channels", {}) if ch not in fs_by and inp.has("pcm:t0")]
    if held:
        pc = PathCheck(pc.name, pc.word, f"{pc.detail} PCM full scale withheld: {'; '.join(held)}.", pc.figures,
                       reason=pc.reason, reasons=pc.reasons)
    if converts:
        pc = _dop_converted(pc)
        pc = dataclasses.replace(pc, detail=pc.detail + (f" PCM full scale withheld: {'; '.join(held)}." if held else ""))
    rds = []
    for ch, info in pc.figures.get("channels", {}).items():
        rds.append(_fig_reading("dopThdnDb", "Decoded DSD tone's THD+N, 20 Hz to 20 kHz", info.get("thdnDb"), "dB",
                                "no decoded tone", channel=ch))
    from dac.meas.dsd import _peak_marked              # here: dac.meas.dsd imports this module
    _peak_marked(rds, 0, [chosen])                     # [SA-CD Part 2 D.3.1]
    return _result(proc, pc, rds)


def _tone_lines_dsd(stream: DsdStream) -> bool:
    return any(getattr(ln, "role", "tone") == "tone" and float(ln.amp) > 0 for ln in stream.lines)


def _proc_deemphasis(inp: MeasInput) -> Result:
    proc = "path.deemphasis"
    # each driven channel's response on its own: a player may apply de-emphasis to one channel only [design 6.2]
    pts: Dict[str, Dict[float, float]] = {}
    for nm, p in inp.parts_like("f:").items():
        bits = nm.split(":")
        if len(bits) == 3 and bits[2] == "-20":
            for ch in _driven(p):
                ln = _main_line(p, ch)
                if ln is None:
                    continue
                r = _Rec(p, ch)
                if r.seen(float(ln.freq)):
                    pts.setdefault(ch, {})[float(ln.freq)] = _db(r.amp(float(ln.freq)) / float(ln.amp))
    if not any(len(v) >= 2 for v in pts.values()):
        return _not_measured(proc, "de-emphasis", "deemphasisRmsDb", "Response against 50/15 µs de-emphasis", "dB",
                             "The response at -20 dB")
    driven = sorted({ch for p in inp.parts_like("f:").values() for ch in _driven(p)}, key=_PCM_CHANNELS.index)
    pc = _each_channel([(ch, _deemphasis(pts.get(ch, {}))) for ch in driven])
    rd = _fig_reading("deemphasisRmsDb", "Response against 50/15 µs de-emphasis (RMS difference)",
                      pc.figures.get("rmsFromDeemphasisDb"), "dB", "no point where de-emphasis would show")
    return _result(proc, pc, [rd])


# ---------------------------------------------------------------------------------------------------------------------
# The path checks' own functions, each also the procedure path.<name> when given a MeasInput alone

def rate(ratecheck, reference: Optional[Part] = None):
    """[design 6.2] rate: the rate-check tone and its image against the 997 Hz reference -> PathCheck. Given a
    MeasInput: the procedure path.rate (parts ratecheck and t20, or another 997 Hz part) -> Result."""
    if isinstance(ratecheck, MeasInput):
        return _proc_rate(ratecheck)
    return _ratecheck(ratecheck, reference)


def level(l2_v, maker_v: Optional[float] = None, earlier_v: Optional[float] = None):
    """[design 6.2] level, the program's own check: L2 [design 9.1] against the maker's figure (LEVEL_CONFIRM_MAKER_DB)
    and the same DAC's earlier run
    (LEVEL_CONFIRM_EARLIER_DB); with neither, "not shown" -> PathCheck. Given a MeasInput: path.level, reading
    inp.l2_v (or the full-scale part), settings dac.fullScaleV (0: not given) and record "earlierL2V" -> Result."""
    if isinstance(l2_v, MeasInput):
        return _proc_level(l2_v)
    return _level(l2_v, maker_v, earlier_v)


def sublsb(part, full_scale_v: Optional[float] = None):
    """[design 6.2]'s second way: the sub-LSB tone -> PathCheck (figures "way": clean, square, gone, reduced with
    dither, under the noise). full_scale_v (RMS volts of a full-scale sine) lets "gone" be told from "under the noise".
    Given a MeasInput: path.sublsb -> Result."""
    if isinstance(part, MeasInput):
        return _proc_sublsb(part)
    return _sublsb(part, full_scale_v)


def continuity(parts, status=None):
    """[design 6.2] dropouts and data errors over the parts of a run -> PathCheck; figures smallestSlipS. Given a
    MeasInput: path.continuity (every part; the stream's status from record "status" and from every capture's meta
    "status", each play's counts starting again) -> Result."""
    if isinstance(parts, MeasInput):
        return _proc_continuity(parts)
    return _continuity(list(parts), status)


def channels(left_only, right_only: Optional[Part] = None):
    """[design 12.3]: the quiet tone on the left only, then the right, each confirmed on its own input -> PathCheck.
    Given a MeasInput: path.channels (parts left, right) -> Result."""
    if isinstance(left_only, MeasInput):
        return _proc_channels(left_only)
    return _channels(left_only, right_only)


def dop(part, stream: Optional[DsdStream] = None, full_scale_v: Optional[float] = None):
    """[design 6.2] DoP: the decoded tone at its expected level (full_scale_v, the PCM full-scale output in volts RMS
    as measured, needed for it) and its noise and THD+N against the stream's own as sent -> PathCheck. Given a
    MeasInput: path.dop
    (the first DSD tone part, dsd:t20 first; the full-scale output from the run) -> Result."""
    if isinstance(part, MeasInput):
        return _proc_dop(part)
    return _dop(part, stream, full_scale_v)


def deemphasis(response_db):
    """[design 6.2] de-emphasis left on: {Hz: dB} (any reference: the lowest frequency's point is taken as 0 dB) ->
    PathCheck. Given a MeasInput: path.deemphasis from the parts f:<hz>:-20 -> Result."""
    if isinstance(response_db, MeasInput):
        return _proc_deemphasis(response_db)
    return _deemphasis(response_db)

