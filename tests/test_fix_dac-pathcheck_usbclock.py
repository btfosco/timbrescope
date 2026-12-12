"""A USB frame-rate comb on its own clock, or lines at the 8 kHz frame rate's multiples alone, is not taken for a
resampled image [design 8.3; design 6.2, "Rate"].

[design 8.3]: noise at the USB frame rates, 1 kHz and 8 kHz, is on a third clock, not the DAC's. The rate check read
the comb only at exact multiples of 1 kHz on the DAC's own time, and set aside only a few hertz round each. A host
clock 50 ppm off the DAC's puts the comb's teeth 3.5 Hz off at 70 kHz, past that, so a tooth 20 dB over its noise was
found as a line "where no converter at the signal's rate puts one" and a clean path read "cannot tell". Lines at
multiples of 8 kHz alone (32, 40, ... 80 kHz) each stand over the empty multiples of 1 kHz beside them, so they were
never taken for the comb either. The comb is now read within USB_CLOCK_PPM of each multiple, and the 8 kHz multiples
against those 8 kHz either side.

The controls: a path that resampled still fails beside such a comb, and a lone line off any multiple still keeps the
check from "confirmed". Records of 1.4 s at 192 kHz, the default capture [design 7.1]; parts are built with
tests/test_dac_pathcheck.py's helpers."""
from __future__ import annotations

import importlib
import math

import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.sim.faults import fault
from test_dac_pathcheck import FS_DEFAULT, FS_HI, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402

_plus_line = importlib.import_module("test_fix_dac-pathcheck_rate")._plus_line


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _over_noise(part, hz, db):
    """The peak volts of a line standing `db` over the mean noise of its bin at hz on part's left channel."""
    return math.sqrt(PC._Rec(part, "L").noise(hz)) * 10.0 ** (db / 20.0)


def _with_lines(part, hzs, ppm, db=20.0):
    """part with a line `db` over its noise at each of hzs, on a clock ppm off the DAC's."""
    for m in hzs:
        part = _plus_line(part, m * (1.0 + ppm * 1e-6), _over_noise(part, m, db))
    return part


@pytest.fixture(scope="module", params=(48000, 44100))
def clean(request):
    rate = request.param
    return (_part("ratecheck", _make("ratecheck", rate=rate), fs=FS_DEFAULT, seconds=1.4),
            _part("t20", _tone(-20.0, rate=rate), fs=FS_DEFAULT, seconds=1.4))


@pytest.mark.parametrize("ppm", (50.0, -50.0, 100.0))
def test_a_usb_comb_on_its_own_clock_leaves_a_clean_path_confirmed(clean, ppm):
    rc, ref = clean
    assert PC.rate(rc, ref).word == "confirmed"
    pc = PC.rate(_with_lines(rc, range(25000, 86001, 1000), ppm), ref)
    assert pc.word == "confirmed", pc.detail
    assert "elsewhereHz" not in pc.figures and "usbLineHz" not in pc.figures, pc.figures


@pytest.mark.parametrize("ppm", (0.0, 50.0))
def test_lines_at_the_8k_frame_rates_multiples_alone_leave_a_clean_path_confirmed(clean, ppm):
    rc, ref = clean
    pc = PC.rate(_with_lines(rc, range(32000, 80001, 8000), ppm), ref)
    assert pc.word == "confirmed", pc.detail
    assert "elsewhereHz" not in pc.figures and "usbLineHz" not in pc.figures, pc.figures


# the controls: what the comb does not hide [design 6.2]

def test_a_lone_line_off_the_multiples_beside_the_comb_still_keeps_it_from_confirmed(clean):
    rc, ref = clean
    p = _with_lines(rc, range(25000, 86001, 1000), 50.0)
    pc = PC.rate(_plus_line(p, 50496.0, _over_noise(rc, 50496.0, 30.0)), ref)
    assert pc.word == "cannot tell", pc.detail
    assert abs(pc.figures["elsewhereHz"] - 50496.0) < 3.0, pc.figures


def test_a_resampled_path_beside_a_comb_on_its_own_clock_still_fails():
    wide = [fault("resample", from_rate=44100, to_rate=48000, pass_edge=0.95, stop_edge=1.05)]
    rc = _part("ratecheck", _make("ratecheck", rate=44100), faults=wide, fs=FS_HI, seconds=0.5)
    ref = _part("t20", _tone(-20.0, rate=44100), faults=wide, fs=FS_HI, seconds=0.5)
    assert PC.rate(rc, ref).word == "failed"
    pc = PC.rate(_with_lines(rc, [m for m in range(23000, 43001, 1000) if m != 26000], 100.0), ref)
    assert pc.word == "failed", pc.detail
