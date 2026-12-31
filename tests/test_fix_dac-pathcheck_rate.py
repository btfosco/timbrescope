"""The rate check says what its tone and image show, and not more [design 6.2, "Rate"].

An image 100 Hz above the rate-check tone is where a converter at the signal's rate puts it; a path that repeats each
48 kHz sample twice into a DAC running at 96 kHz leaves the same image, so the image does not show the converter's own
rate. A tone missing while the reference is present was removed by a filter somewhere in the path: one before the DAC
(here a 48 to 96 kHz resampler whose filter stops below 24 kHz) removes it as well as the DAC's own would. Parts are
built with tests/test_dac_pathcheck.py's helpers; the sample-repeating path is built here."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.clock import coherent as C
from dac.clock import fit as CF
from dac.clock import resample as R
from dac.model import Capture, Part
from dac.sim.dac import SimulatedDac, capture
from dac.sim.faults import fault
from test_dac_pathcheck import FS_DEFAULT, FS_HI, FULL_V, RATE, T0, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _repeated(name, sig, fs=FS_DEFAULT, seconds=0.2):
    """sig's samples each played twice, to a DAC running at twice sig's rate."""
    def frames(s, n):
        a = s // 2
        x = sig.frames(a, (s + n - 1) // 2 + 1 - a).astype(np.int64)
        return x[np.arange(s, s + n) // 2 - a]
    d = SimulatedDac(full_scale_v=FULL_V)
    d.play(rate=2 * sig.spec.rate, bits=sig.spec.bits, frames=frames, lines=(), start_s=0.0)
    left, right = capture(d, fs, T0, int(seconds * fs))
    cap = Capture(fs, left, right, 0, False, sig.spec, sig.digest)
    cf = CF.fit(left, right, fs, sig.spec.rate, sig.lines)
    try:
        grid = R.to_grid(cap, cf, sig.period, sig.spec.rate, kind="pcm")
    except ValueError:
        grid = R.to_grid(cap, cf, 0, sig.spec.rate, kind="pcm")
    try:
        sp = C.split(grid, sig)
    except ValueError:
        sp = None
    return Part(name, sig.spec, sig, cap, grid, sp)


def test_an_image_from_repeated_samples_is_not_called_the_dacs_rate():
    pc = PC.rate(_repeated("ratecheck", _make("ratecheck")), _repeated("t20", _tone(-20.0)))
    assert pc.figures["toneSeen"] and pc.figures["imageSeen"], pc.figures
    assert "the DAC runs at the signal's rate" not in pc.detail, pc.detail
    assert "does not show the converter's own rate" in pc.detail, pc.detail


def test_a_tone_removed_before_the_dac_is_not_put_on_the_dacs_filter():
    before = [fault("resample", from_rate=RATE, to_rate=2 * RATE, pass_edge=0.95, stop_edge=0.99)]
    pc = PC.rate(_part("ratecheck", _make("ratecheck"), faults=before, fs=FS_HI, seconds=0.5),
                 _part("t20", _tone(-20.0), faults=before, fs=FS_HI, seconds=0.5))
    assert pc.word == "cannot tell" and not pc.figures["toneSeen"], pc.detail
    assert "The DAC's filter removes it" not in pc.detail, pc.detail
    assert "or one before it" in pc.detail, pc.detail


# [design 6.2, "Rate"; design 0, rule 2]: a resampler whose filter leaves a wide transition (flat to 0.95 of the lower
# rate's half, stopping from 1.05 of it) keeps part of the tone's own image at 22.1 kHz, so the image "where a converter
# at the signal's rate puts it" is there; the 48 kHz converter after it adds images of its own, at 26.0 kHz (48 kHz less
# the tone) and above. With either DAC filter, that evidence is not set aside: the check does not confirm.
_WIDE = [fault("resample", from_rate=44100, to_rate=48000, pass_edge=0.95, stop_edge=1.05)]


@pytest.mark.parametrize("filt", ("sharp", "slow"))
@pytest.mark.parametrize("fs", (FS_HI, FS_DEFAULT))
def test_a_displaced_image_beside_the_expected_one_is_not_confirmed(filt, fs):
    kw = {"filter": filt}
    pc = PC.rate(_part("ratecheck", _make("ratecheck", rate=44100), faults=_WIDE, fs=fs, seconds=0.5, dac_kw=kw),
                 _part("t20", _tone(-20.0, rate=44100), faults=_WIDE, fs=fs, seconds=0.5, dac_kw=kw))
    assert pc.figures["toneSeen"] and pc.figures["imageSeen"], pc.figures
    assert pc.word in ("failed", "cannot tell"), pc.detail
    assert "no image of a resampled signal was seen" not in pc.detail, pc.detail
    # and the clean path, the same material played at its own rate through the same DAC filter, is still confirmed
    ok = PC.rate(_part("ratecheck", _make("ratecheck", rate=44100), fs=fs, seconds=0.5, dac_kw=kw),
                 _part("t20", _tone(-20.0, rate=44100), fs=fs, seconds=0.5, dac_kw=kw))
    assert ok.word == "confirmed", ok.detail


def test_the_slow_filters_displaced_image_fails_where_it_falls():
    kw = {"filter": "slow"}
    pc = PC.rate(_part("ratecheck", _make("ratecheck", rate=44100), faults=_WIDE, fs=FS_HI, seconds=0.5, dac_kw=kw),
                 _part("t20", _tone(-20.0, rate=44100), faults=_WIDE, fs=FS_HI, seconds=0.5, dac_kw=kw))
    assert pc.word == "failed", pc.detail
    assert abs(pc.figures["displacedHz"] - (48000.0 - pc.figures["toneHz"])) < 1.0, pc.figures


# [design 6.2]: "confirmed" needs every driven channel's evidence. A stereo rate check reads the tone, its images and
# the reference on each channel, the right as well as the left.

def _with_right_of(part, other):
    """part with its right channel (capture and grid) taken from `other`, a part of the same signal."""
    n = min(len(part.grid.left), len(other.grid.left))
    m = min(len(part.capture.left), len(other.capture.left))
    grid = dataclasses.replace(part.grid, left=part.grid.left[:n], right=other.grid.right[:n])
    cap = dataclasses.replace(part.capture, left=part.capture.left[:m], right=other.capture.right[:m])
    return dataclasses.replace(part, capture=cap, grid=grid, split=None)


def test_a_right_channel_with_no_tone_and_no_reference_is_not_confirmed():
    gone = [fault("balance", left_db=0.0, right_db=-200.0)]
    rc = _part("ratecheck", _make("ratecheck"), faults=gone, fs=FS_HI, seconds=0.5)
    ref = _part("t20", _tone(-20.0), faults=gone, fs=FS_HI, seconds=0.5)
    pc = PC.rate(rc, ref)
    assert pc.word == "failed", pc.detail
    assert pc.figures["channels"]["L"]["word"] == "confirmed", pc.figures["channels"]
    assert pc.figures["channels"]["R"]["word"] == "failed", pc.figures["channels"]


def test_a_right_channel_with_its_image_displaced_is_not_confirmed():
    clean = _part("ratecheck", _make("ratecheck", rate=44100), fs=FS_HI, seconds=0.5)
    moved = _part("ratecheck", _make("ratecheck", rate=44100),
                  faults=[fault("resample", from_rate=44100, to_rate=48000)], fs=FS_HI, seconds=0.5)
    ref = _part("t20", _tone(-20.0, rate=44100), fs=FS_HI, seconds=0.5)
    assert PC.rate(clean, ref).word == "confirmed"
    pc = PC.rate(_with_right_of(clean, moved), ref)
    assert pc.word == "failed", pc.detail
    assert pc.figures["channels"]["L"]["word"] == "confirmed", pc.figures["channels"]
    assert pc.figures["channels"]["R"]["word"] == "failed", pc.figures["channels"]
    assert "R:" in pc.detail and "resampled" in pc.detail, pc.detail


# [design 6.2, "Rate"; design 0, rule 2]: a line the search sees well over the noise above half the rate, weaker than the
# expected image and where no converter at any of the program's rates puts one, is not set aside: the check does not
# confirm with the words that no image of a resampled signal was seen, and it names the line. The expected image's own
# skirt (its window's lobe and sidelobes, or an exact record's leakage) is not such a line: the clean path, read on its
# grid or on the raw capture, is still confirmed.

def _plus_line(part, hz, volts):
    """part with a sine of `volts` peak at `hz` added to both channels of its capture and its grid."""
    def add(x, fs):
        return x + volts * np.sin(2.0 * np.pi * hz * np.arange(len(x)) / fs)
    g, c = part.grid, part.capture
    grid = dataclasses.replace(g, left=add(g.left, g.fs), right=add(g.right, g.fs))
    cap = dataclasses.replace(c, left=add(c.left, c.fs), right=add(c.right, c.fs))
    return dataclasses.replace(part, capture=cap, grid=grid, split=None)


def _slow_pair():
    kw = {"filter": "slow"}
    return (_part("ratecheck", _make("ratecheck"), fs=FS_HI, seconds=0.5, dac_kw=kw),
            _part("t20", _tone(-20.0), fs=FS_HI, seconds=0.5, dac_kw=kw))


def test_the_expected_images_skirt_is_not_a_line_seen_elsewhere():
    rc, ref = _slow_pair()
    clean = PC.rate(rc, ref)
    assert clean.word == "confirmed" and "elsewhereHz" not in clean.figures, (clean.detail, clean.figures)
    raw = PC.rate(dataclasses.replace(rc, grid=None, split=None), dataclasses.replace(ref, grid=None, split=None))
    assert raw.word == "confirmed" and "elsewhereHz" not in raw.figures, (raw.detail, raw.figures)


def test_a_weaker_line_seen_elsewhere_is_named_not_confirmed_away():
    rc, ref = _slow_pair()
    # 26.5 kHz: 2.5 kHz over the expected image and clear of every k R' +- the tone of the program's rates; 0.3 mV
    # peak, about 70 dB under the image and far over the analyzer's floor
    pc = PC.rate(_plus_line(rc, 26496.0, 3e-4), ref)
    assert pc.figures["toneSeen"] and pc.figures["imageSeen"], pc.figures
    assert "displaced" not in pc.figures, pc.figures
    assert pc.figures["imageV"] > 100 * pc.figures["elsewhereV"], pc.figures
    assert pc.word in ("cannot tell", "failed"), pc.detail
    assert "no image of a resampled signal was seen" not in pc.detail, pc.detail
    assert abs(pc.figures["elsewhereHz"] - 26496.0) < 3.0, pc.figures
    assert PC._hz(pc.figures["elsewhereHz"]) in pc.detail, pc.detail
