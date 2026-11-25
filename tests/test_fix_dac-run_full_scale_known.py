"""A part whose only sent line is a full-level tone on a USB frame rate is timed by that tone when the session knows the
DAC's full scale [design 7.3, 8.3, 8.5]: the fit (dac.clock.fit.fit_report, full_scale_v) then holds the peak found
there against the level the tone was sent at, takes it for the tone, and the note says the USB line may add to it.
The runner knows the full scale when it is given (the device check's L2 raised by L1, Runner's full_scale_v) or from
an earlier part of the run whose tone it read (dac.pathcheck.full_scale_per_channel). Where it knows neither, such a
tone is set aside as before and the part is taken again between pilots.

The 8 kHz sine at 48 kHz is 8000.3999 Hz on the DAC's grid, over a bin from 8000 Hz on a 3 s reading; a DAC 50 ppm
slow plays it within a hundredth of a bin of 8000 Hz, and every record carries a -60 dBV line at 8000 Hz on the
analyzer's clock. Simulated analyzer and DAC only."""
import math

import numpy as np
import pytest

from dac import run as RUN
from tests.test_dac_run import Bench, _sine

PPM = -50.0
FULL_SCALE_V = 2.0          # the simulated DAC's RMS volts of a full-scale sine (Bench's default)


def with_usb_line(monkeypatch, dbv=-60.0, hz=8000.0):
    """Every record, probes included, gets a line at `hz` on the analyzer's clock (a USB frame rate [design 8.3])."""
    rec = RUN.Runner._record

    def record(self, n):
        got = rec(self, n)
        fs = float(self.qa.sample_rate)
        k = np.arange(len(got.left))
        line = 10 ** (dbv / 20.0) * math.sqrt(2.0) * np.cos(2 * np.pi * hz * k / fs + 0.7)
        got.left = np.asarray(got.left, float) + line
        got.right = np.asarray(got.right, float) + line
        return got
    monkeypatch.setattr(RUN.Runner, "_record", record)


def _eight_k(r):
    return r.part(RUN.Plan("t8k", _sine(8000.0, -1.0), seconds=3.0, ranges="one"))


def _timed_by_its_tone(part):
    a = part.capture.meta["analysis"]
    assert "retakenWithPilots" not in part.capture.meta, part.capture.meta
    assert a["fit"] == "own", a
    assert a["referenceHz"] == pytest.approx(8000.39994, abs=1e-4), a
    assert "USB frame rate" in a.get("note", "") and "8000 Hz" in a["note"], a
    assert part.grid.fit.ppm == pytest.approx(PPM, abs=0.05), part.grid.fit.ppm
    assert part.capture.meta["steady"] is True, part.capture.meta


def test_with_the_full_scale_given_a_lone_8_khz_tone_is_timed_by_itself(state_root, monkeypatch):
    with_usb_line(monkeypatch)
    b = Bench(state_root, ppm=PPM, range_dbv=6)
    try:
        r = b.runner(first_on_top=False, full_scale_v=FULL_SCALE_V)
        part = _eight_k(r)
    finally:
        b.close()
    _timed_by_its_tone(part)


def test_with_the_full_scale_read_from_an_earlier_part_a_lone_8_khz_tone_is_timed_by_itself(state_root, monkeypatch):
    with_usb_line(monkeypatch)
    b = Bench(state_root, ppm=PPM, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        r.part(RUN.Plan("t1", _sine(997.0, -1.0), seconds=0.5, ranges="one"))
        part = _eight_k(r)
    finally:
        b.close()
    _timed_by_its_tone(part)


def test_with_no_full_scale_known_a_lone_8_khz_tone_is_taken_again_between_pilots(state_root, monkeypatch):
    with_usb_line(monkeypatch)
    b = Bench(state_root, ppm=PPM, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        part = _eight_k(r)
    finally:
        b.close()
    assert "retakenWithPilots" in part.capture.meta, part.capture.meta
    assert part.capture.meta["analysis"]["fit"] == "pilots", part.capture.meta["analysis"]


@pytest.fixture(scope="module")
def state_root(tmp_path_factory):
    return tmp_path_factory.mktemp("sinks")
