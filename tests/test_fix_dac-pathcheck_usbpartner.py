"""A line on a multiple of the USB frame rate fails the rate check only with the partner a resampler puts beside it
[design 6.2, "Rate"; design 8.3].

At 44.1 kHz the rate-check tone is 22 kHz and its image, where the DAC runs at the signal's rate, 22.1 kHz; the places
where a converter at 48 or 96 kHz puts an image of the tone (26, 70, 74 kHz) are whole multiples of 1 kHz, where USB
frame-rate lines stand, on a third clock [design 8.3]. A path that resampled and kept the 22.1 kHz image puts that
image, too, through the converter at the other rate: beside 26 kHz there is a line at 48 kHz less 22.1 kHz, in the
ratio of the image to the tone. A lone line at 26 kHz without it (a single USB line, or one tooth of the comb standing
over the others) is no proof of resampling: "cannot tell", naming it, never "failed". A path that resampled still
fails, also beside strong USB lines at the multiples either side. Parts are built with tests/test_dac_pathcheck.py's
helpers."""
from __future__ import annotations

import importlib
import math

import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.sim.faults import fault
from test_dac_pathcheck import FS_HI, _make, _part, _tone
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


@pytest.fixture(scope="module")
def at_44k():
    return (_part("ratecheck", _make("ratecheck", rate=44100), fs=FS_HI, seconds=0.5),
            _part("t20", _tone(-20.0, rate=44100), fs=FS_HI, seconds=0.5))


@pytest.mark.parametrize("db", (30.0, 80.0))
def test_a_lone_usb_line_at_another_rates_image_place_is_cannot_tell(at_44k, db):
    # 30 dB over the noise: under the image at 22.1 kHz; 80 dB: over it
    rc, ref = at_44k
    assert PC.rate(rc, ref).word == "confirmed"
    pc = PC.rate(_plus_line(rc, 26000.0, _over_noise(rc, 26000.0, db)), ref)
    assert pc.word == "cannot tell", pc.detail
    assert "26 kHz" in pc.detail and "USB frame rate" in pc.detail, pc.detail


def test_one_tooth_of_the_comb_standing_over_the_others_is_cannot_tell(at_44k):
    rc, ref = at_44k
    comb = rc
    for m in range(23000, 43001, 1000):
        comb = _plus_line(comb, float(m), _over_noise(rc, float(m), 20.0 if m != 26000 else 40.0))
    pc = PC.rate(comb, ref)
    assert pc.word == "cannot tell", pc.detail
    assert "26 kHz" in pc.detail and "USB frame rate" in pc.detail, pc.detail


def _wide_resampled():
    wide = [fault("resample", from_rate=44100, to_rate=48000, pass_edge=0.95, stop_edge=1.05)]
    return (_part("ratecheck", _make("ratecheck", rate=44100), faults=wide, fs=FS_HI, seconds=0.5),
            _part("t20", _tone(-20.0, rate=44100), faults=wide, fs=FS_HI, seconds=0.5))


def test_a_resampled_image_beside_strong_usb_lines_still_fails():
    # the image at 26 kHz, about 52 dB over the noise, with USB lines at 25 and 27 kHz 13 dB over it
    rc, ref = _wide_resampled()
    assert PC.rate(rc, ref).word == "failed"
    v = PC._Rec(rc, "L").amp(26000.0) * 10.0 ** (13.0 / 20.0)
    pc = PC.rate(_plus_line(_plus_line(rc, 25000.0, v), 27000.0, v), ref)
    assert pc.word == "failed", pc.detail
    assert abs(pc.figures["displacedHz"] - (48000.0 - pc.figures["toneHz"])) < 1.0, pc.figures


def test_the_excluded_comb_line_is_not_said_to_stand_no_higher(at_44k):
    # a tooth 6 dB over the teeth beside it is still the comb's, and the words say how far it may stand over them
    rc, ref = at_44k
    comb = rc
    for m in range(23000, 43001, 1000):
        comb = _plus_line(comb, float(m), _over_noise(rc, float(m), 30.0 if m != 26000 else 36.0))
    pc = PC.rate(comb, ref)
    assert pc.word == "confirmed", pc.detail
    assert "no higher" not in pc.detail, pc.detail
