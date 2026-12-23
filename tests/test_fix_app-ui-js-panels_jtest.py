"""The J-test page's word-length line describes the pattern that is played: the word is never longer than the
stream's (app.dacsource._jtest_plans takes the shorter of the two), so 24 bits asked on a 16-bit stream plays the
16-bit form, an adaptation, and the line says so [design 5.3, 10.2 X14, 12.7]."""
import json
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots
if sys.platform != "darwin" or not shutil.which("osascript"):
    pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)", allow_module_level=True)

from app import dacsource as DS                      # noqa: E402
from app.client import Client                        # noqa: E402
from app.controller import Controller                # noqa: E402
from app.server import AppServer                     # noqa: E402
from app.store import Store                          # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_window_js import window_js                 # noqa: E402


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("J-test line", dut="none")
    c.connect()
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def _played(stream_bits, asked):
    P = DS._Pcm(rate=48000, bits=stream_bits, dither="tpdf", seed=1, acquisition_s=1.0, l1=0.0, edge=20000.0)
    return [p for p in DS._jtest_plans(P, {}, {"jtest": {"bits": asked}}) if p.name == "jtest"][0].spec.bits


def _line(c, ctl, tmp, stream_bits, asked):
    c.set(dac={"source": "Audio device", "format": "PCM", "bits": stream_bits}, jtest={"bits": asked})
    return window_js(tmp, "QA.S.server.view.page = 'jtest'; return QA.panels('jtest');", ctl.state(), c.schema())


def test_24_bits_asked_on_a_16_bit_stream_is_described_as_the_16_bit_adaptation(app):
    c, ctl, tmp = app
    assert _played(16, 24) == 16                                          # what the program plays
    page = _line(c, ctl, tmp, 16, 24)
    assert "⚠ 24 bits asked on a 16-bit stream: the 16-bit form is played, an adaptation of the 24-bit test, noted with the result." in page, page
    assert "The J-test as defined: 24 bits." not in page, page
    # on a 24-bit stream, 24 bits asked is the J-test as defined; 16 asked is the adaptation, as the setting's topic says
    assert _played(24, 24) == 24 and _played(24, 16) == 16
    assert "The J-test as defined: 24 bits." in _line(c, ctl, tmp, 24, 24)
    p16 = _line(c, ctl, tmp, 24, 16)
    assert "⚠ Made at 16 bits: an adaptation of the 24-bit test" in p16 and "The J-test as defined" not in p16
    topic = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["jtest_bits"]["paras"][0]
    assert "is defined at 24 bits" in topic and "16 bits is made too and labelled as an adaptation" in topic
