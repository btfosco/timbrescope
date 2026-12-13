"""A later run keeps the range whose basis the last device check's L2 is on [design 7.2 item 7, 9.1; AES17 6.4.1].

aes17.max_levels keeps L2 with that range ("l2BasisRange"), and the controller hands it on in ctx.dac_levels. A later
run must carry it in its meta and its record, so that a level read on another range is put on L2's basis by the steps
between those two ranges (aes17.l2_on_range). Without it L2 is taken on the lowest range's basis, and an L2 read on the
+12 dBV range is held against a tone read on the 0 dBV range with the step between them left out.

Planted: L2 on the +12 dBV range's basis, the steps 0 to +6 and +6 to +12 dBV characterised. The t60 tone is read on
the 0 dBV range, so its dynamic range moves by the step from +12 to 0 dBV, and its notes name it.
Simulated analyzer and DAC only."""
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from dac.capture import Characterisation
from dac.model import Result

from tests.test_dac_app_acquire import SHARP, _analyzer, _ctx, _settings, _silent_outputs

BASIS = {"L": 12, "R": 12, "": 12}
LEVELS = {"l1Dbfs": 0.0, "l2V": 1.0, "l2VByChannel": {"L": 2.0, "R": 1.0}, "l2BasisRange": dict(BASIS)}
STEPS = {"0|6": 0.4, "6|12": 0.3}        # dB: the +12 dBV range reads 0.7 dB high against the 0 dBV range


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _dr(raw, s, meta):
    DA.clear_cache()
    res = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, meta), s)["dac"]
    dr = Result.from_json(next(x for x in res["results"] if x["procedure"] == "aes17.dynamic_range"))
    return res["record"], {c: dr.reading("dynamicRange", channel=c) for c in "LR"}


def test_a_later_run_puts_l2_on_its_recorded_basis(tmp_path, monkeypatch):
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda m, s, **kw: [p for p in plans(m, s, **kw) if p.name == "t60"])
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_levels = dict(LEVELS)
    raw = DS.acquire(ctx, "thd")
    _silent_outputs(fake)
    assert raw.meta.get("l2BasisRange") == BASIS
    rng = next(int(p["range"]) for p in raw.meta["parts"] if p["name"] == "t60")
    assert rng == 0, rng
    meta = {**raw.meta, "characterisation": Characterisation(range_steps_db=STEPS).to_json()}
    rec, kept = _dr(raw, s, meta)
    assert rec.get("l2BasisRange") == BASIS
    old = {k: v for k, v in meta.items() if k != "l2BasisRange"}
    rec_old, lowest = _dr(raw, s, old)
    assert "l2BasisRange" not in rec_old
    step = -sum(STEPS.values())          # the 0 dBV range reads this much against the +12 dBV range's basis
    for c in "LR":
        assert not kept[c].is_dash and not lowest[c].is_dash
        assert kept[c].value - lowest[c].value == pytest.approx(step, abs=1e-6), (c, kept[c].value, lowest[c].value)
        assert any("put on the basis of this tone's range" in n for n in kept[c].notes), kept[c].notes


def _l2(v, ch):
    from dac import model as M
    return M.Reading(key="l2V", label="Maximum output level (L2)", value=v, unit="V", channel=ch)


def _dashed(ch):
    from dac import model as M
    return M.dash("l2V", "Maximum output level (L2)", "V", "the clock's gate", channel=ch)


def test_a_dashed_channels_l2_takes_its_basis_with_it():
    rec = {"l1Dbfs": 0.0, "l2V": 1.0, "l2VByChannel": {"L": 2.0, "R": 1.0}, "l2BasisRange": dict(BASIS)}
    before = [_l2(2.0, "L"), _l2(1.0, "R"), _l2(1.0, "")]
    res = Result(procedure="aes17.max_levels", readings=[_l2(2.0, "L"), _dashed("R"), _l2(1.0, "")], record=dict(rec))
    DA._levels_dashed(res, before, "by the clock's gate (8.4)")
    assert res.record["l2VByChannel"] == {"L": 2.0}
    assert res.record["l2BasisRange"] == {"L": 12, "": 12}
    res = Result(procedure="aes17.max_levels", readings=[_dashed("L"), _dashed("R"), _dashed("")], record=dict(rec))
    DA._levels_dashed(res, before, "by the clock's gate (8.4)")
    assert res.record["l2V"] is None and "l2BasisRange" not in res.record


def test_a_device_check_keeps_its_own_basis_not_an_earlier_ones(tmp_path):
    import tests.test_dac_app_analyse as TA
    b = TA.Bench(tmp_path, fs=96000)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(0.5))
    finally:
        b.close()
    meta = {**raw.meta, "l1Dbfs": 0.0, "l2V": 1.0, "l2VByChannel": {"L": 1.0, "R": 1.0},
            "l2BasisRange": {"L": 30, "R": 30, "": 30}}
    DA.clear_cache()
    res = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, meta), TA.settings())["dac"]
    own = next(x for x in res["results"] if x["procedure"] == "aes17.max_levels")["record"]["l2BasisRange"]
    assert own["L"] != 30
    assert res["record"]["l2VByChannel"] and res["record"]["l2BasisRange"] == own
