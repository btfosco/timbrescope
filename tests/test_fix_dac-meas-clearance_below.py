"""A sentence that says how far a reading stands over the analyzer's own never gives a clearance of nought or less
[design 11.2]: the reading is then level with it or below it, in the words the standings and SINAD use
(dac.standing). Here the two-ranges check's harmonics [design 7.2 item 4] and low-level noise modulation
[AES17 6.4.5]. The figures, the bounds and the verdicts are not touched.

And such a sentence names what it compares: of the two-ranges check's two figures only one that is known; for low-level
noise modulation read on ranges of different noise, the noise of the range the smallest clearance was read on.
Simulated DAC and analyzer only."""
import dataclasses
import math
import re

import pytest

import tests.test_dac_aes17_more as TA
import tests.test_dac_checks as TK
from dac import meas
from dac import text as T
from dac.capture import Characterisation, characterisation_from
from dac.meas import aes17more as AM
from dac.model import Reading
from dac.sim.dac import SimulatedDac

TAIL = "with none of the three-times margin of 9.54 dB"


def _no_clearance_of_nought_or_less(text):
    assert not re.search(r"(−[0-9.]+|\b0(\.0+)?) dB (clear|over)\b", text), text


# --- the two-ranges check -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def k2_same():
    # the DAC's own third about -100 dBc, the same on both ranges (the difference between ranges under its noise)
    sig = TK._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    return TK._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig)


def _char(part, dbc):
    """The analyzer's own third harmonic, dbc by channel, either side of the tone's distance under the range."""
    rng = part.capture.input_range
    tone = max((lf for lf in part.split.lines["L"] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    u = float(rng) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))
    rows = {c: {"3": float(dbc[c])} for c in "LR"}
    return Characterisation(harmonics={f"{rng}|{round(max(u - 6.0, 0.0), 3)}": rows,
                                       f"{rng}|{round(u + 16.0, 3)}": rows}).to_json()


def _k2(part, margin):
    """The third harmonic's reading by channel, the analyzer in loopback put `margin` dB under it."""
    inp = TK._inp({"t1": part}, analyzer=_char(part, {"L": -200.0, "R": -200.0}))
    val = {c: meas.run("checks.k2_ranges", inp).reading("k2Harmonic:h3:t1", c).value for c in "LR"}
    res = meas.run("checks.k2_ranges", TK._inp({"t1": part}, analyzer=_char(part, {c: val[c] - margin for c in "LR"})))
    TK._readable(res)
    out = {c: res.reading("k2Harmonic:h3:t1", c) for c in "LR"}
    for c, r in out.items():
        assert r.value == val[c] and r.standing.word == "limited by the analyzer"
        assert r.standing.margin_db == pytest.approx(margin, abs=1e-6)
    assert res.checks[0].word == "cannot tell"
    return out


WHICH = " (the analyzer in loopback, the larger of the difference and the analyzer in loopback)"


def test_a_harmonic_under_the_analyzer_in_loopback_is_below_it(k2_same):
    for r in _k2(k2_same, -3.0).values():
        own = T.db(r.standing.own_db, "dBc")
        assert r.standing.text == f"3 dB below {own}{WHICH}, {TAIL}.", r.standing.text
        _no_clearance_of_nought_or_less(r.standing.text)


def test_a_harmonic_at_the_analyzer_in_loopback_is_level_with_it(k2_same):
    for r in _k2(k2_same, 0.0).values():
        own = T.db(r.standing.own_db, "dBc")
        assert r.standing.text == f"Level with {own}{WHICH}, {TAIL}.", r.standing.text


def test_a_harmonic_over_the_analyzer_in_loopback_reads_as_before(k2_same):
    for r in _k2(k2_same, 5.0).values():
        own = T.db(r.standing.own_db, "dBc")
        assert r.standing.text == f"Only 5 dB over {own}{WHICH}: less than the three-times margin of 9.54 dB."


@pytest.mark.parametrize("margin, near", ((0.0004, "Level with {}"), (-0.0004, "Level with {}"),
                                          (0.001, "Only 0.001 dB over {}"), (-0.001, "0.001 dB below {}")))
def test_a_harmonic_one_printed_step_from_the_analyzer_in_loopback(k2_same, margin, near):
    # a clearance is printed to 0.001 dB
    for r in _k2(k2_same, margin).values():
        lead = near.format(T.db(r.standing.own_db, "dBc") + WHICH)
        tail = ": less than the three-times margin of 9.54 dB" if margin == 0.001 else f", {TAIL}"
        assert r.standing.text == f"{lead}{tail}.", r.standing.text


# with the analyzer in loopback not known, the difference between ranges is the only figure there is: the sentence
# calls it the larger of nothing

def _alone(part):
    res = meas.run("checks.k2_ranges", TK._inp({"t1": part}))
    TK._readable(res)
    out = [(res.reading("k2Harmonic:h3:t1", c), res.reading("k2Diff:h3:t1", c)) for c in "LR"]
    for h, d in out:
        assert any("the analyzer in loopback is not known" in n for n in d.notes)
        assert h.standing.word == "limited by the analyzer"
        assert h.standing.own_db == d.value and h.standing.margin_db == h.value - d.value
        assert "loopback" not in h.standing.text and "larger" not in h.standing.text, h.standing.text
    return out


def test_a_harmonic_limited_by_a_difference_seen_names_the_difference_alone():
    # the analyzer's own third on the first range only, some 7 dB under the DAC's
    sig = TK._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    dac = SimulatedDac(filter="sharp", a3=4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own)), noise_v=1e-6)
    part = TK._two_range_part(dac, sig, first=TK._cubic(-107.0, TK.FULL_V * math.sqrt(2.0) * amp, delay=7), seed=30)
    for h, d in _alone(part):
        assert d.bound is None
        assert h.standing.text == (f"Only {T.db(h.standing.margin_db)} over {T.db(d.value, 'dBc')} (the difference "
                                   "between ranges): less than the three-times margin of 9.54 dB."), h.standing.text


def test_a_harmonic_limited_by_a_difference_under_its_noise_names_that_bound_alone():
    # a third harmonic of -121 dBc in noise: only a bound on the difference is known
    sig = TK._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-121 / 20)
    dac = SimulatedDac(filter="sharp", a3=4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own)), noise_v=30e-6)
    for h, d in _alone(TK._two_range_part(dac, sig, seed=60)):
        assert d.bound == "<"
        assert (f"{T.db(d.value, 'dBc')} (the bound on the difference between ranges (under its noise))"
                in h.standing.text), h.standing.text


# --- low-level noise modulation -------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def lowmod():
    return {f"lowmod:{db}": TA._lowmod(30e-6, i + 1, db) for i, db in enumerate((-40, -50, -60, -70))}


def _nmod_run(parts, floors):
    """{channel: (the frequencies' readings, the largest)}, the analyzer's shorted-input noise of each range (dBV, 20 Hz
    to 20 kHz) as `floors` gives it by channel."""
    fs = next(iter(parts.values())).capture.fs
    cz = characterisation_from({"noise": [dict({"range": r, "rate": fs}, **v) for r, v in floors.items()]})
    res = meas.run("aes17more.noise_mod_low", TA._inp(parts, analyzer=cz.to_json()))
    TA._readable(res)
    return {c: ([r for r in res.readings if r.key.startswith("noiseModLow:") and r.channel == c],
                TA._get(res, "noiseModLow", c)) for c in "LR"}


def _on_ranges(parts, first_up=0):
    """The parts with their records said to be on one range, the -40 dB level's `first_up` dB over the others'."""
    low = parts["lowmod:-70"].capture.input_range
    return low, {n: dataclasses.replace(p, capture=dataclasses.replace(
        p.capture, input_range=low + (first_up if n == "lowmod:-40" else 0))) for n, p in parts.items()}


def _nmod(parts, margin):
    """(the frequency's sentence, the largest's) with the smallest clearance over all frequencies set to `margin` dB."""
    low, parts = _on_ranges(parts)
    before = _nmod_run(parts, {low: {"L": -160.0, "R": -160.0}})
    least = {c: min(r.standing.margin_db for r in bands) for c, (bands, _) in before.items()}
    out = []
    for c, (bands, head) in _nmod_run(parts, {low: {c: -160.0 + least[c] - margin for c in "LR"}}).items():
        band = min(bands, key=lambda r: r.standing.margin_db)
        assert [r.value for r in bands] == [r.value for r in before[c][0]] and head.value == before[c][1].value
        for x in (band, head):
            assert x.standing.word == "limited by the analyzer" and x.bound == ">"
            assert x.standing.margin_db == pytest.approx(margin, abs=1e-9)
            assert x.standing.own_db == bands[0].standing.own_db
        out.append((band.standing.text, T.db(band.standing.own_db, "dBV"), head.standing.text))
        for text in (band.standing.text, head.standing.text):
            _no_clearance_of_nought_or_less(text)
    return out


NOISE = "the analyzer's own noise in the band"
LEVEL = "The worst case is level with that noise"
NEARS = ((-0.3, "0.3 dB below {}", "The worst case is 0.3 dB below that noise"), (0.0, "level with {}", LEVEL),
         (4.0, "only 4 dB clear of {}", "The smallest clearance is 4 dB"),
         (0.0004, "level with {}", LEVEL), (-0.0004, "level with {}", LEVEL),
         (0.001, "only 0.001 dB clear of {}", "The smallest clearance is 0.001 dB"),
         (-0.001, "0.001 dB below {}", "The worst case is 0.001 dB below that noise"))


@pytest.mark.parametrize("margin, near, least", NEARS)
def test_a_lowest_reading_near_the_analyzers_noise(lowmod, margin, near, least):
    tail = "less than the three-times margin of 9.54 dB" if margin >= 0.001 else TAIL
    for band, own, head in _nmod(lowmod, margin):
        assert band == (f"The lowest reading is {near.format(NOISE)}, "
                        f"{own}, {tail}. The analyzer's constant noise can only reduce the ratio of the highest "
                        "reading to the lowest, so the DAC's noise modulation is at least this figure."), band
        assert head.endswith(f"frequencies the lowest reading is within the three-times margin of the analyzer's own "
                             f"noise. {least}. The largest noise modulation is at least this figure."), head


# Levels read on ranges of different noise: the smallest clearance may be that of a reading that is not the lowest, and
# the noise it is held against is its own range's, never another's

def _judged(readings, floors):
    r = Reading(key="noiseModLow:200", label="Noise modulation at 200 Hz", value=13.0, unit="dB", channel="L")
    band = AM._nmod_judged(r, [10 ** (v / 10.0) for v in readings], floors)
    assert band.bound is None and band.value == r.value
    return band.standing


def test_the_noise_named_is_that_of_the_smallest_clearance():
    st = _judged([-111.0, -98.0], [-110.0, -100.0])          # -1 dB and +2 dB
    assert st.word == "limited by the analyzer"
    assert st.margin_db == pytest.approx(-1.0) and st.own_db == -110.0
    assert st.text == ("The lowest reading is 1 dB below the analyzer's own noise in the band on that reading's input "
                       f"range, −110 dBV, {TAIL}. The levels were measured on input ranges with different noise, so the "
                       "analyzer's own noise changes with level too."), st.text


def test_a_smallest_clearance_of_another_reading_is_not_called_the_lowest_readings():
    st = _judged([-111.0, -98.0], [-125.0, -100.0])          # 14 dB and 2 dB
    assert st.margin_db == pytest.approx(2.0) and st.own_db == -100.0
    assert st.text.startswith("The reading with the smallest clearance is −98 dBV. It is only 2 dB clear of the "
                              "analyzer's own noise in the band on that reading's input range, −100 dBV, less than the "
                              "three-times margin of 9.54 dB. "), st.text


def test_the_same_where_every_reading_is_verified():
    st = _judged([-111.0, -98.0], [-125.0, -110.0])          # 14 dB and 12 dB
    assert st.word == "verified" and st.margin_db == pytest.approx(12.0) and st.own_db == -110.0
    assert st.text == ("The reading with the smallest clearance is −98 dBV. It is 12 dB clear of the analyzer's own "
                       "noise in the band on that reading's input range, −110 dBV: verified by the three-times "
                       "rule."), st.text
    st = _judged([-111.0, -98.0], [-122.0, -110.0])          # 11 dB and 12 dB
    assert st.margin_db == pytest.approx(11.0) and st.own_db == -122.0
    assert st.text == ("The lowest reading is 11 dB clear of the analyzer's own noise in the band on that reading's "
                       "input range, −122 dBV: verified by the three-times rule."), st.text


@pytest.mark.parametrize("clear", (2.0, 12.0))
def test_the_whole_procedure_on_two_ranges_names_each_readings_own_noise(lowmod, clear):
    # the DAC's noise the same at every level; the -40 dB level on a range whose noise is the least far under it
    low, parts = _on_ranges(lowmod, first_up=6)
    one = _nmod_run(parts, {low: {c: -160.0 for c in "LR"}, low + 6: {c: -130.0 for c in "LR"}})
    least = {c: min(r.standing.margin_db for r in bands) for c, (bands, _) in one.items()}
    floors = {low: {c: -160.0 for c in "LR"}, low + 6: {c: -130.0 + least[c] - clear for c in "LR"}}
    for c, (bands, head) in _nmod_run(parts, floors).items():
        # the -40 dB level's own noise in the band is the figure of every frequency
        assert {r.standing.own_db for r in bands} == {head.standing.own_db}
        assert head.standing.own_db == pytest.approx(floors[low + 6][c] + 10.0 * math.log10(100.0 / 19980.0), abs=0.01)
        assert head.standing.margin_db == pytest.approx(clear, abs=1e-9) and head.bound is None
        others = [r for r in bands if r.standing.text.startswith("The reading with the smallest clearance is ")]
        assert others and all("in the band on that reading's input range, " in r.standing.text for r in bands)
        if clear < 9.0:
            assert re.match(r"At \d+ of 21 frequencies at least one reading is within the three-times margin of the "
                            r"analyzer's own noise on that reading's input range\. The smallest clearance is 2 dB\. "
                            r"The analyzer's own noise changes with level too\.$",
                            head.standing.text), head.standing.text
        else:
            assert head.standing.text == ("At every frequency every reading clears the analyzer's own noise on its own "
                                          "input range by the three-times margin or more. The smallest clearance is "
                                          "12 dB: verified."), head.standing.text


def _whole(parts, floors):
    fs = next(iter(parts.values())).capture.fs
    cz = characterisation_from({"noise": [dict({"range": r, "rate": fs}, **v) for r, v in floors.items()]})
    res = meas.run("aes17more.noise_mod_low", TA._inp(parts, analyzer=cz.to_json()))
    TA._readable(res)
    return res


def test_on_ranges_of_different_noise_the_note_and_the_summary_say_which_noise_they_mean(lowmod):
    # the -40 dB level on a range 6 dB up whose noise is the higher; the smallest clearance is under three times
    low, parts = _on_ranges(lowmod, first_up=6)
    one = _nmod_run(parts, {low: {c: -160.0 for c in "LR"}, low + 6: {c: -130.0 for c in "LR"}})
    least = {c: min(r.standing.margin_db for r in bands) for c, (bands, _) in one.items()}
    res = _whole(parts, {low: {c: -160.0 for c in "LR"}, low + 6: {c: -130.0 + least[c] - 2.0 for c in "LR"}})
    bands = [r for r in res.readings if r.key.startswith("noiseModLow:")]
    assert bands and all(any(n.startswith("the analyzer's own noise in a 100 Hz band, the highest of the input ranges "
                                          "used: ") for n in r.notes) for r in bands)
    assert not any(n.startswith("the analyzer's own noise in a 100 Hz band: ") for r in bands for n in r.notes)
    if "three-times margin of" in res.summary:
        assert "Some readings are within the three-times margin of the analyzer's own noise, which may hide" in res.summary, res.summary
        assert "The lowest readings" not in res.summary


def test_on_one_range_the_note_and_the_summary_read_as_before(lowmod):
    low, parts = _on_ranges(lowmod)
    one = _nmod_run(parts, {low: {c: -160.0 for c in "LR"}})
    least = {c: min(r.standing.margin_db for r in bands) for c, (bands, _) in one.items()}
    res = _whole(parts, {low: {c: -160.0 + least[c] - 2.0 for c in "LR"}})
    bands = [r for r in res.readings if r.key.startswith("noiseModLow:")]
    assert bands and all(any(n.startswith("the analyzer's own noise in a 100 Hz band: ") for n in r.notes)
                         for r in bands)
    assert not any("the highest of the input ranges" in n for r in bands for n in r.notes)
    assert "Some readings" not in res.summary
