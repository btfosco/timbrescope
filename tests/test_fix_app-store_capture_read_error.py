"""A kept capture whose header names a folder of the person's never goes into a shared archive as it was kept, even when
one of its other arrays cannot be read: its header is cleaned and the rest copied as it lies, or, when the file itself
cannot be read through, it is left out [design 11.1]. The kept file is never altered."""
import io
import json
import zipfile

import numpy as np

from app import settings as ST
from app.engine import Raw
from app.store import Store

SENTINEL = "someone-private-7f3a"          # a folder name of the person's, standing for their home folder
LAYOUT = {"symbols": 16, "pilotHz": 11025.0}


def _legacy(st, extra):
    """A project with a test-file run kept before the folder was left out, with one more member put into its capture
    by `extra(zipfile)`."""
    s = st.new_project("Legacy", ST.defaults())
    meta = {"source": "dac", "route": "Test files",
            "header": {"folder": f"/Users/{SENTINEL}/timbrescope-test-files", "manifest": "manifest.json",
                       "reads": {"zero": {"number": 1}}, "layout": dict(LAYOUT)}}
    raw = Raw("noise", 48000, {"zero:L": np.zeros(8, np.float32), "zero:R": np.zeros(8, np.float32)}, meta)
    s.add_run("noise", ST.defaults(), raw, {"summary": ""}, None)
    p = s.path / "runs" / "r0001.npz"
    with zipfile.ZipFile(p, "a", zipfile.ZIP_DEFLATED) as z:
        extra(z)
    return s, p


def _carries_sentinel(zpath) -> bool:
    """Whether the folder's name is anywhere in an archive, archives inside it opened out (a NumPy text array holds
    its characters as UTF-32)."""
    out = []
    with zipfile.ZipFile(zpath) as z:
        for n in z.namelist():
            b = z.read(n)
            out.append(b)
            if n.endswith(".npz"):
                with zipfile.ZipFile(io.BytesIO(b)) as inner:
                    out.extend(inner.read(m) for m in inner.namelist())
    blob = b"".join(out)
    return any(SENTINEL.encode(c) in blob for c in ("utf-8", "utf-32-le", "utf-32-be"))


def _object_array(z):
    buf = io.BytesIO()
    np.save(buf, np.array([{"a": 1}, None], dtype=object), allow_pickle=True)
    z.writestr("extra.npy", buf.getvalue())


NOT_AN_ARRAY = b"\x93NUMPY\x01\x00\x10\x00{'descr': ??? }\n"   # the format's mark, then a header it cannot read


def _not_an_array(z):
    z.writestr("extra.npy", NOT_AN_ARRAY)


def _check_cleaned(z, original_extra: bytes):
    with zipfile.ZipFile(z) as zf:
        inner = zf.read("runs/r0001.npz")
    with np.load(io.BytesIO(inner), allow_pickle=False) as f:
        m = json.loads(str(f["__meta__"]))
        assert m["header"]["layout"] == LAYOUT and m["header"]["reads"] == {"zero": {"number": 1}}
        assert "folder" not in m["header"]
        assert f["zero:L"].shape == (8,) and int(f["__fs__"]) == 48000 and str(f["__meas__"]) == "noise"
    with zipfile.ZipFile(io.BytesIO(inner)) as zi:
        assert zi.read("extra.npy") == original_extra          # what could not be read goes as it lay


def test_a_capture_with_an_object_array_goes_out_without_the_folder(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess, p = _legacy(st, _object_array)
    original = p.read_bytes()
    with zipfile.ZipFile(p) as zf:
        extra = zf.read("extra.npy")
    for z in (st.export_runs(sess, ["r0001"], tmp_path / "runs.zip"), st.export_project(sess, tmp_path / "proj.zip")):
        assert not _carries_sentinel(z)
    _check_cleaned(tmp_path / "runs.zip", extra)
    assert p.read_bytes() == original


def test_a_capture_with_an_unreadable_array_goes_out_without_the_folder(tmp_path):
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess, p = _legacy(st, _not_an_array)
    original = p.read_bytes()
    for z in (st.export_runs(sess, ["r0001"], tmp_path / "runs.zip"), st.export_project(sess, tmp_path / "proj.zip")):
        assert not _carries_sentinel(z)
    _check_cleaned(tmp_path / "runs.zip", NOT_AN_ARRAY)
    assert p.read_bytes() == original


def test_a_capture_that_cannot_be_read_through_is_left_out(tmp_path):
    """A member whose stored bytes are damaged (its check sum no longer matches) cannot be copied: the capture is left
    out of the archive, the rest goes, and the kept file stays as it was."""
    st = Store(tmp_path / "projects", config_dir=tmp_path / "cfg")
    sess, p = _legacy(st, lambda z: z.writestr("extra.npy", b"x" * 4000, compress_type=zipfile.ZIP_STORED))
    data = bytearray(p.read_bytes())
    i = data.find(b"x" * 4000)
    data[i + 100] = ord("y")                                   # one stored byte changed: the CRC no longer matches
    p.write_bytes(bytes(data))
    damaged = p.read_bytes()
    z = st.export_runs(sess, ["r0001"], tmp_path / "runs.zip")
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
    assert "runs/r0001.npz" not in names and "runs/r0001.json" in names
    assert not _carries_sentinel(z)
    z = st.export_project(sess, tmp_path / "proj.zip")
    with zipfile.ZipFile(z) as zf:
        assert not any(n.endswith("r0001.npz") for n in zf.namelist())
    assert not _carries_sentinel(z)
    assert p.read_bytes() == damaged
