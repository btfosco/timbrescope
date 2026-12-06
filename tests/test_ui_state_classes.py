"""A changed setting is marked with a class that is also a plain word: "run" (it applies to the next run) or "applied"
(the readings on show already use it). A style rule for some other thing of that name, written without saying what it
styles, paints every changed setting: the Run button's filled blue once sat under a changed menu's dark words."""
from __future__ import annotations

import re
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "app" / "ui"
CSS = re.sub(r"/\*.*?\*/", "", (UI / "app.css").read_text(encoding="utf-8"), flags=re.S)
MARKS = ("run", "applied")


def _rules():
    """Each selector of the sheet with its declarations (a rule inside @media or @container comes out as itself)."""
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS):
        for one in selectors.split(","):
            yield one.strip(), body


def test_no_rule_styles_everything_that_carries_a_changed_setting_s_mark():
    bare = [s for s, _ in _rules() if re.fullmatch(rf"\.({'|'.join(MARKS)})((\.|:)[\w-]+)*", s)]
    assert bare == [], f"say what is styled (button.run, select.run): {bare}"


def test_a_changed_menu_keeps_the_menu_s_own_background_and_words():
    plain = " ".join(body for s, body in _rules() if s == "select")
    assert "background: var(--panel-2)" in plain
    for mark in MARKS:
        bodies = [body for s, body in _rules() if s == f"select.{mark}"]
        assert bodies, mark
        for body in bodies:
            assert "background" not in body, (mark, body)
            assert "color: var(--text)" in body, (mark, body)


def test_the_run_button_is_still_styled_and_only_as_a_button():
    mine = [s for s, body in _rules() if "var(--accent-fill)" in body and re.search(r"\.run\b(?!-)", s)]
    assert mine and all("button" in s for s in mine), mine
    js = "".join(p.read_text(encoding="utf-8") for p in (UI / "js").glob("*.js"))
    tags = set(re.findall(r"<(\w+)[^<>]*\bclass=\"run(?: stop)?\"", js))
    assert tags == {"button"}, tags
