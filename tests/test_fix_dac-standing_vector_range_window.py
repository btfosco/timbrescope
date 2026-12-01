"""The window's tiles print the range beside a verified harmonic as the record does, and a bound with no lower end
(tiles.js QA.dacStanding against app.dacviews.cell) [design 11.2]. Simulated analyzer only."""
import math

import pytest

from dac import standing as S
from dac.model import Reading

pytest.importorskip("matplotlib")
from test_dac_window_pages import app, _made, _rd, _tiles_against_cells, _native_dir  # noqa: E402,F401

RULE = 20.0 * math.log10(3.0)


def _judged(margin, value=-100.0):
    return S.judged(Reading(key="h3", label="Harmonic 3", value=value, unit="dBc", channel="L"), value - margin,
                    kind="harmonic", ranged=True).to_json()


def test_the_window_s_tiles_print_the_range_and_the_bound_as_the_record_does(app):
    c, ctl, tmp = app
    rs = []
    for i, m in enumerate((RULE + 1e-6, 15.0, 20.0)):
        r = _judged(m)
        rs.append(_rd(f"h{i + 2}", r["value"], "dBc", "verified", "L",
                      **({"vectorRange": r["vectorRange"]} if "vectorRange" in r else {})))
    b = _judged(-5.0)
    rs.append(_rd("h6", b["value"], "dBc", "bound", "L", bound="<", interval=b["interval"]))
    rows = {(k, ch): row for k, ch, row in _tiles_against_cells(c, ctl, tmp, _made(rs))}
    assert rows[("h2", "L")]["sub"] == "verified; between −104 and −97.5 dBc"
    assert rows[("h3", "L")]["sub"] == "verified; between −102 and −98.5 dBc"
    assert rows[("h4", "L")]["sub"] == "verified"
    assert rows[("h6", "L")]["sub"] == "a bound"
