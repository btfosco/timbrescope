"""Check 7 fails a run whose filter state went to infinity or to not-a-number, before its watch and growth rules
[design 5.5 "Whole-stream stability", 15.2]; both loops (the reference and the compiled one) keep a state that is
not a number in their largest state, as infinity.

The loop that goes to not-a-number is the program's own: one section that passes its input on unchanged, behind a
gain so large that the second sample's feedback overflows; its states are 0 until the overflow and not a number from
the next sample on, never infinite. Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary
folder first; the compiled loop's case is skipped, saying why, when no C compiler can build it."""
import dataclasses
import math

import numpy as np
import pytest

from conftest import need_native

from dac.dsd import checks as C
from dac.dsd import reference as R
from dac.dsd.modulate import modulate
from dac.dsd.reference import Dither, ErrorFeedbackLoop
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
NAN_LOOP = ErrorFeedbackLoop(sos=((1.0, 1.0, 1.0, 1.0, 1.0),), gain=1e300)


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield folder
        N.reset()


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    import os
    if "TIMBRESCOPE_NATIVE_DIR" not in os.environ:
        monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path / "native"))


def _states_go_to_nan():
    # the loop as the reference runs it: its quantiser's input, fed by the states, is not a number from the fifth
    # sample on
    r = R.run(np.zeros(8), NAN_LOOP, Dither(), keep_q=True)
    return bool(np.all(np.isfinite(r.q[:2])) and np.all(np.isnan(r.q[4:])))


def test_a_trace_ending_in_infinities_fails_check_7_without_a_watch_base(monkeypatch):
    n = 1 << 16
    trace = np.ones(n // R.TRACE_BLOCK)
    trace[-4:] = math.inf
    fake = R.ModResult(bits=np.zeros(n, dtype=np.uint8), clips=[], overloads=0, max_state=math.inf, q_max=1.0,
                       state_trace_max=trace)
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: fake)
    p = C.referee(NAN_LOOP, DSD64)
    o = C.check7_counts(p, samples=n)
    assert o.word == "failed", o.detail
    assert "not a number" in o.detail or "infinit" in o.detail


@pytest.mark.parametrize("compiled", [False, True])
def test_a_loop_whose_states_go_to_nan_fails_check_7(request, monkeypatch, compiled):
    if compiled:
        request.getfixturevalue("native")
    assert _states_go_to_nan()
    r = modulate(np.zeros(3 * R.TRACE_BLOCK + 5), NAN_LOOP, Dither(), native=compiled)
    assert r.max_state == math.inf and np.all(np.isinf(r.state_trace_max)), (r.max_state, r.state_trace_max)
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: modulate(x, loop, d, native=compiled))
    ref = C.referee(NAN_LOOP, DSD64)
    n = 1 << 16
    # without a watch base (a referee) ...
    o = C.check7_counts(ref, samples=n)
    assert o.word == "failed", o.detail
    # ... and with one
    o = C.check7_counts(dataclasses.replace(ref, max_state=1.0), samples=n)
    assert o.word == "failed", o.detail
