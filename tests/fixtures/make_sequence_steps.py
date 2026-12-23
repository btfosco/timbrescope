"""make_sequence_steps.py out.json: what every step of every built-in sequence is set up with on a project whose pages are
at the app's defaults, as the check before a run sets it up. sequence_steps_0550.json was made by it at 0.55.0, the last
version whose steps took what they did not set from the measurement's page; tests/test_sequence_step_defaults.py makes
the same again with the program as it is and compares. Quick check's rows alone are 0.57.0's: its first two steps play at
the sequence's level since then, 100 mV unless another entry is chosen, where they played 1 V."""
import copy
import json
import sys
import tempfile
from pathlib import Path

from app import canned
from app import levels as LV
from app import recipes as RC
from app import settings as ST
from app.controller import Controller
from app.store import Store

DEVICES = {"line": (47000.0, 2.0, "V"), "amp": (8.0, 50.0, "W"), "headphone": (330.0, 0.1, "W"), "phono": (47000.0, 2.0, "V"),
           "dac": (0.0, 0.0, "V"), "analyzer": (0.0, 0.0, "V"), None: (8.0, 50.0, "W")}


def demo(folder):
    c = Controller(Store(Path(folder) / "projects", config_dir=Path(folder) / "config"), demo=True, fake_realtime=False)
    c.new_project("Steps")
    c.connect()
    return c


def project(c, raw):
    """Settings at the app's defaults, with a device of the kind the sequence is for on the Project page."""
    load, rated, unit = DEVICES[raw.get("device")]
    s = c._vp(copy.deepcopy(ST.defaults()), {"session": {
        "dut": (raw.get("session") or {}).get("dut") or "device", "device": "x", "load": load, "rated": rated, "ratedUnit": unit,
        "ratedLoad": load, "kind": raw["id"] if raw.get("kind", "builtin") == "builtin" else ""}})
    if raw.get("device") == "dac":
        s = c._vp(s, {"dac": {"source": "Audio device", "device": "sim-slow-filter", "format": "DSD" if raw["id"] == "dac-dsd" else "PCM"}})
    return s


def plans(clean):
    """Each way the sequence runs: {name: (its passes, the level stepped through or None)}."""
    decl = clean.get("levels") or {}
    out = {"single": ([LV.apply(clean, None)], None)}
    for n in LV.steppable(decl):
        out[f"every {n}"] = ([LV.apply(clean, {n: ch["id"]}) for ch in decl[n]["choices"]], n)
    for n, lv in decl.items():
        if lv.get("switch"):
            out[f"{n} on"] = ([LV.apply(clean, {n: next(x["id"] for x in lv["choices"] if x.get("on"))})], None)
    return out


def set_up(c, clean, s, passes, every):
    """[(round, step, measurement, the settings the step runs with)], from the check before a run (Controller._recipe_unfit)."""
    passes, got = copy.deepcopy(passes), []
    rests = [k for k, st in enumerate(clean["steps"]) if RC.is_rest(st)]
    for p in passes:
        c._mark_off(p, rests, [], "you", clean["steps"])
    was, c.settings = c.settings, s
    real = c._plays_past_dac
    c._plays_past_dac = lambda m, x: (got.append((m, copy.deepcopy(x))), real(m, x))[1]      # (called once a step is set up)
    try:
        passes, plan, _, once_in, _, _, _, refer = c._plan_rounds(passes, every)
        bad = c._recipe_unfit(clean, passes, plan, s, refer, once_in)
    finally:
        del c._plays_past_dac
        c.settings = was
    assert bad is None, (clean.get("name"), str(bad[0]))
    # (a step recorded once is referred to in the other rounds: it is set up in its own alone)
    ran = [(r, i) for r, i in plan if not (i in refer and r != once_in.get(i))]
    assert len(ran) == len(got)
    return [(r, i, m, x) for (r, i), (m, x) in zip(ran, got)]


def away(m, x, start):
    """What a step is set up with: its measurement's run and analysis settings away from the app's defaults, and what it
    changed of the project (`start`) beside them."""
    own = {k: x[m][k] for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and x[m][k] != f.default}
    rest = {f"{g}.{k}": v for g in ("session", "path", "analyzer", "limits", "dac") for k, v in x[g].items() if g != m and v != start[g][k]}
    return dict({f"{m}.{k}": v for k, v in own.items()}, **rest)


def every_built_in(c):
    out = {}
    for raw in canned.load():
        clean = dict(RC.check(raw), id=raw["id"], kind="builtin")
        s = project(c, raw)
        for name, (passes, every) in plans(clean).items():
            out[f"{raw['id']}, {name}"] = [[r, i, m, away(m, x, s)] for r, i, m, x in set_up(c, clean, s, passes, every)]
    return out


if __name__ == "__main__":
    ctl = demo(tempfile.mkdtemp())
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        rows = every_built_in(ctl)
        f.write("{\n" + ",\n".join(json.dumps(k, ensure_ascii=False) + ": [\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in v) + "]"
                                   for k, v in rows.items()) + "\n}\n")
    ctl.shutdown()
