"""A level sweep's table says on the row itself that the step's DSD test signal passes the Scarlet Book's peak modulation
limit [SA-CD Part 2 D.3.1]: short, after what the row's Note says already, with the figure the reading's own departure
gives (dac.meas.dsd). A row within the limit says nothing new. The card of such a level says the same words, and so does
its row in All results and in the report's table of figures, as the window (its scripts, run by Node or JavaScriptCore)
and the report draw them."""
import ast
import copy
import gzip
import html
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app import present as PR
from app import present_sweeps as SW
from app import runpage as RG
from dac import model as M
from dac.meas import dsd as D

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "present" / "sweep_dc_tvl.json.gz"
OVER = "peak modulation, over the Scarlet Book limit of 20/28"


def _said(share):
    """The words for a share ("24/28", or each channel's own)."""
    return f"test signal at {share} {OVER}"


def _departure(n, name="dsd:lvl:3"):
    """The departure the engine writes for a stream whose largest window is n/28."""
    figs = {"peakModulation": n / 28.0, "peakModulationWhole": n / 28.0, "limitsOk": {"peakModulation": n <= 20}}
    sp = M.spec("sine", 2822400, bits=1, fmt="dsd", level=3.0, freq=1000.0, profile="high-level", seed=1)
    sent = M.DsdStream(spec=sp, profile="high-level", rate=2822400, bits=np.zeros((56, 2), dtype=np.uint8), lead=0,
                       tail=0, period=0, lines=(), counts={"clips": [0, 0], "overloads": 0}, figures=figs, digest="x")
    words = D._over_peak(SimpleNamespace(name=name, sent=sent))
    assert words
    return words


def _present(r):
    return PR.present(r["meas"], {"results": r["results"], "verdict": r.get("verdict"), "runId": "r0001",
                                  "created": r.get("created"), "own": r.get("own"), "appVersion": r.get("appVersion")})


@pytest.fixture(scope="module")
def plain():
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        return json.load(f)


def _with(r, over):
    """The run with the departure on the readings of the levels in over ({level: n of n/28})."""
    r = copy.deepcopy(r)
    marked = 0
    for p in r["results"]["dac"]["results"]:
        for x in p["readings"]:
            for lv, n in over.items():
                if x["key"] == f"thdnLevel:{lv}":
                    x["departures"] = list(x.get("departures") or []) + [_departure(n)]
                    marked += 1
    assert marked >= len(over)
    return r


def _levels(r):
    """The sweep's level codes as the readings' keys hold them, highest first."""
    ks = {x["key"].split(":")[1] for p in r["results"]["dac"]["results"] for x in p["readings"]
          if x["key"].startswith("thdnLevel:")}
    return sorted(ks, key=float, reverse=True)


def test_the_share_is_read_from_the_departure_by_the_code_that_writes_it():
    assert D.peak_share(_departure(22)) == "22/28"
    assert D.peak_share(_departure(26)) == "26/28"
    assert D.peak_share("AES17-2020's notch: its Q is 5") is None
    assert D.peak_share("") is None


def test_a_row_over_the_limit_says_so_after_what_its_note_says(plain):
    top, second = _levels(plain)[:2]
    before = _present(plain)["steps"]
    after = _present(_with(plain, {top: 24, second: 22}))["steps"]
    assert before["head"] == after["head"] and after["head"][-1] == "Note"
    assert after["axis"] == before["axis"] and float(top) in after["axis"] and float(second) in after["axis"]
    for i, (a, b) in enumerate(zip(before["rows"], after["rows"])):
        assert a[:-1] == b[:-1]                              # no figure moves
        n = {float(top): 24, float(second): 22}.get(after["axis"][i])
        assert b[-1] == ("; ".join(x for x in (a[-1], _said(f"{n}/28")) if x) if n else a[-1]), i


def test_it_stands_after_a_note_the_row_has_already():
    readings = {(3.0, None): {c: {"key": "thdnLevel:3", "channel": c, "value": -60.0, "unit": "dB",
                                  "standing": {"word": "limited by the test signal", "text": "limited by the test signal"},
                                  "departures": [_departure(22)]} for c in "LR"},
                (0.0, None): {c: {"key": "thdnLevel:0", "channel": c, "value": -75.0, "unit": "dB",
                                  "standing": {"word": "limited by the test signal", "text": "limited by the test signal"},
                                  "departures": []} for c in "LR"}}
    token = SW._DSD.set(True)
    try:
        t = SW._dac_table("tvl", {"thdnLevel": readings}, None, False, None)
    finally:
        SW._DSD.reset(token)
    assert t["rows"][0][-1] == f"THD+N: limited by the test signal; {_said('22/28')}"
    assert t["rows"][1][-1] == "THD+N: limited by the test signal"


def _cards(r):
    return {f["id"]: f for f in _present(r)["figures"]}


def test_the_card_of_a_level_over_the_limit_says_the_same_words(plain):
    top, second = _levels(plain)[:2]
    before, after = _cards(plain), _cards(_with(plain, {top: 24}))
    assert "topThdn" in after and "short" not in before["topThdn"]
    f = after["topThdn"]
    assert f["short"] == _said("24/28") and f["per"] == before["topThdn"]["per"]       # no figure moves
    assert PR.card_said(f, None, {})["reason"] == _said("24/28")
    # a card read at another level says nothing, and one read at this level (the lowest THD+N may be) the same
    assert all(("short" in x) == (float(top) in (x.get("rows") or [])) for k, x in after.items() if k != "levels"), [
        (k, x.get("rows"), x.get("short")) for k, x in after.items()]
    assert "short" not in _cards(_with(plain, {second: 22}))["topThdn"]
    # the lowest THD+N, where the level it was read at is the one over the limit
    every = _cards(_with(plain, {k: 22 for k in _levels(plain)}))
    assert every["lowestThdn"]["short"] == _said("22/28")


def test_a_card_with_one_channel_over_the_limit_names_it():
    both = {c: {"departures": [_departure(22)]} for c in "LR"}
    assert SW.peak_said(both) == _said("22/28")
    assert SW.peak_said(dict(both, L={"departures": []})) == "R: " + _said("22/28")
    assert SW.peak_said({"L": {}, "R": {"departures": ["another"]}}) == ""
    louder = [d.replace("22/28", "24/28") for d in both["L"]["departures"]]
    assert louder != both["L"]["departures"]
    assert SW.peak_said(dict(both, L={"departures": louder})) == _said("L 24/28, R 22/28")


def test_the_words_have_no_clause_number_code_or_file_name(plain):
    top = _levels(plain)[0]
    said = _present(_with(plain, {top: 22}))["steps"]["rows"][0][-1]
    assert _said("22/28") in said
    assert not re.search(r"\bD\.\d|\d+\.\d+|\bSB\b|dsd:|\.wav|\.py", said)


# ---- the figures' rows, in the report and in the window -----------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]
CASES = ("the lowest is over", "the top level is over", "the top level is over and has no card", "the lowest is the top level")


def _swept(r, case):
    """The sweep with its lowest THD+N one step under the top level (the last case: at the top level, as the run has it),
    and the departure where the case puts it: (the run, the figures that carry it)."""
    top, second = _levels(r)[:2]
    r = copy.deepcopy(r)
    if case != CASES[3]:
        for p in r["results"]["dac"]["results"]:
            at_top = {x["channel"]: x for x in p["readings"] if x["key"] == f"thdnLevel:{top}"}
            # (shown alike in the third case, so that the top level's figure has no card)
            p["readings"] = [dict(copy.deepcopy(at_top[x["channel"]]), key=x["key"], value=at_top[x["channel"]]["value"] - (0.01 if case == CASES[2] else 6.0))
                             if x["key"] == f"thdnLevel:{second}" else x for x in p["readings"]]
    return _with(r, {second if case == CASES[0] else top: 24}), {CASES[0]: {"lowestThdn"}, CASES[3]: {"lowestThdn", "topThdn"}}.get(case, {"topThdn"})


def _table_rows(tables):
    t = next(t for t in tables if t["kind"] == "figures")
    return {r[0]: [str(x.get("text", x) if isinstance(x, dict) else x) for x in r[1:]] for r in t["rows"]}


@pytest.mark.parametrize("case", CASES)
def test_the_reports_figures_say_it_on_the_figures_own_row(plain, case):
    r, over = _swept(plain, case)
    pres = _present(r)
    figs = {f["id"]: f for f in pres["figures"]}
    assert figs["lowestThdn"]["card"] and figs["topThdn"]["card"] == (case in CASES[:2])
    page = RG.page("tvl", r, pres)
    rows = _table_rows(page["everyAll"])
    said = _said("24/28")
    for f in (figs["lowestThdn"], figs["topThdn"]):
        assert (" ".join(rows[f["name"]]).count(said) == 1) == (f["id"] in over), (case, f["id"], rows[f["name"]])
    # in the report itself the cards' figures are not said again: their own rows carry it, and a figure with no card its row
    cards = {row[0].split(" · ")[0]: str(row[-1]) for row in page["cards"]["rows"]}
    for fid in over:
        name = figs[fid]["name"]
        if figs[fid]["card"]:
            assert said in cards[name]
        else:
            assert name not in cards and said in " ".join(_table_rows(page["every"])[name])


def _window(tmp_path, r, pres):
    """All results of a level sweep as the window's own scripts draw it, by the figure: the text of its row. Node, or on a
    Mac without it JavaScriptCore."""
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    names = {}
    for node in ast.parse((ROOT / "tests" / "test_window_js.py").read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and node.targets[0].id in ("PAGE", "FILES"):
            names[node.targets[0].id] = ast.literal_eval(node.value)
    got = {"measurement": "tvl", "runId": "r0001", "results": r["results"], "verdict": None, "own": None, "analysis": "as measured", "present": pres}
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        ctl.new_project("Page", {"dut": "none"})
        ctl.patch_settings({"dac": {"source": "Audio device"}})
        state, schema = ctl.state(), Client(api_file=tmp_path / "api.json").schema()
    finally:
        ctl.shutdown()
        srv.stop()
    helps = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    src = names["PAGE"] + "\n".join((ROOT / "app" / "ui" / "js" / f).read_text(encoding="utf-8") for f in names["FILES"])
    src += (f"\n;(function () {{ QA.S.server = {json.dumps(state)}; QA.S.help = {json.dumps(helps)}; QA.S.schema = {json.dumps(schema)};"
            f" QA.S.ui.tilesAll = {{ tvl: true }}; QA.S.results = {{ tvl: {json.dumps(got)} }}; QA.S.server.view.page = 'tvl';"
            " return JSON.stringify(QA.tiles('tvl')); })()")
    f = tmp_path / "window.js"
    f.write_text(src, encoding="utf-8")
    node = shutil.which("node")
    how = [node, "-e", "process.stdout.write(String(require('vm').runInNewContext(require('fs').readFileSync(process.argv[1], 'utf8'), {})))", str(f)] \
        if node else ["osascript", "-l", "JavaScript", str(f)]
    if not node and not shutil.which("osascript"):
        pytest.skip("neither Node nor JavaScriptCore is here to run the window's scripts")
    p = subprocess.run(how, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    drawn = json.loads(p.stdout)
    table = re.search(r'<table class="dt every.*?</table>', drawn, re.S)
    assert table, drawn[:2000]
    words = lambda t: " ".join(html.unescape(re.sub(r"<[^>]*>", " ", t)).replace("\u00a0", " ").split())  # noqa: E731
    return {words(m.group(1)): words(m.group(2)) for m in re.finditer(r'<tr><th scope="row" class="what">(.*?)</th>(.*?)</tr>', table.group(0), re.S)}


@pytest.mark.parametrize("case", CASES)
def test_the_windows_figures_say_the_same_words_on_the_same_row(plain, tmp_path, case):
    r, over = _swept(plain, case)
    pres = json.loads(json.dumps(_present(r)))
    rows = _window(tmp_path, r, pres)
    for f in pres["figures"]:
        if f["id"] in ("lowestThdn", "topThdn"):
            row = rows[" ".join(f["name"].replace("\u00a0", " ").split())]
            assert row.count(_said("24/28")) == (1 if f["id"] in over else 0), (case, f["id"], row)


def test_a_sweep_within_the_limit_has_no_such_words_in_its_figures(plain):
    pres = _present(plain)
    assert OVER not in json.dumps(pres, ensure_ascii=False)
    assert OVER not in json.dumps(RG.page("tvl", plain, pres)["everyAll"], ensure_ascii=False)
