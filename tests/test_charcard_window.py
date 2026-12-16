"""The Analyzer characterisation card made plain (the owner, 16 December 2026), the window's side: one item per row,
grouped by input wiring, each for one sample rate and saying which, in his terms: "Characterised <day>", "Not
characterised" (it can be made now) with what a missing one costs, or "Not supported in this version" (it can't be made
at all), greyed and set apart; the DAC row answering too for the rate DAC measurements capture at; at 384 kHz the card
speaking for 192 kHz; one choice of wiring (kept for its unit), a line naming exactly what would be written over, one
Characterise… button opening the procedure with that wiring and its steps ticked, and beside it that each part is saved
by itself; a DAC as the source said before the button; the ending and its readout saying what this run wrote and for
which unit; every day in the window's date style (and the 384 kHz check card's too); never "kept"; the same on the
Welcome page; the other analyzers' fold acting on nothing.

The window's scripts run under osascript, as tests/test_window_js.py runs them (macOS only); the state comes from a
demo Controller (the simulated analyzer) whose store the test fills."""
import html
import json
import re

from app import baseline as BL
from app import characterise as CH

from test_charcard import _base, _confirm, _put, _through
from test_characterise_kept import _full
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

DAY = "12 Dec 2026"            # _base's day, in the Day first date style the tests set
MADE = "1 Nov 2026"            # _full's
NO_BASE = "Analogue results at this rate are not set against the analyzer’s own."
NOT_SUPPORTED = ("For DAC measurements Not supported in this version This version cannot characterise balanced inputs for "
                 "DAC measurements; they run, and read “not judged”.")
CAP_NONE = ("DAC measurements capture at 192 kHz: not characterised at that rate, so their results read “not judged”. "
            "Choose 192 kHz as the analyzer sample rate, then characterise.")
CAP_PART = CAP_NONE.replace("not characterised at that rate", "only partly characterised at that rate")


def _connected(c, ctl, bases=(), fig=None, fig_rate=48000):
    if not (ctl.qa is not None and ctl.qa.connected):
        c.connect(demo=True)
    serial = ctl.qa.info.serial
    if bases:
        _put(ctl, serial, list(bases))
    if fig is not None:
        CH.keep(ctl.store, fig_rate, "unbalanced", fig, unit=serial)       # its noise carried to the other rates
    return _char(ctl)


def _char(ctl):
    return json.loads(json.dumps(ctl.characterisation()))


def _text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _items(h):
    """{'wiring|purpose': the item's words} of the card's list."""
    return {k: _text(v) for k, v in re.findall(r'<li class="char-item[^"]*" data-item="([^"]+)">(.*?)</li>', h, re.S)}


DRAW = """
  QA.S.char = %s; QA.S.ui.dates = %s; %s
  return { page: QA.charRows(), welcome: QA.charCard('welcome') };"""


def _draw(tmp, ctl, char, pre="", dates="Day first"):
    return window_js(tmp, DRAW % (json.dumps(char), json.dumps(dates), pre), ctl.state(), {})


def test_with_nothing_saved_every_item_says_not_characterised_at_its_rate_with_what_it_costs(app):
    c, ctl, tmp = app
    got = _draw(tmp, ctl, _connected(c, ctl))
    for where in ("page", "welcome"):
        h = got[where]
        assert _items(h) == {
            "unbalanced|analogue": f"For analogue measurements · 48 kHz Not characterised {NO_BASE}",
            "unbalanced|dac": f"For DAC measurements · 48 kHz Not characterised {CAP_NONE}",
            "balanced|analogue": f"For analogue measurements · 48 kHz Not characterised {NO_BASE}",
            "balanced|dac": NOT_SUPPORTED,
        }, (where, _items(h))
        # one item per row, grouped by wiring under real heads; no table, nothing hyphenated
        assert "<table" not in h and "hyphens" not in h
        assert [_text(x) for x in re.findall(r'<h3 class="char-wgroup-head">(.*?)</h3>', h, re.S)] == ["Unbalanced inputs", "Balanced inputs"]
        assert re.search(r'<ul class="char-list" aria-label="What is saved for this analyzer">', h)
        assert re.search(r'data-item="balanced\|dac">.*data-topic="char_balanced"', h, re.S)
        assert "data-act" not in re.search(r'data-item="balanced\|dac">(.*?)</li>', h, re.S).group(1)
        assert "Analogue results are set against the baseline; DAC results against the characterisation." in _text(h)
        for gone in ("Keep one", "Check again", "Characterise now", "Make it again"):
            assert gone not in h, (where, gone)
        assert len(re.findall(r'data-act="char-open"', h)) == 1
        assert re.search(r'>Characterise…</button><span class="hint">Saves each completed part automatically\.</span>', h)
        assert not re.search(r"\b(save it|save now|keep)\b", _text(h), re.I)
        assert "kept" not in _text(h).lower(), (where, _text(h))


def test_each_state_keeps_its_meaning_for_one_rate_and_the_dac_row_answers_for_the_capture_rate(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced"), _base(48000, "balanced", flags=["noise", "thd"])],
                      fig=_full())
    it = _items(_draw(tmp, ctl, char)["page"])
    assert it["unbalanced|analogue"] == f"For analogue measurements · 48 kHz Characterised {DAY}"
    assert it["balanced|analogue"] == (f"For analogue measurements · 48 kHz Characterised {DAY}, flagged Its noise and "
                                       "distortion read worse than a healthy analyzer’s figures.")
    # characterised at 48 kHz, DAC measurements capture at 192 kHz, where only its noise was carried
    assert it["unbalanced|dac"] == f"For DAC measurements · 48 kHz Characterised {MADE} {CAP_PART} View it"
    # complete at both
    CH.keep(ctl.store, 192000, "unbalanced", _full(rate=192000), unit=ctl.qa.info.serial)
    it = _items(_draw(tmp, ctl, _char(ctl))["page"])
    assert it["unbalanced|dac"] == (f"For DAC measurements · 48 kHz Characterised {MADE} DAC measurements capture at "
                                    f"192 kHz: characterised there too, {MADE}. View it")


def test_a_baseline_or_characterisation_at_another_rate_only_and_a_record_with_only_a_timed_wait(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    serial = ctl.qa.info.serial
    ctl.store.save_baselines({serial: {BL.key(48000, "balanced"): {"relockOnly": True, "rate": 48000, "wiring": "balanced",
                                                                    "relock": 30.0, "at": "2026-12-01T10:00:00Z"}}})
    _put(ctl, serial, [_base(96000, "unbalanced")])
    CH.keep(ctl.store, 192000, "unbalanced", _full(rate=192000), unit=serial)
    it = _items(_draw(tmp, ctl, _char(ctl))["page"])
    assert it["unbalanced|analogue"] == (f"For analogue measurements · 48 kHz Not characterised Characterised at 96 kHz, "
                                         f"not at 48 kHz. {NO_BASE}")
    assert it["balanced|analogue"] == f"For analogue measurements · 48 kHz Not characterised {NO_BASE}"
    assert it["unbalanced|dac"] == ("For DAC measurements · 48 kHz Not characterised Only the shorted inputs’ noise is "
                                    f"read at this rate. DAC measurements capture at 192 kHz: characterised there, {MADE}.")


def test_firmware_changed_and_parts_skipped_keep_their_meaning(app):
    c, ctl, tmp = app
    old = _full(polarityKnown=False)
    it = _items(_draw(tmp, ctl, _connected(c, ctl, fig=old))["page"])
    assert it["unbalanced|dac"] == f"For DAC measurements · 48 kHz Characterised {MADE} Polarity not checked. {CAP_PART} View it"
    old = _full()
    for p in old["parts"].values():
        p["firmware"] = 59
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", old, unit=ctl.qa.info.serial)
    it = _items(_draw(tmp, ctl, _char(ctl))["page"])
    assert it["unbalanced|dac"] == (f"For DAC measurements · 48 kHz Characterised {MADE}, out of date Made with firmware "
                                    f"59, and this unit now runs 60. {CAP_PART} View it")


def test_at_384_khz_the_card_speaks_for_192_khz(app, monkeypatch):
    c, ctl, tmp = app
    c.connect(demo=True)
    _put(ctl, ctl.qa.info.serial, [_base(192000, "unbalanced")])
    monkeypatch.setattr(ctl.qa, "sample_rate", 384000)
    h = _draw(tmp, ctl, _char(ctl))["page"]
    assert "The analyzer captures at 384 kHz: the procedure plays at 192 kHz, so this card speaks for 192 kHz." in _text(h)
    it = _items(h)
    assert it["unbalanced|analogue"] == f"For analogue measurements · 192 kHz Characterised {DAY}"
    assert it["unbalanced|dac"] == "For DAC measurements · 192 kHz Not characterised DAC results read “not judged”."
    s = window_js(tmp, SELECT % (json.dumps(_char(ctl)), "QA.S.ui.charPick = { unit: QA.S.char.unit.label, v: 'unbalanced' };"), ctl.state(), {})
    assert s["line"] == f"Replaces the unbalanced baseline characterised {DAY} at 192 kHz."


SELECT = """
  QA.S.char = %s; QA.S.ui.dates = 'Day first'; %s
  var h = QA.charRows(), w = QA.charCard('welcome');
  var on = (h.match(/data-act="char-pick" data-v="(\\w+)"[^>]*aria-checked="true"/) || [])[1];
  var line = (h.match(/<p class="char-replaces[^"]*"[^>]*>([^<]*)<\\/p>/) || [])[1];
  var go = h.match(/<button type="button" class="run" data-act="char-open" data-wiring="(\\w+)"([^>]*)>/) || [];
  return { on: on, line: line === undefined ? null : line, welcomeLine: (w.match(/<p class="char-replaces[^"]*"[^>]*>([^<]*)<\\/p>/) || [])[1],
           group: /role="radiogroup" aria-label="Characterise"/.test(h), live: /class="char-replaces[^"]*" role="status" aria-live="polite"/.test(h),
           go: go[1], disabled: /disabled/.test(go[2] || ''), title: ((go[2] || '').match(/title="([^"]*)"/) || [])[1] || '',
           dac: ((h.match(/<div class="hint warn char-dac-source">([^<]*)<\\/div>/) || [])[1]) || '',
           note: /DAC characterisation is not supported in this version for balanced inputs/.test(h) };"""


def _select(tmp, ctl, char, pre=""):
    return window_js(tmp, SELECT % (json.dumps(char), pre), ctl.state(), {})


def test_the_selector_starts_on_the_first_wiring_with_something_missing_and_forgets_another_units_choice(app):
    c, ctl, tmp = app
    s = _select(tmp, ctl, _connected(c, ctl))
    assert s["on"] == "unbalanced" and s["group"] and s["go"] == "unbalanced" and s["line"] == ""
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], fig=_full())
    s = _select(tmp, ctl, char)
    assert s["on"] == "balanced" and s["go"] == "balanced" and s["note"] and s["line"] == ""
    # a choice made by hand stands for its unit only: another analyzer connected starts again from what it lacks
    s = _select(tmp, ctl, char, "QA.S.ui.charPick = { unit: 'U-SOMEONE-ELSE', v: 'unbalanced' };")
    assert s["on"] == "balanced"
    s = _select(tmp, ctl, char, "QA.S.ui.charPick = { unit: QA.S.char.unit.label, v: 'unbalanced' };")
    assert s["on"] == "unbalanced"
    char = _connected(c, ctl, bases=[_base(48000, "balanced")])
    assert _select(tmp, ctl, char)["on"] == "unbalanced"


def test_the_replace_line_names_exactly_what_will_be_written_and_never_the_other_wirings(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], fig=_full())
    mine = "QA.S.ui.charPick = { unit: QA.S.char.unit.label, v: '%s' };"
    s = _select(tmp, ctl, char, mine % "unbalanced")
    assert s["line"] == (f"Replaces the unbalanced baseline characterised {DAY} at 48 kHz; the shorted inputs’ noise, the "
                         f"loopback and the swap of the DAC characterisation of {MADE} at 48 kHz, and its noise at 96 and "
                         "192 kHz.")
    assert s["live"] and s["welcomeLine"] == s["line"]
    char = _connected(c, ctl, bases=[_base(48000, "balanced", at="2026-12-14T10:00:00Z")])
    assert _select(tmp, ctl, char, mine % "balanced")["line"] == "Replaces the balanced baseline characterised 14 Dec 2026 at 48 kHz."
    # a baseline at another rate is not written over by one made at this rate
    ctl.store.save_baselines({ctl.qa.info.serial: {BL.key(96000, "balanced"): _base(96000, "balanced")}})
    assert _select(tmp, ctl, _char(ctl), mine % "balanced")["line"] == ""
    # a record holding only a part the ticks leave out (the polarity, checked already) gives no line
    only = _full()
    only["parts"] = {"polarity": only["parts"]["polarity"]}
    only["stepsRun"] = ["polarity"]
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", only, unit=ctl.qa.info.serial)
    assert _select(tmp, ctl, _char(ctl), mine % "unbalanced")["line"] == ""


OPEN = """
  var C = %s; QA.S.char = C; QA.S.ui.dates = 'Day first';
  QA.post = function (p) { return p === '/api/v1/analyzer/characterise/prepare' ? Promise.resolve(JSON.parse(JSON.stringify(C))) : new Promise(function () {}); };
  var line = function () { return (QA.pages.sheet().match(/<p class="char-replaces[^"]*"[^>]*>([^<]*)<\\/p>/) || [])[1] || ''; };
  var out = {};
  for (var w of ['unbalanced', 'balanced']) {
    QA.S.ui.charPick = { unit: C.unit.label, v: w };
    var card = QA.charRows(), wiring = (card.match(/data-act="char-open" data-wiring="(\\w+)"/) || [])[1];
    await QA.actions['char-open']({ dataset: { wiring: wiring } });
    var sh = QA.S.ui.charSheet, t = QA.charTicks(sh), sheet = QA.pages.sheet();
    out[w] = { wiring: sh.baselineWiring, ticked: Object.keys(t).filter(function (k) { return t[k]; }).sort(), line: line(),
               kept: /\\bkept\\b/i.test(sheet.replace(/<[^>]+>/g, ' ')), auto: /each part is saved for this analyzer automatically the moment it is completed/.test(sheet) };
    if (w === 'unbalanced') {
      QA.actions['char-tick']({ dataset: { key: 'unbalanced' } });           // the DAC part taken off: the line follows
      out.untick = line();
      QA.actions['char-tick']({ dataset: { key: 'baseline' } });
      out.none = line();
    }
    QA.S.ui.charSheet = null;
  }
  done(out);"""


def test_characterise_opens_the_sheet_with_that_wiring_its_steps_ticked_and_the_line_follows_the_ticks(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], fig=_full())
    got = window_js_async(tmp, OPEN % json.dumps(char), ctl.state(), {})
    u = got["unbalanced"]
    assert u["wiring"] == "unbalanced" and u["ticked"] == ["baseline", "unbalanced"] and u["auto"] and not u["kept"]
    assert u["line"].startswith(f"Replaces the unbalanced baseline characterised {DAY} at 48 kHz; the shorted inputs’ noise")
    assert got["untick"] == f"Replaces the unbalanced baseline characterised {DAY} at 48 kHz."
    assert got["none"] == ""
    assert got["balanced"]["wiring"] == "balanced" and got["balanced"]["ticked"] == ["baseline"] and got["balanced"]["line"] == ""


def test_a_dac_as_the_source_is_said_before_the_button_and_with_nothing_to_tick_the_button_waits(app):
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A DAC")
    c.connect(demo=True)
    c.set(dac={"source": "Test files"})
    char = _char(ctl)
    assert char["sheet"]["playsBlocked"]
    mine = "QA.S.ui.charPick = { unit: QA.S.char.unit.label, v: '%s' };"
    u = _select(tmp, ctl, char, mine % "unbalanced")
    assert u["dac"].startswith("The Signal source is ") and "only the shorted inputs and the polarity can be read" in u["dac"]
    assert not u["disabled"]
    b = _select(tmp, ctl, char, mine % "balanced")
    assert b["disabled"] and "nothing can be characterised for balanced inputs now" in b["title"]
    assert b["dac"] == b["title"]


LATE = """
  var gates = [];
  QA.get = function (p) { return new Promise(function (res) { gates.push(res); }); };
  var settle = async function () { for (var k = 0; k < 50; k++) await Promise.resolve(); };
  var first = QA.fetchChar(), second = QA.fetchChar();
  gates[1]({ connected: true, which: 'new' }); await second; await settle();
  gates[0]({ connected: true, which: 'old' }); await first; await settle();
  done(QA.S.char.which);"""


def test_an_answer_that_arrives_late_never_puts_back_a_state_that_has_passed(app):
    c, ctl, tmp = app
    assert window_js_async(tmp, LATE, ctl.state(), {}) == "new"


def test_every_day_follows_the_window_date_setting_on_the_card_its_sheet_and_the_384_khz_check(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], fig=_full())
    v = {"connected": True, "available": True, "case": "passed", "words": "Checked on 16 Dec 2026", "why": "",
         "checkedAt": "2026-12-16T10:00:00Z", "notMeasured": [], "figureHints": {},
         "parts": [{"key": "quiet", "name": "Nothing playing", "hint": "h", "state": "passed", "made": "2026-12-16T10:00:00Z",
                    "madeWords": "16 Dec 2026", "firmware": 60, "rows": [{"figure": "Noise", "unit": "dB", "limit": "x",
                    "where": "a", "input": "L", "at384": 1, "at192": None, "value": 1, "verdict": "pass"}], "notes": []}]}
    out = {}
    for dates, day, made, chk in (("Month first", "Dec 12, 2026", "Nov 1, 2026", "Dec 16, 2026"),
                                  ("ISO", "2026-12-12", "2026-11-01", "2026-12-16")):
        got = window_js(tmp, """
          QA.S.char = %s; QA.S.c384 = %s; QA.S.ui.dates = %s; var lv = QA.S.char.sheet.levels[0];
          QA.S.server.capture384 = { available: false, case: 'failed', words: 'Its 384 kHz check failed on 16 Dec 2026', why: '' };
          QA.S.ui.charSheet = { ticks: QA.charStartTicks(QA.S.char, 'unbalanced'), baselineWiring: 'unbalanced', level: lv.dbv, checks: lv.hookup.checks.map(function () { return false; }), key: lv.hookup.key };
          var sheet = QA.pages.sheet(); QA.S.ui.charSheet = null;
          return { card: QA.charRows(), sheet: sheet, page: QA.panels('analyzer'), c384: QA.c384Sheet() };""" % (
            json.dumps(char), json.dumps(v), json.dumps(dates)), ctl.state(), c.schema())
        t = {k: _text(x) for k, x in got.items()}
        assert f"Characterised {day}" in t["card"] and f"Characterised {made}" in t["card"], (dates, t["card"])
        assert f"characterised {day}" in t["sheet"] and DAY not in t["sheet"], (dates, t["sheet"])
        assert f"Checked on {chk}" in t["page"] and f"Passed, {chk}" in t["page"] and "16 Dec 2026" not in t["page"], dates
        assert f"Checked on {chk}" in t["c384"] and "16 Dec 2026" not in t["c384"], dates
        out[dates] = True
    assert out == {"Month first": True, "ISO": True}


def test_with_no_analyzer_the_card_says_so_and_the_other_analyzers_fold_stays_acting_on_nothing(app):
    c, ctl, tmp = app
    _put(ctl, "OTHER_7", [_base(48000, "unbalanced")])
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", _full(), unit="OTHER_7")
    char = _char(ctl)
    assert char["connected"] is False
    got = _draw(tmp, ctl, char)
    w = got["welcome"]
    assert "its own figures are saved for the unit" in w and "char-pick" not in w
    others = w.split('<details class="char-others"')[1]
    assert "1 other analyzer with figures saved" in _text(others)
    assert not re.search(r"data-act=", others)
    it = _items(others)
    assert it["unbalanced|analogue"] == f"For analogue measurements · 48 kHz Characterised {DAY}"
    assert it["unbalanced|dac"] == f"For DAC measurements · 48 kHz Characterised {MADE}"
    assert "kept" not in _text(w).lower()


def test_while_a_job_runs_the_button_waits(app):
    c, ctl, tmp = app
    got = _draw(tmp, ctl, _connected(c, ctl), "QA.S.server.job = { id: 'j1', kind: 'run', state: 'running', progress: {} };")
    assert re.search(r'data-act="char-open"[^>]*disabled', got["page"])
    assert re.search(r'data-act="char-open"[^>]*disabled', got["welcome"])


BANNER = """
  QA.S.ui.dates = 'Day first'; QA.S.char = { connected: false, others: [] };
  var j = %s; QA.S.server.job = j; QA.S.ui.charView = { job: j.id };
  return { banner: QA.charEnding(), readout: (j.results[0] || {}).readout ? QA.charReadoutSheet() : '' };"""


def _banner(tmp, ctl, j):
    return {k: _text(v) for k, v in window_js(tmp, BANNER % json.dumps(j), ctl.state(), {}).items()}


def test_the_real_endings_say_what_the_run_wrote_for_which_unit(app, monkeypatch):
    c, ctl, tmp = app
    c.connect(demo=True)
    who = "QA403 " + ctl.characterisation()["unit"]["label"]
    keys = ["shorted", "loopback", "swap"]
    # cancelled before the first part
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl)), stop_at="shorted")
    assert _banner(tmp, ctl, j)["banner"].startswith(f"Nothing was saved for {who}. The characterisation stopped")
    # cancelled during a part: those before it saved, at their rates
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl)), stop_at="swap")
    b = _banner(tmp, ctl, j)
    assert b["banner"].startswith(f"Saved for {who}: the shorted inputs’ noise at 48, 96 and 192 kHz, and the loopback "
                                  "at 48 kHz, of the DAC characterisation for unbalanced inputs. The characterisation stopped")
    assert b["readout"].startswith(f"The analyzer’s characterisation Saved for {who}: the shorted inputs’ noise")
    # a step failed after the first part was saved
    real = CH._harmonics
    monkeypatch.setattr(CH, "_harmonics", lambda job: (_ for _ in ()).throw(RuntimeError("the analyzer stopped answering")))
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl)))
    assert j["state"] == "failed"
    assert _banner(tmp, ctl, j)["banner"].startswith(f"Saved for {who}: the shorted inputs’ noise at 48, 96 and 192 kHz "
                                                     "of the DAC characterisation for unbalanced inputs.")
    monkeypatch.setattr(CH, "_harmonics", real)
    # a write that fails after reaching its first rate: never "nothing was saved"
    calls = {"n": 0}
    keep = BL.keep_characterisation

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(28, "No space left on device")
        return keep(*a, **kw)
    monkeypatch.setattr(BL, "keep_characterisation", flaky)
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl)))
    b = _banner(tmp, ctl, j)["banner"]
    assert b.startswith(f"Saved for {who}: the shorted inputs’ noise at 48 kHz only, not at its other rates; what was "
                        "saved before it stands.")
    assert "nothing of it was kept" not in b and "couldn't be kept" not in b


# ---- the second round ------------------------------------------------------------------------------------------------

def _noise_only(fig_rate=48000):
    part = CH._rate_part(_full(), "unbalanced")
    part["rate"] = fig_rate
    return part


def test_a_rates_dac_item_is_decided_from_that_rates_own_record(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    serial = ctl.qa.info.serial
    # the noise only here, nothing elsewhere
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", _noise_only(), unit=serial)
    it = _items(_draw(tmp, ctl, _char(ctl))["page"])
    assert it["unbalanced|dac"] == ("For DAC measurements · 48 kHz Not characterised Only the shorted inputs’ noise is read at "
                                    f"this rate. {CAP_NONE}")
    # the noise only here, complete elsewhere: never "Characterised" here for it
    BL.keep_characterisation(ctl.store, 192000, "unbalanced", _full(rate=192000), unit=serial)
    it = _items(_draw(tmp, ctl, _char(ctl))["page"])
    assert it["unbalanced|dac"] == ("For DAC measurements · 48 kHz Not characterised Only the shorted inputs’ noise is read at "
                                    f"this rate. DAC measurements capture at 192 kHz: characterised there, {MADE}.")
    # a loopback here without its swap, complete elsewhere: what standing says it is, never hidden
    half = _full(stepsRun=["shorted", "loopback"])
    half["parts"].pop("swap")
    half["parts"].pop("polarity")
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", half, unit=serial)
    it = _items(_draw(tmp, ctl, _char(ctl))["page"])
    assert it["unbalanced|dac"].startswith(f"For DAC measurements · 48 kHz Characterised {MADE}, out of date Not run: swap")
    assert it["unbalanced|dac"].endswith(f"DAC measurements capture at 192 kHz: characterised there, {MADE}. View it")


SHEET = """
  var C = %s; QA.S.char = C; QA.S.ui.dates = 'Day first'; var lv = C.sheet.levels[0];
  QA.S.ui.charSheet = { ticks: QA.charStartTicks(C, 'unbalanced'), baselineWiring: 'unbalanced', level: lv.dbv, checks: lv.hookup.checks.map(function () { return false; }), key: lv.hookup.key };
  return { sheet: QA.pages.sheet(), card: QA.charRows() };"""


def test_the_sheets_line_beside_the_dac_part_is_the_cards_row_and_the_capture_line_in_each_case(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, fig=_full())                       # complete here (48 kHz) only
    got = window_js(tmp, SHEET % json.dumps(char), ctl.state(), {})
    beside = _text(re.search(r'data-key="unbalanced".*?<span class="muted">(.*?)</span>', got["sheet"], re.S).group(1))
    assert beside == f"At 48 kHz: Characterised {MADE}. {CAP_PART}"
    row = _items(got["card"])["unbalanced|dac"]
    assert row == f"For DAC measurements · 48 kHz Characterised {MADE} {CAP_PART} View it"
    # complete there too
    CH.keep(ctl.store, 192000, "unbalanced", _full(rate=192000), unit=ctl.qa.info.serial)
    assert _items(_draw(tmp, ctl, _char(ctl))["page"])["unbalanced|dac"].endswith(f"characterised there too, {MADE}. View it")
    # DAC measurements capturing at 384 kHz: judged against no record (none is ever made at 384 kHz), said, no advice
    at384 = _char(ctl)
    at384["dacCapture"] = {"rate": 384000}
    row = _items(_draw(tmp, ctl, at384)["page"])["unbalanced|dac"]
    assert row == (f"For DAC measurements · 48 kHz Characterised {MADE} DAC measurements capture at 384 kHz: the analyzer is "
                   "never characterised at that rate, so their results that need it read “not judged”. View it")


def test_with_no_analyzer_the_other_analyzers_are_labelled_at_the_rate_the_card_speaks_for(app):
    c, ctl, tmp = app
    _put(ctl, "OTHER_8", [_base(192000, "unbalanced")])
    ctl.settings["analyzer"]["rate"] = 384000
    char = _char(ctl)
    assert char["connected"] is False and char["cardRate"] == 192000
    others = _draw(tmp, ctl, char)["welcome"].split('<details class="char-others"')[1]
    assert _items(others)["unbalanced|analogue"] == f"For analogue measurements · 192 kHz Characterised {DAY}"


OPEN_LATE = """
  var C = %s; QA.S.char = C; var gates = [];
  QA.post = function (p) { return p === '/api/v1/analyzer/characterise/prepare' ? new Promise(function (res) { gates.push(res); }) : new Promise(function () {}); };
  var settle = async function () { for (var k = 0; k < 50; k++) await Promise.resolve(); };
  var first = QA.actions['char-open']({ dataset: { wiring: 'unbalanced' } });
  var second = QA.actions['char-open']({ dataset: { wiring: 'balanced' } });
  gates[1](JSON.parse(JSON.stringify(C))); await second; await settle();
  gates[0](JSON.parse(JSON.stringify(C))); await first; await settle();
  done(QA.S.ui.charSheet && QA.S.ui.charSheet.baselineWiring);"""


def test_a_late_answer_to_the_button_never_opens_the_other_wiring(app):
    c, ctl, tmp = app
    assert window_js_async(tmp, OPEN_LATE % json.dumps(_connected(c, ctl)), ctl.state(), {}) == "balanced"
