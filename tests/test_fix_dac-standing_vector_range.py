"""The range beside a verified harmonic [AES17 5.2.11; design 11.2]. A harmonic of the DAC and what adds to it as a
vector (the analyzer's harmonic of the same order, and a DSD stream's own line or its bound) add at a phase nobody
knows, so a harmonic that passes the three-times rule by little is still uncertain by decibels: at the rule its own may
lie 3.52 dB under to 2.50 dB over the figure read; where what adds totals a tenth of the reading, within about 1 dB.

The range is given only where a producer asks for it: a single harmonic, measured and judged against the analyzer's
own harmonic of the same order, that figure measured at its level (not held from another tone). It is given while what
adds to it totals more than a tenth of the reading in amplitude (for one line, less than 20 dB under it). A sum of
bands, sidebands or noise judged as a harmonic (modulation distortion, the power-line products) gets none, and its
standing is as it always was. The standing stays verified, the figure as read, and the range travels in a field of its
own, `vectorRange` / `vector_range`, never in `interval`. A reading no larger than the analyzer's own is a bound alone:
no lower end anywhere, its stored interval included.

Margins tried: 9.50, just under and just over 20 lg 3, 9.8, 10.0, 15, 19.9, 19.96, just under 20 and 20.0 dB. The
range's words are checked against strings written out (each end rounded outward), not against the formatter that makes them.
Simulated DAC and analyzer only; nothing here needs plotting (the window's tiles are tested beside this file)."""
import dataclasses
import json
import math
from pathlib import Path

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TC
from app import dacanalyse as DA
from app import dacviews as DV
from app import present as PR
from dac import capture as CP
from dac import meas
from dac import names as NM
from dac import standing as S
from dac import text as T
from dac import thresholds as TH
from dac.clock import blocks as B
from dac.meas import aes17 as A17
from dac.meas import aes17more as AM
from dac.model import Reading, Standing
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)

ROOT = Path(__file__).resolve().parent.parent
RULE = 20.0 * math.log10(3.0)          # the three-times rule, written out [AES17 5.2.11]
TENTH = 20.0                           # what adds totals a tenth of the reading: 20 dB, for one line
MARGINS = (9.50, RULE - 1e-6, RULE + 1e-6, 9.8, 10.0, 15.0, 19.9, 19.96, TENTH - 1e-6, TENTH)
VERIFIED_WORDS = "verified by the three-times rule"
# the cell's words for a reading of −100 dBc at each margin over the analyzer's own, worked by hand: the DAC's own lies
# between 20 lg(1 − 10^(−m/20)) and 20 lg(1 + 10^(−m/20)) dB of the reading, the low end rounded down and the high end
# up to three figures
CELLS = {RULE + 1e-6: "−100 dBc (verified; between −104 and −97.5 dBc)",
         9.8: "−100 dBc (verified; between −104 and −97.5 dBc)",
         10.0: "−100 dBc (verified; between −104 and −97.6 dBc)",
         15.0: "−100 dBc (verified; between −102 and −98.5 dBc)",
         19.9: "−100 dBc (verified; between −101 and −99.1 dBc)",
         19.96: "−100 dBc (verified; between −101 and −99.1 dBc)",
         TENTH - 1e-6: "−100 dBc (verified; between −101 and −99.1 dBc)"}
SENTENCE_ENDS = {RULE + 1e-6: "lies between −104 dB and −97.5 dB.", 15.0: "lies between −102 dB and −98.5 dB.",
                 19.96: "lies between −101 dB and −99.1 dB."}
SHOWN = {RULE + 1e-6: "9.54 dB clear", 19.96: "19.9 dB clear", TENTH - 1e-6: "19.9 dB clear", 15.0: "15 dB clear"}


def _ranged(margin):
    return RULE <= margin < TENTH


def _h(value=-100.0, key="h3", ch="L"):
    return Reading(key=key, label="Harmonic 3", value=value, unit="dBc", channel=ch)


def _judged(margin, value=-100.0, ranged=True, **kw):
    return S.judged(_h(value), value - margin, kind="harmonic", ranged=ranged, **kw)


# --- the rule and its numbers ----------------------------------------------------------------------------------------

def test_the_rules_are_their_written_figures():
    assert TH.THREE_TIMES_DB == pytest.approx(RULE, abs=1e-12) and TH.VECTOR_RANGE_DB == TENTH
    line = next(ln for ln in open(TH.__file__, encoding="utf-8") if ln.startswith("VECTOR_RANGE_DB"))
    comment = line.split("#", 1)[1]
    assert "tenth" in comment and "3.52 dB under to 2.50 dB over the reading" in comment and "1 dB" in comment
    lo, hi = S.interval(0.0, -TENTH)
    assert -1.0 < lo < 0.0 < hi < 1.0
    lo, hi = S.interval(0.0, -RULE)
    assert lo == pytest.approx(-3.52, abs=0.005) and hi == pytest.approx(2.50, abs=0.005)


def test_a_margin_beside_either_cut_off_prints_on_its_own_side():
    assert S.shown_margin(19.96, (RULE, TENTH)) == "19.9 dB"
    assert S.shown_margin(TENTH - 1e-6, (RULE, TENTH)) == "19.9 dB"
    assert S.shown_margin(TENTH, (RULE, TENTH)) == "20 dB"
    assert S.shown_margin(RULE - 1e-6, (RULE, TENTH)) == "9.53 dB"
    assert S.shown_margin(RULE + 1e-6, (RULE, TENTH)) == "9.54 dB"


# --- the producer ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("margin", MARGINS)
def test_a_verified_harmonic_carries_the_range_while_the_analyzer_s_is_over_a_tenth(margin):
    r = _judged(margin)
    own = -100.0 - margin
    assert r.value == -100.0 and r.bound is None
    if margin < RULE:
        assert r.standing.word == "interval" and r.vector_range is None and r.interval is not None
        return
    assert r.standing.word == "verified" and r.interval is None
    assert r.standing.margin_db == pytest.approx(margin) and r.standing.own_db == own
    assert VERIFIED_WORDS in r.standing.text
    if _ranged(margin):
        lo, hi = S.interval(-100.0, own)
        assert r.vector_range == (lo, hi) and lo < -100.0 < hi
        assert DV.cell(r.to_json()) == CELLS[margin]
        t = r.standing.text
        assert t.count(". ") == 0 and "a harmonic of the analyzer's adds to it at a phase nobody knows" in t, t
        if margin in SENTENCE_ENDS:
            assert t.endswith(SENTENCE_ENDS[margin]), t
        if margin in SHOWN:
            assert t.startswith(SHOWN[margin]), t
    else:
        assert r.vector_range is None
        assert DV.cell(r.to_json()) == "−100 dBc (verified)"
        assert r.standing.text == S.standing(-100.0, own).text
        assert "between" not in r.standing.text and "phase" not in r.standing.text


@pytest.mark.parametrize("margin", MARGINS)
def test_not_asked_for_the_range_the_standing_is_exactly_as_before(margin):
    r = _judged(margin, ranged=False)
    assert r.vector_range is None
    assert r.standing == S.standing(-100.0, -100.0 - margin)
    if margin >= RULE:
        assert r.standing.text == f"{S.shown_margin(margin)} clear of the analyzer's own, {T.db(-100.0 - margin)}: " \
                                  f"verified by the three-times rule."


def test_only_a_single_harmonic_may_ask_for_it():
    with pytest.raises(ValueError):
        S.judged(Reading(key="n", label="Noise", value=-100.0, unit="dBV"), -112.0, kind="noise", ranged=True)


def test_the_aggregates_judged_as_a_harmonic_get_no_range():
    # modulation distortion and the power-line products: sums of bands, sidebands and noise, finished as harmonics
    for clause in ("6.3.6", "6.5.1"):
        r = AM._finish(Reading(key="modDist", label="Modulation distortion", value=-100.0, unit="dB", channel="L"),
                       clause, [], own_db=-112.0, kind="harmonic")
        assert r.standing.word == "verified" and r.vector_range is None
        assert r.standing.text == S.standing(-100.0, -112.0).text
        assert "phase" not in r.standing.text


def test_a_figure_held_from_another_tone_gives_no_range():
    assert CP.measured_at_level({"dbc": -110.0, "heldFromDb": None, "heldNearerTop": False})
    assert not CP.measured_at_level({"dbc": -110.0, "heldFromDb": 8.0, "heldNearerTop": False})   # from a louder one
    assert not CP.measured_at_level({"dbc": -110.0, "heldFromDb": 2.0, "heldNearerTop": True})    # from a quieter one
    assert not CP.measured_at_level(None)
    # a low-frequency second harmonic known only 8 dB under the range, read for a tone 16 dB under: held from a louder
    # tone, still a limit on the analyzer's own, so the clearance stands, but no range
    char = CP.Characterisation(low_freq={"0|8|50": {"L": -110.0}})
    lb = char.loopback(0, 16.0, 2, "L", freq_hz=50.0)
    assert lb["heldFromDb"] == 8.0 and lb["heldNearerTop"] is False
    r = S.judged(_h(-98.0), lb["dbc"], kind="harmonic", ranged=CP.measured_at_level(lb))
    assert r.standing.word == "verified" and r.vector_range is None


@pytest.fixture(scope="module")
def pcm():
    return TA._part("t1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6, a3=1e-4), fs=192000)


def test_the_producers_withhold_the_range_where_the_analyzer_s_figure_was_held(pcm, monkeypatch):
    OM = __import__("importlib").import_module("tests.test_fix_dac-standing_one_margin")
    first = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=OM._char(pcm, {"L": -200.0, "R": -200.0})))
    val = {c: first.reading("h3", c).value for c in "LR"}
    char = OM._char(pcm, {c: val[c] - 12.0 for c in "LR"})
    got = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=char))
    assert all(got.reading("h3", c).vector_range is not None for c in "LR")
    real = A17._Ctx.loopback

    def held_from_louder(self, *a, **k):
        lb = real(self, *a, **k)
        return None if lb is None else dict(lb, heldFromDb=30.0, heldNearerTop=False)
    monkeypatch.setattr(A17._Ctx, "loopback", held_from_louder)
    res = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=char))
    for c in "LR":
        h = res.reading("h3", c)
        assert h.standing.word == "verified" and h.vector_range is None, (c, h.standing)


def test_what_adds_from_the_stream_counts_toward_the_range():
    # the analyzer's own 30 dB under (a thirtieth alone: no range), the stream's own line 10 dB under: together more
    # than a tenth, so the range is given and the sentence names both
    r = _judged(30.0, signal_db=-110.0)
    assert r.standing.word == "verified"
    assert r.vector_range == S.interval(-100.0, -130.0, -110.0)
    assert "a harmonic of the analyzer's and the test signal's own line" in r.standing.text
    assert "phases nobody knows" in r.standing.text
    # a stream line not seen over its floor counts at its bound
    r = _judged(30.0, signal_bound_db=-115.0)
    assert r.standing.word == "verified"
    assert r.vector_range == S.interval(-100.0, -130.0, -115.0, under=(False, False, True))
    # both 30 dB under: 2/31.6 of the reading, under a tenth: no range
    assert _judged(30.0, signal_bound_db=-130.0).vector_range is None
    assert _judged(30.0, signal_db=-130.0).vector_range is None
    # where the stream limits the reading, its interval is given as before, and no range beside it
    lim = _judged(12.0, signal_db=-105.0)
    assert lim.standing.word == "limited by the test signal" and lim.interval is not None and lim.vector_range is None


# --- no lower end under a bound, anywhere ----------------------------------------------------------------------------

def _csv(rj, proc="aes17.thdn"):
    res = _made(rj, proc)
    rows = DV.csv_rows(res)
    head = rows[1]
    return dict(zip(head, next(x for x in rows if len(x) > 2 and x[1] == rj["key"])))


def _made(rj, proc="aes17.thdn"):
    return {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "graph": {"views": {}},
            "dac": {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "clock": {},
                    "sentence": "", "pathsWords": "", "paths": [], "headline": [rj["key"]],
                    "results": [{"procedure": proc, "readings": [rj]}]}}


def test_a_bound_has_no_lower_end_in_the_cell_the_json_or_the_csv():
    b = _judged(-5.0)                                           # 5 dB under the analyzer's own
    assert b.standing.word == "bound" and b.bound == "<" and b.vector_range is None
    assert b.interval[0] == -math.inf and b.interval[1] == b.value
    j = json.loads(json.dumps(b.to_json()))
    assert j["interval"] == [None, b.value] and "vectorRange" not in j
    assert Reading.from_json(j) == b
    assert DV.cell(j) == f"< {T.num(b.value, 'dBc', toward=T.UP)} (a bound)"
    col = _csv(j)
    assert col["interval low"] == "" and col["interval high"] != "" and col["range low"] == ""
    # under the noise beside the analyzer's own: the same
    u = A17.under_noise_bound("h5", "Harmonic 5", "L", 10 ** (-130 / 20), -120.0, [])
    assert u.standing.word == "bound" and u.interval[0] == -math.inf
    assert json.loads(json.dumps(u.to_json()))["interval"][0] is None
    # an older record's interval is read as written
    old = dict(j, interval=[-160.0, b.value])
    assert Reading.from_json(old).interval == (-160.0, b.value)


# --- end to end: the procedures that judge a single harmonic --------------------------------------------------------

@pytest.fixture(scope="module")
def k2_part():
    sig = TC._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    return TC._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig)


@pytest.mark.parametrize("margin", MARGINS)
@pytest.mark.parametrize("proc,key,which", [("aes17.thdn", "h3", "pcm"), ("checks.k1_analyzer", "k1H3:t1", "k2_part")])
def test_the_procedures_give_the_range_and_every_view_prints_it(proc, key, which, margin, request):
    OM = __import__("importlib").import_module("tests.test_fix_dac-standing_one_margin")
    part = request.getfixturevalue(which)
    mod = TA if which == "pcm" else TC
    first = meas.run(proc, mod._inp({"t1": part}, analyzer=OM._char(part, {"L": -200.0, "R": -200.0})))
    val = {c: first.reading(key, c).value for c in "LR"}
    res = meas.run(proc, mod._inp({"t1": part}, analyzer=OM._char(part, {c: val[c] - margin for c in "LR"})))
    for c in "LR":
        r = res.reading(key, c)
        assert r.value == val[c] and r.bound is None                                     # no figure moves
        if _ranged(margin):
            assert r.standing.word == "verified" and r.interval is None
            assert r.vector_range == pytest.approx(S.interval(val[c], r.standing.own_db))
        else:
            assert r.vector_range is None
        _printed(r.to_json(), margin, proc)
    if proc == "checks.k1_analyzer":
        # the check's evidence says what the reading says, its range included
        said = res.checks[0].figures["standingWords"]
        for c in "LR":
            assert said[f"{key}|{c}"] == DV._standing_words(res.reading(key, c).to_json())
            if _ranged(margin):
                assert said[f"{key}|{c}"].startswith("verified; between ")
        rows = NM.rows("own", res.checks[0].figures)["rows"]
        assert [x[2] for x in rows if x[1] in "LR" and x[0] == NM.reading_name(key)] == \
               [said[f"{key}|{c}"] for c in "LR" if f"{key}|{c}" in said]


def _printed(rj, margin, proc):
    """Every place a DAC reading's standing is printed: the record and the report's cell, the notes (the standing's
    sentence), the CSV, the page's "Every reading", and for a figure the page shows as a card (THD+N's harmonics) its
    card and its Detail."""
    unit, v = rj["unit"], rj["value"]
    cell = DV.cell(rj)
    notes = " ".join(DV._notes_of([rj]))
    col = _csv(rj, proc)
    res = _made(rj, proc)
    page = PR.present("thd", {"results": res})
    every = json.dumps(page["record"], ensure_ascii=False)
    fig = next((f for f in page["figures"] if f["id"] == rj["key"]), None) if proc == "aes17.thdn" else None
    word = (rj.get("standing") or {}).get("word")
    if word == "verified" and _ranged(margin):
        lo, hi = rj["vectorRange"]
        ends = cell[cell.index("between"):-1]
        assert cell == f"{T.num(v, unit)} (verified; {ends})" and ends.endswith(" dBc"), cell
        assert S.between(lo, hi) in notes and VERIFIED_WORDS in notes
        assert col["standing"] == "verified" and col["interval low"] == col["interval high"] == ""
        assert float(col["range low"]) == lo and float(col["range high"]) == hi     # full precision
        assert ends in every
        if fig:
            card = fig["per"][rj["channel"] or "LR"]
            assert card["standing"] == "verified" and card["interval"] is None and ends in card["why"]
            assert card["vectorRange"] == [lo, hi]
            assert ends in json.dumps(fig["record"], ensure_ascii=False)
    else:
        assert "vectorRange" not in rj
        assert col["range low"] == col["range high"] == ""
        if word == "verified":
            assert cell == f"{T.num(v, unit)} (verified)", cell
    if word == "verified":
        assert "limited by the analyzer" not in cell


# --- L and R, the headline, the summary --------------------------------------------------------------------------

def _two(ml, mr):
    return [dataclasses.replace(_judged(m), channel=c).to_json() for c, m in (("L", ml), ("R", mr))]


def test_a_range_on_one_channel_is_kept_for_the_figure_and_the_headline():
    rs = _two(25.0, 12.0)                                   # L verified with no range, R verified with one
    assert "vectorRange" not in rs[0] and "vectorRange" in rs[1]
    res = _made(rs[0])
    res["dac"]["results"][0]["readings"] = rs
    page = PR.present("thd", {"results": res})
    fig = next(f for f in page["figures"] if f["id"] == "h3")
    r_ends = DV.cell(rs[1])[DV.cell(rs[1]).index("between"):-1]
    assert fig["standing"] == "verified" and r_ends in fig["why"]
    # both with ranges of their own: each channel's
    rs2 = _two(12.0, 15.0)
    res["dac"]["results"][0]["readings"] = rs2
    fig2 = next(f for f in PR.present("thd", {"results": res})["figures"] if f["id"] == "h3")
    assert fig2["why"].startswith("L: verified; between") and "; R: verified; between" in fig2["why"]
    # the headline: R's sentence (the one with the range), its ends printed once, in the cell
    res["dac"]["results"][0]["readings"] = rs
    text = DV.headline(res)["text"]
    assert text.count(r_ends) == 1, text
    assert "phase nobody knows" in text and text.count("between") == 1, text


def test_the_summary_line_prints_the_range():
    from dac.model import Result
    res = Result(procedure="aes17.thdn")
    res.readings = [_judged(12.0)]
    line = DA._summary([res], ["h3"], "")
    assert DV._standing_words(res.readings[0].to_json()) in line, line


# --- a dash keeps no range ---------------------------------------------------------------------------------------

def test_a_reading_made_a_dash_loses_its_range():
    r = _judged(12.0)
    assert r.vector_range is not None
    g = B.Gate(ok=False, excess_s=1e-7, leakage_dbc=-80.0, reason="the clock's gate", sigma_s=1e-7, predicted_s=1e-9)
    d = g.apply(r)
    assert d.is_dash and d.vector_range is None and "vectorRange" not in d.to_json()


# --- the checks' evidence ------------------------------------------------------------------------------------------

def test_the_two_ranges_evidence_prints_the_difference_as_the_verdict_used_it():
    under = {"dbc": -150.0, "noiseDbc": -140.0, "overNoiseDb": -10.0, "phaseDeg": 0.0}
    seen = {"dbc": -120.0, "noiseDbc": -140.0, "overNoiseDb": 20.0, "phaseDeg": 0.0}
    f = {"channels": {"L": {"harmonics": {"3": {"difference": under}, "2": {"difference": seen}}}}}
    rows = NM.rows("ranges", f)["rows"]
    by = {r[1]: r[2] for r in rows}
    assert by["H2"] == "−120 dBc"
    # its bound, three times its noise (−130.46 dBc), rounded up
    assert by["H3"] == "< −130 dBc", by


def test_the_analyzer_s_own_check_evidence_falls_back_to_the_word_for_older_figures():
    rows = NM.rows("own", {"standings": {"k1H3:t1|L": "verified"}})["rows"]
    assert rows == [[NM.reading_name("k1H3"), "L", "verified"]]


# --- the page's cell guards its range ------------------------------------------------------------------------------

def test_a_malformed_range_is_left_out_of_the_page_s_cell():
    rj = _judged(12.0).to_json()
    for bad in ([None, None], [None], []):
        cell = PR._dac_cell(dict(rj, vectorRange=bad), DV._Levels(_made(rj)), False)
        assert "vectorRange" not in cell
    cell = PR._dac_cell(dict(rj, vectorRange=[None, -99.0]), DV._Levels(_made(rj)), False)
    assert cell["vectorRange"] == [None, -99.0]


# --- the help and the API reference ----------------------------------------------------------------------------------

def test_the_help_and_the_api_reference_say_the_range_and_its_direction():
    import re
    help_ = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    paras = help_["topics"]["dac_standing"]["paras"]
    para = next(p for p in paras if p.startswith("Verified"))
    assert "3.52 dB under to 2.50 dB over the reading" in para and "high or" not in para
    assert "tenth" in para and "20 dB" in para and "about 1 dB" in para and "stream’s own line" in para
    for p in paras:                                     # no clause number anywhere in the topic
        assert not re.search(r"\((?:AES17-2020\s+)?\d+(?:\.\d+)+[a-z]?(?=[);:,])", p), p
        assert not re.search(r"\b\d+\.\d+\.\d+\b", p), p
    api = re.sub(r"\s+", " ", (ROOT / "docs" / "api.md").read_text(encoding="utf-8"))
    i = api.index("also carries `vectorRange`")
    said = api[i - 400:i + 1500]
    assert "full precision" in said and "`range low`" in said and "has no `vectorRange` key" in said
    assert "0.7.0" not in said and "tenth" in said and "modulation distortion" in said
    assert "Under `bound` the `interval` holds the upper end alone" in said
