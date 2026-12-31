"""The program's names held to its one list (app/ui/terms.json; docs/terminology.md, "How the terminology is kept"):

- every setting's label, every choice of a setting, every settings panel's title and every page's title defined in the
  program is on the list (tests/terms_check.py collects them where they are defined, with what each is); what the
  window shows over both kinds of project is held the same way by tests/test_window_words.py;
- no retired name (the `was` of an entry carried out) stands anywhere a person reads: as a label, in the Guide, in the
  window's sentences, in docs/*.md (not the change log, the terminology plan or the backlog, which tell the history) or
  the README; nor an excluded pattern in a decided name: title case, "its" as a word, input or output without whose
  (the honest exceptions are in the list's "exceptions", each with its reason), a setting with no hint or a hint over
  60 characters (it is shown under the setting), a result, check, view or graph with one over twelve words. A retired name that is also an ordinary word in another sense ("Band", "Step", "Reading") is marked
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
from app.store import DEFAULT_PREFS  # noqa: E402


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
            if g == "prefs" and k in DEFAULT_PREFS:          # (a preference of the app, no setting of a project's)
                continue
            if k and (g not in ST.SCHEMA or k not in ST.SCHEMA[g]):
                bad.append(f"{e['name']!r}: no setting {gk}")
    for x in terms.get("exceptions") or []:
        if not x.get("reason"):
            bad.append(f"exception {x.get('name')!r} gives no reason")
    assert not bad, "\n".join(bad)


def test_every_name_the_program_defines_is_on_the_list():
    bad = TC.findings_new(TC.collect_static())
    assert not bad, f"{len(bad)} names not on the list (add each with its basis, by the owner's decision):\n" + "\n".join(bad)


def test_every_result_check_and_view_a_kept_run_shows_is_on_the_list():
    """Each result (a figure and its card), check and graph's view the presentation of every kept run gives, on its own
    page: on the list for its kind (a figure in a name held by its shape, a qualified result by the name it qualifies),
    and no retired one among them."""
    found = TC.collect_presented()
    assert {k for k, _, _ in found} == {"result", "check", "view"} and len(found) > 600, len(found)
    bad = TC.findings_new(found)
    assert not bad, f"{len(bad)} names not on the list:\n" + "\n".join(bad[:80])
    old = [x for x in TC.findings_retired(found, []) if x.startswith(("result", "check", "view"))]
    assert not old, "\n".join(old[:80])


def test_the_checks_find_a_result_check_or_view_not_on_the_list_and_a_retired_one_by_shape_and_by_what_it_qualifies():
    # (since 0.29.0 a qualified result passes only with a qualifier on the list: this list's own)
    terms = {"kinds": ["result", "check", "view"], "exceptions": [], "qualifiers": [{"tail": " at # kHz", "bases": ["Gain matching"], "reason": "where it was read"}], "terms": [
        {"name": "Gain matching", "kind": "result", "hint": "The two channels' gains apart.", "basis": "confirmed", "was": ["Channel match"],
         "status": "decided", "built": True},
        {"name": "SNR re {level}", "kind": "result", "hint": "The reference less the noise.", "basis": "b", "was": ["SNR against {level}"],
         "status": "decided", "built": True},
        {"name": "Stream continuity", "kind": "check", "hint": "Each record searched for a break.", "basis": "b", "was": ["No dropouts"],
         "status": "decided", "built": True},
        {"name": "Spectral density", "kind": "view", "hint": "The noise per root hertz.", "basis": "b", "was": ["Density"],
         "status": "decided", "built": True, "labelOnlyWas": ["Density"]},
    ]}
    found = [("result", "Gain matching at 1 kHz", "p fr"), ("result", "SNR re 6 dBV", "p noise"), ("result", "Gizmo depth", "p thd"),
             ("check", "Stream continuity", "p dac"), ("check", "Gizmo check", "p dac"), ("view", "Spectral density", "p dac")]
    bad = TC.findings_new(found, terms=terms)
    assert any("'Gizmo depth'" in b for b in bad) and any("'Gizmo check'" in b for b in bad), bad
    assert len(bad) == 2, bad
    old = TC.findings_retired([("result", "Channel match, largest", "p fr"), ("result", "SNR against −3.5 dBV", "p noise"),
                               ("check", "No dropouts", "p dac"), ("view", "Density", "p dac")],
                              [("docs/a.md:1", "No dropouts were seen."), ("docs/a.md:2", "Density is the noise per hertz.")], terms=terms)
    for w in ("'Channel match, largest' holds a retired name (now 'Gain matching')", "'SNR against −3.5 dBV' is a retired name",
              "'No dropouts' is a retired name (now 'Stream continuity')", "view 'Density' is a retired name",
              "'No dropouts' (now 'Stream continuity') in docs/a.md:1"):
        assert any(w in b for b in old), (w, old)
    assert not any("docs/a.md:2" in b for b in old), old          # (an ordinary word, not a label there)


def test_no_retired_name_or_excluded_pattern_stands_where_a_person_reads():
    """Everything a person reads: the labels, the Guide (its hover lines too), the window's strings, the strings the
    program's Python shows, docs and the README. What stands today is known by file and name in the list's
    `knownRetired`, to be put right; a count may only go down, and anything new fails."""
    from collections import Counter
    found = TC.findings_retired(TC.collect_static(), TC.prose_sources() + TC.window_strings() + TC.python_strings())
    known = TM.load().get("knownRetired") or {}
    have = Counter(TC.retired_key(x) for x in found if TC.retired_key(x))
    bad = [x for x in found if not TC.retired_key(x)]
    bad += [f"{k}: {n} now, {known.get(k, 0)} known" for k, n in have.items() if n > known.get(k, 0)]
    # (since 0.29.0 the count is exact: a place cured leaves the list in the same change, and an entry nothing uses fails)
    bad += [f"{k}: {have.get(k, 0)} now, {n} known (cured: take it off the list)" for k, n in known.items() if have.get(k, 0) != n]
    assert not bad, f"{len(bad)} found:\n" + "\n".join(sorted(bad)[:200]) + "\n" + "\n".join(
        x for x in found if any(x.startswith(("retired name", "setting", "choice", "panel", "page")) and TC.retired_key(x) == b.split(":")[0] for b in bad))[:4000]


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
                       "  R.pick('thd', 'win', 'Window', ['Hann'], 'win'),\n  R.inp('thd', 'gizmo', 'Gizmo span', 'ms', 'x'));\n"
                       "panel('Odd panel', 'x', rows);"}
    found = TC.collect_static(js=js, schema={}, titles={})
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
            "'Loud Output Gizmo''s hint is over 60 characters", "'Its own level' has \"its\" as a word"]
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
        if e["kind"] == "choice" and e.get("built") and e.get("status") == "decided" and e.get("of"):    # (a choice of the window's own, no setting's: none)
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


# the number of names not yet decided, by kind: it may only go down (a new name needs the owner's decision). (result: 302 since
# part 2 carried out "Level", which had held the twelve results that qualify it, "Level, mean" and the rest: each on the
# list of its own now, shown as before; no name is new)
# (0.25.0: part 3 decided 160 names the first audit missed; the counts lowered to what stands)
# (0.30.0: two names a converter's record gained, Played to and Read back before the files played, put on the list as
# not yet decided as new names must be, for the owner)
# (0.32.0: the spectrogram's five settings, Spectrogram colour map, range, top of scale, top of scale level and
# orientation, and their nine new choices, put on the list as not yet decided as new names must be, for the owner)
# (0.34.0: the 384 kHz check's two parts, Nothing playing and With a DAC, put on the list as not yet decided as new names
# must be, for the owner, with the check's panel and its eight figures: within the counts that stand)
# (16 December 2026: 'name' raised by exactly two, "For analogue measurements" and "For DAC measurements", the
# characterisation card's item names, not yet decided by the owner)
# (0.36.0: 'check' raised by exactly one, "One signal on both inputs", cross-correlation's check, and its choice
# "Cross-correlation" within the counts that stand, put on the list as not yet decided as new names must be, for the
# owner)
# (0.37.0: 'state' raised by exactly two, "Capture checked" and "Needs a DAC attached and set up", and 'button' by
# exactly one, "Run with a DAC", the characterisation card's 384 kHz line, not yet decided by the owner)
# (0.38.0: two buttons of the characterisation card named for what they open, by the owner's word through the
# coordinator, not yet decided by him: 'View characterisation results' and 'View 384 kHz check results')
# (and 'state' by one, "Part 1 not run", the 384 kHz line where only its part with a DAC has passed: the fix round)
# (0.61.0: 'name' raised by exactly one, "Correlated input noise", the characterisation card's row, the term of the
# cross-spectrum literature, not yet decided by the owner)
# (0.72.0: 'setting' raised by exactly one, "Sweep direction", Impulse & step response's, and 'choice' by its two, "Up" and
# "Down", not yet decided by the owner)
# (and 'setting' by exactly one more, "Loop inversion", Frequency response's, and 'choice' by its three, "Automatic", "In the
# measurement" and "Not in the measurement", each with its stored value, which a test sequence's words give until
# the name is decided: not yet decided by the owner)
# (the notice of a newer release: 'setting' raised by exactly one more, "Check at startup"; its card's name, "New releases", is
# within the count that stands; neither decided by the owner)
# (and 'choice' by exactly five: the DSD rates 22579200, 24576000, 45158400 and 49152000 beside the six there were, and the
# simulated "DSD512-capable DAC" beside the other three; not yet decided by the owner, as those are not)
UNDECIDED_MOST = {'button': 3, 'check': 44, 'choice': 381, 'column': 13, 'graph': 7, 'menu': 1, 'name': 5, 'page': 9, 'panel': 21, 'result': 301, 'setting': 68, 'state': 3, 'view': 44}


def test_names_not_yet_decided_only_ever_become_fewer_and_carry_no_new_fault():
    from collections import Counter
    now = Counter(e["kind"] for e in TM.load()["terms"] if e["status"] == "not yet decided")
    assert all(n <= UNDECIDED_MOST.get(k, 0) for k, n in now.items()), (dict(now), UNDECIDED_MOST)
    new = sorted(set(TC.undecided_faults(TC.collect_static())) - set(TM.load().get("knownFaults") or []))
    assert not new, "a name not yet decided with an excluded pattern, not known before:\n" + "\n".join(new)


def test_the_list_holds_each_name_once_for_its_kind_and_settings():
    seen, bad = {}, []
    for e in TM.load()["terms"]:
        key = (e["kind"], TM.norm(e["name"]).lower(), tuple(sorted(e.get("of") or [])) if e["kind"] == "choice" else (),
               tuple(sorted(e.get("keys") or [])) if e["kind"] == "setting" else ())
        if key in seen:
            bad.append(f"{e['kind']} {e['name']!r} twice (as {seen[key]!r})")
        seen[key] = e["name"]
    assert not bad, "\n".join(bad)


def test_a_label_chosen_by_a_condition_and_a_table_s_head_are_collected():
    js = {"panels.js": "rows.push(R.inp('gen', 'freq', k === 'AM' ? 'Carrier' : 'Gizmo tone', 'Hz', 'sig_gen'));",
          "present.js": "<table><tr><th scope=\"col\">Gizmo head</th></tr></table>"}
    found = TC.collect_static(js=js, schema={}, titles={})
    assert ("column", "Gizmo head") in {(k, n) for k, n, _ in found} and ("setting", "Gizmo tone") in {(k, n) for k, n, _ in found}, found
    assert "AM" not in {n for _, n, _ in found}                   # (the condition's own value is no label)


def test_planted_names_the_old_checks_passed_are_caught_now():
    """A new setting named after another kind's or another setting's name; an undecided name with "its"; a retired
    name of two words in prose; a label-only word standing as a label in prose."""
    terms = _planted_terms()
    terms["terms"].append({"name": "None", "kind": "choice", "of": ["thd.weight"], "value": "None", "hint": "", "basis": "",
                           "was": [], "status": "not yet decided", "built": True})
    terms["terms"].append({"name": "Who plays the files", "kind": "setting", "hint": "x", "basis": "b", "was": [], "status": "decided",
                           "built": False})
    bad = TC.findings_new([("setting", "None", "app/ui/js/panels.js:1 thd.gizmo"),
                           ("setting", "Acquisition length", "app/ui/js/panels.js:2 thd.other")], terms=terms)
    assert any("'None' is not on the list of names as a setting" in b for b in bad), bad
    assert any("'Acquisition length'" in b and "another setting" in b for b in bad), bad
    t2 = dict(terms, terms=[dict(e, built=True) if e["name"] == "Band" else e for e in terms["terms"]])
    bad = TC.findings_retired([], [("app/x.py:1", "choose Each reading lasts first"), ("docs/a.md:2", "set Band to Custom"),
                                   ("docs/a.md:3", "Band the tones by octave.")], terms=t2)
    assert any("Each reading lasts" in b for b in bad) and any("'Band'" in b and "as a label" in b for b in bad), bad
    assert not any("docs/a.md:3" in b for b in bad), bad


def test_a_choice_is_held_with_its_setting_and_value_and_a_conditional_row_keeps_its_key():
    """A choice passes only as the list's choice of that setting and stored value (a choice "Generator" of thd.weight does
    not pass on dac.source's); a label chosen by a condition is held as the name of its own setting."""
    terms = _planted_terms()
    terms["kinds"].append("choice")
    terms["terms"].append({"name": "Generator", "kind": "choice", "of": ["dac.source"], "value": "Analyzer outputs", "hint": "",
                           "basis": "b", "was": [], "status": "decided", "built": True})
    ok = TC.findings_new([("choice", "Generator", "app/settings.py dac.source choice 'Analyzer outputs'")], terms=terms)
    assert not ok, ok
    bad = TC.findings_new([("choice", "Generator", "app/settings.py thd.weight choice 'A'")], terms=terms)
    assert any("not as thd.weight's choice of value 'A'" in b for b in bad), bad
    js = {"panels.js": "rows.push(R.inp('thd', 'freq', k === 'AM' ? 'Acquisition length' : 'Window', 'Hz', 'sig_gen'));"}
    found = TC.collect_static(js=js, schema={}, titles={})
    assert any(w.endswith("(by a condition) thd.freq") for _, _, w in found), found
    bad = TC.findings_new(found, terms=terms)
    assert any("'Acquisition length'" in b and "another setting" in b for b in bad), bad


def test_a_name_a_run_kept_and_a_limit_rule_kept_under_an_earlier_name_are_read_as_the_list_names_them_now():
    """Stored names are mapped where they are shown (app.terms.shown_label: a converter's procedure keeps its readings'
    labels as it made them), limit rules where they are read (app.terms.reading_now, by the measurement: a trend's
    "Level, mean" is not Level & distortion's "Level"); nothing stored is rewritten."""
    assert TM.shown_label("Phase between channels at 1 kHz, left less right") == "Interchannel phase at 1 kHz, left less right"
    assert TM.shown_label("Where harmonics fold: 3 of them") == "Aliased harmonics: 3 of them"
    assert TM.shown_label("THD+N, highest less lowest") == "THD+N range"
    assert TM.shown_label("Level") == "Level" and TM.shown_label("Full-scale output") == "Full-scale output"   # (ordinary words)
    assert TM.shown_label("Peaks between samples, compression") == "Intersample peaks, compression"
    assert TM.shown_words("Residual's level of t60 (L) is limited by the analyzer; Where harmonics fold: none.") == \
        "Residual's level of t60 (L) is limited by the analyzer; Aliased harmonics: none."      # (a name only as a name)
    assert TM.shown_words("what lies above the audio band") == "what lies above the audio band"      # (prose, label-only)
    assert TM.shown_label("Phase between the analyzer and the DUT") == "Phase between the analyzer and the DUT"
    assert TM.reading_now("noise", "SNR against 6 dBV") == "SNR re 6 dBV"
    assert TM.reading_now("noise", "SNR against the rated output, 10 W into 8 Ω") == "SNR re rated output, 10 W into 8 Ω"
    assert TM.reading_now("noise", "SNR against the rated 10 W into 8 Ω") == "SNR re rated 10 W into 8 Ω"
    assert TM.reading_now("thd", "Level") == "RMS level" and TM.reading_now("trend", "Level") == "Level"
    assert TM.reading_now("thd", "Channel match, R−L") == "Gain matching, R−L"
    assert TM.reading_now("noise", "Above the audio band, 20 to 24 kHz") == "Out-of-band noise, 20 to 24 kHz"
    assert TM.reading_now("thd", "THD+N") == "THD+N"


def _driver_rows():
    """The rows taken out in 0.33.0, as the program lists them (settings.RETIRED_ROWS)."""
    from app import settings as ST
    return ST.RETIRED_ROWS["imp"][1]


def test_a_rule_kept_under_any_row_name_main_gave_reads_the_same_row_today():
    """Every readings-table row name main (dca59a12) gave each kept run (tests/fixtures/present/main_rows.json.gz, made
    from main's source by make_main_rows.py), analogue and converter alike: a rule kept under it reads a row today's
    table gives the same run (app.terms.rule_reading), the row in the same place among them; a sub-row (its name begins
    with spaces) is left out, as a rule cannot address one (the name is stripped when kept)."""
    import gzip
    from app import engine as _E  # noqa: F401  (imported first, as the program imports it)
    from app import readings as RD
    sys.path.insert(0, str(TC.ROOT / "tests" / "fixtures" / "present"))
    import make_main_stored as MS
    main = json.load(gzip.open(TC.ROOT / "tests" / "fixtures" / "present" / "main_rows.json.gz", "rt", encoding="utf-8"))
    bad, seen, renamed = [], 0, 0
    for n, r in MS.fixtures():
        m = r.get("meas") or ("thd" if r["results"].get("dac") else None)
        old = main.get(f"{n}|{m}")
        if not m or not isinstance(old, list):
            continue
        now = [row[0] for row in RD.readings_rows(m, r["results"], (r.get("settings") or {}).get(m))]
        # (0.33.0: a loudspeaker driver's rows taken out of the two kept Impedance runs that hold them, the owner's
        # decision of 15 December 2026; a kept run's record still holds the figures, and a rule kept under one of these
        # names finds no row, as for any row a run lacks)
        if n in ("analog/imp.json.gz", "analog/imp_mass.json.gz"):
            old = [name for name in old if name not in _driver_rows()]
        assert len(now) == len(old), (n, len(old), len(now))
        for i, name in enumerate(old):
            if name.startswith(" ") or not name.strip():
                continue
            seen += 1
            got = TM.rule_reading(m, name, set(now))
            renamed += got != name
            if got != now[i]:
                bad.append((n, name, got, now[i]))
    assert seen > 3000 and renamed > 100 and not bad, (seen, renamed, bad[:10])


def test_no_graph_s_name_or_view_says_against():
    """Rule 9 of docs/terminology.md: a graph's name says "vs", never "against": each title the window's graphs and the
    report's pictures are named by, each view a kept run's presentation gives, each graph and view on the list."""
    found = [x for x in TC.collect_presented() if x[0] == "view"]
    found += [(e["kind"], e["name"], "the list") for e in TM.load()["terms"] if e["kind"] in ("view", "graph") and not e.get("pattern")]
    bad = TC.graph_faults(TC.graph_titles(), found)
    assert not bad, "\n".join(bad)
    # the check finds one planted
    js = "M.title = 'Gizmo against frequency';\nM.title = 'Level vs time';"
    planted = TC.graph_faults(TC.graph_titles(js=js), [("view", "Noise against level", "p")])
    assert any("Gizmo against frequency" in b for b in planted) and any("Noise against level" in b for b in planted), planted
    assert not any("Level vs time" in b for b in planted), planted


def test_stored_names_are_mapped_at_name_positions_alone_the_same_in_the_program_and_the_window():
    """tests/fixtures/shown_names_cases.json: each case (a sentence the program wrote, "words", or a field that holds a
    name, "label"), the run's own words set aside, and what it is shown as; app.terms gives each, a second pass changes
    nothing, and the window's QA.termWords gives every "words" case alike (node, the list loaded as the window loads it)."""
    import shutil
    import subprocess
    cases = json.loads((TC.ROOT / "tests" / "fixtures" / "shown_names_cases.json").read_text(encoding="utf-8"))
    assert len(cases) >= 40
    for mode, text, own, want in cases:
        if mode == "reading":                          # (a limit rule's name: "meas|name", the run's rows, the row it reads)
            meas, name = text.split("|", 1)
            got = TM.rule_reading(meas, name, set(own) if own else None)
            assert got == want, (mode, text, got)
            continue
        fn = TM.shown_words if mode == "words" else TM.shown_label
        assert fn(text, own) == want, (mode, text, fn(text, own))
        assert fn(want, own) == want, (mode, "second pass", want)
    if shutil.which("node") is None:
        return
    js = """
const fs = require('fs'), vm = require('vm');
const [dir, terms, cases] = [process.argv[1], JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), JSON.parse(fs.readFileSync(process.argv[3], 'utf8'))];
const doc = { addEventListener() {}, querySelector() { return null; }, getElementById() { return null; } };
const win = { addEventListener() {}, document: doc, location: { search: '' }, setTimeout, clearTimeout, localStorage: { getItem() { return null; }, setItem() {} } };
win.window = win;
const ctx = Object.assign({ console }, win, { window: win });
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(dir + '/core.js', 'utf8'), ctx, { filename: 'core.js' });
const QA = vm.runInContext('window.QA', ctx);
QA.setTerms(terms);
const fn = (c) => (c[0] === 'reading' ? (t) => (t.indexOf('|') < 0 ? t : QA.termReading(t.split('|')[0], t.slice(t.indexOf('|') + 1), c[2].length ? c[2] : null))
  : c[0] === 'words' ? (t) => QA.termWords(t, c[2]) : (t) => QA.termLabel(t));
process.stdout.write(JSON.stringify(cases.map((c) => [c[0] + '|' + c[1], fn(c)(c[1]), fn(c)(fn(c)(c[1]))]).concat([['reading', QA.termReading('noise', 'SNR against the rated 10 W into 8 Ω'), QA.termReading('thd', 'Channel match, R−L')]])));
"""
    p = subprocess.run(["node", "-e", js, str(TC.ROOT / "app" / "ui" / "js"), str(TM.FILE),
                        str(TC.ROOT / "tests" / "fixtures" / "shown_names_cases.json")], capture_output=True, text=True, timeout=60, check=True)
    got = {t: (a, b) for t, a, b in json.loads(p.stdout)}
    bad = [(t, got[mode + "|" + t], want) for mode, t, own, want in cases if got[mode + "|" + t] != (want, want)]
    assert not bad, bad
    assert got["reading"] == (TM.reading_now("noise", "SNR against the rated 10 W into 8 Ω"), TM.reading_now("thd", "Channel match, R−L"))


def test_words_a_person_typed_are_never_renamed_wherever_they_reach_the_presentation():
    """A label typed for a point of Data logging taken by hand, the sweep variable's name, the project's "What are you
    testing?", a DAC's own words and a correction curve's name are the person's: "Other peaks" typed as a label stays
    "Other peaks" (app.present.own_words), though "Other peaks" was a result's name."""
    import gzip
    from app import engine  # noqa: F401
    from app import present as PR
    r = json.loads(gzip.open(TC.ROOT / "tests" / "fixtures" / "present" / "pages_ax_trend_hand.json.gz").read())
    res = r["results"]
    res["hand"]["labels"] = ["Other peaks", "Level", "Closest to −1"]
    res["hand"]["what"] = "Other peaks"
    got = {"results": res, "verdict": None, "runId": None, "own": None, "appVersion": "x",
           "settings": {"session": {"kind": "Other peaks"}, "trend": {"what": "Level"}, "dac": {"supply": "Other peaks"}}}
    own = PR.own_words(res, got)
    assert {"Other peaks", "Level", "Closest to −1"} <= set(own), own
    p = PR.present("trend", got)
    text = json.dumps(p, ensure_ascii=False)
    assert text.count("Other peaks") >= 1 and "Spurs" not in text and "Modulus margin" not in text


def test_a_stored_value_told_to_a_person_in_quotes_is_still_a_retired_label():
    """A stored value in quotes is set aside only where it is given to programs (code formatting, a JSON value): where
    a sentence tells a person to choose or set it, it stands as a label and a retired one is found ("Triangular", shown
    as TPDF dither since 0.23.0)."""
    t = TM.load()
    bad = TC.findings_retired([], [("docs/a.md:1", 'Choose "Triangular" for dither.'), ("docs/a.md:2", 'Send `"Triangular"` as `dac.dither`.')], terms=t)
    assert any("docs/a.md:1" in b and "Triangular" in b for b in bad), bad
    assert not any("docs/a.md:2" in b for b in bad), bad


# (0.29.0: the names guard's holes closed. Each list below may only become shorter: an entry goes by curing what it
# holds, never by loosening the test)
UNLISTED = 92                 # names a guard found that are not on the list and wait for the owner (terms.json "unlisted")
QUALIFIER_PAIRS = 64          # (what qualifies a result, the name it follows) the program makes (terms.json "qualifiers")


def test_a_qualified_result_passes_only_with_a_qualifier_on_the_list():
    """"Gain matching, largest" passes on the name it qualifies with a listed qualifier; "Gain matching, unicorn" does
    not pass on its base name alone (the hole 0.24.0 left)."""
    terms = {"kinds": ["result"], "exceptions": [], "qualifiers": [{"tail": ", largest", "bases": ["Gain matching"], "reason": "r"},
                                                                    {"tail": " at # kHz", "bases": ["Gain matching"], "reason": "r"}], "terms": [
        {"name": "Gain matching", "kind": "result", "hint": "h", "basis": "b", "was": [], "status": "decided", "built": True},
        {"name": "Polarity", "kind": "result", "hint": "h", "basis": "b", "was": [], "status": "decided", "built": True}]}
    ok = TC.findings_new([("result", "Gain matching, largest", "p"), ("result", "Gain matching at 20 kHz", "p")], terms=terms)
    assert not ok, ok
    bad = TC.findings_new([("result", "Gain matching, unicorn", "p fr")], terms=terms)
    assert len(bad) == 1 and "'Gain matching, unicorn' qualifies 'Gain matching' by ', unicorn'" in bad[0], bad
    # (a tail is held with the names it follows, and a figure keeps its unit: neither passes another)
    bad = TC.findings_new([("result", "Polarity, largest", "p"), ("result", "Gain matching at 99999 Ω", "p")], terms=terms)
    assert len(bad) == 2, bad
    # (and the list's own qualifiers hold every result a kept run gives: the test above it passes on them)
    assert TC.qualifiers() and all(q.get("reason") for q in TM.load()["qualifiers"])


def test_every_row_a_converter_s_record_gives_is_on_the_list_or_held_with_its_reason():
    """The record of a converter run names its rows itself (app/dacviews.py): each row's name, a name built from parts by
    its words before the first part, is on the list as a name of any kind, or held on the list's `unlisted` with its
    reason; none is a retired name unless held so; a row with a new name fails."""
    rows = TC.collect_record_rows()
    assert len(rows) > 50 and any(n == "DUT mode" for _, n, _ in rows) and any(n == "Difference between ranges" for _, n, _ in rows), rows[:5]
    assert not TC.findings_new(rows), TC.findings_new(rows)
    assert not TC.findings_retired(rows, []), TC.findings_retired(rows, [])
    planted = TC.collect_record_rows('def _record_rows(res, levels):\n    row("Gizmo the DAC shows", None)\n'
                                     '    for key, name in (("k", "DUT mode"), ("j", "Widget answer")):\n        row(name, None)\n'
                                     '    row(f"Gizmo spread, {n}", None)\n')
    assert sorted(n for _, n, _ in planted) == ["DUT mode", "Gizmo spread", "Gizmo the DAC shows", "Widget answer"], planted
    bad = TC.findings_new(planted)
    assert len(bad) == 3 and not any("'DUT mode'" in b for b in bad), bad


def test_the_names_held_unlisted_and_the_qualifiers_are_each_used_where_they_say_and_each_says_why():
    """The list's unlisted and qualifiers hold what the program makes, exactly: their counts are the program's (an
    entry goes when its name is decided, never by loosening), each says why and where, an entry or a pair the kept
    runs' presentations and a converter's record should use and no name uses fails (the window's own are held by the
    words guard's test, per kind of project), a name is held only where it was found, and a held name is still found
    by the retired check."""
    terms = TM.load()
    held, quals = terms.get("unlisted") or [], terms.get("qualifiers") or []
    assert len(held) == UNLISTED and sum(len(q.get("bases") or []) for q in quals) == QUALIFIER_PAIRS, (len(held), sum(len(q.get("bases") or []) for q in quals))
    assert all(u.get("kind") and u.get("name") and u.get("reason") and u.get("where") for u in held), [u["name"] for u in held if not u.get("where")]
    assert all(q.get("tail") is not None and q.get("reason") and q.get("bases") and q.get("where") for q in quals)
    # (a pair "app" is a converter record's row, used by the record rows below, as "presented" by the kept runs')
    # (each place is one the tests read: a record's file, or a kind of project the words guard opens and a page; a place
    # of another kind fails here, never escaping the check that it is used)
    sys.path.insert(0, str(TC.ROOT / "tests"))
    from window_project import WORDS_PROJECTS
    import re as _re
    odd = [(u["name"], w) for u in held for w in u["where"] if not (w == "app/dacviews.py" or _re.fullmatch(r"(?:" + "|".join(WORDS_PROJECTS) + r")/\w+", w))]
    assert not odd, odd
    oddq = [(q["tail"], b, x) for q in quals for b, ws in (q.get("where") or {}).items() for x in ws if x not in ("presented", "app") + tuple(WORDS_PROJECTS)]
    assert not oddq, oddq
    found = [(k, n, "app/dacviews.py") for k, n, _ in TC.collect_record_rows()] + \
            [(k, n, "presented/" + w.split("presentation of ")[1].split(",")[0]) for k, n, w in TC.collect_presented()]
    places, pairs = TC.holdings_used(found)
    want = {(u["kind"], TC.shape(u["name"]) if u["kind"] in TC.SHAPED else TM.norm(u["name"]), w) for u in held for w in u["where"] if w.startswith("app/")}
    assert not want - places, sorted(want - places)
    wantq = {(q["tail"], TM.norm(b)) for q in quals for b in q["bases"] if {"presented", "app"} & set(q["where"].get(b) or [])}
    assert not wantq - pairs, sorted(wantq - pairs)
    # (held where found only: the same name elsewhere is not; and a held name that is a retired one is still found)
    rec = next(u for u in held if u["kind"] == "record")
    assert TC.findings_new([("record", rec["name"], "app/elsewhere.py")]) and not TC.findings_new([("record", rec["name"], "app/dacviews.py")])
    t2 = dict(terms, unlisted=held + [{"kind": "record", "name": "The DAC's input word length", "where": ["app/dacviews.py"], "reason": "planted"}])
    assert TC.findings_retired([("record", "The DAC's input word length", "app/dacviews.py")], [], terms=t2)
    # (a name held is not on the list: once the owner decides it and it is added, it leaves the held ones)
    listed = {(e["kind"], TM.norm(e["name"])) for e in terms["terms"]}
    assert not [u["name"] for u in held if (u["kind"], TM.norm(u["name"])) in listed]
    # (and the words guard's retired phrases are the list's, each with what it says)
    # (0.32.0: five more, the Waterfall and Burst decay views and their four settings, taken out: "Burst decay" finds
    # "Burst decay length" too)
    # (0.33.0: six more, the Impulse gate and Gate length, and a loudspeaker driver's parameters with the three settings
    # they were typed in: "Thiele–Small", "Added mass", "Effective cone area (Sd)", "DC resistance (Re)")
    assert len([x for x in terms.get("retiredPhrases") or [] if x.get("text")]) == 30
    assert all(x.get("reason") and (x.get("text") or x.get("pattern")) for x in terms["retiredPhrases"])


def test_a_limit_kept_under_the_record_row_s_earlier_name_reads_the_row_under_today_s():
    """(0.29.0) A rule kept under "The DAC's input word length", the converter record's row before it took its setting's
    name, judges the row "DUT input word length", and the verdict names it as the table does now (as the rows renamed
    since 0.24.0 are read)."""
    import gzip
    from app import limits as LM
    from app import readings as RD
    for n in ("check_dc_192k.json.gz", "dac_thd.json"):
        p = TC.ROOT / "tests" / "fixtures" / "present" / n
        r = json.load(gzip.open(p, "rt", encoding="utf-8")) if n.endswith(".gz") else json.loads(p.read_text(encoding="utf-8"))
        m = r.get("meas") or "thd"
        rows = [x[0] for x in RD.readings_rows(m, r["results"], (r.get("settings") or {}).get(m))]
        assert "DUT input word length" in rows and "The DAC's input word length" not in rows, n
        got = LM.grade_rules(m, r["results"], [{"meas": m, "reading": "The DAC's input word length", "channel": "L", "min": 10.0, "max": None, "margin": None}])
        assert [g["reading"] for g in got] == ["DUT input word length"], got
        assert LM.verdict_now(m, {"more": [{"reading": "The DAC's input word length"}]}, r["results"])["more"][0]["reading"] == "DUT input word length"
