"""The project's and the runs' archives (POST /api/v1/project/export, /runs/export) say whether they carry the
analyzer's serial number: `serial` true (the default) keeps it as the project records it, a full copy; false leaves it
out of every file the archive carries, the run records and the captures' notes (JSON and NPZ alike), the project's
logs and the runs' list, and leaves out a file that would still hold it (the program's own rule, as the diagnostics
bundle's [design F10 step 1, 5]).

Demo mode only: a Controller over the simulated analyzer, whose runs record its serial as a unit's would; nothing
outside the test's own temporary folder."""
import io
import json
import time
import zipfile

import numpy as np
import pytest

from app.controller import ApiError, Controller
from app.store import SHARED_SERIAL, Store

OLD = "QA4ZZOLDUNIT77"


@pytest.fixture
def made(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Serials")
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j = c.run("wave", show=False)
    end = time.monotonic() + 60
    while c.job_info(j["id"])["state"] not in ("done", "failed", "cancelled"):
        assert time.monotonic() < end
        time.sleep(0.02)
    rid = c.job_info(j["id"])["results"][-1]["runId"]
    serial = c.run_record(rid)["analyzer"]["serial"]
    assert serial
    with c.lock:
        c._log("analyzer", f"Connected: QA403 {OLD} at 48 kHz")         # as the program says a unit's connection
        c.session.save()
    rep = c.session.reports_dir() / "report.csv"
    rep.write_text(f"analyzer,QuantAsylum QA403 {serial}\n", encoding="utf-8")
    yield c, rid, serial, tmp_path
    c.shutdown()


def _members(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def _npz_meta(data):
    with np.load(io.BytesIO(data), allow_pickle=False) as z:
        return json.loads(str(z["__meta__"]))


def _held(files, serials):
    """The members holding a serial: as bytes, and in a capture's notes."""
    out = [n for n, b in files.items() if any(s.encode() in b for s in serials)]
    out += [n for n, b in files.items() if n.endswith(".npz") and any(s in json.dumps(_npz_meta(b)) for s in serials)]
    return sorted(set(out))


def test_declining_the_serial_leaves_it_out_of_the_project_archive(made):
    c, rid, serial, tmp = made
    out = c.export_project(str(tmp / "p.zip"), serial=False)
    assert out["serialIncluded"] is False
    files = _members(out["path"])
    assert _held(files, [serial, OLD]) == []
    npz = next(b for n, b in files.items() if n.endswith(f"runs/{rid}.npz"))
    assert _npz_meta(npz)["analyzer"]["serial"] == SHARED_SERIAL
    rec = json.loads(next(b for n, b in files.items() if n.endswith(f"runs/{rid}.json")))
    assert rec["analyzer"]["serial"] == SHARED_SERIAL and rec["results"] == c.run_record(rid)["results"]
    assert not any("/reports/" in n for n in files)
    log = json.loads(next(b for n, b in files.items() if n.endswith("project.json")))["log"]
    assert f"Connected: QA403 {SHARED_SERIAL} at 48 kHz" in [e["text"] for e in log]


def test_declining_the_serial_leaves_it_out_of_the_runs_archive(made):
    c, rid, serial, tmp = made
    out = c.export_runs([rid], str(tmp / "r.zip"), serial=False)
    assert out["serialIncluded"] is False
    files = _members(out["path"])
    assert _held(files, [serial]) == []
    assert _npz_meta(files[f"runs/{rid}.npz"])["analyzer"]["serial"] == SHARED_SERIAL
    assert json.loads(files[f"runs/{rid}.json"])["analyzer"]["serial"] == SHARED_SERIAL
    # still a runs archive another project imports
    c.new_project("Other")
    got = c.import_runs(out["path"])
    assert len(got["imported"]) == 1


def test_by_default_both_archives_are_full_copies_with_the_serial(made):
    c, rid, serial, tmp = made
    p = c.export_project(str(tmp / "p.zip"))
    r = c.export_runs([rid], str(tmp / "r.zip"), serial=True)
    assert p["serialIncluded"] is True and r["serialIncluded"] is True
    files = _members(p["path"])
    assert any(n.endswith(f"runs/{rid}.json") for n in _held(files, [serial]))
    assert any("/reports/" in n for n in files)
    assert _npz_meta(_members(r["path"])[f"runs/{rid}.npz"])["analyzer"]["serial"] == serial


@pytest.mark.parametrize("bad", ["no", 0, None, "false"])
def test_a_serial_that_isnt_true_or_false_is_refused(made, bad):
    c, rid, serial, tmp = made
    for call in (lambda: c.export_project(str(tmp / "p.zip"), serial=bad),
                 lambda: c.export_runs([rid], str(tmp / "r.zip"), serial=bad)):
        with pytest.raises(ApiError) as e:
            call()
        assert (e.value.status, e.value.code) == (400, "bad_request")
    assert not (tmp / "p.zip").exists() and not (tmp / "r.qa403runs.zip").exists() and not (tmp / "r.zip").exists()
