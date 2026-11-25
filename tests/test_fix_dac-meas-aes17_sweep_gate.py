"""The sweeps of [AES17 6.3.2, 6.3.3 and 6.3.4] are judged again on what the clock's gate leaves as figures
[design 8.4; design 0, rule 3].

The gate is made here to dash one channel's readings (the -80 dB step of the level sweep; the whole -20 dB sweep
against frequency); the run's readings of that channel then depart by the clause, and the other channel's do not."""
import dataclasses

import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN

LEVELS = tuple(-10 * k for k in range(9))


def _raw(tmp_path, meas, plans):
    b = TA.Bench(tmp_path, fs=48000)
    try:
        return TA.make_raw(b, meas, plans, l1=0.0, l2=2.0)
    finally:
        b.close()


def _gate_dashing(monkeypatch, which):
    real = DA._gated

    def gated(procedure, r, *a, **k):
        if which(r) and not r.is_dash:
            return dataclasses.replace(r, value=None, bound=None, interval=None, standing=None,
                                       reason="dashed by the test's gate"), True
        return real(procedure, r, *a, **k)
    monkeypatch.setattr(DA, "_gated", gated)


def _result(res, proc):
    return next(M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == proc)


def test_a_level_sweep_end_the_gate_dashed_departs_on_that_channel(tmp_path, monkeypatch):
    raw = _raw(tmp_path, "tvl", [RUN.Plan(f"lvl:{d}", TA._sine(float(d)), 1.0, "one") for d in LEVELS])
    monkeypatch.setitem(DA.PROCEDURES, "tvl", ["aes17.thdn_vs_level"])
    _gate_dashing(monkeypatch, lambda r: r.key == "thdnLevel:-80" and r.channel == "L")
    DA.clear_cache()
    res = _result(DA.analyse(raw, TA.settings()), "aes17.thdn_vs_level")
    assert res.reading("thdnLevel:-80", "L").is_dash
    seen = 0
    for r in res.readings:
        root = r.key.partition(":")[0]
        if root not in ("thdnLevel", "thdnOutput") or r.is_dash:
            continue
        clause = "6.3.3" if root == "thdnLevel" else "6.3.4"
        hit = f"AES17 {clause}: the sweep ends at −70 dB re L1, not −80 dB" in r.departures
        assert hit == (r.channel == "L"), (r.key, r.channel, r.departures)
        if hit:
            assert not r.named.startswith("AES17"), r
            seen += 1
    assert seen == 2 * len(LEVELS) - 1          # every reading of the left channel but the step dashed


def test_a_minus_20_db_sweep_the_gate_dashed_departs_on_that_channel(tmp_path, monkeypatch):
    plans = [RUN.Plan(f"f:{f:g}:{d}", TA._sine(float(d), freq=f), 1.0, "one")
             for d in (-1, -20) for f in (997.0, 4000.0)]
    raw = _raw(tmp_path, "tvf", plans)
    monkeypatch.setitem(DA.PROCEDURES, "tvf", ["aes17.thdn_vs_freq"])
    _gate_dashing(monkeypatch, lambda r: r.key.endswith(":-20") and r.channel == "R")
    DA.clear_cache()
    res = _result(DA.analyse(raw, TA.settings()), "aes17.thdn_vs_freq")
    want = "AES17 6.3.2: no reading of the sweep at −20 dB re L1 on this channel"
    figures = [r for r in res.readings if not r.is_dash]
    assert {r.channel for r in figures} == {"L", "R"}
    for r in figures:
        assert any(d.startswith(want) for d in r.departures) == (r.channel == "R"), (r.key, r.channel, r.departures)


@pytest.fixture(autouse=True)
def _clear():
    yield
    DA.clear_cache()
