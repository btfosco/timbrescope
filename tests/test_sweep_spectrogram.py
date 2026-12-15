"""The spectrogram of a Frequency response run made with the log sweep: worked out from the run's recording, the sweep a
rising line and each harmonic of the device a line above it; its FFT size an analysis setting (worked out again from
the recording, no new run); a stepped or noise run has none; a run kept by an earlier version gets one when it is
recalculated, from the recording it kept."""
import base64

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.controller import Controller
from app.store import Store


def grid(sg, c="L"):
    return np.frombuffer(base64.b64decode(sg[c]), dtype=np.uint8).reshape(sg["rows"], sg["cols"]).astype(float) - sg["offset"]


def cols_hz(sg):
    return sg["fmin"] * (sg["fmax"] / sg["fmin"]) ** ((np.arange(sg["cols"]) + 0.5) / sg["cols"])


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1, "demoDevice": "Push-pull amp"}})
    c.connect()
    c.new_project("Sweeps", {"dut": "none"})
    yield c
    c.shutdown()


def run(c, meas="fr"):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    j = c.wait_job(c.run(meas)["id"], 240)
    assert j["state"] == "done", j.get("error")
    return c.results(meas)


def test_a_log_sweep_s_spectrogram_holds_the_sweep_as_a_rising_line_and_the_device_s_third_harmonic_above_it(ctl):
    res = run(ctl)["results"]
    sg = res["graph"]["spectrogram"]
    assert sg["rows"] <= E.SWEEP_SG_ROWS and sg["cols"] == E.SPEC_COLS and sg["frame"] == 2048
    assert sg["rows"] >= 300                          # enough frames across the sweep that the lines are lines
    g, f = grid(sg), cols_hz(sg)
    loud, rising, third = [], [], 0
    for r in range(sg["rows"]):
        k = int(np.argmax(g[r]))
        if g[r, k] < -20 or not 200 <= f[k] <= 5000:     # the lead-in and tail, and the ends smeared by the frame
            continue
        loud.append(f[k])
        k3 = int(np.argmin(np.abs(f - 3 * f[k])))
        # the push-pull amp's third harmonic: its own line, well clear of the floor of that frame
        if g[r, k3] > np.median(g[r]) + 20 and g[r, k3] < g[r, k] - 3:
            third += 1
    assert len(loud) > 60
    assert all(b >= a * 0.97 for a, b in zip(loud, loud[1:]))     # the sweep rises, frame after frame
    assert loud[-1] > 8 * loud[0]
    assert third > 0.8 * len(loud), (third, len(loud))


def test_the_sweep_s_fft_size_is_an_analysis_setting_worked_out_again_from_the_recording(ctl):
    first = run(ctl)
    assert ST.SCHEMA["fr"]["sgFrame"].kind == "analysis" and ST.SCHEMA["fr"]["sgFrame"].default == 2048
    ctl.patch_settings({"fr": {"sgFrame": 8192, "view": "Spectrogram"}})
    ctl.set_analysis("fr", "analysed again", wait=True)
    again = ctl.results("fr")
    assert again["runId"] == first["runId"]               # the same run, no new one
    assert again["results"]["graph"]["spectrogram"]["frame"] == 8192
    assert again["results"]["summary"] == first["results"]["summary"]          # no reading moves


@pytest.mark.parametrize("method", ["Stepped", "Noise"])
def test_a_stepped_or_noise_response_has_no_spectrogram(ctl, method):
    ctl.patch_settings({"fr": {"method": method, "ppo": "1", "navg": 4, "nfft": 4096}})
    res = run(ctl)["results"]
    assert (res["graph"] or {}).get("spectrogram") is None


def kept_as_031(ctl, rid):
    """The run's record rewritten as 0.31.0 kept it: no spectrogram, no setting for its FFT size."""
    import json
    f = ctl.session.path / "runs" / f"{rid}.json"
    rec = json.loads(f.read_text(encoding="utf-8"))
    del rec["results"]["graph"]["spectrogram"]
    del rec["settings"]["fr"]["sgFrame"]
    rec["appVersion"] = "0.31.0"
    f.write_text(json.dumps(rec), encoding="utf-8")


def test_a_sweep_kept_by_an_earlier_version_gets_its_spectrogram_when_recalculated_from_its_recording(ctl):
    first = run(ctl)
    rid = first["runId"]
    kept_as_031(ctl, rid)
    ctl.open_run(rid)
    shown = ctl.results("fr")
    assert shown["analysis"] == "as measured" and "spectrogram" not in shown["results"]["graph"]
    ctl.set_analysis("fr", "analysed again", wait=True)
    again = ctl.results("fr")
    assert again["results"]["graph"]["spectrogram"]["rows"] >= 300
    assert again["results"]["summary"] == first["results"]["summary"]


def test_a_recording_without_its_inputs_gives_no_spectrogram():
    raw = E.Raw("fr", 48000, {"stim": np.zeros(70000, dtype=np.float32)}, {"method": "Chirp"})
    assert E.sweep_spectrogram(raw, 2048) is None
    t = np.arange(70000) / 48000
    x = (0.5 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    sg = E.sweep_spectrogram(E.Raw("fr", 48000, {"L": x, "R": x, "stim": x}, {}), 2048)
    assert sg["rows"] == E.SWEEP_SG_ROWS or sg["dt"] * 48000 == 2048 // 8
