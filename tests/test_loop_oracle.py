"""engine.loop_margins held to the truth about loops built from known poles and zeros (loop_truth.py): whether each
oscillates from the roots of 1 + T, its margins from its own formula. No loop that oscillates may read as having room, no
stable one may read negative, every figure given agrees within 0.5 degrees or 0.15 dB, and no crossover goes missing."""
import numpy as np
import pytest

import loop_truth as LT
from app import engine as E
from app import words as W


def read(loop, f, sign=1, inversion="set", **kw):
    g, ph = loop.db(f), (loop.phase(f) + (180.0 if sign < 0 else 0.0) + 180.0) % 360.0 - 180.0
    return E.loop_margins(f, g, ph, ("included" if sign < 0 else "excluded") if inversion == "set" else inversion, **kw)


@pytest.mark.parametrize("kind,n", [("plain", 110), ("rhp below", 30), ("rhp inside", 30), ("rhp above", 30), ("delay", 40)])
def test_no_figure_contradicts_the_truth_about_a_loop(kind, n):
    wrong, sides, dashes, checked, unsaid = [], 0, 0, 0, []
    for i in range(n):
        rng = np.random.default_rng([20261229, LT.KINDS.index(kind), i])
        loop, lo, hi = LT.random_loop(rng, kind)
        f = LT.sweep(lo, hi, 12 if i % 2 else 96)
        tr, lm = LT.truth(loop, f), read(loop, f, -1 if i % 4 > 1 else 1)
        bad, dash, k = LT.hold(tr, lm)
        wrong += [(b, loop, lo, hi) for b in bad]
        checked += k
        if tr["whole"] and not tr["shown"]:
            sides += sum(1 for s in ("hf", "lf") if tr[s]["crossings"])
            dashes += dash
        elif not tr["whole"] and W.LOOP_TURNS not in lm["assumed"]:
            unsaid.append(loop)
    assert not wrong and not unsaid, (wrong[:3], unsaid[:3])
    assert checked > (n / 2 if kind == "plain" else n / 4)      # (it did look)
    if kind == "plain":
        assert sides > 30 and dashes <= 0.05 * sides


def test_the_truth_knows_a_loop_that_oscillates_two_ways():
    # the roots of 1 + T and the turns round -1 agree, and scaling the gain past a margin changes the answer
    for gain, stable in ((7.9, True), (8.1, False), (64.0, False)):       # (three equal poles: 8 is the limit)
        loop = LT.Loop(gain, [20.0] * 3)
        assert loop.stable_by_roots() is stable and (LT.round_minus_one(LT.events(loop)) == 0) is stable


# -- the loops that read wrongly before, each with its margins worked out from its formula ----------------------------------
def B(gain=1.0, **kw):
    """8 (jx)^2 / (1 + jx)^4 with x = f / 5000: 6 dB at 5 kHz, 90 degrees either side where it passes 0 dB."""
    return LT.Loop(gain * 8 / 5000.0 ** 2, [5000.0] * 4 + kw.pop("poles", []), dc=2, **kw)


def test_the_plainest_loop_that_oscillates_reads_negative():
    loop, f = LT.Loop(64.0, [20.0] * 3), np.geomspace(10, 20000, 528)
    assert not loop.stable_by_roots() and loop.stable_by_roots(10 ** (-18.1 / 20)) and not loop.stable_by_roots(10 ** (-18.0 / 20))
    for sign in (1, -1):
        s = read(loop, f, sign)["hf"]
        # |T| = 1 where 1 + (f/20)^2 = 16; -180 degrees where each pole gives 60: 20 sqrt(3) Hz, 64/8 over 0 dB
        assert s["crossHz"] == pytest.approx(20 * 15 ** 0.5, rel=1e-3) and s["pm"] == pytest.approx(180 - 3 * np.degrees(np.arctan(15 ** 0.5)), abs=0.1)
        assert s["gm"] == pytest.approx(-20 * np.log10(8), abs=0.05) and s["gmHz"] == pytest.approx(20 * 3 ** 0.5, rel=2e-3)
        assert "conditional" not in s and "gmFall" not in s and s["crossings"] == 1
    lf = read(loop, f)["lf"]
    assert "pmAtMost" not in lf and lf["pm"] is None and lf["endDb"] > 0


@pytest.mark.parametrize("sign", [1, -1])
def test_a_band_pass_with_room_reads_its_90_degrees_on_both_sides(sign):
    f = np.geomspace(5, 90000, 600)
    for lm in (read(B(), f, sign), read(B(), f, sign, "auto")):
        for k, hz in (("lf", 2071), ("hf", 12071)):
            assert lm[k]["pm"] == pytest.approx(90, abs=0.1) and lm[k]["crossHz"] == pytest.approx(hz, rel=1e-3) and lm[k]["gm"] is None


@pytest.mark.parametrize("zero,pm", [(10.0, -89.9), (1.0, -90.0)])
def test_a_right_half_plane_zero_under_the_band_oscillates_and_automatic_says_what_it_took(zero, pm):
    loop, f = B(poles=[zero], rhp=zero), np.geomspace(5, 90000, 600)
    assert not loop.stable_by_roots() and loop.stable_by_roots(0.49)      # (6.02 dB at its peak)
    s = read(loop, f)["hf"]
    assert s["pm"] == pytest.approx(pm, abs=0.1) and s["crossHz"] == pytest.approx(12071, rel=1e-3) and s["gm"] == pytest.approx(-6.02, abs=0.02)
    # from the response alone it looks as an inversion does: not guessed at, said
    lm = read(loop, f, inversion="auto")
    assert lm["inversionFrom"] == "automatic" and (lm["inverted"] is None or W.LOOP_AUTOMATIC in lm["assumed"])


def test_a_delay_of_half_a_turn_inside_the_sweep():
    loop, f = LT.Loop(1000.0, integ=1, delay=5e-4), np.geomspace(10, 4000, 600)
    for inversion in ("set", "auto"):
        s = read(loop, f, inversion=inversion)["hf"]
        # at 1 kHz: 90 of the integrator and 180 of the delay; -180 where the delay gives 90, at 500 Hz
        assert s["pm"] == pytest.approx(-90, abs=0.2) and s["crossHz"] == pytest.approx(1000, rel=1e-3)
        assert s["gm"] == pytest.approx(-6.02, abs=0.05) and s["gmHz"] == pytest.approx(500, rel=2e-3)


def test_what_no_sweep_shows_is_said():
    # a delay of a whole turn between two octave tones: 1350 degrees past at 4 kHz, and every tone looks innocent
    loop, f = LT.Loop(4000.0, integ=1, delay=1e-3), 1000.0 * 2.0 ** np.arange(5)
    lm = read(loop, f)
    assert W.LOOP_TURNS in lm["assumed"] and W.LOOP_SPARSE in lm["assumed"]
    # a whole turn of all-passes at 10 Hz, swept from 100 Hz
    loop = LT.Loop(1000.0, [10.0, 10.0], integ=1)
    f = np.geomspace(100, 20000, 400)
    ap = -2 * np.degrees(np.arctan(f / 10.0))
    lm = E.loop_margins(f, 20 * np.log10(1000.0 / f), -90.0 + 2 * ap, "excluded")
    assert W.LOOP_TURNS in lm["assumed"] and W.LOOP_AUTOMATIC not in lm["assumed"] and W.LOOP_SPARSE not in lm["assumed"]


def test_the_notes_are_there_where_they_apply():
    loop = LT.Loop(1000.0, [10.0])
    f = LT.sweep(10, 20000, 24)
    assert read(loop, f)["assumed"] == [W.LOOP_TURNS]
    assert read(loop, f, inversion="auto")["assumed"] == [W.LOOP_TURNS, W.LOOP_AUTOMATIC]
    assert read(loop, LT.sweep(10, 20000, 6))["assumed"] == [W.LOOP_TURNS]
    assert read(loop, LT.sweep(10, 20000, 5))["assumed"] == [W.LOOP_TURNS, W.LOOP_SPARSE]


def test_under_0_db_throughout_there_is_no_crossover_and_the_first_pass_sets_the_gain_margin():
    f = np.geomspace(10, 4000, 600)
    for inversion in ("excluded", "auto"):
        lm = E.loop_margins(f, np.full(600, 20 * np.log10(0.5)), -360.0 * f * 1e-3, inversion)
        assert lm["above"] is False and lm["hf"]["pm"] is None
        assert lm["hf"]["gm"] == pytest.approx(6.02, abs=0.01) and lm["hf"]["gmHz"] == pytest.approx(500, rel=1e-3)


# -- positive feedback ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("stop", [20000.0, 500.0], ids=["to its crossover", "ending over 0 dB"])
def test_positive_feedback_at_the_largest_gain_never_reads_as_comfortable(stop):
    loop, f = LT.Loop(-8.0, [100.0]), LT.sweep(10, stop, 24)
    assert not loop.stable_by_roots()                      # (-8 at 0 Hz: it latches)
    lm = read(loop, f)
    assert lm["positiveFeedback"] is True and W.LOOP_POSITIVE in lm["assumed"]
    if stop > 1000:
        assert lm["hf"]["pm"] == pytest.approx(180 - (180 + np.degrees(np.arctan(63 ** 0.5))), abs=0.2)
        assert lm["hf"]["gm"] is None and lm["hf"]["gmBelow"] is True
    else:
        assert lm["hf"]["pm"] is None and W.loop_withheld(lm, lm["hf"]) == "positive feedback at peak gain: check Loop inversion"
    # the setting put right: the same measurement of a loop that has room
    lm = E.loop_margins(f, loop.db(f), loop.phase(f), "included")
    assert "positiveFeedback" not in lm and (stop < 1000 or lm["hf"]["pm"] > 90)


def test_a_conditionally_stable_loop_swept_from_where_it_is_past_half_a_turn_is_no_wrong_setting():
    loop = LT.Loop(60000.0, [20.0] * 3 + [15e3], [400.0, 400.0])
    assert loop.stable_by_roots() and not loop.stable_by_roots(10 ** (-26.4 / 20)) and loop.stable_by_roots(10 ** (-26.0 / 20))
    lm = read(loop, LT.sweep(100, 20000, 48))
    assert lm["hf"]["pm"] == pytest.approx(64.6, abs=0.3) and lm["hf"]["gmFall"] == pytest.approx(26.2, abs=0.15) and "positiveFeedback" not in lm


def test_a_stable_loop_swept_from_its_resonance_never_reads_negative():
    loop = LT.Loop(0.0018788835139147103, [62231.85, 6.942], pair=(56.38, 0.0857845), dc=2)      # (coupling capacitors under it)
    assert loop.stable_by_roots()
    lm = read(loop, LT.sweep(55.71, 18670, 96))
    assert lm["hf"]["pm"] is None or lm["hf"]["pm"] == pytest.approx(108.4, abs=0.5)


def test_a_conditional_loop_by_its_points_and_the_same_from_a_phase_that_can_t_be_told_from_a_wrong_setting():
    hz = 100 * 1.3 ** np.arange(5)
    s = E.loop_margins(hz, [10, 6, 2, -2, -6], [-140, -210, -150, -150, -210], "excluded")["hf"]
    # 0 dB halfway between the third and fourth; +180 passed at (4 / 7, 7.71 dB) and back at (halfway, 4 dB); again at -4 dB
    assert s["conditional"] is True and s["pm"] == pytest.approx(30, abs=0.01) and s["crossHz"] == pytest.approx(100 * 1.3 ** 2.5, rel=1e-3)
    assert s["gmFall"] == pytest.approx(4, abs=0.01) and s["gm"] == pytest.approx(4, abs=0.01) and s["gmHz"] == pytest.approx(100 * 1.3 ** 3.5, rel=1e-3)
    # from -150 at the largest gain it is as near half a turn as a loop with its inversion set wrongly: a dash with its cause
    lm = E.loop_margins(hz, [10, 6, 2, -2, -6], [-150, -210, -150, -150, -210], "excluded")
    assert lm["hf"]["pm"] is None and lm["hf"]["positiveFeedback"] is True and lm["hf"]["gm"] is None


# -- gaps and tones too few -------------------------------------------------------------------------------------------------
def test_chatter_the_phase_passes_half_a_turn_in_is_a_crossover():
    s = E.loop_margins(100 * 2.0 ** np.arange(5), [2, -1, 0.05, 0.05, -1], [-100, -100, -140, -220, -260], "excluded")["hf"]
    # the last crossover, 1/21 of the way from (0.05 dB, -220) to (-1, -260)
    assert s["pm"] == pytest.approx(180 - (220 + 40 * 0.05 / 1.05), abs=0.05) and s["gm"] == pytest.approx(-0.05, abs=0.001) and s["crossings"] == 3


def test_a_touch_of_0_db_nearer_to_oscillating_than_the_crossover_sets_the_margin():
    # a resonance that lifts the gain 0.05 dB over 0 dB, 14 degrees from half a turn; the crossover before it has 119
    f = np.geomspace(200, 30000, 700)
    loop = LT.Loop(1.7346531372725427, [1693.47], pair=(19609.358, 0.075045194), delay=5.0105e-6)
    top = 19222.0
    loop.gain *= 10 ** ((0.05 - float(np.max(loop.db(np.geomspace(15000, 25000, 4000))))) / 20)
    tr, lm = LT.truth(loop, f), read(loop, f)
    # (as it passes 0 dB: 14.7 degrees; the points up to 0.1 dB under it, further round, count too)
    assert tr["hf"]["pm"] == pytest.approx(14.7, abs=0.1) and 5 < tr["hf"]["least"] < 12
    assert lm["hf"]["pm"] == pytest.approx(tr["hf"]["least"], abs=1.5) and lm["hf"]["crossHz"] == pytest.approx(top, rel=0.02)


def straight(tones, per_octave=5):
    """The margins above the band of tones (dB, degrees) from 100 Hz up, few enough an octave to be joined straight."""
    db, deg = zip(*tones)
    return E.loop_margins(100 * 2.0 ** (np.arange(len(db)) / per_octave), db, deg, "excluded")["hf"]


@pytest.mark.parametrize("after", [[], [(-3, -178)]], ids=["the sweep ends in it", "the gain leaves it"])
@pytest.mark.parametrize("per_octave", [12, 5])
def test_a_visit_to_0_db_never_hides_a_smaller_margin(per_octave, after):
    tones = [(1, -90), (-1, -90), (0.05, -160), (-0.05, -178)] + after
    if len(tones) > 4 and per_octave > 5:
        per_octave = 5.5                                   # (five tones 1/12 octave apart are joined by a curve)
    # 0 dB at -90 degrees, 20/21 of the way from -90 to -160, and halfway from -160 to -178: 90, 23.3 and 11 degrees; the
    # tone at -178 is 0.05 dB from 0 dB, and 2 degrees from half a turn
    s = straight(tones, per_octave)
    assert s["pm"] == pytest.approx(2, abs=0.01) and s["crossHz"] == pytest.approx(100 * 2 ** (3 / per_octave), rel=1e-4)
    assert s["gm"] is None


def test_a_sweep_that_ends_in_the_middle_of_a_visit_from_above_says_the_most_it_can_be():
    # over 0 dB again at its end, 7 degrees from half a turn; the crossovers before it have 90 and 23.3
    s = straight([(1, -90), (-1, -90), (0.05, -160), (0.05, -173)])
    assert s["pm"] is None and s["pmAtMost"] == pytest.approx(7, abs=0.01)


def test_a_dip_to_0_db_that_does_not_cross_it_counts_for_the_smallest_margin():
    s = straight([(10, -90), (0.05, -175), (3, -120), (-3, -120), (-20, -120)])
    assert s["pm"] == pytest.approx(5, abs=0.01) and s["crossHz"] == pytest.approx(100 * 2 ** 0.2, rel=1e-4) and s["crossings"] == 1


def test_a_clean_crossover_has_its_margin_at_0_db_itself_not_at_a_tone_beside_it():
    # 20/21 of the way from -120 to -135, though the tone at -0.05 dB is nearer to half a turn
    s = straight([(1, -120), (-0.05, -135), (-3, -120), (-20, -120)])
    assert s["pm"] == pytest.approx(180 - (120 + 15 / 1.05), abs=0.01)


# -- a delay that turns the phase round inside the sweep --------------------------------------------------------------------
def test_a_turn_that_the_sweep_s_own_phase_slope_shows_is_never_read_past():
    """T = 2.225 jx exp(-j 2 pi f 0.00078) / (1 + jx)^2, x = f / 1000, over 1.5 octaves: |T| = 1 where 2.225 x = 1 + x^2."""
    x = np.array([2.225 - (2.225 ** 2 - 4) ** 0.5, 2.225 + (2.225 ** 2 - 4) ** 0.5]) / 2
    low, high = 180 - np.abs(90 - 2 * np.degrees(np.arctan(x)) - 360 * 780e-6 * 1000 * x)
    assert low == pytest.approx(30.49, abs=0.05) and high == pytest.approx(-295.27, abs=0.05)
    loop = LT.Loop(2.225 / 1000.0, [1000.0, 1000.0], dc=1, delay=780e-6)
    f = 1000 * 1.7 ** (np.arange(-100, 101) / 100)
    tr = LT.truth(loop, f)
    assert not tr["stable"] and tr["whole"] and tr["shown"] and tr["anchorDeg"] == pytest.approx(-280.8, abs=0.1)
    assert tr["lf"]["pm"] == pytest.approx(low, abs=0.01) and tr["hf"]["pm"] == pytest.approx(high, abs=0.01)
    assert tr["hf"]["fall"] == pytest.approx(0.43, abs=0.01)
    # the reading that was given: held to the truth, it is a contradiction
    was = {"hf": {"pm": 64.73, "crossHz": 1600.0}, "lf": {"pm": -30.49, "gm": -0.43}}
    assert LT.hold(tr, was)[0]
    for sign in (1, -1):
        lm = read(loop, f, sign)
        assert LT.hold(tr, lm)[0] == []
        for k in ("hf", "lf"):
            assert lm[k]["pm"] is None and lm[k]["gm"] is None and lm[k]["delayTurnsMs"] == pytest.approx(0.78, rel=0.15)
            assert W.loop_withheld(lm, lm[k], "pm").startswith("360° turns unknown with a 0.")
    # swept from where the phase still says which turn it is in, it is read
    wide = read(loop, np.geomspace(30, 4000, 700))
    assert wide["hf"]["pm"] == pytest.approx(high, abs=0.5) and wide["lf"]["pm"] == pytest.approx(low, abs=0.5)
    assert wide["hf"]["gm"] == pytest.approx(-0.43, abs=0.05)


def test_a_margin_the_tones_are_too_few_for_is_withheld_and_read_with_more():
    loop = LT.Loop(2.554944, [20075.0, 75223.4, 19.7077], pair=(46.283817, 0.057034))
    assert not loop.stable_by_roots()
    few, many = read(loop, LT.sweep(46.13, 7329, 12))["hf"], read(loop, LT.sweep(46.13, 7329, 96))["hf"]
    fall = LT.truth(loop, LT.sweep(46.13, 7329, 96))["hf"]["fall"]
    assert few["gm"] is None and few["gmUnresolved"][0] < 47.39 < few["gmUnresolved"][1] * 1.001 and few["pm"] < 0
    assert many["gm"] == pytest.approx(-fall, abs=0.15)


@pytest.mark.parametrize("how", ["left out", "no figure", "not trusted"])
def test_a_tone_missing_at_the_crossover_is_a_gap_by_whatever_way_it_went(how):
    loop, f = LT.Loop(1000.0, [10.0, 12000.0]), LT.sweep(100, 40000, 12)
    x = LT.truth(loop, f)["hf"]["pmHz"]
    i = int(np.argmin(np.abs(np.log(f / x))))
    g, ph, on = loop.db(f), loop.phase(f), np.arange(len(f)) != i
    assert E.loop_margins(f, g, ph, "excluded")["hf"]["pm"] is not None
    s = (E.loop_margins(f[on], g[on], ph[on], "excluded", missing=[f[i]]) if how == "left out" else
         E.loop_margins(f, np.where(on, g, -np.inf), ph, "excluded") if how == "no figure" else
         E.loop_margins(f, g, ph, "excluded", trusted=on))["hf"]
    assert s["pm"] is None and s["gm"] is None
    assert s["unresolved"][0] == pytest.approx(f[i - 1], rel=1e-4) and s["unresolved"][1] <= f[i + 1] * 1.0001


def test_nothing_past_a_gap_on_the_far_side_of_the_peak_reaches_a_margin():
    # 40 dB at the peak, 1 kHz; under it the phase passes +180 over 0 dB, but behind a gap; above it all is seen
    f = np.geomspace(100, 10000, 41)
    x = np.log10(f / 1000)
    g = np.where(x < 0, 40 + 20 * x, 40 - 60 * x)
    ph = np.where(x < 0, -250 * x, -150 * x)               # (+250 at 100 Hz, over 0 dB; -100 at the crossover)
    gap = np.arange(41) != 12                              # (between the peak and the pass)
    lm = E.loop_margins(f, g, ph, "excluded", trusted=gap)
    assert set(lm["lf"]) - {"crossHz", "pm", "gmHz", "gm", "endHz", "endDb"} == {"unresolved"}
    assert not any(k in lm["hf"] for k in ("conditional", "gmFall", "gmBeyond", "gmBelow", "gmUnresolved"))
    assert lm["hf"]["pm"] == pytest.approx(80, abs=0.5)
    whole = E.loop_margins(f, g, ph, "excluded")
    assert whole["lf"].get("gmBeyond") is True and whole["hf"]["pm"] == pytest.approx(80, abs=0.5)


# -- a tone left out where the gain is low ----------------------------------------------------------------------------------
@pytest.mark.parametrize("under,kept", [(10.0, False), (18.0, False), (24.0, True)])
def test_a_tone_left_out_under_0_db_costs_the_margins_unless_the_gain_is_far_down(under, kept):
    # a single pole, 40 dB at 0 Hz: 100 poles' widths up it passes 0 dB with 90.6 degrees of room
    loop, f = LT.Loop(100.0, [20.0]), LT.sweep(50, 60000, 12)
    i = int(np.argmin(np.abs(loop.db(f) + under)))
    on = np.arange(len(f)) != i
    lm = E.loop_margins(f[on], loop.db(f)[on], loop.phase(f)[on], "excluded", missing=[f[i]])
    s = lm["hf"]
    if kept:
        assert s["pm"] == pytest.approx(180 - np.degrees(np.arctan(9999 ** 0.5)), abs=0.05) and "unresolved" not in s
    else:
        assert s["pm"] is None and s["gm"] is None and s["unresolved"][0] < f[i] < s["unresolved"][1]
    assert any("There is no reading at" in t for t in lm["assumed"])
    # a point there that only isn't clear of the noise has its gain: as before
    assert E.loop_margins(f, loop.db(f), loop.phase(f), "excluded", trusted=on)["hf"]["pm"] is not None


# -- the oracle's own strictness --------------------------------------------------------------------------------------------
def test_the_oracle_lets_go_only_the_side_that_is_about_to_oscillate_and_holds_large_gain_margins():
    tr = {"whole": True, "shown": False, "turned": False, "over": True, "stable": True}
    side = {"seen": True, "oscillates": False, "crossings": 1, "pm": 60.0, "least": 60.0, "gm": 60.0, "fall": None}
    edge = dict(side, pm=0.2, least=0.2, gm=0.1)
    ok = {"pm": 60.0, "gm": 60.5}
    assert LT.hold(dict(tr, hf=side, lf=edge), {"hf": ok, "lf": {"pm": -0.2, "gm": -0.1}})[0] == []
    for wrong in ({"pm": 70.0, "gm": 60.0}, {"pm": 60.0, "gm": 62.0}, {"pm": 60.0, "gm": -60.0}, {"pm": -60.0, "gm": 60.0}):
        assert LT.hold(dict(tr, hf=side, lf=edge), {"hf": wrong, "lf": {"pm": 0.2, "gm": 0.1}})[0], wrong
