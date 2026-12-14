"""What a screen reader and the keyboard meet in the window, measured where it is drawn (tests/a11y_tree.py: Chrome's own
accessibility tree and the keyboard's path, pressing Tab from the top of the page), over the two projects of the layout
test (a converter fed test files played by this computer, and the simulated power amplifier), each page with its run
on show and empty, in each of the four arrangements, and the states a person meets: the checks opened, a card's
Detail, an (i), the Guide, the report dialog, the hookup check, a menu, a run in progress, the other pages, the
Sequence editor, runs side by side, the limits editor with a rule.

Every kind of finding is held at zero, but for the findings ALLOWED names, each with why. The list only gets shorter."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import a11y_tree as T  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser

# (kind of finding, a pattern the finding's words match, why it stands)
ALLOWED: list = []
# the findings each kind may still have, over every state of a project, until it is brought to nought: these only go
# down
# (what 0.27.0 had, before the pass: an 182 unnamed, 186 names on different things, 2963 units and hints untied, 140
# pictures, 1 table, 1 outline, 10 unreachable, 612 stops on nothing, 2485 stops out of order, 658 outside a dialog;
# dc 166, 82, 1010, 124, 15, 1, 1 landmark, 10, 389, 1617, 382)
CEILING = {kind: {k: 0 for k in T.KINDS} for kind in ("an", "dc")}
CEILING["an"].update({"unnamed": 182, "samename": 186, "untied": 2963, "noalt": 140, "tables": 1, "headings": 1, "unreachable": 10,
                      "deadstops": 612, "order": 2485, "modal": 658})
CEILING["dc"].update({"unnamed": 166, "samename": 82, "untied": 1010, "noalt": 124, "tables": 15, "headings": 1, "landmarks": 1,
                      "unreachable": 10, "deadstops": 389, "order": 1617, "modal": 382})


def allowed(kind: str, finding: str) -> bool:
    return any(k == kind and re.search(p, finding) for k, p, _ in ALLOWED)


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


@pytest.fixture(scope="module", params=["an", "dc"])
def served(request, tmp_path_factory):
    ctl, srv, runs, empty, path = T.serve(tmp_path_factory.mktemp("a11y-" + request.param), request.param)
    yield request.param, ctl, srv, runs, empty, path
    ctl.shutdown()
    srv.stop()


_SEEN: dict = {}


def _measure(browser, served):
    kind, ctl, srv, runs, empty, path = served
    if kind in _SEEN:
        return _SEEN[kind]
    states = T.page_states(kind, runs)
    got = []
    for i in range(0, len(states), 8):
        got += T.measure(browser.run, srv.url + "/", states[i:i + 8])
    ctl.open_project(empty)
    try:
        states = T.page_states(kind, runs, empty=True)
        for i in range(0, len(states), 8):
            got += T.measure(browser.run, srv.url + "/", states[i:i + 8])
    finally:
        ctl.open_project(path)
    _SEEN[kind] = got
    return got


def test_the_measure_reads_the_tree_and_walks_the_keyboard(browser, served):
    """Each state drawn as asked (what it opens, opened), its keyboard walked to the end and its tree read."""
    got = _measure(browser, served)
    assert got and all(g["stops"] for g in got), [(g["page"], g["state"]) for g in got if not g["stops"]]
    assert all(all(g.get("opened") or [True]) for g in got), [(g["page"], g["state"], g["opened"]) for g in got if not all(g.get("opened") or [True])]
    assert all(g["title"] for g in got)


_TOTAL: dict = {}


def test_no_finding_but_those_allowed(browser, served):
    """Every kind of finding over every state of the project, less those ALLOWED names, within its CEILING (nought,
    for every kind brought there)."""
    kind = served[0]
    got = _measure(browser, served)
    left = {k: [] for k in T.KINDS}
    for g in got:
        for k in T.KINDS:
            left[k] += [f"{g['page']} ({g['state']}): {x}" for x in g["found"].get(k, []) if not allowed(k, x)]
    _TOTAL[kind] = {k: len(v) for k, v in left.items()}
    over = {k: (len(v), CEILING[kind][k], v[:12]) for k, v in left.items() if len(v) > CEILING[kind][k]}
    assert not over, "\n".join(f"{k}: {n} over {c}:\n  " + "\n  ".join(x) for k, (n, c, x) in over.items())


def test_every_allowed_finding_still_occurs(browser, served):
    """An entry of ALLOWED that no longer matches anything is taken off the list."""
    got = _measure(browser, served)
    if served[0] != "dc":
        return
    seen = set()
    for g in list(_SEEN.get("an", [])) + got:
        for k in T.KINDS:
            for x in g["found"].get(k, []):
                for i, (kk, p, _) in enumerate(ALLOWED):
                    if kk == k and re.search(p, x):
                        seen.add(i)
    assert seen == set(range(len(ALLOWED))), [ALLOWED[i] for i in range(len(ALLOWED)) if i not in seen]
