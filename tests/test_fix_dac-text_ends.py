"""The rest of [design 11.2; design errata E20] for bounds and interval ends: the standing's own sentence gives the
same limits as the reading's cell (a "below" figure rounds up, an interval's lower end down and its upper end up), the
DAC page's "under the ladder's lowest step" L1 rounds up, and a finite figure of any size prints without an error."""
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from app import dacviews as DV
from dac import standing as S
from dac import text as T
from dac.model import Reading


def _fig(t):
    return float(t.replace("−", "-"))


PAIRS = [(-116.70, -116.70), (-117.3, -116.70), (-114.0, -116.70), (-112.3, -113.95), (-100.04, -101.2),
         (-60.0, -60.0), (-108.7, -110.2)]


def test_the_standing_s_bound_and_interval_hold_the_figures_they_stand_for():
    for reading, own in PAIRS:
        st = S.standing(reading, own)
        lo, hi = S.interval(reading, own)
        if st.word == "bound":
            got = _fig(re.search(r"is below (\S+) dB", st.text).group(1))
            assert got >= hi, (reading, own, st.text)
        else:
            assert st.word == "interval", (reading, own, st.word)
            a, b = re.search(r"between (\S+) dB and (\S+) dB", st.text).groups()
            assert _fig(a) <= lo and _fig(b) >= hi, (reading, own, st.text)
    # the sum of two equal amplitudes at -116.70 is -110.68: below -110, never "below -111"
    assert "below −110 dB, the sum" in S.standing(-116.70, -116.70).text
    assert "between −126 dB and −109 dB" in S.standing(-114.0, -116.70).text


def test_noise_holding_the_analyzer_s_harmonics_is_below_the_sum_rounded_up():
    st = S.standing(-111.5, -112.0, kind="noise", coherent_db=-120.6)
    hi = 20 * __import__("math").log10(10 ** (-111.5 / 20) + 10 ** (-120.6 / 20))
    got = _fig(re.search(r"the DAC's is below (\S+) dB", st.text).group(1))
    assert got >= hi and st.word == "limited by the analyzer", st.text


def test_the_headline_gives_one_limit_for_a_bound_in_its_cell_and_its_standing():
    r = S.judged(Reading("thd", "Harmonic", -116.70, "dBc", channel=""), -116.70)
    res = {"dac": {"headline": ["thd"], "results": [{"readings": [r]}]}}
    text = DV.headline(res)["text"]
    cell = re.search(r"< (\S+) dBc", text).group(1)
    said = re.search(r"is below (\S+) dB", text).group(1)
    assert cell == said == "−110", text


@pytest.mark.parametrize("v", [1e25, 1e30, -1e30, 1e300, 1.7976931348623157e308])
def test_a_figure_of_any_size_prints_without_an_error(v):
    assert T.num(v, "dB").replace("−", "-").rstrip(" dB").lstrip("-").startswith("1")
    assert T.bound("<", v, "dBc").startswith("< ")
    assert T.num(v, "dB") == T.num(v, "dB")
    assert float(T.sig(v, step=0.001).replace("−", "-")) == pytest.approx(float(f"{v:.3g}"))


# ---- the window ------------------------------------------------------------------------------------------------------

pytest.importorskip("matplotlib")
if sys.platform != "darwin" or not shutil.which("osascript"):
    pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)", allow_module_level=True)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import app, _plant, _tiles, _rows, BODY_DAC  # noqa: E402,F401
from test_window_js import window_js  # noqa: E402


def test_l1_under_the_ladder_s_lowest_step_is_a_bound_rounded_up(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["record"].update(l1Dbfs=None, l1UnderDbfs=-20.06, l2V=None, l2VByChannel={})
    res["dac"].update(l1Dbfs=None, l2V=None)
    body = "QA.S.results.dac = { runId: 'r0009', results: " + json.dumps(res) + " };" + BODY_DAC
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ans["errors"] == []
    by = {key: _rows(t) for key, label, t in _tiles(ans["extra"])}
    assert by["dac_l1"] == [("<−20", "dBFS", "under the ladder’s lowest step")]
