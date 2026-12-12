"""The window's row for the wait for the input to settle, as the DAC page draws it (QA.panels('dac')): shown for an
audio device and for test files of PCM this computer plays; not for files the person plays, which are written and read
without the wait (app.dacsource.files_settle_s), and not for DSD test files."""
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import app, window_js        # noqa: E402,F401  (app: the fixture)

ROW = "Wait for the input to settle"


def _panels(c, ctl, tmp, **dac):
    c.set(dac=dac)
    return html.unescape(window_js(tmp, "return QA.panels('dac');", ctl.state(), c.schema()))


def test_the_row_is_drawn_where_the_wait_acts_and_nowhere_else(app):
    c, ctl, tmp = app
    mine = _panels(c, ctl, tmp, source="Test files", player="This computer", format="PCM", settleS=2)
    assert ROW in mine and "each file is longer to match" in mine
    assert ROW not in _panels(c, ctl, tmp, source="Test files", player="I play them", format="PCM")
    assert ROW not in _panels(c, ctl, tmp, source="Test files", player="This computer", format="DSD")
    assert ROW not in _panels(c, ctl, tmp, source="Analyzer outputs", format="PCM")
