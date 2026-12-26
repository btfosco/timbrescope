"""Points where two sets of corrections met: the level a clause's tone is held to, the DAC page's window beside its analysis,
the smallest slip a DSD record's periods can show. Expected values are worked out by hand in each test; simulated analyzer
and DAC only."""
import dataclasses
import importlib
import math

import numpy as np
import pytest

import tests.test_dac_aes17_more as TM
from dac import meas
from dac import names as NM
from dac import pathcheck as PC
from dac.meas import aes17more as MM
from dac.model import MeasInput
from dac.sim.dac import SimulatedDac
from dac.sim.faults import fault

_native_dir = TM._native_dir
_DOP = importlib.import_module("test_fix_dac-pathcheck_dop")
native, streams = _DOP.native, _DOP.streams


# ---- the level a clause asks for ---------------------------------------------------------------------------------------------

def _as_asked(level, asked, what="the pair"):
    p = dataclasses.make_dataclass("P", ["spec", "sent"])(dataclasses.make_dataclass("S", ["level", "freq"])(level, None), None)
    return MM._as_asked("6.3.5", what, MeasInput(parts={}, settings={}, l1_dbfs=0.0), p, level_db=asked)


@pytest.mark.parametrize("off, departs", [(0.0, False), (0.005, False), (-0.01, False), (0.02, True), (-0.4, True)])
def test_a_clauses_level_is_met_within_a_hundredth_of_a_db(off, departs):
    """AES17 5.1.4: a digital generator sets its level within 0.01 dB."""
    got = _as_asked(-6.0 + off, -6.0)
    assert bool(got) == departs, got
    if off == 0.02:
        assert got == ["AES17 6.3.5: the pair at −5.98 dB re L1, not −6 dB"], got


def test_a_level_not_stated_is_not_shown_to_be_the_clauses():
    assert _as_asked(None, -6.0) == ["AES17 6.3.5: the pair's level is not stated, so it can't be checked against −6 dB re L1"]


def test_steps_and_the_top_of_a_level_series_are_held_alike():
    assert MM._steps_departure("6.4.5", [-40.0, -50.0, -60.0], 10.0) == []
    assert MM._steps_departure("6.4.5", [-40.0, -50.02, -60.0], 10.0) == ["AES17 6.4.5: steps of up to 10.02 dB, not 10 dB at most"]


@pytest.mark.parametrize("amp_db, says", [(-5.0, None), (-5.02, "the tone at −5.02 dBFS, not −5 dBFS"), (None, "the tone's level is not stated")])
def test_signal_modulation_is_judged_by_the_level_the_signal_holds(amp_db, says):
    """No level in the part's description: the line list of what was played gives it."""
    part = TM._part("sigmod", TM._sig("sigmod"), SimulatedDac())
    assert part.spec.level is None
    a = None if amp_db is None else 10.0 ** (amp_db / 20.0)
    lines = [dataclasses.replace(ln, amp=a) for ln in part.sent.lines if ln.role == "tone"] if a else []
    sent = dataclasses.replace(part.sent, lines=lines)
    if a is None:
        # the tones it was split by are still known to the reading, its level is not
        part = dataclasses.replace(part, sent=sent)
        got = MM._played_dbfs(part)
        assert got is None
        return
    res = meas.run("aes17more.signal_mod_noise", TM._inp({"sigmod": dataclasses.replace(part, sent=sent)}))
    deps = [d for d in TM._get(res, "sigModNoise", "L").departures if d.startswith("AES17 6.4.4: the tone")]
    assert deps == ([] if says is None else [f"AES17 6.4.4: {says}"]), deps


# ---- the window beside the analysis --------------------------------------------------------------------------------------------

def _volts(tmp_path, rec, unit="dBFS", paths=()):
    """What the window writes beside a reading at 0 dB of `unit`, by channel, and what the analysis' own cell writes."""
    import json
    from app import dacviews as DV
    from test_window_js import JS
    import subprocess
    res = {"generic": "dac", "channels": {}, "dac": {"record": rec, "paths": list(paths), "headline": ["x"], "results": [
        {"procedure": "p", "readings": [{"key": "x", "label": "X", "value": 0.0, "unit": unit, "channel": c} for c in "LR"]}]}}
    src = (JS / "tiles.js").read_text(encoding="utf-8")
    a = src.index("  const dacGains = (res) => {")
    b = src.index("  // A reading's standing in words [design 11.2]", a)
    js = ("var ok = function (v) { return v !== null && isFinite(v); }; var QA = { si: function (x, u) { return Math.round(x * 1000) / 1000 + ' ' + u; } };"
          "var dacNum = function (v) { return v === null || v === undefined || !isFinite(+v) ? null : +v; };"
          "var dacFirst = function () { for (var i = 0; i < arguments.length; i++) if (arguments[i] !== null && arguments[i] !== undefined) return arguments[i]; };"
          "var dacRoundSig = function (x) { return x; };\n" + src[a:b]
          + "\nvar v = dacVolts(" + json.dumps(res) + "); JSON.stringify([v(0, " + json.dumps(unit) + ", 'L'), v(0, " + json.dumps(unit) + ", 'R')])")
    f = tmp_path / "v.js"
    f.write_text(js, encoding="utf-8")
    p = subprocess.run(["osascript", "-l", "JavaScript", str(f)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    lv = DV._Levels(res)
    return json.loads(p.stdout), [lv.volts(0.0, unit, c) for c in "LR"]


@pytest.mark.parametrize("rec, left, right", (
    ({"gainDbVfsByChannel": {"L": 6.0206}}, "2 V", None),                       # the right has no gain of its own
    ({"gainDbVfsByChannel": {"L": 6.0206, "R": 0.0}}, "2 V", "1 V"),
    ({"gainDbVfs": 6.0206}, "2 V", "2 V"),                                      # one figure for both
    ({"l1Dbfs": 0.0, "l2V": 2.0, "l2VByChannel": {"L": 2.0}}, "2 V", None),
    ({"l1Dbfs": 0.0, "l2V": 2.0}, "2 V", "2 V")))
def test_the_window_gives_a_channel_with_no_level_of_its_own_no_volts(tmp_path, rec, left, right):
    js, py = _volts(tmp_path, rec)
    assert js == [left, right] and [None if v is None else v for v in py] == [left, right], (js, py)


def test_the_window_gives_dsd_volts_by_the_channels_own_figures(tmp_path):
    js, py = _volts(tmp_path, {"sacdVByChannel": {"L": 1.8}}, unit="dB SA-CD")
    assert js == ["1.8 V", None] == py, (js, py)
    dop = {"name": "dop", "word": "cannot tell", "figures": {"fullScaleV": 2.0, "channels": {
        "L": {"offsetDb": 0.0, "fullScaleV": 2.0}, "R": {"offsetDb": 0.0, "fullScaleV": 1.0}}}}
    js, py = _volts(tmp_path, {}, unit="dB SA-CD", paths=[dop])
    assert js == ["2 V", "1 V"] == py, (js, py)


@pytest.fixture(scope="module")
def clean(streams):
    return {"pcm:t0": _DOP.Player(_DOP._dac()).part("pcm:t0", streams["pcm:t0"])}


# ---- the smallest slip a DSD record's periods can show -------------------------------------------------------------------------

@pytest.mark.parametrize("level", (-20.0, 0.0))
def test_a_slip_as_small_as_claimed_is_caught_on_a_dsd_record(streams, level):
    """DoP words played twice, 16 DSD samples each, in the middle of the record: from the size claimed on, each is flagged."""
    sent = streams["dsd:t20" if level else "dsd:t0"]
    clean = _DOP.Player(_DOP._dac()).part("dsd:t20", sent)
    claim = PC._period_bursts(clean, "L")["smallestSlipS"]
    assert claim is not None
    word = 16.0 / sent.rate
    at = int(sent.lead // 16) + int(_DOP.CARRIER * 0.2)
    for n in (math.ceil(claim / word), math.ceil(1.3 * claim / word)):
        p = _DOP.Player(_DOP._dac()).part("dsd:t20", sent, faults=[fault("repeat", at=at, count=n)])
        assert PC._period_bursts(p, "L")["flagged"], (level, n, claim)


def test_the_least_shift_is_looked_for_never_worked_out_in_proportion():
    """What is caught from 100 on is found within a step of it, from wherever the search may start; what never is, is not
    claimed at any size."""
    s = PC._least_shift(lambda s: s >= 100.0, 7.0, 1e4)
    assert 100.0 <= s <= 105.0, s
    assert PC._least_shift(lambda s: s >= 100.0, 130.0, 1e4) == 130.0
    assert PC._least_shift(lambda s: False, 7.0, 1e4) is None


def test_the_claim_is_not_smaller_than_the_slips_own_share_of_the_record_allows(streams):
    """Four periods are read, so three differences: a slip fills a third of the blocks and is held against the rest and
    itself, so what is caught is larger than its share over clean blocks alone; and the stream's noise is no part of it. Played
    twice, 40 DoP words (227 µs) were not flagged and 48 (272 µs) were."""
    clean = _DOP.Player(_DOP._dac()).part("dsd:t20", streams["dsd:t20"])
    pb = PC._period_bursts(clean, "L")
    assert clean.grid.periods == 4 and 227e-6 < pb["smallestSlipS"] < 285e-6, pb
    # 60 dB under full scale no slip was flagged at any size: none is claimed
    low = _DOP.Player(_DOP._dac()).part("dsd:t60", _DOP._dsd(-60.0))
    assert PC._period_bursts(low, "L")["smallestSlipS"] is None


@pytest.mark.parametrize("periods, caught", [(2, False), (3, False), (6, True)])
def test_a_slip_that_fills_half_the_differences_is_neither_caught_nor_claimed(clean, periods, caught):
    """A 1 kHz sine in a little noise, moved by 100 µs from the middle of the record on. Two periods have one difference and
    three have two: the slip fills half their blocks or more, the median with them, and none stands ten times over it. Of six
    periods' five differences it fills a fifth."""
    p = clean["pcm:t0"]
    g = p.grid
    n = periods * g.period
    cycles = round(1000.0 * g.period / g.fs)
    t = np.arange(n) * cycles / g.period                                       # in cycles of the tone
    noise = np.random.default_rng(5).normal(0.0, 1e-5, n)
    half = np.arange(n) >= n // 2 + (g.period // 2 if periods % 2 == 0 else 0)
    slip = 100e-6 * cycles * g.fs / g.period

    def read(x):
        return PC._period_bursts(dataclasses.replace(p, grid=dataclasses.replace(g, periods=periods, left=x)), "L")
    still = read(np.sin(2.0 * np.pi * t) + noise)
    assert not still["flagged"] and (still["smallestSlipS"] is not None) == caught, still
    assert bool(read(np.sin(2.0 * np.pi * (t - slip * half)) + noise)["flagged"]) == caught


# ---- the two methods' reason ----------------------------------------------------------------------------------------------------

def test_a_low_line_on_a_short_record_has_a_reason_of_its_own():
    r = NM.REASONS["low-line-short-record"]
    assert "under 40 Hz" in r["why"] and "too short" in r["why"] and "Acquisition length" in r["do"]
