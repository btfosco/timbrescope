"""The window costs a THD+N result prints are worked out before the leakage tables and the noise spectra, so the first
analysis at a length holds the costs' working arrays and the table at different times, not together (at a million
points the table is 34 MB and the costs' arrays tens more). A tone resampled onto a bin skipped that early call (its
length is the resampled one, not the blocks'), and its costs were first worked out as the result was assembled, the
table and the spectra live. Now they are worked out at the resampled length as soon as it is known. The order does not
depend on the length: 65536 points keep the test quick."""
import collections

import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer


def _qa():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=4)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


@pytest.mark.parametrize("win", ["Hann", "Rectangle"])
def test_a_resampled_tone_s_costs_come_before_its_leakage_table(monkeypatch, win):
    s = ST.validate_patch(ST.defaults(), {"thd": {"fft": 65536, "avg": 1, "freq": 997.0, "round": "Off", "fit": "Resample", "win": win}})
    raw = E.ACQUIRE["thd"](E.Ctx(_qa(), s))
    monkeypatch.setattr(M, "_COSTS", {})                              # cold: nothing kept at any length
    monkeypatch.setattr(M, "_LEAK_TABLES", collections.OrderedDict())
    order = []
    real_costs, real_table = M.window_costs_of, M._leak_table

    def costs(w, name=""):
        order.append(("costs", name, len(w)))
        return real_costs(w, name)

    def table(name, n):
        order.append(("table", name, int(n)))
        return real_table(name, n)

    monkeypatch.setattr(M, "window_costs_of", costs)
    monkeypatch.setattr(M, "_leak_table", table)
    res = E.ANALYSE["thd"](raw, s)
    assert res["fit"]["how"] == "Resampled"
    wc = res["windowCosts"]
    n, name = wc["n"], wc["window"]
    assert n == res["fit"]["frames"] and n != 65536
    first = {}
    for i, o in enumerate(order):
        first.setdefault(o, i)
    assert ("costs", name, n) in first and ("table", name, n) in first, order
    assert first[("costs", name, n)] < min(i for o, i in first.items() if o[0] == "table"), order
    assert sum(1 for o in order if o[0] == "costs") == 1                 # worked out once, and kept for the result
    monkeypatch.setattr(M, "window_costs_of", real_costs)
    assert wc == real_costs(M.window(name, n), name).to_json()
