"""A headline time in the run's summary reads in the unit the report gives it (0.0214 ns as 21.4 ps), its bound kept
and rounded outward, as app.dacviews.cell prints the same reading. No hardware."""
from app import dacanalyse as DA
from dac import model as M


def _jitter(v, bound=None, ch="L"):
    return M.Reading("jitterRms", "Jitter, RMS", v, "ns", channel=ch, bound=bound)


def _summary(r):
    res = M.Result("lowlevel.x15_jitter", readings=[r])
    return DA._summary([res], DA._headline("nosuch", [res]), "", None, "")


def test_a_bounded_jitter_headline_reads_in_ps():
    out = _summary(_jitter(0.0214, "<"))
    assert "< 21.4 ps (L)" in out and "ns" not in out, out


def test_a_lower_bound_is_rounded_down():
    out = _summary(_jitter(0.02149, ">"))
    assert "> 21.4 ps (L)" in out, out


def test_a_plain_time_reads_in_the_unit_that_reads_best():
    assert "21.4 ps (L)" in _summary(_jitter(0.0214))
    assert "2.50 µs (L)" in _summary(_jitter(2500.0)) or "2.5 µs (L)" in _summary(_jitter(2500.0))


def test_the_spread_beside_a_time_reads_in_ps():
    rs = [_jitter(0.0214), M.Reading("jitterRmsAgain", "Jitter, RMS", 0.0224, "ns", channel="L")]
    rep = DA._repeat_beside([M.Result("lowlevel.x15_jitter", readings=rs)], ["jitterRms"])
    assert rep["jitterRms"]["L"]["words"].startswith("1 ps between 2 readings") or \
        rep["jitterRms"]["L"]["words"].startswith("1.00 ps between 2 readings"), rep
