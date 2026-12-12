"""The rate check does not take lines the DAC's own path makes, or a USB frame-rate comb, for a resampled image
[design 6.2, "Rate"; design 8.3].

At 44.1 kHz the rate-check tone is 22 kHz, and the places where a converter at 48 or 96 kHz puts its image (26, 70 and
74 kHz) are whole multiples of 1 kHz, where a USB frame-rate comb stands [design 8.3]: such a comb is not the DAC's and
does not fail the check. A resampled image there stands alone, over the multiples beside it, and still fails it.

At 48 kHz the tone and its first image, both in the filter's transition band, give a second-order product at the rate
itself (48 kHz), and fourth-order ones at 47.8 and 48.2 kHz: an analogue stage's distortion, beside a correct image, is
not a resampled path. A lone line where neither the DAC nor a converter at another rate puts one still keeps the check
from confirmed. Parts are built with tests/test_dac_pathcheck.py's helpers."""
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


@pytest.fixture(scope="module")
def at_44k():
    return (_part("ratecheck", _make("ratecheck", rate=44100), fs=FS_HI, seconds=0.5),
            _part("t20", _tone(-20.0, rate=44100), fs=FS_HI, seconds=0.5))


@pytest.fixture(scope="module")
def at_48k():
    return (_part("ratecheck", _make("ratecheck"), fs=FS_DEFAULT, seconds=0.5),
            _part("t20", _tone(-20.0), fs=FS_DEFAULT, seconds=0.5))


def test_a_usb_frame_rate_comb_does_not_fail_the_rate_check_at_44k(at_44k):
    rc, ref = at_44k
    assert PC.rate(rc, ref).word == "confirmed"
    v = _over_noise(rc, 26000.0, 30.0)
    comb = rc
    for m in range(23000, 43001, 1000):
        comb = _plus_line(comb, float(m), v)
    pc = PC.rate(comb, ref)
    assert pc.word == "confirmed", pc.detail
    assert any(abs(f - 26000.0) < 2.0 for f in pc.figures["displacedLeftOut"]), pc.figures
    assert "USB frame rate" in pc.detail, pc.detail


def test_a_resampled_image_on_a_usb_multiple_still_fails():
    # the control: 44.1 kHz material resampled to 48 kHz by a resampler with a wide transition, through a slow filter,
    # puts an image at 26 kHz that stands alone, over the multiples of 1 kHz beside it
    wide = [fault("resample", from_rate=44100, to_rate=48000, pass_edge=0.95, stop_edge=1.05)]
    kw = {"filter": "slow"}
    pc = PC.rate(_part("ratecheck", _make("ratecheck", rate=44100), faults=wide, fs=FS_HI, seconds=0.5, dac_kw=kw),
                 _part("t20", _tone(-20.0, rate=44100), faults=wide, fs=FS_HI, seconds=0.5, dac_kw=kw))
    assert pc.word == "failed", pc.detail
    assert abs(pc.figures["displacedHz"] - (48000.0 - pc.figures["toneHz"])) < 1.0, pc.figures


@pytest.mark.parametrize("hz", (48000.0, 47800.0, 48200.0))
def test_a_product_of_the_tone_and_its_image_is_not_a_resampled_image(at_48k, hz):
    rc, ref = at_48k
    assert PC.rate(rc, ref).word == "confirmed"
    # the products sit at k R +- h ft for the tone ft 50 Hz under half the rate: R (h = 0), 4 ft - R and 3 R - 4 ft
    # (h = 4, 200 Hz either side of R)
    ft = float(PC._main_line(rc, "L").freq)
    f = {48000.0: 48000.0, 47800.0: 4 * ft - 48000.0, 48200.0: 3 * 48000.0 - 4 * ft}[hz]
    assert abs(f - hz) < 10.0
    pc = PC.rate(_plus_line(rc, f, _over_noise(rc, f, 25.0)), ref)
    assert pc.word == "confirmed", pc.detail
    assert "elsewhereHz" not in pc.figures, pc.figures


def test_a_lone_line_where_nothing_puts_one_still_keeps_it_from_confirmed(at_48k):
    # the control: a line well over the noise at 50.496 kHz, on no multiple of 1 kHz, at no k R +- h ft and at no
    # other rate's image place, beside the correct image
    rc, ref = at_48k
    pc = PC.rate(_plus_line(rc, 50496.0, _over_noise(rc, 50496.0, 30.0)), ref)
    assert pc.word == "cannot tell", pc.detail
    assert abs(pc.figures["elsewhereHz"] - 50496.0) < 3.0, pc.figures
