"""Where the DAC check read its levels: the part, the level and the input range of its gain, and the range its maximum output
level (L2) is on, are saved with them and carried into every later run, and two levels read on two ranges are held against
each other through the step between those ranges, or not confirmed where it is not characterised. Expected values are worked
out by hand in each test; simulated analyzer and DAC only."""
import types

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_aes17_more as TM
import tests.test_dac_app_analyse as TP
from app import dacanalyse as DA
from dac import meas
from dac import model as M
from dac import run as RUN
from dac.sim.dac import SimulatedDac

_native_dir = TA._native_dir


# ---- where the gain and L2 were read ----------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def ladder():
    dac = {"filter": "sharp", "noise_v": 2e-6}
    out = {f"ladder:{lv}": TA._part(f"ladder:{lv}", TA._sine(level=float(lv)), SimulatedDac(**dac), rng=12) for lv in (-40, -10, 0)}
    out["t20"] = TA._part("t20", TA._sine(level=-20.0), SimulatedDac(**dac), rng=0)
    return out


STEPS = {"0|6": 0.1, "6|12": 0.4}


def test_the_check_saves_where_its_gain_was_read(ladder):
    """The -20 dBFS tone on the 0 dBV range; without it the ladder's lowest step, -40 dBFS, on the +12 dBV range."""
    known = TA._char(range_steps_db=STEPS)
    rec = meas.run("aes17.max_levels", TA._inp(ladder, analyzer=known)).record
    assert rec["gainSource"] == {"part": "t20", "levelDbfs": -20.0, "inputRange": 0} and rec["gainBasisRange"] in (0, 12)
    bare = {n: p for n, p in ladder.items() if n != "t20"}
    rec = meas.run("aes17.max_levels", TA._inp(bare, analyzer=known)).record
    assert rec["gainSource"] == {"part": "ladder:-40", "levelDbfs": -40.0, "inputRange": 12}, rec
    # the step not characterised: the gain is on the range it was read on, never said to be put on another
    rec = meas.run("aes17.max_levels", TA._inp(ladder)).record
    assert rec["gainSource"]["inputRange"] == 0 and rec["gainBasisRange"] == 0
    assert "gainSource" not in meas.run("aes17.max_levels", TA._inp({})).record


def test_a_later_run_says_the_level_the_gain_was_really_read_at(tmp_path):
    b = TP.Bench(tmp_path, fs=96000)
    try:
        check = TP.make_raw(b, "dac", [RUN.Plan(f"ladder:{lv}", TP._sine(float(lv)), 0.5, "one") for lv in (-40, -10, 0)])
        later = TP.make_raw(b, "thd", [RUN.Plan("t1", TP._sine(-1.0), 0.5, "one")])
    finally:
        b.close()
    DA.clear_cache()
    rec = DA.analyse(check, TP.settings())["dac"]["record"]
    src = rec["gainSource"]
    assert src["part"] == "ladder:-40" and src["levelDbfs"] == -40.0 and src["inputRange"] == check.meta["parts"][0]["range"]
    # what the controller hands on and app.dacsource saves with the later run
    for k in ("l1Dbfs", "l2V", "l2VByChannel", "l2BasisRange", "gainDbVfs", "gainDbVfsByChannel", "gainSource", "gainBasisRange"):
        later.meta[k] = rec[k]
    got = DA.analyse(later, TP.settings())["dac"]["record"]
    assert got["gainSource"] == src and got["gainBasisRange"] == rec["gainBasisRange"]
    for k in ("l2BasisRange", "gainSource", "gainBasisRange"):
        assert got["dacLevels"][k] == rec[k], k
    from dac import pathcheck as PC
    words = PC.gain_scale_words(M.MeasInput(parts={}, settings={}, record=got))
    assert "at −40 dBFS on the" in words and "−20 dBFS" not in words, words


def test_the_controller_carries_where_the_gain_was_read():
    from app.controller import Controller
    rec = {"l1Dbfs": 0.0, "l2V": 2.0, "gainDbVfsByChannel": {"L": 6.0}, "gainSource": {"part": "ladder:-40", "levelDbfs": -40.0, "inputRange": 12},
           "gainBasisRange": 12}
    ctl = types.SimpleNamespace(_dac_last=lambda s: (None, None, {"dac": {"record": rec}}), _dac_bits_in_use=lambda res: None)
    got = Controller._dac_levels(ctl)
    assert got["gainSource"] == rec["gainSource"] and got["gainBasisRange"] == 12


def _level(parts, l2, *, basis, gain_basis=None, gain=None, char=None):
    dl = {"l1Dbfs": 0.0, "l2V": l2, "l2VByChannel": {"L": l2, "R": l2}, "l2BasisRange": {"L": basis, "R": basis, "": basis}}
    if gain is not None:
        dl.update(gainDbVfsByChannel={"L": gain, "R": gain}, gainBasisRange=gain_basis)
    return meas.run("path.level", TA._inp(parts, analyzer=char, record={"earlierL2V": dl["l2VByChannel"], "dacLevels": dl})).checks[0]


def test_a_run_with_its_own_ladder_allows_for_the_range_the_earlier_level_was_read_on(ladder):
    """This ladder was read on +12 dBV, which reads 0.4 dB more than +6 dBV; the earlier check's L2 is on +6 dBV."""
    parts = {n: p for n, p in ladder.items() if n != "t20"}
    v = meas.run("aes17.max_levels", TA._inp(parts)).record["l2VByChannel"]["L"]
    known = TA._char(range_steps_db={"6|12": 0.4})
    pc = _level(parts, v, basis=6, char=known)                   # the same figure: the DAC gives 0.4 dB less
    assert pc.word == "failed" and pc.figures["channels"]["L"]["earlierDb"] == pytest.approx(-0.4, abs=0.01), pc.detail
    pc = _level(parts, v * 10.0 ** (-0.4 / 20.0), basis=6, char=known)
    assert pc.word == "confirmed" and pc.figures["channels"]["L"]["earlierDb"] == pytest.approx(0.0, abs=0.01), pc.detail
    pc = _level(parts, v, basis=6)
    assert pc.word == "cannot tell" and "The step between these ranges is not characterised" in pc.detail, pc.detail
    assert set(pc.reasons.values()) == {"range-step-unknown"}, pc.reasons
    assert _level(parts, v, basis=12).word == "confirmed"        # one range: no step is needed


def test_two_gains_are_held_against_each_other_on_one_range(ladder):
    parts = {n: p for n, p in ladder.items() if n != "t20"}
    rec = meas.run("aes17.max_levels", TA._inp(parts))
    v, g = rec.record["l2VByChannel"]["L"], rec.reading("gainDbVfs", "L").value
    known = TA._char(range_steps_db={"6|12": 0.4})
    pc = _level(parts, v, basis=12, gain=g, gain_basis=6, char=known)
    assert pc.word == "failed" and pc.figures["channels"]["L"]["gainDb"] == pytest.approx(-0.4, abs=0.01), pc.detail
    pc = _level(parts, v, basis=12, gain=g, gain_basis=6)
    assert pc.word == "cannot tell" and pc.figures["channels"]["L"]["gainOk"] is None, pc.detail
    assert _level(parts, v, basis=12, gain=g, gain_basis=12).word == "confirmed"


def test_the_shortfall_at_3_db_over_l1_is_against_l2_on_the_same_range():
    """L2 of 1 V read on +6 dBV is 0.4 dB more on +12 dBV, where the tone was read: the shortfall is 0.4 dB more."""
    p = TM._part("over", TM._sig("sine", freq=997.0, level=-3.0), SimulatedDac())
    p.capture.input_range = 12
    l2 = 2.0 * 10.0 ** (-6.0 / 20.0)

    def read(char, basis):
        r = meas.run("aes17more.overload", TM._inp({"over": p}, analyzer=char, l1_dbfs=-6.0, l2_v=l2,
                                                   record={"l2BasisRange": {"": basis}})).reading("overloadShortfall", "L")
        return r.value, [d for d in r.departures if "compared without a correction" in d]
    known = TA._char(range_steps_db={"6|12": 0.4})
    plain, deps = read(known, 12)
    assert plain == pytest.approx(0.0, abs=0.05) and not deps
    v, deps = read(known, 6)
    assert v - plain == pytest.approx(0.4, abs=1e-6) and not deps
    v, deps = read(None, 6)
    assert v == pytest.approx(plain, abs=1e-9) and len(deps) == 1 and "+6 dBV and +12 dBV" in deps[0], deps
