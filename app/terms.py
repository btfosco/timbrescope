"""The program's one list of names (app/ui/terms.json), read where a name is taken from it: a setting's hint, the name a
choice of a setting is shown by, and the names a run kept as text in earlier versions, mapped when shown.

Every name a person meets as a label (a setting, a choice of a setting, a settings panel, a page, a state, a column
head, a button) is an entry: {name, kind, keys?, of?, value?, hint, basis, was, status, built}. `status` is "decided"
(the owner's decision, 12 December 2026, with its basis), "kept" (a name already right) or "not yet decided" (a coined
name found during the build, on the owner's list, not renamed). `built` false: decided but not yet carried out, the
window still showing the `was` name. docs/terminology.md says how a name is added. The window reads the same file
(/ui/terms.json); tests/test_terms.py holds every name defined in the program to it."""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import Any, Dict, Optional

FILE = Path(__file__).resolve().parent / "ui" / "terms.json"
# words a label may hold capitalised in sentence case: proper names, units, standards
PROPER = {"aes17", "dac", "dut", "fft", "rms", "thd", "imd", "snr", "cmrr", "riaa", "iec", "din", "nab", "jis", "ccir", "itu",
          "dsd", "dop", "pcm", "dsf", "dsdiff", "tpdf", "enbw", "rta", "eq", "lsb", "qa403", "ltspice", "in", "l", "r", "h",
          "db", "dbv", "dbu", "dbr", "dbrg", "dbfs", "dbc", "hz", "khz", "csd", "isp", "mls", "smpte", "ccif", "ieee", "ap",
          "td", "n", "j", "api", "csv", "pdf", "ac", "dc", "ms", "v", "w", "a", "c", "s", "x", "y", "lf", "hf", "uk", "us"}
SMALL = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "vs", "with"}
# what says whose input or output it is (rule 3 of docs/terminology.md)
WHOSE = r"(?i)\b(generator|analyzer|analyzer's|analyzer’s|DUT|DAC|DAC's|DAC’s|device's|device’s|load|amplifier|preamp|probe|scope)\b"


class Typed(str):
    """A person's typed answer (what the DAC shows, its volume, its supply) or a name the system gave (a device's), marked
    where its record row is made (app.dacviews): every later pass that words, formats, splits or counts a cell leaves a
    Typed cell as it is, letter for letter. A presentation carries the mark as its section's `typed` (the rows' places)."""
    __slots__ = ()


def is_typed(x: Any) -> bool:
    return isinstance(x, Typed)


def typed_row(name: Any) -> bool:
    """A readings row that holds a person's typed words (app.present.TYPED_ROWS: what the DAC shows, how it is set, a
    device's name): words, never a figure: no limit reads it, no difference is made of it, it is not counted among
    the results."""
    from .present import TYPED_ROWS
    return str(name or "").strip() in TYPED_ROWS


def norm(s: str) -> str:
    """A name as compared: straight apostrophes, single spaces, no trailing colon."""
    return re.sub(r"\s+", " ", str(s).replace("’", "'").replace("‘", "'")).strip().rstrip(":").strip()


@functools.lru_cache(maxsize=1)
def _cached() -> Dict[str, Any]:
    return json.loads(FILE.read_text(encoding="utf-8"))


def load() -> Dict[str, Any]:
    return _cached()


def shown_names(terms: Optional[dict] = None, kind: Optional[str] = None) -> set:
    """Every name the window may show (of `kind`, when given): each entry's name, and the `was` of an entry not yet built
    (still shown)."""
    terms = terms or load()
    out = set()
    for e in terms["terms"]:
        if kind is not None and e.get("kind") != kind:
            continue
        out.add(norm(e["name"]))                        # (a name decided and not yet built may be shown already elsewhere)
        if not e.get("built", True):
            out.update(norm(w) for w in e.get("was") or [])
            if e.get("kind") == "choice":
                out.add(norm(e.get("value", "")))
    return out


def decided_names(terms: Optional[dict] = None) -> set:
    terms = terms or load()
    return {norm(e["name"]) for e in terms["terms"] if e.get("status") == "decided" and e.get("built", True)}


def retired(terms: Optional[dict] = None) -> Dict[str, dict]:
    """{retired name: its entry (with labelOnly, and wasShown: the retired name as written)} for every entry built."""
    terms = terms or load()
    out: Dict[str, dict] = {}
    for e in terms["terms"]:
        if not e.get("built", True):
            continue
        for w in e.get("was") or []:
            n = norm(w)
            if n and n != norm(e["name"]):
                x = dict(e, wasShown={n: w}, labelOnly=bool(e.get("labelOnly")) or n in {norm(x) for x in e.get("labelOnlyWas") or []})
                # (a state word two entries retired, as a label in one and as a phrase in the other, "Not graded" of
                # Limit checking disabled and of Not judged: a phrase, so the guard finds it in prose)
                if n not in out or (out[n].get("labelOnly") and not x["labelOnly"] and e.get("kind") == "state"):
                    out[n] = x
    return out


def exceptions(terms: Optional[dict] = None) -> set:
    terms = terms or load()
    return {norm(x["name"]) for x in terms.get("exceptions") or []}


@functools.lru_cache(maxsize=None)
def _choices() -> Dict[tuple, str]:
    out = {}
    for e in load()["terms"]:
        if e.get("kind") == "choice" and e.get("built", True) and e.get("status") != "not yet decided":
            for gk in e.get("of") or []:
                out[(gk, str(e.get("value")))] = e["name"]
    return out


def choice_label(group: str, key: str, value: Any) -> str:
    """The name a choice of a setting is shown by: the list's, where it names one; else the value as stored."""
    return _choices().get((f"{group}.{key}", str(value)), str(value))


@functools.lru_cache(maxsize=None)
def _hints() -> Dict[str, str]:
    out = {}
    for e in load()["terms"]:
        if e.get("kind") == "setting" and e.get("hint") and e.get("built", True):
            for gk in e.get("keys") or []:
                out.setdefault(gk, (e.get("hintsByKey") or {}).get(gk) or e["hint"])
    return out


def hint(group: str, key: str) -> str:
    """A setting's hint as the list holds it ('' where it holds none)."""
    return _hints().get(f"{group}.{key}", "")


@functools.lru_cache(maxsize=None)
def _stored() -> Dict[str, str]:
    out = {}
    for e in load()["terms"]:
        if e.get("built", True) and e.get("status") == "decided" and e.get("kind") in ("page", "state", "column"):
            for w in e.get("was") or []:
                out[w] = e["name"]
    return out


def shown(text: str) -> str:
    """A name a run kept as text, as it is shown today (a page's title, a state word or a column head an earlier
    version wrote): the list's name for it, else the text as kept."""
    return _stored().get(str(text), text)


# -- names a run keeps as text, and limit rules that name a result: mapped where they are read ------------------------
# The rule (tests/fixtures/shown_names_cases.json holds it, run through this and the window's QA.termWords alike): a
# retired name is put as the list names it only where it stands as a name, never inside a sentence's own words, a
# figure or a word; the person's own words are set aside first; a second pass changes nothing. Rather an old name left
# than a wrong rewrite.
_NAMED = ("result", "check", "view", "graph")
VERDICT_WORDS = ("failed", "confirmed", "inconclusive", "not checked", "not played", "not judged")
_APOS = "['\u2019]"
# where a name stands in a sentence the program wrote: at its start or after ": ", "; ", " · "; followed by its end,
# ":", ",", ";", " · ", a full stop that ends it, or a verdict word
_AT_NAME = r"(?:^|(?<=: )|(?<=; )|(?<= · ))"
_NAME_ENDS = r"(?=\Z|:|,(?!\d)|;| · |\.(?:\s|\Z)| (?:" + "|".join(VERDICT_WORDS) + r")(?![\w-]))"
# a name as a field holds it (a reading's or series' label): whole, or followed by what qualifies it (a comma, " at …",
# " of …", a bracket, ":"); never by a figure, a decimal point or more of a word
_LABEL_ENDS = r"(?=\Z|,(?!\d)|[;:(]| · | (?![\d.]))"


def _pattern(name: str) -> str:
    """A name with {placeholders} as a pattern: each placeholder a group of what stands there (no clause boundary and
    no retired word "against" in it, so a pass never takes a sentence's own words as a placeholder); the straight and
    the curly apostrophe are one."""
    out, i = [], 0
    esc = lambda t: re.escape(t).replace("\\'", "'").replace("'", _APOS)       # noqa: E731
    for m in re.finditer(r"\{\w+\}", name):
        out.append(esc(name[i:m.start()]) + r"((?:(?!against)[^,;:·])+?)")
        i = m.end()
    return "".join(out) + esc(name[i:])


def _fill(name: str, got: tuple) -> str:
    it = iter(got)
    return re.sub(r"\{\w+\}", lambda m: next(it, ""), name)


def renamed(words: bool = False) -> list:
    """[(retired name, today's name)] of every result, check, view and graph carried out (not one that is also an
    ordinary word, label-only), the longest first. A retired name with no placeholder under a name with one is put as
    the entry's `wasAs` says ("SNR against the rated output": "SNR re rated output"), or not at all."""
    out = []
    for e in load()["terms"]:
        if e.get("kind") in _NAMED and e.get("built", True) and e.get("status") == "decided" and not e.get("pattern"):
            for w in e.get("was") or []:
                if not w or norm(w) == norm(e["name"]) or w in (e.get("labelOnlyWas") or []):
                    continue
                if words and w in (e.get("wasReversed") or []):
                    continue    # (in words a run kept, a former name of the other sense, "confirmed: Gain held up to the target": left)
                new = (e.get("wasAs") or {}).get(w, e["name"])
                if "{" in new and "{" not in w:
                    continue
                out.append((w, new))
    out.sort(key=lambda x: len(x[0]), reverse=True)
    return out


@functools.lru_cache(maxsize=1)
def _labels() -> list:
    return [(re.compile("^" + _pattern(w) + _LABEL_ENDS), n) for w, n in renamed()]


@functools.lru_cache(maxsize=1)
def _names() -> list:
    return [(re.compile(_AT_NAME + _pattern(w) + _NAME_ENDS), n) for w, n in renamed(words=True)]


def _put(new: str, m: "re.Match", text: str) -> str:
    """The list's name for a retired one; before a qualifier ("," " at " " of " a bracket) without its bracketed tail
    ("Intersample peaks (ISP)" before ", compression" is "Intersample peaks"), kept before a verdict word."""
    name = _fill(new, m.groups())
    rest = text[m.end():]
    if re.match(r"(?:,| at | of | \()", rest):
        name = re.sub(r"\s*\([^()]*\)$", "", name)
    # (a word the name now ends with that the words after it already say: "THD+N against output level" is
    # "THD+N vs output level", never "… level level")
    last = name.rsplit(" ", 1)[-1]
    if " " in name and re.match(r"\s" + re.escape(last) + r"(?![\w-])", rest):
        name = name.rsplit(" ", 1)[0]
    return name


def _aside(text: str, own, fn) -> str:
    """fn(text) with each of `own` (a person's words, a name the system or the person gave) set aside, put back after."""
    kept: list = []
    for x in sorted((x for x in own or () if isinstance(x, str) and len(x) > 1), key=len, reverse=True):
        if x in text:
            text = text.replace(x, "\ue000" + chr(0xE100 + len(kept)) + "\ue001")
            kept.append(x)
    out = fn(text)
    return re.sub("\ue000([\ue100-\ue1ff])\ue001", lambda m: kept[ord(m.group(1)) - 0xE100], out) if kept else out


def shown_label(text: Any, own=()) -> Any:
    """A result's, check's, view's or series' name as a run kept it in a field that holds a name (a converter's
    procedure keeps its readings' and series' labels as it made them: "Phase between channels at 1 kHz, left less
    right"), as it is shown today: a retired name it begins with, whole or before its qualifier, put as the list's
    name, the rest as kept."""
    if not isinstance(text, str) or not text:
        return text

    def one(t: str) -> str:
        for rx, new in _labels():
            m = rx.match(t)
            # (a name today that begins with the retired one is already today's: "Spectral leakage below noise")
            if m and not t.startswith(_fill(new, m.groups())):
                return _put(new, m, t) + t[m.end():]
        return t
    return _aside(text, own, one)


def shown_words(text: Any, own=()) -> Any:
    """Words a run kept that the program wrote (a flag, a summary, a check's reason or evidence) with a retired name of a
    result, check or view put as the list names it today where it stands as a name (_AT_NAME, _NAME_ENDS), and nowhere
    else; `own`, the run's own words (app.present.own_words), set aside first. The one place stored names are mapped in
    sentences: the presentation's public pass (app.present) and a converter's record (app.dacviews) call it, the window
    takes what it shows from the presentation, and maps what it shows from a run's stored words (Run history, the log,
    comparisons) by the same rule (QA.termWords); nothing stored is rewritten."""
    if not isinstance(text, str) or not text:
        return text

    def one(t: str) -> str:
        for rx, new in _names():
            if rx.search(t):
                t = rx.sub(lambda m: _put(new, m, m.string), t)
        return t
    return _aside(text, own, one)


@functools.lru_cache(maxsize=1)
def _rows() -> list:
    """[(measurement, compiled pattern, new row name)] of every readings-table row a result renamed (the list's
    `readings`: {measurement: [[row name before, row name now]]})."""
    out = []
    for e in load()["terms"]:
        if e.get("built", True) and e.get("status") == "decided":
            for m, pairs in (e.get("readings") or {}).items():
                for old, new in pairs:
                    out.append((m, re.compile("^" + _pattern(old) + "$"), new))
    return out


def reading_now(meas: str, name: str) -> str:
    """A limit rule's reading named as an earlier version's readings table named it ("Channel match, R−L", "SNR against
    6 dBV"), as the table names that row today ("Gain matching, R−L", "SNR re 6 dBV"): the rule keeps judging the same
    result. Read where rules are read against a run (app.limits.grade_rules); a rule made now carries today's name."""
    for m, rx, new in _rows():
        if m == meas:
            got = rx.match(str(name))
            if got:
                return _fill(new, got.groups())
    return name


def rule_reading(meas: str, name: str, rows=None) -> str:
    """The row a limit rule kept under `name` reads today: its analogue row by the list's `readings` (reading_now), else
    a converter's row, whose name is its reading's label as the list names it now (shown_label, its qualifier kept:
    "Phase between channels at 20 Hz, left less right"). `rows`, today's row names where known: a name found there is
    taken as it stands: today's name where such a row exists, else the name as kept where that row exists (a
    converter's row still named as its procedure made it, "At the tone (1 kHz)"); Noise & hum's bare "SNR", kept from
    before its row named its reference, the row "SNR re …" whatever the reference, never the one re rated output. The
    window's QA.termReading does the same (its limits editor matches a rule by it, as the grading does)."""
    name = str(name or "")
    n = reading_now(meas, name)
    alt = shown_label(n)
    if rows is None:
        return alt
    for x in (n, alt, name):
        if x in rows:
            return x
    if meas == "noise" and name.strip() == "SNR":
        return next((k for k in rows if k.startswith("SNR re ") and not k.startswith("SNR re rated output")), n)
    return n


@functools.lru_cache(maxsize=1)
def _rows_back() -> list:
    """[(measurement, compiled pattern of today's row name, the name before)] of every readings-table row renamed."""
    out = []
    for e in load()["terms"]:
        if e.get("built", True) and e.get("status") == "decided":
            for m, pairs in (e.get("readings") or {}).items():
                for old, new in pairs:
                    out.append((m, re.compile("^" + _pattern(new) + "$"), old))
    return out


def reading_was(meas: str, name: str) -> str:
    """The name a readings-table row had before the list renamed it ("Gain matching, R−L": "Channel match, R−L"),
    else the name as it is: the key the CSV's readings at full precision give such a row, which stays what it was
    (programs find a row by it; the text column beside it says today's name)."""
    for m, rx, old in _rows_back():
        if m == meas:
            got = rx.match(str(name))
            if got:
                return _fill(old, got.groups())
    return name
