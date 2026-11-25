"""The window's prefixed figures (QA.si: the DAC card's volts, a part's henries and farads) are written as the app's own
words write them (app.words.volts, app.words.si), exact binary ties included: 1.125 V to three figures is 1.12 V in
both, Python's rounding to even, not toPrecision's 1.13 [design errata E20: the window prints as the report does]."""
import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_window_js import app, run  # noqa: E402,F401  (skips off macOS)

from app import words as W  # noqa: E402

TIES = [1.125, 0.001125, -1.125, 10.25, 100.5, 0.0125, 2.675, 6.025, 999.5, 0.9995, 1004.5e-6, 9.995e-9,
        # and figures that are not ties, and the prefix settled after rounding
        2.10847, 0.9996, 9.998e-07, -4.7e-11, 316.2e-3, 28.28, 123456.0]


def test_a_prefixed_figure_in_the_window_rounds_ties_as_the_app_s_words_do(app):
    c, ctl, tmp = app
    ans = run(tmp, c, ctl, "return [" + ",".join(repr(x) for x in TIES) + "].map(function (x) { return [QA.si(x, 'V'), QA.si(x, 'F')]; });")
    assert [a[1] for a in ans] == [W.si(x, "F") for x in TIES]
    # volts as words.volts writes them, which stops at nano (QA.si goes on to pico)
    assert [a[0] for a, x in zip(ans, TIES) if abs(x) >= 1e-9] == [W.volts(x) for x in TIES if abs(x) >= 1e-9]
    assert ans[0][0] == "1.12 V"
