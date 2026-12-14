"""The limits by the project's kind of device, in the window (0.27.0): the page's limit row says the kind's default
where the limit differs from it, with the panels' Defaults control to put it back; nothing more where it stands at it.
In Manual mode the default is the program's own. The window draws what the app works out (the state's limitDefaults),
never a copy of the rule. The window's scripts run as tests/test_window_js.py runs them."""
import html
import re

import pytest

pytest.importorskip("matplotlib")

from test_window_js import app, run  # noqa: E402,F401  (skips off macOS)


def _row(h):
    m = re.search(r'<div class="hrow own-limit-default">(.*?)</div>', h, re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip() if m else None, m.group(0) if m else ""


def test_a_limit_away_from_its_kind_s_default_says_it_and_offers_defaults(app):
    c, ctl, tmp = app
    c.new_project("Valve", dut="device", kind="line-valve")
    c.set(limits={"on": True})
    h = html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'thd'; return QA.pages.moreLimits('thd');"))
    assert _row(h)[0] is None                                       # at its default: nothing said
    c.set(limits={"thd": -60.0})
    h = html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'thd'; return QA.pages.moreLimits('thd');"))
    words, el = _row(h)
    assert words.startswith("Default for Line stage, valve: −46.0 dB") and words.endswith("Defaults"), words
    assert 'class="panel-defaults" data-act="panel-defaults" data-keys="limits.thd"' in el
    # the response tolerance, three places as its field
    c.set(limits={"fr": 0.25})
    words = _row(html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'fr'; return QA.pages.moreLimits('fr');")))[0]
    assert words.startswith("Default for Line stage, valve: 0.500 dB"), words
    # Manual mode: the program's own default
    c.new_project("Manual", dut="device", kind="")
    c.set(limits={"on": True, "thd": -60.0})
    words = _row(html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'thd'; return QA.pages.moreLimits('thd');")))[0]
    assert words.startswith("Default for Manual mode: −100.0 dB"), words


def test_an_s_n_floor_with_no_default_in_its_metric_offers_none(app):
    """(A3) graded by the S/N in Manual mode: no default belongs to that metric, so no "Default for" line, whatever the
    floor; under the level, the program's −110 dBV."""
    c, ctl, tmp = app
    c.new_project("Manual", dut="device", kind="")
    c.set(noise={"grade": "S/N against the reference"}, limits={"on": True, "noise": 70.0})
    h = html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'noise'; return QA.pages.moreLimits('noise');"))
    assert _row(h)[0] is None
    c.set(noise={"grade": "Level"}, limits={"noise": -100.0})
    words = _row(html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'noise'; return QA.pages.moreLimits('noise');")))[0]
    assert words.startswith("Default for Manual mode: −110.0 dBV"), words

