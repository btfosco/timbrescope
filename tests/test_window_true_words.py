"""What the window says beside its figures, held against the run it shows: units, references, the band a sweep covered,
the settings a run was made with. Drawn by the window's own code run outside the window (see test_window_js)."""
import html
import json
import re

import pytest

import sweep_figures as SF  # noqa: E402

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from app import engine as E  # noqa: E402
from app import readings as RD  # noqa: E402
from qa403.dut import HighPass  # noqa: E402
from qa403.fake import FakeAnalyzer  # noqa: E402
from test_window_js import app, run  # noqa: E402,F401  (the demo server and the window's scripts, as the window tests have them)

LOOP = {"IN L": "OUT L±", "IN R": "OUT R±"}


def bench(c, ctl, **fake):
    """A device project on a simulated analyzer built as asked, connected, its hookup confirmed."""
    if fake:
        ctl.fake_factory = (lambda: FakeAnalyzer(**fake))
    c.new_project("Words", dut="device", device="A device")
    c.connect(demo=True)
    c.set(analyzer={"settle": 0.1})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")


def tiles(tmp, c, ctl, page, res, ui=None, pre=""):
    """A page's tiles as (title, [row texts], foot)."""
    h = run(tmp, c, ctl, pre + "QA.S.server.view.page = " + json.dumps(page) + "; QA.S.results[" + json.dumps(page) + "] = " + json.dumps(res)
            + "; return QA.tiles(" + json.dumps(page) + ");", ui)
    out = {}
    for t in re.split(r'<div class="tile[^"]*" data-tile=', h)[1:]:
        title = html.unescape(re.sub(r'<[^>]+>', '', re.search(r'<div class=\"tile-head\"><span>(.*?)<button', t).group(1)))
        rows = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", r)).replace(" ", " ")).strip()
                for r in re.findall(r'<div class="trow[^"]*">(.*?)</div>', t, re.S)]
        foot = re.search(r'<div class="tfoot">(.*?)</div>', t)
        out[title] = (rows, html.unescape(foot.group(1)) if foot else "")
    return out


def test_dbr_against_the_left_level_reads_the_left_channel_at_0_dbr_whatever_external_gain(app):
    """window-2: 0 dBr is the left channel's tone as measured; with External gain the reference was the raw level and the
    gain was taken off again, so the left channel read -20 dBr against itself."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.run("thd", wait=True)
    c.set(thd={"units": "dBr", "dbrRef": "Left level", "extGain": 20})
    r = c.results("thd")
    t = tiles(tmp, c, ctl, "thd", r)
    assert t["Level"][0][0].startswith("L 0.000 dBr"), t["Level"]
    off = run(tmp, c, ctl, "return [QA.unitOff({units: 'dBr', dbrRef: 'Left level', extGain: 20}, {channels: {L: {level: 3}}}, 'thd'),"
                           " QA.unitOff({units: 'dBr', dbrRef: 'Typed', dbrVal: 3, extGain: 20}, {channels: {L: {level: 3}}}, 'thd')];")
    assert off == [-3, -23]                              # a typed reference keeps what it did


def test_a_sweep_short_of_the_band_names_the_span_it_covered_and_no_group_delay_reads_0_ms(app):
    """window-6: 'Flat within ±0.222 dB, 20 Hz – 20 kHz' from a 200 Hz – 10 kHz sweep of a device 8.6 dB down at 20 Hz.
    window-3: with no reading at 20 Hz the group delay tile read 0.000 ms (null / 1000 is 0)."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, dut_hp=HighPass(50.0))
    c.set(fr={"start": 200.0, "stop": 10000.0})
    c.run("fr", wait=True)
    r = c.results("fr")
    R = r["results"]
    lo, hi = R["flatSpan"]                                  # the span the points cover, inside the sweep's own
    assert 200.0 <= lo < 250.0 and 9000.0 < hi <= 10000.0, (lo, hi)
    assert "20 Hz – 20 kHz" not in R["summary"] and R["summary"].endswith(E._span_words(R["flatSpan"]))
    assert "20 Hz – 20 kHz" not in r["headline"]["text"]
    assert R["channels"]["L"]["gd20us"] is None
    t = tiles(tmp, c, ctl, "fr", r)
    assert not t["Flatness"][1].startswith("20 Hz") and " kHz, on the curve" in t["Flatness"][1], t["Flatness"]
    assert "20 Hz – 20 kHz" not in t["Phase between the channels"][1]
    gd = t["Group delay at 20 Hz"][0]
    assert all("0.000" not in x and "—" in x and "the sweep is read from 213.1 Hz" in x for x in gd), gd
    labels = [row[0] for row in RD.readings_rows("fr", R)]
    assert any(x.startswith("  largest across") for x in labels) and not any("20 Hz – 20 kHz" in x for x in labels)
    # the whole band swept: named as the band, and the group delay read (about 2.74 ms for a 50 Hz first-order high-pass)
    c.set(fr={"start": 10.0, "stop": 23000.0})
    c.run("fr", wait=True)
    r = c.results("fr")
    R = r["results"]
    assert R["flatSpan"] == [20.0, 20000.0] and R["summary"].endswith("20 Hz – 20 kHz")
    t = tiles(tmp, c, ctl, "fr", r)
    assert t["Flatness"][1].startswith("20 Hz – 20 kHz") and t["Group delay at 20 Hz"][0][0].startswith("L 2.7")


def test_a_harmonic_under_the_noise_has_its_floor_as_a_level_in_the_dbv_column(app):
    """window-4: with the tone at -20 dBV, H3's floor (-126.8 dBc) was printed 'floor -127' under 'L dBV': as a level it is
    -146.8 dBV, the floor against the tone plus the tone's level."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, distortion=(1e-2, 0.0))
    c.set(thd={"level": -20.0, "fft": 32768})
    c.run("thd", wait=True)
    r = c.results("thd")
    L = r["results"]["channels"]["L"]
    h2, h3 = L["harmonics"][0], L["harmonics"][1]
    assert h2["dbc"] is not None and h3["dbc"] is None and h3["floorDbc"] is not None
    tone = h2["dbv"] - h2["dbc"]
    t = run(tmp, c, ctl, "QA.S.server.view.page = 'thd'; QA.S.results.thd = " + json.dumps(r) + "; return QA.pages.harmonics('thd');")
    row = re.findall(r'<div class="table-row num"[^>]*>(.*?)</div>', t)[1]
    cells = [html.unescape(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", row)]
    # (one decimal, as the levels read in the same column: changed on purpose in 0.9.1)
    assert cells[0] == "H3" and cells[3] == "floor " + f"{h3['floorDbc'] + tone:.1f}".replace("-", "−") + " dBV", cells
    assert abs(h3["floorDbc"] + tone - (h3["floorDbc"] - 20.0)) < 0.2


def test_with_an_attenuator_the_volts_on_the_outputs_are_what_they_play(app):
    """window-5: with a 20 dB pad the outputs play 20 dB more than the device gets (help: pad); the words said 501 mV on
    each OUT+ for -6 dBV at the device, where the terminals carry 5.01 V."""
    c, ctl, tmp = app
    bench(c, ctl, wiring={"IN L": "OUT L", "IN R": "OUT R"})
    c.set(path={"pad": 20.0, "mode": "Unbalanced"}, thd={"level": -6.0})
    t = run(tmp, c, ctl, "return QA.playText('thd');")
    assert t.startswith("1.000 kHz at −6.0 dBV at the device") and "5.01 V on each OUT+ that plays" in t and "attenuator" in t, t
    c.set(path={"pad": 20.0, "mode": "Balanced"})
    t = run(tmp, c, ctl, "return QA.playText('thd');")
    assert "5.01 V across each OUT+ and OUT− pair, 2.51 V on each leg" in t, t
    c.set(path={"pad": 0.0, "mode": "Unbalanced"})
    t = run(tmp, c, ctl, "return QA.playText('thd');")
    assert t.endswith("501 mV on each OUT+ that plays"), t


def test_a_level_sweep_with_no_step_from_minus_20_to_0_dbv_says_its_whole_sweep_was_graded_and_steps_come_from_the_run(app):
    """window-7: a plan of -60, -45, -30 dBV was graded on 'Worst THD+N, −20 to 0 dBV' (the -60 dBV step's figure) and the
    At −20 dBV tile said the limit applies there. window-8: the Steps foot read today's settings ('2 dB apart', a frequency
    the run wasn't made at, a stop it didn't have). (Changed on purpose: said by the figures of the run's presentation.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, distortion=(2e-3, 0.0))
    c.set(tvl={"plan": "Custom", "list": "-60, -45, -30", "freq": 1000.0, "fft": 8192}, limits={"on": True})
    c.run("tvl", wait=True)
    r = c.results("tvl")
    assert r["results"]["channels"]["L"]["worstTopWindow"] == "the whole sweep"
    assert r["verdict"]["metric"] == "Worst THD+N, the whole sweep"
    f = SF.figures("tvl", r)
    assert f["Worst THD+N"][1]["Over"] == "the whole sweep", f["Worst THD+N"]
    assert f["Steps"][1]["How it stepped"] == "15 dB apart · 1 kHz", f["Steps"]
    c.set(tvl={"freq": 100.0, "stopAt": "1"})                         # changed after the run: the run on show is unchanged
    f = SF.figures("tvl", c.results("tvl"))
    assert f["Steps"][1]["How it stepped"] == "15 dB apart · 1 kHz", f["Steps"]
    # a sweep with steps from -20 to 0 dBV keeps the window's name
    c.set(tvl={"plan": "Custom", "list": "-30, -20, -10, 0", "freq": 1000.0})
    c.run("tvl", wait=True)
    r = c.results("tvl")
    assert r["verdict"]["metric"] == "Worst THD+N, −20 to 0 dBV"
    f = SF.figures("tvl", r)
    assert f["Worst THD+N"][1]["Over"] == "−20 to 0 dBV" and f["Steps"][1]["How it stepped"] == "10 dB apart · 1 kHz · stops above 1 %"   # this run had the stop


def test_a_frequency_sweep_s_steps_foot_says_settled_only_when_its_steps_did(app):
    """window-8, the tvf foot: 'Every step settled' came from the Settling setting now, not from the steps of the run.
    (Changed on purpose: said in the Steps figure's Detail, from the run's presentation.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.set(tvf={"pts": "3", "fft": 8192, "settle": None})
    c.run("tvf", wait=True)
    r = c.results("tvf")
    assert all(st.get("settled") is None for st in r["results"]["steps"])
    c.set(tvf={"settle": 0.05})                                        # changed after the run
    assert SF.figures("tvf", c.results("tvf"))["Steps"][1]["Settling"] == "every step read once"
    c.run("tvf", wait=True)
    r = c.results("tvf")
    assert all(st.get("settled") is True for st in r["results"]["steps"])
    c.set(tvf={"settle": None})
    assert SF.figures("tvf", r)["Steps"][1]["Settling"] == "every step settled"


def test_a_tone_too_few_bins_up_reads_no_harmonic_looked_for_and_the_level_sweep_names_the_tone_played(app):
    """sweeps2-9: at 192 kHz on 32768 points a step set at 20 Hz plays 17.58 Hz, on bin 3, where no harmonic can be looked
    for: the frequency sweep's 'THD at the first step' said 'no harmonic above the noise', and the level sweep's tiles
    'At 20 Hz'. sweeps2-14: the level sweep's Steps foot said nothing of steps that never settled. (Changed on purpose:
    said by the figures of the run's presentation.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, distortion=(0.02, 0.0))
    c.connect(demo=True, rate=192000)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    c.set(tvf={"pts": "Custom", "list": "20, 1k", "level": -10.0, "floor": "Off", "settle": None, "fft": 32768})
    c.run("tvf", wait=True)
    r = c.results("tvf")
    assert r["results"]["fs"] == 192000 and r["results"]["steps"][0]["L"]["harmonicsUnread"]
    rows, _ = SF.figures("tvf", r)["THD, first step"]
    assert not any("no harmonic above the noise" in x for x in rows), rows
    assert rows[0].split(" —")[0] in ("L", "L R") and "too few FFT bins" in rows[0], rows
    c.set(tvl={"freq": 20.0, "from": -20.0, "to": -10.0, "step": 10.0, "floor": "Off", "fft": 32768})
    c.run("tvl", wait=True)
    r = c.results("tvl")
    f = SF.figures("tvl", r)
    assert f["THD+N at 0 dBV"][1]["Tone"] == "17.6 Hz (set 20 Hz)", f["THD+N at 0 dBV"]
    assert f["Steps"][1]["How it stepped"] == "10 dB apart · 17.6 Hz (set 20 Hz)", f["Steps"]
    r["results"]["steps"][0]["settled"] = False                      # a step that never settled, as a drifting device gives
    f = SF.figures("tvl", r)
    assert f["Steps"][1]["Settling"] == "1 never settled" and "1 never settled" in f["Steps"][0][0], f["Steps"]


# a canvas that takes every call, so the graph can be drawn and its model read
GRAPH = """var __stub = new Proxy({}, { get: function (t, k) { if (k in t) return t[k]; if (k === 'width') return 10; return function () { return __stub; }; }, set: function (t, k, v) { t[k] = v; return true; } });
window.getComputedStyle = function () { return { getPropertyValue: function () { return "#888"; } }; }; window.devicePixelRatio = 1;
['plot', 'plot2'].forEach(function (id) { document.getElementById(id).getContext = function () { return __stub; }; });
QA.S.server.view.page = 'thd'; QA.S.results.thd = %s; QA.S.resultsKey.thd = 'k';
QA.graph.render('thd'); var M = QA.graph.model(); return { hint: M.hint, off: M.off };"""


def test_the_spectrum_hint_names_the_axis_drawn_and_the_external_gain_only_where_it_is_taken_off(app):
    """window-9: 'log frequency' on the linear axis. window-10: 'less 20 dB external gain' in units V, where the graph
    stays in dBV as the analyzer sees it."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.run("thd", wait=True)
    c.set(thd={"fscale": "Linear"})
    g = run(tmp, c, ctl, GRAPH % json.dumps(c.results("thd")))
    assert "linear frequency" in g["hint"] and "log frequency" not in g["hint"]
    c.set(thd={"fscale": "Log", "units": "V", "extGain": 20})
    g = run(tmp, c, ctl, GRAPH % json.dumps(c.results("thd")))
    assert g["off"] == 0 and "external gain" not in g["hint"] and "log frequency" in g["hint"]
    c.set(thd={"units": "dBV", "extGain": 20})
    g = run(tmp, c, ctl, GRAPH % json.dumps(c.results("thd")))
    assert g["off"] == -20 and "less 20 dB external gain" in g["hint"]
    c.set(thd={"units": "dBr", "dbrRef": "Left level", "extGain": 20})       # a ratio to the measured left level: no gain taken off
    g = run(tmp, c, ctl, GRAPH % json.dumps(c.results("thd")))
    assert "external gain" not in g["hint"]


def test_a_level_s_small_figure_is_the_same_level_as_the_large_one(app):
    """window-11: with External gain 20 dB, 'L 199.526 mV · 6.000 dBV': the small figure was the analyzer's level beside an
    input-referred one; 199.5 mV is -14.0 dBV."""
    c, ctl, tmp = app
    out = run(tmp, c, ctl, "return [QA.fmtLevel(6.0206, {units: 'V', extGain: 20}, null, 'thd'), QA.fmtLevel(6.0206, {units: 'dBu', extGain: 20}, null, 'thd'),"
                           " QA.fmtLevel(6.0206, {units: 'dBV', extGain: 20}, null, 'thd'), QA.fmtLevel(6.0206, {units: 'V', extGain: 0}, null, 'thd')];")
    assert out[0] == ["200.000", "mV", "−13.979 dBV"]
    assert out[1] == ["−11.761", "dBu", "−13.979 dBV"]
    assert out[2] == ["−13.979", "dBV", "200.0 mV"]
    assert out[3] == ["2.0000", "V", "6.021 dBV"]


def test_with_external_gain_the_noise_density_s_large_figure_is_the_input_referred_one(app):
    """window-12: the large figure was the output's density while the foot said 'Input-referred'."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, dut_noise=10e-6)
    c.set(noise={"extGain": 20})
    c.run("noise", wait=True)
    r = c.results("noise")
    d = r["results"]["channels"]["L"]["density"]
    t = tiles(tmp, c, ctl, "noise", r)["Noise density at 1 kHz"]
    assert t[1].startswith("Input-referred")
    from app.readings import density_text            # each figure as finely as it is known (reports2-25)
    # (changed on purpose: the output's figure carries its unit too)
    assert t[0][0] == f"L {density_text(d['input']['1000'], d['inputHw']['1000'])} {density_text(d['at']['1000'], d['atHw']['1000'])} at the output", t


def test_a_crosstalk_sweep_s_run_line_says_a_sweep_not_tones(app):
    """window-13: 'Run … 59 tones each way' for a log sweep, 59 being the frequencies it is read at."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, crosstalk_db_1k=-60.0)
    c.set(xtalk={"method": "Sweep"})
    c.run("xtalk", wait=True)
    r = c.results("xtalk")
    n = len(r["results"]["directions"]["LR"]["f"])
    line = run(tmp, c, ctl, "QA.S.server.view.page = 'xtalk'; QA.S.results.xtalk = " + json.dumps(r) + "; return QA.pages.runLine('xtalk');")
    assert f"a log sweep each way, read at {n} frequencies, at" in line and "tones each way" not in line, line


def test_tiny_figures_are_plain_decimals_never_exponent_notation(app):
    """window-14: the wow & flutter tiles printed '4.0e-7 %' on the analyzer's own noise-free tone; QA.pct did so below
    -160 dB and the µW and µV parts below a millionth."""
    c, ctl, tmp = app
    out = run(tmp, c, ctl, "return [QA.pct(-172), QA.plain(4.04e-7, 2), QA.plain(0, 2), QA.wParts(3.2e-13), QA.vParts(4.5e-13), QA.pct(-60)];")
    assert out == ["0.00000025 %", "0.00000040", "0.0", ["0.000000320", "µW"], ["0.000000450", "µV"], "0.1000 %"], out
    bench(c, ctl, wiring=LOOP, noise=False)
    c.set(wf={"source": "The analyzer", "depth": 0, "duration": 8})
    c.run("wf", wait=True)
    h = run(tmp, c, ctl, "QA.S.server.view.page = 'wf'; QA.S.results.wf = " + json.dumps(c.results("wf")) + "; return QA.tiles('wf');")
    assert not re.findall(r"\de[-+]\d", re.sub(r"<[^>]+>", " ", h))


def test_the_ratio_and_threshold_tile_gives_the_knee_s_output_beside_its_input(app):
    """window-15: help 'dynamics' says the output at the knee is given beside the threshold; the tile gave only the input.
    (Changed on purpose: the level sweep's page is drawn from its presentation; the same figure, in every reading.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.set(tvl={"plan": "Custom", "list": "-30, -20, -10", "fft": 8192})
    c.run("tvl", wait=True)
    r = c.results("tvl")
    for ch in "LR":
        r["results"]["channels"][ch]["dynamics"] = {"kind": "compression", "ratio": 4.0, "thresholdIn": -20.0, "thresholdOut": -14.5}
    rows, _ = SF.figures("tvl", r)["Ratio of the static curve"]
    assert rows[0] in ("L 4.00 : 1 compresses above −20.0 dBV in (−14.5 dBV out)", "L R 4.00 : 1 compresses above −20.0 dBV in (−14.5 dBV out)"), rows


def test_a_mark_over_from_the_first_step_says_so_not_that_it_was_not_reached(app):
    """sweeps2-23: set at the output, 0.5 to 2 V, a device at 1.77 % THD+N on the first step: 'Output at 1 % THD+N —
    not reached in this sweep', and the summary offered the largest output as if the device stayed under 1 % up to it.
    (Changed on purpose: the page draws each mark as a figure of its own, from the run's presentation.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, distortion=(0.05, 0.0))
    c.set(tvl={"drive": "Output volts", "fromV": 0.5, "toV": 2.0, "step": 2.0, "floor": "Off"})
    c.run("tvl", wait=True)
    r = c.results("tvl")
    res = r["results"]
    L = res["channels"]["L"]
    assert res["steps"][0]["L"]["thdn"] > -40.0 and L["outAt"]["1"] is None
    assert L["outAtWhy"]["1"] == "over" and L["outAtWhy"]["10"] == "never"
    assert "over 1 % THD+N from the first step" in res["summary"] and "largest output" not in res["summary"]
    f = SF.figures("tvl", r)
    rows, _ = f["Output at 1 % THD+N"]
    assert all("over 1 % from the first step" in x and "not reached" not in x for x in rows), rows
    assert all("over" not in x and "—" not in x for x in f["Output at 3 % THD+N"][0]), f["Output at 3 % THD+N"]   # 3 % is reached
    assert all("not reached in this sweep" in x for x in f["Output at 10 % THD+N"][0]), f["Output at 10 % THD+N"]  # 10 % never
    got = {row[0]: row[1:] for row in RD.readings_rows("tvl", res)}
    assert got["Output at 1 % THD+N"][0] == "— (over from the first step)" and got["Output at 10 % THD+N"][0] == "—"
    for ch in "LR":                                                        # a device over 3 % from the first step too
        res["channels"][ch]["outAt"]["3"] = None
        res["channels"][ch]["outAtWhy"]["3"] = "over"
    rows, _ = SF.figures("tvl", r)["Output at 3 % THD+N"]
    assert all("over 3 % from the first step" in x for x in rows), rows


def test_a_frequency_sweep_names_the_harmonics_on_the_mains_and_a_best_thdn_of_noise_alone(app):
    """sweeps2-6, sweeps2-17: 'THD at the first step -59.1 dB' was 60, 120 and 180 Hz of hum read in H3, H6 and H9 of a
    20.5 Hz tone; 'Best THD+N -106.7 dB at 16 kHz' was the noise alone, H2 above the band. (Changed on purpose: the
    page is drawn from its presentation, whose Best THD+N is read only where H2 and H3 lie in the band.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, hum=[(60.0, 1e-4), (120.0, 1e-4), (180.0, 1e-4)])
    c.set(noise={"mains": 60}, tvf={"level": -40.0, "settle": None, "stop": 200.0})
    c.run("tvf", wait=True)
    f = SF.figures("tvf", c.results("tvf"))
    rows = f["THD, first step"][0]
    assert all("left out: on the mains" in r and "H3" in r for r in rows), rows
    assert not any(r.split(" ")[1].startswith("<") for r in rows), rows     # no bound that counts the hum
    c.set(tvf={"level": -10.0, "start": 12500.0, "stop": 20000.0})
    c.run("tvf", wait=True)
    f = SF.figures("tvf", c.results("tvf"))
    assert all("no step has H2 and H3 in the band" in r for r in f["Best THD+N"][0]), f["Best THD+N"]
    assert all("outside the band" in r for r in f["Best THD+N, over every step"][0]), f["Best THD+N, over every step"]


def test_the_largest_gain_change_names_each_channel_s_own_level_to_0_01_db(app):
    """sweeps2-22: 'Gain, largest change L +0.2100 dB R −1.0000 dB · … · the largest at −40.0 dBV': the left channel's
    level under both figures (the right's is at 0 dBV), and four decimals (sweeps2-11). Each row names its own level, to
    0.01 dB; a channel that didn't play says so. (Changed on purpose: drawn from the run's presentation.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.set(tvl={"from": -40.0, "to": 0.0, "step": 10.0, "floor": "Off"})
    c.run("tvl", wait=True)
    r = c.results("tvl")
    ch = r["results"]["channels"]
    ch["L"].update(gainDeparture=0.21, departureAt=-40.0)
    ch["R"].update(gainDeparture=-1.0, departureAt=0.0)
    rows, _ = SF.figures("tvl", r)["Gain, largest change"]
    assert rows == ["L +0.21 dB at −40.0 dBV", "R −1.00 dB at 0.0 dBV"], rows
    by = {row[0]: row[1:] for row in RD.readings_rows("tvl", r["results"])}
    assert by["Gain, largest change"] == ["0.21 dB", "-1.00 dB"], by["Gain, largest change"]
    # only the left played: the right says so, and the left still names its level
    r["results"]["channelsPlayed"] = "L"
    ch["R"] = None
    rows, _ = SF.figures("tvl", r)["Gain, largest change"]
    assert rows[0] == "L +0.21 dB at −40.0 dBV" and rows[1] == "R — not playing", rows
    # every step's tone in the noise: a dash that says so
    ch["L"].update(gainDeparture=None, departureAt=None, departureLeftOut=5)
    rows, _ = SF.figures("tvl", r)["Gain, largest change"]
    assert rows[0] == "L — every step in the noise", rows


def test_the_largest_gain_change_foot_counts_only_the_steps_it_was_taken_over(app):
    """sweeps-09-b16-1: the foot said 'across all 17 levels' while the figure left out the 10 steps in the noise, and
    'across all 3 levels' beside its own 'every step in the noise'. It names the steps actually used, of the sweep's.
    (Changed on purpose: said in the figure's Detail, drawn from the run's presentation.)"""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.set(tvl={"from": -40.0, "to": 0.0, "step": 10.0, "floor": "Off"})
    c.run("tvl", wait=True)
    r = c.results("tvl")
    ch, n = r["results"]["channels"], len(r["results"]["steps"])
    assert all(ch[x]["departureSteps"] == n for x in "LR"), (ch["L"]["departureSteps"], n)
    against = lambda: SF.figures("tvl", r)["Gain, largest change"][1]["Against"]      # noqa: E731
    assert against() == f"the gain where the sweep is cleanest, across all {n} levels", against()
    ch["L"].update(departureSteps=2, departureLeftOut=n - 2)
    ch["R"].update(departureSteps=2, departureLeftOut=n - 2)
    assert against() == f"the gain where the sweep is cleanest, across 2 of {n} levels", against()
    ch["R"].update(departureSteps=3, departureLeftOut=n - 3)
    assert against() == f"the gain where the sweep is cleanest, across L 2, R 3 of {n} levels", against()
    for x in "LR":
        ch[x].update(gainDeparture=None, departureAt=None, departureSteps=0, departureLeftOut=n)
    assert against() == "the gain where the sweep is cleanest", against()
    # only the right played, 4 of its steps used: the count is the right's alone
    r["results"]["channelsPlayed"] = "R"
    ch["L"] = None
    ch["R"].update(gainDeparture=0.03, departureAt=-40.0, departureSteps=4, departureLeftOut=n - 4)
    assert against() == f"the gain where the sweep is cleanest, across 4 of {n} levels", against()


def test_a_crosstalk_run_line_names_each_direction_s_level_when_they_differ(app):
    """channels-02-b2-1: set at the device's output, each direction plays its own generator level, but the run line gave
    L→R's alone: '11 tones each way at 1 V RMS out (−4.00 dBV in)' when R→L played at −10.00 dBV."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, crosstalk_db_1k=-60.0)
    c.run("xtalk", wait=True)
    r = c.results("xtalk")
    res = r["results"]
    res["drive"], res["level"], res["levels"] = {"text": "1 V RMS"}, -4.0, {"LR": -4.0, "RL": -10.0}
    js = "QA.S.server.view.page = 'xtalk'; QA.S.results.xtalk = " + json.dumps(r) + "; return QA.pages.runLine('xtalk');"
    line = run(tmp, c, ctl, js)
    assert "at 1 V RMS out (L→R −4.00, R→L −10.00 dBV in)" in line, line
    res["drive"] = None
    line = run(tmp, c, ctl, "QA.S.server.view.page = 'xtalk'; QA.S.results.xtalk = " + json.dumps(r) + "; return QA.pages.runLine('xtalk');")
    assert "at L→R −4.0, R→L −10.0 dBV" in line, line
    res["levels"] = {"LR": -4.0, "RL": -4.0}                  # one level both ways: said once, as before
    line = run(tmp, c, ctl, "QA.S.server.view.page = 'xtalk'; QA.S.results.xtalk = " + json.dumps(r) + "; return QA.pages.runLine('xtalk');")
    assert "each way at −4.0 dBV" in line and "L→R" not in line, line


def test_external_gain_s_words_say_which_views_it_is_taken_off(app):
    """consistency-04-b7-1/2: with External gain 20 dB the panel said 'the Noise reading and the graph read 20 dB lower',
    while the Waveform and Hum views draw the signal at the analyzer's inputs, and the hum marker's card gave its line at
    the analyzer's inputs, 20 dB from where its marker sits, without a word."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.run("noise", wait=True)
    size = ("var cv = document.getElementById('plot'); try { Object.defineProperty(cv, 'clientWidth', { value: 900 }); Object.defineProperty(cv, 'clientHeight', { value: 420 }); }"
            " catch (e) { cv.clientWidth = 900; cv.clientHeight = 420; }\n")
    stub = GRAPH.split("QA.S.server.view.page")[0]
    said = "at the analyzer’s inputs"

    def look(view):
        c.set(noise={"view": view})
        res = c.results("noise")
        for ch in "LR":                                     # a hum line clear of the noise, so the spectrum marks it
            res["results"]["channels"][ch]["lines"] = [{"hz": 120.0, "dbv": -100.0, "above": 20.0}]
        return run(tmp, c, ctl, stub + size + "QA.S.server.view.page = 'noise'; QA.S.results.noise = " + json.dumps(res)
                   + "; QA.S.resultsKey.noise = 'k'; QA.S.ui.mk = 'hum120'; QA.graph.render('noise'); var M = QA.graph.model();"
                   " return { hint: M.hint, ov: document.getElementById('plotOverlay').innerHTML, panel: QA.panels('noise') };")

    for eg in (0.0, 20.0):
        c.set(noise={"extGain": eg})
        sp = look("Spectrum")
        card = html.unescape(re.search(r'<div class="mcard".*', sp["ov"], re.S).group(0))
        assert "Hum at 120 Hz" in card and (said in card) == bool(eg)
        for view in ("Waveform", "Hum"):
            assert (said in look(view)["hint"]) == bool(eg), view
    panel = html.unescape(sp["panel"])
    assert "the graph read" not in panel and "the spectrum and the Bands view read 20 dB lower" in panel and "other views stay at the analyzer’s inputs" in panel
    c.set(noise={"units": "V", "view": "Spectrum"})                    # in V the spectrum stays in dBV: nothing taken off it
    panel = html.unescape(look("Spectrum")["panel"])
    assert "The Noise reading reads 20 dB lower" in panel and "the graph stay at the analyzer’s inputs" in panel
