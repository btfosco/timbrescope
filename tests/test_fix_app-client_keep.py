"""Client.analyse_run hands keep to the route as given, so the route's own check of it [design F10 step 1, 2] decides:
the text "false" is refused as the same value sent straight to the route is, never turned into consent to keep a new
run. And the command line's run-analyse passes every --set and --keep through to Client.analyse_run, and refuses a
malformed --set before anything is sent.

Demo mode only (the simulated analyzer), with its Store and config folder in the test's own temporary folder, behind
an AppServer on a free port, as tests/test_dac_api.py does."""
import json
import time

import pytest

from app import client as CL
from app.client import Client, ClientError
from app.controller import Controller
from app.server import AppServer
from app.store import Store


def _through(ctl, m):
    """Run m on the simulated analyzer and see it through: its run's id."""
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    j = ctl.run(m, show=False)
    end = time.monotonic() + 120
    while True:
        j = ctl.job_info(j["id"])
        if j["state"] == "waiting":
            ctl.continue_job(j["id"], by="the test")
        elif j["state"] in ("done", "failed", "cancelled"):
            break
        assert time.monotonic() < end, j
        time.sleep(0.02)
    assert j["state"] == "done", j
    return j["results"][-1]["runId"]


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    try:
        ctl.new_project("Keep as given")
        ctl.patch_settings({"session": {"dut": "none"}, "analyzer": {"settle": 0.1}})
        ctl.connect()
        rid = _through(ctl, "wave")
        yield Client(srv.url, srv.token), ctl, rid
    finally:
        ctl.shutdown()
        srv.stop()


def _ids(ctl):
    return [r["id"] for r in ctl.session.runs]


def test_the_text_false_is_refused_and_only_true_keeps(app):
    c, ctl, rid = app
    before = _ids(ctl)
    with pytest.raises(ClientError) as e:
        c.request("POST", f"/api/v1/runs/{rid}/analyse", {"keep": "false"})      # sent straight to the route
    assert (e.value.status, e.value.code) == (400, "bad_request")
    with pytest.raises(ClientError) as e:
        c.analyse_run(rid, keep="false", graph=False)                           # the same value through the client
    assert (e.value.status, e.value.code) == (400, "bad_request")
    assert _ids(ctl) == before
    out = c.analyse_run(rid, keep=False, graph=False)
    assert out["keptAs"] is None and _ids(ctl) == before
    out = c.analyse_run(rid, keep=True, graph=False)
    assert out["keptAs"] and _ids(ctl) == before + [out["keptAs"]]


class _Recorder:
    calls = []

    def analyse_run(self, rid, settings=None, keep=False, graph=True):
        self.calls.append((rid, settings, keep, graph))
        return {"runId": rid}


@pytest.fixture
def recorder(monkeypatch):
    _Recorder.calls = []
    monkeypatch.setattr(CL, "Client", _Recorder)
    return _Recorder.calls


def test_the_command_line_passes_every_set_and_keep_through(recorder, capsys):
    assert CL.main(["run-analyse", "r0007", "--set", "thd.win=Hann", "--set", "thd.fft=8192",
                    "--set", "noise.weight=\"A\"", "--keep"]) == 0
    assert recorder == [("r0007", {"thd": {"win": "Hann", "fft": 8192}, "noise": {"weight": "A"}}, True, False)]
    assert json.loads(capsys.readouterr().out) == {"runId": "r0007"}


def test_the_command_line_without_keep_or_set_sends_neither(recorder, capsys):
    assert CL.main(["run-analyse", "r0007"]) == 0
    assert recorder == [("r0007", {}, False, False)]


@pytest.mark.parametrize("bad", ["thd.win", "thdwin=Hann", ".win=Hann", "thd.=Hann"])
def test_the_command_line_refuses_a_malformed_set_before_sending(recorder, capsys, bad):
    with pytest.raises(SystemExit) as e:
        CL.main(["run-analyse", "r0007", "--set", "thd.fft=8192", "--set", bad, "--keep"])
    assert e.value.code == 2
    assert "group.key=value" in capsys.readouterr().err and recorder == []
