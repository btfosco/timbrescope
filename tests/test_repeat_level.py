"""Each pass of a Repeat takes the settings as they are then. Repeat itself holds a pass to the ceiling and the hookup; a level
set at the device's output is held to what the parts take by each measurement's own acquisition, before it plays: shown
here for every measurement Repeat takes whose level can be set at the output. The rating of the divider before the inputs
is lowered between two passes, which leaves the hookup confirmed.

Demo mode only: a Controller over the simulated analyzer, nothing played to the computer's audio devices."""
import numpy as np
import pytest

import dac.native as N
from app import engine as E
from app import settings as ST
from app.controller import Controller
from app.store import Store
from qa403.analyzer import QA403

ONE = {"drive": "Output volts", "outV": 1.0}
SWEPT = {"drive": "Output volts", "fromV": 0.02, "toV": 1.0}
KINDS = {"fr": ("fr", ONE), "tvf": ("tvf", dict(ONE, start=200.0, stop=2000.0)), "xtalk": ("xtalk", ONE), "imd": ("imd", ONE),
         "wave": ("wave", {"drive": "Output volts", "outVpp": 2.0}),
         "tvl, a sweep of the level": ("tvl", SWEPT), "imd, a sweep of the level": ("imd", dict(SWEPT, mode="Sweep"))}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Repeat")
    c.patch_settings({"analyzer": {"settle": 0.1}, "path": {"extL": -20.0, "extR": -20.0, "extMaxV": 10.0}})
    c.connect()
    yield c
    c.shutdown()


def test_these_are_all_of_them():
    asks = {m for m in Controller.REPEATABLE if "drive" in ST.SCHEMA[m]}
    assert {m for m, _ in KINDS.values()} == asks


@pytest.mark.parametrize("kind", list(KINDS))
def test_a_pass_whose_level_the_parts_no_longer_take_is_refused_or_kept_under_it(ctl, monkeypatch, kind):
    m, patch = KINDS[kind]
    ctl.patch_settings({m: patch})
    ctl.qa.transport.dut_gain = 0.1                        # (the divider)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    real, record = E.ACQUIRE[m], QA403.record
    passes, played = [], []

    def acquire(ctx):
        passes.append(1)
        raw = real(ctx)
        if len(passes) == 1:
            ctl.patch_settings({"path": {"extMaxV": 0.1}})
        else:
            ctl.job.cancel.set()                           # (a sweep that keeps under it goes on: the second is the last)
        return raw

    def spy(self, *a, **kw):
        rec = record(self, *a, **kw)
        if len(passes) > 1:
            played.append(max(float(np.sqrt(np.mean(np.square(x.astype(float))))) for x in (rec.left, rec.right)))
        return rec
    monkeypatch.setitem(E.ACQUIRE, m, acquire)
    monkeypatch.setattr(QA403, "record", spy)
    job = ctl.repeat(m)
    j = ctl.wait_job(job["id"], 120)
    assert len(passes) == 2 and ctl.hookup_info()["confirmed"], j
    if patch is SWEPT or patch.get("mode") == "Sweep":
        assert played and max(played) <= 0.1 * 1.01 and j["state"] == "done", (j, played)
    else:
        assert played == [] and j["state"] == "failed" and "0.1 V RMS the divider before the inputs takes" in j["error"], (j, played)
        assert len(j["runIds"]) == 1                       # (the pass before it is kept)
