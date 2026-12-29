"""With Stacked columns, Level & distortion in continuous mode, held after Stop and before its first run is drawn as version 0.73.0 drew it, in
a rendering browser (tests/browser.py): the same tiles, figures, units, menus, words and markup, hidden and shown the same way, for the live
results and settings of tests/fixtures/make_live_tiles_0730.py, which wrote what that version drew. The one addition is the line Result layout,
first in what Cards opens."""
from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import make_live_tiles_0730 as M  # noqa: E402
from app import present as PR  # noqa: E402
from browser import need_browser  # noqa: E402

pytestmark = need_browser
OLD = json.loads(gzip.decompress((Path(__file__).resolve().parent / "fixtures" / "live_tiles_0730.json.gz").read_bytes()).decode("utf-8"))
LAYOUT = re.compile(r'<div class="cards-choose">.*?</div></div>', re.S)


@pytest.fixture(scope="module")
def drawn():
    # (as the server gives them now: each live result with its presentation, and the cards of a run before the first)
    live = {k: dict(r, present=PR.present("thd", {"results": r, "verdict": None, "runId": None}, "as measured", {})) for k, r in OLD["results"].items()}
    return M.draw(live, PR.analogue_planned("thd"))


def test_the_states_are_those_of_0_73_0(drawn):
    assert OLD["version"] == "0.73.0" and set(OLD["drawn"]) == set(M.CASES) == set(drawn)


@pytest.mark.parametrize("name", list(M.CASES))
def test_level_and_distortion_with_stacked_columns_is_drawn_as_in_0_73_0(drawn, name):
    (html, cls, said, after), was = drawn[name], OLD["drawn"][name]
    editor = "Cards open" in name
    assert ('class="tile' in html) and len(LAYOUT.findall(html)) == int(editor), html[:400]
    if editor:
        assert html.startswith('<div class="cards-choose">')              # (the first line of what Cards opens)
        html, after = LAYOUT.sub("", html), LAYOUT.sub("", after)
    assert [html, cls, said, after] == was
