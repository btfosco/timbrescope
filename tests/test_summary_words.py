"""Figures in words as a person reads them: the one-line summaries (which the film strip, the headline, the recipe's
rows and the reports show), the readings rows, the recipes' texts. Plain figures to three significant figures, never
exponent notation; powers and resistances with their SI prefixes; one minus sign; the graded figure first."""
import json
import math
import re
from pathlib import Path

import pytest

from app import engine as E
from app import flutter as FL
from app import headline as HL
from app import readings as RD
from app import settings as ST
from app import trend as TR
from app import words as W
from qa403 import QA403
from qa403.fake import FakeAnalyzer

EXP = re.compile(r"\d[eE][+-]?\d")


def qa(gain_db=0.0, **kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain_db, **kw)
    q = QA403(fake, relock_s=0)
    q.connect()
    q.arm(ST.CEILING_DBV, output="balanced")
    return q


def test_the_words_helpers():
    assert [W.power(x) for x in (0.003333, 5e-6, 0.000398, 3.216, 200.0)] == ["3.33 mW", "5 µW", "398 µW", "3.22 W", "200 W"]
    assert [W.hz(x) for x in (16000.4883, 1249.5, 60.0586, 21819.0, 20000.0)] == ["16 kHz", "1.25 kHz", "60.1 Hz", "21.8 kHz", "20 kHz"]
    assert [W.ohms(x) for x in (8.0, 10000.0, 100000.0, 1e6)] == ["8 Ω", "10 kΩ", "100 kΩ", "1 MΩ"]
    assert W.sig(5645520.25) == "5650000" and W.sig(0.000398) == "0.000398" and W.sig(9.996) == "10" and W.sig(-2.82172) == "−2.82"
    assert W.fixed(-0.0004, 2, signed=True) == "0.00" and W.fixed(0.004, 2, signed=True) == "0.00" and W.fixed(-0.02, 2, signed=True) == "−0.02"
    assert W.pct_of_db(-114.3) == "0.000193 %" and W.minus("worst THD+N from −20 dBV -102.7 dB") == "worst THD+N from −20 dBV −102.7 dB"
    assert W.minus("Model X-100 at -6 dBV") == "Model X-100 at −6 dBV"
    assert FL.pct_text(0.00005) == "0.00005" and HL._pct(20 * math.log10(2.2e-6)) == "0.00022 %"
    # the prefix settled after rounding: just under a step reads as the step above, never "1000 mV"
    assert [W.volts(0.9996), W.power(0.9996), W.hz(999.6), W.ohms(999.7), W.ohms(999999.0), W.seconds(0.0009996)] == \
        ["1 V", "1 W", "1 kHz", "1 kΩ", "1 MΩ", "1 ms"]
    assert [W.volts(0.9994), W.hz(999.4), W.volts(-0.9996), W.hz(-999.6)] == ["999 mV", "999 Hz", "−1 V", "−1 kHz"]


def test_a_noise_run_graded_on_its_s_n_leads_with_it_and_names_the_rated_output():
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 10.0, "ratedUnit": "W"},
                                          "noise": {"fft": 8192, "avg": 1, "grade": "S/N against the reference", "snrRef": 10 * math.log10(80.0)}})
    r = E.analyse_noise(E.acquire_noise(E.Ctx(qa(), s)), s)
    assert r["summary"].startswith("S/N ") and " dB against the rated 10 W into 8 Ω · noise −" in r["summary"]
    v = E.verdict("noise", r, {"noise": 85.0})
    assert v["metric"] == "S/N against the rated 10 W into 8 Ω" and v["atLeast"]
    s["noise"]["snrRef"] = 0.0                                               # a reference that isn't the rated output: its level
    r = E.analyse_noise(E.acquire_noise(E.Ctx(qa(), s)), s)
    assert " dB against 0 dBV · noise " in r["summary"] and E.verdict("noise", r, {"noise": 85.0})["metric"] == "S/N against 0 dBV"
    s["noise"]["grade"] = "Level"                                            # graded on the level: as before
    assert E.analyse_noise(E.acquire_noise(E.Ctx(qa(), s)), s)["summary"].startswith("Noise −")


def test_level_and_distortion_on_a_device_says_its_gain():
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "An amplifier", "load": 8.0}, "thd": {"fft": 8192, "level": -20.0}})
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa(20.0, dut_clip_v=12.0), s)), s)
    assert re.fullmatch(r"THD\+N −\d+\.\d / −\d+\.\d dB · gain \+20\.0 / \+20\.0 dB", r["summary"]), r["summary"]
    h = HL.headline("thd", r)["text"]
    assert not EXP.search(h) and re.search(r" at \d+(\.\d+)? (m|µ)?V, \d+(\.\d+)? (m|µ)?W", h), h     # 997 mV, 124 mW: never exponent notation
    loop = ST.validate_patch(ST.defaults(), {"thd": {"fft": 8192, "level": -20.0}})
    assert "gain" not in E.analyse_thd(E.acquire_thd(E.Ctx(qa(), loop)), loop)["summary"]       # a loopback: no device's gain


def test_a_level_sweep_in_watts_and_its_minus_signs():
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "An amplifier", "load": 8.0},
                                          "tvl": {"drive": "Output watts", "fromW": 0.01, "toW": 20.0, "step": 6.0, "fft": 8192}})
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa(20.0, dut_clip_v=12.0), s)), s)
    assert re.search(r"1 % THD\+N at \d+(\.\d+)? (W|mW) / \d+(\.\d+)? (W|mW)$", r["summary"]), r["summary"]
    assert re.search(r"levels · worst THD\+N −\d+\.\d dB over every step · ", r["summary"])          # the graded figure first (no stop set)
    s2 = ST.validate_patch(ST.defaults(), {"tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192}})
    r2 = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa(), s2)), s2)
    # the figure, then the window it is the worst over (decision F36): never a dB figure straight after a dBV one
    assert re.search(r"levels · worst THD\+N −\d+\.\d dB \(−20 to 0 dBV\)$", r2["summary"]), r2["summary"]
    assert "-" not in r2["summary"]                                                          # one minus sign throughout
    s3 = ST.validate_patch(ST.defaults(), {"tvl": {"from": -60, "to": -40, "step": 10, "fft": 8192}})
    r3 = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa(), s3)), s3)
    assert r3["summary"].endswith(" dB (the whole sweep)"), r3["summary"]                    # no step in −20 to 0 dBV: said


def test_the_trend_s_drift_has_no_signed_zero():
    s = ST.validate_patch(ST.defaults(), {"trend": {"duration": 2.0, "fft": 8192, "level": -10.0}})
    r = TR.analyse(TR.acquire(E.Ctx(qa(), s)), s)
    m = re.search(r"level (\S+) / (\S+) dB from first to last", r["summary"])
    assert m and all(re.fullmatch(r"([+−]\d+\.\d\d|0\.00)", x) for x in m.groups()), r["summary"]
    assert "+0.00 " not in r["summary"] and "−0.00 " not in r["summary"] and "0.000" not in r["summary"]


def test_readings_rows_say_frequencies_to_three_figures_and_one_quantity_a_column():
    s = ST.validate_patch(ST.defaults(), {"thd": {"fft": 8192, "level": -6.0, "xtalk": "Off"}})
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa(), s)), s)
    r["match"] = {"db": 0.0123, "deg": 2.2834}
    rows = RD.readings_rows("thd", r)
    by = {row[0]: row[1:] for row in rows}
    # a figure of the pair: one, under L with nothing under R (printed across both columns), the phase a row of its own
    assert by["Gain matching, R−L"] == ["0.012 dB", ""] and by["Interchannel phase, R−L"] == ["2.3 °", ""]
    assert re.fullmatch(r"-?\d+\.\d °", by["Phase"][0]) and re.fullmatch(r"-?(\d\.\d\d|0\.\d\d\d) V", by["Positive peak"][0])
    assert re.fullmatch(r"-?\d+\.\d dBV", by["RMS level"][0])
    fr = {"meas": "fr", "refHz": 1000.0, "channels": {c: {"gain1k": 0.0, "flatMin": -0.001, "flatMax": 0.007,
                                                           "corners": {"hi3": {"hz": 21819.4, "beyond": True}, "lo3": {"hz": 10.62, "beyond": True}},
                                                           "at": [{"hz": 1000.0, "gain": 0.0, "phase": 2.2834}]} for c in "LR"}}
    by = {row[0]: row[1:] for row in RD.readings_rows("fr", fr)}
    assert by["Upper −3 dB cutoff"] == ["beyond 21800 Hz", "beyond 21800 Hz"] and by["Lower −3 dB cutoff"][0] == "beyond 10.6 Hz"     # the row's one unit
    assert by["  phase"][0] == "2.3 °"
    imd = {"meas": "imd", "std": "SMPTE", "mode": "Single", "f1": 60.0586, "f2": 7000.49, "channels": {c: {"tone1": -12.0, "tone2": -24.0} for c in "LR"}}
    labels = [row[0] for row in RD.readings_rows("imd", imd)]
    assert "Tone 1, 60.1 Hz" in labels and "Tone 2, 7 kHz" in labels
    z = {"meas": "zout", "nominal": 8.0, "channels": {c: {"df1k": 5645520.25, "dfMin": 120.456} for c in "LR"}}
    by = {row[0]: row[1:] for row in RD.readings_rows("zout", z)}
    assert by["Damping factor at 1 kHz, against 8 Ω"] == ["5650000", "5650000"] and by["Lowest damping factor"][0] == "120"
    for m, res in (("thd", r), ("fr", fr), ("imd", imd), ("zout", z)):
        for row in RD.readings_rows(m, res):
            assert not any(EXP.search(str(x)) for x in row), row


def test_the_line_stage_recipes_speak_of_a_line_stage():
    root = Path(__file__).resolve().parents[1] / "app" / "recipes"
    for name in ("line-solid.json", "line-valve.json"):
        r = json.loads((root / name).read_text(encoding="utf-8"))
        assert "a second load ten times that" in r["needs"], name                 # the output impedance step's load named
        ask = next(st["ask"] for st in r["steps"] if st["name"].startswith("Input overload"))
        assert "10 dB under where it clipped, or where it stopped at the ceiling" in ask and len(ask) <= 300
    about = json.loads((root / "analyzer.json").read_text(encoding="utf-8"))["about"]
    assert "−115 dBV, −105 dB THD+N" in about and not re.search(r"(?<![\w.])-\d", about)


def test_a_frequency_reading_keeps_its_row_s_one_unit_and_a_label_holds_no_run_s_figure():
    # a frequency alone in a cell is in Hz whatever its size (a rule is in the reading's own unit, and runs side by side
    # difference the figures): 1200 Hz, not 1.2 kHz; a frequency inside words keeps kHz
    z = {"meas": "zout", "nominal": 8.0, "channels": {c: {"worst": 0.05, "worstAt": 16000.4883, "z1k": 0.04} for c in "LR"}}
    by = {row[0]: row[1:] for row in RD.readings_rows("zout", z)}
    assert by["  at"] == ["16000 Hz", "16000 Hz"]
    tvf = {"meas": "tvf", "channels": {c: {"worstThdn": -90.0, "worstAt": 999.6} for c in "LR"}}
    assert next(row[1:] for row in RD.readings_rows("tvf", tvf) if row[0] == "  at") == ["1000 Hz", "1000 Hz"]
    imp = {"meas": "imp", "channels": {"Z": {"min": {"ohm": 6.2, "hz": 1234.5}, "max": {"ohm": 30.1, "hz": 52.3}}}}
    by = {row[0]: row[1:] for row in RD.readings_rows("imp", imp)}
    assert by["Lowest |Z|"][0] == "6.200 Ω at 1.23 kHz" and by["Highest |Z|"][0] == "30.10 Ω at 52.3 Hz"
    # a figure that differs from run to run is in a cell, under a label that doesn't
    trend = {"meas": "trend", "points": 25, "duration": 4.1, "channels": {}}
    assert RD.readings_rows("trend", trend)[:2] == [["Readings", "25", ""], ["  over", "4.1 s", ""]]
    hand = {"meas": "trend", "points": 4, "hand": {"what": "Volume, o'clock", "rows": []}, "balance": {"worst": 0.0123, "at": "2 o'clock"}}
    assert RD.readings_rows("trend", hand) == [["Readings by hand", "4", ""], ["  against", "volume, o'clock", ""],
                                               ["Balance, R−L, at most", "0.012 dB", ""], ["  at", "2 o'clock", ""]]
    outside = {"meas": "tvf", "outside": {"heardS": 12.345}, "steps": [{}] * 7, "channels": {}}
    by = {row[0]: row[1:] for row in RD.readings_rows("tvf", outside)}
    assert by["Tones heard"] == ["7", ""] and by["  in"] == ["12.3 s", ""]
    zin = {"meas": "zout", "side": "input", "rs": 10000.0, "rsTotal": 20000.0, "channels": {}}
    assert RD.readings_rows("zout", zin)[:2] == [["Input impedance, by a series resistor, each leg", "10 kΩ", ""], ["  in all", "20 kΩ", ""]]


def test_the_level_sweeps_worst_is_named_for_what_it_is_taken_over():
    """The verdict named '−20 to 0 dBV' when no step lay there and the worst was the whole sweep's; set at the output with
    no stop, the summary, verdict and readings said 'short of the stop' when there was none."""
    s = ST.validate_patch(ST.defaults(), {"tvl": {"from": -60, "to": -40, "step": 10, "fft": 8192, "floor": "Off"}})
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa(), s)), s)
    assert r["channels"]["L"]["worstTopWindow"] == "the whole sweep"
    assert E.verdict("tvl", r, {"tvl": -85.0})["metric"] == "Worst THD+N, the whole sweep"
    s2 = ST.validate_patch(ST.defaults(), {"tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192, "floor": "Off"}})
    r2 = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa(), s2)), s2)
    assert E.verdict("tvl", r2, {"tvl": -85.0})["metric"] == "Worst THD+N, −20 to 0 dBV"
    s3 = ST.validate_patch(ST.defaults(), {"tvl": {"drive": "Output volts", "fromV": 0.05, "toV": 5.0, "step": 6.0, "fft": 8192,
                                                   "floor": "Off", "stopAt": "Off"}})
    r3 = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa(20.0, dut_clip_v=8.0), s3)), s3)
    assert r3["stopReason"] is None
    assert " over every step · " in r3["summary"] and "short of the stop" not in r3["summary"], r3["summary"]
    assert E.verdict("tvl", r3, {"tvl": -85.0})["metric"] == "Worst THD+N, every step"
    labels = [row[0] for row in RD.readings_rows("tvl", r3)]
    assert "Worst THD+N, every step" in labels and "Worst THD+N, short of the stop" not in labels
    r3["stopReason"] = "thdn"                                        # after a THD+N stop it is short of that step
    assert E.verdict("tvl", r3, {"tvl": -85.0})["metric"] == "Worst THD+N, short of the stop"
    assert "Worst THD+N, short of the stop" in [row[0] for row in RD.readings_rows("tvl", r3)]


def test_a_warning_leads_with_what_is_wrong_not_a_topic_label():
    """window2-3: the run line shows a suspect run's first check by its first clause, up to the first ': '. A check that
    led with a label ('Noise modulation: the input range changed ...', 'Left out: 16000 Hz: ...', 'Reference: Right
    input, but ...') read 'suspect: noise modulation', 'suspect: left out', 'suspect: reference', as if the label were the
    fault. A warn or bad check's text leads with a clause that says what happened. ('Stopped early: ...' is that clause;
    a channel tag, 'IN L: ', the run line keeps along with the clause after it.)"""
    label = re.compile(r'"level": "(?:warn|bad)",\s*"text": f?"([A-Z][A-Za-z]*(?: [a-z]+)?): ')
    found = []
    for p in sorted((Path(__file__).resolve().parents[1] / "app").glob("*.py")):
        for m in label.finditer(p.read_text(encoding="utf-8")):
            if m.group(1) != "Stopped early":
                found.append(f"{p.name}: {m.group(1)}")
    assert not found, found


def test_a_check_led_by_a_tag_built_at_run_time_keeps_its_fault_on_the_run_line():
    """window-03-b17-1: the static test above can't see a leading tag built at run time ('IN L and IN R: the device's
    delay ...', 'L over R: the phase turns ...'), and the run line's tag rule only knew 'IN L: ' and 'IN R: ', so a late
    device's run read 'suspect: IN L and IN R'. Every such tag is one of the channel tags below, and the run line's rule
    keeps each of them with the clause after it."""
    root = Path(__file__).resolve().parents[1]
    tags = {"' and '.join('IN ' + c for c in cs)": ["IN L", "IN R", "IN L and IN R"],
            "'L over R' if rel_ref else 'IN ' + c": ["L over R", "IN L", "IN R"]}
    lead = re.compile(r'"level": "(?:warn|bad)",\s*"text": f"\{([^}]*)\}: ')
    seen = []
    for p in sorted((root / "app").glob("*.py")):
        for m in lead.finditer(p.read_text(encoding="utf-8")):
            assert m.group(1) in tags, f"{p.name}: a check led by a run-time tag the run line doesn't know: {m.group(1)}"
            seen.append(m.group(1))
    assert set(seen) == set(tags), seen
    rule = re.search(r"tag = /(.*?)/\.exec\(t\)", (root / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")).group(1)
    for said in [s for v in tags.values() for s in v]:
        m = re.match(rule, said + ": the fault")
        assert m and m.group(0) == said + ": ", (rule, said)
