"""Recipe levels: the level a recipe measures at, offered as a choice.

A recipe may declare named levels under "levels", each a short list of choices with a default (and, if it says so, a
value of the person's own in one unit). A step follows one with a level token in place of a value:

    {"level": "V"}                          the chosen level, in volts RMS
    {"level": "dBV", "dB": -6}              6 dB under it, in dBV
    {"level": "V", "times": 2}              twice it, in volts (a square's peak to peak at the same RMS)
    {"level": "W", "param": "level33"}      the level named level33, in watts

and its words with a placeholder, {level} (or {level33}), which becomes the choice's short name. A level may instead be
a switch ("switch": true): its choices state no level, each says whether it is on ("on": true or false), and a step
that names it ("switch": its name, recipes.STEP_KEYS) runs only while the pick is an entry that is on (apply() marks
it "off" otherwise). A DAC's hour of gain stability [AES17 6.2.5] is one, off unless chosen [design Decision 9]. A
choice states its level in volts, millivolts, dBV, watts or milliwatts (in more than one unit of a kind when they are the same level
rounded: 5 mV and -46.0 dBV), as the rated output (Project page) that many dB up or down, or as another level held
at a stated load ("the same voltage as into 330 ohms"). A choice held the same as another level reads as what it
comes to at that level's pick, then the rule: "1 mW (same power as 330 Ω)", "0.574 V (same V as 330 Ω)".

apply() binds a recipe to the chosen levels: placeholders become words, and each token becomes a plain value where
nothing of the project is needed, otherwise a bound token that resolve() works out against the project when the step
runs: the load named on the Project page (after any load the recipe has connected), or its rated output. A level is
what it is stated as, into whatever load a step has connected: a power that power (1 W, a third of a rating of 50 W
into 8 Ω: 16.7 W, which is 11.5 V into 8 Ω and 8.16 V into 4 Ω), a voltage that voltage (2.83 V, 3 dB under a rating
of 2 V); the rating's own words stay the Project page's ("rated 50 W into 8 Ω", engine.rated_text). A token is
worked out in the unit of the place it sits in (target_unit): a setting's own unit when the token's is of the same kind
(an mV token on a setting in volts plays those volts, a V token on a dBV setting 20·log10 of them), mV inside fromGain's
mv; a token across kinds (watts on a setting in volts) is refused by the recipe check (recipes.check).

This module knows nothing of the rest of the app but engine.rated_dbv, engine.rated_load, engine.load_ohms, the
settings' units and words.ohms, and is pure: nothing is read or written."""
from __future__ import annotations

import copy
import math
import re
from typing import Any, Dict, List, Optional, Tuple

UNITS = ("V", "mV", "dBV", "W", "mW")
SIDES = ("output", "input")                        # a level is the device's output level, or its input (what the generator plays)
STATED = {"volts": "V", "mv": "mV", "dbv": "dBV", "watts": "W", "mw": "mW"}      # a choice's key -> the unit it states
VOLT_UNITS, POWER_UNITS = ("V", "mV", "dBV"), ("W", "mW")
BOUNDS = {"V": (1e-6, 100.0), "mV": (1e-3, 1e5), "dBV": (-120.0, 40.0), "W": (1e-6, 1000.0), "mW": (1e-3, 1e6)}   # one range per kind: 1 µV to 100 V, 1 µW to 1 kW
PID = re.compile(r"^[a-z][a-z0-9]{0,15}$")          # a level's name
CID = re.compile(r"^[a-z0-9][a-z0-9.-]{0,23}$")      # a choice's id
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9]{0,15})\}")
MAX_LEVELS, MAX_CHOICES = 4, 12
TOKEN_KEYS = ("level", "dB", "times", "param")
TEXT_STEP_KEYS = ("name", "ask")                     # a step's words that may carry placeholders
TEXT_RECIPE_KEYS = ("about", "needs", "before")


class LevelError(ValueError):
    pass


class _NeedProject(Exception):
    """Working the level out needs the project (its load, its rated output): left as a bound token."""


def is_token(v: Any) -> bool:
    return isinstance(v, dict) and isinstance(v.get("level"), str) and v["level"] in UNITS


def is_switch(p: Any) -> bool:
    """A level that turns steps on or off rather than giving a value (see the module's docstring)."""
    return isinstance(p, dict) and p.get("switch") is True


def steppable(levels: Any) -> List[str]:
    """The levels a run can go through entry by entry (`every`): those with more than one entry that aren't switches
    (running a recipe with a step and again without it is two runs, not a series)."""
    return [n for n, p in (levels or {}).items()
            if isinstance(p, dict) and not is_switch(p) and len(p.get("choices") or []) > 1]


def switched_on(levels: dict, pid: str, pick: Any) -> bool:
    """Whether switch `pid` at `pick` (a choice's id) is on."""
    c = next((c for c in (levels.get(pid) or {}).get("choices") or [] if c.get("id") == pick), None)
    return bool(c and c.get("on"))


def is_bound(v: Any) -> bool:
    return is_token(v) and "is" in v


# -- units ---------------------------------------------------------------------------------------------------------------
def _to_volts(x: float, unit: str) -> float:
    return x if unit == "V" else x / 1000.0 if unit == "mV" else 10 ** (x / 20.0)


def _from_volts(v: float, unit: str) -> float:
    return v if unit == "V" else v * 1000.0 if unit == "mV" else 20 * math.log10(v)


def _to_watts(x: float, unit: str) -> float:
    return x if unit == "W" else x / 1000.0


def _from_watts(w: float, unit: str) -> float:
    return w if unit == "W" else w * 1000.0


def _db_apart(a: float, ua: str, b: float, ub: str) -> float:
    """How far apart two statements of one level are, in dB (both voltages, or both powers)."""
    if ua in VOLT_UNITS:
        return abs(20 * math.log10(_to_volts(a, ua) / _to_volts(b, ub)))
    return abs(10 * math.log10(_to_watts(a, ua) / _to_watts(b, ub)))


def _num(x: Any, what: str) -> float:
    try:
        ok = not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(float(x))
    except OverflowError:                          # a whole number too large to be a float
        ok = False
    if not ok:
        raise LevelError(f"{what} is a number")
    return float(x)


def _in_bounds(x: float, unit: str, what: str) -> float:
    lo, hi = BOUNDS[unit]
    if not lo <= x <= hi:
        raise LevelError(f"{what}: {fmt(x, unit)} is outside {fmt(lo, unit)} to {fmt(hi, unit)}")
    return x


def _fig(x: float) -> str:
    """A number to 3 significant figures, written out (never in exponent notation): 0.707, 12.5, 1000, 0.00125."""
    if x == 0 or not math.isfinite(x):
        return "0" if x == 0 else str(x)
    x = float(f"{x:.3g}")
    s = f"{x:.{max(0, 2 - int(math.floor(math.log10(abs(x)))))}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def _dec(x: float, places: int = 2, fixed: bool = False) -> str:
    """A dB figure to `places` decimals: all of them (fixed), or with the trailing zeros dropped; never "-0"."""
    s = f"{x:.{places}f}"
    if float(s) == 0:
        s = f"{0.0:.{places}f}"
    return s if fixed else (s.rstrip("0").rstrip(".") if "." in s else s)


PREFIXES = ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"))


def fmt(x: float, unit: str) -> str:
    """A level in words, readable: 3 significant figures, in its own unit while that reads plainly ('1 V', '0.5 V',
    '5 mV', '1000 W'), else with the prefix that does ('10 µV', '1 µW'); dBV to 2 decimals at most ('-46 dBV')."""
    if unit == "dBV":
        return f"{_dec(x)} dBV"
    if x == 0 or 0.01 <= abs(x) < 1e4:
        return f"{_fig(x)} {unit}"
    base, b = ("V", _to_volts(x, unit)) if unit in VOLT_UNITS else ("W", _to_watts(x, unit))
    if 1.0 <= abs(b) < 1e4:
        return f"{_fig(b)} {base}"
    k, p = next(((k, p) for k, p in PREFIXES if abs(b) >= k), PREFIXES[-1])
    return f"{_fig(b / k)} {p}{base}"


# -- checking what a recipe declares -------------------------------------------------------------------------------------
def _check_stated(d: dict, where: str) -> Dict[str, float]:
    st = {STATED[k]: _in_bounds(_num(d[k], f"{where}: {k}"), STATED[k], f"{where}: {k}") for k in STATED if k in d}
    if not st:
        raise LevelError(f"{where}: give the level in V, mV, dBV, W or mW")
    kinds = {u in VOLT_UNITS for u in st}
    if len(kinds) > 1:
        raise LevelError(f"{where}: a level is a voltage or a power, not both (which is which depends on the load)")
    units = list(st)
    for u in units[1:]:
        if _db_apart(st[units[0]], units[0], st[u], u) > 0.05:
            raise LevelError(f"{where}: {fmt(st[units[0]], units[0])} and {fmt(st[u], u)} aren't the same level")
    return st


def _check_choice(c: Any, where: str, pids: List[str], pid: str, switch: bool = False) -> dict:
    if not isinstance(c, dict):
        raise LevelError(f"{where}: an entry is an object: {{id, label, short?, volts | mv | dbv | watts | mw | rated | same}}")
    cid = c.get("id")
    if not isinstance(cid, str) or not CID.match(cid):
        raise LevelError(f"{where}: an entry's id is lower-case letters, digits, dots and dashes (24 at most)")
    label = c.get("label")
    if label is not None and not isinstance(label, str):
        raise LevelError(f"{where}: entry {cid!r}: label is text")
    label = (label or "").strip()
    if not label:
        raise LevelError(f"{where}: entry {cid!r} needs a label")
    if c.get("short") is not None and not isinstance(c["short"], str):
        raise LevelError(f"{where}: entry {cid!r}: short is text")
    out = {"id": cid, "label": label[:80], "short": ((c.get("short") or "").strip() or label)[:30]}
    ch = f"the entry “{out['label']}”"                  # named as the person reads it, from here on
    if switch:                                          # a switch's entry says only whether its steps run
        extra = [k for k in c if k not in ("id", "label", "short", "on")]
        if extra:
            raise LevelError(f"{where}: {ch} has no field {extra[0]!r}: a switch's entry is {{id, label, short?, on}}")
        if not isinstance(c.get("on"), bool):
            raise LevelError(f"{where}: {ch}: on is true (the steps it switches run) or false (they don't)")
        out["on"] = c["on"]
        return out
    known = set(STATED) | {"id", "label", "short", "rated", "else", "same", "keep", "at"}
    extra = [k for k in c if k not in known]
    if extra:
        raise LevelError(f"{where}: {ch} has no field {extra[0]!r}")
    ways = [w for w in ("stated", "rated", "same") if (w == "stated" and any(k in c for k in STATED)) or (w != "stated" and w in c)]
    if len(ways) != 1:
        raise LevelError(f"{where}: {ch} states its level one way: in units, as rated, or the same as another level")
    if ways[0] == "stated":
        if any(k in c for k in ("else", "keep", "at")):
            raise LevelError(f"{where}: {ch}: else, keep and at go with rated or same")
        for k in STATED:
            if k in c:
                out[k] = c[k]
        _check_stated(out, f"{where}: {ch}")
    elif ways[0] == "rated":
        out["rated"] = _num(c["rated"], f"{where}: {ch}: rated (dB from the rated output)")
        if not -60.0 <= out["rated"] <= 6.0:
            raise LevelError(f"{where}: {ch}: rated is between -60 and +6 dB")
        if c.get("else") is not None:
            if not isinstance(c["else"], dict):
                raise LevelError(f"{where}: {ch}: else is a level in units, {{\"volts\": 1}}")
            _check_stated(c["else"], f"{where}: {ch}: else")
            out["else"] = {k: c["else"][k] for k in STATED if k in c["else"]}
        if any(k in c for k in ("keep", "at")):
            raise LevelError(f"{where}: {ch}: keep and at go with same")
    else:
        other = c.get("same")
        if other == pid:
            raise LevelError(f"{where}: {ch}: same names this level itself: it names another level of this sequence, "
                             + (", ".join(repr(q) for q in pids if q != pid) or "and the sequence has no other"))
        if other not in pids:
            raise LevelError(f"{where}: {ch}: same names {other!r}, and the sequence has no level of that name: it names another level of this sequence, "
                             + (", ".join(repr(q) for q in pids if q != pid) or "and the sequence has no other"))
        if c.get("keep") not in ("V", "W"):
            raise LevelError(f"{where}: {ch}: keep is \"V\" (the same voltage) or \"W\" (the same power)")
        at = _num(c.get("at"), f"{where}: {ch}: at (the load, ohms, the other level is set into)")
        if not 0.1 <= at <= 1e6:
            raise LevelError(f"{where}: {ch}: at is between 0.1 ohm and 1 Mohm")
        out.update(same=other, keep=c["keep"], at=at)
        if not (c.get("short") or "").strip():           # its words where what it comes to can't be worked out: the rule
            out["short"] = same_rule(out)[:30]
    return out


def same_rule(c: dict) -> str:
    """A choice held the same as another level, its rule in words, from its keep and at: "same power as 330 Ω", "same V
    as 330 Ω"."""
    from .words import ohms
    return f"same {'power' if c['keep'] == 'W' else 'V'} as {ohms(float(c['at']))}"


def check(levels: Any) -> dict:
    """A recipe's "levels" as they will be kept, or LevelError saying what is wrong. {} or None: no levels."""
    if levels in (None, {}):
        return {}
    if not isinstance(levels, dict):
        raise LevelError("levels is an object: {\"level\": {label, default, choices: [...], custom?}}")
    if len(levels) > MAX_LEVELS:
        raise LevelError(f"a sequence has {MAX_LEVELS} levels at most")
    pids = list(levels)
    out = {}
    labels: Dict[str, str] = {}
    for pid, p in levels.items():
        where = f"level {pid!r}"
        if not isinstance(pid, str) or not PID.match(pid):
            raise LevelError(f"{where}: a level's name is lower-case letters and digits, starting with a letter (16 at most)")
        if not isinstance(p, dict):
            raise LevelError(f"{where}: an object: {{label, default, choices, custom?}}")
        extra = [k for k in p if k not in ("label", "default", "choices", "custom", "side", "switch")]
        if extra:
            raise LevelError(f"{where}: no field {extra[0]!r}")
        if "switch" in p and p["switch"] is not True:
            raise LevelError(f"{where}: switch is true (the level turns steps on or off) or left out")
        switch = p.get("switch") is True
        if switch and any(k in p for k in ("custom", "side")):
            raise LevelError(f"{where}: a switch has no {'custom' if 'custom' in p else 'side'}: it turns steps on or off")
        side = p.get("side")
        if side is not None and side not in SIDES:
            raise LevelError(f"{where}: side is \"output\" (the device's output level) or \"input\" (what the generator plays into it)")
        label = p.get("label")
        if label is not None and not isinstance(label, str):
            raise LevelError(f"{where}: label is text")
        label = (label or "").strip()
        if not label:
            raise LevelError(f"{where}: needs a label")
        where = f"level “{label[:60]}”"               # named as the person reads it, from here on
        if label[:60].casefold() in labels:           # two pulldowns on the card with the same words: which is which?
            raise LevelError(f"levels {labels[label[:60].casefold()]!r} and {pid!r} are both labelled “{label[:60]}”: each level's label is its own")
        labels[label[:60].casefold()] = pid
        ch = p.get("choices")
        if not isinstance(ch, list) or not 1 <= len(ch) <= MAX_CHOICES:
            raise LevelError(f"{where}: choices is a list of 1 to {MAX_CHOICES}")
        choices = [_check_choice(c, where, pids, pid, switch) for c in ch]
        ids = [c["id"] for c in choices]
        if len(set(ids)) != len(ids):
            raise LevelError(f"{where}: two entries share an id")
        if p.get("default") not in ids:
            raise LevelError(f"{where}: default is one of its entries' ids: " + ", ".join(ids))
        if switch:
            if {c["on"] for c in choices} != {True, False}:
                raise LevelError(f"{where}: a switch has an entry that is on and one that is off")
            out[pid] = {"label": label[:60], "default": p["default"], "choices": choices, "switch": True}
            continue
        if any("on" in c for c in ch if isinstance(c, dict)):
            raise LevelError(f"{where}: on goes with a switch's entries (\"switch\": true)")
        custom = p.get("custom")
        if custom is not None and custom not in UNITS:
            raise LevelError(f"{where}: custom is the unit a value of one's own is typed in: " + ", ".join(UNITS) + ", or left out")
        out[pid] = {"label": label[:60], "default": p["default"], "choices": choices}
        if custom is not None:
            out[pid]["custom"] = custom
        if side is not None:
            out[pid]["side"] = side
        if side == "input":                        # the generator plays volts: a power makes no sense on the input side
            check_input(out[pid], {q: x.get("side") for q, x in levels.items() if isinstance(x, dict) and x.get("side")},
                        {q: x.get("label") for q, x in levels.items() if isinstance(x, dict) and isinstance(x.get("label"), str)})
    for pid, p in out.items():                       # "same" refers to a level stated outright, not to another "same"
        for c in p["choices"]:
            if "same" in c and is_switch(out[c["same"]]):
                raise LevelError(f"level “{p['label']}”: the entry “{c['label']}”: “{out[c['same']]['label']}” is a switch, "
                                 f"with no level to be the same as")
            if "same" in c and any("same" in x for x in out[c["same"]]["choices"]):
                raise LevelError(f"level “{p['label']}”: the entry “{c['label']}”: the level it is the same as, “{out[c['same']]['label']}”, "
                                 f"can't itself be the same as another")
    return out


def check_input(p: dict, sides: Optional[Dict[str, str]] = None, labels: Optional[Dict[str, str]] = None) -> None:
    """An input level is a voltage the generator plays: LevelError for a choice, or a value of one's own, that is a
    power, for a choice taken from the rated output (an output quantity), and for one held the same as a level of the
    device's output (`sides`: each level's side, when known; `labels` their labels). `p` a level as check() keeps it."""
    where = f"level “{p['label']}”"
    for c in p["choices"]:
        if any(k in c for k in ("watts", "mw")) or c.get("keep") == "W":
            raise LevelError(f"{where}: an input level is a voltage (V, mV or dBV): the entry “{c['label']}” is a power")
        if "rated" in c:
            raise LevelError(f"{where}: an input level is what the generator plays: the entry “{c['label']}” is taken from "
                             f"the rated output, which is the device's output: state it in V, mV or dBV")
        if "same" in c and (sides or {}).get(c["same"], "input") != "input":
            other = (labels or {}).get(c["same"]) or c["same"]
            raise LevelError(f"{where}: an input level is what the generator plays: the entry “{c['label']}” is the same as "
                             f"“{other}”, a level of the device's output: state it in V, mV or dBV")
    if p.get("custom") in ("W", "mW"):
        raise LevelError(f"{where}: an input level is a voltage: a value of one's own is typed in V, mV or dBV, not {p['custom']}")


def _walk(v: Any, fn):
    """v with every level token replaced by fn(token), looking inside other tokens' objects too."""
    if is_token(v):
        return fn(v)
    if isinstance(v, dict):
        return {k: _walk(x, fn) for k, x in v.items()}
    return v


def tokens(recipe: dict) -> List[Tuple[int, str, str, dict]]:
    """Every level token in a recipe's steps: (step index, group, key, token)."""
    out: List[Tuple[int, str, str, dict]] = []
    for i, st in enumerate(recipe.get("steps") or []):
        for g, kv in ((st or {}).get("settings") or {}).items():
            for k, v in (kv or {}).items() if isinstance(kv, dict) else ():
                _walk(v, lambda t, i=i, g=g, k=k: out.append((i, g, k, t)) or t)
    return out


def check_tokens(recipe: dict, levels: Optional[dict] = None) -> None:
    """Every level token names a level the recipe declares, in a unit, with an offset that makes sense. Raises
    LevelError naming the step and setting. (A bound token, with "is", is the app's own and never comes from outside.)"""
    lv = check(recipe.get("levels")) if levels is None else levels
    for i, g, k, t in tokens(recipe):
        where = f"step {i + 1}: {g}.{k}"
        extra = [x for x in t if x not in TOKEN_KEYS]
        if extra:
            raise LevelError(f"{where}: a level token is {{\"level\": unit, \"dB\"?, \"times\"?, \"param\"?}}, not {extra[0]!r}")
        pid = t.get("param", "level")
        if pid not in lv:
            raise LevelError(f"{where}: the sequence has no level named {pid!r}" + (": declare it under levels" if not lv else ""))
        if is_switch(lv[pid]):
            raise LevelError(f"{where}: “{lv[pid]['label']}” is a switch: it turns steps on or off, and has no level for "
                             f"a setting to follow")
        if "dB" in t and not -60.0 <= _num(t["dB"], f"{where}: dB") <= 60.0:
            raise LevelError(f"{where}: dB is between -60 and +60")
        if "times" in t:
            if t["level"] == "dBV":
                raise LevelError(f"{where}: times goes with V, mV, W or mW, not dBV (use dB)")
            if not 0.01 <= _num(t["times"], f"{where}: times") <= 100.0:
                raise LevelError(f"{where}: times is between 0.01 and 100")


# -- choosing ------------------------------------------------------------------------------------------------------------
def default_picks(levels: dict) -> Dict[str, Any]:
    return {pid: p["default"] for pid, p in (levels or {}).items()}


def picks(levels: dict, asked: Optional[dict] = None) -> Dict[str, Any]:
    """The choice for each level: what was asked ({name: choice id, or a number in its custom unit}) or the default."""
    levels = levels or {}
    asked = asked or {}
    if not isinstance(asked, dict):
        raise LevelError("levels is an object: {name: an entry's id, or a number in the level's own unit}")
    for pid in asked:
        if pid not in levels:
            raise LevelError(f"this sequence has no level {pid!r}" + (": it has " + ", ".join(levels) if levels else ": it has none"))
    out = {}
    for pid, p in levels.items():
        v = asked.get(pid, p["default"])
        offered = ", ".join(f"{c['id']} ({c['short']})" for c in p["choices"])
        if isinstance(v, str) and not any(c["id"] == v for c in p["choices"]):
            try:
                v = float(v)                          # a number typed as text, for a level of one's own
            except ValueError:
                raise LevelError(f"{p['label']}: no entry {v!r}: one of {offered}"
                                 + (f", or a number in {p['custom']} (with a decimal point)" if p.get("custom") else "")) from None
        if not isinstance(v, str):
            if not p.get("custom"):
                raise LevelError(f"{p['label']}: choose one of {offered} (it takes no value of one's own)")
            v = _in_bounds(_num(v, p["label"]), p["custom"], p["label"])
        out[pid] = v
    return out


def short(levels: dict, pid: str, pick: Any, picks: Optional[dict] = None) -> str:
    """A pick in words: a choice's short words, or a value of one's own as fmt() gives it (dBV to 2 decimals, always:
    the card and the step names say the value the run plays). A choice held the same as another level, with `picks`
    (every level's, as picks() gives them): what it comes to at the other level's pick, then its rule, "1 mW (same power
    as 330 Ω)", "0.574 V (same V as 330 Ω)"; its short words alone (the rule, unless the recipe gives its own) when that
    needs the project (the other level is taken from the rated output) or no picks are given."""
    p = levels[pid]
    if isinstance(pick, str):
        c = next(c for c in p["choices"] if c["id"] == pick)
        if "same" in c and picks is not None:
            try:
                other = c["same"]
                vo = _value_object(levels, other, picks.get(other, levels[other]["default"]), {})
                return f"{_said(*_held(c, vo, None, False))} ({same_rule(c)})"
            except (_NeedProject, LevelError, KeyError, StopIteration):
                pass
        return c["short"]
    if p["custom"] == "dBV":
        return f"{_dec(float(pick), 2, fixed=True)} dBV"
    return fmt(float(pick), p["custom"])


def _held(c: dict, other: dict, rated: Optional[Dict[str, float]], known: bool) -> Tuple[float, str]:
    """What a choice held the same as another level comes to (`other`: that level's value object), and the unit it is
    said in: the other level's own unit of the kind kept (1 mW, 5 mW: as that level's words say it), else volts, or
    watts as milliwatts below 1 W. Worked out at the load the other level is held at (`at`); `rated` and `known` as
    _express takes them."""
    own = next((u for u in other.get("stated") or {} if (u in VOLT_UNITS) == (c["keep"] in VOLT_UNITS)), None)
    if own is not None:
        return _express(other, own, c["at"], rated, known)[0], own
    x = _express(other, c["keep"], c["at"], rated, known)[0]
    return (x * 1000.0, "mW") if c["keep"] == "W" and abs(x) < 1.0 else (x, c["keep"])


def _said(x: float, unit: str) -> str:
    """A level worked out, in words, to 3 significant figures."""
    return fmt(float(f"{x:.3g}"), unit)


def _other_unit(x: float, unit: str, load: float) -> str:
    """A level in the other kind's words into `load` ohms: a voltage's power (10 mW, 1.5 W), a power's voltage (0.182 V)."""
    if unit in VOLT_UNITS:
        v = _to_volts(x, unit)
        w = v * v / load
        return _said(w * 1000.0, "mW") if w < 1.0 else _said(w, "W")
    return _said(math.sqrt(_to_watts(x, unit) * load), "V")


def _played_other(vo: dict, unit: str, load: float, rated: Optional[Dict[str, float]]) -> str:
    """A level (its value object) as it plays into `load` ohms, in the other kind's words than `unit`'s, worked out as
    resolve() works it out for a step into that load: a power's voltage (8.16 V), a voltage's power (250 mW, 1.5 W)."""
    if unit in VOLT_UNITS:
        w = _express(vo, "W", load, rated, True)[0]
        return _said(w * 1000.0, "mW") if w < 1.0 else _said(w, "W")
    return _said(_express(vo, "V", load, rated, True)[0], "V")


def _value_object(levels: dict, pid: str, pick: Any, vos: dict) -> dict:
    """The chosen level as the resolver works with it: {"stated": {unit: x}}, {"rated": dB, "else": {...}|None} or
    {"same": <the other level's value object>, "keep": "V"|"W", "at": ohms}."""
    p = levels[pid]
    if not isinstance(pick, str):
        return {"stated": {p["custom"]: float(pick)}}
    c = next(c for c in p["choices"] if c["id"] == pick)
    if "rated" in c:
        return {"rated": c["rated"], "else": {"stated": {STATED[k]: float(c["else"][k]) for k in STATED if k in c["else"]}} if c.get("else") else None}
    if "same" in c:
        return {"same": vos[c["same"]], "keep": c["keep"], "at": c["at"]}
    return {"stated": {STATED[k]: float(c[k]) for k in STATED if k in c}}


# -- working a level out -------------------------------------------------------------------------------------------------
def rating(settings: dict) -> Optional[Dict[str, float]]:
    """The rated output on the Project page as a level states it: a power, {"W": 50.0} or {"mW": 100.0}, or a voltage,
    {"V": 2.0}. A level taken from it is of its kind: a power is that power into whatever load a step has connected (a
    third of 50 W is 16.7 W into 8 Ω and into 4 Ω alike), a voltage that voltage. None when the project gives none to
    work from (engine.rated_dbv: none given, no device connected, or watts and no load named; rated_missing says why)."""
    from . import engine as E
    if E.rated_dbv(settings or {}) is None:
        return None
    sess = settings["session"]
    unit = sess.get("ratedUnit", "W")
    return {unit if unit in ("V", "mW") else "W": float(sess["rated"])}


def _rated_by(rated: Dict[str, float], db: float) -> Dict[str, float]:
    """The rated output (as rating() gives it) `db` dB up or down, stated in its own kind: a power in watts, a voltage
    in dBV."""
    (u, x), = rated.items()
    if u in POWER_UNITS:
        return {"W": _to_watts(x, u) * 10 ** (db / 10.0)}
    return {"dBV": 20 * math.log10(_to_volts(x, u)) + db}


def _express(vo: dict, unit: str, load: Optional[float], rated: Optional[Dict[str, float]], known: bool,
             none_why: str = "the Project page gives none") -> Tuple[float, bool]:
    """The level in `unit`, and whether it is exactly as a choice stated it. `known` False: the project isn't (apply
    time), and anything that needs it raises _NeedProject; True: load (the load the level is put into: 0, none named)
    and rated (the rated output as rating() gives it, a power or a voltage; None: none given, `none_why` saying why)
    are the project's. A level from a rating in watts is that power into `load`, one from a rating in volts that
    voltage."""
    if "stated" in vo:
        st = vo["stated"]
        if unit in st:
            return st[unit], True
        fam = [u for u in st if (u in VOLT_UNITS) == (unit in VOLT_UNITS)]
        if fam:
            u0 = fam[0]
            x = _from_volts(_to_volts(st[u0], u0), unit) if unit in VOLT_UNITS else _from_watts(_to_watts(st[u0], u0), unit)
            return x, False
        if load is None:                              # apply time: the project's load isn't known yet
            raise _NeedProject()
        if load <= 0:
            u0 = next(iter(st))
            raise LevelError(load_missing(fmt(st[u0], u0), "volts" if u0 in POWER_UNITS else "watts"))
        u0 = next(iter(st))
        if u0 in VOLT_UNITS:
            v = _to_volts(st[u0], u0)
            return _from_watts(v * v / load, unit), False
        w = _to_watts(st[u0], u0)
        return _from_volts(math.sqrt(w * load), unit), False
    if "rated" in vo:
        if not known:
            raise _NeedProject()
        if rated is None:
            if vo.get("else"):
                return _express(vo["else"], unit, load, rated, known, none_why)[0], False
            raise LevelError(f"this level is set from the rated output, and {none_why}")
        return _express({"stated": _rated_by(rated, vo["rated"])}, unit, load, rated, known, none_why)[0], False
    if "same" in vo:
        held, _ = _express(vo["same"], vo["keep"], vo["at"], rated, known, none_why)        # the other level, into its own load
        return _express({"stated": {vo["keep"]: held}}, unit, load, rated, known, none_why)[0], False
    raise LevelError(f"not a level: {vo!r}")


def load_missing(what: str, alt: Optional[str] = None) -> str:
    """The one message for a value that needs the load and has none: "1 mW needs the load on the device's output: name
    it on the Project page, or choose a level in volts" (`alt`: the other kind of level that needs none)."""
    return f"{what} needs the load on the device's output: name it on the Project page" + (f", or choose a level in {alt}" if alt else "")


def with_load(settings: dict, load: float) -> dict:
    """The settings with another load connected (a recipe step's), as the step will run: session.load that load, and the
    rating still the one the Project page states, into the load it names (session.ratedLoad kept, or set to the load
    named until now), so its words read "50 W into 8 Ω" and an S/N is still stated against its voltage, while a level
    taken from it is a power into the load connected (rating()). With no load named until now, ratedLoad -1: the
    rating is into none, and no load a step connects stands in for it (a rating in watts can't be worked out, and an
    entry from it takes its else), until the person names one on the Project page."""
    sess = dict((settings or {}).get("session") or {})
    if float(sess.get("ratedLoad") or 0.0) == 0:
        named = float(sess.get("load") or 0.0)
        sess["ratedLoad"] = named if named > 0 else -1.0
    sess["load"] = float(load)
    return dict(settings or {}, session=sess)


def _finish(x: float, t: dict, exact: bool) -> float:
    unit, db, times = t["level"], float(t.get("dB") or 0.0), float(t.get("times") or 1.0)
    if db:
        x = x + db if unit == "dBV" else x * 10 ** (db / (10.0 if unit in POWER_UNITS else 20.0))
    if times != 1.0:
        x = x * times
    if exact and not db and times == 1.0:
        return x
    return round(x, 3) if unit == "dBV" else float(f"{x:.4g}")


def target_unit(place: str, token_unit: str) -> Optional[str]:
    """The unit a level token is worked out in where it sits (`place`: its setting's unit, or "mV" inside fromGain's
    mv): the place's own unit when the token's is of the same kind (V, mV and dBV among themselves, W and mW), V for a
    volts token on a peak-to-peak setting (Vpp: the token's times is the waveform's peak to peak over its RMS); None
    for a token across kinds (watts on a setting in volts), which the recipe check refuses."""
    if place in UNITS and (place in VOLT_UNITS) == (token_unit in VOLT_UNITS):
        return place
    if place == "Vpp" and token_unit in ("V", "mV"):
        return "V"
    return None


def as_unit(t: dict, unit: Optional[str]) -> dict:
    """A level token worked out in `unit` (of the same kind as its own) in place of its own: the same level, its dB
    and times kept (times becomes dB in dBV). None or its own unit: the token as it is."""
    if unit is None or unit == t.get("level"):
        return t
    out = dict(t, level=unit)
    if unit == "dBV" and "times" in out:
        out["dB"] = float(out.get("dB") or 0.0) + 20 * math.log10(float(out.pop("times")))
    return out


def setting_unit(group: str, key: str) -> str:
    """A setting's unit (settings.SCHEMA), "" for one the schema doesn't have."""
    from . import settings as ST
    f = (ST.SCHEMA.get(group) or {}).get(key)
    return f.unit if f is not None else ""


def at_place(g: str, k: str, v: Any, fn) -> Any:
    """A setting's value with fn(token) in place of each level token, every token first made the unit of its place
    (target_unit): the setting's unit as the value itself, or as the else of fromGain, rated or ratedDbv; mV in
    fromGain's mv. A token anywhere else (the recipe check refuses it) is passed as it is."""
    place = setting_unit(g, k)

    def at(t, unit):
        return fn(as_unit(t, target_unit(unit, t["level"])))
    if is_token(v):
        return at(v, place)
    if not isinstance(v, dict):
        return v
    out = {}
    for key, x in v.items():
        if key == "fromGain" and isinstance(x, dict):
            out[key] = {kk: at(xx, "mV") if kk == "mv" and is_token(xx) else at(xx, place) if kk == "else" and is_token(xx) else _walk(xx, fn)
                        for kk, xx in x.items()}
        elif key == "else" and is_token(x) and ("rated" in v or "ratedDbv" in v):
            out[key] = at(x, place)
        else:
            out[key] = _walk(x, fn)
    return out


def apply(recipe: dict, asked: Optional[dict] = None) -> dict:
    """A copy of the recipe bound to its levels (the defaults, or what `asked` chooses): {name} placeholders in its
    about, needs and its steps' names and questions made words, every level token a plain value where nothing of
    the project is needed and a bound token ({"level", "dB"?, "times"?, "is"}) where it is, and "picks" and
    "levelText" ({name: the choice, its words}) added. A recipe without levels comes back as it was, with empty picks;
    a token in one is an error."""
    r = copy.deepcopy(recipe)
    lv = check(r.get("levels"))
    check_tokens(r, lv)
    pk = picks(lv, asked)
    vos: Dict[str, dict] = {}
    def held(q):                                      # a level chosen as the same as another: worked out after it
        return isinstance(pk[q], str) and "same" in next(c for c in lv[q]["choices"] if c["id"] == pk[q])
    for pid in [q for q in lv if not held(q)] + [q for q in lv if held(q)]:
        if not is_switch(lv[pid]):                    # a switch gives no value: it marks steps off below
            vos[pid] = _value_object(lv, pid, pk[pid], vos)
    words = {pid: short(lv, pid, pk[pid], pk) for pid in lv}

    def sub(s):
        return PLACEHOLDER.sub(lambda m: words.get(m.group(1), m.group(0)), s) if isinstance(s, str) else s

    def bind(t):
        vo = vos[t.get("param", "level")]
        try:
            x, exact = _express(vo, t["level"], None, None, False)
        except _NeedProject:
            out = {k: t[k] for k in TOKEN_KEYS if k in t and k != "param"}
            out["is"] = copy.deepcopy(vo)
            return out
        return _finish(x, t, exact)

    for k in TEXT_RECIPE_KEYS:
        if k in r:
            r[k] = sub(r[k])
    for st in r.get("steps") or []:
        for k in TEXT_STEP_KEYS:
            if k in st:
                st[k] = sub(st[k])
        if isinstance(st.get("settings"), dict):
            st["settings"] = {g: ({k: at_place(g, k, v, bind) for k, v in kv.items()} if isinstance(kv, dict) else kv) for g, kv in st["settings"].items()}
        sw = st.get("switch")
        st.pop("off", None)
        if isinstance(sw, str) and is_switch(lv.get(sw)) and not switched_on(lv, sw, pk[sw]):
            # kept in its place, so every index into the steps still holds; the run's plan leaves it out
            st["off"] = True
    if lv:
        r["levels"] = lv
    r["picks"], r["levelText"] = pk, words
    return r


def resolve(token: dict, settings: dict) -> float:
    """A bound token's value against the project as it stands (its load, its rated output)."""
    if not is_bound(token):
        raise LevelError("a level token is bound to the sequence's entry (levels.apply) before it is worked out")
    from . import engine as E
    sess = (settings or {}).get("session") or {}
    load = E.load_ohms({"session": sess})           # none with nothing connected, whatever load was named before
    # a level is what it is stated as into the load connected: from a rating of 50 W (into the 8 Ω the Project page
    # names) a third is 16.7 W into the 4 Ω a step connects, 8.16 V, and a level "the same as" another asks for it at
    # its own load
    x, exact = _express(token["is"], token["level"], load, rating(settings), True, rated_missing(settings))
    return _finish(x, token, exact)


def rated_as(db: float, unit: str, settings: dict) -> float:
    """The rated output (Project page) `db` dB up or down in `unit` (V, mV, dBV, W or mW), as a step plays it into the
    load connected: a rating in watts is that power into it, one in volts that voltage; not rounded. LevelError when
    the project gives no rating (rated_missing says why), or when the rating's kind isn't the unit's and no load is
    connected to turn one into the other."""
    from . import engine as E
    sess = (settings or {}).get("session") or {}
    return _express({"rated": float(db), "else": None}, unit, E.load_ohms({"session": sess}), rating(settings), True,
                    rated_missing(settings))[0]


def level_loads(steps: Any, each: bool = False) -> Dict[str, Any]:
    """The load each level's steps run into, as the recipe's steps connect it (a step's load stays connected for the
    steps after it): {level: ohms}; 0 for a level whose steps run into more than one load. A level whose steps all run
    into the load the Project page names (no step has connected one before them) is left out. `each`: every load each
    level's steps run into instead, once each in the order they first come, None for the Project page's: {level:
    [None, 4.0]}, every level a step follows given. `steps` as a recipe has them, as written (their tokens in settings)
    or as the window and the API give them (in settingsTpl)."""
    seen: Dict[str, list] = {}
    load: Optional[float] = None
    for st in steps if isinstance(steps, list) else ():
        if not isinstance(st, dict):
            continue
        if st.get("load") is not None:
            try:
                load = float(st["load"])
            except (TypeError, ValueError, OverflowError):
                pass
        held = st.get("settingsTpl") if isinstance(st.get("settingsTpl"), dict) else st.get("settings")
        for _, _, _, t in tokens({"steps": [{"settings": held if isinstance(held, dict) else {}}]}):
            into = seen.setdefault(t.get("param", "level"), [])
            if load not in into:
                into.append(load)
    if each:
        return seen
    return {pid: (s[0] if len(s) == 1 else 0.0) for pid, s in seen.items() if s != [None]}


def second_loads(steps: Any, page: Optional[dict] = None, presets: Optional[dict] = None, order: Optional[List[int]] = None,
                 here: Optional[float] = None) -> Dict[str, List[Tuple[Optional[float], Any, Optional[str]]]]:
    """Output impedance's second loads, by the level its step's output level follows: {level: [(the load the step runs
    into first, as level_loads() has it, None for the Project page's; its second load, a number or {"timesLoad": x},
    None for the page's; its side, None for the page's)]}, each once. The second pass plays the generator level the
    first set, into the second load: a level in watts is that power into the first load only (twice it into half the
    load). `steps` as level_loads() takes them.

    The second load and the side are the ones the step will actually set (final pass, L3): its own, else its saved
    setup's (`presets`: Output impedance's saved setups by name, {name: {"settings": {...}}}), else the app's defaults
    where the step starts from them (`base` "defaults"), else the page's as the steps before it leave it: `page`, the
    Output impedance settings as the Project page has them, carried through the steps (an Output impedance step with no
    settings of its own among them: its saved setup or its defaults move the page all the same) in the order the run takes them
    (`order`: the steps' indexes, a step of every round once per round; the recipe's order when not given), a second load
    a step gives relative to its first load worked out there (`here`: the Project page's load, for a step that names
    none). Without `page`, what the step doesn't give itself or by its defaults stays None, the page's as it stands."""
    from . import settings as ST
    steps = steps if isinstance(steps, list) else []
    firsts: List[Optional[float]] = []
    load: Optional[float] = None
    for st in steps:
        if isinstance(st, dict) and st.get("load") is not None:
            try:
                load = float(st["load"])
            except (TypeError, ValueError, OverflowError):
                pass
        firsts.append(load)
    walk = isinstance(page, dict)
    z: Dict[str, Any] = {"load2": page.get("load2"), "side": page.get("side")} if walk else {"load2": None, "side": None}
    out: Dict[str, List[Tuple[Optional[float], Any, Optional[str]]]] = {}
    for i in (order if order is not None else range(len(steps))):
        st = steps[i] if isinstance(i, int) and 0 <= i < len(steps) else None
        if not isinstance(st, dict):
            continue
        if st.get("meas") != "zout":
            continue
        held = st.get("settingsTpl") if isinstance(st.get("settingsTpl"), dict) else st.get("settings")
        g = (held or {}).get("zout") if isinstance(held, dict) else None
        g = g if isinstance(g, dict) else {}           # one with no settings of its own: its defaults and saved setup still move the page
        cur = ({"load2": ST.SCHEMA["zout"]["load2"].default, "side": ST.SCHEMA["zout"]["side"].default}
               if st.get("base") == "defaults" else dict(z))
        saved = (((presets or {}).get(st.get("preset")) or {}).get("settings") or {}) if st.get("preset") else {}
        for k in ("load2", "side"):
            if isinstance(saved, dict) and k in saved:
                cur[k] = saved[k]
            if k in g and not is_token(g[k]):
                cur[k] = g[k]
        for k in ("outW", "outV"):
            if is_token(g.get(k)):
                item = (firsts[i], cur["load2"], cur["side"])
                got = out.setdefault(g[k].get("param", "level"), [])
                if item not in got:
                    got.append(item)
        if walk:                                       # the page as this step leaves it, a relative second load worked out
            l2, f = cur["load2"], firsts[i] if firsts[i] is not None else here
            if isinstance(l2, dict):
                try:
                    l2 = float(f) * float(l2["timesLoad"]) if f else None
                except (TypeError, ValueError, KeyError):
                    l2 = None
            z = {"load2": l2 if l2 is not None else z.get("load2"), "side": cur["side"]}
    return out


def worked(levels: Any, settings: dict, asked: Optional[dict] = None, loads: Optional[Dict[str, Any]] = None,
           seconds: Optional[Dict[str, list]] = None) -> Dict[str, Dict[str, str]]:
    """What each entry worked out from the project (from the rated output, or the same as another level) comes to as the
    project stands, in words: "3.33 W" (a rated output in watts is given in watts, one in volts in volts), or what it
    needs, "needs the load" or "needs the rated output". Where the level's steps run into a load other than the one
    the rating names, beside it the other kind into each load they run into, a power being that power into any load:
    "16.7 W (8.16 V into 4 Ω)", "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)", "2 V (1 W into 4 Ω)". A level held the
    same as another says what it keeps (in the other level's own unit) and beside it the other kind into the load its
    own steps run into, "1 mW (0.182 V)", "0.574 V (10 mW)" (with none named, the first figure stands alone); and an
    entry stated in watts or milliwatts of a level another is held the same as says its voltage into the load it is
    held at, "0.574 V", or, where its own steps run into another load as well, its power and its voltage into each, the
    held-at one among them, "1 W (2.83 V into 8 Ω, 2 V into 4 Ω)". With no rating given, an entry from it that falls back to its `else` says the else in its own
    unit, and the other kind into each load as it plays there: "1 V (250 mW into 4 Ω)". `loads`: level_loads() of the
    recipe's steps, with each (every load a level's steps run into: an entry held the same as another whose steps run
    into more than one gives the other kind into each, "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)") or without (a
    level whose steps run into more than one, 0, gets no second figure); a level they leave out, or None among its
    loads, runs into the Project page's load as it stands; not given: no second figure. `seconds`: second_loads() of
    the steps: an entry that is a power (from a rating in watts or a power held, or stated in watts) of a level an
    Output impedance step follows says, besides, the power its second load takes at the level the first set, "3.33 W
    (Output impedance’s second load: 6.67 W into 4 Ω)", the most it takes; into a larger second load that is the least,
    with the most the output's own impedance can raise it to, "2 W (Output impedance’s second load: at least 1 W into
    16 Ω, up to 4 W with the output’s own impedance; the run stops if it passes the rating Saved loads gives it)"; a
    voltage is that voltage there too, as it says. {level:
    {choice id: words}}, only for levels that have such an entry; {} for levels that aren't sound. `asked`: the picks the levels are at (an entry held the same as another level follows that level's
    pick; their defaults otherwise)."""
    from . import engine as E
    try:
        lv = check(levels)
        pk = picks(lv, asked)
    except LevelError:
        return {}
    from .words import ohms
    settings = settings or {}
    sess = settings.get("session") or {}
    r0 = rating(settings)
    load = E.rated_load(settings) if sess.get("dut") == "device" else 0.0     # the load the rating is into
    here = E.load_ohms({"session": sess})
    vos: Dict[str, dict] = {}

    def held(q):
        return isinstance(pk[q], str) and "same" in next(c for c in lv[q]["choices"] if c["id"] == pk[q])
    for pid in [q for q in lv if not held(q)] + [q for q in lv if held(q)]:
        vos[pid] = _value_object(lv, pid, pk[pid], vos)
    held_at: Dict[str, set] = {}                    # a level another is held the same as: the loads it is held at
    for p in lv.values():
        for c in p["choices"]:
            if "same" in c:
                held_at.setdefault(c["same"], set()).add(c["at"])

    def into(pid: str) -> List[float]:
        """The loads the level's steps run into as the project stands, each once ([]: not known)."""
        v = loads.get(pid) if loads is not None else 0.0
        got: List[float] = []
        for x in v if isinstance(v, list) else [v]:
            x = here if x is None else float(x)
            if x > 0 and not any(abs(x - y) <= 1e-9 * max(x, 1.0) for y in got):
                got.append(x)
        return got

    page = settings.get("zout") or {}

    def second(pid: str) -> List[Tuple[float, float]]:
        """(first load, second load) of each Output impedance step the level's output level follows, as the project
        stands: none on the input side, or for a second pass with no load."""
        got: List[Tuple[float, float]] = []
        for first, load2, side in (seconds or {}).get(pid) or ():
            if (side if side is not None else page.get("side", "Output")) == "Input":
                continue
            f = here if first is None else float(first)
            spec = page.get("load2", 0.0) if load2 is None else load2
            try:
                r2 = f * float(spec["timesLoad"]) if isinstance(spec, dict) else float(spec)
            except (TypeError, ValueError, KeyError):
                continue
            if f > 0 and r2 > 0 and abs(r2 - f) > 1e-9 * max(f, 1.0) and (f, r2) not in got:
                got.append((f, r2))
        return got

    out: Dict[str, Dict[str, str]] = {}
    for pid, p in lv.items():
        there, secs = into(pid), second(pid)
        for c in p["choices"]:
            power = False                               # the entry is a power: its second load takes another
            try:
                if "rated" in c:
                    vo = _value_object(lv, pid, c["id"], vos)
                    if r0 is None and vo.get("else"):
                        # no rating: the entry plays its `else` as stated, 1 V a voltage into any load, in its own unit
                        unit = next(iter(vo["else"]["stated"]))
                    else:
                        unit = sess.get("ratedUnit", "W") if sess.get("ratedUnit", "W") in ("V", "mW") else "W"
                    x, _ = _express(vo, unit, load, r0, True, rated_missing(settings))
                    words, power = _said(x, unit), unit in POWER_UNITS
                    if any(abs(l - load) > 1e-9 * max(l, 1.0) for l in there):     # a step into another load: both units
                        words += " (" + ", ".join(f"{_played_other(vo, unit, l, r0)} into {ohms(l)}" for l in there) + ")"
                elif "same" in c:
                    x, unit = _held(c, vos[c["same"]], r0, True)
                    words, power = _said(x, unit), unit in POWER_UNITS
                    if len(there) == 1:                 # into the one load its steps run into: "1 mW (0.182 V)"
                        words += f" ({_other_unit(x, unit, there[0])})"
                    elif there:                         # into each: "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)"
                        words += " (" + ", ".join(f"{_other_unit(x, unit, l)} into {ohms(l)}" for l in there) + ")"
                elif any(k in c for k in ("watts", "mw")) and (len(held_at.get(pid, ())) == 1 or secs):
                    k = "watts" if "watts" in c else "mw"
                    x, unit, power = float(c[k]), STATED[k], True
                    at = next(iter(held_at[pid])) if len(held_at.get(pid, ())) == 1 else None
                    if at is not None and not secs and all(abs(l - at) <= 1e-9 * max(l, 1.0) for l in there):
                        words = _other_unit(x, unit, at)        # into the load it is held at alone: "0.574 V"
                    elif at is not None:                # into others too: its voltage into each, the held-at load among them
                        each = there + ([] if any(abs(l - at) <= 1e-9 * max(l, 1.0) for l in there) else [at])
                        words = _said(x, unit) + " (" + ", ".join(f"{_other_unit(x, unit, l)} into {ohms(l)}" for l in each) + ")"
                    else:                               # held by none: the second load below is what it adds
                        words = _said(x, unit)
                else:
                    continue
                if power and secs:                      # Output impedance's second load, at the level the first set
                    vo = _value_object(lv, pid, c["id"], vos)
                    # into a smaller one the output's own impedance only lowers the voltage, so V² ÷ R2 is the most it
                    # takes; into a larger one it raises it, up to R2 ÷ R1 times (an output impedance far above both),
                    # so that is the least, and the run stops at the rating Saved loads gives it (zout.acquire)
                    each = []
                    for f, r2 in secs:
                        v1 = _express(vo, 'V', f, r0, True, rated_missing(settings))[0]
                        each.append(f"{_other_unit(v1, 'V', r2)} into {ohms(r2)}" if r2 < f else
                                    f"at least {_other_unit(v1, 'V', r2)} into {ohms(r2)}, up to "
                                    f"{_other_unit(v1 * r2 / f, 'V', r2)} with the output’s own impedance")
                    larger = any(r2 > f for f, r2 in secs)
                    took = ("; ".join(each) + "; the run stops if it passes the rating Saved loads gives it") if larger else ", ".join(each)
                    clause = "Output impedance’s second load: " + took
                    words = words[:-1] + "; " + clause + ")" if words.endswith(")") else words + " (" + clause + ")"
            except LevelError as e:
                words = "needs the load" if "needs the load" in str(e) or "names no load" in str(e) else "needs the rated output"
            out.setdefault(pid, {})[c["id"]] = words
    return out


def rated_unplaced(settings: dict) -> bool:
    """Whether the Project page gives a rated output that can't be worked out: one in watts or milliwatts with no load
    named that it is into (no load a recipe's step connects stands in for it). False with none given, or no device
    connected: then there is no rating at all, and a value capped by it (inputMax's rated) isn't capped."""
    from . import engine as E
    sess = (settings or {}).get("session") or {}
    try:
        given = sess.get("dut") == "device" and float(sess.get("rated") or 0.0) > 0
    except (TypeError, ValueError):
        return False
    return given and E.rated_dbv(settings or {}) is None


def rated_missing(settings: dict) -> str:
    """Why the project gives no rated output to work a level out from, in words, after "and"."""
    sess = (settings or {}).get("session") or {}
    if sess.get("dut") != "device":
        return "the Project page says no device is connected"
    from . import engine as E
    try:
        given = float(sess.get("rated") or 0.0) > 0
    except (TypeError, ValueError):
        given = False
    if given and sess.get("ratedUnit", "W") != "V" and not E.rated_load({"session": sess}) > 0:     # watts (or milliwatts)
        return "the Project page gives it in watts and names no load to put them into"
    return "the Project page gives none"


def unmet(applied: dict, settings: dict) -> Optional[str]:
    """Why a bound recipe's levels can't be worked out as the project stands, or None: each step's bound tokens worked
    out with the load the recipe will have connected by then. (Before a run the controller works every step out, its
    relative values and settings too: Controller._recipe_unfit.)"""
    s = settings or {}
    for i, st in enumerate(applied.get("steps") or []):
        if st.get("load") is not None:
            s = with_load(s, float(st["load"]))
        found: List[dict] = []
        for kv in (st.get("settings") or {}).values():
            for v in (kv or {}).values() if isinstance(kv, dict) else ():
                _walk(v, lambda t: found.append(t) or t)
        for t in found:
            if is_bound(t):
                try:
                    resolve(t, s)
                except LevelError as e:
                    return f"Step {i + 1}, {st.get('name') or st.get('meas')}: {e}"
    return None


def describe(token: dict, levels: Optional[dict] = None) -> str:
    """A level token in words, for the window: "the measurement level, in volts, 6 dB down"."""
    pid = token.get("param", "level")
    name = ((levels or {}).get(pid) or {}).get("label") or pid
    unit = {"V": "volts", "mV": "millivolts", "dBV": "dBV", "W": "watts", "mW": "milliwatts"}[token["level"]]
    out = f"{name[0].lower() + name[1:]}, in {unit}"
    db = float(token.get("dB") or 0.0)
    if db:
        out += f", {_dec(abs(db))} dB {'up' if db > 0 else 'down'}"
    if float(token.get("times") or 1.0) != 1.0:
        out += f", times {float(token['times']):g}"
    return out
