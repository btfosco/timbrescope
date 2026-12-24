"""S11's lock detail says where each channel's PCM full scale came from, and which channel's was withheld, as path.dop
does: the two hold the decoded tone against the same figure, each channel's own [design 4.4, 10.3 S11; design 6.1,
13.1].

- A pcm:t0 whose right channel's tone is not found withholds the right's full scale; S11 says so for R and does not
  word the tail from L alone.
- With L withheld instead, S11 does not say pcm:t0 was read for both, nor that it could not be read for both.
- Control: an unreadable pcm:t0 (an overloaded capture) still withholds both channels in both checks, alike.

Parts and players are tests/test_fix_dac-pathcheck_dop.py's; the compiled modulator is built in a temporary folder and
the file is skipped without a C compiler."""
import dataclasses
import importlib

from dac.meas import dsd as D
from dac.meas import run as meas_run
from dac.model import MeasInput

_DOP = importlib.import_module("test_fix_dac-pathcheck_dop")
native, streams = _DOP.native, _DOP.streams           # the module's fixtures
Player, _dac, FULL_V = _DOP.Player, _DOP._dac, _DOP.FULL_V


def _inp(parts, **kw):
    return MeasInput(parts=dict(parts), settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}},
                     **kw)


def _parts(streams):
    pl = Player(_dac())
    return {"dsd:t20": pl.part("dsd:t20", streams["dsd:t20"]), "pcm:t0": pl.part("pcm:t0", streams["pcm:t0"])}


def _withhold(monkeypatch, lost):
    """pcm:t0's tone not found on channel `lost`, as on a capture where that channel carries nothing."""
    tone = D._tone

    def fake(part, ch):
        if part.name == "pcm:t0" and ch == lost:
            raise D._Dash("tone not found")
        return tone(part, ch)
    monkeypatch.setattr(D, "_tone", fake)


def test_s11_says_the_right_channels_pcm_full_scale_was_withheld(streams, monkeypatch):
    parts = _parts(streams)
    _withhold(monkeypatch, "R")
    inp = _inp(parts)
    pc, s11 = meas_run("path.dop", inp).checks[0], D.s11_lock(inp).checks[0]
    assert "PCM full scale withheld: R, pcm:t0 could not be read" in pc.detail, pc.detail
    assert s11.figures["channels"]["R"]["fullScaleV"] is None, s11.figures
    assert "PCM full scale withheld: R, pcm:t0 could not be read: tone not found" in s11.detail, s11.detail
    assert "L: PCM full scale read on pcm:t0" in s11.detail, s11.detail


def test_s11_does_not_say_pcm_t0_unread_for_both_when_only_the_left_was(streams, monkeypatch):
    parts = _parts(streams)
    _withhold(monkeypatch, "L")
    s11 = D.s11_lock(_inp(parts)).checks[0]
    assert "PCM full scale withheld: L, pcm:t0 could not be read: tone not found" in s11.detail, s11.detail
    assert "R: PCM full scale read on pcm:t0" in s11.detail, s11.detail
    assert "; pcm:t0 could not be read" not in s11.detail, s11.detail


def test_both_read_is_said_once_and_an_overloaded_pcm_t0_still_withholds_both_alike(streams):
    parts = _parts(streams)
    ok = D.s11_lock(_inp(parts)).checks[0]
    assert "(on dsd:t20; PCM full scale read on pcm:t0, played on the same stream)" in ok.detail, ok.detail
    assert "withheld" not in ok.detail, ok.detail
    clipped = dataclasses.replace(parts["pcm:t0"], capture=dataclasses.replace(parts["pcm:t0"].capture,
                                                                               overloaded=True))
    inp = _inp({"dsd:t20": parts["dsd:t20"], "pcm:t0": clipped}, l2_v=FULL_V, l1_dbfs=0.0)
    pc, s11 = meas_run("path.dop", inp).checks[0], D.s11_lock(inp).checks[0]
    for ch in ("L", "R"):
        assert s11.figures["channels"][ch]["fullScaleV"] is None, s11.figures
    assert pc.word == s11.word == "not shown", (pc.detail, s11.detail)
    assert "PCM full scale withheld: L, pcm:t0 could not be read" in s11.detail, s11.detail
    assert "R, pcm:t0 could not be read" in s11.detail, s11.detail
