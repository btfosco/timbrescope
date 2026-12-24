"""path.level's own words on this run's levels say they are read before the clock's gate [design 6.2, 8.4; handover
decision 8].

The path checks' figures are exempt from the clock's gate: app.dacanalyse hands path.level this run's levels as a break
in the stream left them, before the gate (LEVELS_NOW), and "why" is what a break took away. The docstrings of
dac.pathcheck._levels_now and dac.pathcheck._level said the levels came "as the clock's gate and a break in the stream
left" them, and named the gate as a reason a level is missing; read so, the gate's dash would be intended input to
path.level. The control: the levels handed on are still the pre-gate ones, and a level a break took away still says
why."""
from __future__ import annotations

from dac import pathcheck as PC
from dac.model import MeasInput


def test_the_docstrings_do_not_say_the_gate_sets_this_runs_levels():
    for fn in (PC._levels_now, PC._level):
        doc = " ".join((fn.__doc__ or "").split())
        assert "the clock's gate and a break" not in doc, fn.__name__
        assert "(the clock's gate, a break" not in doc, fn.__name__
        assert "the gate or a break" not in doc, fn.__name__
        assert "before the clock's gate" in doc, fn.__name__


def test_the_levels_handed_on_are_read_as_given_with_the_breaks_reason():
    kept = {"l2": {"L": 2.0}, "l1": -1.0, "gain": {"L": 6.0}, "why": "a break in the stream"}
    lv = PC._levels_now(MeasInput(parts={}, settings={}, record={PC.LEVELS_NOW: kept}))
    # (with the input ranges they are on, none handed on here)
    assert lv == {"l2": {"L": 2.0}, "l1": -1.0, "gain": {"L": 6.0}, "why": "a break in the stream", "basis": None, "gainBasis": None}
