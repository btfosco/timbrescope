"""What changed since the run on show, in the window (0.17.0): no note about it in the title bar of any page; the
settings column's first line counts the changes, with Undo all; each changed row says the run on show's value and has
an Undo of its own; a folded panel counts its changed rows; a change with no row in the column has one of its own under
the line, under the page it is set on. The window's scripts run as tests/test_window_js.py runs them (JavaScriptCore,
macOS), fed the state a demo server gives with `changes` as the app words them."""
import json
import re

import pytest

pytest.importorskip("matplotlib")

from test_window_js import app, bench, window_js, window_js_async  # noqa: E402,F401  (skips off macOS)

from app import settings as ST  # noqa: E402

PAGES = ["thd", "fr", "noise", "tvf", "tvl", "xtalk", "zout", "cmrr", "wave", "imd", "maxout", "trend", "pop", "gen", "imp", "wf",
         "dac", "nmod", "oob", "lowlevel", "jtest"]


def item(g, k, was, **more):
    return dict({"group": g, "key": k, "label": ST.SCHEMA[g][k].label, "was": was}, **more)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


def top(html):
    """The column's first block (the line and the rows of changes it has no row for), or None."""
    return re.split(r'<div class="panel[ "]|<details ', html, maxsplit=1)[0] if html.startswith('<div class="chg-box"') else None


COLUMN = """var out = {}; PAGES.forEach(function (p) { QA.S.server.view.page = p; out[p] = { panels: QA.panels(p), title: QA.pages.titlebar() }; }); return out;"""


def test_no_page_has_a_note_about_changes_in_its_title_and_each_column_counts_them(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    assert set(PAGES) == set(ST.MEASUREMENTS)
    for p in PAGES:                                    # a change on another page each measurement's next run reads
        st["changes"][p] = {"run": [item("path", "extL", 0.0)], "applied": []}
    ans = window_js(tmp, "var PAGES = " + json.dumps(PAGES) + ";" + COLUMN, st, c.schema(), {})
    for p in PAGES:
        t, col = ans[p]["title"], ans[p]["panels"]
        assert 'class="note amber' not in t and 'class="note blue' not in t and 'data-act="revert' not in t, p
        assert "Changed since:" not in t and "Applied:" not in t, p
        assert col.startswith('<div class="chg-box"'), p                 # the first thing in the column
        assert "1 changed since the run on show" in text(top(col)), p
        assert col.count('data-chg="path.extL"') + col.count('data-chg-top="path.extL"') == 1, p
        assert 'data-act="revert-one" data-g="path" data-k="extL"' in col, p
    # nothing changed: no line, no mark, on any page
    for p in PAGES:
        st["changes"][p] = {"run": [], "applied": []}
    ans = window_js(tmp, "var PAGES = " + json.dumps(PAGES) + ";" + COLUMN, st, c.schema(), {})
    for p in PAGES:
        col = ans[p]["panels"]
        assert "chg-box" not in col and "row chg" not in col and "was-undo" not in col and "fold-count" not in col, p


FIVE = {"run": [item("thd", "freq", 1000.0), item("thd", "range", 6), item("analyzer", "rate", 48000)],
        "applied": [item("thd", "win", "Hann"), item("thd", "weight", "None")]}
FOLDED = {"folded": {"thd:Analysis": True, "thd:Band & weighting": True}}


def test_the_count_is_every_marked_row_folded_or_not_and_every_row_of_its_own(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = FIVE
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), FOLDED)
    head = top(col)
    assert text(head).startswith("5 changed since the run on show")
    assert '<button type="button" class="chg-go" data-act="chg-show"' in head        # the count shows the next changed row
    marked = set(re.findall(r'data-chg="([^"]+)"', col))
    folded = [int(n) for n in re.findall(r'<span class="fold-count"[^>]*>(\d+) changed</span>', col)]
    own = re.findall(r'data-chg-top="([^"]+)"', col)
    assert marked == {"thd.freq", "thd.range"} and folded == [1, 1] and own == ["analyzer.rate"]
    assert len(marked) + sum(folded) + len(own) == 5
    # the setting set elsewhere: its page named, a link to it, the run's value as written, its own Undo
    assert re.search(r'Set on <button type="button" class="linkish" data-act="nav" data-page="analyzer"[^>]*>Analyzer</button>', head)
    assert "Run on show: 48 kHz" in text(head)
    # a row: its tag, the run on show's value as its control writes it, an Undo of that setting alone
    row = re.search(r'<div class="row chg run" data-chg="thd.freq">.*?</div></div>', col).group(0)
    assert ">Next run<" in row and "Run on show: 1000 Hz" in text(row)
    assert 'data-act="revert-one" data-g="thd" data-k="freq" data-tip="Put back 1000 Hz, as the run on show had it"' in row
    rng = re.search(r'<div class="row chg run" data-chg="thd.range">.*?<div class="was">(.*?)</div>', col).group(1)
    six = re.search(r'data-set="thd.range" data-v="6"[^>]*>([^<]*)<', col).group(1)
    assert "Run on show: " + six in text(rng)                             # the option's own name
    # folded panels stay folded
    assert re.search(r'data-key="thd:Analysis" aria-expanded="false"', col)
    # opened, the same count: the rows marked instead
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert set(re.findall(r'data-chg="([^"]+)"', col)) == {"thd.freq", "thd.range", "thd.win", "thd.weight"} and "fold-count" not in col
    assert re.findall(r'data-chg-top="([^"]+)"', col) == ["analyzer.rate"] and "5 changed since" in text(top(col))


def test_the_tag_says_whether_the_readings_on_show_use_the_change(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0)], "applied": [item("thd", "win", "Hann")]}
    body = "QA.S.results.thd = { analysis: %s, results: null }; return QA.panels('thd');"
    again = window_js(tmp, body % json.dumps("analysed again"), st, c.schema(), {})
    measured = window_js(tmp, body % json.dumps("as measured"), st, c.schema(), {})
    tag = lambda col, k: re.search(r'data-chg="thd\.%s">.*?<span class="tag [a-z]+" data-tip="([^"]*)">([^<]*)</span>' % k, col).groups()  # noqa: E731
    assert tag(again, "freq")[1] == "Next run" and tag(measured, "freq")[1] == "Next run"
    assert tag(again, "win") == ("Changed since the run on show: the readings already use it", "Applied")
    assert tag(measured, "win") == ("Not in the readings on show: Analyse again now applies it", "Not applied")


def test_the_undo_buttons_send_one_setting_or_all(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    ans = window_js_async(tmp, """var sent = []; QA.post = function (p, b) { sent.push([p, b]); return Promise.resolve({ settings: QA.S.server.settings, changes: QA.S.server.changes }); };
      await QA.actions['revert-one']({ dataset: { g: 'thd', k: 'freq' } });
      await QA.actions['revert-all']({ dataset: {} });
      done(sent);""", st, c.schema())
    assert ans == [["/api/v1/settings/revert", {"measurement": "thd", "group": "thd", "key": "freq"}],
                   ["/api/v1/settings/revert", {"measurement": "thd", "kind": "all"}]]


def test_a_recipe_steps_setting_has_no_undo_and_none_is_offered_while_a_recipe_runs(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    said = "Set by the recipe “Line stage”, step 2"
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0, recipe=said), item("thd", "fft", 131072)], "applied": [item("thd", "win", "Hann")]}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    row = re.search(r'data-chg="thd.freq">.*?<div class="was">(.*?)</div>', col).group(1)
    assert "set by the recipe “Line stage”, step 2" in text(row) and "was-undo" not in row
    assert 'data-act="revert-one" data-g="thd" data-k="fft"' in col and 'data-act="revert-one" data-g="thd" data-k="win"' in col
    head = text(top(col))
    assert head.startswith("3 changed since the run on show, 1 by a recipe") and "Undo the other 2" in head
    assert 'data-tip="Put back the 2 not set by the recipe"' in top(col)
    # every change the recipe's: nothing to put back, no button
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0, recipe=said)], "applied": []}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert "1 changed since the run on show, 1 by a recipe" in text(top(col)) and "revert-all" not in col and "was-undo" not in col
    # a recipe running: no Undo anywhere in the column, and the line says why
    st["changes"]["thd"] = {"run": [item("thd", "fft", 131072)], "applied": [item("analyzer", "settle", 0.1)]}
    st["job"] = {"id": "j0001", "kind": "recipe", "state": "running", "recipe": {"name": "Line stage", "steps": [], "run": "q0001"},
                 "progress": {"measurement": "thd", "index": 0, "of": 1, "k": 0, "n": 1}, "results": []}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert "revert" not in col and "No undo while a recipe runs" in text(top(col)) and "Run on show:" in text(col)


def test_every_hover_line_is_twelve_words_at_most_and_every_undo_is_a_button(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = FIVE
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), FOLDED)
    tips = []
    for m in re.finditer(r'<(button|span)([^>]*class="(?:was-undo|chg-all|tag (?:run|applied)|fold-count|linkish)"[^>]*)>', col):
        attrs = m.group(2)
        if "was-undo" in attrs or "chg-all" in attrs or "linkish" in attrs:
            assert m.group(1) == "button" and 'type="button"' in m.group(0) and "tabindex=\"-1\"" not in attrs
        tips.append(re.search(r'data-tip="([^"]*)"', attrs).group(1))
    assert len(tips) >= 10
    for t in tips:
        assert len(t.split()) <= 12, t
    assert all(re.search(r'aria-label="Undo [^"]+: put back [^"]+"', b) for b in re.findall(r'<button[^>]*class="was-undo"[^>]*>', col))


def test_a_dac_from_test_files_counts_what_its_run_reads_and_names_where_each_is_set(app):
    """The acceptance case: a DAC fed test files played by this computer, Level & distortion. Its analogue panels are
    folded under "Not used by a DAC run"; the inputs' wiring, which the run reads, has its row there: it is not left to
    that line but gets a row of its own at the top, under the Signal path page, as the DAC page's settings do."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(dac={"source": "Test files", "player": "This computer"})
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = {"run": [item("path", "mode", "Unbalanced"), item("dac", "rate", 48000), item("dac", "level", -1.0)],
                            "applied": [item("dac", "notchQ", 3.0)]}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    head = top(col)
    assert text(head).startswith("4 changed since the run on show")
    assert re.findall(r'data-chg-top="([^"]+)"', head) == ["path.mode", "dac.rate", "dac.level", "dac.notchQ"]
    assert re.findall(r'data-page="([a-z]+)"', head) == ["signal", "dac"]               # each page named once, its rows under it
    words = text(head)
    assert "Set on Signal path" in words and "Set on DAC: device and path" in words
    assert "Run on show: Unbalanced" in words and "Run on show: 48 kHz" in words and "Run on show: −1 dBFS" in words
    assert "Not used by a DAC run" in col and "fold-count" not in col.split("Not used by a DAC run", 1)[1].split("</summary>")[0]
    assert len(re.findall(r'data-act="revert-one"', head)) == 4


def test_a_live_view_held_after_a_stop_is_what_the_changes_are_against(app):
    """A held live view is never a run and is not analysed again: the line counts the changes since it stopped, each
    row gives the value it stopped with, every one for the next run."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["liveFrozen"] = {"measurement": "thd", "id": "L1", "seq": 4, "at": "2026-12-09T09:05:52", "why": "Stopped", "canKeep": True}
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0), item("thd", "win", "Hann")], "applied": []}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert text(top(col)).startswith("2 changed since live stopped") and "run on show" not in col.lower()
    assert "When it stopped: 1000 Hz" in text(col) and 'data-tip="Put back 1000 Hz, as the live view had it"' in col
    assert col.count(">Next run<") == 2 and ">Applied<" not in col


def test_a_page_not_read_on_a_dac_project_counts_its_changes_on_the_line_that_folds_it(app):
    """Frequency response is not read on a DAC project: its panels are folded under one line. A change against its run on
    show stays on its own row there, and that line counts it, so the count at the top adds up and nothing is hidden."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(dac={"source": "Test files", "player": "This computer"})
    st = ctl.state()
    st["view"]["page"] = "fr"
    st["changes"]["fr"] = {"run": [item("fr", "start", 10.0), item("fr", "stop", 20000.0)], "applied": []}
    col = window_js(tmp, "return QA.panels('fr');", st, c.schema(), {})
    assert text(top(col)).startswith("2 changed since the run on show") and "data-chg-top" not in col
    summary = col.split("<summary>", 1)[1].split("</summary>")[0]
    assert summary.startswith("Not used on a DAC project") and ">2 changed</span>" in summary
    assert set(re.findall(r'data-chg="([^"]+)"', col)) == {"fr.start", "fr.stop"}
