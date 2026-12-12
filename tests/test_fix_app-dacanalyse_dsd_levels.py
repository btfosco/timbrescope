"""DSD levels read on a clock the gate rejects [design 8.4, 9.2; design 10.3 S1, S2]: the output at 0 dB SA-CD, the
DSD-to-PCM offset and the highest usable level, once shown as dashes, are no figures in the run's record either, nor
in what a later run or the window reads from it.

The run: a simulated DSD-capable DAC (DoP, DSD at -6 dB) whose clock wanders by some 40 ppm at 5 Hz, several hundred
ns of scatter against the fit over a 0.5 s reading, well past the gate's 100 ns: a clock being steered. Played at
1 kHz at 0 dB SA-CD, at -20 and at the format's +3.10 dB SA-CD [SA-CD Part 2 D.3.1] with the high-level profile, so
that on a steady clock S2's highest usable level is exactly +3.10 dB SA-CD."""
import types

import numpy as np
import pytest

from conftest import need_native

import dac.native as N
import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import dacviews as V
from app import engine as E
from dac import model as M
from dac import run as RUN
from dac.model import spec
from dac.sim.dac import SimulatedDac
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
WANDER_PPM, WANDER_HZ = 40.0, 5.0
PLANS = (("dsd:t0", 0.0, "quiet"), ("dsd:lvl:-20", -20.0, "quiet"), ("dsd:lvl:3.1", 3.1, "high-level"))
LEVEL_KEYS = ("sacdV", "sacdVByChannel", "dsdOffsetDb", "dsdOffsetDbByChannel", "l1DbSacd")


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    yield
    N.reset()
    mp.undo()


def _raw(root, wander_ppm):
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    qa.set_input_range(6)
    dac = SimulatedDac(name="Test DAC", ppm=TA.PPM, noise_v=2e-6, seed=3, wander_ppm=wander_ppm, wander_hz=WANDER_HZ,
                       dsd={"accepts": True, "level_db": -6.0})
    dev = Device(id=TA.DEV, name="Test DAC", transport="usb", channels=2, rates=(176400,), formats=("int24",),
                 volume=False, mute=False, dop=True)
    sink = SimulatedSink([(dev, dac)], root, guard=False, now=lambda: float(fake.source_time_s))
    sink.on_open = lambda d, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest(TA.DEV, DSD64, 24, carrier="dop"))
    arrays, parts = {}, []
    try:
        runner = RUN.Runner(qa, stream, mains_hz=60.0, first_on_top=False)
        for name, level, profile in PLANS:
            sp = spec("sine", DSD64, bits=1, fmt="dsd", freq=1000.0, level=level, seed=4, profile=profile,
                      dither="tpdf")
            p = runner.part(RUN.Plan(name, sp, seconds=0.5, ranges="one"))
            parts.append({"name": name, "spec": sp.to_json(), "digest": p.capture.digest,
                          "range": int(p.capture.input_range), "overloaded": bool(p.capture.overloaded),
                          "up": False, "again": False, "sinceChangeS": p.capture.meta.get("sinceChangeS"),
                          "meta": TA._meta_of(p.capture)})
            arrays[f"{name}:L"] = p.capture.left.astype(np.float32)
            arrays[f"{name}:R"] = p.capture.right.astype(np.float32)
    finally:
        stream.close()
    assert fake.voiced_with_source == 0                      # the analyzer's outputs played nothing
    k = len(arrays["dsd:t0:L"]) // 4096
    arrays["L"] = arrays["dsd:t0:L"][:k * 4096].reshape(k, 4096)
    arrays["R"] = arrays["dsd:t0:R"][:k * 4096].reshape(k, 4096)
    meta = {"source": "dac", "route": "Audio device", "device": dev.to_json(), "format": "DSD64 over DoP",
            "parts": parts, "l1Dbfs": None, "l2V": None}
    return E.Raw("tvl", 48000, arrays, meta)


@pytest.fixture(scope="module")
def runs(native, tmp_path_factory):
    """(steady, steered): S1 and S2 alone on each run; PCM full scale as given, so S1 gives the offset."""
    mp = pytest.MonkeyPatch()
    mp.setitem(DA.PROCEDURES, "tvl/dsd", ["dsd.s1_reference", "dsd.s2_highest"])
    try:
        out = []
        for w in (0.0, WANDER_PPM):
            raw = _raw(tmp_path_factory.mktemp("dsd"), w)
            DA.clear_cache()
            out.append(DA.analyse(raw, TA.settings(format="DSD", fullScaleV=2.0)))
        DA.clear_cache()
    finally:
        mp.undo()
    return tuple(out)


def _result(res, proc):
    return next(M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == proc)


def test_the_steady_run_gives_every_level(runs):
    rec = runs[0]["dac"]["record"]
    assert not runs[0]["dac"]["gated"]
    assert rec["sacdV"] > 0 and set(rec["sacdVByChannel"]) == {"L", "R"}
    assert rec["dsdOffsetDb"] == pytest.approx(-6.0, abs=0.1) and set(rec["dsdOffsetDbByChannel"]) == {"L", "R"}
    assert rec["l1DbSacd"] == pytest.approx(3.10) and rec["l1DbSacdByChannel"] == {"L": 3.1, "R": 3.1}


def test_rejected_dsd_levels_are_no_figures_in_the_record(runs):
    res = runs[1]
    s1, s2 = _result(res, "dsd.s1_reference"), _result(res, "dsd.s2_highest")
    shown = [r for r in s1.readings + s2.readings if r.key in ("sacdV", "dsdOffsetDb", "dsdHighest")]
    assert len(shown) == 6 and all(r.is_dash and "steered" in r.reason for r in shown), shown
    rec = res["dac"]["record"]
    for k in LEVEL_KEYS:
        assert rec.get(k) is None, (k, rec.get(k))
    assert not any(v is not None for v in (rec.get("l1DbSacdByChannel") or {}).values()), rec["l1DbSacdByChannel"]
    # the procedures' own records, which a later reader may fall back on, hold none either
    for k in LEVEL_KEYS:
        assert s1.record.get(k) is None and s2.record.get(k) is None, k
    assert not any(v is not None for v in (s2.record.get("l1DbSacdByChannel") or {}).values())


def test_the_window_and_a_later_lookup_find_no_rejected_level(runs):
    from app.controller import Controller
    res = runs[1]
    assert V._Levels(res).sacd is None
    stub = types.SimpleNamespace(session=types.SimpleNamespace(runs=[{"id": "a", "meas": "tvl"}]),
                                 _dac_run_read=lambda sess, rid: ("when", res, "key"), _dac_key=lambda s: "key")
    assert Controller._dac_highest_sacd(stub, {}) is None
    # the steady run's figure is found the same way
    stub._dac_run_read = lambda sess, rid: ("when", runs[0], "key")
    assert Controller._dac_highest_sacd(stub, {}) == (pytest.approx(3.10), "a")
