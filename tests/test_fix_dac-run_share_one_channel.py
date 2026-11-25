"""A part timed by its own lines on one channel only: the block check is told that channel gave all of the fit
[design 7.3; design errata E16].

A stereo sine whose right channel comes back silent (an unconnected input, a dead channel) is fitted from the left
alone (dac.clock.fit.FitReport.timed_lines). The run keeps those lines in the record's analysis ("timedLines") and the
analysis hands them to dac.clock.fit.timing_share, so the left tone's share is 1 and the blocks kept and degrees of
freedom are a one-channel fit's. Counted from the lines as sent, both channels alike, the share read a half."""
import numpy as np
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import run as RUN
from dac.clock import blocks as B


def test_a_silent_right_channel_leaves_the_left_tone_all_of_the_fit(tmp_path):
    b = TA.Bench(tmp_path, fs=48000)
    try:
        raw = TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")])
    finally:
        b.close()
    raw.arrays["t1:R"] = np.zeros_like(raw.arrays["t1:R"])
    raw.arrays["R"] = np.zeros_like(raw.arrays["R"])
    DA.clear_cache()
    DA.analyse(raw, TA.settings())
    part, rep, _ = next(v for v in DA._CACHE.values() if v[0].name == "t1")
    info = part.capture.meta.get("analysis") or {}
    assert info.get("fit") == "own"
    assert [(f, ch) for f, ch, _ in info.get("timedLines") or []] == [(pytest.approx(997.0), "L")]
    assert rep is not None and rep.fitted == 2
    assert rep.fit_share == pytest.approx(1.0)
    # the blocks kept and the degrees of freedom are those of a one-channel fit
    x = np.asarray(part.capture.left, float)
    span = part.capture.meta.get("signalSpan")
    fit = part.grid.fit
    if span is not None:
        x = x[int(span[0]):int(span[1])]
        fit = DA._shift(fit, int(span[0]))
    mono = B.block_check(x, int(part.capture.fs), 997.0, fit, fitted=2, fit_share=1.0)
    assert rep.kept == pytest.approx(mono.kept, rel=1e-9) and rep.dof == pytest.approx(mono.dof, rel=1e-9)
