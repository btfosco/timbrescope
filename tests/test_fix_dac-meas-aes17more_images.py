"""[AES17 6.6.7, 5.2.6; design 10.1, its review I]: the images' high-pass sum starts at 1.2 times the band-edge for
every band-edge, as images_from_hz says (24 kHz over 20 kHz), below 20 kHz too: at a 15 kHz band-edge it starts at
18 kHz, under [AES17 5.2.6]'s 19.5 kHz, so a spur at 21 kHz, inside the clause's passband, is counted."""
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

RATE, FS, T0 = 48000, 192000, 0.25
EDGE = 15000.0
SETTINGS = {"dac": {"supply": "The maker's supply", "control": "No volume control", "bandEdge": EDGE,
                    "notchQ": 3.0}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
SPUR_HZ, SPUR_V = 21000.0, 1e-3          # a spur at 21 kHz, 1 mV peak, added at the output


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _spur(dac, v, span):
    return v + (SPUR_V * np.cos(2 * math.pi * SPUR_HZ * span.t))[:, None]


def _part(name, freq, *, spur=False):
    sig = signals.make(spec("sine", RATE, freq=freq, level=-20.0))
    dac = SimulatedDac()
    if spur:
        dac.final_stages.insert(0, _spur)
    dac.play(rate=RATE, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int(math.ceil(sig.period / RATE * FS * 1.001)) + 1024
    left, right = capture(dac, FS, T0, n, analyzer_noise_dbv=-140.0, seed=2)
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))))))
    cap = Capture(fs=FS, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest, meta={})
    g = RS.to_grid(cap, ClockFit.of(FS, RATE, a0=T0, source="unity"), sig.period, RATE, periods=1, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


def test_the_images_sum_starts_at_1_2_times_a_band_edge_under_20_khz_and_counts_a_21_khz_spur():
    assert M.images_from_hz(EDGE) == pytest.approx(18000.0)
    assert M.images_from_hz(20000.0) == 24000.0
    ref = _part("t20", 997.0)
    img = _part("image:1000", 1000.0, spur=True)
    res = M.images(MeasInput(parts={"t20": ref, "image:1000": img}, settings=SETTINGS))
    assert res.record["images"]["highPassFromHz"] == pytest.approx(18000.0)
    # the reference: 997 Hz at -20 dBFS on a 2 V DAC, 0.2 V RMS; the spur's RMS against it (the sharp filter's own
    # images lie some 100 dB down, so the spur is all the sum holds)
    want = 20 * math.log10((SPUR_V / math.sqrt(2)) / 0.2)
    for ch in "LR":
        r = res.reading("images:1000", ch)
        assert r is not None and not r.is_dash, r
        # the spur is not one of the sent signal's lines, so it is read in the remainder: the figure is the "at most"
        # bound of a sum the image lines do not stand clear in, at the spur's level
        assert abs(r.value - want) < 0.3, (ch, r.value, want)
        # 18 kHz lies between the band-edge and 5.2.6's 19.5 kHz, where the clause sets no response: a note
        assert not any(d.startswith("AES17 5.2.6: the high-pass starts at") for d in r.departures), r.departures
        assert any(n.startswith("high-pass as a sum of bins from 18 kHz to ") for n in r.notes), r.notes
