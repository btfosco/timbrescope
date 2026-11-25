"""The Generator's file left out of an archive made to be shared wherever it is a path on this computer [design 12.2],
by the same rule as a setup written out to share (Controller._local_file): "~name/..." of an account this computer
hasn't neither stops the archive nor goes out, and a Windows share path ("\\\\server\\share\\...") does not go out.
A Store in the test's own temporary folder; no analyzer."""
import zipfile

import numpy as np
import pytest

from app import settings as ST
from app.controller import Controller
from app.engine import Raw
from app.store import Store, _local_path, _shared_json

NO_ACCOUNT = "~zqnoaccount7f3a/Music/sweep.wav"       # a home folder of an account this computer hasn't
SHARE = "\\\\nas\\zqperson7f3a\\sweep.wav"


def _project(tmp_path, gen_file):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    (tmp_path / "out").mkdir()
    s = ST.defaults()
    s["gen"] = dict(s.get("gen") or {}, file=gen_file)
    sess = st.new_project("Shared", s)
    raw = Raw("noise", 48000, {"L": np.zeros(8, np.float32), "R": np.zeros(8, np.float32)}, {})
    rid = sess.add_run("noise", s, raw, {"summary": ""}, None)
    rid = rid if isinstance(rid, str) else rid["id"]
    return st, sess, rid


def _texts(zpath):
    with zipfile.ZipFile(zpath) as z:
        return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".json")}


@pytest.mark.parametrize("v", [NO_ACCOUNT, "~/Music/sweep.wav", "/Volumes/x/sweep.wav", "C:\\x\\sweep.wav", SHARE,
                               "//nas/x/sweep.wav"])
def test_every_path_on_this_computer_is_local_and_agrees_with_the_setup_rule(v):
    assert _local_path(v) and Controller._local_file(v)
    assert "file" not in _shared_json({"gen": {"file": v, "level": -6.0}})["gen"]


@pytest.mark.parametrize("v", ["sweep.wav", "", "x/sweep.wav"])
def test_a_name_that_is_no_path_here_is_kept(v):
    assert _local_path(v) == Controller._local_file(v)
    assert not _local_path(v)


@pytest.mark.parametrize("v", [NO_ACCOUNT, SHARE])
def test_project_and_runs_archives_are_made_and_leave_the_file_out(tmp_path, v):
    st, sess, rid = _project(tmp_path, v)
    needle = "zqnoaccount7f3a" if v == NO_ACCOUNT else "zqperson7f3a"
    for dest in (st.export_project(sess, tmp_path / "out" / "p.zip"),
                 st.export_runs(sess, [rid], tmp_path / "out" / "r.zip")):
        texts = _texts(dest)
        assert texts
        assert not any(needle in t for t in texts.values()), dest.name


def test_a_home_path_still_goes_out_of_both_archives(tmp_path):
    """The earlier fault stays fixed: a path in this computer's home folder is not carried."""
    st, sess, rid = _project(tmp_path, str(tmp_path / "zqhomefile7f3a" / "sweep.wav"))
    for dest in (st.export_project(sess, tmp_path / "out" / "p.zip"),
                 st.export_runs(sess, [rid], tmp_path / "out" / "r.zip")):
        assert not any("zqhomefile7f3a" in t for t in _texts(dest).values())
