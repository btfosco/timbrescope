"""The run's summary prints an interval headline as its two ends, rounded outward, as the report does [design 11.2;
design errata E20]: a harmonic read at -118 dBc beside the analyzer's own -120 dBc lies between about -131.7 and
-112.9 dBc, so the summary says "between -132 and -112 dBc", not the bare word "interval"."""
from app import dacanalyse as DA
from dac import model as M
from dac import standing as S


def test_the_summary_gives_an_interval_headline_by_its_outward_ends():
    r = S.judged(M.Reading(key="thd2", label="Second harmonic", value=-118.0, unit="dBc", channel="L"), -120.0)
    assert r.standing.word == "interval" and r.interval is not None
    res = M.Result(procedure="aes17.thd", readings=[r])
    out = DA._summary([res], ["thd2"], "")
    assert "−132" in out and "−112 dBc" in out, out
    assert "interval." not in out, out
