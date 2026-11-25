"""What the AES17-2020 notch removes outright (the tone's lobe and a bin) is part of its combined response, and
[AES17 5.2.8] sets the combined Q, centre over the width between the -3 dB points, at 1.2 or more. Where that cut is
wider than such a notch allows (a tone a few bins up: 20.5 Hz at 16,384 points through Hann, ±8.79 Hz removed, a
combined Q of 1.17), the reading says it departs from the standard's notch. The hum warning is given for the width
really removed, and a line outside it is weighted by the notch, which the warning then says."""
import json
import pathlib

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS = 48000


def _tone(n, k):
    j = np.arange(n)
    x = np.sqrt(2) * np.cos(2 * np.pi * k * j / n) + np.random.default_rng(1).normal(0.0, 1e-7, n)
    return M.spectrum(x, FS, "hann")


def _combined_q(f0, cut, q):
    # independent: the second-order notch's -3 dB points, f0 (sqrt(1 + 1/4q^2) -+ 1/2q), widened to the cut's edges
    a = np.sqrt(1 + 1 / (4 * q * q))
    lo, hi = min(f0 * (a - 1 / (2 * q)), f0 - cut), max(f0 * (a + 1 / (2 * q)), f0 + cut)
    return f0 / (hi - lo)


def test_a_cut_wider_than_the_standard_allows_is_a_departure():
    sp = _tone(16384, 7)
    f0 = 7 * sp.bin_hz
    r = M.analyse_tone_spectrum(sp, f0, 10.0, 20000.0, notch_width="aes17")
    assert r.notch_hz == pytest.approx(3 * sp.bin_hz)
    assert _combined_q(f0, r.notch_hz, 3.0) < 1.2
    assert "depart" in r.notch_words and "5.2.8" in r.notch_words


def test_a_narrow_cut_keeps_the_standard_name():
    sp = _tone(65536, 1365)
    f0 = 1365 * sp.bin_hz
    r = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, notch_width="aes17")
    assert _combined_q(f0, r.notch_hz, 3.0) == pytest.approx(3.0, abs=1e-9)
    assert "depart" not in r.notch_words and "AES17-2020" in r.notch_words


def _hum_run(freq, notch):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=5, hum=[(120.0, 1e-3)])
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -20.0, "fft": 65536, "range": 0, "xtalk": "Off",
                                                  "freq": freq, "notch": notch}})
    r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(q, s)), s)
    return [c["text"] for c in r["checks"]]


def test_hum_outside_the_cut_is_said_to_be_weighted_not_removed():
    texts = _hum_run(125.0, "AES17-2020, second-order")
    assert not any("taken out with the tone" in t for t in texts), texts
    assert any("120 Hz" in t and "dB down" in t for t in texts), texts


def test_hum_inside_the_cut_is_still_said_to_be_removed():
    texts = _hum_run(121.0, "AES17-2020, second-order")
    assert any("taken out with the tone" in t for t in texts), texts


def test_the_ten_hertz_notch_keeps_its_warning():
    texts = _hum_run(125.0, "±10 Hz (QA40x)")
    assert any("taken out with the tone" in t for t in texts), texts


def test_the_help_says_what_the_cut_removes_and_when_it_departs():
    help_ = json.loads((pathlib.Path(E.__file__).parent / "ui" / "help.json").read_text())
    para = next(p for p in help_["topics"]["thdn"]["paras"] if p.startswith("THD+N notch"))
    assert "departs" in para and "inside that lobe" in para
