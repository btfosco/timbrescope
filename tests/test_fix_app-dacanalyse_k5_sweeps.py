"""[design 8.6, 10.4 K5, Decision 16]: the second two-clock method runs beside the resampling one "for every signal with
a tone", and a disagreement beyond the tolerance is itself reported. The tone sweeps (THD+N against frequency, tvf, and
against level, tvl) are signals with a tone: a disagreement planted in one point of each is reported in the result.
"""
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN
from dac.clock import turnback as TB
from dac.model import spec

PLANTED_DB = 3.0                 # well over the 0.5 dB tolerance [design 15.2]


def _plans(meas):
    if meas == "tvf":
        return [RUN.Plan(f"f:{f}:-1", spec("sine", TA.RATE, bits=24, freq=float(f), level=-1.0, channels="LR"),
                         0.5, "one") for f in (997, 3000)], "f:3000:-1"
    return [RUN.Plan(f"lvl:{d}", TA._sine(float(d)), 0.5, "one") for d in (-1, -20)], "lvl:-20"


@pytest.mark.parametrize("meas", ["tvf", "tvl"])
def test_a_disagreement_in_one_sweep_point_is_reported(tmp_path, monkeypatch, meas):
    plans, planted = _plans(meas)
    b = TA.Bench(tmp_path, fs=48000)
    try:
        raw = TA.make_raw(b, meas, plans)
    finally:
        b.close()
    real = TB._compare_tone

    def planted_compare(part, ch, f, x, fs, noise_v):
        out = real(part, ch, f, x, fs, noise_v)
        if part.name == planted and ch == "L":
            row = {"h": 2, "hz": 2 * f, "resamplingDbc": -100.0, "turnbackDbc": -100.0 + PLANTED_DB,
                   "diffDb": PLANTED_DB, "compared": True}
            out = dict(out, worst=row, word="failed", read=True, missing=[], oneSided=[],
                       lines=list(out.get("lines") or []) + [row])
        return out
    monkeypatch.setattr(TB, "_compare_tone", planted_compare)
    DA.clear_cache()
    res = DA.analyse(raw, TA.settings(checks="All"))
    k5 = [r for r in res["dac"]["results"] if r["procedure"] == "turnback.k5_methods"]
    assert len(k5) == 1, [r["procedure"] for r in res["dac"]["results"]]
    r = M.Result.from_json(k5[0])
    check = next(c for c in r.checks if c.name.endswith(planted))
    assert check.word == "failed", check
    diff = r.reading(f"methodsDiff:{planted}", "L")
    assert diff.value == pytest.approx(PLANTED_DB)
    # every other point keeps its own comparison
    others = [p.name for p in plans if p.name != planted]
    assert all(any(c.name.endswith(n) for c in r.checks) for n in others)
    assert planted in r.summary
