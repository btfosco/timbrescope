"""The words of a DAC run that played DSD from test files. The program writes the files; the person's player, or this
computer's, decides how the DSD reaches the DAC (as DoP or as it is), so nothing said of such a run names DoP. What
checks and readings hold, how they judge and the names of their fields are the same as for DSD sent over DoP: only the
sentences differ. Versions before 0.79.0 saved the DoP wording for these runs too; it is read in today's words
(app.store.Session.run_record), and what is saved stays as it is."""
from __future__ import annotations

import copy
import re
from typing import Any, Callable, Dict, Sequence

from . import terms as TM

ROUTE = "Test files"                         # dac.source's value for the test-file route, as a run's record names it
OVER_DOP = " over DoP"
PLAYER_SENDS = "The player's choice"         # the record's "DSD transport" of such a run

_WORD = r"(not shown|failed|cannot tell|confirmed|not checked|inconclusive)"
_HEAD = r"(?:(?:DoP|DSD decoding)(?: failed)?: )?"
# The check of the decoded tone has one name on both routes, "DSD decoding" (dac.names.FAMILIES). Its record goes by "dop",
# and the sentences it stores begin with "DoP: ": where they are shown, both say the name.
# What a page, a notice set aside or a program finds something by: never words, so never changed ("failed:DSD arrives
# whole (DoP)" is that notice's id for good, dac.names.notice_id)
IDS = ("id", "family", "key", "members")
_NAMED = tuple((re.compile(a), b) for a, b in (
    (r"\bDop " + _WORD + ": " + _HEAD, r"DSD decoding \1: "),
    (r"^dop: " + _WORD + r"\. " + _HEAD, r"DSD decoding: \1. ")))
_NAME = tuple((re.compile(a), b) for a, b in (
    (r"\bDoP failed: ", "DSD decoding failed: "),
    (r"(?:^|(?<=: )|(?<=\. ))DoP: (?=[A-Z])", "DSD decoding: "),
    (r"\bDoP decoding\b", "DSD decoding"),
    (r"\bDSD arrives whole \(DoP\)", "DSD decoding")))
# (what else a run of test files says otherwise)
_SAID = tuple((re.compile(a), b) for a, b in (
    (r"The DAC decodes the DoP stream: ", "The DAC decodes the DSD stream: "),
    (r"\bnot locked to DoP\b", "not decoded as DSD"),
    (r"\bDoP not locked\b", "DSD not decoded"),
    (r"\bPlay DoP untouched: no volume, mixing or resampling in the path\.",
     "Set the player to send the DSD untouched, with no volume control, mixing or resampling."),
    (r"\ba slip of one DoP frame, 16 DSD samples( \([^()]*\))?, the least that DoP can drop or repeat \(DoP 1\.1\), not of "
     r"one DSD sample", r"a slip of 16 DSD samples\1, not of one"),
    (r"\bone DoP frame, 16 DSD samples", "16 DSD samples"),
    (r"\bone DoP frame \(16 DSD samples\)", "16 DSD samples"),
    (r"\bone DoP frame\b(?: of 16 DSD samples)?", "16 DSD samples"),
    (r"\bthe start of a DoP stream\b", "the start of a DSD stream"),
    (r"\bA DSD tone over DoP\b", "A DSD tone"),
))


def shown(v: Any, results: Any) -> Any:
    """`v` (words, or lists and dicts of them) of a DAC run with these results, as printed or shown: the check of the
    decoded DSD tone by its one name, and nothing of DoP in a run that played DSD from test files."""
    return said(v) if played(results) else reworded(v, _named, IDS)


def said(v: Any, names: bool = True) -> Any:
    """`v` (words, or lists and dicts of them) as said of a run that played DSD from test files; the same object where
    nothing changes. names: a check's and a reading's own name too (its "label"), for what is printed or shown; a result
    keeps both, since a page finds its check and a limit its reading by them."""
    return reworded(v, _said_named, IDS) if names else reworded(v, _said, IDS + ("label",))


def _put(t: str, rules: Sequence[tuple]) -> str:
    for rx, put in rules:
        t = rx.sub(put, t)
    return t


def _said(t: str) -> str:
    return _put(t, _NAME + _SAID) if "DoP" in t else t


def _named(t: str) -> str:
    if "Dop " in t or t.startswith("dop: "):
        t = _put(t, _NAMED)
    return _put(t, _NAME) if "DoP" in t else t


def _said_named(t: str) -> str:
    return _said(_named(t))


def reworded(v: Any, say: Callable[[str], str], leave: Sequence[str] = ()) -> Any:
    """`v` with `say` on every string in it, in lists and dicts too, but for what stands under a key in `leave`; the same
    object where nothing changes, and a person's own words (app.terms.Typed) left."""
    if isinstance(v, str):
        return v if TM.is_typed(v) else say(v)
    if isinstance(v, dict):
        new = {k: x if k in leave else reworded(x, say, leave) for k, x in v.items()}
        if all(new[k] is x or (type(x) is str and new[k] == x) for k, x in v.items()):
            return v
        out = copy.copy(v)
        out.update(new)
        return out
    if type(v) in (list, tuple):
        if v and type(v[0]) in (int, float) and type(v[-1]) in (int, float):
            return v                                   # (a trace's numbers)
        new = [reworded(x, say, leave) for x in v]
        return v if all(a is b or (type(b) is str and a == b) for a, b in zip(new, v)) else type(v)(new)
    return v


def run_format(words: Any, route: Any) -> Any:
    """A DAC run's format in words as saved, in today's form: " over DoP" left off for DSD of a run that says it was made
    on the test-file route. Any other run's words, and those of a run that doesn't say its route, are as saved. The one
    reading of a run's own format words: the DAC check, the record, the pages and the exports all come through it
    (today, app.dacanalyse)."""
    if route == ROUTE and isinstance(words, str) and words.startswith("DSD") and words.endswith(OVER_DOP):
        return words[:-len(OVER_DOP)]
    return words


# what of a run's record is the person's or their device's own words
_OWN = ("device", "answers", "playback")


def played(results: Any) -> bool:
    """Whether a run's results say it played DSD from test files."""
    d = results.get("dac") if isinstance(results, dict) else None
    if not isinstance(d, dict) or d.get("route") != ROUTE:
        return False
    rec = d.get("record") if isinstance(d.get("record"), dict) else {}
    return str(d.get("format") or rec.get("format") or "").startswith("DSD")


def today(results: Any) -> Any:
    """A DAC run's results (as just made, or just read from a project) in the words above, changed in place, where they
    say it played DSD from test files; any others as they are. Returns them."""
    if not played(results):
        return results
    d = results["dac"]
    rec: Dict[str, Any] = d["record"] if isinstance(d.get("record"), dict) else {}
    for at in (d, rec):
        if "format" in at:
            at["format"] = run_format(at["format"], ROUTE)
    if rec.get("transport") == "DoP":
        rec["transport"] = PLAYER_SENDS
    for k, v in rec.items():
        if k not in _OWN:
            rec[k] = said(v, names=False)
    for k in ("results", "paths", "pathsWords"):
        if k in d:
            d[k] = said(d[k], names=False)
    for k in ("summary", "checks"):
        if k in results:
            results[k] = said(results[k], names=False)
    return results
