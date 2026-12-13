"""The program's names held to its one list of names (app/ui/terms.json, read by app.terms): what is collected and
what is found. Used by tests/test_terms.py (and, over what the window shows, by tests/test_window_words.py).

Collected from where each name is defined, with what it is (the structure, not only the strings):
  setting   a setting's label: the schema's (app/settings.py, without a "(0: …)" tail) and each settings row's in
            app/ui/js (R.inp, R.sel, R.seg, R.area, R.txt: the label argument)
  choice    a choice of a setting: the schema's choices, as the list's choice entries show them
  panel     a settings panel's title (panel('…'))
  page      a page's title (settings.TITLES) and the menu's entries
Each is a (kind, name, where) triple. findings_new() names each that is not on the list; findings_retired() each place
a retired name (the `was` of an entry built) or an excluded pattern stands where a person reads."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
JS_FILES = ("panels.js", "pages.js", "creator.js", "present.js")
_ROW = re.compile(r"R\.(inp|sel|seg|area)\(\s*(?:'(\w+)'|\w+),\s*'(\w+)',\s*'((?:[^'\\]|\\.)*)'")
_TXT = re.compile(r"R\.txt\(\s*'((?:[^'\\]|\\.)*)'")
_COND = re.compile(r"R\.(inp|sel|seg|area)\(\s*('\w+'|\w+),\s*('\w+'|[^,]+),\s*((?:[^,()'`]|'(?:[^'\\]|\\.)*'|\([^()]*\))*\?(?:[^,()'`]|'(?:[^'\\]|\\.)*'|\([^()]*\))*),")
_TH = re.compile(r"<th[^>]*>([A-Z][^<${}]*)</th>")
_PANEL = re.compile(r"(?<![\w.])panel\(\s*'((?:[^'\\]|\\.)*)'")
_TAIL = re.compile(r"\s*\((?:0|blank|empty|0 or less)\b[^)]*\)$")


def _unq(s: str) -> str:
    return s.replace("\\'", "'")


def base_label(s: str) -> str:
    """A schema label without the tail that says what nought means: "Warm-up (0: not stated)" → "Warm-up"."""
    return _TAIL.sub("", str(s)).strip()


def collect_static(js: Optional[Dict[str, str]] = None, schema=None, titles=None) -> List[Tuple[str, str, str]]:
    """[(kind, name, where)] of every setting label, choice, panel title and page title defined in the program."""
    from app import settings as ST
    from app import terms as TM
    schema = ST.SCHEMA if schema is None else schema
    titles = ST.TITLES if titles is None else titles
    if js is None:
        js = {f: (ROOT / "app" / "ui" / "js" / f).read_text(encoding="utf-8") for f in JS_FILES}
    out = []
    for g, fields in schema.items():
        for k, f in fields.items():
            out.append(("setting", base_label(f.label), f"app/settings.py {g}.{k}"))
            for c in f.choices:
                out.append(("choice", TM.choice_label(g, k, c), f"app/settings.py {g}.{k} choice {c!r}"))
    for name, text in js.items():
        for m in _ROW.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            out.append(("setting", _unq(m.group(4)), f"app/ui/js/{name}:{line} {m.group(2) or '*'}.{m.group(3)}"))
        for m in _COND.finditer(text):                   # a label chosen by a condition: each branch's words
            line = text.count("\n", 0, m.start()) + 1
            g, k = m.group(2).strip("'"), m.group(3).strip("'")
            gk = f"{g}.{k}" if re.fullmatch(r"\w+", g) and re.fullmatch(r"\w+", k) and m.group(2).startswith("'") and m.group(3).startswith("'") else "*.*"
            for lit in re.findall(r"[?:]\s*'((?:[^'\\]|\\.)*)'", m.group(4)):
                # (the row's key kept, so the label is held as the name of that setting)
                out.append(("setting", _unq(lit), f"app/ui/js/{name}:{line} (by a condition) {gk}"))
        for m in _TH.finditer(text):                     # a table's real column heads
            line = text.count("\n", 0, m.start()) + 1
            out.append(("column", _unq(m.group(1)).strip(), f"app/ui/js/{name}:{line} th"))
        for m in _TXT.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            out.append(("setting", _unq(m.group(1)), f"app/ui/js/{name}:{line} R.txt"))
        for m in _PANEL.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            out.append(("panel", _unq(m.group(1)), f"app/ui/js/{name}:{line} panel"))
    for m, t in titles.items():
        out.append(("page", t, f"app/settings.py TITLES[{m!r}]"))
    return [x for x in out if x[1].strip()]


def findings_new(found: Iterable[Tuple[str, str, str]], terms=None) -> List[str]:
    """Each name found that the list does not hold for its own kind (a menu entry as a menu entry or a page, a column
    head as a column head), and, for a setting found with its key, as the name of that setting: a new setting called
    "None" or "Spectrum" does not pass on a choice's or another setting's name."""
    from app import terms as TM
    terms = TM.load() if terms is None else terms
    bad = []
    by_kind = {}
    for e in terms["terms"]:
        names = {TM.norm(e["name"])} | ({TM.norm(w) for w in e.get("was") or []} if not e.get("built", True) else set())
        for n in names:
            by_kind.setdefault((e["kind"], n), []).append(e)
    same = {"menu": ("menu", "page"), "page": ("page", "menu")}
    for kind, name, where in found:
        n = TM.norm(name)
        es = [e for k in same.get(kind, (kind,)) for e in by_kind.get((k, n), [])]
        if not es:
            bad.append(f"{kind} {name!r} is not on the list of names as a {kind} (app/ui/terms.json), at {where}")
            continue
        cm = re.search(r" (\w+)\.(\w+) choice (.+)$", where) if kind == "choice" else None
        if cm:                                         # a choice: held with its setting and its stored value together
            gk, v = f"{cm.group(1)}.{cm.group(2)}", cm.group(3)
            try:
                import ast as _ast
                v = str(_ast.literal_eval(v))
            except (ValueError, SyntaxError):
                pass
            if not any(gk in (e.get("of") or []) and str(e.get("value")) == v for e in es):
                bad.append(f"choice {name!r} at {where} is on the list, but not as {gk}'s choice of value {v!r}")
            continue
        m = re.search(r" (\w+)\.(\w+)$", where) if kind == "setting" and not where.endswith("R.txt") else None
        if m and m.group(1) != "*":
            gk = f"{m.group(1)}.{m.group(2)}"
            if not any(not e.get("keys") or gk in e["keys"] for e in es):
                bad.append(f"setting {name!r} at {where} is the list's name of another setting ({', '.join(es[0]['keys'][:3])}), not of {gk}")
    return sorted(set(bad))


_ORDINARY = None


def _words(s: str) -> List[str]:
    return re.findall(r"[A-Za-z’']+", s)


def label_faults(kind: str, name: str, where: str, terms) -> List[str]:
    """The excluded patterns, for a label: title case, "its" as a word, input or output said without whose."""
    from app import terms as TM
    out = []
    w = _words(name)
    caps = [x for x in w[1:] if x[:1].isupper() and not x.isupper() and x.lower() not in TM.PROPER]
    if len(w) > 1 and caps and len(caps) == len([x for x in w[1:] if x.lower() not in TM.SMALL]):
        out.append(f"{kind} {name!r} is in title case, at {where}")
    if any(x.lower() == "its" for x in w):
        out.append(f"{kind} {name!r} has \"its\" as a word, at {where}")
    if kind == "setting" and re.search(r"\b(input|output|inputs|outputs)\b", name, re.I) \
            and not re.search(TM.WHOSE, name) and TM.norm(name) not in TM.exceptions(terms):
        out.append(f"{kind} {name!r} says input or output without whose, at {where}")
    return out


def findings_retired(found: Iterable[Tuple[str, str, str]], prose: Iterable[Tuple[str, str]], terms=None) -> List[str]:
    """Each place a retired name or an excluded pattern stands where a person reads: `found` the labels collected
    (matched whole), `prose` [(where, text)] (a retired name matched as a phrase, never one marked label-only)."""
    from app import terms as TM
    terms = TM.load() if terms is None else terms
    retired = TM.retired(terms)
    bad = []
    for kind, name, where in found:
        n = TM.norm(name)
        # (matched as a label of its own kind: "Band", a setting's name retired, may still be a choice's in another sense)
        if n in retired and n not in TM.shown_names(terms, kind) and retired[n].get("kind") == kind:
            bad.append(f"{kind} {name!r} is a retired name (now {retired[n]['name']!r}), at {where}")
        if TM.norm(name) in TM.decided_names(terms):
            bad += label_faults(kind, name, where, terms)
    phrases = [(n, e) for n, e in retired.items() if not e.get("labelOnly") and n not in TM.shown_names(terms)]
    single = [(n, e) for n, e in retired.items() if e.get("labelOnly") and n not in TM.shown_names(terms)]
    allowed = [(a["file"], TM.norm(a["text"])) for a in terms.get("allowed") or []]
    shown = TM.shown_names(terms)
    # (a name on the list that holds a retired one, "Level at its input, peak to peak": accounted for there, blanked)
    holding = sorted({s for s in shown for n, _ in phrases if n in s and s != n}, key=len, reverse=True)
    from app import settings as ST
    values = {TM.norm(str(c)) for g in ST.SCHEMA.values() for f in g.values() for c in f.choices}
    quoted = sorted((v for v in values if " " in v or v in ("468", "arm")), key=len, reverse=True)
    for where, text in prose:
        t = TM.norm(text)
        if t in shown or t in values:
            continue                                     # (a name on the list, or a stored value as code compares it)
        for v in quoted:                                 # (a stored value written as one, for programs: "Outside source")
            if v in t:
                t = t.replace(f'"{v}"', " ").replace(f"`{v}`", " ").replace(f"'{v}'", " ")
        for s in holding:
            if s in t:
                t = t.replace(s, " ")
        for f, a in allowed:                             # (an honest use the list allows, with its reason)
            if where.startswith(f) and a in t:
                t = t.replace(a, " ")
        for n, e in phrases:
            # (a name of two words or more: as written, capitalised, wherever it stands; in lower case, where it stands
            # as a label: quoted, before a colon, after under/choose/set/raise. "read against the reference" is English)
            low = n[:1].lower() + n[1:]
            if re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", t) or (low != n and re.search(
                    r"[‘“'\"]" + re.escape(low) + r"[’”'\"]|(?<![\w-])" + re.escape(low) + r":(?!\d)|\b(?:under|choose|set|raise|lower) "
                    + re.escape(low) + r"(?![\w-])", t)):
                bad.append(f"retired name {e['wasShown'][n]!r} (now {e['name']!r}) in {where}: {text[:120]}")
        for n, e in single:                              # (an ordinary word: only where it stands as a label in prose)
            w = re.escape(n)
            if re.search(r"[‘“'\"]" + w + r"[’”'\"]|(?<![\w-])" + w + r":(?!\d)|\b(?:under|choose|set|raise|lower) " + w + r"(?![\w-])"
                         r"|[a-z,;] " + w + r" (?:is|to|on|set|says|and|or)\b", t):
                bad.append(f"retired name {e['wasShown'][n]!r} (now {e['name']!r}) as a label in {where}: {text[:120]}")
    for e in terms["terms"]:
        if e.get("kind") == "setting" and e.get("status") == "decided":
            h = str(e.get("hint") or "")
            if not h:
                bad.append(f"setting {e['name']!r} has no hint on the list")
            elif len(h.split()) > 12:
                bad.append(f"setting {e['name']!r}'s hint is over twelve words: {h}")
    return sorted(set(bad))


def prose_sources() -> List[Tuple[str, str]]:
    """[(where, text)] of everything a person reads outside the window's labels: the Guide, docs/*.md (not the change
    log or the terminology plan, which tell the history), the README."""
    out = []
    h = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    for key, t in (h.get("topics") or {}).items():
        for i, p in enumerate([t.get("title", ""), t.get("hover", "")] + list(t.get("paras") or []) + list(t.get("items") or [])):
            if isinstance(p, str):
                out.append((f"app/ui/help.json topic {key}", p))
    for key, g in (h.get("guides") or {}).items():
        for f in ("title", "what", "steps", "reading"):
            v = g.get(f)
            for p in ([v] if isinstance(v, str) else v or []):
                if isinstance(p, str):
                    out.append((f"app/ui/help.json guide {key}", p))
    for i, e in enumerate(h.get("explain") or []):
        if e and isinstance(e[0], str):
            out.append(("app/ui/help.json explain", e[0]))
    for f in sorted((ROOT / "docs").glob("*.md")):
        if f.name in ("changes.md", "terminology.md", "backlog.md", "bench-log.md"):      # (history: the words of the time)
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            out.append((f"docs/{f.name}:{i}", line))
    for i, line in enumerate((ROOT / "README.md").read_text(encoding="utf-8").splitlines(), 1):
        out.append((f"README.md:{i}", line))
    for f in sorted((ROOT / "app" / "recipes").glob("*.json")):     # the built-in sequences' words
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            out.append((f"app/recipes/{f.name}:{i}", line))
    return out


def window_strings() -> List[Tuple[str, str]]:
    """[(where, text)] of the quoted strings of the window's code (app/ui/js/*.js, not the self-test's), for retired
    names written in a sentence the window shows."""
    out = []
    q = re.compile(r"'((?:[^'\\\n]|\\.)*)'|`((?:[^`\\]|\\.)*)`")
    for f in sorted((ROOT / "app" / "ui" / "js").glob("*.js")):
        if f.name == "selftest.js":
            continue
        text = re.sub(r"(^|\s)//[^\n]*", lambda m: m.group(1) + " " * (len(m.group(0)) - len(m.group(1))),
                      f.read_text(encoding="utf-8"))          # (comments: not shown; blanked, the lines kept)
        for m in q.finditer(text):
            s = m.group(1) if m.group(1) is not None else m.group(2)
            if s and " " in s:
                line = text.count("\n", 0, m.start()) + 1
                out.append((f"app/ui/js/{f.name}:{line}", _unq(s)))
    return out


def python_strings() -> List[Tuple[str, str]]:
    """[(where, text)] of the strings the program's Python code holds that a person may read (messages, notices, table
    words, the report's and the CSV's): every string constant with a space in it, docstrings aside, of app/*.py and
    dac/**/*.py. (A string that matches a stored value or another sense is allowed by the list, with its reason.)"""
    import ast
    out = []
    files = sorted((ROOT / "app").glob("*.py")) + sorted((ROOT / "dac").rglob("*.py"))
    for f in files:
        src = f.read_text(encoding="utf-8")
        tree = ast.parse(src)
        docs = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant):
                    docs.add(id(first.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and " " in node.value:
                out.append((f"{f.relative_to(ROOT)}:{node.lineno}", node.value))
    return out


def retired_key(finding: str) -> str:
    """'file|retired name' of a retired-name finding (its line left out, so the known list doesn't move with edits)."""
    m = re.match(r"(?:retired name |\w+ )'(.+?)' (?:\(now|is a retired name).*? (?:in|at) ([^ :]+)", finding)
    return f"{m.group(2)}|{m.group(1)}" if m else ""


def undecided_faults(found) -> List[str]:
    """The excluded patterns ("its", "your", input/output/level without whose, title case) in names not yet decided:
    'kind|name|fault'."""
    from app import terms as TM
    terms = TM.load()
    und = {TM.norm(e["name"]) for e in terms["terms"] if e["status"] == "not yet decided"}
    out = []
    for kind, name, where in found:
        if TM.norm(name) not in und:
            continue
        faults = [x.split(", at ")[0].split(f"{name!r} ")[-1] for x in label_faults(kind, name, where, terms)]
        if re.search(r"\byour\b", name, re.I):
            faults.append("has \"your\"")
        if kind == "setting" and re.search(r"\blevel\b", name, re.I) and not re.search(TM.WHOSE, name):
            faults.append("says level without whose")
        out += [f"{kind}|{name}|{x}" for x in faults]
    return out
