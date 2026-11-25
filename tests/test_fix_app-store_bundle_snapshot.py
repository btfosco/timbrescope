"""A diagnostics bundle describes one moment: the settings, alerts, logs, the project's index and the requests it
carries are those of the moment its runs were chosen, not what changed while the zip was being written (docs/api.md,
POST /api/v1/diagnostics/bundle; the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder. A run completed and a
request traced are simulated between the choice and the writing."""
import json
import zipfile

from app.controller import Controller
from app.store import Store


def test_the_bundle_is_one_moment_whatever_changes_while_it_is_written(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Bundle")
    c.connect()
    trace = {"inflight": {}, "done": [("12:00:00", "GET", "/api/v1/state", 0.01)]}
    real = c._bundle_scrubbed
    changed = []

    def scrubbed(text, serials):
        if not changed:                                  # writing has begun: things move on meanwhile
            changed.append(True)
            with c.lock:
                c.settings["thd"]["level"] = 3.25
                c.alerts["moved-on"] = 1
                c.app_log.append({"kind": "app", "text": "a later line"})
                c.session.data["runs"].append({"id": "r999", "meas": "thd"})      # a run kept meanwhile
            trace["done"].append(("12:00:01", "POST", "/api/v1/later", 0.02))
        return real(text, serials)
    c._bundle_scrubbed = scrubbed
    try:
        out = c.diagnostics_bundle(trace)
    finally:
        c.shutdown()
    with zipfile.ZipFile(out["path"]) as z:
        got = {n: z.read(n).decode("utf-8") for n in z.namelist()}
    assert json.loads(got["settings.json"])["thd"]["level"] != 3.25
    assert "moved-on" not in json.loads(got["alerts.json"])
    assert "a later line" not in got["app_log.json"]
    assert all(r["id"] != "r999" for r in json.loads(got["project.json"])["runs"])
    assert "/api/v1/later" not in got["requests.json"]
