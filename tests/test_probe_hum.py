"""The gain probe and mains hum: a level set at the output of a device with a great deal of gain."""
from app import engine as E
from app.controller import Controller
from app.store import Store
from qa403.fake import FakeAnalyzer


def controller(tmp_path, **fake_kw):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw))
    c.new_project("Probe")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    return c


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def done(c, job):
    j = c.wait_job(job["id"], 120)
    assert j["state"] == "done", j
    return j


def test_hum_under_a_quiet_probe_tone_no_longer_stops_a_level_set_at_the_output(tmp_path):
    """A phono stage on the bench: 44 dB of gain and a 60 Hz line at -65 dBV. The probe's first tone, 50 microvolts in,
    came out 23 dB above that hum, and the probe called it mostly noise."""
    c = controller(tmp_path, dut_gain_db=44.0, dut_clip_v=9.0, hum=[(60.0, 10 ** (-65 / 20))], dut_noise=3e-5)
    c.patch_settings({"session": {"dut": "device", "device": "A phono stage"}, "path": {"mode": "Balanced"},
                      "thd": {"drive": "Output volts", "outV": 0.5, "fft": 16384, "range": "Auto", "xtalk": "Off"}})
    confirm(c)
    done(c, c.run("thd"))
    d = c.results("thd")["results"]["drive"]
    assert abs(d["gainDb"]["L"] - 44.0) < 0.2 and d["probeDbv"] <= -80.0 and abs(c.results("thd")["results"]["channels"]["L"]["level"] + 6.02) < 0.3
    assert abs(E._probe_lo(1000.0) - 600.0) < 1e-9 and E._probe_lo(20.0) == 20.0
