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
        assert s["prefs"] == {"openLastAtStart": False, "followRuns": True, "resultLayout": "ledger"} and s["rev"] > before      # (a window follows)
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
        assert c.state()["prefs"] == {"openLastAtStart": False, "followRuns": True, "resultLayout": "ledger"}        # nothing of the refused request
    finally:
        stop()


def test_a_stored_layout_this_version_does_not_know_is_read_as_the_default(tmp_path):
    st = Store(tmp_path / "data", config_dir=tmp_path / "config")
    st.set_prefs({"resultLayout": "ledger", "followRuns": False})
    kept = [p for p in (tmp_path / "config").iterdir() if p.is_file() and '"ledger"' in p.read_text(encoding="utf-8")]
    assert len(kept) == 1, kept
    kept[0].write_text(kept[0].read_text(encoding="utf-8").replace('"ledger"', '"matrix"'), encoding="utf-8")
    assert Store(tmp_path / "data", config_dir=tmp_path / "config").prefs() == {"openLastAtStart": False, "followRuns": False, "resultLayout": "columns"}


def test_the_choice_has_its_names_on_the_list_and_its_topic_in_the_guide():
    terms = json.loads((ROOT / "app/ui/terms.json").read_text(encoding="utf-8"))["terms"]
    have = {(e["kind"], e["name"], e.get("value")) for e in terms if e["status"] == "decided"}
    assert {("setting", "Result layout", None), ("choice", "Stacked columns", "columns"), ("choice", "Ledger", "ledger")} <= have
    topic = json.loads((ROOT / "app/ui/help.json").read_text(encoding="utf-8"))["topics"]["result_layout"]
    assert topic["title"] == "Result layout" and "Stacked columns" in topic["paras"][0] and "Ledger" in topic["paras"][0]
