"""Recipes: a kind of device, measured whole.

A recipe is a list of steps, run in order as one job. Each step is a measurement with the settings it should run with
(given outright), and optionally a load to connect first, something to ask the person
at the bench before it runs, something for them to type that is kept with the run (the mains voltage, the bias, the
tap), a limit to grade it against (none given: the project's own limit for that measurement; false: not graded, as a
sweep taken up to clipping shouldn't be), whether its grade may read marginal (marginal false: pass or fail only, as a
production test wants), and whether a fail ends the recipe. The same measurement can appear as often as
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
device's rated output (Project page) 3 dB down, in watts, or 1 W when none is given (a level of the rating's kind into
the load connected: half of 50 W is 25 W into 8 Ω or 4 Ω alike), {"timesRate": 0.48} is that much of the sample rate,
{"inputMax": True, "dB": -0.5} is the most the analyzer's inputs allow at the device's output into the load connected
(40 V at the peak), 0.5 dB under it, and {"fromL1": -20} is 20 dB under a DAC's maximum input level, L1
[AES17 6.2.1; design 9.1], in dBFS (on a setting in dBFS, dac.level): L1 from the project's last DAC check for the
device and format in force, 0 dBFS when none has found it; in DSD, 20 dB under 0 dB SA-CD [SA-CD Part 2 D.2;
design 9.2].

A step runs with the app's defaults for every run and analysis setting of its measurement, then its own settings
(0.57.0, the owner's decision of 22 December 2026: nothing comes from the measurement's page). One function sets a step
up (set_up), for the check before a run, the run, and what the sequence editor shows. What describes the
device, the hookup and the analyzer comes from the project (PROJECT_OWN), and so does how a page shows a result. A
file of an earlier version may hold `base` ("page" or "defaults"), which is read and not used, and `preset`, a saved
preset by name, whose settings go between the defaults and the step's own as the step runs. Neither is written any more:
saving puts the preset's values in the step (with_preset_values).

Loads. A step with a `load` stops first, outputs off, for that load to be connected, and the Project page's load
follows it; Continue is the person's word that it is. A recipe ends with the hookup withdrawn whenever it stopped to
ask anything, since the bench is no longer as it was confirmed.

In a run at every level in turn, a step that doesn't follow the level runs once (see controller._plan_rounds); its
`series`, "first" or "last", places it in the first round or after the last one, in place of the app's rule. A step's
`askAfterPrevious` (true) says its `ask` undoes what the step before it changed on the bench ("connect the analyzer
again" after "short the inputs"): it is shown right after that step, and nowhere else (where the step itself doesn't
run next, before whatever does). A step's `usesPrevious` (true, since 0.52.0) says it takes a value from the result of
the step before it (not a rest) by other means than a setting can say ("turn the volume down to a third of what it
reached in the step before"): it is turned off, skipped and run again with that step (depends_on). A step's `switch` names a level that is a switch (levels.is_switch): the step runs only
while that level's pick is an entry that is on.

DACs [design 12.5]. A step sets its own group, `path` and the `dac` group (but never dac.device, the audio
device, which is the project's, nor dac.formats). A recipe's `everyFormat` (true, "PCM" or "DSD") runs it once for each
format in the DAC page's list (dac.formats, settings.dac_formats; "PCM" and "DSD" take only the entries of that kind),
each round with its rate and word length (or DSD rate) set on every step, in place of the steps' own; the list empty,
or without an entry of the kind, it runs once as the page stands (controller._plan_rounds). It goes beside `every`, never
with it in one run.
"""
from __future__ import annotations

import copy
import difflib
import json
import math
import re
import sys
from pathlib import Path
from typing import Tuple, Any, Callable, Dict, Iterable, List, Optional

from . import canned
from . import levels as LV
from . import settings as ST
from . import terms as TM

FAIL_ACTIONS = ("continue", "stop")
BASES = ("page", "defaults")                           # what `base` could be before 0.57.0: read, not used
READ_ONLY_KEYS = ("base", "preset")                    # a step's keys that are read from an earlier version's file, never written
MAX_STEPS = 40
STEP_KEYS = ("name", "meas", "settings", "preset", "load", "ask", "note", "limit", "marginal", "onFail", "base", "series", "askAfterPrevious",
             "switch", "noteRequired", "bench", "seconds", "usesPrevious")
# A timed rest (since 0.52.0): a step that measures nothing, {"meas": "rest", "name": ..., "seconds": 120}. It waits
# with the outputs silent, counting down, and goes on by itself when the time is up (or at Skip). It runs right before
# the next step that runs after it, and never stands in the plan the run's checks walk (controller.run_recipe).
REST = "rest"
REST_SECONDS = (5.0, 3600.0)                           # its length, s
REST_DEFAULT_S = 120.0
REST_NAME = "Rest, the outputs silent"
REST_TITLE = "Timed rest"
# (0.52.0) a step's status on the Test sequences page, in the API as in the window (controller.Job.step_statuses)
# (a finished rest reads "rested"; "done" is the word for a whole run. "not judged": it ran under a limit in force that
# couldn't judge it; "measured": no limit was in force)
STEP_STATUSES = ("not run yet", "running", "waiting for you", "passed", "failed", "not judged", "measured", "rested",
                 "couldn't run", "skipped", "aborted", "turned off")                              # what the window calls the kind of step, where a measurement's title stands
# a step's `bench`: how its ask changes the bench, for the prompt to draw it ("swap": the leads at the analyzer's inputs
# crossed left for right; "swapBack": put back as the hookup has them)
BENCH_CHANGES = ("swap", "swapBack")
SERIES_PLACES = ("first", "last")                     # a step's `series`: where a step that doesn't follow the level runs once
RELATIVE_TOKENS = ("timesLoad", "ceiling", "rated", "ratedDbv", "fromGain", "timesRate", "inputMax", "fromL1")
DEVICES = ("line", "amp", "headphone", "analyzer", "phono", "dac")     # a recipe's `device`: the kind it is written for
STEP_GROUPS = ("path", "dac")                          # what a step may set besides its own measurement's group
# What a step's defaults leave as the project has it (defaults_patch): the Generator's file, chosen on this computer (it is
# what an exported File step plays where it is run [design 12.2]); what the DAC page says of the DAC and its connection and
# the rate the analyzer reads it at; and, of the bench, the mains frequency (most analyses read it), the path calibration
# and the correction curve
PROJECT_OWN = {"gen": ("file",),
               "dac": ("source", "device", "player", "conversion", "format", "rate", "bits", "inputBits", "dsdRate", "transport",
                       "dsdFile", "formats", "capture"),
               "noise": ("mains",), "fr": ("cal", "corr", "corrOn")}
# The project's own that a step can't state either, with why (check): the audio device (never shared), what
# the person's player does to the files (a fact of the bench: the hookup's sentence hangs on it), the list everyFormat
# reads as the run starts, and what is the bench's in every step
_BENCH_S = "every step uses the project's setting. Leave it out"
NOT_IN_STEPS = {"dac": {"device": "the audio device is chosen on the DAC page and is not saved in anything you share",
                        "conversion": "Player conversion is set on the DAC page and applies to every step",
                        "formats": "Sequence formats is read from the DAC page when the run starts"},
                "noise": {"mains": _BENCH_S}, "fr": {"cal": _BENCH_S, "corr": _BENCH_S, "corrOn": _BENCH_S}}
FORMAT_KINDS = (True, "PCM", "DSD")                    # everyFormat: every entry of dac.formats, or those of one kind
FROM_L1_DB = (-140.0, 0.0)                             # fromL1's dB: the reach of dac.level, and never over L1
L1_WORDS_FLOOR_DB = 60.0                               # fromL1 within this of its floor: its words say it is held there
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")          # a recipe's id, and its file's name without .json
TPL_RECIPE_KEYS = ("aboutTpl", "needsTpl", "beforeTpl")
TPL_STEP_KEYS = ("nameTpl", "askTpl", "settingsTpl")
BACK_STEP_KEYS = ("title", "off", "uses") + TPL_STEP_KEYS     # what public() adds to a step: tolerated on the way back, dropped
BOUND_REFUSED = ("a level token bound to a choice (with \"is\") is the app's own: send it as written, {\"level\": unit, …}, "
                 "or a plain value. GET /api/v1/recipes/{id}?raw=1 gives the sequence as written.")
DUT_WORDS = {"device": "a device", "none": "cables only", None: "either"}
FORMS = ('a plain value, a level token {"level": unit}, {"timesLoad": x}, {"timesRate": x}, {"ceiling": true}, '
         '{"fromGain": {"mv": x, "else"?: y}}, {"rated": dB, "unit"?: "W" | "V", "else"?: y}, {"ratedDbv": dB, "else"?: y}, '
         '{"inputMax": true, "dB"?: x, "rated"?: y} or {"fromL1": dB}')
INPUT_MAX_DB = (-20.0, 0.0)                            # inputMax's dB: a margin under the inputs' most
INPUT_MAX_RATED_DB = (-60.0, 20.0)                     # inputMax's rated: dB from the rated output, where that is lower
TOKEN_PLACES = ("a level token sits only as a setting's whole value, inside fromGain's mv or else, or as the else of "
                "rated or ratedDbv")
# A waveform's peak to peak over its RMS, by Square & triangle's shape (wave.shape): what a level token's times is on a
# peak-to-peak setting, so the wave plays the level's RMS
CREST_PP = {"Square": 2.0, "Triangle": 2.0 * math.sqrt(3.0)}
CREST_TOL_DB = 0.03                                    # 3.46 for a triangle's 3.4641 is 0.01 dB off: the same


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
    return (".".join(keys[:6]) + (".…" if len(keys) > 6 else "")) or "the sequence", None, (keys[0] if keys else None)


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
            raise RecipeError(f"{where} is {word}: the numbers in a sequence are finite", step, field)
        if isinstance(v, int) and not isinstance(v, bool) and abs(v) > sys.float_info.max:
            where, step, field = _path_words(path)
            raise RecipeError(f"{where} is too large: the numbers in a sequence are finite", step, field)
        if isinstance(v, (dict, list)):
            if len(path) >= MAX_DEPTH:
                where, step, field = _path_words(path)
                raise RecipeError(f"{where}: nested too deeply: a sequence's objects and lists go {MAX_DEPTH} deep at most", step, field)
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


def _unbound(v: Any) -> Any:
    """A setting's value with "is" taken off every bound token in it: each token as its template made it."""
    if isinstance(v, dict):
        return {k: _unbound(x) for k, x in v.items() if not (k == "is" and LV.is_token(v))}
    return v


def _token_form(g: str, k: str, tv: Any) -> Any:
    """A setting's template as public() binds it where every token in it needs the project, without "is": each token
    in its place's unit (levels.at_place), its param left out."""
    return LV.at_place(g, k, tv, lambda t: {x: t[x] for x in LV.TOKEN_KEYS if x in t and x != "param"})


def _kept_edit(was: Any, tv: Any) -> Any:
    """An edited setting as it is kept: each bound token in it a token of one's own again, its "is" off and the param of
    the template's token at its place put back. One with no template token at its place stays bound (check refuses it:
    which level it follows can't be told)."""
    if LV.is_bound(was):
        if not LV.is_token(tv):
            return was
        out = {k: x for k, x in was.items() if k != "is"}
        if "param" in tv:
            out["param"] = tv["param"]
        return out
    if isinstance(was, dict):
        return {k: _kept_edit(x, tv.get(k) if isinstance(tv, dict) else None) for k, x in was.items()}
    return was


def _read_at(sent: dict, levels: dict) -> Dict[str, Any]:
    """The picks a bound form was read at: its picks (the defaults where they don't fit its levels), each level's put
    right by the form's own levelText where those words are another of that level's choices' (a form sent back with
    only its picks changed is still compared with what it was read at)."""
    try:
        pk = LV.picks(levels, sent.get("picks") if isinstance(sent.get("picks"), dict) else None)
    except LV.LevelError:
        pk = LV.default_picks(levels)
    said = sent.get("levelText") if isinstance(sent.get("levelText"), dict) else {}
    for pid, p in levels.items():
        w = said.get(pid)
        if isinstance(w, str) and LV.short(levels, pid, pk[pid], pk) != w:
            pk[pid] = next((c["id"] for c in p["choices"] if LV.short(levels, pid, c["id"], pk) == w), pk[pid])
    return pk


def unbind(recipe: dict) -> dict:
    """A recipe as public() gives it, bound to its levels, made the stored form again: each text and setting public()
    set its template beside put back as written (aboutTpl, needsTpl, a step's nameTpl, askTpl and settingsTpl), except
    where the sender changed what was sent: there what was sent is kept, and a plain value no longer follows the level.

    What was sent is compared with what the templates give at the picks the form was read at (_read_at). A setting
    still holding a bound token (with "is") whose token is as its template makes it was never edited, whatever levels or
    picks were sent with it: its template stands. One whose token was changed (its unit, dB or times) is kept as a
    token of one's own (without "is"). A text left as the form's own levelText words made it follows the level again
    too, when every setting of its step (of the recipe, for about and needs) does: a level whose words were edited
    then reads as it plays. picks, levelText and the templates are dropped. A token still bound to a choice after that
    (one with no template beside) is refused: the stored form never carries one."""
    sent = copy.deepcopy(recipe)
    tpl = copy.deepcopy(recipe)
    steps = tpl.get("steps")
    if not isinstance(steps, list) or not all(isinstance(st, dict) and isinstance(st.get("settings") or {}, dict) for st in steps):
        _strip_public(tpl)                       # not a recipe's shape: check() says what is wrong with it
        return tpl
    for k in ("about", "needs", "before"):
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
    try:
        lv = LV.check(tpl.get("levels"))
        try:
            bound = LV.apply(tpl, _read_at(sent, lv))
        except LV.LevelError:
            bound = LV.apply(tpl)                # the sent picks no longer fit the sent levels: at their defaults
        defaults = LV.apply(tpl)
    except LV.LevelError as e:
        raise _from_level(e) from None
    said = sent.get("levelText") if isinstance(sent.get("levelText"), dict) else {}
    words = {p: w for p, w in said.items() if isinstance(w, str)}

    def as_read(text: Any, tmpl: Any, now: Any, dflt: Any, follows: bool) -> bool:
        """A sent text never edited: as the templates give it at the picks the form was read at, or (its settings all
        following) as the form's own words made it, or as the defaults give it."""
        if text == now:
            return True
        if not follows or not isinstance(tmpl, str):
            return False
        return text == LV.PLACEHOLDER.sub(lambda m: words.get(m.group(1), m.group(0)), tmpl) or text == dflt

    follows_all = True
    for st, sst, bst, dst in zip(steps, sent["steps"], bound["steps"], defaults["steps"]):
        follows = True
        stpl = sst.get("settingsTpl")
        for g, kv in stpl.items() if isinstance(stpl, dict) else ():
            for k, tv in kv.items() if isinstance(kv, dict) else ():
                was = (sst.get("settings") or {}).get(g)
                if not isinstance(was, dict) or k not in was:
                    continue
                v = was[k]
                if _unbound(v) == _unbound(((bst.get("settings") or {}).get(g) or {}).get(k)):
                    continue                     # as the app gave it at the picks the form was read at
                if _holds_bound(v) and _unbound(v) == _token_form(g, k, tv):
                    continue                     # bound as read, its token unchanged: the levels or picks sent with it changed, not it
                st["settings"][g][k] = _kept_edit(v, tv)
                follows = False
        follows_all = follows_all and follows
        for k in ("name", "ask"):
            if k + "Tpl" in sst and k in sst and not as_read(sst[k], sst[k + "Tpl"], bst.get(k), dst.get(k), follows):
                st[k] = sst[k]
    for k in ("about", "needs", "before"):
        if k + "Tpl" in sent and k in sent and not as_read(sent[k], sent[k + "Tpl"], bound.get(k), defaults.get(k), follows_all):
            tpl[k] = sent[k]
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
    """Each level's side: as declared, else as its steps bind it (the device's output or its input), else "output"; a
    switch (levels.is_switch) has none and is left out. Raises RecipeError for a level bound to both sides, for one bound against its declared side, or for a binding
    to a setting no level can set."""
    return _level_sides(levels, steps)[0]


def _level_sides(levels: dict, steps: list) -> Tuple[Dict[str, str], Dict[str, Dict[str, List[str]]]]:
    """level_sides(), and where each level is bound: {level: {side: ["step 2 (Output level)", ...]}}, each step once."""
    bound: Dict[str, Dict[str, List[str]]] = {n: {"output": [], "input": []} for n in levels}
    for i, st in enumerate(steps or []):
        for g, kv in ((st or {}).get("settings") or {}).items():
            for k, v in (kv or {}).items() if isinstance(kv, dict) else ():
                for t, sd in _level_bindings(g, k, v):
                    if sd is None:
                        raise RecipeError(f"step {i + 1}: {g}.{k} isn't a level the sequence's level can set", i, "settings")
                    n = t.get("param", "level")
                    said = f"step {i + 1} ({(ST.SCHEMA[g][k].label or k) if g in ST.SCHEMA and k in ST.SCHEMA[g] else k})"
                    if n in bound and said not in bound[n][sd]:
                        bound[n][sd].append(said)
    out: Dict[str, str] = {}
    for n, lv in levels.items():
        if LV.is_switch(lv):                         # a switch gives no level, so has no side (no token can name it)
            continue
        got = [sd for sd in LV.SIDES if bound[n][sd]]
        name = f"level “{lv.get('label') or n}”"
        if len(got) > 1:
            raise RecipeError(f"{name} is bound to the device's output in {', '.join(bound[n]['output'])} and to its input in "
                              f"{', '.join(bound[n]['input'])}: a level is one side", None, "levels")
        if lv.get("side") and got and got[0] != lv["side"]:
            raise RecipeError(f"{name} is the device's {lv['side']} level, but {', '.join(bound[n][got[0]])} would set its {got[0]}", None, "levels")
        out[n] = lv.get("side") or (got[0] if got else "output")
    return out, bound


def _is_num(x: Any) -> bool:
    """A finite number (an integer too large to be one is not)."""
    try:
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))
    except OverflowError:
        return False


def _token_problem(t: dict, place: str) -> Optional[str]:
    """What is wrong with a level token's unit where it sits (`place`: the unit of its place, a setting's or "mV" in
    fromGain's mv), or None: a token is worked out in its place's unit, so its own is of the same kind (V, mV and dBV;
    W and mW); a peak-to-peak setting (Vpp) takes V or mV with times, the waveform's peak to peak over its RMS."""
    u = t["level"]
    if place == "Vpp":
        if u in ("V", "mV") and "times" in t:
            return None
        return (f"it is in Vpp: a level token on it is in V or mV with times, the waveform's peak to peak over its RMS "
                f"(2 for a square, 3.46 for a triangle), not {u}" + (" without times" if u in ("V", "mV") else ""))
    if place not in LV.UNITS or LV.target_unit(place, u) is not None:
        return None                                  # a setting no level can set: level_sides says so
    return f"it is in {place}: a level token on it is in {'V, mV or dBV' if place in LV.VOLT_UNITS else 'W or mW'} (worked out in {place}), not {u}"


def _misplaced_token(v: dict) -> bool:
    """A level token somewhere inside a relative form where none can sit (TOKEN_PLACES)."""
    for key, x in v.items():
        if key == "fromGain" and isinstance(x, dict):
            if any(_holds_token(xx) and not (kk in ("mv", "else") and LV.is_token(xx)) for kk, xx in x.items()):
                return True
        elif key == "else" and LV.is_token(x) and ("rated" in v or "ratedDbv" in v):
            continue
        elif _holds_token(x):
            return True
    return False


def _else_problem(x: Any, place: str) -> Optional[str]:
    if LV.is_token(x):
        p = _token_problem(x, place)
        return None if p is None else "else: " + p.replace("it is in", "the setting is in", 1)
    if not _is_num(x):
        return f"else is a number in {place}, or a level token"
    return None


def _form_problem(g: str, k: str, v: Any) -> Optional[str]:
    """What is wrong with a setting's value given as a level token or a relative form, in words after "step N: g.k: ",
    or None: its shape (numbers where numbers go, fromGain an object with mv over 0, ceiling true, only the form's own
    keys), where a token sits (TOKEN_PLACES) and its unit (_token_problem), and the form on a setting of the right kind
    (timesLoad in ohms, timesRate in Hz, ceiling on a generator level in dBV, fromGain and ratedDbv on an output level in
    dBV, rated on an output level of its unit's kind)."""
    if not isinstance(v, dict):
        return None
    f = ST.SCHEMA[g][k]
    unit, side = f.unit, ST.level_side(g, k)
    if LV.is_token(v):
        return _token_problem(v, unit)
    forms = ["inputMax"] if "inputMax" in v else [x for x in RELATIVE_TOKENS if x in v]     # inputMax may carry a rated of its own
    if len(forms) != 1:
        return f"a setting's value is {FORMS}, not {json.dumps(v, ensure_ascii=False, default=str)[:120]}"
    form = forms[0]
    if _misplaced_token(v):
        return TOKEN_PLACES
    keys = {"timesLoad": ("timesLoad",), "timesRate": ("timesRate",), "ceiling": ("ceiling",), "fromGain": ("fromGain",),
            "ratedDbv": ("ratedDbv", "else"), "rated": ("rated", "unit", "else"), "inputMax": ("inputMax", "dB", "rated"),
            "fromL1": ("fromL1",)}[form]
    extra = [x for x in v if x not in keys]
    if extra:
        return f"{form} goes with " + (", ".join(keys[1:]) or "nothing else") + f", not {extra[0]!r}"
    x = v[form]
    if form == "fromL1":
        lo, hi = FROM_L1_DB
        if not _is_num(x) or not lo <= x <= hi:
            return f"fromL1 is a number of dB from {lo:g} to {hi:g}: the level under L1, the most the DAC takes".replace("-", "−")
        if unit != "dBFS":
            return f"fromL1 gives a level in dBFS: it goes on a setting in dBFS (dac.level), and this one is in {unit or 'no unit'}"
        return None
    if form in ("timesLoad", "timesRate"):
        if not _is_num(x) or x <= 0:
            return f"{form} is a number over 0"
        want = "Ω" if form == "timesLoad" else "Hz"
        if unit != want:
            return f"{form} is for a setting in {'ohms' if want == 'Ω' else 'Hz'}, and this one is in {unit or 'no unit'}"
        return None
    if form == "inputMax":
        if x is not True:
            return "inputMax is true: {\"inputMax\": true} is the most the analyzer's inputs allow into the load"
        for key, (lo, hi), what in (("dB", INPUT_MAX_DB, "the margin under it"), ("rated", INPUT_MAX_RATED_DB, "dB from the rated output")):
            if key in v and (not _is_num(v[key]) or not lo <= v[key] <= hi):
                return f"inputMax's {key} ({what}) is a number between {lo:g} and {hi:+g}".replace("+0", "0").replace("-", "−")
        if side != "output" or unit not in ("V", "W"):
            return "inputMax gives a level at the device's output in volts or watts: it goes on an output level in V or W (tvl.toW, thd.outV), not here"
        return None
    if form == "ceiling":
        if x is not True:
            return "ceiling is true: {\"ceiling\": true} is the project's ceiling"
        if side != "input" or unit != "dBV":
            return "the project's ceiling is a generator level in dBV: it goes on a level at the device's input (maxout.top, thd.level), not here"
        return None
    if form == "fromGain":
        if not isinstance(x, dict):
            return "fromGain is an object: {\"mv\": 5, \"else\": -6}"
        extra = [kk for kk in x if kk not in ("mv", "else")]
        if extra:
            return f"fromGain goes with mv and else, not {extra[0]!r}"
        if "mv" not in x:
            return "fromGain needs mv: the millivolts in, its output worked out from the gain measured before"
        if LV.is_token(x["mv"]):
            if LV.target_unit("mV", x["mv"]["level"]) is None:
                return f"fromGain's mv is in millivolts: a level token in it is in V, mV or dBV, not {x['mv']['level']}"
        elif not _is_num(x["mv"]) or x["mv"] <= 0:
            return "fromGain's mv is a number of millivolts over 0, or a level token"
        if side != "output" or unit != "dBV":
            return "fromGain gives the device's output level in dBV: it goes on an output level in dBV (noise.snrRef), not here"
        return _else_problem(x["else"], unit) if "else" in x else None
    if not _is_num(x):
        return f"{form} is a number of dB from the rated output"
    if form == "ratedDbv":
        if side != "output" or unit != "dBV":
            return "ratedDbv gives the rated output in dBV: it goes on an output level in dBV (noise.snrRef), not here"
    else:
        ru = v.get("unit", "V")
        if ru not in ("W", "V"):
            return f"rated's unit is \"W\" or \"V\", not {json.dumps(ru, ensure_ascii=False, default=str)}"
        if side != "output" or unit not in ("V", "W", "dBV"):
            return "rated gives the rated output: it goes on an output level in V, W or dBV, not here"
        if (ru == "W") != (unit == "W"):
            return f"the rated output in {ru} can't set a setting in {unit}: give rated the unit {'W' if unit == 'W' else 'V'}"
    return _else_problem(v["else"], unit) if "else" in v else None


_CLAUSE = re.compile(r'^\s*(\w+)\s*(==|!=)\s*"([^"]*)"\s*$')


def no_effect(g: str, k: str, given: dict, page: Optional[dict] = None) -> Optional[str]:
    """Why setting g.k has no effect as a step sets its group, in words naming what is in force ("Level control is
    “Output volts” (it takes effect with “Generator”)"), or None when it has. `given`: the step's own settings of the
    group, over the app's defaults, or over `page`, the group as the step is set up (its preset among it)."""
    f = (ST.SCHEMA.get(g) or {}).get(k)
    if f is None or f.relevant is None:
        return None
    base = dict(page) if page is not None else {kk: ff.default for kk, ff in ST.SCHEMA[g].items()}
    leaves = dict(base, **{kk: vv for kk, vv in (given or {}).items() if kk in ST.SCHEMA[g] and not isinstance(vv, dict)})
    if _relevant(g, k, leaves):
        return None
    when = getattr(f.relevant, "when", "")
    said = []
    for clause in when.split(" and ") if when else ():
        m = _CLAUSE.match(clause)
        if not m:
            continue
        key, op, want = m.groups()
        if key not in ST.SCHEMA[g] or (leaves.get(key) == want) == (op == "=="):
            continue                                  # this part holds
        lab = ST.SCHEMA[g][key].label
        shown = lambda v: TM.choice_label(g, key, v)          # (a choice by the name the window shows it by)
        said.append(f"{lab} is “{shown(leaves.get(key))}” (it takes effect with "
                    + (f"“{shown(want)}”)" if op == "==" else f"anything but “{shown(want)}”)"))
    return "; ".join(said) or None


def _crest_problem(g: str, k: str, v: Any, given: dict) -> Optional[str]:
    """What is wrong with a level token on a peak-to-peak setting (wave.vpp, wave.outVpp) against the shape it plays,
    or None. Its times turns the level's RMS into the wave's peak to peak, so it is the shape's own (CREST_PP: 2 for a
    square, 3.46 for a triangle), and the step sets the shape itself (`given`: its settings of the group): a times written for another shape (2.83, a sine's) plays the level 1.41 times over
    as a square, +3 dB. dB moves the level up or down."""
    if not LV.is_token(v) or ST.SCHEMA[g][k].unit != "Vpp":
        return None
    shape = given.get("shape")
    times = float(v.get("times") or 1.0)
    if shape not in CREST_PP:
        return ("its times turns the level into the wave's peak to peak, which depends on the shape (2 for a square, 3.46 "
                "for a triangle): set the shape (Shape, wave.shape) in this step")
    want = CREST_PP[shape]
    off = 20 * math.log10(times / want)
    if abs(off) > CREST_TOL_DB:
        return (f"times {times:g} isn't a {shape.lower()}'s peak to peak over its RMS ({want:.3g}): the "
                f"{shape.lower()} would play {times / want:.3g} times the level's RMS ({'+' if off > 0 else '−'}{abs(off):.1f} dB). "
                f"Make times {want:.3g} (a {'triangle' if shape == 'Square' else 'square'}'s is "
                f"{CREST_PP['Triangle' if shape == 'Square' else 'Square']:.3g}), and dB to play above or below the level")
    return None


def _text(x: Any, what: str, step: Optional[int] = None, field: Optional[str] = None) -> str:
    """A text field as kept (trimmed; "" when left out), or RecipeError for one that isn't text."""
    if x is None:
        return ""
    if not isinstance(x, str):
        raise RecipeError(("" if step is None else f"step {step + 1}: ") + f"{what} is text", step, field)
    return x.strip()


def _cut(s: str, n: int) -> str:
    """s cut to n characters at most, at a word when one ends in its second half."""
    if len(s) <= n:
        return s
    sp = s[:n + 1].rfind(" ")
    return (s[:sp] if sp >= n // 2 else s[:n]).rstrip()


def _placeholder_problem(text: str, names: Iterable[str], what: str, filled: bool = True) -> Optional[str]:
    """A {placeholder} in a text that won't become words, or None: one naming no level of the recipe, or any in a text
    that isn't filled in (`filled` false: a step's note, the name its reading is kept under)."""
    names = list(names)
    for m in LV.PLACEHOLDER.finditer(text or ""):
        n = m.group(1)
        if not filled:
            return f"{what} has {{{n}}}, and it isn't filled in there: {what} is saved as written"
        if n not in names:
            return (f"{what} has {{{n}}}, and the sequence has no level of that name"
                    + (": " + ", ".join(f"{{{q}}}" for q in names) if names else ": it has no levels"))
    return None


def as_kept(settings: Any) -> Any:
    """A step's settings with every choice, and every On or Off, as the program itself writes it ("audio device" is "Audio
    device", "8192" is 8192): what compares with a choice then never meets another spelling. A value that is none of a
    setting's choices, and anything that is no settings, stays as it is, for the check to refuse in its words."""
    if not isinstance(settings, dict):
        return settings

    def one(g: str, k: str, v: Any) -> Any:
        f = (ST.SCHEMA.get(g) or {}).get(k) if isinstance(g, str) and isinstance(k, str) else None
        if f is None or isinstance(v, (dict, list)) or not (f.choices or f.type == "bool"):
            return v
        try:
            return ST.check_value(g, k, v)
        except ST.SettingsError:
            return v
    return {g: {k: one(g, k, v) for k, v in kv.items()} if isinstance(kv, dict) else kv for g, kv in settings.items()}


def check(recipe: Any, idle: bool = False, older: Optional[bool] = None) -> dict:
    """A recipe as it will be kept: every step a known measurement setting only its own group and path, its settings ones
    that exist (their plain values are problems() when they don't fit, which saving refuses; relative values and level
    tokens are worked out against the project before a run), its levels sound, every level token naming one of them
    and doing something as the step sets the rest (no_effect). `idle`, for a file of the user's to stay listed and open
    in the sequence editor: a token that does nothing is let through, and so is a setting that only the project states
    since 0.57.0 (NOT_IN_STEPS; the DAC page's never were a step's): saving it is refused. `older`: only the second
    is let through (a run: refused where the project has another value). `base`, of a
    file of an earlier version, is read and left out; `preset` stays only where it names one. A recipe as public() gives
    it is made the stored form first (unbind). Raises RecipeError saying what is wrong."""
    if not isinstance(recipe, dict):
        raise RecipeError("a sequence is an object: {name, about, steps: [...]}")
    sound(recipe)
    if _is_public(recipe):
        recipe = unbind(recipe)
    name = _text(recipe.get("name"), "name", None, "name")
    if not name:
        raise RecipeError("a sequence needs a name", None, "name")
    texts = {k: _text(recipe.get(k), k, None, k) for k in ("about", "needs", "before")}
    session = recipe.get("session")
    if session is not None and not isinstance(session, dict):
        raise RecipeError("session is an object, {\"dut\": \"device\" | \"none\"}, or left out", None, "session")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipeError("a sequence needs at least one step", None, "steps")
    if len(steps) > MAX_STEPS:
        raise RecipeError(f"a sequence holds {MAX_STEPS} steps at most", None, "steps")
    try:
        levels = LV.check(recipe.get("levels"))
    except LV.LevelError as e:
        raise _from_level(e) from None
    for k in ("about", "needs", "before"):
        why = _placeholder_problem(texts[k], levels, k)
        if why:
            raise RecipeError(why, None, k)
    out_steps = []
    for i, st in enumerate(steps):
        where = f"step {i + 1}"
        if not isinstance(st, dict):
            raise RecipeError(f"{where}: a step is an object: {{meas, name, settings, load, ask, note, limit, onFail}}", i)
        unknown = [k for k in st if k not in STEP_KEYS and k not in BACK_STEP_KEYS]     # title and the templates: public()'s, on their way back
        if unknown:
            raise RecipeError(f"{where}: no such field {unknown[0]!r}: a step has " + ", ".join(k for k in STEP_KEYS if k != "seconds")
                              + " (a timed rest: meas \"rest\", name and seconds)", i, unknown[0])
        m = st.get("meas")
        if m == REST:
            out_steps.append(_rest_step(st, i, steps))
            continue
        if m not in ST.MEASUREMENTS:
            raise RecipeError(f"{where}: no measurement {m!r}: " + ", ".join(ST.MEASUREMENTS), i, "meas")
        if "seconds" in st:
            raise RecipeError(f"{where}: seconds is a timed rest's length (meas \"rest\"), not a measurement's setting", i, "seconds")
        if m == "imp":
            raise RecipeError(f"{where}: Impedance needs the jig in place of a device: it runs on its own", i, "meas")
        # (a recipe file of an earlier version: today's keys, and none it holds that this version took out)
        settings = as_kept(ST.without_retired(ST.renamed_keys(st.get("settings") or {})))
        if not isinstance(settings, dict):
            raise RecipeError(f"{where}: settings is an object of groups: {{\"{m}\": {{...}}}}", i, "settings")
        for g, kv in settings.items():
            if g != m and g not in STEP_GROUPS:
                raise RecipeError(f"{where}: settings can't set {g!r}: a step sets only its own measurement's settings ({m!r}) "
                                  f"and \"path\" (the wiring it needs), and \"dac\" (the DAC and the format it plays)", i, "settings")
            if not isinstance(kv, dict):
                raise RecipeError(f"{where}: settings.{g} is an object of settings", i, "settings")
            for k, v in kv.items():
                if k not in ST.SCHEMA[g]:
                    raise RecipeError(f"{where}: no setting {g}.{k}", i, "settings")
                if k in NOT_IN_STEPS.get(g, ()) and not ((idle if older is None else older) and g != "dac"):
                    raise RecipeError(f"{where}: {g}.{k} can't be set in a step, because {NOT_IN_STEPS[g][k]}", i, "settings")
                if _holds_bound(v):
                    raise RecipeError(f"{where}: {g}.{k}: {BOUND_REFUSED}", i, "settings")
                if _bad_level_token(v):           # at the top, or nested ({"fromGain": {"mv": {"level": ...}}}, {"rated": {"else": ...}})
                    raise RecipeError(f"{where}: {g}.{k}: a level token's level is its unit: " + ", ".join(LV.UNITS), i, "settings")
                why = _form_problem(g, k, v)
                if why:
                    raise RecipeError(f"{where}: {g}.{k}: {why}", i, "settings")
        load = st.get("load")
        if load is not None:
            try:
                load = float(load)
            except (TypeError, ValueError, OverflowError):
                raise RecipeError(f"{where}: load is a number of ohms, or left out", i, "load") from None
            if not 0.1 <= load <= 1e6:
                raise RecipeError(f"{where}: load is between 0.1 Ω and 1 MΩ", i, "load")
        limit = st.get("limit")
        if limit is True:                              # (a boolean is no figure: only false, "not graded", is taken)
            raise RecipeError(f"{where}: limit is a number, false (not graded), or left out", i, "limit")
        if limit is not None and limit is not False:
            try:
                limit = float(limit)
                if not math.isfinite(limit):           # "nan" or "inf" as text
                    raise ValueError(limit)
            except (TypeError, ValueError, OverflowError):
                raise RecipeError(f"{where}: limit is a number, or left out", i, "limit") from None
            if m not in ST.SCHEMA["limits"]:
                raise RecipeError(f"{where}: {ST.TITLES[m]} has no limit to set", i, "limit")
        marginal = True if st.get("marginal") is None else st.get("marginal")
        if marginal is not True and marginal is not False:
            raise RecipeError(f"{where}: marginal is false (the step's grade is pass or fail only, never marginal) or left out", i, "marginal")
        on_fail = st.get("onFail") or "continue"
        if on_fail not in FAIL_ACTIONS:
            raise RecipeError(f"{where}: onFail is \"continue\" or \"stop\"", i, "onFail")
        if (st.get("base") or "page") not in BASES:    # (read, and not used: every step starts from the app's defaults)
            raise RecipeError(f"{where}: base can only be \"page\" or \"defaults\", in a file from an earlier version. It has not "
                              "been used since 0.57.0. Leave it out", i, "base")
        said = {k: _text(st.get(k), {"name": "its name", "preset": "preset (a saved preset's name)", "ask": "ask (the instruction shown first)",
                                     "note": "note (the reading asked for)"}[k], i, k) for k in ("name", "preset", "ask", "note")}
        for k, what, filled in (("name", "its name", True), ("ask", "the instruction shown first", True), ("note", "the reading asked for", False)):
            why = _placeholder_problem(said[k], levels, what, filled)
            if why:
                raise RecipeError(f"{where}: {why}", i, k)
        step = {"name": _cut(said["name"] or ST.TITLES[m], 80), "meas": m, "settings": copy.deepcopy(settings),
                **({"preset": said["preset"][:80]} if said["preset"] else {}), "load": load, "ask": said["ask"][:300],
                "note": said["note"][:80], "limit": limit, "onFail": on_fail}
        if marginal is False:
            step["marginal"] = False                   # graded pass or fail only
        place = st.get("series")
        if place not in (None, "", False) + SERIES_PLACES:
            raise RecipeError(f"{where}: series is \"first\" (a step that doesn't follow the level runs once, in the first "
                              f"round) or \"last\" (once, after the last round), or left out (the app places it)", i, "series")
        if place:
            step["series"] = place
        after = st.get("askAfterPrevious")
        if after not in (None, False, True) or isinstance(after, (int, float)) and not isinstance(after, bool):
            raise RecipeError(f"{where}: askAfterPrevious is true (its ask undoes what the step before changed on the bench, "
                              f"and is shown only right after that step) or false", i, "askAfterPrevious")
        if after is True:
            if i == 0:
                raise RecipeError(f"{where}: askAfterPrevious: the first step has no step before it, so its ask would never be shown", i, "askAfterPrevious")
            if isinstance(steps[i - 1], dict) and steps[i - 1].get("meas") == REST:
                raise RecipeError(f"{where}: askAfterPrevious: the step before is a timed rest, which changes nothing on the bench "
                                  "to undo", i, "askAfterPrevious")
            if not step["ask"]:
                raise RecipeError(f"{where}: askAfterPrevious marks the step's ask (the instruction shown first) as undoing the "
                                  f"step before: give the step an ask, or leave askAfterPrevious out", i, "askAfterPrevious")
            step["askAfterPrevious"] = True
        bench = st.get("bench")
        if bench not in (None, ""):
            if bench not in BENCH_CHANGES:
                raise RecipeError(f"{where}: bench is " + " or ".join(f'"{b}"' for b in BENCH_CHANGES)
                                  + " (how its ask changes the bench, drawn with it), or left out", i, "bench")
            if not step["ask"]:
                raise RecipeError(f"{where}: bench says how the step's ask changes the bench: give the step an ask, or "
                                  "leave bench out", i, "bench")
            if (step["settings"] or {}).get("path") or step["load"] is not None:
                raise RecipeError(f"{where}: a cable swap is a step of its own: put the wiring or load change in the step "
                                  "before it", i, "bench")
            step["bench"] = bench
        prev = st.get("usesPrevious")
        if prev is not None and not isinstance(prev, bool):
            raise RecipeError(f"{where}: usesPrevious is true (the step takes a value from the result of the step before "
                              "it, and is turned off, skipped and run again with it) or false", i, "usesPrevious")
        if prev is True:
            if not any(isinstance(x, dict) and x.get("meas") != REST for x in steps[:i]):
                raise RecipeError(f"{where}: usesPrevious: there is no step before it (a timed rest has no result)", i, "usesPrevious")
            step["usesPrevious"] = True
        req = st.get("noteRequired")
        if req is not None and not isinstance(req, bool):      # (1 and 0 are not true and false here)
            raise RecipeError(f"{where}: noteRequired is true (its note must be typed before Continue is taken) or false "
                              "(the note may be left empty: the default)", i, "noteRequired")
        if req is True:
            if not step["note"]:
                raise RecipeError(f"{where}: noteRequired asks for the step's note, and the step has none: give it a note, "
                                  "or leave noteRequired out", i, "noteRequired")
            step["noteRequired"] = True
        sw = st.get("switch")
        if sw not in (None, "", False):
            if not isinstance(sw, str) or not LV.is_switch(levels.get(sw)):
                offered = [n for n in levels if LV.is_switch(levels[n])]
                raise RecipeError(f"{where}: switch names a level of the sequence that is a switch (\"switch\": true), whose "
                                  f"entries turn the step on or off: " + (", ".join(offered) or "this sequence has none"), i, "switch")
            step["switch"] = sw
        if "bench" in step:                            # last, as a recipe's step is written (STEP_KEYS)
            step["bench"] = step.pop("bench")
        out_steps.append(step)
    try:
        LV.check_tokens({"steps": out_steps}, levels)
    except LV.LevelError as e:
        raise _from_level(e) from None
    for i, st in enumerate(out_steps):                 # a token that does nothing as the step sets the rest: refused, but for `idle`
        for g, kv in st["settings"].items():
            for k, v in kv.items():
                if _holds_token(v) and not idle and not st.get("preset"):     # (the settings of a preset named in an
                    # earlier version's file are not known here: the check before the run applies it)
                    why = no_effect(g, k, kv)
                    if why:
                        raise RecipeError(f"step {i + 1}: {g}.{k} ({ST.SCHEMA[g][k].label}) follows the sequence's level, but has no "
                                          f"effect as the step sets it: {why}", i, "settings")
                why = _crest_problem(g, k, v, kv)
                if why:
                    raise RecipeError(f"step {i + 1}: {g}.{k} ({ST.SCHEMA[g][k].label}): {why}", i, "settings")
    session = session or {}
    dev = recipe.get("device")
    out = {"name": _cut(name, 80), "about": texts["about"][:1000], "needs": texts["needs"][:1000],
           "device": dev if isinstance(dev, str) and dev in DEVICES else None,
           "session": {"dut": session["dut"]} if isinstance(session.get("dut"), str) and session["dut"] in ("none", "device") else {}}
    if texts["before"]:
        # what the person must know or set before the run starts (a warm-up, the volume): shown on the sheet Run opens,
        # confirmed once, never a stop once the run has begun (the owner, 26 November). A file without it reads as before.
        out["before"] = texts["before"][:1000]
    if levels:
        sides, bound = _level_sides(levels, out_steps)
        worked = {n for n in levels if "side" not in levels[n]}
        for n, sd in sides.items():
            levels[n]["side"] = sd
        labels = {n: lv["label"] for n, lv in levels.items()}
        for n, sd in sides.items():
            if sd == "input":                         # an input level is a voltage the generator plays: checked with every side known
                try:
                    LV.check_input(levels[n], sides, labels)
                except LV.LevelError as e:
                    raise RecipeError(f"{e}" + (f" (its side was worked out as the device's input from {bound[n]['input'][0]}: "
                                                f"a level's side is the output unless its steps set the input)" if n in worked else ""),
                                      None, "levels") from None
        out["levels"] = levels
    ev = recipe.get("every")
    if ev not in (None, "", False):                  # the recipe is to run at every entry of this level in turn
        if not isinstance(ev, str) or ev not in LV.steppable(levels):
            offered = ", ".join(f"{n} ({levels[n]['label']})" for n in LV.steppable(levels))
            raise RecipeError("every is the name of the level whose entries the sequence runs at in turn, one that offers more than "
                              "one: " + (offered or "this sequence has none")
                              + (" (true, the run call's word for the first level, isn't taken in a file)" if ev is True else ""), None, "every")
        out["every"] = ev
    ef = recipe.get("everyFormat")
    if ef not in (None, False):                      # once for each format in the DAC page's list [design 12.5]
        if ef not in FORMAT_KINDS or isinstance(ef, (int, float)) and ef is not True:
            raise RecipeError("everyFormat is true (once for each format in the DAC page's list), \"PCM\" or \"DSD\" (once "
                              "for each of that kind), or left out", None, "everyFormat")
        if out.get("every"):
            raise RecipeError("a sequence runs at each entry of a level in turn (every) or once for each format (everyFormat), "
                              "not both", None, "everyFormat")
        out["everyFormat"] = ef
    out["steps"] = out_steps
    return out


def _rest_step(st: dict, i: int, steps: list) -> dict:
    """A timed rest as it is kept: {name, meas: "rest", seconds}, with the fields every step carries at their
    defaults (it plays nothing, asks nothing and is never graded). Raises RecipeError for anything else in it."""
    where = f"step {i + 1}"
    lo, hi = REST_SECONDS
    sec = st.get("seconds", REST_DEFAULT_S)
    if not _is_num(sec) or not lo <= float(sec) <= hi:
        raise RecipeError(f"{where}: seconds is how long the rest lasts, a number from {lo:g} to {hi:g}", i, "seconds")
    for k, empty in (("settings", ({}, None)), ("preset", ("", None)), ("load", (None,)), ("ask", ("", None)),
                     ("note", ("", None)), ("series", ("", None, False)), ("askAfterPrevious", (None, False)),
                     ("switch", ("", None, False)), ("noteRequired", (None, False)), ("bench", ("", None)),
                     ("usesPrevious", (None, False)), ("base", BASES + (None, "")), ("marginal", (None, True)), ("limit", (None, False))):
        if k in st and st[k] not in empty:
            raise RecipeError(f"{where}: a timed rest has a name and its length in seconds only, not {k}", i, k)
    if st.get("onFail") not in (None, "continue"):
        raise RecipeError(f"{where}: a timed rest has a name and its length in seconds only, not onFail", i, "onFail")
    name = _text(st.get("name"), "its name", i, "name")
    if i + 1 >= len(steps):
        raise RecipeError(f"{where}: a timed rest runs before the step after it, and it is the last step", i, "meas")
    return {"name": _cut(name or REST_NAME, 80), "meas": REST, "settings": {}, "load": None, "ask": "",
            "note": "", "limit": False, "onFail": "continue", "seconds": float(sec)}


def rest_words(seconds: float) -> str:
    """A rest's time in words: "2 min", "1 min 30 s", "45 s"."""
    t = max(0, int(round(float(seconds))))
    m, sec = divmod(t, 60)
    return (f"{m} min" + (f" {sec} s" if sec else "")) if m else f"{sec} s"


def is_rest(st: Any) -> bool:
    return isinstance(st, dict) and st.get("meas") == REST


def depends_on(steps: List[dict]) -> Dict[int, List[dict]]:
    """Which steps use another step's result, and how: {step: [{step: the one it uses, uses: in words}]} (0-based).
    A step whose settings hold fromGain uses the gain of the last Level & distortion step before it; one that holds
    fromL1, and every step after a DAC check in a sequence that has one, uses the last DAC check before it (its L1 and
    L2, which every DAC measurement reads); one with usesPrevious uses the result of the step before it (not a rest):
    the built-in sequences' input overload step turns the volume down to a third of the maximum output the step
    before it reached. A rest uses nothing."""
    out: Dict[int, List[dict]] = {}
    last_thd: Optional[int] = None
    last_dac: Optional[int] = None
    last: Optional[int] = None
    for i, st in enumerate(steps or []):
        if not isinstance(st, dict) or is_rest(st):
            continue
        txt = json.dumps(st.get("settings") or {}, default=str)
        uses: List[dict] = []
        if '"fromGain"' in txt and last_thd is not None:
            uses.append({"step": last_thd, "uses": f"the gain that step {last_thd + 1} measures"})
        if st.get("meas") != "dac" and last_dac is not None:
            uses.append({"step": last_dac, "uses": f"the maximum input level that the DAC check of step {last_dac + 1} finds"})
        if st.get("usesPrevious") is True and last is not None and all(u["step"] != last for u in uses):
            uses.append({"step": last, "uses": f"{RESULT_WORDS.get(steps[last].get('meas'), 'the result')} that step {last + 1} measures"})
        if uses:
            out[i] = uses
        if st.get("meas") == "thd":
            last_thd = i
        elif st.get("meas") == "dac":
            last_dac = i
        last = i
    return out


# what a step that uses the step before takes from it, by that step's measurement (depends_on's words)
RESULT_WORDS = {"maxout": "the maximum output", "thd": "the gain", "tvl": "the level sweep", "fr": "the response"}


def dependents(steps: List[dict], of: Iterable[int]) -> List[int]:
    """Every step that uses the result of one of `of`, or of a step that does (transitively), in order, `of` left out."""
    deps = depends_on(steps)
    have = set(of)
    out: List[int] = []
    for i in sorted(deps):
        if any(d["step"] in have for d in deps[i]) and i not in have:
            have.add(i)
            out.append(i)
    return out


def needed_by(steps: List[dict], of: Iterable[int]) -> List[int]:
    """The steps whose results the steps `of` use, transitively, `of` left out, in order."""
    deps = depends_on(steps)
    have = set(of)
    todo = list(have)
    out: set = set()
    while todo:
        i = todo.pop()
        for d in deps.get(i, []):
            if d["step"] not in have:
                have.add(d["step"])
                out.add(d["step"])
                todo.append(d["step"])
    return sorted(out)


HEADLINE_MAX = 90


def headline(summary: Any) -> str:
    """A step's result as its row in the table shows it: the one or two figures it is for, from its summary. The summary's
    parts (between " · ") with a bare count left out ("6 levels", "31 frequencies"), the first part, and the second
    beside it where both are short; a part that runs on is cut at its first sentence; at most HEADLINE_MAX characters,
    cut at a word (an ellipsis then). The whole summary stays on the step's page."""
    s = " ".join(str(summary or "").split())
    if not s:
        return ""
    parts = []
    for x in s.split(" · "):
        m = re.search(r"[.;](\s|$)", x)
        x = (x[:m.start()] if m and m.start() > 0 else x).strip().rstrip(" .;,:")
        if x and not _COUNT_ONLY.match(x):
            parts.append(x)
    if not parts:
        return ""
    out = parts[0]
    if len(parts) > 1 and len(out) < 45 and len(out) + 3 + len(parts[1]) <= HEADLINE_MAX:
        out += " · " + parts[1]
    if len(out) > HEADLINE_MAX:
        out = _cut(out, HEADLINE_MAX - 1).rstrip(" .;,:") + "…"
    return out


_COUNT_ONLY = re.compile(r"^\d+ [a-z]+$")


def stored(clean: dict, meta: Optional[dict] = None) -> dict:
    """The file form of a checked recipe (what a user's recipe file holds): format and version, the recipe's fields, every
    key of every step, then where it came from and when it was made and last saved (`meta`: from, made, changed). (A
    preset's name stays on a step that holds one: with_preset_values takes it off before a file is written.)"""
    out = {"format": canned.FORMAT, "version": canned.VERSION}
    for k in ("name", "device", "about", "needs", "session"):
        out[k] = copy.deepcopy(clean.get(k))
        if k == "needs" and clean.get("before"):
            out["before"] = clean["before"]
    if clean.get("levels"):
        out["levels"] = copy.deepcopy(clean["levels"])
    if clean.get("every"):
        out["every"] = clean["every"]
    if clean.get("everyFormat"):
        out["everyFormat"] = clean["everyFormat"]
    out["steps"] = [{k: copy.deepcopy(st[k]) for k in STEP_KEYS if k in st} for st in clean.get("steps") or []]
    for k in ("from", "made", "changed"):
        v = (meta or {}).get(k)
        if v:
            out[k] = v
    return out


def listed(recipe: dict, rid: str) -> Tuple[dict, dict]:
    """(the stored form, as the window and the API get it) of the user's sequence in the file `rid`.json. Raises, whatever is
    wrong with it, where the app can't list it: this alone says whether a file is one of the user's sequences, for the list of
    them (Controller._own_cached) and for the uninstall (store.not_sequences)."""
    kept = stored(check(recipe, idle=True), {k: str(recipe[k])[:80] for k in ("from", "made", "changed") if isinstance(recipe.get(k), str)})
    entry = public(dict(kept, id=rid, kind="user", file=f"{rid}.json"))
    json.dumps(entry, default=str, allow_nan=False)      # as the state sends it: one that can't be sent is left out alone
    return kept, entry


# -- working a step's settings out ------------------------------------------------------------------------------------------
def resolve(value: Any, settings: dict, prior: Optional[dict] = None, unit: Optional[str] = None, label: str = "") -> Any:
    """A step's setting as a plain value: a level token bound to its choice (levels.apply) the level it stands for,
    {"timesLoad": x} x times the project's load, {"ceiling": True} its ceiling, {"timesRate": x} x times the sample rate,
    {"fromGain": {"mv": x, "else": y}} the output (dBV) the device gives for x mV in, from the gain a step before
    measured (`prior`: {"gainDb": ...} from the job's last Level & distortion run), `else` when none has. The values
    inside fromGain, and the `else` of rated and ratedDbv, may themselves be bound level tokens. `unit`: the setting's
    (the rated output in V on a setting in dBV is given in dBV; an else that is a plain number is in it). Anything that
    can't be worked out raises RecipeError. `label`: the setting's, to name it when the load is missing."""
    try:
        return _resolve(value, settings, prior, unit, label)
    except RecipeError:
        raise
    except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError) as e:
        raise RecipeError(f"{json.dumps(value, ensure_ascii=False, default=str)[:120]} can't be worked out: {e}") from None


def _resolve(value: Any, settings: dict, prior: Optional[dict], unit: Optional[str], label: str = "") -> Any:
    from . import engine as E
    if isinstance(value, dict):
        if "level" in value:
            if LV.is_bound(value):
                try:
                    return LV.resolve(value, settings)
                except LV.LevelError as e:
                    raise RecipeError(str(e)) from None
            raise RecipeError("a level token is bound to the sequence's entry before it is worked out")
        if "timesRate" in value:
            rate = float(((settings or {}).get("analyzer") or {}).get("rate") or 0)
            return float(round(float(value["timesRate"]) * rate))
        if "fromL1" in value:
            return from_l1(float(value["fromL1"]), settings, prior)
        if "fromGain" in value:
            fg = value["fromGain"]
            gain = (prior or {}).get("gainDb")
            if gain is None:
                if "else" not in fg:
                    if (prior or {}).get("gainClipped"):
                        raise RecipeError("this step needs the device's gain, and the Level & distortion step before it clipped "
                                          "the analyzer's input: its gain is only a lower bound, so it isn't known")
                    raise RecipeError("this step needs the device's gain from a Level & distortion step before it")
                return _resolve(fg["else"], settings, prior, unit, label)
            return round(20 * math.log10(float(_resolve(fg["mv"], settings, prior, "mV")) / 1000.0) + float(gain), 3)
        if "timesLoad" in value:
            load = E.load_ohms({"session": (settings or {}).get("session") or {}})      # none with nothing connected
            x = float(value["timesLoad"])
            if load <= 0:                           # "“Second load” (twice the load) needs the load …"
                times = {1.0: "the load", 2.0: "twice the load", 0.5: "half the load"}.get(x, f"{x:g} times the load")
                raise RecipeError(LV.load_missing(f"“{label}” ({times})" if label else f"a value of {times}"))
            return round(load * x, 6)
        if value.get("ceiling"):
            return ST.ceiling(settings)
        if "inputMax" in value:
            return input_max(value, settings, unit, label)
        if "ratedDbv" in value:
            # {"ratedDbv": dB, "else": x}: the rated output (Project page) in dBV, that many dB up or down, the rating's
            # own voltage, into the load it names, whatever load a step has connected (an S/N's reference: nothing is
            # played at it); `else` when the project gives none
            dbv = E.rated_dbv(settings)
            if dbv is None:
                if "else" not in value:
                    raise RecipeError(f"this step needs the rated output, and {LV.rated_missing(settings)}")
                return _resolve(value["else"], settings, prior, unit, label)
            return round(dbv + float(value["ratedDbv"]), 3)
        if "rated" in value:
            # {"rated": dB, "unit": "W" | "V", "else": x}: the rated output (Project page) that many dB up or down, in watts
            # or volts, as a level played into the load connected: a rating in watts is that power into it (half of 50 W
            # into 8 Ω is 25 W into the 4 Ω a step connects, not the 50 W its 14.1 V would put there), one in volts that
            # voltage; on the one output setting in dBV, the S/N's reference, the rating's own voltage, as ratedDbv;
            # `else` when the project gives none
            dbv = E.rated_dbv(settings)
            if dbv is None:
                if "else" not in value:
                    raise RecipeError(f"this step needs the rated output, and {LV.rated_missing(settings)}")
                return _resolve(value["else"], settings, prior, unit, label)
            if unit == "dBV":
                return round(dbv + float(value["rated"]), 3)
            want = "W" if value.get("unit", "V") == "W" else "V"
            try:
                x = LV.rated_as(float(value["rated"]), want, settings)
            except LV.LevelError:               # a power to be had in volts (or the reverse), and no load connected
                raise RecipeError(LV.load_missing(_named(label, "the rated output in " + ("watts" if want == "W" else "volts")))) from None
            return float(f"{x:.4g}")
        raise RecipeError(f"a setting's value is a plain one, a level token {{\"level\": unit}}, {{\"timesLoad\": x}}, "
                          f"{{\"ceiling\": true}}, {{\"timesRate\": x}} or {{\"rated\": dB, ...}}, not {value!r}")
    return value


def from_l1(db: float, settings: dict, prior: Optional[dict] = None) -> float:
    """{"fromL1": db} worked out [design 12.5, 9.1, 9.2]: db re 0 dB SA-CD [SA-CD Part 2 D.2] when the dac group plays
    DSD (`settings` as
    the step will have it, its own dac settings in); else db re L1 in dBFS, L1 from `prior` ("l1Dbfs": a number, or a
    function of the settings giving it, None where it isn't known: the controller reads the project's last DAC check
    for the device and format in force), 0 dBFS where none is known, as the DAC's runs take it (dacsource.plans).
    Every test level relative to L1 is [AES17 6.2.1]'s rule (its tests are set "relative to the maximum input level")."""
    dac = (settings or {}).get("dac") or {}
    if str(dac.get("format") or "PCM") == "DSD":
        return round(float(db), 3)
    l1 = (prior or {}).get("l1Dbfs")
    if callable(l1):
        l1 = l1(settings)
    base = float(l1) if _is_num(l1) else 0.0
    # held at the least dac.level takes: the check before the run accepts any dB in FROM_L1_DB, and an L1 under 0 dBFS
    # would otherwise take the bottom of that range past what the step can then be set to (l1_words says so)
    return round(max(ST.SCHEMA["dac"]["level"].lo, base + float(db)), 3)


def l1_words(db: float) -> str:
    """fromL1 in words, as a step says it: where L1 comes from, and what stands for it [design 9.1]."""
    head = "L1" if db == 0 else f"{abs(db):g} dB under L1"
    floor = ST.SCHEMA["dac"]["level"].lo
    # near the bottom of its range, an L1 under full scale could take it under the least dac.level takes: held there
    low = f"; never under {floor:g} dBFS".replace("-", "−") if db <= floor + L1_WORDS_FLOOR_DB else ""
    return (f"{head} (the DAC's maximum input level, from the project's last DAC check for the device and format; "
            f"0 dBFS when none has found it; in DSD, {'0 dB SA-CD' if db == 0 else f'{abs(db):g} dB under 0 dB SA-CD'}{low})")


def input_max(value: dict, settings: dict, unit: Optional[str], label: str = "") -> float:
    """{"inputMax": true, "dB"?: x, "rated"?: y} worked out in `unit` (V or W): the most the analyzer's inputs allow at
    the device's output (40 V at the peak, engine.INPUT_PEAK_LIMIT_V, after the gain or divider before them), x dB under
    it, or the rated output y dB up where that is lower, into the load connected (a rating in watts that power into it:
    four times 50 W is 200 W into 8 Ω or 4 Ω alike); never above what an output setting takes (100 V, 1000 W), and a
    hair under, rounded down, so it never tips over the inputs' limit. With no rating given (or no device connected)
    there is nothing to cap it by; a rating given that can't be worked out (watts with no load named on the Project
    page, whatever load a step connects) is refused, never dropped: the cap is the rating's, and has no else."""
    return input_max_set(value, settings, unit, label)[0]


def input_max_set(value: dict, settings: dict, unit: Optional[str], label: str = "") -> Tuple[float, str]:
    """input_max, and what set it: "input" (the analyzer's inputs: no rated output below them, none given, or the form
    names none), "rated" (the rated output `rated` dB up came first: the recipe's own cap) or "setting" (the most the
    output setting takes)."""
    from . import engine as E
    load = E.load_ohms({"session": (settings or {}).get("session") or {}})
    if unit == "W" and load <= 0:
        raise RecipeError(LV.load_missing(_named(label, "the most the analyzer's inputs allow in watts")))
    dbv = E.INPUT_LIMIT_DBV - max(E.ext_db(settings or {})) + float(value.get("dB") or 0.0) - 0.01
    by = "input"
    if value.get("rated") is not None and E.rated_dbv(settings or {}) is not None:
        try:
            capped = LV.rated_as(float(value["rated"]), "dBV", settings)       # a rating in watts: that power into this load (R1)
        except LV.LevelError:                   # a rating in watts, and no load connected to put them into
            raise RecipeError(LV.load_missing(_named(label, "the rated output in volts"))) from None
        if capped < dbv:
            dbv, by = capped, "rated"
    elif value.get("rated") is not None and LV.rated_unplaced(settings):
        who = f"“{label}”" if label else "the step's top"
        raise RecipeError(f"{who} is capped at the rated output, and {LV.rated_missing(settings)}")
    if unit == "W":
        x = 10 ** (dbv / 10.0) / load
    elif unit == "V":
        x = 10 ** (dbv / 20.0)
    else:
        return math.floor(dbv * 1000.0) / 1000.0, by
    if x > LV.BOUNDS[unit][1]:
        x, by = LV.BOUNDS[unit][1], "setting"
    k = 10 ** (math.floor(math.log10(x)) - 3)          # 4 significant figures, rounded down
    return float(f"{math.floor(x / k) * k:.4g}"), by


# What a step that sets its own level plays beside it, so that it plays that level alone, flat and from the analyzer (the
# app's defaults too, which every step starts from since 0.57.0): no other levels or frequencies (Nested sweep levels,
# Nested sweep frequencies), no shaping of the generator (Generator EQ: the inverse RIAA curve puts 20 dB more on the
# treble than the level says) and no outside source in place of the analyzer's tones (Signal source)
ALONE = {"tvf": {"nest": "", "emph": "None", "source": "The analyzer"}, "tvl": {"nest": ""}, "fr": {"emph": "None"}}


def alone(step: dict, keep: Iterable[str] = ()) -> Dict[str, Any]:
    """For a step that sets its own level (a setting of its measurement a level can be bound to, in any form: a plain
    value, a level token, a relative one), the settings of ALONE it doesn't set itself, at the values that play that
    level alone, flat, from the analyzer; `keep`: those its saved setup sets, which stay the saved setup's. {} for a step
    that sets no level."""
    m = step.get("meas")
    own = (step.get("settings") or {}).get(m)
    if m not in ALONE or not isinstance(own, dict) or not any(ST.level_side(m, k) for k in own):
        return {}
    return {k: v for k, v in ALONE[m].items() if k not in own and k not in keep}


def step_patch(step: dict, settings: dict, prior: Optional[dict] = None, keep: Iterable[str] = ()) -> Dict[str, dict]:
    """The settings patch a step applies before it runs, its relative values worked out against the project (and the
    job's earlier results, `prior`). A setting that only the project states (NOT_IN_STEPS) is left out. A step that sets its own level plays it alone, flat, from the analyzer (alone():
    `keep`, the settings its saved setup sets, stay the saved setup's). A noise step with a limit of its own grades
    the noise level (dBV), as limit_unit() and the creator give it, unless its settings or saved setup set the grade."""
    # the step's own plain dac settings first: a level re L1 (fromL1) is the DAC's at the format the step plays
    own_dac = (step.get("settings") or {}).get("dac")
    if isinstance(own_dac, dict) and isinstance(settings, dict):
        settings = dict(settings, dac=dict(settings.get("dac") or {}, **{k: v for k, v in own_dac.items() if not isinstance(v, dict)}))
    out = {g: {k: resolve(v, settings, prior, LV.setting_unit(g, k), setting_label(g, k)) for k, v in kv.items()}
           for g, kv in ((g, {k: v for k, v in kv.items() if k not in NOT_IN_STEPS.get(g, ())}) for g, kv in (step.get("settings") or {}).items())}
    if "imd" in out:
        out["imd"] = ST.older_multitone("imd", out["imd"])     # (a multitone step from before Multitone spacing: Tones per octave)
    extra = alone(step, keep)
    if extra:
        out[step["meas"]] = dict(extra, **out.get(step["meas"], {}))
    own = (step.get("settings") or {}).get("noise")
    if (step.get("meas") == "noise" and takes_limit(step)
            and not (isinstance(own, dict) and "grade" in own) and "grade" not in set(keep)):
        out["noise"] = dict(out.get("noise", {}), grade="Level")
    return out


def setting_label(g: Any, k: Any) -> str:
    """A setting's label as its page shows it ("Second load"), or "" for one the app doesn't have."""
    f = (ST.SCHEMA.get(g) or {}).get(k) if isinstance(g, str) and isinstance(k, str) else None
    return f.label if f is not None else ""


def _named(label: str, what: str) -> str:
    """What a value is, with the setting it is on: "“Stop DUT output level” (the rated output in watts)", or `what` alone."""
    return f"“{label}” ({what})" if label else what


def takes_limit(step: Any) -> bool:
    """Whether a run of the sequence takes this step's limit as its own (Controller._recipe_main, step_patch): any
    value but none and false. Nought is a limit (0.31.0: before, since false equals it in Python, a limit of 0 was run as
    none, while the sequence editor offered it as the step's own limit)."""
    lim = step.get("limit") if isinstance(step, dict) else None
    return lim is not None and lim is not False


def preset_noise_limit(step: dict, presets: Optional[dict]) -> Optional[dict]:
    """The noise limit that a step's preset puts in force (set_up), where the step has none of its own: {limit, level}, `level`
    whether the preset was graded by the noise level (dBV) when it was saved, whatever the step grades by; else None."""
    if step.get("meas") != "noise" or not step.get("preset") or takes_limit(step):
        return None
    kept = ((presets or {}).get("noise") or {}).get(step["preset"])
    if not isinstance(kept, dict) or kept.get("limit") is None:
        return None
    return {"limit": kept["limit"], "level": preset_level(kept)}


def preset_level(preset: dict) -> bool:
    """Whether a Noise & hum preset's limit is a level in dBV (else an SNR): the metric its settings were saved with."""
    return (preset.get("settings") or {}).get("grade") != "S/N against the reference"


def limit_defaults(recipe: Optional[dict], presets: Optional[dict] = None) -> Dict[str, dict]:
    """What a sequence gives a project's own limits as their defaults (the owner's decision of 11 December 2026: limits
    stay off by default, and their defaults are its kind of device's, its Test sequence's): {limits key: {value, step,
    grade}}, from the first step of each measurement whose limit is a number (a step with none, or set not to be graded,
    gives none, and the next step of that measurement is looked at); a figure its limit cannot hold is none.
    Noise & hum's figure is one of the metric its step grades by, the step's effective one (`grade`): its own Noise limit
    metric, else its saved setup's (`presets`, {meas: {name: {settings}}}), else "Level", as step_patch sets it where
    the step carries a limit; None where the step names a saved setup not to be found here, its metric not known: no
    default then. Every other measurement's `grade` is None."""
    out: Dict[str, dict] = {}
    for i, st in enumerate((recipe or {}).get("steps") or []):
        m = st.get("meas") if isinstance(st, dict) else None
        lim = st.get("limit") if isinstance(st, dict) else None
        # (only a limit a run of the sequence takes: takes_limit)
        if m == "on" or m not in ST.SCHEMA["limits"] or m in out or not takes_limit(st) or not isinstance(lim, (int, float)):
            continue
        try:
            value = ST.check_value("limits", m, float(lim))
        except (ST.SettingsError, TypeError, ValueError, OverflowError):
            continue
        grade = None
        if m == "noise":
            own = (st.get("settings") or {}).get("noise")
            pre = st.get("preset") or ""
            kept = (((presets or {}).get("noise") or {}).get(pre) or {}) if pre else {}
            kept = kept.get("settings") if isinstance(kept.get("settings"), dict) else None
            if isinstance(own, dict) and isinstance(own.get("grade"), str):
                grade = own["grade"]
            elif pre and kept is None:
                grade = None                           # (a saved setup not here: the metric it grades by is not known)
            elif kept is not None and isinstance(kept.get("grade"), str):
                grade = kept["grade"]
            else:
                grade = "Level"
        out[m] = {"value": value, "step": i, "grade": grade}
    return out


def defaults_patch(meas: str, digital: bool = False) -> Dict[str, dict]:
    """What every step puts back first (0.57.0): each run and analysis setting of its measurement's group at the app's
    default, and, for a step that runs with a DAC (`digital`), of the DAC page's group too, which every such run reads.
    Left as the project has them: the view settings (how a page shows a result) and what describes the device and its
    connection (PROJECT_OWN). {} for a timed rest, which sets nothing."""
    if meas == REST:
        return {}
    return {g: {k: copy.deepcopy(f.default) for k, f in ST.SCHEMA[g].items() if f.kind in ("run", "analysis")
                and k not in PROJECT_OWN.get(g, ())} for g in dict.fromkeys((meas,) + (("dac",) if digital else ()))}


class PresetGone(RecipeError):
    """A step names a preset that isn't there."""


def _plain(kv: Any) -> dict:
    return {k: v for k, v in kv.items() if not isinstance(v, dict)} if isinstance(kv, dict) else {}


def runs_with_dac(step: dict, settings: dict) -> bool:
    """Whether a step runs with a DAC, on the project as it stands (`settings`) and with what the step sets of the DAC page."""
    own = _plain((step.get("settings") or {}).get("dac"))
    return ST.dac_reads(step.get("meas"), {"dac": dict(settings.get("dac") or {}, **own)})


def goes_round(recipe: Any) -> bool:
    """Whether a run of a sequence may take its steps more than once: at every entry of a level, or once for each format."""
    levels = recipe.get("levels") if isinstance(recipe, dict) else None
    return isinstance(recipe, dict) and bool(recipe.get("everyFormat") or LV.steppable(levels if isinstance(levels, dict) else {}))


def _own_source(st: Any) -> Any:
    """The Signal source that a step sets itself, or None."""
    s = st.get("settings") if isinstance(st, dict) else None
    return _plain(s.get("dac")).get("source") if isinstance(s, dict) else None


def run_sources(passes: List[dict], plan: Iterable[Tuple[int, int]], settings: dict) -> Dict[Tuple[int, int], Any]:
    """The Signal source that each step of a run runs with, {(round, step): source}, from the steps that run, in the order
    the run takes them (`plan`; `passes`: the sequence as each round has it): its own, or that of the last step before it in
    the run that sets one, a round before among them, or the project's (`settings`). A step that is not in the plan (turned
    off, or skipped by its switch) sets nothing. For the sequence editor, over every choice of steps (sources), whose steps have
    a preset's values as their own (with_preset_values); the run and the hookup sheet take the source that set_up leaves each step with
    (Controller._recipe_unfit), and a test holds the two together."""
    now, out = (settings.get("dac") or {}).get("source"), {}
    for r, i in plan:
        own = _own_source(passes[r]["steps"][i])
        now = now if own is None else own
        out[(r, i)] = now
    return out


def sources(steps: Any, i: int, settings: dict, rounds: bool = True) -> List[Any]:
    """Every Signal source that step `i` of a sequence may run with, over every choice of which other steps run: its own, or
    that of a step before it, or the project's (`settings`). A source that a step sets stays in force for the steps after it,
    and in a run of more than one round (`rounds`: goes_round) for those before it too, but only where that step runs: turned
    off or skipped by its switch, it sets nothing (Controller._recipe_step_setup). One whose result step `i` uses runs
    whenever `i` does (needed_by), so nothing from before it reaches `i`."""
    own, page = [_own_source(st) for st in steps], (settings.get("dac") or {}).get("source")
    if own[i] is not None:
        return [own[i]]
    if rounds:
        return list(dict.fromkeys([page] + [x for x in own if x is not None]))
    # the fewest steps that run with each step before it that sets a source, the nearest first, then with none of them: a run
    # of more steps takes its source from one of those
    least = [{k, i} for k in range(i - 1, -1, -1) if own[k] is not None] + [{i}]
    runs = [sorted(on | set(needed_by(steps, on))) for on in least]
    return list(dict.fromkeys(run_sources([{"steps": steps}], [(0, k) for k in on], settings)[(0, i)] for on in runs))


def may_play(steps: Any, i: int, settings: dict, rounds: bool = True) -> Tuple[bool, bool]:
    """Whether step `i` may play the analyzer's generator, and whether it may play through a DAC, over every choice of which
    other steps run (sources). The sequence editor shows the settings of each that it may (creator.js, C.mayPlay: the same rule)."""
    with_dac = {ST.dac_reads(steps[i].get("meas"), {"dac": {"source": x}}) for x in sources(steps, i, settings, rounds)}
    return False in with_dac, True in with_dac


def not_used(steps: Any, i: int, settings: Optional[dict], g: str, k: str, rounds: bool = True) -> bool:
    """Whether a setting that step `i` states does nothing there whatever the other steps do, so that the sequence editor
    does not show it, list it or reset it (it stays in the file as it came): the measurement's own Generator level, in dBV, of a
    step that never plays the analyzer's generator (may_play), for which the analyzer's outputs play nothing (engine.needs_tone);
    and DSD transport where the step always plays from test files, whose player makes that choice."""
    m = steps[i].get("meas")
    if (g, k) == ("dac", "transport"):
        return sources(steps, i, settings or {}, rounds) == ["Test files"]
    return settings is not None and k == "level" and g == m and m != "dac" and not may_play(steps, i, settings, rounds)[0]


def _preset_group(meas: str, kept: Any) -> dict:
    """A preset's settings as this version can take them: without what it doesn't have or took out, and without what only
    the project states."""
    own = kept.get("settings") if isinstance(kept, dict) and isinstance(kept.get("settings"), dict) else {}
    grp = {k: v for k, v in own.items() if k in ST.SCHEMA[meas] and not ST.retired_choice(meas, k, v)
           and k not in NOT_IN_STEPS.get(meas, ())}
    return ST.older_multitone(meas, grp)               # (a multitone kept before Multitone spacing: Tones per octave)


def set_up(step: dict, settings: dict, vp: Callable[[dict, dict], dict], prior: Optional[dict] = None,
           presets: Optional[dict] = None, hold: Callable[[dict], dict] = lambda patch: patch) -> Tuple[dict, dict]:
    """The settings a step runs with, from the project as it stands (`settings`, the step's load connected already), and
    the patch the step itself made: the one way a step is set up, for the check before a run, the run, the hookup and
    limits worked out before it, and what the sequence editor shows. In this order, each as one change:
    the app's defaults, as if the measurement's page had just been put back to them (defaults_patch); the preset that a
    file of an earlier version names (`presets`: {meas: {name: {settings, limit}}}), whole, or setting by setting where
    it no longer fits whole, with its limit; the step's own settings (step_patch) and its limit.

    What the pages hold has no say (the owner, 22 December 2026): every other measurement's page is taken at the
    defaults while the step is set up, so neither an automatic rule (a window chosen for an outside source) nor a rule
    between settings (a sweep's stop and a DAC's rate) sees them. They stay as they are in the answer, but for one that
    no longer fits what the step sets of the project, which gives way (settings.settled), no level of it going up.

    `vp`: settings.validate_patch as the caller has it; `hold`: what the caller does with a level just over the ceiling.
    Raises settings.SettingsError or RecipeError (PresetGone for a preset that isn't there)."""
    m = step["meas"]
    s = copy.deepcopy(settings)
    if m == REST:                                      # (a timed rest sets nothing)
        return s, {}
    for g in ST.MEASUREMENTS:
        if g != "dac" and g in s:                      # (the DAC page's is the project's, and is put back below where it is read)
            s[g].update(defaults_patch(g)[g])
    base = defaults_patch(m, runs_with_dac(step, s))
    s = vp(s, base)
    for g, kv in base.items():                         # (as the program holds them, a whole number whole)
        s[g].update({k: v for k, v in kv.items() if s[g][k] == v})
    keep: Iterable[str] = ()
    if step.get("preset"):
        kept = ((presets or {}).get(m) or {}).get(step["preset"])
        if not isinstance(kept, dict):
            raise PresetGone(f"no preset “{step['preset']}” for {ST.TITLES[m]}.")
        grp = _preset_group(m, kept)
        keep = set(grp)
        try:
            s = vp(s, {m: grp})
        except ST.SettingsError:                       # something in it no longer fits: each on its own
            for k, v in grp.items():
                try:
                    s = vp(s, {m: {k: v}})
                except ST.Refused384:                  # 384 kHz where it is not offered: refused, saying which case
                    raise
                except ST.SettingsError:
                    pass
        if m in ST.SCHEMA["limits"] and kept.get("limit") is not None:
            try:
                s = vp(s, {"limits": {m: kept["limit"]}})
            except ST.SettingsError:
                pass
    patch = hold(step_patch(step, s, prior, keep))
    if takes_limit(step):
        patch = dict(patch, limits={m: step["limit"], "on": True})
    s = vp(s, patch)
    for (g, k) in ST.DEFAULT_WHEN:                     # (a default that hangs on what the step sets: the one that goes with it)
        if g == m and k not in patch.get(g, {}) and k not in set(keep):
            s[g][k] = ST.default_in(g, k, s[g])
    out = dict(settings, **{g: s[g] for g in (m, "path", "dac", "limits")})
    named = {g: {} for g in (m, "path", "dac") if g == m or out[g] != settings.get(g)}
    try:
        ST.check_consistency(out, None, named)
    except ST.SettingsError:
        out = ST.settled(copy.deepcopy(out), {(g, k) for g in (m, "path", "dac", "limits", "session", "analyzer") for k in out[g]}, rise=False)
    return copy.deepcopy(out), patch


def group_as_written(step: dict, settings: dict, vp: Callable[[dict, dict], dict], presets: Optional[dict] = None) -> dict:
    """The step's own group as set_up() leaves it, with what is worked out when it runs (a level token, a relative value)
    as the step has it. Where it can't be set up (the check before a run says why; or without what is worked out then, a
    sweep whose stop is), the defaults, the preset that it names and the step's own."""
    m = step["meas"]
    own = {g: kv for g, kv in (step.get("settings") or {}).items() if isinstance(kv, dict)}
    late = {k: v for k, v in (own.get(m) or {}).items() if isinstance(v, dict)}
    try:
        g = set_up(dict(step, settings={g: _plain(kv) for g, kv in own.items()}), settings, vp, None, presets)[0][m]
    except (ST.SettingsError, RecipeError):
        kept = ((presets or {}).get(m) or {}).get(step["preset"]) if step.get("preset") else None
        g = {**defaults_patch(m)[m], **_preset_group(m, kept), **_plain(own.get(m))}
    return dict(g, **late)


def _from_defaults(step: dict, presets: Optional[dict] = None) -> dict:
    """A step's own group as it is set up on a project at the app's defaults, its values worked out at run time left out:
    what a preset in it comes to."""
    st = dict(step, limit=None, settings={g: _plain(kv) for g, kv in (step.get("settings") or {}).items()})
    st.pop("load", None)
    # (a DAC page's preset may hold 384 kHz capture: its value is the step's to state, and the run's to refuse)
    return set_up(st, ST.defaults(), lambda s, p: ST.validate_patch(s, p, capture_384=True), presets=presets)[0][st["meas"]]


def preset_values(meas: str, kept: Any, own: Optional[dict] = None) -> Dict[str, Any]:
    """The settings of a preset (`kept`, as the store holds it) that a step of `meas` takes as its own, under those it
    states (`own`), so that it is set up as it was with the preset named: each run and analysis setting that isn't the
    app's default, that the step's defaults leave to the project (the Generator's file only where the step plays it), or
    that would come out otherwise if it weren't stated (a window the program would choose by itself). Never what only
    the project states, how the page shows a result, or the preset's limit."""
    grp = _preset_group(meas, kept)
    own, held = own or {}, {meas: {"p": {"settings": grp}}}
    base = _from_defaults({"meas": meas, "settings": {}, "preset": "p"}, held)
    fields = {k: f for k, f in ST.SCHEMA[meas].items() if f.kind in ("run", "analysis") and k not in NOT_IN_STEPS.get(meas, ())}
    out: Dict[str, Any] = {}
    for k, f in fields.items():
        if (meas, k) == ("gen", "file"):
            if own.get("signal", base["signal"]) == "File" and base[k]:
                out[k] = base[k]
        elif not _same(base[k], f.default) or (k in PROJECT_OWN.get(meas, ()) and _taken(meas, k, grp)):
            out[k] = base[k]
    try:
        want = _from_defaults({"meas": meas, "settings": {meas: own}, "preset": "p"}, held)
        got = _from_defaults({"meas": meas, "settings": {meas: dict(out, **own)}})
    except (ST.SettingsError, RecipeError):            # (what the step states doesn't fit the preset: the run is refused)
        return out
    for k in fields:
        if k not in own and k not in PROJECT_OWN.get(meas, ()) and not _same(got[k], want[k]):
            out[k] = want[k]                           # (it comes out otherwise by itself: stated)
    return out


def _taken(meas: str, k: str, grp: dict) -> bool:
    """Whether a preset holds a value of setting `k` that fits it."""
    try:
        return k in grp and ST.check_value(meas, k, grp[k]) is not None
    except ST.SettingsError:
        return False


def with_preset_values(clean: dict, presets: Any, missing: Optional[List[int]] = None) -> dict:
    """A checked recipe with every preset that a step names (an earlier version's file, or a program's) put into the step:
    its values (preset_values) under the step's own, the name taken off, and the result checked again. `presets`: the
    store's, {meas: {name: {settings}}}. Raises RecipeError for a preset that isn't there; with `missing`, a list, that
    step keeps the name and is added to it instead (the sequence editor asks what to do with it)."""
    if not any(isinstance(st, dict) and st.get("preset") for st in clean.get("steps") or []):
        return clean
    steps = []
    for i, st in enumerate(clean["steps"]):
        if st.get("preset"):
            m = st["meas"]
            kept = ((presets or {}).get(m) or {}).get(st["preset"])
            if not isinstance(kept, dict):
                if missing is None:
                    raise RecipeError(f"step {i + 1}: there is no preset “{st['preset']}” for {ST.TITLES[m]}, so its settings can't be "
                                      "saved in the step", i, "preset")
                missing.append(i)
                steps.append(st)
                continue
            own = st.get("settings") or {}
            merged = dict(preset_values(m, kept, own.get(m)), **(own.get(m) or {}))
            st = {k: v for k, v in st.items() if k != "preset"}
            st["settings"] = dict(own, **({m: merged} if merged else {}))
        steps.append(st)
    return dict(clean, steps=check(dict(clean, steps=steps), idle=missing is not None)["steps"])


# -- for the window and the API ------------------------------------------------------------------------------------------------
# the settings a built-in sequence asks for beside its words before it starts (0.44.0: the two DAC sequences open with
# the warm-up, and ask for Warm-up time beside its Done tick; optional, never filled in by the program)
BEFORE_ASKS = {"dac-aes17": ("dac.warmupMin",), "dac-dsd": ("dac.warmupMin",)}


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
    if bound.get("before"):
        out["before"] = copy.deepcopy(bound["before"])
        if recipe.get("kind") == "builtin" and recipe.get("id") in BEFORE_ASKS:
            out["beforeAsks"] = list(BEFORE_ASKS[recipe["id"]])
    if recipe.get("every"):
        out["every"] = recipe["every"]
    if recipe.get("everyFormat"):
        out["everyFormat"] = recipe["everyFormat"]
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
        for k in ("about", "needs", "before"):
            if _has_placeholder(recipe.get(k), names):
                out[k + "Tpl"] = recipe[k]
    steps = []
    for st, bst in zip(recipe.get("steps") or [], bound.get("steps") or []):
        o = dict(copy.deepcopy(bst), title=REST_TITLE if is_rest(bst) else ST.TITLES.get(bst.get("meas"), bst.get("meas")))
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
    for i, uses in depends_on(steps).items():         # (0.52.0) the steps whose results it uses, for the window's ticks
        steps[i]["uses"] = [d["step"] for d in uses]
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
    return f"“{name}” is a built-in sequence’s name, and built-in sequences are read-only: choose another name."


# -- words -----------------------------------------------------------------------------------------------------------------------
def _num(x: Any) -> str:
    return f"{float(x):g}" if isinstance(x, (int, float)) and not isinstance(x, bool) else str(x)


def _token_at(t: dict, place: str) -> dict:
    return LV.as_unit(t, LV.target_unit(place or "", t["level"]))


def _value_words(x: Any, unit: str, levels: Optional[dict]) -> str:
    return "the " + LV.describe(_token_at(x, unit), levels) if LV.is_token(x) else f"{_num(x)} {unit}".strip()


def token_words(v: Any, levels: Optional[dict] = None, unit: Optional[str] = None) -> str:
    """A level token or a relative value in words, as it is worked out on a setting in `unit` (a token in the unit it
    plays in): "measurement level, in volts", "twice the load named on the Project page", "3 dB under the rated output
    (1 V when none is given)". A value it can't read: "a value worked out when the step runs"."""
    try:
        return _token_words(v, levels, unit)
    except (TypeError, ValueError, KeyError, AttributeError, ArithmeticError):
        return "a value worked out when the step runs"


def _token_words(v: Any, levels: Optional[dict], unit: Optional[str]) -> str:
    if LV.is_token(v):
        return LV.describe(_token_at(v, unit or ""), levels)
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
    if "fromL1" in v:
        return l1_words(float(v["fromL1"]))
    if "inputMax" in v:
        db = float(v.get("dB") or 0.0)
        out = "the most the analyzer’s inputs allow into the load" + (f", {abs(db):g} dB under it" if db else "")
        if v.get("rated") is not None:
            r = float(v["rated"])
            out += " (or the rated output" + (f" {abs(r):g} dB {'up' if r > 0 else 'down'}" if r else "") + ", where that is lower)"
        return out
    if "fromGain" in v:
        fg = v["fromGain"] or {}
        mv = fg.get("mv")
        what = ("the " + LV.describe(mv, levels).split(",")[0]) if LV.is_token(mv) else f"{_num(mv)} mV"
        out = f"the output for {what} in, from the gain measured before"
        if "else" in fg:
            out += f" ({_value_words(fg['else'], unit or 'dBV', levels)} when none was)"
        return out
    for key in ("ratedDbv", "rated"):
        if key in v:
            db = float(v[key])
            own = "dBV" if key == "ratedDbv" else ("W" if v.get("unit") == "W" else "V")
            place = unit if unit in LV.UNITS else own
            out = "the rated output" if db == 0 else f"{abs(db):g} dB {'under' if db < 0 else 'over'} the rated output"
            if key == "ratedDbv" or place != own:
                out += f", in {place}"
            if "else" in v:
                out += f" ({_value_words(v['else'], place, levels)} when none is given)"
            return out
    return "a value worked out when the step runs"


def _shown_choice(g: str, k: str, v: Any) -> Any:
    """A choice of a setting by the name the window shows it by (the list of names'), its stored value kept elsewhere."""
    n = TM.choice_label(g, k, v)
    return n if n != str(v) else v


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
    if isinstance(a, bool) != isinstance(b, bool):
        return False                                   # (false is no limit, 0 a limit: a boolean is never a number here)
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
def summary_row(main: str, *aside: str) -> dict:
    """A row of the sequence editor's lists: what it is now (`main`: "Averages: 4") and, muted beside it, what it stands
    against (`aside`: "Default: 1"); `text`, both in one line. The step is the heading's to say (0.57.0, the owner)."""
    beside = " · ".join(x for x in aside if x)
    return {"main": main, "aside": beside, "text": main + (f" ({beside})" if beside else "")}


def _shown(g: str, k: str, v: Any, unit: str) -> str:
    """A setting's value as a row shows it, by the name the window shows a choice by, with the window's minus sign; what a step
    may take from the project as its pulldown writes it."""
    if g == "dac" and k in ("rate", "capture") and _is_num(v):
        return f"{float(v) / 1000:g} kHz"
    if g == "dac" and k == "dsdRate" and _is_num(v):
        return f"DSD{int(v // (44100 if v % 44100 == 0 else 48000))}{'' if v % 44100 == 0 else ' (48 kHz family)'} · {float(v) / 1e6:g} MHz"
    if (g, k) in (("dac", "inputBits"), ("gen", "file")):
        return _fmt(v, unit) if v and k == "inputBits" else (Path(str(v)).name if v else "not entered")
    return _fmt(_shown_choice(g, k, v), unit).replace("-", "−") if isinstance(v, (int, float)) else _fmt(_shown_choice(g, k, v), unit)


def shown_value(g: str, k: str, v: Any) -> str:
    """A setting's value in a sentence, as a row of the summary shows it: a choice by the window's name for it, its unit
    after a number."""
    return _shown(g, k, v, ST.SCHEMA[g][k].unit)


def changes(draft: dict, original: Optional[dict] = None, presets: Optional[dict] = None, project: Optional[dict] = None,
            named: bool = True) -> dict:
    """What a recipe changes, for the creator's summary: away from the app's defaults (each step's settings that differ
    from them, a limit of its own, a step graded pass or fail only; and each setting that it states in place of the project's,
    whatever its value, against the project's value, or the one that an earlier step sets) and, given the recipe it started from, changed from that (its name, about, needs, what it runs with and its levels; steps added,
    removed or changed, field by field, steps paired by measurement and name). `presets`: the store's: a preset that a
    step still names counts as the settings it holds (none where it isn't there any more). `project`: the settings of the
    project as it stands (`named`: one is open, so its values are worth saying); a setting that a step does not use (not_used) is
    then left out. Each entry's words are summary_row's."""
    draft, original = _settled(draft, presets), _settled(original, presets)
    draft = draft if isinstance(draft, dict) else {}
    levels = draft.get("levels") if isinstance(draft.get("levels"), dict) else {}
    D = ST.defaults()
    away: List[dict] = []
    by: Dict[Tuple[str, str], Tuple[int, Any]] = {}    # what the steps before set of the project's: {setting: (step, value)}
    all_steps = draft.get("steps") if isinstance(draft.get("steps"), list) else []

    def beside(g: str, k: str, unit: str) -> Tuple[Any, str]:
        """The value that a step has without its own, for a setting that it may take from the project, and the words."""
        if (g, k) in by:
            return by[(g, k)][1], f"Step {by[(g, k)][0] + 1}: {_shown(g, k, by[(g, k)][1], unit)}"
        if project is None or not named:
            return None, "Default: project setting"
        v = (project.get(g) or {}).get(k)
        return v, f"Project: {_shown(g, k, v, unit)}"
    for i, st in enumerate(all_steps):
        if not isinstance(st, dict) or st.get("meas") not in ST.SCHEMA:
            continue
        meas = st["meas"]
        head = {"step": i, "stepName": st.get("name") or ST.TITLES.get(meas, meas), "meas": meas}
        settings = st.get("settings") if isinstance(st.get("settings"), dict) else {}
        for g, kv in settings.items():
            if g not in ST.SCHEMA or not isinstance(kv, dict):
                continue
            leaves = dict(D[g], **{k: v for k, v in kv.items() if k in D[g] and not isinstance(v, dict)})
            for k, v in kv.items():
                f = ST.SCHEMA[g].get(k)
                if f is None or not_used(all_steps, i, project, g, k, goes_round(draft)):
                    continue
                shared = g == "path" or k in PROJECT_OWN.get(g, ())
                default, words = beside(g, k, f.unit) if shared else (ST.default_in(g, k, leaves), "")
                entry = dict(head, group=g, key=k, label=f.label, unit=f.unit, default=copy.deepcopy(default), value=copy.deepcopy(v),
                             inEffect=_relevant(g, k, leaves))
                aside = (words or f"Default: {_shown(g, k, default, f.unit)}", "" if entry["inEffect"] else "No effect as set")
                if isinstance(v, dict):
                    entry.update(kind="relative", **summary_row(f"{f.label}: {token_words(v, levels, f.unit)}", *aside))
                elif shared or not _same(v, default):
                    entry.update(kind="value", **summary_row(f"{f.label}: {_shown(g, k, v, f.unit)}", *aside))
                else:
                    continue
                away.append(entry)
        limit = st.get("limit")
        if meas in ST.SCHEMA["limits"]:
            lu = limit_unit(meas, settings)
            # (without its own, a step is graded by the project's limit: no figure is named, as a step before may put another
            # in force, and Reset all puts none back)
            entry = dict(head, group="limits", key="limit", label="Limit", unit=lu, default=None, value=limit, inEffect=True)
            if limit is False:
                away.append(dict(entry, kind="ungraded", **summary_row("Limit check: Off", "Default: project limit")))
            elif limit is not None and not isinstance(limit, bool):
                away.append(dict(entry, kind="value", **summary_row(f"Limit: {_shown('limits', meas, limit, lu)}", "Default: project limit")))
        if st.get("marginal") is False:
            away.append(dict(head, group=None, key="marginal", label="Marginal grade", unit="", default=True, value=False, inEffect=True,
                             kind="passfail", **summary_row("Marginal grade: Off", "Default: On")))
        for g, kv in settings.items():
            for k, v in kv.items() if isinstance(kv, dict) else ():
                if not isinstance(v, dict) and (g == "path" or k in PROJECT_OWN.get(g, ())):
                    by[(g, k)] = (i, v)
    out = {"fromDefaults": away, "fromOriginal": None, "counts": {"fromDefaults": len(away), "fromOriginal": 0}}
    if isinstance(original, dict):
        rec = _recipe_changes(draft, original)
        steps = _step_changes(draft.get("steps") or [], original.get("steps") or [])
        out["fromOriginal"] = {"recipe": rec, "steps": steps}
        out["counts"]["fromOriginal"] = len(rec) + sum(len(s["fields"]) if s["change"] == "changed" else 1 for s in steps)
    return out


def _settled(recipe: Any, presets: Any) -> Any:
    """A draft for the change summary: each preset that a step names as the settings it holds, `base` and the name left
    out. A draft of any shape: what isn't a step is left as it is."""
    if not isinstance(recipe, dict) or not isinstance(recipe.get("steps"), list):
        return recipe
    steps = []
    for st in recipe["steps"]:
        if isinstance(st, dict) and any(k in st for k in READ_ONLY_KEYS):
            m, name = st.get("meas"), st.get("preset")
            kept = ((presets or {}).get(m) or {}).get(name) if isinstance(m, str) and isinstance(name, str) and m in ST.MEASUREMENTS else None
            own = st.get("settings") if isinstance(st.get("settings"), dict) else {}
            st = {k: v for k, v in st.items() if k not in READ_ONLY_KEYS}
            if isinstance(kept, dict):
                mine = own[m] if isinstance(own.get(m), dict) else {}
                try:
                    st["settings"] = dict(own, **{m: dict(preset_values(m, kept, mine), **mine)})
                except (ValueError, TypeError, KeyError, ArithmeticError):      # (a draft that doesn't fit: the check says why)
                    pass
        steps.append(st)
    return dict(recipe, steps=steps)


def limit_unit(meas: str, settings: Any) -> str:
    """A step's limit's unit: the measurement's (settings.SCHEMA limits), but dB for a noise step graded on its S/N
    against the reference (its own settings' noise.grade), as step_patch() grades it and the sequence editor's field says."""
    noise = settings.get("noise") if isinstance(settings, dict) else None
    grade = noise.get("grade") if isinstance(noise, dict) else None
    if meas == "noise" and grade not in (None, "Level"):
        return "dB"
    return ST.SCHEMA["limits"][meas].unit


def _choice_words(level: dict, cid: Any) -> str:
    """A choice of a level by its label, quoted ("“1 W”"); an id the level doesn't offer as it is."""
    c = next((c for c in level.get("choices") or [] if isinstance(c, dict) and c.get("id") == cid), None)
    return f"“{c.get('label') or cid}”" if c is not None else _fmt(cid)


def _recipe_changes(draft: dict, original: dict) -> List[dict]:
    out = []
    for k, label in (("name", "Name"), ("about", "About"), ("needs", "Needs"), ("before", "Before it starts")):
        was, now = str(original.get(k) or ""), str(draft.get(k) or "")
        if was != now:
            out.append({"field": k, "was": was, "now": now,
                        **(summary_row(f"{label}: “{now}”", f"Was: “{was}”") if k == "name" else summary_row(f"{label}: changed"))})
    dw = ((original.get("session") or {}) if isinstance(original.get("session"), dict) else {}).get("dut")
    dn = ((draft.get("session") or {}) if isinstance(draft.get("session"), dict) else {}).get("dut")
    if dw != dn:
        out.append({"field": "session.dut", "was": dw, "now": dn,
                    **summary_row(f"Runs with: {DUT_WORDS.get(dn, dn)}", f"Was: {DUT_WORDS.get(dw, dw)}")})
    lw0 = original.get("levels") if isinstance(original.get("levels"), dict) else {}
    ln0 = draft.get("levels") if isinstance(draft.get("levels"), dict) else {}
    for name in ln0:
        a, b = (lw0.get(name) or {}).get("side") if isinstance(lw0.get(name), dict) else None, (ln0.get(name) or {}).get("side")
        if a and b and a != b:
            out.append({"field": f"levels.{name}.side", "was": a, "now": b,
                        **summary_row(f"Level location, “{(ln0[name] or {}).get('label') or name}”: Device {b}", f"Was: Device {a}")})
    fw, fn = original.get("everyFormat") or None, draft.get("everyFormat") or None
    if fw != fn:
        def fwords(x):
            return "off" if not x else "on, every format" if x is True else f"on, the {x} formats"
        out.append({"field": "everyFormat", "was": fw, "now": fn,
                    **summary_row(f"Run once for each format in the DAC page’s list: {fwords(fn)}", f"Was: {fwords(fw)}")})
    ew, en = original.get("every") or None, draft.get("every") or None
    if ew != en:
        def lab(lv, n):                              # a level by its label, as the person reads it
            return f"“{lv[n].get('label') or n}”" if isinstance(lv.get(n), dict) else _fmt(n)
        out.append({"field": "every", "was": ew, "now": en,
                    **summary_row("Run at every level in turn: " + (lab(ln0, en) if en else "off"), "Was: " + (lab(lw0, ew) if ew else "off"))})
    lw = original.get("levels") if isinstance(original.get("levels"), dict) else {}
    ln = draft.get("levels") if isinstance(draft.get("levels"), dict) else {}
    for name in list(lw) + [n for n in ln if n not in lw]:
        a, b = lw.get(name), ln.get(name)
        if not isinstance(a, dict) or not isinstance(b, dict):
            if a != b:
                label = (b or a or {}).get("label") or name if isinstance(b or a, dict) else name
                out.append({"field": "levels", "level": name, "was": a, "now": b,
                            **summary_row(f"Level “{label}”: " + ("added" if a is None else "removed"))})
            continue
        label = b.get("label") or name
        for k, words in (("label", "name"), ("default", "default entry"), ("custom", "“Your own” entry")):
            if a.get(k) != b.get(k):
                was, now = (_choice_words(a, a.get(k)), _choice_words(b, b.get(k))) if k == "default" else (_fmt(a.get(k)), _fmt(b.get(k)))
                out.append({"field": "levels", "level": name, "key": k, "was": a.get(k), "now": b.get(k),
                            **summary_row(f"Level “{label}”, {words}: {now}", f"Was: {was}")})
        ca = {c.get("id"): c for c in a.get("choices") or [] if isinstance(c, dict)}
        cb = {c.get("id"): c for c in b.get("choices") or [] if isinstance(c, dict)}
        for cid in list(ca) + [c for c in cb if c not in ca]:
            if ca.get(cid) != cb.get(cid):
                what = "added" if cid not in ca else "removed" if cid not in cb else "changed"
                out.append({"field": "levels", "level": name, "choice": cid, "was": ca.get(cid), "now": cb.get(cid),
                            **summary_row(f"Level “{label}”, entry “{(cb.get(cid) or ca.get(cid) or {}).get('label') or cid}”: {what}")})
    return out


STEP_FIELDS = (("meas", "Measurement"), ("name", "Name"),
               ("load", "Load to connect"), ("ask", "Instruction"), ("askAfterPrevious", "Instruction shown"),
               ("note", "Manual reading"), ("limit", "Limit"), ("marginal", "Marginal grade"), ("onFail", "On failure"), ("series", "Position in a run at all levels"),
               ("switch", "Switched on by"), ("noteRequired", "The reading must be typed"),
               ("bench", "Instruction drawing"), ("seconds", "Length of the rest, s"),
               ("usesPrevious", "Result of the step before"))
STEP_FIELD_DEFAULTS = {"ask": "", "note": "", "onFail": "continue", "series": "", "askAfterPrevious": False,
                       "switch": "", "noteRequired": False, "bench": "", "usesPrevious": False}
# the creator's own words for a step's bench, as the change summary says them
BENCH_WORDS = {"": "None", "swap": "Input leads swapped", "swapBack": "Input leads put back"}
# the creator's own words for a step's series and askAfterPrevious, as the change summary says them
SERIES_WORDS = {"": "Automatic", "first": "In the first round", "last": "After the last round"}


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
                    out.append({"change": "changed", "step": b, "was": a, "name": _name_of(draft_steps[b]), "meas": draft_steps[b].get("meas"), "fields": fields})
            continue
        for a in range(i1, i2):
            out.append({"change": "removed", "was": a, "name": _name_of(orig_steps[a]), "meas": orig_steps[a].get("meas") if isinstance(orig_steps[a], dict) else None})
        for b in range(j1, j2):
            st = draft_steps[b]
            out.append({"change": "added", "step": b, "name": _name_of(st), "meas": st.get("meas") if isinstance(st, dict) else None})
    return out


def _name_of(st: Any) -> str:
    if not isinstance(st, dict):
        return ""
    return st.get("name") or ST.TITLES.get(st.get("meas"), str(st.get("meas")))


def _starts_at_default(g: str, k: str, st: Any) -> bool:
    """Whether a step that doesn't state setting g.k runs with the app's default for it: its measurement's own group, and
    the DAC page's, but for what the project states."""
    return g in (st.get("meas"), "dac") and k not in PROJECT_OWN.get(g, ())


def _pair_changes(o: Any, d: Any) -> List[dict]:
    o = o if isinstance(o, dict) else {}
    d = d if isinstance(d, dict) else {}
    out = []
    for k, label in STEP_FIELDS:
        was, now = o.get(k, STEP_FIELD_DEFAULTS.get(k)), d.get(k, STEP_FIELD_DEFAULTS.get(k))
        if k in STEP_FIELD_DEFAULTS:
            was, now = was or STEP_FIELD_DEFAULTS[k], now or STEP_FIELD_DEFAULTS[k]
        elif k == "marginal":                          # left out (or true): on; only false turns it off
            was, now = was is not False, now is not False
        if not _same(was, now):
            def lim(x, st):                            # in its unit, the step's own (dB for a noise step graded on its S/N)
                if x is False:
                    return "not checked"
                if x is None:
                    return "the project’s"
                m = st.get("meas")
                return _shown("limits", m, x, limit_unit(m, st.get("settings") or {})) if m in ST.SCHEMA["limits"] else _fmt(x)
            if k == "limit":
                out.append({"field": k, "was": copy.deepcopy(was), "now": copy.deepcopy(now), **summary_row(f"{label}: {lim(now, d)}", f"Was: {lim(was, o)}")})
                continue
            words = {
                     "marginal": lambda x: "On" if x else "Off",
                     "series": lambda x: SERIES_WORDS.get(x, str(x)),
                     "switch": lambda x: f"the level “{x}”" if x else "none (it always runs)",
                     "askAfterPrevious": lambda x: "Only right after the step before" if x is True else "Whenever the step runs",
                     "usesPrevious": lambda x: "Used" if x is True else "Not used",
                     "bench": lambda x: BENCH_WORDS.get(x, str(x)),
                     "onFail": lambda x: {"continue": "Carry on", "stop": "Stop the sequence"}.get(x, str(x)),
                     "load": lambda x: "as it is" if x is None else _fmt(x, "Ω")}.get(k, lambda x: f"“{x}”" if isinstance(x, str) else _fmt(x))
            out.append({"field": k, "was": copy.deepcopy(was), "now": copy.deepcopy(now), **summary_row(f"{label}: {words(now)}", f"Was: {words(was)}")})
    so = o.get("settings") if isinstance(o.get("settings"), dict) else {}
    sd = d.get("settings") if isinstance(d.get("settings"), dict) else {}

    for g in list(so) + [g for g in sd if g not in so]:
        go = so.get(g) if isinstance(so.get(g), dict) else {}
        gd = sd.get(g) if isinstance(sd.get(g), dict) else {}
        for k in list(go) + [k for k in gd if k not in go]:
            f = ST.SCHEMA.get(g, {}).get(k)
            if k in go and k in gd and _same(go[k], gd[k]):
                continue
            if f is not None and _starts_at_default(g, k, o) and _starts_at_default(g, k, d) \
                    and _same(go.get(k, ST.default_in(g, k, _plain(go))), gd.get(k, ST.default_in(g, k, _plain(gd)))):
                continue                               # stated on one side, the app's default on the other: the same value
            label, unit = (f.label, f.unit) if f else (f"{g}.{k}", "")

            def words(st, grp):
                if k not in grp:
                    if f and _starts_at_default(g, k, st):
                        return _shown(g, k, ST.default_in(g, k, _plain(grp)), unit)
                    return "the project’s"
                v = grp[k]
                if not isinstance(v, dict):
                    return _shown(g, k, v, unit) if f else _fmt(v, unit)
                return token_words(v, None, unit)      # "measurement level, …"
            out.append({"field": "settings", "group": g, "key": k, "label": label, "was": copy.deepcopy(go.get(k)), "now": copy.deepcopy(gd.get(k)),
                        **summary_row(f"{label}: {words(d, gd)}", f"Was: {words(o, go)}")})
    return out


def first_problem(recipe: dict) -> Optional[RecipeError]:
    """The first of problems() as a RecipeError ("step 2: thd.fft: choose one of …"), or None: what saving refuses."""
    probs = problems(recipe)
    if not probs:
        return None
    p = probs[0]
    return RecipeError(f"step {p['step'] + 1}: {p['group']}.{p['key']}: {p['message']}", p["step"], "settings")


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
