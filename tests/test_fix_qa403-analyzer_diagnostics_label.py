"""[design F10 step 1, 5]: the pairing of a unit's random export label and its serial number is kept only on the
owner's machine. The diagnostics bundle, made to be sent to someone helping, holds neither: anyone with both could
name the analyzer behind a WAV shared without its serial, and the serial goes out only when the owner asks.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import time
import zipfile
from pathlib import Path

import pytest

from app.controller import Controller
from app.store import Store

SERIAL = "FAKE_0001"                          # the simulated analyzer's


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Export")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


def _run(c):
    c.patch_settings({"thd": {"fft": 8192, "avg": 2, "level": -6.0}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    job = c.run("thd")
    end = time.monotonic() + 30
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            assert j["state"] == "done", j
            return j["runIds"][0]
        time.sleep(0.01)
    raise AssertionError(c.job_info(job["id"]))


def test_the_diagnostics_bundle_holds_neither_the_serial_nor_the_units_export_label(ctl):
    rid = _run(ctl)
    out = ctl.export_run_audio(rid)                         # the default export: the label, no serial
    label = out["unitLabel"]
    assert label and SERIAL.encode() not in Path(out["path"]).read_bytes()
    bundle = ctl.diagnostics_bundle()
    with zipfile.ZipFile(bundle["path"]) as z:
        members = {n: z.read(n) for n in z.namelist()}
    assert not any(SERIAL.encode() in b for b in members.values()), [n for n, b in members.items() if SERIAL.encode() in b]
    holding = [n for n, b in members.items() if label.encode() in b]
    assert holding == [], holding
