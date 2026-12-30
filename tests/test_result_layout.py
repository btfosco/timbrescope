"""Result layout (docs/ui-rules.md, rule 1): the preference `resultLayout` of the app, "columns" (Stacked columns, the default) or "ledger"."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.client import Client, ClientError  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402


def started(tmp):
    """The app on the folders under `tmp`, as one start of it: (client, stop)."""
    ctl = Controller(Store(tmp / "data", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp / "api.json").start()

    def stop():
        ctl.shutdown()
        srv.stop()
    return Client(api_file=tmp / "api.json"), stop


def test_the_result_layout_is_in_the_state_is_set_over_the_api_and_holds_after_a_restart(tmp_path):
    c, stop = started(tmp_path)
    try:
        assert c.state()["prefs"]["resultLayout"] == "columns"                       # Stacked columns unless chosen otherwise
        before = c.state()["rev"]
        assert c.set_prefs(resultLayout="ledger")["resultLayout"] == "ledger"
        s = c.state()
        assert s["prefs"] == {"openLastAtStart": False, "followRuns": True, "resultLayout": "ledger", "checkForRelease": True} and s["rev"] > before      # (a window follows)
        c.new_project("Layout", dut="none")                                          # the app's, not a project's
        assert c.state()["prefs"]["resultLayout"] == "ledger"
    finally:
        stop()
    c, stop = started(tmp_path)
    try:
        assert c.state()["prefs"]["resultLayout"] == "ledger"
        assert c.set_prefs(resultLayout="columns")["resultLayout"] == "columns"
    finally:
        stop()


@pytest.mark.parametrize("value", ("rows", "Ledger", "", True, None, 1, ["ledger"]))
def test_an_unknown_layout_is_refused_as_any_bad_value_and_the_one_in_force_stays(tmp_path, value):
    c, stop = started(tmp_path)
    try:
        c.set_prefs(resultLayout="ledger")
        with pytest.raises(ClientError) as e:
            c.set_prefs(resultLayout=value, followRuns=False)
        assert e.value.status == 400 and e.value.code == "bad_request" and "resultLayout" in str(e.value)
        if isinstance(value, str):
            assert "'columns', 'ledger'" in str(e.value), str(e.value)
        assert c.state()["prefs"] == {"openLastAtStart": False, "followRuns": True, "resultLayout": "ledger", "checkForRelease": True}        # nothing of the refused request
    finally:
        stop()


def test_a_stored_layout_this_version_does_not_know_is_read_as_the_default(tmp_path):
    st = Store(tmp_path / "data", config_dir=tmp_path / "config")
    st.set_prefs({"resultLayout": "ledger", "followRuns": False})
    kept = [p for p in (tmp_path / "config").iterdir() if p.is_file() and '"ledger"' in p.read_text(encoding="utf-8")]
    assert len(kept) == 1, kept
    kept[0].write_text(kept[0].read_text(encoding="utf-8").replace('"ledger"', '"matrix"'), encoding="utf-8")
    assert Store(tmp_path / "data", config_dir=tmp_path / "config").prefs() == {"openLastAtStart": False, "followRuns": False, "resultLayout": "columns", "checkForRelease": True}


def test_the_choice_has_its_names_on_the_list_and_its_topic_in_the_guide():
    terms = json.loads((ROOT / "app/ui/terms.json").read_text(encoding="utf-8"))["terms"]
    have = {(e["kind"], e["name"], e.get("value")) for e in terms if e["status"] == "decided"}
    assert {("setting", "Result layout", None), ("choice", "Stacked columns", "columns"), ("choice", "Ledger", "ledger")} <= have
    topic = json.loads((ROOT / "app/ui/help.json").read_text(encoding="utf-8"))["topics"]["result_layout"]
    assert topic["title"] == "Result layout" and "Stacked columns" in topic["paras"][0] and "Ledger" in topic["paras"][0]
    assert "its own row" in topic["paras"][0] and "every measurement page" in topic["paras"][1]
    assert all(w in topic["paras"][2] for w in ("in continuous mode and before the first run", "distortion in dB and percent", "the supplementary live cards"))


def _cards(p):
    return [f["id"] for f in sorted(p["figures"], key=lambda f: f["order"]) if f["card"]]


def test_level_and_distortion_has_its_cards_before_a_run_live_held_and_kept(tmp_path):
    """One selection of cards for the four: `planned` before the first run, `present` with each live result and with the run kept from it."""
    import time
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Cards", {"dut": "none"})
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "avg": 1}})
        ctl.connect()
        before = ctl.results("thd")
        plan = before["planned"]
        assert before["runId"] is None and plan["source"] == "analogue" and plan["views"] == [] and plan["measurement"] == "thd"
        assert all(f["name"] and f["tile"] for f in plan["figures"])
        assert not ctl.results("noise").get("planned") and not ctl.results("fr").get("planned")              # (nothing is shown there before a run)
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        ctl.live_start("thd")
        end, live = time.monotonic() + 60, None
        while live is None and time.monotonic() < end:
            live = ctl.live_latest(0)
            time.sleep(0.01)
        assert "present" in live, "a live result with no presentation"
        info = ctl.live_keep()
        ctl.live_stop()
        held = ctl.live_latest(0)
        kept = ctl.results("thd")
        assert kept["runId"] == info["id"] and not kept.get("planned")
        assert _cards(live["present"]) == _cards(held["present"]) == _cards(kept["present"]) and len(_cards(live["present"])) >= 6
        assert set(_cards(plan)) == {f["id"] for f in PR_cards(kept)}, (_cards(plan), _cards(kept["present"]))
        a, b = ({f["id"]: (f["name"], sorted(f["per"])) for f in x["present"]["figures"] if f["card"]} for x in (live, kept))
        assert a == b
    finally:
        ctl.shutdown()


def PR_cards(got):
    """The cards of a run's presentation, and those it names as not measured (`missing`)."""
    p = got["present"]
    miss = {x["id"] for x in p.get("missing") or []}
    return [f for f in p["figures"] if f["card"] or f["id"] in miss]
