"""Live blocks whose starts are not evenly spaced [design F4/F5 5]: starts 0, h, h + N, h + 2N (h an eighth of the
block) take a whole block as the median step, so the overlap printed was 0 % and the words "each block its own
capture", where the first two overlap by 87.5 % and the four count as 2.84 averages. The overlap is printed as the
range the neighbouring blocks span, with the effective count and the blocks it is of, by readings.averaging_text and
by the window's QA.averagingText alike."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from app import engine as E
from app import readings
from app import settings as ST
from qa403 import measure as M

FS = 48000
N = 131072
H = N // 8
STARTS = [0, H, H + N, H + 2 * N]
JS = Path(__file__).resolve().parent.parent / "app" / "ui" / "js"


def _pairwise(win, starts):
    # every pair at its own separation, the window's overlap correlation squared (independent of the code under test)
    w = M.window(win, N)
    den = 0.0
    for si in starts:
        for sj in starts:
            d = abs(si - sj)
            den += 0.0 if d >= N else float(np.dot(w[:N - d], w[d:]) / np.dot(w, w)) ** 2
    return len(starts) ** 2 / den


def _live_noise():
    g = ST.validate_patch(ST.defaults(), {"noise": {"fft": N, "avg": 4, "win": "Hann"}})
    rng = np.random.default_rng(7)
    x = {c: 1e-5 * rng.standard_normal(max(STARTS) + N) for c in "LR"}
    arrs = {c: np.stack([x[c][s:s + N] for s in STARTS]) for c in "LR"}
    meta = {"input_range": 0, "fft": N, "avg": 4, "overloaded": False, "block_starts": list(STARTS),
            "block_segments": [0] * 4, "in_wiring": "balanced", "load_ohms": 0.0, "live": True}
    return E.ANALYSE["noise"](E.Raw("noise", FS, arrs, meta), g)


def _js_text(ov, eff, blocks, rng):
    """QA.averagingText as the window runs it: core.js and tiles.js loaded in node with the browser's globals stubbed."""
    script = """
const fs = require('fs'), vm = require('vm');
const [dir, args] = [process.argv[1], JSON.parse(process.argv[2])];
const doc = { addEventListener() {}, querySelector() { return null; }, getElementById() { return null; } };
const win = { addEventListener() {}, document: doc, location: { search: '' }, setTimeout, clearTimeout,
              localStorage: { getItem() { return null; }, setItem() {} } };
win.window = win;
const ctx = Object.assign({ console }, win, { window: win });
vm.createContext(ctx);
for (const f of ['core.js', 'tiles.js']) vm.runInContext(fs.readFileSync(dir + '/' + f, 'utf8'), ctx, { filename: f });
process.stdout.write(ctx.window.QA.averagingText(...args));
"""
    out = subprocess.run(["node", "-e", script, str(JS), json.dumps([ov, eff, blocks, rng])], capture_output=True,
                         text=True, timeout=60, check=True)
    return out.stdout


def test_uneven_starts_print_the_overlap_they_span():
    r = _live_noise()
    want = _pairwise("hann", STARTS)
    assert want == pytest.approx(2.84, abs=0.005)
    assert r["effectiveAverages"] == pytest.approx(want, abs=1e-3) and r["blocksAveraged"] == 4
    row = next(x for x in readings.readings_rows("noise", r, None) if x[0] == readings.AVERAGING_LABEL)
    assert row[1] == "0–87.5 %: 2.84 averages in effect, of 4 blocks"
    assert "each block its own capture" not in row[1]
    assert r.get("overlapRangePct") == [0.0, 87.5]
    if shutil.which("node") is None:
        pytest.skip("node is not installed: the window's formatter is not run")
    js = _js_text(r["overlapPct"], r["effectiveAverages"], r["blocksAveraged"], r["overlapRangePct"])
    assert js == "0–87.5 %: 2.84 averages in effect, of 4 blocks"


def test_even_starts_print_as_before():
    starts = [i * H for i in range(8)]
    sp = M.average_spectra([np.random.default_rng(i).standard_normal(N // 16) for i in range(8)], FS, "hann")
    E.effective_averages(sp, [s // 16 for s in starts], [0] * 8)
    fig = E.averaging_figures(sp, 8)
    assert "overlapRangePct" not in fig and fig["overlapPct"] == 87.5
    assert readings.averaging_text(fig["overlapPct"], fig["effectiveAverages"], 8).startswith("87.5 %: ")
