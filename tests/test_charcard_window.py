"""The Analyzer characterisation card at every rate (the owner, 16 December 2026: "Have char run at all possible
rates ... these char results should be transparent and obvious to the user"), the window's side: per input wiring, per
kind (analogue measurements, DAC measurements), one line per rate, each from that rate's own record: "Characterised
<day>", "Not characterised", "Not supported in this version", or out of date or failed with its reason; the DAC kind's
384 kHz line saying the capture check's state, with the one button that runs its part with a DAC; no rate standing
for another ("speaks for 192 kHz" and "Characterised at 96 kHz, not at 48 kHz" are gone); one choice of wiring, a line
naming per rate what would be written over, one Characterise button; the sheet's whole time; the ending a line per
rate; the banner and a DAC result's notice naming the rate DAC measurements capture at; every day in the window's date
style; never "kept"; the same on the Welcome page; the other analyzers' fold acting on nothing.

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
RATES = (48000, 96000, 192000)
AT384 = "Capture only: the analyzer does not play at 384 kHz, so it cannot be characterised at this rate."
V384 = "View 384 kHz check results"
GONE = ("speaks for", "Characterised at", "not at 48 kHz", "DAC measurements capture at", "Choose 192 kHz", "kept")


def _connected(c, ctl, bases=(), figs=()):
    """The demo analyzer connected, with baselines and DAC records (each (rate, figures), saved as a run saves it)."""
    if not (ctl.qa is not None and ctl.qa.connected):
        c.connect(demo=True)
    serial = ctl.qa.info.serial
    if bases:
        _put(ctl, serial, list(bases))
    for rate, fig in figs:
        CH.keep(ctl.store, rate, "unbalanced", fig, unit=serial)
    return _char(ctl)


def _char(ctl):
    return json.loads(json.dumps(ctl.characterisation()))


def _text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _items(h):
    """{'wiring|kind|rate': the line's words} of the card's list."""
    return {k: _text(v) for k, v in re.findall(r'<li class="char-item[^"]*" data-item="([^"]+)">(.*?)</li>', h, re.S)}


DRAW = """
  QA.S.char = %s; QA.S.ui.dates = %s; %s
  return { page: QA.charRows(), welcome: QA.charCard('welcome') };"""


def _draw(tmp, ctl, char, pre="", dates="Day first"):
    return window_js(tmp, DRAW % (json.dumps(char), json.dumps(dates), pre), ctl.state(), {})


def test_with_nothing_saved_every_rate_says_not_characterised_on_its_own_line(app):
    c, ctl, tmp = app
    got = _draw(tmp, ctl, _connected(c, ctl))
    for where in ("page", "welcome"):
        h = got[where]
        it = _items(h)
        for w in ("unbalanced", "balanced"):
            for r in RATES:
                assert it[f"{w}|analogue|{r}"] == f"{r // 1000} kHz Not characterised", (where, it)
        # (since 0.51.0 balanced inputs are characterised for DAC measurements too: a line per rate, as unbalanced)
        for w in ("unbalanced", "balanced"):
            for r in RATES:
                assert it[f"{w}|dac|{r}"] == f"{r // 1000} kHz Not characterised", (where, it)
        assert "balanced|dac" not in it and "Not supported in this version" not in _text(h)
        assert it["unbalanced|dac|384000"] == f"384 kHz Not checked Part 1 of 2 (nothing playing) is a tick in Characterise, with the inputs shorted. Part 2 of 2 (with a DAC) runs from the 384 kHz check on the Analyzer page. {AT384}"
        # one line per row, grouped by wiring and kind under real heads; no table, nothing hyphenated
        assert "<table" not in h and "hyphens" not in h
        assert [_text(x) for x in re.findall(r'<h3 class="char-wgroup-head">(.*?)</h3>', h, re.S)] == ["Unbalanced inputs", "Balanced inputs"]
        assert [_text(x) for x in re.findall(r'<div class="char-kind-head">(.*?)</div>', h, re.S)] == [
            "For analogue measurements", "For DAC measurements"] * 2
        assert 'data-topic="char_balanced"' not in h
        assert len(re.findall(r'data-act="char-open"', h)) == 1
        assert re.search(r'>Characterise</button><span class="hint">Saves each step’s figures as soon as they are measured\.</span>', h)
        for gone in GONE:
            assert gone not in _text(h), (where, gone)


def test_one_rate_from_an_earlier_version_reads_characterised_there_and_not_characterised_at_the_others(app):
    c, ctl, tmp = app
    # 0.36.0 at 48 kHz: its loopback there only, its noise carried into the other rates' records
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], figs=[(48000, _full())])
    h = _draw(tmp, ctl, char)["page"]
    it = _items(h)
    assert it["unbalanced|analogue|48000"] == f"48 kHz Characterised {DAY}"
    assert it["unbalanced|analogue|96000"] == "96 kHz Not characterised"
    assert it["unbalanced|dac|48000"] == f"48 kHz Characterised {MADE}"
    # (an earlier version's copy of the noise: nothing to tell, so nothing said under it)
    assert it["unbalanced|dac|96000"] == "96 kHz Not characterised"
    assert it["unbalanced|dac|192000"] == "192 kHz Not characterised"
    for gone in GONE:
        assert gone not in _text(h), gone
    assert len(re.findall(r'data-act="char-view"', h)) == 1


def test_every_rate_characterised_and_a_reason_the_same_at_each_said_once(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(r, "unbalanced") for r in RATES],
                      figs=[(r, _full(rate=r, polarityKnown=False)) for r in RATES])
    h = _draw(tmp, ctl, char)["page"]
    it = _items(h)
    for r in RATES:
        assert it[f"unbalanced|analogue|{r}"] == f"{r // 1000} kHz Characterised {DAY}"
        assert it[f"unbalanced|dac|{r}"] == f"{r // 1000} kHz Characterised {MADE}"
    assert _text(h).count("channel polarity") == 1
    assert "At 48, 96 and 192 kHz, not measured: channel polarity. In Characterise, tick Polarity to measure it." in _text(h)


def test_a_rate_out_of_date_or_flagged_says_so_with_its_reason_at_that_rate_only(app):
    c, ctl, tmp = app
    old = _full(rate=96000)
    for p in old["parts"].values():
        p["firmware"] = 59
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced"), _base(192000, "unbalanced", flags=["noise", "thd"])],
                      figs=[(48000, _full()), (192000, _full(rate=192000))])
    BL.keep_characterisation(ctl.store, 96000, "unbalanced", old, unit=ctl.qa.info.serial)
    it = _items(_draw(tmp, ctl, _char(ctl))["page"])
    assert it["unbalanced|dac|96000"] == f"96 kHz Characterised {MADE}, out of date Made with firmware 59, and this unit now runs 60. DAC results at this rate are not judged until it is characterised again."
    assert it["unbalanced|dac|48000"] == f"48 kHz Characterised {MADE}"
    assert it["unbalanced|analogue|192000"] == (f"192 kHz Characterised {DAY}, flagged Its noise and distortion failed their "
                                                "limit or a healthy analyzer’s figures; analogue results are still set against it.")


def _with384(char, quiet=None, dac=None, available=False, failed=None):
    c = dict(char["check384"])
    c["parts"] = [{"key": "quiet", "name": "Part 1 of 2 (nothing playing)", "state": quiet or "none", "made": "2026-12-16T10:00:00Z" if quiet else None},
                  {"key": "dac", "name": "Part 2 of 2 (with a DAC)", "state": dac or "none", "made": "2026-12-16T11:00:00Z" if dac else None}]
    c.update(available=available, checkedAt="2026-12-16T11:00:00Z" if available else None, failed=failed)
    return dict(char, check384=c)


def test_the_384_khz_line_says_the_capture_checks_state_and_offers_its_part_with_a_dac(app):
    # (0.54.0: with a project open; with none its part with a DAC cannot run, tests/test_analyzer_place.py)
    c, ctl, tmp = app
    char = _connected(c, ctl)
    c.new_project("One", dut="none")
    line = lambda ch: _items(_draw(tmp, ctl, ch)["page"])["unbalanced|dac|384000"]   # noqa: E731
    assert line(_with384(char, quiet="passed")) == f"384 kHz Part 2 not run Part 1 of 2 (nothing playing) passed 16 Dec 2026. Part 2 needs a DAC attached and set up. {AT384} Run part 2 (with a DAC) {V384}"
    h = _draw(tmp, ctl, _with384(char, quiet="passed"))["page"]
    assert re.search(r'data-act="c384-run" data-part="dac"', h)
    assert line(_with384(char, quiet="passed", dac="passed", available=True)) == f"384 kHz Check passed 16 Dec 2026 384 kHz · capture only can be chosen in the sample-rate bar. DAC results at 384 kHz are not judged. The analyzer does not play at 384 kHz, so it cannot be characterised at that rate. {V384}"
    failed = {"part": "quiet", "words": "Noise, 20 Hz to 80 kHz, +6 dBV range, IN L: +2.31 dB, limit ±1 dB"}
    assert line(_with384(char, quiet="failed", failed=failed)) == (
        f"384 kHz Failed 16 Dec 2026 Part 1 of 2 (nothing playing): Noise, 20 Hz to 80 kHz, +6 dBV range, IN L: +2.31 dB, limit ±1 dB. {AT384} {V384}")
    assert line(_with384(char, quiet="otherFirmware")).startswith("384 kHz Checked with other firmware It counts as not checked")
    # the analyzer at 384 kHz: nothing on the card speaks for another rate
    at = _with384(char, quiet="passed")
    at.update(rate=384000, cardRate=192000)
    for gone in GONE:
        assert gone not in _text(_draw(tmp, ctl, at)["page"]), gone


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
           note: /With balanced inputs, Characterise makes only the baseline for analogue measurements\\./.test(h) };"""


def _select(tmp, ctl, char, pre=""):
    return window_js(tmp, SELECT % (json.dumps(char), pre), ctl.state(), {})



def test_the_selector_starts_at_the_projects_wiring_and_keeps_the_persons_choice(app):
    # (changed on purpose, 0.44.0: it starts at the open project's input wiring, unbalanced with none open, no longer
    # at the first wiring with something missing; the person's choice is kept for the window session, whatever unit)
    c, ctl, tmp = app
    s = _select(tmp, ctl, _connected(c, ctl))
    assert s["on"] == "unbalanced" and s["group"] and s["go"] == "unbalanced" and s["line"] == ""
    char = _connected(c, ctl, bases=[_base(r, "unbalanced") for r in RATES], figs=[(r, _full(rate=r)) for r in RATES])
    s = _select(tmp, ctl, char)
    assert s["on"] == "unbalanced" and s["go"] == "unbalanced" and not s["note"]
    s = _select(tmp, ctl, char, "QA.S.ui.charPick = { v: 'balanced' };")
    # (since 0.51.0 no note that balanced inputs get the baseline alone: they get the whole procedure)
    assert s["on"] == "balanced" and s["go"] == "balanced" and not s["note"] and s["line"] == ""
    s = _select(tmp, ctl, char, "QA.S.ui.charPick = { unit: 'U-SOMEONE-ELSE', v: 'balanced' };")
    assert s["on"] == "balanced"


def test_the_replace_line_names_per_rate_exactly_what_will_be_written_and_never_the_other_wirings(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], figs=[(48000, _full())])
    mine = "QA.S.ui.charPick = { unit: QA.S.char.unit.label, v: '%s' };"
    s = _select(tmp, ctl, char, mine % "unbalanced")
    # a line per rate, each part with its own date (the polarity ticked: 96 and 192 kHz lack it)
    assert s["line"] == ("With the default ticks, a characterisation replaces:\n"
                         f"At 48 kHz: the unbalanced baseline of {DAY} and the DAC characterisation with the polarity of {MADE}.\n"
                         f"At 96 kHz: the DAC characterisation’s shorted inputs’ noise of {MADE}.\n"
                         f"At 192 kHz: the DAC characterisation’s shorted inputs’ noise of {MADE}."), s["line"]
    assert s["live"] and s["welcomeLine"] == s["line"] and ";" not in s["line"]
    char = _connected(c, ctl, bases=[_base(96000, "balanced", at="2026-12-14T10:00:00Z")])
    assert _select(tmp, ctl, char, mine % "balanced")["line"] == "With the default ticks, a characterisation replaces:\nAt 96 kHz: the balanced baseline of 14 Dec 2026."
    # the same at every rate: one line
    for r in (48000, 192000):
        _put(ctl, ctl.qa.info.serial, [_base(r, "balanced", at="2026-12-14T10:00:00Z")])
    assert _select(tmp, ctl, _char(ctl), mine % "balanced")["line"] == (
        "With the default ticks, a characterisation replaces:\nAt 48, 96 and 192 kHz: the balanced baseline of 14 Dec 2026.")


def test_characterise_opens_the_sheet_with_that_wiring_its_steps_ticked_and_the_line_follows_the_ticks(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], figs=[(48000, _full())])
    got = window_js_async(tmp, OPEN % json.dumps(char), ctl.state(), {})
    u = got["unbalanced"]
    # (the polarity ticked: the records at 96 and 192 kHz lack it)
    assert u["wiring"] == "unbalanced" and u["ticked"] == ["baseline", "check384", "polarity", "unbalanced"] and u["auto"] and not u["kept"]
    assert u["line"].startswith(f"Replaces:\nAt 48 kHz: the unbalanced baseline of {DAY} and the DAC characterisation")
    assert got["untick"] == f"Replaces:\nAt 48 kHz: the unbalanced baseline of {DAY} and the DAC characterisation’s polarity of {MADE}."
    assert got["none"] == ""                             # every part unticked: nothing replaced, nothing said
    # (since 0.51.0 balanced inputs get the DAC characterisation too, ticked with the options as the app ticks them;
    # nothing balanced is saved yet, so nothing is replaced)
    assert got["balanced"]["wiring"] == "balanced" and got["balanced"]["ticked"] == ["balanced", "baseline", "check384", "polarity"]
    assert got["balanced"]["line"] == ""


SHEET = """
  var C = %s; QA.S.char = C; QA.S.ui.dates = 'Day first'; var lv = C.sheet.levels[0];
  QA.S.ui.charSheet = { ticks: QA.charStartTicks(C, 'unbalanced'), baselineWiring: 'unbalanced', level: lv.dbv, checks: lv.hookup.checks.map(function () { return false; }), key: lv.hookup.key };
  return { sheet: QA.pages.sheet() };"""


def test_the_sheet_says_each_rates_state_beside_a_part_and_the_whole_runs_time(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, figs=[(48000, _full())])
    sheet = window_js(tmp, SHEET % json.dumps(char), ctl.state(), {})["sheet"]
    beside = _text(re.search(r'data-key="unbalanced".*?<span class="muted">(.*?)</span>', sheet, re.S).group(1))
    assert beside == f"48 kHz: characterised {MADE}; 96 kHz: not characterised; 192 kHz: not characterised."
    t = _text(sheet)
    # as the app plans it (CH.run_plan): the changes of rate the run makes from 48 kHz, each with its own wait (the
    # simulated unit's: none)
    plan = char["sheet"]["plans"]["unbalanced,baseline:unbalanced,polarity,check384"]
    m = re.search(r"Every part but the 384 kHz check is saved for each of 48, 96 and 192 kHz\. The ticked parts take about (\d+) "
                  r"minutes? in all, with the rewiring and (\d+) changes of rate\. No wait follows a change of rate: demo mode does not wait\.", t)
    assert m, t
    assert int(m.group(2)) == plan["changes"] and int(m.group(1)) == max(1, round(plan["minutes"])), (m.groups(), plan)
    assert "speaks for" not in t and "kept" not in t.lower()


BANNER = """
  QA.S.ui.dates = 'Day first'; QA.S.char = { connected: false, others: [] };
  var j = %s; QA.S.server.job = j; QA.S.ui.charView = { job: j.id };
  return { banner: QA.charEnding(), readout: (j.results[0] || {}).readout ? QA.charReadoutSheet() : '' };"""


def _banner(tmp, ctl, j):
    return {k: _text(v) for k, v in window_js(tmp, BANNER % json.dumps(j), ctl.state(), {}).items()}


def test_the_ending_says_for_which_unit_and_a_line_per_rate(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    ctl.patch_settings({"analyzer": {"settle": 0.1}})          # (every part at three rates: no long waits)
    ctl.qa.settle_s = 0.0
    who = "QA403 " + ctl.characterisation()["unit"]["label"]
    keys = ["shorted", "loopback", "swap"]
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl)), stop_at="shorted")
    b = _banner(tmp, ctl, j)["banner"]
    assert b.startswith(f"Nothing was saved for {who}. The characterisation stopped before it finished (cancelled)."), b
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl), check384=True))
    b = _banner(tmp, ctl, j)
    assert b["banner"].startswith(f"Saved for {who} as each step finished. Characterisation finished, "), b
    for r in RATES:
        assert f"{r // 1000} kHz: saved for DAC measurements (unbalanced inputs)." in b["banner"], b
    assert "384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) passed; part 2 (with a DAC) is still to run: Run part 2 (with a DAC) on the Analyzer characterisation card's 384 kHz line." in b["banner"]
    assert "kept" not in b["banner"]
    # the readout: a choice of rate, each its own record
    h = window_js(tmp, BANNER % json.dumps(j), ctl.state(), {})["readout"]
    assert [x for x in re.findall(r'data-act="char-view-rate" data-v="(\d+)"', h)] == ["48000", "96000", "192000"]


JUDGED = """
  QA.S.char = %s; var s = QA.settings(); s.dac.source = 'Test files'; s.path.mode = 'Unbalanced';
  return QA.charWanted();"""


def test_the_banner_names_the_rate_dac_measurements_capture_at(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, figs=[(48000, _full())])
    # (since 0.51.0 the words name the inputs the record is for: each wiring has its own)
    for state, rate, want in (("partial", 192000, "The analyzer is not characterised for unbalanced inputs at 192 kHz, the rate DAC measurements capture at: their results are marked “not judged”."),
                              ("notSupported", 384000, "DAC capture rate is 384 kHz (DAC: device and path): the analyzer cannot be characterised at that rate, so DAC results are not judged against its own noise and distortion."),
                              ("current", 48000, "")):
        ch = dict(char, dacJudged={"kind": "dac", "wiring": "unbalanced", "rate": rate, "state": state})
        got = _text(window_js(tmp, JUDGED % json.dumps(ch), ctl.state(), c.schema()) or "")
        # (no button where nothing can be made: at 384 kHz)
        # (0.39.0: the button says where it takes the person)
        assert got == (want + (" Characterise the analyzer" if state != "notSupported" else "") if want else ""), (state, got)


def test_with_no_analyzer_the_card_says_so_and_the_other_analyzers_fold_stays_acting_on_nothing(app):
    c, ctl, tmp = app
    _put(ctl, "OTHER_7", [_base(48000, "unbalanced")])
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", _full(), unit="OTHER_7")
    char = _char(ctl)
    assert char["connected"] is False
    w = _draw(tmp, ctl, char)["welcome"]
    assert "its own figures are saved for the unit" in w and "char-pick" not in w
    others = w.split('<details class="char-others"')[1]
    assert "1 other analyzer with figures saved" in _text(others)
    assert not re.search(r"data-act=", others) and "data-topic" not in others
    it = _items(others)
    assert it["unbalanced|analogue|48000"] == f"48 kHz Characterised {DAY}"
    assert it["unbalanced|dac|48000"] == f"48 kHz Characterised {MADE}"
    assert it["unbalanced|analogue|96000"] == "96 kHz Not characterised"
    assert "kept" not in _text(w).lower()


def test_every_day_follows_the_window_date_setting(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], figs=[(48000, _full())])
    for dates, day, made in (("Month first", "Dec 12, 2026", "Nov 1, 2026"), ("ISO", "2026-12-12", "2026-11-01")):
        t = _text(_draw(tmp, ctl, _with384(char, quiet="passed"), dates=dates)["page"])
        assert f"Characterised {day}" in t and f"Characterised {made}" in t, (dates, t)
        assert DAY not in t and "16 Dec 2026" not in t, (dates, t)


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
               kept: /\\bkept\\b/i.test(sheet.replace(/<[^>]+>/g, ' ')), auto: /Each part is saved automatically as it finishes/.test(sheet) };
    if (w === 'unbalanced') {
      QA.actions['char-tick']({ dataset: { key: 'unbalanced' } });           // the DAC part taken off: the line follows
      out.untick = line();
      QA.actions['char-tick']({ dataset: { key: 'baseline' } });
      QA.actions['char-tick']({ dataset: { key: 'polarity' } });
      out.none = line();
    }
    QA.S.ui.charSheet = null;
  }
  done(out);"""


def test_a_dac_as_the_source_is_said_before_the_button_and_with_nothing_to_tick_the_button_waits(app):
    c, ctl, tmp = app
    c.new_project("Window", dut="device", device="A DAC")
    c.connect(demo=True)
    c.set(dac={"source": "Test files"})
    char = _char(ctl)
    assert char["sheet"]["playsBlocked"]
    # (0.54.0: in the project itself the button closes it first, and its DAC source goes with it: nothing said of it there,
    # tests/test_close_and_characterise.py; the card with no project open, on an answer read before the close)
    assert _select(tmp, ctl, char)["dac"] == "" and _select(tmp, ctl, char).get("go") is None
    mine = "QA.S.server.project = null; QA.S.ui.charPick = { unit: QA.S.char.unit.label, v: '%s' };"
    u = _select(tmp, ctl, char, mine % "unbalanced")
    assert u["dac"].startswith("⚠ The Signal source is ") and "only the shorted inputs and the polarity can be read" in u["dac"]
    assert not u["disabled"]
    # (since 0.51.0 balanced inputs are offered what unbalanced ones are: the shorted inputs' noise still reads)
    b = _select(tmp, ctl, char, mine % "balanced")
    assert not b["disabled"] and b["dac"] == u["dac"]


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


def test_while_a_job_runs_the_button_waits(app):
    c, ctl, tmp = app
    got = _draw(tmp, ctl, _connected(c, ctl), "QA.S.server.job = { id: 'j1', kind: 'run', state: 'running', progress: {} };")
    assert re.search(r'data-act="char-open"[^>]*disabled', got["page"])
    assert re.search(r'data-act="char-open"[^>]*disabled', got["welcome"])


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


# -- put back: the sheet's dates, the 384 kHz line's figures, the endings of a cancel, a failed step and a failed write,
# a record with its loopback and no swap --------------------------------------------------------------------------------

def test_the_sheet_says_its_days_in_the_window_date_setting(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], figs=[(48000, _full())])
    for dates, day, made in (("Month first", "Dec 12, 2026", "Nov 1, 2026"), ("ISO", "2026-12-12", "2026-11-01")):
        sheet = _text(window_js(tmp, ("QA.S.ui.dates = %s; " % json.dumps(dates)) + SHEET.replace("QA.S.ui.dates = 'Day first'; ", "") % json.dumps(char),
                                ctl.state(), {})["sheet"])
        assert f"48 kHz: characterised {made}" in sheet and f"of {day}" in sheet, (dates, sheet)
        assert DAY not in sheet and MADE not in sheet, (dates, sheet)


def test_the_384_khz_lines_figures_open_the_checks_own_sheet(app):
    c, ctl, tmp = app
    char = _with384(_connected(c, ctl), quiet="failed",
                    failed={"part": "quiet", "words": "Noise, 20 Hz to 80 kHz, +6 dBV range, IN L: +2.31 dB, limit ±1 dB"})
    v = {"connected": True, "available": False, "case": "failed", "words": "Its 384 kHz check failed on 16 Dec 2026", "why": "",
         "checkedAt": None, "notMeasured": ["The response from 86 to 173 kHz."], "figureHints": {},
         "parts": [{"key": "quiet", "name": "Part 1 of 2 (nothing playing)", "hint": "h", "state": "failed", "made": "2026-12-16T10:00:00Z",
                    "firmware": 60, "notes": [], "rows": [{"figure": "Noise, 20 Hz to 80 kHz", "unit": "dB", "limit": "±1 dB",
                                                           "where": "+6 dBV range", "input": "IN L", "at384": -100.0,
                                                           "at192": -102.31, "readUnit": "dBV", "value": 2.31, "verdict": "fail"}]}]}
    got = window_js(tmp, """QA.S.char = %s; QA.S.c384 = %s; QA.S.ui.dates = 'Day first';
      var card = QA.charRows(); return { card: card, sheet: QA.c384Sheet() };""" % (json.dumps(char), json.dumps(v)), ctl.state(), {})
    assert re.search(r'data-item="unbalanced\|dac\|384000".*data-act="c384-view"', got["card"], re.S)
    t = _text(got["sheet"])
    assert "Noise, 20 Hz to 80 kHz" in t and "+2.31 dB" in t and "Fail" in t and "Export CSV" in t, t


def test_the_endings_of_a_failed_step_and_a_failed_write_say_what_was_saved(app, monkeypatch):
    c, ctl, tmp = app
    c.connect(demo=True)
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    ctl.qa.settle_s = 0.0
    who = "QA403 " + ctl.characterisation()["unit"]["label"]
    keys = ["shorted", "loopback", "swap"]
    real = CH._harmonics
    monkeypatch.setattr(CH, "_harmonics", lambda job: (_ for _ in ()).throw(RuntimeError("the analyzer stopped answering")))
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl)))
    assert j["state"] == "failed"
    b = _banner(tmp, ctl, j)["banner"]
    assert b.startswith(f"Saved for {who} as each step finished. The characterisation stopped before it finished "
                        "(the analyzer stopped answering)."), b
    assert "48 kHz: saved for DAC measurements, only the shorted inputs’ noise (unbalanced inputs); not read: the loopback and the swap." in b.replace("'", "’"), b
    monkeypatch.setattr(CH, "_harmonics", real)
    calls = {"n": 0}
    keep = BL.keep_characterisation

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(28, "No space left on device")
        return keep(*a, **kw)
    monkeypatch.setattr(BL, "keep_characterisation", flaky)
    j = _through(ctl, ctl.characterise(by="test", steps=keys, confirm=_confirm(ctl)))
    b = _banner(tmp, ctl, j)["banner"].replace("'", "’")
    assert "read but not saved: the shorted inputs’ noise (the program’s settings folder couldn’t be written" in b, b
    assert "kept" not in b


def test_a_record_with_its_loopback_and_no_swap_is_not_characterised_on_the_card(app):
    c, ctl, tmp = app
    half = _full(stepsRun=["shorted", "loopback"])
    half["parts"].pop("swap")
    half["parts"].pop("polarity")
    it = _items(_draw(tmp, ctl, _connected(c, ctl, figs=[(48000, half)]))["page"])
    assert it["unbalanced|dac|48000"] == "48 kHz Not characterised", it


def test_the_card_is_read_again_when_a_384_khz_check_ends_and_when_the_firmware_read_changes(app):
    c, ctl, tmp = app
    got = window_js(tmp, """
      var st = JSON.parse(JSON.stringify(QA.S.server)), k0 = QA.charKey(st);
      st.job = { id: 'j9', kind: 'check384', state: 'running' }; var k1 = QA.charKey(st);
      st.job.state = 'done'; var k2 = QA.charKey(st);
      st.analyzer.firmware = 61; var k3 = QA.charKey(st);
      return [k0 !== k1, k1 !== k2, k2 !== k3];""", ctl.state(), {})
    assert got == [True, True, True], got



# -- the 384 kHz line said plainly, and the card's two buttons named for what each opens (the owner, 16 December 2026) --
ROWS = """
  QA.S.char = %s; QA.S.ui.dates = 'Day first';
  var h = QA.charRows(), li = h.match(/<li class="char-kind" data-kind="unbalanced\\|dac">[\\s\\S]*?<\\/ul><\\/li>/);
  return { kind: li ? li[0] : '', narrow: QA.charCard('welcome') };"""


def test_the_384_khz_line_says_capture_only_in_every_state_and_nothing_about_the_loopback(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, figs=[(r, _full()) for r in RATES])
    c.new_project("One", dut="none")                                  # (0.54.0: with none, a line for the part with a DAC)
    failed = {"part": "quiet", "words": "Noise, 20 Hz to 80 kHz, +6 dBV range, IN L: +2.31 dB, limit ±1 dB"}
    states = {"not checked": (_with384(char), "Not checked"), "needs a DAC": (_with384(char, quiet="passed"), "Part 2 not run"),
              "verified": (_with384(char, quiet="passed", dac="passed", available=True), "Check passed 16 Dec 2026"),
              "failed": (_with384(char, quiet="failed", failed=failed), "Failed 16 Dec 2026")}
    for name, (ch, state) in states.items():
        h = _draw(tmp, ctl, ch)["page"]
        line = re.search(r'<li class="char-item[^"]*" data-item="unbalanced\|dac\|384000">(.*?)</li>', h, re.S).group(1)
        subs = [_text(x) for x in re.findall(r'<div class="char-item-sub">(.*?)</div>', line, re.S)]
        assert _text(re.search(r'<span class="char-item-state">(.*?)</span>', line, re.S).group(1)) == state, (name, line)
        # the one line, last under the state, in every state; nothing about a loopback or a reading "read"
        # (once both parts have passed, what the check got the person in its place: the closing round, D1)
        last = "384 kHz · capture only can be chosen in the sample-rate bar. DAC results at 384 kHz are not judged. The analyzer does not play at 384 kHz, so it cannot be characterised at that rate." if name == "verified" else AT384
        assert subs[-1] == last and subs.count(last) == 1, (name, subs)
        t = _text(line)
        assert "loopback" not in t and "read “not judged”" not in t and "Capture checked" not in t, (name, t)
    # its (i): three sentences at most, its hover twelve words at most, never "passed" in a DAC topic
    from app import terms  # noqa: F401
    H = json.loads((__import__("pathlib").Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["char_384"]
    para = " ".join(H["paras"])
    assert len(re.findall(r"[.!?](?:\s|$)", para)) <= 3 and len(H["hover"].split()) <= 12, H
    for want in ("play into its own inputs", "marked “not judged”", "limited by the DAC or by the analyzer itself", "both parts"):
        assert want in para, want
    assert not re.search(r"\bpass(?:ed|es)\b", para + H["hover"])


def test_the_two_buttons_name_what_each_opens_each_beside_what_it_shows(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, figs=[(r, _full()) for r in RATES])
    ch = _with384(char, quiet="passed", dac="passed", available=True)
    got = window_js(tmp, ROWS % json.dumps(ch), ctl.state(), {})
    for where in ("kind", "narrow"):
        h = got[where]
        if where == "narrow":
            h = re.search(r'<li class="char-kind" data-kind="unbalanced\|dac">.*?</ul></li>', h, re.S).group(0)
        # in order: the three rates' lines, View characterisation results, the 384 kHz line with its own button inside it
        order = [m.group(1) or m.group(2) for m in re.finditer(r'data-item="unbalanced\|dac\|(\d+)"|data-act="(char-view|c384-view)"', h)]
        assert order == ["48000", "96000", "192000", "char-view", "384000", "c384-view"], (where, order)
        assert re.search(r'<li class="char-view-row"><button[^>]*data-act="char-view"[^>]*>View characterisation results</button></li>', h), h
        line384 = re.search(r'data-item="unbalanced\|dac\|384000">(.*?)</li>', h, re.S).group(1)
        assert 'data-act="c384-view"' in line384 and ">View 384 kHz check results</button>" in line384
        for title in re.findall(r'data-act="(?:char-view|c384-view)"[^>]*title="([^"]*)"', h):
            assert 0 < len(html.unescape(title).split()) <= 12, title
        t = _text(h)
        assert "readout" not in t.lower() and "Show the figures" not in t and "View the readout" not in t
    # each dialog's title says what its button did
    v = {"connected": True, "available": True, "case": "passed", "words": "w", "parts": [], "notMeasured": []}
    sheets = window_js(tmp, """QA.S.char = %s; QA.S.c384 = %s; QA.S.ui.charView = {};
      return { c384: QA.c384Sheet(), char: QA.charReadoutSheet() };""" % (json.dumps(ch), json.dumps(v)), ctl.state(), {})
    assert re.search(r'aria-label="384 kHz check results"><h2>384 kHz check results', sheets["c384"]), sheets["c384"][:300]
    assert re.search(r'aria-label="Characterisation results"><h2>Characterisation results', sheets["char"]), sheets["char"][:300]
    assert "readout" not in _text(sheets["char"]).lower()


NOTICE = """
  QA.S.char = %s; var s = QA.settings(); s.dac.source = 'Test files'; s.path.mode = 'Unbalanced';
  QA.S.server.current = { thd: 'r1' };
  QA.S.results.thd = { runId: 'r1', results: { fs: 384000 }, present: { v: 2, measurement: 'thd', source: 'dac', notices: [] } };
  return QA.present.notices('thd');"""


def test_a_dac_result_captured_at_384_khz_has_a_notice_in_plain_words(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, figs=[(48000, _full())])
    ch = dict(char, dacJudged={"kind": "dac", "wiring": "unbalanced", "rate": 384000, "state": "notSupported"})
    got = window_js(tmp, NOTICE % json.dumps(ch), ctl.state(), c.schema())
    n = [x for x in got if x.get("cause") == "next"]
    assert len(n) == 1 and n[0]["text"] == ("DAC runs at 384 kHz are shown, but not judged against the analyzer’s own noise and distortion: it does not play "
                                           "at that rate, so it cannot be characterised there."), got
    assert n[0]["action"] is None and "loopback" not in n[0]["text"]


# -- the fix round's words, as a newcomer reads them (the cold read of 16 December 2026) --------------------------------
def test_the_card_says_what_it_holds_and_what_its_label_and_note_mean(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, figs=[(r, _full()) for r in RATES])
    t = _text(_draw(tmp, ctl, char)["page"])
    assert "This analyzer’s own noise and distortion, which results are compared with." in t
    assert "this unit’s name in exported files, in place of its serial number" in t
    assert "Saves each step’s figures as soon as they are measured." in t
    for gone in ("set against the baseline", "the label its exports carry", "not read (the level played to)", "each completed part"):
        assert gone not in t, gone


def test_the_results_dialog_says_which_set_each_rate_s_own_columns_and_every_dash_s_cause(app):
    c, ctl, tmp = app
    char = _connected(c, ctl, figs=[(r, _full()) for r in RATES])
    got = window_js(tmp, """QA.S.char = %s; QA.S.ui.dates = 'Day first'; QA.S.ui.charView = { rate: 96000 };
      return QA.charReadoutSheet();""" % json.dumps(char), ctl.state(), {})
    t = _text(got)
    assert "For DAC measurements, unbalanced inputs · made" in t and "capture rates" not in t, t[:400]
    noise = re.search(r'data-name="Each input range’s own noise"><div class="table-head num"[^>]*>(.*?)</div>', got, re.S).group(1)
    assert [_text(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", noise)] == ["Range", "L, 96 kHz", "R, 96 kHz"], noise
    heads = re.search(r'data-name="Distortion, clip points and range steps"><div class="table-head num"[^>]*>(.*?)</div>', got, re.S).group(1)
    assert [_text(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", heads)] == [
        "Range", "THD L, dBc", "THD R, dBc", "Below the range’s top", "Clip L", "Clip R", "Gain step to the next range"], heads
    note = _text(re.search(r'<div class="hint char-ro-note">(.*?)</div>', got, re.S).group(1))
    assert "in dB relative to the tone (dBc)" in note and "the mean of the channels measured (+: the next range is higher)" in note
    if "—" in _text(re.search(r'data-name="Distortion, clip points and range steps">(.*?)</div></div>', got, re.S).group(1)):
        assert "— : not measured" in note and "“Not read, and why” below says which" in note, note
    assert ">Each step<" in got and ">Each part<" not in got and "dB under" not in t and "Step up" not in t


def test_the_sample_rate_card_names_both_parts_and_what_reaches_192_khz(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("One", dut="none")                                  # (0.54.0: the card is on the page with a project open)
    got = window_js(tmp, """var out = {};
      QA.c384State = () => ({ available: false, case: 'partMissing', words: 'Part 2 of 2 (with a DAC) not run yet' }); out.missing = QA.panels('analyzer');
      QA.c384State = () => ({ available: true, case: 'passed', words: 'Both parts passed by 16 Dec 2026' }); out.offered = QA.panels('analyzer');
      return out;""", ctl.state(), c.schema())
    m, o = _text(got["missing"]), _text(got["offered"])
    # (changed on purpose, 0.44.0: 384 kHz is the rate bar's fourth choice, greyed with its reason; the switch is gone)
    # (0.60.0: why a choice is greyed out is a fact, with no warning sign, while the choice is only not to be had)
    assert "384 kHz · capture only is greyed out: part 2 of 2 (with a DAC) not run yet." in m
    assert "⚠ 384 kHz · capture only is greyed out" not in m
    assert "384 kHz · capture only" in o and "Off. On adds 384 kHz" not in o
    # (what the switch's line said, now the choice's own: what it reaches, and that nothing plays at it)
    assert 'data-tip="Measurements reach 172.8 kHz; nothing plays at this rate."' in got["offered"]
    assert "to 192 kHz." not in o.replace("up to 192 kHz", "")


def test_the_parts_list_says_saved_loads_and_dividers_in_its_toasts(app):
    c, ctl, tmp = app
    got = window_js_async(tmp, """var said = [];
      QA.toast = (t) => said.push(t);
      QA.api = async (m, u, b) => (b || { loads: [{ name: '8 Ω, 2 W' }], dividers: [{ name: '−20 dB, 10 V' }] });
      (async () => {
        await QA.actions['part-keep']({ dataset: { kind: 'loads' } });
        await QA.actions['part-keep']({ dataset: { kind: 'dividers' } });
        done(said);
      })();""", ctl.state(), {})
    assert len(got) == 2 and got[0].startswith("Added to saved loads: ") and got[1].startswith("Added to saved dividers: "), got
    assert not any("parts" in x for x in got), got


def test_every_saved_figure_stays_in_the_results_dialog_when_one_record_carries_other_rates_noise(app):
    """An earlier version characterised at 48 kHz alone, its noise saved at all three rates: the dialog has one tab, and
    under it the 96 and 192 kHz noise columns still stand, said as carried by this record (the closing round, C2)."""
    c, ctl, tmp = app
    char = _connected(c, ctl, bases=[_base(48000, "unbalanced")], figs=[(48000, _full())])
    got = window_js(tmp, """QA.S.char = %s; QA.S.ui.dates = 'Day first'; QA.S.ui.charView = {};
      return QA.charReadoutSheet();""" % json.dumps(char), ctl.state(), {})
    noise = re.search(r'data-name="Each input range’s own noise"><div class="table-head num"[^>]*>(.*?)</div>', got, re.S).group(1)
    heads = [_text(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", noise)]
    assert heads == ["Range", "L, 48 kHz", "R, 48 kHz", "L, 96 kHz", "R, 96 kHz", "L, 192 kHz", "R, 192 kHz"], heads
    assert "noise at 96 and 192 kHz saved with this record" in _text(got), _text(got)[:600]


def test_the_note_says_what_polarity_found_and_the_dialog_s_dashes_their_deliberate_causes(app):
    """The closing round, C3: an inversion found is said as found, never as "not checked"; the results dialog's dash
    note names the attenuator ranges' harmonics and the highest range's step, both left out by design."""
    c, ctl, tmp = app
    fig = _full()
    fig["polarity"] = {"L": "inverting", "R": "non-inverting"}
    fig["polarityKnown"] = False
    char = _connected(c, ctl, figs=[(r, fig) for r in RATES])
    t = _text(_draw(tmp, ctl, char)["page"])
    assert "At 48, 96 and 192 kHz, polarity: IN L read inverted; check the cell's wiring and characterise again." in t, t
    assert "channel polarity" not in t, t
    got = _text(window_js(tmp, """QA.S.char = %s; QA.S.ui.dates = 'Day first'; QA.S.ui.charView = {};
      return QA.charReadoutSheet();""" % json.dumps(char), ctl.state(), {}))
    assert "THD is not measured on the ranges with the input attenuator in, by design, and the highest range has no next range to step to." in got
