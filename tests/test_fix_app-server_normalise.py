"""POST /api/v1/runs/{id}/audio: normalise, when given, is a JSON true or false [design F10 step 1, 5]: the export says its
scale. A string "false" or "0", or a number, is refused (400 bad_request) and writes nothing, never read as a yes that
would turn the volts scale into a normalised one; false, or normalise left out, keeps 1.0 = 1 V.

A demo Controller over the simulated analyzer, served on a free port of the loopback, its Store in the test's own
temporary folder."""
import time
from pathlib import Path

import pytest

from app import export as XP
from app.client import Client, ClientError
from app.controller import Controller
from app.server import AppServer
from app.store import Store


def _finish(c, job, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            assert j["state"] == "done", j
            return j
        time.sleep(0.01)
    raise AssertionError(f"job never finished: {c.job_info(job['id'])}")


@pytest.fixture
def served(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Export")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.patch_settings({"thd": {"fft": 8192, "avg": 2, "level": -6.0, "snr": "Measured"}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    rid = _finish(c, c.run("thd"))["runIds"][0]
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    try:
        yield c, Client(srv.url, srv.token), rid
    finally:
        srv.stop()
        c.shutdown()


@pytest.mark.parametrize("bad", ["false", "0", "true", 0, 1, [], {}])
def test_a_normalise_that_is_not_true_or_false_is_refused_and_writes_nothing(served, tmp_path, bad):
    ctl, c, rid = served
    out = tmp_path / "out" / "x.wav"
    out.parent.mkdir()
    with pytest.raises(ClientError) as e:
        c.request("POST", f"/api/v1/runs/{rid}/audio", {"path": str(out), "normalise": bad})
    assert e.value.status == 400 and e.value.code == "bad_request" and "normalise" in str(e.value)
    assert list(out.parent.iterdir()) == []


def test_normalise_false_or_left_out_keeps_the_volts_and_true_normalises(served, tmp_path):
    ctl, c, rid = served
    for name, body in (("f", {"normalise": False}), ("n", {"normalise": None}), ("o", {})):
        got = c.request("POST", f"/api/v1/runs/{rid}/audio", dict(body, path=str(tmp_path / f"{name}.wav")))
        assert got["voltsAtOne"] == 1.0
        assert XP.volts_at_one(XP.read_wav(Path(got["path"]).read_bytes())[2]["ICMT"]) == 1.0
    loud = c.request("POST", f"/api/v1/runs/{rid}/audio", {"path": str(tmp_path / "t.wav"), "normalise": True})
    assert loud["voltsAtOne"] == pytest.approx(loud["peakV"], rel=1e-5) and loud["voltsAtOne"] != 1.0
