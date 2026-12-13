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
    """time2-21: Round to FFT bin Off, Read the tone by Resample, Rectangle: live and its kept run read through the window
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


def test_live_settle_changed_while_live_reaches_the_session_at_once(tmp_path):
    """time2-22: 'Live: settle after a change' set to 2 s while live ran was copied to the session only when the session
    was made: the first result at a new level came 0.68 s of stream later, not 2 s or more."""
    c = make(tmp_path, {"thd": {"fft": 8192, "level": -20.0, "avg": 1, "range": 6, "liveHop": "Every block",
                                "liveSettle": 0}}, realtime=4)
    try:
        confirm(c)
        c.live_start("thd")
        end = time.monotonic() + 30
        while c.live_latest(0) is None and time.monotonic() < end:
            time.sleep(0.01)
        assert c.patch_settings({"thd": {"liveSettle": 2}}).get("liveStopped") is None
        assert c.live.session.settle_s == 2.0
        time.sleep(0.2)
        before = c.live_latest(0)
        c.patch_settings({"thd": {"level": -21.0}})
        seq, new = before["live"]["seq"], None
        end = time.monotonic() + 40
        while time.monotonic() < end:
            x = c.live_latest(seq)
            if x is None:
                time.sleep(0.005)
                continue
            seq = x["live"]["seq"]
            if x["tone"] and abs(x["tone"]["dbv"] + 21.0) < 1e-6:
                new = x
                break
        assert new is not None, "no result at the new level"
        gap = (new["live"]["index"] - before["live"]["index"]) * 8192 / 48000.0
        assert gap >= 2.0, gap
        c.live_stop()
    finally:
        c.shutdown()


def test_a_run_kept_from_live_has_its_block_spectrogram(tmp_path):
    """time2-23: a kept run of 32768 frames (16 frames of 2048) had no spectrogram, and the view blamed the block size;
    live's own updates still skip it."""
    c = make(tmp_path, {"thd": {"fft": 32768, "level": -10.0, "avg": 1, "range": 6, "liveHop": "Every block"}})
    try:
        live, kept = live_then_keep(c)
        assert live["graph"]["spectrogram"] is None
        sg = kept["results"]["graph"]["spectrogram"]
        assert sg is not None and sg["rows"] > 2
        assert c.results("thd")["results"]["graph"]["spectrogram"]["rows"] == sg["rows"]
    finally:
        c.shutdown()
