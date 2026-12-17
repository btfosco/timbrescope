"""The Mac-to-DAC path said for a first-time reader (0.39.0): the DAC check by one name and a way to it, the balanced
inputs' banner, the (i)s each its own, the bins at the DAC's capture rate, a run in progress said so, the route by the
setting's words, one head per by-tone column, the noted mark no letter, "Clock timing" on every page."""
import html
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import DEVICE, window_js, app     # noqa: E402,F401  (app: the fixture)

from app import present as PR  # noqa: E402
from app import present_check as PC  # noqa: E402

from dac import names as NM  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _js(c, ctl, tmp, body, ui=None):
    out = window_js(tmp, body, ctl.state(), c.schema(), ui)
    return html.unescape(out) if isinstance(out, str) else out


# -- C1: the DAC check, one name, and the way to it --------------------------------------------------------------------
def test_a_run_refused_for_want_of_the_dac_check_says_so_in_the_window_s_words_with_the_page(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    hk = c.hookup()
    c.confirm_hookup("test", checks=[True] * len(hk["checks"]), key=hk["key"])
    with pytest.raises(Exception) as e:
        c.run("thd")
    body = getattr(e.value, "body", None) or {}
    assert getattr(e.value, "code", "") == "dac_not_checked", str(e.value)
    assert "POST /api/v1/dac/check" in e.value.message                  # (the API's words keep their pointer for programs)
    assert body.get("page") == "dac" and body.get("say") == ctl._dac_not_checked_say(ctl.settings)
    say = body["say"]
    assert say == "Not run: this DAC has not been checked at PCM 48 kHz 24-bit. Open DAC: device and path and press Run."
    assert "/api/" not in say


def test_the_refusal_is_a_message_of_the_page_with_a_button_to_the_dac_page(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    got = _js(c, ctl, tmp, "QA.S.server.view.page = 'thd'; QA.S.ui.refused = { page: 'thd', text: 'Not run: this DAC has not been checked at PCM 48 kHz 24-bit. Open DAC: device and path and press Run.', run: null };"
              " return QA.pages.banners();")
    assert 'class="banner bad refused" role="alert"' in got and 'data-act="nav" data-page="dac">Open DAC: device and path</button>' in got
    # (a run made since: the message is gone)
    gone = _js(c, ctl, tmp, "QA.S.server.view.page = 'thd'; QA.S.server.current = { thd: 'r0009' }; QA.S.ui.refused = { page: 'thd', text: 'Not run.', run: null }; return QA.pages.banners();")
    assert "refused" not in gone


def test_the_dac_check_running_is_said_so_and_its_progress_named_the_dac_check(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    got = _js(c, ctl, tmp, "QA.S.server.job = { state: 'running', kind: 'measure', progress: { measurement: 'dac', n: 30, k: 1 } };"
              " return { line: QA.pages.runLine('dac'), head: QA.progressHead(QA.S.server.job), now: QA.present.dacSetNow() };")
    assert got["line"].startswith("Running now") and "Not run yet" not in got["line"]
    assert got["head"] == "The DAC check" and "the DAC check is running" in html.unescape(got["now"])


# -- C3: the balanced inputs' banner ---------------------------------------------------------------------------------
def test_the_balanced_inputs_banner_says_what_is_so_and_what_to_do(app):
    c, ctl, tmp = app
    words = _js(c, ctl, tmp, "return QA.charJudgedWords({ state: 'notBuilt', wiring: 'balanced', rate: 192000 });")
    assert words.startswith("The signal path uses the balanced inputs.") and "set the inputs unbalanced on Signal path (the hookup check then shows that wiring)" in words
    assert "then characterise the analyzer if it is not yet" in words
    assert "not judged against its own noise and distortion" in words


# -- A2: each (i) its own ----------------------------------------------------------------------------------------------
def test_the_dac_check_cards_carry_their_own_topics():
    assert PC.TOPIC["l2V"] == "max_output_level" and PC.TOPIC["#fullScale"] == "dac_extrapolated_fs"
    assert PC.TOPIC["clockPpm"] == "dac_clock_offset"
    import json
    topics = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    for t in ("max_output_level", "dac_extrapolated_fs", "dac_clock_offset", "dac_polarity", "dac_set_now", "dac_conditions"):
        assert topics[t]["paras"], t
    gate = " ".join(topics["dac_gate"]["paras"])
    assert "Clock wander limit (100 ns by default)" in gate and "Clock error margin (10 dB by default)" in gate
    assert "asks" not in topics["dac_answers"]["paras"][0] and "does not ask" in topics["dac_answers"]["paras"][1]


# -- A4: the bins at the rate a DAC run captures at -----------------------------------------------------------------------
def test_a_dac_page_s_fft_sizes_give_their_bins_at_the_dac_capture_rate(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer", "capture": 192000})
    page = _js(c, ctl, tmp, "return QA.panels('thd');")
    sel = re.search(r'<select data-set="thd\.fft".*?</select>', page, re.S).group(0)
    assert "128k · 1.5 Hz bins at 192 kHz" in sel and "128k · 0.366 Hz bins" not in sel
    assert "bins 1.46 Hz apart at 192 kHz" in page


# -- B: one head per by-tone column; D: the noted mark; Clock timing ------------------------------------------------------
def test_two_parts_of_one_name_are_two_heads():
    got = PR._distinct_columns(["a", "k1", "k2", "k3"], {"a": "0 dBFS", "k1": "known distortion", "k2": "known distortion", "k3": "known distortion"})
    assert [x["name"] for x in got] == ["0 dBFS", "known distortion 1", "known distortion 2", "known distortion 3"]


def test_the_noted_mark_is_no_letter_and_the_clock_view_is_clock_timing():
    assert not re.match(r"[A-Za-z]", NM.LABELS["noted"][0]) and not re.match(r"[A-Za-z]", PR.VERDICTS["noted"])
    src = (ROOT / "app" / "present.py").read_text(encoding="utf-8")
    assert '"clock": "Clock timing"' in src and '"clock": "Clock"}' not in src


def test_the_navigator_names_the_route_by_the_setting_s_words(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    nav = _js(c, ctl, tmp, "return QA.pages.nav();")
    assert "File playback, automatic · PCM 48 kHz 24-bit" in nav and "This computer ·" not in nav
    assert "Not for a DAC" in nav and "For a DAC: Stepped frequency sweep" in nav and "Not read of a DAC" not in nav


def test_the_sequence_ending_takes_its_column_s_width_and_the_cards_buttons_a_row_of_their_own():
    css = (ROOT / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"\.recipe-run \{ container-type: inline-size; width: 100%;", css)
    # (the cards' buttons keep the last row's room at 1280 to 1439 wide: the first graph within the first screen,
    # tests/test_layout_1280_browser.py, outweighs moving them; said in the report)


# (1.3, 0.39.0) which way the DAC's own lies is said only where the reading carries a bound, from its sign alone
@pytest.mark.parametrize("bound,why,want", [
    ("<", "only 4.5 dB clear of the analyzer's own noise", "DAC's own ≤ this, only 4.5 dB clear"),
    ("≥", "only 3.2 dB clear of the analyzer's own", "DAC's own ≥ this, only 3.2 dB clear"),
    (">", "limited by the analyzer", "the DAC's own is at or above this"),
    ("≤", "", "the DAC's own is at or below this"),
])
def test_a_limited_figure_with_a_bound_says_its_direction_from_the_bound(bound, why, want):
    from app import present as PR
    c = PR.limited_why({"standing": "limited by the analyzer", "bound": bound, "why": why})
    assert c["why"] == want


@pytest.mark.parametrize("why,want", [
    ("An analyzer harmonic of unknown phase may cancel the DAC's own; no bound can be said.", "no bound: analyzer harmonics may cancel the DAC's"),
    ("only 4.5 dB clear of the analyzer's own", "no bound can be given either way"),
    ("limited by the analyzer", "no bound can be given either way"),
    ("read on ranges of different noise", "read on ranges of different noise"),
])
def test_a_limited_figure_without_a_bound_says_no_direction_and_keeps_its_reason(why, want):
    from app import present as PR
    c = PR.limited_why({"standing": "limited by the analyzer", "bound": None, "why": why})
    assert c["why"] == want and not any(w in c["why"] for w in ("≤", "≥", "below", "above"))
    if want.startswith("no bound") and not why.startswith("limited by"):
        assert c["whyWhole"] == why                                  # (its own words kept for Detail)


def _nmod(value, text, expected):
    low = {"id": "noiseModLow", "per": {"L": {"value": value, "text": text, "alt": text, "bound": ">", "standing": "limited by the analyzer", "why": "x"}}}
    exp = {"id": "noiseModLowExpected", "per": {"L": {"value": expected, "text": f"{expected} dB"}}}
    return [low, exp]


def test_noise_modulation_within_steady_noise_says_no_change_and_no_direction():
    from app import present_pages as PP
    figs = _nmod(1.52, "> 1.52 dB", 1.87)
    PP._within_steady(figs)
    c = figs[0]["per"]["L"]
    assert c["text"] == "1.52 dB" and c["bound"] is None and c["why"] == PP.STEADY_WHY and figs[0]["why"] == PP.STEADY_WHY
    assert "1.52 dB" in c["whyWhole"] and "1.87 dB" in c["whyWhole"]                       # (Detail: both figures)
    assert figs[0]["per"]["L"]["value"] == 1.52                                               # (the reading untouched)


def test_noise_modulation_above_steady_noise_keeps_its_bound_and_direction():
    from app import present_pages as PP
    figs = _nmod(2.4, "> 2.4 dB", 1.87)
    PP._within_steady(figs)
    c = figs[0]["per"]["L"]
    assert c["text"] == "> 2.4 dB" and c["bound"] == ">" and c["why"] == "x" and "why" not in figs[0]
