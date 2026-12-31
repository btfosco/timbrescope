"""[AES17 6.3.7, 5.2.11; design 7.2 item 7]: gain non-linearity across the analyzer's input ranges, and its accuracy.

- A level read on one range is put on the reference's range by the characterised step between them before it is
  compared with the reference, and so is the idle channel noise the stop is judged against: a linear DAC whose
  reference reads 0.05 dB high on its range reads no departure from linearity.
- The analyzer's own gain non-linearity is not characterised (7.6 holds no such figure), so its accuracy in this
  parameter is not established: every step and the headline carry the [AES17 5.2.11] departure, and never the
  standard's full name, even when everything else the clause asks was met."""
import dataclasses
import math
import os

import numpy as np
import pytest

from dac import signals
from dac.capture import characterisation_from, lowest_range, peak_dbv
from dac.clock import coherent as C
from dac.clock import resample as RS
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, MeasInput, Part, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

T0 = 0.25
RATE = 48000
SETTINGS = {"dac": {"supply": "The maker's supply", "control": "No volume control", "bandEdge": 20000.0,
                    "notchQ": 3.0, "temperatureC": 23.0, "warmupMin": 5.0, "emphasis": "No emphasis control"},
            "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _part(name, sig, dac, fs, *, seconds=None):
    rate = sig.spec.rate
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    span_s = seconds if seconds is not None else sig.period / rate
    n = int(math.ceil(span_s * fs * 1.001)) + 1024
    left, right = capture(dac, fs, T0, n, analyzer_noise_dbv=-140.0, seed=5)
    cf = ClockFit.of(fs, rate, a0=T0, source="unity")
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)))
    cap = Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest, meta={})
    how = {} if seconds is not None else {"periods": 1}
    g = RS.to_grid(cap, cf, 0 if seconds is not None else sig.period, rate, kind="pcm", **how)
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


def _reads_high(part, db):
    """The same part as an analyzer range reading db high would give it."""
    k = 10 ** (db / 20.0)
    g = dataclasses.replace(part.grid, left=part.grid.left * k, right=part.grid.right * k)
    return dataclasses.replace(part, grid=g, split=C.split(g, part.sent))


def test_a_range_step_is_taken_out_before_the_levels_are_compared():
    step = 0.05
    parts = {}
    for i, d in enumerate((-5, -10, -15, -20)):
        sig = signals.make(spec("sine", RATE, freq=997.0, level=float(d)))
        parts[f"lin:{d}"] = _part(f"lin:{d}", sig, SimulatedDac(noise_v=1e-6, seed=i + 1), RATE)
    ranges = {p.capture.input_range for p in parts.values()}
    assert parts["lin:-5"].capture.input_range == 6 and parts["lin:-10"].capture.input_range == 0, ranges
    # the analyzer's +6 dBV range reads 0.05 dB higher than its 0 dBV range, and its characterisation says so
    parts = {k: (_reads_high(p, step) if p.capture.input_range == 6 else p) for k, p in parts.items()}
    cz = characterisation_from({"rangeSteps": [{"from": 0, "to": 6, "fromDbv": -3.0, "toDbv": -3.0 + step}]})
    res = M.gain_nonlinearity(MeasInput(parts=parts, settings=SETTINGS, l1_dbfs=0.0, analyzer=cz.to_json()))
    for ch in "LR":
        for d in (-10, -15, -20):
            r = res.reading(f"gainNonlinearity:{d}", ch)
            assert r is not None and abs(r.value) < 0.01, (ch, d, r.value)
        assert abs(res.reading("gainNonlinearity", ch).value) < 0.01
    # without the step in the characterisation the levels are compared as read, and the reading says so
    res = M.gain_nonlinearity(MeasInput(parts=parts, settings=SETTINGS, l1_dbfs=0.0))
    head = res.reading("gainNonlinearity", "L")
    assert any(d.startswith("AES17 5.2.11") and "+6 dBV" in d and "not characterised" in d
               for d in head.departures), head.departures


def test_a_complete_sweep_with_no_characterisation_departs_on_accuracy():
    # L1 at -6 dBFS keeps every step on the 0 dBV range; a noisy DAC brings the stop to -40 dB re L1; captured at
    # 192 kHz with digital zero measured first: everything 6.3.7 asks is met but the analyzer's accuracy
    noise_v = 10e-3
    parts = {}
    for i, d in enumerate(range(-5, -45, -5)):
        sig = signals.make(spec("sine", RATE, freq=997.0, level=float(d) - 6.0))
        parts[f"lin:{d}"] = _part(f"lin:{d}", sig, SimulatedDac(noise_v=noise_v, seed=i + 1), 192000)
    parts["zero"] = _part("zero", signals.make(spec("zero", RATE)), SimulatedDac(noise_v=noise_v, seed=99), 192000,
                          seconds=1.0)
    assert {p.capture.input_range for p in parts.values()} == {0}
    res = M.gain_nonlinearity(MeasInput(parts=parts, settings=SETTINGS, l1_dbfs=-6.0))
    for ch in "LR":
        head = res.reading("gainNonlinearity", ch)
        assert res.record["gainNonlinearity"][ch]["stopDb"] is not None, res.record
        steps = [r for r in res.readings if r.key.startswith("gainNonlinearity:") and r.channel == ch]
        assert steps
        for r in [head] + steps:
            assert r.named == "by the method of AES17 6.3.7", (r.key, r.named, r.departures)
            assert any(d.startswith("AES17 5.2.11") for d in r.departures), (r.key, r.departures)
            assert r.standing is not None and r.standing.word == "not judged", (r.key, r.standing)
