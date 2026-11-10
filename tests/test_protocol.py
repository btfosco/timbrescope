import os
import struct

import numpy as np
import pytest

from qa403 import protocol as P

ADC = {r: (9.6 + r / 100, 9.59) for r in P.INPUT_RANGES_DBV}
DAC = {r: (-1.2, -1.21) for r in P.OUTPUT_RANGES_DBV}


def test_register_frames():
    assert P.pack_write(5, 1) == bytes([5, 0, 0, 0, 1])
    assert P.pack_read(9) == bytes([0x89, 0, 0, 0, 0])
    assert P.unpack_read(bytes([0, 0, 1, 2])) == 258


@pytest.mark.parametrize("reg", [1, 2, 3, 4, 7, 10, 0x0E, 0x20, 0x7F])
def test_unpublished_registers_are_refused(reg):
    with pytest.raises(ValueError):
        P.pack_write(reg, 3)
    with pytest.raises(ValueError):
        P.pack_read(reg)


def test_calibration_round_trip():
    cal = P.decode_calibration(P.encode_calibration(ADC, DAC))
    assert cal.adc_db[42][0] == pytest.approx(10.02, abs=1e-5)
    assert cal.dac_db[-12] == pytest.approx((-1.2, -1.21), abs=1e-5)


def test_mislabelled_or_short_calibration_is_rejected():
    page = bytearray(P.encode_calibration(ADC, DAC))
    struct.pack_into("<h", page, 24, 5)                 # the 0 dBV ADC entry now claims to be 5 dBV
    with pytest.raises(P.CalibrationError):
        P.decode_calibration(bytes(page))
    with pytest.raises(P.CalibrationError):
        P.decode_calibration(bytes(100))


def test_the_bench_analyzers_calibration_page():
    """The page read from the QA403 on the bench (serial 1234_ABCD) on 9 Nov 2026."""
    with open(os.path.join(os.path.dirname(__file__), "data", "calibration_1234_ABCD.bin"), "rb") as f:
        cal = P.decode_calibration(f.read())
    assert cal.adc_db[0] == pytest.approx((9.6232, 9.6162), abs=1e-4)
    assert cal.adc_db[42] == pytest.approx((9.5475, 9.5399), abs=1e-4)
    assert cal.dac_db[8] == pytest.approx((-1.2987, -1.2979), abs=1e-4)


def test_scaling_round_trips():
    v = np.array([0.0, 0.5, -1.0, 1.414])
    for rng in P.OUTPUT_RANGES_DBV:
        assert np.allclose(P.dac_to_volts(P.volts_to_dac(v, rng, -1.2), rng, -1.2), v)
    assert np.allclose(P.adc_to_volts(P.volts_to_adc(v, 6, 9.6), 6, 9.6), v, atol=1e-6)


def test_output_scaling_uses_quantasylums_3_db_peak_to_rms():
    """QuantAsylum's code takes a sine's peak as 3 dB above its RMS (not 3.01 dB), and the analyzer's calibration was
    made that way, so a sine at the range's level reaches 1.0012 of full scale before calibration."""
    assert P.volts_to_dac(np.sqrt(2) * 10 ** (8 / 20), 8, 0.0) == pytest.approx(np.sqrt(2) / 10 ** (3 / 20))


def test_outputs_are_swapped_on_the_wire():
    data = P.interleave_out(np.array([0.5]), np.array([-0.25]))
    slots = np.frombuffer(data, "<i4") / P.FULL_SCALE
    assert slots == pytest.approx([-0.25, 0.5])          # slot 0 drives OUT R
    left, right = P.deinterleave_out(data)
    assert (left[0], right[0]) == pytest.approx((0.5, -0.25))


def test_full_scale_output_is_refused():
    with pytest.raises(ValueError):
        P.interleave_out(np.array([1.0]), np.array([0.0]))


def test_bad_ranges_and_rates_are_refused():
    for bad in (P.input_range_index, P.output_range_index, P.sample_rate_index):
        with pytest.raises(ValueError):
            bad(7)
