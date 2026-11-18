"""The API at its edges: what a refused call leaves behind, a report while another caller changes the project, the
relock measurement leaving the rest of the API free, the WAV's scale, the client's bodies and paths, values of the wrong
kind, a chunked body, and the alerts' kinds. Demo only (the simulated analyzer), never port 8403."""
import http.client
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("matplotlib")

from app import report as RP                                         # noqa: E402
from app.client import Client, ClientError                           # noqa: E402
from app.controller import ApiError, Controller                      # noqa: E402
from app.server import AppServer                                     # noqa: E402
from app.store import Store                                          # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BY = "the API edge tests"


def make(tmp_path, **fields):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    ctl.new_project("Project A", dict({"dut": "none"}, **fields))
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -20.0}})
    ctl.connect()
    confirm(ctl)
    return ctl


def confirm(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by=BY)


@pytest.fixture
def ctl(tmp_path):
    c = make(tmp_path)
    yield c
    c.shutdown()


@pytest.fixture
def app(tmp_path):
    ctl = make(tmp_path)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    yield Client(srv.url, srv.token), ctl, srv, tmp_path
    ctl.shutdown()
    srv.stop()


def thd_run(ctl):
    j = ctl.run("thd", show=False)
    j = ctl.wait_job(j["id"], 120)
    assert j["state"] == "done", j
    return j["runIds"]


def refused(f, *a, **kw):
    with pytest.raises(ApiError) as e:
        f(*a, **kw)
    return e.value.status, e.value.code


# -- api-1: a report holds its project open --------------------------------------------------------------------------------
def test_a_report_being_written_keeps_its_project_open_and_its_log_line(ctl, monkeypatch, tmp_path):
    ids = thd_run(ctl)
    pa = ctl.project_info()["path"]
    go, writing = threading.Event(), threading.Event()
    write = RP._write

    def slow(book, job, toc):
        if not book.dry:
            writing.set()
            assert go.wait(60)
        return write(book, job, toc)

    monkeypatch.setattr(RP, "_write", slow)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", RP.make_report(ctl, "pdf", run_ids=ids)))
    t.start()
    try:
        assert writing.wait(60)
        assert refused(ctl.close_project) == (409, "busy")
        assert refused(ctl.new_project, "Project B", {"dut": "none"}) == (409, "busy")
        assert refused(ctl.save_project_as, "Copy of A") == (409, "busy")
        assert sorted(os.listdir(tmp_path / "data")) == ["Project A.qa403"]       # nothing made by a refused call
    finally:
        go.set()
        t.join(120)
    assert Path(out["r"]["files"][0]).name == "report.pdf"
    assert ctl.project_info()["path"] == pa
    assert ctl.log()[-1]["text"] == "Report: report.pdf"
    ctl.close_project()                                # free again once it is written
    assert ctl.reports_writing == 0


# -- api-2: a refused Save As or import leaves nothing on disk -------------------------------------------------------------
def test_save_as_and_import_refused_while_a_job_waits_leave_nothing_behind(tmp_path):
    ctl = make(tmp_path, dut="device", load=8.0)
    try:
        ctl.patch_settings({"zout": {"load2": 4.0, "pts": "1", "fft": 8192}})
        job = ctl.run("zout")
        for _ in range(100):
            if ctl.wait_job(job["id"], 1)["state"] == "waiting":
                break
        assert ctl.job.state == "waiting"
        zipped = tmp_path / "exp.zip"
        ctl.export_project(str(zipped))
        before = sorted(os.listdir(tmp_path / "data"))
        assert refused(ctl.save_project_as, "Copy while busy") == (409, "busy")
        assert refused(ctl.import_project, str(zipped)) == (409, "busy")
        assert sorted(os.listdir(tmp_path / "data")) == before
        ctl.cancel_job(job["id"])
        ctl.wait_job(job["id"], 30)
        assert ctl.save_project_as("Copy while busy")["name"] == "Copy while busy"     # the name was never taken
    finally:
        ctl.shutdown()


# -- api-3: what 1.0 in a run's WAV stands for -----------------------------------------------------------------------------
def test_a_runs_wav_is_volts_at_the_device_as_the_docs_say(ctl):
    ctl.patch_settings({"path": {"extL": -20.0, "extR": -20.0}, "thd": {"level": -20.0, "range": 6}})
    confirm(ctl)
    rid = thd_run(ctl)[0]
    wav, _ = ctl.run_audio(rid)
    i = 12
    while wav[i:i + 4] != b"data":
        i += 8 + int.from_bytes(wav[i + 4:i + 8], "little")
    n = int.from_bytes(wav[i + 4:i + 8], "little")
    x = np.frombuffer(wav[i + 8:i + 8 + n], dtype="<f4").reshape(-1, 2)[:, 0].astype(float)
    rms_db = 20 * math.log10(np.sqrt(np.mean(x ** 2)))
    assert rms_db == pytest.approx(0.0, abs=0.5)       # -20 dBV at the analyzer, 0 dBV at the device behind the probe
    doc = (ROOT / "docs" / "api.md").read_text()
    assert "1.0 for 1 V at the analyzer's input" not in doc
    assert "run's rate, 1.0 for 1 V at the device" in doc


# -- api-4: the relock leaves the API free, and Outputs off stops it -------------------------------------------------------
def test_the_relock_leaves_the_api_free_and_outputs_off_stops_it(ctl, monkeypatch):
    monkeypatch.setattr(ctl, "connect", lambda **kw: None)            # the simulated analyzer stays: never a real one
    ctl.settings["analyzer"]["demo"] = False
    ctl.RELOCK_STEADY_N, ctl.RELOCK_READ_S, ctl.RELOCK_MAX_S = 10_000, 0.05, 20.0      # never steady: it reads until stopped
    reading = threading.Event()
    rec = ctl.qa.record

    def record(*a, **kw):
        reading.set()
        return rec(*a, **kw)

    monkeypatch.setattr(ctl.qa, "record", record)
    out = {}

    def relock():
        try:
            out["r"] = ctl.measure_relock(by=BY)
        except ApiError as e:
            out["e"] = (e.status, e.code)

    t = threading.Thread(target=relock)
    t.start()
    assert reading.wait(20)
    answered = {}
    s = threading.Thread(target=lambda: answered.setdefault("status", ctl.status()))
    s.start()
    s.join(3)
    assert "status" in answered, "the API stalled while the relock was measured"
    assert refused(ctl.run, "thd") == (409, "busy")
    off = {}
    o = threading.Thread(target=lambda: off.setdefault("r", ctl.outputs_off()))
    o.start()
    o.join(3)
    assert "r" in off, "Outputs off didn't answer while the relock was measured"
    t.join(10)
    assert not t.is_alive() and out.get("e") == (409, "relock_stopped")
    assert "the relock measurement stopped" in ctl.log()[-1]["text"]
    assert ctl._relocking is None
    ctl.settings["analyzer"]["demo"] = True
    confirm(ctl)
    thd_run(ctl)                                                         # the analyzer free again
