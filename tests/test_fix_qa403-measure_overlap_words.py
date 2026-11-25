"""The recommended overlap is Heinzel's compromise between amplitude flatness, overlap correlation and computation
[Heinzel 2002, section 10, pp. 18-20], not a point past which more overlap cannot steady an average: for the same
record of 8192-sample Hann blocks, 75 % overlap gives more averages in effect than 50 %."""
import json
import re
from pathlib import Path

from dac import text as W
from qa403 import measure as M

ROOT = Path(__file__).resolve().parents[1]
N = 8192
RECORD = 8 * N
NO_GAIN = re.compile(r"no steadier|no longer buys|no longer lowers|cannot steady|can't steady", re.I)


def _effective(overlap):
    w = M._applied("hann", N)[0]
    hop = M.overlap_hop(N, overlap)
    blocks = (RECORD - N) // hop + 1
    return blocks, M.effective_averages_of(w, hop, blocks)


def test_more_overlap_still_steadies_a_hann_average():
    assert M.recommended_overlap("hann", N) == 0.5
    b50, e50 = _effective(0.5)
    b75, e75 = _effective(0.75)
    assert (b50, b75) == (15, 29)
    assert round(e50, 2) == 14.26 and round(e75, 2) == 15.34 and e75 > e50


def _descriptions():
    src = Path(M.__file__).read_text(encoding="utf-8")
    code = src[src.index("# Overlap [design F4/F5 5]"):src.index("_OVERLAPS: dict = {}")]
    help_ = " ".join(json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
                     ["overlap_figures"]["paras"])
    return {"code": code, "help": help_}


def test_no_description_says_more_overlap_cannot_steady_an_average():
    for where, text in _descriptions().items():
        flat = " ".join(text.split())
        assert not NO_GAIN.search(flat), where
        assert re.search(r"flatness|weight", flat) and "correlat" in flat and "comput" in flat, where


def test_the_help_s_example_is_the_code_s():
    help_ = _descriptions()["help"]
    b50, e50 = _effective(0.5)
    b75, e75 = _effective(0.75)
    assert f"{b50} blocks at 50 %, {W.sig(e50, 3)} averages in effect" in help_
    assert f"{b75} at 75 %, {W.sig(e75, 3)}" in help_
