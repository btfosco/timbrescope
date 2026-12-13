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
