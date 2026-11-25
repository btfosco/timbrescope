"""An archive made without the analyzer's serial (serial false on /project/export and /runs/export) carries it nowhere:
not where the program records it, and not where it was typed into the project's own words (the project's name, the
device's name, a capture's notes). Each file goes, with the serial put out of its text, so the archive imports and its
runs analyse as one made with the serial would (the program's own rule, as the diagnostics bundle's
[design F10 step 1, 5]).

Demo mode only: a Controller over the simulated analyzer; nothing outside the test's own temporary folder."""
import io
import json
import time
import zipfile

import numpy as np
import pytest

from app.controller import Controller
from app.store import SHARED_SERIAL, Store, read_capture


def _wait(c, j):
    end = time.monotonic() + 60
    while c.job_info(j["id"])["state"] not in ("done", "failed", "cancelled"):
        assert time.monotonic() < end
        time.sleep(0.02)
    assert c.job_info(j["id"])["state"] == "done"
    return c.job_info(j["id"])["results"][-1]["runId"]


@pytest.fixture
def made(tmp_path):
    """A project whose own words hold the analyzer's serial: its name and the device's, as someone might type them."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Probe")
    c.connect()
    serial = c.qa.info.serial
    assert serial and len(serial) >= 4
    c.new_project(f"Bench {serial}", fields={"device": f"Loopback through QA403 {serial}"})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    rid = _wait(c, c.run("wave", show=False))
    assert c.run_record(rid)["analyzer"]["serial"] == serial
    yield c, rid, serial, tmp_path
    c.shutdown()


def _members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def _npz_meta(data):
    with np.load(io.BytesIO(data), allow_pickle=False) as z:
        return json.loads(str(z["__meta__"]))


def _held(files, serial):
    out = [n for n, b in files.items() if serial.encode() in b]
    out += [n for n, b in files.items() if n.endswith(".npz") and serial in json.dumps(_npz_meta(b))]
    return sorted(set(out))


def test_the_runs_list_of_a_runs_archive_holds_no_serial(made):
    c, rid, serial, tmp = made
    files = _members(c.export_runs([rid], str(tmp / "r.zip"), serial=False)["path"])
    assert _held(files, serial) == []
    shown = json.loads(files["runs.json"])
    assert shown["from"] == f"Bench {SHARED_SERIAL}"
    assert shown["runs"][0]["device"] == f"Loopback through QA403 {SHARED_SERIAL}"


def test_a_run_record_whose_words_hold_the_serial_still_goes_and_imports(made):
    c, rid, serial, tmp = made
    path = c.export_runs([rid], str(tmp / "r.zip"), serial=False)["path"]
    files = _members(path)
    rec = json.loads(files[f"runs/{rid}.json"])          # not left out: the run must import
    assert rec["settings"]["session"]["device"] == f"Loopback through QA403 {SHARED_SERIAL}"
    assert rec["results"] == c.run_record(rid)["results"]
    c.new_project("Other")
    got = c.import_runs(path)
    assert len(got["imported"]) == 1


def test_a_project_archive_whose_project_file_holds_the_serial_still_imports(made):
    c, rid, serial, tmp = made
    files = _members(c.export_project(str(tmp / "p.zip"), serial=False)["path"])
    assert _held(files, serial) == []
    proj = next((n for n in files if n.endswith("/project.json")), None)
    assert proj is not None                              # the project's index goes: without it nothing imports
    assert any(n.endswith(f"runs/{rid}.json") for n in files)
    assert json.loads(files[proj])["settings"]["session"]["name"] == f"Bench {SHARED_SERIAL}"
    info = c.import_project(str(tmp / "p.zip"), folder=str(tmp / "imported"))
    assert [r["id"] for r in c.session.runs] == [rid]
    assert info


def test_a_capture_whose_notes_hold_the_serial_in_its_words_is_put_out(made):
    c, rid, serial, tmp = made
    kept = c.session.path / "runs" / f"{rid}.npz"
    raw = read_capture(kept)
    meta = dict(raw.meta, header={"file": f"Sweep made on {serial}.wav"})
    np.savez_compressed(kept, __meta__=np.array(json.dumps(meta)), __fs__=np.array(raw.fs),
                        __meas__=np.array(raw.meas), **raw.arrays)
    for out in (c.export_runs([rid], str(tmp / "r.zip"), serial=False)["path"],
                c.export_project(str(tmp / "p.zip"), serial=False)["path"]):
        files = _members(out)
        npz = next((b for n, b in files.items() if n.endswith(f"runs/{rid}.npz")), None)
        assert npz is not None
        assert serial not in json.dumps(_npz_meta(npz))
        assert _npz_meta(npz)["header"]["file"] == f"Sweep made on {SHARED_SERIAL}.wav"
        with np.load(io.BytesIO(npz), allow_pickle=False) as z:  # every signal as it was
            for k, v in raw.arrays.items():
                assert np.array_equal(z[k], v)
