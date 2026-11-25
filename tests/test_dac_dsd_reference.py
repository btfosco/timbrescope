"""The reference 1-bit modulators, their acceptance and pattern tools, and the two published referees
[design 5.5, T28; design Appendix B, "DSD levels" and "The linear model's ceiling"].

Where the expected figures come from:
- the seventh-order referee's 328-bit cycle, established by about 16,000 samples of silence, and its breaking by
  0.0013 step of dither: [Lipshitz & Vanderkooy 2001, p.4, p.5]; the cycle's 8604.9 Hz: [design Appendix B];
- its largest quantiser inputs (0.49, 0.71, 0.98) and its noise transfer of about 1.40 at half the rate: the design's
  companion rationale, R8, which reproduced the paper's loop; they are not printed in the paper;
- the fifth-order loop: bounded at 0.7, growing at 0.9, running away at 1.1 [Reiss 2008, Fig. 18, p.61]; its
  coefficients and update order [Reiss 2008, eq. 28, 29, p.55];
- the linear ceiling (165.8 and 161.1 dB) [design Appendix B]; the often-printed 167 dB [Reiss 2008, eq. 27];
- the mean of ln|NTF| [Gerzon & Craven 1989, Theorem 1, p.6];
- the 96-bit cycle held for 1016 samples, about 2778 times a second [Perez Gonzalez & Reiss 2007, §3.2, pp.5-6];
- SplitMix64's outputs from state 0: the generator of Steele, Lea and Flood (OOPSLA 2014);
- every other figure (seeds, pinned states, gaps, hand-worked samples) is computed here or pinned from this
  program's own loops; the repetition finder and the empty-gap verdict are the program's own [design 5.5, check 1].
"""
import math

import numpy as np
import pytest

from dac.dsd import ntf as N
from dac.dsd import patterns as P
from dac.dsd.reference import (TRACE_BLOCK, ChainLoop, Dither, ErrorFeedbackLoop, ModResult, chain_linear_step, run,
                               splitmix64_uniform)
from dac.dsd.referees import FIFTH_ORDER_FF, SEVENTH_ORDER, SEVENTH_ORDER_0DB_SACD_AMP

from dac.checkvalues import B

DSD64 = 2822400


@pytest.fixture(scope="module")
def silence7():
    return run(np.zeros(16000), SEVENTH_ORDER, keep_q=True)


# --- the dither generator ------------------------------------------------------------------------------------------

def test_splitmix64_matches_the_published_generator():
    # SplitMix64 from state 0 gives 0xE220A8397B1DCDAF, 0x6E789E6AA1B965F4, 0x06C45D188009454F: the outputs of the
    # generator's reference code (Steele, Lea and Flood, OOPSLA 2014); u is its top 53 bits
    s = 0
    for want in (0xE220A8397B1DCDAF, 0x6E789E6AA1B965F4, 0x06C45D188009454F):
        s, u = splitmix64_uniform(s)
        assert u == (want >> 11) * 2.0 ** -53


def test_splitmix64_seed1_pinned():
    # pinned from this program's own generator, so that a change to it shows
    pinned = [(0x9E3779B97F4A7C16, 0.5665615751722809), (0x3C6EF372FE94F82B, 0.7457817572627011),
              (0xDAA66D2C7DDF7440, 0.9710027535867962), (0x78DDE6E5FD29F055, 0.4443592170557721)]
    s = 1
    for state, u_want in pinned:
        s, u = splitmix64_uniform(s)
        assert s == state and u == u_want
        assert 0.0 <= u < 1.0


def test_dither_rejects_bad_values():
    with pytest.raises(ValueError):
        Dither(pp=-0.1)
    with pytest.raises(ValueError):
        Dither(pp=float("nan"))
    with pytest.raises(ValueError):
        Dither(pp=0.1, seed=1.5)


# --- the seventh-order referee [Lipshitz & Vanderkooy 2001, p.4] ---------------------------------------------------
# The paper: with no dither and from the zero state, a cycle of 328 samples (8.605 kHz) firmly there after about
# 16,000 samples, banished by 0.0013 step peak-to-peak of rectangular dither [Lipshitz & Vanderkooy 2001, pp.4-5].

def test_seventh_order_silence_no_repetition_then_328_bit_cycle(silence7):
    bits = silence7.bits
    assert bits.dtype == np.uint8 and bits.size == 16000
    assert P.repetition(bits[:8000], 700) is None
    assert P.repetition(bits[:12000], 700) is None
    rep = P.repetition(bits[:16000], 700)
    assert rep is not None and rep["period"] == 328
    # the cycle is exact and holds to the end of the run
    assert rep["start"] + rep["length"] + rep["period"] == 16000
    tail = bits[-3 * 328:]
    assert np.array_equal(tail, bits[-3 * 328 - 328:-328])
    assert not np.array_equal(bits[-164:], bits[-328:-164])        # not a shorter cycle
    assert abs(DSD64 / rep["period"] - B["dsd"]["cycle328_hz"]) < 0.05       # [design Appendix B, "DSD levels"]
    # a limit cycle revisits the same quantiser inputs and leaves an empty gap round zero; before it, none
    pre = P.empty_gap(silence7.q[:12000])
    cyc = P.empty_gap(silence7.q[rep["start"]:])
    assert not pre["empty"] and cyc["empty"]
    # the margins below are the program's own; the figures beside them were read from this run
    assert cyc["expected"] > 4.0 * pre["expected"]                     # 22.6 against 3.3
    assert cyc["gap"] > 50.0 * pre["gap"]                              # 0.0058 against 9.3e-5
    # the zero state's first quantiser input (exactly 0) is not read as "no gap" for the whole run
    assert silence7.q[0] == 0.0
    assert P.histogram_gap(silence7.q) == pytest.approx(pre["gap"])


def test_seventh_order_dither_breaks_the_cycle(silence7):
    r = run(np.zeros(16000), SEVENTH_ORDER, Dither(pp=0.0013), keep_q=True)
    assert P.repetition(r.bits, 700) is None
    assert not np.array_equal(r.bits, silence7.bits)
    assert not P.empty_gap(r.q)["empty"]


def test_dither_smaller_than_the_gap_can_lock_into_another_cycle():
    # With 0.0013 of dither and seed 3 the referee falls into a 232-bit cycle from sample 11,272: the dither's peak
    # (0.00065) is smaller than the gap round zero it leaves (0.0019): a dither peak larger than the gap breaks a
    # cycle [Vanderkooy & Lipshitz I §9, p.10; Vanderkooy & Lipshitz III p.6], so a smaller one may let one survive.
    # The 232-bit cycle, its start and the gaps were found by this program's run, not taken from a paper.
    r = run(np.zeros(24000), SEVENTH_ORDER, Dither(pp=0.0013, seed=3), keep_q=True)
    assert P.repetition(r.bits[:11000], 700) is None
    rep = P.repetition(r.bits, 700)
    assert rep is not None and rep["period"] == 232 and rep["start"] == 11272
    assert rep["start"] + rep["length"] + rep["period"] == 24000
    # the bits lock before the quantiser's inputs settle: the first copy still carries values near zero
    assert not P.empty_gap(r.q[rep["start"]:])["empty"]
    pre = P.empty_gap(r.q[:rep["start"]])
    g = P.empty_gap(r.q[rep["start"] + rep["period"]:])
    assert not pre["empty"] and g["empty"]
    assert g["expected"] > 10.0 * pre["expected"]          # 18.5 against 0.56
    assert g["gap"] > 0.0013 / 2                            # wider than the dither's peak


def test_seventh_order_sine_at_0db_sacd_keeps_quantiser_input_under_one_step():
    n = 120000
    x = SEVENTH_ORDER_0DB_SACD_AMP * np.sin(2 * np.pi * 22050.0 / DSD64 * np.arange(n))
    plain = run(x, SEVENTH_ORDER)
    # 0.49, 0.71 and 0.98 are the design's companion rationale's own reproduction of the paper's loop (R8), not
    # figures the paper prints
    assert abs(plain.q_max - 0.49) < 0.005          # R8: 0.49 undithered
    assert plain.overloads == 0
    # R8 saw 0.71 with its own dither sequence; the margin to one step depends on the sequence, so several seeds
    for seed in range(1, 6):
        rs = run(x, SEVENTH_ORDER, Dither(0.17, seed))
        assert 0.6 < rs.q_max < SEVENTH_ORDER.step, seed     # 0.66 to 0.79 for seeds 1 to 5
        assert rs.overloads == 0, seed
    # (with 0.25, which R8 found at 0.98, seeds 1 and 2 read 0.98 and 0.92 and seed 3 runs away: informative only)
    r = run(x, SEVENTH_ORDER, Dither(0.17))
    assert r.q_max > plain.q_max                     # the dither is inside the loop and adds to it
    # the stream carries the tone: the decimated bits correlate with the input at full strength
    y = r.bits.astype(np.float64) - 0.5
    gain = float(np.dot(y, x) / np.dot(x, x))
    assert abs(gain - 1.0) < 0.02


def test_seventh_order_overload_is_counted():
    # a DC of 0.9 of full modulation (step 1, so full modulation is 0.5 [Lipshitz & Vanderkooy 2001, p.3]): far
    # beyond its limit
    r = run(np.full(3000, 0.45), SEVENTH_ORDER)
    assert r.overloads > 0 and r.q_max > SEVENTH_ORDER.step
    assert r.max_state > 1e3
    assert r.clips == []


def test_error_feedback_order_by_hand_and_against_an_independent_filter():
    rng = np.random.default_rng(5)
    x = 0.1 * rng.standard_normal(2000)
    r = run(x, SEVENTH_ORDER, keep_q=True)
    w = r.q
    y = np.where(r.bits == 1, 0.5, -0.5)
    e = y - w
    # first two samples by hand: nothing fed back yet, then gain * e0 through sections of unit b0
    assert w[0] == x[0]
    assert w[1] == x[1] - SEVENTH_ORDER.gain * e[0]
    # w = x - H e [Lipshitz & Vanderkooy 2001, Fig. 1, p.2], with H computed here independently, in direct form
    # from the expanded polynomials
    num = np.array([1.0])
    den = np.array([1.0])
    for b0, b1, b2, a1, a2 in SEVENTH_ORDER.sos:
        num = np.convolve(num, [b0, b1, b2])
        den = np.convolve(den, [1.0, a1, a2])
    num = SEVENTH_ORDER.gain * np.concatenate(([0.0], num))          # the one-sample delay
    he = np.zeros_like(e)
    for i in range(e.size):
        acc = 0.0
        for k in range(min(i + 1, num.size)):
            acc += num[k] * e[i - k]
        for k in range(1, min(i + 1, den.size)):
            acc -= den[k] * he[i - k]
        he[i] = acc
    assert np.max(np.abs(w - (x - he))) < 1e-9


def test_dither_is_added_at_the_quantiser_and_kept_in_the_error():
    x = np.array([0.01, -0.02, 0.03])
    dith = Dither(pp=0.17, seed=9)
    r = run(x, SEVENTH_ORDER, dith, keep_q=True)
    s, d = dith.seed, []
    for _ in range(3):
        s, u = splitmix64_uniform(s)
        d.append(dith.pp * SEVENTH_ORDER.step * (u - 0.5))
    assert r.q[0] == x[0] - 0.0 + d[0]
    y0 = 0.5 if r.q[0] >= 0.0 else -0.5
    e0 = y0 - r.q[0] + d[0]                       # e = y - w + d: the dither inside the error [design 5.5]
    assert r.q[1] == x[1] - SEVENTH_ORDER.gain * e0 + d[1]


# --- the fifth-order feed-forward referee [Reiss 2008, eq. 28, 29, p.55] -------------------------------------------
# Its DC behaviour as published: bounded at 0.7, oscillating and growing at 0.9, running away at 1.1
# [Reiss 2008, Fig. 18, p.61]. The bounds asserted (state sizes, switch counts, sample numbers) are the program's own,
# read from its runs.

def _switches_after(bits, start):
    return int(np.count_nonzero(np.diff(bits[start:].astype(np.int8))))


def test_fifth_order_bounded_at_0_7():
    n = 200000
    r = run(np.full(n, 0.7), FIFTH_ORDER_FF)
    assert r.max_state < 1e4
    t = r.state_trace_max
    assert t.size == math.ceil(n / TRACE_BLOCK)
    assert np.max(t[t.size // 2:]) < 1.5 * np.max(t[:t.size // 2])       # no growth over the run
    assert abs(2.0 * r.bits.mean() - 1.0 - 0.7) < 2e-3                    # the stream's mean is the DC asked for
    assert r.overloads == 0


def test_fifth_order_oscillates_and_grows_at_0_9():
    # "Oscillating" here is a handful of switches in the first few thousand samples (the last near 6,700), after
    # which the output sticks at plus while the states grow. These DC tests hold in either update order of the chain
    # (see reference.py); the order is held by the hand-worked test and the corner near 80 kHz.
    r = run(np.full(200000, 0.9), FIFTH_ORDER_FF)
    t = r.state_trace_max
    assert r.max_state > 1e12
    assert t[-1] > 1e6 * t[0]
    assert np.all(np.diff(t[t.size // 2:]) > 0)
    assert _switches_after(r.bits, 2000) >= 1          # still swinging both ways while it grows
    assert r.overloads > 1000


def test_fifth_order_runs_away_at_1_1():
    r = run(np.full(200000, 1.1), FIFTH_ORDER_FF)
    t = r.state_trace_max
    assert r.max_state > 1e12
    assert np.all(np.diff(t) > 0)
    assert _switches_after(r.bits, 100) == 0           # stuck at plus: it never comes back
    assert np.all(r.bits[100:] == 1)


def test_chain_update_order_by_hand():
    # Integrators all update from the previous sample's values (in place from the last state down to the first), the
    # order of [Reiss 2008, eq. 28, p.55]; the three samples below are worked by hand
    c = FIFTH_ORDER_FF.c
    r = run(np.full(3, 0.5), FIFTH_ORDER_FF, keep_q=True)
    # sample 0: all zero, q = 0 -> +1; s1 = 0.5 - 1 = -0.5
    # sample 1: q = c1 * -0.5 -> -1; s2 = -0.5 (old s1), s1 = -0.5 + 0.5 + 1 = 1.0
    # sample 2: q = c1 * 1.0 + c2 * -0.5 -> +1; s3 = -0.5, s2 = -0.5 + 1.0 = 0.5, s1 = 0.5
    q1 = c[0] * -0.5 + c[1] * 0.0 + c[2] * 0.0 + c[3] * 0.0 + c[4] * 0.0
    q2 = c[0] * 1.0 + c[1] * -0.5 + c[2] * 0.0 + c[3] * 0.0 + c[4] * 0.0
    assert list(r.q) == [0.0, q1, q2]
    assert list(r.bits) == [1, 0, 1]
    assert r.max_state == 1.0
    assert r.clips == [0] * 5


def test_chain_clippers_count_and_bound():
    loop = ChainLoop(c=FIFTH_ORDER_FF.c, clip=(1e3, 1e3, 1e3, 50.0, 20.0))
    r = run(np.full(50000, 0.9), loop)
    assert r.max_state <= 1e3
    assert len(r.clips) == 5 and r.clips[4] > 0 and r.clips[3] > 0
    plain = run(np.full(50000, 0.9), FIFTH_ORDER_FF)
    assert plain.clips == [0] * 5


def test_chain_resonator_puts_ntf_zeros_where_defined():
    g = 0.001
    loop = ChainLoop(c=(0.5, 0.2, 0.05, 0.01, 0.001), g=(0.0, g, 0.0, 0.0, 0.0))
    z, _, k = N.ntf_zpk(loop)
    # a resonator of feedback g puts the zero pair at cos(theta) = 1 - g / 2: derived here from the chain's update
    f0 = DSD64 * math.acos(1 - g / 2) / (2 * math.pi)
    hz = np.sort(np.abs(np.angle(z))) * DSD64 / (2 * math.pi)
    assert abs(hz[-1] - f0) < 0.01 and np.allclose(np.abs(z), 1.0, atol=1e-9) and k == 1.0
    assert abs(N.ntf_of(loop, [f0], DSD64)[0]) < 1e-6


def test_run_matches_the_step_function_on_a_chain_with_resonators():
    # run() writes the chain's update inline; chain_linear_step (which the NTF's matrices are built from) is the same
    # update as a function. Replaying run()'s own outputs through it must give the very same quantiser inputs, the
    # resonator terms included: a fault in either (say g[k] taken from s[k-1] in place of s[k+1]) differs by ~1.
    loop = ChainLoop(c=FIFTH_ORDER_FF.c, g=(0.0, 0.002, 0.0, 0.0005, 0.0))
    n = 3000
    x = 0.3 * np.sin(2 * np.pi * 997.0 / DSD64 * np.arange(n))
    r = run(x, loop, keep_q=True)
    y = np.where(r.bits == 1, 1.0, -1.0)
    s = np.zeros(loop.order)
    q = np.empty(n)
    for i in range(n):
        v = loop.c[0] * s[0]
        for k in range(1, loop.order):
            v = v + loop.c[k] * s[k]
        q[i] = v
        s = chain_linear_step(loop, s, float(x[i]), float(y[i]))
    assert np.array_equal(q, r.q)
    assert 0.3 < np.max(np.abs(r.q)) < 2.0             # the loop ran in its working range, not stuck or runaway
    assert N._chain_linear_step is chain_linear_step    # one definition, not a copy
    with pytest.raises(ValueError):
        chain_linear_step(loop, np.zeros(4), 0.0, 0.0)


def test_loops_reject_bad_arguments():
    with pytest.raises(ValueError):
        ChainLoop(c=(1.0, 0.5), g=(0.0, 0.1))
    with pytest.raises(ValueError):
        ChainLoop(c=(1.0, 0.5), clip=(1.0,))
    with pytest.raises(ValueError):
        ErrorFeedbackLoop(sos=((1.0, 0.0, 0.0),), gain=1.0)
    with pytest.raises(ValueError):
        run(np.zeros((2, 10)), SEVENTH_ORDER)
    with pytest.raises(ValueError):
        run(np.array([0.0, np.nan]), SEVENTH_ORDER)
    with pytest.raises(ValueError):
        run(np.zeros(10), object())


# --- determinism ---------------------------------------------------------------------------------------------------

def test_same_input_and_seed_give_the_same_bits():
    x = 0.2 * np.sin(2 * np.pi * 997.0 / DSD64 * np.arange(20000))
    for loop in (SEVENTH_ORDER, FIFTH_ORDER_FF):
        a = run(x, loop, Dither(0.1, seed=7))
        b = run(x, loop, Dither(0.1, seed=7))
        c = run(x, loop, Dither(0.1, seed=8))
        assert isinstance(a, ModResult)
        assert np.array_equal(a.bits, b.bits) and a.q_max == b.q_max and a.max_state == b.max_state
        assert not np.array_equal(a.bits, c.bits)


# --- noise transfer functions --------------------------------------------------------------------------------------

def test_accept_seventh_order_and_refuse_planted_faults():
    z, p, k = N.ntf_zpk(SEVENTH_ORDER)
    assert len(z) == 7 and len(p) == 7 and k == 1.0
    ok, why = N.accept(z, p)
    assert ok and why == []
    assert N.accept_loop(SEVENTH_ORDER) == (True, [])
    assert N.accept_loop(FIFTH_ORDER_FF)[0]
    # a zero moved outside the unit circle
    bad = z.copy()
    bad[np.argmin(np.abs(bad - 1.0))] = 1.05
    ok, why = N.accept(bad, p)
    assert not ok and any("zero" in w for w in why)
    # a leading coefficient that is not 1
    ok, why = N.accept(z, p, gain=1.1)
    assert not ok and any("leading coefficient" in w for w in why)
    # a pole on the unit circle
    badp = p.copy()
    badp[0] = 1.0
    ok, why = N.accept(z, badp)
    assert not ok and any("pole" in w for w in why)


def test_ntf_and_stf_of_the_referees():
    f = np.array([0.0, 20000.0, DSD64 / 2])
    h7 = N.ntf_of(SEVENTH_ORDER, f, DSD64)
    assert abs(h7[0]) < 1e-9                              # zero at DC
    # about 1.40 at half the rate: R8 of the design's companion rationale
    assert abs(abs(h7[2]) - 1.40) < 0.01
    assert 20 * math.log10(abs(h7[1])) < -85.0
    assert np.all(N.stf_of(SEVENTH_ORDER, f, DSD64) == 1.0)
    h5 = N.ntf_of(FIFTH_ORDER_FF, np.array([1000.0, 80000.0]), DSD64)
    assert 20 * math.log10(abs(h5[0])) < -180.0           # five zeros at DC
    assert abs(20 * math.log10(abs(h5[1]))) < 3.0         # the corner near 80 kHz [Reiss 2008, p.55]
    # -0.5 dB in this update order (-7.5 dB in the other): computed by this program, not printed in the paper
    assert abs(20 * math.log10(abs(h5[1])) + 0.50) < 0.05
    s5 = N.stf_of(FIFTH_ORDER_FF, np.array([20.0, 80000.0]), DSD64)
    assert abs(abs(s5[0]) - 1.0) < 1e-6                   # flat in band
    # and peaking near its corner [Reefman & Janssen 2004, report version, p.9, Fig. 8]
    assert 20 * math.log10(abs(s5[1])) > 3.0


def test_dc_zero_rule():
    # [design 5.5]: at least one zero of the NTF exactly at DC. Root-finding cannot judge it; the NTF at 0 Hz can.
    z, _, _ = N.ntf_zpk(SEVENTH_ORDER)
    assert np.min(np.abs(z - 1.0)) > 1e-6                 # the root found is not on DC ...
    assert N.has_dc_zero(SEVENTH_ORDER)                   # ... but the loop's zero is
    assert N.has_dc_zero(FIFTH_ORDER_FF)
    # the gain off by a part in 10^7 moves the zero off DC
    off = ErrorFeedbackLoop(sos=SEVENTH_ORDER.sos, gain=SEVENTH_ORDER.gain * (1.0 + 1e-7), step=SEVENTH_ORDER.step)
    assert not N.has_dc_zero(off)
    # a chain whose only pair of integrators is a resonator has its zeros at e^(+-j theta), none at DC
    assert not N.has_dc_zero(ChainLoop(c=(0.5, 0.2), g=(0.001, 0.0)))
    # a resonator on the first pair leaves the other integrators' zeros at DC
    assert N.has_dc_zero(ChainLoop(c=FIFTH_ORDER_FF.c, g=(0.001, 0.0, 0.0, 0.0, 0.0)))
    with pytest.raises(ValueError):
        N.has_dc_zero(SEVENTH_ORDER, tol=-1.0)


def test_mean_log_ntf_follows_gerzon_craven():
    # the mean of ln|NTF| over 0 to half the rate is zero for a minimum-phase NTF with leading coefficient 1, and
    # ln k for leading coefficient k [Gerzon & Craven 1989, Theorem 1 and its proof, pp.6-7]
    z, p, k = N.ntf_zpk(SEVENTH_ORDER)
    assert abs(N.mean_log_ntf(z, p, k)) < 1e-4
    assert abs(N.mean_log_ntf(z, p, 2.0) - math.log(2.0)) < 1e-4


def test_linear_ceiling_matches_appendix_b():
    want = B["linear_ceiling_5th_dsd64_db"]          # 165.8 and 161.1 dB [design Appendix B]
    assert abs(N.linear_ceiling_db(5, DSD64, 20000.0) - want["20k"]) < 0.1
    assert abs(N.linear_ceiling_db(5, DSD64, 22050.0) - want["22k05"]) < 0.1
    # the often-printed 167 dB (167.15 [Reiss 2008, eq. 27]): a sine whose peak equals the step, in 22.05 kHz
    assert abs(N.linear_ceiling_db(5, DSD64, 22050.0, amp=2.0) - 167.0) < 0.2
    assert N.linear_ceiling_db(7, DSD64, 20000.0) > N.linear_ceiling_db(5, DSD64, 20000.0)
    with pytest.raises(ValueError):
        N.linear_ceiling_db(0, DSD64, 20000.0)
    with pytest.raises(ValueError):
        N.linear_ceiling_db(5, DSD64, DSD64)


# --- patterns ------------------------------------------------------------------------------------------------------

def test_repetition_finds_planted_cycles():
    rng = np.random.default_rng(3)
    bits = rng.integers(0, 2, 20000).astype(np.uint8)
    assert P.repetition(bits, 400, 256) is None
    pat = rng.integers(0, 2, 37).astype(np.uint8)
    bits[5000:7000] = np.resize(pat, 2000)
    bits[12000:13500] = np.resize(pat, 1500)
    rep = P.repetition(bits, 400, 256)
    assert rep["period"] == 37
    assert 4980 <= rep["start"] <= 5000 and rep["length"] >= 2000 - 37
    assert rep["recurrences"] == 2 and abs(rep["spacing"] - 7000) <= 40
    assert rep["copies"] >= 2000 // 37
    with pytest.raises(ValueError):
        P.repetition(bits, 0, 10)


def test_repetition_finds_a_short_cycle_that_slips_and_recurs():
    # A 96-bit pattern held for 1016 samples, a slip, and back into it, about 2778 times a second at DSD64
    # [Perez Gonzalez & Reiss 2007, §3.2, pp.5-6]; planted here with a one-bit slip. Shorter than a thousand bits
    # each time, it must still be found with the defaults.
    rng = np.random.default_rng(1)
    pat = rng.integers(0, 2, 96).astype(np.uint8)
    chunks = []
    for k in range(200):
        chunks.append(np.resize(np.roll(pat, k), 1015))
        chunks.append(rng.integers(0, 2, 1).astype(np.uint8))
    bits = np.concatenate(chunks)
    rep = P.repetition(bits, 200)
    assert rep is not None and rep["period"] == 96
    assert 900 <= rep["length"] <= 1015          # a slip bit that happens to match lengthens a stretch
    assert rep["recurrences"] >= 195
    assert abs(rep["spacing"] - 1016) <= 2
    assert abs(DSD64 / rep["spacing"] - 2778.0) < 6.0


def test_repetition_counts_whole_copies_not_just_length():
    # A stretch matching itself at a long shift for a fraction of a copy is chance, not a cycle (the referee's
    # silence matches for 312 bits at a shift of 536). Planted here: 400 bits copied 536 later in random bits.
    rng = np.random.default_rng(11)
    bits = rng.integers(0, 2, 6000).astype(np.uint8)
    bits[3536:3936] = bits[3000:3400]
    assert P.repetition(bits, 700) is None
    loose = P.repetition(bits, 700, min_copies=1)
    assert loose is not None and loose["period"] == 536 and loose["length"] >= 400 and loose["copies"] == 1
    # the same pattern held for three whole copies counts
    bits[3536:4608] = np.resize(bits[3000:3536], 1072)
    rep = P.repetition(bits, 700)
    assert rep is not None and rep["period"] == 536 and rep["copies"] >= 3
    for bad in (0, 1.5, True):
        with pytest.raises(ValueError):
            P.repetition(bits, 700, min_copies=bad)


def test_histogram_gap():
    # the gap round zero of the quantiser input's histogram: the program's own reading [design 5.5, check 1]; each
    # expected value is worked by hand from the four numbers given
    assert P.histogram_gap(np.array([-0.3, -0.1, 0.2, 0.5])) == pytest.approx(0.3)
    assert P.histogram_gap(np.array([-0.3, 0.0, 0.5])) == 0.0
    assert P.histogram_gap(np.array([0.0, 0.0, -0.3, 0.5])) == pytest.approx(0.8)    # leading zeros: the zero state
    assert P.histogram_gap(np.array([0.1, 0.5])) == math.inf
    with pytest.raises(ValueError):
        P.histogram_gap(np.array([]))


def test_empty_gap_verdict():
    # values spread evenly round zero: the gap is one ordinary spacing, one sample's worth
    even = np.arange(-1000, 1000) + 0.5
    g = P.empty_gap(even)
    assert g["gap"] == 1.0 and g["expected"] == pytest.approx(1.0, rel=0.05) and not g["empty"]
    # the same with nothing between -10 and +10: an empty gap where twenty samples belonged
    holed = even[np.abs(even) > 10]
    g = P.empty_gap(holed)
    assert g["gap"] == 21.0 and g["empty"] and g["expected"] >= P.GAP_EMPTY_EXPECTED
    # an exact zero after the start: no gap; all on one side: empty
    assert P.empty_gap(np.array([0.3, 0.0, -0.2])) == {"gap": 0.0, "expected": 0.0, "empty": False}
    assert P.empty_gap(np.array([0.3, 0.2]))["empty"]
    with pytest.raises(ValueError):
        P.empty_gap(even, neighbours=0)
    with pytest.raises(ValueError):
        P.empty_gap(even, threshold=0.0)
