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
                "Keep the values on this page in the list", "kept from live", "Every run is kept with its time",
                # (an exemption holds only with the words round it: a bare beginning, or a readable attribute, is found)
                "The project keeps all runs", "it keeps its date", "it keeps the last run", 'data-tip="Keep the run"', 'title="Keep it"'):
        assert kept_words(bad), bad
    for good in ("Quit or Keep running", "Whether the outputs go silent or keep playing between runs.", "the tone kept between runs",
                 "readings that keep updating", "Unlike A, it keeps hum in the result.", "a DAC may keep 16 or 20 bits of the 24 it is sent",
                 "Keep the level low:", "keep one hand away", "a difference pair keeps its spacing", "the second acquisition is kept.",
                 "Every acquisition counts, kept or not", "POST /api/v1/live/keep", "run-analyse RUN --keep", "Saved as r0004 in the run history.",
                 "Each page and view keeps its own zoom", "the readings so far are saved", "Every block of the listening kept", "With Keep my settings on, only the app is moved"):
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
        for path, s in _strings({"name": r.get("name"), "about": r.get("about"), "before": r.get("before"), "needs": r.get("needs"),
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
        if fn in ("add_argument", "add_parser", "ArgumentParser", "print", "add_argument_group", "say", "expect"):
            args += [k.value for k in n.keywords if k.arg in ("help", "description", "epilog")]
            if fn in ("print", "say"):
                args += list(n.args)
            if fn == "expect" and len(n.args) > 1:
                args.append(n.args[1])
        for a in args:
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                yield n.lineno, a.value
            elif isinstance(a, ast.JoinedStr):
                yield n.lineno, "".join(v.value if isinstance(v, ast.Constant) else "3" for v in a.values)


def test_the_interface_s_descriptions_and_the_command_line_s_help_say_saved():
    bad = []
    # (and what the bench scripts print and their help, which the README sends people to)
    for f in sorted(list((ROOT / "app").glob("*.py")) + list((ROOT / "scripts").glob("*.py")) + list((ROOT / "scripts").glob("*/*.py"))):
        for line, s in _calls(f):
            bad += [f"{f.relative_to(ROOT)}:{line}: {w!r}" for w in kept_words(s)]
    # (the client's usage text, a block of its own, and its epilogue under --help)
    import app.client as CL
    bad += [f"client usage: {w!r}" for w in kept_words(CL.__doc__ or "") if "python -m app.client" in (CL.__doc__ or "")]
    bad += [f"client epilogue: {w!r}" for w in kept_words(getattr(CL, "CLI_EPILOG", "") or "")]
    assert getattr(CL, "CLI_EPILOG", None), "the client's epilogue moved: read it where it is now"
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
          ("thd", "Kept from live: Level & distortion: THD+N −98 dB", "Saved from continuous mode: Level & distortion: THD+N −98 dB"),
          # (0.43.0: words a run stored before the owner's decided words, in today's)
          ("thd", "Cross-correlation is read when the run is made: live mode shows the ordinary average of each input.",
           "Cross-correlation is read when the run is made: continuous mode shows the ordinary average of each input."),
          ("dac", "In this run, confirmed: Word-length reduction (none found).", "In this run, confirmed: Word-length reduction (No rounding detected)."),
          ("thd", "The two peaks failed its limit", "Peak asymmetry failed its limit"),
          ("gen", "Burst squashed by: over its limit", "Burst compression: over its limit"),
          ("thd", "Baseline kept for this analyzer at 48 kHz, unbalanced: noise −115.1 dBV", "Baseline saved for this analyzer at 48 kHz, unbalanced: noise −115.1 dBV"),
          ("thd", "Sequence done: Amplifier, 3 of 3 steps run, 3 passed, 0 failed; kept as q0002", "Sequence done: Amplifier, 3 of 3 steps run, 3 passed, 0 failed; saved as q0002"),
          ("thd", "Sequence cancelled: Amplifier, nothing kept", "Sequence cancelled: Amplifier, nothing saved"),
          ("thd", "Level & distortion: r0003 recalculated and kept as r0005", "Level & distortion: r0003 recalculated and saved as r0005"),
          ("thd", "The 0 dBV range overloaded with the inputs shorted at 48 kHz: its noise was not kept. Check the shorting caps.",
           "The 0 dBV range overloaded with the inputs shorted at 48 kHz: its noise was not saved. Check the shorting caps."),
          # (0.79.0: the check of the decoded DSD tone and its reading)
          ("dac", "In this run, not checked: DoP decoding.", "In this run, not checked: DSD decoding."),
          ("dac", "DoP lock: the decoded tone's THD+N is over its limit.", "DSD lock: the decoded tone's THD+N is over its limit."),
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


def test_each_rule_for_stored_words_holds_to_the_sentence_the_program_wrote():
    """"Nothing was kept" and "Baseline kept" as the program wrote them, never in another sentence; the end of the text
    read alike by the program and the window (a final newline is not an end)."""
    from test_shown import _cases, _window
    from app import shown as SH
    pairs = [("Nothing was kept.", "Nothing was saved."), ("Nothing was kept under the ceiling", "Nothing was kept under the ceiling"),
             ("Baseline kept for this analyzer at 48 kHz", "Baseline saved for this analyzer at 48 kHz"),
             ("Baseline kept, flagged: the analyzer's noise", "Baseline saved, flagged: the analyzer's noise"),
             ("Baseline kept its original date", "Baseline kept its original date"),
             ("Sequence cancelled: Amp, nothing kept", "Sequence cancelled: Amp, nothing saved"),
             ("Sequence cancelled: Amp, nothing kept\n", "Sequence cancelled: Amp, nothing kept\n")]
    dac = next(c["pres"] for c in _cases() if c["page"] == "thd" and c["pres"].get("source") == "dac")
    cases = [{"page": "thd", "pres": dict(dac, measurement="thd"), "strs": [old], "typed": []} for old, _ in pairs]
    got = _window(cases)
    for (old, new), rows in zip(pairs, got):
        assert SH.saved_words(old) == new and SH.Words("thd", dac).plain(old) == new, (old, SH.saved_words(old))
        assert rows[0][1] == new, (old, rows[0][1])


def test_a_trend_run_s_stopped_check_is_read_as_the_same_check_in_either_words():
    from dac import names as NM
    pats = [p for p, cid, _ in NM.UNNAMED_CHECKS["trend"] if cid != "run.clipped"]
    for words in ("Stopped early, 3:52 into 1:00:00: the readings so far are kept.", "Stopped early, 3:52 into 1:00:00: the readings so far are saved.",
                  "Stopped while it waited for the next reading: the readings so far are saved."):
        assert any(p.search(words) for p in pats), words


# -- a run 0.37.0 saved, recalculated: the same, never a difference for a word (B1 of the fix round) ---------------------
OLD_WORDS = {"gen": ("Stopped early: the last blocks are saved.", "Stopped early: the last blocks are kept."),
             "pop": ("Stopped early: what was recorded is saved.", "Stopped early: what was recorded is kept."),
             "trend": ("the readings so far are saved.", "the readings so far are kept."),
             "cmrr": ("the balanced-source pass is saved beside it", "the balanced-source pass is kept beside it")}


def _stopped(c, m, patch):
    import time
    c.patch_settings(patch)
    job = c.run(m)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and c.job_info(job["id"])["state"] == "running" and c.job_info(job["id"])["progress"].get("k", 0) < 3 \
            and "Listening" not in (c.job.step.get("message") or ""):
        time.sleep(0.005)
    time.sleep(0.5)
    c.cancel_job(job["id"])
    j = c.wait_job(job["id"], 120)
    assert len(j["runIds"]) == 1, j
    return j["runIds"][0]


def test_a_run_saved_by_0_37_0_recalculated_with_its_own_settings_is_the_same_as_saved(tmp_path, monkeypatch):
    """A stopped Signal generator, Switching transients and Readings over time run, and a CMRR run by the IEC method,
    each saved as 0.37.0 saved it (its check said "kept"), and recalculated with its own settings: the same as saved,
    no difference counted. Both sides are read in today's words; nothing stored is rewritten."""
    from test_app_controller import _on_loopback
    from app import pop as POP
    from app import reanalyse as RA
    for k in ("SETTLE_S", "SETTLE_COARSE_S", "SETTLE_MIN_S"):         # (the inputs' settling before it listens: short here)
        monkeypatch.setattr(POP, k, 0.05)
    c = _on_loopback(tmp_path, realtime=8)
    try:
        rids = {"gen": _stopped(c, "gen", {"gen": {"duration": 60.0, "fft": 8192, "level": -10.0}}),
                "pop": _stopped(c, "pop", {"pop": {"duration": 60.0}}),
                "trend": _stopped(c, "trend", {"trend": {"duration": 1800.0, "fft": 8192, "level": -10.0}})}
        c.patch_settings({"cmrr": {"method": "IEC 60268-3, 10 Ω imbalance"}})
        from test_app_controller import confirm
        confirm(c)
        jc = c.wait_job(c.run("cmrr")["id"], 300)
        while jc["state"] == "waiting":                                   # (its rewiring asked: answered)
            c.continue_job(jc["id"], by="test", prompt=jc["prompt"]["n"])
            jc = c.wait_job(jc["id"], 300)
        assert jc["runIds"], jc
        rids["cmrr"] = jc["runIds"][0]
        for m, rid in rids.items():
            new, old = OLD_WORDS[m]
            f = c.session.path / "runs" / f"{rid}.json"
            text = f.read_text(encoding="utf-8")
            assert new in text, (m, "the run's own check, as this version saves it")
            f.write_text(text.replace(new, old), encoding="utf-8")            # (as 0.37.0 saved it)
            assert old in f.read_text(encoding="utf-8")
            got = RA.for_app(c, rid, {})
            assert got["sameAsKept"] is True and got["differenceCount"] == 0, (m, got.get("differences"))
            assert old in f.read_text(encoding="utf-8"), (m, "nothing stored is rewritten")
    finally:
        c.shutdown()
