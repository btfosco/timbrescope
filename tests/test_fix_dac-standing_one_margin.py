"""One margin against the analyzer's own on the DAC side: the three-times rule, 20 lg 3 = 9.54 dB [AES17 5.2.11],
judged on the margin itself and never on the margin as printed. A single harmonic is "limited by the analyzer" by the
same rule that verifies it, so no reading is both "verified" and noted "limited by the analyzer", and the analyzer's
own check (its harmonic against the analyzer in loopback) and the two-ranges check never disagree on the same figures.
A margin printed beside the rule is never on the wrong side of it (9.541 dB, short of it, is printed 9.53 dB).

Margins tried: 9.50, just under and just over 9.5424 (a millionth of a decibel either side), 9.8, 10.0, 15, 19.9 and
20.0 dB over the analyzer's own harmonic. Simulated DAC and analyzer only."""
import math
import re
from pathlib import Path

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TC
from dac import meas
from app import dacanalyse as DA
from dac import run as R
from dac import standing as S
from dac import text as T
from dac import thresholds as TH
from dac.capture import Characterisation
from dac.model import Reading
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)

ROOT = Path(__file__).resolve().parent.parent
RULE = 20.0 * math.log10(3.0)          # the three-times rule, written out [AES17 5.2.11]
MARGINS = (9.50, RULE - 1e-6, RULE + 1e-6, 9.8, 10.0, 15.0, 19.9, 20.0)
OLD_NAME = "LIMITED_BY_" + "ANALYZER_DB"
LIMITED_NOTE = "limited by the analyzer"


def _shown_ok(text: str, margin: float) -> None:
    """Every margin printed in the text is on the margin's own side of the rule as printed (9.54 dB)."""
    for m in re.finditer(r"(?<![\d.−])(\d+(?:\.\d+)?) dB (?:clear of|over)", text):
        shown = float(m.group(1))
        if margin < RULE:
            assert shown < float(T.sig(RULE)), (margin, text)
        else:
            assert shown >= float(T.sig(RULE)), (margin, text)


# --- the number itself ---------------------------------------------------------------------------------------------

def test_the_second_margin_is_gone_from_the_thresholds():
    assert not hasattr(TH, OLD_NAME)
    assert TH.THREE_TIMES_DB == pytest.approx(RULE, abs=1e-12)


def _sources():
    for top in ("dac", "app", "qa403", "scripts"):
        for p in (ROOT / top).rglob("*"):
            if p.suffix in (".py", ".js", ".json", ".md", ".html") and p.is_file():
                yield p
    for p in (ROOT / "docs").glob("*.md"):
        if p.name != "changes.md":           # the history of what earlier versions did is kept as it was written
            yield p
    yield ROOT / "README.md"
    for p in (ROOT / "tests").glob("*.py"):
        if p.name != Path(__file__).name:
            yield p


# a "10 dB" said of this rule: in one sentence with the words of a harmonic limited by the analyzer, or of the
# two-ranges check's margin
_TEN = re.compile(r"\b10(?:\.0)?[ _]d[bB]\b")
_RULE_WORDS = re.compile(r"limited\s+by\s+the\s+analy[sz]er|limited_by_analy[sz]er|two\s+ranges|"
                         r"difference\s+between\s+(?:the\s+two\s+)?ranges|loopback\s+figure", re.I)


def test_neither_the_old_name_nor_a_10_db_of_this_rule_is_left_anywhere():
    left = []
    for p in _sources():
        text = p.read_text(encoding="utf-8", errors="replace")
        if OLD_NAME in text:
            left.append(f"{p.relative_to(ROOT)}: {OLD_NAME}")
        for sentence in re.split(r"(?<=[.;:!?])\s+|\n\s*\n", text):
            if _TEN.search(sentence) and _RULE_WORDS.search(sentence) and len(sentence) < 2000:
                left.append(f"{p.relative_to(ROOT)}: {sentence.strip()[:200]}")
    assert not left, "\n".join(left)


# --- the producer: one rule for the standing and the note ----------------------------------------------------------

@pytest.mark.parametrize("margin", MARGINS)
def test_limited_by_the_analyzer_is_exactly_short_of_verified(margin):
    own = -100.0 - margin
    r = S.judged(Reading(key="h3", label="Harmonic 3", value=-100.0, unit="dBc", channel="L"), own, kind="harmonic")
    limited = S.limited_by_analyzer(-100.0, None, own)
    assert (r.standing.word == "verified") is (margin >= RULE), (margin, r.standing)
    assert limited is (margin < RULE), margin
    assert not (limited and r.standing.word == "verified")
    _shown_ok(r.standing.text, margin)
    # the larger of the difference and the loopback still counts, by the same rule
    assert S.limited_by_analyzer(-100.0, own, -200.0) is (margin < RULE)
    assert S.limited_by_analyzer(-100.0, None, None) is False


def _char(part, dbc):
    """The analyzer's own third harmonic, dbc by channel, at distances either side of the tone's (so its own figure
    at the tone is that one), with the analyzer's other harmonics far under."""
    rng = part.capture.input_range
    tone = max((lf for lf in part.split.lines["L"] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    u = float(rng) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))
    rows = {c: {**{str(h): -200.0 for h in range(2, 41)}, "3": float(dbc[c])} for c in "LR"}
    return Characterisation(harmonics={f"{rng}|{round(max(u - 6.0, 0.0), 3)}": rows,
                                       f"{rng}|{round(u + 16.0, 3)}": rows}).to_json()


@pytest.fixture(scope="module")
def pcm():
    return TA._part("t1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6, a3=1e-4), fs=192000)


@pytest.fixture(scope="module")
def k2_part():
    sig = TC._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    return TC._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig)


@pytest.mark.parametrize("margin", MARGINS)
def test_aes17_s_harmonics_are_noted_limited_only_short_of_the_rule(pcm, margin):
    first = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=_char(pcm, {"L": -200.0, "R": -200.0})))
    val = {c: first.reading("h3", c).value for c in "LR"}
    res = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=_char(pcm, {c: val[c] - margin for c in "LR"})))
    TA._readable(res)
    for c in "LR":
        h = res.reading("h3", c)
        assert h.value == val[c]                                                   # no figure moves
        noted = any(n.startswith(LIMITED_NOTE) for n in h.notes)
        assert (h.standing.word == "verified") is (margin >= RULE), (c, margin, h.standing)
        assert noted is (margin < RULE), (c, margin, h.notes)
        _shown_ok(h.standing.text, margin)


@pytest.mark.parametrize("margin", MARGINS)
def test_the_analyzer_s_own_check_and_the_two_ranges_check_agree_at_every_margin(k2_part, margin):
    base = TC._inp({"t1": k2_part}, analyzer=_char(k2_part, {"L": -200.0, "R": -200.0}))
    harm = {c: meas.run("checks.k2_ranges", base).reading("k2Harmonic:h3:t1", c).value for c in "LR"}
    char = _char(k2_part, {c: harm[c] - margin for c in "LR"})
    k1 = meas.run("checks.k1_analyzer", TC._inp({"t1": k2_part}, analyzer=char))
    k2 = meas.run("checks.k2_ranges", TC._inp({"t1": k2_part}, analyzer=char))
    TC._readable(k1)
    TC._readable(k2)
    record = {"twoRanges": {"t1": R._two_ranges(k2_part, Characterisation.from_json(char))}}
    DA._two_ranges_answers(record, [k2], {"t1": k2_part})
    record = record["twoRanges"]["t1"]
    short = margin < RULE
    for c in "LR":
        h1, h2 = k1.reading("k1H3:t1", c), k2.reading("k2Harmonic:h3:t1", c)
        assert h1.value == pytest.approx(h2.value, abs=1e-9) == harm[c]
        # K1: verified, and noted limited, by the one rule
        assert (h1.standing.word == "verified") is not short, (c, margin, h1.standing)
        assert any(n.startswith(LIMITED_NOTE) for n in h1.notes) is short, (c, margin, h1.notes)
        _shown_ok(h1.standing.text, margin)
        # K2: limited exactly where K1 does not verify, its words on the same side of the rule
        if short:
            assert h2.standing is not None and h2.standing.word == "limited by the analyzer", (c, margin, h2)
            assert f"less than the three-times margin of {T.db(RULE)}" in h2.standing.text, h2.standing.text
            _shown_ok(h2.standing.text, margin)
        else:
            assert h2.standing is None, (c, margin, h2.standing)
            said = next(n for n in h2.notes if "not limited by the analyzer" in n)
            _shown_ok(said, margin)
        # the record's own answer is the check's
        assert record["channels"][c]["harmonics"]["3"]["limitedByAnalyzer"] is short, (c, margin)
    check = k2.checks[0]
    assert check.word == ("cannot tell" if short else "confirmed"), (margin, check)
    if not short:
        assert f"the three-times margin of {T.db(RULE)} or more over" in check.detail, check.detail
    assert "10 dB" not in check.detail


def test_a_margin_printed_beside_the_rule_is_on_its_own_side():
    assert S.shown_margin(RULE) == T.db(RULE) == "9.54 dB"
    assert S.shown_margin(9.541) == "9.53 dB"                    # short of the rule, never printed at it
    assert S.shown_margin(9.535) == "9.53 dB"
    assert S.shown_margin(9.6) == "9.6 dB"
    assert S.shown_margin(-3.0) == T.db(-3.0)
    for m in (9.5, 9.54, 9.5424, 9.5425, 12.0):
        shown = float(S.shown_margin(m).split()[0])
        assert (shown >= float(T.sig(RULE))) is (m >= RULE), m


def test_noise_modulation_prints_its_margin_on_its_own_side():
    from dac.meas import aes17more as AM
    r = Reading(key="noiseModLow:200", label="Noise modulation at 200 Hz", value=1.0, unit="dB", channel="L")
    p = 10 ** ((-110.0 + 9.541) / 10.0)                 # 9.541 dB over the analyzer's −110 dBV: short of the rule
    st = AM._nmod_judged(r, [p, p * 2], [-110.0, -110.0])
    assert st.standing.word == "limited by the analyzer"
    assert "only 9.53 dB clear" in st.standing.text and "9.54 dB clear" not in st.standing.text
    head = AM._nmod_headline(r, [st])
    assert "The smallest clearance is 9.53 dB." in head.standing.text, head.standing.text


def test_the_two_ranges_check_names_no_clause_where_the_loopback_is_missing(k2_part):
    k2 = meas.run("checks.k2_ranges", TC._inp({"t1": k2_part}))
    missing = [k2.checks[0].detail] + [n for r in k2.readings for n in r.notes if "is not shown" in n]
    assert "nothing clears it" in missing[0] and len(missing) > 1
    for text in missing:
        assert not re.search(r"\d+\.\d+ items? \d", text), text
