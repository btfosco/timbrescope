"""Crosstalk by direction, the same figure under the same direction everywhere it is shown, on both sources: crosstalk
made plainly unequal (L→R, the left driven and heard on the right, at −60 dB; R→L at −100 dB) and read back from the
cards, the step table, the record's columns, the CSV, the report's table heads and picture, and the graph's model and
legend as the window draws them. A DAC's reading is the channel that heard it (dac.meas.aes17: "Crosstalk into L" is
R driven, R→L); the analyzer's own sweep keys its directions LR and RL. Before 0.11.0 the window's legend named a DAC's
"into L" series L→R."""
from __future__ import annotations

import copy
import csv
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_present_sweeps import rec  # noqa: E402

LR_DB, RL_DB = -60.0, -100.0                 # L→R (heard on R) loud, R→L (heard on L) quiet


def unequal_dac() -> dict:
    """The converter crosstalk run with each reading set by the channel that heard it: R (L→R) −60 dB, L (R→L) −100 dB,
    its graph's series drawn from the same readings."""
    r = copy.deepcopy(rec("dx_xtalk"))
    res = r["results"]
    by = {"L": {}, "R": {}}
    for p in res["dac"]["results"]:
        for x in p["readings"]:
            k = str(x.get("key") or "")
            if k.split(":")[0] in ("crosstalk", "crosstalkBand", "crosstalkFull") and x.get("channel") in ("L", "R"):
                x.update(value=LR_DB if x["channel"] == "R" else RL_DB, bound=None)
                if k.startswith("crosstalk:"):
                    by[x["channel"]][float(k.split(":")[1])] = x["value"]
    for s in res["graph"]["views"]["crosstalk"]["series"]:
        xs = sorted(by[s["channel"]])
        s.update(x=xs, y=[by[s["channel"]][f] for f in xs])
    res["channels"] = {"L": {"crosstalk": RL_DB}, "R": {"crosstalk": LR_DB}}
    return r


def unequal_analogue() -> dict:
    r = copy.deepcopy(rec("aw_xtalk"))
    for d, v in (("LR", LR_DB), ("RL", RL_DB)):
        X = r["results"]["directions"][d]
        X["db"] = [v for _ in X["f"]]
        X["bound"] = [None for _ in X["f"]]
        X["dp"] = [1 for _ in X["f"]]
        X["worst"] = {"hz": X["f"][3], "db": v, "bound": False, "dp": 1}
        for k in ("at1k", "at10k", "at20k", "atLo", "atHi"):
            if X.get(k):
                X[k] = {"hz": X[k]["hz"], "db": v, "floor": None, "dp": 1}
    r["results"]["channels"]["L"]["worst"], r["results"]["channels"]["R"]["worst"] = LR_DB, RL_DB
    return r


def _num(s) -> float:
    m = re.search(r"[−-]?\d+(?:\.\d+)?", str(s))
    return float(m.group(0).replace("−", "-")) if m else float("nan")


def _present(r):
    from app import present as PR
    return PR.present("xtalk", {"results": r["results"], "verdict": r.get("verdict"), "runId": "r0001", "own": None})


@pytest.mark.parametrize("make", [unequal_dac, unequal_analogue], ids=["dac", "analogue"])
def test_the_cards_and_the_step_table_put_each_figure_under_its_direction(make):
    r = make()
    p = _present(r)
    worst = next(f for f in p["figures"] if f["id"] == "worst")
    assert round(_num(worst["per"]["L→R"]["text"])) == LR_DB and round(_num(worst["per"]["R→L"]["text"])) == RL_DB, worst["per"]
    t = p["steps"]
    col = {}
    at = 0
    for g, n in t["top"]:                                 # the first column of each direction's group
        for j in range(n):
            h = t["head"][at + j]
            if h in ("L→R", "R→L") and g.startswith("Crosstalk"):
                col.setdefault(h, at + j)
            elif g.startswith("L→R") or g.startswith("R→L"):
                col.setdefault(g[:3], at)
        at += n
    vals = {d: [_num(row[i]) for row in t["rows"] if row[i] not in ("—", "–", "")] for d, i in col.items()}
    assert vals["L→R"] and all(round(v) == LR_DB for v in vals["L→R"]), vals
    assert vals["R→L"] and all(round(v) == RL_DB for v in vals["R→L"]), vals


@pytest.mark.parametrize("make", [unequal_dac, unequal_analogue], ids=["dac", "analogue"])
def test_the_csv_names_each_column_by_its_direction(make, tmp_path):
    from app import readings as RD
    r = make()
    r.setdefault("id", "r0001")
    f = tmp_path / "x.csv"
    RD.write_csv(f, "xtalk", r)
    rows = list(csv.reader(f.open(encoding="utf-8")))
    head = next(x for x in rows if x and x[0] == "reading")
    if r["results"].get("generic"):
        assert head[1:] == ["R→L, heard on L", "L→R, heard on R"]
        cross = next(x for x in rows if x and x[0].startswith("Crosstalk"))
        assert round(_num(cross[1])) == RL_DB and round(_num(cross[2])) == LR_DB, cross
    else:
        series = next(x for x in rows if x and x[0] == "frequency Hz")
        assert series[1] == "L→R dB" and series[3] == "R→L dB"
        first = rows[rows.index(series) + 1]
        assert round(float(first[1])) == LR_DB and round(float(first[3])) == RL_DB, first


def test_the_report_names_a_dac_crosstalk_column_and_trace_by_its_direction():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import dacviews as DV
    from app import plots as P
    from app import report as RP
    r = unequal_dac()
    assert RP.reading_heads("xtalk", r["results"]) == ("Reading", "R→L, heard on L", "L→R, heard on R")
    assert RP.reading_heads("xtalk", unequal_analogue()["results"]) == ("Reading", "L", "R")
    fig, ax = plt.subplots()
    try:
        DV.draw(ax, r["results"], "crosstalk")
        lines = {ln.get_label(): ln for ln in ax.get_lines() if not ln.get_label().startswith("_")}
        lr = next(v for k, v in lines.items() if k.startswith("L→R"))
        rl = next(v for k, v in lines.items() if k.startswith("R→L"))
        assert all(round(y) == LR_DB for y in lr.get_ydata()) and all(round(y) == RL_DB for y in rl.get_ydata())
        # L→R in the left channel's colour, as the window draws it
        assert matplotlib.colors.to_hex(lr.get_color()) == matplotlib.colors.to_hex(P.THEMES["light"]["L"]) or \
            matplotlib.colors.to_hex(lr.get_color()) != matplotlib.colors.to_hex(rl.get_color())
        ax.clear()
        DV.draw(ax, r["results"], "crosstalk", channels="L")        # the window's L button: L→R alone
        shown = [ln.get_label() for ln in ax.get_lines() if not ln.get_label().startswith("_")]
        assert shown and all(x.startswith("L→R") for x in shown), shown
    finally:
        plt.close(fig)


# -- the graph and the record's columns, as the window draws them ------------------------------------------------------

from browser import Browser, need_browser  # noqa: E402

MODEL = r"""
(function () {
  QA.graph.render('xtalk');
  var M = QA.graph.model(), out = { L: [], R: [] };
  (M.series || []).forEach(function (s) {
    var c = s.data || (s.color === '--trace-l' ? 'L' : s.color === '--trace-r' ? 'R' : null);
    if (!c || !s.pts || s.dash || s.type !== 'line') return;          // the solid traces: the readings (dotted: the floor)
    s.pts.forEach(function (p) { if (p && p[1] !== null && p[1] !== undefined && isFinite(p[1])) out[c].push(p[1]); });
  });
  var legend = Array.prototype.map.call(document.querySelectorAll('#graphHead .legend, .legend[data-act=toggle-ch]'), function (b) { return b.getAttribute('data-ch') + '=' + b.textContent.trim(); });
  var heads = Array.prototype.map.call(document.querySelectorAll('#tiles .detail table.dt thead th'), function (h) { return h.textContent.trim(); });
  return { series: out, legend: legend, heads: heads };
})()
"""


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


@need_browser
@pytest.mark.parametrize("make", [unequal_dac, unequal_analogue], ids=["dac", "analogue"])
def test_the_graph_draws_each_direction_under_its_own_legend(browser, tmp_path, make):
    from test_present_sweeps_browser import CLICK, ready, serve_sweep
    r = make()
    ctl, srv = serve_sweep(tmp_path, r)
    try:
        steps = [{"wait": 300}, {"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": MODEL}]
        got = [x for x in browser.run(srv.url + "/", 1440, 900, ready("xtalk"), steps) if isinstance(x, dict)][-1]
    finally:
        ctl.shutdown()
        srv.stop()
    assert "L=L→R" in got["legend"] and "R=R→L" in got["legend"], got["legend"]
    assert got["series"]["L"] and all(round(y) == LR_DB for y in got["series"]["L"]), got["series"]
    assert got["series"]["R"] and all(round(y) == RL_DB for y in got["series"]["R"]), got["series"]
    if r["results"].get("generic"):                       # "Every reading": the record's columns by direction
        assert "R→L, heard on L" in got["heads"] and "L→R, heard on R" in got["heads"], got["heads"][:12]
