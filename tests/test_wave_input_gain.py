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
    (-20.0, -20.0, "Both", 1.0, False),  # a divider: 15.8 V at the inputs, 158 V at the device (refused as that in 0.40.0)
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
    (-20.0, -20.0, "Both", 60.0, False),  # a divider: 3 V at the inputs; its range picked 20 dB low in 0.40.0
    (-20.0, 0.0, "Both", 20.0, False),
]


@pytest.mark.parametrize("ext_l,ext_r,chan,target,refused", KNOWN)
def test_output_volts_holds_the_inputs_own_peak_against_the_line_and_picks_its_range(ext_l, ext_r, chan, target, refused):
    """The gain known from the probe: each input's peak is the target's share on that channel times its own gain
    before the inputs, and the range is picked from that, the gain before the inputs counted once."""
    qa, s, plays = bench(ext_l, ext_r, {"drive": "Output volts", "outVpp": target}, chan)
    ext = {"L": ext_l, "R": ext_r}
    chans = {"Both": "LR", "Left": "L"}[chan]
    dev = {c: AT_INPUTS_DB - ext[c] for c in chans}                    # each channel's gain at the device
    gen = target / 10 ** (max(dev.values()) / 20)                       # the channel with more gain reaches the target
    flat = max(gen / 2 * 10 ** ((dev[c] + ext[c]) / 20) for c in chans)
    if refused:
        with pytest.raises(E.MeasureError, match="overshoot") as e:
            W.acquire(E.Ctx(qa, s))
        said = float(str(e.value).split("puts about ")[1].split(" V peak on the inputs")[0])
        assert said == pytest.approx(flat, rel=0.03)
        return
    raw = W.acquire(E.Ctx(qa, s))
    assert raw.meta["drive"]["generatorVpp"] == pytest.approx(gen, rel=0.02)
    assert first_full_play_range(plays) == range_for(flat)
    assert not raw.meta["overloaded"]
