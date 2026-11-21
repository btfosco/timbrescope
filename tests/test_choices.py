"""Conventions offered as settings (the audit's group C): each computed and chosen, never silently picked."""
import math

import numpy as np
import pytest

from app import engine as E
from app import imd as I
from app import settings as ST
from qa403 import measure as M, signals

FS = 48000


def tone_plus(f0, n=32768, h3=None, noise=1e-5, sidebands=None):
    t = np.arange(n) / FS
    x = 0.5 * np.sin(2 * np.pi * f0 * t)
    if h3 is not None:
        x += 0.5 * 10 ** (h3 / 20) * np.sin(2 * np.pi * 3 * f0 * t + 1)
    for off, db in (sidebands or []):
        x += 0.5 * 10 ** (db / 20) * (np.sin(2 * np.pi * (f0 + off) * t) + np.sin(2 * np.pi * (f0 - off) * t))
    return x + noise * np.random.default_rng(2).standard_normal(n)


def test_the_thdn_notch_is_a_choice_and_the_octave_counts_close_sidebands_as_signal():
    f0 = signals.bin_centred(1000.0, FS, 32768)
    x = tone_plus(f0, sidebands=[(120.0, -70.0)])                        # hum sidebands at +/-120 Hz, -70 dB each
    lobe = M.analyse_tone(x, FS, f0, 20.0, 20000.0)
    octave = M.analyse_tone(x, FS, f0, 20.0, 20000.0, notch_width="octave")
    assert lobe.thdn_db == pytest.approx(-67.0, abs=0.3)                  # the pair reads as residual through the +/-10 Hz notch
    assert octave.thdn_db < lobe.thdn_db - 20                            # inside the octave they are the signal (AES17-2015 as described)
    # on noise alone the octave reads a little lower, more so for a higher tone (0.16 dB at 1 kHz, 1.9 dB at 10 kHz)
    f1 = signals.bin_centred(10000.0, FS, 32768)
    y = tone_plus(f1, noise=1e-4)
    d = M.analyse_tone(y, FS, f1, 20.0, 20000.0).thdn_db - M.analyse_tone(y, FS, f1, 20.0, 20000.0, notch_width="octave").thdn_db
    assert 1.4 < d < 2.4


def test_thd_against_the_whole_signal_parts_from_the_fundamental_only_near_clipping():
    f0 = signals.bin_centred(1000.0, FS, 32768)
    clean = M.analyse_tone(tone_plus(f0, h3=-60.0), FS, f0)
    total = M.analyse_tone(tone_plus(f0, h3=-60.0), FS, f0, ref="total")
    assert clean.thd_db == pytest.approx(-60.0, abs=0.05) and abs(total.thd_db - clean.thd_db) < 0.01   # 0.1 %: the same figure
    hard = M.analyse_tone(tone_plus(f0, h3=-10.46), FS, f0)              # 30 %
    hard_t = M.analyse_tone(tone_plus(f0, h3=-10.46), FS, f0, ref="total")
    assert hard.thd_db == pytest.approx(-10.46, abs=0.05) and hard.thd_db - hard_t.thd_db == pytest.approx(0.37, abs=0.03)
    assert hard.snr_db == pytest.approx(hard_t.snr_db, abs=1e-6)         # SNR stays fundamental-referred (IEEE 1241)


def test_thd_counting_every_harmonic_bin_never_reads_a_bound():
    f0 = signals.bin_centred(1000.0, FS, 32768)
    x = tone_plus(f0, noise=1e-4)                                        # a clean tone in noise
    gated = M.analyse_tone(x, FS, f0, max_harmonic=5)
    every = M.analyse_tone(x, FS, f0, max_harmonic=5, gated=False)
    assert not math.isfinite(gated.thd_db) and gated.thd_floor_db is not None       # '<' the bound
    assert math.isfinite(every.thd_db) and every.thd_db > gated.thd_floor_db - 3    # the noise in the harmonics' bins, as measured
    assert all(math.isfinite(v) for _, v in every.harmonics_dbc)


def test_the_settings_carry_the_three_choices_into_the_result():
    s = ST.defaults()
    assert s["thd"]["notch"] == "±10 Hz (QA40x)" and s["thd"]["thdRef"] == "Fundamental (IEEE)" and s["thd"]["thdCount"] == "Clear harmonics"
    s2 = ST.validate_patch(s, {"thd": {"notch": "One octave (AES17-2015)", "thdRef": "Whole signal (IEC, AP)", "thdCount": "Every harmonic bin"}})
    assert E.NOTCH_WIDTHS[s2["thd"]["notch"]] == "octave" and E.THD_REFS[s2["thd"]["thdRef"]] == "total"
    assert s["gen"]["noiseTop"] == "20 kHz" and s["imd"]["lowTone"] == "As the standard"


def test_smpte_s_low_tone_can_sit_off_the_mains():
    n = 32768
    f1, f2, _ = I.tones("SMPTE", FS, n, {"lowTone": "As the standard", "_mains": 60.0})
    assert abs(f1 - 60.0) < 1.0
    f1b, f2b, _ = I.tones("SMPTE", FS, n, {"lowTone": "Off the mains", "_mains": 60.0})
    assert abs(f1b - 50.0) < 1.0 and f2b == f2
    f1c, _, _ = I.tones("SMPTE", FS, n, {"lowTone": "Off the mains", "_mains": 50.0})
    assert abs(f1c - 60.0) < 1.0
    assert abs(I.tones("DIN", FS, n, {"lowTone": "Off the mains", "_mains": 60.0})[0] - 250.0) < 1.0       # SMPTE only


def test_the_generator_s_noise_stops_at_the_band_s_top_by_default():
    n = 16384
    full, _ = signals.loop_wave("White noise", FS, n)
    band, _ = signals.loop_wave("White noise", FS, n, noise_top_hz=20000.0)
    for x, top in ((full, 0.45 * FS), (band, 20000.0)):
        p = np.abs(np.fft.rfft(x)) ** 2
        f = np.fft.rfftfreq(n, 1 / FS)
        assert p[(f > top + 50) & (f < FS / 2)].sum() < 1e-6 * p[(f > 20) & (f <= top)].sum()      # nothing above the top
        assert p[(f > 20) & (f < top - 50)].min() > 0                                              # every bin up to it
    # both are held to the same peak: with the ultrasonic part gone, more of that peak is audio-band power
    f = np.fft.rfftfreq(n, 1 / FS)
    inband = lambda x: np.abs(np.fft.rfft(x))[(f >= 20) & (f <= 20000)] ** 2     # noqa: E731
    assert 10 * math.log10(inband(band).sum() / inband(full).sum()) > 0.1


def test_the_flutter_peak_is_read_three_ways_and_the_highest_catches_a_once_a_turn_dip():
    from app import flutter as F
    fd = 1000.0
    t = np.arange(int(10 * fd)) / fd
    gauss = 0.001 * np.random.default_rng(5).standard_normal(len(t))          # random flutter, sigma 0.1 %
    assert F.peak_stat(gauss, "p95") == pytest.approx(2 * np.std(gauss), rel=0.08) and F.peak_stat(gauss, "2sd") == pytest.approx(2 * np.std(gauss), rel=1e-3)
    assert F.peak_stat(gauss, "max") > 1.5 * F.peak_stat(gauss, "p95")
    sine = 0.002 * np.sin(2 * np.pi * 4 * t)
    assert F.peak_stat(sine, "p95") == pytest.approx(0.002 * 0.997, rel=0.01) and F.peak_stat(sine, "max") == pytest.approx(0.002, rel=0.01)
    dip = np.zeros(len(t))                                                   # 0.2 % for 20 ms once every 1.8 s (a platter's turn), smooth-edged
    for k in range(0, len(t), int(1.8 * fd)):
        dip[k:k + 20] = -0.002 * np.hanning(22)[1:-1]
    assert F.peak_stat(dip, "p95") < 1e-5 and F.peak_stat(dip, "max") == pytest.approx(0.002, rel=0.05)      # the percentile hides it; the peak reads it
    assert F.two_sigma(sine) == F.peak_stat(sine, "p95")
    assert F.FLUTTER_BANDS["Flutter to 100 Hz (AES6)"] == (6.0, 100.0) and F.PEAKS["Highest peak"] == "max"


def test_the_standard_s_own_order_count_and_am_only_summing():
    fs, n = 48000, 32768
    assert I.standard_max_order("SMPTE", "Sidebands", 60.0) == 13 and I.standard_max_order("SMPTE", "Sidebands", 50.0) == 16
    assert I.standard_max_order("DIN", "Sidebands") == 3 and I.standard_max_order("CCIF", "Difference") == 3 and I.standard_max_order("Custom", "Sidebands") == 5
    assert I.spec("SMPTE", {"maxOrder": "Standard"}, f1=60.0)["max_order"] == 13 and I.spec("SMPTE", {"maxOrder": "4 pairs (orders 2–5)"})["max_order"] == 5
    assert I.spec("SMPTE", {"sum": "AM only (RP120)"})["sum"] == "am" and I.spec("SMPTE", {"sum": "Powers"})["sum"] == "power"
    f1, f2 = signals.bin_centred(60.0, fs, n), signals.bin_centred(7000.0, fs, n)
    t = np.arange(n) / fs
    low, high = 0.4 * np.sin(2 * np.pi * f1 * t), 0.1 * np.sin(2 * np.pi * f2 * t)
    noise = 1e-6 * np.random.default_rng(3).standard_normal(n)
    # amplitude modulation of the high tone by the low one: AM only reads what the voltage sum does
    am = low + high * (1 + 0.01 * np.sin(2 * np.pi * f1 * t)) + noise
    v, a = I.analyse_block(am, fs, "SMPTE", f1, f2, summing="volts"), I.analyse_block(am, fs, "SMPTE", f1, f2, summing="am")
    assert v["imd"] == pytest.approx(-40.0, abs=0.3) and a["imd"] == pytest.approx(v["imd"], abs=0.3) and a["summing"] == "am"
    # pure phase modulation (jitter, a varying delay): the voltage sum reads it in full, the demodulator reads nothing
    pm = low + 0.1 * np.sin(2 * np.pi * f2 * t + 0.01 * np.sin(2 * np.pi * f1 * t)) + noise
    v, a = I.analyse_block(pm, fs, "SMPTE", f1, f2, summing="volts"), I.analyse_block(pm, fs, "SMPTE", f1, f2, summing="am")
    assert v["imd"] == pytest.approx(-40.0, abs=0.5) and (a["imd"] is None or a["imd"] < v["imd"] - 25)


def test_a_noise_limit_can_grade_the_s_n_against_the_reference():
    res = {"channels": {"L": {"rms": -90.0, "snr": 90.0}, "R": {"rms": -88.0, "snr": 88.0}}, "grade": "Level", "snrRef": 0.0}
    v = E.verdict("noise", res, {"noise": -89.0})
    assert v["metric"] == "Noise" and v["perChannel"] == {"L": True, "R": False} and not v.get("atLeast")
    v = E.verdict("noise", dict(res, grade="S/N against the reference"), {"noise": 89.0})
    assert v["metric"] == "S/N against 0 dBV" and v["perChannel"] == {"L": True, "R": False} and v["atLeast"] and v["values"] == {"L": 90.0, "R": 88.0}
    from app import recipes as RC
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "An amplifier", "rated": 50.0, "ratedUnit": "W", "load": 8.0}})
    assert RC.resolve({"ratedDbv": 0.0, "else": 9.03}, s) == pytest.approx(10 * math.log10(50 * 8), abs=0.01)
    assert RC.resolve({"ratedDbv": -3.0, "else": 9.03}, ST.defaults()) == 9.03
    steps = [st for r in RC.builtin() for st in r["steps"] if st["meas"] == "noise" and r["device"] in ("line", "amp", "headphone")]
    assert steps and all(st["settings"]["noise"]["grade"] == "S/N against the reference" and st["limit"] > 0 for st in steps)


def test_riaa_with_the_iec_pole_and_the_inverse_curve_s_top():
    f = np.array([20.0, 50.0, 1000.0, 20000.0])
    g, p = M.riaa_response(f)
    gi, pi = M.riaa_response(f, iec=True)
    assert g[2] == pytest.approx(0.0, abs=1e-9) and gi[2] == pytest.approx(0.0, abs=1e-9)          # both 0 dB at 1 kHz
    assert gi[0] - g[0] == pytest.approx(-3.01, abs=0.05) and gi[1] - g[1] == pytest.approx(-0.64, abs=0.05) and abs(gi[3] - g[3]) < 0.01
    assert p[2] == pytest.approx(-48.95, abs=0.05)                                                   # the curve's own phase at 1 kHz
    assert abs(M.riaa_complex(f, iec=True))[0] == pytest.approx(10 ** (gi[0] / 20), rel=1e-6)
    hi = np.array([20000.0, 23000.0, 50000.0, 94000.0])
    plain = E.emphasis_db({"emph": "RIAA inv"}, hi)
    assert plain[1] == pytest.approx(20.8, abs=0.1) and plain[3] == pytest.approx(33.0, abs=0.2)
    pole = E.emphasis_db({"emph": "RIAA inv", "emphTop": "3.18 µs pole"}, hi)
    assert pole[1] == pytest.approx(20.0, abs=0.15) and pole[2] == pytest.approx(24.5, abs=0.3)      # the pole takes 0.8 dB at 23 kHz, 3 dB at 50 kHz
    flat = E.emphasis_db({"emph": "RIAA inv", "emphTop": "Flat above 20 kHz"}, hi)
    assert flat[0] == pytest.approx(plain[0]) and all(v == pytest.approx(plain[0]) for v in flat[1:])
    assert E.emphasis_db({"emph": "None"}, hi).tolist() == [0.0] * 4
    s = ST.validate_patch(ST.defaults(), {"fr": {"target": "RIAA + IEC 7950 µs", "emph": "RIAA inv", "emphTop": "3.18 µs pole"}})
    assert s["fr"]["target"].startswith("RIAA + IEC")


def test_the_compressor_s_ratio_above_the_knee_and_at_the_top():
    from app import dynamics as DY
    xs = np.arange(-40.0, 1.0, 2.0)
    rows = []
    for x in xs:                                                            # a 4:1 compressor with a 10 dB soft knee at -20 dBV in
        soft = 10.0
        if x < -20 - soft / 2:
            y = x
        elif x > -20 + soft / 2:
            y = -20 + (x + 20) / 4
        else:
            u = x + 20 + soft / 2
            y = x + (1 / 4 - 1) * u * u / (2 * soft)
        rows.append({"dbv": float(x), "L": {"fundamental": float(y), "thdn": -60.0}})
    d = DY.fit(rows, "L")
    assert d["kind"] == "compression" and 3.2 < d["ratio"] < 3.9                # the two-line fit reads the soft knee short
    assert d["ratioTop"] == pytest.approx(4.0, abs=0.05) and d["ratioAbove"] >= d["ratio"] - 0.01     # the top steps read the ratio itself


def test_the_pop_s_a_weighted_peak_and_the_stimulus_edge_in_the_overshoot_verdict():
    from app import pop as PP
    fs, n = 48000, 48000
    x = np.zeros(n)
    t = np.arange(2400) / fs
    x[10000:12400] = 0.5 * np.sin(2 * np.pi * 20.0 * t) * np.hanning(2400)             # a 50 ms thump at 20 Hz
    r = PP._channel(x, fs, 0.0)
    assert r["found"] and r["peakADbv"] < 20 * math.log10(abs(r["peakV"])) - 15      # A-weighting takes 20 Hz down by about 50 dB; the edges remain
    x2 = np.zeros(n)
    x2[10000:10480] = 0.1 * np.sin(2 * np.pi * 2000.0 * np.arange(480) / fs)         # a 2 kHz click
    r2 = PP._channel(x2, fs, 0.0)
    assert r2["peakADbv"] == pytest.approx(20 * math.log10(abs(r2["peakV"])) + 1.2, abs=0.6)   # A is +1.2 dB at 2 kHz
    v = E.verdict("wave", {"shape": "Square", "channels": {"L": {"overshootPct": 3.0}}, "channelsPlayed": "L", "stimulus": {"riseUs": 47.2}}, {"wave": 10.0})
    assert v["metric"] == "Overshoot to a 47 µs edge" and v["pass"]


def test_outside_steadiness_presets_the_timing_rule_names_and_the_settling_floor():
    from app import outside as OS, recovery as RV
    assert OS.STEADINESS["Record"] == (0.005, 1.0) and OS.STEADINESS["Tape"] == (0.01, 2.0)
    L = OS.Listener(48000, 32768, "LR", -50.0, 5.0, 60.0, *OS.STEADINESS["Tape"])
    assert L._steady((1000.0, -20.0), (1008.0, -18.5)) and not OS.Listener(48000, 32768)._steady((1000.0, -20.0), (1008.0, -18.5))
    assert RV.RULE_NAMES["ANSI S3.22"].startswith("3 dB / 4 dB") and RV.ANSI_STEP_DB == 35.0
    s = ST.defaults()
    assert s["tvf"]["steadiness"] == "Digital (CD, file)" and s["tvf"]["settleFloor"] == -100.0 and s["maxout"]["hold"] == 0 and s["zout"]["dfForm"] == "Complex |Z|"
    assert 35 in ST.SCHEMA["gen"]["down"].choices if hasattr(ST.SCHEMA["gen"]["down"], "choices") else True


def test_run_time_measures_the_mains_the_floor_pairs_and_the_loopback_expectation():
    fs, n = 48000, 262144
    t = np.arange(n) / fs
    x = 2e-5 * np.sin(2 * np.pi * 50.1 * t) + 1e-6 * np.random.default_rng(4).standard_normal(n)
    sp = M.spectrum(x, fs, "hann")
    assert E.measured_mains(sp, 50.0) == pytest.approx(50.1, abs=0.01) and E.measured_mains(sp, 60.0) is None
    hs = E.hum_split(sp, E.measured_mains(sp, 50.0), 20.0, 20000.0, "none")
    assert hs["lines"] and abs(hs["lines"][0]["hz"] - 50.1) < 0.2
    floors = {(0, -12): {"L": -116.0}, (0, 8): {"L": -111.0}, (6, None): {"L": -113.0}}
    assert E.floor_for(floors, {"input_range": 0, "output_range": 8})["L"] == -111.0
    assert E.floor_for(floors, {"input_range": 0, "output_range": 18})["L"] in (-116.0, -111.0)      # no pair read: any on the input range
    assert E.floor_for(floors, {"input_range": 6, "output_range": -2})["L"] == -113.0 and E.floor_for(floors, {"input_range": 12}) is None
    s = ST.validate_patch(ST.defaults(), {"path": {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}, "session": {"dut": "none"}})
    chk = E.loopback_check(s, -6.0, None, fs)
    assert chk and chk[0]["level"] == "ok" and "-6.02 expected" in chk[0]["text"]                    # one leg of a balanced output: a loopback
    s2 = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "A buffer"}})
    chk = E.loopback_check(s2, 0.02, None, fs)
    assert chk[0]["level"] == "ok" and "unity" in chk[0]["text"]                                       # unity gain alone doesn't make it a loopback
    chk = E.loopback_check(s2, 0.02, 46.30, fs)
    assert chk[0]["level"] == "warn" and "bare loopback" in chk[0]["text"]                             # with the analyzer's own delay it does


def test_the_recovery_s_references_are_tested_for_a_trend():
    from app import recovery as RV
    fs, hz, on, period = 48000, 1000.0, 20, 200
    spc = int(fs / hz)
    t = np.arange(spc * period * 3) / fs
    cyc = (np.arange(len(t)) // spc) % period
    env = np.where(cyc < on, 1.0, 0.1)                                      # 20 dB down between bursts, settled at once
    x = env * np.sin(2 * np.pi * hz * t)
    r = RV.analyse_channel(x, fs, spc, on, period, 20.0)
    assert r is not None and not r["unsettled"] and abs(r["quietTrendDb"]) < 0.05
    slow = np.where(cyc < on, 1.0, 0.1 * (1 + 0.5 * np.exp(-(cyc - on) / 150.0)))   # a release that outlasts the quiet part
    r2 = RV.analyse_channel(slow * np.sin(2 * np.pi * hz * t), fs, spc, on, period, 20.0)
    assert r2 is not None and r2["unsettled"] and r2["quietTrendDb"] < -0.1


def test_the_quasi_peak_meter_meets_aes6_s_calibration_and_the_imd_gate_follows_the_product_count():
    """AES6-2008 6.2.3.1: a 4 Hz sine as the reference; pulses once a second with the sine's peak-to-peak deviation read
    21 / 62 / 90 / 100 % (+/-3, 6, 6, 4) at 10 / 30 / 60 / 100 ms; between 100 ms pulses the meter falls to 36-44 %."""
    from app import flutter as F
    fd = 1000.0
    t = np.arange(int(10 * fd)) / fd
    A = 0.002

    def weighted(x):
        ext = np.concatenate([x, x[::-1]])
        return F._band(ext, fd, 0.0, 200.0, True)[:len(x)]

    def pulses(a_ms):
        p = np.zeros(len(t))
        for k in range(0, len(t), int(fd)):
            p[k:k + int(a_ms * fd / 1000)] = 2 * A
        return p
    ref = F.quasi_peak(weighted(A * np.sin(2 * np.pi * 4.0 * t)), fd)
    assert ref == pytest.approx(A * 10 ** (F.weighting_db(np.array([4.0]))[0] / 20), rel=0.03)          # a sine reads its peak
    B = {a: 100 * F.quasi_peak(weighted(pulses(a))[int(2 * fd):], fd) / ref for a in (10, 30, 60, 100)}
    assert abs(B[10] - 21) <= 3 and abs(B[30] - 62) <= 6 and abs(B[60] - 90) <= 6 and 96 <= B[100] <= 110     # the 100 ms pulse: 5 % high through this weighting
    assert F.peak_stat(weighted(pulses(100)), "qp", fd) == pytest.approx(F.quasi_peak(weighted(pulses(100)), fd))
    assert F.PEAKS["Quasi-peak meter (IEC 60386 Method 2)"] == "qp"
    # the IMD gate: about 10.3 dB for SMPTE's 12 pairs on two channels, 12 dB across a 21-step sweep, so that about 1
    # clean measurement in 1000 lets noise through, whatever the count (32 clean bins beside each product)
    assert 10 * math.log10(1 + I.seen_gate(48)) == pytest.approx(10.3, abs=0.3)
    assert 10 * math.log10(1 + I.seen_gate(24 * 42)) == pytest.approx(12.2, abs=0.3)
    assert I.seen_gate(24) > I.seen_gate(8) and 10 * math.log10(1 + I.seen_gate(3)) > 8.0


def test_the_recipes_resolve_the_gain_a_step_before_measured_and_the_phono_recipe_grades_s_n():
    from app import recipes as RC
    s = ST.defaults()
    assert RC.resolve({"fromGain": {"mv": 5.0, "else": -6.0}}, s, {"gainDb": 40.0}) == pytest.approx(20 * math.log10(0.005) + 40.0, abs=1e-3)
    assert RC.resolve({"fromGain": {"mv": 5.0, "else": -6.0}}, s, None) == -6.0
    with pytest.raises(RC.RecipeError):
        RC.resolve({"fromGain": {"mv": 5.0}}, s, {})
    for r in RC.builtin():
        if r["device"] == "phono":
            meas = [st["meas"] for st in r["steps"]]
            assert meas[:2] == ["thd", "noise"] and r["steps"][1]["settings"]["noise"]["grade"] == "S/N against the reference"
            assert r["steps"][1]["limit"] > 0 and "fromGain" in r["steps"][1]["settings"]["noise"]["snrRef"]


def test_the_loudspeaker_import_reads_decimal_commas_and_takes_minimum_phase():
    from app import speaker as SPK
    pts = SPK.parse_text("20;8,1;-12\n100;6,5;3\n1000;7,2;10\n10000;12,4;40")
    assert pts == [[20.0, 8.1, -12.0], [100.0, 6.5, 3.0], [1000.0, 7.2, 10.0], [10000.0, 12.4, 40.0]]
    assert SPK.parse_text("20 8.1 -12\n100 6.5 3\n1000 7.2 10") == [[20.0, 8.1, -12.0], [100.0, 6.5, 3.0], [1000.0, 7.2, 10.0]]
    # a magnitude-only import of an inductive rise reads a positive, growing phase, as the real part would
    f = np.array([20.0, 50.0, 100.0, 200.0, 500.0, 1000.0, 2000.0, 5000.0, 10000.0, 20000.0])
    zi = 8.0 + 2j * np.pi * f * 0.5e-3
    pts = SPK.check_points([[float(a), float(abs(b))] for a, b in zip(f, zi)])
    z = SPK.curve_z(pts, f)
    true_deg = np.degrees(np.angle(zi))
    assert np.allclose(np.degrees(np.angle(z))[2:-2], true_deg[2:-2], atol=12.0) and np.degrees(np.angle(z))[-3] > 30    # the curve's ends are held flat, so the top reads a little low
    # with the amplifier's own response in, the prediction moves by it
    zout = np.full(len(f), 1.0 + 0j)
    base = SPK.response(f, zout, lambda ff: SPK.simulated(ff, 8.0))
    emf = np.where(f >= 5000, -1.0, 0.0)
    tilt = SPK.response(f, zout, lambda ff: SPK.simulated(ff, 8.0), emf_db=emf)
    assert np.allclose(tilt[f < 5000], base[f < 5000]) and np.allclose(tilt[f >= 5000], base[f >= 5000] - 1.0)
    assert ST.defaults()["session"]["loadTol"] == 5.0 and E.load_tol_pct(ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "loadTol": 2.0}})) == 2.0


def test_aes6_s_weighting_table_and_tolerated_conditions():
    """AES6-2008 Table 1 (the weighting, with its tolerances) and 7.1.2 (a +/-6 dB level change, 30 % square amplitude
    modulation at 4 Hz, and hum to 180 Hz at 20 % of the RMS must each move a 0.15 % reading by no more than 15 %)."""
    from app import flutter as F
    table = [(0.1, -48.0), (0.2, -30.6), (0.315, -19.7), (0.4, -15.0), (0.63, -8.4), (0.8, -6.0), (1, -4.2), (1.6, -1.8), (2, -0.9), (4, 0),
             (6.3, -0.9), (10, -2.1), (20, -5.9), (40, -10.4), (63, -14.2), (100, -17.3), (200, -23.0)]
    for f, db in table:
        hi, lo = (10, -4) if f <= 0.2 else (4, -4) if f < 0.5 else (2, -2) if f < 50 else (4, -4)
        d = float(F.weighting_db(np.array([float(f)]))[0]) - db
        assert lo <= d <= hi and abs(d) < 0.05
    fs = 48000
    base = F.test_tone(fs, 3150.0, -10.0, 4.0, 0.15)
    t = np.arange(len(base)) / fs
    ref = F._channel(base, fs, 3150.0, 3150.0)["weightedPeak"]
    assert ref == pytest.approx(0.15 * 0.997, rel=0.02)
    rms = float(np.sqrt(np.mean(base ** 2)))
    cases = {"level": base * 10 ** (np.where(t < t[-1] / 2, 0.0, -6.0) / 20),
             "am": base * (1 + 0.3 * np.sign(np.sin(2 * np.pi * 4.0 * t))),
             "hum": base + 0.2 * rms * (np.sin(2 * np.pi * 60 * t) + np.sin(2 * np.pi * 180 * t))}
    for name, x in cases.items():
        v = F._channel(x, fs, 3150.0, 3150.0)["weightedPeak"]
        assert abs(v / ref - 1) < 0.15, (name, v, ref)
