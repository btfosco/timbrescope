"""Check 1 reports every repeating stretch, each with its place and its comb [design 5.5, check 1]: a cycle of P that
stands on its own beside a cycle of a divisor of P, elsewhere in the stream, is not passed over as that divisor's
multiple. The planted streams are the program's own."""
import types

import numpy as np

from dac.dsd import checks as C
from dac.dsd.referees import SEVENTH_ORDER

DSD64 = 2822400


def _two_cycles():
    # 1200 bits of 01 repeated, then 800 bits of 0011 repeated
    return np.concatenate([np.tile([0, 1], 600), np.tile([0, 0, 1, 1], 200)]).astype(np.uint8)


def test_all_periods_keeps_a_separate_cycle_at_a_multiple():
    rows = {r["period"]: r for r in C._all_periods(_two_cycles(), 1024)}
    assert set(rows) == {2, 4}, rows
    assert rows[2]["start"] == 0 and rows[2]["length"] >= 1190
    # the 0011 stretch: its own place, after the alternating bits, and its own length
    assert 1190 <= rows[4]["start"] <= 1200 and 780 <= rows[4]["length"] <= 800, rows[4]
    assert rows[4]["recurrences"] == 1


def test_all_periods_still_drops_a_multiple_of_the_same_cycle():
    # one cycle of 2 throughout: its matches at 4, 6, ... are the same cycle and are not listed
    rows = C._all_periods(np.tile([0, 1], 1000).astype(np.uint8), 1024)
    assert [r["period"] for r in rows] == [2]
    rows = C._all_periods(np.tile([0, 0, 1, 1], 500).astype(np.uint8), 1024)
    assert [r["period"] for r in rows] == [4]


def test_check1_names_both_stretches_and_both_combs(monkeypatch):
    bits = _two_cycles()
    n = bits.size
    rng = np.random.default_rng(1)
    q = rng.standard_normal(n)
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: types.SimpleNamespace(bits=bits[:x.size],
                                                                               clips=np.zeros(8, int)))
    monkeypatch.setattr(C._R, "run", lambda x, loop, d, keep_q=True: types.SimpleNamespace(bits=bits[:x.size],
                                                                                          q=q[:x.size]))
    ref = C.referee(SEVENTH_ORDER, DSD64, name="seventh-order referee")
    o = C.check1_no_repetition(ref, dcs=[0.0], samples=n)
    assert o.word == "failed"
    periods = {r["period"]: r for r in o.figures["dcs"][0]["periods"]}
    assert set(periods) == {2, 4}
    assert periods[2]["combHz"] == DSD64 / 2 and periods[4]["combHz"] == DSD64 / 4
    assert "a 2-bit cycle from sample 0" in o.detail
    assert f"a 4-bit cycle from sample {periods[4]['start']}" in o.detail
    assert "705.6 kHz" in o.detail or "705.60 kHz" in o.detail or "706 kHz" in o.detail, o.detail


def _one_period_twice():
    # 01 for 1200 bits, 3000 random bits, 01 again for 600 bits, 2000 random bits, 01 again for 400 bits: three
    # stretches of one period, of different lengths and at uneven spacings
    rng = np.random.default_rng(7)
    noise = lambda k: rng.integers(0, 2, k)
    return np.concatenate([np.tile([0, 1], 600), noise(3000), np.tile([0, 1], 300), noise(2000),
                           np.tile([0, 1], 200)]).astype(np.uint8)


def test_all_periods_reports_each_stretch_of_one_period():
    rows = {r["period"]: r for r in C._all_periods(_one_period_twice(), 1024)}
    assert set(rows) == {2}, rows
    st = rows[2]["stretches"]
    assert len(st) == 3 == rows[2]["recurrences"]
    assert st[0]["start"] == 0 and 1190 <= st[0]["length"] <= 1200
    assert 4190 <= st[1]["start"] <= 4202 and 585 <= st[1]["length"] <= 602, st[1]
    assert 6790 <= st[2]["start"] <= 6802 and 385 <= st[2]["length"] <= 402, st[2]


def test_check1_names_each_stretch_of_one_period(monkeypatch):
    bits = _one_period_twice()
    n = bits.size
    q = np.random.default_rng(1).standard_normal(n)
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: types.SimpleNamespace(bits=bits[:x.size],
                                                                               clips=np.zeros(8, int)))
    monkeypatch.setattr(C._R, "run", lambda x, loop, d, keep_q=True: types.SimpleNamespace(bits=bits[:x.size],
                                                                                          q=q[:x.size]))
    ref = C.referee(SEVENTH_ORDER, DSD64, name="seventh-order referee")
    o = C.check1_no_repetition(ref, dcs=[0.0], samples=n)
    assert o.word == "failed"
    (row,) = o.figures["dcs"][0]["periods"]
    for s in row["stretches"]:
        assert f"from sample {s['start']} for {s['length'] + 2} bits" in o.detail, o.detail
    # the spacings are uneven: the text gives their range, not one spacing
    gaps = np.diff([s["start"] for s in row["stretches"]])
    assert f"recurring every {gaps.min()} to {gaps.max()} bits" in o.detail, o.detail


def test_check1_sums_up_many_stretches_and_keeps_each_in_the_figures(monkeypatch):
    # six stretches of 01, 400 bits each, 1000 random bits apart
    rng = np.random.default_rng(3)
    parts = []
    for _ in range(6):
        parts += [np.tile([0, 1], 200), rng.integers(0, 2, 1000)]
    bits = np.concatenate(parts).astype(np.uint8)
    n = bits.size
    q = np.random.default_rng(1).standard_normal(n)
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: types.SimpleNamespace(bits=bits[:x.size],
                                                                               clips=np.zeros(8, int)))
    monkeypatch.setattr(C._R, "run", lambda x, loop, d, keep_q=True: types.SimpleNamespace(bits=bits[:x.size],
                                                                                          q=q[:x.size]))
    ref = C.referee(SEVENTH_ORDER, DSD64, name="seventh-order referee")
    o = C.check1_no_repetition(ref, dcs=[0.0], samples=n)
    (row,) = o.figures["dcs"][0]["periods"]
    assert len(row["stretches"]) == 6 == row["recurrences"]
    assert [abs(s["start"] - 1400 * k) <= 12 for k, s in enumerate(row["stretches"])] == [True] * 6, row
    last = row["stretches"][-1]
    assert f"a 2-bit cycle from sample 0 to sample {last['start'] + last['length'] + 2}" in o.detail, o.detail
    assert "(6 stretches" in o.detail
