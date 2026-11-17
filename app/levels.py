"""Recipe levels: the level a recipe measures at, offered as a choice.

A recipe may declare named levels under "levels", each a short list of choices with a default (and, if it says so, a
value of the person's own in one unit). A step follows one with a level token in place of a value:

    {"level": "V"}                          the chosen level, in volts RMS
    {"level": "dBV", "dB": -6}              6 dB under it, in dBV
    {"level": "V", "times": 2}              twice it, in volts (a square's peak to peak at the same RMS)
    {"level": "W", "param": "level33"}      the level named level33, in watts

and its words with a placeholder, {level} (or {level33}), which becomes the choice's short name. A choice states its
level in volts, millivolts, dBV, watts or milliwatts (in more than one unit of a kind when they are the same level
rounded: 5 mV and -46.0 dBV), as the rated output (Project page) that many dB up or down, or as another level held
at a stated load ("the same voltage as into 330 ohms").

apply() binds a recipe to the chosen levels: placeholders become words, and each token becomes a plain value where
nothing of the project is needed, otherwise a bound token that resolve() works out against the project when the step
runs: the load named on the Project page (after any load the recipe has connected), or its rated output.

This module knows nothing of the rest of the app but engine.rated_dbv, and is pure: nothing is read or written."""
from __future__ import annotations

import copy
import math
import re
from typing import Any, Dict, List, Optional, Tuple

UNITS = ("V", "mV", "dBV", "W", "mW")
SIDES = ("output", "input")                        # a level is the device's output level, or its input (what the generator plays)
STATED = {"volts": "V", "mv": "mV", "dbv": "dBV", "watts": "W", "mw": "mW"}      # a choice's key -> the unit it states
VOLT_UNITS, POWER_UNITS = ("V", "mV", "dBV"), ("W", "mW")
BOUNDS = {"V": (1e-5, 100.0), "mV": (0.01, 1e5), "dBV": (-120.0, 40.0), "W": (1e-6, 1000.0), "mW": (1e-3, 1e6)}
PID = re.compile(r"^[a-z][a-z0-9]{0,15}$")          # a level's name
CID = re.compile(r"^[a-z0-9][a-z0-9.-]{0,23}$")      # a choice's id
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9]{0,15})\}")
MAX_LEVELS, MAX_CHOICES = 4, 12
TOKEN_KEYS = ("level", "dB", "times", "param")
TEXT_STEP_KEYS = ("name", "ask")                     # a step's words that may carry placeholders
TEXT_RECIPE_KEYS = ("about", "needs")


class LevelError(ValueError):
    pass


class _NeedProject(Exception):
    """Working the level out needs the project (its load, its rated output): left as a bound token."""


def is_token(v: Any) -> bool:
    return isinstance(v, dict) and isinstance(v.get("level"), str) and v["level"] in UNITS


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
        raise LevelError(f"{what}: {x:g} {unit} is outside {lo:g} to {hi:g} {unit}")
    return x


def fmt(x: float, unit: str) -> str:
    """A level in words: '1 V', '0.5 V', '1 mW', '-46 dBV'."""
    return f"{float(f'{x:.4g}'):g} {unit}"


# -- checking what a recipe declares -------------------------------------------------------------------------------------
def _check_stated(d: dict, where: str) -> Dict[str, float]:
    st = {STATED[k]: _in_bounds(_num(d[k], f"{where}: {k}"), STATED[k], f"{where}: {k}") for k in STATED if k in d}
    if not st:
        raise LevelError(f"{where}: give the level in volts, mv, dbv, watts or mw")
    kinds = {u in VOLT_UNITS for u in st}
    if len(kinds) > 1:
        raise LevelError(f"{where}: a level is a voltage or a power, not both (which is which depends on the load)")
    units = list(st)
    for u in units[1:]:
        if _db_apart(st[units[0]], units[0], st[u], u) > 0.05:
            raise LevelError(f"{where}: {fmt(st[units[0]], units[0])} and {fmt(st[u], u)} aren't the same level")
    return st


def _check_choice(c: Any, where: str, pids: List[str], pid: str) -> dict:
    if not isinstance(c, dict):
        raise LevelError(f"{where}: a choice is an object: {{id, label, short?, volts | mv | dbv | watts | mw | rated | same}}")
    cid = c.get("id")
    if not isinstance(cid, str) or not CID.match(cid):
        raise LevelError(f"{where}: a choice's id is lower-case letters, digits, dots and dashes (24 at most)")
    label = str(c.get("label") or "").strip()
    if not label:
        raise LevelError(f"{where}: choice {cid!r} needs a label")
    out = {"id": cid, "label": label[:80], "short": (str(c.get("short") or "").strip() or label)[:30]}
    known = set(STATED) | {"id", "label", "short", "rated", "else", "same", "keep", "at"}
    extra = [k for k in c if k not in known]
    if extra:
        raise LevelError(f"{where}: choice {cid!r} has no field {extra[0]!r}")
    ways = [w for w in ("stated", "rated", "same") if (w == "stated" and any(k in c for k in STATED)) or (w != "stated" and w in c)]
    if len(ways) != 1:
        raise LevelError(f"{where}: choice {cid!r} states its level one way: in units, as rated, or the same as another level")
    if ways[0] == "stated":
        if any(k in c for k in ("else", "keep", "at")):
            raise LevelError(f"{where}: choice {cid!r}: else, keep and at go with rated or same")
        for k in STATED:
            if k in c:
                out[k] = c[k]
        _check_stated(out, f"{where}: choice {cid!r}")
    elif ways[0] == "rated":
        out["rated"] = _num(c["rated"], f"{where}: choice {cid!r}: rated (dB from the rated output)")
        if not -60.0 <= out["rated"] <= 6.0:
            raise LevelError(f"{where}: choice {cid!r}: rated is between -60 and +6 dB")
        if c.get("else") is not None:
            if not isinstance(c["else"], dict):
                raise LevelError(f"{where}: choice {cid!r}: else is a level in units, {{\"volts\": 1}}")
            _check_stated(c["else"], f"{where}: choice {cid!r}: else")
            out["else"] = {k: c["else"][k] for k in STATED if k in c["else"]}
        if any(k in c for k in ("keep", "at")):
            raise LevelError(f"{where}: choice {cid!r}: keep and at go with same")
    else:
        other = c.get("same")
        if other == pid or other not in pids:
            raise LevelError(f"{where}: choice {cid!r}: same names another level of this recipe")
        if c.get("keep") not in ("V", "W"):
            raise LevelError(f"{where}: choice {cid!r}: keep is \"V\" (the same voltage) or \"W\" (the same power)")
        at = _num(c.get("at"), f"{where}: choice {cid!r}: at (the load, ohms, the other level is set into)")
        if not 0.1 <= at <= 1e6:
            raise LevelError(f"{where}: choice {cid!r}: at is between 0.1 ohm and 1 Mohm")
        out.update(same=other, keep=c["keep"], at=at)
    return out


def check(levels: Any) -> dict:
    """A recipe's "levels" as they will be kept, or LevelError saying what is wrong. {} or None: no levels."""
    if levels in (None, {}):
        return {}
    if not isinstance(levels, dict):
        raise LevelError("levels is an object: {\"level\": {label, default, choices: [...], custom?}}")
    if len(levels) > MAX_LEVELS:
        raise LevelError(f"a recipe has {MAX_LEVELS} levels at most")
    pids = list(levels)
    out = {}
    for pid, p in levels.items():
        where = f"level {pid!r}"
        if not isinstance(pid, str) or not PID.match(pid):
            raise LevelError(f"{where}: a level's name is lower-case letters and digits, starting with a letter (16 at most)")
        if not isinstance(p, dict):
            raise LevelError(f"{where}: an object: {{label, default, choices, custom?}}")
        extra = [k for k in p if k not in ("label", "default", "choices", "custom", "side")]
        if extra:
            raise LevelError(f"{where}: no field {extra[0]!r}")
        side = p.get("side")
        if side is not None and side not in SIDES:
            raise LevelError(f"{where}: side is \"output\" (the device's output level) or \"input\" (what the generator plays into it)")
        label = str(p.get("label") or "").strip()
        if not label:
            raise LevelError(f"{where}: needs a label")
        ch = p.get("choices")
        if not isinstance(ch, list) or not 1 <= len(ch) <= MAX_CHOICES:
            raise LevelError(f"{where}: choices is a list of 1 to {MAX_CHOICES}")
        choices = [_check_choice(c, where, pids, pid) for c in ch]
        ids = [c["id"] for c in choices]
        if len(set(ids)) != len(ids):
            raise LevelError(f"{where}: two choices share an id")
        if p.get("default") not in ids:
            raise LevelError(f"{where}: default is one of its choices' ids: " + ", ".join(ids))
        custom = p.get("custom")
        if custom is not None and custom not in UNITS:
            raise LevelError(f"{where}: custom is the unit a value of one's own is typed in: " + ", ".join(UNITS) + ", or left out")
        out[pid] = {"label": label[:60], "default": p["default"], "choices": choices}
        if custom is not None:
            out[pid]["custom"] = custom
        if side is not None:
            out[pid]["side"] = side
        if side == "input":                        # the generator plays volts: a power makes no sense on the input side
            for c in choices:
                if any(k in c for k in ("watts", "mw")) or c.get("keep") == "W":
                    raise LevelError(f"{where}: an input level is a voltage (V, mV or dBV): choice {c['id']!r} is a power")
            if custom in ("W", "mW"):
                raise LevelError(f"{where}: an input level is a voltage: a value of one's own is typed in V, mV or dBV, not {custom}")
    for pid, p in out.items():                       # "same" refers to a level stated outright, not to another "same"
        for c in p["choices"]:
            if "same" in c and any("same" in x for x in out[c["same"]]["choices"]):
                raise LevelError(f"level {pid!r}: choice {c['id']!r}: the level it is the same as can't itself be the same as another")
    return out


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
            raise LevelError(f"{where}: the recipe has no level named {pid!r}" + (": declare it under levels" if not lv else ""))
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
        raise LevelError("levels is an object: {name: choice id, or a number in the level's own unit}")
    for pid in asked:
        if pid not in levels:
            raise LevelError(f"this recipe has no level {pid!r}" + (": it has " + ", ".join(levels) if levels else ": it has none"))
    out = {}
    for pid, p in levels.items():
        v = asked.get(pid, p["default"])
        if isinstance(v, str) and not any(c["id"] == v for c in p["choices"]):
            try:
                v = float(v)                          # a number typed as text, for a level of one's own
            except ValueError:
                raise LevelError(f"{p['label']}: no choice {v!r}: " + ", ".join(c["id"] for c in p["choices"])) from None
        if not isinstance(v, str):
            if not p.get("custom"):
                raise LevelError(f"{p['label']}: choose one of " + ", ".join(c["id"] for c in p["choices"]) + " (it takes no value of one's own)")
            v = _in_bounds(_num(v, p["label"]), p["custom"], p["label"])
        out[pid] = v
    return out


def short(levels: dict, pid: str, pick: Any) -> str:
    p = levels[pid]
    if isinstance(pick, str):
        return next(c["short"] for c in p["choices"] if c["id"] == pick)
    return fmt(float(pick), p["custom"])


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
def _express(vo: dict, unit: str, load: Optional[float], rated: Optional[float], known: bool) -> Tuple[float, bool]:
    """The level in `unit`, and whether it is exactly as a choice stated it. `known` False: the project isn't (apply
    time), and anything that needs it raises _NeedProject; True: load (0: none named) and rated (None: none given)
    are the project's."""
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
            raise LevelError(f"this level ({', '.join(fmt(x, u) for u, x in st.items())}) needs the load named on the Project page to be had in {unit}")
        u0 = next(iter(st))
        if u0 in VOLT_UNITS:
            v = _to_volts(st[u0], u0)
            return _from_watts(v * v / load, unit), False
        w = _to_watts(st[u0], u0)
        return _from_volts(math.sqrt(w * load), unit), False
    if "rated" in vo:
        if not known:
            raise _NeedProject()
        rv = rated(load) if callable(rated) else rated          # the rated output as dBV into this load (watts into 8 Ω are more volts than into 4 Ω)
        if rv is None:
            if vo.get("else"):
                return _express(vo["else"], unit, load, rated, known)[0], False
            raise LevelError("this level is set from the rated output, and the Project page gives none")
        return _express({"stated": {"dBV": rv + vo["rated"]}}, unit, load, rated, known)[0], False
    if "same" in vo:
        held, _ = _express(vo["same"], vo["keep"], vo["at"], rated, known)        # the other level, into its own load
        return _express({"stated": {vo["keep"]: held}}, unit, load, rated, known)[0], False
    raise LevelError(f"not a level: {vo!r}")


def _finish(x: float, t: dict, exact: bool) -> float:
    unit, db, times = t["level"], float(t.get("dB") or 0.0), float(t.get("times") or 1.0)
    if db:
        x = x + db if unit == "dBV" else x * 10 ** (db / (10.0 if unit in POWER_UNITS else 20.0))
    if times != 1.0:
        x = x * times
    if exact and not db and times == 1.0:
        return x
    return round(x, 3) if unit == "dBV" else float(f"{x:.4g}")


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
        vos[pid] = _value_object(lv, pid, pk[pid], vos)
    words = {pid: short(lv, pid, pk[pid]) for pid in lv}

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
            st["settings"] = {g: ({k: _walk(v, bind) for k, v in kv.items()} if isinstance(kv, dict) else kv) for g, kv in st["settings"].items()}
    if lv:
        r["levels"] = lv
    r["picks"], r["levelText"] = pk, words
    return r


def resolve(token: dict, settings: dict) -> float:
    """A bound token's value against the project as it stands (its load, its rated output)."""
    if not is_bound(token):
        raise LevelError("a level token is bound to the recipe's choice (levels.apply) before it is worked out")
    from . import engine as E
    sess = (settings or {}).get("session") or {}
    load = float(sess.get("load") or 0.0)
    r0 = E.rated_dbv(settings or {})

    def rated_at(l: Optional[float]) -> Optional[float]:
        """The rated output as dBV into the load l: watts rated into the Project page's load are another voltage into
        another load (a level "the same power as into 8 Ω" asks for it at 8 Ω); volts rated are the same into any."""
        if r0 is None or sess.get("ratedUnit", "W") == "V" or not load or not l or abs(l - load) < 1e-9:
            return r0
        return r0 + 10 * math.log10(l / load)
    x, exact = _express(token["is"], token["level"], load, rated_at, True)
    return _finish(x, token, exact)


def unmet(applied: dict, settings: dict) -> Optional[str]:
    """Why a bound recipe can't be run as the project stands, or None: each step's bound tokens worked out with the
    load the recipe will have connected by then. Run before anything plays."""
    load = float(((settings or {}).get("session") or {}).get("load") or 0.0)
    for i, st in enumerate(applied.get("steps") or []):
        if st.get("load") is not None:
            load = float(st["load"])
        s = dict(settings or {}, session=dict((settings or {}).get("session") or {}, load=load))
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
        out += f", {abs(db):g} dB {'up' if db > 0 else 'down'}"
    if float(token.get("times") or 1.0) != 1.0:
        out += f", times {float(token['times']):g}"
    return out
