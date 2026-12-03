"""A stereo tile's foot carries no more claim to the standard than its weaker channel earned [design 0, rule 3;
AES17 5.2.11]: a left channel read 12 dB clear of the analyzer's own is named "AES17 6.3.1", a right one only 6 dB clear
is "by the method of AES17 6.3.1"; the tile says the right's, whichever channel comes first, as the report's row does."""
import json
import re

import pytest

pytest.importorskip("matplotlib")
from test_dac_window_pages import app, window, _made, _rd, _native_dir  # noqa: E402,F401
from app import dacviews as DV  # noqa: E402

FULL, METHOD = "AES17 6.3.1", "by the method of AES17 6.3.1"
DEP = "AES17 5.2.11: the analyzer is not shown three times better than this figure (limited by the analyzer)"


def _thdn(channel, margin_db):
    """THD+N read margin_db clear of the analyzer's own −110 dB: 12 dB verified under the full name; 6 dB short of the
    three-times margin, so named by the method with the margin's departure [AES17 5.2.11]."""
    full = margin_db >= 9.54
    named = FULL if full else METHOD
    return _rd("thdn", -110.0 + margin_db, "dB", "verified" if full else "limited by the analyzer", channel,
               label=f"THD+N ({named})", named=named, departures=[] if full else [DEP])


@pytest.mark.parametrize("order", [("L", "R"), ("R", "L")])
@pytest.mark.parametrize("limited", ["L", "R"])
def test_the_tile_s_foot_carries_the_weaker_channel_s_claim(app, order, limited):
    c, ctl, tmp = app
    rs = [_thdn(ch, 6.0 if ch == limited else 12.0) for ch in order]
    res = _made(rs)
    ans = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd');", ctl.state(), c.schema())
    t = next(x for x in ans["tiles"] if x["key"] == "dac_thdn")
    # (changed on purpose: the window names the standard without its clause numbers, and says in words what the weaker
    # channel departed from; the report keeps the clause)
    assert t["foot"].startswith("By the method of AES17 · ") and not re.search(r"AES17 \d", t["foot"]), t["foot"]
    assert "Departs from AES17: the analyzer is not shown three times better than this figure (" + {"L": "left", "R": "right"}[limited] + " channel only)" in t["foot"], t["foot"]
    # the report's row says the same claim
    assert any("by the method of AES17 6.3.1" in r[0] for r in DV.readings_rows(res))
