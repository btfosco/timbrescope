"""Every citation of Gerzon and Craven's Theorem 1 gives the printed page of its statement, p.6 (the proof runs on to
p.7) [Gerzon & Craven 1989, Theorem 1, p.6]."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILES = ("dac/dsd/checks.py", "dac/dsd/ntf.py", "dac/dsd/profiles.py", "tests/test_dac_dsd_reference.py")


def test_every_theorem_1_locator_names_printed_page_6():
    found = []
    for name in FILES:
        text = (ROOT / name).read_text(encoding="utf-8")
        for m in re.finditer(r"Gerzon & Craven 1989, Theorem 1[^,\]]*, (pp?\.[0-9-]+)", text):
            found.append((name, m.group(1)))
    assert len(found) >= 7, found
    for name, loc in found:
        assert loc in ("p.6", "pp.6-7"), (name, loc)
