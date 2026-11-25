"""CCIR-RMS is the ARM curve read RMS [AES17 5.2.7, 5.2.3]: a kept run analysed again with its weighting turned to
CCIR-RMS is read RMS, as the settings turn it for a fresh run, whatever detector the run was made with; the change of
detector is listed with the others; an average or quasi-peak detector named with it is refused [design F10 step 1,
2]. Everything runs in demo mode in the test's own temporary folders."""
import time

import pytest

from app import reanalyse as RA
from app import settings as ST
from app import store as SR
from app.controller import Controller
from app.store import Store


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """A project holding one short Noise run read A-weighted through the average-responding detector, closed."""
    tmp = tmp_path_factory.mktemp("ccir")
    c = Controller(Store(tmp / "projects", config_dir=tmp / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("CCIR")
        c.connect()
        c.patch_settings({"analyzer": {"settle": 0.1},
                          "noise": {"fft": 8192, "range": 0, "weight": "A", "detector": "Average"},
                          "session": {"dut": "none"}, "path": {"mode": "Balanced"}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        j = c.run("noise", show=False)
        end = time.monotonic() + 120
        while j["state"] not in ("done", "failed", "cancelled"):
            assert time.monotonic() < end, j
            time.sleep(0.02)
            j = c.job_info(j["id"])
        assert j["state"] == "done", j
        rid = j["results"][-1]["runId"]
        path = c.session.path
        c.close_project()
    finally:
        c.shutdown()
    sess = SR.read_project(path)
    assert sess.run_record(rid)["settings"]["noise"]["detector"] == "Average"
    return sess, rid


def test_turning_the_weighting_to_ccir_rms_reads_rms_as_a_fresh_run_would(run):
    sess, rid = run
    res = RA.analyse_again(sess, rid, changes={"noise": {"weight": "CCIR-RMS"}})
    assert res["settings"]["noise"]["detector"] == "RMS"
    assert {"setting": "noise.detector", "from": "Average", "to": "RMS"} in res["changed"]
    assert res["results"]["detector"] == "RMS"
    fresh = RA.analyse_again(sess, rid, changes={"noise": {"weight": "CCIR-RMS", "detector": "RMS"}})
    assert RA.same_figures(res["results"], fresh["results"]) == []
    # the settings' own rule, which the re-analysis now shares
    s = ST.validate_patch(sess.run_record(rid)["settings"], {"noise": {"weight": "CCIR-RMS"}})
    assert s["noise"]["detector"] == "RMS"


@pytest.mark.parametrize("detector", ["Average", "Quasi-peak"])
def test_an_explicit_other_detector_with_ccir_rms_is_refused(run, detector):
    sess, rid = run
    with pytest.raises(RA.Refused) as e:
        RA.analyse_again(sess, rid, changes={"noise": {"weight": "CCIR-RMS", "detector": detector}})
    assert e.value.code == "invalid_setting" and "CCIR-RMS is read RMS" in e.value.message
