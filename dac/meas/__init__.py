"""The measurement procedures, by name.

Every procedure is `def name(inp: MeasInput) -> Result`, registered as "module.function" with the module's key from
MODULES. get() finds one; a module or function not present yet raises NotBuilt naming it, so the app can name every
procedure before all are written and show a dash saying so. run() calls one and turns a refusal into a Result whose
reading is a dash carrying the refusal's words.

The registry and its dash on refusal are the program's own [design 12.4], the dash keeping [design 0, rule 2]: a
reading that can't be made is a dash with its reason. The families are those of [design 10.1] to [design 10.4] and
the path checks of [design 6]."""
from __future__ import annotations

import importlib
from dataclasses import replace
from typing import Callable

from dac.errors import NotBuilt, Refused
from dac.model import MeasInput, Reading, Result

MODULES = {"aes17": "dac.meas.aes17", "aes17more": "dac.meas.aes17more", "spectra": "dac.meas.spectra",
           "lowlevel": "dac.meas.lowlevel", "checks": "dac.meas.checks", "dsd": "dac.meas.dsd",
           "turnback": "dac.clock.turnback", "path": "dac.pathcheck", "response": "dac.meas.response"}

NOT_BUILT = "not built yet"
AES17_MODULES = ("aes17", "aes17more")      # the procedures named under AES17-2020 [design 10.1] (run() marks
                                            # supplementary results, [AES17 4.4])


def _split(name: str):
    """(module key, function). A name not of the form "module.function" is a bad argument (ValueError); a module key
    not in MODULES is left to get(), which says it is not built."""
    mod, dot, fn = str(name).partition(".")
    if not dot or not mod or not fn or "." in fn:
        raise ValueError(f"a procedure is named 'module.function', not {name!r}")
    return mod, fn


def get(name: str) -> Callable[[MeasInput], Result]:
    """The procedure "module.function". NotBuilt when its module or function is not present, including a module key
    MODULES does not list (a recipe naming a family not here yet shows a dash rather than stopping the run)."""
    mod, fn = _split(name)
    if mod not in MODULES:
        raise NotBuilt(f"{name}: {NOT_BUILT} (no procedure module {mod!r}; the modules are "
                       f"{', '.join(sorted(MODULES))})", procedure=name)
    path = MODULES[mod]
    try:
        module = importlib.import_module(path)
    except ModuleNotFoundError as e:
        # Only the procedure's own module (or a package above it) being absent means "not built"; a module that is
        # there but fails to import something else is a fault and is raised as it is.
        if e.name and (path == e.name or path.startswith(e.name + ".")):
            raise NotBuilt(f"{name}: {NOT_BUILT} (no module {path})", procedure=name) from None
        raise
    f = getattr(module, fn, None)
    if f is None or not callable(f):
        raise NotBuilt(f"{name}: {NOT_BUILT} (no procedure {fn} in {path})", procedure=name)
    return f


def grid_why(part) -> str:
    """Why a part has no grid or no split, in the runner's words, or "" when none was recorded. dac.run.analyse_part
    writes them to the capture's meta["analysis"]["why"], a list of sentences, the pilots' failure first."""
    cap = getattr(part, "capture", None)
    info = (getattr(cap, "meta", None) or {}).get("analysis") if cap is not None else None
    why = info.get("why") if isinstance(info, dict) else None
    if isinstance(why, str):
        why = [why]
    # the sentences' last full stop is left off: callers put the reason after their own words and end it themselves
    return " ".join(w for w in (str(x).strip() for x in (why or ())) if w).rstrip(".")


def _not_placed(res: Result, inp: MeasInput) -> None:
    """[AES17 5.2.11]: a reading not judged because the run did not save the gain before its input (the analyzer's own
    figures can't then be put at the device: dac.capture.Characterisation.at_device) says that, in place of "not
    known"."""
    from dac.capture import NOT_PLACED_WORDS, own_figures
    from dac.standing import NOT_KNOWN_WORDS
    try:
        cz = own_figures(inp.analyzer, inp.settings)
    except (KeyError, TypeError, ValueError):
        return
    if cz is None:
        return
    for i, r in enumerate(res.readings):
        st = r.standing
        if st is not None and st.word == "not judged" and NOT_KNOWN_WORDS in st.text and r.channel in ("L", "R") \
                and not cz.gain_known(r.channel):
            res.readings[i] = replace(r, standing=replace(st, text=st.text.replace(NOT_KNOWN_WORDS, NOT_PLACED_WORDS)))


def run(name: str, inp: MeasInput) -> Result:
    """get(name)(inp). A refusal (a missing part, a procedure not built, any Refused) becomes a Result whose reading is
    a dash with the refusal's words, and whose record keeps the refusal."""
    try:
        res = get(name)(inp)
    except Refused as e:
        _, fn = _split(name)
        return Result(procedure=name,
                      readings=[Reading(key=fn, label=name, value=None, unit="", reason=e.words)],
                      record={"refused": e.to_json()}, summary=e.words)
    if not isinstance(res, Result):
        raise TypeError(f"procedure {name} gave {type(res).__name__}, not a Result")
    if not res.procedure:
        res.procedure = name
    _not_placed(res, inp)
    # what each reading, series and check was made from, for a person to read: set here, where the result is made
    from .. import names as _names
    _names.stamp(res, inp)
    if _split(name)[0] in AES17_MODULES:
        # [AES17 4.4]: a measurement repeated at an emphasis setting other than the recommended one is marked
        # supplementary, on every reading (not a departure)
        mark = getattr(importlib.import_module(MODULES["aes17"]), "mark_supplementary", None)
        if mark is not None:
            res = mark(res, inp.settings)
    return res
