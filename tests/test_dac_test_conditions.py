"""The DAC's test conditions said for a first-time reader (0.39.0): the warm-up starts as not entered; a field of the
person's left empty is "not entered" everywhere; the room temperature can be typed in °F (turned into °C on entry);
the DAC hookup sheet's part "Test conditions" (optional, gates nothing), and Next run's line of what is not entered."""
import html
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import DEVICE, window_js, app     # noqa: E402,F401  (app: the fixture)

from app import settings as ST  # noqa: E402
from app import shown as SH  # noqa: E402
from dac import capture  # noqa: E402
from dac.meas import aes17 as A17  # noqa: E402

KEYS = ("dac.supply", "dac.warmupMin", "dac.temperatureC", "dac.emphasis")
# the part's opening sentence, whole
LEAD = ("Optional. Each is saved as you enter it and recorded with the results. One left empty adds a note to the results "
        "that they depart from AES17 there. These four are also on the DAC page (de-emphasis under DUT specifications).")


def _js(c, ctl, tmp, body, ui=None):
    out = window_js(tmp, body, ctl.state(), c.schema(), ui)
    return html.unescape(out) if isinstance(out, str) else out


def _sheet(c, ctl, tmp, extra="", ui=None):
    body = ("var hk = QA.S.server.hookup; QA.S.ui.sheet = { action: 'run', meas: 'thd', checks: hk.checks.map(function () { return false; }), why: false, key: hk.key };"
            + extra + " return QA.pages.sheet();")
    return _js(c, ctl, tmp, body, ui)


def _conds(sheet):
    m = re.search(r'<div class="conds"[^>]*>(.*)', sheet, re.S)
    return m.group(1) if m else ""


# -- the warm-up's default (the owner, 17 December 2026) ---------------------------------------------------------------
def test_the_warm_up_starts_as_not_entered_and_a_new_run_departs_for_it():
    assert ST.SCHEMA["dac"]["warmupMin"].default == 0.0
    assert ST.DAC_WARMUP_MIN == capture.WARM_UP_DEFAULT_S / 60.0 == 5.0       # the standard's figure, unchanged
    got = A17.condition_departures(ST.defaults())
    assert A17.WARMUP_NOT_STATED in got and A17.TEMPERATURE_NOT_STATED in got
    assert A17.WARMUP_NOT_STATED not in A17.condition_departures({"dac": dict(ST.defaults()["dac"], warmupMin=5.0)})


def test_a_departure_for_a_condition_not_entered_says_where_to_enter_it_in_both_passes():
    for stored, where in ((A17.TEMPERATURE_NOT_STATED, "Test conditions, DAC page"), (A17.WARMUP_NOT_STATED, "Test conditions, DAC page"),
                          ("AES17 4.2: the DAC's supply is not stated", "Test conditions, DAC page"),
                          (A17.EMPHASIS_UNSTATED, "DUT specifications, DAC page")):
        said = SH._plain0(stored)
        assert "not entered (" + where + ")" in said and "not stated" not in said, said


# -- the sheet's Test conditions -------------------------------------------------------------------------------------------
def test_the_sheet_with_nothing_entered_shows_a_box_for_each_condition_and_gates_nothing(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    hk = c.hookup()
    assert hk["dac"] is True
    sheet = _sheet(c, ctl, tmp)
    part = _conds(sheet)
    assert "Test conditions" in sheet and LEAD in part
    assert "Under the checks: Test conditions, optional." in sheet
    for k in KEYS:
        assert f'data-set="{k}"' in part, k
    assert 'data-act="cond-change"' not in part
    # the ticks are the hookup's, as many as before; the confirm button waits on them alone
    assert sheet.count('data-act="hookup-check"') == len(hk["checks"])
    assert re.search(r'data-act="hookup-confirm"[^>]*disabled', sheet)
    ticked = _sheet(c, ctl, tmp, " QA.S.ui.sheet.checks = hk.checks.map(function () { return true; });")
    assert not re.search(r'data-act="hookup-confirm"[^>]*disabled', ticked)
    # confirmed with every box empty: as before
    c.confirm_hookup("test", checks=[True] * len(hk["checks"]), key=hk["key"])
    assert c.hookup()["confirmed"]


def test_an_entered_condition_is_its_value_with_change_and_change_opens_its_box_in_place(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer", "warmupMin": 30, "temperatureC": 22.2})
    key = c.hookup()["key"]
    part = _conds(_sheet(c, ctl, tmp))
    assert re.search(r'Warm-up time</span> <span class="cond-value">30 min</span> <button[^>]*data-act="cond-change" data-k="warmupMin"', part)
    assert "22.2 °C" in part and 'data-set="dac.warmupMin"' not in part and 'data-set="dac.temperatureC"' not in part
    assert 'data-set="dac.supply"' in part and 'data-set="dac.emphasis"' in part
    # Change: that one line becomes its box, holding the value; the ticks stay as they were
    opened = _js(c, ctl, tmp, "var hk = QA.S.server.hookup; QA.S.ui.sheet = { action: 'run', meas: 'thd', checks: hk.checks.map(function (x, i) { return i === 0; }), why: false, key: hk.key };"
                 " QA.pages.sheet(); QA.S.ui.sheet.condOpen.warmupMin = true; var h = QA.pages.sheet(); return { h: h, checks: QA.S.ui.sheet.checks };")
    assert re.search(r'<input data-set="dac\.warmupMin"[^>]*value="30"', html.unescape(opened["h"]))
    assert opened["checks"][0] is True and not any(opened["checks"][1:])
    # the conditions are no part of the hookup: entering them never asks the hookup again
    c.set(dac={"warmupMin": 45, "supply": "Its own mains supply", "emphasis": "No emphasis control"})
    assert c.hookup()["key"] == key


def test_the_sheet_with_all_entered_and_the_dac_page_are_one_setting(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer", "warmupMin": 12, "temperatureC": 21.5, "supply": "USB bus",
               "emphasis": "No emphasis control"})
    part = _conds(_sheet(c, ctl, tmp))
    assert part.count('data-act="cond-change"') == 4 and "data-set=" not in part
    assert "12 min" in part and "21.5 °C" in part and "USB bus" in part and "No emphasis control" in part
    page = _js(c, ctl, tmp, "return QA.panels('dac');")
    assert re.search(r'<input data-set="dac\.warmupMin"[^>]*value="12"', page)


def test_the_sheet_of_an_analogue_hookup_has_no_test_conditions(app):
    c, ctl, tmp = app
    assert not c.hookup().get("dac")
    assert "Test conditions" not in _sheet(c, ctl, tmp)


# -- the room temperature in °C or °F -------------------------------------------------------------------------------------
def test_fahrenheit_is_turned_into_celsius_on_entry(app):
    c, ctl, tmp = app
    got = _js(c, ctl, tmp, "return [QA.fToC(72), QA.fToC(32), QA.fToC(64.4), QA.fToC(82.4), QA.parseTyped('72junk', '°F'), QA.parseTyped('72,5', '°F'), QA.parseTyped('72 °F', '°F')];")
    assert got[:4] == [22.2, 0, 18, 28] and got[4] is None and got[5] == 72.5 and got[6] == 72     # (NaN comes back as null)


def test_the_temperature_box_takes_either_unit_on_the_page_and_in_the_sheet(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer", "temperatureC": 22.2})
    for where in ("return QA.panels('dac');", "var hk = QA.S.server.hookup; QA.S.ui.sheet = { action: 'run', meas: 'thd', checks: [], why: false, key: hk.key, condOpen: { temperatureC: true } }; return QA.pages.sheet();"):
        c_ = _js(c, ctl, tmp, where)
        assert 'data-act="temp-unit" data-u="C"' in c_ and 'data-act="temp-unit" data-u="F"' in c_
        assert re.search(r'<input data-set="dac\.temperatureC"[^>]*value="22\.2"', c_) and "data-fahrenheit" not in c_
        f_ = _js(c, ctl, tmp, where, {"tempUnit": "F"})
        # (the °F box is for typing one entry: it never shows the stored value in °F)
        assert re.search(r'<input data-set="dac\.temperatureC" data-fahrenheit="1"[^>]*data-unit="°F"[^>]*value=""', f_), where
        plain = re.sub(r"<[^>]+>", "", f_).replace("\u00a0", " ")
        # (the hookup sheet keeps its own words, the page has the shorter ones)
        assert ("Enter 32.1 to 140 °F · 22.2 °C saved" in plain) is ("panels" in where) and ("Saved now: 22.2 °C." in plain) is ("sheet" in where)
        assert "72" not in re.search(r'<input data-set="dac\.temperatureC"[^>]*>', f_).group(0)
    # the API is unchanged: °C, the limits on the value in °C
    c.set(dac={"temperatureC": 30.0})
    assert c.settings()["dac"]["temperatureC"] == 30.0
    with pytest.raises(Exception):
        c.set(dac={"temperatureC": 65.6})            # 150 °F: past the 60 °C the setting takes


SHEET_WORDS = {      # what the hookup sheet's Test conditions say under each box, as they did before the settings' texts were shortened
    "supply": {"": "What powers the DAC, as typed."},
    "warmupMin": {0: "AES17 asks for the maker’s warm-up, or 5 minutes when none is given.",
                  7: "7 min, as entered: the program does not time it. AES17 asks for the maker’s warm-up, or 5 minutes when none is given."},
    "temperatureC": {0: "AES17 measures at 23 ± 5 °C unless the maker says otherwise.", 22: "22 °C: within AES17’s 23 ± 5 °C.",
                     31: "31 °C is outside AES17’s 23 ± 5 °C: a departure, unless the maker specifies other conditions (say so under DUT filter, mode and firmware)."},
    "emphasis": {"Not stated": "Not entered: the results AES17 asks for at each de-emphasis setting are marked as departing from AES17.",
                 "No emphasis control": "Recorded with every result.", "Off (supplementary)": "Not the recommended setting: the results are labelled supplementary."}}


def test_the_hookup_sheet_s_test_conditions_keep_their_words_whatever_show_descriptions_says(app):
    """The hookup confirmation is not touched by the shorter texts or by Show descriptions: one line under each box, as it was."""
    c, ctl, tmp = app
    sheet = "return QA.condRows({ supply: true, warmupMin: true, temperatureC: true, emphasis: true });"
    for key, by in SHEET_WORDS.items():
        for v, words in by.items():
            c.set(dac={"source": "Test files", "player": "This computer", key: v})
            both = [_js(c, ctl, tmp, sheet, {"why": on}) for on in (True, False)]
            assert both[0] == both[1], (key, v)
            row = re.search(r'<div class="cond-box" data-cond="' + key + r'">(.*?)(?=<div class="cond-box"|$)', both[0], re.S).group(1)
            said = re.sub(r"<summary>More</summary>", "", row)
            said = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", said[said.index('<div class="hint'):])).replace("\u00a0", " ").strip()
            assert said == words and row.count('class="hint') == 1, (key, v, said)


def test_an_empty_temperature_or_zero_is_not_entered_in_either_unit(app):
    c, ctl, tmp = app
    for ui in (None, {"tempUnit": "F"}):
        page = _js(c, ctl, tmp, "return QA.panels('dac');", ui)
        assert "⚠ AES17 measures at 23 ± 5 °C" in page.replace("\u00a0", " ") and "outside AES17’s" not in page and "Within AES17’s" not in page and "0: not entered" not in page
        assert re.search(r'<input data-set="dac\.temperatureC"[^>]*value=""[^>]*placeholder="not entered"', page)


# -- Next run and the table: "not entered" ---------------------------------------------------------------------------------
def test_next_run_names_the_conditions_not_entered_with_the_way_to_them(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    nr = _js(c, ctl, tmp, "return QA.pages.nextRun('thd');")
    assert "Not entered: DUT power supply, warm-up time, room temperature, DUT de-emphasis." in nr
    assert 'data-act="open-conditions"' in nr and "Test conditions" in nr
    assert "File playback, automatic" in nr and "This computer," not in nr
    c.set(dac={"warmupMin": 10, "temperatureC": 22.0, "supply": "USB bus", "emphasis": "No emphasis control"})
    assert "Not entered" not in _js(c, ctl, tmp, "return QA.pages.nextRun('thd');")


def test_next_run_says_the_settling_time_for_an_audio_device_and_a_configuration_unlike_the_dac_s(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device", "device": DEVICE, "settleS": 2.0, "output": "Unbalanced"}, path={"mode": "Balanced"})
    nr = _js(c, ctl, tmp, "return QA.pages.nextRun('thd');")
    assert "after 2 s to settle" in nr and "IN L, R balanced, unlike the DAC’s outputs" in nr and "fed" not in nr


def test_the_dac_as_set_now_says_not_entered_for_each_empty_field(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    t = _js(c, ctl, tmp, "return QA.present.dacSetNow();")
    for name in ("Warm-up time", "Room temperature", "DUT power supply", "DUT audio format", "Mains voltage", "DUT de-emphasis"):
        assert re.search(re.escape(name) + r'</th><td class="w"><span class="dash">not entered</span>', t), name
    for old in ("(not given)", "(not stated)", "(not known)", "not asked", "Not asked"):
        assert old not in t, old
    # its (i) opens its own topic; its label stays "About the DAC", held at its name position (tests/test_name_positions.py)
    assert 'data-topic="dac_set_now"' in t and 'aria-label="About the DAC"' in t
