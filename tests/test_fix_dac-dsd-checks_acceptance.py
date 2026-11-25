"""Check 8 on a loop its acceptance refuses [design 5.5, check 8]: the refusal is the outcome, with its reason, and
nothing past it is evaluated on a loop whose response may not exist. The planted loop is the program's own."""
from dac.dsd import checks as C
from dac.dsd.reference import ChainLoop

DSD64 = 2822400


def test_check8_reports_a_pole_on_the_unit_circle_without_raising():
    # one integrator fed back through a zero coefficient: its pole sits at z = 1 and its response at DC can't be solved
    o = C.check8_acceptance(C.referee(ChainLoop(c=(0.0,)), DSD64, name="zero feedback"))
    assert o.word == "failed"
    assert "a pole lies on or outside the unit circle (radius 1.000000)" in o.detail
    assert o.figures["accepted"] is False
    assert o.figures["polesMaxRadius"] == 1.0
