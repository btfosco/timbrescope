"""The program's names held to its one list of names (app/ui/terms.json, read by app.terms): what is collected and
what is found. Used by tests/test_terms.py (and, over what the window shows, by tests/test_window_words.py).

Collected from where each name is defined, with what it is (the structure, not only the strings):
  setting   a setting's label: the schema's (app/settings.py, without a "(0: …)" tail) and each settings row's in
            app/ui/js (R.inp, R.sel, R.seg, R.area, R.txt: the label argument)
  choice    a choice of a setting: the schema's choices, as the list's choice entries show them
  panel     a settings panel's title (panel('…'))
  page      a page's title (settings.TITLES) and the menu's entries
  result    a result's name (a figure and its card) in the presentation of every kept run, on its own page
  check     a check's name, likewise
  view      a graph's view, likewise
  graph     a graph's title the window writes (app/ui/js/graph.js, M.title) and the report's (app/plots.py, a title)
Each is a (kind, name, where) triple. findings_new() names each that is not on the list; findings_retired() each place
a retired name (the `was` of an entry built) or an excluded pattern stands where a person reads. A result's or a graph's
name with a figure in it ("Gain at 1 kHz", "SNR re 6 dBV") is held by its shape: each figure, with its unit, as "#"."""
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
# a chooser of buttons the window writes itself, named by its literal aria-label (since 0.35.0), and a name marked with
# what it is (data-term="name") where the window writes it in a template of its own (the characterisation card)
_RADIOGROUP = re.compile(r'role="radiogroup" aria-label="([^"$]+)"')
_TERM = re.compile(r'data-term="(\w+)">([A-Z][^<${}]*)<')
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
        for m in _RADIOGROUP.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            out.append(("setting", m.group(1).strip(), f"app/ui/js/{name}:{line} radiogroup"))
        for m in _TERM.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            out.append((m.group(1), m.group(2).strip(), f"app/ui/js/{name}:{line} data-term"))
    for m, t in titles.items():
        out.append(("page", t, f"app/settings.py TITLES[{m!r}]"))
    return [x for x in out if x[1].strip()]


# a figure as a name holds it ("Gain at 1 kHz", "SNR re 6 dBV", "THD+N at −20 dBFS", "Harmonic 2", "{level}"): "#"
_FIGURE = re.compile(r"\{\w+\}|[−+-]?\d[\d.,]*(?:\s?(?:[kMmµ]?(?:Hz|V|W|Ω|s)|dB\w*(?: SA-CD)?|%))?(?![\w.])")
SHAPED = ("result", "graph", "view", "check")


def shape(name: str) -> str:
    """A name as it is held when a figure stands in it: each figure with its unit, or a {placeholder}, as "#"; what a
    person typed, "{typed}", stays as that (a typed word is no figure)."""
    from app import terms as TM
    return _FIGURE.sub("#", TM.norm(name).replace("{typed}", "\ue000")).replace("\ue000", "{typed}")


# a figure in what qualifies a result: the number "#", its unit kept ("Gain at 1 kHz" is " at # kHz", never " at #"),
# so a qualifier held for a frequency does not pass a resistance ("Gain at 99999 Ω")
_NUMBER = re.compile(r"[−+-]?\d[\d.,]*")


def qshape(text: str) -> str:
    """A qualifier's shape, its leading space kept (" at # kHz")."""
    t = re.sub(r"\s+", " ", str(text).replace("’", "'").replace("‘", "'"))
    return _NUMBER.sub("#", t).rstrip()


_QUALIFIED = re.compile(r", | at | · | \(| over | from | re | to | vs |: ")


def bases(name: str) -> List[str]:
    """A result's name without what qualifies it ("Gain matching, largest", "Gain matching at 1 kHz", "SINAD · −1 dBFS",
    "Deviation from linear phase, largest"): the names it may be held by when the whole is not on the list, and in which
    a retired name is found, each part before a qualifier, the shortest first."""
    return [str(name)[:m.start()] for m in _QUALIFIED.finditer(str(name)) if m.start() > 0]


def base(name: str) -> str:
    """The shortest of bases(): the name before its first qualifier (the whole name where there is none)."""
    b = bases(name)
    return b[0] if b else str(name)


PRESENTED = ("result", "check", "view")


def collect_presented(fixtures=None) -> List[Tuple[str, str, str]]:
    """[(kind, name, where)] of every result (a figure and its card), check and view the presentation of every kept run
    (tests/fixtures/present, each run on its own page, a converter's record of no page on Level & distortion) gives:
    what the window draws a run's results, checks and graph's views from."""
    import gzip
    from app import present as PR
    here = ROOT / "tests" / "fixtures" / "present"
    if fixtures is None:
        fixtures = []
        for d in (here, here / "analog"):
            for p in sorted(d.iterdir()):
                n = p.name
                if not n.endswith((".json", ".json.gz")) or n.startswith(("claims_", "main_")):
                    continue
                try:
                    r = json.load(gzip.open(p, "rt", encoding="utf-8")) if n.endswith(".gz") else json.loads(p.read_text(encoding="utf-8"))
                except (ValueError, OSError):
                    continue
                if isinstance(r, dict) and isinstance(r.get("results"), dict):
                    fixtures.append((str(p.relative_to(here)), r))
    out = set()
    for n, r in fixtures:
        m = r.get("meas") or ("thd" if r["results"].get("dac") else None)
        if m not in PR.PAGES:
            continue
        got = {"results": r["results"], "verdict": r.get("verdict"), "runId": "r0001", "appVersion": r.get("appVersion"),
               "settings": r.get("settings")}
        pr = PR.present(m, got) or {}
        for f in pr.get("figures") or []:
            out.add(("result", str(f.get("name") or ""), f"the presentation of {m}, result {f.get('id')}"))
        for c in pr.get("checks") or []:
            out.add(("check", str(c.get("name") or ""), f"the presentation of {m}, check {c.get('family')}"))
        for v in pr.get("views") or []:
            out.add(("view", str(v.get("name") or ""), f"the presentation of {m}, view {v.get('id')}"))
    return sorted(x for x in out if x[1].strip())


def collect_record_rows(src: Optional[str] = None) -> List[Tuple[str, str, str]]:
    """[(\"record\", name, where)] of every row name a converter's record gives (app/dacviews.py, _record_rows): each
    name written to `row(...)`, each name a loop of (key, name) pairs gives it, and the words of a name built from parts
    (an f-string: its words before the first part, "Difference between ranges, {n}" as "Difference between ranges")."""
    import ast
    src = (ROOT / "app" / "dacviews.py").read_text(encoding="utf-8") if src is None else src
    tree = ast.parse(src)
    fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_record_rows"), None)
    out = []
    if fn is None:
        return out

    from app import dacviews as DV

    def add(text, node):
        # (as the record shows it: a minus sign for a hyphen, a stored section number left out, "Clock gate (8.4)")
        t = re.sub(r"\s*\((?:\d+\.)+\d+\)$", "", DV._words(str(text))).strip()
        if t:
            out.append(("record", t, f"app/dacviews.py:{node.lineno} the record's row"))
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "row" and node.args:
            a = node.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                add(a.value, a)
            elif isinstance(a, ast.JoinedStr):
                head = ""
                for v in a.values:
                    if isinstance(v, ast.Constant):
                        head += str(v.value)
                    else:
                        break
                add(re.sub(r"(?:,| of| at| re| from| for| on)\s*$", "", head.strip()), a)
        if isinstance(node, ast.For) and isinstance(node.target, ast.Tuple) and isinstance(node.iter, (ast.Tuple, ast.List)):
            names = [i for i, t in enumerate(node.target.elts) if isinstance(t, ast.Name) and t.id == "name"]
            if not names:
                continue
            for el in node.iter.elts:
                if isinstance(el, ast.Tuple) and len(el.elts) > names[0] and isinstance(el.elts[names[0]], ast.Constant):
                    add(el.elts[names[0]].value, el)
    return out


_TITLE = re.compile(r"M\.title\s*=\s*([^;\n]+);")


def graph_titles(js: Optional[str] = None) -> List[Tuple[str, str]]:
    """[(where, literal)] of each piece of words a graph's title is made of in the window (app/ui/js/graph.js, M.title)
    and the report's pictures (app/plots.py, set_title), for the rule that a graph's name says "vs", never "against"."""
    out = []
    js = (ROOT / "app" / "ui" / "js" / "graph.js").read_text(encoding="utf-8") if js is None else js
    for m in _TITLE.finditer(js):
        line = js.count("\n", 0, m.start()) + 1
        for lit in re.findall(r"'((?:[^'\\]|\\.)*)'", m.group(1)):
            out.append((f"app/ui/js/graph.js:{line}", _unq(lit)))
    py = (ROOT / "app" / "plots.py").read_text(encoding="utf-8")
    for m in re.finditer(r"(?:set_title|title\s*=)\(?\s*(f?\"(?:[^\"\\]|\\.)*\"|f?'(?:[^'\\]|\\.)*')", py):
        line = py.count("\n", 0, m.start()) + 1
        out.append((f"app/plots.py:{line}", m.group(1).lstrip("f").strip("\"'")))
    return out


def graph_faults(titles: Iterable[Tuple[str, str]], found: Iterable[Tuple[str, str, str]] = ()) -> List[str]:
    """A graph's name or a view's that says "against" (rule 9 of docs/terminology.md: "vs")."""
    bad = [f"graph title words {t!r} say \"against\", at {w}" for w, t in titles if re.search(r"\bagainst\b", t)]
    bad += [f"{k} {n!r} says \"against\", at {w}" for k, n, w in found if k in ("view", "graph") and re.search(r"\bagainst\b", n)]
    return bad


def qualifier(name: str, base_name: str) -> str:
    """What qualifies a result after the name it qualifies, as it is held: each number "#", its unit kept, the name
    left out: "Gain matching, largest" of "Gain matching" is ", largest"; "THD+N at 1 kHz" of "THD+N" is " at # kHz"."""
    n = TM_norm(name)
    return qshape(n[len(TM_norm(base_name)):]) if n.startswith(TM_norm(base_name)) else qshape(n)


def TM_norm(x: str) -> str:
    from app import terms as TM
    return TM.norm(x)


def qualifiers(terms=None) -> set:
    """(tail, base) of each pair the list holds (app/ui/terms.json, "qualifiers": each tail with the names it may follow,
    the pairs the program makes): "Polarity, A-weighted" does not pass on "Dynamic range, A-weighted"."""
    from app import terms as TM
    terms = TM.load() if terms is None else terms
    return {(q["tail"], TM.norm(b)) for q in terms.get("qualifiers") or [] for b in q.get("bases") or []}


def unlisted(terms=None) -> dict:
    """{(kind, name as held): [where it is held, ...]} of each name a guard found that is not on the list and waits for
    the owner's decision (app/ui/terms.json, "unlisted", each with where it was found and why): held only where it was
    found (a place begins with one of its `where`: "an/tvf", "app/dacviews.py"), never exempt from the retired check,
    and the list of them may only become shorter."""
    from app import terms as TM
    terms = TM.load() if terms is None else terms
    return {(u["kind"], shape(u["name"]) if u["kind"] in SHAPED else TM.norm(u["name"])): list(u.get("where") or [])
            for u in terms.get("unlisted") or []}


def place_of(where: str) -> str:
    """Where a name was found, as an unlisted entry names its place, matched whole: "an/tvf" of "an/tvf (a state)",
    "app/dacviews.py" of "app/dacviews.py:767 the record's row"."""
    return re.sub(r":\d+.*$", "", re.sub(r" \(.*$", "", str(where)))


def held_where(held: dict, kind: str, name: str, where: str) -> bool:
    """Whether a name found at `where` is held there by the list's unlisted (its place matched whole)."""
    from app import terms as TM
    ws = held.get((kind, shape(name) if kind in SHAPED else TM.norm(name)))
    return bool(ws) and place_of(where) in ws


def holdings_used(found: Iterable[Tuple[str, str, str]], terms=None) -> Tuple[set, set]:
    """({(kind, name as held, where)}, {(tail, base)}) of the list's unlisted places and qualifier pairs that the names
    found use: an entry no name uses fails its test (only what the program shows is held)."""
    from app import terms as TM
    terms = TM.load() if terms is None else terms
    held, quals = unlisted(terms), qualifiers(terms)
    shown = {TM.norm(e["name"]) for e in terms["terms"]} | {shape(e["name"]) for e in terms["terms"]}
    places, pairs = set(), set()
    for kind, name, where in found:
        k = (kind, shape(name) if kind in SHAPED else TM.norm(name))
        if place_of(where) in (held.get(k) or []):
            places.add(k + (place_of(where),))
        if kind in ("result", "record"):
            for b in reversed(bases(name)):
                if TM.norm(b) in shown or shape(b) in shown:
                    if (qualifier(name, b), TM.norm(b)) in quals:
                        pairs.add((qualifier(name, b), TM.norm(b)))
                    break
    return places, pairs


# a row of a converter's record names a setting, a result or a state: held by the list's name of any kind
RECORD_KINDS = ("setting", "result", "check", "column", "state", "name", "panel", "view")


def findings_new(found: Iterable[Tuple[str, str, str]], terms=None) -> List[str]:
    """Each name found that the list does not hold for its own kind (a menu entry as a menu entry or a page, a column
    head as a column head, a row of a converter's record as a name of any kind), and, for a setting found with its
    key, as the name of that setting: a new setting called "None" or "Spectrum" does not pass on a choice's or another
    setting's name. A result qualified is held by the name it qualifies only with a qualifier on the list ("Gain
    matching, largest" passes, "Gain matching, unicorn" does not). A name on the list's `unlisted` passes, as held."""
    from app import terms as TM
    terms = TM.load() if terms is None else terms
    bad = []
    by_kind = {}
    for e in terms["terms"]:
        names = {TM.norm(e["name"])} | ({TM.norm(w) for w in e.get("was") or []} if not e.get("built", True) else set())
        for n in names:
            by_kind.setdefault((e["kind"], shape(n) if e["kind"] in SHAPED else n), []).append(e)
    quals, held = qualifiers(terms), unlisted(terms)
    # (a graph's title that is the list's name of the view it draws, or of the result it plots, is that name)
    same = {"menu": ("menu", "page"), "page": ("page", "menu"), "record": RECORD_KINDS, "graph": ("graph", "view", "choice", "result")}
    for kind, name, where in found:
        n = shape(name) if kind in SHAPED else TM.norm(name)
        if held_where(held, kind, name, where):
            continue
        es = [e for k in same.get(kind, (kind,)) for e in by_kind.get((k, shape(name) if k in SHAPED else TM.norm(name)), [])]
        if not es and kind in ("result", "record"):      # (a result qualified: held by the name it qualifies, with a listed qualifier)
            for b in reversed(bases(name)):
                hit = [e for k in same.get(kind, (kind,)) for e in by_kind.get((k, shape(b)), [])]
                if hit:
                    if (qualifier(name, b), TM.norm(b)) in quals:
                        es = hit
                    else:
                        bad.append(f"{kind} {name!r} qualifies {b!r} by {qualifier(name, b)!r}, not a qualifier on the list "
                                   f"(app/ui/terms.json, qualifiers), at {where}")
                        es = None
                    break
        if es is None:
            continue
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
    shaped = {(e.get("kind"), shape(n)): (n, e) for n, e in retired.items() if e.get("kind") in SHAPED}
    shown_shapes = {k: {shape(x) for x in TM.shown_names(terms, k)} for k in SHAPED}
    for kind, name, where in found:
        n = TM.norm(name)
        # (matched as a label of its own kind: "Band", a setting's name retired, may still be a choice's in another sense)
        if n in retired and n not in TM.shown_names(terms, kind) and retired[n].get("kind") == kind:
            bad.append(f"{kind} {name!r} is a retired name (now {retired[n]['name']!r}), at {where}")
        elif kind == "record" and n in retired and not retired[n].get("labelOnly") and n not in TM.shown_names(terms):
            bad.append(f"{kind} {name!r} is a retired name (now {retired[n]['name']!r}), at {where}")
        elif kind in SHAPED and (kind, shape(n)) in shaped and shape(n) not in shown_shapes[kind]:
            bad.append(f"{kind} {name!r} is a retired name (now {shaped[(kind, shape(n))][1]['name']!r}), at {where}")
        elif kind == "result" and shape(n) not in shown_shapes[kind] and any(
                (kind, shape(b)) in shaped and shape(b) not in shown_shapes[kind] for b in bases(n)):
            b = next(b for b in bases(n) if (kind, shape(b)) in shaped and shape(b) not in shown_shapes[kind])
            bad.append(f"{kind} {name!r} holds a retired name (now {shaped[(kind, shape(b))][1]['name']!r}), at {where}")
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
    # (a stored value as code and files compare it, quoted: "Outside source", "Stepped", "device"; a former name that is
    # also a stored value is renamed where it is shown, never where a program names the value)
    quoted = sorted((v for v in values if " " in v or v in ("468", "arm") or len(v) > 1), key=len, reverse=True)
    # (each phrase's patterns compiled once, and each label-only word's longer names on the list found once: the same
    # matches, in a time that stays short as the list grows)
    rx_phrase = []
    for n, e in phrases:
        low = n[:1].lower() + n[1:]
        rx_phrase.append((n, e, re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])"), re.compile(
            r"[‘“'\"]" + re.escape(low) + r"[’”'\"]|(?<![\w-])" + re.escape(low) + r":(?!\d)|\b(?:under|choose|set|raise|lower) "
            + re.escape(low) + r"(?![\w-])") if low != n else None))
    rx_single = []
    for n, e in single:
        w = re.escape(n)
        longer = sorted((h for h in shown if n in h and h != n), key=len, reverse=True)
        rx_single.append((n, e, longer, re.compile(r"[‘“'\"]" + w + r"[’”'\"]|(?<![\w-])" + w + r":(?!\d)|\b(?:under|choose|set|raise|lower) " + w
                                                   + r"(?![\w-])|[a-z,;] " + w + r" (?:is|to|on|set|says|and|or)\b"
                                                   # (a message's one-word setting after "and" or "the", before its punctuation:
                                                   # "Widen the Band,")
                                                   # (a name with a capital, matched with its case: an ordinary word or a
                                                   # number on the list, "reaches", "468", is prose)
                                                   + (r"|\b(?:and|the) " + w + r"(?=[.,;:!?)]|$)" if " " not in n and n[:1].isupper() else "")
                                                   # (0.29.0: a one-word name as a message's subject or as what it is
                                                   # set against: "From must be below To")
                                                   + (r"|^" + w + r" (?:must|can't|cannot|should)\b|\b(?:below|above|under|over|than) " + w
                                                      + r"(?=[.,;:!?)]|$)" if " " not in n and n[:1].isupper() else ""))))
    for where, text in prose:
        t = TM.norm(text)
        if t in shown or t in values:
            continue                                     # (a name on the list, or a stored value as code compares it)
        for f, a in allowed:                             # (an honest use the list allows, with its reason)
            if where.startswith(f) and a in t:
                t = t.replace(a, " ")
        for v in quoted:                                 # (a stored value written as one, for programs: "Outside source")
            if v in t:
                # (in code formatting always; in quotes only where it stands as a value for programs, never where a
                # sentence tells a person to choose or set it: 'Choose "Triangular" for dither.' is a label)
                t = t.replace(f"`{v}`", " ")
                t = re.sub(r"(?<![\w-])(?<!choose )(?<!Choose )(?<!set )(?<!Set )(?<!under )(?<!Under )(?<!to )([\"'])" + re.escape(v) + r"\1", " ", t)
        for s in holding:
            if s in t:
                t = t.replace(s, " ")
        for n, e, rx, rx_low in rx_phrase:
            # (a name of two words or more: as written, capitalised, wherever it stands; in lower case, where it stands
            # as a label: quoted, before a colon, after under/choose/set/raise. "read against the reference" is English)
            if n.lower() in t.lower() and (rx.search(t) or (rx_low is not None and rx_low.search(t))):
                bad.append(f"retired name {e['wasShown'][n]!r} (now {e['name']!r}) in {where}: {text[:120]}")
        for n, e, longer, rx in rx_single:               # (an ordinary word: only where it stands as a label in prose)
            if n not in t:
                continue
            t0 = t
            if any(h in t for h in longer):
                for h in longer:
                    t0 = t0.replace(h, " ")
            if rx.search(t0):
                bad.append(f"retired name {e['wasShown'][n]!r} (now {e['name']!r}) as a label in {where}: {text[:120]}")
    for e in terms["terms"]:
        if e.get("kind") in ("setting", "result", "check", "view", "graph") and e.get("status") == "decided":
            h = str(e.get("hint") or "")
            if not h:
                bad.append(f"{e['kind']} {e['name']!r} has no hint on the list")
            elif e["kind"] == "setting":                         # (its explanation, shown under it: 60 characters at most)
                bad += [f"{e['kind']} {e['name']!r}'s hint is over 60 characters: {x}" for x in [h] + list((e.get("hintsByKey") or {}).values()) if len(x) > 60]
            elif len(h.split()) > 12:
                bad.append(f"{e['kind']} {e['name']!r}'s hint is over twelve words: {h}")
    return sorted(set(bad))


def prose_sources() -> List[Tuple[str, str]]:
    """[(where, text)] of everything a person reads outside the window's labels: the Guide, docs/*.md (not the change
    log or the terminology plan, which tell the history), the README."""
    out = []
    h = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    for key, t in (h.get("topics") or {}).items():
        for i, p in enumerate([t.get("title", ""), t.get("hover", "")] + list(t.get("paras") or []) + list(t.get("items") or [])
                              + list((t.get("settings") or {}).values())):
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
    m = re.match(r"(?:retired name |\w+ )'(.+?)' (?:\(now|is a retired name|holds a retired name).*? (?:in|at) ([^ :]+)", finding)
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
