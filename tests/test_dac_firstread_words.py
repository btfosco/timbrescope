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
    # (since 0.51.0 balanced inputs are characterised: "notBuilt" is kept for a wiring this version cannot characterise,
    # said without sending the person to another wiring; a balanced project without a record is told it is not
    # characterised for balanced inputs, as an unbalanced one is)
    words = _js(c, ctl, tmp, "return QA.charJudgedWords({ state: 'notBuilt', wiring: 'mixed', rate: 192000 });")
    assert words.startswith("The signal path uses the mixed inputs.") and "the DAC can be measured as wired now, its results shown but not judged" in words
    assert "cannot characterise the analyzer for DAC measurements with mixed inputs" in words
    assert "not judged against the analyzer’s own noise and distortion" in words and "unbalanced" not in words
    none = _js(c, ctl, tmp, "return QA.charJudgedWords({ state: 'none', wiring: 'balanced', rate: 192000 });")
    assert none == "The analyzer is not characterised for balanced inputs at 192 kHz, the rate DAC measurements capture at: their results are marked “not judged”.", none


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
    assert "bins 2.73" not in page and "per acquisition" not in page      # (the pulldown alone gives them)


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


@pytest.mark.parametrize("why,card", [
    ("An analyzer harmonic of unknown phase may cancel the DAC's own; no bound can be said.", "no bound: analyzer harmonics may cancel the DAC's"),
    ("only 4.5 dB clear of the analyzer's own", "only 4.5 dB clear of the analyzer's own"),
    ("2.3 dB above the analyzer's own", "2.3 dB above the analyzer's own"),
    ("read on ranges of different noise", "read on ranges of different noise"),
])
def test_a_limited_figure_without_a_bound_keeps_its_own_reason_and_says_no_bound_in_detail(why, card):
    """(fix 3) A channel's own reason is kept whole, with the figure it carries; Detail adds that no bound can be given;
    the card's few words are its own where few, else that no bound can be given; never a direction."""
    from app import present as PR
    c = PR.limited_why({"standing": "limited by the analyzer", "bound": None, "why": why})
    assert c["why"] == why and not any(w in c["why"] for w in ("≤", "≥"))
    assert re.search(r"no bound|may cancel", c.get("whyWhole") or c["why"]), c
    assert PR.no_bound_card(why) == card
    g = PR.limited_why({"standing": "limited by the analyzer", "bound": None, "why": "limited by the analyzer"})
    assert g["why"] == "no bound can be given either way"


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


# -- fix 2 (closing read of 8ca809d9) ----------------------------------------------------------------------------------

def _nmod_run(l_val, r_val, expected=1.87):
    rd = lambda key, ch, v, b=">": {"key": key, "channel": ch, "value": v, "unit": "dB", "bound": b,  # noqa: E731
                                    "standing": {"word": "limited by the analyzer"}}
    return {"results": {"checks": [{"text": f"Low-level noise modulation, largest (L) is limited by the analyzer: > {l_val} dB."}],
                        "dac": {"results": [{"procedure": "aes17more.noise_mod_low",
                                             "summary": f"Low-level noise modulation, largest: L > {l_val} dB; R > {r_val} dB.",
                                             "readings": [rd("noiseModLow", "L", l_val), rd("noiseModLow", "R", r_val),
                                                          rd("noiseModLow:1000", "L", l_val),
                                                          rd("noiseModLowExpected", "L", expected, None), rd("noiseModLowExpected", "R", expected, None)]}]}}}


def test_noise_modulation_s_rule_is_applied_to_the_run_before_anything_is_drawn_and_per_channel():
    from app import present_pages as PP
    got = _nmod_run(1.52, 2.4)
    shown = PP.steady_display(got)
    rs = {(r["key"], r["channel"]): r for r in shown["results"]["dac"]["results"][0]["readings"]}
    assert rs[("noiseModLow", "L")]["bound"] is None and rs[("noiseModLow:1000", "L")]["bound"] is None
    assert rs[("noiseModLow", "R")]["bound"] == ">"                                    # (above steady noise: stands)
    assert shown["results"]["dac"]["results"][0]["summary"] == "Low-level noise modulation, largest: L 1.52 dB; R > 2.4 dB."
    assert shown["results"]["checks"][0]["text"].endswith("analyzer: 1.52 dB.")
    assert got["results"]["dac"]["results"][0]["readings"][0]["bound"] == ">"         # (the stored run untouched)
    figs = [{"id": "noiseModLow", "per": {"L": {"value": 1.52, "text": "1.52 dB", "bound": None}, "R": {"value": 2.4, "text": "> 2.4 dB", "bound": ">"}}},
            {"id": "noiseModLowExpected", "per": {"L": {"value": 1.87}, "R": {"value": 1.87}}}]
    PP._within_steady(figs)
    assert figs[0]["why"] == "L within steady noise, R above it" and figs[0]["per"]["R"]["text"] == "> 2.4 dB"


def test_a_label_typed_for_a_point_by_hand_is_never_translated():
    from app import present as PR
    from app import shown as SH
    res = {"hand": {"what": "Supply", "labels": ["The DAC's supply is not stated", "on battery"]}}
    typed = PR.typed_words(res, {})
    assert "The DAC's supply is not stated" in typed
    w = SH.Words("trend", {"typed": typed})
    assert w.plain("The DAC's supply is not stated") == "The DAC's supply is not stated"
    assert "not entered" in SH.Words("trend", {"typed": []}).plain("AES17 4.2: the DAC's supply is not stated")


def test_not_judged_offers_to_characterise_only_where_that_would_give_the_figures():
    """(fix 2, item 18) With a characterisation saved and used, the readings it has no figure for are of kinds it does not
    measure or levels beyond those it reads: characterising again gives the same figures, so the notice says so and
    offers no button. With none usable for these inputs, Characterise the analyzer stays the way."""
    import gzip
    import json
    from app import present as PR
    here = Path(__file__).parent / "fixtures" / "present"
    load = lambda n: json.load(gzip.open(here / n, "rt", encoding="utf-8")) if n.endswith(".gz") else json.loads((here / n).read_text(encoding="utf-8"))  # noqa: E731
    got = lambda r: {"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001", "settings": r.get("settings")}  # noqa: E731
    used = next(x for x in PR.present("thd", got(load("dac_thd.json")))["notices"] if x["cause"] == "characterisation")
    assert used["action"] is None and used["text"].endswith("no figure for them in the saved characterisation, and characterising again gives none."), used
    none = next(x for x in PR.present("thd", got(load("ux_b.json.gz")))["notices"] if x["cause"] == "characterisation")
    assert none["action"] == "characterise" and "characterising again" not in none["text"], none
