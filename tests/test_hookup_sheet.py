"""The hookup sheet, a safety check, is what it was in 0.57.0 (tests/fixtures/hookup_sheet.json, made with that version's
code): the markup of the whole sheet, its words, ticks, fields and (i)s, for a device, a wiring that is not drawn, a jig and
a DAC with its Test conditions as they can stand, and with an (i)'s topic opened in it. A change of layout or wording
elsewhere never moves it; a change meant for it is made here as well (HOOKUP_SHEET_OUT=file writes what it is now)."""
import json
import os
import re
from pathlib import Path

from test_window_js import app, run  # noqa: F401

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hookup_sheet.json"
NAMES = "QA.setTerms(" + (Path(__file__).resolve().parents[1] / "app" / "ui" / "terms.json").read_text(encoding="utf-8") + "); "      # (as the window loads them)
OPEN = "{ condOpen: { temperatureC: true, supply: true, warmupMin: true, emphasis: true } }"
STATES = {"run": ("", "{}"), "why": ("", "{ why: true }"), "conditions open": ("", OPEN), "typed in °F": ("QA.S.ui.tempUnit = 'F'; ", OPEN),
          "refused": ("QA.S.ui.fieldErr = { 'dac.temperatureC': { text: 'Between 0 and 60 °C. Not changed.', typed: '99' } }; ", OPEN)}


def sheets(c, ctl, tmp):
    out = {}

    def take(name, meas="thd", states=STATES):
        for st, (ui, extra) in states.items():
            body = NAMES + ui + "var hk = QA.S.server.hookup; QA.S.ui.sheet = Object.assign({ action: 'run', meas: '" + meas + "', checks: hk.checks.map(function () { return false; }), why: false, key: hk.key }, " + extra + "); return QA.pages.sheet();"
            out[f"{name}, {st}"] = run(tmp, c, ctl, body)

    def topic(name, key):
        out[f"{name}, the topic {key}"] = run(tmp, c, ctl, f"QA.S.ui.topic = '{key}'; QA.S.ui.topicIn = 'sheet'; return QA.topicBox('{key}');")
    plain = {k: STATES[k] for k in ("run", "why")}
    c.new_project("Amplifier", dut="device", device="Amp", load=8)
    take("a device", states=plain)
    c.set(path={"mode": "Unbalanced", "pad": 20, "extL": -20.0, "extR": -20.0}, session={"loadWatts": 50, "ceiling": 6})
    take("a pad, a divider and a raised limit", states=plain)
    c.new_project("Loop", dut="none")
    mixed = {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}
    c.set(path=mixed)
    take("a wiring that is not drawn", states=plain)
    c.new_project("Woofer", dut="jig", device="Woofer", path=mixed)
    take("a jig", "imp", plain)
    c.new_project("Converter", dut="none", path=mixed)
    c.set(dac={"source": "Test files", "player": "This computer"})
    take("a DAC", "dac")
    c.set(dac={"temperatureC": 31.0, "warmupMin": 7, "emphasis": "Off (supplementary)", "supply": "USB"})
    take("a DAC, its conditions entered", "dac", {k: STATES[k] for k in ("run", "conditions open")})
    for key in ("check", "dac_conditions", "dac_power", "dac_warmup", "dac_temperature", "dac_emphasis"):
        topic("the sheet", key)
    # (a fold's own name holds the project's folder, another in each run)
    return {k: re.sub(r'data-fold="[^"]*?([^"/]*)"', r'data-fold="…\1"', v) for k, v in out.items()}


def test_the_hookup_sheet_is_what_it_was(app):  # noqa: F811
    c, ctl, tmp = app
    now = sheets(c, ctl, tmp)
    if os.environ.get("HOOKUP_SHEET_OUT"):
        Path(os.environ["HOOKUP_SHEET_OUT"]).write_text(json.dumps(now, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    was = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert now.keys() == was.keys() and len(was) >= 20
    for k in was:
        if now[k] != was[k]:
            i = next((i for i, (a, b) in enumerate(zip(was[k], now[k])) if a != b), min(len(was[k]), len(now[k])))
            raise AssertionError(f"{k}: was …{was[k][max(0, i - 80):i + 160]}… and is …{now[k][max(0, i - 80):i + 160]}…")
