"""The program's names held to its one list (app/ui/terms.json; docs/terminology.md, "How the terminology is kept"):

- every setting's label, every choice of a setting, every settings panel's title and every page's title defined in the
  program is on the list (tests/terms_check.py collects them where they are defined, with what each is); what the
  window shows over both kinds of project is held the same way by tests/test_window_words.py;
- no retired name (the `was` of an entry carried out) stands anywhere a person reads: as a label, in the Guide, in the
  window's sentences, in docs/*.md (not the change log, the terminology plan or the backlog, which tell the history) or
  the README; nor an excluded pattern in a decided name: title case, "its" as a word, input or output without whose
  (the honest exceptions are in the list's "exceptions", each with its reason), a setting with no hint or a hint over
  twelve words. A retired name that is also an ordinary word in another sense ("Band", "Step", "Reading") is marked
  label-only on the list: matched where it stands as a label, never in prose;
- each check finds the fault planted for it.

Fast (no browser, no analyzer): a builder runs it after any change to a name."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import terms_check as TC  # noqa: E402
from app import settings as ST  # noqa: E402
from app import terms as TM  # noqa: E402


def test_the_list_is_whole_and_each_entry_says_what_it_names_and_why():
    terms = TM.load()
    kinds = set(terms["kinds"])
    bad = []
    for e in terms["terms"]:
        for f in ("name", "kind", "status", "was", "hint", "basis"):
            if f not in e:
                bad.append(f"{e.get('name')!r} has no {f}")
        if e.get("kind") not in kinds:
            bad.append(f"{e.get('name')!r}: kind {e.get('kind')!r} is not one of {sorted(kinds)}")
        if e.get("status") not in ("decided", "kept", "not yet decided"):
            bad.append(f"{e.get('name')!r}: status {e.get('status')!r}")
        if e.get("status") == "decided" and not e.get("basis"):
            bad.append(f"{e['name']!r} is decided with no basis")
        if e.get("kind") == "choice" and ("of" not in e or "value" not in e):
            bad.append(f"choice {e['name']!r} names no setting (of) or stored value")
        for gk in e.get("keys") or []:
            g, _, k = gk.partition(".")
            if k and (g not in ST.SCHEMA or k not in ST.SCHEMA[g]):
                bad.append(f"{e['name']!r}: no setting {gk}")
    for x in terms.get("exceptions") or []:
        if not x.get("reason"):
            bad.append(f"exception {x.get('name')!r} gives no reason")
    assert not bad, "\n".join(bad)


def test_every_name_the_program_defines_is_on_the_list():
    bad = TC.findings_new(TC.collect_static())
    assert not bad, f"{len(bad)} names not on the list (add each with its basis, by the owner's decision):\n" + "\n".join(bad)


def test_no_retired_name_or_excluded_pattern_stands_where_a_person_reads():
    bad = TC.findings_retired(TC.collect_static(), TC.prose_sources() + TC.window_strings())
    assert not bad, f"{len(bad)} found:\n" + "\n".join(bad[:200])


def _planted_terms():
    """A small list of its own, so the planted faults are found whatever the real list holds today."""
    return {"kinds": ["setting", "choice", "panel", "page"], "exceptions": [], "terms": [
        {"name": "Acquisition length", "kind": "setting", "keys": ["dac.acquisitionS"], "hint": "The stretch of recording analysed.",
         "basis": "confirmed", "was": ["Each reading lasts"], "status": "decided", "built": True},
        {"name": "Measurement bandwidth", "kind": "setting", "hint": "The band results are read over.", "basis": "confirmed",
         "was": ["Band"], "status": "decided", "built": True, "labelOnlyWas": ["Band"]},
        {"name": "Window", "kind": "setting", "hint": "", "basis": "", "was": [], "status": "not yet decided", "built": True},
        {"name": "Loud Output Gizmo", "kind": "setting", "hint": "one two three four five six seven eight nine ten eleven twelve thirteen",
         "basis": "plain", "was": [], "status": "decided", "built": True},
        {"name": "Its own level", "kind": "setting", "hint": "A level.", "basis": "plain", "was": [], "status": "decided", "built": True},
    ]}


def test_the_new_name_check_finds_a_label_that_is_not_on_the_list_and_names_where():
    js = {"panels.js": "rows.push(R.inp('dac', 'acquisitionS', 'Acquisition length', 's', 'dac_read'),\n"
                       "  R.seg('thd', 'win', 'Window', ['Hann'], 'win'),\n  R.inp('thd', 'gizmo', 'Gizmo span', 'ms', 'x'));\n"
                       "panel('Odd panel', 'x', rows);"}
    found = TC.collect_static(js=js, schema={}, titles={"thd": "Window"})
    bad = TC.findings_new(found, terms=_planted_terms())
    assert any("'Gizmo span'" in b and "panels.js:3" in b and "thd.gizmo" in b for b in bad), bad
    assert any("panel 'Odd panel'" in b for b in bad), bad
    assert not any("Acquisition length" in b or "'Window'" in b for b in bad), bad


def test_the_retired_name_check_finds_a_retired_label_a_retired_phrase_and_each_excluded_pattern():
    terms = _planted_terms()
    found = [("setting", "Each reading lasts", "app/ui/js/panels.js:9 dac.acquisitionS"),
             ("setting", "Band", "app/ui/js/panels.js:10 thd.band"),
             ("setting", "Loud Output Gizmo", "app/ui/js/panels.js:11 thd.x"),
             ("setting", "Its own level", "app/ui/js/panels.js:12 thd.y")]
    prose = [("app/ui/help.json topic dac_read", "A longer Each reading lasts narrows the figure."),
             ("docs/guide.md:3", "Band the tones by octave."),          # an ordinary word in another sense: not a label
             ("README.md:1", "Acquisition length is the setting.")]
    bad = TC.findings_retired(found, prose, terms=terms)
    want = ["setting 'Each reading lasts' is a retired name (now 'Acquisition length')",
            "setting 'Band' is a retired name (now 'Measurement bandwidth')",
            "'Each reading lasts' (now 'Acquisition length') in app/ui/help.json topic dac_read",
            "'Loud Output Gizmo' is in title case", "'Loud Output Gizmo' says input or output without whose",
            "'Loud Output Gizmo''s hint is over twelve words", "'Its own level' has \"its\" as a word"]
    for w in want:
        assert any(w in b for b in bad), (w, bad)
    assert not any("docs/guide.md" in b or "README.md" in b for b in bad), bad


def test_the_window_reads_the_same_list_and_a_choice_and_a_hint_come_from_it():
    """app/ui/terms.json is served as the window loads it (/ui/terms.json, beside the Guide's help.json), and the
    Python side reads the same entries: a choice's shown name and a setting's hint."""
    raw = json.loads(TM.FILE.read_text(encoding="utf-8"))
    assert raw["terms"] and TM.load()["terms"] == raw["terms"]
    js = (TC.ROOT / "app" / "ui" / "js" / "main.js").read_text(encoding="utf-8")
    assert "/ui/terms.json" in js
    for e in raw["terms"]:
        if e["kind"] == "choice" and e.get("built") and e.get("status") == "decided":
            g, k = e["of"][0].split(".")
            assert TM.choice_label(g, k, e["value"]) == e["name"]
        if e["kind"] == "setting" and e.get("built") and e.get("status") == "decided" and e.get("keys"):
            g, k = e["keys"][0].split(".")
            assert TM.hint(g, k) == (e.get("hintsByKey") or {}).get(f"{g}.{k}", e["hint"]), e["name"]


def test_a_decided_setting_has_one_name_in_the_schema_and_on_every_row_that_shows_it():
    """A row's label and the schema's label for the same key are the list's name (a difference fails unless the entry
    gives its reason in `labelDiffers`): one setting, one name."""
    import re
    bykey = {}
    for e in TM.load()["terms"]:
        if e["kind"] == "setting" and e["status"] == "decided" and e.get("built"):
            for gk in e.get("keys") or []:
                bykey.setdefault(gk, []).append(e)
    bad = []
    for kind, name, where in TC.collect_static():
        m = re.search(r" (\w+|\*)\.(\w+)$", where)
        if kind != "setting" or not m:
            continue
        g, k = m.groups()                               # (a row whose group is a variable is held by the window test)
        es = bykey.get(f"{g}.{k}") or []
        ok = {TM.norm(e["name"]) for e in es} | {TM.norm(x) for e in es for x in (e.get("labelDiffers") or {})}
        if es and TM.norm(name) not in ok:
            bad.append(f"{g}.{k} is {name!r} at {where}, but the list names it {es[0]['name']!r}")
    assert not bad, "\n".join(sorted(set(bad)))
