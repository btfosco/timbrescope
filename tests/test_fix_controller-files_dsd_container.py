"""DSD test files are written as DSF or DSDIFF [design 4.3, 5.5; DSF 1.01; DSDIFF 1.5], as dac.dsdFile chooses: the
export (POST /dac/testfiles) and the measuring route's own set alike, each file with its container's extension, its
container's header and the manifest's container named so. DSF stays the default.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder; one
short DSD part stands in for a measurement's set, so the modulator renders little. The native library is built in a
temporary folder."""
import pytest

import dac.native as N
from app import dacsource as DS
from app import settings as ST
from app.controller import Controller
from app.store import Store
from dac import model as M
from dac.files.manifest import Manifest
from dac.run import Plan

MAGIC = {"DSF": (b"DSD ", ".dsf", "dsf"), "DSDIFF": (b"FRM8", ".dff", "dsdiff")}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _plan(rate):
    return Plan("dsd:silence", M.spec("silence", rate, bits=1, fmt="dsd", profile="quiet", seed=1, dither="tpdf",
                                      zero="dither"), seconds=0.25, ranges="one")


def _check(folder, container):
    magic, ext, name = MAGIC[container]
    man = Manifest.read(folder)
    assert [f.container for f in man.files] == [name], man.files
    p = folder / man.files[0].path
    assert p.suffix == ext and p.read_bytes()[:4] == magic, (p.name, p.read_bytes()[:4])


def test_the_setting_is_dsf_by_default_and_offers_dsdiff():
    f = ST.SCHEMA["dac"]["dsdFile"]
    assert f.default == "DSF" and tuple(f.choices) == ("DSF", "DSDIFF") and f.kind == "run"


@pytest.mark.parametrize("container", ["DSF", "DSDIFF"])
def test_the_export_writes_the_container_chosen(tmp_path, monkeypatch, container):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("DSD files")
        c.patch_settings({"dac": {"format": "DSD", "dsdFile": container}})
        rate = int(c.settings["dac"]["dsdRate"])
        monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, input_bits=None: [_plan(rate)])
        out = c.dac_testfiles(str(tmp_path / "out"), ["noise"])
        _check(tmp_path / "out", container)
        assert out["files"][0]["container"] == MAGIC[container][2]
    finally:
        c.shutdown()


@pytest.mark.parametrize("container", ["DSF", "DSDIFF"])
def test_the_measuring_route_writes_the_container_chosen(tmp_path, container):
    s = ST.defaults()
    s["dac"].update(source="Test files", format="DSD", dsdFile=container)
    d = DS.dac_settings(s)
    DS._write_files(tmp_path / "run", d, [_plan(int(d["dsdRate"]))], None)
    _check(tmp_path / "run", container)
    assert DS.sink_from_settings(s, None, tmp_path / "sink").dsd_container == MAGIC[container][2]
