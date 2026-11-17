"""Recipes: a kind of device, measured whole.

A recipe is a list of steps, run in order as one job. Each step is a measurement with the settings it should run with
(given outright, or by the name of a saved setup), and optionally a load to connect first, something to ask the person
at the bench before it runs, something for them to type that is kept with the run (the mains voltage, the bias, the
tap), a limit to grade it against (none given: the project's own limit for that measurement; false: not graded, as a
sweep taken up to clipping shouldn't be), and whether a fail ends the recipe. The same measurement can appear as often as
wanted, with different settings each time.

Every recipe is one JSON file. The built-in ones ship with the app (app/recipes/<id>.json, read by app.canned) and each
take a kind of device through what is usually measured of it, in an order that builds up slowly: noise first, a
low-level reading, then the sweeps and the power. The user's own are files in the recipe folder (~/.timbrescope/recipes,
see app.store), beside read-only copies of the built-in ones. A recipe may offer the level it measures at as a choice
(app.levels): its steps follow the chosen level through a token, {"level": "V"}, and their names through a placeholder,
{level}.

A step's settings are applied to the project as if they had been set on the measurement's page, so the page shows what
was measured. Values may be given relative to the project instead of outright: {"timesLoad": 2} is twice the load
named on the Project page, {"ceiling": True} is the project's ceiling, {"rated": -3, "unit": "W", "else": 1} is the
device's rated output (Project page) 3 dB down, in watts, or 1 W when none is given, {"timesRate": 0.48} is that much
of the sample rate. A step's settings not given are as the measurement's page stands when it runs ("base": "page", the
default), or the app's defaults ("base": "defaults").

Loads. A step with a `load` stops first, outputs off, for that load to be connected, and the Project page's load
follows it; Continue is the person's word that it is. A recipe ends with the hookup withdrawn whenever it stopped to
ask anything, since the bench is no longer as it was confirmed.
"""
from __future__ import annotations

import copy
import difflib
import math
import re
import sys
from typing import Tuple, Any, Dict, Iterable, List, Optional

from . import canned
from . import levels as LV
from . import settings as ST

FAIL_ACTIONS = ("continue", "stop")
BASES = ("page", "defaults")
MAX_STEPS = 40
STEP_KEYS = ("name", "meas", "settings", "preset", "load", "ask", "note", "limit", "onFail", "base")
RELATIVE_TOKENS = ("timesLoad", "ceiling", "rated", "ratedDbv", "fromGain", "timesRate")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")          # a recipe's id, and its file's name without .json
TPL_RECIPE_KEYS = ("aboutTpl", "needsTpl")
TPL_STEP_KEYS = ("nameTpl", "askTpl", "settingsTpl")
BACK_STEP_KEYS = ("title",) + TPL_STEP_KEYS            # what public() adds to a step: tolerated on the way back, dropped
BOUND_REFUSED = ("a level token bound to a choice (with \"is\") is the app's own: send it as written, {\"level\": unit, …}, "
                 "or a plain value. GET /api/v1/recipes/{id}?raw=1 gives the recipe as written.")
DUT_WORDS = {"device": "a device", "none": "cables only", None: "either"}


class RecipeError(ValueError):
    """What is wrong with a recipe, in words; `step` (0-based) and `field` say where, when it is one step's."""

    def __init__(self, message: str, step: Optional[int] = None, field: Optional[str] = None):
        super().__init__(message)
        self.step, self.field = step, field


MAX_DEPTH = 32                     # objects and lists in a recipe go no deeper than this (the built-in ones go 9 deep)


def _path_words(path: tuple) -> Tuple[str, Optional[int], Optional[str]]:
    """Where in a recipe a value sits, in words ("step 2: settings.thd.freq"), with the step (0-based) and field."""
    if len(path) >= 2 and path[0] == "steps" and isinstance(path[1], int):
        rest = [str(k) for k in path[2:]]
        shown = ".".join(rest[:6]) + (".…" if len(rest) > 6 else "")
        return f"step {path[1] + 1}" + (f": {shown}" if shown else ""), path[1], (rest[0] if rest else None)
    keys = [str(k) for k in path]
    return (".".join(keys[:6]) + (".…" if len(keys) > 6 else "")) or "the recipe", None, (keys[0] if keys else None)


def sound(recipe: Any) -> None:
    """Every number in a recipe finite, at any depth, and nothing in it nested deeper than MAX_DEPTH: a NaN or an
    Infinity (which JSON can't carry back out, so a recipe holding one would stop the listing being sent), a whole
    number too large to be a float (1 followed by 400 zeros) or a file nested thousands deep is refused before anything
    else reads it. Looked through without recursion. Raises RecipeError saying where."""
    stack = [(recipe, ())]
    while stack:
        v, path = stack.pop()
        if isinstance(v, float) and not math.isfinite(v):
            where, step, field = _path_words(path)
            word = "NaN" if math.isnan(v) else "Infinity" if v > 0 else "-Infinity"
            raise RecipeError(f"{where} is {word}: the numbers in a recipe are finite", step, field)
        if isinstance(v, int) and not isinstance(v, bool) and abs(v) > sys.float_info.max:
            where, step, field = _path_words(path)
            raise RecipeError(f"{where} is too large: the numbers in a recipe are finite", step, field)
        if isinstance(v, (dict, list)):
            if len(path) >= MAX_DEPTH:
                where, step, field = _path_words(path)
                raise RecipeError(f"{where}: nested too deeply: a recipe's objects and lists go {MAX_DEPTH} deep at most", step, field)
            stack.extend((x, path + (k,)) for k, x in (v.items() if isinstance(v, dict) else enumerate(v)))


def _from_level(e: Exception) -> RecipeError:
    """A LevelError as a RecipeError, with the same words and the step they name."""
    m = re.match(r"step (\d+): ", str(e))
    return RecipeError(str(e), int(m.group(1)) - 1 if m else None, "settings" if m else "levels")


# -- the built-in recipes ----------------------------------------------------------------------------------------------------
def builtin() -> List[dict]:
    """The built-in recipes, each bound at its default levels (levels.apply): what runs when nobody chooses. For reading
    and running; to check or save one, start from canned_raw()."""
    return [dict(LV.apply(r), id=r["id"], kind="builtin", file=r["id"] + ".json") for r in canned.load()]


def canned_raw() -> List[dict]:
    """The built-in recipes as their files have them: levels, tokens and placeholders as written."""
    return [dict(r, kind="builtin", file=r["id"] + ".json") for r in canned.load()]


# Recipes still to come would be listed here: shown where recipes are offered, greyed out, not to be run. None just now.
PLANNED: List[dict] = []


def slug(name: str, taken) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40] or "recipe"
    out, k = base, 2
    while out in taken:
        out, k = f"{base}-{k}", k + 1
    return out


def fold(name: Any) -> str:
    """A name as names are compared: trimmed, case folded."""
    return str(name or "").strip().casefold()


# -- checking ----------------------------------------------------------------------------------------------------------------
def _holds_token(v: Any) -> bool:
    return LV.is_token(v) or (isinstance(v, dict) and any(_holds_token(x) for x in v.values()))


def _holds_bound(v: Any) -> bool:
    return LV.is_bound(v) or (isinstance(v, dict) and any(_holds_bound(x) for x in v.values()))


def _has_placeholder(s: Any, names: Iterable[str]) -> bool:
    return isinstance(s, str) and any(m.group(1) in names for m in LV.PLACEHOLDER.finditer(s))


def _is_public(recipe: dict) -> bool:
    """A recipe as public() gives it (bound to its levels, with the templates beside), sent back."""
    if not recipe.get("levels"):
        return False
    steps = recipe.get("steps") if isinstance(recipe.get("steps"), list) else []
    return ("picks" in recipe or any(k in recipe for k in TPL_RECIPE_KEYS)
            or any(isinstance(st, dict) and any(k in st for k in TPL_STEP_KEYS) for st in steps))


def _strip_public(r: dict) -> None:
    for k in ("picks", "levelText") + TPL_RECIPE_KEYS:
        r.pop(k, None)
    for st in r.get("steps") or []:
        if isinstance(st, dict):
            for k in TPL_STEP_KEYS:
                st.pop(k, None)


def _refuse_bound(steps: list) -> None:
    for i, st in enumerate(steps):
        sett = st.get("settings") if isinstance(st, dict) else None
        for g, kv in (sett or {}).items() if isinstance(sett, dict) else ():
            for k, v in (kv or {}).items() if isinstance(kv, dict) else ():
                if _holds_bound(v):
                    raise RecipeError(f"step {i + 1}: {g}.{k}: {BOUND_REFUSED}", i, "settings")


def unbind(recipe: dict) -> dict:
    """A recipe as public() gives it, bound to its levels, made the stored form again: each text and setting public()
    set its template beside put back as written (aboutTpl, needsTpl, a step's nameTpl, askTpl and settingsTpl), except
    where the sender changed what was sent (it differs from what the templates give at the sent picks): there what was
    sent is kept, and a plain value no longer follows the level. picks, levelText and the templates are dropped. A token
    still bound to a choice (with "is") after that is refused: the stored form never carries one."""
    sent = copy.deepcopy(recipe)
    tpl = copy.deepcopy(recipe)
    steps = tpl.get("steps")
    if not isinstance(steps, list) or not all(isinstance(st, dict) and isinstance(st.get("settings") or {}, dict) for st in steps):
        _strip_public(tpl)                       # not a recipe's shape: check() says what is wrong with it
        return tpl
    for k in ("about", "needs"):
        if isinstance(tpl.get(k + "Tpl"), str) and k in tpl:
            tpl[k] = tpl[k + "Tpl"]
    for st in steps:
        for k in ("name", "ask"):
            if isinstance(st.get(k + "Tpl"), str) and k in st:
                st[k] = st[k + "Tpl"]
        stpl, sett = st.get("settingsTpl"), st.get("settings")
        if isinstance(stpl, dict) and isinstance(sett, dict):
            for g, kv in stpl.items():
                if isinstance(kv, dict) and isinstance(sett.get(g), dict):
                    for k, v in kv.items():
                        if k in sett[g]:
                            sett[g][k] = copy.deepcopy(v)
    _strip_public(tpl)
    _refuse_bound(steps)
    asked = sent.get("picks") if isinstance(sent.get("picks"), dict) else None
    try:
        try:
            bound = LV.apply(tpl, asked)
        except LV.LevelError:
            bound = LV.apply(tpl)                # the sent picks no longer fit the sent levels: at their defaults
    except LV.LevelError as e:
        raise _from_level(e) from None
    for k in ("about", "needs"):
        if k + "Tpl" in sent and k in sent and sent[k] != bound.get(k):
            tpl[k] = sent[k]
    for st, sst, bst in zip(steps, sent["steps"], bound["steps"]):
        for k in ("name", "ask"):
            if k + "Tpl" in sst and k in sst and sst[k] != bst.get(k):
                st[k] = sst[k]
        stpl = sst.get("settingsTpl")
        for g, kv in stpl.items() if isinstance(stpl, dict) else ():
            for k in kv if isinstance(kv, dict) else ():
                was = ((sst.get("settings") or {}).get(g) or {})
                if k in was and was[k] != ((bst.get("settings") or {}).get(g) or {}).get(k):
                    st["settings"][g][k] = copy.deepcopy(was[k])
    return tpl


def _bad_level_token(v: Any) -> bool:
    """A {"level": ...} that isn't a level token, at the value's top or nested inside another resolver form."""
    if not isinstance(v, dict):
        return False
    if "level" in v:
        return not LV.is_token(v)
    return any(_bad_level_token(x) for x in v.values())


def _level_bindings(g: str, k: str, v: Any) -> List[Tuple[dict, Optional[str]]]:
    """The level tokens a setting's value binds, each with the side it binds the level to: a token as the value takes
    the setting's side (settings.level_side); one inside fromGain is the device's INPUT level (the output it gives for
    that much in is worked out from the gain); one as the else of rated or ratedDbv takes the setting's side."""
    out: List[Tuple[dict, Optional[str]]] = []
    if LV.is_token(v):
        out.append((v, ST.level_side(g, k)))
    elif isinstance(v, dict):
        if isinstance(v.get("fromGain"), dict):
            for x in v["fromGain"].values():
                if LV.is_token(x):
                    out.append((x, "input"))
        for key in ("rated", "ratedDbv"):
            if key in v and LV.is_token(v.get("else")):
                out.append((v["else"], ST.level_side(g, k)))
    return out


def level_sides(levels: dict, steps: list) -> Dict[str, str]:
    """Each level's side: as declared, else as its steps bind it (the device's output or its input), else "output".
    Raises RecipeError for a level bound to both sides, for one bound against its declared side, or for a binding
    to a setting no level can set."""
    bound: Dict[str, Dict[str, List[str]]] = {n: {"output": [], "input": []} for n in levels}
    for i, st in enumerate(steps or []):
        for g, kv in ((st or {}).get("settings") or {}).items():
            for k, v in (kv or {}).items() if isinstance(kv, dict) else ():
                for t, sd in _level_bindings(g, k, v):
                    if sd is None:
                        raise RecipeError(f"step {i + 1}: {g}.{k} isn't a level the recipe's level can set", i, "settings")
                    n = t.get("param", "level")
                    if n in bound:
                        bound[n][sd].append(f"step {i + 1} ({(ST.SCHEMA[g][k].label or k) if g in ST.SCHEMA and k in ST.SCHEMA[g] else k})")
    out: Dict[str, str] = {}
    for n, lv in levels.items():
        got = [sd for sd in LV.SIDES if bound[n][sd]]
        if len(got) > 1:
            raise RecipeError(f"level {n!r} is bound to the device's output in {', '.join(bound[n]['output'])} and to its input in "
                              f"{', '.join(bound[n]['input'])}: a level is one side", None, "levels")
        if lv.get("side") and got and got[0] != lv["side"]:
            raise RecipeError(f"level {n!r} is the device's {lv['side']} level, but {', '.join(bound[n][got[0]])} would set its {got[0]}", None, "levels")
        out[n] = lv.get("side") or (got[0] if got else "output")
    return out


def check(recipe: Any) -> dict:
    """A recipe as it will be kept: every step a known measurement, its settings ones that exist (their values are
    checked when the step runs, against the project as it then stands), its levels sound and every level token naming
    one of them. A recipe as public() gives it is made the stored form first (unbind). Raises RecipeError saying what
    is wrong."""
    if not isinstance(recipe, dict):
        raise RecipeError("a recipe is an object: {name, about, steps: [...]}")
    sound(recipe)
    if _is_public(recipe):
        recipe = unbind(recipe)
    name = str(recipe.get("name") or "").strip()
    if not name:
        raise RecipeError("a recipe needs a name", None, "name")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipeError("a recipe needs at least one step", None, "steps")
    if len(steps) > MAX_STEPS:
        raise RecipeError(f"a recipe holds {MAX_STEPS} steps at most", None, "steps")
    try:
        levels = LV.check(recipe.get("levels"))
    except LV.LevelError as e:
        raise _from_level(e) from None
    out_steps = []
    for i, st in enumerate(steps):
        where = f"step {i + 1}"
        if not isinstance(st, dict):
            raise RecipeError(f"{where}: a step is an object: {{meas, name, settings, load, ask, note, limit, onFail}}", i)
        unknown = [k for k in st if k not in STEP_KEYS and k not in BACK_STEP_KEYS]     # title and the templates: public()'s, on their way back
        if unknown:
            raise RecipeError(f"{where}: no such field {unknown[0]!r}: a step has " + ", ".join(STEP_KEYS), i, unknown[0])
        m = st.get("meas")
        if m not in ST.MEASUREMENTS:
            raise RecipeError(f"{where}: no measurement {m!r}: " + ", ".join(ST.MEASUREMENTS), i, "meas")
        if m == "imp":
            raise RecipeError(f"{where}: Impedance needs the jig in place of a device: it runs on its own", i, "meas")
        settings = st.get("settings") or {}
        if not isinstance(settings, dict):
            raise RecipeError(f"{where}: settings is an object of groups: {{\"{m}\": {{...}}}}", i, "settings")
        for g, kv in settings.items():
            if g not in ST.SCHEMA or g in ("session", "analyzer", "limits"):
                raise RecipeError(f"{where}: settings can't set {g!r}: a step sets its measurement's group, or \"path\"", i, "settings")
            if not isinstance(kv, dict):
                raise RecipeError(f"{where}: settings.{g} is an object of settings", i, "settings")
            for k, v in kv.items():
                if k not in ST.SCHEMA[g]:
                    raise RecipeError(f"{where}: no setting {g}.{k}", i, "settings")
                if _holds_bound(v):
                    raise RecipeError(f"{where}: {g}.{k}: {BOUND_REFUSED}", i, "settings")
                if _bad_level_token(v):           # at the top, or nested ({"fromGain": {"mv": {"level": ...}}}, {"rated": {"else": ...}})
                    raise RecipeError(f"{where}: {g}.{k}: a level token's level is its unit: " + ", ".join(LV.UNITS), i, "settings")
        load = st.get("load")
        if load is not None:
            try:
                load = float(load)
            except (TypeError, ValueError, OverflowError):
                raise RecipeError(f"{where}: load is a number of ohms, or left out", i, "load") from None
            if not 0.1 <= load <= 1e6:
                raise RecipeError(f"{where}: load is between 0.1 Ω and 1 MΩ", i, "load")
        limit = st.get("limit")
        if limit is not None and limit is not False:
            try:
                limit = float(limit)
                if not math.isfinite(limit):           # "nan" or "inf" as text
                    raise ValueError(limit)
            except (TypeError, ValueError, OverflowError):
                raise RecipeError(f"{where}: limit is a number, or left out", i, "limit") from None
            if m not in ST.SCHEMA["limits"]:
                raise RecipeError(f"{where}: {ST.TITLES[m]} has no limit to set", i, "limit")
        on_fail = st.get("onFail") or "continue"
        if on_fail not in FAIL_ACTIONS:
            raise RecipeError(f"{where}: onFail is \"continue\" or \"stop\"", i, "onFail")
        base = st.get("base") or "page"
        if base not in BASES:
            raise RecipeError(f"{where}: base is \"page\" (what the step doesn't set, as the page stands) or \"defaults\" "
                              f"(the app's defaults)", i, "base")
        step = {"name": str(st.get("name") or ST.TITLES[m]).strip()[:80], "meas": m, "settings": copy.deepcopy(settings),
                "preset": str(st.get("preset") or "").strip()[:80], "load": load, "ask": str(st.get("ask") or "").strip()[:300],
                "note": str(st.get("note") or "").strip()[:80], "limit": limit, "onFail": on_fail}
        if base == "defaults":
            step["base"] = "defaults"
        out_steps.append(step)
    try:
        LV.check_tokens({"steps": out_steps}, levels)
    except LV.LevelError as e:
        raise _from_level(e) from None
    session = recipe.get("session") or {}
    out = {"name": name[:80], "about": str(recipe.get("about") or "").strip()[:1000], "needs": str(recipe.get("needs") or "").strip()[:1000],
           "device": recipe.get("device") if recipe.get("device") in ("line", "amp", "headphone", "analyzer", "phono") else None,
           "session": {"dut": session["dut"]} if isinstance(session, dict) and session.get("dut") in ("none", "device") else {}}
    if levels:
        for n, sd in level_sides(levels, out_steps).items():
            levels[n]["side"] = sd
        if any(lv["side"] == "input" for lv in levels.values()):     # an input level is a voltage: checked with the side known
            LV.check(levels)
        out["levels"] = levels
    ev = recipe.get("every")
    if ev not in (None, "", False):                  # the recipe is to run at every entry of this level in turn
        if not isinstance(ev, str) or ev not in levels or len(levels[ev].get("choices") or []) < 2:
            raise RecipeError("every names a level of the recipe that offers more than one entry: " + (", ".join(n for n in levels if len(levels[n].get("choices") or []) > 1) or "it has none"), None, "every")
        out["every"] = ev
    out["steps"] = out_steps
    return out


def stored(clean: dict, meta: Optional[dict] = None) -> dict:
    """The file form of a checked recipe (what a user's recipe file holds): format and version, the recipe's fields, every
    key of every step, then where it came from and when it was made and last saved (`meta`: from, made, changed)."""
    out = {"format": canned.FORMAT, "version": canned.VERSION}
    for k in ("name", "device", "about", "needs", "session"):
        out[k] = copy.deepcopy(clean.get(k))
    if clean.get("levels"):
        out["levels"] = copy.deepcopy(clean["levels"])
    if clean.get("every"):
        out["every"] = clean["every"]
    out["steps"] = [{k: copy.deepcopy(st[k]) for k in STEP_KEYS if k in st} for st in clean.get("steps") or []]
    for k in ("from", "made", "changed"):
        v = (meta or {}).get(k)
        if v:
            out[k] = v
    return out


# -- working a step's settings out ------------------------------------------------------------------------------------------
def resolve(value: Any, settings: dict, prior: Optional[dict] = None) -> Any:
    """A step's setting as a plain value: a level token bound to its choice (levels.apply) the level it stands for,
    {"timesLoad": x} x times the project's load, {"ceiling": True} its ceiling, {"timesRate": x} x times the sample rate,
    {"fromGain": {"mv": x, "else": y}} the output (dBV) the device gives for x mV in, from the gain a step before
    measured (`prior`: {"gainDb": ...} from the job's last Level & distortion run), `else` when none has. The values
    inside fromGain, and the `else` of rated and ratedDbv, may themselves be bound level tokens."""
    if isinstance(value, dict):
        if "level" in value:
            if LV.is_bound(value):
                try:
                    return LV.resolve(value, settings)
                except LV.LevelError as e:
                    raise RecipeError(str(e)) from None
            raise RecipeError("a level token is bound to the recipe's choice before it is worked out")
        if "timesRate" in value:
            rate = float(((settings or {}).get("analyzer") or {}).get("rate") or 0)
            return float(round(float(value["timesRate"]) * rate))
        if "fromGain" in value:
            fg = value["fromGain"]
            gain = (prior or {}).get("gainDb")
            if gain is None:
                if "else" not in fg:
                    raise RecipeError("this step needs the device's gain from a Level & distortion step before it")
                return resolve(fg["else"], settings, prior)
            return round(20 * math.log10(float(resolve(fg["mv"], settings, prior)) / 1000.0) + float(gain), 3)
        if "timesLoad" in value:
            load = float((settings.get("session") or {}).get("load") or 0.0)
            if load <= 0:
                raise RecipeError("this step needs the load named on the Project page")
            return round(load * float(value["timesLoad"]), 6)
        if value.get("ceiling"):
            return ST.ceiling(settings)
        if "ratedDbv" in value:
            # {"ratedDbv": dB, "else": x}: the rated output (Project page) in dBV, that many dB up or down; `else` when
            # the project gives none
            from . import engine as E
            dbv = E.rated_dbv(settings)
            if dbv is None:
                if "else" not in value:
                    raise RecipeError("this step needs the rated output on the Project page")
                return resolve(value["else"], settings, prior)
            return round(dbv + float(value["ratedDbv"]), 3)
        if "rated" in value:
            # {"rated": dB, "unit": "W" | "V", "else": x}: the rated output (Project page) that many dB up or down, in watts
            # or volts; `else` when the project gives none
            from . import engine as E
            dbv = E.rated_dbv(settings)
            if dbv is None:
                if "else" not in value:
                    raise RecipeError("this step needs the rated output on the Project page")
                return resolve(value["else"], settings, prior)
            dbv += float(value["rated"])
            if value.get("unit", "V") == "W":
                load = float((settings.get("session") or {}).get("load") or 0.0)
                if load <= 0:
                    raise RecipeError("this step needs the load named on the Project page")
                return float(f"{10 ** (dbv / 10) / load:.4g}")
            return float(f"{10 ** (dbv / 20):.4g}")
        raise RecipeError(f"a setting's value is a plain one, a level token {{\"level\": unit}}, {{\"timesLoad\": x}}, "
                          f"{{\"ceiling\": true}}, {{\"timesRate\": x}} or {{\"rated\": dB, ...}}, not {value!r}")
    return value


def step_patch(step: dict, settings: dict, prior: Optional[dict] = None) -> Dict[str, dict]:
    """The settings patch a step applies before it runs, its relative values worked out against the project (and the
    job's earlier results, `prior`)."""
    return {g: {k: resolve(v, settings, prior) for k, v in kv.items()} for g, kv in (step.get("settings") or {}).items()}


def defaults_patch(meas: str) -> Dict[str, dict]:
    """What a step whose base is "defaults" puts back first: every run and analysis setting of its measurement's group
    at the app's default (its view settings are left as they are)."""
    return {meas: {k: copy.deepcopy(f.default) for k, f in ST.SCHEMA[meas].items() if f.kind in ("run", "analysis")}}


# -- for the window and the API ------------------------------------------------------------------------------------------------
def public(recipe: dict, asked: Optional[dict] = None) -> dict:
    """A recipe for the window and the API, from its stored form (canned_raw()'s, or a user's file, never one already
    bound): bound at `asked` (levels.picks; the defaults unless given), its steps with their measurement's title. A
    recipe with levels also carries them, its picks and their words (levelText), and beside every text that has a
    placeholder and every setting that follows a level, the template as written (aboutTpl, needsTpl, a step's
    nameTpl, askTpl, settingsTpl): what unbind() needs to make the stored form again. Raises LevelError for a choice
    the recipe doesn't have."""
    lv = recipe.get("levels")
    bound = LV.apply(recipe, asked) if (lv or asked) else copy.deepcopy(recipe)
    out = {k: copy.deepcopy(bound.get(k)) for k in ("id", "name", "kind", "device", "about", "needs", "session", "from")}
    if recipe.get("every"):
        out["every"] = recipe["every"]
    for k in ("file", "order", "made", "changed"):
        if k in recipe:
            out[k] = copy.deepcopy(recipe[k])
    names = set(bound.get("levels") or ())
    if lv:
        out["levels"], out["picks"], out["levelText"] = bound["levels"], bound["picks"], bound["levelText"]
        try:
            for n, sd in level_sides(out["levels"], recipe.get("steps") or []).items():
                out["levels"][n].setdefault("side", sd)
        except RecipeError:
            pass                                     # a file check() would refuse: read as it is, its sides left unsaid
        for k in ("about", "needs"):
            if _has_placeholder(recipe.get(k), names):
                out[k + "Tpl"] = recipe[k]
    steps = []
    for st, bst in zip(recipe.get("steps") or [], bound.get("steps") or []):
        o = dict(copy.deepcopy(bst), title=ST.TITLES.get(bst.get("meas"), bst.get("meas")))
        if lv:
            for k in ("name", "ask"):
                if _has_placeholder(st.get(k), names):
                    o[k + "Tpl"] = st[k]
            stpl = {g: {k: copy.deepcopy(v) for k, v in kv.items() if _holds_token(v)}
                    for g, kv in (st.get("settings") or {}).items() if isinstance(kv, dict)}
            stpl = {g: kv for g, kv in stpl.items() if kv}
            if stpl:
                o["settingsTpl"] = stpl
        steps.append(o)
    out["steps"] = steps
    return out


def clash(name: str, user: Dict[str, dict], unreadable: Iterable[dict] = (), editing: Optional[str] = None) -> Optional[dict]:
    """What saving a recipe under `name` would meet, or None: {id, name, file, builtin, by} ("name", "id" or "file", with
    the file's `error` for "file"). A built-in recipe's id or name first (builtin true); then a recipe of the user's with
    that name, one whose id the name makes, or a file of that name in the folder that can't be read. Editing a recipe
    (`editing`, its id), only the name counts: another recipe of the user's with it, or a built-in recipe's unless it
    is the name the edited one already has."""
    nm = fold(name)
    if not nm:
        return None
    rid = slug(name, set())
    canned_recipes = canned.load()
    by_name = {fold(r["name"]): r for r in canned_recipes}

    def builtin_one(r, by):
        return {"id": r["id"], "name": r["name"], "file": r["id"] + ".json", "builtin": True, "by": by}

    if editing is not None:
        mine = user.get(editing) or {}
        if nm in by_name and nm != fold(mine.get("name")):
            return builtin_one(by_name[nm], "name")
        for uid, r in sorted(user.items()):
            if uid != editing and fold(r.get("name")) == nm:
                return {"id": uid, "name": r.get("name"), "file": uid + ".json", "builtin": False, "by": "name"}
        return None
    if nm in by_name:
        return builtin_one(by_name[nm], "name")
    for r in canned_recipes + PLANNED:
        if r["id"] == rid:
            return builtin_one(r, "id")
    for uid, r in sorted(user.items()):
        if fold(r.get("name")) == nm:
            return {"id": uid, "name": r.get("name"), "file": uid + ".json", "builtin": False, "by": "name"}
    if rid in user:
        return {"id": rid, "name": user[rid].get("name"), "file": rid + ".json", "builtin": False, "by": "id"}
    for u in unreadable or ():
        if u.get("file") == rid + ".json":
            return {"id": rid, "name": None, "file": rid + ".json", "builtin": False, "by": "file", "error": u.get("error")}
    return None


def builtin_name_message(name: str) -> str:
    return f"“{name}” is a built-in recipe’s name, and built-in recipes are read-only: choose another name."


# -- words -----------------------------------------------------------------------------------------------------------------------
def _num(x: Any) -> str:
    return f"{float(x):g}" if isinstance(x, (int, float)) and not isinstance(x, bool) else str(x)


def _value_words(x: Any, unit: str, levels: Optional[dict]) -> str:
    return "the " + LV.describe(x, levels) if LV.is_token(x) else f"{_num(x)} {unit}".strip()


def token_words(v: Any, levels: Optional[dict] = None) -> str:
    """A level token or a relative value in words: "measurement level, in volts", "twice the load named on the Project
    page", "3 dB under the rated output (1 V when none is given)"."""
    if LV.is_token(v):
        return LV.describe(v, levels)
    if not isinstance(v, dict):
        return _num(v)
    if "timesLoad" in v:
        x = float(v["timesLoad"])
        times = {1.0: "", 2.0: "twice ", 0.5: "half "}.get(x, f"{x:g} times ")
        return f"{times}the load named on the Project page"
    if v.get("ceiling"):
        return "the project’s ceiling"
    if "timesRate" in v:
        return f"{float(v['timesRate']):g} of the sample rate"
    if "fromGain" in v:
        fg = v["fromGain"] or {}
        mv = fg.get("mv")
        what = ("the " + LV.describe(mv, levels).split(",")[0]) if LV.is_token(mv) else f"{_num(mv)} mV"
        out = f"the output for {what} in, from the gain measured before"
        if "else" in fg:
            out += f" ({_value_words(fg['else'], 'dBV', levels)} when none was)"
        return out
    for key, unit in (("ratedDbv", "dBV"), ("rated", None)):
        if key in v:
            db = float(v[key])
            unit = unit or ("W" if v.get("unit") == "W" else "V")
            out = "the rated output" if db == 0 else f"{abs(db):g} dB {'under' if db < 0 else 'over'} the rated output"
            if key == "ratedDbv":
                out += ", in dBV"
            if "else" in v:
                out += f" ({_value_words(v['else'], unit, levels)} when none is given)"
            return out
    return "a value worked out when the step runs"


def _fmt(v: Any, unit: str = "") -> str:
    if isinstance(v, bool):
        return "on" if v else "off"
    if v is None:
        return "none"
    if isinstance(v, (int, float)):
        return f"{float(v):g}" + (f" {unit}" if unit else "")
    if v == "":
        return "empty"
    return str(v)


def _same(a: Any, b: Any) -> bool:
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        return float(a) == float(b)
    return a == b


def _relevant(g: str, k: str, group: dict) -> bool:
    f = ST.SCHEMA.get(g, {}).get(k)
    if f is None or f.relevant is None:
        return True
    try:
        return bool(f.relevant(group))
    except Exception:
        return True


# -- the change summary ------------------------------------------------------------------------------------------------------------
def changes(draft: dict, original: Optional[dict] = None) -> dict:
    """What a recipe changes, for the creator's summary: away from the app's defaults (each step's settings that differ
    from them, its limit, a saved setup it takes, and a step that leaves the rest as the page stands) and, given the
    recipe it started from, changed from that (its name, about, needs, what it runs with and its levels; steps added,
    removed or changed, field by field, steps paired by measurement and name)."""
    draft = draft if isinstance(draft, dict) else {}
    levels = draft.get("levels") if isinstance(draft.get("levels"), dict) else {}
    D = ST.defaults()
    away: List[dict] = []
    for i, st in enumerate(draft.get("steps") or []):
        if not isinstance(st, dict) or st.get("meas") not in ST.SCHEMA:
            continue
        meas = st["meas"]
        where = f"{ST.TITLES.get(meas, meas)}, step {i + 1}"
        head = {"step": i, "stepName": st.get("name") or ST.TITLES.get(meas, meas), "meas": meas}
        settings = st.get("settings") if isinstance(st.get("settings"), dict) else {}
        for g, kv in settings.items():
            if g not in ST.SCHEMA or not isinstance(kv, dict):
                continue
            leaves = dict(D[g], **{k: v for k, v in kv.items() if k in D[g] and not isinstance(v, dict)})
            for k, v in kv.items():
                f = ST.SCHEMA[g].get(k)
                if f is None:
                    continue
                entry = dict(head, group=g, key=k, label=f.label, unit=f.unit, default=copy.deepcopy(f.default),
                             value=copy.deepcopy(v), inEffect=_relevant(g, k, leaves))
                tail = "" if entry["inEffect"] else " (no effect as set)"
                if isinstance(v, dict):
                    words = token_words(v, levels)
                    entry.update(kind="relative", text=f"{where}: {f.label} " + (f"follows the {words}" if LV.is_token(v) else f"is {words}") + tail)
                elif not _same(v, D[g][k]):
                    entry.update(kind="value", text=f"{where}: {f.label} {_fmt(v, f.unit)} (the app’s default is {_fmt(D[g][k], f.unit)}){tail}")
                else:
                    continue
                away.append(entry)
        limit = st.get("limit")
        if meas in ST.SCHEMA["limits"]:
            lf = ST.SCHEMA["limits"][meas]
            entry = dict(head, group="limits", key="limit", label="Limit", unit=lf.unit, default=D["limits"][meas], value=limit, inEffect=True)
            if limit is False:
                away.append(dict(entry, kind="ungraded", text=f"{where}: not graded"))
            elif limit is not None and not isinstance(limit, bool) and not _same(limit, D["limits"][meas]):
                away.append(dict(entry, kind="value", text=f"{where}: limit {_fmt(limit, lf.unit)} (the app’s default is {_fmt(D['limits'][meas], lf.unit)})"))
        if st.get("preset"):
            away.append(dict(head, group=None, key="preset", label="Saved setup", unit="", default="", value=st["preset"], inEffect=True,
                             kind="preset", text=f"{where}: takes the saved setup “{st['preset']}” first, then these"))
        if (st.get("base") or "page") == "page" and settings:
            away.append(dict(head, group=None, key="base", label="Settings the step leaves alone", unit="", default="page", value="page", inEffect=True,
                             kind="page", text=f"{where}: the rest as the measurement’s page stands when it runs"))
    out = {"fromDefaults": away, "fromOriginal": None, "counts": {"fromDefaults": len(away), "fromOriginal": 0}}
    if isinstance(original, dict):
        rec = _recipe_changes(draft, original)
        steps = _step_changes(draft.get("steps") or [], original.get("steps") or [])
        out["fromOriginal"] = {"recipe": rec, "steps": steps}
        out["counts"]["fromOriginal"] = len(rec) + sum(len(s["fields"]) if s["change"] == "changed" else 1 for s in steps)
    return out


def _recipe_changes(draft: dict, original: dict) -> List[dict]:
    out = []
    for k, label in (("name", "Name"), ("about", "About"), ("needs", "Needs")):
        was, now = str(original.get(k) or ""), str(draft.get(k) or "")
        if was != now:
            out.append({"field": k, "was": was, "now": now,
                        "text": f"{label}: was “{was}”, now “{now}”" if k == "name" else f"{label} changed"})
    dw = ((original.get("session") or {}) if isinstance(original.get("session"), dict) else {}).get("dut")
    dn = ((draft.get("session") or {}) if isinstance(draft.get("session"), dict) else {}).get("dut")
    if dw != dn:
        out.append({"field": "session.dut", "was": dw, "now": dn,
                    "text": f"Runs with: was {DUT_WORDS.get(dw, dw)}, now {DUT_WORDS.get(dn, dn)}"})
    lw0 = original.get("levels") if isinstance(original.get("levels"), dict) else {}
    ln0 = draft.get("levels") if isinstance(draft.get("levels"), dict) else {}
    for name in ln0:
        a, b = (lw0.get(name) or {}).get("side") if isinstance(lw0.get(name), dict) else None, (ln0.get(name) or {}).get("side")
        if a and b and a != b:
            out.append({"field": f"levels.{name}.side", "was": a, "now": b,
                        "text": f"Level “{(ln0[name] or {}).get('label') or name}”: was the device’s {a} level, now its {b} level"})
    ew, en = original.get("every") or None, draft.get("every") or None
    if ew != en:
        out.append({"field": "every", "was": ew, "now": en,
                    "text": "Run at every level in turn: " + ("now on" if en and not ew else "now off" if ew and not en else f"was {ew}, now {en}")})
    lw = original.get("levels") if isinstance(original.get("levels"), dict) else {}
    ln = draft.get("levels") if isinstance(draft.get("levels"), dict) else {}
    for name in list(lw) + [n for n in ln if n not in lw]:
        a, b = lw.get(name), ln.get(name)
        if not isinstance(a, dict) or not isinstance(b, dict):
            if a != b:
                label = (b or a or {}).get("label") or name if isinstance(b or a, dict) else name
                out.append({"field": "levels", "level": name, "was": a, "now": b,
                            "text": f"Level “{label}” " + ("added" if a is None else "removed")})
            continue
        label = b.get("label") or name
        for k, words in (("label", "its name"), ("default", "its default"), ("custom", "a value of one’s own")):
            if a.get(k) != b.get(k):
                out.append({"field": "levels", "level": name, "key": k, "was": a.get(k), "now": b.get(k),
                            "text": f"Level “{label}”, {words}: was {_fmt(a.get(k))}, now {_fmt(b.get(k))}"})
        ca = {c.get("id"): c for c in a.get("choices") or [] if isinstance(c, dict)}
        cb = {c.get("id"): c for c in b.get("choices") or [] if isinstance(c, dict)}
        for cid in list(ca) + [c for c in cb if c not in ca]:
            if ca.get(cid) != cb.get(cid):
                what = "added" if cid not in ca else "removed" if cid not in cb else "changed"
                out.append({"field": "levels", "level": name, "choice": cid, "was": ca.get(cid), "now": cb.get(cid),
                            "text": f"Level “{label}”, the choice “{(cb.get(cid) or ca.get(cid) or {}).get('label') or cid}” {what}"})
    return out


STEP_FIELDS = (("meas", "Measurement"), ("name", "Name"), ("base", "Settings the step leaves alone"), ("preset", "Saved setup first"),
               ("load", "Load to connect"), ("ask", "Instruction shown first"), ("note", "Reading asked for"), ("limit", "Limit"), ("onFail", "On a fail"))
STEP_FIELD_DEFAULTS = {"base": "page", "preset": "", "ask": "", "note": "", "onFail": "continue"}


def _step_key(st: Any) -> str:
    return f"{st.get('meas')}|{st.get('name') or ''}" if isinstance(st, dict) else "?"


def _step_changes(draft_steps: list, orig_steps: list) -> List[dict]:
    out: List[dict] = []
    sm = difflib.SequenceMatcher(None, [_step_key(s) for s in orig_steps], [_step_key(s) for s in draft_steps], autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for a, b in zip(range(i1, i2), range(j1, j2)):
                fields = _pair_changes(orig_steps[a], draft_steps[b])
                if fields:
                    out.append({"change": "changed", "step": b, "was": a, "name": _name_of(draft_steps[b]), "fields": fields})
            continue
        for a in range(i1, i2):
            out.append({"change": "removed", "was": a, "name": _name_of(orig_steps[a])})
        for b in range(j1, j2):
            st = draft_steps[b]
            out.append({"change": "added", "step": b, "name": _name_of(st), "meas": st.get("meas") if isinstance(st, dict) else None})
    return out


def _name_of(st: Any) -> str:
    if not isinstance(st, dict):
        return ""
    return st.get("name") or ST.TITLES.get(st.get("meas"), str(st.get("meas")))


def _pair_changes(o: Any, d: Any) -> List[dict]:
    o = o if isinstance(o, dict) else {}
    d = d if isinstance(d, dict) else {}
    out = []
    for k, label in STEP_FIELDS:
        was, now = o.get(k, STEP_FIELD_DEFAULTS.get(k)), d.get(k, STEP_FIELD_DEFAULTS.get(k))
        if k in STEP_FIELD_DEFAULTS:
            was, now = was or STEP_FIELD_DEFAULTS[k], now or STEP_FIELD_DEFAULTS[k]
        if not _same(was, now):
            words = {"limit": lambda x: "not graded" if x is False else "the project’s" if x is None else _fmt(x),
                     "base": lambda x: "the app’s defaults" if x == "defaults" else "as the page stands",
                     "load": lambda x: "as it is" if x is None else _fmt(x, "Ω")}.get(k, lambda x: f"“{x}”" if isinstance(x, str) else _fmt(x))
            out.append({"field": k, "was": copy.deepcopy(was), "now": copy.deepcopy(now), "text": f"{label}: was {words(was)}, now {words(now)}"})
    so = o.get("settings") if isinstance(o.get("settings"), dict) else {}
    sd = d.get("settings") if isinstance(d.get("settings"), dict) else {}

    def unset(st):
        return "not set (the app’s default)" if st.get("base") == "defaults" else "not set (the page’s)"

    for g in list(so) + [g for g in sd if g not in so]:
        go = so.get(g) if isinstance(so.get(g), dict) else {}
        gd = sd.get(g) if isinstance(sd.get(g), dict) else {}
        for k in list(go) + [k for k in gd if k not in go]:
            if k in go and k in gd and _same(go[k], gd[k]):
                continue
            f = ST.SCHEMA.get(g, {}).get(k)
            label, unit = (f.label, f.unit) if f else (f"{g}.{k}", "")

            def words(st, grp):
                if k not in grp:
                    return unset(st)
                v = grp[k]
                return "the " + token_words(v) if isinstance(v, dict) else _fmt(v, unit)
            out.append({"field": "settings", "group": g, "key": k, "label": label, "was": copy.deepcopy(go.get(k)), "now": copy.deepcopy(gd.get(k)),
                        "text": f"{label}: was {words(o, go)}, now {words(d, gd)}"})
    return out


def problems(recipe: dict) -> List[dict]:
    """Plain values in a recipe's steps that don't fit their setting (type, bounds, choices; not the rate or the
    project): one {step, group, key, message} per field."""
    out = []
    for i, st in enumerate(recipe.get("steps") or [] if isinstance(recipe, dict) else []):
        sett = st.get("settings") if isinstance(st, dict) else None
        for g, kv in (sett or {}).items() if isinstance(sett, dict) else ():
            for k, v in (kv or {}).items() if isinstance(kv, dict) and g in ST.SCHEMA else ():
                if k not in ST.SCHEMA[g] or isinstance(v, dict):
                    continue
                try:
                    ST.check_value(g, k, v)
                except ST.SettingsError as e:
                    out.append({"step": i, "group": g, "key": k, "message": e.message})
    return out
