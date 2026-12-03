"""Square and triangle waves: the band-limited stimulus, and the edge and ramp readings against devices whose answers
are known (a first-order high-pass for tilt, an underdamped second-order low-pass for overshoot and ringing)."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app import wave as W
from qa403 import QA403
from qa403 import signals
from qa403.fake import FakeAnalyzer


def period_through(shape, f, fs, n, H):
    """One period of the stimulus through a device with response H(f), as the analysis sees it."""
    k = int(round(f * n / fs))
    A = W._harmonics(W.stimulus_block(shape, k, n, fs, 1.0), k)
    hs = np.arange(1, len(A) + 1) * k * fs / n
    y = W._period(A * H(hs))
    return np.roll(y, W._roll_to_edge(y, shape)), 1 / (k * fs / n)


def test_the_stimulus_is_clean():
    fs, n = 192000, 65536
    k = int(round(1000 * n / fs))
    x = W.stimulus_block("Square", k, n, fs, 1.0)
    assert np.abs(x).max() == pytest.approx(1.0)
    y, T = period_through("Square", 1000, fs, n, lambda f: np.ones_like(f))
    r = W.analyse_square(y, T)
    assert r["overshootPct"] < 0.1 and r["riseUs"] == pytest.approx(0.34 / (W.EDGE_FRACTION * fs) * 1e6, rel=0.05)
    assert abs(r["tiltPct"]) < 0.1 and r["lfCornerHz"] is None


def test_the_stimulus_peak_is_its_peak_between_samples_too():
    # scaled on its samples, a 3 kHz square at 48 kHz ran 0.038 % over its peak between them, so a level at the
    # ceiling was refused
    fs, n = 48000, 16384
    x = W.stimulus_block("Square", int(round(3000 * n / fs)), n, fs, 1.0)
    assert np.abs(signals._oversampled(x, 64)).max() == pytest.approx(1.0, abs=1e-6)



def test_tilt_reads_a_low_frequency_corner():
    fl = 2.0                                              # a 2 Hz high-pass (a coupling capacitor) under a 50 Hz square
    y, T = period_through("Square", 50, 48000, 131072, lambda f: 1j * f / (1j * f + fl))
    r = W.analyse_square(y, T)
    assert r["tiltPct"] == pytest.approx(100 * math.pi * fl / 50, rel=0.1)
    assert r["lfCornerHz"] == pytest.approx(fl, rel=0.1)


def test_overshoot_and_ringing_of_an_underdamped_stage():
    # A resonance well inside the stimulus's band (it rolls off from 28.8 kHz at 192 kHz), lightly damped: the ideal
    # step's overshoot, 37 %, less the little the stimulus's own roll-off takes off at 8 kHz.
    f0, z = 8000.0, 0.3
    H = lambda f: f0 ** 2 / (f0 ** 2 - f ** 2 + 2j * z * f0 * f)          # noqa: E731
    y, T = period_through("Square", 500, 192000, 65536, H)
    r = W.analyse_square(y, T)
    expect = 100 * math.exp(-math.pi * z / math.sqrt(1 - z * z))
    assert expect * 0.9 < r["overshootPct"] < expect * 1.02
    assert r["ringKhz"] == pytest.approx(f0 * math.sqrt(1 - z * z) / 1000, rel=0.08)
    assert r["settleUs"] > 50


def test_a_slew_limited_triangle_and_a_clipped_one():
    y, T = period_through("Triangle", 1000, 48000, 65536, lambda f: np.ones_like(f))
    r = W.analyse_triangle(y, T)
    assert r["linearityPct"] < 0.1 and abs(r["symmetryPct"]) < 0.1
    clipped = np.clip(y, -0.8, 0.8)
    r2 = W.analyse_triangle(clipped, T)
    assert r2["flatPct"] > r["flatPct"] + 10


@pytest.fixture
def amp():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def test_a_square_set_at_the_output_through_a_20_db_amp(amp):
    s = ST.defaults()
    s["wave"].update(shape="Square", freq=1000, drive="Output volts", outVpp=10.0, fft=32768, avg=2)
    r = W.analyse(W.acquire(E.Ctx(amp, s)), s)
    assert r["drive"]["generatorVpp"] == pytest.approx(1.0, rel=0.01)
    for c in "LR":
        assert r["channels"][c]["vpp"] == pytest.approx(10.0, rel=0.01)
        assert r["channels"][c]["gainDb"] == pytest.approx(20.0, abs=0.05)
        assert r["channels"][c]["overshootPct"] < 0.5
    v = E.verdict("wave", r, {"wave": 10.0})
    assert v["pass"] and v["metric"].startswith("Overshoot to a")        # named for the stimulus's edge at this rate


def test_refusals(amp):
    s = ST.defaults()
    s["wave"].update(vpp=2.83)
    assert E.peak_level("wave", s) == pytest.approx(0.0, abs=0.01)
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(s, {"wave": {"vpp": 3.0}})                       # above the ceiling, a peak
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(s, {"wave": {"freq": 5000}})                     # no 9th harmonic at 48 kHz
    s["wave"].update(drive="Output volts", outVpp=40.0, freq=1000, fft=16384, avg=1)
    with pytest.raises(E.MeasureError) as e:
        W.acquire(E.Ctx(amp, s))                                           # 4 Vpp in: above the ceiling
    assert "ceiling" in str(e.value)



def test_slew_rate_up_and_down():
    y, T = period_through("Triangle", 1000, 48000, 65536, lambda f: np.ones_like(f))
    r = W.analyse_triangle(y, T)
    want = 2 * (y.max() - y.min()) / T / 1e6                  # peak to peak in half a period, V/us
    assert r["slewRiseVus"] == pytest.approx(want, rel=0.08) and r["slewFallVus"] == pytest.approx(r["slewRiseVus"], rel=0.01)   # band-limited: a little steeper
    # a stage that slews down at half the rate it slews up: the falling figure halves, the rising one stays
    dt = T / len(y)
    lim, out = 0.5 * want * 1e6 * dt, [y[0]]
    for v in np.concatenate([y, y])[1:]:
        out.append(max(v, out[-1] - lim))
    z = np.array(out[len(y):])
    r2 = W.analyse_triangle(z, T)
    assert r2["slewFallVus"] == pytest.approx(0.5 * want, rel=0.03) and r2["slewRiseVus"] > 0.9 * want
    assert r2["slewVus"] == pytest.approx(max(r2["slewRiseVus"], r2["slewFallVus"]), rel=1e-6)


def test_ringing_is_found_over_the_whole_half_period_and_a_slow_top_is_not_a_corner():
    # a 20 kHz resonance on a 1 kHz square at 192 kHz: its ringing (50 µs a cycle) outlasted the old 0.3 x T/2 window,
    # and read 45 % at 3 kHz and nothing at 9.6 kHz; now the whole half period is searched and the reading holds
    f0, z = 20000.0, 0.1
    H = lambda f: f0 ** 2 / (f0 ** 2 - f ** 2 + 2j * z * f0 * f)          # noqa: E731
    r1 = W.analyse_square(*period_through("Square", 1000, 192000, 65536, H))
    r2 = W.analyse_square(*period_through("Square", 100, 192000, 65536, H))
    assert r1["overshootPct"] == pytest.approx(r2["overshootPct"], rel=0.02) and r1["ringKhz"] == pytest.approx(19.9, rel=0.03)
    assert r1["settled"] and 300 < r1["settleUs"] < 400 and r1["fitFrom"] > W.FIT_FROM        # the line fitted after the ringing
    # a slow first-order low-pass (3 kHz) on a 1 kHz square: its top is still rising at the fit's start; no corner from it
    r3 = W.analyse_square(*period_through("Square", 1000, 48000, 65536, lambda f: 1 / (1 + 1j * f / 3000.0)))
    assert r3["topRises"] and r3["lfCornerHz"] is None
    # a device that never settles within the half period says so
    r4 = W.analyse_square(*period_through("Square", 5000, 192000, 65536, lambda f: 1 / (1 + 1j * f / 1500.0)))
    assert not r4["settled"] and r4["settleUs"] is None and r4["settleBeyondUs"] == pytest.approx(100.0, rel=0.05) and r4["tiltPct"] is None
    assert W.corner_from_tilt(100 * math.pi * 2.0 / 50 / 100, 50.0) == pytest.approx(2.0, rel=0.02)


def test_a_drooping_top_is_an_exponential_so_no_false_overshoot_and_the_corner_is_right():
    """A44: a 5 Hz corner under a 20 Hz square read 4.62 Hz and 5.6 % 'overshoot' from a straight-line tilt."""
    for fl, f in ((5.0, 20.0), (5.0, 50.0), (10.0, 50.0)):
        y, T = period_through("Square", f, 48000, 65536, lambda h, fl=fl: (1j * h / fl) / (1 + 1j * h / fl))
        r = W.analyse_square(y, T)
        assert r["lfCornerHz"] == pytest.approx(fl, rel=0.04), (fl, f, r["lfCornerHz"])
        assert r["overshootPct"] < 0.6 and r["undershootPct"] < 0.6, (fl, f, r["overshootPct"])
    two = lambda h: ((1j * h / 1.0) / (1 + 1j * h / 1.0)) ** 2                  # two 1 Hz poles: about their sum
    r = W.analyse_square(*period_through("Square", 20.0, 48000, 65536, two))
    assert 1.5 < r["lfCornerHz"] < 2.3


def test_the_input_peak_guard_budgets_overshoot_for_both_drives():
    """A45: the guard budgeted the flat top; overshoot is a share of the whole step, and Generator drive had no guard."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=30.0)      # 2.83 Vpp in: 44.7 V peak out
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Hot amp", "load": 8.0},
                                          "wave": {"shape": "Square", "freq": 1000.0, "vpp": 2.8, "drive": "Generator", "fft": 16384}})
    with pytest.raises(E.MeasureError, match="overshoot"):
        W.acquire(E.Ctx(qa, s))
    s = ST.validate_patch(s, {"wave": {"vpp": 1.0}})                           # 15.8 V peak x 1.6 = 25 V: allowed
    r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
    assert r["channels"]["L"]["vpp"] == pytest.approx(31.6, rel=0.05)
    s = ST.validate_patch(s, {"wave": {"drive": "Output volts", "outVpp": 60.0}})  # 30 V peak flat top: x 1.6 = 48 V, refused
    with pytest.raises(E.MeasureError, match="overshoot"):
        W.acquire(E.Ctx(qa, s))


def test_a_square_on_the_mains_multiples_is_warned(amp):
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0},
                                          "wave": {"shape": "Square", "freq": 60.0, "vpp": 1.0, "drive": "Generator", "fft": 65536}})
    r = W.analyse(W.acquire(E.Ctx(amp, s)), s)
    assert any("multiple of the mains" in c["text"] for c in r["checks"])
    s2 = ST.validate_patch(s, {"wave": {"freq": 47.0}})
    r2 = W.analyse(W.acquire(E.Ctx(amp, s2)), s2)
    assert not any("multiple of the mains" in c["text"] for c in r2["checks"])


def raw_through(shape, f, fs, n, H, avg=2, amp=1.0):
    """A recording of the stimulus through a device with response H(f), as acquire hands it to analyse."""
    from qa403 import signals
    f = signals.bin_centred(f, fs, n)
    k = int(round(f * n / fs))
    blk = W.stimulus_block(shape, k, n, fs, amp)
    Hk = H(np.maximum(np.fft.rfftfreq(n, 1 / fs), 1e-9))
    Hk[0] = 0
    arr = np.tile(np.fft.irfft(np.fft.rfft(blk) * Hk, n), (avg, 1)).astype(np.float32)
    return E.Raw("wave", fs, {"L": arr, "R": arr, "stim": blk.astype(np.float32)},
                 {"shape": shape, "f": f, "k": k, "vpp": 2 * amp, "channels": "LR", "drive": None, "input_range": 0,
                  "overloaded": False, "out_wiring": "unbalanced", "in_wiring": "unbalanced", "load_ohms": 0})


def test_the_edge_speed_at_192_khz_is_said_against_this_rate():
    """At 96 kHz the check said '192 kHz gives edges four times faster': it is twice."""
    flat = lambda f: np.ones_like(f, dtype=complex)                                   # noqa: E731
    for fs, said in ((48000, "four times"), (96000, "twice")):
        r = W.analyse(raw_through("Square", 1000, fs, 65536, flat), ST.defaults())
        t = [c["text"] for c in r["checks"] if "stimulus's own edges" in c["text"]][0]
        assert f"192 kHz gives edges {said} as fast ({r['stimulus']['riseUs'] * fs / 192000:.1f} µs)." in t
    r = W.analyse(raw_through("Square", 1000, 192000, 65536, flat), ST.defaults())
    assert "192 kHz gives" not in [c["text"] for c in r["checks"] if "stimulus's own edges" in c["text"]][0]


def test_the_stimulus_edge_sentence_never_contradicts_a_rise_time_read_near_it():
    """A device's rise time can read a little under the stimulus's own (46.17 µs under 47.1 µs at 48 kHz): the sentence
    says a rise time near the stimulus's is the stimulus's, never that the device can't read faster."""
    flat = lambda f: np.ones_like(f, dtype=complex)                                   # noqa: E731
    r = W.analyse(raw_through("Square", 1000, 48000, 65536, flat), ST.defaults())
    t = [c["text"] for c in r["checks"] if "stimulus's own edges" in c["text"]][0]
    assert "a rise time near that is the stimulus's, not the device's" in t and "can't read faster" not in t, t


def test_the_period_view_scales_the_stimulus_by_the_flat_tops_gain():
    """The One period view scaled the dashed stimulus by the output's peak to peak: 1.72 x for a 36 % overshoot, its flat
    top on the overshoot's peak. It is drawn by the flat tops' gain, as the edges are."""
    from app import plots
    f0, z = 8000.0, 0.3
    r = W.analyse(raw_through("Square", 500, 192000, 65536, lambda f: f0 ** 2 / (f0 ** 2 - f ** 2 + 2j * z * f0 * f)), ST.defaults())
    g = r["graph"]
    assert r["channels"]["L"]["overshootPct"] > 30
    assert g["stimScale"] == pytest.approx(r["channels"]["L"]["stepV"] / r["stimulus"]["stepV"], rel=1e-4)
    assert r["channels"]["L"]["vpp"] > 1.3 * r["channels"]["L"]["stepV"]        # the peak to peak takes in the overshoot
    assert g["stimScale"] == pytest.approx(10 ** (r["channels"]["L"]["gainDb"] / 20), rel=1e-3) and g["stimScale"] < 1.01
    # the report's picture draws it so: its dashed line peaks at the flat top, under the output's overshoot
    pytest.importorskip("matplotlib")
    from matplotlib.figure import Figure
    ax = Figure().add_subplot()
    plots.draw(ax, "wave", r, ST.defaults(), view="period")
    dashed = [ln for ln in ax.lines if ln.get_linestyle() == "--"][0]
    top = max(dashed.get_ydata())
    assert top == pytest.approx(g["stimScale"] * max(g["stim"]), rel=1e-3) and top < 0.8 * max(g["L"])


def test_a_drooping_top_is_not_read_as_the_edge():
    """A 10 Hz square through a 2 Hz low corner (57.6 % tilt) read 'rise 6912.1 µs' for a 47 µs edge: the 10 % level was
    taken off the drooping bottom's middle, which the droop crosses far back from the edge. The levels are now the tops'
    where the edge meets them, and the crossings are looked for near the edge."""
    from qa403.dut import HighPass
    s = ST.defaults()
    s["wave"].update(shape="Square", freq=10.0, drive="Generator", vpp=1.0, fft=65536, avg=4)
    read = {}
    for hp in (None, 2.0):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_hp=None if hp is None else HighPass(hp))
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
        read[hp] = r
        edge = r["stimulus"]["riseUs"]
        assert edge == pytest.approx(47.1, rel=0.02)
        for c in "LR":
            ch = r["channels"][c]
            assert ch["riseUs"] == pytest.approx(edge, rel=0.1), (hp, c, ch["riseUs"])
            assert ch["fallUs"] == pytest.approx(edge, rel=0.1), (hp, c, ch["fallUs"])
    for c in "LR":
        assert read[2.0]["channels"][c]["tiltPct"] == pytest.approx(57.6, abs=0.5)
        assert read[2.0]["channels"][c]["lfCornerHz"] == pytest.approx(2.0, rel=0.04)
        assert read[2.0]["channels"][c]["overshootPct"] < 0.5
        assert abs(read[None]["channels"][c]["tiltPct"]) < 0.1


def test_an_edge_slower_than_its_window_reads_a_dash():
    """A crossing looked for only near the edge: where it isn't there, the time is a dash, never a far-off crossing."""
    y, T = period_through("Square", 10, 48000, 65536, lambda f: 1 / (1 + 1j * f / 200.0))   # a 1.75 ms edge
    M = len(y)
    lo, hi = float(y.min()), float(y.max())
    assert W._edge_time(y, lo, hi, M // 8, True, 5) is None
    assert W._edge_time(y, lo, hi, M // 8, True, M // 5) * T / M == pytest.approx(2.2 / (2 * math.pi * 200.0), rel=0.05)


def bass_shelf(fc, gain):
    """A first-order low shelf: gain `gain` below fc, 1 well above it (a bass boost: the flat top rises)."""
    return lambda f: (gain + 1j * f / fc) / (1 + 1j * f / fc)


def shelf_period(f, fs, H):
    """One period through H at the resolution analyse gives a square at f and fs."""
    n = 65536
    k = int(round(f * n / fs))
    A = W._harmonics(W.stimulus_block("Square", k, n, fs, 1.0), k)
    hs = np.arange(1, len(A) + 1) * k * fs / n
    T = 1 / (k * fs / n)
    y = W._period(A * H(hs), W._points(T, fs))
    return np.roll(y, W._roll_to_edge(y, "Square")), T


def test_a_rising_top_reads_its_tilt_and_its_edge():
    """A 10 Hz square through a x2 bass shelf at 3 Hz read 'tilt — %' and was warned unsettled ('a lower square
    frequency gives it room'), and at 5 Hz it read 'rise 2160.5 µs' for a 47 µs edge: the rising top was judged
    against a straight line, which its exponential leaves by more than 1 % before the next edge, and the edge's 90 %
    level was taken off that line, above where the edge meets the top. A rising top is now an exponential too."""
    class Boost:
        def __init__(self, fc, gain):
            from qa403.dut import HighPass
            self.hp, self.g = HighPass(fc), gain

        def apply(self, v, fs, carry=None, key=""):
            return self.g * np.asarray(v, float) - (self.g - 1) * self.hp.apply(v, fs, carry, key)
    s = ST.defaults()
    s["wave"].update(shape="Square", freq=10.0, drive="Generator", vpp=1.0, fft=65536, avg=4)
    for fc, tilt in ((3.0, -70.0), (5.0, -84.2)):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_hp=Boost(fc, 2.0))
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
        edge = r["stimulus"]["riseUs"]
        for c in "LR":
            ch = r["channels"][c]
            assert ch["settled"] and ch["topRises"] is True, (fc, c, ch)
            assert ch["tiltPct"] == pytest.approx(tilt, abs=1.0), (fc, c, ch["tiltPct"])
            assert ch["riseUs"] == pytest.approx(edge, rel=0.05), (fc, c, ch["riseUs"])
            assert ch["fallUs"] == pytest.approx(edge, rel=0.05), (fc, c, ch["fallUs"])
            assert ch["lfCornerHz"] is None
        assert not [x for x in r.get("checks", []) if "still more than 1 %" in x["text"]]
        assert [x for x in r.get("checks", []) if "rises towards the next edge" in x["text"]]
    for f, fs, fc in ((100, 48000, 50.0), (10, 192000, 5.0), (20, 48000, 3.0)):
        flat = W.analyse_square(*shelf_period(f, fs, lambda x: np.ones_like(x, dtype=complex)))
        r = W.analyse_square(*shelf_period(f, fs, bass_shelf(fc, 2.0)))
        assert r["settled"] and r["topRises"] is True and r["tiltPct"] < -10, (f, fs, fc, r)
        assert r["riseUs"] == pytest.approx(flat["riseUs"], rel=0.05), (f, fs, fc, r["riseUs"])


def test_a_top_that_rises_past_the_middle_is_still_placed_by_its_edge():
    """A square whose edge stops short of the wave's middle and whose top rises on through it (a x3 bass shelf at half
    the square's frequency) was placed by where it crosses the middle, well after the edge: the next edge then came
    before the half period was out, and it read unsettled with no tilt and 'rise 550 µs' for a 47 µs edge. The edge is
    now placed at its steepest rise when the middle's crossing isn't on it."""
    for f, fs, fc, gain in ((10, 48000, 5.0, 3.0), (10, 48000, 10.0, 2.5), (100, 48000, 100.0, 3.0), (10, 192000, 5.0, 3.0)):
        flat = W.analyse_square(*shelf_period(f, fs, lambda x: np.ones_like(x, dtype=complex)))
        r = W.analyse_square(*shelf_period(f, fs, bass_shelf(fc, gain)))
        assert r["settled"] and r["topRises"] is True and r["tiltPct"] < -50, (f, fs, fc, gain, r)
        assert r["riseUs"] == pytest.approx(flat["riseUs"], rel=0.06), (f, fs, fc, gain, r["riseUs"])
        assert r["fallUs"] == pytest.approx(flat["riseUs"], rel=0.06), (f, fs, fc, gain, r["fallUs"])
    # a wave whose steepest rise isn't before the middle's crossing (a square through a narrow band: near a sine) stays put
    y, T = shelf_period(10000, 192000, lambda x: (1 / (1 - (x / 20000) ** 2 + 1j * x / 20000 / 2.0)) * (1j * x / 5000 / (1 + 1j * x / 5000)))
    mid = (y.max() + y.min()) / 2
    assert y[len(y) // 8 - 1] < mid <= y[len(y) // 8 + 1]


def low_pass(fc, Q=None):
    """A first-order low-pass at fc, or with Q a second-order one (Q 0.5: critically damped)."""
    if Q is None:
        return lambda f: 1 / (1 + 1j * f / fc)
    return lambda f: 1 / (1 - (f / fc) ** 2 + 1j * f / fc / Q)


def step_rise_us(y, T):
    """10-90 % time of the whole step from where the bottom ends to where the top ends (tops settled by then), in µs."""
    M = len(y)
    e1, half = M // 8, M // 2
    lo, hi = float(y[e1 - M // 64]), float(y[e1 + half - M // 64])
    seg = y[e1 - M // 64:e1 + half - M // 64]
    a = np.flatnonzero(seg >= lo + 0.1 * (hi - lo))[0]
    b = np.flatnonzero(seg >= lo + 0.9 * (hi - lo))[0]
    return (b - a) * T / M * 1e6


def test_a_top_settled_before_the_next_edge_is_read_from_its_settled_level():
    """A top that rises only while it settles (a slow low-pass, a bass shelf well above the square's frequency) was
    fitted with a rising exponential that followed its tail: carried back to the edge it lay far under the real top, so
    a 50 Hz low-pass under a 10 Hz square read a 4.3 ms rise for 7.0 ms (and a 1 kHz square through a bass shelf at
    1-2 kHz read 2.5-4.4 % overshoot on a monotone step and 'unsettled'). The rising fit is used only where the top is
    still rising at the next edge by more than the fit's own miss, and holds to the edge; otherwise the settled level."""
    for f, fs in ((10, 48000), (100, 48000), (20, 48000), (10, 192000)):
        for m in (5, 10):
            r = W.analyse_square(*shelf_period(f, fs, low_pass(m * f)))
            assert r["riseUs"] == pytest.approx(2.197e6 / (2 * math.pi * m * f), rel=0.02), (f, fs, m, r["riseUs"])
        r = W.analyse_square(*shelf_period(f, fs, low_pass(5 * f, 0.5)))
        assert r["riseUs"] == pytest.approx(3.358e6 / (2 * math.pi * 5 * f), rel=0.03), (f, fs, r["riseUs"])
        flat = W.analyse_square(*shelf_period(f, fs, lambda x: np.ones_like(x, dtype=complex)))
        # a x2 bass shelf at 5 f settles well before the next edge: the whole step's rise, monotone, tilt read
        y, T = shelf_period(f, fs, bass_shelf(5 * f, 2.0))
        r = W.analyse_square(y, T)
        assert r["settled"] and r["topRises"] is True and r["tiltPct"] is not None, (f, fs, r)
        assert r["riseUs"] == pytest.approx(step_rise_us(y, T), rel=0.02), (f, fs, r["riseUs"], step_rise_us(y, T))
        assert r["overshootPct"] < flat["overshootPct"] + 0.05, (f, fs, r["overshootPct"])
        # ... and at 1 and 2 f it still rises at the next edge: the edge is the stimulus's own, no overshoot added
        for m in (1, 2):
            r = W.analyse_square(*shelf_period(f, fs, bass_shelf(m * f, 2.0)))
            assert r["settled"] and r["topRises"] is True and r["tiltPct"] < -10, (f, fs, m, r)
            assert r["riseUs"] == pytest.approx(flat["riseUs"], rel=0.06), (f, fs, m, r["riseUs"])
            assert r["overshootPct"] < flat["overshootPct"] + 0.05, (f, fs, m, r["overshootPct"])


def test_a_bass_shelf_near_a_1khz_square_reads_no_overshoot_and_settles():
    """A 1 kHz square through a x2 bass shelf at 2 kHz (or 1 kHz) read 'overshoot 4.4 %' (2.5 %) on a step that is
    monotone, and the warning that it was still more than 1 % from its flat top at the next edge: the rising
    exponential, with a time constant near the edge's own, fell below the wave by the edge."""
    from qa403.dut import HighPass

    class Boost:
        def __init__(self, fc, gain):
            self.hp, self.g = HighPass(fc), gain

        def apply(self, v, fs, carry=None, key=""):
            return self.g * np.asarray(v, float) - (self.g - 1) * self.hp.apply(v, fs, carry, key)
    s = ST.defaults()
    s["wave"].update(shape="Square", freq=1000.0, drive="Generator", vpp=1.0, fft=65536, avg=4)
    for fc in (2000.0, 1000.0, 800.0, 700.0):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_hp=Boost(fc, 2.0))
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
        for c in "LR":
            ch = r["channels"][c]
            assert ch["settled"] and ch["topRises"] is True and ch["tiltPct"] < -10, (fc, c, ch)
            assert ch["riseUs"] is not None and ch["overshootPct"] < 0.2, (fc, c, ch)
            # the edge is the stimulus's own, a little quicker for the shelf's jump: never the top's rise (169 us)
            assert ch["riseUs"] == pytest.approx(r["stimulus"]["riseUs"], rel=0.15), (fc, c, ch["riseUs"])
        assert not [x for x in r.get("checks", []) if "still more than 1 %" in x["text"]], fc


def test_a_rising_top_is_fitted_short_of_the_next_edge():
    """A 1 kHz square on 48 kHz through a x2 bass shelf at 0.5-0.8 of its frequency read 1.0-1.9 % overshoot on a
    monotone step, and at 1-2 times it the top's own rise as the edge (168 us for 45 us): the next edge's run-up reached
    into the rising top's fit and shortened its time constant. Against the exact curve (the shelf's own time constant,
    fitted over the top and carried back) the rise is the edge's and the overshoot the stimulus's."""
    f, fs = 1000, 48000
    flat = W.analyse_square(*shelf_period(f, fs, lambda x: np.ones_like(x, dtype=complex)))
    for rel in (0.5, 0.6, 0.7, 0.8, 1.0, 1.5, 2.0):
        y, T = shelf_period(f, fs, bass_shelf(rel * f, 2.0))
        M = len(y)
        half, e1, e2 = M // 2, M // 8, M // 8 + M // 2
        tau = 1 / (2 * math.pi * rel * f) / (T / M)

        def carried(start, edge):
            """The top after `start` fitted with the shelf's own time constant, carried to `edge`."""
            tt = np.arange(start + int(0.3 * half), start + int(0.7 * half))
            e = np.exp(-(tt - tt[0]) / tau)
            c, *_ = np.linalg.lstsq(np.stack([e, np.ones_like(e)], 1), y[tt % M], rcond=None)
            return c[1] + c[0] * math.exp(-(edge - tt[0]) / tau)
        top, bottom = carried(e1, e1), carried(e2, e1 + M)
        true_rise = W._edge_time(y, bottom, top, e1, True, int(0.4 * half)) * T / M * 1e6
        r = W.analyse_square(y, T)
        assert r["settled"] and r["topRises"] is True, (rel, r)
        assert r["riseUs"] == pytest.approx(true_rise, rel=0.03), (rel, r["riseUs"], true_rise)
        assert r["overshootPct"] < flat["overshootPct"] + 0.15, (rel, r["overshootPct"])


def test_noise_on_a_flat_top_is_not_read_as_a_rise(monkeypatch):
    """A flat device with noise: its tilt may come out a little negative, but no rising exponential is fitted to the
    noise; the readings are the straight line's."""
    rng = np.random.default_rng(7)
    y0, T = shelf_period(100, 48000, lambda x: np.ones_like(x, dtype=complex))
    tried = 0
    for _ in range(12):
        y = y0 + rng.normal(0, 0.02, len(y0))
        r = W.analyse_square(y, T)
        real = W.exp_fit
        calls = []
        monkeypatch.setattr(W, "exp_fit", lambda tt, yy, half, sign=1: calls.append(sign) or real(tt, yy, half, sign))
        W.analyse_square(y, T)
        monkeypatch.setattr(W, "exp_fit", lambda tt, yy, half, sign=1: None if sign < 0 else real(tt, yy, half, sign))
        line = W.analyse_square(y, T)
        monkeypatch.setattr(W, "exp_fit", real)
        tried += -1 in calls
        assert r == line
    assert tried, "no seed tilted the line enough to try a rising fit"


def _through_at_app_resolution(f, fs, n, H):
    """One period of the square through H, at the resolution analyse reads it."""
    k = int(round(f * n / fs))
    T = n / (k * fs)
    A = W._harmonics(W.stimulus_block("Square", k, n, fs, 1.0), k)
    y = W._period(A * H(np.arange(1, len(A) + 1) * k * fs / n), W._points(T, fs))
    return np.roll(y, W._roll_to_edge(y, "Square")), T


def test_a_first_order_high_pass_adds_no_edge_time_no_ringing_and_no_settling():
    """A first-order high-pass under a low square read its sag as the edge (13.8 ms for a 47 us edge), its convex curve
    against a straight line as ringing at the stimulus's band-limit ripple, and settled late against the step at the
    tops' middles. It adds nothing to the edge: every figure is the stimulus's own."""
    fs, n = 48000, 131072
    for f, fl in ((10, 3.0), (40, 8.0), (50, 20.0)):
        y0, T = _through_at_app_resolution(f, fs, n, lambda x: np.ones_like(x, dtype=complex))
        ref = W.analyse_square(y0, T)
        y, T = _through_at_app_resolution(f, fs, n, lambda x: 1j * x / (1j * x + fl))
        r = W.analyse_square(y, T)
        assert r["tiltPct"] > 50, (f, fl)
        assert r["riseUs"] == pytest.approx(ref["riseUs"], rel=0.05), (f, fl)
        assert r["fallUs"] == pytest.approx(ref["riseUs"], rel=0.05), (f, fl)
        assert r["ringKhz"] is None, (f, fl, r["ringKhz"])
        assert r["settleUs"] <= ref["settleUs"] + 10, (f, fl, r["settleUs"], ref["settleUs"])


def test_a_resonance_reads_the_same_under_a_sag():
    """A 15 kHz resonance (Q 2) read 11.3 % overshoot and settled in 153 us under a 20 Hz corner, 9.6 % and 113 us
    without: what follows an edge is a share of that edge's own step, not of the step at the tops' middles."""
    fs, n = 48000, 131072
    lp = lambda x: 1 / (1 - (x / 15000) ** 2 + 1j * x / (15000 * 2.0))                     # noqa: E731
    y, T = _through_at_app_resolution(50, fs, n, lp)
    flat = W.analyse_square(y, T)
    assert flat["ringKhz"] == pytest.approx(15 * math.sqrt(1 - 1 / 16), rel=0.1)
    assert flat["overshootPct"] == pytest.approx(9.6, abs=0.3)
    for fl in (5.0, 20.0):
        y, T = _through_at_app_resolution(50, fs, n, lambda x: lp(x) * 1j * x / (1j * x + fl))
        r = W.analyse_square(y, T)
        assert r["ringKhz"] == pytest.approx(15 * math.sqrt(1 - 1 / 16), rel=0.1), fl
        assert r["overshootPct"] == pytest.approx(flat["overshootPct"], abs=0.2), fl
        assert r["settleUs"] == pytest.approx(flat["settleUs"], abs=10), fl


def test_bumps_all_on_one_side_of_the_top_are_not_ringing():
    """A ring crosses its settled level: two bumps over the floor on the same side of the top (an echo, ripple riding on
    a curve) were counted as ringing."""
    fs, n = 192000, 65536
    y, T = _through_at_app_resolution(500, fs, n, lambda x: np.ones_like(x, dtype=complex))
    M = len(y)
    t = np.arange(M)
    w = M / 400
    for at, sign in ((M // 8, 1), (M // 8 + M // 2, -1)):
        for d in (0.04, 0.08, 0.12):
            y = y + sign * 0.03 * np.exp(-0.5 * ((t - at - d * M) / w) ** 2)
    r = W.analyse_square(y, T)
    assert r["overshootPct"] > 1
    assert r["ringKhz"] is None


@pytest.fixture
def demo_ctl(tmp_path):
    from app.controller import Controller
    from app.store import Store
    made = []

    def make(device):
        c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
        made.append(c)
        c.new_project("Wave")
        c.patch_settings({"analyzer": {"demoDevice": device, "settle": 0.1}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        return c
    yield make
    for c in made:
        c.shutdown()


def _run_wave(c, f):
    c.patch_settings({"wave": {"shape": "Square", "freq": f, "fft": 131072, "avg": 2, "vpp": 0.5}})
    j = c.wait_job(c.run("wave")["id"], 300)
    assert j["state"] == "done", j.get("error")
    return c.results("wave")["results"]


def test_the_level_is_the_period_peak_to_peak_and_the_gain_the_step(demo_ctl):
    """'Level, peak to peak' held the step between the flat tops' middles: 0.451 V for a 10 Hz square whose period, on
    the app's own graph, spans 0.719 V. It is the peak to peak; the gain is still the step's."""
    from app import readings as RD
    r = _run_wave(demo_ctl("Line stage"), 10.0)
    g = r["graph"]
    for c in "LR":
        ch = r["channels"][c]
        assert ch["vpp"] == pytest.approx(max(g[c]) - min(g[c]), rel=0.02)
        assert ch["vpp"] == pytest.approx(0.719, rel=0.02)
        assert ch["stepV"] == pytest.approx(0.451, rel=0.02)
        assert ch["gainDb"] == pytest.approx(20 * math.log10(ch["stepV"] / r["stimulus"]["stepV"]), abs=0.01)
        assert ch["gainDb"] == pytest.approx(-0.89, abs=0.05)
        assert ch["riseUs"] == pytest.approx(r["stimulus"]["riseUs"], rel=0.05) and ch["ringKhz"] is None
    assert g["stimScale"] == pytest.approx(r["channels"]["L"]["stepV"] / r["stimulus"]["stepV"], rel=1e-4)
    row = [x for x in RD.readings_rows("wave", r) if x[0] == "Level, peak to peak"][0]
    assert row[1].startswith("0.719") or row[1].startswith("0.72")


def test_the_push_pull_demo_amp_does_not_ring(demo_ctl):
    """The demo's push-pull amp (first-order corners only) read 'Ringing 23.93 kHz' under a 40 Hz square."""
    r = _run_wave(demo_ctl("Push-pull amp"), 40.0)
    for c in "LR":
        ch = r["channels"][c]
        assert ch["ringKhz"] is None
        assert ch["riseUs"] == pytest.approx(r["stimulus"]["riseUs"], rel=0.05)
        assert ch["settleUs"] <= r["stimulus"]["settleUs"] + 10


def bench(wiring, **kw):
    """A QA403 on a FakeAnalyzer wired as `wiring`, armed at the ceiling for the default settings' path."""
    fake = FakeAnalyzer(wiring=wiring, **kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    w = ST.wiring(ST.defaults()["path"])
    qa.arm(ST.CEILING_DBV, output=w["out"])
    qa.input_wiring = w["in"]
    return fake, qa


@pytest.mark.parametrize("shape", ["Square", "Triangle"])
def test_an_input_nothing_came_back_on_reads_no_figure(shape):
    """Inputs not connected, a 1 kHz square read 'rise 0.4 µs', 'overshoot 2439 %' from the noise and failed the limit;
    a triangle 'linearity error 38 %'. An input the wave didn't come back on reads no figure, a check names it and the
    verdict leaves it out; a connected one beside it reads as before."""
    figures = ("vpp", "gainDb", "riseUs", "overshootPct", "ringKhz", "tiltPct") if shape == "Square" else ("vpp", "gainDb", "linearityPct", "symmetryPct", "flatPct")
    for wiring, gone in (({"IN L": None, "IN R": None}, "LR"), ({"IN L": "OUT L±", "IN R": None}, "R")):
        s = ST.defaults()
        s["wave"].update(shape=shape, freq=1000.0, vpp=1.0, fft=32768, avg=2, range="Auto")
        fake, qa = bench(wiring, seed=3)
        r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
        for c in "LR":
            ch = r["channels"][c]
            if c in gone:
                assert ch["noSignal"] and all(ch[k] is None for k in figures) and ch["polarity"] is None
                assert any(k["level"] == "bad" and k["text"].startswith(f"IN {c} reads no {shape.lower()}") for k in r["checks"])
                assert not any(k["text"].startswith(f"IN {c}: the output was still") for k in r["checks"])
                assert c not in r["graph"]
            else:
                assert not ch.get("noSignal") and ch["vpp"] == pytest.approx(1.0, rel=0.01) and ch["gainDb"] == pytest.approx(0.0, abs=0.05)
                assert ch["polarity"] == "same"
        v = E.verdict("wave", r, {"wave": 10.0})
        if shape == "Triangle" or gone == "LR":
            assert v is None
        else:
            assert v["pass"] and set(v["values"]) == {"L"}
            # R played and read nothing: not graded, with the words, so the pass is L's only, never the run's
            assert set(v["unsure"]) == {"R"} and "not graded" in v["unsure"]["R"] and E.partly_graded(v) == ("L", "R")
        assert "—" in r["summary"]


def test_an_inverting_device_reads_inverted():
    """Through a device of gain -1 the period graph and every reading were a cable's, the stimulus overlaid in phase:
    nothing said the output was upside down. The fundamental's phase against the stimulus says so."""
    from app import readings as RD
    for invert in (False, True):
        s = ST.defaults()
        s["wave"].update(shape="Square", freq=1000.0, vpp=1.0, fft=32768, avg=2, range="Auto")
        fake, qa = bench({"IN L": "OUT L", "IN R": "OUT R"})
        if invert:
            fake.dut_gain = -1.0
        r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
        pol = "inverted" if invert else "same"
        assert all(r["channels"][c]["polarity"] == pol for c in "LR")
        said = [k["text"] for k in r["checks"] if "is inverted" in k["text"]]
        assert len(said) == (2 if invert else 0)
        assert all("doesn't show it" in t for t in said)
        # from the fundamental alone, an inversion and a delay of half a cycle read alike: said so (b18-polarity-rows)
        inv = "Inverted, or delayed by about half a cycle, 500 µs"
        assert (["Polarity", inv, inv] if invert else ["Polarity", "Normal", "Normal"]) in RD.readings_rows("wave", r)


def test_the_mains_advice_is_built_from_the_run():
    """Mains 60 Hz, a 40 Hz square on a 131072 block, and mains 50 Hz, a 50 Hz square, were told 'A 40 or 50 Hz square,
    off the multiples, reads it clean': the very square they were running. The advice names another frequency, one
    whose odd harmonics up to 1 kHz miss every mains multiple by more than a bin at this rate and block."""
    import re
    for mains, f, n in ((60.0, 40.0, 131072), (50.0, 50.0, 65536), (50.0, 50.0, 131072)):
        s = ST.defaults()
        s["wave"].update(shape="Square", freq=f, vpp=0.5, fft=n, avg=1, range="Auto")
        s["noise"]["mains"] = mains
        fake, qa = bench({"IN L": "OUT L", "IN R": "OUT R"})
        r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
        said = [k["text"] for k in r["checks"] if "multiple of the mains" in k["text"]]
        assert said and "40 or 50 Hz" not in said[0]
        m = re.search(r"A (\d+) Hz square misses them at this FFT size\.", said[0])
        assert m, said[0]
        g = signals.bin_centred(float(m.group(1)), qa.sample_rate, n)
        assert abs(g - r["freq"]) > qa.sample_rate / n / 2
        assert not any(E.mains_hit(h * g, mains, qa.sample_rate / n, 60) for h in range(1, int(1000.0 / g) + 1, 2))
    # none to be found: the advice is the block size, not a frequency
    assert W._off_mains_square(60.0, 60.0, 48000, 2048) is None


def test_a_square_with_one_period_per_block_through_a_low_corner_comes_back():
    """A 2.93 Hz square on a 16384 block at 48 kHz (one period) through a high-pass at its frequency read 'nothing came
    back above the noise. Is it connected?' and lost every figure: the noise beside the fundamental was taken from the
    bins above it, six of them the square's own odd harmonics. Those are left out of the noise."""
    from qa403.dut import HighPass
    for hp in (1.0, 2.0):
        s = ST.defaults()
        s["wave"].update(shape="Square", freq=3.0, vpp=1.0, fft=16384, avg=2, range="Auto")
        fake, qa = bench({"IN L": "OUT L", "IN R": "OUT R"}, seed=3, dut_hp=HighPass(hp * 2.9296875))
        raw = W.acquire(E.Ctx(qa, s))
        assert raw.meta["k"] == 1
        r = W.analyse(raw, s)
        for c in "LR":
            ch = r["channels"][c]
            assert not ch.get("noSignal") and ch["vpp"] == pytest.approx(0.95, abs=0.06) and ch["gainDb"] is not None
        assert not any(k["level"] == "bad" for k in r["checks"])


@pytest.mark.parametrize("shape", ["Square", "Triangle"])
def test_an_open_input_beside_a_live_one_reads_no_wave_from_its_crosstalk(shape):
    """An open IN R beside a live IN L picks up its crosstalk, which stands clear of the noise: the triangle read
    'Linearity error 35 %' and 'Gain -109 dB' from it, the square 'Level 0 V', and no check said anything. What reads
    far under the stimulus, or under the other channel, is no wave of the device's own."""
    for xt, words in ((-60.0, "under IN L's"), (-100.0, "under the stimulus"), (-120.0, "under the stimulus")):
        s = ST.defaults()
        s["wave"].update(shape=shape, freq=1000.0, vpp=1.0, fft=32768, avg=2, range="Auto")
        fake, qa = bench({"IN L": "OUT L", "IN R": None}, seed=3, crosstalk_db_1k=xt)
        r = W.analyse(W.acquire(E.Ctx(qa, s)), s)
        R, L = r["channels"]["R"], r["channels"]["L"]
        assert R["noSignal"] and R["vpp"] is None and R["gainDb"] is None and R["polarity"] is None and "R" not in r["graph"]
        assert not L.get("noSignal") and L["gainDb"] == pytest.approx(-6.02, abs=0.05)
        bad = [k["text"] for k in r["checks"] if k["level"] == "bad"]
        assert len(bad) == 1 and bad[0].startswith(f"IN R reads no {shape.lower()} of its own") and words in bad[0]


def test_a_square_run_with_one_input_dead_is_no_pass_of_the_run(tmp_path):
    """Square wave, two channels, IN R dead: the verdict passed on L alone (perChannel {L: true}) beside a 'bad' check
    asking whether IN R is connected. A played channel that reads nothing is not graded, with the words, so the run's
    pass is L's only ('PASS on L', as a channel IMD can't grade is)."""
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±"}))
    try:
        c.new_project("p", {"dut": "device", "device": "A line stage"})
        c.patch_settings({"analyzer": {"settle": 0.1}, "wave": {"fft": 16384, "avg": 2}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        j = c.wait_job(c.run("wave")["id"], 300)
        assert j["state"] == "done", j.get("error")
        r = c.run_record(j["runIds"][-1])["results"]
        assert r["channels"]["R"]["noSignal"]
        v = E.verdict("wave", r, {"wave": 5.0})
        assert v["perChannel"] == {"L": True} and set(v["unsure"]) == {"R"}
        assert E.partly_graded(v) == ("L", "R")
    finally:
        c.shutdown()


def test_a_square_set_by_output_volts_says_the_target_is_its_step(demo_ctl):
    """Demo Line stage, a 10 Hz square set by Output volts at 2 Vpp: the drive said '2 V peak to peak' at the device's
    output while the level row read 2.98 V (the step 1.90 V): the generator is set from a sine probe's gain, so the
    step between the flat tops comes near the target and the sag comes on top. The words say which it is."""
    from app import readings as RD
    c = demo_ctl("Line stage")
    c.patch_settings({"wave": {"shape": "Square", "freq": 10.0, "drive": "Output volts", "outVpp": 2.0, "fft": 32768, "avg": 2}})
    j = c.wait_job(c.run("wave")["id"], 300)
    assert j["state"] == "done", j.get("error")
    r = c.results("wave")["results"]
    text = r["drive"]["text"]
    assert text.startswith("2 V peak to peak at the gain a sine probe reads") and "step between the flat tops comes near it" in text
    for ch in "LR":
        x = r["channels"][ch]
        assert abs(x["stepV"] - 2.0) < abs(x["vpp"] - 2.0)              # the step, not the peak to peak, is near the target
    assert "step between the flat tops" in RD.drive_line(r)
