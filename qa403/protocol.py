"""The QA403's USB protocol: identifiers, registers, the calibration page and sample scaling. Pure functions, no I/O.

Everything here comes from QuantAsylum's published code (PyQa40x, QA40x_BareMetal) or was measured on the bench; the
sources and the evidence are in docs/protocol.md."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, Tuple

import numpy as np

VID = 0x16C0
PID_QA403 = 0x4E39
PID_QA402 = 0x4E37                  # same protocol per PyQa40x; untested here

EP_REG_OUT, EP_REG_IN = 0x01, 0x81  # 32-bit registers
EP_DATA_OUT, EP_DATA_IN = 0x02, 0x82  # interleaved 32-bit samples

REG_SCRATCH = 0                     # write a value, read it back: checks the link
REG_INPUT_RANGE = 5                 # index into INPUT_RANGES_DBV
REG_OUTPUT_RANGE = 6                # index into OUTPUT_RANGES_DBV
REG_STREAM = 8                      # STREAM_START lights the RUN LED; STREAM_STOP
REG_SAMPLE_RATE = 9                 # index into SAMPLE_RATES; writing it resets the converters
REG_CAL_PAGE = 0x0D                 # CAL_PAGE_SELECT, then CAL_PAGE_WORDS reads of REG_CAL_DATA
REG_CAL_DATA = 0x19
# The only registers this package ever writes. QuantAsylum has not published the others, and the analyzer has a
# firmware-update mode (register 0x0F, behind a two-value unlock); an unknown register is not something to experiment
# with on someone's instrument.
PUBLISHED_REGISTERS = frozenset({REG_SCRATCH, REG_INPUT_RANGE, REG_OUTPUT_RANGE, REG_STREAM, REG_SAMPLE_RATE,
                                 REG_CAL_PAGE, REG_CAL_DATA})

# Read-only status registers that QuantAsylum's application polls about once a second (seen in qa40x-rs's USB
# captures of it, doc/device-notes.md; decodings validated on hardware there). Read, never written; the owner agreed
# to reading them on 10 Nov 2026.
REG_FIRMWARE = 0x10                 # firmware build number
REG_USB_MV = 0x11                   # USB supply, millivolts
REG_USB_MA = 0x12                   # USB current, milliamps
REG_TEMPERATURE = 0x16              # board temperature, tenths of a degree C
REG_SERIAL = 0x1D                   # the serial number's hex digits: 0x1234ABCD for "1234_ABCD"
STATUS_REGISTERS = frozenset({REG_FIRMWARE, REG_USB_MV, REG_USB_MA, REG_TEMPERATURE, REG_SERIAL})
READABLE_REGISTERS = PUBLISHED_REGISTERS | STATUS_REGISTERS

# What keeps the front panel's LINK LED lit (qa40x-rs, from USB captures of QuantAsylum's application): writes to the
# scratch register, read back. Without them LINK stays dark. Once a second, as qa40x-rs does it, the LED blinked on
# this unit (owner, 10 Nov 2026): it times out a little under a second after a write, so the ping comes every 0.25 s,
# during acquisitions too. The status registers are read once a second.
KEEPALIVE_S = 0.25
TELEMETRY_S = 1.0

STREAM_START, STREAM_STOP = 5, 0
CAL_PAGE_SELECT = 0x10
CAL_PAGE_WORDS = 128
CAL_PAGE_BYTES = 4 * CAL_PAGE_WORDS

INPUT_RANGES_DBV = (0, 6, 12, 18, 24, 30, 36, 42)   # full-scale sine, dBV RMS
ATTENUATOR_FROM_DBV = 24                            # 24 dBV and up put the input attenuator in (Atten LED)
OUTPUT_RANGES_DBV = (-12, -2, 8, 18)
SAMPLE_RATES = (48000, 96000, 192000)               # the rates the outputs play at: register 9 holds the index
CAPTURE_RATE = 384000                               # capture only (register 9 = 3): the outputs carry silence
RATE_CODES = SAMPLE_RATES + (CAPTURE_RATE,)         # every value register 9 takes, by index

FULL_SCALE = 2 ** 31 - 1
FRAME_BYTES = 8                     # one stereo frame: two int32
CHUNK_BYTES = 16384                 # one bulk transfer
CHUNK_FRAMES = CHUNK_BYTES // FRAME_BYTES


class CalibrationError(ValueError):
    pass


def pack_write(reg: int, value: int) -> bytes:
    """Register write: register number, then the 32-bit value big-endian."""
    _check_register(reg)
    return struct.pack(">BI", reg, value & 0xFFFFFFFF)


def pack_read(reg: int) -> bytes:
    """Register read request: the register number with bit 7 set; the answer is four bytes on EP_REG_IN."""
    _check_register(reg, READABLE_REGISTERS)
    return struct.pack(">BI", 0x80 | reg, 0)


def unpack_read(data: bytes) -> int:
    if len(data) < 4:
        raise ValueError(f"register read returned {len(data)} bytes, expected 4")
    return struct.unpack(">I", bytes(data[:4]))[0]


def _check_register(reg: int, allowed: frozenset = PUBLISHED_REGISTERS) -> None:
    if reg not in allowed:
        raise ValueError(f"register {reg:#x} is not one QuantAsylum has published; refusing to touch it")


def serial_text(raw: int) -> str:
    """Register 0x1D as the serial number is printed (and given as the USB serial string): 0x1234ABCD -> "1234_ABCD"."""
    return f"{(raw >> 16) & 0xFFFF:04X}_{raw & 0xFFFF:04X}"


def input_range_index(dbv: int) -> int:
    if dbv not in INPUT_RANGES_DBV:
        raise ValueError(f"input range {dbv} dBV: choose one of {INPUT_RANGES_DBV}")
    return INPUT_RANGES_DBV.index(dbv)


def output_range_index(dbv: int) -> int:
    if dbv not in OUTPUT_RANGES_DBV:
        raise ValueError(f"output range {dbv} dBV: choose one of {OUTPUT_RANGES_DBV}")
    return OUTPUT_RANGES_DBV.index(dbv)


def sample_rate_index(hz: int, capture_only: bool = False) -> int:
    """Register 9's value for a sample rate. 384 kHz only when asked for by name (capture_only): nothing plays at it."""
    if capture_only and hz == CAPTURE_RATE:
        return RATE_CODES.index(hz)
    if hz not in SAMPLE_RATES:
        raise ValueError(f"sample rate {hz}: choose one of {SAMPLE_RATES}")
    return SAMPLE_RATES.index(hz)


# -- calibration page ------------------------------------------------------------------------------------------------
def _adc_offset(dbv: int) -> int:
    return 24 + 12 * input_range_index(dbv)


def _dac_offset(dbv: int) -> int:
    return 120 + 12 * output_range_index(dbv)


@dataclass(frozen=True)
class Calibration:
    """Corrections in dB per range, (left, right). For the outputs, 'left' is the factor PyQa40x applies to sample
    slot 0, which drives OUT R (docs/protocol.md); on the unit measured the two differ by 0.003 dB at most."""
    adc_db: Dict[int, Tuple[float, float]]
    dac_db: Dict[int, Tuple[float, float]]
    raw: bytes = field(repr=False, default=b"")


def decode_calibration(page: bytes) -> Calibration:
    """The 512-byte page: per range, left then right, each an int16 level (which must equal the range's name) and a
    float32 correction in dB. A level that doesn't match means the page or its layout isn't what we think."""
    if len(page) != CAL_PAGE_BYTES:
        raise CalibrationError(f"calibration page is {len(page)} bytes, expected {CAL_PAGE_BYTES}")
    adc, dac = {}, {}
    for table, ranges, offset in ((adc, INPUT_RANGES_DBV, _adc_offset), (dac, OUTPUT_RANGES_DBV, _dac_offset)):
        for rng in ranges:
            o = offset(rng)
            level_l, db_l = struct.unpack_from("<hf", page, o)
            level_r, db_r = struct.unpack_from("<hf", page, o + 6)
            if level_l != rng or level_r != rng:
                raise CalibrationError(f"calibration entry for {rng} dBV is labelled {level_l}/{level_r}")
            if not (-20.0 < db_l < 20.0 and -20.0 < db_r < 20.0):
                raise CalibrationError(f"calibration correction for {rng} dBV out of bounds: {db_l}, {db_r} dB")
            table[rng] = (float(db_l), float(db_r))
    return Calibration(adc, dac, bytes(page))


def encode_calibration(adc_db: Dict[int, Tuple[float, float]], dac_db: Dict[int, Tuple[float, float]]) -> bytes:
    """The inverse of decode_calibration, for the simulated analyzer and the tests."""
    page = bytearray(CAL_PAGE_BYTES)
    for table, offset in ((adc_db, _adc_offset), (dac_db, _dac_offset)):
        for rng, (db_l, db_r) in table.items():
            struct.pack_into("<hf", page, offset(rng), rng, db_l)
            struct.pack_into("<hf", page, offset(rng) + 6, rng, db_r)
    return bytes(page)


# -- sample scaling --------------------------------------------------------------------------------------------------
def volts_to_dac(volts: np.ndarray, output_range: int, cal_db: float) -> np.ndarray:
    """Fraction of DAC full scale. The range is the RMS of a full-scale sine and its peak is taken as 3 dB higher
    (QuantAsylum's constant: 3 dB, not 3.01 dB; the analyzer's calibration was made with it)."""
    output_range_index(output_range)
    return np.asarray(volts, dtype=float) * 10 ** (-(output_range + 3) / 20) * 10 ** (cal_db / 20)


def dac_to_volts(fraction: np.ndarray, output_range: int, cal_db: float) -> np.ndarray:
    return np.asarray(fraction, dtype=float) / (10 ** (-(output_range + 3) / 20) * 10 ** (cal_db / 20))


def adc_to_volts(raw: np.ndarray, input_range: int, cal_db: float) -> np.ndarray:
    input_range_index(input_range)
    return np.asarray(raw, dtype=float) / FULL_SCALE * 10 ** (cal_db / 20) * 10 ** ((input_range - 6) / 20)


def volts_to_adc(volts: np.ndarray, input_range: int, cal_db: float) -> np.ndarray:
    """Raw ADC counts for a voltage, clipped to full scale (the simulated analyzer uses this)."""
    raw = np.asarray(volts, dtype=float) * FULL_SCALE / (10 ** (cal_db / 20) * 10 ** ((input_range - 6) / 20))
    return np.clip(np.round(raw), -FULL_SCALE, FULL_SCALE).astype(np.int64)


def interleave_out(out_l: np.ndarray, out_r: np.ndarray) -> bytes:
    """DAC fractions for OUT L and OUT R -> stream bytes. The QA402/QA403 outputs are swapped: slot 0 drives OUT R."""
    if len(out_l) != len(out_r):
        raise ValueError("left and right output buffers differ in length")
    frames = np.empty(2 * len(out_l))
    frames[0::2], frames[1::2] = out_r, out_l
    if np.abs(frames).max(initial=0.0) >= 1.0:
        raise ValueError("output buffer reaches DAC full scale")
    return np.round(frames * FULL_SCALE).astype("<i4").tobytes()


def deinterleave_out(data: bytes) -> Tuple[np.ndarray, np.ndarray]:
    """Stream bytes -> DAC fractions (OUT L, OUT R); the inverse of interleave_out, for the simulated analyzer."""
    raw = np.frombuffer(data, dtype="<i4").astype(float) / FULL_SCALE
    return raw[1::2], raw[0::2]


def deinterleave_in(data: bytes) -> Tuple[np.ndarray, np.ndarray]:
    """Stream bytes from the inputs -> raw counts (IN L, IN R). Slot 0 is IN L."""
    if len(data) % FRAME_BYTES:
        raise ValueError(f"input stream of {len(data)} bytes is not whole stereo frames")
    raw = np.frombuffer(data, dtype="<i4").astype(np.int64)
    return raw[0::2], raw[1::2]


def interleave_in(raw_l: np.ndarray, raw_r: np.ndarray) -> bytes:
    """Raw counts (IN L, IN R) -> stream bytes, for the simulated analyzer."""
    frames = np.empty(2 * len(raw_l), dtype="<i4")
    frames[0::2], frames[1::2] = raw_l, raw_r
    return frames.tobytes()
