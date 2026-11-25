"""An empty device id given to the client's dac_dismiss, or to the command line's dac-dismiss --device, is sent as the
empty id the route refuses (400 bad_request), not left out: left out means every record [design 4.1], so an empty
value must never dismiss them all.

Demo mode only (the simulated analyzer and simulated DAC), with its Store and config folder in the test's own
temporary folder, behind an AppServer on a free port, as tests/test_dac_api.py does."""
import json

import pytest

from app import client as CL
from app.client import Client, ClientError
from app.controller import Controller
from app.server import AppServer
from app.store import Store
from dac.sink import restore as RS
from dac.sink.simulated import STATE_FILE


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    c = Client(srv.url, srv.token)
    c.new_project("Dismiss with an empty id", dut="none")
    yield c, ctl, srv, tmp_path
    ctl.shutdown()
    srv.stop()


def _two_records(tmp):
    folder = tmp / "cfg" / "dac" / Controller.DAC_DEVICES
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for did, name in (("usb-gone", "A DAC not attached"), ("usb-other", "A DAC not attached either")):
        rec = RS.RestoreRecord(did, name, {"rate": 44100}, f"sim:{folder / STATE_FILE}", pid=999999)
        paths[did] = RS.record_path(folder, did)
        RS.atomic_write_json(paths[did], rec.to_json())
    return paths


def test_the_client_sends_an_empty_device_id_and_it_is_refused(app):
    c, ctl, srv, tmp = app
    paths = _two_records(tmp)
    assert {p["deviceId"] for p in c.dac()["restorePending"]} == {"usb-gone", "usb-other"}
    with pytest.raises(ClientError) as e:
        c.dac_dismiss("")
    assert (e.value.status, e.value.code) == (400, "bad_request")
    assert all(p.exists() for p in paths.values())
    assert {p["deviceId"] for p in c.dac()["restorePending"]} == {"usb-gone", "usb-other"}


def test_the_command_line_with_an_empty_device_is_refused(app, capsys, monkeypatch):
    c, ctl, srv, tmp = app
    paths = _two_records(tmp)
    monkeypatch.setattr(CL, "Client", lambda: Client(srv.url, srv.token))
    assert CL.main(["dac-dismiss", "--device", ""]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"]["status"] == 400 and out["error"]["code"] == "bad_request"
    assert all(p.exists() for p in paths.values())
    assert {p["deviceId"] for p in c.dac()["restorePending"]} == {"usb-gone", "usb-other"}
