"""path.dop and S11 hold the decoded DSD tone against the same PCM full scale, each channel's own, and both look at
the run's other DSD tone captures for a moment out of lock [design 4.4, 6.2, 10.3 S11; design 6.1, 13.1].

- A pcm:t0 that can't be read (here an overloaded capture) withholds PCM full scale in both checks; neither stands an
  earlier L2 in for it nor reads the clipped capture, so the two reach the same word.
- A balance moves one channel only: with PCM full scale 2 V on the left and 1 V on the right, the right's decoded tone
  sits 6 dB from either offset of [design 9.2], and S11 does not confirm it on the left's figure.
- A DoP marker lost in a later DSD capture is a burst of hiss there [DoP 1.1 §4]: S11 does not confirm lock.

Parts and players are tests/test_fix_dac-pathcheck_dop.py's; the compiled modulator is built in a temporary folder and
the file is skipped without a C compiler."""
import dataclasses
import importlib
import math

import pytest

from dac.meas import dsd as D
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sim.faults import fault

_DOP = importlib.import_module("test_fix_dac-pathcheck_dop")
native, streams = _DOP.native, _DOP.streams           # the module's fixtures
Player, _dac, CARRIER, FULL_V = _DOP.Player, _DOP._dac, _DOP.CARRIER, _DOP.FULL_V


def _inp(parts, **kw):
    return MeasInput(parts=dict(parts), settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}},
                     **kw)


def _both(inp):
    return meas_run("path.dop", inp).checks[0], D.s11_lock(inp).checks[0]


def test_an_unreadable_pcm_reference_is_withheld_alike_in_both_checks(streams):
    pl = Player(_dac())
    dsd, pcm = pl.part("dsd:t20", streams["dsd:t20"]), pl.part("pcm:t0", streams["pcm:t0"])
    clipped = dataclasses.replace(pcm, capture=dataclasses.replace(pcm.capture, overloaded=True))
    # an earlier device check's L2 at L1 is in the run: it does not stand in for this run's pcm:t0
    pc, s11 = _both(_inp({"dsd:t20": dsd, "pcm:t0": clipped}, l2_v=FULL_V, l1_dbfs=0.0))
    for ch in ("L", "R"):
        assert pc.figures["channels"][ch]["fullScaleV"] is None, pc.figures
        assert s11.figures["channels"][ch]["fullScaleV"] is None, s11.figures
    assert pc.word == s11.word == "not shown", (pc.detail, s11.detail)
    assert "overloaded" in pc.detail, pc.detail
    # the same parts with pcm:t0 read: both confirmed on it
    ok, ok11 = _both(_inp({"dsd:t20": dsd, "pcm:t0": pcm}, l2_v=FULL_V, l1_dbfs=0.0))
    assert ok.word == ok11.word == "confirmed", (ok.detail, ok11.detail)


def test_s11_holds_each_channel_against_its_own_pcm_full_scale(streams):
    pcm = Player(_dac(gains=(0.0, -20.0 * math.log10(2.0)))).part("pcm:t0", streams["pcm:t0"])
    dsd = Player(_dac()).part("dsd:t20", streams["dsd:t20"])
    s11 = D.s11_lock(_inp({"dsd:t20": dsd, "pcm:t0": pcm})).checks[0]
    ch = s11.figures["channels"]
    assert ch["L"]["fullScaleV"] == pytest.approx(2.0, rel=0.01), ch["L"]
    assert ch["R"]["fullScaleV"] == pytest.approx(1.0, rel=0.01), ch["R"]
    assert ch["R"]["toneDbfs"] == pytest.approx(-14.0, abs=0.2), ch["R"]
    assert s11.word != "confirmed", s11.detail


def test_s11_does_not_confirm_lock_lost_in_a_later_dsd_capture(streams):
    pl = Player(_dac())
    at = streams["dsd:t0"].lead // 16 + int(0.2 * CARRIER)
    parts = {"dsd:t20": pl.part("dsd:t20", streams["dsd:t20"]),
             "dsd:t0": pl.part("dsd:t0", streams["dsd:t0"], faults=[fault("lose-dop-marker", at=at)]),
             "pcm:t0": pl.part("pcm:t0", streams["pcm:t0"])}
    s11 = D.s11_lock(_inp(parts)).checks[0]
    assert s11.word == "failed", s11.detail
    assert "dsd:t0" in s11.detail and "lost lock" in s11.detail, s11.detail
    clean = Player(_dac())
    ok = D.s11_lock(_inp({n: clean.part(n, streams[n]) for n in ("dsd:t20", "dsd:t0", "pcm:t0")})).checks[0]
    assert ok.word == "confirmed" and "dsd:t0" in ok.detail, ok.detail
