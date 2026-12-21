"""The characterisation plays in bare loopback [design 7.6: "none needs parts beyond the loopback cable and shorting
caps"], and the driver is told so (Controller._bench_bare). The characterisation starts only on its own sheet's
confirmation, whose first check is that nothing but the analyzer is connected (the page's hookup,
where a Project page's attenuator or gain was in the loop and refused it, no longer starts one); a part the Project
page names is then never applied to what it plays or reads, so the analyzer's figures are never kept off by it.

Demo mode only: a Controller over the simulated analyzer."""
import pytest

import dac.native as N
from app.controller import ApiError, Controller
from app.store import Store
from conftest import char_confirm  # noqa: E402

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -12.0, "range": 6}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Bare")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def _confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


@pytest.mark.parametrize("path", [{"pad": 20.0}, {"extL": -20.0}, {"extR": 6.0}])
def test_a_part_the_project_page_names_is_never_applied_to_the_characterisation(ctl, path, monkeypatch):
    from qa403.analyzer import QA403
    seen, record = [], QA403.record

    def spy(self, *a, **k):
        seen.append((self.pad_db, tuple(self.ext_db)))
        return record(self, *a, **k)
    monkeypatch.setattr(QA403, "record", spy)
    ctl.qa.settle_s = 0.0
    ctl.patch_settings({"path": dict({"mode": "Unbalanced"}, **path)})
    hk = ctl.characterisation()["sheet"]["levels"][0]["hookup"]
    assert "no device, attenuator or divider" in hk["checks"][0]
    job = ctl.characterise(by="test at the bench", steps=["loopback"], confirm=char_confirm(ctl))
    j = ctl.wait_job(job["id"], 60)
    while j["state"] == "waiting":
        if j["prompt"].get("caution"):
            # (0.52.0) the simulated bench keeps the part in the loop, so the unbalanced cabling check finds the level
            # off and asks for the cabling again: nothing of the step is saved, and the test ends the run there
            assert "Nothing was saved for this step" in j["prompt"]["caution"][0]
            ctl.cancel_job(job["id"])
            j = ctl.wait_job(job["id"], 120)
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        j = ctl.wait_job(job["id"], 120)
    assert seen and set(seen) == {(0.0, (0.0, 0.0))}, set(seen)


def test_the_characterisation_starts_in_bare_loopback(ctl):
    ctl.patch_settings({"path": {"mode": "Unbalanced", "pad": 0.0, "extL": 0.0, "extR": 0.0}})
    job = ctl.characterise(by="test at the bench", steps=["loopback"], confirm=char_confirm(ctl))
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)
