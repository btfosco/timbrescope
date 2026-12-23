"""What changed since this run, in the window (0.17.0): no note about it in the title bar of any page; the
settings column's card under the next run's path counts the changes, with Undo all; each changed row says this run's value and the next's (or was and now) and has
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
    """A change as the app words it (`changes`): applied ones in the readings on show unless said otherwise."""
    base = {"group": g, "key": k, "label": ST.SCHEMA[g][k].label, "was": was, "recorded": True, "used": True}
    if ST.SCHEMA[g][k].kind == "analysis" and "inReadings" not in more:
        base["inReadings"] = True
    return dict(base, **more)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


def col_head(html):
    """The head of the settings column (its name and Show descriptions) and what stands under it."""
    m = re.match(r'<div class="col-head">.*?</button></span></div>', html, flags=re.S)
    assert m and "Measurement settings" in m.group(0) and 'role="switch"' in m.group(0), html[:300]
    return m.group(0), html[m.end():]


def top(html):
    """The column's first block after the next run's path (the line and the rows of changes it has no row for), or None."""
    html = col_head(html)[1]
    html = re.sub(r'^<div class="next-run".*?</ol>(?:<p class="nr-cond[^"]*">.*?</p>)*</div>', "", html, count=1, flags=re.S)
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
        # the first thing in the column under its head and the next run's path (every measurement page has one, the title has none)
        assert col_head(col)[1].startswith('<div class="next-run"') and 'class="next-run"' not in t, p
        assert top(col) is not None, p
        assert "1 setting changed since this run" in text(top(col)), p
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
NOW = {"thd": {"freq": 2000.0, "range": 18, "win": "Flat top", "weight": "A"}, "analyzer": {"rate": 96000}}


def now(st, values=NOW):
    """The state's settings as the changes say they now stand: the value the next run will use."""
    for g, kv in values.items():
        st["settings"][g].update(kv)
FOLDED = {"folded": {"thd:Analysis": True, "thd:Bandwidth & weighting": True}}


def test_the_count_is_every_marked_row_folded_or_not_and_every_row_of_its_own(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = FIVE
    now(st)
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), FOLDED)
    head = top(col)
    assert text(head).startswith("5 settings changed since this run")
    # where the five are: two marked on their rows and two in folded panels (their heads count them), one set elsewhere
    assert re.search(r'<div class="chg-say">4 on their rows \(2 folded\) · 1 on another page:</div>', head)      # (shorter words, 0.17.1)
    assert '<button type="button" class="chg-go" data-act="chg-show"' in head        # the count shows the next changed row
    marked = set(re.findall(r'data-chg="([^"]+)"', col))
    folded = [int(n) for n in re.findall(r'<span class="fold-count"[^>]*>(\d+) (?:applied|changed|for next run|not applied)</span>', col)]
    # (a folded head's count says the kind of all inside it, inside its fold button: part of its name)
    assert re.search(r'data-key="thd:Analysis"[^>]*>.*?<span class="fold-count"[^>]*>1 applied</span></button>', col)
    own = re.findall(r'data-chg-top="([^"]+)"', col)
    assert marked == {"thd.freq", "thd.range"} and folded == [1, 1] and own == ["analyzer.rate"]
    assert len(marked) + sum(folded) + len(own) == 5
    # the setting set elsewhere: its page named, a link to it, the run's value as written, its own Undo
    assert re.search(r'Set on <button type="button" class="linkish" data-act="nav" data-page="analyzer"[^>]*>Analyzer</button>', head)
    assert "This run 48 kHz → next run 96 kHz" in text(head)                # (no control here: both from the setting)
    # a row: its tag, both values as its control writes them, an Undo of that setting alone
    row = re.search(r'<div class="row chg run(?: away)?" data-chg="thd.freq"[^>]*>.*?</div></div>', col).group(0)
    assert ">Next run<" in row and "This run 1000 Hz → next run 2000 Hz" in text(row)
    assert 'data-act="revert-one" data-g="thd" data-k="freq" data-tip="Put back 1000 Hz, as this run had it"' in row
    rng = re.search(r'<div class="row chg run(?: away)?" data-chg="thd.range"[^>]*>.*?<div class="was">(.*?)</div>', col).group(1)
    six = re.search(r'<select data-set="thd.range"[^>]*>.*?<option value="6"[^>]*>([^<]*)<', col).group(1)
    assert six == "+6" and "This run +6 dBV → next run +18 dBV" in text(rng)   # the option's own name, with its unit
    # folded panels stay folded
    assert re.search(r'data-key="thd:Analysis" aria-expanded="false"', col)
    # opened, the same count: the rows marked instead
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert set(re.findall(r'data-chg="([^"]+)"', col)) == {"thd.freq", "thd.range", "thd.win", "thd.weight"} and "fold-count" not in col
    assert re.findall(r'data-chg-top="([^"]+)"', col) == ["analyzer.rate"] and "5 settings changed since" in text(top(col))
    win = re.search(r'data-chg="thd.win"[^>]*>.*?<div class="was">(.*?)</div>', col).group(1)
    assert "Was Hann → now Flat top" in text(win)                 # (a long name cut alike on both sides)


def test_the_tag_says_whether_the_readings_on_show_use_the_change(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0)], "applied": [item("thd", "win", "Hann")]}
    # (what the app says of the setting decides, never the page's cached result: a run picked from the history, or one
    # whose results are still on their way, shows the tag of the change as `changes` gives it)
    body = "QA.S.results.thd = { analysis: %s, results: null }; return QA.panels('thd');"
    again = window_js(tmp, body % json.dumps("as measured"), st, c.schema(), {})
    st["changes"]["thd"]["applied"] = [item("thd", "win", "Hann", inReadings=False)]
    measured = window_js(tmp, body % json.dumps("analysed again"), st, c.schema(), {})
    tag = lambda col, k: re.search(r'data-chg="thd\.%s"[^>]*>.*?<span class="tag [a-z]+"(?: id="[^"]*")? tabindex="0" data-tip="([^"]*)" aria-describedby="[^"]*">([^<]*)</span>' % k, col).groups()  # noqa: E731
    assert tag(again, "freq")[1] == "Next run" and tag(measured, "freq")[1] == "Next run"
    assert tag(again, "win") == ("Changed since this run: its results already use it", "Applied")
    assert tag(measured, "win") == ("Not in this run’s results yet: Recalculate applies it", "Not applied")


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
    said = "Set by the sequence “Line stage”, step 2"
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0, recipe=said), item("thd", "fft", 131072)], "applied": [item("thd", "win", "Hann")]}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    row = re.search(r'data-chg="thd.freq"[^>]*>.*?<div class="was">(.*?)</div>', col).group(1)
    assert "set by the sequence “Line stage”, step 2" in text(row) and "was-undo" not in row
    assert 'data-act="revert-one" data-g="thd" data-k="fft"' in col and 'data-act="revert-one" data-g="thd" data-k="win"' in col
    head = text(top(col))
    assert head.startswith("3 settings changed since this run, 1 by the sequence “Line stage”, step 2") and "Undo the other 2" in head
    # (Undo all says when it moves the readings on the page: the window, in them, goes back with it)
    assert 'data-tip="Put back the 2 not set by the sequence, results too"' in top(col)
    # every change the recipe's: nothing to put back, no button
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0, recipe=said)], "applied": []}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert "1 setting changed since this run, 1 by the sequence “Line stage”, step 2" in text(top(col)) and "revert-all" not in col and "was-undo" not in col
    # a recipe running: no Undo anywhere in the column, and the line says why
    st["changes"]["thd"] = {"run": [item("thd", "fft", 131072)], "applied": [item("analyzer", "settle", 0.1)]}
    st["job"] = {"id": "j0001", "kind": "recipe", "state": "running", "recipe": {"name": "Line stage", "steps": [], "run": "q0001"},
                 "progress": {"measurement": "thd", "index": 0, "of": 1, "k": 0, "n": 1}, "results": []}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert "revert" not in col and "No undo while a sequence runs" in text(top(col)) and "This run " in text(col)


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
    now(st, {"dac": {"rate": 96000, "level": -3.0, "notchQ": 1.41}, "path": {"mode": "Balanced"}})
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    head = top(col)
    assert text(head).startswith("4 settings changed since this run")
    assert "chg-say" not in head                                          # none on its rows: the list alone
    assert re.findall(r'data-chg-top="([^"]+)"', head) == ["path.mode", "dac.rate", "dac.level", "dac.notchQ"]
    assert re.findall(r'data-page="([a-z]+)"', head) == ["signal", "dac"]               # each page named once, its rows under it
    words = text(head)
    assert "Set on Signal path" in words and "Set on DAC: device and path" in words
    assert "This run Unbalanced → next run Balanced" in words and "This run 48 kHz → next run 96 kHz" in words
    assert "This run −1 dBFS → next run −3 dBFS" in words and "Was 3 → now 1.41" in words
    assert "Settings a DAC run does not take" in col and "fold-count" not in col.split("Settings a DAC run does not take", 1)[1].split("</summary>")[0]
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
    now(st, {"thd": {"freq": 2000.0, "win": "Flat top"}})
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert text(top(col)).startswith("2 settings changed since continuous mode stopped") and "this run" not in col.lower()
    assert "When it stopped 1000 Hz → next run 2000 Hz" in text(col) and 'data-tip="Put back 1000 Hz, as the continuous view had it"' in col
    assert col.count(">Next run</span>") == 2 and ">Applied<" not in col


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
    assert text(top(col)).startswith("2 settings changed since this run") and "data-chg-top" not in col
    assert "All on their rows (2 folded)." in text(top(col))     # (folded under its line, counted there)
    summary = col.split("<summary>", 1)[1].split("</summary>")[0]
    assert summary.startswith("Not used on a DAC project") and ">2 for next run</span>" in summary
    assert set(re.findall(r'data-chg="([^"]+)"', col)) == {"fr.start", "fr.stop"}


MIXES = [
    # (changes, folded, the line under the count, rows marked, rows in the card)
    # (the line under the count in shorter words since 0.17.1, so it stays on one line in the narrow column)
    # (one change on its row: the row named, never "its row" alone)
    ({"run": [item("thd", "freq", 1000.0)], "applied": []}, {}, "On its row: Generator frequency.", 1, 0),
    ({"run": [item("thd", "freq", 1000.0)], "applied": [item("thd", "win", "Hann")]}, {}, "All on their rows.", 2, 0),
    ({"run": [item("thd", "freq", 1000.0)], "applied": [item("thd", "win", "Hann")]}, {"thd:Analysis": True},
     "All on their rows (1 folded).", 2, 0),
    ({"run": [], "applied": [item("thd", "win", "Hann")]}, {"thd:Analysis": True}, "On its row: Window (folded).", 1, 0),
    ({"run": [item("analyzer", "rate", 48000), item("path", "pad", 0.0)], "applied": []}, {}, None, 0, 2),
    ({"run": [item("thd", "freq", 1000.0), item("analyzer", "rate", 48000), item("path", "pad", 0.0)], "applied": []}, {},
     "1 on its row · 2 on other pages:", 1, 2),
    ({"run": [item("thd", "freq", 1000.0), item("thd", "release", "Off")], "applied": []}, {},
     "1 on its row · 1 with no row here:", 1, 1),
]


@pytest.mark.parametrize("mix", range(len(MIXES)))
def test_the_line_under_the_count_says_where_they_are_and_adds_up(app, mix):
    ch, folded, say, marked, listed = MIXES[mix]
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = ch
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {"folded": folded})
    head = top(col)
    n = len(ch["run"]) + len(ch["applied"])
    assert text(head).startswith(f"{n} setting{'' if n == 1 else 's'} changed since this run")
    got = re.search(r'<div class="chg-say">([^<]*)</div>', head)
    assert (got.group(1) if got else None) == say
    rows = set(re.findall(r'data-chg="([^"]+)"', col)) | {i for x in re.findall(r'data-chg-ids="([^"]+)"', col) for i in x.split()}
    card = re.findall(r'data-chg-top="([^"]+)"', head)
    assert (len(rows), len(card)) == (marked, listed) and len(rows) + len(card) == n
    if folded:
        assert ">1 applied</span>" in col                                 # the folded panel's head counts its own, by kind
    # the count goes somewhere only where there is a row or a fold to go to; else it is plain words
    assert ('data-act="chg-show"' in head) == bool(marked)


def test_a_setting_with_no_row_here_says_where_it_is_set(app):
    """This page's own settings with no row in its column now: the graph's other view, a user curve loaded, or set by a
    recipe or a script where the window has no control for it."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = {"run": [item("thd", "release", "Off")], "applied": [item("thd", "rta", "3"), item("thd", "thdRef", "Fundamental (IEEE)")]}
    words = text(top(window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})))
    # (Octave resolution has a control, shown with the graph on Bands: hidden by a choice, said so and no more)
    assert "No control showing now" in words and "Set by a sequence or a script (no control in the window)" in words
    assert "0 on" not in words and " on its row" not in words and " on their rows" not in words      # none on rows: the list alone


def test_undo_all_says_when_it_moves_the_readings_and_one_change_has_its_undo_named_so(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    tip = lambda col: re.search(r'class="chg-all" data-act="revert-all" data-tip="([^"]*)"[^>]*>([^<]*)<', col).groups()  # noqa: E731
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0), item("thd", "fft", 131072)], "applied": []}
    assert tip(window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})) == ("Put all 2 back as this run had them", "Undo all")
    st["changes"]["thd"]["applied"] = [item("thd", "win", "Hann", inReadings=False)]       # not in the readings: none move
    assert tip(window_js(tmp, "return QA.panels('thd');", st, c.schema(), {}))[0] == "Put all 3 back as this run had them"
    st["changes"]["thd"]["applied"] = [item("thd", "win", "Hann")]
    assert tip(window_js(tmp, "return QA.panels('thd');", st, c.schema(), {}))[0] == "Put all 3 back as this run had them, results too"
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0)], "applied": []}
    assert tip(window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})) == ("Put it back as this run had it", "Undo")


def test_a_value_this_run_did_not_record_or_use_is_said_so(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["settings"]["thd"].update(drive="Output volts", outV=2.0, units="dBu")
    st["changes"]["thd"] = {"run": [item("thd", "outV", 1.0, used=False)], "applied": [item("thd", "units", "dBV", recorded=False)]}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    words = text(col)
    assert "Not used by this run → next run 2 V" in words and "Not recorded with this run → now dBu" in words
    assert "This run 1 V" not in words and "Was dBV" not in words
    assert 'data-tip="Put back 1 V, the value saved with this run"' in col and 'data-tip="Put back the default, dBV"' in col


def test_a_value_this_run_was_made_with_but_did_not_record_is_said_inferred(app):
    """0.27.0: an IMD run kept before the summation method was kept with runs was made with Powers: its row says this
    run's value and that it is inferred (why on hover), the next run's beside it, and its Undo puts that value back;
    the run's line says it too, from the presentation."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "imd"
    st["settings"]["imd"].update(std="SMPTE", mode="Single", sum="Voltages")
    snap = ST.defaults()
    snap["imd"].update(std="SMPTE", mode="Single")
    del snap["imd"]["sum"]
    now = json.loads(json.dumps(snap))
    now["imd"]["sum"] = "Voltages"
    st["changes"]["imd"] = ST.changes("imd", now, snap)
    col = window_js(tmp, "return QA.panels('imd');", st, c.schema(), {})
    words = text(col)
    assert "This run Powers (inferred) → next run Voltages" in words, words[:600]
    why = ST.INFERRED_WHY[("imd", "sum")]["Powers"]
    assert f'data-tip="{why}"' in col and len(why.split()) <= 12
    assert 'data-tip="Put back Powers, as this run was made"' in col
    assert "Not recorded with this run" not in words
    # the run's line, from its presentation (a kept SMPTE run whose record's summation method is taken out)
    import gzip
    from pathlib import Path
    from app import present as PR
    r = json.load(gzip.open(Path(__file__).parent / "fixtures" / "present" / "pages_an_imd_smpte.json.gz", "rt", encoding="utf-8"))
    del r["settings"]["imd"]["sum"]
    pres = PR.present("imd", {"results": r["results"], "verdict": r.get("verdict"), "runId": "r0001", "settings": r["settings"],
                              "appVersion": r.get("appVersion")})
    assert [x["said"] for x in pres["inferred"]] == ["Powers (inferred)"]
    st["current"]["imd"] = "r0001"
    body = ("QA.S.results.imd = " + json.dumps({"runId": "r0001", "measurement": "imd", "results": r["results"], "present": pres})
            + "; return QA.pages.titlebar();")
    t = window_js(tmp, body, st, c.schema(), {})
    assert "IMD summation method Powers (inferred)" in text(t) and f'data-tip="{why}"' in t, text(t)[:400]


def test_a_dac_run_s_row_folded_as_not_used_stands_once_in_the_card(app):
    """On a DAC project the inputs' wiring, which a DAC run reads, has its row in a panel folded under "Not used by a DAC
    run": there it is drawn unmarked (no tint, no values, no Undo), and it stands once, in the card, counted once."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(dac={"source": "Test files", "player": "This computer"})
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["settings"]["path"]["mode"] = "Unbalanced"
    st["changes"]["thd"] = {"run": [item("path", "mode", "Balanced")], "applied": []}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    fold = re.split(r'<details class="panel-unused"[^>]*>', col, maxsplit=1)[1]                # (to the column's end: its panels hold folds of their own)
    assert 'data-set="path.mode"' in fold
    assert "row chg" not in fold
    assert "was-undo" not in fold
    assert "fold-count" not in fold
    assert re.findall(r'data-chg-top="([^"]+)"', top(col)) == ["path.mode"] and col.count('data-g="path" data-k="mode"') == 1
    assert 'data-act="chg-show"' not in top(col)                           # nowhere else to go: the count is words


def test_the_settings_said_to_have_no_control_have_none_in_the_panels_code():
    """NO_CONTROL is a fixed claim ("no control in the window"): none of its keys is named by any control the panels draw
    (R.pick, R.inp, R.area) under its group or a group the page chooses, nor by a data-set anywhere in the window."""
    import pathlib
    js = {p.name: p.read_text(encoding="utf-8") for p in (pathlib.Path(__file__).resolve().parents[1] / "app" / "ui" / "js").glob("*.js")
          if p.name not in ("selftest.js", "creator.js")}
    lst = re.search(r"const NO_CONTROL = \[([^\]]*)\]", js["panels.js"]).group(1)
    ids = re.findall(r"'([a-z]+\.[A-Za-z0-9]+)'", lst)
    assert len(ids) > 20
    for gk in ids:
        g, k = gk.split(".")
        assert k in ST.SCHEMA[g], gk
        for name, src in js.items():
            for m in re.finditer(r"R\.(?:pick|inp|area)\(\s*([^,]+),\s*'" + k + "'", src):
                grp = m.group(1).strip()
                assert grp.startswith("'") and grp.strip("'") != g, (gk, name, m.group(0))
            assert not re.search(r'data-set="(?:' + g + r'|\$\{[^}]+\})\.' + k + '"', src), (gk, name)


def test_an_undo_refused_says_why_on_its_row_and_one_that_moves_another_names_it(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["settings"]["thd"]["freq"] = 2000.0
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0)], "applied": []}
    ans = window_js_async(tmp, """
      // (the state read again after a refusal: a stand-in that leaves the window's own copy, or empties the changes)
      var still = true;
      QA.get = function () { if (!still) QA.S.server.changes.thd = { run: [], applied: [] }; return Promise.resolve({ rev: -2 }); };
      QA.post = function () { return Promise.reject({ status: 400, code: 'invalid_setting', message: "thd.freq: 'To' must be above 'From'", detail: { group: 'thd', key: 'freq' } }); };
      await QA.actions['revert-one']({ dataset: { g: 'thd', k: 'freq' } });
      var refused = QA.panels('thd');
      // a failure after the settings were written (the setting no longer listed): said as any change's failure, on no row
      still = false;
      QA.post = function () { return Promise.reject({ status: 503, code: 'analyzer_lost', message: 'The analyzer did not come back' }); };
      await QA.actions['revert-one']({ dataset: { g: 'thd', k: 'freq' } });
      var failed = { row: JSON.stringify(QA.S.ui.revertErr), toast: QA.toastLog.slice(-1)[0] };
      QA.S.server.changes.thd = { run: [{ group: 'thd', key: 'freq', label: 'Frequency', was: 1000, recorded: true, used: true }], applied: [] };
      QA.post = function () { return Promise.resolve({ settings: QA.S.server.settings, changes: QA.S.server.changes, reverted: [{ group: 'thd', key: 'freq' }],
        with: [{ group: 'noise', key: 'detector', label: 'Detector', value: 'RMS' }] }); };
      await QA.actions['revert-one']({ dataset: { g: 'thd', k: 'freq' } });
      done({ refused: refused, failed: failed, after: QA.panels('thd'), toast: QA.toastLog.slice(-1)[0] });""", st, c.schema())
    assert ans["failed"] == {"row": "{}", "toast": "The analyzer did not come back"}
    row = ans["refused"].split('data-chg="thd.freq"')[1]
    assert re.search(r'<div class="hint bad" role="alert">✗ Not put back: &#39;To&#39; must be above &#39;From&#39;\.</div>', row)
    assert "Not put back" not in ans["after"] and ans["toast"] == "Detector went with it, to RMS."


def test_the_project_analyzer_and_signal_path_pages_mark_as_before(app):
    """The other pages mark a setting some measurement's next run reads as they did: a tag, no values, no Undo, no card."""
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["changes"]["thd"] = {"run": [item("analyzer", "settle", 0.3), item("path", "chan", "Left"), item("session", "load", 0.0)], "applied": []}
    ans = window_js(tmp, """var out = {}; ['analyzer', 'signal', 'session'].forEach(function (p) { QA.S.server.view.page = p; out[p] = QA.panels(p); });
      return out;""", st, c.schema(), {})
    for p, g in (("analyzer", "settle"), ("signal", "chan"), ("session", "load")):
        col = ans[p]
        assert "chg-box" not in col and "was-undo" not in col and "data-chg" not in col and "Run on show" not in col and "This run" not in col, p
        assert re.search(r'<span class="tag run"(?: id="[^"]*")? tabindex="0" data-tip="Changed since this run: the next run uses it"[^>]*>Next run</span>', col), p


# -- the closing patch ---------------------------------------------------------------------------------------------------

def test_a_value_whose_unit_hangs_on_another_setting_is_written_in_the_unit_each_side_had(app):
    """A level sweep's own list, recorded in volts, the unit then switched to watts and the list edited: the run's side
    in V, the next run's in W. Frequency response's "Read at" list, its control hidden by the Phase view: in Hz."""
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8.0})
    st = ctl.state()
    st["view"]["page"] = "tvl"
    st["settings"]["tvl"].update(plan="Custom", drive="Output watts", list="1, 2")
    st["changes"]["tvl"] = {"run": [item("tvl", "list", "0.5, 1"), item("tvl", "drive", "Output volts")], "applied": []}
    words = text(window_js(tmp, "return QA.panels('tvl');", st, c.schema(), {}))
    assert "This run 0.5, 1 V → next run 1, 2 W" in words, words
    st["view"]["page"] = "fr"
    st["settings"]["fr"].update(view="Phase", marks="20, 1k")
    st["changes"]["fr"] = {"run": [], "applied": [item("fr", "marks", "20, 100, 1k, 10k, 20k")]}
    words = text(top(window_js(tmp, "return QA.panels('fr');", st, c.schema(), {})))
    assert "Was 20, 100, 1k, 10k, 20k Hz → now 20, 1k Hz" in words, words


def test_a_change_under_a_row_s_own_fold_is_counted_there_and_one_folded_as_not_used_is_headed_by_that_fold(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(dac={"source": "Test files", "player": "This computer"})
    st = ctl.state()
    # the DAC check page: Level, under "Not used by the DAC check" (closed): that line counts it, the count goes to it
    st["view"]["page"] = "dac"
    st["settings"]["dac"]["level"] = -3.0
    st["changes"]["dac"] = {"run": [item("dac", "level", -1.0)], "applied": []}
    col = window_js(tmp, "return QA.panels('dac');", st, c.schema(), {})
    assert "On its row: Generator level (folded)." in text(top(col))
    summary = re.split(r'<details class="row-unused"[^>]*><summary>', col, maxsplit=1)[1].split("</summary>")[0]
    assert summary.startswith("Not used by the DAC check") and ">1 for next run</span>" in summary
    # an analogue run's weighting changed, the source then switched to test files: its panel folds as not used by a
    # DAC run; the row stands in the card under that fold's name, never "No control showing now"
    st["view"]["page"] = "thd"
    st["settings"]["thd"]["weight"] = "A"
    st["changes"]["thd"] = {"run": [], "applied": [item("thd", "weight", "None")]}
    head = text(top(window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})))
    assert "Its row is under “Settings a DAC run does not take”" in head and "No control showing now" not in head, head


def test_undo_all_says_when_one_goes_to_its_default(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    st["changes"]["thd"] = {"run": [item("thd", "freq", 1000.0)], "applied": [item("thd", "units", "dBV", recorded=False, inReadings=True)]}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert 'data-tip="Put all 2 back as this run had them, 1 to its default, results too"' in col
    st["changes"]["thd"] = {"run": [], "applied": [item("thd", "units", "dBV", recorded=False, inReadings=False)]}
    col = window_js(tmp, "return QA.panels('thd');", st, c.schema(), {})
    assert 'data-tip="Put it back to its default"' in col


def test_after_an_undo_the_top_bar_s_undo_says_the_revert_at_once(app):
    c, ctl, tmp = app
    bench(c, ctl)
    st = ctl.state()
    st["view"]["page"] = "thd"
    ans = window_js_async(tmp, """
      QA.post = function () { return Promise.resolve({ settings: QA.S.server.settings, changes: QA.S.server.changes, reverted: [{ group: 'thd', key: 'freq' }], with: [],
        history: { undo: { labels: ['Frequency'], where: ['Level & distortion'], n: 1 }, redo: null, depth: 1, recipe: false } }); };
      await QA.actions['revert-all']({ dataset: {} });
      done(QA.pages.bar());""", st, c.schema())
    undo = ans.split('data-act="settings-undo"')[1].split(">")[0]
    assert "Frequency" in undo and "disabled" not in undo, undo
