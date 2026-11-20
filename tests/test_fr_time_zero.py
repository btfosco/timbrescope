"""The log sweep's time views (impulse, step, waterfall, burst decay, the harmonics' windows) and the impulse gate are
counted from where the response arrives, the delay found, not from the analyzer's own delay; with the right input as
the reference, L's time views are of L over R, as its readings are."""
import numpy as np

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


class Filter:
    """A device of known complex response H(f) (None: flat), with an extra delay (s), applied to the whole buffer."""
    def __init__(self, H=None, delay_s=0.0):
        self.H, self.delay_s = H, delay_s

    def apply(self, v, fs, carry=None, key=""):
        v = np.asarray(v, dtype=float)
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        h = np.ones(len(f), dtype=complex) if self.H is None else np.asarray(self.H(f), dtype=complex)
        return np.fft.irfft(np.fft.rfft(v, size) * h * np.exp(-2j * np.pi * f * self.delay_s), size)[:n]


class PerChannel:
    def __init__(self, left, right):
        self.left, self.right = left, right

    def apply(self, v, fs, carry=None, key=""):
        return (self.right if key.endswith("IN R") else self.left).apply(v, fs, carry, key)


def measure(left, right=None, noise=True, fake_kw=None, **fr):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=noise, **(fake_kw or {}))
    fake.dut_out = PerChannel(left, right or left)
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": dict({"level": -10.0, "range": 6}, **fr)})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return qa, E.ANALYSE["fr"](raw, s)


def sim_offset_s(qa, fs):
    """What the simulated analyzer's own latency holds over the analyzer's delay the app takes out (s)."""
    from qa403.sweep import LOOPBACK_DELAY_FRAMES
    fake = qa.transport
    total = fake.latency_frames(fs) if hasattr(fake, "latency_frames") else fake.latency
    return (total - LOOPBACK_DELAY_FRAMES[fs]) / fs


def lowpass(hz):
    return lambda f: 1 / (1 + 1j * np.asarray(f, dtype=float) / hz)


def column(d, hz):
    return int(np.argmin(np.abs(np.asarray(d["f"], dtype=float) - hz)))


def test_a_flat_device_2_ms_late_rises_at_the_views_floor_and_dies_away_at_once():
    """Before, the step was read 1-3 ms after the analyzer's zero, so the tile said 'no settled step', the impulse view
    was empty, the waterfall flat and the burst decay rose instead of falling."""
    _, r = measure(Filter(None, 0.002))
    ch, ir = r["channels"]["L"], r["graph"]["ir"]["L"]
    assert ch["stepRiseUs"] is not None and abs(ch["stepRiseUs"] / r["stepRiseFloorUs"] - 1) < 0.02
    assert ch["stepOvershootPct"] < 0.5
    h = np.asarray(ir["h"], dtype=float)
    t = ir["t0Ms"] + np.arange(len(h)) * ir["dtMs"]
    assert abs(t[int(np.argmax(np.abs(h)))]) <= 0.05
    assert abs(ch["irDeviceMs"] - 2.0) < 0.05 and ch["irZeroMs"] > ch["irDeviceMs"]
    csd, burst = r["graph"]["csd"]["L"], r["graph"]["burst"]["L"]
    assert abs(csd["times"][12] - 1.0) < 1e-6 and csd["db"][12][column(csd, 5000.0)] < -60
    j = burst["periods"].index(10.0)
    assert burst["db"][j][column(burst, 5000.0)] < -60


def test_a_flat_device_1_ms_late_decays_from_the_burst_onward():
    """Before: -154, -93, -42, -11, 0, -11 dB at 0, 2.5, 5, 7.5, 10, 12.5 periods at 9.9 kHz."""
    _, r = measure(Filter(None, 0.001))
    burst = r["graph"]["burst"]["L"]
    col = [row[column(burst, 9900.0)] for row in burst["db"]]
    assert abs(col[0]) < 0.1
    up = [v for v in col if v > -100]                   # down to the noise
    assert len(up) >= 4 and all(b < a for a, b in zip(up, up[1:]))


def test_the_gate_opens_where_the_response_arrives():
    """Gate 5 ms, a flat device 4 ms late: before, only 1 ms of the gate held the response and every point read
    -1 dB while lowHz said 1/gate. The device's own delay stays in the phase."""
    qa, r = measure(Filter(None, 0.004), gate="On", gateMs=5.0)
    p = r["graph"]["L"]
    assert r["gate"]["ms"] == 5.0 and abs(r["gate"]["lowHz"] - 203) < 2
    assert abs(r["channels"]["L"]["gain1k"]) < 0.01 and max(abs(v) for v in p["gain"]) < 0.01
    lag = 0.004 + sim_offset_s(qa, r["fs"])
    want = (-360.0 * 1000.0 * lag + 180.0) % 360.0 - 180.0
    got = float(np.interp(1000.0, p["f"], p["phase"]))
    assert abs((got - want + 180.0) % 360.0 - 180.0) < 0.5
    assert abs(r["channels"]["L"]["extraDelayUs"] - lag * 1e6) < 1.0
    # a second-order high-pass at 300 Hz, 3 ms late (a small loudspeaker a metre away): within 0.1 dB of the truth
    hp = lambda f: (1j * np.asarray(f, float) / 300.0) ** 2 / (1 + 1j * np.asarray(f, float) / 300.0 / 0.707 + (1j * np.asarray(f, float) / 300.0) ** 2)
    _, r2 = measure(Filter(hp, 0.003), gate="On", gateMs=5.0)
    f = np.asarray(r2["graph"]["L"]["f"])
    truth = 20 * np.log10(np.abs(hp(f))) - 20 * np.log10(np.abs(hp(np.array([1000.0]))))[0]     # the graph: against 1 kHz
    assert abs(r2["channels"]["L"]["gain1k"] - 20 * np.log10(np.abs(hp(np.array([1000.0]))))[0]) < 0.1
    band = (f >= 20) & (f <= 20000)
    assert np.max(np.abs(np.asarray(r2["graph"]["L"]["gain"])[band] - truth[band])) < 0.1


def test_with_the_right_input_as_reference_ls_step_is_of_l_over_r():
    """A 5 kHz device behind a source rolled off at 1 kHz: L over R's step rises as the device's own (about 87 us);
    before, the row read 360 us, the whole chain's against the generator."""
    src, dev = lowpass(1000.0), lowpass(5000.0)
    _, straight = measure(Filter(dev), noise=False)
    _, r = measure(Filter(lambda f: src(f) * dev(f)), Filter(src), noise=False, ref="Right input")
    assert r["reference"] == "Right input"
    want = straight["channels"]["L"]["stepRiseUs"]
    assert abs(r["channels"]["L"]["stepRiseUs"] / want - 1) < 0.05
    # the reference's own row is still of itself, against the generator: the 1 kHz source's slow rise
    assert r["channels"]["R"]["stepRiseUs"] > 300


def test_the_harmonics_windows_follow_a_late_device():
    """140 ms late: before, the harmonics' windows sat off by the delay and H3 was read as H2 (THD -74 dB, H3 none)."""
    _, r = measure(Filter(None, 0.140), fake_kw={"distortion": (2e-3, 4e-3)}, len=131072)
    ch = r["channels"]["L"]
    assert ch["sweepThd1k"] is not None and abs(ch["sweepThd1k"] - (-66.2)) < 1.0
    assert ch["sweepH3_1k"] is not None and abs(ch["sweepH3_1k"] - (-74.0)) < 1.0


def time_views_settle(r, c):
    """Channel c's time views read as a flat device's: its rise at the views' floor, its impulse peaking at 0, its
    waterfall and burst decay gone at once."""
    ch, ir = r["channels"][c], r["graph"]["ir"][c]
    assert ch["stepRiseUs"] is not None and abs(ch["stepRiseUs"] / r["stepRiseFloorUs"] - 1) < 0.06, ch["stepRiseUs"]
    h = np.asarray(ir["h"], dtype=float)
    t = ir["t0Ms"] + np.arange(len(h)) * ir["dtMs"]
    assert abs(t[int(np.argmax(np.abs(h)))]) <= 0.05
    csd, burst = r["graph"]["csd"][c], r["graph"]["burst"][c]
    assert csd["db"][12][column(csd, 5000.0)] < -60
    assert burst["db"][burst["periods"].index(10.0)][column(burst, 5000.0)] < -60


def test_a_channel_later_than_the_other_has_its_own_time_zero():
    """Against the generator, L through a flat device 2 ms late and R a straight wire: time 0 was the earlier
    channel's, so L's step read 'no settled step' and its waterfall stood still. Each now counts from its own, and
    their timing against each other is the difference of their zeros."""
    _, r = measure(Filter(None, 0.002), Filter(None), noise=False)
    for c in "LR":
        time_views_settle(r, c)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert abs(L["irDeviceMs"] - 2.0) < 0.05 and abs(R["irDeviceMs"]) < 0.05
    assert abs((L["irZeroMs"] - R["irZeroMs"]) - 2.0) < 0.05
    assert "irZeroMs" not in r and "irDeviceMs" not in r


def test_l_over_r_counts_from_where_the_device_answers():
    """The right input as the reference, L through a flat device 2 ms late, R the source straight: L over R's zero
    cancelled, so its views counted from where the signal reaches IN R and the device's response sat 2 ms in."""
    _, r = measure(Filter(None, 0.002), Filter(None), noise=False, ref="Right input")
    assert r["reference"] == "Right input"
    for c in "LR":
        time_views_settle(r, c)
    L = r["channels"]["L"]
    assert L["irZeroMs"] is None and abs(L["irDeviceMs"] - 2.0) < 0.05
    # and both late by the same: nothing between them
    _, r2 = measure(Filter(None, 0.002), Filter(None, 0.002), noise=False, ref="Right input")
    time_views_settle(r2, "L")
    assert abs(r2["channels"]["L"]["irDeviceMs"]) < 0.05


class Tee:
    """IN L: the device on OUT L; IN R: OUT L straight (the device's input), so only the left output need play."""
    def __init__(self, dev):
        self.dev = dev

    def apply(self, v, fs, carry=None, key=""):
        return self.dev.apply(v, fs, carry, key) if key.endswith("IN L") else v


def test_l_over_r_counts_from_where_the_device_answers_when_only_the_left_output_plays():
    """gate-b10-n2-again: OUT L into a flat device 3 ms late on IN L, and teed straight to IN R, only the left output
    playing: R's arrival was taken only from channels that played, so L over R's zero cancelled again (its impulse
    peaked at 3 ms, its step read none and the window said 'far from flat'). The reference's own views are given too."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT L±"}, noise=False)
    fake.dut_out = Tee(Filter(None, 0.003))
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"level": -10.0, "range": 6, "ref": "Right input"}, "path": {"chan": "Left"}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    assert r["reference"] == "Right input" and r["channelsPlayed"] == "L" and r["channelsRead"] == "LR"
    for c in "LR":
        time_views_settle(r, c)
    assert abs(r["channels"]["L"]["irDeviceMs"] - 3.0) < 0.05


def test_the_harmonics_windows_follow_a_channel_later_than_the_other():
    """L 140 ms late, R a wire (and the same with the right input as the reference): L's windows sat at R's arrival,
    and H3 was read as H2 (THD -74 dB, H3 none)."""
    for kw in ({}, {"ref": "Right input"}):
        _, r = measure(Filter(None, 0.140), Filter(None), fake_kw={"distortion": (2e-3, 4e-3)}, len=131072, **kw)
        ch = r["channels"]["L"]
        assert ch["sweepH2_1k"] is not None and abs(ch["sweepH2_1k"] - (-67.0)) < 1.0, kw
        assert ch["sweepH3_1k"] is not None and abs(ch["sweepH3_1k"] - (-74.0)) < 1.0, kw
