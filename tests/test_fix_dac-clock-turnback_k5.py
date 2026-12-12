"""Check K5 [design 10.4 K5, 8.6, Decision 16, 15.2]: the turned-back method's set-up and the harmonics it is held to
must not be steered by the method it checks.

- Which other lines of the signal are handed to the turned-back method (they set its block length and mark harmonics
  shared) is decided from the frequencies sent and the raw capture, never from the resampling method's levels: a wrong
  level there for a line that is not in the capture leaves the turned-back method's blocks, the harmonics it compares
  and what it reads unchanged.
- A harmonic the resampling method should hold (one of its listed lines) but does not, or holds at a level of zero
  while the raw capture shows it plainly, never leaves the tone "confirmed" on its other harmonics."""
import dataclasses
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_dac_turnback as X                    # noqa: E402  the T27 parts and their helpers
from dac import meas                              # noqa: E402
from dac import thresholds as T                   # noqa: E402
from dac.model import Split                       # noqa: E402
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _t27_part(freq):
    sig = X._sine(freq=freq)
    amp = sig.lines[0].amp
    return X._part("t1", sig, ppm=37.0, a2=X._a2_for(-110.0, amp), a3=X._a3_for(-100.0, amp))


def _with_lines(part, change):
    """The part with only the resampling method's line list changed (change(ch, lfs) -> lfs); the capture and the grid
    are the same objects."""
    sp = part.split
    lines = {ch: change(ch, list(lfs)) for ch, lfs in sp.lines.items()}
    return dataclasses.replace(part, split=Split(method=sp.method, lines=lines, coherent=sp.coherent,
                                                  remainder=sp.remainder))


def _k5(part):
    res = meas.run("turnback.k5_methods", X._inp({"t1": part}))
    X._readable(res)
    return res


def _tone(res, ch="L"):
    (t,) = res.record["methods"]["parts"]["t1"]["channels"][ch]
    return t


# ---- the turned-back method's set-up does not follow the resampling method's levels ------------------------------

@pytest.mark.parametrize("freq", [3996.0, 3998.0])
def test_a_wrong_level_for_a_line_not_in_the_capture_changes_nothing_turned_back(freq):
    # the image of the ninth harmonic about 48 kHz (48000 - 9 f) is a listed line 48 Hz (3996 Hz) or 24 Hz (3998 Hz)
    # above the third harmonic. Nothing is at the ninth harmonic, so nothing is at its image: the resampling method
    # fits noise there. Given a level there as large as the third harmonic's instead, K5 must set up and read the
    # turned-back blocks just as before, with the third harmonic compared both times
    part = _t27_part(freq)
    f = part.sent.lines[0].freq
    image = 48000.0 - 9.0 * f
    h3 = next(lf for lf in part.split.lines["L"] if abs(lf.line.freq - 3.0 * f) <= 1e-6)
    assert any(abs(lf.line.freq - image) <= 1e-6 for lf in part.split.lines["L"])

    def loud_image(ch, lfs):
        return [dataclasses.replace(lf, amp_v=h3.amp_v) if abs(lf.line.freq - image) <= 1e-6 else lf for lf in lfs]

    a = _tone(_k5(part))
    b = _tone(_k5(_with_lines(part, loud_image)))
    assert a["turnback"] == b["turnback"], (a["turnback"], b["turnback"])
    ra = next(r for r in a["lines"] if r["h"] == 3)
    rb = next(r for r in b["lines"] if r["h"] == 3)
    assert ra["compared"] and rb["compared"], (ra, rb)
    assert (ra["shared"], ra["turnbackDbc"], ra["overNoiseDb"]) == (rb["shared"], rb["turnbackDbc"], rb["overNoiseDb"])


# ---- a harmonic missing from the resampling method, or at zero, never confirms ------------------------------------

@pytest.fixture(scope="module")
def t27_997():
    return _t27_part(997.0)


def _is_h3(lf, f):
    return abs(lf.line.freq - 3.0 * f) <= 1e-6


def test_the_unchanged_part_confirms_on_both_harmonics(t27_997):
    res = _k5(t27_997)
    assert [c.word for c in res.checks] == ["confirmed"]
    rows = {r["h"]: r for r in _tone(res)["lines"]}
    assert rows[2]["compared"] and rows[3]["compared"]


def test_a_listed_harmonic_missing_from_the_resampling_method_is_cannot_tell(t27_997):
    f = t27_997.sent.lines[0].freq
    res = _k5(_with_lines(t27_997, lambda ch, lfs: [lf for lf in lfs if not _is_h3(lf, f)]))
    (c,) = res.checks
    assert c.word == "cannot tell", c
    assert "harmonic 3" in c.detail and "resampling" in c.detail, c.detail
    for ch in "LR":
        t = _tone(res, ch)
        assert t["word"] == "cannot tell", t
        h3 = next(r for r in t["lines"] if r["h"] == 3)
        assert not h3["compared"] and h3["resamplingDbc"] is None, h3
        # the largest difference is not known with harmonic 3 unread by one method: the second harmonic's small
        # difference is neither the channel's reading nor the part's figure
        r = res.reading("methodsDiff:t1", ch)
        assert r.is_dash and "harmonic 3" in r.reason, r
    assert "largestDiffDb" not in c.figures, c.figures


def test_a_harmonic_at_zero_by_resampling_and_plain_in_the_capture_is_failed(t27_997):
    f = t27_997.sent.lines[0].freq
    res = _k5(_with_lines(t27_997, lambda ch, lfs: [dataclasses.replace(lf, amp_v=0.0) if _is_h3(lf, f) else lf
                                                    for lf in lfs]))
    (c,) = res.checks
    assert c.word == "failed", c
    assert "harmonic 3" in c.detail and "Decision 16" in c.detail, c.detail
    assert "disagree" in res.summary
    for ch in "LR":
        t = _tone(res, ch)
        assert t["word"] == "failed", t
        h3 = next(r for r in t["lines"] if r["h"] == 3)
        assert h3["overNoiseDb"] >= T.METHODS_MIN_OVER_NOISE_DB and not h3["shared"], h3
        # the difference is not a number: the reading is a dash that says why, never a figure
        r = res.reading("methodsDiff:t1", ch)
        assert r.is_dash and "harmonic 3" in r.reason, r
    # nor is the part's largest difference a figure: the second harmonic's small one is not it
    assert "largestDiffDb" not in c.figures, c.figures


# ---- a harmonic the resampling method holds but the turned-back method cannot read is named, not dropped -----------

def test_a_harmonic_at_half_the_capture_rate_is_named_as_not_compared():
    # captured at the DAC's own rate, 48 kHz: the fifth harmonic of 4800 Hz lies at half the capture rate, where the
    # turned-back method reads nothing (its lobe would reach past it), while the resampling method lists a line there.
    # It is not compared, and the record and the words say so rather than leaving it out without a word
    sig = X._sine(freq=4800.0)
    amp = sig.lines[0].amp
    dac = X.SimulatedDac(filter="sharp", ppm=37.0, a2=X._a2_for(-110.0, amp), a3=X._a3_for(-100.0, amp))
    dac.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=X.lines_of(sig), start_s=0.0)
    fs = 48000
    left, right = X.capture(dac, fs, X.START_S, int(1.1 * fs), analyzer_noise_dbv=-116.0)
    cap = X.Capture(fs=fs, left=left, right=right, input_range=18, overloaded=False, spec=sig.spec, digest=sig.digest)
    part = X.RUN.analyse_part("t1", sig, cap)
    f = part.sent.lines[0].freq
    assert any(abs(lf.line.freq - 5.0 * f) <= 1e-6 for lf in part.split.lines["L"])
    res = _k5(part)
    (c,) = res.checks
    for ch in "LR":
        t = _tone(res, ch)
        assert t["turnback"] is not None, t
        h5 = next((r for r in t["lines"] if r["h"] == 5), None)
        assert h5 is not None and not h5["compared"] and h5["turnbackDbc"] is None, (ch, t["lines"])
        assert "half the capture rate" in h5["why"], h5
    assert "harmonic 5" in c.detail.lower() and "half the capture rate" in c.detail, c.detail
