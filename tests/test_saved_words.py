"""Saved, not kept (the owner, 16 December 2026: "Saved instead of kept. Period."): what the program stores is said
"saved" wherever a person reads it. The words guard (tests/test_window_words.py) reads every page in every state
with the same rule (tests/saved_words.py); here, what the window is sent beside its pages and what the program says
outside the window: every topic of the Guide (those the words guard leaves out for their file names too), the list of
names, the checks' registry, the interface's errors and descriptions, the command line's help, the built-in
sequences; and words a run, a record or the project's log stored before 0.38.0, shown in today's words by the program
and the window alike, nothing stored rewritten."""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from saved_words import kept_words  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _strings(v, path=""):
    if isinstance(v, str):
        yield path, v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from _strings(x, f"{path}.{k}")
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            yield from _strings(x, f"{path}[{i}]")


def test_the_guard_finds_storage_said_kept_and_lets_each_other_sense_stand():
    for bad in ("not kept: Keep saves it as a run", "Run r0004 kept no results.", "Baseline kept 12 Dec 2026", "Kept as r0004 in the run history.",
                "A project keeps everything about one device", "Keep", "a kept run", "the readings so far are kept", "Nothing was kept.",
                "Keep the values on this page in the list", "kept from live", "Every run is kept with its time"):
        assert kept_words(bad), bad
    for good in ("Quit or Keep running", "Whether the outputs go silent or keep playing between runs.", "the tone kept between runs",
                 "readings that keep updating", "Unlike A, it keeps hum in the result.", "a DAC may keep 16 or 20 bits of the 24 it is sent",
                 "Keep the level low:", "keep one hand away", "a difference pair keeps its spacing", "the second acquisition is kept.",
                 "Every acquisition counts, kept or not", "POST /api/v1/live/keep", "--keep", "Saved as r0004 in the run history.",
                 "Each page and view keeps its own zoom", "the readings so far are saved", "Every block of the listening kept"):
        assert not kept_words(good), (good, kept_words(good))
    # (one sense let stand never lets another by: the storage "kept" beside "Keep running" is found)
    assert kept_words("Keep running: the run is kept as cancelled") and not kept_words("Keep running: the run is saved as cancelled")


def test_the_guide_and_the_list_of_names_say_saved():
    bad = []
    H = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    for path, s in _strings(H, "Guide"):
        bad += [f"{path}: {w!r}" for w in kept_words(s)]
    T = json.loads((ROOT / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))
    for e in T["terms"]:
        if e.get("built", True):                     # (its former names, "was", are an earlier version's on purpose)
            for k in ("name", "hint"):
                bad += [f"terms {e['name']!r} {k}: {w!r}" for w in kept_words(e.get(k) or "")]
            for k, h in (e.get("hintsByKey") or {}).items():
                bad += [f"terms {e['name']!r} {k}: {w!r}" for w in kept_words(h)]
    for f in sorted((ROOT / "app" / "recipes").glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        for path, s in _strings({"name": r.get("name"), "about": r.get("about"), "before": r.get("before"),
                                 "steps": [{k: st.get(k) for k in ("name", "ask", "note")} for st in r.get("steps") or []]}, f.stem):
            bad += [f"recipe {path}: {w!r}" for w in kept_words(s)]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:100])


def test_the_checks_errors_and_toasts_say_saved():
    from test_window_words import _filled, made_where_said  # noqa: F401  (the words guard's own readers)
    from dac import names as NM
    bad = []
    for name in ("FAMILIES", "INFO", "ANALOGUE", "ANALOGUE_UNNAMED", "LABEL_TIPS", "RECORD_WORDS", "SLIP_NOT_WORKED_OUT", "REASONS"):
        for path, s in _strings(getattr(NM, name, {}), f"checks/{name}"):
            bad += [f"{path}: {w!r}" for w in kept_words(_filled(s))]
    bad += [x for x in made_where_said() if ": kept: " in x]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:100])


def _calls(f: Path):
    """(line, the words) of each route's description, argparse's help and description, and print() of a command."""
    tree = ast.parse(f.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else ""
        args = []
        if fn == "route" and len(n.args) >= 3:
            args.append(n.args[2])
        if fn in ("add_argument", "add_parser", "ArgumentParser", "print", "add_argument_group"):
            args += [k.value for k in n.keywords if k.arg in ("help", "description", "epilog")]
            if fn == "print":
                args += list(n.args)
        for a in args:
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                yield n.lineno, a.value
            elif isinstance(a, ast.JoinedStr):
                yield n.lineno, "".join(v.value if isinstance(v, ast.Constant) else "3" for v in a.values)


def test_the_interface_s_descriptions_and_the_command_line_s_help_say_saved():
    bad = []
    for f in sorted((ROOT / "app").glob("*.py")):
        for line, s in _calls(f):
            bad += [f"{f.name}:{line}: {w!r}" for w in kept_words(s)]
    # (the client's usage text, a block of its own)
    import app.client as CL
    bad += [f"client usage: {w!r}" for w in kept_words(CL.__doc__ or "") if "python -m app.client" in (CL.__doc__ or "")]
    assert not bad, f"{len(bad)}:\n" + "\n".join(bad[:100])


# the words a run, a record or the project's log stored before 0.38.0 for what was stored, and how each is shown now
STORED = [("trend", "Stopped early, 3:52 into 1:00:00: the readings so far are kept.", "Stopped early, 3:52 into 1:00:00: the readings so far are saved."),
          ("trend", "Stopped while it waited for the next reading: the readings so far are kept.", "Stopped while it waited for the next reading: the readings so far are saved."),
          ("gen", "Stopped early: the last blocks are kept.", "Stopped early: the last blocks are saved."),
          ("pop", "Stopped early: what was recorded is kept.", "Stopped early: what was recorded is saved."),
          ("cmrr", "IEC: the lower of the two is reported; the balanced-source pass is kept beside it (cmrrBalanced).",
           "IEC: the lower of the two is reported; the balanced-source pass is saved beside it (cmrrBalanced)."),
          ("dac", "Unbalanced, 48 kHz: characterised 12 Dec 2026, no harmonics kept.", "Unbalanced, 48 kHz: characterised 12 Dec 2026, no harmonics saved."),
          ("dac", "kept as a number alone by the run that read it: whether it was a bound", "saved as a number alone by the run that read it: whether it was a bound"),
          ("thd", "Kept from live: Level & distortion: THD+N −98 dB", "Saved from live: Level & distortion: THD+N −98 dB"),
          ("thd", "Baseline kept for this analyzer at 48 kHz, unbalanced: noise −115.1 dBV", "Baseline saved for this analyzer at 48 kHz, unbalanced: noise −115.1 dBV"),
          ("thd", "Sequence done: Amplifier, 3 of 3 steps run, 3 passed, 0 failed; kept as q0002", "Sequence done: Amplifier, 3 of 3 steps run, 3 passed, 0 failed; saved as q0002"),
          ("thd", "Sequence cancelled: Amplifier, nothing kept", "Sequence cancelled: Amplifier, nothing saved"),
          ("thd", "Level & distortion: r0003 recalculated and kept as r0005", "Level & distortion: r0003 recalculated and saved as r0005"),
          ("thd", "The 0 dBV range overloaded with the inputs shorted at 48 kHz: its noise was not kept. Check the shorting caps.",
           "The 0 dBV range overloaded with the inputs shorted at 48 kHz: its noise was not saved. Check the shorting caps."),
          # (another sense, stored as it was: shown as it was)
          ("thd", "Kept running: Keep running was chosen in the window", "Kept running: Keep running was chosen in the window"),
          ("dac", "the readings that hold it are kept and flagged.", "the readings that hold it are kept and flagged.")]


def test_words_stored_before_0_38_0_are_shown_saved_by_the_program_and_the_window_alike():
    from test_shown import _cases, _window
    from app import shown as SH
    dac = next(c["pres"] for c in _cases() if c["page"] == "thd" and c["pres"].get("source") == "dac")
    cases = [{"page": p, "pres": dict(dac, measurement=p), "strs": [old], "typed": []} for p, old, _ in STORED]
    got = _window(cases)
    for (page, old, new), c, rows in zip(STORED, cases, got):
        assert SH.Words(page, c["pres"]).plain(old) == new, (old, SH.Words(page, c["pres"]).plain(old))
        assert rows[0][1] == new, (old, rows[0][1])                   # (the window's P.plain)


def test_a_trend_run_s_stopped_check_is_read_as_the_same_check_in_either_words():
    from dac import names as NM
    pats = [p for p, cid, _ in NM.UNNAMED_CHECKS["trend"] if cid != "run.clipped"]
    for words in ("Stopped early, 3:52 into 1:00:00: the readings so far are kept.", "Stopped early, 3:52 into 1:00:00: the readings so far are saved.",
                  "Stopped while it waited for the next reading: the readings so far are saved."):
        assert any(p.search(words) for p in pats), words
