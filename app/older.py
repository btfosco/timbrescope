"""What saving a sequence of an earlier version changes (0.57.0).

Until 0.57.0 a step could name a preset. A run applied it whole: its settings, its limit, and what it held of the bench
(the Signal generator's file, the DAC page's device and list of formats, the mains frequency, the path calibration, the
correction curve), which then stayed on the pages for the steps after it. A step saved now holds the preset's own
settings and nothing else of it (recipes.with_preset_values). Both sequences are set up here step by step, one beside
the other, and every difference is said in words, for the sequence editor to show before anything is saved. A step whose
preset is gone keeps its name: what to do with it is the person's to say.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import levels as LV
from . import recipes as RC
from . import settings as ST
from . import terms as TM


def _names_old(st: Any) -> bool:
    """Whether a checked step holds what no step holds since 0.57.0."""
    return bool(st.get("preset")) or any(k in RC.NOT_IN_STEPS.get(g, ()) for g, kv in (st.get("settings") or {}).items() for k in kv)


def _without_the_bench(st: dict) -> dict:
    """A step without the settings that only the project states."""
    kept = {g: {k: v for k, v in kv.items() if k not in RC.NOT_IN_STEPS.get(g, ())} for g, kv in (st.get("settings") or {}).items()}
    return dict(st, settings={g: kv for g, kv in kept.items() if kv or not st["settings"][g]})


def said(g: str, k: str, v: Any, unit: str, names: Callable[[str], str]) -> str:
    """A setting's value in words, as the window writes it."""
    if (g, k) == ("gen", "file"):
        return Path(str(v)).name if v else ""
    if (g, k) == ("dac", "device"):
        return names(str(v)) if v else ""
    if v in ("", None):
        return ""
    if isinstance(v, bool):
        return "On" if v else "Off"
    if isinstance(v, (int, float)):
        return (f"{float(v):g}" + (f" {unit}" if unit else "")).replace("-", "−")
    return str(TM.choice_label(g, k, v))


def _apply_bench(st: dict, preset: Any, s: dict) -> Tuple[dict, List[Tuple[str, str]]]:
    """`s` with what an earlier version's run also put on the pages for a step: the settings only the project states now,
    from its preset, then from the step itself. (the settings, which were put)"""
    m, out, put = st["meas"], copy.deepcopy(s), []
    held = (preset or {}).get("settings") if isinstance(preset, dict) else None
    for kv in (held if isinstance(held, dict) else {}, (st.get("settings") or {}).get(m) or {}):
        for k in RC.NOT_IN_STEPS.get(m, ()):
            if k in kv:
                try:
                    out[m][k] = ST.check_value(m, k, kv[k])
                    put.append((m, k))
                except ST.SettingsError:
                    pass
    return out, put


def convert(clean: dict, settings: dict, vp: Callable[[dict, dict], dict], presets: Dict[str, dict],
            names: Callable[[str], str] = str, project: bool = True, noise_level: bool = True) -> Optional[dict]:
    """A checked sequence (recipes.check with `idle`) as saving it would make it, and what that changes: {steps, changes:
    [{step, name, meas, preset, items: [{group, key, label, was, now, main, aside, text}]}], missing: [{step, name, meas,
    preset}]}, or None for a sequence that names no preset and states nothing only the project states. The words are
    recipes.summary_row's: "THD+N limit: the project’s, −70 dB", with "Was: −90 dB" beside it. A step whose preset is missing keeps the
    name. `settings`: the project as it stands (`project`: one is open, so its values are worth naming); `vp`:
    settings.validate_patch as the caller has it; `names`: a playback device's name from its id; `noise_level`: whether
    the project's noise limit was set for the noise level, not for the SNR."""
    old = clean.get("steps") or []
    if not any(_names_old(st) for st in old):
        return None
    gone: List[int] = []
    new = [_without_the_bench(st) for st in RC.with_preset_values(clean, presets, gone)["steps"]]
    missing = [{"step": i, "name": old[i]["name"], "meas": old[i]["meas"], "preset": old[i]["preset"]} for i in gone]
    a_s, b_s, changes = copy.deepcopy(settings), copy.deepcopy(settings), []
    for i, (a, b) in enumerate(zip(old, new)):
        if RC.is_rest(a) or i in gone:
            continue
        m = a["meas"]
        plain = lambda st: dict(st, settings={g: {k: v for k, v in kv.items() if not isinstance(v, dict)} for g, kv in (st.get("settings") or {}).items()})
        if a.get("load") is not None:
            a_s, b_s = LV.with_load(a_s, float(a["load"])), LV.with_load(b_s, float(a["load"]))
        try:
            x, _ = RC.set_up(plain(a), a_s, vp, None, presets)
            y, _ = RC.set_up(plain(b), b_s, vp, None, presets)
        except (ST.SettingsError, RC.RecipeError):
            continue                                   # (one that can't be set up doesn't run, before or after)
        kept = ((presets.get(m) or {}).get(a.get("preset")) or {}) if a.get("preset") else {}
        x, put = _apply_bench(a, kept, x)
        items = []

        def item(g: str, k: str) -> None:
            label, unit = ST.label_now(g, k, x)
            was, now = said(g, k, x[g][k], unit, names), said(g, k, y[g][k], unit, names)
            if g == "limits" and m == "noise" and (y["noise"]["grade"] == "Level") != noise_level:
                now = "none, because the project’s limit is for the " + ("noise level" if noise_level else "SNR")
            elif g == "limits" or k in RC.PROJECT_OWN.get(g, ()):      # (with no project open, its value is not one to name)
                now = "the project’s" + (f", {now or 'none'}" if project else "")
            items.append({"group": g, "key": k, "was": copy.deepcopy(x[g][k]), "now": copy.deepcopy(y[g][k]), "label": label,
                          **RC.summary_row(f"{label}: {now or 'none'}", f"Was: {was or 'none'}")})
        for g in dict.fromkeys((m, "dac") if RC.runs_with_dac(a, x) else (m,)):
            for k, f in ST.SCHEMA[g].items():
                if f.kind not in ("run", "analysis") or (k in RC.NOT_IN_STEPS.get(g, ()) and (g, k) not in put) or x[g][k] == y[g][k]:
                    continue
                if (g, k) == ("gen", "file") and x["gen"]["signal"] != "File" or f.relevant is not None and not f.relevant(x[g]) and not f.relevant(y[g]):
                    continue                           # (it does nothing in either)
                item(g, k)
        if m in ST.SCHEMA["limits"] and a["limit"] is None and x["limits"][m] != y["limits"][m]:
            item("limits", m)
        if items:
            changes.append({"step": i, "name": a["name"], "meas": m, "preset": a.get("preset") or None, "items": items})
        a_s, b_s = x, y
    return {"steps": RC.stored(dict(clean, steps=new))["steps"], "changes": changes, "missing": missing}
