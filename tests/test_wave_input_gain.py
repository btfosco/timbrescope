"""Square & triangle with a Probe / preamp gain entered (Signal path): the flat top's peak at the analyzer's inputs, held
against the 40 V line and used to pick the automatic input range, is in the analyzer's volts, each input with its own
gain, whether the device's gain is known (Output volts) or not (Generator). In 0.40.0 the unknown gain's branch took it
from the recordings, which the driver had already divided by that gain (volts at the device): too small by a preamp's
gain, too large by a divider's; and the known gain's branch picked its range with the gain before the inputs counted
twice."""
import math

import pytest

from app import engine as E
from app import settings as ST
from app import wave as W
from qa403 import QA403
from qa403 import sweep as SW
from qa403.fake import FakeAnalyzer

AT_INPUTS_DB = 30.0          # the simulated analyzer's inputs read the generator 30 dB up: device and whatever sits before them


def bench(ext_l: float, ext_r: float, wave: dict, chan: str = "Both"):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=AT_INPUTS_DB)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"extL": ext_l, "extR": ext_r, "chan": chan},
                                          "wave": dict({"shape": "Square", "freq": 1000.0, "fft": 16384, "avg": 4, "range": "Auto"}, **wave)})
    E.set_bench(qa, s)
    plays = []                                 # (input range, frames) of every recording
    rec = qa.record_waveform

    def spy(n, **kw):
        plays.append((qa.input_range, n))
        return rec(n, **kw)
    qa.record_waveform = spy
    return qa, s, plays


def range_for(flat_peak_at_inputs: float) -> int:
    """The range the run's peak needs at the analyzer's inputs: the flat top with the overshoot budget, as a sine's dBV."""
    return SW.auto_range(20 * math.log10(flat_peak_at_inputs * (1 + W.OVERSHOOT_BUDGET) / math.sqrt(2)))


FULL = 4 * 16384                 # the run's own playing: avg x fft frames (no probe's recording is that long)


def first_full_play_range(plays) -> int:
    return next(r for r, n in plays if n == FULL)


GENERATOR = [  # ext L, ext R, chan, generator Vpp, refused: "line" (the exact figure), "before" (0.40.0's rule, held), None
    (10.0, 10.0, "Both", 1.9, "line"),   # 30 V flat at the inputs (x 1.6 = 48 V): 9.5 V at the device, read as that in 0.40.0
    (20.0, 20.0, "Both", 1.9, "line"),
    (10.0, 0.0, "Left", 1.9, "line"),    # one channel's preamp, that channel playing alone: IN R reads no square
    (20.0, 0.0, "Left", 1.9, "line"),
    (10.0, 10.0, "Both", 1.0, None),     # 15.8 V flat (25.3 V with the budget): within
    (20.0, 20.0, "Both", 1.0, None),
    (10.0, 0.0, "Both", 1.0, None),
    (20.0, 0.0, "Both", 1.0, None),
    (10.0, 0.0, "Left", 1.0, None),
    # a divider: 15.8 V at the inputs, 158 V at the device. 0.40.0 refused it (its figure, the device's volts); the
    # exact figure would let it play, which is the owner's to allow (engine.INPUT_LIMIT_AS_BEFORE): refused as before
    (-20.0, -20.0, "Both", 1.0, "before"),
    (-20.0, 0.0, "Both", 1.0, "before"),
    (-20.0, -20.0, "Both", 1.9, "line"),  # 30 V at the inputs past a divider: refused by the exact figure itself
]


def said_on_inputs(e) -> float:
    w = str(e.value)
    if "Refused as before version 0.41.0" in w:
        return float(w.split("would bring it to about ")[1].split(" V peak on the inputs")[0])
    return float(w.split("puts about ")[1].split(" V peak on the inputs")[0])


@pytest.mark.parametrize("ext_l,ext_r,chan,vpp,refused", GENERATOR)
def test_generator_drive_holds_the_inputs_own_peak_against_the_line_and_picks_its_range(ext_l, ext_r, chan, vpp, refused):
    """The gain not known: the short quiet playing's peak, put back in the analyzer's volts with each input's own gain;
    refused also where 0.40.0's figure (the volts at the device) refused it, saying so."""
    qa, s, plays = bench(ext_l, ext_r, {"drive": "Generator", "vpp": vpp}, chan)
    flat = vpp / 2 * 10 ** (AT_INPUTS_DB / 20)                       # at the analyzer's inputs, the playing channels'
    if refused:
        with pytest.raises(E.MeasureError, match="overshoot") as e:
            W.acquire(E.Ctx(qa, s))
        assert said_on_inputs(e) == pytest.approx(flat, rel=0.03)
        assert ("Refused as before version 0.41.0" in str(e.value)) == (refused == "before"), str(e.value)
        if refused == "before":
            dev = float(str(e.value).split("puts about ")[1].split(" V peak at the device")[0])
            assert dev == pytest.approx(flat * 10 ** (-min(ext_l, ext_r) / 20), rel=0.03)    # the larger at the device
        assert all(n != FULL for _, n in plays)                     # only the quarter-level playing
        return
    raw = W.acquire(E.Ctx(qa, s))
    assert first_full_play_range(plays) == range_for(flat)
    assert not raw.meta["overloaded"]


def test_the_one_switch_lets_the_exact_figure_alone_decide(monkeypatch):
    """engine.INPUT_LIMIT_AS_BEFORE off (the owner's to decide): a divider's case 0.40.0 refused plays, on the range the
    exact figure picks."""
    monkeypatch.setattr(E, "INPUT_LIMIT_AS_BEFORE", False)
    qa, s, plays = bench(-20.0, -20.0, {"drive": "Generator", "vpp": 1.0})
    raw = W.acquire(E.Ctx(qa, s))
    assert first_full_play_range(plays) == range_for(1.0 / 2 * 10 ** (AT_INPUTS_DB / 20)) and not raw.meta["overloaded"]


KNOWN = [  # ext L, ext R, chan, target Vpp at the device, refused at the line
    (10.0, 10.0, "Both", 10.0, False),   # 15.8 V flat at the inputs
    (20.0, 20.0, "Both", 3.0, False),    # 15 V
    (10.0, 0.0, "Both", 10.0, False),    # IN L 15.8 V, IN R 5 V (each its own gain: R's device gain reaches the target)
    (20.0, 0.0, "Left", 3.0, False),
    (10.0, 10.0, "Both", 18.0, True),    # 28.5 V flat: x 1.6 = 45.5 V, past the line
    (20.0, 0.0, "Left", 6.0, True),      # 30 V on IN L
    (10.0, 0.0, "Both", 20.0, True),     # 31.6 V at the target behind the larger gain: 0.40.0 refused it after the probe
    (0.0, 20.0, "Left", 6.0, True),      # one output playing, the other input behind +20 dB: 0.40.0 refused it (30 V)
    (-20.0, -20.0, "Both", 60.0, False),  # a divider: 3 V at the inputs; its range picked 20 dB low in 0.40.0
    (-20.0, 0.0, "Both", 20.0, False),
]


@pytest.mark.parametrize("ext_l,ext_r,chan,target,refused", KNOWN)
def test_output_volts_holds_the_inputs_own_peak_against_the_line_and_picks_its_range(ext_l, ext_r, chan, target, refused):
    """The gain known from the probe: each input's peak is the target's share on that channel times its own gain
    before the inputs, and the range is picked from that, the gain before the inputs counted once. A target past the
    line (the run's own rule, the overshoot budgeted) behind the input with the most gain is refused before anything
    plays, saying the volts on the inputs."""
    qa, s, plays = bench(ext_l, ext_r, {"drive": "Output volts", "outVpp": target}, chan)
    ext = {"L": ext_l, "R": ext_r}
    chans = {"Both": "LR", "Left": "L"}[chan]
    dev = {c: AT_INPUTS_DB - ext[c] for c in chans}                    # each channel's gain at the device
    gen = target / 10 ** (max(dev.values()) / 20)                       # the channel with more gain reaches the target
    flat = max(gen / 2 * 10 ** ((dev[c] + ext[c]) / 20) for c in chans)
    if refused:
        with pytest.raises(E.MeasureError, match="overshoot") as e:
            W.acquire(E.Ctx(qa, s))
        assert said_on_inputs(e) == pytest.approx(target / 2 * 10 ** (max(ext_l, ext_r) / 20), rel=0.01)
        assert "Nothing was played" in str(e.value) and plays == []
        return
    raw = W.acquire(E.Ctx(qa, s))
    assert raw.meta["drive"]["generatorVpp"] == pytest.approx(gen, rel=0.02)
    assert first_full_play_range(plays) == range_for(flat)
    assert not raw.meta["overloaded"]


def test_the_first_refusal_and_the_settings_check_are_the_run_s_rule():
    """Before anything plays, a target is held to the run's own rule (its flat top on the inputs, the overshoot
    budgeted), as the settings' check (level_problem) holds it, with the same figure on the inputs: 0.40.0 held the flat
    top alone there and said the volts at the device as "at the inputs"."""
    for ext, target in ((0.0, 52.0), (20.0, 6.0), (-20.0, 80.0)):
        qa, s, plays = bench(ext, ext, {"drive": "Output volts", "outVpp": target})
        flat = target / 2 * 10 ** (ext / 20)
        why = W.level_problem(s, None)
        if flat * 1.6 > 40:
            with pytest.raises(E.MeasureError) as e:
                W.acquire(E.Ctx(qa, s))
            assert why and str(e.value) == why + " Nothing was played." and plays == []
            assert f"puts about {flat:.1f} V peak on the inputs" in why
        else:
            assert why is None
