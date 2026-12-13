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
                out.setdefault(n, x)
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
_NAMED = ("result", "check", "view", "graph")


def _pattern(name: str) -> str:
    """A name with {placeholders} as a pattern: each placeholder a group of what stands there."""
    out, i = [], 0
    for m in re.finditer(r"\{\w+\}", name):
        out.append(re.escape(name[i:m.start()]) + "(.+?)")
        i = m.end()
    return "".join(out) + re.escape(name[i:])


def _fill(name: str, got: tuple) -> str:
    it = iter(got)
    return re.sub(r"\{\w+\}", lambda m: next(it, ""), name)


@functools.lru_cache(maxsize=1)
def _labels() -> list:
    """[(compiled pattern, new name)] of every retired name of a result, check, view or graph carried out (not one that
    is also an ordinary word, label-only), the longest first: matched where it stands whole in stored words."""
    out = []
    for e in load()["terms"]:
        if e.get("kind") in _NAMED and e.get("built", True) and e.get("status") == "decided" and not e.get("pattern"):
            for w in e.get("was") or []:
                if w and norm(w) != norm(e["name"]) and w not in (e.get("labelOnlyWas") or []):
                    out.append((w, e["name"]))
    out.sort(key=lambda x: len(x[0]), reverse=True)
    return [(re.compile(r"(?<![\w-])" + _pattern(w) + r"(?![\w-])"), n) for w, n in out]


def _put(new: str, m: "re.Match", text: str) -> str:
    """The list's name for a retired one found in stored words; where more words qualify it, without its bracketed
    tail ("Intersample peaks (ISP)" before ", compression" is "Intersample peaks")."""
    name = _fill(new, m.groups())
    if m.end() < len(text):
        name = re.sub(r"\s*\([^()]*\)$", "", name)
        # (a word the name now ends with that the words after it already say: "THD+N against output level" is
        # "THD+N vs output level", never "… level level")
        last = name.rsplit(" ", 1)[-1]
        if " " in name and re.match(r"\s" + re.escape(last) + r"(?![\w-])", text[m.end():]):
            name = name.rsplit(" ", 1)[0]
    return name


def shown_label(text: Any) -> Any:
    """A result's, check's or view's name as a run kept it (a converter's procedure keeps its readings' and series'
    labels as it made them: "Phase between channels at 1 kHz, left less right"), as it is shown today: a retired name
    it begins with put as the list's name, the rest as kept."""
    if not isinstance(text, str) or not text:
        return text
    for rx, new in _labels():
        m = rx.match(text)
        if m:
            return _put(new, m, text) + text[m.end():]
    return text


def shown_words(text: Any) -> Any:
    """Words a run kept (a check's evidence, a note, a summary its procedure made) with every retired name of a result,
    check or view in them put as the list names it today. The one place stored names are mapped when shown: the
    presentation's public pass (app.present) and a converter's record (app.dacviews) call it, the window's passes
    take what they show from the presentation; nothing stored is rewritten."""
    if not isinstance(text, str) or not text:
        return text
    for rx, new in _labels():
        if rx.search(text):
            text = rx.sub(lambda m: _put(new, m, m.string), text)
    return text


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
