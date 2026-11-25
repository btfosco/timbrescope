"""The signal library's door cites the headroom signals at the pages of Dunn AN-5 that hold them: the section "Digital
Filter Overshoot and Headroom" starts on printed p. 98 (p. 97 is the full-scale THD+N sweep), as the exact module's
own comments give it [Dunn AN-5 pp. 98-101]."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOOR = (ROOT / "dac" / "signals" / "__init__.py").read_text()
EXACT = (ROOT / "dac" / "signals" / "exact.py").read_text()


def _headroom_ranges(src):
    # every Dunn AN-5 page range cited in a comment line (the text shown to a person is not a comment)
    return {m.replace(" ", "") for line in src.splitlines() if line.lstrip().startswith("#")
            for m in re.findall(r"Dunn AN-5 pp\. ?(\d+-\d+)", line)}


def test_the_door_cites_the_headroom_section_from_its_first_page():
    assert _headroom_ranges(DOOR) == {"98-101"}


def test_the_door_and_the_exact_module_cite_the_same_pages():
    assert _headroom_ranges(DOOR) <= {r for r in _headroom_ranges(EXACT) if r.startswith("98")}
