"""The block check and the gate of a part timed by its own lines [design 7.3, 8.4; design errata E16].

A part timed by its own lines (dac.run's own fit) has its ratio and drift fitted over the same span its blocks are read
from, which takes part of the blocks' scatter with it. The block check is told so (fitted 2, and the share of the fit
its tone gave, dac.clock.fit.timing_share), and its report's blocks kept and degrees of freedom say what is left; the
gate then takes both.

- A stereo sine through the analysis: the block check reports the fit as made from the record, the tone's share of it
  about a half (the same tone on two channels), and fewer blocks kept than blocks - 1.
- The gate in the analysis takes the blocks kept: with few kept, sigma squared on a clean clock is smaller, so an
  excess within the spread a fit made elsewhere leaves is seen; the same figures without the blocks kept let the
  reading stand.
"""
import math
import types

import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN
from dac.clock import blocks as B


def test_a_part_timed_by_its_own_lines_tells_the_block_check_so(tmp_path):
    b = TA.Bench(tmp_path, fs=48000)
    try:
        raw = TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")])
    finally:
        b.close()
    DA.clear_cache()
    DA.analyse(raw, TA.settings())
    part, rep, _ = next(v for v in DA._CACHE.values() if v[0].name == "t1")
    assert (part.capture.meta.get("analysis") or {}).get("fit") == "own"
    assert rep is not None
    assert rep.fitted == 2, rep.fitted
    assert 0.3 < rep.fit_share < 0.7, rep.fit_share          # the same tone on both channels: about half the fit
    assert rep.kept < rep.blocks - 1 - 0.5, (rep.kept, rep.blocks)
    assert part.blocks["fitted"] == 2


def test_the_gate_takes_the_blocks_kept():
    one = 4.6e-12 / math.sqrt(2.0)
    lo, hi = B.seen_share(6, kept=2.5) * one, B.seen_share(6) * one
    assert hi > 1.2 * lo
    excess = 0.5 * (lo + hi)
    sigma = math.sqrt(excess ** 2 + one ** 2)
    r = M.Reading("thdn", "THD+N", -100.0, "dB", channel="L")
    plain = types.SimpleNamespace(sigma_s=sigma, predicted_s=4.6e-12, blocks=6, dof=float("nan"), kept=float("nan"))
    own = types.SimpleNamespace(sigma_s=sigma, predicted_s=4.6e-12, blocks=6, dof=float("nan"), kept=2.5)
    g, dashed = DA._gated("aes17.thdn", r, plain, 997.0, 1e-15, 10.0)          # any excess seen is steering here
    assert not dashed and g.value == pytest.approx(-100.0)
    g, dashed = DA._gated("aes17.thdn", r, own, 997.0, 1e-15, 10.0)
    assert dashed and g.is_dash
