"""A Noise run's floors on other ranges (parts F<range> and S<range>, app.engine) are recorded on that range, not on
the run's own: their range-form WAV [design F10 step 1, 5] takes that range's full scale, in the samples, the WAV's
notes and the text file beside it.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder. The
ADC's full count by range comes from the driver's own table (qa403), not through app.export."""
import time
from pathlib import Path

import numpy as np
import pytest

from app import export as XP
from app.controller import Controller
from app.store import Store
from qa403 import protocol as P


def finish(c, job, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            assert j["state"] == "done", j
            return j
        time.sleep(0.01)
    raise AssertionError(f"job never finished: {c.job_info(job['id'])}")


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Export")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


def adc_top(rng, cal_db):
    return float(P.adc_to_volts(np.array([P.FULL_SCALE]), rng, cal_db)[0])


def test_a_floor_on_another_range_is_scaled_to_the_range_it_was_recorded_on(ctl):
    ctl.patch_settings({"noise": {"fft": 8192, "avg": 1, "floors": "On", "range": 0}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    rid = finish(ctl, ctl.run("noise"))["runIds"][0]
    raw = ctl.session.raw(rid)
    assert raw.meta["input_range"] == 0 and "F42L" in raw.arrays and "F6L" in raw.arrays
    cal = ctl.qa.calibration.adc_db
    for part, rng in (("main", 0), ("F6", 6), ("F42", 42)):
        top = max(adc_top(rng, d) for d in cal[rng])
        out = ctl.export_run_audio(rid, part=part, scale="range")
        assert out["inputRange"] == [rng], part
        assert out["voltsAtOne"] == pytest.approx(top, rel=1e-5), part
        wav, text = Path(out["path"]).read_bytes(), Path(out["notesPath"]).read_text(encoding="utf-8")
        fs, d, info = XP.read_wav(wav)
        for notes in (XP.parse_notes(info["ICMT"]), XP.parse_notes(text)):
            assert notes[XP.K_RANGE] == f"{rng:+d} dBV", part
            assert float(notes[XP.K_VOLTS].split()[0]) == pytest.approx(top, rel=1e-5), part
            assert notes[XP.K_RANGE_PEAK].startswith(f"{top:.4g} V peak"), part
        key = "" if part == "main" else part
        want = np.asarray(raw.arrays[key + "L"], dtype=np.float64).ravel() / out["voltsAtOne"]
        assert np.allclose(d[:, 0].astype(np.float64), want, rtol=2.0 ** -22, atol=1e-30), part


def test_a_floor_part_s_name_gives_its_range_even_for_a_run_kept_before():
    # meta that holds only the run's own range (input_range): a floor part's name alone says its range
    meta = {"input_range": 0}
    assert XP.run_ranges(meta, {"inputRange": 0}, "F42") == [42]
    assert XP.run_ranges(meta, {"inputRange": 0}, "S36") == [36]
    assert XP.run_ranges(meta, {"inputRange": 0}, "main") == [0]
    assert XP.run_ranges(meta, {"inputRange": 0}, "O12") == [0]       # the outputs' noise is read on the run's range
