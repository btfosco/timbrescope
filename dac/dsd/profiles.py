"""The plain DSD modulator profiles, two for each DSD rate [design 5.5 "The modulators", Decision 19].

A profile is one modulator loop with its filter, its dither and its limits, for one DSD rate. No published plain
design gives both about 120 dB and the format's full level of +3.10 dB SA-CD [design 5.5, from the published designs
of Reefman & Janssen 2004, §3.1, Table 1, p.172 and Reefman and Nuijten (AES paper 5396, 2001), p.2], so each rate has
two:

- "quiet": a seventh-order loop, its noise transfer function's zeros at DC and in three pairs spread over the audio
  band, for the least noise; its measured highest level is lower;
- "high-level": a fifth-order loop with a gentler filter, its zeros at DC and in two pairs, that reaches +3.10 dB
  SA-CD (the format's limit, [SA-CD Part 2 D.3.1]), with more noise.

How the loops were designed (by the scripts in scripts/dac_profiles/, which remake DESIGNS and MEASURED; its README says
how). Every loop is a ChainLoop of dac.dsd.reference (THE definition of the update): a lone first integrator, which puts
a zero of the noise transfer function exactly at DC [design 5.5; Vanderkooy & Lipshitz I p.8], then resonator pairs
(states 2-3, 4-5, 6-7) whose feedback g = 2 (1 - cos(2 pi f / rate)) puts a pair of zeros on the unit circle at f
(resonators made by feedback over two integrators, as in the seventh-order loop of Reefman and Nuijten, AES paper 5396,
2001, Fig. 2, p.2; the update order is dac.dsd.reference's). The zeros are at the roots of the Legendre polynomial of
the loop's order times 20 kHz: the monic polynomial of least mean square over the band, so the spread that leaves least
noise in 20 kHz (the classical optimal spreading of a noise transfer function's zeros; no local source gives it). The
poles are a Butterworth high-pass of the loop's order at the profile's corner (bilinear, prewarped), as in the published
designs [Reefman & Janssen 2004, §3.1, p.172: Butterworth high-pass design NTFs; Lipshitz & Vanderkooy 2001, p.4: poles
of approximately Butterworth alignment]. The feed-forward coefficients c were solved so that the loop's own noise
transfer function (dac.dsd.ntf.ntf_zpk) has exactly those poles (the program's own method); b0 = 1, so the signal passes
at unit gain at DC. Every loop's NTF passes dac.dsd.ntf.accept (leading coefficient 1, poles inside, zeros on the
circle, mean log |NTF| zero [Gerzon & Craven 1989, Theorem 1, p.6]) and has its zero at DC (has_dc_zero).

The corner is the same in hertz at every rate (55 kHz quiet, 60 kHz high-level). A loop's behaviour is set per
sample, so the same loop run at twice the rate keeps its stability limit and only moves its noise up in hertz, which
wastes the rate [design 5.5 "Designed for its DSD rate"]; keeping the corner in hertz takes the higher rate on
purpose, as BOTH a gentler filter (its out-of-band gain, `hinf`, falls from about 1.3 at DSD64 to about 1.07 at
DSD256) and lower noise (each profile's `about` gives both figures). That plain loops at DSD128 and DSD256 can meet
what one at DSD64 can't is also Heeb and others' finding (AES paper 9489, 2016, §2.4, Table 1, p.3). Noise is not
pushed lower still: much below -150 dB SA-CD the program's own figures cannot read it (a 0 dB SA-CD tone's power is
subtracted in double precision).

Clippers [design 5.5 "Clipping integrators, the later ones first"; Reefman & Janssen 2004, §3.1, pp.172-173: clip levels
set from the integrators' levels seen near overload, the higher-order clippers arranged to act first, since a clip on
the first integrators is clearly audible]. Each state's clip level is a multiple of the largest swing that state showed
over SWING_RUNS runs of RUN_S seconds of a 1 kHz sine, with the dither on, at the level `clip_from_db` (the profile's
highest level as first measured, within 0.1 dB of the highest level now): the last integrator at LAST_CLIP_TIMES (1.3)
times, just over what it reaches, and each earlier state far over its own, at EARLIER_CLIP_TIMES plus one for each state
after it (7, 8, ... times); these multiples are the program's own judgement. So in a run that goes wrong the last
integrator clips first: its clips are counted and reported and the stream goes on, and a loop that recovers is issued. A
clip on one of the first `early` states (half the states, rounded up) makes a run void [design 5.5], and render() does
not issue it. The watch on the filter state is render()'s alone, on the threshold's base (MOD_STATE_WATCH_TIMES, 4 times
max_state, the largest state at the highest level [design 15.2]). The last state is the filter's largest by orders of
magnitude and its clipper holds it under 1.3 times its swing, so the watch is not what catches a runaway: the early
clippers are, within a few hundred samples of the last integrator's first clip when the loop does not recover.

Dither [design 5.5 "Dither"]: rectangular at the quantiser, peak-to-peak in steps: 0.25 (the quarter step under which
idle patterns came back in fourth- and fifth-order loops [Norsworthy & Rich 1993, §X]) for every loop at DSD128 and
DSD256, whose gentler filters bear it at +3.10 dB SA-CD; at DSD64, 0.1 step for the seventh-order loops (between the
0.0013 that broke the published seventh-order design's limit cycle [Lipshitz & Vanderkooy 2001, p.5] and the 0.17 it
bears [Lipshitz & Vanderkooy 2001, pp.6-7]) and 0.15 step for the fifth-order loops: the program's own choices. The
DSD64 loops' dither is under the quarter step, and the profiles' own checks (dac.dsd.checks, check 3) find low-level
harmonics there that it removes; with these filters a quarter step does not hold the levels [design 5.5] asks of them
(+3.10 dB SA-CD high-level, about +0.8 quiet), so the DSD64 loops wait on a choice of filter. Dither narrows the
stable range [Reiss 2008, p.62], so each highest level was measured with it on; the DSD128 and DSD256 quiet loops were
measured again with their quarter step on 23 November 2026 (their clip levels from swings taken with it, as below).

The measured figures (MEASURED below) were found by the scripts in scripts/dac_profiles/, 24 November 2026, with the
clippers as set, on a copy of the compiled loop's update (bit for bit the reference) that stops a run at its first early
clip: a 1 kHz sine (on the PCM family's grid) as render() gives it to the modulator (faded in from silence, divided by
the loop's signal transfer and its level corrected from the stream; not a bare sine), at each level from the start
(0 dB SA-CD quiet, +2 dB SA-CD high-level) up in steps of LEVEL_STEP_DB, RUNS seeds of RUN_S seconds each, a level
failing when any run was void; the highest level is the lowest failing level less MARGIN_DB, rounded down to 0.05 dB,
and never above +3.10 dB SA-CD; then confirmed at that level on CONFIRM_RUNS more seeds and the search's own, none void
(were one void, that level would be the lowest failing level, and the highest level would be taken again MARGIN_DB
under it and confirmed again). This search is the program's own method: no source gives a stability test for loops
above second order [Reiss 2008, p.61], so every limit is found by simulation [design 5.5]. The margin is 0.4 dB: at
0.5 dB the high-level DSD64 loop of the 44.1 kHz family, which first failed at +3.5 dB SA-CD, would stop at +3.0, under
the +3.10 that [design 5.5] asks of it.
max_state is the largest filter state seen there (the watch's base), overloads_per_s the quantiser overloads per second
there, later_clips_per_s the clips on the later states per second there, overloads_1s the overloads of the one-second
stream render() makes of that sine (seed 1, both channels) and snr_db the in-band signal to noise of a 0 dB SA-CD 1 kHz
sine read by dac.dsd.figures (20 Hz to 20 kHz, the mean of three seeds' one-second streams). The levels are a
modulator's, for a sine; a pair, a multitone or noise is judged by its peak [design 5.5; Vanderkooy & Lipshitz IV p.6:
the peak of an audio signal sets the highest input, as a DC does; Vanderkooy & Lipshitz III p.9], and render() watches
every stream as it is made. A DC input is judged the same way: `highest_amp` is the highest level as a peak in fractions
of full modulation, the bound for the DC inputs of check 1 [design 5.5].
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple

from dac import text as _X
from dac.checkvalues import B as _B
from dac import thresholds as _T
from dac.dsd.reference import ChainLoop, Dither

NAMES = ("quiet", "high-level")
# The clippers [design 5.5 "Clipping integrators, the later ones first"], each figure once (the program's own):
LAST_CLIP_TIMES = 1.3     # the last integrator clips at this many times its largest swing: near it, so it clips first
EARLIER_CLIP_TIMES = 6.0  # each earlier state at this many times its swing, plus one for each state after it
SWING_RUNS = 20           # seeds of RUN_S seconds the swings were taken over
# The measurement (the scripts in scripts/dac_profiles/), each figure once (the program's own):
RUN_S = 10.0              # seconds of each run
RUNS = 20                 # seeds per level
CONFIRM_RUNS = 40         # more seeds at the highest level found
MARGIN_DB = 0.4           # the highest level stands this far under the lowest level that failed
LEVEL_STEP_DB = 0.1       # levels tried
# [SA-CD Part 2 D.3.1; design Appendix B]: nothing is asked of a profile above the format's own limit (+3.10 dB SA-CD)
FORMAT_HIGHEST_DB = _B["dsd"]["plus310_sacd_db"]
SEARCH_TOP_DB = FORMAT_HIGHEST_DB + MARGIN_DB + 0.1   # the search's last level


@dataclass(frozen=True)
class Profile:
    """One modulator profile for one DSD rate [design 5.5]. The fields every user of a profile reads first; the rest
    say how it was made and measured."""
    name: str
    rate: int
    loop: Any
    dither: Dither
    highest_db_sacd: float
    snr_db: float
    about: str
    early: int = 0                    # a clip on states 1..early voids a run [design 5.5]
    max_state: float = 0.0            # the largest filter state at the highest level: the watch's base
    overloads_per_s: float = 0.0      # quantiser overloads per second at the highest level (long runs)
    overloads_1s: int = 0             # in render()'s one-second 1 kHz stream at the highest level, seed 1
    first_fail_db: Any = None         # the lowest level that failed in the search or its confirmation (None: none up
                                      # to SEARCH_TOP_DB)
    later_clips_per_s: float = 0.0    # clips on the states after the early ones per second at the highest level
    corner_hz: float = 0.0
    zeros_hz: Tuple[float, ...] = ()
    hinf: float = 0.0                 # the NTF's largest gain (out of band)
    measured: str = ""

    @property
    def order(self) -> int:
        return self.loop.order

    @property
    def highest_amp(self) -> float:
        """The measured highest level as a peak, in fractions of full modulation (0 dB SA-CD is 0.5)."""
        return _T.DSD_SACD_REF_AMP * 10.0 ** (self.highest_db_sacd / 20.0)


@dataclass(frozen=True)
class _Design:
    c: Tuple[float, ...]
    g: Tuple[float, ...]
    clip: Tuple[float, ...]
    corner_hz: float
    zeros_hz: Tuple[float, ...]
    hinf: float
    pp: float
    swing: Tuple[float, ...] = ()     # each state's largest swing in the long runs the clip levels were set from
    clip_from_db: float = 0.0         # the level of those runs (dB SA-CD): the highest level as first measured


# The loops, as the design script in scripts/dac_profiles/ printed them.
DESIGNS: Dict[Tuple[str, int], _Design] = {
    ("quiet", 2822400): _Design(
        c=(0.5469909064886088, 0.14492996260994595, 0.02380432456083931, 0.0025867446195133722, 0.0001734703853276839,
           7.385220601242743e-06, -4.0393437186485275e-08),
        g=(0.0, 0.00032650625662267174, 0.0, 0.0010899384953049207, 0.0, 0.0017854560352277282, 0.0),
        clip=(38.89, 129.4, 811.3, 5283.0, 52740.0, 440600.0, 2328000.0),
        corner_hz=55000.0, zeros_hz=(8116.9, 14830.6, 18982.2), hinf=1.316, pp=0.1,
        swing=(3.241, 11.76, 81.13, 587, 6592, 6.295e+04, 1.791e+06), clip_from_db=2.1),
    ("quiet", 3072000): _Design(
        c=(0.5027937753421177, 0.12255941654592882, 0.018536576780856493, 0.0018578208419123268,
           0.00011508913132234469, 4.544718479452713e-06, -2.1027696109048124e-08),
        g=(0.0, 0.000275605610485119, 0.0, 0.0009200318158535392, 0.0, 0.0015071411942391144, 0.0),
        clip=(36.05, 132.7, 909.7, 7079.0, 74860.0, 646800.0, 4074000.0),
        corner_hz=55000.0, zeros_hz=(8116.9, 14830.6, 18982.2), hinf=1.287, pp=0.1,
        swing=(3.004, 12.06, 90.97, 786.6, 9358, 9.24e+04, 3.134e+06), clip_from_db=2.4),
    ("quiet", 5644800): _Design(
        c=(0.274313995744313, 0.03663974310505895, 0.003051217365130063, 0.0001697603566401688, 5.885513521538182e-06,
           1.3278698190865242e-07, -1.8643636462453392e-10),
        g=(0.0, 8.162822994761676e-05, 0.0, 0.00027250318832305886, 0.0, 0.0004464138301338849, 0.0),
        clip=(56.24, 387.9, 4834.0, 66950.0, 1369000.0, 20520000.0, 220900000.0),
        corner_hz=55000.0, zeros_hz=(8116.9, 14830.6, 18982.2), hinf=1.147, pp=0.25,
        swing=(4.687, 35.26, 483.4, 7439, 1.711e+05, 2.931e+06, 1.699e+08), clip_from_db=3.1),
    ("quiet", 6144000): _Design(
        c=(0.25208660846267067, 0.0309555307031788, 0.0023710750932233716, 0.00012143337682620381,
           3.878459731475112e-06, 8.077195321891611e-08, -9.61742872993857e-11),
        g=(0.0, 6.890258951308681e-05, 0.0, 0.00023002118139925365, 0.0, 0.0003768207970380466, 0.0),
        clip=(59.74, 392.1, 5102.0, 86020.0, 1906000.0, 32780000.0, 366300000.0),
        corner_hz=55000.0, zeros_hz=(8116.9, 14830.6, 18982.2), hinf=1.135, pp=0.25,
        swing=(4.978, 35.65, 510.2, 9558, 2.383e+05, 4.683e+06, 2.818e+08), clip_from_db=3.1),
    ("quiet", 11289600): _Design(
        c=(0.13735940489796133, 0.009210672936587, 0.0003861747964181367, 1.0869960135047367e-05,
           1.915905154689129e-07, 2.224271873352499e-09, -8.13331300441773e-13),
        g=(0.0, 2.0407161599900192e-05, 0.0, 6.81269574014376e-05, 0.0, 0.00011160657154007936, 0.0),
        clip=(61.61, 732.5, 18770.0, 580000.0, 25040000.0, 757400000.0, 17320000000.0),
        corner_hz=55000.0, zeros_hz=(8116.9, 14830.6, 18982.2), hinf=1.071, pp=0.25,
        swing=(5.134, 66.59, 1877, 6.445e+04, 3.13e+06, 1.082e+08, 1.332e+10), clip_from_db=3.1),
    ("quiet", 12288000): _Design(
        c=(0.12621400194934537, 0.007778218356760129, 0.00029978725917051153, 7.760123772229389e-06,
           1.2583415268244826e-07, 1.3453019257001415e-09, -4.1737331906026615e-13),
        g=(0.0, 1.722572155959945e-05, 0.0, 5.750612208843542e-05, 0.0, 9.42074180190211e-05, 0.0),
        clip=(64.93, 852.6, 23420.0, 794800.0, 35080000.0, 1266000000.0, 30390000000.0),
        corner_hz=55000.0, zeros_hz=(8116.9, 14830.6, 18982.2), hinf=1.065, pp=0.25,
        swing=(5.411, 77.51, 2342, 8.831e+04, 4.385e+06, 1.809e+08, 2.338e+10), clip_from_db=3.1),
    ("high-level", 2822400): _Design(
        c=(0.4299495921555217, 0.08875865045041034, 0.010757576341865558, 0.0007571945931190903, 1.659081231179092e-05),
        g=(0.0, 0.0005747562606881473, 0.0, 0.0016276180024761278, 0.0),
        clip=(30.35, 128.2, 898.4, 5716.0, 27350.0),
        corner_hz=60000.0, zeros_hz=(10769.4, 18123.6), hinf=1.241, pp=0.15,
        swing=(3.035, 14.25, 112.3, 816.6, 2.104e+04), clip_from_db=3.1),
    ("high-level", 3072000): _Design(
        c=(0.39519385261915, 0.07509153329303553, 0.008390214996581952, 0.0005462079938746909, 1.1169420337984418e-05),
        g=(0.0, 0.00048515628054146553, 0.0, 0.0013739039549585108, 0.0),
        clip=(28.46, 109.0, 851.2, 6041.0, 30150.0),
        corner_hz=60000.0, zeros_hz=(10769.4, 18123.6), hinf=1.219, pp=0.15,
        swing=(2.846, 12.11, 106.4, 863, 2.319e+04), clip_from_db=3.1),
    ("high-level", 5644800): _Design(
        c=(0.21556026187675478, 0.022498590237656206, 0.001392255043224512, 5.1050793044485876e-05,
           6.155776264098508e-07),
        g=(0.0, 0.000143694227179747, 0.0, 0.00040694590186074464, 0.0),
        clip=(38.2, 229.0, 3154.0, 42950.0, 437100.0),
        corner_hz=60000.0, zeros_hz=(10769.4, 18123.6), hinf=1.114, pp=0.25,
        swing=(3.82, 25.45, 394.2, 6136, 3.362e+05), clip_from_db=3.1),
    ("high-level", 6144000): _Design(
        c=(0.19808876740423456, 0.019012155952513595, 0.0010827490026990507, 3.6597984430092126e-05,
           4.085953999704574e-07),
        g=(0.0, 0.00012129274811800705, 0.0, 0.0003435054877447552, 0.0),
        clip=(37.69, 234.2, 3565.0, 58920.0, 622600.0),
        corner_hz=60000.0, zeros_hz=(10769.4, 18123.6), hinf=1.104, pp=0.25,
        swing=(3.769, 26.02, 445.6, 8417, 4.789e+05), clip_from_db=3.1),
    ("high-level", 11289600): _Design(
        c=(0.10792217552727454, 0.005662931995170101, 0.00017704869380785954, 3.3132805098159126e-06,
           2.0947621369672242e-08),
        g=(0.0, 3.592387942630282e-05, 0.0, 0.00010173906317434422, 0.0),
        clip=(52.0, 513.0, 14180.0, 478000.0, 9491000.0),
        corner_hz=60000.0, zeros_hz=(10769.4, 18123.6), hinf=1.055, pp=0.25,
        swing=(5.2, 57, 1773, 6.828e+04, 7.301e+06), clip_from_db=3.1),
    ("high-level", 12288000): _Design(
        c=(0.09916398466500068, 0.0047827061644753555, 0.00013749551636507059, 2.3679649401686666e-06,
           1.3807695162219307e-08),
        g=(0.0, 3.0323416907007683e-05, 0.0, 8.587821570316123e-05, 0.0),
        clip=(56.49, 567.9, 17490.0, 655800.0, 13990000.0),
        corner_hz=60000.0, zeros_hz=(10769.4, 18123.6), hinf=1.051, pp=0.25,
        swing=(5.649, 63.1, 2186, 9.369e+04, 1.076e+07), clip_from_db=3.1),
}

# Measured by the scripts in scripts/dac_profiles/ (see the module's docstring), 24 November 2026. first_fail_db None:
# no level failed up to
# SEARCH_TOP_DB (+3.6 dB SA-CD), so the highest level is the format's own +3.10.
MEASURED: Dict[Tuple[str, int], Dict[str, Any]] = {
    ("quiet", 2822400): {"highest_db_sacd": 2.0, "snr_db": 122.6, "max_state": 2122150.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": 2.4},
    ("quiet", 3072000): {"highest_db_sacd": 2.5, "snr_db": 123.5, "max_state": 3235610.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": 2.9},
    ("quiet", 5644800): {"highest_db_sacd": 3.1, "snr_db": 125.5, "max_state": 179432000.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": 3.6},
    ("quiet", 6144000): {"highest_db_sacd": 3.1, "snr_db": 126.1, "max_state": 282407000.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
    ("quiet", 11289600): {"highest_db_sacd": 3.1, "snr_db": 129.8, "max_state": 13308200000.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
    ("quiet", 12288000): {"highest_db_sacd": 3.1, "snr_db": 130.3, "max_state": 23551100000.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
    ("high-level", 2822400): {"highest_db_sacd": 3.1, "snr_db": 97.4, "max_state": 19923.5,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": 3.5},
    ("high-level", 3072000): {"highest_db_sacd": 3.1, "snr_db": 98.2, "max_state": 23789.7,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
    ("high-level", 5644800): {"highest_db_sacd": 3.1, "snr_db": 100.3, "max_state": 333252.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
    ("high-level", 6144000): {"highest_db_sacd": 3.1, "snr_db": 100.8, "max_state": 480969.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
    ("high-level", 11289600): {"highest_db_sacd": 3.1, "snr_db": 104.2, "max_state": 7370320.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
    ("high-level", 12288000): {"highest_db_sacd": 3.1, "snr_db": 104.6, "max_state": 11084300.0,
        "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None},
}


# Only for a profile not yet in MEASURED (while scripts/dac_profiles/ measures it): no level is allowed and the watch
# is off.
_UNMEASURED = {"highest_db_sacd": float("-inf"), "snr_db": float("nan"), "max_state": float("inf"),
               "overloads_per_s": 0.0, "later_clips_per_s": 0.0, "overloads_1s": 0, "first_fail_db": None}


def _khz(f: float) -> str:
    return _X.num(f / 1000.0, "kHz")


def _about(name: str, rate: int, d: _Design, m: Dict[str, Any]) -> str:
    order = len(d.c)
    dsd = {2822400: "DSD64", 3072000: "DSD64 (48 kHz family)", 5644800: "DSD128", 6144000: "DSD128 (48 kHz family)",
           11289600: "DSD256", 12288000: "DSD256 (48 kHz family)"}[rate]
    base = DESIGNS[(name, 2822400 if rate % 44100 == 0 else 3072000)]
    first = (f"{'Seventh' if order == 7 else 'Fifth'}-order loop for {dsd}: noise-transfer zeros at DC and "
             f"{', '.join(_khz(z) for z in d.zeros_hz)}, a Butterworth corner at {_khz(d.corner_hz)} "
             f"(out-of-band gain {_X.num(d.hinf)}), dither {_X.num(d.pp)} step peak-to-peak; "
             f"{_X.num(m['snr_db'], 'dB')} signal to noise in 20 kHz at 0 dB SA-CD; measured highest level "
             f"{_X.db(m['highest_db_sacd'], 'dB SA-CD', signed=True)}.")
    if name == "high-level":
        # the corner is that of the poles' Butterworth high-pass, not the corner of the published designs, which is
        # defined otherwise: the two are compared by noise, at DSD64 [Reefman & Janssen 2004, §3.1, Table 1: 95 dB at
        # an 80 kHz corner, 100 dB at 90 kHz]
        first += (f" The corner is the Butterworth corner of the noise transfer function's poles; by its noise the "
                  f"DSD64 loop sits with the published fifth-order designs whose corner is put at 80 to 90 kHz "
                  f"(95 to 100 dB).")
    if rate in (2822400, 3072000):
        return first
    m64 = MEASURED.get((name, 2822400 if rate % 44100 == 0 else 3072000), _UNMEASURED)
    return first + (f" The higher rate is taken on purpose as both a gentler filter (out-of-band gain "
                    f"{_X.num(d.hinf)} against {_X.num(base.hinf)} at DSD64, the corner kept at "
                    f"{_khz(d.corner_hz)}) and lower noise ({_X.num(m['snr_db'], 'dB')} against "
                    f"{_X.num(m64['snr_db'], 'dB')}).")


def _build() -> Dict[Tuple[str, int], Profile]:
    out: Dict[Tuple[str, int], Profile] = {}
    for (name, rate), d in DESIGNS.items():
        m = MEASURED.get((name, rate), _UNMEASURED)
        loop = ChainLoop(c=d.c, g=d.g, clip=d.clip, b0=1.0, step=2.0)
        out[(name, rate)] = Profile(
            name=name, rate=rate, loop=loop, dither=Dither(pp=d.pp, seed=1),
            highest_db_sacd=float(m["highest_db_sacd"]), snr_db=float(m["snr_db"]), about=_about(name, rate, d, m),
            early=(loop.order + 1) // 2, max_state=float(m["max_state"]), overloads_per_s=float(m["overloads_per_s"]),
            overloads_1s=int(m["overloads_1s"]), first_fail_db=m["first_fail_db"],
            later_clips_per_s=float(m["later_clips_per_s"]), corner_hz=d.corner_hz,
            zeros_hz=d.zeros_hz, hinf=d.hinf, measured=MEASURED_HOW)
    return out


MEASURED_HOW = (f"Measured 24 November 2026 by scripts/dac_profiles/measure_levels.py on the compiled loop's update, "
                f"with the "
                f"clippers and the dither as set: a 1 kHz sine as the renderer gives it to the modulator (faded in, "
                f"its level corrected) at levels in steps of {_X.num(LEVEL_STEP_DB, 'dB')}, "
                f"{RUNS} seeds of {_X.num(RUN_S, 's')} at each level; the highest level is "
                f"{_X.num(MARGIN_DB, 'dB')} under the lowest at which any run was void (an early integrator clipped), "
                f"at most +3.10 dB SA-CD, and was confirmed on {CONFIRM_RUNS} more seeds with none void.")

PROFILES: Dict[Tuple[str, int], Profile] = _build()


def profile(name: str, rate: int) -> Profile:
    """The profile `name` ("quiet" or "high-level") for the DSD rate `rate`; ValueError for any other."""
    if name not in NAMES:
        raise ValueError(f"a DSD profile is one of {', '.join(NAMES)}, not {name!r}")
    p = PROFILES.get((name, int(rate)))
    if p is None:
        raise ValueError(f"there is no DSD profile for {rate} Hz: the rates are "
                         f"{', '.join(str(r) for r in _T.DSD_RATES)}")
    return p


def fingerprint(p: Profile) -> str:
    """Everything about a profile that decides a stream's bits and counts: part of each rendered stream's cache name."""
    lp = p.loop
    return repr((p.name, int(p.rate), tuple(lp.c), tuple(lp.g), tuple(lp.clip), lp.b0, lp.step, p.dither.pp,
                 int(p.early), float(p.max_state)))
