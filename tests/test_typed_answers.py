"""A person's typed answers of a DAC (what its display shows, its filter, mode and firmware, its supply) are marked as
typed words where their record row is made (app.terms.Typed, app.dacviews) and every later pass leaves them as they
are: one test of the class, a table of awkward answers by every route a person or a program reads them by. On each
route the answer stands exactly once, letter for letter, in one cell of its own row; no sub-row is made of it; it is
never counted as a result; an empty answer adds no result and reads "not entered".

Routes: a converter's check page (its presentation and its All results count, in Python and in the window), a
converter's Level & distortion (its presentation, its page as the report draws it, its CSV), two runs side by side
(the table, the window's words of it and its CSV), and, in a rendering browser, the window's own drawing of the record
(the row, its cell marked typed, All results' count the same with the answer as without it) and Run history's line
of the run (since 0.29.0); a converter sweep's record (its section "The record", the DAC's answers as a single-level
run's record gives them) and its CSV, and the report's record of the setup (Computer earthing and the three DUT
display fields, as typed), both since 0.29.0. An earlier run keeps what it kept: no row of a field it never held."""
from __future__ import annotations

import copy
import csv
import gzip
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import compare as C  # noqa: E402
from app import present as PR  # noqa: E402
from app import readings as RD  # noqa: E402
from app import runpage as RP  # noqa: E402
from app import shown as SH  # noqa: E402
from app import terms as TM  # noqa: E402
from browser import READY, Browser, need_browser, serve_run  # noqa: E402
from test_window_js import window_js  # noqa: E402

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
ANSWERS = ["Delay 0 ns to 5 ms", "from part A", "int24", "cannot tell", "Mode: NOS; DSP: Off", "— slow", "key: NOS",
           "Trim 3 dBV", "1.2", "Sharp", "not given", "failed: De-emphasis", "",
           # (0.29.0: a minus sign typed, kept as typed through to the CSV; no digit or bracket to be set aside by)
           "A−B", "Slow − sharp"]
NOT_GIVEN = "not entered"            # (0.39.0: a field of the person's left empty, said one way)


def _run(name, answer):
    r = json.load(gzip.open(HERE / name, "rt", encoding="utf-8")) if name.endswith(".gz") else json.loads((HERE / name).read_text(encoding="utf-8"))
    res = copy.deepcopy(r["results"])
    ans = res["dac"]["record"].setdefault("answers", {})
    ans.update(shownFilter="", shownMode=answer, shownFirmware="")
    m = r.get("meas") or "thd"
    got = {"results": res, "verdict": r.get("verdict"), "runId": "r0001", "settings": r.get("settings"), "appVersion": r.get("appVersion")}
    return m, res, r, got


def _cells(x):
    """Every string cell of a presentation's record sections, with its row's name: [(row name, cell)]."""
    return [(str(row[0]), c) for sec in x for row in sec.get("rows") or [] for c in row[1:] if isinstance(c, str)]


def _want(answer):
    return answer if answer else NOT_GIVEN


@pytest.mark.parametrize("answer", ANSWERS)
def test_the_answer_stands_once_as_typed_on_every_route(tmp_path, answer):
    want = _want(answer)
    for fixture in ("check_dc_clean.json.gz", "dac_thd.json"):
        m, res, r, got = _run(fixture, answer)
        pres = PR.present(m, got)
        # the presentation (the check page's, or Level & distortion's): the record's row DUT mode, its cell as typed
        rows = [(n, c) for n, c in _cells(pres.get("record") or []) if c == want]
        assert [n for n, _ in rows].count("DUT mode") == 1, (fixture, answer, rows)
        assert not any(n.strip() in ("Mode", "DSP", "key") for n, _ in _cells(pres.get("record") or [])), (fixture, answer)
        # the page as the report draws it: the row whole, one cell, no sub-row made of it
        pg = RP.Page(m, dict(r, results=res), pres)
        tables = pg.record_tables(pres.get("record") or [], []) if hasattr(pg, "record_tables") else []
        flat = [row for t in tables for row in t.get("rows") or []]
        txt = lambda c: c.get("text") if isinstance(c, dict) else str(c)          # noqa: E731  (a cell spanning both columns)
        mine = [row for row in flat if str(row[0]).strip() == "DUT mode"]
        assert len(mine) == 1 and [txt(c) for c in mine[0][1:]].count(want) == 1, (fixture, answer, mine)
        assert not any(str(row[0]).startswith("  ") and str(row[0]).strip() in ("Mode", "DSP", "key") for row in flat), (fixture, answer)
        # not counted: the same count as with the answer left out of the run altogether
        m0, res0, r0, got0 = _run(fixture, answer)
        for k in ("shownFilter", "shownMode", "shownFirmware"):
            res0["dac"]["record"]["answers"].pop(k)
        pres0 = PR.present(m0, got0)
        assert pg.readings_count() == RP.Page(m0, dict(r0, results=res0), pres0).readings_count(), (fixture, answer)
        # the CSV: the answer once, in the row DUT mode
        f = tmp_path / f"{fixture}.csv"
        RD.write_csv(f, m, dict(r, results=res))
        rows = list(csv.reader(io.StringIO(f.read_text(encoding="utf-8"))))
        hit = [row for row in rows if row and row[0] == "DUT mode"]
        assert len(hit) == 1 and want in hit[0][1:], (fixture, answer, hit)
        assert sum(c == want for row in rows for c in row) >= 1 and not any(row and row[0].strip() in ("Mode", "DSP") for row in rows)
    # two runs side by side: the cell as typed, no difference made, in the table, its words and its CSV
    m, a, r, _ = _run("dac_thd.json", answer)
    _, b, _, _ = _run("dac_thd.json", "other " + answer)
    t = C.table(m, [{"results": a, "id": "r1", "runId": "r1", "settings": r.get("settings")},
                    {"results": b, "id": "r2", "runId": "r2", "settings": r.get("settings")}])
    row = next(x for x in t["rows"] if x["reading"] == "DUT mode")
    assert row["L"][0] == want and row.get("typed") and row["deltaL"] is None and row["deltaR"] is None, row
    words = SH.Words(m, PR.present(m, {"results": a, "runId": "r1", "settings": r.get("settings")}), [])
    shown = C.shown_table(t, words)
    assert next(x for x in shown["rows"] if x["reading"] == "DUT mode")["L"][0] == want
    hit = [x for x in csv.reader(io.StringIO(C.to_csv(t, words))) if x and x[0] == "DUT mode"]
    assert len(hit) == 1 and hit[0][1] == want and hit[0][-1] == "" and hit[0][-2] == "", hit


@pytest.mark.parametrize("answer", ["Mode: NOS; DSP: Off", "Delay 0 ns to 5 ms", ""])
def test_the_window_draws_the_answer_as_typed_and_does_not_count_it(tmp_path, answer):
    m, res, r, got = _run("check_dc_clean.json.gz", answer)
    pres = PR.present(m, got)
    rec = json.loads(json.dumps(pres.get("record") or []))           # (as the window gets it: the mark is `typed`)
    out = window_js(tmp_path, "var secs = " + json.dumps(rec) + ";"
                    " var n = secs.reduce(function (a, s) { return a + (s.rows || []).filter(function (r, i) { return !/^\\s/.test(r[0]) && (s.typed || []).indexOf(i) < 0; }).length; }, 0);"
                    " return { n: n, typed: secs.map(function (s) { return (s.typed || []).map(function (i) { return s.rows[i][0]; }); }) };", {}, {})
    assert any("DUT mode" in t for t in out["typed"]), out
    sec = next(s for s in rec if any(str(row[0]) == "DUT mode" for row in s.get("rows") or []))
    i = next(i for i, row in enumerate(sec["rows"]) if str(row[0]) == "DUT mode")
    assert i in sec.get("typed", []) and sec["rows"][i][1] == _want(answer)


# the window's own drawing, in a rendering browser: Level & distortion of a converter run with All results open, the
# record's row DUT mode, its cell marked typed, the count of results All results says, and Run history's card of the run
BROWSER_READ = r"""(async function () {
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var b = document.querySelector('[data-act="present-detail"][data-fig="*"]');
  if (b && b.getAttribute('aria-expanded') !== 'true') b.click();
  for (var i = 0; i < 100 && !document.querySelector('#tiles section.detail[aria-label="All results"] table.rec'); i++) await sleep(100);
  if (window.__settle) await window.__settle(0, 200);
  var sec = document.querySelector('#tiles section.detail[aria-label="All results"]');
  var rows = sec ? Array.prototype.map.call(sec.querySelectorAll('table.rec tr'), function (tr) {
    var th = tr.querySelector('th[scope="row"]'), td = tr.querySelector('td');
    return th && td ? [th.textContent.trim(), td.textContent, td.hasAttribute('data-typed')] : null; }).filter(Boolean) : [];
  var cells = sec ? Array.prototype.map.call(sec.querySelectorAll('td'), function (td) { return td.textContent; }) : [];
  var card = document.querySelector('#film .fcard');
  return { count: sec ? sec.querySelector('.card-head .muted').textContent : null, rows: rows, cells: cells,
           film: card ? card.textContent : null, filmTitles: card ? Array.prototype.map.call(card.querySelectorAll('[title]'), function (x) { return x.getAttribute('title'); }) : [] };
})()"""


@need_browser
@pytest.mark.parametrize("answer", ["Mode: NOS; DSP: Off", "Delay 0 ns to 5 ms", ""])
def test_in_a_browser_the_window_draws_the_answer_once_as_typed_and_run_history_never_rewords_it(tmp_path, answer):
    """The window, in a rendering browser: the record's row DUT mode holds the answer letter for letter in one cell
    marked typed, the answer stands in no other cell and makes no row of its own ("Mode", "DSP"), All results counts as
    many results with the answer as without it, and Run history's card of the run never shows the answer reworded:
    where its words hold the answer at all, they hold it once and whole."""
    want = _want(answer)
    got = {}
    for tag, drop in (("with", False), ("without", True)):
        m, res, r, _ = _run("dac_thd.json", answer)
        if drop:
            for k in ("shownFilter", "shownMode", "shownFirmware"):
                res["dac"]["record"]["answers"].pop(k)
        rec = dict(r, results=res)
        with Browser(tmp_path / f"b-{tag}") as b:
            ctl, srv = serve_run(tmp_path / f"s-{tag}", rec)
            try:
                got[tag] = b.run(srv.url + "/", 1440, 900, READY, [{"eval": BROWSER_READ}], timeout=240)[0]
            finally:
                ctl.shutdown()
                srv.stop()
    w = got["with"]
    mine = [x for x in w["rows"] if x[0] == "DUT mode"]
    assert len(mine) == 1 and mine[0][1] == want and mine[0][2] is True, (answer, mine, w["rows"][:12])
    assert w["cells"].count(want) == 1 or (want == NOT_GIVEN and want in w["cells"]), (answer, [c for c in w["cells"] if c == want])
    assert not any(x[0] in ("Mode", "DSP", "key") for x in w["rows"]), w["rows"]
    assert w["count"] and w["count"] == got["without"]["count"], (w["count"], got["without"]["count"])
    film = (w["film"] or "") + " ".join(w["filmTitles"])
    assert w["film"], w
    if answer:
        assert film.count(answer) <= 1, film
        for part in answer.split("; ") if ";" in answer else []:
            assert film.count(part) == film.count(answer), (part, film)


@pytest.mark.parametrize("answer", ANSWERS)
def test_a_converter_sweep_s_record_and_csv_and_the_report_s_setup_give_the_answer_once_as_typed(tmp_path, answer):
    """A converter sweep's presentation gives the DAC's answers in its section "The record", the answer once as typed in
    the row DUT mode, marked typed, no sub-row made of it and not counted; its CSV has it once in the row DUT mode; the
    report's record of the setup gives Computer earthing and the three DUT display fields, the answer as typed; a run
    of an earlier version, whose record holds no such field, gives no row of it."""
    from app import report as RPT
    want = _want(answer)
    m, res, r, got = _run("sweep_dc_tvf.json.gz", answer)
    pres = PR.present(m, got)
    sec = [x for x in pres.get("record") or [] if x.get("title") == "The record"]
    assert len(sec) == 1, [x.get("title") for x in pres.get("record") or []]
    rows = sec[0]["rows"]
    i = [k for k, row in enumerate(rows) if str(row[0]) == "DUT mode"]
    assert len(i) == 1 and rows[i[0]][1] == want and i[0] in sec[0].get("typed", []), (answer, rows)
    assert not any(str(row[0]).strip() in ("Mode", "DSP", "key") for row in rows)
    # (the CSV: the row once, the answer as typed)
    f = tmp_path / "sweep.csv"
    RD.write_csv(f, m, dict(r, results=res))
    hit = [row for row in csv.reader(io.StringIO(f.read_text(encoding="utf-8"))) if row and row[0] == "DUT mode"]
    assert len(hit) == 1 and want in hit[0][1:], (answer, hit)
    # (an earlier record, without the three fields: no row of them, the answers it kept shown as kept)
    m0, res0, r0, got0 = _run("sweep_dc_tvf.json.gz", answer)
    for k in ("shownFilter", "shownMode", "shownFirmware"):
        res0["dac"]["record"]["answers"].pop(k)
    sec0 = [x for x in PR.present(m0, got0).get("record") or [] if x.get("title") == "The record"]
    assert sec0 and not any(str(row[0]) in ("DUT filter", "DUT mode", "DUT firmware") for row in sec0[0]["rows"]), sec0
    # (the report's record of the setup: the label settings, a typed one as typed)
    s = copy.deepcopy(r.get("settings") or {})
    s.setdefault("dac", {}).update(computer="On battery", shownFilter="", shownMode=answer, shownFirmware="fw (5.1.3)")
    parts = dict((k, v) for k, v in RPT._setting_parts(dict(r, results=res, settings=s), m))
    assert parts.get("DUT mode") == want and parts.get("DUT firmware") == "fw (5.1.3)" and parts.get("DUT filter") == NOT_GIVEN, parts
    assert parts.get("Computer earthing"), parts
    s0 = copy.deepcopy(s)
    for k in ("computer", "shownFilter", "shownMode", "shownFirmware"):
        s0["dac"].pop(k)
    assert not {"Computer earthing", "DUT filter", "DUT mode", "DUT firmware"} & {k for k, _ in RPT._setting_parts(dict(r, results=res, settings=s0), m)}
