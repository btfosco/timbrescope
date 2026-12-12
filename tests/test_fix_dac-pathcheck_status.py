"""An underrun in an early play fails continuity although the run's last status is clean [design 6.2, continuity].

The stream's counts start again with each signal played (app/dacsource.py keeps each capture's status in its meta and
the run's last in the record), so the record's clean status does not speak for the plays before it. Parts are built
with tests/test_dac_pathcheck.py's helpers."""
from __future__ import annotations

import pytest

from dac import native as N
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sink.base import StreamStatus
from test_dac_pathcheck import FS_HI, _part, _tone
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def test_an_early_underrun_is_not_hidden_by_a_clean_last_status():
    early = _part("t20", _tone(-20.0), fs=FS_HI, seconds=0.4)
    last = _part("t1", _tone(-1.0), fs=FS_HI, seconds=0.4)
    early.capture.meta["status"] = {"framesPlayed": 38400, "underruns": 1, "overloads": 0, "changes": [],
                                    "playing": True}
    last.capture.meta["status"] = StreamStatus(frames_played=38400, playing=True).to_json()
    inp = MeasInput(parts={"t20": early, "t1": last}, settings={}, record={"status": StreamStatus().to_json()})
    pc = meas_run("path.continuity", inp).checks[0]
    assert pc.word == "failed", pc.detail
    assert "underrun" in pc.detail and "t20" in pc.detail, pc.detail
    # the same snapshot seen twice (the part and its reading again, in one play) is one underrun, not two
    assert pc.figures["underruns"] == 1, pc.figures
