"""The characterisation plays in bare loopback [design 7.6: "none needs parts beyond the loopback cable and shorting
caps"], and the driver is told so (Controller._bench_bare). A Project page that names an attenuator after the outputs
or a gain before the inputs says, in the hookup the person confirms, that it is in the loop; the characterisation is
then refused before anything plays (409 pad_in_the_way), so the analyzer's figures are never kept off by that part.

Demo mode only: a Controller over the simulated analyzer."""
import pytest

import dac.native as N
from app.controller import ApiError, Controller
from app.store import Store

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


@pytest.mark.parametrize("path, named", [({"pad": 20.0}, "Attenuator after the outputs"),
                                         ({"extL": -20.0}, "Gain before IN L"),
                                         ({"extR": 6.0}, "Gain before IN R")])
def test_the_characterisation_is_refused_with_a_part_in_the_loop(ctl, path, named):
    ctl.patch_settings({"path": dict({"mode": "Unbalanced"}, **path)})
    _confirm(ctl)
    assert ctl.hookup_holds()
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test at the bench", steps=["loopback"])
    assert (e.value.status, e.value.code) == (409, "pad_in_the_way"), (e.value.status, e.value.code, str(e.value))
    assert named in str(e.value)
    assert ctl.job is None


def test_the_characterisation_starts_in_bare_loopback(ctl):
    ctl.patch_settings({"path": {"mode": "Unbalanced", "pad": 0.0, "extL": 0.0, "extR": 0.0}})
    _confirm(ctl)
    job = ctl.characterise(by="test at the bench", steps=["loopback"])
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 60)
