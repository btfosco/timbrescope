"""[AES17 6.3.6, 5.2.11]: the modulation distortion's two 40 Hz bands hold the analyzer's own noise as well as its own
sidebands, so the figure the reading is judged against is both: the loopback sidebands and the analyzer's noise in
both bands (its shorted-input figure taken as white [design 7.6]), on the reading's reference. Without the noise
figure the analyzer's own is not known and the reading is not judged.

A clean DAC of 0.2 V full scale: the upper tone is 0.2 of it, about -28 dBV. The analyzer's noise, -118 dBV in 20 Hz
to 20 kHz, is about -142 dBV in the two 40 Hz bands, about -114 dB re the upper tone; its sidebands in loopback are
-130 dBc each. The reading is the analyzer's noise alone, so it must not be verified."""
import math
import os

import numpy as np
import pytest

from dac import signals
from dac.capture import characterisation_from, lowest_range, peak_dbv, under_range_db
from dac.clock import coherent as C
from dac.clock import resample as RS
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, MeasInput, Part, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

RATE, FS, T0 = 48000, 48000, 0.25
SETTINGS = {"dac": {"supply": "The maker's supply", "control": "No volume control", "bandEdge": 20000.0,
                    "notchQ": 3.0}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
NOISE_DBV = -118.0
SIDEBAND_DBC = -130.0


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _pair():
    sig = signals.make(spec("pair", RATE, params={"name": "mod"}))
    dac = SimulatedDac(full_scale_v=0.2)
    dac.play(rate=RATE, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int(math.ceil(sig.period / RATE * FS * 1.001)) + 1024
    left, right = capture(dac, FS, T0, n, analyzer_noise_dbv=NOISE_DBV, seed=4)
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))))))
    cap = Capture(fs=FS, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest, meta={})
    g = RS.to_grid(cap, ClockFit.of(FS, RATE, a0=T0, source="unity"), sig.period, RATE, periods=1, kind="pcm")
    return Part(name="pair:mod", spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


def test_mod_dist_counts_the_analyzers_noise_in_both_bands_and_is_not_judged_without_it():
    p = _pair()
    under = under_range_db(peak_dbv(float(np.max(np.abs(p.capture.left)))), p.capture.input_range)
    imd = [{"range": p.capture.input_range, "underDb": u, "L": {"41": SIDEBAND_DBC}, "R": {"41": SIDEBAND_DBC}}
           for u in (0.5, under, under + 20.0)]
    noise = [{"range": p.capture.input_range, "rate": FS, "L": NOISE_DBV, "R": NOISE_DBV}]
    with_noise = characterisation_from({"imdBaseline": imd, "noise": noise}).to_json()
    res = M.mod_dist(MeasInput(parts={"pair:mod": p}, settings=SETTINGS, analyzer=with_noise))
    for ch in "LR":
        r = res.reading("modDist", ch)
        assert r is not None and not r.is_dash
        # the reading is the analyzer's noise in the two bands re the upper tone, about -114 dB: no larger than the
        # analyzer's own, so not verified (a bound at the two summed)
        assert r.value < -100.0, r.value
        assert r.standing.word != "verified", r.standing
        assert -117.0 < res.record["modDist"][ch]["analyzerNoiseDb"] < -111.0, res.record["modDist"][ch]
        assert any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures
    # the noise figure taken away: the analyzer's own is not known, so the reading is not judged
    sidebands_only = characterisation_from({"imdBaseline": imd}).to_json()
    res = M.mod_dist(MeasInput(parts={"pair:mod": p}, settings=SETTINGS, analyzer=sidebands_only))
    for ch in "LR":
        r = res.reading("modDist", ch)
        assert r.standing.word == "not judged", r.standing
        assert any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures
