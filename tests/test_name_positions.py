"""No name changes at a name position (since 0.29.0): every title of the Guide and every literal heading, group head,
`aria-label`, `data-name` and (i) label the window's code held in 0.28.0 (tests/fixtures/present/main_name_positions.json,
made from 0.28.0's source by tests/name_positions.py) stands as it was; one that is gone or reworded fails, named. A
name the owner renames leaves the table in the commit that says who decided. What it does not reach is said in
tests/name_positions.py. (0.38.0: four names left the table, "saved" for what was "kept", the owner of 16 December
2026: "Saved instead of kept. Period."; and "The analyzer’s characterisation", the results dialog titled as its button,
"Characterisation results", decided for the owner the same day; in its fix round, "Your parts" (the saved loads and dividers, "Saved loads
and dividers") and the results dialog's "Each part" (its steps, "Each step"), so that "part" names the 384 kHz check's
two parts alone.) (0.43.0: three names left the table, decided by the owner: the Guide's "Live", now "Continuous" (live
mode is continuous mode wherever a person reads); "Setups, templates and sharing", now "Templates and sharing" (a template
is the project-wide set of settings, a preset one page's); and "The two peaks", now "Peak asymmetry".) (0.48.0: one name left the table, the Guide's "What THD+N is made of",
now "THD+N breakdown", one of the names the owner's advisers proposed and he took (19 December 2026); the new title
holds its place in the table.) (0.55.0: one name left the table, the characterisation sheet's "How loud it may play",
now "Level", the word its own lead and the line beside Start use; and the sequence editor's "The settings the step doesn’t
set", the label of its pulldown for a screen reader, now the pulldown's own: "Settings this step does not set", the owner's
word that the old one could not be understood.) (0.56.0: three names left the table, the owner
of 22 December 2026 on the start page: the headings "Start a new project" and "Recent projects", now four numbered steps and
Browse / Open Recent Project, and "Start from", the templates' pulldown, gone from the window;
and the button "Characterise the analyzer…" lost its ellipsis, as every label did.) (0.57.0: two names left the table, the owner
of 22 December 2026 on the sequence editor: "Settings this step does not set", its pulldown gone, as a step takes nothing
from a measurement's page; and the label of the presets' pulldown for a screen reader, "A preset the step puts on the page
first", now the pulldown's own, "Load Level & distortion presets", named by the step's measurement.) (After 0.56.0:
twenty-six titles of the Guide changed, by the owner's rules for the window's text: a topic that a setting's (i) opens carries
the setting's own name, so "Input range" is now "Analyzer input range", "Audio device" "Playback device", "From and to"
"Start and Stop frequency"; each new title holds its place in the table. One name left
it, a screen reader's for the sequence editor's Load to connect, "The load this step needs, ohms": the field is now heard with
its unit after it, as every other, and the name with a unit in it would say it twice.) (0.60.0: six names left the table,
a screen reader's for six pulldowns of the sequence editor, by the owner's rule of 22 December 2026 that a label is a short
noun phrase: each control is now heard by the label it shows, "Level location", "Instruction drawing", "Instruction shown",
"Position in a run at all levels", "Limit check" and "On failure". And the Guide's "Undo, Redo and Defaults" is "Undo, Redo
and Reset", as the button Defaults became Reset; the new title and its (i) hold their places in the table.) (After 0.74.0,
by the owner's rules for the window's text: the Guide's "Suspect runs" is "Runs with caveats", the words a run's card has; the
readout sheet's "Not read, and why" is "Not measured", and the box "Search the guide" is "Search the Guide"; each new name holds its place in the table. Six names left it,
the headings "Runs", "Files", "Figures and verdicts", "Graphs", "Graphs of a run with several tones" and "Look" of the report
sheet: each is now the label of its row, in the same words.) (0.79.0, by the owner's rule that the same thing is said the
same way everywhere: the Guide's "DoP decoding" is "DSD decoding", the check's one name on both routes; the new title holds
its place in the table.)"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import name_positions as NP  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MAIN = json.loads((ROOT / "tests" / "fixtures" / "present" / "main_name_positions.json").read_text(encoding="utf-8"))


def test_every_name_position_0_28_0_held_stands_as_it_was():
    now = set(NP.collect(ROOT))
    assert len(MAIN) > 700
    gone = sorted(set(MAIN) - now)
    assert not gone, f"{len(gone)} names at a name position changed or gone:\n" + "\n".join(gone)


def test_the_collector_finds_a_heading_a_label_and_a_title_reworded(tmp_path):
    """The control: a heading, an aria-label and a Guide title reworded in a copy are each found gone."""
    import shutil
    for sub in ("app/ui/js",):
        shutil.copytree(ROOT / sub, tmp_path / sub)
    shutil.copy(ROOT / "app" / "ui" / "help.json", tmp_path / "app" / "ui" / "help.json")
    js = tmp_path / "app" / "ui" / "js" / "pages.js"
    s = js.read_text(encoding="utf-8").replace("<h3 class=\"char-h\">For this reading</h3>", "<h3 class=\"char-h\">For this measurement</h3>")
    js.write_text(s, encoding="utf-8")
    h = json.loads((tmp_path / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    h["topics"]["readings"]["title"] = "Results"
    (tmp_path / "app" / "ui" / "help.json").write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
    gone = set(MAIN) - set(NP.collect(tmp_path))
    assert {"pages.js: For this reading", "help topic readings: Readings"} <= gone, sorted(gone)
