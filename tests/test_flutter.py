"""Wow and flutter (app/flutter.py): the speed's wandering read from a steady test tone (Metzler, AMH pp.46-50, 111):
weighted and unweighted, as a two-sigma peak and an RMS, the speed error, and the spectrum's lines."""
import math

import numpy as np
import pytest

from app import engine as E
from app import flutter as F
from app import settings as ST

FS = 48000


def fm(seconds, carrier=3150.0, depth_pct=0.1, rate=4.0, offset_pct=0.0):
    t = np.arange(int(seconds * FS)) / FS
    fc = carrier * (1 + offset_pct / 100)
    beta = fc * depth_pct / 100 / rate if depth_pct else 0.0
    return 0.3 * np.sin(2 * np.pi * fc * t + beta * np.sin(2 * np.pi * rate * t))


def raw(x, carrier=3150.0):
    return E.Raw("wf", FS, {"L": x.astype(np.float32), "R": x.astype(np.float32)}, {"carrier": carrier, "input_range": 0, "overloaded": False})


def test_the_weighting_peaks_at_4_hz():
    assert F.weighting_db([4.0])[0] == 0.0 and F.weighting_db([100.0])[0] < -15 and F.weighting_db([0.2])[0] < -25


def test_a_known_flutter_reads_back():
    s = ST.defaults()
    r = F.analyse(raw(fm(10, depth_pct=0.1, rate=4.0)), s)
    L = r["channels"]["L"]
    # 0.1 % peak at 4 Hz, where the weighting is 0 dB: the two-sigma peak of a sine is sin(0.95 * pi/2) of it, the RMS 1/sqrt 2
    assert L["weightedPeak"] == pytest.approx(0.1 * math.sin(0.95 * math.pi / 2), rel=0.03)
    assert L["weightedRms"] == pytest.approx(0.1 / math.sqrt(2), rel=0.03)
    assert L["unweightedPeak"] == pytest.approx(L["weightedPeak"], rel=0.03)
    assert abs(L["speedErrorPct"]) < 0.01 and L["lines"][0]["hz"] == pytest.approx(4.0, abs=0.2)
    assert L["lines"][0]["pct"] == pytest.approx(0.1, rel=0.1) and r["summary"].startswith("W&F ")
    hi = F.analyse(raw(fm(10, depth_pct=0.1, rate=20.0)), s)["channels"]["L"]      # 20 Hz: the weighting takes 5.9 dB off
    assert hi["weightedRms"] == pytest.approx(0.1 / math.sqrt(2) * 10 ** (-5.9 / 20), rel=0.05)
    assert hi["flutterRms"] > hi["wowRms"] * 10


def test_speed_error_and_a_clean_tone():
    r = F.analyse(raw(fm(8, depth_pct=0.0, offset_pct=-1.42)), ST.defaults())
    L = r["channels"]["L"]
    assert L["speedErrorPct"] == pytest.approx(-1.42, abs=0.005) and L["weightedPeak"] < 0.002
    assert any("far off" in c["text"] for c in r["checks"]) is False                      # 1.4 %: off, but not far
    none = F.analyse(raw(np.random.default_rng(1).normal(0, 1e-4, 4 * FS)), ST.defaults())
    assert none["channels"]["L"] is None and none["summary"] == "No test tone found"


def test_the_measurement_is_registered_listens_by_default_and_plays_when_asked():
    s = ST.defaults()
    assert "wf" in ST.MEASUREMENTS and E.needs_tone("wf", s) is False
    s2 = ST.validate_patch(s, {"wf": {"source": "The analyzer", "depth": 0.1}})
    assert E.needs_tone("wf", s2) and E.peak_level("wf", s2) == -10.0
    loop = F.test_tone(FS, 3150.0, -10.0, 4.0, 0.1)
    assert len(loop) == 2 * FS and abs(loop[0]) < 1e-9 and abs(loop[-1] + loop[1]) < 1e-9     # whole cycles: round again without a break


def test_a_slow_wow_leaves_no_flutter_and_its_line_is_named_where_it_is():
    # read straight, the record's ends met in a step and the band filters rang on it: a pure 1 Hz wow showed flutter of
    # 5 % of itself; filtered mirrored, with the ends not counted, it is under 1 %
    for rate, depth in ((1.0, 0.3), (0.556, 0.1)):
        L = F.analyse(raw(fm(10, depth_pct=depth, rate=rate)[int(0.37 * FS):]), ST.defaults())["channels"]["L"]
        assert L["flutterRms"] < 0.01 * depth and L["lines"][0]["hz"] == pytest.approx(rate, abs=0.01) and len(L["lines"]) == 1
        assert L["seconds"] < 10 - 0.37 - 1.5                                          # 0.8 s at each end not counted


def test_a_steady_tone_keeps_its_small_figures_and_names_no_line():
    L = F.analyse(raw(fm(8, depth_pct=0.0)), ST.defaults())["channels"]["L"]
    assert 0 < L["weightedPeak"] < 1e-3 and L["lines"] == []                            # not rounded to 0, no noise named as a line
    assert F.pct_text(0.1) == "0.100" and F.pct_text(0.00123) == "0.0012" and F.pct_text(4.5e-7) == "0.00000045" and F.pct_text(None) == "—"


def test_calibration_recordings_read_as_their_meters_read_them():
    # modelled on NAB and DIN calibration recordings (3 kHz and 3.15 kHz, swung at 4 Hz, 30 s of tone then 1.8 s of
    # silence): a DIN weighted-peak meter reads the swing's peak, a NAB meter (average-responding, scaled to read a sine's
    # RMS) reads 1 / sqrt 2 of it, so the NAB file for 0.1 % swings +/-0.1414 %; the silence at the end isn't read
    def recording(carrier, peak_pct):
        x = fm(30, carrier=carrier, depth_pct=peak_pct, rate=4.0)
        return np.concatenate([x, np.zeros(int(1.8 * FS))])
    din = F.analyse(raw(recording(3150.0, 0.3)), ST.validate_patch(ST.defaults(), {"wf": {"standard": "IEC/DIN"}}))
    nab = F.analyse(raw(recording(3000.0, 0.3 * math.sqrt(2)), carrier=3000.0), ST.validate_patch(ST.defaults(), {"wf": {"carrier": 3000, "standard": "NAB"}}))
    assert din["channels"]["L"]["reading"] == pytest.approx(0.3, rel=0.005) and nab["channels"]["L"]["reading"] == pytest.approx(0.3, rel=0.005)
    assert nab["how"] == "weighted, average" and nab["channels"]["L"]["weightedAvg"] == pytest.approx(nab["channels"]["L"]["weightedRms"], rel=0.005)
    tone = din["channels"]["L"]["tone"]
    assert tone["to"] == pytest.approx(30.0, abs=0.1) and tone["of"] == pytest.approx(31.8, abs=0.1) and any("only that stretch" in c["text"] for c in din["checks"])
    # random flutter: the average-responding NAB figure reads about 1 dB under the true RMS (JIS)
    rng = np.random.default_rng(5)
    t = np.arange(20 * FS) / FS
    wob = np.cumsum(np.interp(t, np.arange(0, 20, 0.05), rng.normal(0, 1, 400))) / FS
    x = 0.3 * np.sin(2 * np.pi * 3000 * t + 2 * np.pi * 3000 * 0.001 * (wob - wob.mean()) / max(np.ptp(wob), 1e-9) * 2)
    L = F.analyse(raw(x, carrier=3000.0), ST.validate_patch(ST.defaults(), {"wf": {"carrier": 3000}}))["channels"]["L"]
    assert -1.5 < 20 * math.log10(L["weightedAvg"] / L["weightedRms"]) < -0.3


def test_the_tone_level_is_the_analytic_signals_rms_not_one_bin():
    """A41: a -10.46 dBV tone read -11.4 half a bin off and -19.3 with 1 % of wow at 4 Hz."""
    want = 20 * math.log10(0.3 / math.sqrt(2))
    for depth in (0.0, 0.1, 1.0):
        r = F.analyse(raw(fm(10, depth_pct=depth, rate=4.0)), ST.defaults())
        assert r["channels"]["L"]["level"] == pytest.approx(want, abs=0.1), depth
    off = F.analyse(raw(fm(10, depth_pct=0.0, offset_pct=0.01)), ST.defaults())   # half a bin off: the same level
    assert off["channels"]["L"]["level"] == pytest.approx(want, abs=0.1)


def test_the_tone_is_found_anywhere_in_the_record_and_a_short_tone_is_read_alone():
    """A98: only the first 2^18 frames were searched; A99: a tone filling under a tenth of the record read hiss as flutter."""
    rng = np.random.default_rng(5)
    late = np.concatenate([1e-5 * rng.standard_normal(7 * FS), fm(10, depth_pct=0.1, rate=4.0)])    # 7 s of lead-in, then the tone
    r = F.analyse(raw(late), ST.defaults())
    assert r["channels"]["L"] is not None and r["channels"]["L"]["weightedPeak"] == pytest.approx(0.1 * math.sin(0.95 * math.pi / 2), rel=0.1)
    short = np.concatenate([1e-5 * rng.standard_normal(27 * FS), fm(5, depth_pct=0.1, rate=4.0), 1e-5 * rng.standard_normal(28 * FS)])
    r2 = F.analyse(raw(short), ST.defaults())
    L = r2["channels"]["L"]
    assert L is not None and L["weightedPeak"] < 0.3 and 26.5 < L["tone"]["from"] < 27.5 and 31.5 < L["tone"]["to"] < 32.5


def test_flutter_fine_points_a100_to_a102():
    """A100: the thinning drooped at 200 Hz and missed crests; A101: slow wow read high on 10 s; A102: the speed error's uncertainty."""
    fast = F.analyse(raw(fm(10, depth_pct=0.1, rate=150.0)), ST.defaults())["channels"]["L"]
    assert fast["unweightedRms"] == pytest.approx(0.1 / math.sqrt(2), rel=0.04)                # -0.32 dB (7 %) low before
    assert fast["unweightedPeak"] == pytest.approx(0.1 * math.sin(0.95 * math.pi / 2), rel=0.04)
    slow = F.analyse(raw(fm(10, depth_pct=0.2, rate=0.556)), ST.defaults())["channels"]["L"]
    assert slow["unweightedPeak"] <= 0.2 * 1.03                                                 # 3.5-4.7 % high before
    assert slow["speedErrorTolPct"] is not None and 0 < slow["speedErrorTolPct"] < 0.02 and abs(slow["speedErrorPct"]) < 0.01
    assert ST.defaults()["wf"]["duration"] == 30.0


def test_the_rows_name_the_peak_statistic_and_the_flutter_band_in_use():
    """The rows named every peak "(2σ)" whatever Peak detector chose, and the flutter row "6 to 200 Hz" under the AES6 split."""
    from app.readings import readings_rows
    x = fm(12, depth_pct=0.1, rate=4.0)
    for name, key in F.PEAKS.items():
        r = F.analyse(raw(x), ST.validate_patch(ST.defaults(), {"wf": {"peak": name}}))
        rows = {row[0]: row[1] for row in readings_rows("wf", r)}
        assert r["peakHow"] == F.PEAK_WORDS[key]
        assert rows[f"Weighted, {F.PEAK_WORDS[key]}"] == F.pct_text(r["channels"]["L"]["weightedPeak"]) + " %"
        assert f"Unweighted, {F.PEAK_WORDS[key]}" in rows
        assert (("Weighted, peak (2σ)" in rows) is (key == "p95"))
    r = F.analyse(raw(fm(12, depth_pct=0.1, rate=150.0)), ST.validate_patch(ST.defaults(), {"wf": {"split": "Flutter to 100 Hz (AES6)"}}))
    rows = {row[0] for row in readings_rows("wf", r)}
    assert "Flutter, 6 to 100 Hz, RMS" in rows and "Flutter, 6 to 200 Hz, RMS" not in rows


def test_the_analyzers_check_predicts_the_reading_quoted_unweighted_too():
    """Quoted Unweighted, the check offered the weighted figure (0.258 % beside a 0.991 % headline at 0.5 Hz)."""
    for rate in (0.5, 20.0):
        x = fm(14, depth_pct=1.0, rate=rate)
        rw = E.Raw("wf", FS, {"L": x.astype(np.float32), "R": x.astype(np.float32)},
                   {"carrier": 3150.0, "input_range": 0, "overloaded": False, "plays": True, "rate": rate, "depth": 1.0})
        for std in ("Unweighted", "IEC/DIN"):
            r = F.analyse(rw, ST.validate_patch(ST.defaults(), {"wf": {"standard": std, "source": "The analyzer", "rate": rate, "depth": 1.0}}))
            chk = [c["text"] for c in r["checks"] if c["text"].startswith("The analyzer played")][0]
            said = float(chk.split("a check reads about ")[1].split(" %")[0])
            assert said == pytest.approx(r["channels"]["L"]["reading"], rel=0.02), (std, rate, chk)
            assert (" % unweighted as the " in chk) is (std == "Unweighted")


@pytest.mark.parametrize("seconds,short", [(4, True), (9, False)])
def test_a_run_stopped_early_says_so_and_has_no_verdict(seconds, short):
    """state2-5: a Stop kept the recording but the reading never said so, and was graded as a whole run. It is stopped
    ("cancelled", which withholds the verdict), says how much of the time asked was read, and names AES6's 5 s when the
    seconds counted fall short of it."""
    from app.controller import _cut_short
    r = raw(fm(seconds))
    r.meta.update(cancelled=True, asked=30.0)
    res = F.analyse(r, ST.defaults())
    assert res["stopped"] == "cancelled" and _cut_short(res)
    said = [c["text"] for c in res["checks"] if c["text"].startswith("Stopped early")]
    assert len(said) == 1 and f"{seconds:g} s of the 30 s asked were read" in said[0] and "no verdict" in said[0]
    assert ("AES6 asks for 5 s or more" in said[0]) == short
    whole = F.analyse(raw(fm(seconds)), ST.defaults())
    assert whole["stopped"] is None and not any(c["text"].startswith("Stopped") for c in whole["checks"])


QP = "Quasi-peak meter (IEC 60386 Method 2)"


def _demo(tmp_path, wf, realtime=False):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=realtime)
    c.new_project("Test")
    c.patch_settings({"analyzer": {"settle": 0.1}, "wf": wf})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    return c


@pytest.mark.parametrize("rate", [10.0, 20.0, 40.0, 100.0])
def test_the_quasi_peak_meter_reads_a_steady_sines_weighted_peak_at_every_rate(rate):
    """time2-7: a 10 ms low-pass ahead of the meter's charge added its own response to the weighting's: a steady sine
    read 4 dB low at 20 Hz and 16 dB low at 100 Hz, against the help's 'a sine reads its peak'."""
    s = ST.validate_patch(ST.defaults(), {"wf": {"peak": QP}})
    L = F.analyse(raw(fm(14, depth_pct=0.1, rate=rate)), s)["channels"]["L"]
    truth = 0.1 * 10 ** (float(F.weighting_db([rate])[0]) / 20)
    assert abs(20 * math.log10(L["weightedPeakQp"] / truth)) < 0.5, (rate, L["weightedPeakQp"], truth)
    assert L["reading"] == L["weightedPeakQp"]


def test_the_quasi_peak_headline_matches_the_analyzers_own_check_at_20_hz(tmp_path):
    """time2-7 through the demo: the analyzer's own tone swung +/-0.1 % at 20 Hz read 0.032 % beside its own check's
    0.0507 %."""
    c = _demo(tmp_path, {"source": "The analyzer", "duration": 10.0, "rate": 20.0, "depth": 0.1, "range": 6, "peak": QP})
    try:
        j = c.wait_job(c.run("wf")["id"], 300)
        assert j["state"] == "done"
        r = c.results("wf")["results"]
        chk = [k["text"] for k in r["checks"] if k["text"].startswith("The analyzer played")][0]
        said = float(chk.split("a check reads about ")[1].split(" %")[0])
        assert said == pytest.approx(0.0507, abs=0.0005)
        assert abs(20 * math.log10(r["channels"]["L"]["reading"] / said)) < 0.5, (r["summary"], chk)
    finally:
        c.shutdown()


def test_the_other_offered_test_tone_is_named():
    """time2-11: the two tones offered are 4.76 % and 5.00 % apart, so the 'above 5 %' check never named the mix-up."""
    for heard, chosen in ((3000.0, 3150.0), (3150.0, 3000.0)):
        s = ST.validate_patch(ST.defaults(), {"wf": {"carrier": chosen}})
        r = F.analyse(raw(fm(8, carrier=heard), carrier=chosen), s)
        said = [c for c in r["checks"] if "looks like" in c["text"]]
        assert len(said) == 2 and said[0]["level"] == "warn", r["checks"]
        assert f"looks like {heard:g} Hz, not the {chosen:g} Hz chosen" in said[0]["text"] and f"Set Carrier frequency to {heard:g} Hz." in said[0]["text"]
    slow = F.analyse(raw(fm(8, offset_pct=-2.0)), ST.defaults())                 # 2 % slow: a deck off speed, not the other tone
    assert not any("looks like" in c["text"] or "far off" in c["text"] for c in slow["checks"])
    far = F.analyse(raw(fm(8, offset_pct=-8.0)), ST.defaults())
    assert any("far off" in c["text"] for c in far["checks"]) and not any("looks like" in c["text"] for c in far["checks"])


def test_a_listen_stopped_through_the_demo_is_marked_stopped_with_no_verdict(tmp_path):
    """time2-12: Acquisition length 60 s, Stop after about 4 s: the run is kept stopped, says so, and has no verdict."""
    import time
    from app.controller import _cut_short
    c = _demo(tmp_path, {"source": "The analyzer", "duration": 60.0, "rate": 4.0, "depth": 0.1, "range": 6}, realtime=4)
    try:
        job = c.run("wf")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            j = c.job_info(job["id"])
            msg = str((j.get("step") or j.get("progress") or {}).get("message") or "")
            if j["state"] != "running" or any(f"Listening, {k} of" in msg for k in range(4, 61)):
                break
            time.sleep(0.02)
        c.cancel_job(job["id"])
        j = c.wait_job(job["id"], 60)
        assert j["state"] == "cancelled" and len(j["runIds"]) == 1
        env = c.results("wf")
        r = env["results"]
        assert r["stopped"] == "cancelled" and r["asked"] == 60.0 and _cut_short(r) and env.get("verdict") is None
        assert any(k["level"] == "warn" and k["text"].startswith("Stopped early") and "of the 60 s asked" in k["text"] for k in r["checks"])
    finally:
        c.shutdown()


def _swung(seconds, rate, depth_pct, phase, carrier=3150.0):
    """A tone whose frequency is carrier (1 + depth sin(2 pi rate t + phase)), whole blocks long, as the analyzer records it."""
    n = int(math.ceil(seconds * FS / F.BLOCK)) * F.BLOCK
    t = np.arange(n) / FS
    return math.sqrt(2) * 0.1 * np.sin(2 * np.pi * carrier * t - (carrier * depth_pct / 100.0) / rate * np.cos(2 * np.pi * rate * t + phase))


@pytest.mark.parametrize("rate", [0.5556, 4.0, 10.0, 96.0])
def test_the_highest_peak_of_a_pure_sine_is_its_peak(rate):
    """time2-8: the highest peak was read on the cropped stretch upsampled as if its ends met; they don't, and the copy
    rang there, up to 22 % over a sine's peak; and a slow sine, filtered on the mirrored record, read up to 9 % high at
    the mirror's turn until the named lines were fitted out first and put back through each band's gain. A pure swing of +/-0.1000 % reads 0.1000 % unweighted, and at 10 Hz the
    weighting's 0.0785 % weighted, wherever in its cycle the run starts."""
    for seconds in (10, 30):
        for phase in (0.0, 2.1, 4.2):
            L = F.analyse(raw(_swung(seconds, rate, 0.1, phase)), ST.defaults())["channels"]["L"]
            assert L["unweightedPeakMax"] == pytest.approx(0.1 * F.unweighted_gain(rate), rel=0.005), (seconds, phase)
            if rate == 10.0:
                assert L["weightedPeakMax"] == pytest.approx(0.0785, rel=0.005), (seconds, phase)


def _hissy(seconds, snr_db, seed, comps=()):
    """A 3150 Hz tone, its frequency swung by each (rate, depth %) in comps, with white hiss whose power in 20 Hz to
    20 kHz is snr_db under it."""
    t = np.arange(int(seconds * FS)) / FS
    ph = 2 * np.pi * 3150.0 * t
    for rate, depth in comps:
        ph = ph - (3150.0 * depth / 100.0) / rate * np.cos(2 * np.pi * rate * t)
    a = math.sqrt(2) * 0.1
    noise = np.random.default_rng(seed).normal(0.0, (a / math.sqrt(2)) * 10 ** (-snr_db / 20) * math.sqrt((FS / 2) / 19980.0), len(t))
    return a * np.sin(ph) + noise


def test_a_steady_tone_in_hiss_names_no_line_and_real_lines_still_stand():
    """time2-9: each bin was held to 4 times the whole 0.2-200 Hz span's median, though hiss reads as speed noise rising
    with frequency and thousands of bins are searched: a steady tone 30 to 50 dB over white hiss had a line named near
    190-199 Hz on every run. Each is now held to its own floor, as far over it as one false line in a thousand
    measurements (two inputs read) calls for over the bins searched (ruling 4)."""
    # the clearance for N bins of the flat-top spectrum (3.77 bins to one independent): Rayleigh noise exceeds x times
    # its median with probability 2^(-x^2)
    for n in (5800, 23200):
        assert F.line_clear(n) == pytest.approx(math.sqrt(math.log2(n / 3.77 / 5e-4)), rel=1e-9)     # 2000 channels: two to a measurement
    assert 4.5 < F.line_clear(5800) < 4.7 and 4.8 < F.line_clear(23200) < 5.0
    assert F.line_clear(5800, 10 ** 6) == pytest.approx(F.line_clear(5800), rel=0.01)       # an exact floor: the same
    assert F.line_clear(5800, 200) > F.line_clear(5800) and F.line_clear(5800, 29) > 2.5 * F.line_clear(5800)
    for snr in (30, 40, 50):
        for seed in range(20):
            L = F.analyse(raw(_hissy(30, snr, seed)), ST.defaults())["channels"]["L"]
            assert L["lines"] == [], (snr, seed, L["lines"])
    L = F.analyse(raw(_hissy(30, 40, 7, ((0.556, 0.01), (30.0, 0.005)))), ST.defaults())["channels"]["L"]
    got = {round(x["hz"], 1): x["pct"] for x in L["lines"]}
    assert set(got) == {0.6, 30.0}, L["lines"]
    assert got[0.6] == pytest.approx(0.01, rel=0.02) and got[30.0] == pytest.approx(0.005, rel=0.02)


@pytest.mark.parametrize("seconds", [7, 10, 30])
def test_a_platters_once_a_turn_wow_is_wow_not_drift(seconds):
    """time2-10: a pure 0.5556 Hz wow (33 1/3 rpm) of +/-0.1 % and no drift read 0.007-0.03 % of drift and its wow up to
    24 % low on short runs: the straight-line fit took in part of a partial turn, and the line's leakage crossed the
    brick wall at 0.5 Hz into the drift band. The line is fitted out with the drift first and its power counted in the
    band that holds it."""
    for deg in range(0, 360, 60):
        L = F.analyse(raw(_swung(seconds, 0.5556, 0.1, math.radians(deg))), ST.defaults())["channels"]["L"]
        assert L["driftRms"] < 0.002 and abs(L["driftPct"]) < 0.002, (deg, L["driftRms"], L["driftPct"])
        assert L["wowRms"] == pytest.approx(0.1 / math.sqrt(2), rel=0.01), (deg, L["wowRms"])
