"""docs/dac-sources.md lists every publication the DAC code names, including those named in prose by author and AES
paper number rather than by a bracketed key, records where each is used, and names the standards and the Kaiser
paper that the code names in words. The 1-bit profiles cite Heeb and others' Table 1 where it is: §2.4, p.3."""
import os
import re
from pathlib import Path

ROOT = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOC = (ROOT / "docs" / "dac-sources.md").read_text(encoding="utf-8")

AES_NUMBER = re.compile(r"\bAES\s+(?:(?:convention\s+)?paper\s+|preprint\s+)?(\d{4})\b")
IEC_NUMBER = re.compile(r"\bIEC ?(\d{4,5}(?:-\d+)*)")

# the first author's name as the code writes it, for each paper the code names by number
ALIASES = {"5692": "Angus", "5845": "Harpe", "5877": "Hawksford", "5396": "Nuijten", "9489": "Heeb",
           "7108": "Perez Gonzalez"}


def _production_files(dirs=("dac", "app", "qa403")):
    for d in dirs:
        for p in sorted((ROOT / d).rglob("*.py")):
            # a comment that runs over lines reads as one sentence
            yield p.relative_to(ROOT).as_posix(), re.sub(r"\n\s*#\s*", " ", p.read_text(encoding="utf-8"))


def _cited_numbers():
    found = {}
    for rel, text in _production_files():
        for m in AES_NUMBER.finditer(text):
            found.setdefault(m.group(1), set()).add(rel)
    return found


def _row(needle):
    rows = [ln for ln in DOC.splitlines() if ln.startswith("| ") and needle in ln]
    assert rows, f"no row of docs/dac-sources.md has {needle}"
    return rows[0]


def test_every_aes_paper_number_the_code_names_is_on_the_sources_page():
    missing = sorted(n for n in _cited_numbers() if n not in DOC)
    assert not missing, missing


def test_each_paper_named_by_number_is_listed_under_its_author_with_the_files_that_use_it():
    cited = _cited_numbers()
    for number, alias in ALIASES.items():
        assert number in cited, number
        row = _row(number)
        assert alias in row, (number, row)
        for rel in cited[number]:
            assert f"`{rel}`" in row, (number, rel, row)


def test_the_perez_gonzalez_row_records_its_uses_in_the_code_not_only_the_tests():
    row = _row("7108")
    assert "`dac/dsd/patterns.py`" in row and "`dac/dsd/checks.py`" in row, row


def test_the_papers_on_the_modulators_put_off_say_so_and_point_at_no_folder():
    for number in ("5845", "5877", "9489"):
        row = _row(number)
        assert "whose building was put off" in row, number
        assert "review-sources" not in row, number        # the page stands on its own: it points at no folder beside it


def test_the_standards_and_kaiser_named_in_words_are_listed():
    words = DOC.split("## Sources named in words", 1)[1]
    named = set()
    for _rel, text in _production_files(("dac",)):
        named |= set(IEC_NUMBER.findall(text))
    assert named, "the DAC code names no IEC standard"
    missing = sorted(n for n in named if f"IEC {n}" not in words)
    assert not missing, missing
    assert "Kaiser" in words and "1974" in words, words


def test_heeb_table_1_is_cited_in_section_2_4():
    text = (ROOT / "dac" / "dsd" / "profiles.py").read_text(encoding="utf-8")
    assert "AES paper 9489, 2016, §2.4, Table 1, p.3" in text
    assert "§2.3, Table 1" not in text
