"""[design 5.5, 8.4, 10.3 S15]: what a DSD stream carries above the band, and its clips and overloads, are read from
the stream as sent, so no clock passes into them and the clock's gate has nothing to judge, even a steered capture
clock. Every reading of dsd.s15_above_band survives it, whatever its key or label says."""
import types

from app import dacanalyse as DA
from dac import model as M

STEERED_SIGMA_S = 150e-9         # over [design 8.4]'s 100 ns: a clock being steered


def _steered():
    return types.SimpleNamespace(sigma_s=STEERED_SIGMA_S, predicted_s=4.6e-12, blocks=6)


def test_the_stream_as_sent_survives_a_steered_capture_clock():
    readings = [
        M.Reading("streamClips:dsd:t20", "The stream's clips (every state, both channels)", 0.0, "",
                  notes=("dsd:t20",)),
        M.Reading("streamOverloads:dsd:t20", "The stream's quantiser overloads", 3.0, "", notes=("dsd:t20",)),
        M.Reading("stream20-50k:dsd:t20", "The stream's power, 20 to 50 kHz", -48.0, "dB SA-CD", channel="L",
                  notes=("dsd:t20, the stream as sent (5.5), profile standard",)),
        M.Reading("halfRateLine:dsd:t20", "The stream's largest line near half the rate", -30.0, "dB SA-CD",
                  channel="R", bound="<"),
    ]
    out, n, why = DA._gate_result("dsd.s15_above_band", readings, _steered(), 1000.0, 100e-9, 10.0)
    assert n == 0 and why is None, why
    assert [r.value for r in out] == [0.0, 3.0, -48.0, -30.0]
    # the same figure from a capture is dashed by the steered clock
    cap, dashed = DA._gated("dsd.s5_ultrasonic", readings[2], _steered(), 1000.0, 100e-9, 10.0)
    assert dashed and cap.is_dash
