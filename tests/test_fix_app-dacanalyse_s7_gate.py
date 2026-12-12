"""DSD S7's sweep judged again after the clock's gate [AES17 6.2.3; design errata E5; design 8.4]: the points the gate
dashes no longer count to its coverage, as the PCM sweeps' do (dac.meas.aes17.sweep_coverage_departures), so the
readings that stand say what the sweep they make up falls short of.

The run: a simulated DSD-capable DAC (DoP) on a steady clock, tones at -20 dB SA-CD at 20, 40, 1000 and 2000 Hz, S7
alone; the gate is made to dash the left channel's 20 Hz point. The left readings then say the sweep starts at 40 Hz;
the right ones, whose 20 Hz stands, do not."""
import dataclasses

import numpy as np
import pytest

from conftest import need_native

import dac.native as N
import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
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
FREQS = (20, 40, 1000, 2000)
HEAD = "by the method of AES17 6.2.3: "
STARTS_40 = "the sweep starts at 40 Hz, not 20 Hz"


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


def _raw(root):
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    qa.set_input_range(6)
    dac = SimulatedDac(name="Test DAC", ppm=TA.PPM, noise_v=2e-6, seed=3, dsd={"accepts": True, "level_db": -6.0})
    dev = Device(id=TA.DEV, name="Test DAC", transport="usb", channels=2, rates=(176400,), formats=("int24",),
                 volume=False, mute=False, dop=True)
    sink = SimulatedSink([(dev, dac)], root, guard=False, now=lambda: float(fake.source_time_s))
    sink.on_open = lambda d, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest(TA.DEV, DSD64, 24, carrier="dop"))
    arrays, parts = {}, []
    try:
        runner = RUN.Runner(qa, stream, mains_hz=60.0, first_on_top=False)
        for f in FREQS:
            name = f"dsd:f:{f}"
            sp = spec("sine", DSD64, bits=1, fmt="dsd", freq=float(f), level=-20.0, seed=4, dither="tpdf")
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
    first = f"dsd:f:{FREQS[-1]}"
    k = len(arrays[f"{first}:L"]) // 4096
    arrays["L"] = arrays[f"{first}:L"][:k * 4096].reshape(k, 4096)
    arrays["R"] = arrays[f"{first}:R"][:k * 4096].reshape(k, 4096)
    meta = {"source": "dac", "route": "Audio device", "device": dev.to_json(), "format": "DSD64 over DoP",
            "parts": parts, "l1Dbfs": None, "l2V": None}
    return E.Raw("tvf", 48000, arrays, meta)


@pytest.fixture(scope="module")
def run(native, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setitem(DA.PROCEDURES, "tvf/dsd", ["dsd.s7_response"])
    gate = DA._gate_result

    def dash_left_20(procedure, readings, *a, **kw):
        out, n, why = gate(procedure, readings, *a, **kw)
        if procedure != "dsd.s7_response":
            return out, n, why
        out = [M.dash(r.key, r.label, r.unit, "the clock's gate (8.4)", channel=r.channel)
               if r.key == "response:20" and r.channel == "L" else r for r in out]
        return out, n + 1, why or "the clock's gate (8.4)"
    mp.setattr(DA, "_gate_result", dash_left_20)
    try:
        raw = _raw(tmp_path_factory.mktemp("dsd"))
        DA.clear_cache()
        res = DA.analyse(raw, TA.settings(format="DSD", fullScaleV=2.0))
        DA.clear_cache()
    finally:
        mp.undo()
    return next(M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == "dsd.s7_response")


def _sweep_words(r):
    return [d for d in r.departures if d.startswith(HEAD)]


def test_the_points_left_by_the_gate_are_judged_again(run):
    assert run.reading("response:20", "L").is_dash
    for f in (40, 1000, 2000):
        got = _sweep_words(run.reading(f"response:{f}", "L"))
        assert any(STARTS_40 in d for d in got), (f, run.reading(f"response:{f}", "L").departures)
        assert len(got) == len(set(got))                                 # each said once


def test_the_channel_the_gate_left_whole_is_not_said_to_start_higher(run):
    assert not run.reading("response:20", "R").is_dash
    for f in (20, 40, 1000, 2000):
        assert not any("starts at" in d for d in _sweep_words(run.reading(f"response:{f}", "R")))
