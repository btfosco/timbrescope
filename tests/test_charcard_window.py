"""The Analyzer characterisation card made plain (the owner, 16 December 2026), the window's side: a row per input
wiring, a column per purpose, each cell in his terms: "Characterised <day>" with what it covers, "Not characterised"
(it can be made now) with what a missing one costs, or "Not supported in this version" (it can't be made at all),
greyed and set apart; one choice of wiring (a button selector, the first wiring with something missing chosen to
start), a line saying what would be replaced, one Characterise… button that opens the procedure with that wiring and
its steps ticked, and beside it that the results are saved by themselves; the ending and its readout say first what was
saved for this analyzer; never "kept"; the same on the Welcome page; the other analyzers' fold acting on nothing.

The window's scripts run under osascript, as tests/test_window_js.py runs them (macOS only); the state comes from a
demo Controller (the simulated analyzer) whose store the test fills."""
import html
import json
import re

from app import baseline as BL

from test_charcard import _base, _put
from test_characterise_kept import _full
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

DAY = "12 Dec 2026"            # _base's day, in the Day first date style the tests set
MADE = "1 Nov 2026"            # _full's
NOT_SUPPORTED = ("Not supported in this version This version cannot characterise balanced inputs for DAC measurements; "
                 "they run, and read “not judged”.")


def _connected(c, ctl, bases=(), fig=None, others=()):
    if not (ctl.qa is not None and ctl.qa.connected):
        c.connect(demo=True)
    serial = ctl.qa.info.serial
    if bases:
        _put(ctl, serial, list(bases))
    if fig is not None:
        BL.keep_characterisation(ctl.store, 48000, "unbalanced", fig, unit=serial)
    for unit, recs in others:
        _put(ctl, unit, recs)
    return json.loads(json.dumps(ctl.characterisation()))


def _text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _cells(h):
    """{'wiring|purpose': the cell's words} of the card's table."""
    return {k: _text(v) for k, v in re.findall(r'<td[^>]*data-cell="([^"]+)"[^>]*>(.*?)</td>', h, re.S)}


DRAW = """
  QA.S.char = %s; QA.S.ui.dates = 'Day first'; %s
  return { page: QA.charRows(), welcome: QA.charCard('welcome') };"""


def _draw(tmp, ctl, char, pre=""):
    return window_js(tmp, DRAW % (json.dumps(char), pre), ctl.state(), {})


def test_with_nothing_saved_every_cell_says_not_characterised_with_what_it_costs(app):
    c, ctl, tmp = app
    got = _draw(tmp, ctl, _connected(c, ctl))
    for where in ("page", "welcome"):
        h = got[where]
        cells = _cells(h)
        assert cells == {
            "unbalanced|analogue": "Not characterised Analogue results are not set against the analyzer’s own.",
            "unbalanced|dac": "Not characterised DAC results read “not judged”.",
            "balanced|analogue": "Not characterised Analogue results are not set against the analyzer’s own.",
            "balanced|dac": NOT_SUPPORTED,
        }, (where, cells)
        # real heads: one per purpose and the wiring's, one per row; the "not available yet" with its (i)
        assert len(re.findall(r'<th scope="col"', h)) == 3 and len(re.findall(r'<th scope="row"', h)) == 2
        assert ["Unbalanced inputs", "Balanced inputs"] == [_text(x) for x in re.findall(r'<th scope="row"[^>]*>(.*?)</th>', h, re.S)]
        heads = [_text(x) for x in re.findall(r'<th scope="col"[^>]*>(.*?)</th>', h, re.S)]
        assert heads[1].startswith("For analogue measurements") and "baseline" in heads[1]
        assert heads[2].startswith("For DAC measurements")
        assert re.search(r'data-cell="balanced\|dac"[^>]*>.*data-topic="char_balanced"', h, re.S)
        # the old buttons are gone; one Characterise… button
        for gone in ("Keep one", "Check again", "Characterise now", "Make it again"):
            assert gone not in h, (where, gone)
        assert len(re.findall(r'data-act="char-open"', h)) == 1 and "Characterise…" in h
        # nothing to save by hand, said beside the button; what can't be made is greyed and set apart, with no button
        assert re.search(r'data-act="char-open"[^>]*>Characterise…</button><span class="hint">Saved for this analyzer by '
                         r'itself as each part finishes\.</span>', h)
        assert re.search(r'<td class="char-cell char-notBuilt" data-cell="balanced\|dac">', h)
        assert "data-act" not in re.search(r'data-cell="balanced\|dac"(.*?)</td>', h, re.S).group(1)
        assert not re.search(r"\b(save it|save now|keep)\b", _text(h), re.I)
        assert "kept" not in _text(h).lower(), (where, _text(h))


def test_saved_cells_say_when_with_their_rates_and_a_flagged_baseline_says_what_failed(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced"), _base(48000, "balanced", flags=["noise", "thd"])],
                      fig=_full())
    cells = _cells(_draw(tmp, ctl, char)["page"])
    assert cells["unbalanced|analogue"] == f"Characterised {DAY} At 48 kHz"
    assert cells["balanced|analogue"] == (f"Characterised {DAY}, flagged At 48 kHz. Its noise and distortion failed their "
                                          "limits: results set against it say so.")
    assert cells["unbalanced|dac"] == f"Characterised {MADE} At 48, 96 and 192 kHz View it"
    assert cells["balanced|dac"] == NOT_SUPPORTED


def test_a_baseline_saved_at_another_rate_only_says_so_and_dac_states_keep_their_meaning(app):
    c, ctl, tmp = app
    fig = _full(polarityKnown=False)
    char = _connected(c, ctl, bases=[_base(96000, "unbalanced")], fig=fig)
    cells = _cells(_draw(tmp, ctl, char)["page"])
    assert cells["unbalanced|analogue"] == ("Not characterised at 48 kHz (characterised at 96 kHz) Analogue results at 48 kHz are not "
                                            "set against the analyzer’s own.")
    assert cells["unbalanced|dac"] == f"Characterised {MADE} At 48, 96 and 192 kHz Polarity not checked. View it"
    # made with other firmware than the unit runs now: out of date, said with why and what it costs
    old = _full()
    for p in old["parts"].values():
        p["firmware"] = 59
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", old, unit=ctl.qa.info.serial)
    cells = _cells(_draw(tmp, ctl, json.loads(json.dumps(ctl.characterisation())))["page"])
    assert cells["unbalanced|dac"] == (f"Characterised {MADE}, out of date At 48, 96 and 192 kHz. Made with firmware 59, and "
                                       "this unit now runs 60. DAC results read “not judged” until it is made again. View it")


SELECT = """
  QA.S.char = %s; QA.S.ui.dates = 'Day first'; %s
  var h = QA.charRows(), w = QA.charCard('welcome');
  var on = (h.match(/data-act="char-pick" data-v="(\\w+)"[^>]*aria-checked="true"/) || [])[1];
  var line = (h.match(/<p class="char-replaces[^"]*"[^>]*>([^<]*)<\\/p>/) || [])[1];
  return { on: on, line: line === undefined ? null : line, welcomeLine: (w.match(/<p class="char-replaces[^"]*"[^>]*>([^<]*)<\\/p>/) || [])[1],
           group: /role="radiogroup" aria-label="Characterise"/.test(h), live: /class="char-replaces[^"]*" role="status" aria-live="polite"/.test(h),
           go: (h.match(/data-act="char-open" data-wiring="(\\w+)"/) || [])[1], note: /DAC characterisation is not supported in this version for balanced inputs/.test(h) };"""


def _select(tmp, ctl, char, pre=""):
    return window_js(tmp, SELECT % (json.dumps(char), pre), ctl.state(), {})


def test_the_selector_starts_on_the_first_wiring_with_something_missing(app):
    c, ctl, tmp = app
    s = _select(tmp, ctl, _connected(c, ctl))
    assert s["on"] == "unbalanced" and s["group"] and s["go"] == "unbalanced" and s["line"] == ""
    # the unbalanced baseline and the DAC characterisation saved: balanced (its baseline missing) to start
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], fig=_full())
    s = _select(tmp, ctl, char)
    assert s["on"] == "balanced" and s["go"] == "balanced" and s["note"]
    assert s["line"] == ""                                     # nothing saved for balanced: nothing replaced, no line
    # everything that can be made is saved: the first wiring
    char = _connected(c, ctl, bases=[_base(48000, "balanced")])
    assert _select(tmp, ctl, char)["on"] == "unbalanced"


def test_the_replace_line_names_what_would_be_replaced_and_never_the_other_wirings(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], fig=_full())
    s = _select(tmp, ctl, char, "QA.S.ui.charPick = 'unbalanced';")
    assert s["line"] == (f"Replaces the unbalanced baseline characterised {DAY} at 48 kHz and the DAC characterisation of "
                         f"{MADE}.")
    assert s["live"] and s["welcomeLine"] == s["line"] and not s["note"]
    char = _connected(c, ctl, bases=[_base(48000, "balanced", at="2026-12-14T10:00:00Z")])
    s = _select(tmp, ctl, char, "QA.S.ui.charPick = 'balanced';")
    assert s["line"] == "Replaces the balanced baseline characterised 14 Dec 2026 at 48 kHz."
    # a baseline at another rate is not replaced by one made at this rate
    ctl.store.save_baselines({ctl.qa.info.serial: {BL.key(96000, "balanced"): _base(96000, "balanced")}})
    s = _select(tmp, ctl, json.loads(json.dumps(ctl.characterisation())), "QA.S.ui.charPick = 'balanced';")
    assert s["line"] == ""


OPEN = """
  var C = %s; QA.S.char = C; QA.S.ui.dates = 'Day first';
  QA.post = function (p) { return p === '/api/v1/analyzer/characterise/prepare' ? Promise.resolve(JSON.parse(JSON.stringify(C))) : new Promise(function () {}); };
  var out = {};
  for (var w of ['unbalanced', 'balanced']) {
    QA.S.ui.charPick = w;
    var card = QA.charRows(), wiring = (card.match(/data-act="char-open" data-wiring="(\\w+)"/) || [])[1];
    await QA.actions['char-open']({ dataset: { wiring: wiring } });
    var sh = QA.S.ui.charSheet, t = QA.charTicks(sh), sheet = QA.pages.sheet();
    out[w] = { wiring: sh.baselineWiring, ticked: Object.keys(t).filter(function (k) { return t[k]; }).sort(),
               line: (sheet.match(/<p class="char-replaces[^"]*"[^>]*>([^<]*)<\\/p>/) || [])[1] || '',
               kept: /\\bkept\\b/i.test(sheet.replace(/<[^>]+>/g, ' ')) };
    QA.S.ui.charSheet = null;
  }
  done(out);"""


def test_characterise_opens_the_sheet_with_that_wiring_its_steps_ticked_and_the_same_line(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], fig=_full())
    got = window_js_async(tmp, OPEN % json.dumps(char), ctl.state(), {})
    assert got["unbalanced"]["wiring"] == "unbalanced"
    assert got["unbalanced"]["ticked"] == ["baseline", "unbalanced"]                 # the polarity is checked already
    assert got["unbalanced"]["line"] == (f"Replaces the unbalanced baseline characterised {DAY} at 48 kHz and the "
                                         f"DAC characterisation of {MADE}.")
    assert got["balanced"] == {"wiring": "balanced", "ticked": ["baseline"], "line": "", "kept": False}
    assert got["unbalanced"]["kept"] is False


def test_with_no_analyzer_the_card_says_so_and_the_other_analyzers_fold_stays_acting_on_nothing(app):
    c, ctl, tmp = app
    _put(ctl, "OTHER_7", [_base(48000, "unbalanced")])
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", _full(), unit="OTHER_7")
    char = json.loads(json.dumps(ctl.characterisation()))
    assert char["connected"] is False
    got = _draw(tmp, ctl, char)
    w = got["welcome"]
    assert "its own figures are saved for the unit" in w and "char-pick" not in w and "data-cell=" not in w.split('<details class="char-others"')[0]
    others = w.split('<details class="char-others"')[1]
    assert "1 other analyzer with figures saved" in _text(others)
    assert not re.search(r"data-act=", others)
    cells = _cells(others)
    assert cells["unbalanced|analogue"] == f"Characterised {DAY} At 48 kHz"
    assert cells["unbalanced|dac"] == f"Characterised {MADE} At 48, 96 and 192 kHz"
    assert "kept" not in _text(w).lower()
    assert "its own figures are saved for the unit" in got["page"]


def test_while_a_job_runs_the_button_waits(app):
    c, ctl, tmp = app
    char = _connected(c, ctl)
    got = _draw(tmp, ctl, char, "QA.S.server.job = { id: 'j1', kind: 'run', state: 'running', progress: {} };")
    assert re.search(r'data-act="char-open"[^>]*disabled', got["page"])
    assert re.search(r'data-act="char-open"[^>]*disabled', got["welcome"])


ENDING = """
  QA.S.ui.dates = 'Day first'; QA.S.char = { connected: false, others: [] };
  var said = function (kept) { return QA.charSavedWords({ kept: kept }); };
  var job = { id: 'j9', kind: 'characterise', state: 'done', created: 'x', results: [{ ending: 'Characterisation finished and kept for this analyzer.', kept: { wiring: 'unbalanced', stepsRun: ['shorted', 'loopback', 'swap'], rates: [48000, 96000, 192000], baseline: { wiring: 'unbalanced', rate: 48000, flags: [] } }, readout: { made: '2026-12-12T10:00:00Z', rates: [48000] } }] };
  QA.S.server.job = job; QA.S.ui.charView = { job: 'j9' };
  return { whole: said(job.results[0].kept), stopped: said({ wiring: 'unbalanced', stepsRun: ['shorted'], rates: [48000, 96000, 192000], baseline: null }),
           baseOnly: said({ wiring: null, stepsRun: [], rates: [], baseline: { wiring: 'balanced', rate: 96000, flags: ['distortion'] } }),
           nothing: said({ wiring: 'unbalanced', stepsRun: [], rates: [], baseline: null }),
           banner: QA.charEnding(), readout: QA.charReadoutSheet() };"""


def test_the_ending_and_its_readout_say_first_what_was_saved_for_this_analyzer(app):
    c, ctl, tmp = app
    got = window_js(tmp, ENDING, ctl.state(), {})
    whole = ("Saved for this analyzer: the DAC characterisation for unbalanced inputs (the shorted inputs’ noise, the "
             "loopback, the swap) at 48, 96 and 192 kHz and the unbalanced baseline at 48 kHz.")
    assert got["whole"] == whole
    assert got["stopped"] == ("Saved for this analyzer: the DAC characterisation for unbalanced inputs (the shorted "
                              "inputs’ noise) at 48, 96 and 192 kHz.")
    assert got["baseOnly"] == "Saved for this analyzer: the balanced baseline at 96 kHz, flagged."
    assert got["nothing"] == "Nothing was saved for this analyzer."
    assert _text(got["banner"]).startswith(whole + " Characterisation finished")
    assert _text(got["readout"]).startswith("The analyzer’s characterisation " + whole)


def test_the_sheet_says_where_it_starts_that_nothing_needs_saving_by_hand(app):
    c, ctl, tmp = app
    char = _connected(c, ctl)
    h = window_js(tmp, """
      var C = %s; QA.S.char = C; var lv = C.sheet.levels[0];
      QA.S.ui.charSheet = { ticks: QA.charStartTicks(C, 'unbalanced'), baselineWiring: 'unbalanced', level: lv.dbv, checks: lv.hookup.checks.map(function () { return false; }), key: lv.hookup.key };
      return QA.pages.sheet();""" % json.dumps(char), ctl.state(), {})
    assert ("Nothing needs saving by hand: each part is saved for this analyzer by itself as soon as it is finished, and "
            "stopping part way loses only the part in progress.") in _text(h)
    assert "kept" not in _text(h).lower()
