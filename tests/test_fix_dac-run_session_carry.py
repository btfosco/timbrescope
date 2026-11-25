"""The session's clock fit, which a part too weak to time itself is timed by [design 8.5], is carried by the analysis
of a kept run (app.dacanalyse.analyse) by the rule the run itself follows (dac.run.Runner.part): a fit from a part's
own lines is carried unless a line on another clock lay within the record's resolution of a line that timed it (its
analysis "unresolvedHz" [design 8.3]): the line found there could be the other clock's alone. A whole fit with nothing
unresolved is still carried, and a record that slipped or holds a glitch still is not [design 7.3].

A 997 Hz part on a DAC 200 ppm fast, then an 8 kHz tone far under the noise with a -60 dBV line at 8000 Hz on the
analyzer's clock (a USB frame rate [design 8.3]) in every record, then a third part. Simulated analyzer and DAC only."""
import math

import numpy as np
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN

PPM = 200.0


def _with_usb_line(mp, dbv=-60.0, hz=8000.0):
    rec = RUN.Runner._record

    def record(self, n):
        got = rec(self, n)
        fs = float(self.qa.sample_rate)
        k = np.arange(len(got.left))
        line = 10 ** (dbv / 20.0) * math.sqrt(2.0) * np.cos(2 * np.pi * hz * k / fs + 0.7)
        got.left = np.asarray(got.left, float) + line
        got.right = np.asarray(got.right, float) + line
        return got
    mp.setattr(RUN.Runner, "_record", record)


def _sine(freq, level):
    return M.spec("sine", TA.RATE, bits=24, freq=freq, level=level)


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    _with_usb_line(mp)
    b = TA.Bench(tmp_path_factory.mktemp("carry"), fs=48000, ppm=PPM)
    try:
        plans = [RUN.Plan("t1", _sine(997.0, -1.0), seconds=0.5, ranges="one"),
                 RUN.Plan("t8k", _sine(8000.0, -140.0), seconds=1.0, ranges="one"),
                 RUN.Plan("t3", _sine(997.0, -1.0), seconds=0.5, ranges="one")]
        out = TA.make_raw(b, "thd", plans, mains=50.0)
    finally:
        b.close()
        mp.undo()
    return out


def _given(raw, monkeypatch):
    """Each part's name and the fallback fit analyse gave it, and the parts analysed."""
    seen = []
    real = DA._analysed

    def spy(r, entry, fallback, *a, **k):
        seen.append((str(entry.get("name")), fallback))
        return real(r, entry, fallback, *a, **k)
    monkeypatch.setattr(DA, "_analysed", spy)
    DA.clear_cache()
    DA.analyse(raw, TA.settings())
    return dict(seen)


def test_a_fit_unresolved_from_a_usb_line_is_not_carried_to_the_next_part(raw, monkeypatch):
    got = _given(raw, monkeypatch)
    # the 8 kHz part is timed by its own lines, the 8000 Hz line among them unresolved (as the run found it)
    part = DA._analysed(raw, raw.meta["parts"][1], got["t8k"], False, None, "", [], [])[0]
    a = part.capture.meta["analysis"]
    assert a["fit"] == "own" and 8000.0 in a.get("unresolvedHz", []), a
    assert got["t3"] is not None and got["t3"].ppm == pytest.approx(PPM, abs=0.1), got["t3"]


def test_a_resolved_fit_is_still_carried(raw, monkeypatch):
    got = _given(raw, monkeypatch)
    assert got["t1"] is None
    assert got["t8k"] is not None and got["t8k"].ppm == pytest.approx(PPM, abs=0.1), got["t8k"]


def test_an_unsound_first_record_is_still_not_carried(raw, monkeypatch):
    monkeypatch.setattr(DA, "_first_unsound", lambda part: part.name == "t1")
    got = _given(raw, monkeypatch)
    assert got["t8k"] is None, got["t8k"]
