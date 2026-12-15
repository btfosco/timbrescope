"""(0.31.0) Limits on readings: one edit at a time, made to the list as it stands; a rule on a sub-row, or on one of
the rows that share a name, reads that row alone; a rule kept before reads what it read."""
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
    v = c.results("thd")["verdict"]
    assert v["more"][0]["state"] == "pass" and v["more"][0]["reading"] == "sample peak" and v["more"][0]["under"] == place["under"]
