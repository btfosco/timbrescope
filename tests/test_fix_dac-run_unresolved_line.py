"""A line on another clock within the record's resolution of the line that timed a part [design 8.3] can be all the
fit found there: such a fit times its own part, marked "may include mains", but does not become the session's clock,
which parts that can't time themselves inherit [design 8.4, 8.5]. And a clean tone well resolved from a USB frame rate
is still taken: the search is cut where the record can't tell the two apart, not half way to the other line
[design 8.1, 8.3]. Simulated analyzer and DAC only."""
import math

import numpy as np
import pytest

from dac import model as M
from dac import run as RUN
from dac.clock import fit as F
from dac.signals import make
from tests.test_dac_run import Bench, _sine


def test_a_clean_7993_hz_tone_at_plus_600_ppm_beside_8_khz_is_timed_on_a_long_record():
    """7993 Hz at +600 ppm stands at 7997.80 Hz, past the half-way point to 8000 Hz but some 22 bins of an 10 s record
    clear of it: it is the tone, and it times the clock."""
    fs, ppm, secs = 48000, 600.0, 10.0
    sig = make(M.spec("sine", 48000, freq=7993.0, level=-1.0))
    k = np.arange(int(fs * secs))
    rng = np.random.default_rng(7)
    x = 0.5 * np.cos(2 * np.pi * 7993.0 * (1 + ppm * 1e-6) * k / fs + 0.3)
    x = x + 1e-7 * np.cos(2 * np.pi * 8000.0 * k / fs + 1.1) + 1e-6 * rng.standard_normal(len(k))
    rep = F.fit_report(x, x, fs, 48000, sig.lines)
    assert rep.reference_hz == 7993.0
    assert abs(rep.clock.ppm - ppm) < 1e-3, rep.clock.ppm


def _with_usb_line(monkeypatch, dbv=-60.0, hz=8000.0):
    """Every record gets a line at `hz` on the analyzer's clock (a USB frame rate [design 8.3])."""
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


def test_a_fit_on_a_line_unresolved_from_a_usb_line_is_not_the_sessions_clock(state_root, monkeypatch):
    """A strong 997 Hz part sets the session's clock (+200 ppm); then an 8 kHz tone far under the noise, with the USB
    frame rate's 8 kHz line on the analyzer's clock: the line found at 8 kHz is the USB line alone (0 ppm), within a
    bin of where the tone is looked for. It does not replace the session's clock."""
    _with_usb_line(monkeypatch)
    b = Bench(state_root, ppm=200.0, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        r.part(RUN.Plan("t1", _sine(997.0, -1.0), seconds=0.5, ranges="one"))
        assert r.session_fit is not None and r.session_fit.ppm == pytest.approx(200.0, abs=0.1)
        part = r.part(RUN.Plan("t8k", _sine(8000.0, -140.0, bits=24), seconds=1.0, ranges="one"))
    finally:
        b.close()
    a = part.capture.meta["analysis"]
    assert 8000.0 in a.get("unresolvedHz", []), a
    assert r.session_fit.ppm == pytest.approx(200.0, abs=0.1), r.session_fit.ppm


def test_a_resolved_fit_still_becomes_the_sessions_clock(state_root):
    b = Bench(state_root, ppm=-47.1, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        part = r.part(RUN.Plan("t1", _sine(997.0, -1.0), seconds=0.5, ranges="one"))
    finally:
        b.close()
    assert part.capture.meta["analysis"]["unresolvedHz"] == []
    assert r.session_fit is part.grid.fit


@pytest.fixture(scope="module")
def state_root(tmp_path_factory):
    return tmp_path_factory.mktemp("sinks")
