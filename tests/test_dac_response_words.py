"""What the page, its table, the report and the result say where a figure is the measurement's own and not the device's, what
the floor holds with one sweep and with more, and what one sweep cannot tell. The recordings are the file route's own
(tests/test_dac_response_run.py), of the simulated DAC, whose filter is as sharp as the band that is read: a wire."""
import json
from pathlib import Path

import pytest

from app import dacanalyse as DA
from app import dacviews as DV
from app import present as PR
from dac import names as NM
from dac.meas import response as MR

import test_dac_response_run as RUN

M = "impulse"
_native_dir = RUN._native_dir
OWN = "the measurement's own limit"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    out = {}
    for n in (1, 2):
        s = RUN.settings({"levels": "-40, -60", "sweeps": n})
        raw, _ = RUN.acquired(tmp_path_factory.mktemp(f"n{n}"), s)
        res = DA.analyse(raw, s)
        out[n] = res, PR.present(M, {"results": res, "settings": s, "measurement": M})
    return out


def test_a_time_a_wire_reads_too_is_a_bound_with_its_reason_wherever_it_stands(runs):
    res, page = runs[1]
    for t in res["dac"]["record"]["response"]["channels"]["L"]["times"]:
        for side in ("before", "after"):
            assert t[side + "Ms"] is None and t[side + "Code"] == "analysisLimited", (t["levelDb"], side)
            assert t[side + "AtMostMs"] >= t["own" + side.capitalize() + "Ms"] > 0
    ring = next(t for t in page["tables"] if t["id"] == "ringing")
    for row in ring["rows"]:
        for cell in row[1:5]:
            assert cell.startswith("≤ ") and cell.endswith(f" ms ({OWN})"), cell
    for f in page["figures"]:
        if f["id"].startswith(("ringBefore", "ringAfter")):
            (said,) = f["per"].values()           # (both channels read alike: one figure for the two)
            assert said["text"].startswith("≤") and said["where"] == OWN
    said = RUN.reading(res, "ringAfter:-60")
    assert said["bound"] == "<" and DV.cell(said).startswith("≤ ") and OWN in DV.cell(said)


@pytest.mark.parametrize("sweeps,has,not_has", [(1, "Noise that appears only while the sweep plays is not in it", "differs from sweep to sweep"),
                                                (2, "differs from sweep to sweep", "is not in it")])
def test_the_floor_s_line_says_what_was_measured(runs, sweeps, has, not_has):
    res, page = runs[sweeps]
    note = next(k for k in res["graph"]["views"]["envelope"]["marks"] if k["id"] == "envelopeFloor")["note"]
    assert has in note and not_has not in note
    said = " ".join(RUN.reading(res, "envelopeFloor")["notes"])
    assert has.lower() in said.lower() and not_has not in said
    ring = next(t for t in page["tables"] if t["id"] == "ringing")
    assert (("two or more sweeps measure that too" in ring["note"]) == (sweeps == 1))
    c = res["dac"]["record"]["response"]["channels"]["L"]
    assert (c["floorSweepsDb"] is None) == (sweeps == 1)
    assert c["floorDb"] == max(v for v in (c["floorSilencesDb"], c["floorSweepsDb"]) if v is not None)


def test_the_reasons_say_what_to_do():
    for word, code, want in (("cannot tell", "ends-early", "Sweep averages"), ("failed", "timing-step", "clock")):
        assert want in NM.describe("continuity", word, code)["do"]


@pytest.mark.parametrize("line", [n for n in vars(MR) if n.endswith("_WORDS")])
def test_the_page_changes_no_word_inside_a_line_of_stream_continuity(line):
    """The page puts "inconclusive" for a verdict's "cannot tell"; inside a sentence that leaves no sentence."""
    text = getattr(MR, line)
    assert NM.said_words(text) == text


def test_the_help_and_the_api_document_say_the_same():
    text = json.dumps(json.loads((ROOT / "app/ui/help.json").read_text(encoding="utf-8")), ensure_ascii=False).replace("’", "'")
    api = " ".join((ROOT / "docs/api.md").read_text(encoding="utf-8").split())
    for one in (OWN, "noise that appears only while the sweep plays is not in it"):
        assert one in text and one in api, one
    for one in ("analysisLimited", "timing-step", "ends-early", "floorSweepsDb", "stepCode"):
        assert one in api, one
    assert "actually reached" not in text + api
