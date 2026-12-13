"""Test files written for a player (POST /dac/testfiles) for several measurements are numbered through the whole set
[design 4.3]: a part of the second measurement takes a number after the first's. A run on the test-file route asks for
and listens for the files of that set when it holds every part the run plays, as written (the same signal, long enough,
with its closing pilot where one is needed), so the person plays the files they were given and the header heard is
the number asked for. Without such a set the run writes its own, numbered from 1, as before.

A demo Controller over the simulated analyzer and the simulated player, with a Store and config folder in the test's
own temporary folder; the parts are cut down to two so the run is short, and the analysis is a stand-in."""
from pathlib import Path

from app import dacsource as DS
from app import engine as E
from dac.files.manifest import Manifest

from tests.test_dac_controller import _native_dir, _register_like, checked, confirm, ctl, wait_state  # noqa: F401


def _cut(monkeypatch):
    plans = DS.plans
    keep = {"dac": ("left", "zero"), "noise": ("zero",)}

    def cut(meas, s, l1_dbfs=None):
        return [p for p in plans(meas, s, l1_dbfs=l1_dbfs) if p.name in keep.get(meas, ())]
    monkeypatch.setattr(DS, "plans", cut)


def _noise_run(ctl, monkeypatch):
    raws = []

    def acquire(ctx):
        raws.append(DS.acquire(ctx, "noise"))
        return raws[-1]
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "done", j
    return raws[0].meta["parts"][0]["meta"]


def test_a_run_plays_the_numbers_of_the_set_written_for_the_player(ctl, monkeypatch):
    _register_like(monkeypatch)
    _cut(monkeypatch)
    ctl.patch_settings({"dac": {"source": "Test files", "acquisitionS": 0.3, "zero": "Dither alone (AES17)"},
                        "analyzer": {"rate": 192000}})
    checked(ctl)
    confirm(ctl)
    out = ctl.dac_testfiles(None, ["dac", "noise"])
    zero = next(f for f in out["files"] if f["name"] == "zero")
    assert zero["number"] == 2
    meta = _noise_run(ctl, monkeypatch)
    assert meta["header"]["number"] == 2 and meta["file"]["number"] == 2, meta["file"]
    assert any("simulated player plays each part" in e["text"] for e in ctl.log())   # nobody asked: the program played it
    # the set written for the player is as it was: nothing of it rewritten or renumbered
    assert Manifest.read(Path(out["folder"])).order() == [f["number"] for f in out["files"]]


def test_without_such_a_set_the_run_writes_its_own(ctl, monkeypatch):
    _register_like(monkeypatch)
    _cut(monkeypatch)
    ctl.patch_settings({"dac": {"source": "Test files", "acquisitionS": 0.3, "zero": "Dither alone (AES17)"},
                        "analyzer": {"rate": 192000}})
    checked(ctl)
    confirm(ctl)
    meta = _noise_run(ctl, monkeypatch)
    assert meta["header"]["number"] == 1
