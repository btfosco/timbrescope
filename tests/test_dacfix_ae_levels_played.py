"""A clause that sets its tone's level is met only by a tone played at that level [AES17 6.3.3, 6.3.4, 6.4.1, 6.4.4],
within what AES17 allows a digital generator, ±0.01 dB [AES17 5.1.4]; a tone whose level is not stated does not show
that it met it."""
import dataclasses

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_aes17_more as TM
from dac import meas
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac

_native_dir = TA._native_dir


def _with_level(part, level):
    """The part as if it had been asked and sent at another level (None: at one not stated)."""
    k = 1.0 if level is None else 10.0 ** ((level - part.spec.level) / 20.0)
    sent = dataclasses.replace(part.sent, lines=tuple(dataclasses.replace(ln, amp=ln.amp * k) for ln in part.sent.lines))
    return dataclasses.replace(part, spec=dataclasses.replace(part.spec, level=level), sent=sent)


@pytest.fixture(scope="module")
def t60():
    return TA._part("t60", TA._sine(level=-60.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)


def _dr(part, l1=0.0):
    res = meas.run("aes17.dynamic_range", TA._inp({"t60": part}, l1=l1, l2=2.0, analyzer=TA._clean_char(part),
                                                  record={"l2BasisRange": {"": 18}}))
    TA._readable(res)
    return res.reading("dynamicRange", "L")


def test_the_dynamic_range_tone_at_its_level_earns_the_clause(t60):
    assert _dr(t60).named == "AES17 6.4.1"
    assert _dr(_with_level(t60, -60.3), l1=-0.3).named == "AES17 6.4.1"          # -60 dB re the L1 found


@pytest.mark.parametrize("level", [-60.005, -59.995])
def test_a_dynamic_range_tone_within_a_hundredth_of_a_db_earns_the_clause(t60, level):
    assert _dr(_with_level(t60, level)).named == "AES17 6.4.1"


@pytest.mark.parametrize("level, says", [(-60.4, "−60.4"), (-59.7, "−59.7"), (-60.02, "−60.02"), (-59.98, "−59.98"), (None, "not stated")])
def test_a_dynamic_range_tone_off_its_level_or_with_none_departs(t60, level, says):
    r = _dr(_with_level(t60, level))
    assert r.named == "by the method of AES17 6.4.1"
    assert any(d.startswith("AES17 6.4.1") and says in d for d in r.departures), r.departures


@pytest.mark.parametrize("level, says", [(-5.4, "−5.4 dBFS"), (-5.02, "−5.02 dBFS"), (-5.005, None), (None, None)])
def test_a_signal_modulation_tone_off_minus_5_dbfs_departs(level, says):
    """Its signal has -5 dBFS as its own level, so one with none stated was played there and does not depart."""
    res = meas.run("aes17more.signal_mod_noise",
                   TM._inp({"sigmod": TM._part("sigmod", TM._sig("sigmod", level=level), SimulatedDac())}))
    deps = [d for d in TM._get(res, "sigModNoise", "L").departures if d.startswith("AES17 6.4.4: the tone at")]
    assert (deps == []) if says is None else any(says in d for d in deps), deps


@pytest.fixture(scope="module")
def sweep():
    dac = SimulatedDac(filter="sharp", noise_v=2e-6)
    return {f"lvl:{lv}": TA._part(f"lvl:{lv}", TA._sine(level=float(lv)), dac, fs=192000, rng=6)
            for lv in range(0, -90, -10)}


def _shortfalls(res, key, clause):
    return [d for d in res.reading(key, "L").departures if d.startswith(f"AES17 {clause}: ")]


def test_a_full_level_sweep_has_no_shortfall(sweep):
    res = meas.run("aes17.thdn_vs_level", TA._inp(sweep, l2=2.0))
    assert _shortfalls(res, "thdnLevel:-20", "6.3.3") == [] == _shortfalls(res, "thdnOutput:-20", "6.3.4")


def test_a_step_within_a_hundredth_of_a_db_of_its_level_is_that_step(sweep):
    res = meas.run("aes17.thdn_vs_level", TA._inp({**sweep, "lvl:-40": _with_level(sweep["lvl:-40"], -40.005)}, l2=2.0))
    assert _shortfalls(res, "thdnLevel:-40", "6.3.3") == [] and -40.0 in res.record[A.LEVEL_SWEEP_RECORD]["L"]


@pytest.mark.parametrize("level, says", [(-45.0, "−45 dB"), (-40.4, "−40.4 dB"), (-40.02, "−40.02 dB"), (None, "not stated")])
def test_a_step_played_at_another_level_fills_no_step_of_the_sweep(sweep, level, says):
    parts = {**sweep, "lvl:-40": _with_level(sweep["lvl:-40"], level)}
    res = meas.run("aes17.thdn_vs_level", TA._inp(parts, l2=2.0))
    TA._readable(res)
    for key, clause in (("thdnLevel", "6.3.3"), ("thdnOutput", "6.3.4")):
        own = _shortfalls(res, f"{key}:-40", clause)
        assert any(says in d and "−40 dB" in d for d in own), own
        # the others: the sweep steps by 20 dB there
        assert any("steps by up to 20 dB" in d for d in _shortfalls(res, f"{key}:-20", clause)), key
    assert -40.0 not in res.record[A.LEVEL_SWEEP_RECORD]["L"]
