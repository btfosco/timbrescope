"""[design F4/F5 5]: a part's points state the averages each reading rests on. On a short record the low-pass band sums
from 20 Hz (THD+N, dynamic range, idle noise) read the remainder in a longer block than the default [AES17 5.2.5]; the
points carry that block as "lowpassBlock". The report's "Points of <part>" row and the window's averaging line give it in
words, once (not again as the K1 or K5 check's own block), and never as a raw name and value.

A half-second record at 192 kHz (96000 samples): default block 16384, low-pass block 32768. Simulated data only; no
analyzer, no DAC, no audio device."""
import json
import os
import re
from types import SimpleNamespace

import numpy as np
import pytest

from app import dacanalyse as DA
from app import dacviews as V
from dac.meas import checks as K

FS = 192000
N = FS // 2


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = str(tmp_path_factory.mktemp("native"))
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _points():
    """The points of a part t1 as app.dacanalyse writes them, with K1 and K5 naming the low-pass block they read and
    another procedure a block of its own."""
    z = np.zeros(N)
    p = SimpleNamespace(split=SimpleNamespace(remainder={"L": z, "R": z}), grid=SimpleNamespace(fs=FS))
    e = DA._remainder_points(p)
    assert e["remainderPoints"] == 16384 and e["lowpassBlock"]["remainderPoints"] == 32768, e
    results = []
    for proc in ("checks.k1_analyzer", "checks.k5_chain"):
        blocks = {}
        for ch in "LR":
            K._note_lowpass_block(blocks, "t1", p, ch)
        results.append(SimpleNamespace(procedure=proc, record={"remainderBlocks": blocks}))
    results.append(SimpleNamespace(procedure="aes17more.mod_dist", record={"remainderBlocks": {"t1": {"L": [65536]}}}))
    points = {"t1": e}
    DA._own_blocks(results, {"t1": p}, points)
    assert {o["procedure"] for o in e["ownBlocks"]} == {"checks.k1_analyzer", "checks.k5_chain", "aes17more.mod_dist"}
    return json.loads(json.dumps(points))


def _res(points):
    return {"generic": "dac", "summary": "", "checks": [], "channels": {}, "graph": {"views": {}},
            "dac": {"record": {"points": points}, "paths": [], "headline": [], "results": [], "clock": {},
                    "sentence": ""}}


def test_the_report_s_points_row_says_the_low_pass_block_once_in_words():
    points = _points()
    e = points["t1"]
    rows = {r[0]: r[1] for r in V.readings_rows(_res(points))}
    row = rows["Points of t1"]
    lp = V._averaging_words(e["lowpassBlock"])
    assert f"remainder through the 20 Hz low-pass: {lp}" in row, row
    assert row.count("32768 points") == 1, row                            # said once: not again as K1's or K5's own
    assert "in longer blocks: " + V._averaging_words(e["ownBlocks"][0]) in row, row     # another procedure's stays
    assert "lowpassBlock" not in row and "lowpass block" not in row.lower() and "remainderPoints" not in row, row
    # a long record (no low-pass block of its own) prints nothing for it
    e2 = dict(e, lowpassBlock=None, ownBlocks=[])
    row2 = {r[0]: r[1] for r in V.readings_rows(_res({"t1": e2}))}["Points of t1"]
    assert "low-pass" not in row2 and "lowpass" not in row2.lower(), row2


def test_the_window_s_averaging_line_says_the_low_pass_block_once_in_words(tmp_path):
    from test_window_js import window_js       # skips off macOS
    points = _points()
    e = points["t1"]
    ans = window_js(tmp_path, "QA.S.results.dac = { results: " + json.dumps(_res(points)) + " };"
                    " return { html: QA.tiles('dac'), words: QA.dacAveragingWords(" + json.dumps(e["lowpassBlock"]) + ") };",
                    {"settings": {"dac": {}}, "view": {"page": "dac"}}, {})
    foot = re.search(r'dac-averaging"><span class="muted">(.*?)</span>', ans["html"])
    assert foot, ans["html"][-2000:]
    foot = foot.group(1).replace("&amp;", "&")
    assert ans["words"] == V._averaging_words(e["lowpassBlock"])
    assert "through the 20 Hz low-pass: " + ans["words"] + " (t1)" in foot, foot
    assert foot.count("32768 points") == 1, foot
    assert "Modulation distortion (clause 6.3.6) in longer blocks" in foot, foot
