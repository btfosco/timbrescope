"""(0.31.0) Limits on readings: one edit at a time, made to the list as it stands; a rule on a sub-row, or on one of
the rows that share a name, reads that row alone; a rule kept before reads what it read."""
import json

import pytest

from app import limits as LM
from app import readings as RD
from app.controller import ApiError, Controller
from app.store import Store


def _ctl(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Places")
    return c


def test_two_quick_edits_of_one_rule_never_lose_the_first(tmp_path):
    """(0.27.0 left this) Each edit sent the whole list as it last knew it, so a second edit made before the first came
    back wrote the rule back without the first. Now an edit names the rule it changes and from what: the second, made
    against the rule as it was before the first, is refused in words and the first stays."""
    c = _ctl(tmp_path)
    r0 = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}
    c.edit_limit_rule({"rule": r0})
    kept = c.more_limits()["rules"]
    assert kept == [r0]
    c.edit_limit_rule({"index": 0, "was": kept[0], "rule": dict(kept[0], max=2.0)})
    with pytest.raises(ApiError) as e:
        c.edit_limit_rule({"index": 0, "was": kept[0], "rule": dict(kept[0], min=-1.0)})
    assert e.value.status == 409 and e.value.code == "limit_changed"
    assert "changed meanwhile" in str(e.value) and "not made" in str(e.value)
    assert c.more_limits()["rules"] == [dict(r0, max=2.0)]          # the first edit kept, the second not made


def test_an_edit_finds_its_rule_where_it_stands_now(tmp_path):
    """A rule removed above the one being changed: the edit is made to its rule at its new place, never to another."""
    c = _ctl(tmp_path)
    a = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}
    b = {"meas": "thd", "reading": "THD", "channel": "LR", "min": None, "max": -60.0, "margin": 0.0}
    c.set_limit_rules([a, b])
    c.edit_limit_rule({"index": 0, "was": a, "rule": None})
    c.edit_limit_rule({"index": 1, "was": b, "rule": dict(b, max=-70.0)})
    assert c.more_limits()["rules"] == [dict(b, max=-70.0)]
    with pytest.raises(ApiError) as e:                               # removed meanwhile: refused too
        c.edit_limit_rule({"index": 0, "was": a, "rule": dict(a, max=3.0)})
    assert e.value.code == "limit_changed"


def test_a_rule_keeps_no_place_it_was_not_given_and_checks_one_it_was():
    r = {"meas": "thd", "reading": "Gain", "max": 1.0}
    assert LM.check_rules([r]) == [{"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}]
    got = LM.check_rules([dict(r, reading="sample peak", under=[" Peak, true (between samples) "], nth=0)])[0]
    assert got["under"] == ["Peak, true (between samples)"] and got["nth"] == 0 and got["reading"] == "sample peak"
    for bad in ({"under": "Peak"}, {"under": [""]}, {"nth": -1}, {"nth": True}, {"nth": 1.5}):
        with pytest.raises(LM.LimitError):
            LM.check_rules([dict(r, **bad)])


ROWS = [["Gain", "1.00 dB", "1.10 dB"],
        ["Peak, true (between samples)", "1.20 V", "1.30 V"],
        ["  sample peak", "1.00 V", "1.10 V"],
        ["Maximum output", "10 W", "11 W"],
        ["  re rated output", "-1.00 dB", "-2.00 dB"],
        ["Dynamic headroom", "1.0 dB", "1.0 dB"],
        ["  re rated output", "-5.00 dB", "-6.00 dB"],
        ["THD+N at 1 kHz", "-80.0 dB", "-81.0 dB"],
        ["THD+N at 1 kHz", "-60.0 dB", "-61.0 dB"]]


def _fake_rows(monkeypatch):
    raw = {}
    raw_rows = {}
    for i, row in enumerate(ROWS):
        for c, k in (("L", 1), ("R", 2)):
            v = float(row[k].split()[0])
            raw[(row[0], c)] = v
            raw_rows[(i, c)] = v
    monkeypatch.setattr(RD, "readings_rows_raw", lambda m, r, g=None: ([list(x) for x in ROWS], dict(raw), dict(raw_rows), {}))


def test_where_a_rule_finds_each_row():
    a = LM.row_addresses(ROWS)
    assert a[0] == {"reading": "Gain"}
    assert a[2] == {"reading": "sample peak", "under": ["Peak, true (between samples)"]}
    assert a[4] == {"reading": "re rated output", "under": ["Maximum output"]}
    assert a[6] == {"reading": "re rated output", "under": ["Dynamic headroom"]}
    assert a[7] == {"reading": "THD+N at 1 kHz", "nth": 0} and a[8] == {"reading": "THD+N at 1 kHz", "nth": 1}
    for i, x in enumerate(a):
        assert LM.rule_row("thd", ROWS, dict(x, meas="thd")) == i       # each place finds its own row, and no other


def test_a_rule_on_a_sub_row_or_one_of_two_rows_of_a_name_judges_that_row_alone(monkeypatch):
    """(0.24.0 and 0.26.0 left these) A sub-row ("  sample peak") could not be addressed (its name was stripped when kept);
    Maximum output's "re rated output" stands twice; two rows of one name, the last won. Each is judged by its place now."""
    _fake_rows(monkeypatch)
    g = lambda rule: LM.grade_rules("thd", {}, LM.check_rules([dict(rule, meas="thd")]))[0]    # noqa: E731
    sp = g({"reading": "sample peak", "under": ["Peak, true (between samples)"], "max": 1.05})
    assert sp["values"] == {"L": 1.0, "R": 1.1} and sp["passes"] == {"L": True, "R": False}
    steady = g({"reading": "re rated output", "under": ["Maximum output"], "min": -1.5})
    burst = g({"reading": "re rated output", "under": ["Dynamic headroom"], "min": -1.5})
    assert steady["values"] == {"L": -1.0, "R": -2.0} and burst["values"] == {"L": -5.0, "R": -6.0}
    first = g({"reading": "THD+N at 1 kHz", "nth": 0, "max": -70.0})
    second = g({"reading": "THD+N at 1 kHz", "nth": 1, "max": -70.0})
    assert first["state"] == "pass" and second["state"] == "fail"


def test_a_rule_kept_before_judges_what_it_judged(monkeypatch):
    """A rule with no place, kept by an earlier version: a stripped sub-row's name reads nothing (as before: the row's
    name holds its spaces), and a name two rows share reads the last of them (as before: the last won)."""
    _fake_rows(monkeypatch)
    g = lambda rule: LM.grade_rules("thd", {}, LM.check_rules([dict(rule, meas="thd")]))[0]    # noqa: E731
    assert g({"reading": "  sample peak", "max": 5.0})["state"] == "not read"
    assert g({"reading": "re rated output", "min": -10.0})["state"] == "not read"
    last = g({"reading": "THD+N at 1 kHz", "max": -70.0})
    assert last["values"] == {"L": -60.0, "R": -61.0} and last["state"] == "fail"
    assert g({"reading": "Gain", "max": 1.05})["passes"] == {"L": True, "R": False}


def test_a_real_run_s_sample_peak_takes_a_limit_of_its_own(tmp_path):
    c = _ctl(tmp_path)
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 16384, "xtalk": "Off"}, "limits": {"on": True}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    assert c.wait_job(c.run("thd")["id"], 120)["state"] == "done"
    rows = RD.readings_rows("thd", c.results("thd")["results"])
    i = next(k for k, r in enumerate(rows) if r[0] == "  sample peak")
    place = LM.row_addresses(rows)[i]
    assert place == {"reading": "sample peak", "under": ["Peak, true (between samples)"]}
    c.edit_limit_rule({"rule": dict(place, meas="thd", channel="LR", min=None, max=100.0, margin=0.0)})
    v = c.set_analysis("thd", "as measured", regrade=True, run=c.current["thd"])["verdict"]  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
    assert v["more"][0]["state"] == "pass" and v["more"][0]["reading"] == "sample peak" and v["more"][0]["under"] == place["under"]


@pytest.fixture
def served(tmp_path):
    from app.client import Client
    from app.server import AppServer
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("Edits over HTTP")
    yield c, ctl
    ctl.shutdown()
    srv.stop()


def test_over_http_an_edit_without_a_rule_removes_nothing_and_a_bad_was_is_a_400(served):
    """(review F3) an edit with `was` and no `rule` member deleted the rule, as an explicit null does; a `was` whose
    `under` isn't a list was a 500. A missing rule is a 400 and only an explicit null removes; a bad `was` is a 400."""
    from app.client import ClientError
    c, ctl = served
    r0 = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}
    c.edit_limit_rule(r0)
    with pytest.raises(ClientError) as e:
        c.request("PATCH", "/api/v1/limits/rules", {"index": 0, "was": r0})
    assert e.value.status == 400 and c.limits()["rules"] == [r0]
    with pytest.raises(ClientError) as e:
        c.request("PATCH", "/api/v1/limits/rules", {"index": 0, "was": dict(r0, under=5), "rule": None})
    assert e.value.status == 400 and c.limits()["rules"] == [r0]
    c.request("PATCH", "/api/v1/limits/rules", {"index": 0, "was": r0, "rule": None})
    assert c.limits()["rules"] == []


def test_over_http_an_edit_that_can_t_be_saved_is_not_made(served, monkeypatch):
    """(review F3) the rules were changed in memory, and the stamps raised, before the save: a PATCH whose save failed
    stayed in force unsaved. Saved first now: 500 not_saved, the rules as they were."""
    from app.client import ClientError
    c, ctl = served
    r0 = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}
    c.edit_limit_rule(r0)
    stamps = dict(ctl._stamps)

    def full(self):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(type(ctl.session), "save", full)
    for call in (lambda: c.edit_limit_rule(dict(r0, max=2.0), index=0, was=r0), lambda: c.set_limit_rules([]),
                 lambda: c.set_limit_curve("fr", points=[[20, -1, 1], [20000, -1, 1]])):
        with pytest.raises(ClientError) as e:
            call()
        assert e.value.status == 500 and e.value.code == "not_saved"
    assert ctl.more_limits() == {"rules": [r0], "curves": {}} and ctl.session.data["settings"].get("moreLimits") == {"rules": [r0], "curves": {}}
    assert dict(ctl._stamps) == stamps


def test_over_http_the_places_offered_are_the_rows_grading_finds_with_a_raw_value(served):
    """(review F4) the readings route gave places from rows made with the page's display settings, so with Units V the
    editor offered "RMS level · in V", which grading never finds (not read for ever); and a place on a row with no raw
    value behind it (Maximum output's burst "re rated output") judged its rounded figure. One function gives both."""
    import gzip, json
    from pathlib import Path
    from app import engine as E
    c, ctl = served
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 16384, "xtalk": "Off", "units": "V"},
                        "limits": {"on": True}})
    ctl.connect()
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    rd = c.readings("thd")
    shown = {r[0]: p for r, p in zip(rd["rows"], rd["places"])}
    sub = [k for k in shown if k.startswith("  in V")]
    assert sub and all(shown[k] is None for k in sub), {k: shown[k] for k in sub}
    assert shown["  sample peak"] == {"reading": "sample peak", "under": ["Peak, true (between samples)"]}
    r = json.load(gzip.open(Path(__file__).parent / "fixtures" / "present" / "analog2_an_maxout_burst.json.gz", "rt"))
    rid = ctl.session.add_run("maxout", r["settings"], E.Raw("maxout", 48000, {}), r["results"], r.get("verdict"))["id"]
    ctl.open_run(rid)
    rd = c.readings("maxout")
    places = dict(zip(range(len(rd["rows"])), rd["places"]))
    rated = [i for i, row in enumerate(rd["rows"]) if row[0] == "  re rated output"]
    assert len(rated) == 2 and places[rated[0]] == {"reading": "re rated output", "under": ["Gain there"]}
    assert places[rated[1]] is None                    # (the burst's: no raw value behind it, so no place to judge)
    # a rule put on it all the same, by a program, is not read: never judged on its two-decimal text
    c.set_limit_rules([{"meas": "maxout", "reading": "re rated output", "under": ["Dynamic headroom"], "min": -1.0}])
    v = c.results("maxout")["verdict"]
    assert v is None or all(x["state"] == "not read" for x in v.get("more") or [])


def test_a_placed_rule_is_named_by_its_place_in_the_presentation_and_the_report(monkeypatch):
    """(review F5) the report and the presentation named a failed rule by its reading alone: "FAIL (re rated output)"
    did not say which. A placed rule is named as the limits editor's list names it."""
    from app import present as PR
    from app import report as RP
    _fake_rows(monkeypatch)
    rules = LM.check_rules([{"meas": "thd", "reading": "re rated output", "under": ["Dynamic headroom"], "min": 0.0}])
    v = LM.grade("thd", {"channels": {}}, {"thd": None, "on": True}, {"rules": rules})
    assert v["more"][0]["state"] == "fail"
    words = json.dumps(RP.grade("thd", v), ensure_ascii=False)
    assert "Dynamic headroom · re rated output" in words, words
    g = PR._grade(v, None, {"measurement": "thd"}, {"on": True})
    assert g["rules"][0]["name"] == "Dynamic headroom · re rated output", g["rules"]
    assert LM.place_text({"reading": "THD+N at 1 kHz", "nth": 1}) == "THD+N at 1 kHz · 2"


def test_nth_counts_the_rows_of_a_name_in_the_order_the_readings_table_gives_them():
    """(review F12) `nth` counts the rows of one name under the same rows in the readings table's order, from 0: held
    over every kept run of the fixtures whose table repeats a name (converter runs among them)."""
    import gzip
    from pathlib import Path
    seen = 0
    for f in sorted((Path(__file__).parent / "fixtures" / "present").glob("*.json.gz")):
        r = json.load(gzip.open(f, "rt"))
        m, res = r.get("meas"), r.get("results")
        if not m or not isinstance(res, dict):
            continue
        try:
            rows = RD.readings_rows(m, res)
        except Exception:                              # noqa: BLE001  (a fixture its table can't be made for here)
            continue
        count = {}
        for a in LM.row_addresses(rows):
            if a and a.get("nth") is not None:
                k = (tuple(a.get("under") or ()), a["reading"])
                assert a["nth"] == count.get(k, 0), (f.name, a)
                count[k] = a["nth"] + 1
                seen += 1
    assert seen > 0


def test_the_client_sends_no_rule_where_none_is_given_and_removes_only_with_an_explicit_none(served):
    """(closing G4) the Python client sent rule null for an edit given no rule: a removal. Left out, it is not sent
    (the program's 400 answers); an explicit None removes."""
    from app.client import ClientError
    c, ctl = served
    r0 = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}
    c.edit_limit_rule(r0)
    with pytest.raises(ClientError) as e:
        c.edit_limit_rule(index=0, was=r0)
    assert e.value.status == 400 and c.limits()["rules"] == [r0]
    c.edit_limit_rule(None, index=0, was=r0)
    assert c.limits()["rules"] == []


def test_over_http_an_edit_made_in_another_project_is_refused(served, tmp_path):
    """(closing G3) the window compared against the project it last heard of, so an edit could reach a project opened
    meanwhile. An edit names the project it was made in, and the program refuses it under its lock where another is
    open; one that names none is served as before."""
    from app.client import ClientError
    c, ctl = served
    first = ctl.project_info()["path"]
    r0 = {"meas": "thd", "reading": "Gain", "channel": "LR", "min": None, "max": 1.0, "margin": 0.0}
    c.edit_limit_rule(r0, project=first)
    c.new_project("Another")
    with pytest.raises(ClientError) as e:
        c.edit_limit_rule(dict(r0, max=2.0), project=first)
    kept = c.limits()["rules"]                         # (as the new project took them over, unchanged by the edit)
    assert e.value.status == 409 and e.value.code == "project_changed" and all(r["max"] != 2.0 for r in kept)
    c.edit_limit_rule(dict(r0, reading="THD"))         # (none named: made in the project open, as before)
    assert c.limits()["rules"][-1]["reading"] == "THD"


def test_over_http_polarity_is_not_offered_for_a_limit(served):
    """(closing G7) Polarity could be chosen for a limit and always read "not read": its cells are words. A row is
    offered only where grading reads a number from it."""
    c, ctl = served
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 16384, "xtalk": "Off"}, "limits": {"on": True}})
    ctl.connect()
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    rd = c.readings("thd")
    shown = {r[0]: p for r, p in zip(rd["rows"], rd["places"])}
    assert "Polarity" in shown and shown["Polarity"] is None, shown.get("Polarity")
    assert shown["Gain"] == {"reading": "Gain"}
