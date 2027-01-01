"""A change of layout or wording takes no protection away (docs/ui-rules.md), in a rendering browser (tests/browser.py):

- every warning and refusal that the settings gave in 0.57.0 stands under the same control, in the same state, with what it
  said, whether Show descriptions is on or off; and what a setting can do to the device or to a reading is in its (i)'s
  popover before anything else (tests/fixtures/ui_protection.json, a probe for each; tests/rules_protection.js reads them);
- the choice already made is inert: nothing is sent, no draft changes, no limit and no level of a sequence is lost;
- a choice is written one way, whichever form it has, so that an earlier write's late refusal never decides over it;
- a choice that changes its form keeps the keyboard, and an entry that is no longer offered is never sent;
- no popover stands over a dialog, and the hookup sheet's (i)s open in the sheet."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser

ROOT = Path(__file__).resolve().parents[1]
PROBES = json.loads((ROOT / "tests" / "fixtures" / "ui_protection.json").read_text(encoding="utf-8"))
WARNINGS = json.loads((ROOT / "tests" / "fixtures" / "warnings_0_57_0.json").read_text(encoding="utf-8"))
LOOK = (ROOT / "tests" / "rules_protection.js").read_text(encoding="utf-8")
OPEN = "(async function () { await QA.creator.open({}); for (var i = 0; i < 80 && !document.querySelector('.cr-panels'); i++) { QA.render(); await new Promise(function (r) { setTimeout(r, 50); }); } return !!document.querySelector('.cr-panels'); })()"
# every settings write of the window noted, and answered when the test says so: window.__sent, window.__answer(i, refusal)
HOLD = """(function () {
  window.__sent = []; window.__wait = []; var real = window.__patch || (window.__patch = QA.patch);
  QA.patch = function (url, body) { if (url !== '/api/v1/settings') return real(url, body); __sent.push(body); return new Promise(function (a, b) { __wait.push([a, b, body]); }); };
  window.__answer = async function (i, why) { var w = __wait[i];
    if (why) w[1](new Error(why)); else { var s = JSON.parse(JSON.stringify(QA.S.server.settings)); Object.keys(w[2]).forEach(function (g) { Object.assign(s[g], w[2][g]); }); w[0]({ settings: s }); }
    await new Promise(function (r) { setTimeout(r, 90); }); QA.render(); QA.renderNow(); return true; };
  return true; })()"""
FREE = {"eval": "QA.patch = window.__patch || QA.patch; QA.S.ui.fieldErr = {}; true"}


def press(sel):
    return {"eval": f"(function () {{ var b = document.querySelector({json.dumps(sel)}); b.click(); return !!b; }})()"}


def ev(js):
    return {"eval": f"(function () {{ return {{ got: {js} }}; }})()"}


def got(out):
    return [x["got"] for x in out if isinstance(x, dict) and "got" in x]


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("protection"), "an")
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b, srv, ctl
    ctl.shutdown()
    srv.stop()


# -- what 0.57.0 warned of -------------------------------------------------------------------------------------------------------
def test_every_warning_refusal_and_consequence_of_0_57_0_is_where_it_belongs(served):
    b, srv, ctl = served
    bad = []
    for page in sorted({p["page"] for p in PROBES}):
        mine = [p for p in PROBES if p["page"] == page]
        out = b.run(srv.url + "/", 1440, 900, T.READY, [T.go(page), {"eval": T.WALK}, {"eval": LOOK}, {"eval": f"PROTECT.look({json.dumps(mine)})"}], timeout=300)
        bad += out[-1]
    assert not bad, f"{len(bad)} of {len(PROBES)}:\n" + "\n".join(bad)
    assert len(PROBES) > 240 and {p["place"] for p in PROBES} == {"warn", "bad", "fact", "text", "choice", "popover"}


# where the words of 0.57.0 are not the window's any more, each with its reason
RATING = ("0.57.0 said that a level set at the generator shows in red once it exceeds the rating; the engine reports it only from 0.1 dB over "
          "(app/engine.py, _parts_words), and the text says so")
PLAIN = "0.57.0 did not say what is wrong and what to enter; the text now does"
ISO = "0.57.0 warned of a setting that is off as the page comes, with nothing wrong: it is a fact"
NOT_AS_IT_WAS = {("panels.js 1625", "Load power rating"): RATING, ("panels.js 1752", "Divider voltage rating"): RATING, ("panels.js 1441", "Stop generator level"): PLAIN,
                 ("panels.js 1806", "Step size"): PLAIN, ("panels.js 1791", "Spacing"): ISO, ("panels.js 1797", "Spacing"): ISO,
                 **{(f"panels.js {n}", c): PLAIN for n, c in ((1344, "Second tone frequency"), (1345, "Burst period"), (1348, "Modulation frequency"), (1349, "File"), (1377, "Acquisition length (wow & flutter)"),
                                                              (1420, "Measurement duration"), (1421, "Logging interval"), (1566, "Level control (wave)"), (1570, "DUT output voltage (Vpp)"), (1572, "Generator level (Vpp)"))}}
# the sentence of 0.57.0 and the one that says the same facts now
NOW = {("panels.js 828", "Signal source"): ("This page measures a DAC from digital signals: choose an audio device or test files.",
           "This page measures a DAC from digital signals: choose Audio device or File playback."),
       ("panels.js 993", "Format"): ("doesn’t take DSD by DoP.",
           "DSD isn’t sent to this device. Use File playback."),
       ("panels.js 1595", "Device under test"): ("runs, what’s connected, the load on its output and the rated output stay as its run was checked against: stop it to change them.",
           "runs, the DUT name, what’s connected, the load on its output and the rated output can’t be changed, because the run was checked against them."),
       ("panels.js 15", "Sweep points (DAC, ISO 2/3)"): ("From a DAC: AES17’s octave points from 20 Hz, in place of every 2/3 octave; Start and Stop frequency are not used.",
           "A DAC run plays AES17’s octave points from 20 Hz instead of every 2/3 octave, and does not use Start and Stop frequency."),
       ("panels.js 710", "Averaging type (cross-correlation)"): ("One device output to both inputs by a splitter: shared figures added.",
           "This averaging type needs a splitter that feeds one device output to both inputs. The result adds figures for what the two inputs share."),
       ("panels.js 1252", "Averaging type"): ("Each run stops for the splitter first; put the inputs back for an ordinary run.",
           "Each run first stops so that you can connect the splitter. Restore the usual input wiring before any other run."),
       ("panels.js 1231", "Graph"): ("It needs the log sweep.",
           "This graph is available only with the log sweep."),
       ("panels.js 1390", "Analyzer input range (pop)"): ("Its scale reaches ±",
           "This range goes up to ±"),
       ("panels.js 1803", "Level list"): ("Check the list: numbers",
           "The list is not valid. Enter numbers"),
       ("panels.js 1244", "Input termination"): ("Say how the device’s input is terminated, and the result says so. A noise reading means little without it.",
           "Choose how the device’s input is terminated, so that the result states it. A noise figure means little without this information."),
       ("panels.js 1253", "Detector"): ("As ITU-R 468 reads noise: its peaks count, as the ear finds clicks and crackle. Use it with the 468 weighting; it needs a record of 2 s or more.",
           "ITU-R 468 measures noise with this detector. Peaks count, because the ear notices clicks and crackle. Use it with the 468 weighting. It needs a recording of 2 s or more."),
       ("panels.js 1263", "Spectral density"): ("dBV/√Hz, each column’s power mean: the noise floor reads the same whatever the FFT size; tones don’t.",
           "In dBV/√Hz, each column of the graph shows the mean power of its bins. The noise floor is then the same at every FFT size, but the level of a tone is not."),
       ("panels.js 1752", "Divider voltage rating (no divider)"): ("Counts once a gain before the inputs is negative.",
           "Used only when Probe / preamp gain is negative."),
       ("panels.js 1020", "Three-tone frequencies"): ("The default tones, Cordell’s in-band test (see the help); four low products lie on multiples of 50 Hz.",
           "The default tones, from Cordell’s in-band test. Four low-frequency products are multiples of 50 Hz."),
       ("panels.js 1286", "Second load"): ("The same as the first: it must differ.",
           "The same as the first load. The two must differ, because the output impedance is calculated from the change in level between them."),
       ("panels.js 1288", "Open-circuit measurement"): ("A load on both passes: the safe choice for amplifiers.",
           "A load is missing, and a run without one is refused while this is Off. Enter both loads. For an amplifier, a load in both passes is the safe choice."),
       ("panels.js 1316", "Loudspeaker load model"): ("None imported yet: a ZMA text file, or an Impedance run of this project.",
           "No loudspeaker is imported yet. Import a ZMA text file, or use an Impedance run of this project."),
       ("panels.js 1495", "Lower tone frequency"): ("at this FFT size and rate: nearer 0 Hz its lobe meets its own image and it reads low.",
           "at this FFT size and sample rate. Closer to 0 Hz, the tone overlaps its mirror image in the spectrum, and the level measured is too low."),
       ("panels.js 1505", "Upper tone frequency"): ("Above the lower tone.",
           "Not above Lower tone frequency. Enter a higher frequency."),
       ("panels.js 1512", "Middle tone frequency"): ("Above the lower tone.",
           "Not above Lower tone frequency. Enter a higher frequency."),
       ("panels.js 1513", "Upper tone frequency"): ("Above the middle tone.",
           "Not above Middle tone frequency. Enter a higher frequency."),
       ("panels.js 1516", "Measurement mode"): ("For two tones: Multitone and NPR fill the band already.",
           "A frequency sweep is for two tones. Multitone and NPR already fill the band."),
       ("panels.js 1516", "Measurement mode (Three-tone)"): ("Three tones have no rule for moving together across the band.",
           "Not available for Three-tone: there is no rule for how three tones move together across the band."),
       ("panels.js 1530", "Number of tones"): ("The lowest fall in equal steps: the bins are too coarse for their spacing.",
           "The lowest tones are in equal steps, because the FFT bins are too coarse for their spacing."),
       ("panels.js 1548", "Maximum IMD order (Three-tone)"): ("set for another IMD type is read as Standard here: orders 2 and 3, the triple beats among them.",
           "was set for another IMD type. Here it is treated as Standard: orders 2 and 3, including the triple beats."),
       ("panels.js 1550", "IMD summation method"): ("AM only (RP120) reads sidebands: difference tones add as powers, 3 dB lower for an equal pair.",
           "AM only (RP120) applies to sidebands only. Difference tones are added as powers instead, which gives a result 3 dB lower for an equal pair."),
       ("panels.js 1553", "Multitone hum inclusion"): ("The mains’ hum lines taken out of TD+N, the noise and the SNR too: for hum from the bench, not the device. Other analyzers’ TD+N holds it.",
           "The mains hum lines are left out of TD+N, the noise and the SNR. Use this for hum that comes from the bench and not from the device. TD+N on other analyzers includes hum.")}
# (and a second sentence of the same control)
NOW_TOO = [(("panels.js 1288", "Open-circuit measurement"), "Allowed: never with a valve amplifier’s output transformer, which can flash over unloaded.",
            "A run without a load is allowed. Never run a valve amplifier with an output transformer this way: without a load, the transformer can flash over."),
           (("panels.js 1516", "Measurement mode"), "Check the levels.",
            "A sweep takes at most 400 steps. Enter a larger step size.")]
SENTENCES = [(at, old, new) for at, (old, new) in NOW.items()] + NOW_TOO
NOT_AS_IT_WAS.update({at: PLAIN for at in NOW})


def test_every_warning_and_refusal_of_0_57_0_is_in_its_own_words():
    """tests/fixtures/warnings_0_57_0.json: each text of the settings that 0.57.0 showed as a warning, as a refusal or only in a
    certain state, and the refusals that Check shows, cut where a figure or a name stands in it, with the line of 0.57.0. Each
    piece is in the window's scripts word for word, but for the exceptions above (that it is drawn, where and when, is the
    test before this one)."""
    code = "\n".join((ROOT / "app" / "ui" / "js" / f"{f}.js").read_text(encoding="utf-8") for f in ("core", "panels", "pages", "creator")).replace("\\'", "'").replace("\u00a0", " ")
    lost = [(w["at"], w["control"], t) for w in WARNINGS for t in w["text"] if t not in code]
    assert [x for x in lost if x[:2] not in NOT_AS_IT_WAS] == []
    assert {x[:2] for x in lost} == set(NOT_AS_IT_WAS), "an exception that is none any more"
    # (of an entry with an exception, these texts alone)
    assert {((a, c), t) for a, c, t in lost if (a, c) in NOW} == {(at, old) for at, old, new in SENTENCES}
    drawn = code.replace("treated as Standard: ' + orders + '.'", "treated as Standard: orders 2 and 3, including the triple beats.'")          # (put together from two pieces)
    assert [new for at, old, new in SENTENCES if new not in drawn] == [] and "'orders 2 and 3, including the triple beats'" in code
    assert [t for a, c, t in lost if (a, c) in NOT_AS_IT_WAS and (a, c) not in NOW and NOT_AS_IT_WAS[(a, c)] is not RATING] == [
        "Hz: on a bin of the FFT block, as the first (steps of",
        "Hz); a larger FFT size brings it nearer.",
        "More than the cycles on.",
        "Hz: a whole number of cycles in the FFT block (steps of",
        "Hz); a larger FFT size brings it nearer.",
        "Choose a WAVE file, or type its path.",
        "Ten seconds or more is best; 7 s at the least.",
        "Ten seconds or more is best (7 s at the least): a platter at 33⅓ turns once in 1.8 s.",
        "· not made from a DAC playing DSD.",
        ": more than 20 000 logged samples, too many.",
        "A block takes longer than that: every block, then.",
        "At least the Start generator level, or the search has nowhere to go.",
        ": the step between the flat tops comes near it, and overshoot and sag come on top.",
        ", and a square’s overshoot (budgeted at",
        "% of the step) could take that past the 40 V they may take.",
        ", past the 40 V they may take.",
        "Above 2.83 Vpp, the most a level typed here may be (1 V RMS as a sine; it’s a peak). Set Level control to DUT output voltage to go higher.",
        "Above 2.83 Vpp, the most this project’s Generator level limit (0 dBV) allows: the limit is a peak.",
        "Not used by a DAC run playing DSD: its own octave points.",
        "Not used: the ISO frequencies are log-spaced already.",
        "Not used by a DAC run playing DSD: its own octave points.",
        "Not used: the ISO frequencies are log-spaced already.",
        "Check the step."]
    assert "Not used: a DAC run that plays DSD has its own octave points." in code
    assert "it by more than 0.1 dB shows in red after the run." in code and len(WARNINGS) > 165


def test_what_to_know_before_a_change_is_of_a_setting_the_topic_serves():
    from app import settings as ST
    for t, v in T.HELP.items():
        for k, text in (v.get("risks") or {}).items():
            assert text.endswith(".") and "—" not in text, (t, k, text)
            if "." in k:
                g, name = k.split(".")
                assert ST.SCHEMA[g][name].topic == t, (t, k)
            else:
                assert (t, k) in {("project_setup", "card"), ("hookup", "Hookup confirmation"), ("recipe_creator", "The sequence editor")}, (t, k)


def test_noise_and_hum_says_of_the_window_what_0_57_0_said_and_warns_of_none(served):
    """0.57.0 drew one sentence under Window on Noise & hum, whichever window was chosen, and no warning: Rectangular and
    Bartlett are warned of on the other pages."""
    b, srv, ctl = served
    said = ("(function (pg) { return ['Rectangle', 'Bartlett', 'Hann'].map(function (w) { var S = RULES.clone(QA.S.server.settings); S[pg].win = w; RULES.draw(pg, S, false); "
            "var r = document.querySelector('#panels [data-ck=\"' + pg + '.win\"]').closest('.row'); "
            "return [].filter.call(r.querySelectorAll('.hint'), function (h) { return !h.closest('details.fold') && !h.matches('.own-line'); }).map(function (h) { return [h.className, h.textContent.replace(/\\u00a0/g, ' ').trim()]; }); }); })('%s')")
    noise, thd = got(b.run(srv.url + "/", 1440, 900, T.READY, [T.go("noise"), {"eval": T.WALK}, ev(said % "noise"), T.go("thd"), {"eval": T.WALK}, ev(said % "thd")], timeout=300))
    assert noise == [[["hint fact", "For noise the window hardly matters; hum lines read best with Hann or flat top."]]] * 3, noise
    assert [[c for c, _ in x] for x in thd] == [["hint warn"], ["hint warn"], []], thd


def test_the_guide_names_every_result_that_synchronous_averaging_lowers_the_noise_of():
    """The waveform and the transfer characteristic are drawn from the time-averaged blocks too (app/engine.py, `first`)."""
    text = next(x for v in T.HELP.values() for x in v.get("paras", []) if isinstance(x, str) and x.startswith("Synchronous averaging: "))
    assert "the spectrum shown), the waveform and the transfer characteristic come from the time-averaged blocks" in text


def test_the_stop_thresholds_explain_an_early_end():
    hints = {e["name"]: e.get("hint") for e in T.TERMS["terms"]}
    assert hints["THD+N stop threshold"] == "Ends the sweep early once THD+N has risen above this."
    assert hints["IMD stop threshold"] == "Ends the sweep early once IMD has risen above this."


# -- a choice already made ---------------------------------------------------------------------------------------------------------
def test_a_press_on_the_choice_already_made_sends_nothing(served):
    """On a page: no request, for a choice that writes one setting and for one that writes two; a choice whose last write was
    refused is sent again; and pressing the choice still drawn as made takes back one that is on its way."""
    b, srv, ctl = served
    on, off = '#panels button[data-set="thd.round"][data-v="On"]', '#panels button[data-set="thd.round"][data-v="Off"]'
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": HOLD}, ev("QA.settings().thd.round"), press(on), press('#panels button[data-set="path.mode"].on, #panels button[data-set="thd.drive"].on'), ev("__sent.length"),
        press(off), press(off), ev("__sent.length"), press(on), ev("JSON.stringify(__sent)"),
        {"eval": "__answer(0).then(function () { return __answer(1, 'thd.round: refused for the test'); })"},
        ev("[document.querySelector('#panels [data-ck=\"thd.round\"]').dataset.refused || '', QA.S.ui.fieldErr['thd.round'] ? 'said' : '']"),
        {"wait": 120}, press("#panels button[data-set=\"thd.round\"].on"), ev("__sent.length"), FREE,
        T.go("tvf"), {"eval": HOLD}, press('#panels button[data-set="dac.source"].on'), ev("__sent.length"), FREE], timeout=300)
    first, none, one, both, refused, again, two = got(out)
    assert first == "On" and none == 0 and one == 1, (first, none, one)
    assert json.loads(both) == [{"thd": {"round": "Off"}}, {"thd": {"round": "On"}}]
    assert refused == ["1", "said"] and again == 3 and two == 0, (refused, again, two)


def test_a_press_on_the_choice_already_made_leaves_a_sequence_as_it_is(served):
    """The two cases that lost something: a step's limit (Limit check, On pressed again) and a level that a setting
    follows (its side, pressed again); the draft stays clean."""
    b, srv, ctl = served
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        {"eval": OPEN},
        {"eval": """(function () { var c = QA.S.ui.creator, d = c.draft; d.levels = { level: { label: 'Level', side: 'output', default: 'a', choices: [{ id: 'a', label: '1 V', volts: 1 }] } };
            d.steps = [{ meas: 'noise', settings: { noise: { snrRef: { level: 'dBV' } } }, limit: -90, onFail: 'stop' }]; c.open = 0; c.dirty = false; window.__rev = c.rev; window.__draft = JSON.stringify(d); QA.render(); QA.renderNow(); return true; })()"""},
        ev("[document.querySelector('#creator button[data-cs=\"graded\"].on').dataset.v, document.querySelector('#creator button[data-cl=\"side\"].on').dataset.v]"),
        press('#creator button[data-cs="graded"].on'), press('#creator button[data-cl="side"].on'), press('#creator button[data-cs="onFail"].on'), press('#creator button[data-creator="dut"].on'),
        {"eval": "QA.render(); QA.renderNow(); true"},
        ev("[JSON.stringify(QA.S.ui.creator.draft) === __draft, QA.S.ui.creator.rev === __rev, QA.S.ui.creator.draft.steps[0].limit]"),
        # (a setting that the step does not state is written by a press, as it was in 0.57.0: at the app's default, the draft is as it was)
        press('#creator .cr-panels .segs[data-form] button.on'), ev("JSON.stringify(QA.S.ui.creator.draft) === __draft"),
        press('#creator button[data-cs="graded"][data-v="no"]'), {"eval": "QA.render(); QA.renderNow(); true"}, ev("QA.S.ui.creator.draft.steps[0].limit")], timeout=300)
    on, same, default, off = got(out)
    assert on == ["yes", "output"] and same == [True, True, -90] and default is True and off is False, (on, same, default, off)


def test_the_later_of_two_quick_choices_decides_whatever_the_earlier_one_answers(served):
    """Two choices, the first one's answer held and then a refusal: the second stands, with no refusal under it; the same for
    segmented buttons and for a pulldown."""
    b, srv, ctl = served
    seg = lambda v: press(f'#panels button[data-set="thd.harm"][data-v="{v}"]')  # noqa: E731
    sel = lambda v: {"eval": f"(function () {{ var s = document.querySelector('#panels select[data-set=\"thd.avg\"]'); s.value = '{v}'; s.dispatchEvent(new Event('change', {{ bubbles: true }})); return true; }})()"}  # noqa: E731
    now = lambda k: ev(f"[QA.settings().thd.{k}, !!QA.S.ui.fieldErr['thd.{k}'], !!document.querySelector('#panels [data-ck=\"thd.{k}\"]').closest('.row').querySelector('.hint.bad')]")  # noqa: E731
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": HOLD}, seg("H5"), seg("Band"), {"eval": "__answer(1)"}, now("harm"), {"eval": "__answer(0, 'thd.harm: refused late')"}, now("harm"),
        {"eval": HOLD}, sel(4), sel(8), {"eval": "__answer(1)"}, {"eval": "__answer(0, 'thd.avg: refused late')"}, now("avg"), FREE], timeout=300)
    second, late, pulldown = got(out)
    assert second == ["Band", False, False] and late == second, (second, late)
    assert str(pulldown[0]) == "8" and pulldown[1:] == [False, False], pulldown


# -- a choice that changes its form ------------------------------------------------------------------------------------------------
STATE = """(function () { window.__set = async function (g, o) { Object.assign(QA.S.server.settings[g], o); QA.render(); QA.renderNow(); await new Promise(function (r) { setTimeout(r, 30); }); return true; };
  window.__at = function () { var a = document.activeElement, c = a && a.closest('[data-ck]'); return [c ? c.dataset.ck : a && a.className, a.tagName]; }; return true; })()"""


@pytest.mark.parametrize("page,key,few,many", [
    ("thd", "thd.panes", {"view": "Spectrum"}, {"view": "Residual"}), ("trend", "trend.show", {"signal": "Listen"}, {"signal": "Tone"}),
    ("zout", "zout.show", {"side": "Input"}, {"side": "Output"}), ("imd", "imd.maxOrder", {"std": "Three-tone"}, {"std": "SMPTE"})])
def test_a_choice_that_changes_its_form_keeps_the_keyboard(served, page, key, few, many):
    b, srv, ctl = served
    focus = {"eval": f"(function () {{ var c = document.querySelector('#panels [data-ck=\"{key}\"]'); (c.tagName === 'SELECT' ? c : c.querySelector('button.on') || c.querySelector('button')).focus(); return true; }})()"}
    put = lambda o: {"eval": f"__set('{page}', {json.dumps(o)})"}  # noqa: E731
    out = b.run(srv.url + "/", 1440, 900, T.READY, [T.go(page), {"eval": STATE}, put(few), focus, ev("__at()"), put(many), ev("__at()"), put(few), ev("__at()")], timeout=300)
    assert got(out) == [[key, "BUTTON"], [key, "SELECT"], [key, "BUTTON"]], got(out)


def test_a_pulldown_open_while_its_choices_change(served):
    """Drawn again as its list shuts, by Escape or Tab too; an entry chosen that is no longer offered is not sent, and that is
    said; one that still is, is sent, though the setting is segmented buttons by then."""
    b, srv, ctl = served
    pop = {"eval": "(function () { var s = document.querySelector('#panels select[data-ck=\"zout.show\"]'); s.focus(); s.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 })); return QA.S.selectOpen === s; })()"}
    put = lambda o: {"eval": f"__set('zout', {json.dumps(o)})"}  # noqa: E731
    form = ev("document.querySelector('#panels [data-ck=\"zout.show\"]').tagName")
    choose = lambda v: {"eval": f"(function () {{ var s = document.querySelector('#panels select[data-ck=\"zout.show\"]'); s.value = '{v}'; s.dispatchEvent(new Event('change', {{ bubbles: true }})); QA.render(); QA.renderNow(); return true; }})()"}  # noqa: E731
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("zout"), {"eval": STATE}, put({"side": "Output", "show": "Impedance"}), {"eval": HOLD}, pop, put({"side": "Input"}), form, T.ESC, {"wait": 60}, {"eval": "QA.render(); QA.renderNow(); true"}, form, ev("__at()"),
        put({"side": "Output"}), pop, put({"side": "Input"}), {"tab": 1}, {"wait": 60}, {"eval": "QA.render(); QA.renderNow(); true"}, form,
        put({"side": "Output"}), pop, put({"side": "Input"}), choose("Damping factor"), ev("[__sent.length, QA.toastLog[QA.toastLog.length - 1]]"), form,
        put({"side": "Output"}), pop, put({"side": "Input"}), choose("Phase"), ev("JSON.stringify(__sent)"), FREE], timeout=300)
    held, shut, at, tabbed, gone, after, sent = got(out)
    assert held == "SELECT" and shut == "DIV" and at == ["zout.show", "BUTTON"] and tabbed == "DIV", (held, shut, at, tabbed)
    assert gone[0] == 0 and "“Damping factor” is no longer available. The setting was not changed." in gone[1] and after == "DIV", (gone, after)
    assert json.loads(sent) == [{"zout": {"show": "Phase"}}]


def test_a_choice_pressed_while_an_earlier_one_is_on_its_way_is_never_lost(served):
    """A press is judged by the choice last asked for, not by what is drawn: the column drawn again before the answer (Show
    descriptions turned off and on) loses nothing, and the choice still drawn as made carries what choosing it means, so that
    pressing it takes the change back. A choice of one setting, of two at once, and a pulldown drawn again meanwhile."""
    b, srv, ctl = served
    seg = lambda k, v: press(f'#panels button[data-set="{k}"][data-v="{v}"]')  # noqa: E731
    again = {"eval": "QA.actions.descriptions(); QA.renderNow(); QA.actions.descriptions(); QA.renderNow(); true"}
    sent = ev("JSON.stringify(__sent)")
    one = ev("(function () { var s = document.querySelector('#panels select[data-set=\"thd.units\"]'), was = s.value; s.value = 'dBu'; s.dispatchEvent(new Event('change', { bubbles: true })); return was; })()")
    back = {"eval": "(function () { var s = document.querySelector('#panels select[data-set=\"thd.units\"]'); if (s.value !== 'dBV') { s.value = 'dBV'; s.dispatchEvent(new Event('change', { bubbles: true })); } return true; })()"}
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": HOLD}, seg("thd.round", "Off"), again, seg("thd.round", "Off"), seg("thd.round", "On"), again, seg("thd.round", "On"), sent,
        {"eval": "__answer(0).then(function () { return __answer(1); })"}, ev("QA.settings().thd.round"), seg("thd.round", "On"), sent,
        {"eval": HOLD}, one, again, back, sent, FREE,
        T.go("analyzer"), {"eval": HOLD}, ev("QA.settings().analyzer.rate"), seg("analyzer.rate", 96000), seg("analyzer.rate", 48000), seg("analyzer.rate", 48000), sent, FREE,
        T.go("tvf"), {"eval": HOLD}, seg("dac.source", "Audio device"), seg("dac.source", "Analyzer outputs"), sent, FREE], timeout=300)
    drawn, value, made, was, pulldown, rate, rates, sources = got(out)
    off, on = {"thd": {"round": "Off"}}, {"thd": {"round": "On"}}
    assert json.loads(drawn) == [off, on] and value == "On" and json.loads(made) == [off, on], (drawn, value, made)
    assert was == "dBV" and json.loads(pulldown) == [{"thd": {"units": "dBu"}}, {"thd": {"units": "dBV"}}], pulldown
    assert rate == 48000 and json.loads(rates) == [{"analyzer": {"rate": r, "capture384": "Off"}} for r in (96000, 48000)], rates
    assert json.loads(sources) == [{"dac": {"source": s}, "tvf": {"source": "The analyzer"}} for s in ("Audio device", "Analyzer outputs")], sources


def test_a_refused_choice_can_be_sent_again(served):
    """The one refused, and the one that stands; a choice asked for before an Undo that is on its way is asked for again; and
    while an Undo of the app's own is on its way, the choice drawn as made is sent, as what the Undo leaves is not known yet."""
    b, srv, ctl = served
    seg = lambda k, v: press(f'#panels button[data-set="{k}"][data-v="{v}"]')  # noqa: E731
    back = {"eval": "(function () { var t = document.createElement('button'); t.dataset.patch = JSON.stringify({ dac: { source: 'Analyzer outputs' }, tvf: { source: 'Outside source' } }); QA.actions['set-many'](t); return true; })()"}
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": HOLD}, seg("thd.round", "Off"), {"eval": "__answer(0, 'thd.round: refused for the test')"}, seg("thd.round", "Off"),
        {"eval": "__answer(1, 'thd.round: refused again')"}, seg("thd.round", "On"), ev("JSON.stringify(__sent)"), FREE,
        T.go("tvf"), {"eval": HOLD}, seg("dac.source", "Audio device"), back, seg("dac.source", "Audio device"), ev("__sent.length"), FREE,
        T.go("thd"), {"eval": HOLD}, {"eval": "(function () { var f = window.fetch; window.fetch = function (u, o) { return /settings\\/revert/.test(u) ? new Promise(function (a, b) { window.__drop = function () { window.fetch = f; b(new Error('held')); }; }) : f(u, o); }; "
            "QA.actions['revert-one']({ dataset: { g: 'thd', k: 'round' } }); return true; })()"}, press('#panels button[data-set="thd.round"].on'), ev("__sent.length"),
        {"eval": "__drop(); new Promise(function (r) { setTimeout(r, 200); })"}, {"eval": "__answer(0)"}, press('#panels button[data-set="thd.round"].on'), ev("__sent.length"), FREE], timeout=300)
    sent, undone, held, after = got(out)
    assert [held, after] == [1, 1], (held, after)
    assert json.loads(sent) == [{"thd": {"round": "Off"}}, {"thd": {"round": "Off"}}, {"thd": {"round": "On"}}] and undone == 3, (sent, undone)


def test_a_value_that_a_step_only_shows_is_stated_by_a_press(served):
    """In the sequence editor: Format shows the project's PCM, its first entry; choosing PCM states it in the step, so that the step
    keeps it whatever the project's format is by then, and choosing it again changes nothing."""
    b, srv, ctl = served
    pcm = {"eval": "(function () { var s = document.querySelector('#creator .cr-panels select[data-set=\"dac.format\"]'), was = s.value; s.value = 'PCM'; if (was !== 'PCM') s.dispatchEvent(new Event('change', { bubbles: true })); QA.render(); QA.renderNow(); return true; })()"}
    now = ev("[JSON.stringify((QA.S.ui.creator.draft.steps[0].settings || {}).dac || {}), QA.S.ui.creator.rev]")
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        {"eval": OPEN},
        {"eval": "(function () { var c = QA.S.ui.creator; c.draft.steps = [{ meas: 'dac', settings: {} }]; c.open = 0; QA.render(); QA.renderNow(); return true; })()"},
        ev("(function () { var s = document.querySelector('#creator .cr-panels select[data-ck=\"dac.format\"]'); return [s.value, s.selectedOptions[0].textContent]; })()"), now, pcm, now, pcm, now], timeout=300)
    shown, before, stated, again = got(out)
    assert shown == ["*project", "Project · PCM"] and before[0] == "{}" and json.loads(stated[0]) == {"format": "PCM"} and again == stated, (shown, before, stated, again)


# -- a pulldown whose stored value is not offered ------------------------------------------------------------------------------------
PICKED = "[].map.call(document.querySelectorAll('#panels select[data-ck=\"%s\"]'), function (s) { var o = s.options[s.selectedIndex]; return [o.value, o.textContent.trim(), o.disabled, [].filter.call(s.options, function (x) { return !x.disabled; }).map(function (x) { return x.value; })]; })[0]"


def test_a_pulldown_shows_a_stored_value_that_is_no_longer_offered(served):
    """Frequency response, Graph: Coherence chosen with the Noise source, then the Stepped one. The pulldown still says
    Coherence, as an entry that cannot be chosen, and choosing Gain is a change and is sent."""
    b, srv, ctl = served
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("fr"), {"eval": STATE}, {"eval": "__set('fr', { method: 'Noise', view: 'Coherence' })"}, ev(PICKED % "fr.view"), {"eval": "__set('fr', { method: 'Stepped' })"}, {"eval": HOLD}, ev(PICKED % "fr.view"),
        {"eval": "(function () { var s = document.querySelector('#panels select[data-ck=\"fr.view\"]'), was = s.selectedIndex; s.value = 'Gain'; if (s.selectedIndex !== was) s.dispatchEvent(new Event('change', { bubbles: true })); return true; })()"},
        ev("JSON.stringify(__sent)"), FREE], timeout=300)
    offered, gone, sent = got(out)
    assert offered[:3] == ["Coherence", "Coherence", False], offered
    assert gone[:3] == ["Coherence", "Coherence", True] and "Coherence" not in gone[3] and "Gain" in gone[3], gone
    assert json.loads(sent) == [{"fr": {"view": "Gain"}}], sent


# every pulldown of a page in every state one choice away: where the choices of a setting depend on the state, each value that a
# state does not offer is stored and drawn in that state
STORED = """(function (pg, contexts) {
  var clone = RULES.clone, bad = [], met = {}, lists = {}, P = document.getElementById('panels'), real = clone(QA.S.server.settings);
  var pulls = function () { return [].filter.call(P.querySelectorAll('select[data-set]'), function (s) { return s.dataset.set.indexOf(pg + '.') === 0; }); };
  var offered = function (s) { return [].filter.call(s.options, function (o) { return !o.disabled; }).map(function (o) { return o.value; }); };
  var states = [];
  contexts.forEach(function (c) {
    var B = clone(real); Object.keys(c[1]).forEach(function (g) { Object.assign(B[g], c[1][g]); }); states.push(B);
    RULES.draw(pg, B, true);
    [].forEach.call(P.querySelectorAll('select[data-set^="' + pg + '."] option:not(:disabled), button[data-set^="' + pg + '."][data-v]'), function (o) {
      var k = (o.closest('[data-set]')).dataset.set.split('.')[1], S = clone(B), v = o.tagName === 'OPTION' ? o.value : o.dataset.v, f = QA.S.schema.groups[pg][k];
      S[pg][k] = (f.choices || []).filter(function (x) { return String(x) === v; })[0]; if (S[pg][k] !== undefined) states.push(S); });
  });
  states.forEach(function (S) { RULES.draw(pg, S, true); pulls().forEach(function (s) { var l = lists[s.dataset.set] = lists[s.dataset.set] || {}; offered(s).forEach(function (v) { l[v] = 1; }); }); });
  states.forEach(function (S) {
    RULES.draw(pg, S, true);
    pulls().map(function (s) { return [s.dataset.set, offered(s)]; }).forEach(function (x) {
      Object.keys(lists[x[0]]).filter(function (v) { return x[1].indexOf(v) < 0; }).forEach(function (v) {
        var k = x[0].split('.')[1], T = clone(S), f = QA.S.schema.groups[pg][k]; T[pg][k] = (f.choices || []).filter(function (c) { return String(c) === v; })[0];
        if (T[pg][k] === undefined) return;
        RULES.draw(pg, T, true);
        var s = P.querySelector('select[data-set="' + x[0] + '"]'); if (!s) return;
        var o = s.options[s.selectedIndex]; met[x[0]] = (met[x[0]] || 0) + 1;
        if (!o || o.value !== v || !o.disabled || !o.textContent.trim() || offered(s).indexOf(v) >= 0) bad.push(x[0] + ' = ' + v + ' shows ' + (o ? o.value + (o.disabled ? ', off' : '') : 'nothing'));
      });
    });
  });
  return { bad: bad.filter(function (x, i) { return bad.indexOf(x) === i; }), met: met };
})(%s, %s)"""


VIEWS = {"noise": ("Spectrum", "Bands", "Hum"), "thd": ("Spectrum", "Residual"), "gen": ("Spectrum", "Waveform")}    # (chosen over the graph, not in the settings)


def test_every_pulldown_shows_the_value_stored_whatever_it_offers(served):
    b, srv, ctl = served
    bad, met = [], {}
    for page in ("thd", "fr", "noise", "zout", "imd", "gen", "trend", "tvf", "tvl"):
        out = b.run(srv.url + "/", 1440, 900, T.READY, [T.go(page), {"eval": T.WALK}, {"eval": STORED % (json.dumps(page), json.dumps([list(c) for c in T.CONTEXTS[:1] + T.DEEP.get(page, [])] + [[v, {**T.DEVICE, page: {"view": v}}] for v in VIEWS.get(page, [])]))}], timeout=300)[-1]
        bad += out["bad"]
        met.update(out["met"])
    assert not bad, "\n".join(bad[:40])
    # (the settings that are a pulldown in a state which does not offer one of their values; noise.avg's is there, greyed out)
    assert {"fr.view", "noise.panes", "noise.avg", "imd.maxOrder"} <= set(met), met


# -- the hookup sheet and the popover ------------------------------------------------------------------------------------------------
def test_no_popover_stands_over_a_dialog(served):
    """One held open by a click closes as the hookup sheet opens (Run by its key, the hookup not confirmed), and none opens under
    it; in the sheet an (i) opens its topic in the sheet itself, folded after its first paragraph, and the pointer opens nothing."""
    b, srv, ctl = served
    ctl.revoke_hookup() if hasattr(ctl, "revoke_hookup") else None
    pop = ev("[!document.querySelector('#infoPop').classList.contains('hidden'), !!document.querySelector('#sheet:not(.hidden) .hookup-dialog'), !!document.querySelector('#sheet .hookup-dialog #topicBox'), !!document.querySelector('#sheet #topicBox details.hint-fold:not([open])')]")
    out = b.run(srv.url + "/", 1440, 900, T.READY, [
        T.go("thd"), {"eval": "(function () { QA.lastPointer = Date.now(); var b = document.querySelector('#panels .info[data-for=\"thd.band\"]'); b.scrollIntoView({ block: 'center' }); b.click(); return true; })()"}, pop,
        {"eval": "QA.command('check'); true"}, T.SETTLE, T.SETTLE, pop,
        {"eval": "QA.openPop(document.querySelector('#panels .info[data-for=\"thd.band\"]'), 'click'); true"}, pop,
        {"eval": "(function () { var b = document.querySelector('#sheet .info[data-topic=\"check\"]'); b.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })); return true; })()"}, {"wait": 450}, pop,
        {"eval": "(function () { document.querySelector('#sheet .info[data-topic=\"check\"]').click(); return true; })()"}, T.SETTLE, pop, {"eval": "QA.closeSheet(); QA.render(); QA.renderNow(); true"}], timeout=300)
    held, opened, under, over, topic = got(out)
    assert held == [True, False, False, False] and opened == [False, True, False, False], (held, opened)
    assert under == opened and over == opened and topic == [False, True, True, True], (under, over, topic)
