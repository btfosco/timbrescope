"""A run kept from live is a run: live's meta carries what a run's carries (the gain before the inputs, the tone played
as typed), a setting changed while live reaches the session at once, and a kept run has the block spectrogram that
live's own updates skip (time2-20 to time2-23)."""
import time

import pytest

from app.controller import Controller
from app.store import Store


def make(tmp_path, patch, realtime=False):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=realtime)
    c.new_project("Kept")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.patch_settings(patch)
    c.connect()
    return c


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def run(c, meas="thd"):
    confirm(c)
    j = c.wait_job(c.run(meas)["id"], 120)
    assert j["state"] == "done", j.get("error")
    rid = c.results(meas)["runId"]
    return c.results(meas)["results"], c.run_record(rid)


def live_then_keep(c, meas="thd", n=3, full=False):
    confirm(c)
    c.live_start(meas)
    end = time.monotonic() + 60
    seq, k, got = 0, 0, None
    while time.monotonic() < end and (k < n or (full and len(c.live.blocks) < c.live.blocks.maxlen)):
        x = c.live_latest(seq)
        if x is None:
            time.sleep(0.01)
            continue
        seq, got, k = x["live"]["seq"], x, k + 1
    assert got is not None, "live never analysed a block"
    info = c.live_keep()
    c.live_stop()
    return got, c.run_record(info["id"])


def test_a_run_kept_from_live_records_the_gain_before_the_inputs_and_flags_as_a_run_does(tmp_path):
    """time2-20: -20 dB before IN L and IN R, -10 dBV at the analyzer on its 0 dBV range: a kept run said extDb [0, 0]
    and 'IN L is within 1 dB of clipping', judging the device-side level (+10 dBV) against the analyzer's range."""
    c = make(tmp_path, {"thd": {"fft": 16384, "level": -10.0, "avg": 1, "range": 0}, "path": {"extL": -20.0, "extR": -20.0}})
    try:
        r, rec = run(c)
        assert r["extDb"] == [-20.0, -20.0]
        one = sorted(f["text"] for f in rec.get("flags", []))
        live, kept = live_then_keep(c)
        assert live["extDb"] == [-20.0, -20.0]
        k = kept["results"]
        assert k["extDb"] == [-20.0, -20.0]
        flags = sorted(f["text"] for f in kept.get("flags", []))
        assert not any("of clipping" in f for f in flags), flags
        assert flags == one
    finally:
        c.shutdown()


def test_a_run_kept_from_live_with_round_off_is_resampled_as_a_run_is(tmp_path):
    """time2-21: Round to the FFT Off, Read the tone by Resample, Rectangle: live and its kept run read through the window
    (-31 dB, gain -0.47 dB, 'a device in the loop?') where a run resampled it (-103 dB)."""
    c = make(tmp_path, {"thd": {"fft": 32768, "freq": 1000.0, "level": -10.0, "avg": 1, "round": "Off", "range": 6,
                                "win": "Rectangle", "liveHop": "Every block"}})
    try:
        r, _ = run(c)
        _, kept = live_then_keep(c)
        k = kept["results"]
        assert k["fit"]["how"] == r["fit"]["how"] == "Resampled"
        assert k["channels"]["L"]["thdn"] == pytest.approx(r["channels"]["L"]["thdn"], abs=1.0)
        assert not any("device in the loop" in x["text"] for x in k.get("checks", []) + kept.get("flags", []))
    finally:
        c.shutdown()
