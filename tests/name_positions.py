"""The names a person meets at a name position, collected from the sources as they stand (since 0.29.0, for
tests/test_name_positions.py): every topic's and guide's title of the Guide (app/ui/help.json), and in the window's
code (app/ui/js/*.js, the self-test aside) every literal heading (`<h2 …><b>…</b>`, `<h3 …>…</h3>`), group head
(`class="char-what">…`, `class="detail-sub">…`, `<b>…</b>` of a box's head), `aria-label="…"`, `data-name="…"` and the
(i)'s label (`QA.infoBtn('topic', '…')`). What it does not reach: a heading or label built from parts at run time
(its literal parts are collected where they stand alone), a choice's or setting's label (the list of names holds
those), Python's table titles and the CSV's `table` values (tests/test_stored_as_main.py holds the CSV)."""
from __future__ import annotations

import json
import re
from pathlib import Path

PATTERNS = [
    re.compile(r"<h2[^>]*>\s*<b[^>]*>([^<$`{}]+)</b>"),
    re.compile(r"<h3[^>]*>([^<$`{}]+)</h3>"),
    re.compile(r"class=\"(?:char-what|detail-sub)\">([^<$`{}]+)<"),
    re.compile(r"class=\"rec-shared\"[^>]*><summary><b>([^<$`{}]+)</b>"),
    re.compile(r"aria-label=\"([^\"$`{}]+)\""),
    # (a choice drawn by the one builder, QA.choice: the name its group or pulldown carries, `aria-label` in what it writes)
    re.compile(r"QA\.choice\(\{[^{}]*?\bname: '((?:[^'\\]|\\.)+)'"),
    re.compile(r"\bactRow\('((?:[^'\\]|\\.)+)'"),
    re.compile(r"(?<![\w.])pick\('(?:[^'\\]|\\.)*', (?:`[^`]*`|'[^']*'), '((?:[^'\\]|\\.)+)'"),
    re.compile(r"data-name=\"([^\"$`{}]+)\""),
    re.compile(r"QA\.(?:infoBtn|sheetInfo)\('\w+', '((?:[^'\\]|\\.)+)'\)"),
]


def collect(root: Path) -> list:
    out = set()
    h = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    for k, t in h["topics"].items():
        if t.get("title"):
            out.add(f"help topic {k}: {t['title']}")
    for k, g in h["guides"].items():
        if g.get("title"):
            out.add(f"help guide {k}: {g['title']}")
    for f in sorted((root / "app" / "ui" / "js").glob("*.js")):
        if f.name == "selftest.js":
            continue
        text = f.read_text(encoding="utf-8")
        for rx in PATTERNS:
            for m in rx.finditer(text):
                t = m.group(1).replace("\\'", "'").strip()
                if t:
                    out.add(f"{f.name}: {t}")
    return sorted(out)


if __name__ == "__main__":                              # made once from 0.28.0's source: python name_positions.py <folder> <out>
    import sys
    Path(sys.argv[2]).write_text(json.dumps(collect(Path(sys.argv[1])), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
