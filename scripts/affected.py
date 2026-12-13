"""The tests a change needs: the test files to run for what a range of commits touches, and the run of them.

    .venv/bin/python scripts/affected.py [RANGE] [--jobs 2] [--uncommitted] [--list] [--out DIR] [--times DIR]

RANGE is a git range (default main...HEAD: what this branch changed since it left main); --uncommitted adds what is
changed in the working tree and not committed. It says which test files it chose and why, runs them on --jobs workers
(2 by default) with python -m pytest, and ends with one line: AFFECTED PASSED or AFFECTED FAILED, the counts (passed,
failed, skipped), how many test files, the seconds, and "whole check advised" when it is in doubt. Exit status 0 if
passed, 1 otherwise. --list: only the choice, nothing run.

What it costs: with the per-test times a whole check left (scripts/check.py --durations --out DIR, given here as
--times DIR, or the environment's TIMBRESCOPE_CHECK_TIMES), it says before it starts, and again on its last line, how
long the chosen files are expected to take on --jobs workers (their test time over the workers: the least it can take)
and how long the whole suite takes on 8. A change to shared code often chooses half the suite or more: then the whole
check on 8 jobs (scripts/check.py) can be the shorter way, and it is the release check besides.

How it chooses, in this order (each rule adds; none takes away):
  1. touched: every test file (tests/test_*.py) the range touches.
  2. named: every test file that imports or names something the range touches, found by reading tests/ (nothing kept
     by hand): a module of the program (app.engine, "from app import engine", engine.py), a file by its path or name
     (app/ui/js/pages.js, pages.js, a fixture's name), a function, class or top-level name the range's hunks change
     or sit in (Python: def, class, NAME =; JavaScript: function name, name: function, QA.name =), if that name is at
     least six characters long and appears in a test as a word. A helper in tests/ (browser.py, window_project.py,
     words_guard.js, a fixture maker) counts as touched in turn for the files that use it, and so on.
  3. guards, by kind of change:
       tests/test_window_words.py       any word the window can show: anything in app/ui/, the presentation modules,
                                        dac/names.py, dac/text.py, app/words.py, or a changed line in app/, dac/ or
                                        qa403/ that holds a quoted text of two words or more
       tests/test_present_other_pages.py anything in a presentation: app/present*.py, app/ui/js/present.js and the
                                        program's modules the presentation modules import
       tests/test_stored_as_main.py     anything a run stores or a CSV holds: any Python in qa403/ or dac/, and in
                                        app/ any module but the window-only ones (server, client, menus, titlebar,
                                        __main__)
       tests/test_layout_1280_browser.py the window's layout: app/ui/app.css, app/ui/index.html, app/ui/js/*.js;
                                        with it every test file that draws the window's page (in Chrome through
                                        tests/browser.py, or its scripts through tests/test_window_js.py), found by
                                        reading tests/
       tests/test_version.py            always
  4. when in doubt, more: a change to app/controller.py, app/present*.py, app/settings.py, tests/conftest.py, or a
     file no rule above places (no test names it and no guard is for it) adds the quick suite (scripts/sanity.py's
     list) and says the whole check (scripts/check.py) is advised.
Files deleted by the range are placed by rule 2 through their names as they were."""
from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check as CK  # noqa: E402
import sanity  # noqa: E402

WORDS = "tests/test_window_words.py"
PRESENT = "tests/test_present_other_pages.py"
STORED = "tests/test_stored_as_main.py"
LAYOUT = "tests/test_layout_1280_browser.py"
VERSION = "tests/test_version.py"
DOUBT = ("app/controller.py", "app/settings.py", "tests/conftest.py")
WINDOW_ONLY = ("app/server.py", "app/client.py", "app/menus.py", "app/titlebar.py", "app/__main__.py")
PACKAGES = ("app", "dac", "qa403")
MIN_NAME = 6


def git(*a, root=ROOT) -> str:
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout


def changed_files(rng: str, uncommitted: bool, root=ROOT) -> list:
    files = set(git("diff", "--name-only", rng, root=root).split())
    if uncommitted:
        files |= set(git("diff", "--name-only", "HEAD", root=root).split())
        files |= set(git("ls-files", "--others", "--exclude-standard", root=root).split())
    return sorted(f for f in files if f)


def diff_text(rng: str, uncommitted: bool, root=ROOT) -> str:
    text = git("diff", "-U0", rng, root=root)
    if uncommitted:
        text += git("diff", "-U0", "HEAD", root=root)
    return text


_PY_NAME = [re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)"), re.compile(r"^\s*class\s+([A-Za-z_]\w*)"),
            re.compile(r"^([A-Za-z_]\w*)\s*(?::[^=]*)?=(?!=)")]
_JS_NAME = [re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)"), re.compile(r"\b([A-Za-z_$][\w$]*)\s*[:=]\s*(?:async\s+)?function\b"),
            re.compile(r"\bQA\.([A-Za-z_$][\w$]*)\s*="), re.compile(r"^\s*(?:async\s+)?([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{")]
_QUOTED_WORDS = re.compile(r"""(["'`])[^"'`\n]*[A-Za-z]{2,}[ ][^"'`\n]*[A-Za-z]{2,}[^"'`\n]*\1""")


def hunks(diff: str) -> dict:
    """{file: {"names": set of names its hunks change or sit in, "lines": [changed lines]}} from a -U0 diff."""
    out, cur = {}, None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            cur = None
        elif line.startswith("+++ ") or line.startswith("--- "):
            path = line[4:].strip()
            if path != "/dev/null":
                cur = out.setdefault(path[2:] if path[:2] in ("a/", "b/") else path, {"names": set(), "lines": []})
        elif cur is None:
            continue
        elif line.startswith("@@"):
            ctx = line.split("@@", 2)[-1]
            cur["names"] |= _names(ctx)
        elif line[:1] in "+-" and not line.startswith(("+++", "---")):
            cur["lines"].append(line[1:])
            cur["names"] |= _names(line[1:])
    return out


def _names(text: str) -> set:
    got = set()
    for rx in _PY_NAME + _JS_NAME:
        m = rx.search(text)
        if m:
            got.add(m.group(1))
    return {n for n in got if len(n) >= MIN_NAME and not (n.startswith("__") and n.endswith("__"))
            and n not in ("function", "return", "if", "for", "while", "switch", "catch")}


class Tests:
    """tests/ read once: each file's text, which are test files, and the program modules the presentation imports."""

    def __init__(self, root=ROOT):
        self.root = root
        self.text = {}
        for p in sorted((root / "tests").rglob("*")):
            if p.is_file() and p.suffix in (".py", ".js", ".mjs") and "__pycache__" not in p.parts:
                self.text[p.relative_to(root).as_posix()] = p.read_text(encoding="utf-8", errors="replace")
        self.tests = sorted(f for f in self.text if re.fullmatch(r"tests/test_[^/]+\.py", f))
        self.words = {f: set(re.findall(r"[A-Za-z_$][\w$]*", t)) for f, t in self.text.items()}

    def having(self, name: str) -> set:
        """The files of tests/ in which `name` stands as a word."""
        return {f for f, w in self.words.items() if name in w}

    def naming(self, needles: list, among=None) -> set:
        hit = set()
        for f in (among if among is not None else self.text):
            t = self.text[f]
            if any(n.search(t) if isinstance(n, re.Pattern) else n in t for n in needles):
                hit.add(f)
        return hit


def module_needles(path: str) -> list:
    """What a test writes to use a program module (app/engine.py: app.engine, from app import engine, engine.py), a
    helper of tests/ (its import), or another file (its path and its name)."""
    p = Path(path)
    needles = [path]
    if p.suffix == ".py" and p.parts[0] in PACKAGES:
        parts = list(p.with_suffix("").parts)
        if parts[-1] == "__init__":
            return needles                               # a package's own file: only the names it changes place it
        dotted = ".".join(parts)
        parent, leaf = ".".join(parts[:-1]), parts[-1]
        needles += [re.compile(rf"\b{re.escape(dotted)}\b"),
                    re.compile(rf"from\s+{re.escape(parent)}\s+import\s+(?:\([^)]*|[^\n]*)\b{re.escape(leaf)}\b"),
                    re.compile(rf"\b{re.escape(p.name)}\b")]
    elif p.parts[0] == "tests" and p.suffix == ".py":
        needles += [re.compile(rf"^\s*(?:from\s+{re.escape(p.stem)}\s+import|import\s+{re.escape(p.stem)}\b)", re.M),
                    re.compile(rf"\b{re.escape(p.name)}\b")]
    elif len(p.name) >= MIN_NAME:
        needles.append(re.compile(rf"(?<![\w/.-]){re.escape(p.name)}\b"))
    return needles


def users_of(T: "Tests", path: str) -> set:
    """The test files that use a helper of tests/ (by importing or naming it), directly or through other helpers."""
    found, queue, seen = set(), [path], set()
    while queue:
        f = queue.pop(0)
        if f in seen:
            continue
        seen.add(f)
        for g in T.naming(module_needles(f)) - {f}:
            if g in T.tests:
                found.add(g)
            if g.startswith("tests/") and not re.fullmatch(r"tests/test_[^/]+\.py", g):
                queue.append(g)
    return found


def presentation_family(root=ROOT) -> set:
    """app/present*.py and the program's modules they import."""
    fam = set()
    for p in sorted((root / "app").glob("present*.py")):
        fam.add(p.relative_to(root).as_posix())
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            mods = []
            if isinstance(node, ast.ImportFrom):
                base = "app" if node.level == 1 else (node.module or "").split(".")[0] if node.level == 0 else ""
                if node.level == 1:
                    mods = [f"app.{node.module}"] if node.module else [f"app.{a.name}" for a in node.names]
                elif node.module and base in PACKAGES:
                    mods = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.Import):
                mods = [a.name for a in node.names if a.name.split(".")[0] in PACKAGES]
            for m in mods:
                f = root / (m.replace(".", "/") + ".py")
                if f.exists():
                    fam.add(f.relative_to(root).as_posix())
    return fam


def choose(files: list, diff: str, root=ROOT, tests: Tests | None = None) -> dict:
    """{"files": [test files chosen], "why": {test file: [reasons]}, "doubt": [why the whole check is advised],
    "unplaced": [changed files no rule placed]}."""
    T = tests or Tests(root)
    H = hunks(diff)
    why = {}

    def add(f, reason):
        if f in T.tests or (root / f).exists() and re.fullmatch(r"tests/test_[^/]+\.py", f):
            why.setdefault(f, [])
            if reason not in why[f]:
                why[f].append(reason)

    placed = set()
    # 1. the test files the range touches
    for f in files:
        if re.fullmatch(r"tests/test_[^/]+\.py", f) and (root / f).exists():
            add(f, "touched")
            placed.add(f)
    # 2. what names a touched module, file or name (helpers of tests/ in turn)
    queue, seen = list(files), set()
    while queue:
        f = queue.pop(0)
        if f in seen:
            continue
        seen.add(f)
        needles = module_needles(f)
        names = sorted((H.get(f) or {}).get("names", ()))
        hit = T.naming(needles)
        for n in names:
            for g in T.having(n):
                if g != f:
                    hit.add(g)
                    if g in T.tests:
                        add(g, f"names {n} ({f})")
        hit.discard(f)
        for g in sorted(hit):
            if g in T.tests:
                add(g, f"uses {f}")
            elif g.startswith("tests/") and g not in seen:
                queue.append(g)                        # a helper that uses it: what uses the helper, in turn
        if hit:
            placed.add(f)
    # 3. guards by kind of change
    fam = presentation_family(root)
    drivers = None
    for f in files:
        lines = (H.get(f) or {}).get("lines", [])
        top = f.split("/")[0]
        words = (f.startswith("app/ui/") or f in fam or f in ("dac/names.py", "dac/text.py", "app/words.py")
                 or (top in PACKAGES and f.endswith(".py") and any(_QUOTED_WORDS.search(ln) for ln in lines)))
        if words:
            add(WORDS, f"a word the window can show ({f})")
        if f in fam or f == "app/ui/js/present.js":
            add(PRESENT, f"the presentation ({f})")
        if f.endswith(".py") and (top in ("qa403", "dac") or (top == "app" and f not in WINDOW_ONLY)):
            add(STORED, f"what a run stores or a CSV holds ({f})")
        if f in ("app/ui/app.css", "app/ui/index.html") or re.fullmatch(r"app/ui/js/[^/]+\.js", f):
            add(LAYOUT, f"the window's layout ({f})")
            if drivers is None:
                drivers = users_of(T, "tests/browser.py") | users_of(T, "tests/test_window_js.py") | {"tests/test_window_js.py"}
            for g in drivers:
                add(g, f"draws the window's page ({f})")
        if words or f in fam or f.endswith(".py") and top in PACKAGES or f.startswith("app/ui/"):
            placed.add(f)
    add(VERSION, "always")
    # 4. when in doubt, more
    doubt = [f"{f} is shared by much of the program" for f in files
             if f in DOUBT or re.fullmatch(r"app/present[^/]*\.py", f)]
    unplaced = [f for f in files if f not in placed]
    doubt += [f"{f}: no test names it and no guard is for it" for f in unplaced]
    if doubt:
        for t in sanity.TESTS:
            add(f"tests/{t}.py", "the quick suite (in doubt)")
    return {"files": sorted(why), "why": why, "doubt": doubt, "unplaced": unplaced}


def expected(files: list, times, jobs: int) -> str:
    """'about N min on J workers, the whole suite about M min on 8' from a check's per-test times ('' with none)."""
    if not times:
        return ""
    t = Path(times)
    t = t / "suite" / "timeline.tsv" if t.is_dir() else t
    try:
        rows = [ln.split("\t") for ln in t.read_text(encoding="utf-8").splitlines()]
    except OSError:
        return ""
    by_file: dict = {}
    for r in rows:
        if len(r) == 5:
            f = r[4].split("::")[0]
            by_file[f] = by_file.get(f, 0.0) + float(r[3])
    whole = sum(by_file.values())
    if not whole:
        return ""
    mine = sum(by_file.get(f, 0.0) for f in files)
    return (f"about {mine / jobs / 60:.0f} min on {jobs} workers ({100 * mine / whole:.0f} % of the suite's test time); "
            f"the whole suite about {whole / 8 / 60:.0f} min on 8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scripts/affected.py", description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("range", nargs="?", default="main...HEAD", help="a git range (default main...HEAD)")
    ap.add_argument("--jobs", type=int, default=2, help="pytest workers (default 2)")
    ap.add_argument("--uncommitted", action="store_true", help="add what is changed in the working tree")
    ap.add_argument("--list", action="store_true", help="say the choice only; run nothing")
    ap.add_argument("--out", help="a folder for the run's log and outcomes (default: a new temporary folder)")
    ap.add_argument("--times", default=os.environ.get("TIMBRESCOPE_CHECK_TIMES"),
                    help="a scripts/check.py --durations --out folder (or its timeline.tsv): the per-test times the "
                         "expected time is reckoned from (default: $TIMBRESCOPE_CHECK_TIMES)")
    a = ap.parse_args(argv)
    t0 = time.monotonic()
    files = changed_files(a.range, a.uncommitted)
    got = choose(files, diff_text(a.range, a.uncommitted))
    print(f"affected: {len(files)} files changed in {a.range}{' and the working tree' if a.uncommitted else ''}; "
          f"{len(got['files'])} test files chosen")
    for f in got["files"]:
        print(f"  {f}  <- " + "; ".join(got["why"][f][:3]) + (" ..." if len(got["why"][f]) > 3 else ""))
    for d in got["doubt"]:
        print(f"  in doubt: {d}")
    advise = "; whole check advised (scripts/check.py)" if got["doubt"] else ""
    cost = expected(got["files"], a.times, max(1, a.jobs))
    if cost:
        print(f"  expected: {cost}")
    if a.list:
        return 0
    out = Path(a.out).resolve() if a.out else Path(tempfile.mkdtemp(prefix="timbrescope-affected-"))
    (out / "suite").mkdir(parents=True, exist_ok=True)
    for f in (out / "suite").iterdir():
        f.unlink()
    env = CK.child_env(out, {"TIMBRESCOPE_CHECK_DIR": str(out / "suite")})
    cmd = [sys.executable, "-m", "pytest", "-q", "-n", str(max(1, a.jobs)), "-p", "no:cacheprovider",
           "-p", "timbrescope_check_hooks", *got["files"]]
    with open(out / "suite.log", "w", encoding="utf-8") as log:
        code = subprocess.run(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    outcomes = CK.read_outcomes(out / "suite" / "outcomes.tsv")
    c = CK.count(outcomes)
    bad = sorted(k for k, v in outcomes.items() if v in ("failed", "error", "xpassed", "incomplete"))
    finished = (out / "suite" / "finished").exists()
    ok = code == 0 and finished and not bad
    for b in bad[:20]:
        print(f"  - failed: {b}")
    if not finished or (code != 0 and not bad):
        print(f"  - the run ended with exit {code}{'' if finished else ' and did not finish'} (log: {out / 'suite.log'})")
    print(f"AFFECTED {'PASSED' if ok else 'FAILED'}: {c['passed']} passed, {c['failed'] + c['error'] + c['xpassed'] + c['incomplete']} failed, "
          f"{c['skipped'] + c['xfailed']} skipped; {len(got['files'])} test files; {time.monotonic() - t0:.0f} s"
          + (f" (expected {cost})" if cost else "") + advise)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
