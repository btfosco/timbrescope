"""GET /api/v1/runs/{id}/audio.wav ?normalise=: the file says its scale [design F10 step 1, 5], so the query is read as
strictly as its POST sibling's normalise and the same route's ?serial=: 1 or true (any case) normalises, 0 or false
(any case) or left out keeps 1.0 = 1 V, and anything else (False read as a yes before, no, off, yes, 2) is refused,
400 bad_query, rather than guessed at.

A demo Controller over the simulated analyzer, served on a free port of the loopback, its Store in the test's own
temporary folder."""
import time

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


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("served")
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


def _volts_at_one(c, rid, value):
    wav = c.request("GET", f"/api/v1/runs/{rid}/audio.wav", query={"normalise": value}, raw=True)
    return XP.volts_at_one(XP.read_wav(wav)[2]["ICMT"])


@pytest.mark.parametrize("no", ["False", "FALSE", "false", "0"])
def test_a_no_in_any_case_keeps_the_volts(served, no):
    ctl, c, rid = served
    assert _volts_at_one(c, rid, no) == 1.0


@pytest.mark.parametrize("yes", ["1", "true", "True", "TRUE"])
def test_a_yes_in_any_case_normalises(served, yes):
    ctl, c, rid = served
    assert _volts_at_one(c, rid, yes) != 1.0


@pytest.mark.parametrize("bad", ["no", "off", "yes", "on", "2", " 1", "true "])
def test_any_other_value_is_refused(served, bad):
    ctl, c, rid = served
    with pytest.raises(ClientError) as e:
        c.request("GET", f"/api/v1/runs/{rid}/audio.wav", query={"normalise": bad}, raw=True)
    assert e.value.status == 400 and e.value.code == "bad_query" and "normalise" in str(e.value)


def test_left_out_keeps_the_volts_and_the_post_still_refuses_a_string(served, tmp_path):
    ctl, c, rid = served
    wav = c.request("GET", f"/api/v1/runs/{rid}/audio.wav", raw=True)
    assert XP.volts_at_one(XP.read_wav(wav)[2]["ICMT"]) == 1.0
    with pytest.raises(ClientError) as e:
        c.request("POST", f"/api/v1/runs/{rid}/audio", {"path": str(tmp_path / "x.wav"), "normalise": "false"})
    assert e.value.status == 400 and e.value.code == "bad_request"
    assert not (tmp_path / "x.wav").exists()
