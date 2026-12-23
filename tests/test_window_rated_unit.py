"""The Project page's rated output in the unit the project keeps: W, mW (a headphone amplifier's) or V (decision W-36),
drawn by the window's own code run outside the window (see test_window_js)."""
import re

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_window_js import app, run  # noqa: E402,F401  (the demo server and the window's scripts, as the window tests have them)


def test_the_project_page_shows_and_offers_the_rating_s_own_unit(app):
    c, ctl, tmp = app
    c.new_project("Phones", dut="device", kind="headphone-solid", rated=100.0)
    assert ctl.get_settings()["session"]["ratedUnit"] == "mW"
    page = run(tmp, c, ctl, "return QA.panels('session');")
    row = page[page.index("DUT rated output"):page.index("DUT rated output unit")]
    assert re.search(r">\s*mW\s*<", row) and not re.search(r">\s*W\s*<", row)                  # not "W" beside a milliwatt rating
    assert "⚠ Milliwatts need the load above: name it, or give the rating in volts." in row       # no load named: said, as for watts
    seg = page[page.index("DUT rated output unit"):]
    assert all(f">{u}<" in seg[:2000] for u in ("W", "mW", "V"))                                 # each unit offered
    c.edit_project(load=32.0)
    row = run(tmp, c, ctl, "return QA.panels('session');")
    row = row[row.index("DUT rated output"):row.index("DUT rated output unit")]
    assert "need the load above" not in row
