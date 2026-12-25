"""Block checks against the clock fit [design 7.3], the smallest slip, the pilots' check and the gate [design 8.4]:
dac.clock.blocks against [design Appendix B]'s figures and the simulated DAC (dac.sim) with planted path faults
([design T13], the capture side). The block check, its scatter formula n / (S sqrt(2T)) and the gate are the
program's own method [design 7.3, 8.4; design errata E16]; no publication gives them. The gate's chi-square points
come from the Wilson-Hilferty approximation (a textbook result, named in words), checked here by simulation.

Tolerances. [design Appendix B]'s scatter figures within 5 % (they are quoted to two figures); [design 8.4]'s leakage
figures (20 log10(2 pi f sigma), the RMS jitter relation of [Dunn AN-5 p. 23, eq. 9]) within 0.5 dB. Captures are 3 s at
48 kHz (17 blocks of 0.17 s), started a second after the play so the sharp filter's start has rung down; a fault is
planted half way into block 7 (index 6) so the block it lands in is not in doubt. Faults are planted where the check is
weakest too: a slip of one frame where the threshold is just under a frame, a fit that is off for the record, slow level
drift, slips in the first and last blocks, and pilots that depart by a part of a frame.
"""
import json
import math

import numpy as np
import pytest

from dac import model as M
from dac import thresholds as T
from dac.checkvalues import B
from dac.clock import blocks as BK
from dac.clock import fit as F
from dac.signals import make
from dac.sim.dac import SimulatedDac, capture, lines_of
from dac.sim.faults import FaultyFeed, fault
from dac import run as RUN
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from test_dac_run import DEV, _analyzer, _native_dir, state_root  # noqa: F401  (the bench of the runner's tests)

FS = 48000
RATE = 48000
T0 = 1.0                     # capture starts a second after the play
REC_S = 3.0
BLOCK_S = 0.17
FULL_V = 2.0                 # the simulated DAC's full scale, volts RMS ([design Appendix B]'s 2 V DAC)
FLOOR_DBV = -116.0           # dac.sim.capture's analyzer floor in 20 Hz to 20 kHz; the 0 dBV range's noise [design 2.2]
BAND_HZ = T.UPPER_BAND_EDGE_HZ - 20.0
FIGURE_TOL = 0.05            # [design Appendix B]'s two-figure values
LEAK_TOL_DB = 0.5            # [design 8.4]'s figures for scale
FAULT_BLOCK = 6              # the block a planted fault lands in (half way into it)


def _density(dbv_in_band):
    return 10.0 ** (dbv_in_band / 20.0) / math.sqrt(BAND_HZ)


def _tone_v(dbfs):
    return FULL_V * 10.0 ** (dbfs / 20.0)


def _sig(level=-1.0, freq=997.0, rate=RATE):
    return make(M.spec("sine", rate, freq=freq, level=level))


def _capture(sig, faults=(), *, ppm=0.0, drift=0.0, rec_s=REC_S, **dac_kw):
    d = SimulatedDac(ppm=ppm, drift_ppm_per_s=drift, **dac_kw)
    rate = sig.spec.rate
    feed = FaultyFeed(sig.frames, list(faults), bits=sig.spec.bits, rate=rate)
    d.play(rate=rate, bits=sig.spec.bits, frames=feed.frames, lines=feed.lines(lines_of(sig)), start_s=0.0)
    left, right = capture(d, FS, T0, int(rec_s * FS), analyzer_noise_dbv=FLOOR_DBV)
    return left, right


def _truth(ppm, drift, rate=RATE):
    """The simulated DAC's clock as a fit: its offset at the capture's first frame (the drift ran for T0) and drift."""
    return M.ClockFit.of(FS, rate, ppm=ppm + drift * T0, drift_ppm_per_s=drift, source="truth")


def _fault_frame(rate=RATE):
    """The DAC frame half way into block FAULT_BLOCK of the capture (the play started at analyzer time 0)."""
    return int(round(rate * (T0 + (FAULT_BLOCK + 0.5) * BLOCK_S)))


# ---------------------------------------------------------------------------------------- [design Appendix B, 7.3, 8.4]

def test_predicted_scatter_reproduces_appendix_b():
    bb = B["between_blocks_ns"]
    # [design 2.2]: a 2 V DAC's full level is read on +12 dBV, noise -113.5 dB
    full_noise_dbv = 20 * math.log10(FULL_V) - 113.5
    analyzer = _density(FLOOR_DBV)
    dac110 = math.sqrt(analyzer ** 2 + _density(20 * math.log10(FULL_V) - 110.0) ** 2)
    cases = {
        "full": (_tone_v(0.0), _density(full_noise_dbv), 997.0),
        "m60_analyzer": (_tone_v(-60.0), analyzer, 997.0),
        "m60_dac110": (_tone_v(-60.0), dac110, 997.0),
        "m80": (_tone_v(-80.0), analyzer, 997.0),
        "41hz_m40": (_tone_v(-40.0), analyzer, 41.0),
    }
    for key, (s, n, f) in cases.items():
        got = BK.predicted_scatter_s(s, n, BLOCK_S, f) * 1e9
        assert abs(got / bb[key] - 1.0) <= FIGURE_TOL, (key, got, bb[key])
    # one block against the fit is sqrt(2) under the scatter between two [design 7.3]
    one = BK.predicted_scatter_s(_tone_v(-60), analyzer, BLOCK_S, 997.0, between=False)
    two = BK.predicted_scatter_s(_tone_v(-60), analyzer, BLOCK_S, 997.0)
    assert two / one == pytest.approx(math.sqrt(2.0), rel=1e-12)
    assert BK.predicted_scatter_s(0.0, analyzer, BLOCK_S, 997.0) == math.inf


def test_a_lost_frame_stays_six_times_over_down_to_the_levels_of_7_3():
    # [design 7.3]: a lost frame stays six times over the scatter down to about -112 dB at 997 Hz and -84 dB at 41 Hz
    # (2 V DAC of 110 dB, the analyzer's floor beside it): there the threshold is one frame at 48 kHz, within 1 dB of
    # level
    n = math.sqrt(_density(FLOOR_DBV) ** 2 + _density(20 * math.log10(FULL_V) - 110.0) ** 2)
    for f, level in ((997.0, -112.0), (41.0, -84.0)):
        thr = T.BLOCK_SCATTER_TIMES * BK.predicted_scatter_s(_tone_v(level), n, BLOCK_S, f)
        assert abs(20 * math.log10(thr * RATE)) <= 1.0, (f, thr * RATE)


def test_leakage_figures_of_8_4():
    assert abs(BK.leakage_dbc(997.0, 0.16e-9) - (-120.0)) <= LEAK_TOL_DB
    assert abs(BK.leakage_dbc(20000.0, 0.05e-9) - (-104.0)) <= LEAK_TOL_DB
    assert BK.leakage_dbc(997.0, 0.0) == -math.inf


def test_thresholds_come_from_dac_thresholds():
    # a gap's level floor is the module's own assumption ([design 7.3] gives none): well over the 0.02 dB a reading
    # repeats to over half a minute ([design 7.3], bench), never [design 7.4]'s 0.01 dB steadiness test, which slow
    # drift trips
    assert BK.BLOCK_LEVEL_FLOOR_DB >= 2 * 0.02
    assert BK.DENSITY_SPAN_BINS is F.DENSITY_SPAN_BINS
    # the module's own threshold is the thresholds' constants, not a copy: a block report's floor follows them
    sig = _sig()
    left, _ = _capture(sig, rec_s=1.0)
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(0, 0))
    assert rep.threshold_s == max(T.BLOCK_SCATTER_TIMES * rep.predicted_s, T.BLOCK_FLOOR_S)
    one = BK.block_check(left, FS, sig.lines[0].freq, F.unity(FS, RATE), single_clock=True)
    assert one.threshold_s == max(T.BLOCK_SCATTER_TIMES * one.predicted_s, T.SINGLE_CLOCK_SPAN_S)


# --------------------------------------------------------------------------------------- [design T13], the capture side

@pytest.mark.parametrize("ppm, drift", [(200.0, 0.01), (-200.0, -0.01)])
def test_clean_captures_with_offset_and_drift_are_not_flagged(ppm, drift):
    sig = _sig()
    left, right = _capture(sig, ppm=ppm, drift=drift)
    cf = F.fit(left, right, FS, RATE, sig.lines)
    rep = BK.block_check(left, FS, sig.lines[0].freq, cf, since_change_s=4.0)
    assert rep.flagged == [], rep.text
    assert rep.word == "confirmed", rep.text
    # a full-level tone: the floor sets it, twice over, for a slip half way into either end block shows only half its
    # step
    assert rep.smallest_slip_s == pytest.approx(2 * T.BLOCK_FLOOR_S, rel=0.02)
    assert rep.smallest_slip_s < rep.frame_s
    assert not rep.refined
    assert rep.blocks == int(REC_S / BLOCK_S)
    # sigma is the blocks' RMS against the fit [design 8.4], as the tone's noise predicts it for one block (17 blocks:
    # the RMS scatters by some 17 %, and the fit may read the other channel); never against the median [design 7.3]
    assert 0.5 < rep.sigma_s / (rep.predicted_s / math.sqrt(2)) < 1.5
    assert 0.5 < rep.sigma_s / cf.sigma_s < 2.0
    assert rep.sigma_s == pytest.approx(math.sqrt(np.mean(rep.deviations_s ** 2)))
    assert "Confirmed" in rep.text and "e-" not in rep.text


def test_a_repeated_block_is_flagged_at_its_block_with_its_frames():
    """Three frames played twice half way into block 6, fitted from the faulty record itself (as the runner fits):
    the fit takes part of the slip into its ratio, the check refines it and finds a step of three frames there."""
    sig = _sig()
    at = _fault_frame()
    left, right = _capture(sig, [fault("repeat", at=at, count=3)], ppm=-200.0, drift=0.01)
    cf = F.fit(left, right, FS, RATE, sig.lines)
    rep = BK.block_check(left, FS, sig.lines[0].freq, cf, since_change_s=10.0)
    assert rep.word == "failed", rep.text
    slips = [fl for fl in rep.flagged if fl["kind"] == "slip"]
    assert [fl["block"] for fl in rep.flagged] == [FAULT_BLOCK], rep.flagged
    assert len(slips) == 1
    fl = slips[0]
    assert round(fl["frames"]) == -3 and abs(fl["frames"] + 3) < 0.05, fl     # played twice: the DAC falls behind
    true_at = (FAULT_BLOCK + 0.5) * BLOCK_S
    assert abs(fl["slipAtS"] - true_at) <= BLOCK_S / 2, fl
    assert fl["sinceChangeS"] == pytest.approx(10.0 + fl["slipAtS"])
    assert rep.refined
    assert "slip" in rep.text and "e-" not in rep.text


def test_a_long_repeated_block_shows_modulo_the_tones_cycle():
    """480 frames (10 ms) played twice: the step is known only modulo the tone's cycle (48.1 frames at 997 Hz), so it
    reads 480 mod 48.144 = +1.44 frames, and it is flagged at its block."""
    sig = _sig()
    f = sig.lines[0].freq
    left, _ = _capture(sig, [fault("repeat", at=_fault_frame(), count=480)], ppm=200.0, drift=0.01)
    rep = BK.block_check(left, FS, f, _truth(200.0, 0.01))
    assert rep.word == "failed"
    assert [fl["block"] for fl in rep.flagged] == [FAULT_BLOCK], rep.flagged
    cycle = RATE / f
    expect = math.remainder(-480.0, cycle)
    assert rep.flagged[0]["frames"] == pytest.approx(expect, abs=0.05)


def test_a_dropout_is_flagged_at_its_block():
    """480 frames zeroed half way into block 6: the block reads low and is flagged as a gap there, nothing else.
    dac.clock.fit refuses this record (the gap spreads the tone round itself and it no longer counts as strong), so
    the check reads it against the clock as the session knows it (here the simulated DAC's own)."""
    sig = _sig()
    left, _ = _capture(sig, [fault("dropout", at=_fault_frame(), count=480)], ppm=200.0, drift=0.01)
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(200.0, 0.01))
    assert rep.word == "failed", rep.text
    assert [(fl["block"], fl["kind"]) for fl in rep.flagged] == [(FAULT_BLOCK, "gap")], rep.flagged
    # 10 ms of 170 ms gone: about 20 log10(1 - 10/170) = -0.53 dB
    assert rep.flagged[0]["levelDb"] == pytest.approx(20 * math.log10(1 - 480 / (BLOCK_S * RATE)), abs=0.1)
    assert rep.flagged[0]["sinceChangeS"] is None                 # not known: not made up


@pytest.mark.parametrize("frac", [0.0, 0.97])
def test_a_slip_at_a_blocks_edge_is_placed_where_it_is(frac):
    """Three frames played twice at the very start of block 6, and 3 % before its end: one slip, in block 6, at its
    time to within a hundredth of a block; and 480 frames zeroed from 3 % before the end of block 6 run into block 7:
    both are gaps."""
    sig = _sig(level=-20.0)
    at = int(round(RATE * (T0 + (FAULT_BLOCK + frac) * BLOCK_S)))
    left, _ = _capture(sig, [fault("repeat", at=at, count=3)], ppm=-50.0, drift=0.01)
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(-50.0, 0.01))
    assert [(fl["block"], fl["kind"]) for fl in rep.flagged] == [(FAULT_BLOCK, "slip")], rep.flagged
    assert rep.flagged[0]["frames"] == pytest.approx(-3.0, abs=0.05)
    assert rep.flagged[0]["slipAtS"] == pytest.approx((FAULT_BLOCK + frac) * BLOCK_S, abs=BLOCK_S / 100)
    if frac:
        left, _ = _capture(sig, [fault("dropout", at=at, count=480)], ppm=-50.0, drift=0.01)
        rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(-50.0, 0.01))
        assert [(fl["block"], fl["kind"]) for fl in rep.flagged] == [(FAULT_BLOCK, "gap"), (FAULT_BLOCK + 1, "gap")]


@pytest.mark.parametrize("level, resolved, found", [(-100.0, True, True), (-106.0, False, True),
                                                    (-108.0, False, True), (-110.0, False, False)])
def test_one_frame_in_mid_block_where_the_threshold_is_near_a_frame(level, resolved, found):
    """[design 7.3]: a lost frame stays six times over the scatter down to about -112 dB at 997 Hz. One frame played
    twice half way into block 6, on a 2 V DAC of 110 dB at 48 kHz, read against the true clock: the threshold is 5.4 us
    (-100 dB), 10.8 us (-106 dB), 13.6 us (-108 dB) and 17.2 us (-110 dB), under one frame (20.8 us); at -106 and
    -108 dB the slip splits into two half steps, each under it, which are found together. The record is never
    "confirmed": the slip is found at its block, one frame (to the scatter of the steps), over several noise seeds.
    The smallest slip the record could show takes the worst place for a slip, half way into either end block, where
    only half its step shows: it is under a frame at -100 dB alone, where the records without the slip are confirmed;
    at -106 and -108 dB the slip half way into block 6 is found though the record can't vouch for one anywhere, and
    at -110 dB a slip that size is found only some of the time; there the word, found or not, is never "confirmed"."""
    sig = _sig(level=level)
    noise_v = FULL_V * 10 ** (-110.0 / 20)
    for seed in range(3):
        left, _ = _capture(sig, [fault("repeat", at=_fault_frame(), count=1)], noise_v=noise_v, seed=seed)
        rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(0.0, 0.0))
        assert rep.threshold_s < rep.frame_s
        assert (rep.smallest_slip_s < rep.frame_s) is resolved, rep.smallest_slip_s
        assert rep.word == "failed" if found else rep.word in ("failed", "cannot tell"), (seed, rep.text)
        slips = [fl for fl in rep.flagged if fl["kind"] == "slip"]
        if rep.word == "failed":
            # under the record's resolution the block between the two sides can't always be told from them, and the
            # slip is placed at the edge of the next one, still within half a block of where it was
            assert [fl["block"] for fl in slips] == [FAULT_BLOCK] or not found, (seed, rep.flagged)
            assert len(slips) == 1, (seed, rep.flagged)
            assert abs(slips[0]["frames"] + 1.0) < 0.3, (seed, slips[0])
            assert abs(slips[0]["slipAtS"] - (FAULT_BLOCK + 0.5) * BLOCK_S) <= BLOCK_S / 2, (seed, slips[0])
        clean, _ = _capture(sig, noise_v=noise_v, seed=seed)
        ok = BK.block_check(clean, FS, sig.lines[0].freq, _truth(0.0, 0.0))
        assert ok.word == ("confirmed" if resolved else "cannot tell"), (seed, ok.text)


def test_a_fit_that_is_off_for_this_record_is_flagged():
    """[design 7.3]: blocks are judged against the fit as given (ratio and drift), not against a curve refitted on the
    blocks: a fit borrowed from elsewhere 0.05 ppm off (some 75 ns at the record's ends), or 0.02 ppm/s off in drift,
    leaves the blocks departing, and the record is not confirmed; with the right fit it is."""
    sig = _sig()
    f = sig.lines[0].freq
    left, _ = _capture(sig, ppm=10.0)
    for wrong in (_truth(10.05, 0.0), _truth(10.0, 0.02)):
        rep = BK.block_check(left, FS, f, wrong)
        assert rep.word == "cannot tell", rep.text
        dep = [fl for fl in rep.flagged if fl["kind"] == "departure"]
        assert dep and {0, rep.blocks - 1} <= {fl["block"] for fl in dep}, rep.flagged
        assert float(np.max(np.abs(rep.deviations_s))) > 10 * rep.threshold_s
        assert "no block departs" not in rep.text
    right = BK.block_check(left, FS, f, _truth(10.0, 0.0))
    assert right.word == "confirmed" and not right.flagged, right.text
    # confirmed means what it says: no block off the fit by more than the threshold
    assert float(np.max(np.abs(right.deviations_s - np.mean(right.deviations_s)))) <= right.threshold_s


def test_slow_level_drift_is_not_a_gap():
    """A clean full-level record whose level drifts by 0.03 dB over 3 s, or breathes by 0.008 dB at 0.5 Hz ([design
    7.3]: a reading repeats to 0.02 dB over half a minute): no gap, confirmed. 96 frames zeroed in block 6 (-0.1 dB)
    still are a gap there."""
    sig = _sig()
    f = sig.lines[0].freq
    left, _ = _capture(sig)
    k = np.arange(len(left)) / FS
    for gain_db in (0.03 * (k / k[-1] - 0.5), 0.008 * np.sin(2 * math.pi * 0.5 * k)):
        rep = BK.block_check(left * 10 ** (gain_db / 20), FS, f, _truth(0, 0))
        assert rep.word == "confirmed" and not rep.flagged, rep.text
    drop, _ = _capture(sig, [fault("dropout", at=_fault_frame(), count=96)])
    rep = BK.block_check(drop, FS, f, _truth(0, 0))
    assert [(fl["block"], fl["kind"]) for fl in rep.flagged] == [(FAULT_BLOCK, "gap")], rep.flagged
    # 24 frames zeroed (-0.03 dB, under the level floor, and 2 ns in timing, under the 5 ns floor): what the record
    # can't show is not made into a slip by the fit of the lines on other clocks beating it across the blocks
    short, _ = _capture(sig, [fault("dropout", at=_fault_frame(), count=24)])
    rep = BK.block_check(short, FS, f, _truth(0, 0))
    assert not [fl for fl in rep.flagged if fl["kind"] == "slip"], rep.flagged


@pytest.mark.parametrize("block", [0, int(REC_S / BLOCK_S) - 1])
def test_a_slip_in_the_first_or_last_block(block):
    """Three frames played twice half way into the first or the last block: the block is flagged there, and since the
    record holds only one side of it, it is a block that differs in level and timing, and no frame count (issue 7: it was
    called "a slip or a gap")."""
    sig = _sig()
    at = int(round(RATE * (T0 + (block + 0.5) * BLOCK_S)))
    left, _ = _capture(sig, [fault("repeat", at=at, count=3)])
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(0, 0), since_change_s=1.0)
    assert rep.word == "failed", rep.text
    assert [fl["block"] for fl in rep.flagged] == [block], rep.flagged
    fl = rep.flagged[0]
    assert fl["kind"] == "gap" and fl["frames"] is None
    # half way in: the block reads half the step (1.5 frames) off the rest, the first ahead, the last behind
    assert fl["stepS"] == pytest.approx((1.5 if block == 0 else -1.5) / RATE, rel=0.1), fl
    assert "a block that differs from its neighbours in level and timing" in fl["words"] and "a lasting shift in timing cannot be ruled out" in fl["words"]
    assert ("start" if block == 0 else "end") in fl["words"]
    assert fl["sinceChangeS"] == pytest.approx(1.0 + fl["tS"])


def test_a_gently_wandering_clock_is_not_taken_for_slips():
    """A clock wandering by 0.01 ppm at 0.3 Hz (some 5 ns in time), fitted from the record: what is left is smooth,
    and near the record's ends the fit's own curve could make a step of it; no seed reads it as a slip."""
    sig = _sig()
    for seed in range(4):
        left, right = _capture(sig, ppm=50.0, wander_ppm=0.01, wander_hz=0.3, seed=seed)
        cf = F.fit(left, right, FS, RATE, sig.lines)
        rep = BK.block_check(left, FS, sig.lines[0].freq, cf)
        assert rep.word != "failed", (seed, rep.text)


def test_a_weak_tone_cannot_tell_with_its_smallest_slip():
    """A -94 dBFS tone at 997 Hz from a DAC at 192 kHz whose noise is 105 dB under full scale: the smallest slip the
    record could show (over six times the predicted scatter, at the worst place for a slip) is more than a frame,
    5.21 us, though under one at 48 kHz. The fit refuses so weak a tone [design 8.5], so the clock comes from elsewhere
    (here the simulated DAC's own)."""
    rate = 192000
    sig = _sig(level=-94.0, rate=rate)
    noise_v = FULL_V * 10 ** (-105.0 / 20)
    left, _ = _capture(sig, noise_v=noise_v)
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(0.0, 0.0, rate))
    assert rep.word == "cannot tell", rep.text
    assert rep.frame_s == pytest.approx(1.0 / rate)
    assert rep.smallest_slip_s > rep.frame_s
    # the threshold is six times the scatter the tone and its noise predict, the noise read from the record
    n = math.sqrt(_density(FLOOR_DBV) ** 2 + (noise_v / math.sqrt(BAND_HZ)) ** 2)
    pred = BK.predicted_scatter_s(_tone_v(-94.0), n, BLOCK_S, sig.lines[0].freq)
    assert rep.threshold_s == pytest.approx(T.BLOCK_SCATTER_TIMES * pred, rel=0.15)
    # and SLIP_SEEN_MARGIN scatters more, so a slip that size is over the threshold whatever its own scatter does,
    # twice over for the worst place, half way into either end block, where only half its step shows
    assert rep.smallest_slip_s == pytest.approx(2 * (T.BLOCK_SCATTER_TIMES + BK.SLIP_SEEN_MARGIN) * rep.predicted_s,
                                                rel=0.02)
    assert "µs" in rep.text and "Cannot tell" in rep.text
    # the same record at 48 kHz's frame (20.8 us) would have shown a slip of one frame
    at48 = BK.block_check(left, FS, sig.lines[0].freq, _truth(0.0, 0.0, rate), rate=RATE)
    assert at48.word == "confirmed"


def test_the_noise_density_is_read_from_the_record():
    sig = _sig(level=-60.0)
    noise_v = FULL_V * 10 ** (-110.0 / 20)
    left, _ = _capture(sig, noise_v=noise_v)
    got = BK.noise_density(left, FS, sig.lines[0].freq, _truth(0, 0))
    want = math.sqrt(_density(FLOOR_DBV) ** 2 + (noise_v / math.sqrt(BAND_HZ)) ** 2)
    assert got == pytest.approx(want, rel=0.10)
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(0, 0))
    assert rep.density_v_rthz == pytest.approx(want, rel=0.10)
    # given, it is used as given
    rep2 = BK.block_check(left, FS, sig.lines[0].freq, _truth(0, 0), density_v_rthz=want)
    assert rep2.predicted_s == pytest.approx(BK.predicted_scatter_s(np.median(rep2.levels_v) / math.sqrt(2), want,
                                                                    rep2.block_s, sig.lines[0].freq)
                                             * math.sqrt(rep2.hum_inflation))
    assert 1.0 <= rep2.hum_inflation < 1.15          # 17 blocks: the 1 kHz line is 9 bins of the record away


def test_the_usb_line_beside_997_hz_is_taken_off():
    """A 1 kHz line on the analyzer's clock at -100 dBV, 3 Hz from a -60 dBFS 997 Hz tone (half a bin of a block):
    taken off as a line on another clock, the record is confirmed and its scatter is as predicted."""
    sig = _sig(level=-60.0)
    left, right = _capture(sig)
    k = np.arange(len(left)) / FS
    left = left + 1e-5 * math.sqrt(2) * np.cos(2 * math.pi * 1000.02 * k + 0.3)
    cf = F.fit(left, right, FS, RATE, sig.lines)
    rep = BK.block_check(left, FS, sig.lines[0].freq, cf)
    assert rep.word == "confirmed", rep.text
    assert rep.sigma_s < 2.0 * rep.predicted_s / math.sqrt(2)


def test_others_are_fitted_alongside():
    """The 41 + 7993 Hz pair timed on 7993 Hz with 41 Hz fitted in each block: nothing flagged."""
    sig = make(M.spec("pair", RATE, params={"f1": 41.0, "f2": 7993.0, "ratio": 4}))
    left, right = _capture(sig)
    hi = max(ln.freq for ln in sig.lines)
    lo = [ln.freq for ln in sig.lines if ln.freq != hi]
    rep = BK.block_check(left, FS, hi, _truth(0, 0), others=lo)
    assert rep.word == "confirmed", rep.text
    # unfitted, the 41 Hz moves the 7993 Hz blocks by 10 to 20 ns: past the 5 ns floor. How far depends on where the
    # block's length falls on the 41 Hz cycle (blocks are whole cycles of the tone: 0.17 s happens to hold the 41 Hz
    # to 2.3 ns, 0.16 s does not), so both are read at 0.16 s
    bare = BK.block_check(left, FS, hi, _truth(0, 0), block_s=0.16)
    assert bare.word != "confirmed" and bare.flagged and bare.sigma_s > 5e-9
    fitted = BK.block_check(left, FS, hi, _truth(0, 0), block_s=0.16, others=lo)
    assert fitted.word == "confirmed" and fitted.sigma_s < 1e-10, fitted.text


def test_single_clock_self_check():
    sig = _sig()
    left, _ = _capture(sig)
    rep = BK.block_check(left, FS, sig.lines[0].freq, F.unity(FS, RATE), single_clock=True)
    assert rep.word == "confirmed", rep.text
    assert rep.threshold_s == T.SINGLE_CLOCK_SPAN_S
    # a second clock 0.01 ppm off read as one: 30 ns over the record, past the 1 ns span: not confirmed
    left2, _ = _capture(sig, ppm=0.01)
    rep2 = BK.block_check(left2, FS, sig.lines[0].freq, F.unity(FS, RATE), single_clock=True)
    assert rep2.word != "confirmed" and rep2.flagged, rep2.text


def test_too_few_blocks_cannot_tell():
    # 0.6 s holds three blocks of 0.17 s: 997 Hz is read in four of 0.15 s instead, but 20 Hz would have three
    # cycles in each, under SHORT_BLOCK_MIN_CYCLES, and the record can't be checked block by block
    sig = _sig()
    left, _ = _capture(sig, rec_s=0.6)
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(0, 0))
    assert rep.blocks == BK.MIN_BLOCKS and rep.word == "confirmed", rep.text
    low = _sig(freq=20.0)
    left, _ = _capture(low, rec_s=0.6)
    rep = BK.block_check(left, FS, low.lines[0].freq, _truth(0, 0))
    assert rep.word == "cannot tell" and rep.smallest_slip_s == math.inf
    with pytest.raises(ValueError):
        BK.block_check(left[:100], FS, sig.lines[0].freq, _truth(0, 0))
    with pytest.raises(ValueError):
        BK.block_check(np.zeros((100, 2)), FS, 997.0, _truth(0, 0))


def test_block_report_json():
    sig = _sig()
    left, _ = _capture(sig, [fault("repeat", at=_fault_frame(), count=3)])
    rep = BK.block_check(left, FS, sig.lines[0].freq, _truth(0, 0), since_change_s=2.0)
    js = rep.to_json()
    json.dumps(js, allow_nan=False)
    for k in ("word", "text", "thresholdS", "predictedS", "sigmaS", "smallestSlipS", "frameS", "flagged",
              "deviationsS", "levelDb", "label", "blocks"):
        assert k in js
    assert js["word"] in M.WORDS and js["label"] == BK.CLOCK_LABEL
    assert len(js["deviationsS"]) == rep.blocks
    assert js["flagged"][0]["kind"] == "slip" and js["flagged"][0]["block"] == FAULT_BLOCK
    with pytest.raises(ValueError):
        BK.BlockReport(np.zeros(3), [], 1.0, 1.0, 1.0, 1.0, 1.0, "passed", "")


# --------------------------------------------------------------------- mains multiples, short records [design 5.1, 7.3]

def _hum(x, mains, f, rate_s=FS):
    """x with lines on the analyzer's clock at -100 dBV: the mains and its multiples to the fifth ([design 5.1]'s list)
    and the two multiples either side of the tone, one of which may lie on it."""
    k = np.arange(len(x)) / rate_s
    hz = {mains * m for m in range(1, 6)} | {mains * math.floor(f / mains), mains * math.ceil(f / mains)}
    out = np.array(x, dtype=float)
    for i, h in enumerate(sorted(h for h in hz if 0 < h < rate_s / 2)):
        out += 1e-5 * math.sqrt(2.0) * np.cos(2 * math.pi * h * k + 0.37 * i)
    return out


@pytest.mark.parametrize("reading_s", [0.25, 1.0])
def test_the_octave_series_at_50_and_60_hz_mains(reading_s):
    """Every tone of Table 3's octave series as a sweep plays it (20 Hz to 20 kHz, 997 Hz for 1 kHz; [AES17 5.4];
    [design errata E5]),
    read for the sweep's 0.25 s and for 1 s (records of whole periods, dac.run.reading_periods), from a DAC 5 ppm off
    the analyzer, with hum on the analyzer's clock at 50 Hz and at 60 Hz: the mains to its fifth multiple and the
    multiples either side of the tone. Every record is confirmed, save 20 Hz read for 0.25 s: 0.45 s, two blocks of
    0.17 s, and four shorter blocks would hold 2.25 cycles each, which is said. A mains multiple or USB frame rate that
    turns by under COINCIDENT_TURNS of a cycle against the tone over the record (250 Hz) is left in it, and the report
    says so; one within a bin that turns further (60 Hz beside 63 Hz over 0.333 s, 8 kHz beside 8000.4 Hz) beats with
    it and is fitted."""
    from dac import grid as G
    freqs = G.aes17_sweep("octave", 20000.0, RATE)
    assert len(freqs) == 12 and 997.0 in freqs and 16000.0 in freqs
    told = {}
    for f in freqs:
        sig = _sig(freq=f)
        ft = sig.lines[0].freq
        _, read_s = RUN.reading_periods(reading_s, sig)
        left, _ = _capture(sig, ppm=5.0, rec_s=read_s)
        for mains in (50.0, 60.0):
            rep = BK.block_check(_hum(left, mains, ft), FS, ft, _truth(5.0, 0.0))
            told[(f, mains)] = rep
            if f == 20.0 and reading_s < 0.5:
                assert rep.word == "cannot tell" and rep.blocks == 2, (f, mains, rep.text)
                assert "4 shorter blocks would hold 2.25 cycles of the 20 Hz line each" in rep.text, rep.text
                continue
            assert rep.blocks >= BK.MIN_BLOCKS and rep.word == "confirmed" and not rep.flagged, (f, mains, rep.text)
            if rep.coincident:
                assert "within the record's resolution of the tone" in rep.text, rep.text
    co = {key: r.coincident for key, r in told.items()}
    assert co[(250.0, 50.0)] == (250.0,) and co[(63.0, 60.0)] == () and co[(997.0, 50.0)] == ()
    # [design 5.1]'s list holds both mains frequencies whichever the session has, so 250 Hz is left in the tone on 60 Hz
    # too
    assert co[(250.0, 60.0)] == (250.0,)
    # the 8 kHz tone is played at 8000.4 Hz (cycles coprime with the loop), 2 ppm of it the DAC's offset: over a
    # record of 0.417 s or 1.25 s the USB frame rate turns by a sixth or a half of a cycle against it, so it is fitted
    for mains in (50.0, 60.0):
        assert co[(8000.0, mains)] == () and "USB frame rate at 8000 Hz lies within one bin" in told[(8000.0, mains)].text
    if reading_s < 0.5:
        assert "60 Hz (1 × 60 Hz) lies within one bin of the record of the tone and beats" in told[(63.0, 60.0)].text


@pytest.mark.parametrize("level, hum_dbv", [(-1.0, -100.0), (-1.0, -80.0), (-20.0, -120.0), (-20.0, -100.0)])
def test_a_mains_line_one_bin_from_the_tone_is_fitted_not_left_in_it(level, hum_dbv):
    """63 Hz read for 0.25 s is a record of 0.333 s, and 60 Hz mains lies one bin of it away, turning through a whole
    cycle against the tone over the record. Left in the tone, it would move the four blocks by up to 14 ns (-1 dBFS,
    hum at -100 dBV) and give 'cannot tell', with the false claim that it moves every block alike. Fitted beside the
    tone [design 7.3], the record is confirmed, and the report says why the prediction rose."""
    sig = _sig(freq=63.0, level=level)
    ft = sig.lines[0].freq
    _, read_s = RUN.reading_periods(0.25, sig)
    assert read_s == pytest.approx(1.0 / 3.0, abs=1e-3)
    left, _ = _capture(sig, ppm=5.0, rec_s=read_s)
    k = np.arange(len(left)) / FS
    x = left + 10 ** (hum_dbv / 20.0) * math.sqrt(2.0) * np.cos(2 * math.pi * 60.0 * k + 0.4)
    rep = BK.block_check(x, FS, ft, _truth(5.0, 0.0))
    assert rep.blocks == BK.MIN_BLOCKS and rep.coincident == (), rep.text
    assert rep.word == "confirmed" and not rep.flagged, rep.text
    assert "moves every block" not in rep.text and "beats with it" in rep.text, rep.text
    assert rep.hum_inflation > 2.0 and rep.dof < 3.0          # the line's cost, in the prediction and the gate
    assert not rep.gate().seen


def test_a_short_record_is_read_in_shorter_blocks():
    """Crosstalk at 1 kHz read for 0.25 s is a record of whole periods of 1000.05 Hz, 0.43 s: two blocks of 0.17 s
    would say "cannot tell" on every part, not for the mains but for the record's length. It is read in four blocks
    of 0.106 s instead (whole cycles of the tone), and confirmed; the 1 kHz USB line on the tone is said to be left in
    it [design 5.1]."""
    sig = _sig(freq=1000.0, level=-10.0)
    ft = sig.lines[0].freq
    left, _ = _capture(sig, rec_s=0.4267)
    rep = BK.block_check(_hum(left, 50.0, ft), FS, ft, _truth(0.0, 0.0))
    assert rep.blocks == BK.MIN_BLOCKS and 0.4267 / 4 - 1e-3 < rep.block_s <= 0.4267 / 4     # whole cycles of 1 kHz
    assert rep.word == "confirmed", rep.text
    assert "read in 4 blocks of 106 ms" in rep.text and "USB frame rate at 1000 Hz" in rep.text, rep.text
    assert rep.to_json()["coincidentHz"] == [1000.0]
    # each short block is a whole number of the tone's cycles: a 100 Hz square read for 0.25 s (its harmonics are
    # the signal's own and not fitted) is not taken for a clock scattering by microseconds
    sq = make(M.spec("square", RATE))
    d = SimulatedDac(ppm=5.0, noise_v=1e-6)
    d.play(rate=RATE, bits=sq.spec.bits, frames=sq.frames, lines=lines_of(sq), start_s=0.0)
    left, _ = capture(d, FS, T0, int(0.25 * FS))
    rep = BK.block_check(left, FS, sq.lines[0].freq, _truth(5.0, 0.0))
    assert rep.blocks == BK.MIN_BLOCKS and rep.block_s * sq.lines[0].freq == pytest.approx(round(rep.block_s * 100.0),
                                                                                            abs=1e-3)
    assert rep.word == "confirmed" and rep.sigma_s < 5e-9 and not rep.gate().seen, rep.text


# ------------------------------------------------------------------------------------------------ the gate [design 8.4]

def test_gate_passes_a_clean_clock():
    sig = _sig()
    left, right = _capture(sig, ppm=200.0, drift=0.01)
    cf = F.fit(left, right, FS, RATE, sig.lines)
    rep = BK.block_check(left, FS, sig.lines[0].freq, cf)
    g = rep.gate(figure_db=-110.0)
    assert g.ok and g.reason is None
    assert g.label == BK.CLOCK_LABEL and BK.CLOCK_LABEL in g.note
    assert g.leakage_dbc == pytest.approx(BK.leakage_dbc(sig.lines[0].freq, rep.sigma_s))
    json.dumps(g.to_json())


def test_gate_dashes_a_steered_clock_and_never_hides_it():
    """1 ppm of wander at up to 1 Hz: an excess over 100 ns. An in-band figure is a dash whose reason carries sigma
    and the leakage under the label of [design 8.4]; a reading about the clock is never gated."""
    sig = _sig()
    left, right = _capture(sig, wander_ppm=1.0, wander_hz=1.0)
    cf = F.fit(left, right, FS, RATE, sig.lines)
    rep = BK.block_check(left, FS, sig.lines[0].freq, cf)
    assert rep.word != "confirmed"            # departures no slip explains: cannot tell
    g = rep.gate(figure_db=-110.0)
    assert g.excess_s > T.GATE_EXCESS_MAX_S
    assert not g.ok
    for part in (BK.CLOCK_LABEL, "σ", "dBc", "steered"):
        assert part in g.reason, (part, g.reason)
    assert "e-" not in g.reason
    r = M.Reading(key="thdnAes17", label="THD+N", value=-110.0, unit="dB")
    d = g.apply(r)
    assert d.is_dash and d.reason == g.reason and d.words().startswith("—")
    assert g.apply(r) is not r and BK.gate(1e-12, 1e-12, 60, 997.0).apply(r) is r
    clock = rep.gate(figure_db=-110.0, about_clock=True)
    assert clock.ok and clock.reason is None and clock.excess_s == g.excess_s
    assert BK.CLOCK_LABEL in clock.note


def test_gate_leakage_within_the_margin_of_the_figure():
    # sigma 1 ns, nothing predicted: at 20 kHz the excess implies 20 log10(2 pi 20000 1e-9) = -78.0 dBc [design 8.4]
    lk = BK.leakage_dbc(20000.0, 1e-9)
    assert BK.gate(1e-9, 1e-12, 60, 20000.0, figure_db=-80.0).ok is False          # 2 dB under: within 10
    assert BK.gate(1e-9, 1e-12, 60, 20000.0, figure_db=-80.0, in_band=False).ok    # outside its band
    assert BK.gate(1e-9, 1e-12, 60, 20000.0, figure_db=lk + T.GATE_MARGIN_DB + 0.5).ok
    assert not BK.gate(1e-9, 1e-12, 60, 20000.0, figure_db=lk + T.GATE_MARGIN_DB - 0.5).ok
    assert BK.gate(1e-9, 1e-12, 60, 20000.0).ok                                     # no figure, under 100 ns
    assert not BK.gate(1e-9, 1e-12, 60, 20000.0, figure_db=-75.0).ok                # 3 dB over: within 10
    assert BK.gate(1e-9, 1e-12, 60, 20000.0, figure_db=-75.0, margin_db=1.0).ok     # the margin is a setting
    g = BK.gate(1e-9, 1e-12, 60, 20000.0, figure_db=-80.0)
    assert "−78 dBc" in g.reason and BK.CLOCK_LABEL in g.reason


def test_gate_threshold_with_60_blocks_and_8_4s_figure():
    """[design 8.4]: with 60 blocks nothing under about 0.6 of the predicted scatter is seen, 3.8 ns at -60 dB from a
    DAC of 110 dB (within FIGURE_TOL). The gate's threshold is the chi-square point a clean clock passes once in
    1 / GATE_FALSE_ALARM readings [design errata E16], and that rate is set from [design 8.4]'s figure: about 1 in 37
    (0.027 by simulated
    chi-squares). An excess of exactly 0.6 of the scatter stands at the threshold, so it is seen a little under half
    the time."""
    pred = B["between_blocks_ns"]["m60_dac110"] * 1e-9
    one = pred / math.sqrt(2.0)
    g = BK.gate(one, pred, 60, 997.0, figure_db=-60.0)
    assert g.seen_s == pytest.approx(3.8e-9, rel=FIGURE_TOL), g.seen_s
    assert BK.seen_share(60) == pytest.approx(T.GATE_MIN_SEEN, abs=1e-6)
    assert BK.GATE_FALSE_ALARM == pytest.approx(0.0273, rel=0.05), BK.GATE_FALSE_ALARM
    want = math.sqrt(59 / 60 * BK.chi2_quantile(59, 1 - BK.GATE_FALSE_ALARM) / 59 - 1)
    assert g.seen_s / one == pytest.approx(want, rel=1e-9)
    assert BK.seen_share(5) == pytest.approx(1.09, abs=0.02)
    # the rate follows the share: a figure of 0.8 would mean about 1 in 1000
    assert BK.false_alarm_for(0.80, 60) == pytest.approx(1e-3, rel=0.15)
    rng = np.random.default_rng(84)
    n, nb, share = 3000, 60, T.GATE_MIN_SEEN
    d = one * math.sqrt(1 + share ** 2) * rng.standard_normal((n, nb))
    d -= d.mean(axis=1, keepdims=True)
    caught = np.mean([BK.gate(sd, pred, nb, 997.0).seen for sd in np.sqrt(np.mean(d * d, axis=1))])
    assert 0.3 < caught < 0.55, caught
    assert g.ok and not g.seen and g.excess_s == 0.0
    # an excess just under what can be seen counts for nothing; just over, it is the leakage that decides (4.2 ns at
    # 997 Hz implies about -92 dBc, within 10 dB of a -95 dB figure)
    under = BK.gate(math.sqrt(one ** 2 + (0.9 * g.seen_s) ** 2), pred, 60, 997.0, figure_db=-95.0)
    assert under.ok and not under.seen and under.excess_leakage_dbc == -math.inf
    over = BK.gate(math.sqrt(one ** 2 + (1.1 * g.seen_s) ** 2), pred, 60, 997.0, figure_db=-95.0)
    assert over.seen and not over.ok
    # fewer blocks see less; fewer degrees of freedom (blocks tied by the lines' fit) less still
    assert BK.gate(one, pred, 15, 997.0).seen_s > g.seen_s
    assert BK.gate(one, pred, 5, 997.0, dof=2.5).seen_s > BK.gate(one, pred, 5, 997.0).seen_s
    # sigma not known (under two blocks): nothing to judge, never a dash
    nan = BK.gate(math.nan, pred, 1, 997.0, figure_db=-60.0)
    assert nan.ok and nan.reason is None and nan.note


def test_wilson_hilferty_against_simulated_chi_square_points():
    """The gate's chi-square points (numpy has none; the Wilson-Hilferty approximation, a textbook result) against
    points read from simulated chi-squares: within 4 % at 1 in 1000, 1 in 20 and the gate's own rate, and at 1 in 1000
    never under them by more than 1 % (there it errs high, which only slows the gate)."""
    rng = np.random.default_rng(7)
    assert BK.normal_quantile(0.999) == pytest.approx(3.090232, abs=1e-5)
    assert BK.normal_quantile(0.5) == pytest.approx(0.0, abs=1e-9)
    for dof in (1, 2, 3, 4, 9, 19, 59):
        draws = rng.chisquare(dof, 400_000)
        for p in (0.999, 0.95, 1 - BK.GATE_FALSE_ALARM):
            exact = float(np.quantile(draws, p))
            got = BK.chi2_quantile(dof, p)
            assert abs(got / exact - 1) < 0.04, (dof, p, got, exact)
            if p == 0.999:
                assert got > 0.99 * exact, (dof, got, exact)


def _clean_sigmas(rng, nb, trials, taken=1):
    """sigma (one-block scatter 1) of clean records of nb blocks: white block errors, the record's own phase taken off
    (taken 1), or with the fit's ratio and drift too (taken 3, a fit made from the same record)."""
    d = rng.standard_normal((trials, nb))
    u = np.linspace(-1.0, 1.0, nb)
    X = np.vander(u, taken, increasing=True)
    d = d - d @ (X @ np.linalg.pinv(X)).T
    return np.sqrt(np.mean(d * d, axis=1))


@pytest.mark.parametrize("nb", [5, 10, 20, 60])
def test_the_gate_fires_on_clean_records_at_its_stated_rate(nb):
    """[design errata E16]: 2000 clean records fire the gate about GATE_FALSE_ALARM of the time (within 35 %) and never
    more than three times it, at 5, 10, 20 and 60 blocks; at a rate of 1 in 20 within 30 % of it. A fit made from the
    same record takes off two more degrees of freedom: told so (blocks - 3 kept, blocks - 3 degrees of freedom, as
    the blocks alone give them), the gate fires at the same rates over 6000 records (within 25 %); read as a fit made
    elsewhere, the same records fire it far less often. A wander of twice what the gate sees is caught."""
    rng = np.random.default_rng(nb)
    one, pred = 1e-9, math.sqrt(2.0) * 1e-9
    for taken, trials, tol in ((1, 2000, 0.35), (3, 6000, 0.25)):
        sig = _clean_sigmas(rng, nb, trials, taken) * one
        kw = {} if taken == 1 else {"dof": nb - 3.0, "kept": nb - 3.0}
        fired = sum(BK.gate(sd, pred, nb, 997.0, figure_db=-200.0, **kw).seen for sd in sig)
        assert fired <= 3 * BK.GATE_FALSE_ALARM * trials, (taken, fired)
        assert abs(fired / trials / BK.GATE_FALSE_ALARM - 1) < tol, (taken, fired)
        loose = sum(BK.gate(sd, pred, nb, 997.0, false_alarm=0.05, **kw).seen for sd in sig)
        assert abs(loose / trials / 0.05 - 1) < (0.3 if taken == 1 else 0.2), (taken, loose)
        if taken == 3 and nb <= 10:
            bare = sum(BK.gate(sd, pred, nb, 997.0).seen for sd in sig)
            assert bare < 0.6 * fired, (bare, fired)
    # a planted wander, a slow sine over the record, whose RMS against the record's phase is twice what can be seen
    seen = BK.seen_share(nb) * one
    u = np.linspace(0.0, 1.0, nb)
    wander = np.sin(2 * math.pi * 0.7 * u + 0.4)
    wander -= wander.mean()
    wander *= 2 * seen / math.sqrt(np.mean(wander ** 2))
    d = rng.standard_normal((500, nb)) * one + wander
    d -= d.mean(axis=1, keepdims=True)
    caught = np.mean([BK.gate(sd, pred, nb, 997.0).seen for sd in np.sqrt(np.mean(d * d, axis=1))])
    assert caught >= 0.95, caught


@pytest.mark.parametrize("freq", [997.0, 3001.0])
def test_the_gate_fires_at_its_rate_on_records_read_by_the_block_check(freq):
    """[design errata E16] through block_check itself, not through Gaussian sigmas: 400 records of a tone in white noise
    over 0.9 s (five blocks; at 16 kHz to keep it quick) read against the true clock, each gated with the record's own
    degrees of freedom and predicted scatter. At 997 Hz the 1 kHz USB line is fitted beside the tone (inflation about
    1.33, under four degrees of freedom); at 3001 Hz nothing lies near it. At rates of 1 in 5 and 1 in 10 the gate fires
    within 35 % of the rate (400 records: over two standard errors at 1 in 10). Without the lines' cost in the
    prediction the same records fire about twice as often at 997 Hz."""
    fs = 16000                      # a lower rate than the analyzer's keeps the test quick; the blocks are as long
    k = np.arange(int(0.9 * fs))
    fit = M.ClockFit.of(fs, fs, ppm=0.0, drift_ppm_per_s=0.0, source="truth")
    rng = np.random.default_rng(int(freq))
    reps = []
    for _ in range(400):
        x = np.cos(2 * math.pi * freq * k / fs + rng.uniform(0, 2 * math.pi)) + 1e-3 * rng.standard_normal(len(k))
        reps.append(BK.block_check(x, fs, freq, fit))
    assert all(r.blocks == 5 for r in reps)
    if freq == 997.0:
        assert reps[0].hum_inflation > 1.2 and reps[0].dof < 4.0, (reps[0].hum_inflation, reps[0].dof)
    else:
        assert reps[0].hum_inflation == pytest.approx(1.0, abs=0.01)
    for alpha in (0.2, 0.1):
        fired = np.mean([BK.gate(r.sigma_s, r.predicted_s, r.blocks, freq, dof=r.dof, false_alarm=alpha).seen
                         for r in reps])
        assert abs(fired / alpha - 1) < 0.35, (alpha, fired)
        if freq == 997.0 and alpha == 0.2:
            bare = np.mean([BK.gate(r.sigma_s, r.predicted_s / math.sqrt(r.hum_inflation), r.blocks, freq,
                                    false_alarm=alpha).seen for r in reps])
            assert bare > 1.6 * fired, (bare, fired)


def test_the_lines_beside_the_tone_raise_the_predicted_scatter():
    """On a 0.9 s record (five blocks) the 1 kHz USB line, fitted beside 997 Hz, takes part of each block's tone with
    it: the blocks scatter about 1.33 times more in variance than [design 7.3]'s n / (S sqrt(2T)). The prediction takes
    that in, so over 60 records of a tone in white noise read against the true clock, sigma squared averages (blocks -
    1) / blocks of the one-block scatter squared (1.07 of it without the lines' cost)."""
    fs = 48000
    k = np.arange(int(0.9 * fs))
    fit = M.ClockFit.of(fs, fs, ppm=0.0, drift_ppm_per_s=0.0, source="truth")
    rng = np.random.default_rng(3)
    got = []
    for _ in range(60):
        x = np.cos(2 * math.pi * 997.0 * k / fs + 0.3) + 1e-3 * rng.standard_normal(len(k))
        rep = BK.block_check(x, fs, 997.0, fit)
        got.append(rep.sigma_s ** 2 / (rep.predicted_s ** 2 / 2))
    assert rep.blocks == 5 and rep.hum_inflation == pytest.approx(1.33, abs=0.03), rep.hum_inflation
    assert 3.0 < rep.dof < 4.0
    assert abs(np.mean(got) - 0.8) < 0.15, np.mean(got)
    assert np.mean(got) * rep.hum_inflation > 0.95          # what a prediction without the lines' cost would read
    # with no line near the tone, nothing is added
    x = np.cos(2 * math.pi * 3001.0 * k / fs) + 1e-3 * rng.standard_normal(len(k))
    far = BK.block_check(x, fs, 3001.0, fit)
    assert far.hum_inflation == pytest.approx(1.0, abs=0.01) and far.dof == pytest.approx(far.blocks - 1, abs=0.05)
    assert far.to_json()["humInflation"] == pytest.approx(far.hum_inflation)


def test_a_clean_dac_through_the_runner_is_not_gated(state_root):
    """A jitter-free DAC, a 997 Hz tone at full level read for 0.25 s at 192 kHz capture (five blocks), the analyzer's
    noise seed 5: sigma 0.00586 ns against a bare prediction of 0.00345 ns would fire the gate. Fitting the 1 kHz line
    beside the tone makes 1.33 of that in variance, and the rest is how sigma squared scatters over five blocks
    [design errata E16]: neither is an excess, and the gate stays shut."""
    fake, qa = _analyzer(192000)
    dac = SimulatedDac(name="Test DAC", full_scale_v=2.0, ppm=5.0, noise_v=1e-6, filter="sharp", seed=3)
    dev = Device(id=DEV, name="Test DAC", transport="usb", channels=2, rates=(48000,), formats=("int24",),
                 volume=False, mute=False)
    sink = SimulatedSink([(dev, dac)], state_root / "f6", guard=False, now=lambda: float(fake.source_time_s))
    sink.on_open = lambda d_, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest(DEV, 48000, 24))
    try:
        part = RUN.Runner(qa, stream, mains_hz=50.0).part(
            RUN.Plan("lvl:0", M.spec("sine", 48000, freq=997.0, level=0.0), seconds=0.25, ranges="one"))
    finally:
        stream.close()
    x = np.asarray(part.capture.left, dtype=float)
    fit = part.grid.fit
    k0, k1 = (int(v) for v in part.capture.meta.get("signalSpan") or (0, len(x)))
    s0 = k0 / float(fit.fs_capture)
    a0, a1, a2 = fit.a
    fit = M.ClockFit(fit.fs_capture, fit.rate, (a0 + a1 * s0 + a2 * s0 * s0, a1 + 2 * a2 * s0, a2), fit.sigma_s,
                     fit.source)
    rep = BK.block_check(x[k0:k1], 192000, 997.0, fit)
    assert rep.blocks == 5 and rep.word == "confirmed", rep.text
    assert rep.hum_inflation == pytest.approx(1.33, abs=0.05)
    g = rep.gate(figure_db=-149.0)
    assert g.ok and not g.seen, g.note


# ----------------------------------------------------------------------------------------- the pilots [design 8.5, 7.3]

def test_pilot_slip_finds_three_frames():
    f, rate = T.PILOT_HZ, RATE
    predicted = 2 * math.pi * f * 12.345                     # the pilot's advance over 12.345 s on the fit's clock
    ph1 = 0.7
    lost = 2 * math.pi * f * 3 / rate                        # three frames lost: the second pilot arrives ahead
    got = BK.pilot_slip(ph1, ph1 + predicted + lost, predicted, f, rate)
    assert got["slip"] and got["word"] == "failed"
    assert got["wholeFrames"] == 3 and got["whole"]
    assert got["departureS"] == pytest.approx(3 / rate, rel=1e-9)
    assert "+3 frames" in got["text"]
    rep = BK.pilot_slip(ph1, ph1 + predicted - lost, predicted, f, rate)
    assert rep["wholeFrames"] == -3
    clean = BK.pilot_slip(ph1, ph1 + predicted + 1e-6, predicted, f, rate, scatter_s=0.1e-9)
    assert clean["word"] == "confirmed" and not clean["slip"]
    weak = BK.pilot_slip(ph1, ph1 + predicted, predicted, f, rate, scatter_s=10e-6)
    assert weak["word"] == "cannot tell" and weak["smallestSlipS"] > weak["frameS"]


@pytest.mark.parametrize("share", [0.4, 0.05, 2.5])
def test_pilot_departure_that_is_not_whole_frames_is_not_a_slip(share):
    """[design 7.3]: a slip between the pilots shows as a whole number of frames. A departure over the threshold that is
    not one (0.4, 0.05 or 2.5 frames) is the clock moving between the pilots beyond what the interpolation allows
    [design 8.5]: "cannot tell", never "failed", with or without the pilots' scatter given."""
    f, rate = T.PILOT_HZ, RATE
    predicted = 2 * math.pi * f * 12.345
    ph1 = 0.7
    dep = 2 * math.pi * f * share / rate
    for kw in ({}, {"scatter_s": 0.1e-9}):
        got = BK.pilot_slip(ph1, ph1 + predicted + dep, predicted, f, rate, **kw)
        assert got["departs"] and not got["whole"], got
        assert got["word"] == "cannot tell" and not got["slip"], got["text"]
        assert "not a whole number" in got["text"] and "e-" not in got["text"]
    # a whole number of frames where the pilots' scatter can't tell whole numbers apart (a threshold of half a frame
    # or more): cannot tell, not failed
    coarse = BK.pilot_slip(ph1, ph1 + predicted + 2 * math.pi * f * 3 / rate, predicted, f, rate,
                           scatter_s=0.3 / rate / T.BLOCK_SCATTER_TIMES * 2)
    assert coarse["departs"] and coarse["word"] == "cannot tell" and not coarse["slip"], coarse
