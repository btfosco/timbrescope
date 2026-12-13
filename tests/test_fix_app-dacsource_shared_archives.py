"""What a capture keeps and what a shared archive carries (app.dacsource, app.store): no folder of the person's in a
test-file capture's raw record, in a new one or, from the archives the program writes, in one kept before
[design 11.1]; and no diagnostics bundle carried on in a whole-project archive."""
import io
import json
import zipfile

import numpy as np
import pytest

import dac.native as N
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from app.engine import Raw
from app.store import Store
from dac.files.manifest import header_layout
from dac.sim.presets import DEMO_DACS
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

SENTINEL = "someone-private-7f3a"          # a folder name of the person's, standing for their home folder
LAYOUT = {"symbols": 16, "pilotHz": 11025.0}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _metas_in(zpath):
    """Every kept capture's __meta__ in an archive, decoded."""
    out = {}
    with zipfile.ZipFile(zpath) as z:
        for n in z.namelist():
            if n.endswith(".npz"):
                with np.load(io.BytesIO(z.read(n)), allow_pickle=False) as f:
                    out[n] = json.loads(str(f["__meta__"]))
    return out


def _legacy(st):
    """A project with a test-file run kept before the folder was left out: its raw header names the folder."""
    s = st.new_project("Legacy", ST.defaults())
    meta = {"source": "dac", "route": "Test files",
            "header": {"folder": f"/Users/{SENTINEL}/timbrescope-test-files", "manifest": "manifest.json",
                       "reads": {"zero": {"number": 1}}, "layout": dict(LAYOUT)}}
    raw = Raw("noise", 48000, {"zero:L": np.zeros(8, np.float32), "zero:R": np.zeros(8, np.float32)}, meta)
    s.add_run("noise", ST.defaults(), raw, {"summary": ""}, None)
    return s


def test_a_new_test_file_capture_keeps_the_layout_and_not_the_folder(tmp_path):
    s = ST.defaults()
    d = dict(s.get("dac") or {})
    d.update(source="Test files", acquisitionS=0.3, zero="Dither alone (AES17)", rate=48000, bits=24, capture=48000)
    s["dac"] = d
    s["noise"]["mains"] = 50
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    dac = next(make for dev, make in DEMO_DACS if dev.id == "sim-sharp-filter")()
    folder = tmp_path / SENTINEL / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    ctx = E.Ctx(qa=qa, settings=s, pause=lambda words, details: player(details["number"]))
    ctx.dac_state_dir = tmp_path / "state"
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "noise")
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess = st.new_project("New", ST.defaults())
    sess.add_run("noise", s, raw, {"summary": ""}, None)
    with np.load(sess.path / "runs" / "r0001.npz", allow_pickle=False) as f:
        text = str(f["__meta__"])
    assert SENTINEL not in text and str(tmp_path) not in text
    meta = json.loads(text)
    assert meta["header"]["layout"] == json.loads(json.dumps(header_layout()))
    assert meta["header"]["manifest"] == "manifest.json" and set(meta["header"]["reads"]) == {"zero", "t60"}


def test_a_run_export_leaves_an_earlier_capture_s_folder_out_and_the_original_as_it_was(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess = _legacy(st)
    original = (sess.path / "runs" / "r0001.npz").read_bytes()
    z = st.export_runs(sess, ["r0001"], tmp_path / "out.zip")
    metas = _metas_in(z)
    assert list(metas) == ["runs/r0001.npz"]
    m = metas["runs/r0001.npz"]
    assert SENTINEL not in json.dumps(m)
    assert m["header"]["layout"] == LAYOUT and m["header"]["reads"] == {"zero": {"number": 1}}
    assert (sess.path / "runs" / "r0001.npz").read_bytes() == original
    # the capture's signals go as they were kept
    with zipfile.ZipFile(z) as zf, np.load(io.BytesIO(zf.read("runs/r0001.npz")), allow_pickle=False) as f:
        assert f["zero:L"].shape == (8,) and int(f["__fs__"]) == 48000 and str(f["__meas__"]) == "noise"


def test_a_project_export_leaves_an_earlier_capture_s_folder_out_and_the_original_as_it_was(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess = _legacy(st)
    original = (sess.path / "runs" / "r0001.npz").read_bytes()
    z = st.export_project(sess, tmp_path / "out.zip")
    metas = _metas_in(z)
    assert len(metas) == 1
    m = next(iter(metas.values()))
    assert SENTINEL not in json.dumps(m) and m["header"]["layout"] == LAYOUT
    assert (sess.path / "runs" / "r0001.npz").read_bytes() == original
    # an archive made from it still opens as a project with its run
    back = st.import_project(z, tmp_path / "imported")
    assert (back / "runs" / "r0001.npz").is_file() and (back / "runs" / "r0001.json").is_file()


def test_a_capture_with_no_folder_goes_into_an_archive_byte_for_byte(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess = st.new_project("Plain", ST.defaults())
    raw = Raw("thd", 48000, {"L": np.arange(16, dtype=np.float32).reshape(2, 8)}, {"f": 1000.0})
    sess.add_run("thd", ST.defaults(), raw, {"summary": ""}, None)
    z = st.export_runs(sess, ["r0001"], tmp_path / "out.zip")
    with zipfile.ZipFile(z) as zf:
        assert zf.read("runs/r0001.npz") == (sess.path / "runs" / "r0001.npz").read_bytes()


def test_a_project_export_leaves_a_diagnostics_bundle_out_and_keeps_the_reports(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess = st.new_project("Reports", ST.defaults())
    rep = sess.reports_dir()
    with zipfile.ZipFile(rep / "diagnostics_2026-11-24_101500.zip", "w") as b:
        b.writestr("app_log.json", json.dumps(["marker-of-the-bundle-91c2"]))
    (rep / "thd_report.pdf").write_bytes(b"%PDF-1.4 a report")
    z = st.export_project(sess, tmp_path / "out.zip")
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
        blob = b"".join(zf.read(n) for n in names)
    assert not any("diagnostics_" in n for n in names), names
    assert b"marker-of-the-bundle-91c2" not in blob
    assert f"{sess.path.name}/reports/thd_report.pdf" in names
    assert (rep / "diagnostics_2026-11-24_101500.zip").is_file()        # the local one stays where it was
