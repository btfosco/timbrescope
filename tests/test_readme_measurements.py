"""The README's "What it measures" lists every measurement page of the program.

The section is the first thing a newcomer reads about what the program does, so a page that is missing there is taken
not to exist. The titles are the program's own (app.settings.TITLES); no analyzer, no window, no sound."""
from pathlib import Path

from app import settings as ST

ROOT = Path(__file__).resolve().parents[1]


def _section() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    start = text.index("## What it measures")
    return text[start:text.index("\n## ", start + 1)]


def test_every_measurement_page_is_named_in_what_it_measures():
    section = _section()
    assert set(ST.TITLES) == set(ST.MEASUREMENTS)                      # the list this test goes by is the whole list
    missing = [title for title in ST.TITLES.values() if "| " + title + " |" not in section]
    assert not missing, "README.md, What it measures, has no row for: " + ", ".join(missing)


def test_the_counts_the_section_gives_are_the_program_s():
    section = _section()
    dac = [m for m in ST.MEASUREMENTS if m in ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse")]
    assert len(ST.MEASUREMENTS) - len(dac) == 16 and len(dac) == 6
    assert "sixteen for analogue devices, six more for DACs" in section
