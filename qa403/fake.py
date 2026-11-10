"""A simulated QA403 for tests: registers, a calibration page, and the outputs looped back to the inputs through the
same scaling as the real analyzer, with its 46-frame latency, an input noise floor per range, optional distortion,
and the burst the real one gives about a second after a change from an attenuated range straight to 0 dBV.
It also logs every register write, and can be absent, busy or unplugged."""
from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import protocol as P
from .errors import AnalyzerBusy, AnalyzerNotFound, Unplugged
from .transport import DeviceInfo, Transport

# Noise floor per input range, 20 Hz-20 kHz, dBV: 0, +6 and +42 measured (tube-bench trial); the rest interpolated.
FLOOR_DBV = {0: -116.7, 6: -113.0, 12: -109.0, 18: -105.0, 24: -95.0, 30: -89.0, 36: -83.0, 42: -77.1}


class FakeAnalyzer(Transport):
    def __init__(self, *, adc_db: float = 9.6, dac_db: float = -1.2, latency: int = 46,  # wiring: {"IN L": "OUT L"}
                                                                                      # unbalanced, "OUT L±" balanced
                 wiring: Optional[Dict[str, Optional[str]]] = None, distortion: Tuple[float, float] = (0.0, 0.0),
                 noise: bool = True, seed: int = 1, present: bool = True, busy: bool = False):
        self.page = P.encode_calibration({r: (adc_db, adc_db - 0.007) for r in P.INPUT_RANGES_DBV},
                                         {r: (dac_db, dac_db + 0.001) for r in P.OUTPUT_RANGES_DBV})
        self.cal = P.decode_calibration(self.page)
        self.latency = latency
        self.wiring = wiring if wiring is not None else {"IN L": "OUT L", "IN R": None}
        self.a2, self.a3 = distortion       # y = x + a2*x^2 + a3*x^3, in volts, on the way into the inputs
        self.noise = noise
        self.rng = np.random.default_rng(seed)
        self.present, self.busy = present, busy
        self.registers: Dict[int, int] = {}
        self.writes: List[Tuple[int, int]] = []
        self.streams = 0
        self.unplug_after_streams: Optional[int] = None
        self.is_open = False
        self._cal_word = 0
        self._risky_switch_at: Optional[float] = None   # time of a too-quick change into 0 dBV, for the burst
        self._attenuator_out_at = -1e9

    # -- the Transport interface ------------------------------------------------------------------------------------
    def open(self) -> DeviceInfo:
        if not self.present:
            raise AnalyzerNotFound("No QA403 on USB (simulated).")
        if self.busy:
            raise AnalyzerBusy("The QA403 is in use by another program (simulated).")
        self.is_open = True
        return DeviceInfo("QUANTASYLUM", "QA403 Audio Analyzer", "FAKE_0001", 0)

    def close(self) -> None:
        self.is_open = False

    def _check(self) -> None:
        if not self.is_open:
            raise Unplugged("The analyzer connection is closed (simulated).")

    def write_register(self, reg: int, value: int) -> None:
        self._check()
        P.pack_write(reg, value)                    # refuses unpublished registers, as the real transport does
        if reg == P.REG_INPUT_RANGE:
            now = time.monotonic()
            was_in = P.INPUT_RANGES_DBV[self.registers.get(reg, 7)] >= P.ATTENUATOR_FROM_DBV
            if was_in and P.INPUT_RANGES_DBV[value] < P.ATTENUATOR_FROM_DBV:
                self._attenuator_out_at = now
            # Seen on the bench: into 0 dBV from an attenuated range, or within ~1 ms of the attenuator coming out
            # (+42 -> +6 -> 0), gives the burst; 50 ms at +6 first does not.
            if value == 0 and (was_in or now - self._attenuator_out_at < 0.04):
                self._risky_switch_at = now
            elif value != 0:
                self._risky_switch_at = None
        if reg == P.REG_CAL_PAGE:
            self._cal_word = 0
        self.registers[reg] = value
        self.writes.append((reg, value))

    def read_register(self, reg: int) -> int:
        self._check()
        P.pack_read(reg)
        if reg == P.REG_CAL_DATA:
            word = int.from_bytes(self.page[4 * self._cal_word:4 * self._cal_word + 4], "little")
            self._cal_word = (self._cal_word + 1) % P.CAL_PAGE_WORDS
            return word
        return self.registers.get(reg, 0)

    def stream(self, out: bytes) -> bytes:
        self._check()
        if not out or len(out) % P.CHUNK_BYTES:
            raise ValueError("stream length is not a whole number of chunks")
        self.streams += 1
        if self.unplug_after_streams is not None and self.streams > self.unplug_after_streams:
            self.is_open = False
            raise Unplugged("The analyzer was unplugged during an acquisition (simulated).")
        started = time.monotonic()
        fs = P.SAMPLE_RATES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        out_range = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
        in_range = P.INPUT_RANGES_DBV[self.registers.get(P.REG_INPUT_RANGE, 7)]
        frac_l, frac_r = P.deinterleave_out(out)
        dac_slot0, dac_slot1 = self.cal.dac_db[out_range]
        outputs = {"OUT L": P.dac_to_volts(frac_l, out_range, dac_slot1),
                   "OUT R": P.dac_to_volts(frac_r, out_range, dac_slot0)}
        n = len(frac_l)
        adc_l, adc_r = self.cal.adc_db[in_range]
        result = []
        for name, adc_db in (("IN L", adc_l), ("IN R", adc_r)):
            src = self.wiring.get(name)
            if src is None:
                v = np.zeros(n)
            elif src.endswith("±"):               # "OUT L±": both legs into IN+ and IN-, which read twice one leg
                v = 2 * outputs[src[:-1]]
            else:
                v = outputs[src].copy()
            v = v + self.a2 * v ** 2 + self.a3 * v ** 3
            v = np.concatenate([np.zeros(self.latency), v])[:n]
            if self.noise:
                v = v + self.rng.normal(0.0, 10 ** (FLOOR_DBV[in_range] / 20) * np.sqrt((fs / 2) / 19980.0), n)
            if self._risky_switch_at is not None:
                k = int((self._risky_switch_at + 1.0 - started) * fs)   # the burst lands about 1 s after the change
                if 0 <= k < n:
                    v[k:k + 2048] += 0.0891 * np.sin(2 * np.pi * 300 * np.arange(len(v[k:k + 2048])) / fs)
            result.append(P.volts_to_adc(v, in_range, adc_db))
        return P.interleave_in(result[0], result[1])

    # -- for tests ------------------------------------------------------------------------------------------------------
    def unplug_during_next_stream(self) -> None:
        self.unplug_after_streams = self.streams
