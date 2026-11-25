"""POST /api/v1/runs/{id}/analyse (RA.for_app) on an added-mass Impedance run whose record names no free-air run: the
pairing rule finds it again in the project the run was read from, never in a project opened since [design F10 step 1,
3: "a value taken from the project at the time"].

Demo mode only: the simulated analyzer's loudspeaker driver, its projects in the test's own temporary folder."""
import json
import shutil
import time

import pytest

from app import reanalyse as RA
from app.controller import Controller
from app.store import Store


def _through(c, m):
    j = c.run(m, show=False)
    end = time.monotonic() + 120
    while True:
        j = c.job_info(j["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            break
        assert time.monotonic() < end, j
        time.sleep(0.02)
    assert j["state"] == "done", j
    return j["results"][-1]["runId"]


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """A project with a free-air Impedance run of the demo's loudspeaker driver and one with 10 g on its cone."""
    tmp = tmp_path_factory.mktemp("pairing")
    c = Controller(Store(tmp / "projects", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("Driver")
        c.connect()
        c.patch_settings({"analyzer": {"demoDevice": "Loudspeaker driver", "settle": 0.1}, "imp": {"mass": 0.0, "len": 65536},
                          "session": {"dut": "jig", "device": "a driver", "rs": 100}, "path": {"mode": "Unbalanced"}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        free = _through(c, "imp")
        c.patch_settings({"imp": {"mass": 10.0, "sd": 214.0}})
        mass = _through(c, "imp")
        path = c.session.path
        c.close_project()
    finally:
        c.shutdown()
    return {"path": path, "free": free, "mass": mass}


def _edit(p, fn):
    rec = json.loads(p.read_text(encoding="utf-8"))
    fn(rec)
    p.write_text(json.dumps(rec), encoding="utf-8")


def test_a_legacy_added_mass_run_pairs_in_its_own_project_after_another_is_opened(made, tmp_path, monkeypatch):
    a, b = tmp_path / "A.qa403", tmp_path / "B.qa403"
    shutil.copytree(made["path"], a)
    shutil.copytree(made["path"], b)
    # in A, the added-mass run's record names no free-air run (as one kept unpaired has it): the rule finds it again
    _edit(a / "runs" / f"{made['mass']}.json", lambda r: r["results"]["ts"].update(pairedWith=None))
    fs_a = json.loads((a / "runs" / f"{made['free']}.json").read_text(encoding="utf-8"))["results"]["ts"]["fs"]
    # in B, the free-air run before it reads another resonance
    _edit(b / "runs" / f"{made['free']}.json", lambda r: r["results"]["ts"].update(fs=fs_a * 1.5))
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        c.open_project(str(a))
        analyse = RA.analyse_capture

        def switched_meanwhile(*args, **kw):        # B opened while A's run is analysed, outside the lock
            c.open_project(str(b))
            return analyse(*args, **kw)
        monkeypatch.setattr(RA, "analyse_capture", switched_meanwhile)
        out = RA.for_app(c, made["mass"], {})
        assert c.session.path.name == "B.qa403"
        assert out["pairedWith"]["fs"] == fs_a, out["pairedWith"]
        said = {x["setting"]: x for x in out["assumed"]}
        assert said["pairedWith"]["value"] == made["free"]
    finally:
        c.shutdown()


def test_with_its_project_still_open_the_app_s_rule_pairs_it(made, tmp_path):
    a = tmp_path / "A.qa403"
    shutil.copytree(made["path"], a)
    _edit(a / "runs" / f"{made['mass']}.json", lambda r: r["results"]["ts"].update(pairedWith=None))
    fs_a = json.loads((a / "runs" / f"{made['free']}.json").read_text(encoding="utf-8"))["results"]["ts"]["fs"]
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        c.open_project(str(a))
        out = RA.for_app(c, made["mass"], {})
        assert out["pairedWith"]["id"] == made["free"] and out["pairedWith"]["fs"] == fs_a
    finally:
        c.shutdown()
