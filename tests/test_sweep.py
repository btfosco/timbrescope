import math
import numpy as np
import math
import pytest

from qa403 import QA403, AboveCeiling, NotArmed
from qa403 import sweep as S
from qa403 import protocol as P
from qa403.fake import FakeAnalyzer


def armed(wiring=None, ceiling=0.0, **fake_kw):
    fake = FakeAnalyzer(wiring=wiring or {"IN L": "OUT L", "IN R": "OUT R"}, **fake_kw)
    qa = QA403(fake, settle_s=0.0, via6_s=0.0)
    qa.connect()
    qa.arm(ceiling)
    return qa, fake


def test_points():
    assert S.points(20, 20000, per_octave=1).tolist() == pytest.approx(np.geomspace(20, 20000, 11).tolist())
    assert len(S.points(20, 20000, n=31)) == 31
    assert S.points(-40, 0, step=2, spacing="linear").tolist() == list(range(-40, 1, 2))
    assert S.points(-40, -1, step=2, spacing="linear")[-1] == -1          # the stop point is always included
    with pytest.raises(ValueError):
        S.points(20, 20000, n=10, per_octave=3)


def test_auto_range_keeps_headroom():
    assert S.auto_range(-20) == 0
    assert S.auto_range(-3.5) == 0
    assert S.auto_range(-2.5) == 6
    assert S.auto_range(50) == 42


def test_frequency_sweep_of_a_loopback_reads_flat_gain_and_zero_phase():
    qa, fake = armed()
    freqs = S.points(20, 20000, per_octave=1)
    res = S.frequency_sweep(qa, freqs, -6.0, channels="LR", delay_frames=fake.latency_frames(qa.sample_rate))
    assert res.stopped is None and len(res.steps) == len(freqs)
    for c in "LR":
        assert np.nanmax(np.abs(res.series(c, "gain_db"))) < 0.01
        assert np.nanmax(np.abs(res.series(c, "phase_deg"))) < 0.05
        assert np.nanmax(np.abs(res.series(c, "level_dbv") + 6.0)) < 0.01     # 20 Hz included: no band-edge loss
    assert {s.input_range for s in res.steps} == {0}                           # -6 dBV + 3 dB headroom: the 0 dBV range


@pytest.mark.parametrize("fs", [48000, 96000, 192000])
def test_the_simulated_analyzer_delays_as_the_real_one_does(fs):
    # the real unit's delay at each rate, a fraction of a frame included: a straight loopback, read with the delay the
    # app takes off (LOOPBACK_DELAY_FRAMES), reads 0 degrees up to 20 kHz (it read +45.5 degrees at 20 kHz at 48 kHz
    # when the simulation delayed by 46 whole frames), and continuous streams carry the fraction across their chunks
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, noise=False)
    qa = QA403(fake, sample_rate=fs, settle_s=0.0, via6_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(0.0)
    assert fake.latency == S.LOOPBACK_DELAY_FRAMES[fs]
    res = S.frequency_sweep(qa, [20.0, 1000.0, 10000.0, 20000.0], -6.0, channels="LR", delay_frames=S.LOOPBACK_DELAY_FRAMES[fs])
    for c in "LR":
        assert np.nanmax(np.abs(res.series(c, "phase_deg"))) < 0.01 and np.nanmax(np.abs(res.series(c, "gain_db"))) < 0.002
    f, n = 20000.0, 8 * P.CHUNK_FRAMES
    st = fake.open_stream(4)
    t = np.arange(n) / fs
    x = np.sin(2 * np.pi * f * t)
    got = []
    for k in range(0, n, P.CHUNK_FRAMES):
        st.put(P.interleave_out(P.volts_to_dac(x[k:k + P.CHUNK_FRAMES], 8, fake.cal.dac_db[8][1]), np.zeros(P.CHUNK_FRAMES)))
        got.append(P.deinterleave_in(st.get())[0])
    st.close()
    y = np.concatenate(got)[n // 2:]
    want = np.sin(2 * np.pi * f * (t[n // 2:] - fake.latency / fs))
    y = y / (y @ want / (want @ want))                     # the amplitude aside: the output range's scale isn't under test
    assert np.max(np.abs(y - want)) < 0.001


def test_phase_reads_the_analyzer_delay_when_it_is_not_removed():
    qa, fake = armed()
    res = S.frequency_sweep(qa, [1000.0], -6.0, delay_frames=0.0)
    expect = -360 * res.steps[0].freq_hz * fake.latency_frames(qa.sample_rate) / qa.sample_rate
    assert res.steps[0].readings["L"].phase_deg == pytest.approx((expect + 180) % 360 - 180, abs=0.05)


def test_dwell_plays_longer_and_still_reads_the_block():
    qa, fake = armed()
    a = S.frequency_sweep(qa, [1000.0], -10.0, delay_frames=fake.latency_frames(qa.sample_rate))
    b = S.frequency_sweep(qa, [1000.0], -10.0, delay_frames=fake.latency_frames(qa.sample_rate), dwell_s=0.2)
    assert b.steps[0].readings["L"].gain_db == pytest.approx(a.steps[0].readings["L"].gain_db, abs=0.005)
    assert b.steps[0].readings["L"].phase_deg == pytest.approx(0.0, abs=0.05)


def test_level_sweep_ranges_up_with_the_level():
    qa, fake = armed()
    res = S.level_sweep(qa, S.points(-40, 0, step=5, spacing="linear"), 1000.0)
    assert res.stopped is None and len(res.steps) == 9
    assert res.steps[0].input_range == 0 and res.steps[-1].input_range == 6     # 0 dBV + 3 dB headroom needs +6
    assert np.nanmax(np.abs(res.series("L", "gain_db"))) < 0.01


def test_level_sweep_stops_at_the_thdn_limit():
    qa, fake = armed(distortion=(0.0, 0.05))         # third harmonic grows 2 dB per dB: -52 dB at -10 dBV, -42 at -5
    res = S.level_sweep(qa, S.points(-40, 0, step=5, spacing="linear"), 1000.0, stop_thdn_db=-50.0)
    assert len(res.steps) == 8 and res.steps[-1].level_dbv == -5.0
    assert "stop limit" in res.stopped
    assert res.series("L", "thdn_db")[-1] > -50 > res.series("L", "thdn_db")[-2]


def test_an_overloading_step_is_measured_again_one_range_up():
    qa, fake = armed(ceiling=3.0)
    res = S.frequency_sweep(qa, [1000.0], 3.0, gain_guess_db=-20.0)    # the guess picks the 0 dBV range: +3 overloads
    s = res.steps[0]
    assert s.retried and s.input_range == 6 and not s.overloaded and res.stopped is None
    assert s.readings["L"].gain_db == pytest.approx(0.0, abs=0.01)


def test_sweeps_refuse_to_start_above_the_ceiling_or_unarmed():
    qa, fake = armed(ceiling=-10.0)
    streams = fake.streams
    with pytest.raises(AboveCeiling):
        S.level_sweep(qa, [-20, -10, -5], 1000.0)
    assert fake.streams == streams                                            # nothing played
    qa.disarm()
    with pytest.raises(NotArmed):
        S.frequency_sweep(qa, [1000.0], -20.0)


class DriftingFake(FakeAnalyzer):
    """A device whose gain settles after each new tone: +0.21, +0.054, +0.014, +0.003 dB ... on successive
    acquisitions of the same step, like a stage whose coupling capacitors are still charging."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.since_new_tone = 0
        self.last_out = None

    def stream(self, out: bytes) -> bytes:
        data = super().stream(out)
        self.since_new_tone = self.since_new_tone + 1 if out == self.last_out else 1
        self.last_out = out
        g = 1 + 0.1 * 0.25 ** self.since_new_tone
        raw_l, raw_r = P.deinterleave_in(data)
        return P.interleave_in(np.round(raw_l * g), np.round(raw_r * g))


def test_settling_measures_again_until_two_readings_agree():
    fake = DriftingFake(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    qa = QA403(fake, settle_s=0.0, via6_s=0.0)
    qa.connect()
    qa.arm(0.0)
    once = S.frequency_sweep(qa, [1000.0], -10.0, delay_frames=fake.latency)
    assert once.steps[0].tries == 1 and once.steps[0].settled is None
    assert once.steps[0].readings["L"].gain_db == pytest.approx(0.21, abs=0.01)       # caught mid-drift
    res = S.frequency_sweep(qa, [1000.0, 2000.0], -10.0, channels="LR", delay_frames=fake.latency, settle_db=0.02)
    for st in res.steps:
        assert st.settled and st.tries == 4                     # 0.21 -> 0.054 -> 0.014 -> 0.003 dB: the last pair agrees
        assert st.readings["L"].gain_db == pytest.approx(0.0, abs=0.006)
    assert res.unsettled == []


def test_a_step_that_never_settles_is_flagged():
    fake = DriftingFake()
    qa = QA403(fake, settle_s=0.0, via6_s=0.0)
    qa.connect()
    qa.arm(0.0)
    res = S.level_sweep(qa, [-20.0, -10.0], 1000.0, settle_db=1e-6, settle_tries=3)
    assert [st.tries for st in res.steps] == [3, 3]
    assert res.unsettled == [0, 1] and res.stopped is None
    with pytest.raises(ValueError):
        S.level_sweep(qa, [-20.0], 1000.0, settle_db=0.1, settle_tries=1)


def test_sweeps_can_keep_raw_recordings_report_progress_and_be_cancelled():
    qa, fake = armed()
    seen = []
    res = S.frequency_sweep(qa, [100.0, 1000.0, 5000.0], -10.0, channels="LR", keep_raw=True,
                            progress=lambda k, n, v: seen.append((k, n)))
    assert seen == [(0, 3), (1, 3), (2, 3)]
    left, right, start = res.steps[1].raw
    assert len(left) == 32768 and len(right) == 32768 and start > 0
    assert "raw" not in res.to_dict()["steps"][0]
    calls = []
    res = S.level_sweep(qa, [-30.0, -20.0, -10.0], 1000.0, should_stop=lambda: len(calls.append(1) or calls) > 2)
    assert len(res.steps) == 2 and res.stopped.startswith("cancelled")


def test_a_log_sweep_without_a_fade():
    from qa403 import signals
    full, block = signals.log_sweep(20, 20000, -10.0, 48000, 65536, fade_s=0.0)
    assert np.isfinite(block).all() and abs(block).max() > 0


def test_the_thdn_stop_lets_a_sweep_climb_out_of_the_hum_and_still_catches_clipping():
    # An amplifier with 5 mV of hiss: at 10 mV out THD+N is half the signal, and falls as the level rises. The stop at
    # 1 % used to end the sweep at its first step; it must wait for the reading to stop falling.
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9, dut_noise=0.005)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    res = S.level_sweep(qa, S.points(-60, 0, step=4, spacing="linear"), 1000.0, n=8192, channels="LR", input_range="auto",
                        gain_guess_db=20.0, stop_thdn_db=-40.0)
    worst = [max(r.thdn_db for r in st.readings.values()) for st in res.steps]
    assert worst[0] > -40.0 and min(worst) < -40.0                    # over the limit at first, under it in the middle
    assert res.stop_reason == "thdn" and len(res.steps) > 8           # and stopped where the amplifier clips, not at step 1
    assert worst[-1] > -40.0 and worst[-2] <= -40.0 and res.steps[-1].level_dbv > -12.0
    # distortion that is the device's own, over the limit and not falling: one more step to see which way it goes, then stop
    fake2 = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.3, 0.0))
    qa2 = QA403(fake2, relock_s=0)
    qa2.connect()
    qa2.arm(0.0, output="balanced")
    res2 = S.level_sweep(qa2, S.points(-20, 0, step=4, spacing="linear"), 1000.0, n=8192, channels="LR", stop_thdn_db=-40.0)
    assert res2.stop_reason == "thdn" and len(res2.steps) == 2


def test_the_frequency_sweep_flags_steps_whose_harmonics_are_out_of_reach():
    from app import engine as E
    steps = [{"f": f, "settled": None, "L": {"thd": -80.0, "thdn": -80.0}} for f in (1000.0, 5000.0, 8000.0, 12500.0, 16000.0)]
    out = E._sweep_checks(steps, "L", 60.0, 20000.0)
    # plain plurals and kHz at three figures, as the window says them: "2 steps from 12.5 kHz up have their second harmonic beyond 20 kHz"
    assert any(c["text"].startswith("2 steps from 12.5 kHz up have their second harmonic beyond 20 kHz") for c in out)
    out = E._sweep_checks(steps[:3], "L", 60.0, 20000.0)
    assert any(c["text"].startswith("1 step from 8 kHz up has its third harmonic beyond 20 kHz") for c in out)
    assert not any("(s)" in c["text"] for c in E._sweep_checks(steps + [{"f": 100.0, "settled": False, "spread": 0.3, "L": {"thd": None, "thdn": -80.0}}], "L", 60.0, 20000.0))
    assert not any("harmonic" in c["text"] for c in E._sweep_checks(steps[:2], "L", 60.0, 20000.0))


def test_normalised_thd_does_not_depend_on_the_order_of_the_steps():
    from app import engine as E
    def steps(order):
        out = []
        for f in order:
            gain = -6.0 * math.log2(f / 1000.0) if f > 1000 else 0.0           # a 6 dB/octave roll-off above 1 kHz
            out.append({"f": f, "L": {"gain": gain, "thd": -60.0, "hAll": [(2, -60.0), (3, -70.0)]}})
        return out
    up, down = steps([1000.0, 2000.0, 4000.0, 8000.0]), steps([8000.0, 4000.0, 2000.0, 1000.0])
    E.normalise_thd(up, "L")
    E.normalise_thd(down, "L")
    a = {st["f"]: st["L"]["thdNorm"] for st in up}
    b = {st["f"]: st["L"]["thdNorm"] for st in down}
    assert a == b and a[2000.0] > -60.0                                        # H2 of 2 kHz at 4 kHz is 6 dB down: raised back


def test_the_thdn_stop_lets_small_steps_fall_through_the_noise_and_counts_ten_harmonics():
    """A89: the falling exemption needed 0.5 dB; 0.25 dB steps in a device's noise ended the sweep at step 2. A92: H2-H10."""
    from qa403 import sweep as SW
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_noise=3e-5)      # a noisy device: THD+N falls a dB a dB
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    levels = [round(-60.0 + 0.25 * i, 4) for i in range(41)]                 # -60 to -50 dBV in 0.25 dB steps
    res = SW.level_sweep(qa, levels, 1000.0, n=8192, channels="L", input_range=0, stop_thdn_db=-60.0)
    assert res.stop_reason != "thdn" or len(res.steps) > 20, (res.stop_reason, len(res.steps), res.stopped)
    assert all(len(st.readings["L"].harmonics_dbc) <= SW.SWEEP_HARMONICS_COUNTED - 1 for st in res.steps)


def test_the_thdn_stop_judges_falling_by_half_the_level_step(monkeypatch):
    """A step over the limit counts as falling only when it reads min(0.5, max(0.1, half the level step)) dB under the
    step before: the half step was taken against the step just measured (always 0), so 0.1 dB of scatter let the sweep
    play on louder. 2 dB steps, THD+N over the limit and drifting down 0.2 dB a step: it stops at step 2."""
    import dataclasses
    sched = {-20.0: -30.0, -18.0: -30.2, -16.0: -30.4, -14.0: -30.6, -12.0: -30.8, -10.0: -31.0}
    state = {}
    real = S.analyse_tone_spectrum
    monkeypatch.setattr(S, "analyse_tone_spectrum", lambda sp, f0, *a, **k: dataclasses.replace(real(sp, f0, *a, **k), thdn_db=sched[state["lvl"]]))
    qa, _ = armed()
    rec0 = qa.record
    def rec(*a, **k):
        state["lvl"] = round(k["tone_dbv"], 3)
        return rec0(*a, **k)
    qa.record = rec
    res = S.level_sweep(qa, list(sched), 1000.0, n=8192, stop_thdn_db=-40.0)
    assert res.stop_reason == "thdn" and [st.level_dbv for st in res.steps] == [-20.0, -18.0], res.stopped
    # a step a full 0.5 dB under the one before still falls (the hum and hiss a sweep climbs out of)
    sched.update({-18.0: -30.6, -16.0: -31.2, -14.0: -31.8, -12.0: -32.4, -10.0: -33.0})
    assert S.level_sweep(qa, list(sched), 1000.0, n=8192, stop_thdn_db=-40.0).stop_reason != "thdn"


def test_the_reach_check_tells_thd_from_thdn():
    """THD counts harmonics to 0.45 fs whatever the band; only THD+N stops at the band's top. At 96 kHz with the 20-20k
    band, THD reads H2 of every step from 10 kHz up: the check said it couldn't, and advised a rate already in use."""
    from app import engine as E
    steps = [{"f": f, "settled": None, "L": {"thd": -49.0, "thdn": -49.0}} for f in (2000.0, 10020.0, 12600.0, 15900.0, 20000.0)]
    out = [c["text"] for c in E._sweep_checks(steps, "L", 60.0, 20000.0, 43200.0) if "harmonic" in c["text"]]
    assert out == ["4 steps from 10 kHz up have their second harmonic beyond the band's top, 20 kHz: THD counts it there (to 43.2 kHz), "
                   "THD+N leaves it out. The 20-80k band takes it into THD+N."], out
    assert not any("can't be seen" in t or "THD and THD+N" in t for t in out)
    # at 48 kHz: past 21.6 kHz neither figure sees H2; the 10 kHz step's H2 (20.05 kHz) is in THD alone
    out = [c["text"] for c in E._sweep_checks(steps, "L", 60.0, 20000.0, 21600.0) if "harmonic" in c["text"]]
    assert out[0].startswith("3 steps from 12.6 kHz up have their second harmonic beyond 21.6 kHz, the reach of THD and THD+N")
    # (changed on purpose: the 20-80k band is offered at 192 kHz only, so THD+N is told that rate)
    assert "96 kHz reaches it for THD; 192 kHz with the 20-80k band, for THD+N too." in out[0], out[0]
    assert out[1].startswith("1 step at 10 kHz has its second harmonic beyond the band's top, 20 kHz: THD counts it there")
    # third harmonic past the band alone (7 kHz at 96 kHz): THD+N shows only even-order distortion
    out = [c["text"] for c in E._sweep_checks(steps[:1] + [{"f": 7000.0, "settled": None, "L": {"thd": -49.0, "thdn": -49.0}}], "L", 60.0, 20000.0, 43200.0)]
    assert out == ["1 step from 7 kHz up has its third harmonic beyond the band's top, 20 kHz: THD counts it there, THD+N leaves it out, "
                   "so THD+N there shows even-order distortion only."], out


def test_the_reach_check_says_thdn_reads_a_part_of_an_h2_just_past_the_band_top():
    """sweeps2-17-again: the 10.0005 kHz ISO step's H2 (20.001 kHz) sits just past the 20 kHz top, its lobe across it:
    THD+N read -59.7 dB, a sixth of H2's power, and the check said 'beyond the band's top ... THD+N leaves it out'."""
    from app import engine as E
    st = lambda f: {"f": f, "fft": 32768, "settled": None, "L": {"thd": -53.0, "thdn": -59.7}}          # noqa: E731
    out = [c["text"] for c in E._sweep_checks([st(5000.0), st(10000.49)], "L", 60.0, 20000.0, 21600.0, fs=48000, win="Hann", fft=32768)
           if "harmonic" in c["text"]]
    assert out == ["1 step from 10 kHz up has its second harmonic on the band's top, 20 kHz: THD counts it there (to 21.6 kHz), "
                   "THD+N reads only a part of it. The 20-30k or 20-80k band takes it into THD+N."], out
    out = [c["text"] for c in E._sweep_checks([st(10000.49), st(10019.53)], "L", 60.0, 20000.0, 21600.0, fs=48000, win="Hann", fft=32768)
           if "harmonic" in c["text"]]
    assert "at or beyond the band's top" in out[0] and "THD+N leaves it out, or reads only a part of it." in out[0], out
    out = [c["text"] for c in E._sweep_checks([st(10019.53)], "L", 60.0, 20000.0, 21600.0, fs=48000, win="Hann", fft=32768)
           if "harmonic" in c["text"]]
    assert "harmonic beyond the band's top" in out[0] and "THD+N leaves it out." in out[0], out


def test_the_level_stop_says_where_its_level_is():
    """Behind a 20 dB divider the readings are at the device's output, 20 dB above the analyzer's inputs: the stop said
    '+51.0 dBV on the inputs' when the inputs would get +31.0 dBV. Both are said; with nothing before the inputs, one."""
    qa, _ = armed(dut_gain_db=35.0)
    qa.ext_db = (-20.0, -20.0)
    res = S.level_sweep(qa, [-30.0, -20.0, -10.0, 0.0], 1000.0, n=8192, stop_level_dbv=35.0, gain_guess_db=55.0)
    assert res.stop_reason == "level" and "at the device's output (" in res.stopped and "dBV on the analyzer's inputs)" in res.stopped, res.stopped
    lvl = float(res.stopped.split("about ")[1].split(" dBV")[0])
    on = float(res.stopped.split("(")[1].split(" dBV")[0])
    assert on == pytest.approx(lvl - 20.0, abs=0.05)
    qa2, _ = armed(dut_gain_db=35.0)
    res2 = S.level_sweep(qa2, [-30.0, -20.0, -10.0, 0.0], 1000.0, n=8192, stop_level_dbv=15.0, gain_guess_db=35.0)
    assert res2.stop_reason == "level" and "dBV on the inputs, above" in res2.stopped and "device's output" not in res2.stopped, res2.stopped


def test_a_level_sweep_whose_thdn_stop_reads_nothing_goes_no_higher():
    """20 Hz on an 8k FFT is too few bins up for THD+N to read (a dash): its stop limit never tripped, and the sweep drove
    a stage clipping at 4 V to the top of its plan, 14 dB past where 1 % stopped it when THD+N read a figure there."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L"}, dut_gain_db=20.0, dut_clip_v=4.0, dut_knee=0.9)
    qa = QA403(fake, settle_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(6.0)
    res = S.level_sweep(qa, [-30.0, -27.0, -24.0, -21.0, -18.0, -15.0, -12.0, -9.0, -6.0, -3.0, 0.0], 20.0, n=8192,
                        stop_thdn_db=-40.0)
    assert res.stop_reason == "unread" and len(res.steps) == 1, (res.stop_reason, len(res.steps))
    assert "THD+N read nothing at step 1" in res.stopped and "larger FFT" in res.stopped
    res = S.level_sweep(qa, [-30.0, -27.0], 20.0, n=65536, stop_thdn_db=-40.0)       # a size that reads it: on as before
    assert res.stop_reason is None and len(res.steps) == 2 and all(math.isfinite(st.readings["L"].thdn_db) for st in res.steps)


def test_the_thdn_stop_sees_clipping_when_the_band_leaves_the_harmonics_out():
    """A band whose top lies under a 1 kHz tone's harmonics (20 Hz-1.5 kHz) read THD+N -58 dB at 33 % THD: the 1 % stop
    never tripped, and the sweep played 10 dB into hard clipping. The stop watches THD as well, and says which tripped."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L"}, dut_gain_db=20.0, dut_clip_v=4.0, dut_knee=0.9)
    qa = QA403(fake, settle_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(6.0)
    levels = [-30.0 + 2 * k for k in range(16)]
    res = S.level_sweep(qa, levels, 1000.0, n=16384, lo=20.0, hi=1500.0, stop_thdn_db=-40.0)
    last = res.steps[-1].readings["L"]
    assert res.stop_reason == "thdn" and len(res.steps) < len(levels), (res.stopped, len(res.steps))
    assert last.thd_db > -40.0 and last.thdn_db < -40.0, (last.thd_db, last.thdn_db)
    assert res.stopped.startswith(f"THD reached {last.thd_db:.1f} dB") and "THD+N, in the run's band of 20 Hz to 1.5 kHz, read" in res.stopped, res.stopped
    # the band holding the harmonics: THD+N trips it, said as before
    qa.arm(6.0)
    res = S.level_sweep(qa, levels, 1000.0, n=16384, stop_thdn_db=-40.0)
    assert res.stop_reason == "thdn" and res.stopped.startswith("THD+N reached ") and "band" not in res.stopped, res.stopped



def test_the_stop_says_why_thdn_read_under_thd_as_it_was():
    """When THD tripped the stop, the words said THD+N 'leaves out harmonics THD counts' even where the band held every
    one (a 1 kHz tone's H2 to H10 lie inside 20 Hz-20 kHz) and the weighting had only read them lower. The words say
    which: harmonics past the band's edges, or the weighting reading them lower."""
    levels = [-30.0 + 2 * k for k in range(16)]
    qa, _ = armed(ceiling=6.0, dut_gain_db=20.0, dut_clip_v=4.0, dut_knee=0.9)
    res = S.level_sweep(qa, levels, 1000.0, n=16384, weighting="RIAA", stop_thdn_db=-40.0)
    assert res.stop_reason == "thdn" and res.stopped.startswith("THD reached "), res.stopped
    assert "and its weighting, read " in res.stopped and "its weighting reads the harmonics lower" in res.stopped, res.stopped
    assert "leaves out" not in res.stopped, res.stopped
    # a band whose top lies under the harmonics: it leaves them out, those that read something named (clipping as
    # symmetric as this has odd ones only)
    qa.arm(6.0)
    res = S.level_sweep(qa, levels, 1000.0, n=16384, lo=20.0, hi=1500.0, stop_thdn_db=-40.0)
    assert res.stop_reason == "thdn" and res.stopped.endswith(": it leaves out H3, H5, H7 and H9, which THD counts)"), res.stopped
    # a 10 kHz tone at 192 kHz under a 20-80k band and A-weighting: H8 (at 80.02 kHz, the tone a bin above 10 kHz) lies
    # just past the top but reads nothing, so isn't named; the weighting is what read THD+N lower
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L"}, dut_gain_db=20.0, dut_clip_v=4.0, dut_knee=0.9), settle_s=0.0,
               via6_s=0.0, relock_s=0, sample_rate=192000)
    qa.connect()
    qa.arm(6.0)
    res = S.level_sweep(qa, [-16.0, -14.0, -12.0, -10.0, -8.0], 10000.0, n=32768, hi=80000.0, weighting="A", stop_thdn_db=-40.0)
    assert res.stop_reason == "thdn" and res.stopped.startswith("THD reached "), res.stopped
    assert res.stopped.endswith(": its weighting reads the harmonics lower)") and "leaves out" not in res.stopped, res.stopped
    assert S._orders_words([2, 5, 9]) == "H2, H5 and H9" and S._orders_words([3]) == "H3"


def test_the_stops_thd_is_said_to_count_h2_to_h10_as_it_does():
    """The help and the docstring said the stop's THD counts every harmonic the analyzer can see whatever the band; it
    counts H2 to H10 (to 0.45 of the sample rate). A device whose distortion is all in H12 (30 %, above 2 V peak) under
    a Custom 20 Hz-1.5 kHz band plays to the top: neither THD nor THD+N sees it, as the words now say."""
    import json
    from pathlib import Path
    import numpy as np
    from numpy.polynomial import chebyshev as C

    class H12:
        def apply(self, v, fs, delay, name):
            pk = float(np.max(np.abs(v))) or 1.0
            return v + (0.3 * pk if pk > 2.0 else 0.0) * C.chebval(np.clip(v / pk, -1, 1), [0] * 12 + [1])

    assert S.SWEEP_HARMONICS_COUNTED == 10
    qa, _ = armed(ceiling=6.0, dut_gain_db=20.0, dut_out=H12())
    levels = [-30.0 + 2 * k for k in range(16)]
    res = S.level_sweep(qa, levels, 1000.0, n=16384, lo=20.0, hi=1500.0, stop_thdn_db=-40.0)
    assert res.stop_reason is None and len(res.steps) == len(levels), res.stopped
    assert all(h <= 10 for h, _ in res.steps[-1].readings["L"].harmonics_dbc)
    root = Path(__file__).resolve().parents[1]
    words = " ".join(json.loads((root / "app/ui/help.json").read_text(encoding="utf-8"))["topics"]["st_stop"]["paras"])
    assert "every harmonic the analyzer can see" not in words and "H2 to H10" in words and "H11 up" in words, words
    for text in (S.level_sweep.__doc__, (root / "qa403/sweep.py").read_text(encoding="utf-8")):
        assert "every harmonic to the analyzer's reach" not in text
    assert "H2 to H10" in S.level_sweep.__doc__

def test_the_reach_checks_band_takes_in_every_listed_steps_harmonic():
    """The band named was worked out from the lowest listed step's H2 alone: at 96 kHz the 20-30k band was named for
    steps from 10 to 20 kHz, yet left out the 15.9 and 20 kHz steps' H2 (31.8 and 40 kHz). The band named takes in the
    highest step's; where none does, it says to which step the widest one reaches."""
    from app import engine as E
    st = lambda f: {"f": f, "settled": None, "L": {"thd": -49.0, "thdn": -49.0}}          # noqa: E731
    out = [c["text"] for c in E._sweep_checks([st(f) for f in (12600.0, 15900.0, 20000.0)], "L", 60.0, 30000.0, 43200.0)]
    assert out == ["2 steps from 15.9 kHz up have their second harmonic beyond the band's top, 30 kHz: THD counts it there (to 43.2 kHz), "
                   "THD+N leaves it out. The 20-80k band takes it into THD+N."], out
    out = [c["text"] for c in E._sweep_checks([st(f) for f in (2000.0, 12600.0)], "L", 60.0, 20000.0, 43200.0)]
    assert out[0].endswith("The 20-30k or 20-80k band takes it into THD+N."), out              # 25.2 kHz: either
    # at 192 kHz (THD to 86.4 kHz) a step at 42 kHz has H2 at 84 kHz, past every band's top: the widest is named for the
    # steps it covers
    out = [c["text"] for c in E._sweep_checks([st(f) for f in (12600.0, 20000.0, 30000.0, 42000.0)], "L", 60.0, 20000.0, 86400.0)]
    assert out[0].endswith("The 20-80k band takes it into THD+N for the steps to 30 kHz."), out


def test_the_level_stop_places_its_level_by_the_input_it_came_from():
    """A 20 dB divider before IN L only: the stop said 'about +31.0 dBV on the inputs' of L's level at the device's
    output, when IN L would get about +11 dBV. With unequal gains before the inputs it says which input, and that input's
    level beside it; before the first step (no channel read yet) each input's."""
    qa, _ = armed(dut_gain_db=35.0)
    qa.ext_db = (-20.0, 0.0)
    res = S.level_sweep(qa, [-30.0, -28.0, -26.0, -24.0, -22.0], 1000.0, n=8192, channels="LR", stop_level_dbv=30.0,
                        gain_guess_db=35.0)
    assert res.stop_reason == "level" and "on the inputs" not in res.stopped, res.stopped
    assert "at the device's output on L (" in res.stopped and " dBV on IN L)" in res.stopped, res.stopped
    lvl = float(res.stopped.split("about ")[1].split(" dBV")[0])
    on = float(res.stopped.split("(")[1].split(" dBV")[0])
    assert on == pytest.approx(lvl - 20.0, abs=0.05) and lvl > 30.0, res.stopped
    qa2, _ = armed(dut_gain_db=35.0)
    qa2.ext_db = (-20.0, 0.0)
    res2 = S.level_sweep(qa2, [-30.0, -20.0], 1000.0, n=8192, channels="LR", stop_level_dbv=4.0, gain_guess_db=35.0)
    assert res2.stop_reason == "level" and res2.stopped.startswith(
        "step 1 would put about +5.0 dBV at the device's output (-15.0 dBV on IN L, +5.0 dBV on IN R), above"), res2.stopped


# -- a step past what the analyzer's inputs take ends the sweep, the outputs stopped (safety2-6) ----------------------

WORDS = "IN L read 70.9 V peak, more than the 40 V peak this app lets the analyzer's inputs take: the outputs were silenced."


def _amp34():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=34.0)
    qa = QA403(fake, settle_s=0.0, via6_s=0.0, relock_s=0.0)
    qa.connect()
    qa.arm(0.0)
    return qa, fake


def test_a_step_past_the_inputs_limit_is_kept_as_read_and_the_sweep_goes_no_further():
    qa, fake = _amp34()
    # -20 dBV puts +14 dBV on the inputs, -10 dBV +24 dBV (22 V peak), 0 dBV +34 dBV (70.9 V peak): no stop level given,
    # so only the driver sees it
    res = S.level_sweep(qa, [-20.0, -10.0, 0.0, -5.0], 1000.0, input_range=42)
    assert res.stop_reason == "level" and res.stopped == WORDS
    assert [round(st.level_dbv) for st in res.steps] == [-20, -10, 0] and not qa.armed


def test_a_step_whose_second_try_is_refused_for_the_inputs_limit_ends_the_sweep_keeping_the_steps_before():
    qa, fake = _amp34()
    # settling takes each step twice or more: the first try at 0 dBV reads past the limit, the second is refused
    res = S.level_sweep(qa, [-20.0, -10.0, 0.0, -5.0], 1000.0, input_range=42, settle_db=1e-9, settle_tries=3)
    assert res.stop_reason == "level" and res.stopped == WORDS
    assert [round(st.level_dbv) for st in res.steps] == [-20, -10] and not qa.armed


def test_a_level_stop_names_the_limit_that_set_it():
    """A stop said '+9.0 dBV this sweep may reach there' and never what set it: a load's rating read as the inputs'
    limit. Given stop_level_why, both stop messages end with it; without it, as before."""
    qa, _ = armed(dut_gain_db=20.0)
    why = "the 1 W the 8 Ω load is rated for (2.828 V RMS across it)"
    res = S.frequency_sweep(qa, [1000.0, 2000.0], -6.0, n=8192, stop_level_dbv=9.0, stop_level_why=why)
    # (its block overloaded the +12 dBV range, reading past the stop level already: not played again on the range above)
    assert res.stop_reason == "level" and res.stopped.startswith("step 1 put at least about"), res.stopped
    assert f"above the +9.0 dBV this sweep may reach there, set by {why}: a reading of it overloaded" in res.stopped, res.stopped
    qa2, _ = armed(dut_gain_db=20.0)
    res2 = S.level_sweep(qa2, [-30.0, -20.0, -10.0], 1000.0, n=8192, stop_level_dbv=9.0, gain_guess_db=20.0, stop_level_why=why)
    assert res2.stop_reason == "level" and res2.stopped.startswith("step 3 would put") and res2.stopped.endswith(f", set by {why}"), res2.stopped
    qa3, _ = armed(dut_gain_db=20.0)
    res3 = S.level_sweep(qa3, [-30.0, -20.0, -10.0], 1000.0, n=8192, stop_level_dbv=9.0, gain_guess_db=20.0)
    assert res3.stopped.endswith("this sweep may reach there"), res3.stopped


def _clean_amp():
    """A simulated amplifier with no distortion built in (20 dB of gain, clipping far above the level played): any THD
    figure it gets is noise taken for a harmonic. The simulator's noise is seeded, so the counts are fixed."""
    from app import engine as E
    from app import settings as ST
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=40.0, dut_knee=0.9)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(10.0, output="balanced")
    return E, ST, q


def test_level_and_distortion_on_a_clean_tone_seldom_takes_noise_for_a_harmonic():
    # reports2-26: FFT 8192, one block: 8 runs of 40 printed a THD from a lone H4, H5 or H7 (-136 to -139 dB)
    E, ST, q = _clean_amp()
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -20.0, "fft": 8192, "xtalk": "Off"}})
    shown = 0
    for _ in range(200):
        r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(q, s)), s)
        shown += any(r["channels"][c].get("thd") is not None
                     or any(h.get("dbc") is not None for h in r["channels"][c]["harmonics"]) for c in "LR")
    assert shown <= 1


def test_a_stepped_sweep_of_a_clean_device_gives_no_worst_thd():
    # reports2-26: 21 sweeps of 30 printed a 'Worst THD, normalised' (such as -137.9 dB) from one step's noise
    E, ST, q = _clean_amp()
    s = ST.validate_patch(ST.defaults(), {"tvf": {"pts": "1", "fft": 8192, "level": -20.0}})
    for _ in range(30):
        r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(q, s)), s)
        assert all(r["channels"][c]["worstThdNorm"] is None for c in "LR")
        assert not any("_sure" in st[c] or "_thdNormSure" in st[c] for st in r["steps"] for c in "LR" if st[c])


def test_a_stepped_sweep_names_the_step_gated_alone_that_stands_over_its_worst_normalised_thd():
    # gate-b10-n3: the graph's steps are each gated alone, Worst THD, normalised over the whole sweep: on the 12th sweep of
    # a clean amplifier R's graph showed -135.3 dB at 5.02 kHz while the reading was a dash. Each step now carries the
    # sweep-gated figure (thdNormSweep, the graph's dotted line), whose highest is the reading, and a step gated alone
    # that stands over it is given beside it and named in the readings. Since a single spectrum's harmonic gate takes the
    # median floor's quantile (imd-03-b6-1), noise passes it as seldom as asked: none of 60 sweeps at one point an octave
    # named a step, so the sweep is at three an octave, whose second sweep names one (the simulator's noise is seeded).
    from app.readings import readings_rows
    E, ST, q = _clean_amp()
    s = ST.validate_patch(ST.defaults(), {"tvf": {"pts": "3", "fft": 8192, "level": -20.0}})
    named = 0
    for _ in range(3):
        r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(q, s)), s)
        row = [x for x in readings_rows("tvf", r) if x[0] == "  highest step, gated alone"]
        for i, c in enumerate("LR"):
            ch, sts = r["channels"][c], [st for st in r["steps"] if st[c] and not st.get("overloaded")]
            assert all("thdNormSweep" in st[c] for st in sts)
            sweep = [st[c]["thdNormSweep"] for st in sts if st[c]["thdNormSweep"] is not None]
            assert ch["worstThdNorm"] == (max(sweep) if sweep else None)
            alone = max((st[c]["thdNorm"], st["f"]) for st in sts if st[c]["thdNorm"] is not None) if any(st[c]["thdNorm"] is not None for st in sts) else None
            over = alone is not None and (ch["worstThdNorm"] is None or alone[0] > ch["worstThdNorm"] + 0.05)
            assert (ch["worstThdNormStep"], ch["worstThdNormStepAt"]) == (alone if over else (None, None))
            if over:
                named += 1
                assert row and row[0][1 + i].startswith(f"{alone[0]:.1f} dB at "), row
    assert named >= 1


def test_thd_under_a_bound_is_given_as_the_bound_the_gate_supports_not_the_floors_summed():
    # sweeps2-16: 'THD at the first step: < X' and Level & distortion's '< X' printed the harmonics' floors summed,
    # which a harmonic between its floor and the gate (not counted) stands over. The steps and the readings carry
    # thdBound, the most the harmonics could hold unseen, and the '<' is that.
    from app import readings as RD
    E, ST, q = _clean_amp()
    s = ST.validate_patch(ST.defaults(), {"tvf": {"pts": "1", "fft": 8192, "level": -20.0}})
    r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(q, s)), s)
    under = [st[c] for st in r["steps"] for c in "LR" if st[c] and st[c]["thd"] is None and st[c]["thdFloor"] is not None]
    assert len(under) >= 10 and all(x["thdBound"] is not None and x["thdBound"] > x["thdFloor"] + 5 for x in under)
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -20.0, "fft": 8192, "xtalk": "Off"}})
    res = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(q, s)), s)
    L = res["channels"]["L"]
    assert L["thd"] is None and L["thdBound"] > L["thdFloor"] + 5
    row = next(rw for rw in RD.readings_rows("thd", res) if rw[0] == "THD")
    assert row[1] == "< %.1f dB, no harmonic above the noise" % L["thdBound"]


def test_a_level_sweep_with_harmonics_unread_at_some_steps_says_those_have_none():
    """Two of three level steps whose harmonics couldn't be told from the tone: the check says those two have no THD
    (it said they "have" it)."""
    from app import engine as E
    def st(dbv, unread):
        return {"f": 30.0, "dbv": dbv, "settled": None,
                "L": {"thd": None if unread else -60.0, "thdn": -55.0, "harmonicsUnread": unread, "hAll": None if unread else [-60.0]}}
    steps = [st(-30.0, True), st(-20.0, True), st(-10.0, False)]
    out = [c["text"] for c in E._sweep_checks(steps, "L", 60.0, 20000.0, 21600.0, level_sweep=True) if "too low for this FFT size" in c["text"]]
    assert len(out) == 1 and "2 of the 3 steps have no THD or SNR" in out[0], out


def test_the_rate_named_for_thd_n_is_one_the_band_is_offered_at():
    """The band that takes H2 of a 20 kHz step into THD+N, 20 Hz to 80 kHz, is offered at 192 kHz only (0.45 of the rate
    must reach 80 kHz): 96 kHz is named for THD, 192 kHz for THD+N (it said 96 kHz for both)."""
    from app import engine as E
    steps = [{"f": f, "settled": None, "L": {"thd": -49.0, "thdn": -49.0}} for f in (2000.0, 10020.0, 12600.0, 15900.0, 20000.0)]
    out = [c["text"] for c in E._sweep_checks(steps, "L", 60.0, 20000.0, 21600.0) if "harmonic" in c["text"]]
    assert "96 kHz reaches it for THD; 192 kHz with the 20-80k band, for THD+N too." in out[0], out[0]
