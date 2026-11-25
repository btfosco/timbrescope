"""The clock's gate on the table across DSD rates [design 10.3 S10, 8.4].

Each row of this run (keys rates:<rate>:<figure>) is S1, S3, S4 or S5's figure at its own tone: the rate in its key is
the DSD rate, not a frequency. At about 1 ns of excess the leakage at 1 kHz is 20 lg(2 pi f sigma), about -104 dBc
[Dunn AN-5 p. 23, eq. 9], so a THD+N of -90 dB at 1 kHz stands clear of it by more than the gate's 10 dB margin and is
kept; read at 2.8224 MHz the same leakage would be about -35 dBc. A row from the project's earlier run at another rate
was gated by that run's own clock: a steered clock in this run does not touch it, while it does dash this run's rows."""
import math
import types

from app import dacanalyse as DA
from dac import model as M

DSD64, DSD128 = 2822400, 5644800


def _rep(sigma_s):
    return types.SimpleNamespace(sigma_s=sigma_s, predicted_s=4.6e-12, blocks=6)


def _row(rate, value=-90.0):
    return M.Reading(f"rates:{rate}:thdn", f"DSD at {rate}: THD+N at 0 dB SA-CD", value, "dB", channel="L")


def test_this_runs_row_is_gated_at_its_tone_not_at_the_dsd_rate():
    assert -110.0 < 20 * math.log10(2 * math.pi * 1000.0 * 1e-9) < -100.0
    out, n, _ = DA._gate_result("dsd.s10_rates", [_row(DSD64)], _rep(1e-9), 1000.0, 100e-9, 10.0, {})
    assert n == 0 and not out[0].is_dash, out[0]
    assert out[0].key == f"rates:{DSD64}:thdn"
    # the same figure as S3 gives it is gated alike
    s3, _, _ = DA._gate_result("dsd.s3_thdn", [M.Reading("thdn", "THD+N", -90.0, "dB", channel="L")], _rep(1e-9),
                               1000.0, 100e-9, 10.0, {})
    assert s3[0].is_dash == out[0].is_dash


def test_an_earlier_runs_row_is_not_gated_by_this_runs_clock():
    steered = _rep(1e-6)
    out, n, _ = DA._gate_result("dsd.s10_rates", [_row(DSD64), _row(DSD128, -60.0)], steered, 1000.0, 100e-9,
                                10.0, {}, rates_now={DSD64})
    got = {r.key: r for r in out}
    assert got[f"rates:{DSD64}:thdn"].is_dash, got
    assert not got[f"rates:{DSD128}:thdn"].is_dash and got[f"rates:{DSD128}:thdn"].value == -60.0, got
    assert n == 1
