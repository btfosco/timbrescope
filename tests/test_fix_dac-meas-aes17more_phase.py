"""[AES17 6.8.2 b, 6.8.3, 6.8.4]: the coarse delay of dac.meas.aes17more.phase_delay is the lag of the ABSOLUTE peak of
the cross-correlation, so an inverting path is aligned on its own peak and not on a sidelobe.

A simulated DAC with no filter error (linear phase, its delay taken as zero) inverts both channels; the capture is read
as if it began a little later than it did, a pure delay. Both are flat in phase and in group delay, so the phase less a
straight line and the group delay variation must read zero (to the arithmetic), at 48 and 192 kHz playback captured at
192 kHz."""
import math
import os

import numpy as np
import pytest

from dac import signals
from dac.capture import lowest_range, peak_dbv
from dac.clock import coherent as C
from dac.clock import resample as RS
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, MeasInput, Part, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

SETTINGS = {"dac": {"supply": "The maker's supply", "control": "No volume control", "bandEdge": 20000.0,
                    "notchQ": 3.0}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
T0 = 0.25
FS = 192000


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _invert(dac, v, span):
    return -v


def _multitone(rate, record_s, *, invert, delay_s, periods=4):
    sig = signals.make(spec("multitone", rate, params={"record_s": record_s}))
    dac = SimulatedDac(filter="sharp")
    if invert:
        dac.extra_stages.append(_invert)
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int(math.ceil(periods * sig.period / rate * FS * 1.001)) + 1024
    left, right = capture(dac, FS, T0, n, analyzer_noise_dbv=-140.0, seed=3)
    # the grid is told the capture began delay_s later than it did: the path reads as a pure delay
    cf = ClockFit.of(FS, rate, a0=T0 + delay_s, source="unity")
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))))))
    cap = Capture(fs=FS, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest, meta={})
    g = RS.to_grid(cap, cf, sig.period, rate, periods=periods, kind="pcm")
    return Part(name="multitone", spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


# record_s 0.5 at 48 kHz gives a period whose tones all have odd cycle counts (the inverted correlation peaks as high
# half a period away, so the positive peak happened to serve); 1.0 at 48 kHz and both at 192 kHz do not
@pytest.mark.parametrize("rate,record_s", [(48000, 0.5), (48000, 1.0), (192000, 0.5), (192000, 1.0)])
def test_an_inverted_delayed_path_reads_flat_phase_and_group_delay(rate, record_s):
    for invert in (False, True):
        p = _multitone(rate, record_s, invert=invert, delay_s=1.37e-3)
        res = M.phase_delay(MeasInput(parts={"multitone": p}, settings=SETTINGS))
        for ch in "LR":
            ph = res.reading("phaseLinearity", ch)
            gd = res.reading("groupDelayVariation", ch)
            assert ph is not None and not ph.is_dash and gd is not None and not gd.is_dash
            assert abs(ph.value) < 0.05, (rate, record_s, invert, ch, ph.value)
            assert abs(gd.value) < 0.05, (rate, record_s, invert, ch, gd.value)
            # the line's slope is the delay left after the whole-sample lag: under one grid sample either way
            assert abs(res.record["phaseDelay"][ch]["lineDelayUs"]) < 1e6 / rate, res.record["phaseDelay"][ch]
