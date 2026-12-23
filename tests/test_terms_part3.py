"""Part 3 of the names (docs/terminology.md, decided by the owner on 13 December 2026): the few things the names needed
the program to do differently. The DAC's filter, mode and firmware are three fields with an earlier project's one
field shown under them as typed and nothing stored rewritten; Computer earthing has a fourth choice and shows a stored
"Earthed" by its name; the two Off / Measure switches read Off and On; a page's own limit is named for what it judges,
the noise limit "SNR limit" where its metric is the SNR, a floor, and the level sweep's says its span under it."""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import settings as ST  # noqa: E402
from app import terms as TM  # noqa: E402
from test_window_js import app, run  # noqa: E402,F401  (the window's scripts over a simulated analyzer)


def test_the_three_fields_are_settings_of_their_own_and_the_one_field_is_still_taken():
    d = ST.SCHEMA["dac"]
    assert [d[k].label for k in ("shownFilter", "shownMode", "shownFirmware")] == ["DUT filter", "DUT mode", "DUT firmware"]
    assert all(d[k].type == "text" and d[k].kind == "label" and d[k].default == "" for k in ("shownFilter", "shownMode", "shownFirmware"))
    assert "shows" in d                                                    # (read from files and the API as before)
    s = ST.validate_patch(ST.defaults(), {"dac": {"shows": "Sharp filter, firmware 1.2", "shownMode": "NOS"}})
    assert s["dac"]["shows"] == "Sharp filter, firmware 1.2" and s["dac"]["shownMode"] == "NOS"


def test_computer_earthing_has_the_new_choice_and_shows_a_stored_earthed_by_its_name():
    f = ST.SCHEMA["dac"]["computer"]
    assert f.label == "Computer earthing" and f.choices == ("Earthed", "Mains, no earth pin", "On battery", "Not stated")
    assert ST.validate_patch(ST.defaults(), {"dac": {"computer": "Mains, no earth pin"}})["dac"]["computer"] == "Mains, no earth pin"
    assert ST.validate_patch(ST.defaults(), {"dac": {"computer": "Earthed"}})["dac"]["computer"] == "Earthed"   # (stored as before)
    assert [TM.choice_label("dac", "computer", v) for v in f.choices] == ["Mains, earth pin", "Mains, no earth pin", "On battery", "Not entered"]   # (0.39.0: the choice that stands for none, shown "Not entered")
    assert TM.hint("dac", "computer") == "How the computer is powered and earthed."


def test_the_two_measurement_switches_store_measure_and_read_on():
    for g, k, name in (("noise", "settleTime", "Analyzer input settling measurement"), ("thd", "release", "Analyzer attenuator release measurement")):
        f = ST.SCHEMA[g][k]
        assert f.label == name and f.choices == ("Off", "Measure")
        assert [TM.choice_label(g, k, v) for v in f.choices] == ["Off", "On"]


def test_an_earlier_project_s_one_field_shows_under_the_three_as_typed_and_is_not_rewritten(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "shows": "Sharp filter, firmware 1.2"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    i = h.index("<b>DUT display</b>")
    panel = h[i:i + 8000]
    for name in ("DUT sample rate", "DUT audio format", "DUT filter", "DUT mode", "DUT firmware"):
        assert f"<span>{name}</span>" in panel, name
    assert "Entered earlier in one field: “Sharp filter, firmware 1.2”" in panel
    assert 'data-set="dac.shows"' not in h                              # (no row of its own: the line under the three)
    assert ctl.get_settings()["dac"]["shows"] == "Sharp filter, firmware 1.2"   # (opening it rewrote nothing)
    # (with the three filled in too, it stands beside them while it holds text: both go into every new run)
    c.set(dac={"shownFirmware": "1.3"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    assert "Entered earlier in one field" in h and ctl.get_settings()["dac"]["shows"] == "Sharp filter, firmware 1.2"


def test_the_dac_page_with_no_run_lists_the_three_and_names_the_earthing_and_the_one_field_as_typed(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "shows": "Slow filter", "computer": "Earthed"})
    h = html.unescape(run(tmp, c, ctl, "QA.setTerms(" + json.dumps(TM.load()) + "); return QA.present.dacSetNow();"))   # (the list, as the window loads it)
    for name in ("DUT filter", "DUT mode", "DUT firmware", "DUT filter, mode and firmware", "Computer earthing", "DUT power supply"):
        assert f">{name}</th>" in h, name
    assert "Mains, earth pin" in h and "Earthed" not in h and "Slow filter" in h


@pytest.mark.parametrize("grade,label,line", [("Level", "Noise limit", "A run passes at or below this."), ("S/N against the reference", "SNR limit", "SNR re +6.0 dBV: at least this.")])
def test_the_noise_limit_is_named_for_its_metric_and_a_floor_says_so(app, grade, label, line):
    c, ctl, tmp = app
    c.set(noise={"grade": grade, "snrRef": 6.0}, limits={"on": True})
    h = html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'noise'; return QA.pages.moreLimits('noise');"))
    assert f'<span class="muted">{label}</span>' in h, h[:600]
    assert (line in h) if line else "own-limit-span" not in h
    assert TM.choice_label("noise", "grade", grade) == ("Noise level" if grade == "Level" else "SNR")
    assert "at most" not in h.split("Limits on other readings")[0]      # (no "at most" beside a floor, nor in a limit's name)


def test_each_page_s_own_limit_is_named_as_the_owner_decided():
    names = {k: ST.SCHEMA["limits"][k].label for k in ("thd", "tvf", "tvl", "fr", "noise", "wave", "imd", "xtalk", "pop", "wf")}
    assert names == {"thd": "THD+N limit", "tvf": "Frequency sweep THD+N limit", "tvl": "Level sweep THD+N limit", "fr": "Response tolerance (±)",
                     "noise": "Noise limit", "wave": "Overshoot limit", "imd": "IMD limit", "xtalk": "Crosstalk limit",
                     "pop": "Transient peak limit", "wf": "Wow & flutter limit"}
    assert ST.SCHEMA["maxout"]["freq"].label == "Generator frequency"     # (the key the input's row missed)
    assert json.dumps(names, ensure_ascii=False).count("at most") == 0


# -- the fix round --------------------------------------------------------------------------------------------------------
def test_a_renamed_panel_keeps_its_fold_under_every_former_title_from_the_list(app):
    """A panel's fold is kept by "page:title": every panel the list renamed (its `was`) is still found by its former
    address, saved or sent to the interface's fold, as its name today (QA.foldAlias, made from the list itself)."""
    c, ctl, tmp = app
    cases = []
    for e in TM.load()["terms"]:
        if e["kind"] == "panel" and e["status"] == "decided" and e.get("built", True):
            now = {x["name"] for x in TM.load()["terms"] if x["kind"] == "panel"}
            for w in e.get("was") or []:
                if w != e["name"] and w not in now:
                    pg = (e.get("pages") or ["thd"])[0]
                    cases.append([f"{pg}:{w}", f"{pg}:{e['name']}"])
                    cases.append([f"creator:{pg}:{w}", f"creator:{pg}:{e['name']}"])
    assert len(cases) > 40, cases
    got = run(tmp, c, ctl, "QA.setTerms(" + json.dumps(TM.load()) + "); var cases = " + json.dumps(cases) + ";"
              " var bad = cases.filter(function (x) { return QA.foldAlias(x[0]) !== x[1]; });"
              " QA.S.ui.folded = {}; var ok = QA.command('fold', { panel: 'thd:Input', folded: true });"
              " return { bad: bad, ok: ok, folded: Object.keys(QA.S.ui.folded) };")
    assert got["bad"] == [] and got["ok"] is True and got["folded"] == ["thd:Analyzer input"], got
    assert ["tvf:Readings", "tvf:Display"] in cases and ["trend:Time", "trend:Sampling"] in cases


def test_the_sequence_editor_s_other_settings_show_a_stored_choice_by_its_name(app):
    """A step's setting with no row of its own (Other settings) is offered by the choice's name, its value as stored."""
    c, ctl, tmp = app
    h = html.unescape(run(tmp, c, ctl, "QA.setTerms(" + json.dumps(TM.load()) + "); QA.creator.open({}); var cr = QA.S.ui.creator;"
                          " cr.draft.steps[0] = Object.assign(QA.creator.blankStep('thd'), { settings: { thd: { release: 'Measure', thdCount: 'Every harmonic bin' } } });"
                          " return QA.panels('thd', { creator: QA.creator.ctx(cr, 0) });"))
    assert "Other settings" in h
    for name in ("Resolved harmonics", "All harmonic bins", ">On<"):
        assert name in h, name
    for raw in (">Measure<", ">Every harmonic bin<", ">Clear harmonics<"):
        assert raw not in h, raw
    assert 'data-set="thd.release" data-v="Measure" class="on"' in h and 'data-set="thd.thdCount" data-v="Every harmonic bin" class="on"' in h        # (stored as before)


def _dac_run(**answers):
    """A kept converter run (check_dc_clean), its typed answers as given."""
    import copy
    import gzip
    r = json.load(gzip.open(Path(__file__).resolve().parent / "fixtures" / "present" / "check_dc_clean.json.gz", "rt", encoding="utf-8"))
    res = copy.deepcopy(r["results"])
    res["dac"]["record"].setdefault("answers", {}).update(answers)
    return r.get("meas") or "thd", res, r


def test_typed_answers_are_words_no_limit_reads_them():
    """0.24.0 graded a rule on its row "What the DAC shows and how it is set" holding "1.2" as a figure (FAIL against
    at most 1): a person's typed words are never a figure. A NEW rule on one is refused; one already stored (a project,
    a preset, a setup, a sequence) is kept as stored and graded "not read", never dropped."""
    from app import limits as L
    m, res, _ = _dac_run(shows="1.2", shownFirmware="1.2", shownFilter="", shownMode="")
    for name in ("What the DAC shows and how it is set", "DUT firmware"):
        rule = {"meas": m, "reading": name, "max": 1.0}
        with pytest.raises(L.LimitError, match="your own words"):
            L.check_rules([rule], kept=[])                             # (new: added in the editor or by the API)
        kept = L.check_rules([rule])                                    # (as stored: read when a file is opened)
        assert kept and kept[0]["reading"] == name
        assert L.check_rules([rule, {"meas": m, "reading": "THD+N", "max": -60.0}], kept=[rule])[1]["reading"] == "THD+N"
        assert [x["state"] for x in L.grade_rules(m, res, kept)] == ["not read"], name


def test_a_stored_limit_on_typed_words_survives_opening_and_a_change_of_the_others(app):
    c, ctl, tmp = app
    c.new_project("Kept rule", dut="device")
    rule = {"meas": "thd", "reading": "What the DAC shows and how it is set", "channel": "LR", "min": None, "max": 1.0, "margin": None}
    with ctl.lock:
        ctl.settings["moreLimits"] = {"rules": [rule], "curves": {}}
    other = {"meas": "thd", "reading": "THD+N", "max": -60.0}
    got = ctl.set_limit_rules([rule, other])                         # (another rule changed: the stored one stays)
    assert [r["reading"] for r in got["rules"]] == [rule["reading"], "THD+N"], got
    from app.controller import ApiError
    with pytest.raises(ApiError):
        ctl.set_limit_rules([rule, other, {"meas": "thd", "reading": "DUT firmware", "max": 1.0}])     # (a new one: refused)


def test_the_wow_and_flutter_limit_is_shown_with_the_digits_its_field_takes(app):
    c, ctl, tmp = app
    c.new_project("Flutter", dut="device")
    c.set(limits={"on": True, "wf": 0.04, "pop": 0.0005})
    for pg, want in (("wf", 'value="0.04"'), ("pop", 'value="0.0005"')):
        h = run(tmp, c, ctl, f"QA.S.server.view.page = '{pg}'; return QA.pages.moreLimits('{pg}');")
        assert want in h, (pg, h[:400])


def test_recalculating_an_earlier_run_adds_none_of_the_three_keys():
    """A run of 0.24.0 kept no DUT filter, mode or firmware: analysed again, its record's answers are as they were (the
    three never appear as "not given"), and its check page's DAC as played reads the same."""
    from types import SimpleNamespace
    from app import dacanalyse as DA
    s = ST.defaults()
    old = dict(s, dac={k: v for k, v in s["dac"].items() if k not in ("shownFilter", "shownMode", "shownFirmware")})
    raw = SimpleNamespace(meta={}, rate=48000)
    then = DA._base_record(raw, old, DA._dac_settings(old), {}, 48000, {}, "", [])["answers"]
    assert not {"shownFilter", "shownMode", "shownFirmware"} & set(then), then
    now = DA._base_record(raw, s, DA._dac_settings(s), {}, 48000, {}, "", [])["answers"]
    assert {"shownFilter", "shownMode", "shownFirmware"} <= set(now)


def test_typed_answers_are_never_differenced_in_runs_side_by_side():
    from app import compare as C
    m, a, r = _dac_run(shows="1.0", shownFirmware="1.0")
    _, b, _ = _dac_run(shows="1.2", shownFirmware="1.2")
    rows = C.table(m, [{"results": a, "id": "r1", "runId": "r1", "settings": r.get("settings")},
                       {"results": b, "id": "r2", "runId": "r2", "settings": r.get("settings")}])["rows"]
    typed = [x for x in rows if x["reading"] in ("DUT firmware", "What the DAC shows and how it is set")]
    assert len(typed) == 2 and all(x["deltaL"] is None and x["deltaR"] is None for x in typed), typed


def test_typed_answers_are_not_counted_among_results():
    """0.25.0's three empty answers add three rows to the record: none of them is counted as a result (nor the one
    field of earlier versions)."""
    from app import present as PR
    from app import runpage as RP

    def count(res, r, m):
        pres = PR.present(m, {"results": res, "verdict": r.get("verdict"), "runId": "r0001", "settings": r.get("settings")})
        return RP.Page(m, dict(r, results=res), pres).readings_count()
    m, with3, r = _dac_run(shownFilter="", shownMode="", shownFirmware="")
    _, without, _ = _dac_run()
    for k in ("shownFilter", "shownMode", "shownFirmware"):
        without["dac"]["record"]["answers"].pop(k, None)
    assert count(with3, r, m) == count(without, r, m) > 10


def test_typed_answers_reach_the_record_as_typed():
    """"key: NOS" keeps its words, "int24" is not read as a sample format: the rows of a person's words, as typed."""
    from app import present as PR
    m, res, r = _dac_run(shownMode="key: NOS", shows="int24", shownFilter="Sharp", shownFirmware="1.2")
    pr = PR.present(m, {"results": res, "verdict": r.get("verdict"), "runId": "r0001", "settings": r.get("settings")})
    rows = {row[0]: row[1] for sec in pr.get("record") or [] for row in sec.get("rows") or [] if isinstance(row, list) and row}
    assert rows.get("DUT mode") == "key: NOS" and rows.get("What the DAC shows and how it is set") == "int24", rows
    assert rows.get("DUT filter") == "Sharp" and rows.get("DUT firmware") == "1.2"
    assert all(n in PR.TYPED_ROWS for n in ("DUT filter", "DUT mode", "DUT firmware", "DUT filter, mode and firmware"))


def test_the_one_field_stands_under_the_three_whenever_it_holds_text_as_typed_with_clear(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "shows": "Trim 3 dBV", "shownFirmware": "2"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    assert "Entered earlier in one field: “Trim 3 dBV”" in h and "+3 dBV" not in h      # (beside the three, never signed)
    assert 'data-act="dac-shows-clear"' in h
    assert ctl.get_settings()["dac"]["shows"] == "Trim 3 dBV"
    c.set(dac={"shows": ""})
    assert "Entered earlier in one field" not in run(tmp, c, ctl, "return QA.panels('dac');")


def test_an_earlier_run_s_set_now_column_gives_today_s_three_beside_its_one_field():
    from app import present_check as PC
    m, res, r = _dac_run()
    for k in ("shownFilter", "shownMode", "shownFirmware"):
        res["dac"]["record"]["answers"].pop(k, None)
    rows = PC.as_played(res) if hasattr(PC, "as_played") else None
    if rows is None:
        from app import present as PR
        pr = PR.present(m, {"results": res, "verdict": r.get("verdict"), "runId": "r0001", "settings": r.get("settings")})
        rows = pr.get("asPlayed") or []
    keys = [x.get("key") for x in rows]
    assert {"shownFilter", "shownMode", "shownFirmware", "shows"} <= set(keys), keys
