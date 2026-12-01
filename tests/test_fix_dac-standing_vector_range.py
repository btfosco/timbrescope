"""The range beside a verified harmonic [AES17 5.2.11; design 11.2]. A harmonic of the DAC and the same harmonic of the
analyzer add as vectors at a phase nobody knows, so a harmonic that passes the three-times rule by little is still
uncertain by decibels: at the rule, from about 3.5 dB under to 2.5 dB over the figure read; at 20 dB over, under 1 dB.
Beside every verified harmonic less than VECTOR_RANGE_DB (20 dB) over the analyzer's own, the program gives the range
the DAC's own lies in (dac.standing.interval: the difference and the sum of the two amplitudes), each end rounded
outward as an interval's are. The standing stays verified, the figure stays as read, and nothing is given at 20 dB or
more, nor where the analyzer's own harmonic is not known or known only as a bound.

The range travels in a field of its own, `vectorRange` (JSON) / `vector_range` (Python), never in `interval`: every
existing reader takes `interval` as an interval standing (the report's and the window's words, the CSV's interval
columns, the API's documented meaning), and a verified reading must never be read as one. A reading without it writes
no such key, so a run saved before it reads back as it was.

Margins tried: 9.50, just under and just over 9.5424, 9.8, 10.0, 15, 19.9 and 20.0 dB over the analyzer's own harmonic,
in the producer (dac.standing.judged; AES17 THD+N's harmonics and the analyzer's own check, end to end) and in every
place a standing is printed: the record and the report (app.dacviews.cell and the standing's sentence), the CSV, the
page's cards and Detail (app.present), the tiles, the API's result. Simulated DAC and analyzer only."""
import importlib
import json
import math
import re
from pathlib import Path

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TC
from app import dacviews as DV
from app import present as PR
from dac import meas
from dac import standing as S
from dac import text as T
from dac import thresholds as TH
from dac.model import Reading, Standing
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)

OM = importlib.import_module("tests.test_fix_dac-standing_one_margin")
ROOT = Path(__file__).resolve().parent.parent
RULE = TH.THREE_TIMES_DB
MARGINS = OM.MARGINS
VERIFIED_WORDS = "verified by the three-times rule"


def _ranged(margin):
    return RULE <= margin < TH.VECTOR_RANGE_DB


def word_of(rj):
    return (rj.get("standing") or {}).get("word")


def _ends_words(lo, hi, unit="dBc"):
    """The range as the cell prints it: each end rounded outward, the unit once, at the end."""
    return f"between {T.sig(lo, step=T.step_for(unit), toward=T.DOWN)} and {T.num(hi, unit, toward=T.UP)}"


def _judged(margin, value=-100.0, **kw):
    return S.judged(Reading(key="h3", label="Harmonic 3", value=value, unit="dBc", channel="L"), value - margin,
                    kind="harmonic", **kw)


# --- the rule and its number -----------------------------------------------------------------------------------------

def test_the_20_db_is_a_named_threshold_with_its_reason():
    assert TH.VECTOR_RANGE_DB == 20.0
    line = next(ln for ln in open(TH.__file__, encoding="utf-8") if ln.startswith("VECTOR_RANGE_DB"))
    assert "1 dB" in line.split("#", 1)[1]
    # at that margin the DAC's own harmonic is within 1 dB of the reading either way
    lo, hi = S.interval(0.0, -TH.VECTOR_RANGE_DB)
    assert -1.0 < lo < 0.0 < hi < 1.0
    # at the rule itself: about 3.5 dB under to 2.5 dB over
    lo, hi = S.interval(0.0, -RULE)
    assert lo == pytest.approx(-3.52, abs=0.005) and hi == pytest.approx(2.50, abs=0.005)


# --- the producer ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("margin", MARGINS)
def test_a_verified_harmonic_under_20_db_over_carries_the_range(margin):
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
        assert r.vector_range == (lo, hi)
        assert lo < -100.0 < hi and math.isfinite(lo)
        # one sentence: verified by the rule, and the range the DAC's own lies in, its ends rounded outward
        assert r.standing.text.count(". ") == 0 and r.standing.text.endswith(".")
        assert "phase" in r.standing.text and S.between(lo, hi) in r.standing.text, r.standing.text
    else:
        assert r.vector_range is None
        assert "between" not in r.standing.text and "phase" not in r.standing.text


def test_no_range_where_the_analyzer_s_own_is_not_known_or_for_noise():
    assert S.judged(Reading(key="h3", label="H3", value=-100.0, unit="dBc"), None, kind="harmonic").vector_range is None
    noise = S.judged(Reading(key="n", label="Noise", value=-100.0, unit="dBV"), -112.0, kind="noise")
    assert noise.standing.word == "verified" and noise.vector_range is None
    # a reading no larger than the analyzer's own stays a bound alone, as before
    b = _judged(-2.0)
    assert b.standing.word == "bound" and b.bound == "<" and b.vector_range is None


def test_the_test_signal_s_own_line_is_in_the_range_where_it_is_clear():
    # the signal's own line 40 dB under the reading: the signal limits nothing, but its line adds as a vector too
    r = _judged(12.0, signal_db=-140.0)
    assert r.standing.word == "verified"
    assert r.vector_range == S.interval(-100.0, -112.0, -140.0)
    assert "test signal" in r.standing.text
    # where the signal limits the reading, its interval is given as before, and no range beside it
    lim = _judged(12.0, signal_db=-105.0)
    assert lim.standing.word == "limited by the test signal" and lim.interval is not None and lim.vector_range is None


def test_the_api_field_is_its_own_and_a_reading_without_it_reads_back_as_it_was():
    r = _judged(12.0)
    j = r.to_json()
    assert j["interval"] is None and j["vectorRange"] == [r.vector_range[0], r.vector_range[1]]
    assert Reading.from_json(json.loads(json.dumps(j))) == r
    # a run saved by 0.7.0 or earlier: no such key, and none written back
    old = dict(j, standing=dict(j["standing"], text="12 dB clear of the analyzer's own, −112 dB: verified by the "
                                                       "three-times rule."))
    old.pop("vectorRange")
    back = Reading.from_json(old)
    assert back.vector_range is None and back.to_json() == old
    assert "vectorRange" not in _judged(25.0).to_json()


# --- end to end: the procedures that judge a harmonic --------------------------------------------------------------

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


def _at_margin(proc, inp, part, key, margin):
    first = meas.run(proc, inp(part, OM._char(part, {"L": -200.0, "R": -200.0})))
    val = {c: first.reading(key, c).value for c in "LR"}
    return val, meas.run(proc, inp(part, OM._char(part, {c: val[c] - margin for c in "LR"})))


@pytest.mark.parametrize("margin", MARGINS)
@pytest.mark.parametrize("proc,key,which", [("aes17.thdn", "h3", "pcm"), ("checks.k1_analyzer", "k1H3:t1", "k2_part")])
def test_the_procedures_give_the_range_and_every_view_prints_it(proc, key, which, margin, request):
    part = request.getfixturevalue(which)
    mod = TA if which == "pcm" else TC
    inp = lambda p, a: mod._inp({"t1": p}, analyzer=a)  # noqa: E731
    val, res = _at_margin(proc, inp, part, key, margin)
    for c in "LR":
        r = res.reading(key, c)
        assert r.value == val[c] and r.bound is None                                     # no figure moves
        own = val[c] - margin
        if _ranged(margin):
            assert r.standing.word == "verified" and r.interval is None
            assert r.vector_range == pytest.approx(S.interval(val[c], r.standing.own_db))
            assert r.standing.own_db == pytest.approx(own, abs=1e-9)
        else:
            assert r.vector_range is None
        _printed(r.to_json(), margin, proc)


def _printed(rj, margin, proc):
    """Every place a DAC reading's standing is printed: the record and the report's cell, the notes (the standing's
    sentence), the CSV, the page's "Every reading", and for a figure the page shows as a card (THD+N's harmonics) its
    card and its Detail."""
    unit, v = rj["unit"], rj["value"]
    cell = DV.cell(rj)
    notes = " ".join(DV._notes_of([rj]))
    res = {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "graph": {"views": {}},
           "dac": {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "clock": {},
                   "sentence": "", "pathsWords": "", "paths": [], "headline": [rj["key"]],
                   "results": [{"procedure": proc, "readings": [rj]}]}}
    head = DV.csv_rows(res)[1]
    row = next(x for x in DV.csv_rows(res) if len(x) > 2 and x[1] == rj["key"])
    col = dict(zip(head, row))
    page = PR.present("thd", {"results": res})
    every = json.dumps(page["record"], ensure_ascii=False)
    fig = next((f for f in page["figures"] if f["id"] == rj["key"]), None) if proc == "aes17.thdn" else None
    card = fig["per"][rj["channel"] or "LR"] if fig else {"why": "", "standing": word_of(rj), "interval": None}
    detail = json.dumps(fig["record"], ensure_ascii=False) if fig else every
    word = rj["standing"]["word"]
    if word == "verified" and _ranged(margin):
        lo, hi = rj["vectorRange"]
        ends = _ends_words(lo, hi, unit)
        assert cell == f"{T.num(v, unit)} (verified; {ends})", cell
        assert S.between(lo, hi) in notes and VERIFIED_WORDS in notes
        assert col["standing"] == "verified" and col["interval low"] == col["interval high"] == ""
        assert float(col["range low"]) == lo and float(col["range high"]) == hi
        assert ends in every and S.between(lo, hi) in every
        if fig:
            assert card["standing"] == "verified" and card["interval"] is None and ends in card["why"]
            assert card["vectorRange"] == [lo, hi]
            assert ends in detail and S.between(lo, hi) in detail
    else:
        assert "vectorRange" not in rj
        assert col["range low"] == col["range high"] == ""
        assert "vectorRange" not in card
        if word == "verified":
            assert cell == f"{T.num(v, unit)} (verified)", cell
    # never a claim the reading can't bear: no "limited by the analyzer" beside a verified figure
    if word == "verified":
        assert "limited by the analyzer" not in cell and "limited by the analyzer" not in card["why"]


# --- the window's tiles ----------------------------------------------------------------------------------------------

pytest.importorskip("matplotlib")
from test_dac_window_pages import app, _made, _rd, _tiles_against_cells  # noqa: E402,F401


def test_the_window_s_tiles_print_the_range_as_the_record_does(app):
    c, ctl, tmp = app
    rs = []
    for i, m in enumerate((RULE + 1e-6, 15.0, 20.0)):
        r = _judged(m).to_json()
        rs.append(_rd(f"h{i + 2}", r["value"], "dBc", "verified", "L",
                      **({"vectorRange": r["vectorRange"]} if "vectorRange" in r else {})))
    rows = {(k, ch): row for k, ch, row in _tiles_against_cells(c, ctl, tmp, _made(rs))}
    lo, hi = S.interval(-100.0, -100.0 - (RULE + 1e-6))
    assert rows[("h2", "L")]["sub"] == "verified; " + _ends_words(lo, hi)
    assert rows[("h4", "L")]["sub"] == "verified"


# --- the help and the API reference ----------------------------------------------------------------------------------

def test_the_help_and_the_api_reference_say_the_range():
    help_ = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    para = next(p for p in help_["topics"]["dac_standing"]["paras"] if p.startswith("Verified"))
    assert "20 dB" in para and "phase" in para and "between" in para
    assert not re.search(r"\(\d+(?:\.\d+)+\)", para.split("Verified", 1)[1].split("An interval")[0])
    api = (ROOT / "docs" / "api.md").read_text(encoding="utf-8")
    i = api.index("carries `vectorRange`")
    said = re.sub(r"\s+", " ", api[i - 300:i + 900])
    assert "20 dB" in said and "stays `verified`" in said and "`interval` stays null" in said
