"""One graph holds one quantity against one other. Up the ladder of [AES17 6.2.1], THD+N (the residual against the
total) and the output's shortfall from the gain are both in dB and are not the same thing, so each has a graph of its
own; the marks on THD+N at full scale lie on the graph of the curve they mark."""
import tests.test_dac_aes17 as TA
import tests.test_dac_beyond_spectra as TS
from app import dacanalyse as DA
from dac import meas
from dac.sim.dac import SimulatedDac

_native_dir = TA._native_dir


def _view_of(res):
    views = DA._views([res], [])
    return {s["key"]: v for v, meta in views.items() for s in meta["series"]}, views


def test_the_ladders_thdn_and_shortfall_are_graphs_of_their_own():
    dac = SimulatedDac(filter="sharp", noise_v=2e-6)
    parts = {n: TA._part(n, TA._sine(level=lv), dac) for n, lv in (("t20", -20.0), ("ladder:-3", -3.0),
                                                                   ("ladder:0", 0.0))}
    res = meas.run("aes17.max_levels", TA._inp(parts))
    at, views = _view_of(res)
    for ch in "LR":
        assert at[f"ladderThdn:{ch}"] != at[f"ladderShortfall:{ch}"], at
    assert views[at["ladderShortfall:L"]]["y"]["unit"] == "dB short of the gain"
    assert at["ladderThdn:L"] == "levels" and views["levels"]["y"]["unit"] == "dB"


def test_the_marks_of_an_image_lie_on_the_curve_they_mark():
    parts = {}
    for hz in (1000.0, 19000.0):
        for fam, lv in (("sweep0", 0.0), ("sweep20", -20.0)):
            sig = TS._sig("sine", freq=hz, level=lv)
            parts[f"{fam}:{int(hz)}"] = TS._part(f"{fam}:{int(hz)}", sig, SimulatedDac(filter="slow"))
    res = meas.run("spectra.x25_compression", TS._inp(parts))
    at, _ = _view_of(res)
    assert at["thdnWide0:L:images"] == at["thdnWide0:L"] != at["compression:L"], at
    for s in res.series:
        assert s.view == "compression", (s.key, s.view)
