"""The pure differencing shaper's signal to noise is a reference, not a ceiling for every loop of its order [Reiss
2008, eq. 20, 24-26; design 5.5, cross-checks]: under the same linear model (the quantiser's error white, the step
squared over 12) a fifth-order shaper with its zeros spread over the band goes 17.9 dB above it, so a stream above
the reference is not failed for that alone. The spread zeros' placement and value are the program's own computation."""
import math
import types

import numpy as np
import pytest

from dac.dsd import checks as C
from dac.dsd import profiles as P

DSD64 = 2822400
BAND = 20000.0


def _model_snr_db(zeros_of_band):
    """Linear-model SNR of a fifth-order FIR shaper, a zero at DC and a pair at each fraction of the band edge, for a
    sine at full modulation (step 2, error variance 4 / 12) in 0 to 20 kHz at DSD64."""
    nodes, weights = np.polynomial.legendre.leggauss(256)
    f = 0.5 * BAND * (nodes + 1.0)
    w = 2.0 * np.pi * f / DSD64
    shaped = (2.0 * np.sin(w / 2.0)) ** 2
    for a in zeros_of_band:
        shaped = shaped * (2.0 * np.cos(w) - 2.0 * np.cos(2.0 * np.pi * a * BAND / DSD64)) ** 2
    noise = 2.0 * (4.0 / 12.0) / DSD64 * 0.5 * BAND * float(np.sum(weights * shaped))
    return 10.0 * math.log10(0.5 / noise)


def test_both_fifth_order_model_values():
    dc = _model_snr_db([0.0, 0.0])
    spread = _model_snr_db([0.538, 0.906])
    assert dc == pytest.approx(165.8, abs=0.05)
    assert C._N.linear_ceiling_db(5, DSD64, BAND) == pytest.approx(dc, abs=0.01)
    assert spread == pytest.approx(183.7, abs=0.05)


def test_a_figure_above_the_reference_alone_is_not_failed(monkeypatch):
    # at every level the stream reads the spread-zero shaper's model figure for that level: above the pure
    # differencing reference, which alone is no fault
    spread = _model_snr_db([0.538, 0.906])
    seen = {}
    real_tone = C._tone

    def tone(p, level_db, periods, phase_deg=0.0):
        seen["amp"] = C._L.amp_of_sacd(level_db)
        return real_tone(p, level_db, periods, phase_deg)

    def in_band(*a, **k):
        amp = seen["amp"]
        # the model's noise is the same at every level; its SNR is for a sine at full modulation
        return {"tonePower": amp * amp / 2.0, "noisePower": 0.5 / 10.0 ** (spread / 10.0)}
    monkeypatch.setattr(C, "_tone", tone)
    monkeypatch.setattr(C, "_in_band", in_band)
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: types.SimpleNamespace(
        bits=(np.arange(x.size) % 2).astype(np.uint8)))
    monkeypatch.setattr(C, "noise_model", lambda p, bits, level_db: {
        "predictedDbSacd": None, "fitRmsDb": None, "gainAtEdge": None, "gain": None,
        "sourceEq16DbSacd": None, "residualNearHalfRate": None})
    monkeypatch.setattr(C, "_decimated_record", lambda bits, p, periods: (np.zeros(64), 1000.0))
    o = C.cross_checks(P.profile("high-level", DSD64), True, dcs=[0.0])
    ce = o.figures["ceiling"]
    for r in ce["levels"]:
        assert r["ceilingDb"] < r["snrDb"] <= r["ceilingDb"] + 17.95, r
    assert ce["word"] != "failed"
    assert o.word != "failed"
