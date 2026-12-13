import copy
import math
import re

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403 import sweep as SW
from qa403.fake import FakeAnalyzer


@pytest.fixture
def qa():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")       # the +6 dBV guard on: the simulator bursts without it
    q.connect()
    q.arm(0.0, output="balanced")
    return q


def cfg(**groups):
    s = ST.defaults()
    for g, kv in groups.items():
        s = ST.validate_patch(s, {g: kv})
    return s


def run(qa, meas, s):
    raw = E.ACQUIRE[meas](E.Ctx(qa, s))
    return raw, E.ANALYSE[meas](raw, s)


def test_level_and_distortion_on_a_balanced_loopback(qa):
    s = cfg(thd={"level": -6.0, "fft": 16384, "range": 0})
    raw, r = run(qa, "thd", s)
    assert r["tone"]["hz"] == pytest.approx(1000, abs=3) and r["averages"] == 1
    for c in "LR":
        ch = r["channels"][c]
        assert ch["fundamental"] == pytest.approx(-6.0, abs=0.02)
        assert ch["gain"] == pytest.approx(0.0, abs=0.02)
        assert ch["thdn"] < -95 and [h["n"] for h in ch["harmonics"]][:3] == [2, 3, 4]
    assert abs(r["match"]["db"]) < 0.05
    for d in ("LR", "RL"):                                                  # a figure under -100 dB, or '<' a floor under it
        assert (r["crosstalk"][d] is not None and r["crosstalk"][d] < -100) or (r["crosstalk"][d] is None and r["crosstalk"]["floor" + d] < -100)
    assert len(r["graph"]["spectrum"]["Lmx"]) == E.COLS and len(r["graph"]["waveform"]["L"]) > 100
    assert r["checks"][0]["level"] == "ok"                      # nothing connected, and it reads like a loopback
    # analysis-only changes come from the same recording
    r2 = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Bartlett"}}))
    # Bartlett's skirts spread the tone across the band (it read 20 dB worse before): the noise readings now come
    # through Hann, and the result says so
    assert r2["channels"]["L"]["thdn"] == pytest.approx(r["channels"]["L"]["thdn"], abs=0.5)
    assert r2["channels"]["L"]["noiseWindow"] == "Hann" and r2["window"] == "Bartlett" and any("leaks a tone" in c["text"] for c in r2["checks"])
    r3 = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"weight": "A", "band": "22-22k", "harm": "H5"}}))
    assert r3["weighting"] == "A" and r3["band"] == [22.0, 21600.0]                 # cut at 0.45 x the rate
    assert r3["channels"]["L"]["fundamental"] == pytest.approx(-6.0, abs=0.02)
    # a device named but the result reads unity gain: without the delay the gain alone can't tell a buffer at 0 dB from a
    # bare loopback, so the app says so rather than asking (E6)
    s4 = ST.validate_patch(s, {"session": {"dut": "device", "device": "Line stage"}})
    c4 = E.analyse_thd(raw, s4)["checks"][0]
    assert c4["level"] == "ok" and "unity" in c4["text"] and "bare loopback" in c4["text"]


def test_averaging_and_auto_range(qa):
    s = cfg(thd={"level": -20.0, "fft": 8192, "avg": 4, "range": "Auto", "xtalk": "Off"})
    raw, r = run(qa, "thd", s)
    assert raw.arrays["L"].shape == (4, 8192) and r["averages"] == 4
    assert r["inputRange"] == 0                                    # -20 dBV + 3 dB headroom: the 0 dBV range
    rs = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"avgType": "Synchronous"}}))
    # time averaging lowers the floor the harmonics are read against (about 6 dB for 4 blocks), while SNR, which is
    # real noise, reads as with power averaging
    assert rs["averaging"] == "Synchronous" and rs["channels"]["L"]["snr"] == pytest.approx(r["channels"]["L"]["snr"], abs=0.5)
    floor = lambda res: res["channels"]["L"]["harmonics"][0]["floorDbc"]       # noqa: E731
    assert floor(rs) < floor(r) - 4
    with pytest.raises(E.MeasureError):
        run(qa, "thd", cfg(thd={"fft": 1048576, "avg": 16}))


def test_listen_only_finds_the_strongest_peak(qa):
    s = cfg(thd={"wave": "Off: listen only", "fft": 8192, "range": 0})
    raw, r = run(qa, "thd", s)
    assert r["tone"] is None and r["channels"]["L"]["gain"] is None and r["crosstalk"] is None
    assert not qa.transport.stream_out if hasattr(qa.transport, "stream_out") else True


def test_noise_with_floors(qa):
    s = cfg(noise={"fft": 8192, "avg": 2, "floors": "On", "range": 0})
    raw, r = run(qa, "noise", s)
    L = r["channels"]["L"]
    assert -118 < L["rms"] < -112 and L["a"] < L["unweighted"]
    assert set(r["floors"]) == {"6", "42"} and r["floors"]["42"]["L"] > r["floors"]["6"]["L"] > L["rms"]
    assert qa.input_range == 0                                    # back on the measurement's range after the floors
    r2 = E.analyse_noise(raw, ST.validate_patch(s, {"noise": {"weight": "A", "snrRef": -10}}))
    assert r2["channels"]["L"]["rms"] == pytest.approx(L["a"], abs=0.01)
    assert r2["channels"]["L"]["snr"] == pytest.approx(-10 - r2["channels"]["L"]["rms"], abs=0.01)
    assert [l["hz"] for l in r["channels"]["L"]["lines"]] == [60, 120, 180]


def test_settling_is_timed_from_a_change_on_every_range_the_runs_own_too():
    # the floors start with 0 dBV, the range the run is already on: its settling record must follow a change of its own,
    # not count from the change before the main reading, seconds earlier (it read 0.1 s where every range took seconds)
    class Logged(FakeAnalyzer):
        def __init__(self, **k):
            super().__init__(**k)
            self.changed, self.log = False, []
        def write_register(self, reg, value):
            if reg == E.P.REG_INPUT_RANGE and self.registers.get(reg) != value:
                self.changed = True
            super().write_register(reg, value)
        def _stream(self, out):
            self.log.append((len(out) // E.P.FRAME_BYTES, E.P.INPUT_RANGES_DBV[self.registers.get(E.P.REG_INPUT_RANGE, 7)], self.changed))
            self.changed = False
            return super()._stream(out)
    fake = Logged(wiring={"IN L": None, "IN R": None})
    q = QA403(fake, settle_s=0.0, relock_s=0)
    q.connect()
    s = cfg(noise={"fft": 8192, "avg": 1, "floors": "Every range", "settleTime": "Measure", "range": 0, "outputs": "Off"})
    raw, r = run(q, "noise", s)
    timed = [(rng, changed) for n, rng, changed in fake.log if n > 1 << 18]          # the settling records
    assert [rng for rng, _ in timed] == list(ST.RANGES) and all(changed for _, changed in timed)
    assert set(r["settleS"]) == {str(x) for x in ST.RANGES} and q.input_range == 0
    # each counted from its own change: the driver's wait, and the lead-in before the record's first frame
    assert all(E.TIMING_WAIT_S + 2048 / 48000 <= v < E.TIMING_WAIT_S + 2048 / 48000 + 0.05 for v in raw.meta["settle_since_s"].values())


def test_the_attenuator_s_release_is_counted_from_leaving_it():
    # a simulated attenuator reading 24 dB low for 0.62 s after leaving +24 dBV and up: the release reads 0.62 s or a
    # window more, never less (counting only the driver's wait, it read 0.60 s: the lead-in was left out)
    class SlowRelease(FakeAnalyzer):
        RELEASE_S, out_at = 0.62, None
        def write_register(self, reg, value):
            if reg == E.P.REG_INPUT_RANGE and E.P.INPUT_RANGES_DBV[self.registers.get(reg, 7)] >= 24 > E.P.INPUT_RANGES_DBV[value]:
                self.out_at = self._clock()
            super().write_register(reg, value)
        def _process(self, out, delay, started, frames_before, rng):
            data = super()._process(out, delay, started, frames_before, rng)
            if self.out_at is None:
                return data
            fs = E.P.RATE_CODES[self.registers.get(E.P.REG_SAMPLE_RATE, 0)]
            l, r = E.P.deinterleave_in(data)
            t = started + (frames_before + np.arange(len(l))) / fs - self.out_at
            g = np.where((t >= 0) & (t < self.RELEASE_S), 10 ** (-24 / 20), 1.0)
            return E.P.interleave_in(np.round(l * g).astype(np.int64), np.round(r * g).astype(np.int64))
    for rng in (6, 0):                                   # 0 dBV by way of +6 dBV and the wait there
        fake = SlowRelease(wiring={"IN L": "OUT L", "IN R": "OUT R"})
        q = QA403(fake, relock_s=0, settle_s=0.3)
        q.connect()
        q.arm(0.0)
        s = cfg(path={"mode": "Unbalanced"}, thd={"level": -6.0, "fft": 16384, "avg": 1, "range": rng, "release": "Measure", "freq": 1000.0})
        raw, r = run(q, "thd", s)
        for c in "LR":
            assert 0.62 <= r["releaseS"][c] <= 0.62 + E.RELEASE_WINDOW_S + 0.02


def test_frequency_response_by_log_sweep_and_its_display_options(qa):
    s = cfg(fr={"len": 65536, "level": -6.0, "range": 0})
    raw, r = run(qa, "fr", s)
    for c in "LR":
        ch = r["channels"][c]
        assert ch["gain1k"] == pytest.approx(0.0, abs=0.02)        # a gain: output against the generator
        assert abs(ch["flatMin"]) < 0.02 and abs(ch["flatMax"]) < 0.02
        assert ch["delayFrames"] == pytest.approx(46.3036, abs=1e-3)   # the analyzer's calibrated delay, taken out
        assert ch["fittedDelayFrames"] == pytest.approx(46.3036, abs=0.01)  # what the simulated analyzer's data say: the same
        assert abs(ch["phase20k"]) < 0.05 and abs(ch["extraDelayUs"]) < 0.05    # a straight loopback: no phase, no extra delay
        assert not ch["gated"]                                          # 65536 frames: too short a sweep to gate
    assert r["checks"][0]["level"] == "ok"
    assert abs(r["match"]["at1kDb"]) < 0.05
    v = E.verdict("fr", r, {"fr": 0.1})
    assert v["pass"] and set(v["values"]) == {"L", "R"}
    r2 = E.analyse_fr(raw, ST.validate_patch(s, {"fr": {"smooth": "3", "norm": "Absolute", "delay": "Included", "view": "Phase"}}))
    assert len(r2["graph"]["L"]["f"]) < len(r["graph"]["L"]["f"]) / 4
    assert r2["graph"]["L"]["gain"][len(r2["graph"]["L"]["gain"]) // 2] == pytest.approx(0.0, abs=0.05)


def test_stepped_response_and_sweeps(qa):
    s = cfg(fr={"method": "Stepped", "ppo": "1", "start": 20, "stop": 20000, "level": -10.0},
            tvf={"pts": "1", "fft": 8192, "level": -10.0, "settle": None},
            tvl={"from": -40, "to": -10, "step": 10, "fft": 8192})
    raw, r = run(qa, "fr", s)
    assert r["method"] == "Stepped" and len(r["graph"]["L"]["f"]) == 11
    assert max(abs(v) for v in r["graph"]["L"]["phase"]) < 0.1
    raw, r = run(qa, "tvf", s)
    assert len(r["steps"]) == 11 and r["channels"]["L"]["worstThdn"] < -80
    assert abs(r["channels"]["L"]["phaseLast"]) < 0.2 and abs(r["channels"]["L"]["gainMin"]) < 0.02
    r2 = E.analyse_tvf(raw, ST.validate_patch(s, {"tvf": {"weight": "A", "win": "Flat top"}}))
    assert r2["weighting"] == "A" and r2["window"] == "Flat top"
    raw, r = run(qa, "tvl", s)
    assert [st["dbv"] for st in r["steps"]] == [-40, -30, -20, -10]
    assert r["channels"]["L"]["thdnAt"]["-40"]["dbv"] == -40 and abs(r["channels"]["L"]["gainDeparture"]) < 0.02
    v = E.verdict("tvl", r, {"tvl": -85})
    assert v is not None and v["metric"].startswith("Worst")


def test_a_level_sweep_stops_at_the_limit(qa):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.0, 0.2))   # H3 -40 dB at -10 dBV
    q = QA403(fake, settle_s=0.0)
    q.connect()
    q.arm(0.0, output="balanced")
    s = cfg(tvl={"from": -40, "to": 0, "step": 5, "fft": 8192, "stopAt": 1})
    raw, r = run(q, "tvl", s)
    assert r["stopped"] and "stop limit" in r["stopped"] and len(r["steps"]) < 9


def test_a_level_sweep_says_when_its_stop_cant_see_the_tones_third_harmonic(qa):
    """8 kHz at 48 kHz: H3 at 24 kHz lies past 21.6 kHz, the reach of THD and THD+N, so the THD+N stop can't see
    symmetrical clipping (a stage clipping at 4 V was driven 10 dB past it without a word). The run says so, and which
    rate reaches it; a 1 kHz tone, whose harmonics are in reach, says nothing of it."""
    s = cfg(tvl={"freq": 8000.0, "from": -40, "to": -20, "step": 10, "fft": 8192, "stopAt": 1, "floor": "Off"})
    raw, r = run(qa, "tvl", s)
    said = [c["text"] for c in r["checks"] if "third harmonic" in c["text"]]
    assert said == ["The 8 kHz tone's third harmonic, 24 kHz, lies beyond 21.6 kHz, the reach of THD and THD+N at this "
                    "rate: the THD+N stop couldn't see symmetrical clipping, only even-order distortion. 96 kHz reaches it."], said
    raw, r = run(qa, "tvl", ST.validate_patch(s, {"tvl": {"freq": 1000.0}}))
    assert not [c for c in r["checks"] if "harmonic" in c["text"]], r["checks"]
    raw, r = run(qa, "tvl", ST.validate_patch(s, {"tvl": {"stopAt": "Off"}}))
    assert not [c for c in r["checks"] if "stop couldn't" in c["text"]], r["checks"]


def test_a_level_sweep_whose_tone_is_too_few_bins_up_says_so_and_names_the_tone_played(qa):
    """sweeps2-9: a level sweep set at 20 Hz at 192 kHz on 32768 points plays 17.58 Hz, on bin 3: no step can read a
    harmonic, so every THD, THD+N and SNR is a dash and the summary 'worst THD+N —', with not a word why; and the hum
    check named the typed tone's H3 (60 Hz) on the mains, when the tone played has its H3 at 52.7 Hz."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.02, 0.0))
    q = QA403(fake, settle_s=0.0, input_wiring="balanced", sample_rate=192000)
    q.connect()
    q.arm(0.0, output="balanced")
    s = cfg(tvl={"freq": 20.0, "from": -20.0, "to": -10.0, "step": 10.0, "floor": "Off", "fft": 32768}, analyzer={"rate": 192000})
    raw, r = run(q, "tvl", s)
    assert r["freq"] == 20.0 and r["freqPlayed"] == pytest.approx(17.578, abs=0.01)
    assert all(st["L"]["thdn"] is None for st in r["steps"])
    said = [c["text"] for c in r["checks"]]
    assert ("The 17.6 Hz tone is too low for this FFT size to tell its harmonics from it, so no step has THD, THD+N or SNR: a larger "
            "FFT size per step reads them.") in said, said
    assert not any("60 Hz)" in t for t in said), said
    assert any(f["text"].startswith("The 17.6 Hz tone is too low") for f in E.run_flags("tvl", r))
    q.close()


def test_a_level_sweep_says_when_its_tone_s_harmonic_lies_beyond_the_band_but_in_thd_s_reach(qa):
    """sweeps2-13: at 10 kHz and 96 kHz in the 20 Hz - 20 kHz band, H3 (30 kHz) is in THD (to 43.2 kHz) and out of THD+N:
    THD read -28.7 dB beside THD+N -51.4 dB, and help st_freq said 'The sweep warns at such steps' while it didn't. Said
    with and without the stop, and the band that takes it in."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    q = QA403(fake, settle_s=0.0, input_wiring="balanced", sample_rate=96000)
    q.connect()
    q.arm(0.0, output="balanced")
    s = cfg(tvl={"freq": 10000.0, "from": -30.0, "to": -20.0, "step": 10.0, "floor": "Off", "fft": 8192}, analyzer={"rate": 96000})
    # the tone plays at 9996.1 Hz: H2's lobe (19992 Hz, a bin from the top at 8192 points) crosses the top, and H3 is past it
    head = ("The 10 kHz tone's second harmonic sits on the band's top, 20 kHz: THD counts it (to 43.2 kHz), THD+N reads only "
            "a part of it and leaves out those above it. The 20-30k or 20-80k band takes it into THD+N.")
    raw, r = run(q, "tvl", s)
    assert [c["text"] for c in r["checks"] if "harmonic" in c["text"]] == [head], r["checks"]
    raw, r = run(q, "tvl", ST.validate_patch(s, {"tvl": {"stopAt": 1}}))
    assert [c["text"] for c in r["checks"] if "harmonic" in c["text"]] == [head + " The stop watches THD too."], r["checks"]
    raw, r = run(q, "tvl", ST.validate_patch(s, {"tvl": {"band": "20-80k"}}))
    assert not [c for c in r["checks"] if "harmonic" in c["text"]], r["checks"]
    q.close()


def test_a_level_sweep_says_thdn_reads_a_part_of_a_harmonic_on_the_band_top():
    """sweeps-07-b14-1: at 192 kHz and 32768 points the 10 kHz tone plays at 10001.95 Hz; its H2 (20.004 kHz) straddles the
    20 kHz top and THD+N read -44.8 dB of it (-37.0 with all of it, about -113 without), while the check said '20 kHz lies
    beyond the band's top, 20 kHz ... THD+N leaves it out' and named H2 alone, H3 at 30 kHz being past it too."""
    g = {"stopAt": "Off", "win": "Hann", "fft": 32768}
    out = [c["text"] for c in E._stop_reach_checks(g, 10001.9531, 192000, 20000.0, 32768)]
    assert out == ["The 10 kHz tone's second harmonic sits on the band's top, 20 kHz: THD counts it (to 86.4 kHz), THD+N reads "
                   "only a part of it and leaves out those above it. The 20-30k or 20-80k band takes it into THD+N."], out
    out = [c["text"] for c in E._stop_reach_checks(g, 11997.0703, 96000, 20000.0, 32768)]      # wholly past: H2 and up
    assert out == ["The 12 kHz tone's second harmonic, 24 kHz, and those above it lie beyond the band's top, 20 kHz: THD counts "
                   "them (to 43.2 kHz), THD+N leaves them out. The 20-30k or 20-80k band takes it into THD+N."], out
    assert E._stop_reach_checks(g, 5000.0, 96000, 20000.0, 32768) == []


def test_a_level_sweep_without_a_stop_still_says_its_harmonic_is_past_every_figure(qa):
    s = cfg(tvl={"freq": 8000.0, "from": -40, "to": -30, "step": 10, "fft": 8192, "floor": "Off"})
    raw, r = run(qa, "tvl", s)
    assert [c["text"] for c in r["checks"] if "harmonic" in c["text"]] == [
        "The 8 kHz tone's third harmonic, 24 kHz, lies beyond 21.6 kHz, the reach of THD and THD+N at this rate: symmetrical "
        "clipping can't be seen there, only even-order distortion. 96 kHz reaches it."], r["checks"]


def test_step_points():
    s = ST.defaults()
    assert len(E.step_points(s["tvf"], "tvf")) == 31
    assert E.step_points(dict(s["tvf"], pts="ISO"), "tvf")[:3] == [25, 40, 63]            # every other third, anchored on 1 kHz
    assert E.step_points(s["tvl"], "tvl") == [float(v) for v in range(-40, 1, 2)]
    assert len(E.step_points(dict(s["tvf"], pts="10", spacing="Linear"), "tvf")) == 10


def test_the_waveform_is_triggered_and_the_residual_is_the_distortion():
    import math
    from app import engine as E
    from app import settings as ST
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.0, 0.2))   # H3 -40 dB at -10 dBV
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["thd"].update(level=-10.0, fft=32768, range=0, xtalk="Off")
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    w = r["graph"]["waveform"]
    assert w["trigger"] and w["ms"] >= 10
    peak = math.sqrt(2) * 10 ** (-10 / 20)
    assert abs(w["L"][0]) < 0.02 * peak and w["L"][1] > w["L"][0]          # starts on a rising zero crossing
    thdn = 10 ** (r["channels"]["L"]["thdn"] / 20)
    fund = 10 ** (r["channels"]["L"]["fundamental"] / 20)
    assert w["residualRms"]["L"] == pytest.approx(thdn * fund, rel=0.05)    # the residual is the THD+N, in volts
    assert max(abs(v) for v in w["rL"]) < 0.05 * peak


def test_impulse_step_and_waterfall_from_the_log_sweep():
    import numpy as np
    from app import engine as E
    from app import settings as ST
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    raw = E.acquire_fr(E.Ctx(qa, s))
    r = E.analyse_fr(raw, s)
    L = r["channels"]["L"]
    assert L["stepOvershootPct"] < 0.5 and L["stepRiseUs"] == pytest.approx(r["stepRiseFloorUs"], rel=0.05)
    assert len(r["graph"]["csd"]["L"]["db"]) == E.CSD_SLICES
    # a lightly damped 4 kHz resonance put into the recording rings at its damped frequency
    y = raw.arrays["L"].astype(float)
    f = np.fft.rfftfreq(len(y), 1 / 48000)
    f0, z = 4000.0, 0.2
    raw.arrays["L"] = np.fft.irfft(np.fft.rfft(y) * f0 ** 2 / (f0 ** 2 - f ** 2 + 2j * z * f0 * f), len(y)).astype(np.float32)
    L = E.analyse_fr(raw, s)["channels"]["L"]
    assert L["ringKhz"] == pytest.approx(f0 * np.sqrt(1 - z * z) / 1000, rel=0.02) and L["stepOvershootPct"] > 30


def test_harmonics_against_frequency_from_one_log_sweep():
    import math
    import numpy as np
    from app import engine as E
    from app import settings as ST
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    a2, a3, level = 0.02, 0.03, -6.0
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(a2, a3))
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["fr"].update(level=level, len=262144)
    r = E.analyse_fr(E.acquire_fr(E.Ctx(qa, s)), s)
    A = math.sqrt(2) * 10 ** (level / 20)
    lift = 20 * math.log10(1 + 0.75 * a3 * A * A)                 # the cubic term lifts the fundamental itself
    hm = r["graph"]["harm"]["L"]
    f = np.array(hm["f"])
    band = (f >= 100) & (f <= 2000)                                  # (the simulator has no anti-alias filter: above, its
                                                                     # cubic term folds back past half the rate)
    h2 = np.array([v for v, b in zip(hm["h2"], band) if b])
    h3 = np.array([v for v, b in zip(hm["h3"], band) if b])
    assert np.max(np.abs(h2 - (20 * math.log10(a2 * A / 2) - lift))) < 0.1
    assert np.max(np.abs(h3 - (20 * math.log10(a3 * A * A / 4) - lift))) < 0.1


def test_normalised_thd_undoes_a_roll_off():
    import math
    from app import engine as E
    # A device whose gain falls 6 dB an octave above 5 kHz, with H2 at -40 dBc before its roll-off: at a 4 kHz tone the
    # measured H2 (8 kHz) reads lower by the gain lost between 4 and 8 kHz; normalised, it is -40 again.
    def gain(f):
        return -10 * math.log10(1 + (f / 5000.0) ** 2)
    steps = []
    for f in (1000.0, 2000.0, 4000.0, 8000.0, 16000.0):
        h2 = -40.0 + gain(2 * f) - gain(f)
        steps.append({"f": f, "L": {"gain": gain(f), "hAll": [[2, h2], [3, None]]}, "R": None})
    E.normalise_thd(steps, "L")
    for st in steps:
        if 2 * st["f"] <= 16000 * 1.05:
            assert st["L"]["thdNorm"] == pytest.approx(-40.0, abs=0.3)
        else:
            assert st["L"]["thdNorm"] is None                  # H2 above the sweep's top: nothing to correct by


def test_noise_density_and_the_468_weighting():
    import math
    import numpy as np
    from app import engine as E
    from app import settings as ST
    from qa403 import QA403
    from qa403 import measure as M
    from qa403.fake import FakeAnalyzer
    db = lambda f, at=1000.0: 10 * math.log10(M.itu468_weighting(np.array([f]), at)[0])   # noqa: E731
    assert db(1000) == pytest.approx(0, abs=0.01) and db(6300) == pytest.approx(12.2, abs=0.1)
    assert db(31.5) == pytest.approx(-29.9, abs=0.2) and db(2000, 2000.0) == pytest.approx(0, abs=0.01)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.defaults()
    s["noise"].update(fft=65536, range=0, avg=8, extGain=20.0)
    r = E.analyse_noise(E.acquire_noise(E.Ctx(qa, s)), s)
    d = r["channels"]["L"]["density"]
    white = 10 ** (-116.7 / 20) / math.sqrt(19980) * 1e9           # the simulator's floor on 0 dBV, spread flat
    assert d["at"]["1000"] == pytest.approx(white, rel=0.05)
    assert d["input"]["1000"] == pytest.approx(d["at"]["1000"] / 10, rel=1e-3)
    assert r["channels"]["L"]["itu468"] > r["channels"]["L"]["unweighted"]   # white noise: 468 lifts it (+12 dB at 6.3k)


def test_other_peaks_name_hum_and_a_whine_and_leave_noise_alone():
    from qa403 import measure as M
    fs, n = 48000, 65536
    t = np.arange(n) / fs
    rng = np.random.default_rng(7)
    sigma = 2e-5                                                       # white noise, about -81 dBV in the band (an analyzer's floor; 20 dB lower, a tone's far sidelobes stand over it)
    f0 = 1365 * fs / n                                                 # the analyzer's own tone sits on a bin: Hann then leaks nothing past its lobe
    clean = 0.3 * np.sin(2 * np.pi * f0 * t) + 0.003 * np.sin(2 * np.pi * 2 * f0 * t)   # a tone and its H2
    hum = 2e-5 * np.sin(2 * np.pi * 60 * t) + 6e-6 * np.sin(2 * np.pi * 180 * t) + 3e-6 * np.sin(2 * np.pi * 15625 * t)
    false = []
    for seed in range(40):                                             # noise alone: one false spur in 2000 spectra by design
        x = clean + sigma * np.random.default_rng(seed).standard_normal(n)
        false += E.spurs(M.spectrum(x, fs), f0, 60.0)
    assert not false, [(p["hz"], p["above"]) for p in false]            # seeded; 0.02 expected in 40 (at 1 in 20, 2)
    x = clean + hum + sigma * rng.standard_normal(n)
    found = E.spurs(M.spectrum(x, fs), f0, 60.0)
    assert [p["what"] for p in found] == ["mains × 1", "mains × 3", "spur"]
    for p, hz, peak in zip(found, (60, 180, 15625), (2e-5, 6e-6, 3e-6)):          # levels in RMS, wherever the bins fall
        assert abs(p["hz"] - hz) < 0.3 and abs(p["dbv"] - M.dbv(peak / np.sqrt(2))) < 0.3
        assert abs(p["dbc"] - 20 * np.log10(peak / 0.3)) < 0.3
    assert not any(abs(p["hz"] - 2000) < 5 for p in found)             # harmonics are left to the harmonic table
    # averaged spectra (Noise & hum): no tone, so no dBc
    blocks = [hum[:16384] + sigma * rng.standard_normal(16384) for _ in range(8)]
    found = E.spurs(M.average_spectra(blocks, fs), None, 60.0)
    assert {p["what"] for p in found} >= {"mains × 1", "mains × 3", "spur"} and all(p["dbc"] is None for p in found)
    # a coarse FFT (11.7 Hz bins) doesn't call a 17.5 kHz whine "mains x 292"
    x = hum[:4096] * 0 + 1e-5 * np.sin(2 * np.pi * 17500 * t[:4096]) + sigma * rng.standard_normal(4096)
    found = E.spurs(M.spectrum(x, fs), None, 60.0)
    assert [p["what"] for p in found if abs(p["hz"] - 17500) < 20] == ["spur"]


def test_the_simulator_s_hum_shows_in_other_peaks():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(60.0, 3e-5), (17500.0, 2e-6)])
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.defaults()
    s["thd"].update(fft=32768, xtalk="Off", range=0, level=-10)
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    for c in "LR":
        got = {p["what"]: p for p in r["channels"][c]["spurs"]}
        assert abs(got["mains × 1"]["dbv"] - 20 * np.log10(3e-5)) < 0.3
        assert abs(got["spur"]["hz"] - 17500) < 1 and abs(got["spur"]["dbv"] - 20 * np.log10(2e-6)) < 0.5


def test_phase_delay_of_a_known_roll_off():
    from qa403.dut import FeedbackLoop
    fake = FakeAnalyzer(jig=FeedbackLoop(t0=1.0, lo=(), hi=(5000.0,), mode="broken"))   # IN R: one pole at 5 kHz
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    s = ST.defaults()
    s["path"].update(mode="Unbalanced")
    s = ST.validate_patch(s, {"fr": {"len": 131072, "level": -10.0, "range": 6, "ref": "Right input", "view": "Phase delay"}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    g = r["graph"]["rel"]                       # L over R = 1 + jf/5k: a lead, so a negative phase delay; delays cancel
    f = np.array(g["f"])
    for hz in (100.0, 1000.0, 10000.0):
        want = -np.arctan(hz / 5000.0) / (2 * np.pi * hz) * 1e6
        assert np.interp(hz, f, g["pd"]) == pytest.approx(want, abs=0.3)
    assert np.interp(1000.0, f, g["pd"]) == pytest.approx(-31.4, abs=0.3)
    assert all("pd" in r["graph"][c] for c in "LR") and r["channels"]["R"]["pd20kUs"] is not None
    assert E._phase_delay([100.0, 1000.0], [180.0, 180.0])[0] == pytest.approx(5000.0)    # inverted: half a cycle late, as the help says
    assert ST.validate_patch(ST.defaults(), {"thd": {"units": "W"}, "noise": {"units": "W"}})["thd"]["units"] == "W"


def test_the_spectrogram_shows_a_burst_in_its_own_row():
    import base64
    fs, nfft, nb = 48000, 4096, 12
    rng = np.random.default_rng(3)
    blocks = rng.standard_normal((nb, nfft)) * 1e-6
    t = np.arange(nfft) / fs
    blocks[5] += 0.01 * np.sin(2 * np.pi * 3000 * t)            # a 3 kHz burst in block 5 alone
    g = E.spectrogram_graph({"L": blocks, "R": blocks}, fs, "hann")
    grid = np.frombuffer(base64.b64decode(g["L"]), dtype=np.uint8).reshape(g["rows"], g["cols"]).astype(int) - g["offset"]
    col = int(np.log(3000 / g["fmin"]) / np.log(g["fmax"] / g["fmin"]) * g["cols"])
    assert g["rows"] == nb and g["dt"] == pytest.approx(nfft / fs)
    # each cell is its column's power mean: the burst reads its level less the bins it shares the column with (a floor
    # reads flat across the band, where the loudest bin tilted the colours 11 dB)
    bins_in_col = max(1, int(round(3000 * (np.exp(np.log(g["fmax"] / g["fmin"]) / g["cols"]) - 1) / (fs / nfft))))
    assert grid[5, col] == pytest.approx(20 * np.log10(0.01 / np.sqrt(2)) - 10 * np.log10(bins_in_col), abs=3.0)
    assert np.delete(grid[:, col], 5).max() < grid[5, col] - 50                               # nowhere else
    many = E.spectrogram_graph({"L": np.zeros((400, 1024)), "R": np.zeros((400, 1024))}, fs, "hann")
    assert many["merge"] == 3 and many["rows"] == 133                                         # merged to fit 160 rows
    assert E.spectrogram_graph({"L": blocks[:3], "R": blocks[:3]}, fs, "hann") is None        # too few blocks
    from app.controller import LiveBench
    assert LiveBench._keep({"avg": 100, "fft": 1048576}) == 8 and LiveBench._keep({"avg": 16, "fft": 8192}) == 16
    s = ST.validate_patch(ST.defaults(), {"noise": {"avg": 1000, "fft": 4096, "view": "Spectrogram"}})
    assert s["noise"]["avg"] == 1000


def test_peak_hold_keeps_a_burst_the_average_hides():
    from qa403 import measure as M
    fs, n = 48000, 8192
    rng = np.random.default_rng(5)
    blocks = [rng.standard_normal(n) * 1e-6 for _ in range(16)]
    blocks[3] = blocks[3] + 0.001 * np.sin(2 * np.pi * 5000 * np.arange(n) / fs)      # one block of 16 has a burst
    sp = M.average_spectra(blocks, fs, "hann")
    k = int(round(5000 / sp.bin_hz))
    assert 20 * np.log10(sp.peak_amp[k] / sp.amp[k]) == pytest.approx(10 * np.log10(16), abs=0.5)   # the average: 1/16 of it
    g = E.spectrum_graph({"L": sp, "R": sp}, fs)
    assert "Lpk" in g and max(g["Lpk"]) > max(g["Lmx"]) + 100                            # tenths of a dB: 12 dB higher
    one = E.spectrum_graph({"L": M.spectrum(blocks[0], fs), "R": M.spectrum(blocks[0], fs)}, fs)
    assert "Lpk" not in one                                                               # one block: nothing to hold
    sync = M.average_spectra(blocks, fs, "hann", "sync")
    assert sync.peak_amp[k] == pytest.approx(sp.peak_amp[k], rel=1e-9)


def test_every_report_view_of_the_stepped_sweeps_draws(qa):
    pytest.importorskip("matplotlib")
    from app import plots
    s = cfg(tvf={"pts": "1", "fft": 8192, "level": -10.0, "settle": None}, tvl={"from": -30, "to": -10, "step": 10, "fft": 8192})
    for m in ("tvf", "tvl"):
        r = E.ANALYSE[m](E.ACQUIRE[m](E.Ctx(qa, s)), s)
        for view in plots.VIEWS[m]:
            assert plots.render_png(m, r, s, view=view, width=400, height=240)[:4] == b"\x89PNG", (m, view)


def test_black_and_white_dashes_the_right_channel_and_notes_draw(qa):
    mpl = pytest.importorskip("matplotlib")
    mpl.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots
    s = cfg(fr={"len": 65536, "level": -6.0, "range": 6})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    fig, ax = plt.subplots()
    plots.draw(ax, "fr", r, s, "gain", "bw", [{"view": "Gain", "x": 1000, "y": 0, "text": "flat"}, {"view": "Phase", "x": 1000, "y": 0, "text": "elsewhere"}])
    right = [ln for ln in ax.get_lines() if ln.get_label() == "IN R"]
    left = [ln for ln in ax.get_lines() if ln.get_label() == "IN L"]
    assert right and right[0].get_linestyle() != "-" and left[0].get_linestyle() == "-"
    texts = [c.get_text() for c in ax.texts]
    assert "1. flat" in texts and "elsewhere" not in texts                     # a note shows on its own view only
    plt.close(fig)
    assert plots.view_label("fr", "gain") == "Gain" and plots.view_label("imd", "imd") == "" and plots.default_view("imd", s) == "imd"


def test_the_glitch_catcher_finds_a_crackle_not_the_noise_or_the_distortion():
    fs, n = 48000, 32768
    t = np.arange(n) / fs
    rng = np.random.default_rng(11)
    tone = 0.5 * np.sin(2 * np.pi * 1000 * t)
    for seed in range(20):                                              # a clean tone with noise: never
        x = tone + 2e-6 * np.random.default_rng(seed).standard_normal(n)
        assert E.glitches(x, fs, 1000.0) is None
    x = tone + 2e-6 * rng.standard_normal(n)
    x[20000] += 0.003                                                   # one 3 mV crackle
    g = E.glitches(x, fs, 1000.0)
    assert g is not None and g["at"] == pytest.approx(20000 / fs, abs=1e-4) and g["peakV"] == pytest.approx(0.003, rel=0.1)
    assert g["clusters"] == 1 and len(g["snippet"]) > 10
    # crossover distortion: a kink at every zero crossing, every cycle: the device's own, not a glitch
    xo = np.sign(tone) * np.maximum(np.abs(tone) - 0.002, 0) + 2e-6 * rng.standard_normal(n)
    assert E.glitches(xo, fs, 1000.0) is None
    hum = 1e-4 * np.sin(2 * np.pi * 60 * t) + 2e-6 * rng.standard_normal(n)  # no tone: a pop in the noise
    assert E.glitches(hum, fs, None) is None
    hum[5000] -= 0.001
    assert E.glitches(hum, fs, None)["at"] == pytest.approx(5000 / fs, abs=1e-4)



def test_sinad_and_enob_follow_thdn(qa):
    s = cfg(thd={"fft": 16384, "level": -6.0, "range": 6, "xtalk": "Off"})
    _, r = run(qa, "thd", s)
    ch = r["channels"]["L"]
    assert ch["sinad"] == pytest.approx(-ch["thdn"], abs=1e-3)
    assert ch["enob"] == pytest.approx((ch["sinad"] - 1.76) / 6.02, abs=2e-3) and 15 < ch["enob"] < 20


def test_residual_levels_and_the_wideband_meter(qa):
    s = cfg(thd={"fft": 32768, "level": -6.0, "range": 6, "xtalk": "Off"})
    _, r = run(qa, "thd", s)
    ch = r["channels"]["L"]
    assert ch["thdnLevel"] == pytest.approx(ch["fundamental"] + ch["thdn"], abs=0.01)
    assert ch["noiseLevel"] == pytest.approx(ch["fundamental"] - ch["snr"], abs=0.01)
    assert ch["rmsWide"] == pytest.approx(-6.0, abs=0.02) and ch["crest"] == pytest.approx(3.01, abs=0.05)
    assert ch["peakV"] == pytest.approx(10 ** (-6 / 20) * np.sqrt(2), rel=0.01)
    # the density with the tone on agrees with the simulator's floor: FLOOR_DBV over 19.98 kHz on the +6 dBV range
    from qa403.fake import FLOOR_DBV
    want = 10 ** (FLOOR_DBV[6] / 20) / np.sqrt(19980.0) * 1e9
    assert ch["density"]["at"]["1000"] == pytest.approx(want, rel=0.12)


def test_even_odd_and_group_harmonics():
    assert E.harmonic_groups([(2, -40.0), (3, -60.0), (4, -80.0), (5, float("-inf")), (6, None)], 2, 3) == {
        "even": pytest.approx(10 * np.log10(1e-4 + 1e-8), abs=1e-3), "odd": pytest.approx(-60.0), "group": pytest.approx(10 * np.log10(1e-4 + 1e-6), abs=1e-3)}
    assert E.harmonic_groups([(2, float("-inf"))])["even"] is None
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.01, 0.0))     # second order only
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = cfg(thd={"fft": 32768, "level": -6.0, "range": 6, "xtalk": "Off", "hFrom": 2, "hTo": 2},
            tvf={"pts": "1", "fft": 8192, "level": -6.0, "settle": None, "range": 6})
    _, r = run(q, "thd", s)
    ch = r["channels"]["L"]
    assert ch["thdEven"] == pytest.approx(ch["thd"], abs=0.2) and (ch["thdOdd"] is None or ch["thdOdd"] < ch["thdEven"] - 30)
    assert ch["thdGroup"] == pytest.approx(ch["harmonics"][0]["dbc"], abs=0.05) and r["harmonicGroup"] == [2, 2]
    _, r = run(q, "tvf", s)
    st = r["steps"][len(r["steps"]) // 2]["L"]
    assert st["even"] == pytest.approx(st["thd"], abs=0.3) and len(st["hNorm"]) == 4
    assert st["hNorm"][0] == pytest.approx(st["h"][0], abs=0.2)             # a flat device: nothing to correct


def test_the_harmonics_list_goes_to_h20_with_phase_against_the_fundamental():
    # y = x + a2 x^2 + a3 x^3 on a sine: H2 is -(a2 A^2 / 2) cos 2wt = sin(2wt - 90), H3 is -(a3 A^3 / 4) sin 3wt = sin(3wt + 180)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.01, 0.01))
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = cfg(thd={"fft": 32768, "level": -6.0, "range": 6, "xtalk": "Off"})
    _, r = run(q, "thd", s)
    hs = {h["n"]: h for h in r["channels"]["L"]["harmonics"]}
    assert max(hs) == 20 and hs[2]["phase"] == pytest.approx(-90.0, abs=1.0)
    assert abs(abs(hs[3]["phase"]) - 180.0) < 1.0
    assert hs[15]["dbc"] is None and hs[15]["phase"] is None and hs[15]["floorDbc"] is not None
    assert E.harmonic_phase(np.sin(2 * np.pi * 1000 * np.arange(4800) / 48000) + 0.1 * np.sin(2 * np.pi * 3000 * np.arange(4800) / 48000 + 0.5),
                            1000.0, 3, 48000) == pytest.approx(np.degrees(0.5), abs=0.05)


def test_exponential_averaging_in_the_engine():
    assert E.exp_weights({"avgType": "Power", "avg": 4}, 8) is None
    w = E.exp_weights({"avgType": "Exponential", "avg": 4}, 3)
    assert list(w) == pytest.approx([0.5625, 0.75, 1.0])
    from app.controller import LiveBench
    assert LiveBench._keep({"avg": 8, "fft": 8192, "avgType": "Exponential"}) == 32 and LiveBench._keep({"avg": 8, "fft": 8192}) == 8


def test_weighting_names_riaa_and_the_user_curve_on_top():
    uw = {"name": "x", "points": [[10, -3.0], [30000, -3.0]]}
    assert E.weighting_of({"weight": "RIAA"}) == "RIAA" and E.weighting_of({"weight": "RIAA inv"}) == "RIAA inv"
    both = E.weighting_of({"weight": "A", "weightUser": "On"}, {"userWeighting": uw})
    assert both.startswith("A+user:") and E.weighting_of({"weight": "None", "weightUser": "On"}, {"userWeighting": uw}).startswith("user:")
    with pytest.raises(E.MeasureError, match="user curve"):                      # no curve: refused, not silently the standard one
        E.weighting_of({"weight": "A", "weightUser": "On"}, {})


def test_snr_measured_with_the_generator_off_ein_and_dynamic_range():
    from qa403.fake import FLOOR_DBV
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_noise=1e-4)   # -80 dBV of its own
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = cfg(thd={"fft": 32768, "level": -20.0, "range": "Auto", "xtalk": "Off", "snr": "Measured"})
    raw, r = run(q, "thd", s)
    ch = r["channels"]["L"]
    assert {"nL", "nR", "dL", "dR"} <= set(raw.arrays)
    assert ch["noiseOff"] == pytest.approx(-80.0, abs=0.5)                 # the device's noise, the analyzer's well under
    assert ch["snrMeasured"] == pytest.approx(0.0 - ch["noiseOff"], abs=0.1) and ch["snrMeasured"] == pytest.approx(80.0, abs=0.5)
    assert ch["ein"] == pytest.approx(ch["noiseOff"] - 20.0, abs=0.1)        # referred to its input: 20 dB of gain off
    assert ch["dynamicRange"] == pytest.approx(80.0, abs=1.0)                # noise-limited here, so the same as SNR
    assert ch["dynamicRangeRef"] == pytest.approx(ch["fundamental"], abs=1e-3)     # measured from the tone's own level, and says so
    assert r["channels"]["R"]["snrMeasured"] is not None and ch["snrRange"] == 0
    s2 = cfg(thd={"fft": 32768, "level": -20.0, "range": "Auto", "xtalk": "Off"})
    _, r2 = run(q, "thd", s2)
    assert "snrMeasured" not in r2["channels"]["L"]


def test_the_sweeps_read_the_noise_floor_with_the_generator_off(qa):
    s = cfg(tvf={"pts": "1", "fft": 8192, "level": -10.0, "settle": None, "start": 100, "stop": 5000},
            tvl={"from": -40, "to": 0, "step": 10, "fft": 8192})
    raw, r = run(qa, "tvf", s)
    assert raw.meta["floor_ranges"] == [0] and raw.arrays["fL"].shape == (1, 8192)
    assert r["floors"][0]["range"] == 0 and r["floors"][0]["L"] < -95
    for st in r["steps"]:
        # the floor sits at or under THD+N at every step, and it is the floor's level less the tone's
        assert st["L"]["floor"] <= st["L"]["thdn"] + 1.0
        assert abs(st["L"]["floor"] - (st["L"]["floorLevel"] - st["L"]["fundamental"])) < 0.02
    raw, r = run(qa, "tvl", s)
    assert len(raw.meta["floor_ranges"]) == len({st["inputRange"] for st in r["steps"]}) == len(r["floors"])
    lo, hi = r["steps"][0]["L"], r["steps"][-1]["L"]
    assert lo["floor"] > hi["floor"] + 25                 # 40 dB more tone: the floor falls against it
    assert abs(lo["floor"] - lo["thdn"]) < 2.5            # down at -40 dBV the loopback reads its own noise
    raw, r = run(qa, "tvl", ST.validate_patch(s, {"tvl": {"floor": "Off"}}))
    assert "fL" not in raw.arrays and r["floors"] is None and "floor" not in r["steps"][0]["L"]


def test_a_level_sweep_is_drawn_against_what_you_choose(qa):
    plots = pytest.importorskip("app.plots")
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    s = cfg(tvl={"from": -30, "to": -10, "step": 10, "fft": 8192})
    raw, r = run(qa, "tvl", s)
    assert plots.tvl_axis(r, "As set") == "gen" and plots.tvl_axis(r, "Output volts") == "V"
    assert plots.tvl_axis(r, "Output watts") == "V"                       # no load named: volts
    assert plots.tvl_axis(dict(r, loadOhms=8.0), "Output watts") == "W"
    assert plots.tvl_axis(dict(r, drive={"unit": "W"}, loadOhms=8.0), "As set") == "W"
    for choice, label, x0 in (("Generator level", "dBV at the device", -30.0), ("Output level", "dBV at the output", r["steps"][0]["L"]["level"]),
                              ("Output volts", "volts RMS at the output", r["steps"][0]["L"]["volts"])):
        fig, ax = plt.subplots()
        plots.draw(ax, "tvl", r, ST.validate_patch(s, {"tvl": {"xAxis": choice}}), "thdn")
        assert ax.get_xlabel() == label and abs(ax.lines[0].get_xdata()[0] - x0) < 1e-6
        plt.close(fig)


def test_distortion_axis_in_percent(qa):
    plots = pytest.importorskip("app.plots")
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    s = cfg(tvl={"from": -30, "to": -10, "step": 10, "fft": 8192, "dist": "%"})
    raw, r = run(qa, "tvl", s)
    fig, ax = plt.subplots()
    plots.draw(ax, "tvl", r, s, "thdn")
    fig.canvas.draw()
    assert ax.get_ylabel() == "%" and ax.yaxis.get_major_formatter()(-40, 0) == "1" and ax.yaxis.get_major_formatter()(-100, 0) == "0.001"
    plt.close(fig)
    fig, ax = plt.subplots()
    plots.draw(ax, "tvl", r, s, "gain")
    assert ax.get_ylabel() == "dB"                     # gain keeps its own unit
    plt.close(fig)


def test_sweep_averages_and_adaptive_fft(qa):
    assert SW.adaptive_n(20.0, 48000, 8192) == 131072 and SW.adaptive_n(1000.0, 48000, 8192) == 8192
    assert SW.adaptive_n(5.0, 48000, 8192) == SW.ADAPT_MAX
    s = cfg(tvf={"pts": "1", "fft": 8192, "level": -10.0, "settle": None, "start": 20, "stop": 5000, "fftMode": "Adaptive", "avg": 2})
    raw, r = run(qa, "tvf", s)
    assert raw.arrays["L"].ndim == 1                              # steps of different lengths, end to end
    sizes = [st["fft"] for st in r["steps"]]
    assert sizes[0] == 131072 and sizes[-1] == 8192 and sizes == sorted(sizes, reverse=True)
    assert all(st["averages"] == 2 for st in r["steps"])
    assert sum(2 * n for n in sizes) == len(raw.arrays["L"])
    for st in r["steps"]:
        assert round(st["f"] * st["fft"] / 48000) >= 32 or st["fft"] == SW.ADAPT_MAX
        assert abs(st["L"]["gain"]) < 0.02 and abs(st["L"]["phase"]) < 0.2 and st["L"]["thdn"] < -80
    pv = E.step_preview(raw, 0)
    assert pv["f"] == r["steps"][0]["f"] and pv["spectrum"]["cols"] > 0
    assert not any("too low for this FFT size" in c["text"] for c in r["checks"])           # no harmonic above the noise isn't that
    raw, r = run(qa, "tvf", ST.validate_patch(s, {"tvf": {"fftMode": "Fixed", "avg": 1, "floor": "Off"}}))
    assert any("too low for this FFT size" in c["text"] for c in r["checks"])               # 20 Hz on bin 3 of an 8k FFT is
    # averaging steadies the floor: THD+N scatters less from step to step with 8 averages than with 1
    def scatter(avg):
        s = cfg(tvl={"from": -60, "to": -58, "step": 0.1, "fft": 8192, "avg": avg, "floor": "Off"})
        raw, r = run(qa, "tvl", s)
        v = [st["L"]["thdn"] + st["L"]["fundamental"] for st in r["steps"]]       # the residual as a level: the same at each
        assert raw.arrays["L"].shape[1] == 8192 * avg
        return float(np.std(v))
    assert scatter(8) < scatter(1) * 0.7


def test_sweep_points_any_number_and_your_own_list(qa):
    assert ST.parse_list("20, 50  100;1k 2.5k, 100m") == [20, 50, 100, 1000, 2500, 0.1]
    for bad in ("20, abc", "1k2", "20,, x"):
        with pytest.raises(ValueError):
            ST.parse_list(bad)
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"tvf": {"list": "20, fifty"}})
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"tvf": {"list": "0.5, 100"}})          # under 1 Hz
    g = dict(ST.defaults()["tvf"], start=100.0, stop=1600.0)
    assert len(E.step_points(dict(g, pts="PPO", perOct=24.0), "tvf")) == 97
    assert len(E.step_points(dict(g, pts="N", count=7.0), "tvf")) == 7
    assert E.step_points(dict(g, pts="Custom", list="1k, 100, 30000"), "tvf") == [1000.0, 100.0, 30000.0]
    with pytest.raises(E.MeasureError):
        E.step_points(dict(g, pts="PPO", perOct=96.0, start=20.0, stop=20000.0), "tvf")       # 958 points
    s = cfg(tvf={"pts": "Custom", "list": "1k, 100, 30000, 5k", "fft": 8192, "level": -10.0, "settle": None, "floor": "Off"})
    raw, r = run(qa, "tvf", s)
    assert [round(st["set"]) for st in r["steps"]] == [1000, 100, 5000]            # as typed; 30 kHz is above 0.45 x 48 kHz


def test_response_against_any_frequency_with_limit_crossings_and_marks():
    from qa403.dut import HighPass
    f = np.geomspace(10, 40000, 400)
    hp = 20 * np.log10(1 / np.sqrt(1 + (30.0 / f) ** 2))                # a first-order high-pass at 30 Hz
    lp = 20 * np.log10(1 / np.sqrt(1 + (f / 20000.0) ** 2))             # and a low-pass at 20 kHz
    b = E.limit_band(f, hp + lp, 1000.0, 3.0)
    assert not b["lo"]["beyond"] and b["lo"]["hz"] == pytest.approx(30.0, rel=0.02) and b["hi"]["hz"] == pytest.approx(20000.0, rel=0.02)
    b = E.limit_band(f, hp + lp, 1000.0, 30.0)
    assert b["lo"]["beyond"] and b["hi"]["beyond"] and b["lo"]["hz"] == pytest.approx(10.0)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=6.0, dut_hp=HighPass(100.0))
    qa = QA403(fake, relock_s=0)
    qa.connect(); qa.arm(0.0, output="balanced")
    s = cfg(fr={"level": -20.0, "range": "Auto", "normHz": 100.0, "marks": "100, 1k, 50, 90k"})
    raw, r = run(qa, "fr", s)
    L = r["channels"]["L"]
    assert r["refHz"] == 100.0 and L["gain1k"] == pytest.approx(6.0, abs=0.1) and L["gainRef"] == pytest.approx(6.0 - 3.01, abs=0.15)
    assert L["flatMax"] == pytest.approx(3.0, abs=0.15)                 # the passband sits 3 dB above the corner
    at = {a["hz"]: a for a in L["at"]}
    assert at[100.0]["gain"] == pytest.approx(0.0, abs=1e-3) and at[1000.0]["gain"] == pytest.approx(3.0, abs=0.15)
    assert at[50.0]["abs"] == pytest.approx(6.0 - 6.99, abs=0.2) and at[90000.0]["gain"] is None
    i100 = int(np.argmin(np.abs(np.array(r["graph"]["L"]["f"]) - 100.0)))
    assert abs(r["graph"]["L"]["gain"][i100]) < 0.15                    # the graph reads 0 dB at the reference
    v = E.verdict("fr", r, {"fr": 1.0})
    assert v["metric"] == "Deviation from 100 Hz" and not v["pass"]
    w = v["within"]["L"]
    assert 60 < w["lo"]["hz"] < 100 and 100 < w["hi"]["hz"] < 200 and not w["hi"]["beyond"]
    s2 = ST.validate_patch(s, {"fr": {"normHz": 1000.0}})
    v = E.verdict("fr", E.analyse_fr(raw, s2), {"fr": 1.0})
    assert v["metric"] == "Deviation from 1 kHz" and v["within"]["L"]["hi"]["beyond"] and 150 < v["within"]["L"]["lo"]["hz"] < 250
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(s, {"fr": {"marks": "20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 130, 140"}})


def test_bode_nyquist_and_nichols_of_a_plain_response(qa):
    s = cfg(fr={"level": -10.0})
    raw, r = run(qa, "fr", s)
    p = r["graph"]["plane"]["L"]
    assert p["label"] == "L" and len(p["f"]) == len(p["gain"]) == len(p["phase"]) > 50
    i = int(np.argmin(np.abs(np.array(p["f"]) - 1000.0)))
    assert abs(p["gain"][i]) < 0.05 and abs(p["phase"][i]) < 1.0            # a loopback: 1 at an angle of 0
    assert "plane" not in E.analyse_fr(raw, ST.validate_patch(s, {"fr": {"loop": "On"}}))["graph"]
    plots = pytest.importorskip("app.plots")
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    for view in ("bode", "nyquist", "nichols"):
        fig, ax = plt.subplots()
        assert plots.draw(ax, "fr", r, s, view) == view
        assert len(ax.lines) >= 2
        if view == "bode":
            assert len(fig.axes) == 2 and fig.axes[1].get_ylabel().startswith("degrees")
        plt.close(fig)


def test_the_impulse_gate_leaves_a_late_echo_out():
    fs, n = 48000, 1 << 16
    h = np.zeros(n)
    h[0] = 1.0
    h[int(0.020 * fs)] = 0.5                               # an echo 20 ms late, 6 dB down: a comb 9.5 dB peak to peak
    f, g, p, own = M.gated_response(h, fs, 0.010, 20.0, 20000.0, 24)
    assert f[0] >= 100.0 and np.max(np.abs(g)) < 0.02 and np.max(np.abs(p)) < 0.2 and own == 0.0   # gated at 10 ms: flat, from 100 Hz
    f, g, p, _ = M.gated_response(h, fs, 0.100, 20.0, 20000.0, 96)
    assert f[0] < 25 and np.ptp(g[f < 2000]) > 6                                         # a gate that lets it in: the comb
    # through the app: a loopback reads the same gated or not, where the gate reaches
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect(); qa.arm(0.0, output="balanced")
    s = cfg(fr={"level": -10.0})
    raw, r = run(qa, "fr", s)
    assert r["gate"] is None
    r2 = E.analyse_fr(raw, ST.validate_patch(s, {"fr": {"gate": "On", "gateMs": 5.0}}))
    assert r2["gate"] == {"ms": 5.0, "lowHz": pytest.approx(200.0, rel=0.05)}
    assert r2["graph"]["L"]["f"][0] >= 200.0 and abs(r2["channels"]["L"]["gain1k"] - r["channels"]["L"]["gain1k"]) < 0.01
    assert r2["channels"]["L"]["flatMax"] - r2["channels"]["L"]["flatMin"] < 0.02


def test_waterfall_settings_and_burst_decay():
    fs, n = 48000, 1 << 16
    t = np.arange(n) / fs
    # a click, and a resonance at 2 kHz, Q 30, ringing after it
    f0, q = 2000.0, 30.0
    h = np.zeros(n)
    h[0] = 1.0
    h += 0.05 * np.exp(-np.pi * f0 * t / q) * np.sin(2 * np.pi * f0 * t)
    bd = E.burst_decay(h, fs, 20)
    f = np.array(bd["f"]); db = np.array(bd["db"])
    assert len(bd["periods"]) == E.BURST_SLICES and bd["periods"][-1] == pytest.approx(20 * 23 / 24, abs=0.01)
    assert f[0] == pytest.approx(60.0, rel=0.01)                 # 20 periods in a third of a second
    late = db[12]                                                # ten periods in
    i0 = int(np.argmin(np.abs(f - f0)))
    assert abs(f[int(np.argmax(late))] - f0) < 0.1 * f0          # the ridge is the resonance
    others = late[np.abs(np.log2(f / f0)) > 1]
    assert late[i0] > others.max() + 30                          # everything else is long gone
    assert db[0].max() == 0.0 and np.ptp(db[0][f < 1000]) < 0.5  # at time 0 it is the response: flat under the resonance
    # the waterfall follows its settings: a longer window reaches lower, the span sets the last slice
    views, read, csd = E.ir_views(h, fs, None, 10.0, 64.0, 12)
    assert len(csd["db"]) == 12 and csd["times"][-1] == pytest.approx(10 * 11 / 12, abs=0.01) and csd["f"][0] == pytest.approx(31.25, rel=0.01)
    views, read, csd8 = E.ir_views(h, fs)
    assert len(csd8["db"]) == 24 and csd8["f"][0] == pytest.approx(250.0, rel=0.01) and csd8["windowMs"] == 8.0
    last = np.array(csd["db"][-1]); fc = np.array(csd["f"])
    assert abs(fc[int(np.argmax(last))] - f0) < 0.1 * f0


def test_bands_add_the_spectrum_up(qa):
    s = cfg(thd={"freq": 1000.0, "level": -10.0, "fft": 32768})
    raw, r = run(qa, "thd", s)
    b = r["graph"]["bands"]
    assert b["perOctave"] == 3 and b["f"][0] == pytest.approx(19.95, abs=0.05) and b["f"][-1] == pytest.approx(19952.6, rel=1e-3)   # IEC base 10
    assert len(b["f"]) == 31 and 1000.0 in b["f"] and b["nominal"][0] == 20.0 and b["nominal"][-1] == 20000.0
    i = b["f"].index(1000.0)
    assert b["L"][i] == pytest.approx(-10.0, abs=0.05)                      # the tone, whole, in its band
    assert max(v for k, v in enumerate(b["L"]) if abs(k - i) > 1) < -80     # and nothing like it elsewhere
    total = 10 * np.log10(sum(10 ** (v / 10) for v in b["L"]))
    assert total == pytest.approx(r["channels"]["L"]["level"], abs=0.05)    # the bands add up to the level, 20 Hz to 20 kHz
    r1 = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"rta": "1"}}))
    assert r1["graph"]["bands"]["perOctave"] == 1 and len(r1["graph"]["bands"]["f"]) == 10
    # white noise climbs 3 dB an octave in bands of constant fraction
    rng = np.random.default_rng(5)
    sp = M.spectrum(rng.standard_normal(1 << 17) * 1e-3, 48000, "hann")
    bn = E.band_graph({"L": sp, "R": sp}, 48000, 1)
    slope = np.polyfit(np.log2(bn["f"]), bn["L"], 1)[0]
    assert slope == pytest.approx(3.01, abs=0.25)
    plots = pytest.importorskip("app.plots")
    pytest.importorskip("matplotlib")
    assert plots.render_png("thd", r, s, view="bands", width=500, height=260)[:4] == b"\x89PNG"


def test_the_scope_span_trigger_and_xy(qa):
    fs = 48000
    t = np.arange(48000) / fs
    # faded in over 1 ms, as a generator's burst is: a hard edge isn't band-limited, and the scope draws a short span
    # between its samples as the band-limited signal they stand for (with the ripple a hard edge brings)
    fade = np.clip((t - 0.2) / 0.001, 0, 1) * np.clip((0.25 - t) / 0.001, 0, 1)
    burst = 0.5 * np.sin(2 * np.pi * 1000 * t) * (0.5 - 0.5 * np.cos(np.pi * fade))
    g = E.scope_graph({"L": burst, "R": 0 * burst}, fs, None, "L", 20.0, "Rising", 0.1, "L")
    assert g["trig"] == {"kind": "Rising", "found": True, "level": 0.1, "ch": "L"} and g["ms"] == pytest.approx(20.0) and g["preMs"] == pytest.approx(2.0)
    i0 = int(round(g["preMs"] / 1000 / g["dt"]))
    assert max(abs(v) for v in g["L"][:i0 - 1]) < 0.1 and abs(g["L"][i0] - 0.1) < 1e-3 and g["L"][i0 + 2] > 0.1     # under the level, then the burst
    assert max(abs(v) for v in g["L"][:i0 // 2]) < 1e-3 and len(g["L"]) <= E.SCOPE_MAX_POINTS                       # silence before it
    assert E.scope_graph({"L": burst, "R": burst}, fs, None, "L", 20.0, "Falling", 5.0)["trig"]["found"] is False      # never that high
    assert E.edge_trigger(np.array([0.0, 0.0, 1.0, 0.0, -1.0, 0.0]), -0.5, False, 0, 2) == 4
    # drawn between its samples: a 17 kHz tone at 48 kHz (2.8 samples a cycle) is the sine it is, from its zero crossing
    for f in (17000.0, 20000.0, 1000.0):
        x = 0.5 * np.sin(2 * np.pi * f * np.arange(32768) / fs + 0.3)
        gw = E.scope_graph({"L": x, "R": x}, fs, f)
        y = np.array(gw["L"])
        assert gw["interp"] == E.SCOPE_UP and np.max(np.abs(y - 0.5 * np.sin(2 * np.pi * f * np.arange(len(y)) * gw["dt"]))) < 3e-5
        assert np.max(np.abs(gw["rL"])) < 3e-5
        ge = E.scope_graph({"L": x, "R": x}, fs, None, "L", None, "Falling", 0.2)
        assert abs(ge["L"][round(ge["preMs"] / 1000 / ge["dt"])] - 0.2) < 1e-3                 # on the level, between the samples
    assert E.scope_graph({"L": x, "R": x}, fs, 1000.0, "L", 200.0)["interp"] == 1                # a long span: every few samples
    free = E.scope_graph({"L": burst, "R": burst}, fs, None, "L", 5.0, "Free")
    assert free["preMs"] == 0 and free["trig"]["kind"] == "Free" and free["ms"] == pytest.approx(5.0)
    # through the page: the tone trigger still starts on a rising zero crossing, whatever the span
    s = cfg(thd={"freq": 1000.0, "level": -10.0, "fft": 8192, "scopeMs": 2})
    raw, r = run(qa, "thd", s)
    w = r["graph"]["waveform"]
    assert w["ms"] == pytest.approx(2.0) and w["trigger"] and abs(w["L"][0]) < 0.02 and w["L"][3] > w["L"][0] and "rL" in w
    r2 = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"trig": "Falling", "trigV": 0.2, "scopeMs": 5}}))
    w2 = r2["graph"]["waveform"]
    k = int(round(w2["preMs"] / 1000 / w2["dt"]))
    assert w2["trig"]["found"] and w2["L"][k - 1] > 0.2 >= w2["L"][k] - 0.01 and w2["preMs"] == pytest.approx(0.5)
    plots = pytest.importorskip("app.plots")
    pytest.importorskip("matplotlib")
    for view in ("xy", "waveform"):
        assert plots.render_png("thd", r2, s, view=view, width=400, height=300)[:4] == b"\x89PNG"


def test_a_short_sweep_claims_no_distortion_where_it_is_only_the_sweep_s_own_ringing():
    # On the bench (11 Nov 2026) the response sweep at 192 kHz, 0.34 s long, read THD -55 dB at 23 Hz through cables
    # alone: the sweep's band edges ring ahead of the main response, where the harmonics are looked for.
    def sweep(rate, **fake_kw):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=1e-6, **fake_kw)
        qa = QA403(fake, sample_rate=rate, relock_s=0)
        qa.connect()
        qa.arm(0.0, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"analyzer": {"rate": rate}, "fr": {"level": 0.0, "len": 65536}})
        r = E.analyse_fr(E.acquire_fr(E.Ctx(qa, s)), s)
        return r["channels"]["L"], r["graph"]["harm"]["L"]
    for rate in (48000, 192000):
        L, hm = sweep(rate)
        assert L["sweepThdMax"] is None or L["sweepThdMax"]["db"] < -100.0, (rate, L["sweepThdMax"])
        low = [v for f, v in zip(hm["f"], hm["thd"]) if f < 100 and v is not None]
        assert all(v < -100.0 for v in low), (rate, low)
    # the floor it shows says where it can't read: far higher at the bottom of the band for the short sweep
    floor = dict(zip([round(f) for f in hm["f"]], hm["floor"]))
    lowest = [v for f, v in floor.items() if f < 40 and v is not None]
    assert lowest and max(lowest) > -70.0
    # and a real second harmonic is still read where the sweep can read it
    L, hm = sweep(48000, distortion=(0.01, 0.0))
    assert L["sweepThd1k"] is not None and -50.0 < L["sweepThd1k"] < -35.0


def test_thd_above_thdn_is_explained_and_the_snr_stays_true_at_a_high_rate():
    # a 10 kHz tone at 96 kHz through a device with a third harmonic: H3 is at 30 kHz, counted in THD, outside the band
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.0, 0.02), noise=3e-6)
    qa = QA403(fake, sample_rate=96000, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"analyzer": {"rate": 96000}, "thd": {"freq": 10000.0, "level": -6.0, "fft": 32768, "range": 6, "xtalk": "Off", "harm": "H10"}})
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    L = r["channels"]["L"]
    assert L["thd"] > L["thdn"] + 10 and 60 < L["snr"] < 130                 # it read 300 dB before
    assert any("THD reads above THD+N" in c["text"] and c["level"] == "ok" for c in r["checks"])
    s2 = ST.validate_patch(s, {"thd": {"harm": "Band"}})
    r2 = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s2)), s2)
    assert not any("THD reads above THD+N" in c["text"] for c in r2["checks"]) and r2["channels"]["L"]["snr"] == pytest.approx(L["snr"], abs=1.5)
    # a stepped sweep's noise figure is the SNR's, not THD+N less a THD that counted more than the band holds
    s3 = ST.validate_patch(s, {"tvf": {"start": 5000.0, "stop": 12000.0, "pts": "1", "level": -6.0, "fft": 8192, "settle": None}})
    steps = E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s3)), s3)["steps"]
    for st in steps:
        assert st["L"]["noise"] is not None and st["L"]["noise"] == pytest.approx(-st["L"]["snr"], abs=0.01) and st["L"]["noise"] < -60


def test_listening_takes_the_fundamental_from_whichever_input_has_the_signal():
    # a device that makes its own signal, on the right input only: the fundamental was looked for on the left alone,
    # and the right channel was read against a peak of the left's noise
    fs, n = 48000, 16384
    f = round(3000 * n / fs) * fs / n
    t = np.arange(n) / fs
    rng = np.random.default_rng(11)
    left = 1e-6 * rng.standard_normal(n)
    right = np.sqrt(2) * 0.5 * np.sin(2 * np.pi * f * t) + np.sqrt(2) * 0.0005 * np.sin(2 * np.pi * 2 * f * t) + 1e-6 * rng.standard_normal(n)
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": n, "fund": "Strongest peak", "xtalk": "Off"}})
    raw = E.Raw("thd", fs, {"L": left[None, :].astype(np.float32), "R": right[None, :].astype(np.float32)},
                {"tone": False, "f": None, "dbv": None, "channels": "LR", "input_range": 6, "output_range": None, "fft": n, "avg": 1, "overloaded": False,
                 "block_starts": [0], "phase0": 0.0, "out_wiring": None, "in_wiring": "balanced", "drive": None, "load_ohms": 0.0})
    r = E.analyse_thd(raw, s)
    assert r["fundamentalHz"] == pytest.approx(f, abs=1.0)
    R = r["channels"]["R"]
    assert R["level"] == pytest.approx(-6.02, abs=0.05) and R["thd"] == pytest.approx(-60.0, abs=0.5)


def _listen_raw(blocks_l, blocks_r, fs, n):
    return E.Raw("thd", fs, {"L": blocks_l.astype(np.float32), "R": blocks_r.astype(np.float32)},
                 {"tone": False, "f": None, "dbv": None, "channels": "LR", "input_range": 6, "output_range": None, "fft": n,
                  "avg": blocks_l.shape[0], "overloaded": False, "block_starts": [i * n for i in range(blocks_l.shape[0])], "phase0": 0.0,
                  "out_wiring": None, "in_wiring": "balanced", "drive": None, "load_ohms": 0.0})


@pytest.mark.parametrize("n", [8192, 32768])
@pytest.mark.parametrize("avg", [1, 4])
@pytest.mark.parametrize("fund", ["Strongest peak", "Generator"])
def test_listening_to_noise_alone_finds_no_signal(n, avg, fund):
    # silence (Gaussian noise) read by the strongest peak: a noise bin was taken as the tone, THD+N of the noise
    # worked out against it (+22 to +32 dB) and graded FAIL; now no tone stands clear, every reading against one is a
    # dash, and nothing is graded
    fs = 48000
    rng = np.random.default_rng(100 + n + avg)
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": n, "avg": avg, "fund": fund, "xtalk": "Off"}})
    r = E.analyse_thd(_listen_raw(1e-6 * rng.standard_normal((avg, n)), 1e-6 * rng.standard_normal((avg, n)), fs, n), s)
    assert r["fundamentalHz"] is None and r["noSignal"] and r["summary"] == "No signal found"
    for c in "LR":
        ch = r["channels"][c]
        assert ch["noSignal"] and ch["level"] is not None and ch["rmsWide"] is not None
        assert all(ch[k] is None for k in ("fundamental", "thd", "thdn", "snr", "sinad", "enob", "gain")) and ch["harmonics"] == []
    assert E.verdict("thd", r, {"thd": -100.0}) is None
    assert any(k["level"] == "warn" and k["text"].startswith("No tone stands clear of the noise") for k in r["checks"])
    from app import headline as H, readings as RD
    rows = {row[0]: row[1:] for row in RD.readings_rows("thd", r, s["thd"])}
    assert all(rows[k] == ["— (no signal found)"] * 2 for k in ("Fundamental", "THD", "THD+N", "SNR")) and rows["RMS level"][0] != "—"
    assert H.headline("thd", r)["text"] == "No signal found."


def test_listening_still_finds_a_tone_30_db_over_the_noise():
    fs, n = 48000, 8192
    f = round(1000 * n / fs) * fs / n
    t = np.arange(n) / fs
    rng = np.random.default_rng(5)
    # the tone's peak bin 30 dB over the noise's mean power per bin, both through the same Hann spectrum
    sigma = 1e-6
    noise_bin = float(np.mean(M.spectrum(sigma * rng.standard_normal(n), fs, "hann").pwr[10:-10]))
    unit_bin = float(M.spectrum(np.sin(2 * np.pi * f * t), fs, "hann").pwr.max())
    a = math.sqrt(noise_bin * 10 ** 3.0 / unit_bin)
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": n, "fund": "Strongest peak", "xtalk": "Off"}})
    x = a * np.sin(2 * np.pi * f * t) + sigma * rng.standard_normal(n)
    r = E.analyse_thd(_listen_raw(x[None, :], sigma * rng.standard_normal((1, n)), fs, n), s)
    assert not r["noSignal"] and r["fundamentalHz"] == pytest.approx(f, abs=1.0)
    assert r["channels"]["L"]["thdn"] is not None and not r["channels"]["L"].get("noSignal")
    assert r["channels"]["L"]["fundamental"] == pytest.approx(M.dbv(a / math.sqrt(2)), abs=1.0)


@pytest.mark.parametrize("n,avg,trials", [(8192, 1, 1500), (8192, 4, 400)])
def test_the_strongest_peak_gate_holds_its_false_alarm_rate(n, avg, trials):
    # noise alone on both inputs: a 'found' tone in at most PEAK_FALSE (0.1 %) of measurements. The count bound is the
    # binomial's at that rate: over 1500 trials (1.5 expected) 6 or more come once in 200 runs; over 400, 3 or more
    fs = 48000
    lo, hi = E.band_of(ST.defaults()["thd"], fs)
    rng = np.random.default_rng(2024 + avg)
    found = 0
    for _ in range(trials):
        hit = False
        for _c in "LR":
            x = rng.standard_normal((avg, n))
            sp = M.average_spectra(list(x), fs, "hann", "power") if avg > 1 else M.spectrum(x[0], fs, "hann")
            hit |= E.peak_clear(sp, lo, hi)[0]
        found += hit
    assert found <= (5 if trials >= 1000 else 2), found


def test_synchronous_averaging_needs_the_tone_on_a_bin(qa):
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"thd": {"avg": 4, "avgType": "Synchronous", "round": "Off"}})
    s = cfg(thd={"avg": 4, "avgType": "Synchronous", "round": "On"})
    r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(qa, s)), s)
    assert r["averaging"] == "Synchronous" and r["channels"]["L"]["level"] == pytest.approx(s["thd"]["level"], abs=0.1)
    s["thd"]["round"] = "Off"                              # an old run made that way: power averaging, and a check
    raw = E.ACQUIRE["thd"](E.Ctx(qa, s))
    assert raw.meta["exact"]
    r = E.ANALYSE["thd"](raw, s)
    assert r["averaging"] == "Power" and any("Synchronous averaging needs" in c["text"] for c in r["checks"])


def test_synchronous_averaging_keeps_the_noise_readings_honest(qa):
    # 8 blocks averaged in time lower the spectrum's noise by 9 dB, which the harmonics may use; THD+N, SNR, the noise
    # level and the density must read as with power averaging, since that noise is real
    s = cfg(thd={"avg": 8, "avgType": "Synchronous", "round": "On"})
    raw = E.ACQUIRE["thd"](E.Ctx(qa, s))
    sy = E.ANALYSE["thd"](raw, s)
    s["thd"]["avgType"] = "Power"
    pw = E.ANALYSE["thd"](raw, s)
    assert sy["averaging"] == "Synchronous" and sy["noiseAveraging"] == "Power"
    for k in ("thdn", "snr", "noiseLevel"):
        assert sy["channels"]["L"][k] == pytest.approx(pw["channels"]["L"][k], abs=0.3), k
    assert sy["channels"]["L"]["density"]["at"]["1000"] == pytest.approx(pw["channels"]["L"]["density"]["at"]["1000"], rel=0.1)
    assert sy["channels"]["L"]["level"] == pytest.approx(pw["channels"]["L"]["level"], abs=0.05)


def test_round_off_tones_are_resampled_onto_a_bin(qa):
    s = cfg(thd={"round": "Off", "freq": 1000.0, "fft": 32768, "xtalk": "Off"})
    raw, r = run(qa, "thd", s)
    assert raw.meta["exact"] and r["tone"]["hz"] == 1000.0 and r["fit"]["how"] == "Resampled"
    s2 = ST.validate_patch(s, {"thd": {"fit": "Window", "win": "Flat top"}})
    r2 = E.analyse_thd(raw, s2)
    assert r2["fit"]["how"] == "Window" and r2["channels"]["L"]["leakageDbc"] is not None               # the leakage modelled off
    assert r["channels"]["L"]["thdn"] < -95


def test_step_overshoot_does_not_count_bass_sag(qa):
    # a flat device, then its recording through a 20 Hz high-pass (a coupling capacitor): the step sags, it doesn't ring
    s = ST.defaults()
    raw = E.acquire_fr(E.Ctx(qa, s))
    flat = E.analyse_fr(raw, s)["channels"]["L"]
    y = raw.arrays["L"].astype(float)
    f = np.fft.rfftfreq(len(y), 1 / 48000)
    raw.arrays["L"] = np.fft.irfft(np.fft.rfft(y) * (1j * f / (1j * f + 20.0)), len(y)).astype(np.float32)
    L = E.analyse_fr(raw, s)["channels"]["L"]
    assert L["stepOvershootPct"] < 1.0 and L["stepSagPct"] > 15 and abs(flat["stepSagPct"]) < 1    # it read 13 % overshoot before
    assert L["stepRiseUs"] == pytest.approx(flat["stepRiseUs"], rel=0.1)


def test_a_typed_fundamental_finds_the_tone_near_it_or_says_there_is_none(qa):
    s = cfg(thd={"fft": 32768, "fund": "Typed", "fundHz": 1003.0, "xtalk": "Off"})      # the generator plays 1000.49 Hz
    raw, r = run(qa, "thd", s)
    assert abs(r["fundamentalHz"] - r["tone"]["hz"]) < 0.5 and r["channels"]["L"]["fundamental"] == pytest.approx(s["thd"]["level"], abs=0.1)
    assert not any("No tone stands clear" in c["text"] for c in r["checks"])
    r2 = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"fundHz": 1500.0}}))
    assert any("No tone stands clear" in c["text"] for c in r2["checks"])
    assert E.typed_fundamental(1003.0, M.spectrum(raw.arrays["L"][0].astype(float), 48000, "hann"))[1]


def test_an_outside_tone_that_drifts_between_blocks_is_read_on_a_bin():
    fs, n = 48000, 16384
    rng = np.random.default_rng(2)
    blocks = []
    for j in range(4):
        f = 1000.3 * (1 + 5e-4 * j)                                                  # 500 ppm a block, as a record might
        t = np.arange(n) / fs
        blocks.append(np.sqrt(2) * 0.3 * np.sin(2 * np.pi * f * t) + np.sqrt(2) * 0.3 * 10 ** (-100 / 20) * np.sin(2 * np.pi * 3 * f * t) + 3e-6 * rng.standard_normal(n))
    sp, fit = E.resampled_reading(blocks, fs, 1000.3)
    res = M.analyse_tone_spectrum(sp, fit["toneHz"])
    assert res.thdn_db < -96 and dict(res.harmonics_dbc)[3] == pytest.approx(-100.0, abs=1.5)


def test_the_glitch_catcher_ignores_the_devices_own_spikes_and_sees_through_its_harmonics():
    fs, n = 48000, 32768
    t = np.arange(n) / fs
    rng = np.random.default_rng(4)
    for f0 in (300.0, 700.0, 1000.0):                                               # crossover kinks at every zero crossing
        tone = 1.0 * np.sin(2 * np.pi * f0 * t)
        xo = np.sign(tone) * np.maximum(np.abs(tone) - 0.0003, 0) + 2e-6 * rng.standard_normal(n)
        assert E.glitches(xo, fs, f0) is None, f0
    # a 10 mV crackle on a 10 V tone with 0.3 % third harmonic: the harmonic used to set the threshold and hide it
    x = 10.0 * np.sin(2 * np.pi * 1000 * t) + 0.03 * np.sin(2 * np.pi * 3000 * t) + 2e-5 * rng.standard_normal(n)
    x[15000] += 0.01
    g = E.glitches(x, fs, 1000.0)
    assert g is not None and g["at"] == pytest.approx(15000 / fs, abs=1e-4)


def test_with_the_right_input_as_reference_the_readings_summary_and_verdict_are_of_l_over_r():
    """A21: fed by a source with its own response, a flat device read its source's roll-off as its own and failed."""
    from qa403.fake import FakeAnalyzer
    from qa403.dut import FeedbackLoop
    from qa403.analyzer import QA403
    fake = FakeAnalyzer(jig=FeedbackLoop(t0=1.0, lo=(), hi=(5000.0,), mode="broken"))   # IN R: one pole at 5 kHz; IN L straight
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    s = ST.defaults()
    s["path"].update(mode="Unbalanced")
    for ref in ("Generator", "Right input"):
        s = ST.validate_patch(s, {"fr": {"len": 131072, "level": -10.0, "range": 6, "ref": ref}})
        r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
        L, R = r["channels"]["L"], r["channels"]["R"]
        if ref == "Generator":
            assert r["reference"] == "Generator" and L["readOf"] == "against the generator"
            assert abs(L["flatMax"]) < 0.05 and R["flatMin"] == pytest.approx(-12.1, abs=0.5)      # L flat, R the pole (against 1 kHz, where it is already -0.17 dB)
            assert "L over R" not in r["summary"]
        else:
            # L over R = 1 + jf/5k: rising 12.3 dB at 20 kHz; the right channel's readings are of the reference itself
            assert r["reference"] == "Right input" and L["readOf"] == "L over R" and R["readOf"].startswith("the reference")
            assert L["flatMax"] == pytest.approx(12.0, abs=0.5) and L["flatMin"] > -0.3    # against 1 kHz, where L/R is already +0.17 dB
            assert R["flatMin"] == pytest.approx(-12.1, abs=0.5)
            assert L["corners"]["hi1"]["hz"] == pytest.approx(2800.0, rel=0.06)         # +1 dB over the passband's median (+0.17 dB): 5k * sqrt(10^0.117 - 1)
            assert L["phase20k"] == pytest.approx(math.degrees(math.atan(4.0)), abs=1.0)
            # (changed on purpose: the two figures, lowest and highest, not a ± figure)
            assert re.match(r"Flat within [+-]0\.\d{3} / \+1[12]\.\d{3} dB", r["summary"]) and r["summary"].endswith("L over R"), r["summary"]
    # a loopback on both inputs: L over R is the analyzer's own channel match, and reads flat
    fake2 = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa2 = QA403(fake2, relock_s=0)
    qa2.connect()
    qa2.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"len": 131072, "level": -10.0, "range": 6, "ref": "Right input"}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa2, s)), s)
    assert abs(r["channels"]["L"]["flatMax"]) < 0.01 and abs(r["channels"]["L"]["flatMin"]) < 0.01



def test_group_and_phase_delay_do_not_alias_with_a_delay_left_in_the_phase():
    """A22: a 1 ms device at 1/3 octave turns more than half a cycle between bands above 500 Hz."""
    fs = 48000
    f = 1000.0 * 2 ** (np.arange(-17, 14) / 3.0)                      # 1/3-octave centres, 20 Hz to 20 kHz
    dev = 48.0                                                           # the device's own delay, frames (1 ms)
    phase = ((-360.0 * f * dev / fs) + 180.0) % 360.0 - 180.0           # as stored: the analyzer's removed, the device's left in
    p = {"f": f.tolist(), "phase": phase.tolist(), "delay": 46.3036, "fitted": 46.3036 + dev}
    gd, pd = E._delays_of(p, fs, False)
    assert np.allclose(gd, 1000.0, atol=1.0) and np.allclose(pd, 1000.0, atol=1.0)
    gd_i, pd_i = E._delays_of(p, fs, True)                               # Included: the analyzer's 965 us on top, as time
    assert np.allclose(gd_i, 1000.0 + 46.3036 / fs * 1e6, atol=1.0) and np.allclose(pd_i, 1000.0 + 46.3036 / fs * 1e6, atol=1.0)
    assert np.ptp(E._group_delay(f, phase)) > 1000.0                   # from the wrapped phase alone it aliased
    # a bare loop, the delay Included: 965 us of phase delay at 20 kHz (read 765 before)
    p0 = {"f": f.tolist(), "phase": [0.0] * len(f), "delay": 46.3036, "fitted": 46.3036}
    assert E._delays_of(p0, fs, True)[1][-1] == pytest.approx(46.3036 / fs * 1e6, abs=0.5)


def test_the_gated_response_takes_the_devices_delay_out_before_averaging_and_stops_at_the_sweeps_top():
    """A23: with 1 ms of latency in the gate, the band means read -5 dB at 20 kHz at 1/24 octave before."""
    fs, n = 48000, 1 << 16
    h = np.zeros(n)
    h[48] = 1.0                                                          # a flat device 1 ms late
    f, g, p, own = M.gated_response(h, fs, 0.010, 20.0, 20000.0, 24)
    assert own == pytest.approx(48.0, abs=0.01) and np.max(np.abs(g)) < 0.02 and f[-1] <= 20000.0
    want = ((-360.0 * f * 48.0 / fs) + 180.0) % 360.0 - 180.0           # the phase holds the device's delay, as frequency_response leaves it
    assert np.allclose(((p - want) + 180.0) % 360.0 - 180.0, 0.0, atol=0.5)
    f3, g3, _, _ = M.gated_response(h, fs, 0.010, 20.0, 20000.0, 3)      # coarse bands: -18 to -27 dB across 9-22 kHz before
    assert np.max(np.abs(g3)) < 0.05


def test_the_delay_fit_has_an_intercept_so_an_inverting_device_reads_flat():
    """A24: through the origin, 180 degrees read as -3.6 frames and -1.6 dB at 19 kHz at 1/3 octave."""
    from qa403 import signals
    fs = 48000
    _, stim = signals.log_sweep(10.0, 23000.0, 0.0, fs, 131072)
    resp = -np.roll(stim, 46)                                            # inverting, flat, the analyzer's whole-frame delay
    fr = M.frequency_response(stim, resp, fs, 20.0, 20000.0, 3, delay_frames=46.0)
    assert fr.fitted_delay_frames == pytest.approx(46.0, abs=0.05)
    assert np.max(np.abs(fr.gain_db)) < 0.05 and all(abs(abs(v) - 180.0) < 1.0 for v in fr.phase_deg)
    # the noise method too
    rng = np.random.default_rng(3)
    x = signals.noise("White", -10.0, fs, 1 << 18, 10.0, 23000.0)[0] if hasattr(signals, "noise") else rng.standard_normal(1 << 18)
    y = -np.roll(x, 46)
    nr = M.noise_response(x, y, fs, 16384, 20.0, 20000.0, 3, delay_frames=46.0)
    assert np.max(np.abs(nr.gain_db[nr.f < 20000])) < 0.1 and np.isfinite(nr.fitted_delay_frames) and nr.fitted_delay_frames == pytest.approx(46.0, abs=0.1)


def test_a_sweep_too_short_to_gate_its_harmonics_says_so_and_names_the_length(qa):
    """A25: lengths are frames, the gate needs a time: the 48 kHz default is too short at 96 and 192 kHz."""
    assert E.gate_length_needed(48000, 10.0, 23000.0) == 131072
    assert E.gate_length_needed(96000, 10.0, 23000.0) == 262144
    assert E.gate_length_needed(192000, 10.0, 23000.0) == 524288
    s = cfg(fr={"len": 65536, "level": -6.0, "range": 0})
    raw, r = run(qa, "fr", s)
    short = [c for c in r["checks"] if "too short for the harmonics" in c["text"]]
    assert len(short) == 1 and short[0]["level"] == "warn" and "128k" in short[0]["text"]
    raw, r = run(qa, "fr", cfg(fr={"len": 131072, "level": -6.0, "range": 0}))
    assert not any("too short for the harmonics" in c["text"] for c in r["checks"]) and r["channels"]["L"]["gated"]


def test_the_step_views_gaussian_follows_the_sweeps_top():
    """A26: a bare wire swept to 23 kHz at 192 kHz read 7.6 % overshoot through a Gaussian at 0.15 x the rate."""
    from qa403 import signals
    fs = 192000
    _, stim = signals.log_sweep(10.0, 23000.0, 0.0, fs, 262144)
    assert E.ir_edge_hz(fs, 23000.0) == pytest.approx(0.35 * 23000.0) and E.ir_edge_hz(48000, 23000.0) == pytest.approx(0.15 * 48000)
    old = E.ir_views(M.impulse_response(stim, stim, fs, 0, gauss_f3=0.15 * fs), fs)[1]
    new = E.ir_views(M.impulse_response(stim, stim, fs, 0, gauss_f3=E.ir_edge_hz(fs, 23000.0)), fs)[1]
    assert old["stepOvershootPct"] > 3.0 and new["stepOvershootPct"] < 0.5


def test_the_sweeps_thd_bound_covers_every_harmonic_the_sweep_could_not_see(qa):
    """A27: '<' showed H2's window noise alone; each of H2-H5 can hide (clear - 1) x its noise, so the bound sits higher."""
    s = cfg(fr={"len": 131072, "level": -10.0, "range": 6})
    raw, r = run(qa, "fr", s)
    L = r["channels"]["L"]
    hm = r["graph"]["harm"]["L"]
    k = int(np.argmin(np.abs(np.array(hm["f"]) - 1000.0)))
    assert L["sweepThd1k"] is None and L["sweepFloor1k"] is not None and L["sweepThdBound1k"] == L["sweepFloor1k"]
    assert hm["floor"][k] is not None and hm["bound"][k] is not None and hm["bound"][k] >= hm["floor"][k] + 3.0   # four harmonics, each a few dB over its noise
    assert "< " in readings_rows_for(r)
    # a distorting device: the sum found, and a bound no lower than it
    from qa403.fake import FakeAnalyzer
    from qa403.analyzer import QA403
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=0.0, dut_clip_v=0.9)   # soft clip: -10 dBV through a 0.9 V tanh
    qa2 = QA403(fake, relock_s=0)
    qa2.connect(); qa2.arm(0.0, output="balanced")
    raw2, r2 = run(qa2, "fr", cfg(fr={"len": 131072, "level": -4.0, "range": 6}))
    L2 = r2["channels"]["L"]
    assert L2["sweepThd1k"] is not None and L2["sweepThdBound1k"] >= L2["sweepThd1k"] - 1e-6
    hm2 = r2["graph"]["harm"]["L"]
    assert all(b is None or t is None or b >= t - 1e-6 for b, t in zip(hm2["bound"], hm2["thd"]))


def readings_rows_for(r):
    from app.readings import readings_rows
    return "\n".join(" | ".join(str(x) for x in row) for row in readings_rows("fr", r))


@pytest.mark.parametrize("meas", ["tvf", "tvl"])
def test_a_sweep_whose_band_lies_above_the_rate_is_refused_before_anything_plays(qa, meas):
    """sweeps2-25: a Custom band of 21.7 to 22 kHz at 48 kHz played every step, then failed in the analysis ('attempt to
    get argmax of an empty sequence'). It is refused first, in words naming the band and the rate."""
    s = cfg(tvf={"pts": "Custom", "list": "100, 1k", "settle": None, "band": "Custom", "lo": 21700.0, "hi": 22000.0},
            tvl={"from": -30.0, "to": -20.0, "step": 10.0, "band": "Custom", "lo": 21700.0, "hi": 22000.0})
    streams = qa.transport.streams
    with pytest.raises(E.MeasureError) as e:
        E.ACQUIRE[meas](E.Ctx(qa, s))
    assert qa.transport.streams == streams                                # nothing played
    assert "21.7 to 22 kHz" in str(e.value) and "48 kHz" in str(e.value)


@pytest.mark.parametrize("meas", ["tvf", "tvl"])
def test_the_sweeps_floors_take_the_projects_weighting_curve(qa, meas):
    """sweeps2-3: with Weighting User, or With the user curve On, both sweeps played every step and then failed with
    'The User weighting has no curve' though one was imported: the floors were read without the project's curve."""
    base = {"tvf": {"pts": "Custom", "list": "100, 1k", "settle": None, "fft": 8192, "floor": "On"},
            "tvl": {"from": -30.0, "to": -20.0, "step": 10.0, "fft": 8192, "floor": "On"}}[meas]
    s = cfg(**{meas: base})
    raw, r = run(qa, meas, s)
    plain = r["floors"][0]["L"]
    s["userWeighting"] = {"name": "Minus 20", "points": [[10.0, -20.0], [100000.0, -20.0]]}
    for patch in ({"weight": "User"}, {"weight": "None", "weightUser": "On"}):
        s2 = ST.validate_patch(s, {meas: patch})
        r2 = E.ANALYSE[meas](raw, s2)
        assert r2["floors"][0]["L"] == pytest.approx(plain - 20, abs=0.2), patch
        r3 = E.ANALYSE[meas](E.ACQUIRE[meas](E.Ctx(qa, s2)), s2)              # and played with the curve, start to end
        assert r3["floors"][0]["L"] == pytest.approx(plain - 20, abs=1.0), patch


def test_columns_carry_the_power_mean_for_floors_and_density():
    """A52: the loudest bin of each column rose with frequency and FFT size: +7 dB at 19 kHz on a white floor."""
    fs, n = 48000, 32768
    rng = np.random.default_rng(6)
    sp = M.spectrum(1e-3 * rng.standard_normal(n), fs, "hann")
    db = 20 * np.log10(np.maximum(sp.amp, 1e-12))
    mx, mn, av = E.columns(sp.f, db, fs / 2)
    hi = [i for i in range(len(av)) if E.FMIN * (fs / 2 / E.FMIN) ** ((i + 0.5) / len(av)) > 15000]
    lo = [i for i in range(len(av)) if 1000 < E.FMIN * (fs / 2 / E.FMIN) ** ((i + 0.5) / len(av)) < 2000]
    assert np.mean([mx[i] for i in hi]) / 10 - np.mean([mx[i] for i in lo]) / 10 > 3.0        # the max line tilts up
    assert abs(np.mean([av[i] for i in hi]) / 10 - np.mean([av[i] for i in lo]) / 10) < 0.5     # the mean is flat
    g = E.spectrum_graph({"L": sp, "R": sp}, fs)
    assert "Lav" in g and len(g["Lav"]) == len(g["Lmx"])


def test_live_readings_come_from_the_newest_block(qa):
    """A54: the scope, peaks and phase took block 0, the oldest of the average: a step showed up to 85 s late."""
    s = cfg(thd={"fft": 16384, "avg": 2, "level": -10.0})
    raw, r = run(qa, "thd", s)
    quiet = raw.arrays["L"][0] * 0.5                                        # an older block at half the level
    arrays = {"L": np.stack([quiet, raw.arrays["L"][0]]), "R": np.stack([quiet, raw.arrays["R"][0]])}
    meta = dict(raw.meta, live=True, block_starts=[0, 16384], avg=2)
    live = E.analyse_thd(E.Raw("thd", raw.fs, arrays, meta), s)
    still = E.analyse_thd(E.Raw("thd", raw.fs, arrays, dict(raw.meta, block_starts=[0, 16384], avg=2)), s)
    assert live["channels"]["L"]["peakV"] == pytest.approx(r["channels"]["L"]["peakV"], rel=0.02)      # the newest block's
    assert still["channels"]["L"]["peakV"] == pytest.approx(0.5 * r["channels"]["L"]["peakV"], rel=0.02)   # a run: the first block's


def test_low_fixes_a62_to_a73():
    """A62 true peak near the ends; A65 effective averages; A67 even/odd over THD's count; A68 spur margin; A70 the verdict's
    'under'; A72 L&D crosstalk with a floor; A73 the hum graph band-limited."""
    fs = 48000
    # A62: a 15 kHz tone whose crest sits two samples from the end of a 4096 block read up to +1.1 dB before
    t = np.arange(4096) / fs
    worst = 0.0
    for ph in np.linspace(0, 2 * np.pi, 25):
        x = np.sin(2 * np.pi * 15000.0 * t + ph)
        pk, _ = M.true_peak(x)
        worst = max(worst, 20 * np.log10(pk))
    assert worst < 0.1
    # A67: even and odd run over the harmonics THD counts
    pairs = [(2, -60.0), (3, -70.0), (11, -50.0), (12, -50.0)]
    hg = E.harmonic_groups(pairs, 2, 5, top=10)
    assert hg["even"] == pytest.approx(-60.0, abs=0.01) and hg["odd"] == pytest.approx(-70.0, abs=0.01)
    assert E.harmonic_groups(pairs, 2, 5)["even"] > -51.0
    # A65: eight blocks at a 1/8 hop are about two independent averages
    sp = M.average_spectra([np.random.default_rng(i).standard_normal(4096) for i in range(8)], fs, "hann")
    assert sp.averages == 8
    E.effective_averages(sp, [i * 512 for i in range(8)])
    assert sp.averages == 2
    # A68: spurs on Gaussian noise: no false spur in 40 spectra, and a line 13 dB over the floor is listed
    rng = np.random.default_rng(8)
    false = 0
    for _ in range(40):
        spn = M.spectrum(1e-4 * rng.standard_normal(65536), fs, "hann")
        false += len(E.spurs(spn, None, 60.0))
    assert false <= 6                                                       # about 1 in 20 by design (noise's own luck allowed)
    sigma = 1e-4
    line_amp = sigma * np.sqrt(2 / 65536) * 2 ** 0.5 * 10 ** (13 / 20) * np.sqrt(1.5) * np.sqrt(65536 / 2) / np.sqrt(2)   # 13 dB over a bin's noise, as a tone
    xs = sigma * rng.standard_normal(65536) + 20 * sigma * np.sqrt(1.5 / 65536) * np.sqrt(2) * np.sin(2 * np.pi * 5000.0 * np.arange(65536) / fs)
    spn = M.spectrum(xs, fs, "hann")
    assert any(abs(s_["hz"] - 5000.0) < 5 for s_ in E.spurs(spn, None, 60.0))
    # A73: hum in hiss: the fold's peak to peak is the hum's, not the hiss's
    blocks = np.stack([1e-6 * np.sin(2 * np.pi * 60.0 * (np.arange(32768) + j * 32768) / fs) + 2.5e-6 * rng.standard_normal(32768) for j in range(4)])
    cyc = E.mains_cycle({"L": blocks, "R": blocks}, fs, 60.0, {"L": [{"n": 1, "hz": 60.0, "dbv": -117.0, "above": 20.0, "p": 1e-12}], "R": []})
    assert cyc["locked"] and abs(cyc["hz"] - 60.0) < 0.01 and cyc["pp"]["L"] == pytest.approx(2e-6, rel=0.25)


def test_level_and_distortion_crosstalk_has_a_floor_and_the_verdict_names_its_band(qa):
    s = cfg(thd={"freq": 1000.0, "level": -10.0, "fft": 32768, "xtalk": "On"})
    raw, r = run(qa, "thd", s)
    xt = r["crosstalk"]
    assert xt is not None and set(xt) == {"LR", "RL", "floorLR", "floorRL", "dpLR", "dpRL"}
    for d in ("LR", "RL"):
        assert xt[d] is None or xt[d] > xt["floor" + d] - 0.01                # a figure stands over its floor, or '<' the floor
        assert xt["floor" + d] is not None and xt["floor" + d] < -100
    v = E.verdict("thd", r, {"thd": -60.0})
    assert v["under"]["band"] == [20.0, 20000.0] and v["metric"] == "THD+N" and v["qualifier"].startswith("20–20k")
    from app import readings as RD
    rows = RD.readings_rows("thd", r)
    assert any(row[0].startswith("Crosstalk") and ("<" in row[1] or "dB" in row[1]) for row in rows)


def test_low_fixes_a75_to_a85():
    """A75 notch-aware hum warnings; A76 bands capped at 0.45 fs; A77 the user curve; A78 out-of-band per kilohertz;
    A79 phase interpolation across a wrap; A81 corners from the reference; A82 the waterfall's first slice; A83 the phase
    delay's anchor; A85 the loop's closest approach between points."""
    fs = 48000
    # A75: a tone 15 Hz off the mains hides its hum inside a 17.6 Hz notch (8k at 48 kHz) and is now warned about
    assert E.hum_checks(75.0, 60.0) == [] and any("sits on the mains" in c["text"] for c in E.hum_checks(75.0, 60.0, notch=E.notch_hz(fs, 8192, "hann")))
    assert E.notch_hz(fs, 8192, "hann") == pytest.approx(3 * fs / 8192) and E.notch_hz(fs, 65536, "hann") == 10.0
    # A76
    assert E.band_of({"band": "10-24k"}, 48000) == (10.0, 21600.0) and E.band_of({"band": "20-20k"}, 48000) == (20.0, 20000.0)
    # A77
    with pytest.raises(E.MeasureError, match="user curve"):
        E.weighting_of({"weight": "A", "weightUser": "On"}, {})
    # A78: a tone 5 dB over the noise in a kilohertz around it is no oscillation whatever the FFT size (per bin it stood
    # 24 dB over at 8k and 33 dB at 64k, 'suspect' at both)
    rng = np.random.default_rng(2)
    dens = 10 ** (-75 / 20) / np.sqrt(1000.0)                               # -75 dBV in 1 kHz
    for n in (8192, 65536):
        t = np.arange(n) / 96000
        x = dens * np.sqrt(96000 / 2) * rng.standard_normal(n) + 10 ** (-70 / 20) * np.sqrt(2) * np.sin(2 * np.pi * 30550.0 * t)
        o = E.out_of_band(M.spectrum(x, 96000, "hann"), 20000.0, 1000.0, 60.0)
        assert o is not None and not o["suspect"] and not o["wide"], (n, o)
        loud = x + 10 ** (-55 / 20) * np.sqrt(2) * np.sin(2 * np.pi * 30550.0 * t)      # 20 dB over the kilohertz's noise: suspect at both
        assert E.out_of_band(M.spectrum(loud, 96000, "hann"), 20000.0, 1000.0, 60.0)["suspect"]
    broad = dens * np.sqrt(96000 / 2) * rng.standard_normal(65536)
    fb = np.fft.rfftfreq(65536, 1 / 96000)
    bb = np.fft.irfft(np.fft.rfft(broad) * (1 + 9 * ((fb > 30000) & (fb < 34000))), 65536)         # 20 dB more over 30-34 kHz: broad, no line
    ob = E.out_of_band(M.spectrum(bb, 96000, "hann"), 20000.0, None, 60.0)
    assert ob["wide"] and not ob["suspect"]
    # A79
    assert abs(E._interp_phase([480.0, 500.0, 520.0], [179.0, -179.0, -177.0], 490.0)) > 179.5       # across the wrap: still about 180
    assert abs(E._interp([480.0, 500.0, 520.0], [179.0, -179.0, -177.0], 490.0)) < 20              # as it was: nonsense between
    # A81: corners from the reference frequency, the passband a decade about it
    f = np.geomspace(10.0, 20000.0, 300)
    g = 20 * np.log10(1 / np.sqrt(1 + (f / 80.0) ** 8))                     # a fourth-order low-pass at 80 Hz: a subwoofer filter
    k = E.corners(f, g, "Passband median", ref_hz=50.0)
    assert k["hi3"]["hz"] == pytest.approx(80.0, rel=0.03) and k["refHz"] == 50.0
    assert E.corners(f, g, "1 kHz", ref_hz=50.0)["hi3"]["hz"] == pytest.approx(80.0 * (1 + 10 ** 0.3 * (50 / 80) ** 8) ** 0.125 / (1 + (50 / 80) ** 8) ** 0.125, rel=0.1)
    # A82: a flat device's waterfall reads 0 dB mid-band in its first slice at 192 kHz (-3.3 dB before)
    from qa403 import signals
    _, stim = signals.log_sweep(10.0, 23000.0, 0.0, 192000, 262144)
    h = M.impulse_response(stim, stim, 192000, 0, gauss_f3=0.35 * 23000.0)
    csd = E.ir_views(h, 192000)[2]
    mid = [v for v, x in zip(csd["db"][0], csd["f"]) if 1000 <= x <= 4000]       # under the Gaussian's own roll-off (8 kHz)
    assert min(mid) > -1.0 and max(mid) > -0.1                                   # -3.3 dB mid-band before
    # A83: a second-order high-pass whose phase sits at +180 at the bottom: the phase delay anchored at 1 kHz, not at the lowest band
    fq = np.geomspace(20.0, 20000.0, 61)
    hp = (1j * fq / 100.0) ** 2 / (1 + 1j * fq / 100.0) ** 2
    pdl = E._phase_delay(fq, np.degrees(np.angle(hp)))
    assert abs(pdl[np.argmin(np.abs(fq - 1000.0))]) < 500.0
    # A85: the closest approach to -1 between grid points
    fl = np.geomspace(1.0, 2e5, 40)
    T = 1000.0 / ((1 + 1j * fl / 50.0) * (1 + 1j * fl / 20000.0) ** 2)
    lm = E.loop_margins(fl, 20 * np.log10(np.abs(T)), np.degrees(np.angle(T)))
    fine = np.geomspace(1.0, 2e5, 20000)
    Tf = 1000.0 / ((1 + 1j * fine / 50.0) * (1 + 1j * fine / 20000.0) ** 2)
    assert lm["closest"]["dist"] <= np.min(np.abs(1 + Tf)) * 1.03 + 1e-9 and not lm["inversionUnclear"]


def test_out_of_band_wide_leaves_out_the_tones_harmonics():
    """tones2-10: at 96 or 192 kHz a 10 kHz tone's own harmonics above 20 kHz (H3 at only -100 dBc) read as 'broad
    energy above the audio band ... no single tone to name' (16 to 37 dB over the floor): the harmonics' lobes, and
    every peak listed, are now left out of the band's power before it is set against the floor. Controls: a clean
    1 kHz tone says nothing, a 31 kHz line is still named as a tone, and broad energy is still broad."""
    from qa403 import signals
    fft = 131072
    def spec(fs, f, harm=(), lines=(), seed=5):
        rng = np.random.default_rng(seed)
        t = np.arange(fft) / fs
        f0 = signals.bin_centred(f, fs, fft)
        x = rng.normal(0.0, 10 ** (-116.7 / 20) * math.sqrt((fs / 2) / 19980.0), fft)      # -116.7 dBV in 20 Hz-20 kHz
        x = x + math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3)                              # 0 dBV
        for h, dbc in harm:
            x = x + 10 ** (dbc / 20) * math.sqrt(2) * np.sin(2 * np.pi * h * f0 * t + 0.3 * h)
        for fl, v in lines:
            x = x + v * math.sqrt(2) * np.sin(2 * np.pi * fl * t + 0.9)
        return M.spectrum(x, fs, "hann"), f0
    for fs in (96000, 192000):
        for harm in (((3, -100),), ((2, -80), (3, -80), (4, -90))):
            sp, f0 = spec(fs, 10000.0, harm)
            o = E.out_of_band(sp, 20000.0, f0, 60.0)
            assert not o["wide"] and not o["suspect"], (fs, harm, o)
            assert not any("broad energy" in c["text"] for c in E.out_of_band_checks({"L": {"oob": o}})), (fs, harm)
        sp, f0 = spec(fs, 1000.0)
        o = E.out_of_band(sp, 20000.0, f0, 60.0)
        assert not o["wide"] and not o["suspect"] and E.out_of_band_checks({"L": {"oob": o}}) == []
        sp, f0 = spec(fs, 1000.0, lines=((31007.3, 1e-4),))                                 # -80 dBV at 31 kHz: a tone, named
        o = E.out_of_band(sp, 20000.0, f0, 60.0)
        assert o["suspect"] and not o["wide"] and o["peak"]["hz"] == pytest.approx(31007.3, abs=1.0)
        ck = E.out_of_band_checks({"L": {"oob": o}})
        assert len(ck) == 1 and "tone at 31.01 kHz" in ck[0]["text"]
        sp, f0 = spec(fs, 1000.0, lines=((31007.3, 1e-4), (36511.9, 1e-4)))                 # two tones are not broad energy
        assert not E.out_of_band(sp, 20000.0, f0, 60.0)["wide"]
        sp, f0 = spec(fs, 1000.0, lines=((36011.9, 1e-4),))      # a line a few hertz off a harmonic, which spurs() leaves out
        assert not E.out_of_band(sp, 20000.0, f0, 60.0)["wide"]


@pytest.mark.parametrize("win,f", [("hann", 10.25), ("hann", 100.0), ("blackmanharris", 16.11), ("flattop", 19.78)])
def test_out_of_band_wide_still_counts_broad_energy_beside_a_low_tone(win, f):
    """With every multiple of the tone blanked, a line there or not, a low tone's multiples took most of the band away
    (44 % at 20 Hz through Hann at 96 kHz and 131072 points, 97 % near 15 Hz through Blackman-Harris) and noise raised
    20 or 30 dB over 30 to 34 kHz went unflagged (wideDb 5 to 10 for the 10.4 and 20.8 it is): only a multiple where a
    line stands is left out."""
    from qa403 import signals
    fs, fft = 96000, 131072
    for up_db, least in ((20.0, 10.0), (30.0, 20.0)):
        rng = np.random.default_rng(7)
        t = np.arange(fft) / fs
        f0 = signals.bin_centred(f, fs, fft)
        x = rng.normal(0.0, 10 ** (-116.7 / 20) * math.sqrt((fs / 2) / 19980.0), fft)
        X = np.fft.rfft(x)
        fr = np.fft.rfftfreq(fft, 1 / fs)
        X[(fr >= 30000) & (fr <= 34000)] *= 10 ** (up_db / 20)                          # broad: no line anywhere in it
        x = np.fft.irfft(X, fft) + math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3)
        o = E.out_of_band(M.spectrum(x, fs, win), 20000.0, f0, 60.0)
        assert o["wide"] and o["wideDb"] >= least and not o["suspect"], (up_db, o)
        assert any("broad energy" in c["text"] for c in E.out_of_band_checks({"L": {"oob": o}}))


def test_low_fixes_a105_a106_a112_a113_a125(qa):
    """A105 a square on the mains' multiples is warned; A106 the pop's true peak keeps its own sign; A112 whole periods in the
    envelope window; A113 the level table says where; A125 the tone on an odd bin, a large move said."""
    fs = 48000
    # A106
    t = np.arange(4096) / fs
    x = -np.sin(2 * np.pi * 3000.0 * t + 0.3)                                  # the negative excursion is the true peak
    x[1000] = 0.999 * np.max(np.abs(x))                                         # a positive sample as large as the largest
    tp = M.true_peak_signed(x)
    assert tp < 0 and abs(tp) >= np.max(np.abs(x)) - 1e-9
    # A112: a 2.1 kHz tone's envelope window holds whole periods: no ripple
    n = 48000
    tone = 0.1 * np.sin(2 * np.pi * 2100.0 * np.arange(n) / fs)
    env = E.envelope_graph({"L": tone}, fs, 2100.0)
    vals = [v for v in env["L"] if v is not None]
    assert max(vals) - min(vals) < 0.05                                         # 0.38 dB peak to peak before
    # A125: an odd bin by preference, and the move said when large
    from qa403 import signals
    assert int(round(signals.bin_centred(3000.0, fs, 32768) / (fs / 32768))) % 2 == 1          # bin 2048 is a power of two: 2047 or 2049
    assert signals.bin_centred(1000.0, fs, 32768) == pytest.approx(1000.49, abs=0.01)           # bin 683, as before
    s = cfg(thd={"freq": 20.0, "fft": 2048, "level": -10.0})
    raw, r = run(qa, "thd", s)
    assert any("moved onto an FFT bin" in c["text"] for c in r["checks"])
    s2 = cfg(thd={"freq": 1000.0, "fft": 32768, "level": -10.0})
    raw2, r2 = run(qa, "thd", s2)
    assert not any("moved onto an FFT bin" in c["text"] for c in r2["checks"])


def test_the_demo_amplifiers_give_the_power_their_descriptions_name_before_they_clip():
    # the output stage comes after the clipping: the push-pull amp clips from about 8 W (it said 12 W, where it reads
    # 10 % THD), the single-ended from about 3 W (it said near 6 W, where it reads 16 %)
    from qa403.dut import DEMO_DEVICES, demo_fake_kwargs

    def thd(x, f, fs):
        n = len(x)
        X = np.abs(np.fft.rfft(x * np.blackman(n)))
        k = int(round(f * n / fs))
        a = lambda kk: np.sqrt(np.sum(X[kk - 4:kk + 5] ** 2))       # noqa: E731
        return 100 * np.sqrt(sum(a(m * k) ** 2 for m in range(2, 10))) / a(k)

    for name, said, clean, clean_pct, clipped, clipped_pct in (("Push-pull amp", "about 8 W before it clips", 8.0, 1.0, 9.0, 2.0),
                                                                 ("Single-ended amp", "softer clipping from about 3 W", 3.0, 3.0, 4.5, 5.0)):
        assert said in DEMO_DEVICES[name]["about"]
        kw, _ = demo_fake_kwargs(name)
        q = QA403(FakeAnalyzer(**dict(kw, noise=False, hum=[], dut_noise=0.0)), relock_s=0, settle_s=0, via6_s=None)
        q.connect()
        q.arm(6.0, output="balanced")
        q.set_input_range(30)
        read = []
        for gen in np.arange(-6.0, 3.01, 0.5):
            rec = q.record(16384, tone_hz=1000, tone_dbv=float(gen), channels="L")
            read.append((float(np.mean(rec.left ** 2)) / 8.0, thd(rec.left, rec.tone_hz, 48000)))
        under = max((r for r in read if r[0] <= clean), key=lambda r: r[0])
        over = min((r for r in read if r[0] >= clipped), key=lambda r: r[0])
        assert under[0] > 0.85 * clean and under[1] < clean_pct and over[1] > clipped_pct, (name, under, over)
        q.close()


def test_the_output_stage_s_warping_is_as_its_notes_say():
    # the module's notes give the inductor's reactance warping at 48 kHz (they said 2 % and 15 %: it is 1.3 and 17.2)
    import re
    from qa403 import dut
    st = dut.OutputStage(r_ohm=0.0, l_h=1e-3)
    said = re.search(r"\((\d+(?:\.\d+)?) % high at 3 kHz, (\d+(?:\.\d+)?) % at 10 kHz at 48 kHz\)", " ".join(dut.__doc__.split()))
    for f, pct in ((3000.0, float(said.group(1))), (10000.0, float(said.group(2)))):
        high = 100 * (st.z_seen(f, 48000).imag / (2 * math.pi * f * 1e-3) - 1)
        assert high == pytest.approx(pct, abs=0.5 if pct >= 10 else 0.05)


def test_the_level_sweep_stop_reads_thdn_in_the_runs_band():
    """At 192 kHz with the 20-80k band, a 10 kHz tone into a clipping stage: the stop read THD+N over 20 Hz-20 kHz, which
    can't see H3 at 30 kHz, so it never tripped and the sweep drove the device 10 dB into clipping while the table read
    up to 33 %. It must stop at the first step the table reads over the limit, quoting that step's THD+N."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=20.0, dut_clip_v=4.0, dut_knee=0.9)
    q = QA403(fake, settle_s=0.0, relock_s=0, sample_rate=192000)
    q.connect()
    q.arm(ST.CEILING_DBV)
    s = cfg(analyzer={"rate": 192000}, tvl={"freq": 10000.0, "from": -30.0, "to": 0.0, "step": 2.0, "floor": "Off", "stopAt": 1,
                                            "band": "20-80k", "fft": 8192})
    raw, r = run(q, "tvl", s)
    over = [i for i, st in enumerate(r["steps"]) if st["L"]["thdn"] > -40.0]
    assert raw.meta["stop_reason"] == "thdn" and over == [len(r["steps"]) - 1], (r["stopped"], [st["L"]["thdn"] for st in r["steps"]])
    assert f"{r['steps'][-1]['L']['thdn']:.1f} dB" in r["stopped"]       # the stop quotes the table's figure


def test_the_frequency_sweeps_summaries_leave_an_overloaded_step_out():
    """A fixed 0 dBV input range whose last step clips the analyzer's input: the worst THD+N, the gains and the verdict
    were read from that step (-15 dB, 2.6 dB of 'gain loss'), the analyzer's clipping, not the device's."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=10.0)
    q = QA403(fake, settle_s=0.0, relock_s=0)
    q.connect()
    q.arm(ST.CEILING_DBV)
    s = cfg(tvf={"pts": "1", "level": -25.0, "emph": "RIAA inv", "range": 0, "floor": "Off", "settle": None, "fft": 8192})
    raw, r = run(q, "tvf", s)
    over = [st for st in r["steps"] if st["overloaded"]]
    assert over and not r["steps"][0]["overloaded"], [st["overloaded"] for st in r["steps"]]
    for c in "LR":
        ch = r["channels"][c]
        assert ch["worstThdn"] < -60.0 and ch["worstAt"] < over[0]["f"]
        assert ch["gainMin"] == pytest.approx(10.0, abs=0.05) and ch["gainMax"] == pytest.approx(10.0, abs=0.05)
    assert all(v < -60.0 for v in E.verdict("tvf", r, {"tvf": -100.0})["values"].values())
    assert any("overloaded step at 20 kHz is left out" in c["text"] for c in r["checks"])
    assert r["steps"][-1]["L"]["thdn"] > -30.0                       # the table keeps the step as read


def test_level_and_distortion_crosstalk_counts_where_the_crosstalk_page_does():
    """channels-7: Level & distortion counted the listening input's tone 6 dB clear of its floor, said to be 'as the
    Crosstalk page reads it', which counts at 9 dB; on noise alone it printed a crosstalk figure about once in 250."""
    from app import xtalk as X
    fs, n = 48000, 8192
    f = E.signals.bin_centred(1000.0, fs, n)
    need = X.need(f, fs, n, 2)                                         # the Crosstalk page's gate, for its two readings
    assert need > 5.0
    rng = np.random.default_rng(7)
    hits = 0
    for _ in range(1500):
        pv, nv = E._tone_power(rng.normal(0.0, 1e-6, n), f, fs)
        hits += pv > need * nv
    assert hits <= 1


def test_level_and_distortion_crosstalk_on_noise_alone_counts_nothing_and_its_bound_is_whole_db():
    """channels2-15: on a loopback with no leak, Level & distortion's crosstalk counted a noise-made figure in 1 of 60
    seeds, and its bound (the floor x 8, sd 1.4 dB from seed to seed) was printed to 0.1 dB. Now the gate is the
    Crosstalk page's for two readings, the bound is widened for the floor's scatter and printed in whole dB."""
    from app import readings as RD
    for seed in range(1, 31):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed)
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = cfg(thd={"fft": 32768, "level": -10.0})
        r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(qa, s)), s)
        x = r["crosstalk"]
        assert x["LR"] is None and x["RL"] is None and x["dpLR"] is None and x["dpRL"] is None, (seed, x)
        if seed == 1:
            row = [rw for rw in RD.readings_rows("thd", r) if rw[0] == "Crosstalk L→R / R→L"][0]
            assert row[1] == f"< {math.ceil(x['floorLR'] - 1e-9)} dB, below the listening input's noise", row


def test_an_input_the_generator_did_not_play_has_no_gain_volts_or_watts(qa):
    # Generator channels = Left: R holds crosstalk and noise; its level and noise stay (the other input shows crosstalk),
    # but a gain read off its floor (about -150 dB), and volts and watts, are not figures of the device
    s = cfg(thd={"level": -6.0, "fft": 16384, "range": 0}, path={"chan": "Left"})
    raw, r = run(qa, "thd", s)
    assert r["tone"]["channels"] == "L"
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["gain"] == pytest.approx(0.0, abs=0.02) and L["volts"] is not None
    assert R["gain"] is None and R["volts"] is None and R["watts"] is None
    # nor its THD, THD+N, SNR, SINAD or harmonics: noise and crosstalk over a tone it never had (R read THD+N +35.9 dB,
    # SNR -35.9 dB); its plain levels stand
    for k in ("thd", "thdn", "snr", "sinad", "enob", "thdFloor", "thdnLevel", "fundamental", "phase"):
        assert R[k] is None, k
    assert R["harmonics"] == [] and R["playing"] is False
    assert R["level"] is not None and R["rmsWide"] is not None and R["noiseLevel"] is not None
    assert L["thdn"] is not None and L["snr"] is not None
    assert "/" not in r["summary"], r["summary"]                              # 'THD+N -75.0 dB', not '-75.0 / 35.9 dB'


def test_a_response_gives_an_input_the_generator_did_not_play_no_gain_flatness_or_phase(qa):
    """Generator channels = Left: R read 'Gain at 1 kHz' -69.8 dB and a flatness of -36 / +35 dB off its own noise.
    With the right input as the reference R is read whatever played, and keeps its readings."""
    s = cfg(fr={"len": 65536, "level": -10.0, "range": 6}, path={"chan": "Left"})
    raw, r = run(qa, "fr", s)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["gain1k"] is not None and L["flatMin"] is not None and L["playing"] is True
    for k in ("gain1k", "gainRef", "flatMin", "flatMax", "phase20", "phase20k", "gd20us", "pd20kUs", "corners"):
        assert R[k] is None, k
    assert R["playing"] is False and all(a["gain"] is None and a["phase"] is None for a in R["at"])
    # IN R listening at the device's input (here the left output itself), the reference: read, and kept, everywhere
    from app import plots
    from app.readings import readings_rows
    import matplotlib.pyplot as plt
    q2 = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT L±"}), settle_s=0.0, input_wiring="balanced")
    q2.connect()
    q2.arm(0.0, output="balanced")
    s2 = cfg(fr={"len": 65536, "level": -10.0, "range": 6, "ref": "Right input"}, path={"chan": "Left"})
    raw2, r2 = run(q2, "fr", s2)
    assert r2["reference"] == "Right input" and r2["channelsPlayed"] == "L"
    assert r2["channels"]["R"]["gain1k"] is not None and r2["channels"]["R"]["flatMin"] is not None
    rows = {x[0]: x for x in readings_rows("fr", r2)}
    assert rows["Gain at 1 kHz"][2] != "—", rows["Gain at 1 kHz"]
    fig = plt.figure()
    ax = fig.add_axes([0.1, 0.1, 0.8, 0.8])
    plots.draw(ax, "fr", dict(r2, graph={k: v for k, v in r2["graph"].items() if k != "rel"}), s2, "gain")
    assert "IN R" in [ln.get_label() for ln in ax.lines]
    plt.close(fig)


def test_best_thdn_is_taken_from_steps_that_see_their_second_harmonic():
    """sweeps2-17: a device with -52.8 dB THD at every frequency read 'Best THD+N -106.7 dB at 16 kHz', where H2 is above
    the 20 kHz band and THD+N is the noise alone; and a step whose H2 lobe crosses the band's top reads a part of it."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.01, 0.01))
    q = QA403(fake, settle_s=0.0, relock_s=0, sample_rate=48000)
    q.connect()
    q.arm(ST.CEILING_DBV, output="balanced")
    _, r = run(q, "tvf", cfg(tvf={"level": -10.0, "settle": None, "floor": "Off"}))
    top = r["band"][1]
    for c in "LR":
        ch = r["channels"][c]
        assert ch["bestThdn"] > -56 and 2 * ch["bestAt"] < top and ch["bestBlind"] is False, ch
    # only steps whose harmonics are above the band: the best is shown, and marked
    _, r = run(q, "tvf", cfg(tvf={"level": -10.0, "settle": None, "floor": "Off", "start": 12500.0, "stop": 20000.0}))
    assert r["channels"]["L"]["bestBlind"] is True and r["channels"]["L"]["bestThdn"] < -80
    # gate-b14-n2: the readings (and the report, which prints them) say so too, not a bare figure
    from app import readings as RD
    rows = RD.readings_rows("tvf", r)
    i = [row[0] for row in rows].index("Best THD+N")
    assert rows[i + 1][0] == "  at" and rows[i + 2] == ["  what it reads"] + ["noise only: its harmonics are above the band"] * 2, rows[i:i + 3]
    # H2 of a 9999 Hz step is just inside the band, its lobe across the top: listed with the steps THD+N can't see whole
    _, r = run(q, "tvf", cfg(tvf={"level": -10.0, "settle": None, "floor": "Off", "pts": "Custom", "list": "1000, 9999", "fft": 32768}))
    st = r["steps"][-1]
    assert 2 * st["f"] <= top
    reach = [x["text"] for x in r["checks"] if "the band's top" in x["text"]]
    assert reach and "harmonic on the band's top" in reach[0] and "THD+N reads only a part of it" in reach[0], [x["text"] for x in r["checks"]]


def _tone_raw(fft, f0, v_rms, seed, exact=False, fs=48000, floor_dbv=-116.7):
    """A clean tone at f0 in white noise of floor_dbv over 20 Hz - 20 kHz, both channels, one block."""
    rng = np.random.default_rng(seed)
    t = np.arange(fft) / fs
    arr = {}
    for c in "LR":
        x = v_rms * math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3) + rng.normal(0.0, 10 ** (floor_dbv / 20) * math.sqrt((fs / 2) / 19980.0), fft)
        arr[c] = x.reshape(1, fft).astype(np.float32)
    meta = {"tone": True, "f": f0, "dbv": 20 * math.log10(v_rms), "channels": "LR", "fft": fft, "avg": 1, "out_wiring": "balanced",
            "in_wiring": "balanced", "exact": exact, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6,
            "output_range": 8, "overloaded": False, "block_starts": [0]}
    return E.Raw("thd", fs, arr, meta)


def test_the_density_with_the_tone_on_is_the_noise_or_a_dash_never_the_tone_s_skirt():
    """tones2-9: the 1 kHz density 'with the tone on' read the tone's own skirt: 53 nV/rtHz for 10.3 through Kaiser 14 on
    a bin, 580 through Hann for a tone between bins read by Window (a line's skirt was masked 32 bins out at most, and
    judged against a ring beside it that was itself skirt). Now the noise within 15 %, or a dash where the skirt fills
    the third octave."""
    from qa403 import signals
    fs, fft = 48000, 32768
    truth = 10 ** (-116.7 / 20) / math.sqrt(19980) * 1e9
    for seed in range(3):
        raw = _tone_raw(fft, signals.bin_centred(1000.0, fs, fft), 1.0, 20 + seed)
        d = E.analyse_thd(raw, cfg(thd={"fft": fft, "win": "Kaiser 14", "xtalk": "Off"}))["channels"]["L"]["density"]["at"]["1000"]
        assert d is None or d == pytest.approx(truth, rel=0.15), ("Kaiser 14 on a bin", seed, d)
        raw = _tone_raw(fft, 1000.3, 1.0, 40 + seed, exact=True)
        r = E.analyse_thd(raw, cfg(thd={"fft": fft, "win": "Hann", "xtalk": "Off", "fit": "Window", "round": "Off", "freq": 1000.3}))
        assert r["fit"]["how"] == "Window"
        d = r["channels"]["L"]["density"]["at"]["1000"]
        assert d is None or d == pytest.approx(truth, rel=0.15), ("Hann between bins", seed, d)
        # the noise away from the tone still reads
        assert r["channels"]["L"]["density"]["at"]["10000"] == pytest.approx(truth, rel=0.15)


def test_the_sweeps_noise_and_snr_leave_out_every_harmonic_in_the_band():
    """A device with steady noise that clips at 8 V peak, at 192 kHz (no harmonic folds back): the steps' SNR and `noise`
    left out H2 to H10 only, so a clipped step's H11 and up read as noise rising 48 dB with the level (the Noise view
    -44 to -26 dBV over a -91.6 dBV floor) and the frequency sweep's SNR 58.9 dB for a true 106.3. THD keeps H2 to H10."""
    def bench():
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=8.0, dut_knee=0.9,
                            dut_noise=2e-5)
        q = QA403(fake, settle_s=0.0, relock_s=0, sample_rate=192000)
        q.connect()
        q.arm(0.0, output="balanced")
        return q
    q = bench()
    s = cfg(tvl={"from": -7.0, "to": -3.0, "step": 1.0, "freq": 1000.0, "range": 24, "fft": 65536}, analyzer={"rate": 192000})
    raw, r = run(q, "tvl", s)
    clipped = [st for st in r["steps"] if st["L"]["thd"] is not None and st["L"]["thd"] > -50]
    assert len(clipped) >= 2, [st["L"]["thd"] for st in r["steps"]]
    for st in r["steps"]:
        x = st["L"]
        assert abs(x["fundamental"] + x["noise"] - x["floorLevel"]) < 1.5, (st["dbv"], x["fundamental"] + x["noise"], x["floorLevel"])
        # THD is the same H2 to H10 reading as before
        i = r["steps"].index(st)
        old = SW.tone_reading(E.step_block(raw, "L", i), 192000, st["f"], int(st["fft"]), 1, lo=20.0, hi=20000.0,
                              window_name=E.WINDOW_KEYS[s["tvl"]["win"]], weighting="none", max_harmonic=10, family=2)
        assert x["thd"] == E.num(old.thd_db, 3) and x["h"] == [E.num(v, 2) for _, v in old.harmonics_dbc[:4]]
    q = bench()
    s = cfg(tvf={"level": -5.0, "pts": "1", "settle": None, "range": 24, "stop": 600.0, "fft": 65536}, analyzer={"rate": 192000})
    raw, r = run(q, "tvf", s)
    for st in r["steps"]:
        assert st["L"]["thd"] is not None and st["L"]["thd"] > -50, st["L"]["thd"]
        assert abs(st["L"]["snr"] - (st["L"]["fundamental"] - st["L"]["floorLevel"])) < 1.0, (st["f"], st["L"]["snr"])


def test_the_sweeps_snr_reads_nothing_where_every_harmonic_leaves_the_leakage_no_bins_to_fit():
    """A clean device (steady noise, no clipping) at a low tone through Kaiser 5, 7 or Bartlett: with every harmonic to
    the band's top sought, their lobes left the bin-centred tone's leakage model 0 to 3 bins to fit to (leakage_misfit
    None), it was taken off unfitted and trusted whatever its size, and the SNR read 51 to 65 dB for a true 106, the
    Noise view's noise rising with the level. An unfitted model is now taken as unchecked: the SNR reads a dash (or
    the truth), never such a figure."""
    for win in ("Kaiser 5", "Kaiser 7", "Bartlett"):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_noise=2e-5)
        q = QA403(fake, settle_s=0.0, relock_s=0, sample_rate=48000)
        q.connect()
        q.arm(0.0, output="balanced")
        s = cfg(tvf={"level": -5.0, "pts": "Custom", "list": "41, 52.7", "settle": None, "range": 24, "fft": 8192, "win": win},
                analyzer={"rate": 48000})
        raw, r = run(q, "tvf", s)
        for st in r["steps"]:
            x = st["L"]
            truth = x["fundamental"] - x["floorLevel"]
            assert x["snr"] is None or abs(x["snr"] - truth) < 3.0, (win, st["f"], x["snr"], truth)
            assert x["noise"] is None or abs(x["fundamental"] + x["noise"] - x["floorLevel"]) < 3.0, (win, st["f"], x["noise"])
    # the model itself: fitted to no bins, a bin-centred tone's leakage reads nothing rather than a figure
    fs, n = 48000, 8192
    f0 = 9 * fs / n
    t = np.arange(n) / fs
    rng = np.random.default_rng(3)
    x = 1.0 * math.sqrt(2) * np.sin(2 * math.pi * f0 * t + 0.7) + 2e-5 * rng.standard_normal(n)
    sp = M.spectrum(x, fs, "kaiser5")
    a = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, "none", None, 20000.0)
    assert a.leakage_misfit is None
    assert not math.isfinite(a.snr_db) and a.leakage_over, a.snr_db


def test_a_bin_centred_tone_s_leakage_model_fitted_to_enough_bins_but_unchecked_reads_nothing():
    """sweeps-08 (again): the rule above read 'unchecked' only where the model was fitted to fewer than five bins. A
    234.4 Hz tone through Kaiser 7 at 8192 points and 192 kHz was fitted to exactly five, none of them standing 100
    times over the noise to check it by (leakage_misfit None), and the sweep's SNR read 89.4 dB for a true 106.7 (here
    82.2 for 100.8). What counts is whether the model could be checked, not how many bins it was fitted to: a dash, or
    the truth (read through Hann, which leaks nothing past its lobe for a tone on a bin)."""
    fs, n = 192000, 8192
    t = np.arange(n) / fs
    for k in (9, 10, 11):
        f0 = k * fs / n
        for seed in range(4):
            x = 1.0 * math.sqrt(2) * np.sin(2 * math.pi * f0 * t + 0.7) + 2e-5 * np.random.default_rng(seed).standard_normal(n)
            truth = M.analyse_tone_spectrum(M.spectrum(x, fs, "hann"), f0, 20.0, 20000.0, "none", 10).snr_db
            sp = M.spectrum(x, fs, "kaiser7")
            for hh in (0.45 * fs, 20000.0):
                a = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, "none", None, hh)
                assert not math.isfinite(a.snr_db) or abs(a.snr_db - truth) < 3.0, (k, seed, hh, a.snr_db, truth, a.leakage_misfit)


def test_a_bin_centred_tone_s_leakage_is_read_only_where_taking_it_off_leaves_the_figure_sure():
    """sweeps-f14: on a noisier device (the noise 81 dB under the tone) a bin-centred tone through Kaiser 5 or 7 at
    192 kHz and 8192 points left the SNR 2 to 19 dB out: with every harmonic sought, the leakage model's phase was
    fitted to 5 bins (234.4 Hz through Kaiser 7 read 75.6 dB for 80.9, inside the old 100-times bound), and where it
    was checked on hundreds of bins it was still trusted at any size, though the leakage, 20000 times the noise
    through Kaiser 5, beats with the noise by several times the noise itself. Now THD+N and the SNR read only where
    that scatter, and how unsure the fit leaves the phase, are under 0.7 of what is left: within about a dB, or a
    dash; and through Kaiser 7 a tone high enough for its leakage to be small still reads."""
    fs, n = 192000, 8192
    t = np.arange(n) / fs
    read = {}
    for win in ("kaiser5", "kaiser7"):
        for sd in (2e-4, 1e-4):
            for k in (10, 14, 17, 21, 30, 38, 43):
                f0 = k * fs / n
                for seed in range(3):
                    x = math.sqrt(2) * np.sin(2 * math.pi * f0 * t + 0.3 + seed) + sd * np.random.default_rng(seed).standard_normal(n)
                    truth = M.analyse_tone_spectrum(M.spectrum(x, fs, "hann"), f0, 20.0, 20000.0, "none", 10).snr_db
                    sp = M.spectrum(x, fs, win)
                    for mh, hh in ((None, max(20000.0, min(10 * f0, 0.45 * fs))), (10, None)):
                        a = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, "none", mh, hh)
                        if math.isfinite(a.snr_db):
                            read[win] = read.get(win, 0) + 1
                            assert abs(a.snr_db - truth) < 2.0, (win, sd, k, seed, mh, a.snr_db, truth, a.leakage_misfit)
                            assert not a.leakage_over
                        if math.isfinite(a.thdn_db):
                            assert abs(-a.thdn_db - truth) < 2.0, (win, sd, k, seed, mh, a.thdn_db, truth)
    assert read.get("kaiser7", 0) >= 4, read


def test_thd_states_how_far_it_counts_and_what_lies_past_the_table():
    # the window stated THD's count by rules of its own (H2 to H19 under H10, H2 to H99 or H23 under Band): the engine
    # gives its own, and under Band, where a low tone's THD runs past the table's H20, what it counted up there
    f0 = round(100 / (48000 / 32768)) * 48000 / 32768                   # 99.6 Hz, the tone as played
    q = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(150 * f0, 0.01)]), settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    raw, r = run(q, "thd", cfg(thd={"level": 0.0, "fft": 32768, "harm": "Band", "freq": 100}))
    L = r["channels"]["L"]
    assert L["thdTop"] == 200 and L["thd"] == pytest.approx(-40.0, abs=0.2)
    assert L["thdAboveListed"] == pytest.approx(-40.0, abs=0.2)
    assert all(h["dbc"] is None for h in L["harmonics"])                 # the table's H2 to H20 hold none of it
    r10 = E.analyse_thd(raw, ST.validate_patch(cfg(thd={"level": 0.0, "fft": 32768, "harm": "Band", "freq": 100}), {"thd": {"harm": "H10"}}))
    assert r10["channels"]["L"]["thdTop"] == 10 and r10["channels"]["L"]["thdAboveListed"] is None


def test_hum_check_on_a_wide_notch_says_none_is_clear_and_suggests_no_tone_under_20_hz():
    """tones2-4: a tone on the mains with the notch at half the mains' spacing or more (FFT 4096 with a 100 Hz tone)
    raised StopIteration, and the run failed; a 46.9 Hz tone was told 11.88 Hz (or 6.88 Hz) would count the hum."""
    out = E.hum_checks(100.0, 60.0, 35.2, 2 * 48000 / 4096)
    assert len(out) == 1 and "No frequency within 75 Hz is clear" in out[0]["text"] and "larger FFT" in out[0]["text"]
    for mains in (50.0, 60.0):
        for n in (4096, 8192, 16384, 32768):
            for win in ("hann", "blackmanharris", "flattop"):
                for c in E.hum_checks(46.875, mains, E.notch_hz(48000, n, win), 2 * 48000 / n, 0.45 * 48000):
                    m = re.search(r"([\d.]+) Hz would count it", c["text"])
                    if m:
                        f = float(m.group(1))
                        assert f >= 20.0 and all(abs(f - k * mains) > E.notch_hz(48000, n, win) for k in range(1, 7))


def _hum_qa(hum, seed):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed, hum=hum)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


def test_a_tone_above_0_45_of_the_rate_with_hum_at_the_inputs_runs():
    """tones2-5: a tone of 22 kHz at 48 kHz (the Frequency setting allows up to 22.8 kHz) left no harmonic to take out of
    the spurs, and any hum line standing clear failed the run with 'zero-size array to reduction operation minimum'."""
    for seed in (1, 2, 3):
        raw, r = run(_hum_qa([(60.0, 10e-6)], seed), "thd", cfg(thd={"fft": 32768, "freq": 22000.0, "level": -6.0, "range": 6, "xtalk": "Off"}))
        assert r["tone"]["hz"] == pytest.approx(22000.0, abs=3)
        assert all(sp["hz"] < 0.45 * 48000 for c in "LR" for sp in r["channels"][c].get("spurs") or [])


def _thd_record(fs, fft, f0=1000.0):
    rng = np.random.default_rng(1)
    t = np.arange(fft) / fs
    f0 = round(f0 * fft / fs) * fs / fft
    x = [(0.5 * math.sqrt(2) * np.sin(2 * np.pi * f0 * t) + rng.normal(0, 1e-6, fft)).reshape(1, fft).astype(np.float32) for _ in "LR"]
    meta = {"tone": True, "f": f0, "dbv": 20 * math.log10(0.5), "channels": "LR", "fft": fft, "avg": 1, "out_wiring": "balanced",
            "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6,
            "output_range": 8, "overloaded": False, "block_starts": [0]}
    return E.Raw("thd", fs, {"L": x[0], "R": x[1]}, meta)


def _today(rate=48000, **groups):
    """Settings as a kept run is analysed with today's analysis settings: not checked against the run's own rate or size."""
    s = cfg(thd={"xtalk": "Off"})
    s["analyzer"]["rate"] = rate
    for g, kv in groups.items():
        s[g].update(kv)
    return s


def test_a_typed_fundamental_near_or_past_nyquist_and_an_empty_band_say_why():
    """tones2-5, tones2-25: a Typed fundamental at 22 kHz or 23.99 kHz (48 kHz) or 90 kHz (192 kHz) failed in spurs(); at
    30 kHz (48 kHz) it indexed past the spectrum; a Custom band 100-120 Hz at FFT 1024 (bins 46.9 Hz apart) failed with
    argmax of an empty sequence (Level & distortion) or formatting None (Noise & hum). The first now read; the others are
    refused in words."""
    raw = _thd_record(48000, 32768)
    for f in (22000.0, 23990.0):
        assert E.analyse_thd(raw, _today(thd={"fft": 32768, "fund": "Typed", "fundHz": f}))["summary"]
    assert E.analyse_thd(_thd_record(192000, 32768), _today(192000, thd={"fft": 32768, "fund": "Typed", "fundHz": 90000.0}))["summary"]
    with pytest.raises(E.MeasureError, match="above what this run captures"):
        E.analyse_thd(raw, _today(thd={"fft": 32768, "fund": "Typed", "fundHz": 30000.0}))
    with pytest.raises(E.MeasureError, match="holds no FFT bin at 1024 points"):
        E.analyse_thd(_thd_record(48000, 1024), _today(thd={"fft": 1024, "band": "Custom", "lo": 100.0, "hi": 120.0}))
    rng = np.random.default_rng(2)
    nz = {c: rng.normal(0, 1e-6, (4, 1024)).astype(np.float32) for c in "LR"}
    nraw = E.Raw("noise", 48000, nz, {"input_range": 0, "fft": 1024, "avg": 4, "overloaded": False, "block_starts": [i * 1024 for i in range(4)],
                                      "block_segments": [0] * 4, "in_wiring": "balanced", "load_ohms": 0.0})
    with pytest.raises(E.MeasureError, match="holds no FFT bin at 1024 points"):
        E.analyse_noise(nraw, _today(noise={"fft": 1024, "avg": 4, "band": "Custom", "lo": 100.0, "hi": 120.0}))
    assert E.analyse_noise(nraw, _today(noise={"fft": 1024, "avg": 4, "band": "Custom", "lo": 100.0, "hi": 150.0}))["summary"]


def test_noise_alone_and_the_noise_share_leave_out_every_harmonic_in_the_band():
    """A clip's odd harmonics to H19 at 1 kHz, noise -116.7 dBV: with Maximum harmonic order H10 or H5, 'Noise alone' read
    -79.4 / -72.4 dBV and the noise 1 % / 5 % of THD+N, as H11 to H19 counted as noise. The noise reads -116.7 dBV."""
    fs, fft = 48000, 131072
    f0 = round(1000 * fft / fs) * fs / fft
    t = np.arange(fft) / fs
    x = np.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3)
    for h in range(3, 20, 2):
        x = x + np.sqrt(2) * 10 ** ((-60.0 - 40 * math.log10(h / 3)) / 20) * np.sin(2 * np.pi * h * f0 * t + 0.2 * h)
    rng = np.random.default_rng(3)
    sd = 10 ** (-116.7 / 20) * math.sqrt((fs / 2) / 19980.0)
    blocks = {c: (x + rng.normal(0.0, sd, fft)).reshape(1, fft).astype(np.float32) for c in "LR"}
    meta = {"tone": True, "f": f0, "dbv": 0.0, "channels": "LR", "fft": fft, "avg": 1, "out_wiring": "balanced",
            "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6,
            "output_range": 8, "overloaded": False, "block_starts": [0]}
    raw = E.Raw("thd", fs, blocks, meta)
    for harm in ("H10", "H5"):
        L = E.analyse_thd(raw, cfg(thd={"fft": fft, "harm": harm, "xtalk": "Off"}))["channels"]["L"]
        assert L["snr"] == pytest.approx(116.7, abs=0.5) and L["noiseLevel"] == pytest.approx(-116.7, abs=0.5), harm
        assert L["made"]["share"]["noise"] < 0.02, harm


def test_a_sweep_whose_harmonics_are_crowded_keeps_thd_n_and_its_check_doesnt_deny_it(qa):
    """A tone a few bins up through a wide window: the harmonics' lobes fill the bins between them, so THD and SNR can't
    be read, but THD+N still is. The sweep's check said 'no step has THD, THD+N or SNR' beside steps that showed a THD+N
    figure and a summary that quoted the worst. It names THD+N only where a step lacks it."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = cfg(tvl={"freq": 11 * 48000 / 8192, "from": -30.0, "to": -10.0, "step": 10.0, "floor": "Off", "fft": 8192, "win": "Kaiser 14"})
    raw, r = run(q, "tvl", s)
    assert all(st["L"]["thdn"] is not None and st["L"]["thd"] is None and st["L"].get("harmonicsUnread") for st in r["steps"]), r["steps"]
    said = [c["text"] for c in r["checks"]]
    assert any("so no step has THD or SNR: a larger FFT size per step reads them." in t for t in said), said
    assert not any("THD+N or SNR" in t for t in said), said
    q.close()
