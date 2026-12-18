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


def bench(ext_l: float, ext_r: float, wave: dict, chan: str = "Both", wiring=None):
    fake = FakeAnalyzer(wiring=wiring or {"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=AT_INPUTS_DB)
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
    return SW.auto_range(20 * math.log10(flat_peak_at_inputs * W.peak_factor("Square") / math.sqrt(2)))


FULL = 4 * 16384                 # the run's own playing: avg x fft frames (no probe's recording is that long)


def first_full_play_range(plays) -> int:
    return next(r for r, n in plays if n == FULL)


GENERATOR = [  # ext L, ext R, chan, generator Vpp, refused at the line
    (10.0, 10.0, "Both", 1.9, True),     # 30 V flat at the inputs (x 1.6 = 48 V): 9.5 V at the device, read as that in 0.40.0
    (20.0, 20.0, "Both", 1.9, True),
    (10.0, 0.0, "Left", 1.9, True),      # one channel's preamp, that channel playing alone: IN R reads no square
    (20.0, 0.0, "Left", 1.9, True),
    (10.0, 10.0, "Both", 1.0, False),    # 15.8 V flat (25.3 V with the budget): within
    (20.0, 20.0, "Both", 1.0, False),
    (10.0, 0.0, "Both", 1.0, False),
    (20.0, 0.0, "Both", 1.0, False),
    (10.0, 0.0, "Left", 1.0, False),
    (-20.0, -20.0, "Both", 1.0, False),  # a divider: 15.8 V at the inputs, 158 V at the device: refused in 0.40.0, allowed
    (-20.0, 0.0, "Both", 1.0, False),
    (-20.0, -20.0, "Both", 1.9, True),   # 30 V at the inputs past a divider: refused all the same
]


@pytest.mark.parametrize("ext_l,ext_r,chan,vpp,refused", GENERATOR)
def test_generator_drive_holds_the_inputs_own_peak_against_the_line_and_picks_its_range(ext_l, ext_r, chan, vpp, refused):
    """The gain not known: the short quiet playing's peak, put back in the analyzer's volts with each input's own gain."""
    qa, s, plays = bench(ext_l, ext_r, {"drive": "Generator", "vpp": vpp}, chan)
    flat = vpp / 2 * 10 ** (AT_INPUTS_DB / 20)                       # at the analyzer's inputs, the playing channels'
    if refused:
        with pytest.raises(E.MeasureError, match="overshoot") as e:
            W.acquire(E.Ctx(qa, s))
        said = float(str(e.value).split("puts about ")[1].split(" V peak on the inputs")[0])
        assert said == pytest.approx(flat, rel=0.03)
        assert all(n != FULL for _, n in plays)                     # only the quarter-level playing
        return
    raw = W.acquire(E.Ctx(qa, s))
    assert first_full_play_range(plays) == range_for(flat)
    assert not raw.meta["overloaded"]


KNOWN = [  # ext L, ext R, chan, target Vpp at the device, refused at the line
    (10.0, 10.0, "Both", 10.0, False),   # 15.8 V flat at the inputs
    (20.0, 20.0, "Both", 3.0, False),    # 15 V
    (10.0, 0.0, "Both", 10.0, False),    # IN L 15.8 V, IN R 5 V (each its own gain: R's device gain reaches the target)
    (20.0, 0.0, "Left", 3.0, False),
    (10.0, 10.0, "Both", 18.0, True),    # 28.5 V flat: x 1.6 = 45.5 V, past the line
    (20.0, 0.0, "Left", 6.0, True),      # 30 V on IN L
    (10.0, 0.0, "Both", 20.0, True),     # 31.6 V at the target behind the larger gain: 0.40.0 refused it after the probe
    (0.0, 20.0, "Left", 6.0, True),      # one output playing, the other input behind +20 dB: refused before the probe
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
        assert float(str(e.value).split("puts about ")[1].split(" V peak on the inputs")[0]) == pytest.approx(target / 2 * 10 ** (max(ext_l, ext_r) / 20), rel=0.01)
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


def test_an_input_that_doesn_t_play_is_held_to_the_line_by_what_comes_back_to_it():
    """One output playing, the other input fed all the same (here IN R takes the left output across both its legs,
    twice what IN L takes from one leg) and +6 dB entered before it: the target is the playing channel's (15 V flat on
    IN L), but IN R takes 30 V flat on the analyzer's input. 0.40.0 and this build's first version held the playing
    channel's figure alone and played it; the check takes both inputs' returns from the probe, each with its own gain."""
    wiring = {"IN L": "OUT L", "IN R": "OUT L±"}
    qa, s, plays = bench(0.0, 6.0, {"drive": "Output volts", "outVpp": 30.0}, "Left", wiring)
    with pytest.raises(E.MeasureError, match="overshoot") as e:
        W.acquire(E.Ctx(qa, s))
    said = float(str(e.value).split("puts about ")[1].split(" V peak on the inputs")[0])
    assert said == pytest.approx(30.0, rel=0.03)
    assert all(n != FULL for _, n in plays)                         # the probe only
    qa, s, plays = bench(0.0, 6.0, {"drive": "Output volts", "outVpp": 20.0}, "Left", wiring)   # 20 V on IN R: within
    raw = W.acquire(E.Ctx(qa, s))
    assert first_full_play_range(plays) == range_for(20.0) and not raw.meta["overloaded"]


def test_a_square_s_allowance_is_30_percent_of_its_step_and_a_triangle_has_none():
    """A square's overshoot is budgeted at 30 % of its step, twice its flat top: the flat top is held to 25 V peak at the
    inputs, as before. A triangle has no step and no allowance: its own peak is held to 40 V (it was held to 25 V, with a
    square's words), and its automatic range follows that peak. Both drives, at the boundary."""
    assert W.OVERSHOOT_BUDGET == 0.30 and W.peak_factor("Square") == pytest.approx(1.6) and W.peak_factor("Triangle") == 1.0
    g = 10 ** (AT_INPUTS_DB / 20)
    for shape, at, ok in (("Square", 24.9, True), ("Square", 25.3, False), ("Triangle", 39.5, True), ("Triangle", 40.6, False),
                          ("Triangle", 30.0, True)):
        # the level set at the generator, the gain not known: the quarter-level playing reads it
        qa, s, plays = bench(0.0, 0.0, {"drive": "Generator", "vpp": round(2 * at / g, 4), "shape": shape, "freq": 500.0})
        if ok:
            raw = W.acquire(E.Ctx(qa, s))
            assert first_full_play_range(plays) == SW.auto_range(20 * math.log10(at * W.peak_factor(shape) / math.sqrt(2))), (shape, at)
            assert not raw.meta["overloaded"], (shape, at)
        else:
            with pytest.raises(E.MeasureError) as e:
                W.acquire(E.Ctx(qa, s))
            w = str(e.value)
            assert ("square's overshoot (budgeted at 30 % of the step)" in w) == (shape == "Square") and "60 %" not in w, w
            assert shape == "Square" or "past the 40 V they may take. Keep its peak under 40 V peak" in w, w
        # the level set at the output: the first refusal and the settings' check, the same rule
        e = 3.0                                                     # (+3 dB before the inputs: the target within 80 Vpp)
        qa, s, plays = bench(e, e, {"drive": "Output volts", "outVpp": round(2 * at / 10 ** (e / 20), 4), "shape": shape, "freq": 500.0})
        why = W.level_problem(s, None)
        assert (why is None) == ok, (shape, at, why)
        if not ok:
            with pytest.raises(E.MeasureError) as e:
                W.acquire(E.Ctx(qa, s))
            assert str(e.value) == why + " Nothing was played." and plays == []
            assert ("overshoot" in why) == (shape == "Square"), why


@pytest.mark.parametrize("back,refused", [(None, True), (float("-inf"), False)])
def test_a_return_that_couldn_t_be_read_is_not_taken_for_nothing(monkeypatch, back, refused):
    """The other input's return from the probe not known (a reading the analysis can't take): the level at that input
    isn't established, so nothing louder than the probe plays. One that read exactly nothing (-inf) is 0 V there."""
    real = E.probe_gain

    def probe(ctx, *a, returns=None, **kw):
        out = real(ctx, *a, returns=returns, **kw)
        if returns is not None:
            returns["R"] = back
        return out
    monkeypatch.setattr(E, "probe_gain", probe)
    qa, s, plays = bench(0.0, 0.0, {"drive": "Output volts", "outVpp": 10.0}, "Left")
    if refused:
        with pytest.raises(E.MeasureError, match="couldn't establish the level at IN R") as e:
            W.acquire(E.Ctx(qa, s))
        assert "Nothing louder than the probe was played" in str(e.value) and all(n != FULL for _, n in plays)
    else:
        raw = W.acquire(E.Ctx(qa, s))
        assert first_full_play_range(plays) == range_for(5.0) and not raw.meta["overloaded"]


def test_the_page_s_own_check_is_what_a_run_is_refused_by_when_asked():
    """drive_problem (a run asked for, a sequence's preflight) holds Square & triangle response to its own check,
    level_problem: a level the run would refuse is refused when asked, not only once it starts."""
    for shape, vpp, ext in (("Square", 52.0, 0.0), ("Triangle", 79.0, 0.0), ("Triangle", 79.0, 3.0), ("Square", 30.0, 6.0)):
        s = ST.validate_patch(ST.defaults(), {"path": {"extL": ext, "extR": ext},
                                              "wave": {"shape": shape, "drive": "Output volts", "outVpp": vpp}})
        assert E.drive_problem("wave", s) == W.level_problem(s, None), (shape, vpp, ext)
        assert (E.drive_problem("wave", s) is not None) == (vpp / 2 * 10 ** (ext / 20) * W.peak_factor(shape) > 40), (shape, vpp, ext)


@pytest.mark.parametrize("peak,now,before", [(1.4, 6, 12), (5.0, 18, 24), (20.0, 30, 36)])
def test_an_ordinary_triangle_s_automatic_range_follows_its_own_peak(peak, now, before):
    """A change to ordinary triangle runs, no gain entered (0.41.0): the automatic range is picked from the triangle's
    own peak, as the line holds it, no longer with a square's overshoot allowance on top (x 1.6): 1.4 V peak on the
    inputs +6 dBV (0.40.0: +12), 5 V +18 (+24), 20 V +30 (+36). A square's is as it was."""
    g = 10 ** (AT_INPUTS_DB / 20)
    qa, s, plays = bench(0.0, 0.0, {"drive": "Generator", "vpp": round(2 * peak / g, 5), "shape": "Triangle", "freq": 500.0})
    raw = W.acquire(E.Ctx(qa, s))
    assert first_full_play_range(plays) == now and raw.meta["input_range"] == now
    assert SW.auto_range(20 * math.log10(peak * 1.6 / math.sqrt(2))) == before
    qa, s, plays = bench(0.0, 0.0, {"drive": "Generator", "vpp": round(2 * peak / g, 5), "shape": "Square", "freq": 500.0})
    W.acquire(E.Ctx(qa, s))
    assert first_full_play_range(plays) == before
