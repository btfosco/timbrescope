"""The DAC page's Format rows: an audio device's rates and DoP limit the choices on the audio-device route alone, never
on the test-file route [design 4.3, 12.2]; and the dither hint says the width the planner really dithers at, the DAC's
input word length only where the stream can carry it [AES17 5.1.3; design errata E8]."""
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import app, window_js        # noqa: E402,F401  (app: the fixture)

SLOW = "sim-slow-filter"                          # lists PCM to 192 kHz, no DoP (dac.sim.presets.DEMO_DACS)


def _format(c, ctl, tmp, **dac):
    c.set(dac=dac)
    st = ctl.state()
    return html.unescape(window_js(tmp, "return QA.panels('dac');", st, c.schema())), st


def test_the_format_choices_follow_the_route_both_ways(app):
    c, ctl, tmp = app
    dev, _ = _format(c, ctl, tmp, source="Audio device", device=SLOW, format="PCM", rate=48000)
    assert re.search(r'<option value="384000" disabled>384 kHz \(not offered by ', dev)
    files, st = _format(c, ctl, tmp, source="Test files")
    assert st["settings"]["dac"]["device"] == SLOW          # the device stays set while the files are the route
    assert "not offered" not in files and "disabled>" not in files
    assert re.search(r'<option value="384000">384 kHz</option>', files)
    dsd, _ = _format(c, ctl, tmp, format="DSD")
    assert "not offered" not in dsd and "DSD isn’t sent to this device" not in dsd
    back, _ = _format(c, ctl, tmp, source="Audio device", format="PCM")
    assert re.search(r'<option value="384000" disabled>384 kHz \(not offered by ', back)
    back_dsd, _ = _format(c, ctl, tmp, format="DSD")
    assert "DSD isn’t sent to this device" in back_dsd


def _hint(c, ctl, tmp, bits, input_bits):
    c.set(dac={"source": "Test files", "format": "PCM", "bits": bits, "inputBits": input_bits})
    return html.unescape(window_js(tmp, "return QA.panels('dac');", ctl.state(), c.schema()))


def test_the_dither_hint_says_the_width_the_stream_is_dithered_at(app):
    c, ctl, tmp = app
    over = _hint(c, ctl, tmp, 16, 24)               # the planner dithers at the stream's 16 bits (dacsource._word)
    assert "Dithered at the DAC’s own" not in over
    assert "⚠ AES17 dithers its signals at the DAC’s own word length, but 24 bits don’t fit in the 16-bit stream: they are dithered at the stream’s 16 bits, and the results state the departure." in over
    under = _hint(c, ctl, tmp, 24, 16)              # the planner dithers at the DAC's 16 bits
    assert "Dithered at the DAC’s own 16 bits" in under
    same = _hint(c, ctl, tmp, 24, 24)
    assert "Dithered at the DAC’s own 24 bits" in same
