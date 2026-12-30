"""What the window says of a feedback loop's margins (Frequency response with Loop gain On): the setting Loop inversion, the line over
the graph, its markers, the card of each marker and the hint. Results in, words out: a figure is never shown where the result has none,
the cause is said in the words that the result's cards use (app/words.py), and a margin under nought is shown as one."""
import json
import math
import re

import numpy as np
import pytest

from tests.test_window_js import HELP, app, run, window_js  # noqa: F401  (the fixture, used by name)

from tests.test_dac_window_pages import DOM  # noqa: E402  (a canvas to draw on)

import test_loop_branch as B  # noqa: E402
from app import engine as E  # noqa: E402
from app import present_analog as PA  # noqa: E402
from app import settings as ST  # noqa: E402
from app import words as W  # noqa: E402

ENDS = {"endHz": 20000.0, "endDb": -30.0}


def side(**k):
    return dict({"crossHz": None, "pm": None, "gmHz": None, "gm": None}, **dict(ENDS, **k))


def loop(hf=None, lf=None, closest=None, **k):
    return dict({"label": "R", "inverted": False, "inversionFrom": "automatic", "inversionUnclear": False, "above": True,
                 "hf": hf or side(), "lf": lf or side(), "closest": closest or {"dist": 0.86, "hz": 3000.0, "peakingDb": 1.3}}, **k)


OK = dict(crossHz=700.0, crossPhase=-153.0, pm=27.0, crossings=1)
GM = dict(gm=11.6, gmHz=4000.0)
FALL = dict(conditional=True, gmFall=26.2, gmFallHz=343.5)
NONE = {"dist": None, "hz": None, "peakingDb": None}
BELOW = "no crossing (under 0 dB) below"
# (the result, the line over the graph after the channel's name, the markers' names in the graph's order: before the band, above it)
CASES = {
    "an ordinary loop": (loop(side(**OK, **GM)), f"phase margin 27° above, {BELOW} · closest to −1:\u00a00.86", ["PM 27°", "GM 11.6 dB"]),
    "both sides": (loop(side(**OK), side(crossHz=20.0, crossPhase=95.0, pm=85.2)), "phase margin 27° above, 85° below · closest to −1:\u00a00.86", ["PM 27°", "PM 85°"]),
    "several crossovers": (loop(side(**dict(OK, crossings=3))), f"phase margin 27° (the smallest of 3) above, {BELOW} · closest to −1:\u00a00.86", ["PM 27°"]),
    "it oscillates": (loop(side(crossHz=77.5, crossPhase=-226.6, pm=-46.57, crossings=1, gm=-18.06, gmHz=34.6)),
                      f"phase margin −47° above, {BELOW} · the loop would oscillate: its gain must fall 18.1 dB · closest to −1:\u00a00.86", ["PM −47°", "GM −18.1 dB"]),
    "it just oscillates": (loop(side(crossHz=77.5, crossPhase=-180.3, pm=-0.3, crossings=1, gm=-0.04, gmHz=77.0)),
                           f"phase margin −0.3° above, {BELOW} · the loop would oscillate: its gain must fall 0.04 dB · closest to −1:\u00a00.86", ["PM −0.3°", "GM −0.04 dB"]),
    "it oscillates, the pass below the sweep": (loop(side(crossHz=800.0, crossPhase=-262.8, pm=-82.8, crossings=1, gmBelow=True)),
                                                f"phase margin −83° above, {BELOW} · the loop would oscillate · gain margin not given (−180° passed below the sweep: sweep lower) above"
                                                " · closest to −1:\u00a00.86", ["PM −83°"]),
    "conditional": (loop(side(**dict(OK, pm=64.6), **FALL)), f"phase margin 65° above, {BELOW} · it oscillates if its gain falls 26.2 dB · closest to −1:\u00a00.86", ["PM 65°", "Fall 26.2 dB"]),
    "conditional, both ways": (loop(side(**OK, **GM, **FALL)), f"phase margin 27° above, {BELOW} · it oscillates if its gain falls 26.2 dB · closest to −1:\u00a00.86", ["PM 27°", "GM 11.6 dB", "Fall 26.2 dB"]),
    "ends above 0 dB after a crossover": (loop(side(pmAtMost=85.004, endDb=2.0)), f"phase margin 86° or less (the sweep ends above 0 dB) above, {BELOW} · closest to −1:\u00a00.86", []),
    "ends above 0 dB": (loop(side(endDb=2.0), side(endDb=9.0)), "phase margin beyond the sweep above, beyond the sweep below · closest to −1:\u00a00.86", []),
    "passes over 0 dB, not swept back": (loop(side(pmAtMost=20.0, endDb=2.0, gmBeyond=True)),
                                         f"phase margin 20° or less (the sweep ends above 0 dB) above, {BELOW} · gain margin not given (−180° passed over 0 dB: sweep wider) above · closest to −1:\u00a00.86", []),
    "never above 0 dB": (loop(above=False, closest={"dist": 0.95, "hz": 1000.0, "peakingDb": 0.4}), "never above 0 dB · closest to −1:\u00a00.95", []),
    "inversion unknown": (loop(inverted=None, inversionUnclear=True, closest=NONE), "inversion unknown: set Loop inversion", []),
    "an injection that isn't one": (loop(inverted=None, inversionUnclear=True, inversionFrom="hookup", closest=NONE), "phase doesn’t fit an injection: set Loop inversion", []),
    "the phase isn't resolved": (loop(side(unresolved=[3900.0, 4102.0]), side(crossHz=20.0, crossPhase=95.0, pm=85.2), dict(NONE, unresolved=[1400.0, 1607.0])),
                                 "phase margin not given (the phase isn’t resolved near 4 kHz) above, 85° below · closest to −1 not given (the phase isn’t resolved near 1.5 kHz)", ["PM 85°"]),
    "too few points": (loop(side(pmUnresolved=[9000.0, 9528.0], **GM)), f"phase margin not given (too few points near 9.26 kHz) above, {BELOW} · closest to −1:\u00a00.86", ["GM 11.6 dB"]),
    "too few points for the gain margin": (loop(side(gmUnresolved=[9000.0, 9528.0], **OK)),
                                           f"phase margin 27° above, {BELOW} · gain margin not given (the phase isn’t resolved near 9.26 kHz) above · closest to −1:\u00a00.86", ["PM 27°"]),
    "a delay hides whole turns": (loop(side(delayTurnsMs=0.78), side(delayTurnsMs=0.78)), "phase margins not given (whole turns hidden by a 0.78 ms delay) · closest to −1:\u00a00.86", []),
    "positive feedback": (loop(side(positiveFeedback=True), side(positiveFeedback=True), dict(NONE, positiveFeedback=True), positiveFeedback=True),
                          "phase margins not given (positive feedback at its peak: check Loop inversion)", []),
    "a turn unclear": (loop(side(turnUnclear=True), side(turnUnclear=True)), "phase margins not given (phase far ahead of the gain’s: sweep lower) · closest to −1:\u00a00.86", []),
    "the wrong way": (loop(side(wrongWay=True)), f"phase margin not given (fits no working loop: check Loop inversion) above, {BELOW} · closest to −1:\u00a00.86", []),
    # (a run that an earlier version saved: one reading given although in doubt, and no more fields than it had)
    "an earlier version's": ({"label": "L over R", "inverted": True, "inversionUnclear": True, "above": True, "hf": dict(OK, **GM), "lf": {"pm": None, "crossHz": None},
                              "closest": {"dist": 0.24, "hz": 5000.0, "peakingDb": 12.4}}, "phase margin 27° above, beyond the sweep below · closest to −1:\u00a00.24", ["PM 27°", "GM 11.6 dB"]),
}
# a graph whose phase falls from +170° to −400° from 10 Hz to 100 kHz, so that every half turn lies on it
F = [float(x) for x in np.geomspace(10.0, 100000.0, 400)]
GRAPH = {"f": F, "gain": [40.0 - 20 * math.log10(x / 10) for x in F], "phase": [170.0 - 142.5 * math.log10(x / 10) for x in F]}


@pytest.fixture(scope="module")
def said(tmp_path_factory):
    """What the window makes of every case: {case: {chip, turned, markers by view, cards}}."""
    from app.controller import Controller
    from app.store import Store
    tmp = tmp_path_factory.mktemp("loop")
    ctl = Controller(Store(tmp / "data", config_dir=tmp / "cfg"), demo=True, fake_realtime=False)
    try:
        return window_js(tmp, "var cases = " + json.dumps({k: v[0] for k, v in CASES.items()}) + ", graph = " + json.dumps(GRAPH) + """, out = {};
          Object.keys(cases).forEach(function (k) {
            var res = { loop: { R: cases[k] }, graph: { loop: { R: graph } } }, m = {}, cards = {};
            ['Gain', 'Phase', 'Nyquist', 'Nichols'].forEach(function (v) { m[v] = QA.graph.loop.markers(res, v); });
            m.Nichols.forEach(function (x) { cards[x.name] = QA.graph.loop.words(res, x.id); });
            out[k] = { chip: QA.graph.loop.chip(res), turned: QA.graph.loop.turned(res, ['R']), markers: m, cards: cards };
          });
          return out;""", ctl.state(), {})
    finally:
        ctl.shutdown()


@pytest.mark.parametrize("case", list(CASES))
def test_the_line_and_the_markers_say_what_the_result_holds(said, case):
    x, chip, names = CASES[case]
    got = said[case]
    assert got["chip"] == f"{x['label']}: {chip}"
    for view, ms in got["markers"].items():
        assert sorted(m["name"] for m in ms if m["name"] != "Closest") == sorted(names), view
    # no marker without its figure in the result, and none for a margin that is a dash
    for k, fig in (("pmhf", x["hf"].get("pm")), ("gmhf", x["hf"].get("gm")), ("pmlf", x["lf"].get("pm")), ("gmlf", x["lf"].get("gm"))):
        assert any(m["id"].endswith(":" + k) for m in got["markers"]["Gain"]) is (fig is not None), k
    assert any(m["name"] == "Closest" for m in got["markers"]["Nyquist"]) is (x["closest"]["dist"] is not None)


def test_a_dash_s_cause_is_in_the_words_of_the_result_s_cards(said):
    """app/words.py is the one place of these words for the cards, the readings and the pictures; the window's own are held to it."""
    n = 0
    for case, (x, chip, _) in CASES.items():
        for s, what in ((x["hf"], "pm"), (x["lf"], "pm"), (x["closest"], "")):
            why = W.loop_withheld(x, s, what).replace("'", "’")
            if why:
                n += 1
                assert why in said[case]["chip"], (case, why)
    assert n >= 14
    # and every cause that a loop's analysis gives has a case here
    src = (B.Path(__file__).resolve().parents[1] / "app" / "words.py").read_text(encoding="utf-8")
    body = src[src.index("def loop_withheld"):src.index("\ndef ", src.index("def loop_withheld") + 5) if "\ndef " in src[src.index("def loop_withheld") + 5:] else None]
    causes = set(re.findall(r'\(side or \{\}\)\.get\("(\w+)"\)', body))
    assert causes == {"unresolved", "pmUnresolved", "delayTurnsMs", "positiveFeedback", "turnUnclear", "wrongWay"}
    assert all(any(c in x["hf"] for x, _, _ in CASES.values()) for c in causes)


def test_a_marker_stands_where_the_loop_s_phase_is(said):
    at = lambda case, view, name: next((m["x"], m["y"], m["prio"]) for m in said[case]["markers"][view] if m["name"] == name)      # noqa: E731
    # a pass over 0 dB stands over the 0 dB line, one under it below
    assert at("it oscillates", "Gain", "GM −18.1 dB")[:2] == (34.6, 18.06) and at("an ordinary loop", "Gain", "GM 11.6 dB")[:2] == (4000.0, -11.6)
    assert at("conditional", "Gain", "Fall 26.2 dB")[:2] == (343.5, 26.2)
    # and at the half turn that the graph's phase is at there: +180° at 34.6 Hz, −180° at 4 kHz
    assert at("it oscillates", "Phase", "GM −18.1 dB")[1] == 180 and at("an ordinary loop", "Phase", "GM 11.6 dB")[1] == -180
    x, y, _ = at("an ordinary loop", "Nyquist", "GM 11.6 dB")
    assert x == pytest.approx(-10 ** (-11.6 / 20)) and y == pytest.approx(0, abs=1e-9)
    # a margin under nought is placed before every other marker, so none beside it can take its place
    least = min(m["prio"] for m in said["it oscillates"]["markers"]["Gain"] if "−" in m["name"])
    assert least > max(m["prio"] for c in CASES for m in said[c]["markers"]["Nichols"] if "−" not in m["name"])


def test_a_marker_s_card_says_what_the_figure_means(said):
    card = lambda case, name: said[case]["cards"][name]      # noqa: E731
    c = card("an ordinary loop", "PM 27°")
    assert c["title"] == "Phase margin, above the band" and c["rows"][0]["t"] == "R · 27.0° · loop phase −153.0°"
    assert c["note"].startswith("Where the loop gain crosses 1 (0 dB) above the band") and "under 30° a square wave rings near this frequency; at 0° it oscillates." in c["note"]
    assert card("several crossovers", "PM 27°")["rows"][0]["t"].endswith(" · the smallest of 3 crossovers")
    assert card("it oscillates", "PM −47°")["note"] == "The loop would oscillate: at this crossover its phase is past ±180°."
    assert card("it oscillates", "GM −18.1 dB")["note"] == ("Where the loop’s phase reaches −180° with its gain over 1. The loop would oscillate: its gain must "
                                                           "fall this much for it to stop.")
    assert card("conditional", "PM 65°")["note"].endswith(" This loop also oscillates if its gain falls 26.2 dB.")
    c = card("conditional", "Fall 26.2 dB")
    assert c["title"] == "The gain may fall" and c["rows"][0]["t"] == "R · 26.2 dB before it oscillates"
    assert c["note"] == "Above the band the loop’s phase passes −180° with its gain over 1, and comes back. It oscillates if its gain falls this much."
    c = card("an ordinary loop", "Closest")
    assert "the feedback raises noise and distortion made inside the loop by 1.3 dB, and a square wave rings" in c["note"] and c["note"].endswith("under 0.4 is close.")
    # nothing comfortable is said of a loop that would oscillate
    for case, (x, _, names) in CASES.items():
        if (x["hf"].get("pm") or 0) < 0:
            for name, c in said[case]["cards"].items():
                assert "comfortable" not in c["note"] and "would oscillate" in c["note"], (case, name)


def test_the_hint_says_the_inversion_is_taken_out_only_where_it_was(said):
    assert said["an ordinary loop"]["turned"] == ""
    assert said["an earlier version's"]["turned"] == ", the loop’s inversion taken out"
    assert said["inversion unknown"]["turned"] == ", as measured: the loop’s inversion is unknown"


def test_the_graphs_of_a_loop_say_it_in_every_view(app):  # noqa: F811
    c, ctl, tmp = app
    two = {"L": dict(CASES["an ordinary loop"][0], label="L", inverted=True), "R": CASES["inversion unknown"][0]}
    got = run(tmp, c, ctl, DOM + "var res = " + json.dumps({"loop": two, "graph": {"loop": {"L": GRAPH, "R": GRAPH}}, "channels": {}, "method": "Chirp"}) + """;
      QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.loop = 'On'; QA.S.results.fr = { runId: 'r0001', results: res }; var out = {};
      ['Gain', 'Phase', 'Bode', 'Nyquist', 'Nichols'].forEach(function (v) { QA.S.server.settings.fr.view = v; QA.graph.invalidate(); QA.graph.render('fr'); var M = QA.graph.model(); out[v] = [M.hint, M.chip]; });
      return out;""")
    chip = "L: " + CASES["an ordinary loop"][1] + " · R: inversion unknown: set Loop inversion"
    assert all(x[1] == chip for x in got.values()), got
    assert got["Phase"][0].startswith("degrees, the loop’s inversion taken out of L, R as measured: its inversion is unknown · at ±180°")
    assert "unknown" not in got["Gain"][0] and all(got[v][0].endswith("R as measured: its inversion is unknown") for v in ("Nyquist", "Nichols"))
    assert "R as measured: its inversion is unknown" in got["Bode"][0]


# -- results as the analysis gives them ----------------------------------------------------------------------------------------------------
def _real():
    """Loops through the program's own analysis, by what the window has to say of them."""
    f = np.geomspace(588.0, 1700.0, 150)
    x = f / 1000.0
    late = 3.0 * (1j * x / 2) / (1 - x ** 2 + 1j * x / 2) * np.exp(-2j * np.pi * f * 0.78e-3)
    unstable = lambda g: 64 * B.pole(g, 20) ** 3      # noqa: E731
    return {"oscillates": B.margins(unstable, hi=20000.0), "conditional": B.margins(B.LOOPS["conditionally stable"], -1),
            "resonance": B.margins(B.LOOPS["resonance"]), "delay": E.loop_margins(f, 20 * np.log10(np.abs(late)), np.degrees(np.angle(late)), "excluded"),
            "positive": E.loop_margins(np.geomspace(10, 2000, 400), 20 * np.log10(np.abs(-8 * B.pole(np.geomspace(10, 2000, 400), 1000))) + 20,
                                       np.degrees(np.angle(-8 * B.pole(np.geomspace(10, 2000, 400), 1000))), "excluded")}


def test_the_analysis_s_own_results_are_said_as_their_cards_say_them(app):  # noqa: F811
    c, ctl, tmp = app
    lms = {}
    for k, lm in _real().items():
        lm.pop("_phase", None)
        lms[k] = json.loads(json.dumps(dict(lm, label="R")))
    chips = run(tmp, c, ctl, "var x = " + json.dumps(lms) + ", out = {}; Object.keys(x).forEach(function (k) { out[k] = QA.graph.loop.chip({ loop: { R: x[k] } }); }); return out;")
    assert lms["oscillates"]["hf"]["pm"] == pytest.approx(-46.6, abs=0.3) and "phase margin −47° above" in chips["oscillates"]
    assert "the loop would oscillate: its gain must fall 18.1 dB" in chips["oscillates"], chips
    assert "phase margin 65° above" in chips["conditional"] and "it oscillates if its gain falls 26.2 dB" in chips["conditional"], chips
    assert "23° (the smallest of 3) above" in chips["resonance"], chips
    assert lms["delay"]["hf"]["delayTurnsMs"] and "phase margins not given (whole turns hidden by a 0.68 ms delay)" in chips["delay"], chips
    assert lms["positive"]["positiveFeedback"] and "check Loop inversion" in chips["positive"], chips
    for k, lm in lms.items():
        for s in ("hf", "lf"):
            why = W.loop_withheld(lm, lm[s], "pm").replace("'", "’")
            assert (not why or why in chips[k]) and lm["assumed"], (k, s)


# -- the setting -------------------------------------------------------------------------------------------------------------------------
def test_loop_inversion_is_shown_only_while_loop_gain_is_on_and_names_its_default(app):  # noqa: F811
    c, ctl, tmp = app
    c.new_project("Loop", dut="device")
    terms = (B.Path(__file__).resolve().parents[1] / "app" / "ui" / "terms.json").read_text(encoding="utf-8")
    row = lambda **fr: run(tmp, c, ctl, "QA.setTerms(" + terms + "); Object.assign(QA.S.server.settings.fr, " + json.dumps(fr) + "); return QA.panels('fr');")      # noqa: E731
    assert 'data-set="fr.loopInversion"' not in row(loop="Off") and 'data-set="fr.loopInversion"' not in row(loop="Off", loopInversion="included")
    p = row(loop="On", loopInversion="auto")
    r = p[p.index('data-ck="fr.loopInversion"') - 1500:][:3500]
    words = re.sub(r"<[^>]+>", " ", p)
    assert "Loop inversion" in words and "Whether what was measured holds the loop’s inversion." in words
    assert [t for _, t in re.findall(r'data-v="(auto|included|excluded)"[^>]*>(?:<span[^>]*>)?([^<]+)', r)] == ["Automatic", "In the measurement", "Not in the measurement"], r
    assert "Default Automatic" not in words
    away = row(loop="On", loopInversion="excluded")
    assert re.search(r"Default Automatic", re.sub(r"<[^>]+>", "", away)) and 'data-k="loopInversion"' in away
    # it stands straight under Loop gain
    keys = re.findall(r'data-ck="(fr\.\w+)"', p)
    assert list(dict.fromkeys(keys))[list(dict.fromkeys(keys)).index("fr.loop") + 1] == "fr.loopInversion"


def test_the_guide_is_reached_from_the_setting_and_holds_what_the_margins_rest_on():
    t, f = HELP["topics"], ST.SCHEMA["fr"]["loopInversion"]
    assert f.topic == "fr_loop" and "Leave it on Automatic" in t[f.topic]["settings"]["fr.loopInversion"]
    text = " ".join(t["fr_loop"]["paras"])
    for w in ("whole turns made below the start of the sweep can’t be seen", "right-half-plane zero", "fewer than 6 points an octave", "narrower than the spacing of its tones",
              "at a tone that was left out", "positive feedback where the loop gain is largest", "a delay that turns the phase by more than half a turn", "Detail on the card ‘Phase margin, above the band’"):
        assert text.count(w) == 1, w
    pm = " ".join(t["fr_pm"]["paras"])
    assert "Where the gain only touches 0 dB or stays within 0.1 dB of it, every point there counts too." in pm and "A margin under 0° means that the loop would oscillate." in pm
    # the card's topic is one text in the Guide and in the presentation
    assert t["card_fr_margins"]["paras"] == [PA.CARD_TOPICS["card_fr_margins"][1]]


# -- the two tones: what the window shows where one is refused or stopped --------------------------------------------------------------------
def test_a_connection_refused_for_another_analyzer_and_a_stopped_relock_are_shown_whole_with_their_cause(app):  # noqa: F811
    from app.controller import Controller
    import inspect
    c, ctl, tmp = app
    src = re.sub(r'"\s*\n\s*"', "", inspect.getsource(Controller))
    other = "The analyzer that answered is not the one that was connected, or its serial number can't be read, so it was not used. Leave only the analyzer you measure with plugged in, and connect again."
    stopped = "The relock measurement stopped: a setting changed, and its tone may be too much for what is connected."
    assert other in src and stopped in src
    got = run(tmp, c, ctl, "Object.assign(QA.S.server.analyzer, { connected: false, error: " + json.dumps(other) + " }); QA.S.server.error = " + json.dumps(other)
              + "; QA.S.log = [{ n: 1, at: '2026-12-29T12:00:00', kind: 'analyzer', text: " + json.dumps(stopped) + " }]; "
              " return { banners: QA.pages.banners(), log: QA.pages.extra('session') };")
    plain = lambda h: re.sub(r"<[^>]+>", "", h).replace("&#39;", "'").replace("’", "'")      # noqa: E731
    assert stopped in plain(got["log"]) and "More" not in plain(got["log"]).split(stopped)[1][:20]
    assert plain(got["banners"]).count(other) == 1
