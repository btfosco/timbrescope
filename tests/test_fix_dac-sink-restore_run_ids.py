"""A run kept from a re-analysis is a new run [design F10 step 1, 2]: every keep that succeeds has its own id, its own
recording and its own entry in the index, whoever else keeps runs in the same project at the time (the app, the
command line, a second command line, a request that began before the project was opened again). Nothing already kept
is ever written over. Everything runs in demo mode in the test's own temporary folders; the holding of a project is
the program's own arrangement."""
import json
import os
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from app import reanalyse as RA
from app import store as SR
from app.controller import ApiError, Controller
from app.store import Store
from conftest import run_native_dir  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _through(c, m):
    j = c.run(m, show=False)
    end = time.monotonic() + 120
    while True:
        j = c.job_info(j["id"])
        if j["state"] == "waiting":
            c.continue_job(j["id"], by="the test")
        elif j["state"] in ("done", "failed", "cancelled"):
            break
        assert time.monotonic() < end, j
        time.sleep(0.02)
    assert j["state"] == "done", j
    return j["results"][-1]["runId"]


@pytest.fixture(scope="module")
def kept(tmp_path_factory):
    """A project holding one short Noise run, closed."""
    tmp = tmp_path_factory.mktemp("runids")
    c = Controller(Store(tmp / "projects", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("Run ids")
        c.connect()
        c.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0},
                          "session": {"dut": "none"}, "path": {"mode": "Balanced"}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        rid = _through(c, "noise")
        path = c.session.path
        c.close_project()
    finally:
        c.shutdown()
    return {"path": path, "rid": rid}


@pytest.fixture
def folder(kept, tmp_path):
    f = tmp_path / "Copy.qa403"
    shutil.copytree(kept["path"], f)
    return f


def _env(home):
    return dict(os.environ, PYTHONPATH=str(ROOT), HOME=str(home), TIMBRESCOPE_NATIVE_DIR=run_native_dir())


def _files(folder, rid):
    return {ext: (folder / "runs" / f"{rid}.{ext}").read_bytes() for ext in ("json", "npz")}


def _all_distinct_and_listed(folder, kept_ids, before):
    """Every id kept is distinct, its files are those written for it (as `before` captured them), and the index lists
    it."""
    assert len(set(kept_ids)) == len(kept_ids), kept_ids
    listed = [r["id"] for r in SR.read_project(folder).runs]
    for rid in kept_ids:
        assert rid in listed, (rid, listed)
        if rid in before:
            assert _files(folder, rid) == before[rid], rid


def test_two_staggered_command_line_keeps_get_two_ids(kept, folder, tmp_path, monkeypatch):
    # The first command reads the project; before it takes the hold, a second command keeps a run and lets go. The
    # first must then see that run, not keep its own over it.
    real = SR.read_project
    first = {}

    def read_then_other_keeps(path):
        sess = real(path)
        if not first:
            r = subprocess.run([sys.executable, "-m", "app.reanalyse", str(folder), kept["rid"], "--keep", "--json"],
                               capture_output=True, text=True, env=_env(tmp_path), cwd=str(tmp_path), timeout=120)
            assert r.returncode == 0, r.stderr
            first["id"] = json.loads(r.stdout)["keptAs"]
            first["files"] = _files(folder, first["id"])
        return sess
    monkeypatch.setattr(SR, "read_project", read_then_other_keeps)
    assert RA.main([str(folder), kept["rid"], "--keep", "--json"]) == 0
    monkeypatch.setattr(SR, "read_project", real)
    listed = [r["id"] for r in SR.read_project(folder).runs]
    second = listed[-1]
    _all_distinct_and_listed(folder, [first["id"], second], {first["id"]: first["files"]})


HOLDER = textwrap.dedent("""
    import sys
    import numpy as np
    from app import store as SR
    from app.engine import Raw
    sess = SR.read_project(sys.argv[1])
    assert sess.hold()
    sess.data = SR.read_project(sys.argv[1]).data              # read again under the hold, as a keep does
    print("held", flush=True)
    sys.stdin.readline()
    info = sess.add_run("noise", sess.data["settings"], Raw("noise", 48000, {"L": np.ones(8)}, {}),
                        {"summary": "kept by the command"}, None)
    print(info["id"], flush=True)
    sess.release()
""")


def test_the_app_does_not_open_a_project_a_command_holds_and_keep_beside_it(kept, folder, tmp_path):
    child = subprocess.Popen([sys.executable, "-c", HOLDER, str(folder)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(tmp_path))
    ids, files = [], {}
    try:
        assert child.stdout.readline().strip() == "held", child.stderr.read()
        store = Store(tmp_path / "projects", config_dir=tmp_path / "config")
        try:
            sess = store.open_project(folder)
        except SR.SessionUnreadable as e:              # refused while the command holds it
            assert "in use" in str(e) or "open in" in str(e)
            sess = None
        if sess is not None:
            info = RA.analyse_again(sess, kept["rid"], keep=True)
            ids.append(info["keptAs"])
            files[info["keptAs"]] = _files(folder, info["keptAs"])
            sess.release()
        child.stdin.write("go\n")
        child.stdin.flush()
        line = child.stdout.readline().strip()
        assert line.startswith("r"), child.stderr.read()
        ids.append(line)
        files.setdefault(line, _files(folder, line))
        child.wait(30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
        child.stdin.close()
        child.stderr.close()
    _all_distinct_and_listed(folder, ids, files)
    # once the command let go, the app opens it and sees the command's run
    sess = Store(tmp_path / "projects", config_dir=tmp_path / "config").open_project(folder)
    try:
        assert ids[-1] in [r["id"] for r in sess.runs]
    finally:
        sess.release()


def test_the_app_reads_the_index_again_once_it_holds_the_project(kept, folder, tmp_path, monkeypatch):
    # A command keeps a run and lets go between the app's reading of the project and its taking the hold.
    real = SR.read_project
    other = {}

    def read_then_other_keeps(path):
        sess = real(path)
        if not other:
            r = subprocess.run([sys.executable, "-m", "app.reanalyse", str(folder), kept["rid"], "--keep", "--json"],
                               capture_output=True, text=True, env=_env(tmp_path), cwd=str(tmp_path), timeout=120)
            assert r.returncode == 0, r.stderr
            other["id"] = json.loads(r.stdout)["keptAs"]
            other["files"] = _files(folder, other["id"])
        return sess
    monkeypatch.setattr(SR, "read_project", read_then_other_keeps)
    sess = Store(tmp_path / "projects", config_dir=tmp_path / "config").open_project(folder)
    monkeypatch.setattr(SR, "read_project", real)
    try:
        assert other["id"] in [r["id"] for r in sess.runs]
        mine = RA.analyse_again(sess, kept["rid"], keep=True)["keptAs"]
    finally:
        sess.release()
    _all_distinct_and_listed(folder, [other["id"], mine], {other["id"]: other["files"]})


def test_a_keep_begun_before_the_project_was_opened_again_is_refused(kept, folder, tmp_path, monkeypatch):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        c.open_project(str(folder))
        real = RA.analyse_capture
        inner = {}

        def paused(*a, **kw):
            if not inner:
                inner["busy"] = True
                # while this request analyses, the folder is opened again and a run kept through the new session
                c.open_project(str(folder))
                out = RA.for_app(c, kept["rid"], {"keep": True})
                inner["id"] = out["keptAs"]
                inner["files"] = _files(folder, out["keptAs"])
            return real(*a, **kw)
        monkeypatch.setattr(RA, "analyse_capture", paused)
        with pytest.raises(ApiError) as e:
            RA.for_app(c, kept["rid"], {"keep": True})
        assert e.value.status == 409
        assert _files(folder, inner["id"]) == inner["files"]
        assert [r["id"] for r in SR.read_project(folder).runs].count(inner["id"]) == 1
        assert [r["id"] for r in c.session.runs].count(inner["id"]) == 1
    finally:
        c.shutdown()
