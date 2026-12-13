"""The test-file route with the program playing its own files, through the controller [design 4.3, 12.3, 12.6]: what
a failed play leaves behind (the log, the job's own record, the project's diagnostics and never the archives), a
player that could not be stopped holding back the next run, a DAC check that could not be made standing against the
older one, and a hookup that lapses while the program plays.

Demo mode throughout (a Controller over the simulated analyzer, unpaced), its players replaced where a test says so;
nothing plays a sound, and the project and its config are in the test's own temporary folder."""
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

from app import dacplayer as DP
from app import dacsource as DS
from app import engine as E
from tests.test_dac_controller import _native_dir, _register_like, checked, confirm, ctl, wait_state  # noqa: F401
from tests.test_dac_file_player import _Proc
from tests.test_dac_file_player_more import _Deaf


def _setup(ctl, monkeypatch, keep, factory, tries=1):
    _register_like(monkeypatch)
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: [
        p for p in plans(meas, s, l1_dbfs=l1_dbfs, **kw) if p.name in keep.get(meas, ())])
    monkeypatch.setattr(DS, "LEAD_INS", DS.LEAD_INS[:tries])
    monkeypatch.setattr(DS, "PLAYED_TRIES", tries)
    for m in keep:
        monkeypatch.setitem(E.ACQUIRE, m, (lambda mm: (lambda ctx: DS.acquire(ctx, mm)))(m))
        monkeypatch.setitem(E.ANALYSE, m, lambda raw, s: {"summary": "DAC run", "checks": [],
                                                          "channels": {"L": {}, "R": {}}})
    if factory is not None:
        monkeypatch.setattr(DS, "file_player", lambda s, qa, folder=None, sim_dac=None: factory(sim_dac, qa))
    ctl.patch_settings({"dac": {"source": "Test files", "acquisitionS": 0.3, "zero": "Dither alone (AES17)"},
                        "analyzer": {"rate": 192000}})
    checked(ctl)
    confirm(ctl)


def _diag(ctl):
    return ctl.session.path / "diagnostics" / "test-file plays"


def test_a_run_where_nothing_is_heard_keeps_its_plays_on_the_job_and_in_the_projects_diagnostics_only(
        ctl, monkeypatch, tmp_path):
    _setup(ctl, monkeypatch, {"noise": ("zero", "t60")}, lambda sim, qa: _Deaf(sim, qa, deaf=("all",)), tries=2)
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "failed" and "Nothing was heard" in j["error"]
    # the job's own record carries every play, with its timings
    gone = j["leftOut"][0]["leftOut"]
    assert [g["name"] for g in gone] == ["zero", "t60"]
    assert all(m["timings"]["recordS"] is not None for g in gone for m in g["missed"])
    # each miss in the log as it happened
    assert len([e for e in ctl.log() if "Play " in e["text"] and "listening began" in e["text"]]) == 4
    # its records in the project's diagnostics, as codes and figures (no words a player wrote)
    kept = sorted(_diag(ctl).glob("*.npz"))
    assert len(kept) == 4 and len({k.name for k in kept}) == 4
    import json
    rec = json.loads(str(np.load(kept[0])["play"]))
    assert set(rec) == {"part", "partWords", "play", "kind", "leadIn", "leadInS", "timings"}
    # and never in an archive of the project
    out = ctl.export_project(str(tmp_path / "out.zip"), serial=False)
    with zipfile.ZipFile(out["path"]) as z:
        assert not [n for n in z.namelist() if "/diagnostics/" in n]


def test_the_diagnostics_never_go_through_a_link_out_of_the_project_and_stay_within_their_size(
        ctl, monkeypatch, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (ctl.session.path / "diagnostics").symlink_to(outside, target_is_directory=True)
    _setup(ctl, monkeypatch, {"noise": ("zero", "t60")}, lambda sim, qa: _Deaf(sim, qa, deaf=("all",)), tries=2)
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "failed"
    assert not any(outside.rglob("*")), list(outside.rglob("*"))
    (ctl.session.path / "diagnostics").unlink()
    monkeypatch.setattr(DS, "DIAG_FOLDER_BYTES", 1)        # room for the newest alone: the oldest go first
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "failed"
    assert len(list(_diag(ctl).glob("*.npz"))) == 1


def test_a_player_that_could_not_be_stopped_holds_back_the_next_run(ctl, monkeypatch):
    class Stuck(_Proc):
        def kill(self):
            self.log.append(("kill", self.args[-1]))      # it stays running

        def wait(self, timeout=None):
            import subprocess
            raise subprocess.TimeoutExpired(self.args, timeout)
    monkeypatch.setattr(DP.ComputerPlayer, "WAIT_S", 0.01)

    class Now:
        def __init__(self, seconds, fn, args=()):
            self.fn, self.args = fn, args

        def start(self):
            self.fn(*self.args)

        def cancel(self):
            pass
    made = []

    def factory(sim, qa):
        made.append(DP.ComputerPlayer(popen=lambda args, **kw: Stuck([], args, **kw), timer=Now))
        return made[-1]
    _setup(ctl, monkeypatch, {"noise": ("zero", "t60")}, factory)
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "failed"
    assert made[0].stuck()
    # the next run's player is never made, nothing of it plays
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "failed" and "could not be stopped" in j["error"], j["error"]
    assert len(made) == 1


def test_a_dac_check_that_could_not_be_made_stands_against_the_older_one(ctl, monkeypatch):
    _setup(ctl, monkeypatch, {"dac": ("left", "zero"), "noise": ("zero",)},
           lambda sim, qa: _Deaf(sim, qa, deaf=("all",)))
    j = wait_state(ctl, ctl.run("dac")["id"], ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "failed"
    from app.controller import ApiError
    with pytest.raises(ApiError) as e:                            # refused before anything plays, as after a failed check
        ctl.run("noise")
    assert e.value.code == "dac_not_checked" and "could not be made" in e.value.message, e.value.message


def test_a_hookup_that_lapses_while_the_program_plays_stops_the_run_and_its_player(ctl, monkeypatch):
    playing, go = threading.Event(), threading.Event()
    made = []

    class Held(DP.SimulatedPlayer):
        def play(self, path, **kw):
            playing.set()
            go.wait(10)
            super().play(path, **kw)

    def factory(sim, qa):
        made.append(Held(sim, qa))
        return made[-1]
    _setup(ctl, monkeypatch, {"noise": ("zero", "t60")}, factory)
    jid = ctl.run("noise")["id"]
    assert playing.wait(30)
    ctl.patch_settings({"dac": {"player": "I play them"}})          # the confirmation lapses
    go.set()
    j = wait_state(ctl, jid, ("done", "failed", "cancelled"), timeout=120)
    assert j["state"] == "cancelled", j
    assert made[0]._halted and not made[0].status()["running"]
