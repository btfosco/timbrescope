"""The frequency response's readings against devices whose response is known exactly: the verdict and the limit curve
with the right input as the reference, the channel match, delays a stepped sweep can't follow, an inverting device's
phase delay, the band's ends, the RIAA target's readings, the corners' passband, and the simulator's own latency."""
import re
import math

import numpy as np
import pytest

from app import engine as E
from app import limits as LM
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer


class Filter:
    """A device of known complex response H(f), with an optional extra delay (s), applied to the whole buffer."""
    def __init__(self, H, delay_s=0.0):
        self.H, self.delay_s = H, delay_s

    def apply(self, v, fs, carry=None, key=""):
        v = np.asarray(v, dtype=float)
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * self.H(f) * np.exp(-2j * np.pi * f * self.delay_s), size)[:n]


class PerChannel:
    def __init__(self, left, right):
        self.left, self.right = left, right

    def apply(self, v, fs, carry=None, key=""):
        return (self.right if key.endswith("IN R") else self.left).apply(v, fs, carry, key)


def analyzer(left=None, right=None, noise=True):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=noise)
    if left is not None:
        fake.dut_out = PerChannel(left, right or left)
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    return qa


def measure(qa, **fr):
    s = ST.validate_patch(ST.defaults(), {"fr": dict({"level": -10.0, "range": "Auto"}, **fr)})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return raw, s, E.ANALYSE["fr"](raw, s)


def sim_offset_us(qa, fs):
    """What the simulated analyzer's own latency adds over the analyzer's, which the app takes out (µs)."""
    from qa403.sweep import LOOPBACK_DELAY_FRAMES
    fake = qa.transport
    total = fake.latency_frames(fs) if hasattr(fake, "latency_frames") else fake.latency
    return (total - LOOPBACK_DELAY_FRAMES[fs]) / fs * 1e6


def lowpass(hz):
    return lambda f: 1 / (1 + 1j * np.asarray(f, dtype=float) / hz)


def test_with_the_right_input_as_reference_the_verdict_and_the_curve_judge_l_over_r_only():
    """A flat 6 dB device fed by a source rolled off at 10 kHz: L over R is flat, so the verdict passes, and the
    'inside the limit' band and the limit curve run to the sweep's ends. Before, R (the reference) failed the verdict
    and the band stopped at 1.8 kHz, where L against the generator left 0.1 dB."""
    lp = lowpass(10000.0)
    qa = analyzer(Filter(lambda f: 2.0 * lp(f)), Filter(lp))
    raw, s, r = measure(qa, ref="Right input")
    # (changed on purpose: the flatness says its two figures, lowest and highest, not a ± figure)
    assert r["reference"] == "Right input" and re.match(r"Flat within [+-]0\.00\d / [+-]0\.00\d dB", r["summary"]), r["summary"]
    v = E.verdict("fr", r, {"fr": 0.1})
    assert v["pass"] and set(v["values"]) == {"L"} and set(v["perChannel"]) == {"L"} and v["values"]["L"] < 0.01
    assert set(v["within"]) == {"L"} and v["within"]["L"]["lo"]["beyond"] and v["within"]["L"]["hi"]["beyond"]
    curve = {"name": "±0.1 dB", "points": [[20.0, -0.1, 0.1], [20000.0, -0.1, 0.1]]}
    g = LM.grade_curve("fr", r, curve)
    assert set(g["channels"]) == {"L"} and g["channels"]["L"]["pass"] and g["pass"]
    # read against the generator, the same run's left channel is the source's roll-off and fails, both channels judged
    s2 = ST.validate_patch(s, {"fr": {"ref": "Generator"}})
    v2 = E.verdict("fr", E.analyse_fr(raw, s2), {"fr": 0.1})
    assert not v2["pass"] and set(v2["values"]) == {"L", "R"}


def test_the_channel_match_names_the_largest_difference_across_the_band():
    """R 0.5 dB below L at every frequency: the largest R-L across the band is -0.5 dB. Before, the row named 'largest
    across 20 Hz - 20 kHz' read 0.000 dB (the difference's change from 1 kHz)."""
    qa = analyzer(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: 10 ** (-0.5 / 20) * np.ones_like(f, dtype=complex)))
    raw, s, r = measure(qa)
    mt = r["match"]
    assert mt["at1kDb"] == pytest.approx(-0.5, abs=0.01) and mt["bandMaxDb"] == pytest.approx(-0.5, abs=0.02) and mt["bandDevDb"] < 0.02
    assert 20 <= mt["bandMaxAt"] <= 20000
    rows = {x[0]: x[1:] for x in readings_rows("fr", r)}
    assert rows["  largest across 20 Hz – 20 kHz"][0].startswith("-0.5") or rows["  largest across 20 Hz – 20 kHz"][0].startswith("−0.5")
    assert rows["  its largest change from 1 kHz"][0].endswith("dB")


def test_an_inverting_device_reads_half_a_cycle_late_whichever_way_a_hair_of_phase_tips_it():
    """At +/-180 degrees the branch was set by round(phase / 360): a slight lag read half a cycle early (-503 us at
    1 kHz), a slight lead half a cycle late, and noise picked either from one run to the next."""
    f = np.geomspace(20, 20000, 300)
    i1k = int(np.argmin(abs(f - 1000)))
    for H in (-1 / (1 + 1j * f / 200000), -(1j * f / (1j * f + 0.5)), -np.ones_like(f, dtype=complex)):
        for wobble in (-0.01, 0.0, 0.01):
            pd = E._phase_delay(f, np.degrees(np.angle(H)) + wobble, 1000.0)
            assert pd[i1k] == pytest.approx(0.5e6 / f[i1k], abs=2.0) and pd[-1] == pytest.approx(25.0, abs=1.0)    # +half a cycle
    # a non-inverting device keeps its own branch: a lag reads late, a lead of under a quarter cycle early
    assert E._phase_delay(f, -np.degrees(np.arctan(f / 2000.0)), 1000.0)[i1k] > 0
    assert E._phase_delay(f, np.degrees(np.arctan(500.0 / f)), 1000.0)[i1k] < 0


def test_a_high_pass_leading_more_than_a_quarter_cycle_at_the_reference_reads_its_lead():
    """A non-inverting 2nd-order high-pass at 2 kHz leads 137 degrees at the 1 kHz reference: a branch fixed at
    -270 to +90 degrees there read it a whole cycle late, +48.9 us at 20 kHz for -1.13 and +620 us at 1 kHz for
    -379. The branch now follows the level's slope (Bode), so the high-pass, its inverted twin and inverting stages
    each read on their own branch."""
    f = np.geomspace(10, 23000, 400)
    i1k = int(np.argmin(abs(f - 1000)))
    s = 1j * f
    hp2 = lambda fc: (s / fc) ** 2 / ((s / fc) ** 2 + math.sqrt(2) * s / fc + 1)
    lp2 = lambda fc: 1 / ((s / fc) ** 2 + math.sqrt(2) * s / fc + 1)
    hp3 = lambda fc: (s / fc) ** 3 / ((s / fc + 1) * ((s / fc) ** 2 + s / fc + 1))
    cases = [hp2(2000.0), hp2(3000.0), hp2(1000.0), hp2(500.0), hp3(2000.0), lp2(500.0), lp2(300.0),
             1 / (1 + s / 200000), (s / (s + 0.5)), np.ones_like(f, dtype=complex)]
    for H in cases:
        cont = np.degrees(np.unwrap(np.angle(H)[::-1]))[::-1]          # continuous, 0 at the top where it passes all
        cont = cont - 360.0 * np.round(cont[-1] / 360.0) if abs(H[-1]) > 0.5 else cont - 360.0 * np.round(cont[0] / 360.0)
        for sign, shift in ((1, 0.0), (-1, -180.0)):                   # as it is, and inverted (half a cycle late)
            for wobble in (-0.01, 0.0, 0.01):
                ph = np.degrees(np.angle(sign * H)) + wobble
                pd = E._phase_delay(f, ph, 1000.0, 20 * np.log10(abs(H)))
                want = -(cont + shift + wobble) / (360.0 * f) * 1e6
                assert pd[i1k] == pytest.approx(want[i1k], abs=0.5) and pd[-1] == pytest.approx(want[-1], abs=0.05), (sign, pd[i1k], want[i1k])
    # through the app, chirp and periodic noise alike
    fc = 2000.0
    qa = analyzer(Filter(lambda x: (lambda q: q * q / (q * q + math.sqrt(2) * q + 1))(1j * np.asarray(x, float) / fc)))
    truth = -(180.0 - math.degrees(math.atan2(math.sqrt(2) * 10.0, 1 - 100.0))) / (360 * 20000.0) * 1e6
    for kw in ({}, {"method": "Noise", "periodic": "Periodic"}):
        raw, st, r = measure(qa, start=10.0, stop=23000.0, **kw)
        g = r["graph"]["L"]
        assert r["channels"]["L"]["pd20kUs"] == pytest.approx(truth, abs=0.1), (kw, r["channels"]["L"]["pd20kUs"], truth)
        assert np.interp(1000.0, g["f"], g["pd"]) == pytest.approx(-379.4, abs=10.0)


def test_a_resonance_just_below_the_reference_keeps_its_phase_delay_on_its_own_branch():
    """The branch was judged from the level's slope at the reference alone. A resonance is far steeper than the phase
    it carries: a +12 dB bell of Q 2 at 700 Hz falls 32 dB a decade at 1 kHz (161 degrees by that rule) but lags 35,
    so its phase delay read a whole cycle late, +50.2 us at 20 kHz for +0.21 and 1.1 ms at 1 kHz for 97 us; a notch
    and a resonant low-pass the same. The branch now comes from Bode's gain-phase integral over the whole sweep."""
    f = np.geomspace(10, 23000, 400)
    i1k = int(np.argmin(abs(f - 1000)))
    s = 1j * f

    def bell(f0, db, q):
        a = 10 ** (db / 40)
        return ((s / f0) ** 2 + (s / f0) * a / q + 1) / ((s / f0) ** 2 + (s / f0) / (a * q) + 1)

    lp2 = lambda fc, q: 1 / ((s / fc) ** 2 + (s / fc) / q + 1)
    cases = [bell(700, 12, 2), bell(800, 9, 3), bell(800, 15, 4), bell(1400, 12, 2), bell(700, -12, 2),
             ((s / 1200) ** 2 + 1) / ((s / 1200) ** 2 + (s / 1200) / 2 + 1), lp2(870, 5), lp2(1150, 5), lp2(900, 1)]
    for H in cases:
        cont = np.degrees(np.unwrap(np.angle(H)))
        cont = cont - 360.0 * np.round(cont[0] / 360.0)                 # 0 at the bottom, where each passes
        k = int(np.argmin(abs(f - 1000)))
        assert E._bode_phase(f, 20 * np.log10(abs(H)), k) == pytest.approx(cont[k], abs=3.0)
        for sign, shift in ((1, 0.0), (-1, -180.0)):                    # as it is, and inverted (half a cycle late)
            pd = E._phase_delay(f, np.degrees(np.angle(sign * H)), 1000.0, 20 * np.log10(abs(H)))
            want = -(cont + shift) / (360.0 * f) * 1e6
            assert pd[i1k] == pytest.approx(want[i1k], abs=0.5) and pd[-1] == pytest.approx(want[-1], abs=0.05), (sign, pd[i1k], want[i1k])
    # through the app: the bell and the notch, chirp and periodic noise alike
    a = 10 ** (12 / 40)
    for f0, kind, truth in ((700.0, "bell", 0.21), (1200.0, "notch", -0.24)):
        if kind == "bell":
            dev = Filter(lambda x, f0=f0: (lambda q: (q * q + q * a / 2 + 1) / (q * q + q / (a * 2) + 1))(1j * np.asarray(x, float) / f0))
        else:
            dev = Filter(lambda x, f0=f0: (lambda q: (q * q + 1) / (q * q + q / 2 + 1))(1j * np.asarray(x, float) / f0))
        qa = analyzer(dev)
        for kw in ({}, {"method": "Noise", "periodic": "Periodic"}):
            raw, st, r = measure(qa, start=10.0, stop=23000.0, **kw)
            assert r["channels"]["L"]["pd20kUs"] == pytest.approx(truth, abs=0.1), (kind, kw, r["channels"]["L"]["pd20kUs"])
            g = r["graph"]["L"]
            assert abs(np.interp(1000.0, g["f"], g["pd"])) < 200.0, (kind, kw)


def test_a_stepped_sweep_follows_a_devices_own_delay_and_leaves_out_what_it_cant_follow():
    """A flat device adding 0.5 ms turns 180 degrees between the 4 and 5 kHz tones of an ISO third series: the plain
    unwrap read 93.7 us of phase delay at 20 kHz and group delays from -173 to +59 us. The delay is now found from the
    tones and the phase followed with it."""
    qa = analyzer(Filter(lambda f: np.ones_like(f, dtype=complex), delay_s=0.5e-3))
    raw, s, r = measure(qa, method="Stepped", ppo="3", marks="10k")
    fs = r["fs"]
    truth = 500.0 + sim_offset_us(qa, fs)
    L = r["channels"]["L"]
    assert L["pd20kUs"] == pytest.approx(truth, abs=1.0) and L["gd20us"] == pytest.approx(truth, abs=1.0)
    gd = [v for v, f in zip(r["graph"]["L"]["gd"], r["graph"]["L"]["f"]) if 100 <= f <= 20000]
    assert all(v is not None and abs(v - truth) < 2.0 for v in gd), gd
    a = L["at"][0]
    want = (-360.0 * 10000.0 * truth * 1e-6 + 180.0) % 360.0 - 180.0
    assert abs((a["phase"] - want + 180.0) % 360.0 - 180.0) < 2.0, (a["phase"], want)
    assert not any("can't be followed" in c["text"] for c in r["checks"])
    # a phase reversal between two tones (as at a notch) can't be followed: dashes and a check, not an aliased figure
    f = 1000.0 * 2 ** (np.arange(-15, 14) / 3.0)
    ph = (-360.0 * f * 0.5e-3 + np.where(f > 9000, 170.0, 0.0) + 180.0) % 360.0 - 180.0
    p = {"f": f.tolist(), "phase": ph.tolist(), "delay": 46.0, "fitted": None, "sparse": True}
    gd, pd = E._delays_of(p, 48000, False, 1000.0)
    i = int(np.flatnonzero(f > 9000)[0])
    assert math.isnan(gd[i]) and math.isnan(pd[-1]) and pd[0] == pytest.approx(500.0, abs=1.0) and gd[3] == pytest.approx(500.0, abs=1.0)
    assert E._phase_at(p, (f[i - 1] + f[i]) / 2) is None and E._phase_at(p, 1000.0) == pytest.approx(ph[15], abs=0.01)


def test_a_stepped_sweep_reads_the_phase_between_channels_with_a_delay_between_them():
    """Stepped at 3 points an octave, L a flat 0.5 ms delay and R inverted with none: the phase between the channels,
    R-L = 180 degrees + 360 f 0.5 ms, is +-180 at 10 and 20 kHz; interpolated with the delay left in it read +67.8 and
    -75.6, the phase turning 380 degrees between the 8.1 and 10.2 kHz tones."""
    qa = analyzer(Filter(lambda f: np.ones_like(f, dtype=complex), delay_s=0.5e-3), Filter(lambda f: -np.ones_like(f, dtype=complex)))
    raw, s, r = measure(qa, method="Stepped", ppo="3", start=10.0, stop=23000.0)
    mt = r["match"]
    for key, hz in (("phase1kDeg", 1000.0), ("phase10kDeg", 10000.0), ("phase20kDeg", 20000.0)):
        want = (180.0 + 360.0 * hz * 0.5e-3 + 180.0) % 360.0 - 180.0
        assert abs((mt[key] - want + 180.0) % 360.0 - 180.0) < 1.0, (key, mt[key], want)


def test_flatness_takes_in_the_bands_ends_and_names_the_span_it_read():
    """First-order corners at 20 Hz and 20 kHz, -3.0 dB at each. Swept 20 Hz - 20 kHz the points run 21.4 Hz - 18.9
    kHz: the summary said 'Flat within ±2.756 dB, 20 Hz – 20 kHz'. Swept 10 Hz - 23 kHz the ends were left out between
    band centres, so the lowest sat above the same table's 'At 20 Hz'."""
    H = lambda f: (1j * np.asarray(f, float) / (1j * np.asarray(f, float) + 20.0)) / (1 + 1j * np.asarray(f, float) / 20000.0)
    qa = analyzer(Filter(H))
    raw, s, r = measure(qa, start=20.0, stop=20000.0)
    L = r["channels"]["L"]
    assert r["flatSpan"][0] > 21 and r["flatSpan"][1] < 19000 and "20 Hz – 20 kHz" not in r["summary"]
    assert r["summary"].endswith("21.4 Hz – 18.9 kHz") and L["flatMin"] > -2.9
    raw, s, r = measure(qa, start=10.0, stop=23000.0, marks="20, 20k")
    L = r["channels"]["L"]
    assert r["flatSpan"] == [20.0, 20000.0] and r["summary"].endswith("20 Hz – 20 kHz")
    assert L["flatMin"] == pytest.approx(-3.0, abs=0.05) and L["flatMin"] <= min(a["gain"] for a in L["at"]) + 1e-3
    # a roll-off on one side is not a ± figure: the summary gives the lowest and the highest
    assert re.match(r"Flat within -[23]\.\d{3} / [+-]0\.0\d\d dB, 20 Hz – 20 kHz$", r["summary"]) and "±" not in r["summary"], r["summary"]


def test_a_stepped_sweeps_band_end_is_not_drawn_from_a_tone_beyond_the_band():
    """Stepped at 3 points an octave, 10 Hz - 23 kHz, its top tones 18.3 and 23 kHz: a device flat to 20.5 kHz and
    6 dB down above read 'Flat within ±2.62 dB, 20 Hz – 20 kHz', the value at 20 kHz a straight line to the 23 kHz tone,
    and failed a 0.1 dB limit. Nothing was measured at 20 kHz: the flatness now stops at the last tone inside."""
    qa = analyzer(Filter(lambda f: np.where(np.asarray(f, float) < 20500.0, 1.0, 0.5).astype(complex)))
    raw, s, r = measure(qa, method="Stepped", ppo="3", start=10.0, stop=23000.0)
    L = r["channels"]["L"]
    assert abs(L["flatMin"]) < 0.02 and abs(L["flatMax"]) < 0.02, (L["flatMin"], L["flatMax"])
    assert 18000 < L["flatSpan"][1] < 18500 and 20.4 < L["flatSpan"][0] < 20.6
    assert r["summary"].endswith("20.5 Hz – 18.3 kHz") and "20 kHz" not in r["summary"]
    # close points still give the band's end itself: the chirp's bands 1/24 octave apart
    f = 1000.0 * 2 ** (np.arange(-240, 110) / 24.0)
    assert E._flat_span(f) == [20.0, 20000.0] and set(E._edge_values(f, np.zeros_like(f))) == {20.0, 20000.0}
    fn = np.array([17.578, 20.508, 1000.0, 19728.5, 20901.9])           # the noise method's FFT bins at the bottom
    assert E._flat_span(fn) == [20.0, 20000.0]
    f3 = np.array([16.1, 20.5, 1000.0, 18316.0, 23000.0])
    assert E._edge_values(f3, np.zeros_like(f3)) == {} and E._flat_span(f3) == [20.5, 18316.0]


def test_read_against_the_riaa_curve_the_gain_columns_stay_the_gain_and_the_iec_variant_is_named():
    """A perfect RIAA stage, 40 dB at 1 kHz: the marks' gain against the generator read 40.007 dB at 20 Hz (the
    deviation) for 59.27, and 'Gain at 100 Hz, the reference' 40.001 for 53.09."""
    stage = Filter(lambda f: 100.0 * M.riaa_complex(np.maximum(f, 1e-3)))
    qa = analyzer(stage)
    raw, s, r = measure(qa, level=-46.0, emph="RIAA inv", target="RIAA", marks="20, 100, 1k, 10k, 20k")
    truth = 40.0 + M.riaa_response([20.0, 100.0, 1000.0, 10000.0, 20000.0])[0]
    L = r["channels"]["L"]
    assert np.allclose([a["abs"] for a in L["at"]], truth, atol=0.05)
    assert all(abs(a["gain"]) < 0.05 for a in L["at"]) and L["gain1k"] == pytest.approx(40.0, abs=0.02)
    r100 = E.analyse_fr(raw, ST.validate_patch(s, {"fr": {"normHz": 100.0}}))
    assert r100["channels"]["L"]["gainRef"] == pytest.approx(truth[1], abs=0.05)
    # the IEC variant: its rows and summary name it, not 'Flatness' and the plain curve
    iec = E.analyse_fr(raw, ST.validate_patch(s, {"fr": {"target": "RIAA + IEC 7950 µs"}}))
    assert "the RIAA + IEC curve" in iec["summary"]
    labels = [x[0] for x in readings_rows("fr", iec)]
    assert "Against the RIAA + IEC curve, lowest" in labels and not any(x.startswith("Flatness") for x in labels)


def test_the_sweeps_harmonics_are_corrected_by_the_capped_curve_that_was_played(monkeypatch):
    """A sweep played with the inverse RIAA curve capped (3.18 us pole) had its harmonics corrected by the uncapped
    curve: up to 0.72 dB off."""
    shapes = []
    real = E.sweep_harmonics

    def spy(*a, **k):
        shapes.append(k.get("shape"))
        return real(*a, **k)
    monkeypatch.setattr(E, "sweep_harmonics", spy)
    qa = analyzer(Filter(lambda f: 100.0 * M.riaa_complex(np.maximum(f, 1e-3))))
    measure(qa, level=-46.0, emph="RIAA inv", emphTop="3.18 µs pole")
    f = np.array([1000.0, 4370.0, 21850.0])
    capped = E.emphasis_db({"emph": "RIAA inv", "emphTop": "3.18 µs pole"}, f)
    assert shapes and shapes[0] is not None and np.allclose(shapes[0](f), capped, atol=1e-9)


def test_readings_named_for_20_hz_say_where_a_stepped_sweep_read_them():
    """The ISO third series' 20 Hz tone plays at 20.5 Hz: its gain and phase were shown under 'At 20 Hz' and 'Phase at
    20 Hz', 0.1 dB and 0.7 degrees from the truth at 20 Hz on a 20 Hz high-pass."""
    H = lambda f: (1j * np.asarray(f, float) / (1j * np.asarray(f, float) + 20.0))
    qa = analyzer(Filter(H))
    raw, s, r = measure(qa, method="Stepped", start=20.0, stop=20000.0, marks="20, 1k")
    L = r["channels"]["L"]
    first = r["graph"]["L"]["f"][0]
    assert 20.2 < first < 21 and L["readAt"] == {"20": pytest.approx(first, abs=0.01)}
    assert L["at"][0]["readHz"] == pytest.approx(first, abs=0.01) and "readHz" not in L["at"][1]
    labels = [x[0] for x in readings_rows("fr", r)]
    assert "Phase at 20.5 Hz" in labels and "Group delay at 20.5 Hz" in labels and "Phase at 20 Hz" not in labels
    assert any(x.startswith("At 20.5 Hz:") for x in labels) and "Phase delay at 20 kHz" in labels


def test_the_simulated_loopback_reads_the_analyzers_own_latency_and_no_phase():
    """The simulator delayed 46 whole frames while the app takes out 46.3036: its loopback read +45.5 degrees at 20 kHz
    and a device delay of -6.3 us."""
    qa = analyzer()
    assert qa.transport.latency_frames(48000) == pytest.approx(46.3036) and qa.transport.latency_frames(96000) == pytest.approx(46.4913)
    raw, s, r = measure(qa)
    for c in "LR":
        ch = r["channels"][c]
        assert abs(ch["phase20k"]) < 0.5 and abs(ch["extraDelayUs"]) < 0.5 and abs(ch["pd20kUs"]) < 0.5, ch
        assert abs(ch["gd20us"]) < 1.0, ch["gd20us"]               # read -9.9 us: the harmonic gate cut the DC notch's offset


def test_a_mark_is_never_drawn_across_a_wide_gap_out_of_the_band():
    """A flat wire stepped at 3 points an octave from 10 Hz to 23 kHz: its top tones are 18.3 and 23 kHz, a third of an
    octave apart, and the 23 kHz one carries the converters' roll-off. The flatness already left 20 kHz out, but the
    'At 20 kHz' mark drew a line between the two and read -0.295 dB (a 60 kHz low-pass -0.761 for -0.456), right under
    'Flatness, high 0.000 dB'. It now reads a dash and says why; at 20 Hz the 20.5 Hz tone, within 5 %, is read and
    named; a chirp of the same wire reads both ends as before."""
    qa = analyzer(Filter(lambda f: np.ones_like(f, dtype=complex)))
    raw, s, r = measure(qa, method="Stepped", ppo="3", start=10.0, stop=23000.0, marks="20, 1k, 20k")
    for c in "LR":
        lo, mid, hi = r["channels"][c]["at"]
        assert hi["gain"] is None and hi["abs"] is None and hi["phase"] is None, hi
        assert hi["between"][0] == pytest.approx(18316, rel=0.01) and hi["between"][1] == pytest.approx(23000, rel=0.01)
        assert lo["gain"] == pytest.approx(0.0, abs=0.01) and 20.0 < lo["readHz"] <= 21.0, lo
        assert mid["gain"] == pytest.approx(0.0, abs=0.01) and "between" not in mid
    rows = [x for x in readings_rows("fr", r)]
    i = next(j for j, x in enumerate(rows) if x[0].startswith("At 20 kHz"))
    assert rows[i][1:] == ["—", "—"], rows[i]
    assert rows[i + 2][0].startswith("  not read: the nearest points, 18.3 kHz and 23 kHz"), rows[i + 2]
    assert any(x[0].startswith("At 20.5 Hz") for x in rows)
    # the same wire by chirp: dense points, read where they are
    raw, s, r = measure(qa, start=10.0, stop=23000.0, marks="20, 20k")
    for a in r["channels"]["L"]["at"]:
        assert a["gain"] == pytest.approx(0.0, abs=0.01) and "between" not in a and "readHz" not in a, a
    # the 60 kHz low-pass at 1 point an octave: no line from 11.4 to 22.8 kHz either
    qa = analyzer(Filter(lowpass(60000.0)))
    raw, s, r = measure(qa, method="Stepped", ppo="1", start=10.0, stop=23000.0, marks="20k")
    assert r["channels"]["L"]["at"][0]["gain"] is None


def test_the_help_names_what_a_2nd_harmonic_does_to_the_group_delay_at_the_bottom():
    """The help said 'A response flat to the bottom reads true throughout.' A wire with 0.22 % 2nd harmonic (y = x +
    0.01 x^2 at -10 dBV: its fundamental flat, no delay) reads -13 us of group delay at 20 Hz on a 128k chirp, a level
    of H2 common in valve stages. The help now says so, with these figures; if the gate is improved, this test and the
    help change together."""
    import json
    from pathlib import Path
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.01, 0.0))
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    raw, s, r = measure(qa, start=10.0, stop=23000.0, len=131072)
    assert r["channels"]["L"]["gd20us"] == pytest.approx(-13.0, abs=2.0), r["channels"]["L"]["gd20us"]
    raw, s, r = measure(qa, start=10.0, stop=23000.0, len=524288)
    assert abs(r["channels"]["L"]["gd20us"]) < 0.5, r["channels"]["L"]["gd20us"]
    help_ = json.loads((Path(E.__file__).parent / "ui" / "help.json").read_text(encoding="utf-8"))
    text = help_["topics"]["fr_view"]["paras"][0]
    assert "A response flat to the bottom reads true throughout." not in text
    assert "2nd harmonic" in text and "−13 µs" in text and "0.22 %" in text


# -- the right input as the reference: read whatever plays, tested for a signal, never dropped without a word ------------
def _wired(left, right, wiring, noise=True, settings=None):
    """A simulated analyzer with its inputs wired as given (an input on None hears nothing) and a device on each input."""
    fake = FakeAnalyzer(wiring=wiring, noise=noise)
    fake.dut_out = PerChannel(left, right)
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), settings)
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return raw, s, E.ANALYSE["fr"](raw, s)


def _loop_run(**fr):
    """The demo's feedback loop by injection, only the left output playing: IN R hears the signal going into the loop,
    IN L what comes back (L over R is -T; truth: 16.4 dB at 1 kHz, phase margin 17 degrees, gain margin 4.8 dB)."""
    from qa403.dut import FeedbackLoop
    qa = QA403(FakeAnalyzer(jig=FeedbackLoop()), relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"mode": "Unbalanced", "chan": "Left"},
                                          "fr": dict({"level": -20.0, "range": 6, "loop": "On", "ref": "Right input"}, **fr)})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return E.ANALYSE["fr"](raw, s)


def test_a_stepped_sweep_with_only_the_left_channel_playing_still_reads_l_over_r():
    """The help's hookup: the left output drives a source (a 1 kHz roll-off) into the device (5 kHz); IN R listens at
    the device's input, IN L at its output. Before, the stepped sweep left IN R unread because its output didn't play,
    dropped the reference without a word and read L against the generator: 1725 Hz for a 5 kHz device."""
    src, dev = lowpass(1000.0), lowpass(5000.0)
    raw, s, r = _wired(Filter(lambda f: src(f) * dev(f)), Filter(src), {"IN L": "OUT L±", "IN R": "OUT L±"},
                       settings={"path": {"chan": "Left"}, "fr": {"method": "Stepped", "ppo": "3", "level": -10.0, "range": 6, "ref": "Right input"}})
    assert r["reference"] == "Right input" and r["referenceMissing"] is None and r["channels"]["L"]["readOf"] == "L over R"
    assert abs(r["channels"]["L"]["corners"]["hi3"]["hz"] / 5000.0 - 1) < 0.05
    assert r["summary"].endswith(", L over R")
    assert not any(c["level"] == "bad" for c in r["checks"])


def test_a_stepped_injection_with_only_the_left_channel_playing_reads_the_loop_not_l_against_the_generator():
    """Before: loop gain -0.65 dB at 1 kHz and a phase margin of 172 degrees, the margins of -T/(1+T)."""
    r = _loop_run(method="Stepped", ppo="12")
    lp = r["loop"]["L"]
    assert lp["label"] == "L over R" and r["reference"] == "Right input"
    assert abs(lp["loop1k"] - 16.4) <= 0.2 and abs(lp["hf"]["pm"] - 17.0) <= 1.0 and abs(lp["hf"]["gm"] - 4.8) <= 0.3
    # the device's gain the check quotes is L over R, as the help says it is
    text = " ".join(c["text"] for c in r["checks"])
    assert "L over R reads +16.4" in text and "-0.65" not in text


def test_a_reference_that_reads_no_signal_is_said_and_never_divided_by():
    """Right input as the reference with nothing on IN R: before, every reading was L over the right input's noise
    ('L over R at 1 kHz' 110 dB, flat within +/-30 dB, L over R) and no check said so."""
    for method in ("Chirp", "Noise", "Stepped"):
        raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                           {"IN L": "OUT L±"}, settings={"fr": {"method": method, "ppo": "3", "level": -10.0, "range": 6, "ref": "Right input"}})
        bad = [c["text"] for c in r["checks"] if c["level"] == "bad"]
        assert bad and "IN R" in bad[0] and "reads no signal" in bad[0], (method, r["checks"])
        assert r["reference"] == "Generator" and r["referenceMissing"] == "IN R reads no signal", method
        assert r["channels"]["L"]["readOf"] == "against the generator" and abs(r["channels"]["L"]["gain1k"]) < 0.01, method
        assert ", L over R" not in r["summary"] and "rel" not in r["graph"], method
        assert sum("IN R reads no signal" in c["text"] for c in r["checks"]) == 1, method          # said once
    # with loop gain on, no margins are worked out on L against the generator (which is -T/(1+T), not the loop)
    raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                       {"IN L": "OUT L±"}, settings={"fr": {"level": -10.0, "range": 6, "ref": "Right input", "loop": "On"}})
    assert not r["loop"] and "loop" not in r["graph"]
    assert any(c["level"] == "bad" and "loop's margins aren't given" in c["text"] for c in r["checks"])


def test_a_reference_60_db_under_the_generator_is_still_heard():
    """The test of the reference passes a quiet one by far, by every method: the reference stays the right input."""
    for method in ("Chirp", "Noise", "Stepped"):
        raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: 1e-3 * np.ones_like(f, dtype=complex)),
                           {"IN L": "OUT L±", "IN R": "OUT R±"}, settings={"fr": {"method": method, "ppo": "3", "level": -10.0, "range": 6, "ref": "Right input"}})
        assert r["reference"] == "Right input" and r["referenceMissing"] is None, (method, r["checks"])
        assert abs(r["channels"]["L"]["gain1k"] - 60.0) < 0.1, method


def test_the_loopback_check_never_quotes_a_mean_no_channel_has():
    """Before: L at +20 dB and R at 0 dB read 'The device's gain at 1 kHz: +10.00 dB'; one input dead read -55.00 dB and
    a delay of 32416.7 frames, half of L's 46 and half of a delay fitted to noise."""
    raw, s, r = _wired(Filter(lambda f: 10 * np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                       {"IN L": "OUT L±", "IN R": "OUT R±"}, settings={"fr": {"level": -20.0, "range": 18}, "session": {"dut": "device"}})
    texts = [c["text"] for c in r["checks"]]
    assert not any("+10.00" in t for t in texts)
    assert any(t.startswith("IN L: ") and "+20.00 dB" in t for t in texts) and any(t.startswith("IN R: ") for t in texts)
    for dut in ("none", "device"):
        raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                           {"IN L": "OUT L±"}, settings={"fr": {"level": -10.0, "range": 6}, "session": {"dut": dut}})
        texts = [c["text"] for c in r["checks"]]
        assert not any("-55.00" in t or "32416" in t for t in texts), texts
        assert any(t.startswith("IN R reads no signal") for t in texts), texts
        if dut == "none":
            assert any(t.startswith("Reads like a straight loopback") for t in texts), texts
    # two channels that agree: one check, as before
    raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                       {"IN L": "OUT L±", "IN R": "OUT R±"}, settings={"fr": {"level": -10.0, "range": 6}})
    assert [c["text"][:30] for c in r["checks"] if "loopback" in c["text"]] == ["Reads like a straight loopback"]


@pytest.mark.parametrize("method", ["Chirp", "Noise", "Stepped"])
def test_the_right_input_as_reference_reads_l_over_r_when_only_the_right_output_plays(method):
    """response-01-b5-1: Right only playing, IN R on the device's input and IN L on its output, both fed from OUT R.
    The stepped run left IN L unread and said 'the two inputs weren't read at the same frequencies ... Is IN R on the
    device's input?'; the log sweep cut R's late top and not L's, with the same words. L over R is the device: 5 kHz."""
    src = lambda f: 1 / (1 + 1j * np.asarray(f, float) / 1000.0)
    dev = lambda f: 1 / (1 + 1j * np.asarray(f, float) / 5000.0)
    raw, s, r = _wired(Filter(lambda f: src(f) * dev(f)), Filter(src), {"IN L": "OUT R±", "IN R": "OUT R±"},
                       settings={"fr": {"method": method, "ppo": "3", "level": -10.0, "range": 6, "ref": "Right input"},
                                 "path": {"chan": "Right"}})
    assert r["reference"] == "Right input" and r["referenceMissing"] is None, (method, r["checks"])
    assert not any("weren't read at the same frequencies" in c["text"] for c in r["checks"]), r["checks"]
    L = r["channels"]["L"]
    assert L["readOf"] == "L over R" and abs(L["corners"]["hi3"]["hz"] - 5000.0) < 300.0, L["corners"]
    assert L["flatMin"] is not None and r["summary"].endswith("L over R"), r["summary"]


def test_a_dead_left_input_against_the_right_reference_quotes_no_l_over_r_gain():
    """response-01-b5-2: IN L on nothing, IN R live, the right input as the reference: a check quoted 'L over R at
    1 kHz: -110.41 dB' (IN L's noise over the reference), and the next said the gain check leaves IN L out."""
    for method in ("Chirp", "Stepped"):
        for dut in ("none", "device"):
            raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                               {"IN L": None, "IN R": "OUT R±"},
                               settings={"fr": {"method": method, "ppo": "3", "level": -10.0, "range": 6, "ref": "Right input"},
                                         "session": {"dut": dut, "device": "x"}})
            texts = [c["text"] for c in r["checks"]]
            assert not any("L over R at 1 kHz" in t or "L over R reads" in t for t in texts), (method, dut, texts)
            assert any(t.startswith("IN L reads no signal") for t in texts), (method, dut, texts)


def test_a_dead_left_input_against_the_right_reference_quotes_no_l_over_r_gain_when_only_the_right_output_plays():
    """response-f02-b12-1: Right only playing, IN L on nothing (its output silent), the right input as the reference:
    the log sweep's time views rebound the inputs read to those that played, so IN L was never found unheard and its
    noise over the reference was quoted, 'L over R at 1 kHz: -110.41 dB'."""
    for method in ("Chirp", "Noise", "Stepped"):
        for dut in ("none", "device"):
            raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                               {"IN L": None, "IN R": "OUT R±"},
                               settings={"fr": {"method": method, "ppo": "3", "level": -10.0, "range": 6, "ref": "Right input"},
                                         "path": {"chan": "Right"}, "session": {"dut": dut, "device": "x"}})
            texts = [c["text"] for c in r["checks"]]
            assert not any("L over R at 1 kHz" in t or "L over R reads" in t for t in texts), (method, dut, texts)
            assert any(t.startswith("IN L reads no signal") for t in texts), (method, dut, texts)
            assert "L" not in r["channelsRead"], (method, r["channelsRead"])


def test_l_over_r_is_shown_where_it_is_read_whichever_output_fed_the_device():
    """response-f02-b12-3: Right only playing, IN R on the device's input and IN L on its output: the headline and the
    verdict quoted L over R, but the readings rows gave a dash under L and the time views had no L (the window's tiles
    said 'L — not playing'). The channels read, channelsRead, carry L; the rows and the step read L over R: 5 kHz."""
    src = lambda f: 1 / (1 + 1j * np.asarray(f, float) / 1000.0)
    dev = lambda f: 1 / (1 + 1j * np.asarray(f, float) / 5000.0)
    for method in ("Chirp", "Stepped"):
        raw, s, r = _wired(Filter(lambda f: src(f) * dev(f)), Filter(src), {"IN L": "OUT R±", "IN R": "OUT R±"},
                           settings={"fr": {"method": method, "ppo": "3", "level": -10.0, "range": 6, "ref": "Right input"},
                                     "path": {"chan": "Right"}})
        assert r["channelsPlayed"] == "R" and r["channelsRead"] == "LR", method
        rows = {row[0]: row for row in readings_rows("fr", r)}
        assert rows["Flatness against 1 kHz, low"][1] != "—" and rows["Readings are of"][1] == "L over R", (method, rows)
        if method == "Chirp":                         # L over R's step: a 5 kHz pole through the views' roll-off
            assert r["graph"]["ir"].get("L") and r["channels"]["L"]["stepRiseUs"] is not None
            assert 60.0 < r["channels"]["L"]["stepRiseUs"] < 110.0, r["channels"]["L"]["stepRiseUs"]
    # against the generator, a channel that didn't play is still not read
    raw, s, r = _wired(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)),
                       {"IN L": "OUT L±", "IN R": "OUT R±"}, settings={"fr": {"level": -10.0, "range": 6}, "path": {"chan": "Right"}})
    assert r["channelsRead"] == "R" and r["channels"]["L"]["flatMin"] is None


def test_level_and_distortion_says_a_dead_input_reads_no_signal_not_the_devices_gain():
    """response-f02-b12-2: both outputs playing, IN R on nothing: 'IN R: the device's gain at 1 kHz: -131.12 dB', its
    own noise against the generator quoted as a gain."""
    for dut in ("none", "device"):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": None}, noise=True)
        qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
        qa.connect()
        qa.arm(0.0, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"thd": {"level": -20.0, "range": 6}, "session": {"dut": dut, "device": "x"}})
        r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(qa, s)), s)
        texts = [c["text"] for c in r["checks"]]
        assert not any(t.startswith("IN R: ") or "-131" in t.split("(")[0] for t in texts), (dut, texts)
        assert any(t.startswith("IN R reads no signal") and "gain check leaves it out" in t for t in texts), (dut, texts)
        assert not any("delay" in t for t in texts if t.startswith("IN R reads no signal")), texts


def test_level_and_distortion_s_loopback_check_never_quotes_a_mean_no_channel_has():
    """integ-b5-1 / response2-20: L at +20 dB and R at 0 dB read 'The device's gain at 1 kHz: +10.00 dB'."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=True)
    fake.dut_out = PerChannel(Filter(lambda f: 10 * np.ones_like(f, dtype=complex)), Filter(lambda f: np.ones_like(f, dtype=complex)))
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -20.0, "range": 6}, "session": {"dut": "device", "device": "x"}})
    r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(qa, s)), s)
    texts = [c["text"] for c in r["checks"]]
    assert not any("+10.00" in t for t in texts), texts
    assert any(t.startswith("IN L: ") and "+20.00 dB" in t for t in texts) and any(t.startswith("IN R: ") for t in texts), texts


def test_a_run_with_one_channel_played_prints_no_match_between_the_channels_even_if_stored():
    # an fr run saved before the engine stopped storing it still holds a match made against the silent input; the
    # window hides it, and so do the report, CSV, compare and limits (and a thd run's match likewise)
    mt = {"at1kDb": -116.911, "bandDevDb": 29.878, "bandMaxDb": 29.878, "bandMaxAt": 20.0, "phase1kDeg": -116.4,
          "phase10kDeg": -84.7, "phase20kDeg": -53.0, "phaseDevDeg": -179.4, "phaseDevAt": 30.8}
    fr = {"meas": "fr", "channelsPlayed": "L", "refHz": 1000.0, "flatSpan": [20.0, 20000.0],
          "channels": {"L": {"gain1k": 0.0}, "R": {"gain1k": -116.911}}, "match": mt}
    labels = [row[0] for row in readings_rows("fr", fr)]
    assert not any("R−L" in x for x in labels), labels
    both = dict(fr, channelsPlayed="LR")
    assert any(x.startswith("Channel match, R−L") for x in (row[0] for row in readings_rows("fr", both)))
    thd = {"meas": "thd", "channelsPlayed": "R", "channels": {"L": {}, "R": {}}, "match": {"db": -0.2, "deg": 1.0}}
    assert not any("R−L" in row[0] for row in readings_rows("thd", thd))


def _one_channel(chan, **fr):
    s = ST.validate_patch(ST.defaults(), {"fr": dict({"level": -10.0, "range": 6}, **fr), "path": {"chan": chan}})
    raw = E.ACQUIRE["fr"](E.Ctx(analyzer(), s))
    return s, E.ANALYSE["fr"](raw, s)


@pytest.mark.parametrize("method", ["Chirp", "Noise"])
def test_an_input_whose_channel_did_not_play_has_no_readings_and_no_match(method):
    """response2-9: 'Generator channels: Left' on a loopback. The right input holds only noise: no gain, flatness or
    coherence of it, no graph, and no channel match or phase between the channels made against it."""
    s, r = _one_channel("Left", method=method)
    assert r["channelsPlayed"] == "L" and r["match"] is None and "rel" not in r["graph"]
    R = r["channels"]["R"]
    assert R["gain1k"] is None and R["flatMin"] is None and R["flatMax"] is None and R.get("cohMean") is None, R
    assert r["graph"]["R"]["f"] == [] and "coh" not in r["graph"]["R"]
    assert r["channels"]["L"]["gain1k"] == pytest.approx(0.0, abs=0.05)
    rows = {row[0]: row[1:] for row in readings_rows("fr", r)}
    assert not any(k.startswith(("Channel match", "Phase between the channels")) for k in rows), list(rows)
    assert rows["Gain at 1 kHz"][1] == "—" and rows["Flatness against 1 kHz, low"][1] == "—"


def test_a_stepped_run_on_the_right_channel_alone_exports_its_tones(tmp_path):
    """response2-10: stepped, one tone an octave, the right channel alone: the CSV wrote its header and no rows, as it
    walked the left channel's points. Each tone is a row, R's cells filled and L's blank."""
    import csv
    from app.readings import write_csv
    s, r = _one_channel("Right", method="Stepped", ppo="1")
    p = tmp_path / "fr.csv"
    write_csv(p, "fr", {"id": "r0001", "created": "2026-11-18T10:00:00", "results": r, "settings": s})
    rows = list(csv.reader(p.open()))
    i = next(k for k, row in enumerate(rows) if row and row[0] == "frequency Hz")
    data = [row for row in rows[i + 1:] if row and row[0]]
    assert len(data) == 12 == len(r["graph"]["R"]["f"]), data
    assert all(row[1:4] == ["", "", ""] and row[4] != "" for row in data), data


def _mic(f):
    """A measurement microphone's own response: +3 dB below 1 kHz rising to +9 dB at 20 kHz."""
    f = np.maximum(np.asarray(f, dtype=float), 1.0)
    return 10 ** ((3.0 + 6.0 * np.clip(np.log10(f / 1000.0) / np.log10(20.0), 0, 1)) / 20) + 0j


def _curve_run(on):
    qa = analyzer(Filter(_mic), Filter(lambda f: np.ones_like(f, dtype=complex)), noise=False)
    s = ST.validate_patch(ST.defaults(), {"fr": {"level": -10.0, "range": 6, "ref": "Right input", "corr": "On", "corrOn": on, "norm": "Absolute"}})
    s["frCorrection"] = {"curve": {"name": "the microphone", "points": [[float(x), float(20 * np.log10(abs(_mic([x])[0])))] for x in np.geomspace(10, 24000, 40)]}}
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return E.ANALYSE["fr"](raw, s)


def test_a_correction_curve_on_one_input_corrects_l_over_r_and_on_both_says_it_cancels():
    """A flat device heard on IN L through a microphone, its file the correction curve, the right input as the
    reference. Before, the curve came out of both inputs and cancelled in L over R: +3.012 dB at 1 kHz, flat to +5.98,
    under 'less the curve the microphone'."""
    r = _curve_run("IN L")
    ch = r["channels"]["L"]
    assert ch["readOf"] == "L over R" and r["corrected"]["curve"] == "the microphone" and r["corrected"]["curveOn"] == "IN L"
    assert abs(ch["gain1k"]) < 0.05 and abs(ch["flatMin"]) < 0.05 and abs(ch["flatMax"]) < 0.05
    rel = r["graph"]["rel"]
    assert max(abs(v) for f, v in zip(rel["f"], rel["gain"]) if 20 <= f <= 20000) < 0.05
    both = _curve_run("Both inputs")
    assert both["corrected"]["curve"] is None and both["corrected"]["curveCancelled"] == "the microphone"
    assert any("cancels in L over R" in c["text"] for c in both["checks"])
    assert not any("cancels" in c["text"] for c in r["checks"])
    assert "corrOn" in ST.defaults()["fr"] and ST.defaults()["fr"]["corrOn"] == "Both inputs"


def test_the_l_over_r_phase_is_wrapped_to_half_a_cycle():
    """IN R after an inverting first stage, IN L after a second that lags a little: L over R runs from +10.7 to -20
    degrees. Before, the graph's series was the raw difference of two wrapped phases and read +359.75 for -0.25."""
    st1 = lambda f: -(1j * np.asarray(f, float) / 5.0) / (1 + 1j * np.asarray(f, float) / 5.0) / (1 + 1j * np.asarray(f, float) / 80000.0)
    st2 = lambda f: st1(f) / (1 + 1j * np.asarray(f, float) / 60000.0) * (1j * np.asarray(f, float) / 2.0) / (1 + 1j * np.asarray(f, float) / 2.0)
    qa = analyzer(Filter(st2), Filter(st1))
    raw, s, r = measure(qa, ref="Right input", range=6)
    rel = r["graph"]["rel"]
    f, ph = np.array(rel["f"]), np.array(rel["phase"])
    truth = np.degrees(np.angle(st2(f) / st1(f)))
    assert np.all(np.abs(ph) <= 180.0)
    inb = (f >= 20) & (f <= 20000)
    assert np.max(np.abs((ph - truth + 180) % 360 - 180)[inb]) < 1.0 and np.max(np.abs(ph - truth)[inb]) < 1.0
    assert abs(r["match"]["phaseDevDeg"]) >= abs(r["match"]["phase20kDeg"]) - 1e-9


@pytest.mark.parametrize("method", ["Chirp", "Noise"])
def test_the_largest_phase_between_the_channels_reaches_the_bands_end(method):
    """R 20 us later than L: the phase between them, R-L, is -144 degrees at 20 kHz, the largest across the band.
    Before, the search took band centres alone and read -140 at 19.4 kHz under a 20 kHz figure of -144."""
    one = lambda f: np.ones_like(f, dtype=complex)
    qa = analyzer(Filter(one), Filter(one, delay_s=20e-6))
    raw, s, r = measure(qa, method=method, range=6)
    mt = r["match"]
    assert mt["phaseDevAt"] == pytest.approx(20000.0) and mt["phaseDevDeg"] == pytest.approx(-144.0, abs=1.5)
    assert abs(mt["phaseDevDeg"]) >= abs(mt["phase20kDeg"]) - 1e-9
    assert mt["bandMaxAt"] in (20.0, 20000.0) or 20 <= mt["bandMaxAt"] <= 20000


def test_the_lowest_coherence_is_searched_to_the_bands_end():
    """The noise method's lowest coherence takes in 20 kHz itself where it is read between two near bands, as flatness
    does: a notch just above the band, at 20.05 kHz, is least coherent at the band's end (about 0.956), where the last
    centre inside, 19.4 kHz, reads 1.000. Before, the search took the centres inside alone."""
    def notch(f):
        x = 1j * np.asarray(f, float) / 20050.0
        return (1 + x * x) / (1 + x / 5.0 + x * x)
    raw, s, r = measure(analyzer(Filter(notch)), method="Noise", range=6)
    ch = r["channels"]["L"]
    cf, coh = r["graph"]["L"]["f"], r["graph"]["L"]["coh"]
    inside = min(v for f, v in zip(cf, coh) if 20 <= f <= 20000)
    edge = E._edge_values(cf, coh)[20000.0]
    assert edge < inside - 0.01
    assert ch["cohMinAt"] == pytest.approx(20000.0) and ch["cohMin"] == pytest.approx(edge, abs=1e-4)
    assert ch["cohMean"] == pytest.approx(float(np.mean([v for f, v in zip(cf, coh) if 20 <= f <= 20000])), abs=1e-4)


def test_the_csv_with_the_right_input_as_reference_holds_l_over_r(tmp_path):
    """A 5 kHz device behind a 2 kHz source, the right input as the reference: the file's first columns are L over R
    (-2.84 dB at 5 kHz), each input's own headed as against the generator, and a details row names the reference.
    Before, the file held L and R against the generator alone (-10.48 dB) under readings of L over R."""
    import csv as _csv
    from app.readings import write_csv
    src = lambda f: 1 / (1 + 1j * np.asarray(f, float) / 2000.0)
    dev = lambda f: 1 / (1 + 1j * np.asarray(f, float) / 5000.0)
    qa = analyzer(Filter(lambda f: src(f) * dev(f)), Filter(src), noise=False)
    raw, s, r = measure(qa, ref="Right input", range=6)
    p = tmp_path / "fr.csv"
    write_csv(p, "fr", {"id": "r0001", "created": "2026-11-18T10:00:00", "results": r, "settings": s})
    rows = list(_csv.reader(p.open(encoding="utf-8")))
    assert ["reference", "the right input: L over R"] in rows
    i = next(k for k, row in enumerate(rows) if row and row[0] == "frequency Hz")
    head = rows[i]
    assert head[1].startswith("L over R gain dB") and head[2] == "L over R phase deg" and head[3] == "L over R group delay us"
    assert head[4].startswith("L gain dB") and head[4].endswith("(against the generator)")
    body = [row for row in rows[i + 1:] if row and row[0]]
    f = np.array([float(row[0]) for row in body])
    k = int(np.argmin(abs(f - 5000.0)))
    truth = 20 * np.log10(abs(dev(np.array([f[k]]))[0])) - 20 * np.log10(abs(dev(np.array([1000.0]))[0]))
    assert float(body[k][1]) == pytest.approx(truth, abs=0.02) and float(body[k][1]) == pytest.approx(-2.84, abs=0.05)


def _stepped(H, after=None, **fr):
    """A stepped response of device H on the pinned +6 dBV range at 0 dBV (the page's defaults), stopped by Stop
    after about `after` tones when given."""
    qa = analyzer(Filter(H))
    s = ST.validate_patch(ST.defaults(), {"fr": dict({"method": "Stepped", "level": 0.0, "range": 6}, **fr)})
    seen = {"n": 0}

    def prog(k, n, msg):
        seen["n"] = k
    ctx = E.Ctx(qa, s, should_stop=(lambda: seen["n"] >= after) if after else (lambda: False), progress=prog)
    raw = E.ACQUIRE["fr"](ctx)
    return raw, E.ANALYSE["fr"](raw, s)


def test_a_stepped_response_whose_first_tone_clips_says_it_stopped_and_keeps_no_clipped_point():
    """12 dB of gain at 0 dBV on the +6 dBV range: the first tone overloads and the sweep stops there. Before, the run
    read as finished, its one point the clipped tone (8.24 dB for 12.04), overloaded false, and the only check blamed
    the 1 kHz reference for lying 'outside the sweep'."""
    raw, r = _stepped(lambda f: 4.0 * np.ones(len(np.asarray(f)), dtype=complex))
    assert raw.meta["steps"][0]["overloaded"]
    assert r["stopped"] and "overload" in r["stopped"]
    assert r["overloaded"] is True
    assert r["graph"]["L"]["f"] == [] and r["graph"]["R"]["f"] == []      # the clipped tone isn't a point of the curve
    texts = [c["text"] for c in r["checks"]]
    assert not any("outside the sweep" in t for t in texts)
    assert any(t.startswith("The sweep stopped before the reference frequency, 1000 Hz") for t in texts)
    assert any(c["level"] == "bad" and "clipped" in c["text"] for c in r["checks"])
    codes = {f["code"] for f in E.run_flags("fr", r)}
    assert {"stopped", "clipped"} <= codes
    assert r["summary"] == "Stopped after 0 points: no flatness"          # nothing read, so no flatness


def test_a_stepped_response_clipping_part_way_leaves_the_clipped_tone_out_and_names_it():
    """A device rising 10 dB above 1.5 kHz: the tones climb into the +6 dBV range's clipping and the sweep stops before
    1 kHz. The clipped tone is left out of the curve and a check names it; the reference was inside the sweep asked for."""
    raw, r = _stepped(lambda f: (1 + 1j * np.asarray(f, float) / 1500.0) / (1 + 1j * np.asarray(f, float) / 4743.0) * 2.0)
    clipped = [st["f"] for st in raw.meta["steps"] if st["overloaded"]]
    assert clipped and r["stopped"] and r["overloaded"] is True
    assert all(f not in r["graph"]["L"]["f"] for f in clipped) and r["graph"]["L"]["f"]
    texts = [c["text"] for c in r["checks"]]
    assert any("clipped the input and is left out of the flatness, the verdict and the curve" in t for t in texts)
    assert any(t.startswith("The sweep stopped before the reference frequency") for t in texts)
    assert not any("outside the sweep" in t for t in texts)
    assert {"stopped", "clipped"} <= {f["code"] for f in E.run_flags("fr", r)}


def test_a_stepped_response_cancelled_part_way_says_so_in_its_summary():
    """Stop pressed after about 22 tones of 31: kept as a run, it says it stopped, in its results, flags and summary.
    Before, its summary read 'Flat within ±0.000 dB, 20.5 Hz – 3.15 kHz' as a finished run's."""
    raw, r = _stepped(lambda f: np.ones(len(np.asarray(f)), dtype=complex), after=22, level=-10.0)
    assert r["stopped"].startswith("cancelled before step") and not r["overloaded"]
    assert "stopped" in {f["code"] for f in E.run_flags("fr", r)}
    assert r["summary"].startswith("Stopped after") and r["summary"].endswith("points: no flatness")   # short of the top asked for
    assert not any("outside the sweep" in c["text"] for c in r["checks"])


def _stepped_ctl(tmp_path, fake, **session):
    """A demo controller on the given simulated analyzer, its hookup confirmed, a stepped response asked for (points ISO)."""
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(str(tmp_path / "p"), config_dir=str(tmp_path / "cfg")), demo=True, fake_realtime=False, fake_factory=lambda: fake)
    c.new_project("P")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": session, "fr": {"level": -6.0, "method": "Stepped", "ppo": "ISO", "range": "Auto"}})
    c.connect()
    info = c.hookup_info()
    if not info["confirmed"]:
        c.confirm_hookup([True] * len(info["checks"]), by="test")
    return c


def test_a_stepped_sweep_its_level_stop_ended_says_so_and_gives_no_flatness(tmp_path):
    """safety2-13: a 20 dB amplifier into 8 ohm rated 1 W at -6 dBV: the level stop ends the sweep at its first tone (whose block clipped the +12 dBV range reading past the limit already, so it is not played again on a higher one and no point is kept).
    It said 'Flat within ±— dB' over the band with no word of the stop, and blamed the reference being outside the sweep."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, realtime=False)
    c = _stepped_ctl(tmp_path, fake, dut="device", device="Amp", load=8.0, loadWatts=1.0)
    try:
        assert c.wait_job(c.run("fr")["id"], 180)["state"] == "done"
        out = c.results("fr")
        res = out["results"]
        assert isinstance(res["stopped"], str) and res["stopReason"] == "level"
        texts = [k["text"] for k in res["checks"]]
        assert any(k["level"] == "warn" and k["text"].startswith("The sweep stopped early") and "no flatness is given" in k["text"] for k in res["checks"])
        assert not any("outside the sweep" in t for t in texts)
        assert res["summary"].startswith("Stopped after 0 points: no flatness") and "Flat within" not in out["headline"]["text"]
        assert all(res["channels"][ch]["flatMin"] is None and res["channels"][ch]["flatMax"] is None for ch in "LR")
        c.patch_settings({"limits": {"on": True, "fr": 0.1}})
        assert c.results("fr")["verdict"] is None
    finally:
        c.shutdown()


def test_a_stepped_sweep_that_clips_leaves_the_clipped_tone_out_and_says_so():
    """response2-2: a device flat at low frequencies whose gain rises to 12 dB above a few hundred Hz, 0 dBV on the
    +6 dBV range: the input clips once the gain has risen and the sweep stops there. The clipped step stays out of the
    curve, the results say the input overloaded, and no flatness is given for a band it never reached."""
    shelf = lambda f: 1 + 3 * (1j * f / (1j * f + 500.0))
    qa = analyzer(Filter(shelf), noise=False)
    raw, s, r = measure(qa, method="Stepped", ppo="ISO", level=0.0, range=6)
    clipped = [st["f"] for st in raw.meta["steps"] if st["overloaded"]]
    assert clipped and r["overloaded"] is True and r["stopped"] and r["stopReason"] == "overload"
    assert not set(clipped) & set(r["graph"]["L"]["f"]) and len(r["graph"]["L"]["f"]) > 1
    assert any(k["level"] == "warn" and "clipped the input and" in k["text"] and "left out of the flatness, the verdict and the curve" in k["text"]
               for k in r["checks"])
    assert r["summary"].startswith("Stopped after") and r["channels"]["L"]["flatMax"] is None


def test_a_full_stepped_loopback_reads_as_before_with_no_stop():
    qa = analyzer(noise=False)
    raw, s, r = measure(qa, method="Stepped", ppo="ISO")
    assert r["stopped"] is None and r["stopReason"] is None and r["overloaded"] is False
    assert re.match(r"Flat within [+-]0\.0\d\d / [+-]0\.0\d\d dB", r["summary"]) and "stopped" not in r["summary"], r["summary"]
    assert not any("stopped early" in k["text"] for k in r["checks"])


def _late_sweep(delay_s, rate=48000, **fr):
    """A flat device `delay_s` late by the log sweep (the page's default length and band unless given)."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=False)
    fake.dut_out = PerChannel(Filter(lambda f: np.ones_like(f, dtype=complex), delay_s=delay_s), None)
    fake.dut_out.right = fake.dut_out.left
    qa = QA403(fake, sample_rate=rate, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"analyzer": {"rate": rate}, "fr": dict({"level": -10.0, "range": 6}, **fr)})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    late = [k for k in r["checks"] if "silence after the sweep" in k["text"]]
    f, gain = np.array(r["graph"]["L"]["f"]), np.array(r["graph"]["L"]["gain"])
    return r, late, f, gain - r["channels"]["L"]["gain1k"]


@pytest.mark.parametrize("delay_ms, below", [(100, 19300.0), (200, 14100.0)])
def test_a_device_later_than_the_sweeps_tail_loses_its_top_with_a_word(delay_ms, below):
    """response2-5: the sweep is followed by 2048 silent frames (42.7 ms at 48 kHz): what a device later than that
    answers to the sweep's top arrives after the recording stops. The curve is left out there and a check says from
    where; below it the flat device reads flat (100 ms late read -22.6 dB at 20 kHz, 200 ms -3 dB at 14.3 kHz)."""
    r, late, f, gain = _late_sweep(delay_ms / 1000.0)
    assert len(late) == 1 and late[0]["level"] == "bad" and f"delay, {delay_ms} ms" in late[0]["text"] and "IN L and IN R" in late[0]["text"]
    assert "42.7 ms at 48 kHz" in late[0]["text"] and "left out above" in late[0]["text"]
    assert f.max() < below and np.max(np.abs(gain)) < 0.01
    assert r["channels"]["L"]["corners"]["hi3"]["beyond"] is True


def test_a_device_inside_the_sweeps_tail_reads_whole_and_flat():
    r, late, f, gain = _late_sweep(0.020)
    assert not late and f.max() > 21000.0 and np.max(np.abs(gain)) < 0.01
    assert abs(r["channels"]["L"]["extraDelayUs"] - 20000.0) < 5


def test_at_192_khz_the_sweeps_shorter_tail_names_the_cut():
    r, late, f, gain = _late_sweep(0.060, rate=192000, len=524288, stop=90000.0)
    assert len(late) == 1 and "10.7 ms at 192 kHz" in late[0]["text"] and "delay, 60 ms" in late[0]["text"]
    assert f.max() < 76000.0 and np.max(np.abs(gain)) < 0.01


def _cal_from(qa, s):
    """A loopback calibration as the app stores one: the path's response against the generator, flat, both channels."""
    s = ST.validate_patch(s, {"fr": {"norm": "Absolute", "smooth": "24", "cal": "Off", "corr": "Off"}})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    r = E.ANALYSE["fr"](raw, s)
    cal = {"runId": "r0001", "rate": r["fs"], "f": r["graph"]["L"]["f"], "target": "Flat"}
    for c in "LR":
        cal[c] = {"gain": r["graph"][c]["gain"], "phase": r["graph"][c]["phase"]}
    return cal


def _path_then_device(rate, cal_fr, run_fr, path, device):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=True)
    fake.dut_out = PerChannel(Filter(path), Filter(path))
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"analyzer": {"rate": rate}, "fr": dict({"level": -10.0, "range": "Auto"}, **cal_fr)})
    cal = _cal_from(qa, s)
    fake.dut_out = PerChannel(Filter(lambda f: path(f) * device(f)), Filter(lambda f: path(f) * device(f)))
    s = ST.validate_patch(s, {"fr": dict({"cal": "On", "norm": "Absolute"}, **run_fr)})
    s["frCorrection"] = {"cal": cal}
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return cal, E.ANALYSE["fr"](raw, s)


def test_a_stored_calibration_is_taken_out_only_over_the_span_it_was_measured_on():
    """192 kHz: a pad rolled off at 30 kHz stored as the calibration from a sweep to 23 kHz, then a device put in and
    swept to 90 kHz. Before, the calibration's last value was held beyond 23 kHz: the device read 1.16 dB low at 30 kHz
    and 7.25 dB at 80 kHz, under 'less the calibration', with no check. Now the response stops where the calibration
    does, a check names both spans, and inside it the device comes back true."""
    pad = lambda f: 0.5 * (1j * np.asarray(f, float) / 5.0) / (1 + 1j * np.asarray(f, float) / 5.0) / (1 + 1j * np.asarray(f, float) / 30000.0)
    dev = lambda f: 4.0 / (1 + 1j * np.asarray(f, float) / 10000.0)
    cal, r = _path_then_device(192000, {"len": 524288}, {"stop": 90000.0}, pad, dev)
    assert r["corrected"]["cal"]["runId"] == "r0001"
    g = r["graph"]["L"]
    f, gain = np.array(g["f"]), np.array(g["gain"])
    assert len(f) > 50 and f[-1] <= cal["f"][-1] * 1.01 and f[-1] <= 23300.0
    truth = 20 * np.log10(np.abs(dev(f)))
    assert np.max(np.abs(gain - truth)) < 0.01
    warn = [c for c in r["checks"] if c["level"] == "warn" and "calibration covers" in c["text"]]
    assert warn and "this sweep runs" in warn[0]["text"] and "kHz" in warn[0]["text"]


def test_a_sweep_starting_below_the_calibration_shows_nothing_below_it():
    """48 kHz: a calibration from 10 Hz, a sweep from 2 Hz. Before, the device read 7.35 dB low and 42 degrees off at
    2 Hz, the path's 5 Hz coupling left in. Now no point lies below the calibration's first."""
    pad = lambda f: 0.5 * (1j * np.asarray(f, float) / 5.0) / (1 + 1j * np.asarray(f, float) / 5.0)
    dev = lambda f: 4.0 / (1 + 1j * np.asarray(f, float) / 10000.0)
    cal, r = _path_then_device(48000, {}, {"smooth": "24", "start": 2.0, "stop": 23000.0, "len": 524288}, pad, dev)
    f = np.array(r["graph"]["L"]["f"])
    assert len(f) > 50 and f[0] >= cal["f"][0] / 1.01 and f[0] > 9.0
    gain = np.array(r["graph"]["L"]["gain"])
    assert np.max(np.abs(gain - 20 * np.log10(np.abs(dev(f))))) < 0.01
    assert any(c["level"] == "warn" and "calibration covers" in c["text"] for c in r["checks"])


def _late_left(ref):
    """A flat device on IN L, 200 ms late (longer than the sweep's tail), IN R on time: the right input as the
    reference listens at the device's input, or the pair is a stereo device whose channels differ in delay."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=False)
    flat = lambda f: np.ones_like(f, dtype=complex)  # noqa: E731
    fake.dut_out = PerChannel(Filter(flat, delay_s=0.2), Filter(flat))
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"level": -10.0, "range": 6, "norm": "Absolute", "ref": ref}})
    return E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)


@pytest.mark.parametrize("ref", ["Right input", "Generator"])
def test_a_late_left_input_keeps_l_over_r_and_the_match_below_the_cut(ref):
    """response-06-b11-2: the late device's cut left IN L with fewer points than IN R, and L over R was refused with a
    check asking whether IN R was on the device's input (it was), and the pair's match went silently. Both are formed
    where both inputs were read: below the cut, the flat device reads flat and the pair matches."""
    r = _late_left(ref)
    assert not any("same frequencies" in k["text"] or "Is IN R on" in k["text"] for k in r["checks"])
    assert any("silence after the sweep" in k["text"] for k in r["checks"])
    m = r["match"]
    assert m is not None and abs(m["at1kDb"]) < 0.01 and m["bandDevDb"] < 0.01 and m["bandMaxAt"] < 13000.0
    if ref == "Right input":
        L = r["channels"]["L"]
        assert r["reference"] == "Right input" and r["referenceMissing"] is None and L["readOf"] == "L over R"
        assert abs(L["gain1k"]) < 0.01 and abs(L["extraDelayUs"] - 200000.0) < 5 and r["summary"].endswith(", L over R")
        rel = r["graph"]["rel"]
        assert len(rel["f"]) == len(r["graph"]["L"]["f"]) and max(rel["f"]) < 13000.0 and max(abs(v) for v in rel["gain"]) < 0.01


@pytest.mark.parametrize("ref", ["Generator", "Right input"])
def test_a_calibration_the_run_does_not_reach_reads_nothing_and_says_why(ref):
    """gate-b11-n1, response-07-b11-1: a calibration of 20 - 200 Hz against a run of 1 - 20 kHz leaves no point. The
    harmonics view raised IndexError, the summary named 20 Hz - 20 kHz, and with the right input as the reference a
    'bad' check said IN R wasn't read and asked about the wiring. Now the summary says nothing was read and why, no band
    is named, the wiring isn't questioned, and every view draws its reason or the impulse response."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots
    path = lambda f: 0.5 * np.ones_like(np.asarray(f, float), dtype=complex)  # noqa: E731
    dev = lambda f: 4.0 / (1 + 1j * np.asarray(f, float) / 10000.0)  # noqa: E731
    cal, r = _path_then_device(48000, {"start": 20.0, "stop": 200.0}, {"start": 1000.0, "stop": 20000.0, "ref": ref}, path, dev)
    assert all(not r["graph"][c]["f"] for c in "LR")
    assert r["summary"].startswith("Nothing read: the calibration covers 21.4 Hz") and "20 Hz – 20 kHz" not in r["summary"]
    assert r["nothingRead"] == r["summary"].split(" · ")[0]
    assert not any(k["level"] == "bad" for k in r["checks"]), r["checks"]
    assert not any("outside the sweep" in k["text"] for k in r["checks"])
    assert any("calibration covers" in k["text"] for k in r["checks"])
    s = ST.validate_patch(ST.defaults(), {"fr": {"ref": ref}})
    for view in plots.VIEWS["fr"]:
        fig, ax = plt.subplots()
        try:
            plots.draw(ax, "fr", r, s, view)
            said = " ".join(t.get_text() for t in ax.texts)
        finally:
            plt.close(fig)
        if view in ("gain", "phase", "bode", "gd", "pd", "harmonics", "nyquist", "nichols", "coherence"):
            assert "Nothing read: the calibration covers" in said, view
    readings_rows("fr", r, s["fr"])


def test_a_calibration_of_the_left_input_alone_still_reads_l_over_r():
    """response-07-b11-1: a calibration holding L only trims IN L to its span and leaves IN R whole; with the right
    input as the reference, L over R was refused ('weren't read at the same frequencies ... Is IN R on the device's
    input?') and the match went. Both are formed where both inputs were read."""
    path = lambda f: 0.5 * np.ones_like(np.asarray(f, float), dtype=complex)  # noqa: E731
    dev = lambda f: 4.0 / (1 + 1j * np.asarray(f, float) / 10000.0)  # noqa: E731
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=True)
    fake.dut_out = PerChannel(Filter(path), Filter(path))
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"level": -10.0, "range": "Auto", "start": 20.0, "stop": 10000.0}})
    cal = _cal_from(qa, s)
    del cal["R"]
    fake.dut_out = PerChannel(Filter(lambda f: path(f) * dev(f)), Filter(path))
    s = ST.validate_patch(ST.defaults(), {"fr": {"level": -10.0, "range": "Auto", "cal": "On", "norm": "Absolute", "ref": "Right input"}})
    s["frCorrection"] = {"cal": cal}
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    assert len(r["graph"]["L"]["f"]) < len(r["graph"]["R"]["f"])
    assert r["referenceMissing"] is None and r["channels"]["L"]["readOf"] == "L over R" and r["match"] is not None
    assert not any("same frequencies" in k["text"] or "Is IN R on" in k["text"] for k in r["checks"])
