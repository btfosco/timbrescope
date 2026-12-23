"""384 kHz is the fourth choice of the Analyzer page's sample-rate bar (the owner and two outside engineers, 19 December
2026), in place of the Off/On switch that offered it. Nothing about WHEN it may be used changed: the choice can be
selected in exactly the states in which the switch could be turned on (this analyzer's own 384 kHz check passed in
both parts with the firmware it runs), it writes what the switch and the rate wrote (analyzer.rate 384000 with
analyzer.capture384 On), and the analyzer still never plays at that rate. Demo mode only: the simulated analyzer and
a simulated DAC on the test-file route; nothing reaches the computer's audio."""
import html
import json
import re

import pytest

from app.client import Client
from app.controller import ApiError
from app.server import AppServer
from tests.test_check384_flow import _make, _native_dir, _short  # noqa: F401
from tests.test_check384_round import _pass_both
from tests.test_dac_controller import confirm
from tests.test_window_js import window_js

CHOICE = "384 kHz · capture only"
BODY = {"analyzer": {"rate": 384000, "capture384": "On"}}
CASES = {   # the cases GET /analyzer/check384 names, each with the words its greyed control says
    "noAnalyzer": (False, "No analyzer connected"),
    "notChecked": (False, "Not checked on this analyzer"),
    "partMissing": (False, "Part 2 of 2 (with a DAC) not run yet"),
    "failed": (False, "Its 384 kHz check failed on 14 Dec 2026"),
    "otherFirmware": (False, "Checked with other firmware"),
    "passed": (True, "Both parts passed by 16 Dec 2026"),
}

DRAW = """
  QA.S.ui.dates = 'Day first'; var out = {}, cases = %s;
  Object.keys(cases).forEach(function (k) {
    QA.S.server.capture384 = { available: cases[k][0], case: k, words: cases[k][1], why: '' };
    QA.S.server.capture384Available = cases[k][0];
    QA.S.server.settings.analyzer.rate = %d;
    out[k] = QA.panels('analyzer');
  });
  return out;"""


def _bar(h):
    """The rate bar's buttons: [(value, label, enabled, title, patch)]."""
    seg = re.search(r'role="radiogroup" aria-label="Analyzer sample rate"[^>]*>(.*?)</div>', h, re.S).group(1)
    out = []
    for b in re.findall(r"<button[^>]*>[^<]*</button>", seg):
        v = re.search(r'data-(?:v|off)="(\d+)"', b).group(1)
        patch = re.search(r'data-patch="([^"]*)"', b)
        out.append((int(v), re.search(r">([^<]*)</button>", b).group(1), "disabled" not in b,
                    (re.search(r'title="([^"]*)"', b) or [None, ""])[1], json.loads(patch.group(1).replace("&quot;", '"')) if patch else None))
    return out


def _schema(ctl, tmp_path):
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        return Client(api_file=tmp_path / "api.json").schema()
    finally:
        srv.stop()


@pytest.fixture
def ctl(tmp_path):
    c = _make(tmp_path)
    yield c
    c.shutdown()


def test_the_choice_is_always_there_and_selectable_exactly_where_the_check_allows_384(tmp_path, ctl):
    # (the sample rate belongs to a project: since 0.54.0 the Analyzer page shows its bar only with a project open)
    ctl.new_project("One")
    ans = window_js(tmp_path, DRAW % (json.dumps(CASES), 48000), ctl.state(), _schema(ctl, tmp_path))
    for case, (available, words) in CASES.items():
        h = ans[case]
        bar = _bar(h)
        assert [b[0] for b in bar] == [48000, 96000, 192000, 384000], case
        # (each rate writes 384 kHz capture with it: Off below, On at 384 kHz)
        assert [b[4] for b in bar[:3]] == [{"analyzer": {"rate": r, "capture384": "Off"}} for r in (48000, 96000, 192000)], case
        v, label, enabled, title, patch = bar[3]
        assert label == CHOICE and enabled is available, case
        # the switch is gone, whatever the case
        assert 'data-set="analyzer.capture384"' not in h and "c384-greyed" not in h, case
        if available:
            assert patch == BODY and 'data-set="analyzer.rate" data-v="384000"' in h
            assert "is greyed out:" not in h.split('aria-label="Analyzer sample rate"')[1].split("</div></div>")[0]
        else:
            # greyed: the reason in its hover and beside it, the way to the check (where there is an analyzer to check)
            assert title.startswith(words + ". ") and "both parts of this analyzer’s 384 kHz check have passed" in title, title
            # (its reason in view under the bar, one sentence, the way to the check beside it: the fix round)
            why = [html.unescape(x) for x in re.findall(r'<div class="hint fact"[^>]*>([^<]*)</div>', h)]      # (a fact: the rate in use is another, tests/test_ui_rules_pattern.py)
            assert [x for x in why if "384 kHz" in x] == [f"{CHOICE} is greyed out: {words[0].lower() + words[1:]}. It becomes selectable once both parts of this analyzer’s 384 kHz check have passed."], (case, why)
            assert ('data-act="c384-go"' in h) is (case != "noAnalyzer"), case
    # chosen already: shown chosen, carrying what choosing it means as every choice does (pressed again it sends nothing:
    # tests/test_ui_rules_protection.py)
    on = _bar(window_js(tmp_path, DRAW % (json.dumps({"passed": CASES["passed"]}), 384000), ctl.state(), _schema(ctl, tmp_path))["passed"])[3]
    assert on[2] and on[4] == BODY


@pytest.mark.parametrize("case", [k for k in CASES if k != "passed"])
def test_where_the_switch_was_refused_the_choice_is_refused_alike(ctl, monkeypatch, case):
    available, words = CASES[case]
    st = dict(ctl.capture_384_state(), available=available, case=case, words=words)
    monkeypatch.setattr(ctl, "capture_384_state", lambda: dict(st))
    for body in ({"analyzer": {"capture384": "On"}}, BODY):          # the switch's own write, then the choice's
        with pytest.raises(ApiError) as e:
            ctl.patch_settings(body)
        assert e.value.code == "not_available" and e.value.status == 409 and e.value.extra.get("case") == case
    a = ctl.get_settings()["analyzer"]
    assert a["rate"] != 384000 and a["capture384"] == "Off" and ctl.qa.sample_rate != 384000


def test_once_passed_the_choice_writes_what_the_switch_did_and_the_analyzer_still_never_plays_there(ctl):
    _pass_both(ctl)
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    ctl.patch_settings(BODY)                                           # the choice, as the window sends it
    a = ctl.get_settings()["analyzer"]
    assert a["rate"] == 384000 and a["capture384"] == "On"
    assert ctl.qa.sample_rate == 384000 and ctl.qa.capture_only
    confirm(ctl)
    with pytest.raises(ApiError) as e:                                 # the play path, as it was: refused at this rate
        ctl.run("thd")
    assert e.value.code == "capture_only"
    assert ctl.qa.transport.voiced_at_384 == 0
    ctl.patch_settings({"analyzer": {"rate": 192000}})                 # another choice: the analyzer plays again there
    assert ctl.qa.sample_rate == 192000 and not ctl.qa.capture_only


def test_the_rate_alone_never_turns_384_capture_on_and_undo_redo_and_put_back_send_both(ctl):
    _pass_both(ctl)
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    # the refusal as it was: 384 kHz asked by its rate alone, with 384 kHz capture Off, even on a checked analyzer
    with pytest.raises(ApiError):
        ctl.patch_settings({"analyzer": {"rate": 384000}})
    a = ctl.get_settings()["analyzer"]
    assert a["rate"] != 384000 and a["capture384"] == "Off"
    ctl.patch_settings(dict(BODY, noise={"fft": 16384}))               # the choice sends both
    confirm(ctl)
    assert ctl.wait_job(ctl.run("noise")["id"], 60)["state"] == "done"      # a run made at 384 kHz (it only listens)
    # going down, the rate alone turns 384 kHz capture Off with it
    ctl.patch_settings({"analyzer": {"rate": 192000}})
    a = ctl.get_settings()["analyzer"]
    assert a["rate"] == 192000 and a["capture384"] == "Off"
    # Undo back to 384 kHz sends both; Redo down turns it Off again
    ctl.undo()
    a = ctl.get_settings()["analyzer"]
    assert a["rate"] == 384000 and a["capture384"] == "On" and ctl.qa.sample_rate == 384000
    ctl.redo()
    a = ctl.get_settings()["analyzer"]
    assert a["rate"] == 192000 and a["capture384"] == "Off"
    # Put back the run's rate (its row's Undo) sends both too
    ctl.revert("noise", group="analyzer", key="rate")
    a = ctl.get_settings()["analyzer"]
    assert a["rate"] == 384000 and a["capture384"] == "On" and ctl.qa.sample_rate == 384000
