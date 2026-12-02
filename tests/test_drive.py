"""The level set at the device's output (volts or watts into a load): the probe, the generator it sets, the refusals,
the level sweep in watts, and live mode, against a simulated amplifier (gain, soft clipping)."""
import csv
import math
import time

import pytest

from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller
from app.readings import drive_line, readings_rows, write_csv
from app.store import Store
from qa403 import QA403
from qa403 import sweep as SW
from qa403.fake import FakeAnalyzer


def amp(gain_db=20.0, clip_v=12.0, **kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain_db, dut_clip_v=clip_v, **kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa, fake


def spy(qa):
    """Every generator level the analyzer is asked to play, dBV at the device."""
    played = []
    rec, wave = qa.record, qa.record_waveform

    def record(n, **kw):
        if kw.get("tone_dbv") is not None:
            played.append(kw["tone_dbv"])
        return rec(n, **kw)
    qa.record = record
    return played


def amp_settings(**thd):
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=8.0)
    s["thd"].update(dict(drive="Output watts", outW=1.0, range="Auto", fft=32768, xtalk="Off"), **thd)
    return s


def test_targets_and_static_refusals():
    s = amp_settings()
    d = E.drive_of("thd", s)
    assert d["targetDbv"] == pytest.approx(10 * math.log10(8.0), abs=1e-4) and d["text"] == "1 W into 8 Ω"
    s["thd"].update(drive="Output volts", outV=2.0)
    assert E.drive_of("thd", s)["targetDbv"] == pytest.approx(6.0206, abs=1e-4)
    s["thd"]["drive"] = "Generator"
    assert E.drive_of("thd", s) is None and E.peak_level("thd", s) == s["thd"]["level"]
    s["thd"].update(drive="Output watts", outW=300.0)                      # 69 V peak: past the inputs' limit
    assert "40 V" in E.drive_problem("thd", s)
    assert E.peak_level("thd", s) == E.PROBE_MAX_DBV                       # what plays first is only the probe
    s["thd"]["outW"] = 1.0
    s["session"]["load"] = 0
    assert "load" in E.drive_problem("thd", s)
    s["session"].update(load=8.0, dut="none")                              # a loopback has no load to name
    assert "load" in E.drive_problem("thd", s)
    assert E.probe_level(9.03) == pytest.approx(-30.97) and E.probe_level(40) == -20 and E.probe_level(-70) == -100 and E.probe_level(9.03, 80) == pytest.approx(-70.97)


def test_one_watt_through_a_20_db_amplifier():
    qa, fake = amp()
    played = spy(qa)
    s = amp_settings()
    raw = E.acquire_thd(E.Ctx(qa, s))
    r = E.analyse_thd(raw, s)
    d = r["drive"]
    assert d["gainDb"]["L"] == pytest.approx(20.0, abs=0.05)
    # read on the +42 dBV range, 20 dB of gain at the first rung is too near that range's floor to go on (THD+N about
    # -30 dB): the second rung, still 40 dB under the target, reads it cleanly
    assert d["probeDbv"] == pytest.approx(9.031 - 60, abs=0.01)
    assert d["trimDb"] > 0.05                                              # the soft clip sags the gain at 1 W
    for c in "LR":
        assert r["channels"][c]["watts"] == pytest.approx(1.0, rel=0.01)
        assert r["channels"][c]["volts"] == pytest.approx(math.sqrt(8.0), rel=0.005)
    assert r["tone"]["dbv"] == pytest.approx(d["generatorDbv"]) and r["loadOhms"] == 8.0
    assert max(played) == pytest.approx(d["generatorDbv"]) and min(played) == pytest.approx(9.031 - 80, abs=0.01)   # it began 80 dB under
    assert "1 W into 8 Ω" in drive_line(r) and any(row[0].startswith("Output power") for row in readings_rows("thd", r))


def test_a_target_above_the_ceiling_plays_only_the_probe():
    qa, fake = amp(gain_db=20.0, clip_v=None)
    played = spy(qa)
    s = amp_settings(outW=50.0)                                            # 20 V out takes +6 dBV in
    with pytest.raises(E.MeasureError) as e:
        E.acquire_thd(E.Ctx(qa, s))
    assert "ceiling" in str(e.value) and "+6.02 dBV" in str(e.value)       # to a hundredth: the ceiling allows a tenth (W-07)
    assert played and max(played) <= 26.03 - 80                  # only the first rung ever played


def test_a_60_db_device_never_nears_its_target_while_probing():
    qa, fake = amp(gain_db=60.0, clip_v=None)
    played = spy(qa)
    s = amp_settings(drive="Output volts", outV=10.0)                     # +20 dBV: the first rung, -60 dBV, reads 0 dBV
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    d = r["drive"]
    assert d["gainDb"]["L"] == pytest.approx(60.0, abs=0.05) and d["probeDbv"] == pytest.approx(-60.0, abs=0.01)
    probes = [p for p in played if p < d["generatorDbv"] - 1]
    assert max(probes) + 60 < 20.0 - 19                                   # the probe's output stayed 20 dB under
    assert r["channels"]["L"]["volts"] == pytest.approx(10.0, rel=0.01)


def test_more_than_400_steps_is_refused_not_cut_short():
    with pytest.raises(E.MeasureError):
        E.step_points({"from": -100, "to": 0, "step": 0.2}, "tvl")
    pts = E.step_points({"from": 0, "to": 10.1, "step": 1}, "tvl")
    assert pts[-1] == 10.1 and pts[-2] == 9                               # the end, not 10 and 10.1


def test_a_dead_device_is_refused_at_the_probe():
    fake = FakeAnalyzer(wiring={"IN L": None, "IN R": None})               # nothing comes back
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    played = spy(qa)
    with pytest.raises(E.MeasureError) as e:
        E.acquire_thd(E.Ctx(qa, amp_settings()))
    assert "noise" in str(e.value) and max(played) <= E.PROBE_MAX_DBV


def test_the_level_sweep_in_watts_finds_clipping(tmp_path):
    qa, fake = amp(gain_db=20.0, clip_v=12.0)
    s = amp_settings()
    s["tvl"].update(drive="Output watts", fromW=0.1, toW=8.0, step=1.0, fft=8192, stopAt=10)
    raw = E.acquire_tvl(E.Ctx(qa, s))
    r = E.analyse_tvl(raw, s)
    d, L = r["drive"], r["channels"]["L"]
    assert d["unit"] == "W" and d["gainDb"]["L"] == pytest.approx(20.0, abs=0.05)
    assert all(st["target"] is not None and st["L"]["watts"] > 0 for st in r["steps"])
    assert r["steps"][0]["L"]["watts"] == pytest.approx(0.1, rel=0.02)
    # tanh clipping at 12 V: THD+N passes 1 % near 1 W and 3 % near 3 W
    assert 0.8 < L["outAt"]["1"] < 1.3 and 2.5 < L["outAt"]["3"] < 3.5 and L["outAt"]["1"] < L["outAt"]["3"]
    assert L["thdnAtOne"] == pytest.approx(-40.4, abs=1.0) and L["gainDeparture"] < -0.5
    # the worst (about 6 %) stays under the 10 % stop, so the sweep runs to its top: the worst is over every step
    assert r["stopReason"] != "thdn"
    assert r["summary"].startswith(f"{len(r['steps'])} levels · worst THD+N −") and " over every step · 1 % THD+N at " in r["summary"]
    v = E.verdict("tvl", r, {"tvl": -20.0})
    assert v["metric"] == "Worst THD+N, every step"
    rec = {"id": "r0001", "created": "now", "results": r, "settings": s}
    write_csv(tmp_path / "x.csv", "tvl", rec)
    rows = list(csv.reader(open(tmp_path / "x.csv", encoding="utf-8")))
    head = next(row for row in rows if row and row[0] == "step")
    assert "L watts" in head and "target at output dBV" in head


def test_the_sweep_ends_at_the_ceiling_and_says_so():
    qa, fake = amp(gain_db=20.0, clip_v=None)
    s = amp_settings()
    s["tvl"].update(drive="Output watts", fromW=1.0, toW=50.0, step=3.0, fft=8192)
    played = spy(qa)
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)
    assert r["drive"]["endsAtCeiling"] and "ceiling" in r["checks"][0]["text"]
    assert max(played) <= ST.CEILING_DBV and r["steps"][-1]["dbv"] <= 0.0


def test_a_level_sweep_stops_before_the_inputs_limit():
    qa, fake = amp(gain_db=40.0, clip_v=None)
    res = SW.level_sweep(qa, [-20, -16, -12, -8, -4], 1000.0, n=8192, channels="LR", stop_level_dbv=E.INPUT_LIMIT_DBV)
    assert res.stop_reason == "level" and len(res.steps) == 3                # -8 dBV in would be +32 dBV out
    assert max(st.readings["L"].level_dbv for st in res.steps) < E.INPUT_LIMIT_DBV


def test_settings_for_the_drive():
    s = ST.defaults()
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(s, {"tvl": {"drive": "Output watts", "fromW": 5, "toW": 1}})
    ok = ST.validate_patch(s, {"tvl": {"drive": "Output watts", "fromW": 0.1, "toW": 5}})
    assert ok["tvl"]["toW"] == 5
    old = {k: v for k, v in s["thd"].items() if k not in ("drive", "outV", "outW")}      # a run from before the drive
    assert ST.changes("thd", s, dict(s, thd=old)) == {"run": [], "applied": []}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0,
                                                     dut_clip_v=12.0, realtime=False))
    c.new_project("Drive")
    c.patch_settings({"session": {"dut": "device", "device": "Test amp"},
                      "thd": {"fft": 8192, "range": "Auto", "xtalk": "Off", "drive": "Output watts", "outW": 1.0}})
    c.connect()
    yield c
    c.shutdown()


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def test_the_controller_asks_for_the_load_and_confirms_it(ctl):
    confirm(ctl)
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "drive_unmet" and "load" in e.value.message
    n0 = len(ctl.hookup_info()["checks"])
    ctl.patch_settings({"session": {"load": 8}})
    info = ctl.hookup_info()
    assert not info["confirmed"] and len(info["checks"]) == n0 + 1 and "8 ohm load" in info["checks"][3]
    confirm(ctl)
    job = ctl.wait_job(ctl.run("thd")["id"], 60)
    assert job["state"] == "done", job
    r = ctl.results("thd")["results"]
    assert r["channels"]["L"]["watts"] == pytest.approx(1.0, rel=0.01)


def test_a_change_while_live_probes_restarts_cleanly(ctl):
    import threading
    ctl.patch_settings({"session": {"load": 8}, "analyzer": {"settle": 0.3}})      # the wait by hand: the probe's restart is what is timed
    confirm(ctl)
    ctl.live_start("thd")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5 and not (ctl.live and ctl.live.probing and "input" in ctl.live.probing):
        time.sleep(0.005)
    t1 = time.monotonic()
    ctl.patch_settings({"thd": {"outW": 0.25}})                           # while the first probe is still running
    assert time.monotonic() - t1 < 1.5
    deadline, got = time.monotonic() + 20, None
    while time.monotonic() < deadline:
        got = ctl.live_latest(0)
        if got and got["drive"]["target"] == 0.25:
            break
        time.sleep(0.02)
    assert got and got["channels"]["L"]["watts"] == pytest.approx(0.25, rel=0.02)
    time.sleep(0.5)
    assert len([t for t in threading.enumerate() if t.name == "qa403-app-live" and t.is_alive()]) == 1
    assert ctl.live.error is None
    ctl.live_stop()
    assert not ctl.status()["armed"]


def test_live_probes_then_plays_the_level_it_found(ctl):
    ctl.patch_settings({"session": {"load": 8}})
    confirm(ctl)
    ctl.live_start("thd")
    deadline, got = time.monotonic() + 20, None
    while time.monotonic() < deadline and got is None:
        got = ctl.live_latest(0)
        time.sleep(0.02)
    assert got and got["drive"]["generatorDbv"] == pytest.approx(got["tone"]["dbv"])
    assert got["channels"]["L"]["watts"] == pytest.approx(1.0, rel=0.02)
    ctl.patch_settings({"thd": {"outW": 0.25}})                           # a new target: probe again
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        got = ctl.live_latest(got["live"]["seq"]) or got
        if got.get("drive") and got["drive"]["target"] == 0.25:
            break
        time.sleep(0.02)
    assert got["channels"]["L"]["watts"] == pytest.approx(0.25, rel=0.02)
    ctl.patch_settings({"session": {"load": 4}})                          # another load: live stops
    assert ctl.live is None and "load" in ctl.error


def test_a_level_sweep_from_your_own_list(tmp_path):
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}), relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"tvl": {"plan": "Custom", "list": "-10, -30 -20, -10", "fft": 8192, "floor": "Off"}})
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)
    assert [st["dbv"] for st in r["steps"]] == [-30.0, -20.0, -10.0]              # lowest first, each once
    with pytest.raises(E.MeasureError):
        E.acquire_tvl(E.Ctx(qa, ST.validate_patch(s, {"tvl": {"list": "-10, 3"}})))     # above the ceiling
    with pytest.raises(E.MeasureError):
        E.acquire_tvl(E.Ctx(qa, ST.validate_patch(s, {"tvl": {"list": " "}})))
    s = ST.validate_patch(s, {"session": {"dut": "device", "device": "x", "load": 8.0},
                              "tvl": {"drive": "Output watts", "list": "0.01, 0.1, 0.05"}})
    d = E.drive_of("tvl", s)
    assert d["target"] == 0.1 and d["from"] == 0.01
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)
    assert [round(st["L"]["watts"], 3) for st in r["steps"]] == [0.01, 0.05, 0.1]


def test_the_generator_reference_from_a_run_set_at_the_output(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Test")
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        with pytest.raises(ApiError):
            c.set_generator_reference()                                  # nothing run yet
        c.patch_settings({"thd": {"fft": 8192, "drive": "Output volts", "outV": 0.5}})
        j = c.wait_job(c.run("thd")["id"], 60)
        assert j["state"] == "done", j
        gen = c.results("thd")["results"]["drive"]["generatorDbv"]
        out = c.set_generator_reference()
        assert out["from"] == j["runIds"][0] and out["genRef"] == pytest.approx(gen) and c.get_settings()["path"]["genRef"] == pytest.approx(gen)
        assert c.all_changes()["thd"]["run"] == []                       # a view setting: the run isn't marked as changed
        assert c.set_generator_reference(dbv=-12.5)["genRef"] == -12.5
        with pytest.raises(ApiError):
            c.set_generator_reference(dbv=6.0)                           # above the ceiling at the device
    finally:
        c.shutdown()


def test_the_trim_iterates_records_what_was_reached_and_refuses_a_clipping_level():
    """A32: one capped trim, never re-read, labelled the run with the target whatever came out."""
    # a soft clip at 5 V asked for 3 V: the gain sags 1.3 dB there, more than one +1 dB trim could give
    qa, fake = amp(gain_db=20.0, clip_v=5.0)
    s = amp_settings(drive="Output volts", outV=3.0)
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    d = r["drive"]
    assert d["trimTries"] >= 2 and 1.0 < d["trimDb"] < 2.5                  # more than the single +1 dB trim could give
    assert abs(d["shortDb"]) <= 0.1 and d["achievedDbv"] == pytest.approx(20 * math.log10(3.0), abs=0.1)
    assert not any(f["code"] in ("short", "clipping") for f in E.run_flags("thd", r))
    assert "reached" in drive_line(r)
    # a limiter: 2 V asked of a device that clips hard at 1 V peak-ish: short and clipping, refused
    qa2, _ = amp(gain_db=20.0, clip_v=1.0)
    s2 = amp_settings(drive="Output volts", outV=2.0)
    with pytest.raises(E.MeasureError, match="clipping"):
        E.acquire_thd(E.Ctx(qa2, s2))
    # the flags: a shortfall recorded on a run reads as a warning
    fake_res = {"checks": [], "drive": {"text": "2 V", "shortDb": 1.25, "achievedDbv": 3.77, "trimTries": 4, "thdnDb": -40.0}}
    flags = E.run_flags("thd", fake_res)
    assert any(f["code"] == "short" and "1.25 dB short" in f["text"] for f in flags)
    fake_res["drive"].update(shortDb=0.0, thdnDb=-15.0)
    assert any(f["code"] == "clipping" for f in E.run_flags("thd", fake_res))


def test_the_level_sweeps_percent_marks_are_refined_between_the_steps():
    """A31: THD+N in dB interpolated across a 2 dB step read the 1 % output up to 0.64 dB high."""
    qa, fake = amp()
    s = amp_settings()
    s["tvl"].update(drive="Output watts", fromW=0.1, toW=20.0, step=2.0, fft=8192, stopAt="Off", floor="Off", xtalk="Off")
    raw = E.acquire_tvl(E.Ctx(qa, s))
    r = E.analyse_tvl(raw, s)
    L = r["channels"]["L"]
    assert raw.meta["refined"] >= 4 and L["outAtRefined"]
    gens = [st["dbv"] for st in raw.meta["steps"]]
    assert gens == sorted(gens)                                            # the extra steps sit in level order
    assert L["outAt"]["1"] is not None
    # the mark lies between two steps within 0.1 dB of each other in generator level
    steps = sorted(r["steps"], key=lambda st: st["dbv"])
    thr = -40.0
    pairs = [(a, b) for a, b in zip(steps, steps[1:]) if a["L"]["thdn"] <= thr < b["L"]["thdn"]]
    assert pairs and pairs[0][1]["dbv"] - pairs[0][0]["dbv"] <= E.TVL_REFINE_DB + 1e-6
    # the same device through the maximum-output search agrees within a tenth of a dB at 1 %
    from app import maxout as MO
    s2 = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Test amp", "load": 8.0}, "maxout": {"fft": 8192}})
    mo = MO.analyse(MO.acquire(E.Ctx(qa, s2)), s2)
    assert L["outAt"]["1"] == pytest.approx(mo["channels"]["L"]["watts"], rel=0.05)


def amp_at(rate, gain_db=20.0, clip_v=12.0):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain_db, dut_clip_v=clip_v)
    qa = QA403(fake, relock_s=0, sample_rate=rate)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def test_a_low_tone_is_probed_and_trimmed_on_readings_long_enough_to_read_its_thd_n():
    """The probe's last reading (32768 points) and the trim's (8192) left a low tone so few bins up that THD+N read
    nothing: at 192 kHz a 20 Hz probe of a working amplifier was refused as "mostly noise (THD+N +nan dB)", and at
    48 kHz a 20 or 25 Hz trim no longer saw a device clipping (2 V asked of one that clips at 1 V ran on, flagged only
    'short'). Both readings now grow until the tone stands clear."""
    s = amp_settings(drive="Output volts", outV=1.0, fft=131072, freq=20.0)
    s["analyzer"]["rate"] = 192000
    r = E.analyse_thd(E.acquire_thd(E.Ctx(amp_at(192000), s)), s)
    d = r["drive"]
    assert d["achievedDbv"] == pytest.approx(0.0, abs=0.05) and d["thdnDb"] is not None and d["thdnDb"] < -50
    assert d["probeHz"] == pytest.approx(E.probe_hz("thd", s), abs=1e-9) and d["probeHz"] == pytest.approx(20.0, abs=1.5)
    s["thd"].update(outV=2.0)
    with pytest.raises(E.MeasureError, match="it is clipping"):
        E.acquire_thd(E.Ctx(amp_at(192000, clip_v=1.0), s))
    for f in (20.0, 25.0):
        s = amp_settings(drive="Output volts", outV=2.0, freq=f)
        with pytest.raises(E.MeasureError, match="it is clipping"):
            E.acquire_thd(E.Ctx(amp_at(48000, clip_v=1.0), s))
    assert E.tone_n(E.TRIM_FFT, 20.0, 48000) == 16384 and E.tone_n(E.PROBE_FFT, 1000.0, 48000) == E.PROBE_FFT
    # a tone too low for even the longest reading: refused for what it is, not as noise reading "+nan dB"
    s = amp_settings(drive="Output volts", outV=1.0, fft=131072, freq=2.0)
    s["analyzer"]["rate"] = 192000
    with pytest.raises(E.MeasureError, match="too low for its THD") as e:
        E.acquire_thd(E.Ctx(amp_at(192000), s))
    assert "nan" not in str(e.value) and "Is the device on" not in str(e.value)


@pytest.mark.parametrize("rate,f", [(48000, 2.0), (48000, 3.0), (96000, 2.0), (96000, 3.0), (96000, 4.0)])
def test_a_very_low_tone_driven_into_clipping_is_refused_not_run_on_as_short(rate, f):
    """2 V asked of a 20 dB device that clips at 1 V, at 2 to 4 Hz: the trim read THD+N from 20 Hz, where a 2 Hz tone's
    clipping harmonics mostly aren't (H3 at 6 Hz ... H9 at 18), so it read 1.2 % and 3.4 %, under the clipping bound,
    and the run went on flagged only 'short'. From below the tone's second harmonic it reads 30 %, and is refused."""
    s = amp_settings(drive="Output volts", outV=2.0, fft=131072, freq=f)
    s["analyzer"]["rate"] = rate
    with pytest.raises(E.MeasureError, match="it is clipping"):
        E.acquire_thd(E.Ctx(amp_at(rate, clip_v=1.0), s))
    assert E.trim_lo(f) == pytest.approx(1.5 * f) and E.trim_lo(1000.0) == 20.0


def test_a_working_device_at_a_very_low_tone_runs_and_its_trim_counts_the_harmonics_under_20_hz():
    s = amp_settings(drive="Output volts", outV=1.0, fft=131072, freq=2.0)
    r = E.analyse_thd(E.acquire_thd(E.Ctx(amp_at(48000), s)), s)
    d = r["drive"]
    assert d["achievedDbv"] == pytest.approx(0.0, abs=0.05) and d["shortDb"] < E.TRIM_SHORT_DB
    assert d["thdnDb"] == pytest.approx(-58.7, abs=1.0)     # 12 V soft clip at 1 V: H3 -59 dB, at 6 Hz
    assert not any(x["code"] in ("clipping", "short") for x in E.run_flags("thd", r))


def bench_bal(gain_db, **kw):
    """A simulated device wired balanced, both channels, with no settling wait (as the audit's probes run it)."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain_db, **kw)
    qa = QA403(fake, settle_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa, fake


def test_a_level_sweeps_overloaded_step_is_left_out_of_its_summaries():
    """sweeps2-8: a clean device (10 dB, no distortion) on a fixed +6 dBV input range, whose last step clips the
    analyzer's own input: that step read the worst THD+N -23.6 dB, THD+N at 0 dBV and the verdict, and set at the
    output the sweep refined its marks with clipped steps after the overload stop and read 1 % at 2.19 V."""
    qa, fake = bench_bal(10.0)
    s = ST.validate_patch(ST.defaults(), {"tvl": {"from": -20.0, "to": 0.0, "step": 2.0, "range": 6, "floor": "Off"}})
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)
    over = [st for st in r["steps"] if st["overloaded"]]
    assert over and r["stopReason"] == "overload"
    L = r["channels"]["L"]
    assert L["worstTopThdn"] < -95.0                                        # the device's, not the clipping's -23.6 dB
    assert L["thdnAt"]["0"]["dbv"] not in [st["dbv"] for st in over]
    v = E.verdict("tvl", r, {"tvl": -85.0})
    assert v["pass"] and all(x < -95.0 for x in v["values"].values())
    assert any("overloaded step" in ch["text"] and "left out" in ch["text"] and "−2.0 dBV" in ch["text"] for ch in r["checks"])
    qa.close()

    qa, fake = bench_bal(10.0)
    s = ST.validate_patch(ST.defaults(), {"tvl": {"drive": "Output volts", "fromV": 0.3, "toV": 3.0, "step": 2.0, "range": 6, "floor": "Off"}})
    raw = E.acquire_tvl(E.Ctx(qa, s))
    r = E.analyse_tvl(raw, s)
    L = r["channels"]["L"]
    assert r["stopReason"] == "overload" and raw.meta["refined"] == 0      # no refining after an overload stop
    assert [st["overloaded"] for st in r["steps"]].index(True) == len(r["steps"]) - 1
    assert L["outAt"]["1"] is None and L["outAt"]["3"] is None              # no clipping read from the analyzer's
    assert L["worstTopThdn"] < -95.0 and "1 % THD+N at" not in r["summary"]
    assert any("overloaded step, the generator at" in ch["text"] and "the 1, 3 and 10 % marks" in ch["text"] for ch in r["checks"])
    qa.close()


def test_the_worst_short_of_the_stop_leaves_out_the_refining_steps_over_the_stop():
    """sweeps2-2: set at the output with a 1 % stop, an amplifier clean until it clips: the refining steps played after
    the stop, between the last clean step and the one that stopped it, are mostly over 1 %, and the loudest of them
    (3.15 %) was graded as the worst THD+N short of the stop; the stop words named the step by the order played (step 9)
    where the table shows it as row 17."""
    import re
    qa, fake = bench_bal(20.0, dut_clip_v=8.0, dut_knee=0.95)
    s = ST.validate_patch(ST.defaults(), {"tvl": {"drive": "Output volts", "fromV": 1.0, "toV": 8.0, "step": 2.0, "stopAt": 1, "floor": "Off"}})
    raw = E.acquire_tvl(E.Ctx(qa, s))
    r = E.analyse_tvl(raw, s)
    L = r["channels"]["L"]
    assert r["stopReason"] == "thdn" and raw.meta["refined"] > 0
    refining = [st for st in r["steps"] if st.get("refine")]
    assert refining and any(st["L"]["thdn"] > -40.0 for st in refining)  # refining steps over the stop were played
    assert L["worstTopThdn"] is not None and L["worstTopThdn"] <= -40.0    # none of them is graded
    assert L["outAt"]["1"] is not None                                      # the marks still use them
    stop = [i for i, st in enumerate(r["steps"]) if st.get("stop")]
    assert len(stop) == 1 and r["steps"][stop[0]]["dbv"] == max(st["dbv"] for st in r["steps"])
    assert re.search(r"\bstep (\d+)\b", r["stopped"]).group(1) == str(stop[0] + 1)
    v = E.verdict("tvl", r, {"tvl": -39.0})
    assert v["metric"] == "Worst THD+N, short of the stop" and v["pass"]
    qa.close()


def test_the_worst_short_of_the_stop_keeps_the_sweep_s_own_steps_over_the_stop_limit():
    """Only refining steps over the stop limit are left out. The sweep's own steps count, over the limit or not: the
    stop lets a reading falling through noise pass, and it is the worst the channel read."""
    row = lambda lv, t, **k: dict({"dbv": lv, "overloaded": False, "L": {"thdn": t, "thd": t - 1}}, **k)   # noqa: E731
    steps = [row(-10, -20.0), row(-8, -29.0), row(-7, -31.0, refine=True), row(-6.5, -29.5, refine=True), row(-6, -20.0, stop=True)]
    assert [st["dbv"] for st in E._short_of_stop(steps, "L", -6, 3)] == [-10, -8, -7]      # 3 % is -30.46 dB
    assert [st["dbv"] for st in E._short_of_stop(steps, "L", -6, 10)] == [-10, -8, -7, -6.5]
    steps[2]["L"]["thd"] = -10.0                                            # THD over the limit counts, as the stop watches it
    assert [st["dbv"] for st in E._short_of_stop(steps, "L", -6, 10)] == [-10, -8, -6.5]
    assert E._short_of_stop(steps[-1:], "L", -6, 3) == []                   # stopped at its first step: nothing short of it


def test_a_run_kept_before_its_steps_were_marked_leaves_out_the_steps_at_the_top_over_the_stop():
    """With no marks to tell the refining steps by, the run of steps at the top over the stop limit is left out; where
    that would leave none, every step short of the stop counts."""
    steps = [{"dbv": lv, "overloaded": False, "L": {"thdn": t, "thd": t - 1}} for lv, t in ((-10, -30.0), (-8, -29.0), (-6, -20.0))]
    assert [st["dbv"] for st in E._short_of_stop(steps, "L", -6, 3, marked=False)] == [-10, -8]
    assert [st["dbv"] for st in E._short_of_stop(steps, "L", -6, 10, marked=False)] == [-10, -8]
    steps[1]["L"]["thd"] = -10.0                                            # THD over the limit counts, as the stop watches it
    assert [st["dbv"] for st in E._short_of_stop(steps, "L", -6, 10, marked=False)] == [-10]


def test_a_channel_over_the_stop_limit_at_every_step_is_graded_by_its_own_worst():
    """Hum on the left input keeps its THD+N over the 1 % stop from the first step, falling as the level rises (which
    the stop lets pass) until the device clips: the left channel's worst short of the stop is what it read, and a limit
    it is over fails the run. It read no worst at all, and the clean right channel alone passed the run."""
    from qa403 import protocol as P

    class LeftHum(FakeAnalyzer):
        def _process(self, out, delay, started, frames_before, rng):
            d2 = {k: v.copy() for k, v in delay.items()}
            hum, self.hum = self.hum, []
            clean = super()._process(out, d2, started, frames_before, rng)
            self.hum = hum
            noisy = super()._process(out, delay, started, frames_before, rng)
            return P.interleave_in(P.deinterleave_in(noisy)[0], P.deinterleave_in(clean)[1])
    fake = LeftHum(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=8.0, dut_knee=0.95, hum=[(60.0, 0.12)])
    qa = QA403(fake, settle_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"tvl": {"drive": "Output volts", "fromV": 1.0, "toV": 10.0, "step": 2.0, "stopAt": 1, "floor": "Off"}})
    r = E.analyse_tvl(E.acquire_tvl(E.Ctx(qa, s)), s)
    own = [st for st in r["steps"] if not st.get("refine") and not st.get("stop")]
    assert r["stopReason"] == "thdn" and len(own) >= 3 and all(st["L"]["thdn"] > -40.0 for st in own)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["worstTopThdn"] == pytest.approx(max(st["L"]["thdn"] for st in own)) and L["worstTopThdn"] > -20.0
    assert R["worstTopThdn"] <= -40.0
    v = E.verdict("tvl", r, {"tvl": -30.0})
    assert v["pass"] is False and v["perChannel"] == {"L": False, "R": True}
    assert not any("No worst THD+N" in k["text"] for k in r["checks"])
    qa.close()


def test_a_mark_passed_below_the_first_step_is_told_from_one_never_reached():
    """sweeps2-23: _crossing reads None both ways; _crossing_why tells them apart."""
    rows = lambda *t: [{"L": {"thdn": x, "level": -10.0 + i}} for i, x in enumerate(t)]   # noqa: E731
    assert E._crossing_why(rows(-35.0, -33.0, -31.0), "L", -40.0) == "over"
    assert E._crossing_why(rows(-80.0, -70.0, -60.0), "L", -40.0) == "never"
    assert E._crossing_why(rows(-30.0, -50.0, -60.0), "L", -40.0) == "never"      # in the noise at first, then under
    assert E._crossing_why(rows(-50.0, -30.0), "L", -40.0) is None and E._crossing(rows(-50.0, -30.0), "L", -40.0) is not None


def test_a_mark_is_no_crossing_where_the_output_collapsed():
    """loads2-3: the level sweep's 'Output at 1 % THD+N' mark between the last clean step and a muted one (the output
    100 dB down) read -39.5 dBV, 60 dB under the clean output: a dash."""
    rows = [{"L": {"thdn": -114.822, "level": 19.906}}, {"L": {"thdn": 29.873, "level": -95.0007}}]
    assert E._crossing(rows, "L", -40.0) is None
    assert E._crossing([{"L": {"thdn": -60.0, "level": 10.0}}, {"L": {"thdn": -20.0, "level": 11.0}}], "L", -40.0) == pytest.approx(10.5)


@pytest.mark.parametrize("rate,f", [(48000, 97.3), (96000, 203.1), (48000, 21.7)])
def test_the_probe_reads_a_tone_between_bins_whose_leakage_it_cannot_model(rate, f):
    """tones-r3-2: Round to the FFT Off, 1 V asked of a 20 dB amplifier. Every probe reading's leakage model, with too
    few bins to check it by, was taken as out by the whole of it: THD+N read nothing at each rung, the probe climbed to
    -40 dBV, where the leakage stood 20 dB over what it left, and the run was refused as a tone that "can't be told
    from noise ... Is the device on?", its tone 57 dB over the noise. The probe now reads such a tone resampled onto a
    bin, and the run goes on."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, distortion=(0.0, 1e-4))
    qa = QA403(fake, relock_s=0, sample_rate=rate)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=8.0)
    s["analyzer"]["rate"] = rate
    s["thd"].update(drive="Output volts", outV=1.0, range="Auto", fft=32768, xtalk="Off", freq=f, round="Off")
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    d = r["drive"]
    assert d["gainDb"]["L"] == pytest.approx(20.0, abs=0.1)
    assert d["probeDbv"] < -55.0                       # seen on its lowest rung, not 20 dB louder
    assert abs(d["shortDb"]) < 0.25
