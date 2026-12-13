"""Level & distortion through every window: the tone's offset, its leakage, low tones and leaky windows (the 18 Nov
audit's "tones" findings)."""
import math

import numpy as np
import pytest

from app import engine as E
from app import readings
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS = 48000


def make_qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


def cfg(**groups):
    s = ST.defaults()
    for g, kv in groups.items():
        s = ST.validate_patch(s, {g: kv})
    return s


def run(qa, s):
    raw = E.ACQUIRE["thd"](E.Ctx(qa, s))
    return raw, E.ANALYSE["thd"](raw, s)


@pytest.mark.parametrize("w", ["rect", "hamming", "hann", "flattop", "bartlett", "blackmanharris", "kaiser5", "kaiser14", "equiripple"])
def test_the_tones_offset_is_read_from_the_windows_own_shape(w):
    """The log-parabola read a tone 0.353 bin off as 0.189 through Rectangle and 0.456 through Flat top; the window's
    own shape reads it to a ten-thousandth of a bin, and a bin-centred tone in noise through Rectangle as on its bin."""
    for n in (65536, 65535):                       # an odd length too: its spectrum has the even one's bins
        for f in (997.3, 1000.0, 20.5):
            true = f * n / FS - round(f * n / FS)
            x = np.sin(2 * np.pi * f * np.arange(n) / FS + 0.7)
            s = M.spectrum(x, FS, w)
            k = int(round(f * n / FS))
            k = k - 1 + int(np.argmax(s.amp[k - 1:k + 2]))
            assert M.tone_offset(s.amp, k, w, s.nfft) == pytest.approx(true + round(f * n / FS) - k, abs=1e-4)
    # the length is the caller's to give: the bins can't tell 65,535 from 65,534, and a default of 2 (len - 1) was
    # one short at every odd length
    with pytest.raises(TypeError):
        M.tone_offset(s.amp, k, w)
    n = 65536
    rng = np.random.default_rng(3)
    k = 1361
    x = np.sin(2 * np.pi * k * np.arange(n) / n + 0.4) + 1e-5 * rng.standard_normal(n)
    assert abs(M.tone_offset(M.spectrum(x, FS, w).amp, k, w, n)) < 1e-3


def test_rectangle_reads_the_analyzers_own_tone_as_hann_does():
    """Rectangle on the analyzer's bin-centred tone: the parabola through two bins of noise gave the tone an offset,
    the leakage model took off leakage that wasn't there, and SNR read 294 dB, the noise -300 dBV."""
    s = cfg(thd={"level": -6.0, "fft": 65536, "range": 0, "xtalk": "Off"})
    for seed in (2, 3, 4, 5):
        for a3 in (0.0, 2e-4):
            raw, r = run(make_qa(seed=seed, distortion=(0.0, a3)), s)
            rr = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Rectangle"}}))
            a, b = r["channels"]["L"], rr["channels"]["L"]
            assert b["snr"] == pytest.approx(a["snr"], abs=0.3) and b["thdn"] == pytest.approx(a["thdn"], abs=0.3)
            assert b["noiseLevel"] == pytest.approx(a["noiseLevel"], abs=0.3)
            assert b["noiseWindow"] == "Rectangle"


def _outside(seed):
    qa = make_qa(seed=seed, hum=[(997.3, 0.5), (3 * 997.3, 0.5e-4)])          # 997.3 Hz from outside, H3 -80 dBc
    s = cfg(thd={"wave": "Off: listen only", "fft": 65536, "range": 0, "xtalk": "Off", "fund": "Strongest peak"})
    return run(qa, s)[0], s


@pytest.mark.parametrize("win", ["Rectangle", "Hamming"])
def test_a_tone_between_bins_through_rectangle_or_hamming_is_read_through_hann(win):
    """Read the tone by Window, an outside tone between bins: Rectangle read THD+N -34 dB and Hamming -57.5 for a true
    -80 (their sidelobes fall too slowly for the leakage to be taken off). Every reading but the spectrum is taken
    through Hann from the same blocks, and a check says so."""
    raw, s = _outside(1)
    hann = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Window"}}))["channels"]["L"]
    r = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": win, "fit": "Window"}}))
    L = r["channels"]["L"]
    assert L["thdn"] == pytest.approx(-80.0, abs=0.2) and L["thd"] == pytest.approx(-80.0, abs=0.2)
    assert L["snr"] == pytest.approx(hann["snr"], abs=0.1) and L["noiseWindow"] == "Hann" and r["window"] == win
    assert any(win in c["text"] and "taken through Hann" in c["text"] for c in r["checks"])
    res = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": win, "fit": "Resample"}}))["channels"]["L"]
    assert res["noiseWindow"] == win and res["thdn"] == pytest.approx(-80.0, abs=0.2)          # resampled onto a bin: its own window


def test_flat_top_between_bins_says_less_rather_than_an_snr_11_db_low():
    """Flat top, the tone between bins: its leakage (-92 dBc) stood over the SNR's noise (-110.7 dBc) and the SNR read
    99.3 dB, with no check. It now reads nothing, and a check says why; THD+N, which the leakage is well under, stands."""
    raw, s = _outside(2)
    r = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Flat top", "fit": "Window"}}))
    L = r["channels"]["L"]
    assert L["snr"] is None and L["leakageOver"] and L["thdn"] == pytest.approx(-80.0, abs=0.2)
    assert L["made"] is None
    assert any("stands too far over what is left" in c["text"] and "SNR" in c["text"] for c in r["checks"])


def test_the_residual_isnt_floored_bin_by_bin_where_the_leakage_is_taken_off():
    """Taken off bin by bin and floored at zero, a tone's leakage left a residual that grew with the leakage: Kaiser 5
    on a bin read THD+N up to 1.2 dB high, Kaiser 7 0.7 dB."""
    n = 32768
    f = round(1000 * n / FS) * FS / n
    t = np.arange(n) / FS
    for seed in range(1, 6):
        rng = np.random.default_rng(seed)
        x = (np.sqrt(2) * np.sin(2 * np.pi * f * t + 0.3 + seed) + np.sqrt(2) * 10 ** (-110 / 20) * np.sin(2 * np.pi * 3 * f * t)
             + 2e-6 * rng.standard_normal(n))
        hann = M.analyse_tone(x, FS, f, window_name="hann").thdn_db
        for w in ("kaiser5", "kaiser7"):
            assert M.analyse_tone(x, FS, f, window_name=w).thdn_db == pytest.approx(hann, abs=0.2), (w, seed)


def test_bartlett_reads_thd_and_the_harmonics_through_hann():
    """Bartlett's skirt falls 12 dB an octave: at H2 of a 20 Hz tone it stood at -60 dBc and read as H2 (THD -61.3 dB for
    a true -82.5). THD and the harmonics are read through Hann as THD+N already was, and the check says so."""
    for freq, fft in ((20.0, 65536), (40.0, 16384)):
        s = cfg(thd={"level": -6.0, "fft": fft, "range": 0, "xtalk": "Off", "freq": freq})
        raw, r = run(make_qa(seed=2, distortion=(2e-4, 2e-4)), s)
        b = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Bartlett"}}))
        hann, L = r["channels"]["L"], b["channels"]["L"]
        assert L["thd"] == pytest.approx(hann["thd"], abs=0.1)
        assert {h["n"]: h["dbc"] for h in L["harmonics"][:2]} == {h["n"]: h["dbc"] for h in hann["harmonics"][:2]}
        assert any("Bartlett" in c["text"] and "THD, the harmonics" in c["text"] for c in b["checks"])


def test_a_tone_too_few_bins_up_reads_no_thd_thdn_or_snr_and_says_why():
    """20 Hz in an 8k FFT (played at 17.58 Hz, bin 3): H2's lobe overlaps the fundamental's. THD showed a dash with 'no
    harmonic above the noise' for a true -62.5 dB, the SNR counted H2 as noise (68.3 dB for about 110), made-of said
    100 % noise and the ±17.6 Hz notch took in H2. All read nothing, the tile and a check say why."""
    s = cfg(thd={"level": -6.0, "fft": 8192, "range": 0, "xtalk": "Off", "freq": 20.0})
    raw, r = run(make_qa(seed=2, distortion=(2e-3, 2e-3)), s)
    L = r["channels"]["L"]
    assert L["harmonicsUnread"] and L["thd"] is None and L["thdn"] is None and L["snr"] is None and L["made"] is None
    assert L["sinad"] is None and L["noiseLevel"] is None and L["thdnLevel"] is None
    assert any("so few FFT bins up" in c["text"] and "larger FFT" in c["text"] for c in r["checks"])
    big = run(make_qa(seed=2, distortion=(2e-3, 2e-3)), cfg(thd={"level": -6.0, "fft": 65536, "range": 0, "xtalk": "Off", "freq": 20.0}))[1]
    assert not big["channels"]["L"]["harmonicsUnread"] and big["channels"]["L"]["thd"] == pytest.approx(-62.5, abs=0.5)


def test_the_notch_stops_short_of_h2():
    """An 11 Hz tone read from 10 Hz: the ±10 Hz notch reached 21 Hz and took in most of H2's lobe at 22 Hz, so THD+N read
    the H2 of -60 dBc as -64 dB. The notch now stops short of H2's lobe."""
    n = 65536
    k = round(11.0 * n / FS)
    f = k * FS / n
    t = np.arange(n) / FS
    x = np.sin(2 * np.pi * f * t) + 1e-3 * np.sin(2 * np.pi * 2 * f * t) + 1e-7 * np.random.default_rng(1).standard_normal(n)
    r = M.analyse_tone(x, FS, f, lo=10.0, hi=20000.0)
    assert r.thdn_db == pytest.approx(-60.0, abs=0.1) and r.thd_db == pytest.approx(-60.0, abs=0.1)
    assert f + r.notch_hz < 2 * f - 2 * FS / n


def _live_raw(x, fft, starts, meas):
    blocks = np.stack([x[s:s + fft] for s in starts]).astype(np.float64)
    meta = {"live": True, "tone": meas == "thd", "f": round(1000 * fft / FS) * FS / fft, "dbv": -3.0, "channels": "L", "fft": fft,
            "avg": len(starts), "exact": False, "drive": None, "load_ohms": 0, "ext_db": [0, 0], "input_range": 0, "output_range": 8,
            "overloaded": False, "block_starts": list(starts), "block_segments": [0] * len(starts)}
    return E.Raw(meas, FS, {"L": blocks, "R": blocks.copy()}, meta)


def test_live_blocks_that_overlap_count_as_the_averages_they_are_worth(monkeypatch):
    """Live mode's Faster hop overlaps the blocks 87.5 %: 8 of them are worth about 2 independent averages. Only the
    resampled path said so; the analyzer's own tone and Noise & hum took 8, so 17 % of absent harmonics read as figures
    (for a stated 1 %) and the noise density read 0.5 dB low at 128k."""
    fft, hop = 16384, 2048
    starts = [i * hop for i in range(8)]
    rng = np.random.default_rng(4)
    n = hop * 7 + fft
    f0 = round(1000 * fft / FS) * FS / fft
    x = 0.7 * math.sqrt(2) * np.sin(2 * np.pi * f0 * np.arange(n) / FS) + rng.normal(0, 1e-6, n)
    seen = []
    real = M.analyse_tone_spectrum
    monkeypatch.setattr(M, "analyse_tone_spectrum", lambda sp, *a, **k: (seen.append(sp.averages), real(sp, *a, **k))[1])
    E.analyse_thd(_live_raw(x, fft, starts, "thd"), ST.validate_patch(ST.defaults(), {"thd": {"fft": fft, "avg": 8, "xtalk": "Off"}}))
    assert seen and set(seen) == {2}
    monkeypatch.setattr(M, "analyse_tone_spectrum", real)
    dens, fft, hop = 20e-9, 131072, 16384
    starts = [i * hop for i in range(8)]
    got = []
    for seed in range(4):
        xn = np.random.default_rng(seed).normal(0, dens * math.sqrt(FS / 2), hop * 7 + fft)
        r = E.analyse_noise(_live_raw(xn, fft, starts, "noise"), ST.validate_patch(ST.defaults(), {"noise": {"fft": fft, "avg": 8}}))
        got.append(r["channels"]["L"]["density"]["at"]["1000"])
    assert 20 * math.log10(np.mean(got) / 20.0) == pytest.approx(0.0, abs=0.25)        # it read -0.67 dB on these


def _hum_raw(fft, mains, avg=16, seed=None):
    rng = np.random.default_rng(fft if seed is None else seed)
    n = fft * avg
    t = np.arange(n) / FS
    x = rng.normal(0, 20e-9 * math.sqrt(FS / 2), n)
    for f, v in ((mains, 10e-6), (2 * mains, 3e-6), (3 * mains, 5e-6)):
        x += v * math.sqrt(2) * np.sin(2 * np.pi * f * t + 0.3)
    blocks = x.reshape(avg, fft)
    return E.Raw("noise", FS, {"L": blocks, "R": blocks.copy()}, {"input_range": 0, "overloaded": False,
                 "block_starts": [i * fft for i in range(avg)], "block_segments": [0] * avg})


@pytest.mark.parametrize("mains", [60.0, 50.0])
def test_hum_too_coarse_to_read_the_multiples_apart_says_so(mains):
    """FFT 4096 at 48 kHz (11.7 Hz bins): a line searched within 29 Hz of a multiple, with its lobe, reaches the next
    multiple's. The 180 Hz line's skirt was read again as a 240 Hz line that isn't there, the 60 Hz line went missing,
    hum read 5 dB low and hiss 11 dB high. Nothing is said about hum there now; 8192 reads it right."""
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 4096, "avg": 16, "mains": int(mains)}})
    L = E.analyse_noise(_hum_raw(4096, mains), s)["channels"]["L"]
    assert L["humCoarse"] and L["hum"] is None and L["humLines"] == [] and L["biggestLine"] is None and L["humKind"] is None
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 8192, "avg": 16, "mains": int(mains)}})
    L = E.analyse_noise(_hum_raw(8192, mains), s)["channels"]["L"]
    # (the mains is read from the line now, between the bins: within a thousandth of a 5.9 Hz bin)
    assert not L["humCoarse"] and L["biggestLine"]["hz"] == pytest.approx(mains, abs=0.005) and L["biggestLine"]["dbv"] == pytest.approx(-100.0, abs=0.1)
    assert L["hum"] == pytest.approx(-98.73, abs=0.1) and L["hiss"] == pytest.approx(-110.97, abs=0.1)
    assert [l["n"] for l in L["humLines"]] == [1, 2, 3] and L["humKind"]["name"] == "the mains frequency itself"


def _clipped_raw(f0_hz=1000.0, fft=65536, h=None):
    k = round(f0_hz * fft / FS)
    f0 = k * FS / fft
    t = np.arange(fft) / FS
    if h is None:
        x = 0.8 * np.tanh(1.5 * np.sin(2 * np.pi * f0 * t))
    else:
        x = 0.5 * np.sin(2 * np.pi * f0 * t) + sum(0.5 * 10 ** (v / 20) * np.sin(2 * np.pi * n * f0 * t) for n, v in h)
    x = x + np.random.default_rng(1).normal(0, 1e-6, fft)
    return E.Raw("thd", FS, {"L": x[None, :], "R": x[None, :]}, {"tone": True, "f": f0, "dbv": -3.0, "channels": "L", "fft": fft, "avg": 1,
                 "exact": False, "drive": None, "load_ohms": 0, "ext_db": [0, 0], "input_range": 6, "output_range": 8, "overloaded": False,
                 "block_starts": [0]})


def test_the_harmonic_group_is_its_own_range_whatever_thd_counts():
    """Maximum harmonic order H5, group H7 to H11: the group read nothing ('below the noise') while H7 stood at -50 dBc."""
    raw = _clipped_raw()
    for harm in ("H5", "H10"):
        L = E.analyse_thd(raw, ST.validate_patch(ST.defaults(), {"thd": {"xtalk": "Off", "fft": 65536, "harm": harm, "hFrom": 7, "hTo": 11}}))["channels"]["L"]
        hs = {x["n"]: x["dbc"] for x in L["harmonics"]}
        own = 10 * math.log10(sum(10 ** (hs[n] / 10) for n in range(7, 12) if hs.get(n) is not None))
        assert L["thdGroup"] == pytest.approx(own, abs=0.05)


@pytest.mark.parametrize("harm", ["Band", "H5", "H10"])
def test_even_and_odd_add_up_to_thd_whatever_it_counts(harm):
    """A 7 kHz tone, H2 -63 dBc (14 kHz) and H3 -72 dBc (21 kHz), Maximum harmonic order Band: THD counted H2 alone (-63.0)
    while even and odd ran to H20 and half the rate (-63.0 and -72.0): they added up to -62.5, not THD."""
    raw = _clipped_raw(7000.0, h=[(2, -63.0), (3, -72.0)])
    L = E.analyse_thd(raw, ST.validate_patch(ST.defaults(), {"thd": {"xtalk": "Off", "fft": 65536, "harm": harm}}))["channels"]["L"]
    parts = [v for v in (L["thdEven"], L["thdOdd"]) if v is not None]
    assert 10 * math.log10(sum(10 ** (v / 10) for v in parts)) == pytest.approx(L["thd"], abs=0.01)
    if harm == "Band":
        assert L["thd"] == pytest.approx(-63.0, abs=0.05) and L["thdOdd"] is None


def test_the_residual_levels_dont_move_with_what_the_ratios_are_against():
    """A hard-clipped sine: thdnLevel read -20.141 dBV against the fundamental and -20.471 against the whole signal, on
    the same recording; the residual's level is -20.141 either way (summed outside a 10 Hz notch by hand)."""
    fft = 32768
    f0 = round(1000 * fft / FS) * FS / fft
    t = np.arange(fft) / FS
    x = np.clip(np.sin(2 * np.pi * f0 * t), -0.4, 0.4) + np.random.default_rng(1).normal(0, 1e-6, fft)
    raw = E.Raw("thd", FS, {"L": x[None, :], "R": x[None, :]}, {"tone": True, "f": f0, "dbv": -3.0, "channels": "L", "fft": fft,
                 "avg": 1, "exact": False, "drive": None, "load_ohms": 0, "ext_db": [0, 0], "input_range": 6, "output_range": 8,
                 "overloaded": False, "block_starts": [0]})
    sp = M.spectrum(x, FS, "hann")
    band = (sp.f >= 20) & (sp.f <= 20000) & (np.abs(sp.f - f0) > 10.0)
    truth = 10 * math.log10(sp.pwr[band].sum())
    for ref in ("Fundamental (IEEE)", "Whole signal (IEC, AP)"):
        L = E.analyse_thd(raw, ST.validate_patch(ST.defaults(), {"thd": {"thdRef": ref, "xtalk": "Off", "fft": fft}}))["channels"]["L"]
        assert L["thdnLevel"] == pytest.approx(truth, abs=0.01), ref
        assert L["thdLevel"] == pytest.approx(-20.174, abs=0.01) and L["noiseLevel"] is not None


def test_a_perfect_sine_reads_level_both_peaks_and_crest_true_off_whole_cycles():
    """The block's mean over a part cycle isn't the DC: taking it off shifted a pure 20.3 Hz sine, the peaks read
    0.17 dB apart and the crest 3.13 dB. And under 16 samples a cycle the two peaks were the samples (+-0.707 V for a 1 V
    12 kHz sine whose samples straddle its crests)."""
    for f, fft in ((20.3, 32768), (35.7, 32768), (20.3, 131072)):
        x = 0.5 * math.sqrt(2) * np.sin(2 * np.pi * f * np.arange(fft) / FS)
        w = E._wideband(x, f, FS)
        assert w["asym"] == pytest.approx(0.0, abs=0.01) and w["crest"] == pytest.approx(3.01, abs=0.005)
        assert w["rmsWide"] == pytest.approx(-6.021, abs=0.003) and w["peakPos"] == pytest.approx(0.7071, abs=1e-4)
    x = np.sin(2 * np.pi * 12000.0 * np.arange(32768) / FS + math.pi / 4)
    w = E._wideband(x, 12000.0, FS)
    assert w["peakPos"] == pytest.approx(1.0, abs=1e-3) and w["peakNeg"] == pytest.approx(-1.0, abs=1e-3)
    # an outside tone, listening only: its frequency, found by resampling, is used as the analyzer's own is
    raw, r = run(make_qa(seed=1, hum=[(20.3, 0.5)]), cfg(thd={"wave": "Off: listen only", "fft": 32768, "range": 0, "xtalk": "Off",
                                                               "fund": "Strongest peak"}))
    L = r["channels"]["L"]
    assert L["asym"] == pytest.approx(0.0, abs=0.01) and L["crest"] == pytest.approx(3.01, abs=0.01) and L["rmsWide"] == pytest.approx(-6.021, abs=0.005)


@pytest.mark.parametrize("fm", [60.0, 59.95, 50.03])
def test_the_mains_frequency_has_no_bias_from_its_own_multiples(fm):
    """Exactly 60 Hz hum with its 2nd and 3rd multiples on one 32k block read 59.9868 Hz ('59.99') every time: the
    untapered search was pulled by the other multiples' skirts and the line's mirror image."""
    fft = 32768
    t = np.arange(fft) / FS
    x = np.random.default_rng(1).normal(0, 2e-9 * math.sqrt(FS / 2), fft)
    for m, v in ((1, 10e-6), (2, 3e-6), (3, 5e-6)):
        x += v * math.sqrt(2) * np.sin(2 * np.pi * m * fm * t + 0.3 * m)
    raw = E.Raw("noise", FS, {"L": x[None, :], "R": x[None, :].copy()}, {"input_range": 0, "overloaded": False,
                 "block_starts": [0], "block_segments": [0]})
    r = E.analyse_noise(raw, ST.validate_patch(ST.defaults(), {"noise": {"fft": fft, "avg": 1, "mains": 50 if fm < 55 else 60}}))
    assert r["mainsHz"] == pytest.approx(fm, abs=0.002)


def _outside_at(f, seed=1):
    qa = make_qa(seed=seed, hum=[(f, 0.5), (3 * f, 0.5e-4)])                    # from outside, between bins, H3 -80 dBc
    s = cfg(thd={"wave": "Off: listen only", "fft": 65536, "range": 0, "xtalk": "Off", "fund": "Strongest peak"})
    return run(qa, s)[0], s


def test_hann_reads_a_low_outside_tone_where_its_leakage_model_is_good_and_the_check_names_what_reads_the_rest():
    """One bound for every window (the leakage taken off at most what it leaves) had Hann's THD+N read nothing for a
    31.3 Hz tone it reads to 0.01 dB (H3 -80 dBc, the leakage 2.4 times the residual) and its SNR nothing at 20.5 Hz,
    read within 0.1 dB (the leakage 4 times the noise). Hann's skirt is a curve its model follows closely; its SNR at
    31.3 Hz, the leakage 3000 times the noise, still reads nothing (it read 0.5 dB out). The check named Round to the
    FFT, which can't put an outside tone on a bin, and Hann, the window already chosen."""
    raw, s = _outside_at(31.3)
    ref = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Resample"}}))["channels"]["L"]
    r = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Window"}}))
    L = r["channels"]["L"]
    assert L["thdn"] == pytest.approx(ref["thdn"], abs=0.05) and L["thdn"] == pytest.approx(-80.0, abs=0.1)
    assert L["snr"] is None and L["leakageOver"]
    text = [c["text"] for c in r["checks"] if "stands too far over" in c["text"]]
    assert len(text) == 1 and "so SNR read nothing" in text[0]
    assert text[0].endswith("Read the tone by Resample reads them.") and "Equiripple" not in text[0]
    assert "Round to FFT bin" not in text[0] and "Hann window" not in text[0]
    raw, s = _outside_at(20.5)
    ref = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Resample"}}))["channels"]["L"]
    L = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Window"}}))["channels"]["L"]
    assert L["snr"] == pytest.approx(ref["snr"], abs=0.2) and not L["leakageOver"]


def test_blackman_harris_says_less_where_its_leakage_model_is_out():
    """Blackman-Harris's sidelobes are tiny but hard to fit: a 31.3 Hz tone between bins with its leakage at about
    the noise's level read SNR 2.4 dB out in one of four. Its SNR reads nothing there; THD+N, which the leakage is far
    under, stands."""
    raw, s = _outside_at(31.3)
    L = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Blackman-Harris", "fit": "Window"}}))["channels"]["L"]
    assert L["snr"] is None and L["leakageOver"] and L["thdn"] == pytest.approx(-80.0, abs=0.1)
    assert M.leak_trust("hann") > 1 > M.leak_trust("blackmanharris")


def _outside_8192(f, seed, h3=0.5e-4, wiring=None):
    fake = FakeAnalyzer(wiring=wiring or {"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed, hum=[(f, 0.5)] + ([(3 * f, h3)] if h3 else []))
    qa = QA403(fake, settle_s=0.0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = cfg(thd={"wave": "Off: listen only", "fft": 8192, "range": 0, "xtalk": "Off", "fund": "Strongest peak"})
    return run(qa, s)[0], s


@pytest.mark.parametrize("f,seed,h3", [(29.88, 1, 0.5e-4), (31.29, 1, 0.5e-4), (31.29, 2, 0.5e-4), (36.91, 1, 0.5e-4),
                                       (43.36, 1, 0.5e-4), (42.58, 2, 0.0), (46.95, 3, 0.5e-4)])
def test_hann_says_less_where_its_leakage_model_walked_off_or_cant_be_checked(f, seed, h3):
    """An outside tone a few bins up at 8192 points (H3 -80 dBc, or none), read by Window through Hann: its harmonics'
    lobes leave only far bins to fit the leakage model to, and the fit walked off (the model twice or half the bins it
    was fitted to) or, with too few bins to tell, went unseen. What it left read THD+N 25 to 59 dB high, THD 51 dB high
    and SNR 37 dB low, while the bound of ten times what it leaves passed on the model's own error, and a check said
    THD+N read nothing while it read, and that harmonics fell above the band (H10 of 31 Hz is at 313 Hz). Every figure
    shown now stands within 1 dB of Resample's on the same record, or reads nothing and the check says why."""
    raw, s = _outside_8192(f, seed, h3)
    ref = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Resample"}}))["channels"]["L"]
    r = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Window"}}))
    L = r["channels"]["L"]
    for k in ("thdn", "snr", "thd"):
        if L[k] is not None:
            assert L[k] == pytest.approx(ref[k], abs=1.0), k
    assert not any("THD reads above THD+N" in c["text"] for c in r["checks"])
    if L["thdn"] is None and not L["harmonicsUnread"]:
        assert L["leakageOver"]
        text = [c["text"] for c in r["checks"] if c["text"].startswith("The tone's leakage through Hann")]
        assert len(text) == 1 and "THD+N and SNR read nothing" in text[0] and "Equiripple" not in text[0]


def test_a_walked_off_leakage_model_is_named_as_such_and_its_harmonics_stand_clear_of_its_error():
    raw, s = _outside_8192(31.29, 1)
    r = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Hann", "fit": "Window"}}))
    L = r["channels"]["L"]
    assert L["thdn"] is None and L["snr"] is None and L["leakageOver"]
    assert L["thd"] is None or L["thd"] < -79                         # H3 -80 dBc: no harmonic read out of the model's error
    text = [c["text"] for c in r["checks"] if c["text"].startswith("The tone's leakage through Hann")]
    assert len(text) == 1 and "missed the bins it was fitted to" in text[0]
    assert text[0].endswith("Read the tone by Resample reads them.")
    sp = M.spectrum(raw.arrays["L"][0].astype(float), FS, "hann")
    t = M.analyse_tone_spectrum(sp, 31.29, max_harmonic=10)
    assert t.leakage_misfit is not None and abs(t.leakage_misfit) > M.LEAK_MISFIT and t.leakage_over


def test_the_leakage_check_names_the_channel_whose_reading_it_took_away():
    """With the tone on the left input only, the check said "so SNR read nothing" of both inputs; the right input's
    SNR (of its noise) still read. It names the left."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±"}, seed=1, hum=[(31.3, 0.5), (93.9, 0.5e-4)])
    qa = QA403(fake, settle_s=0.0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = cfg(thd={"wave": "Off: listen only", "fft": 65536, "range": 0, "xtalk": "Off", "fund": "Strongest peak", "win": "Hann", "fit": "Window"})
    r = run(qa, s)[1]
    C = r["channels"]
    assert C["L"]["leakageOver"] and C["L"]["snr"] is None and not C["R"]["leakageOver"]
    text = [c["text"] for c in r["checks"] if c["text"].startswith("The tone's leakage through Hann")]
    assert len(text) == 1 and "so the left input's SNR read nothing" in text[0]


def _outside_raw(fft, f0, v_rms, harmonics=(), lines=(), floor_dbv=-116.7, seed=3):
    """An outside tone (listen only) of v_rms at f0 with harmonics [(order, dBc)] and lines [(Hz, V rms, phase)], white
    noise at floor_dbv over 20 Hz to 20 kHz, the same signal on both inputs, each with its own noise."""
    rng = np.random.default_rng(seed)
    t = np.arange(fft) / FS
    x = v_rms * math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3)
    for h, dbc in harmonics:
        x = x + v_rms * 10 ** (dbc / 20) * math.sqrt(2) * np.sin(2 * np.pi * h * f0 * t + 0.3 * h + 0.5)
    for f, v, ph in lines:
        x = x + v * math.sqrt(2) * np.sin(2 * np.pi * f * t + ph)
    sd = 10 ** (floor_dbv / 20) * math.sqrt((FS / 2) / 19980.0)
    L, R = ((x + rng.normal(0.0, sd, fft))[None, :].astype(np.float32) for _ in range(2))
    meta = {"tone": False, "f": None, "dbv": None, "channels": None, "fft": fft, "avg": 1, "out_wiring": "balanced",
            "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6,
            "output_range": None, "overloaded": False, "block_starts": [0]}
    return E.Raw("thd", FS, {"L": L, "R": R}, meta)


@pytest.mark.parametrize("fft", [32768, 131072])
@pytest.mark.parametrize("win", ["Hann", "Blackman-Harris", "Kaiser 14"])
def test_a_notch_widened_for_a_tone_between_bins_is_named_with_thdn(win, fft):
    """A 1000.3 Hz tone read by Window, with sidebands at -60 dBc each side (THD+N truly -57.0 dB): the notch was
    widened to a quarter octave (±189 Hz) whenever the model's DC bin stood over the floor, and wherever the leakage
    does stand ten times over the noise, while the result said '±10 Hz (QA40x)'. THD+N read -117 dB, the sidebands
    inside. Now the notch is widened only over the run of bins either side of the tone, and wherever it is wider than
    stated, its width is in the channel (notchHz) and a check says what it leaves out."""
    s = cfg(thd={"wave": "Off: listen only", "fft": fft, "fund": "Strongest peak", "fit": "Window", "xtalk": "Off", "win": win})
    for lvl in (0.0, -20.0, -40.0):
        v = 10 ** (lvl / 20)
        truth = 10 * math.log10(2e-6 + 10 ** (-11.67) / v ** 2)
        for off in (60.0, 120.0):
            raw = _outside_raw(fft, 1000.3, v, lines=[(1000.3 - off, 1e-3 * v, 1.0), (1000.3 + off, 1e-3 * v, 2.0)])
            r = E.analyse_thd(raw, s)
            L = r["channels"]["L"]
            assert L["notchHz"] is not None and r["notchNominalHz"] == pytest.approx(E.notch_hz(FS, fft, ST.WINDOW_KEYS[win]), abs=1e-3)
            said = [c["text"] for c in r["checks"] if "so THD+N's notch was widened to there" in c["text"]]
            if L["thdn"] is None:
                continue
            if abs(L["thdn"] - truth) <= 0.2:
                continue
            assert L["notchHz"] >= off - 1, (lvl, off, L["notchHz"], L["thdn"])
            assert len(said) == 1 and f"±{L['notchHz']:.3g} Hz" in said[0] and "Read the tone by Resample keeps it at" in said[0]
            row = [x for x in readings.readings_rows("thd", r, s["thd"]) if x[0] == "THD+N notch, either side"]
            assert row and row[0][1] == f"{L['notchHz']:.1f} Hz"
            if L["notchHz"] <= r["notchNominalHz"] * 1.001:
                assert not said


@pytest.mark.parametrize("fft", [8192, 32768, 131072])
def test_window_reads_the_harmonics_skirts_as_distortion_and_the_fundamental_off_the_bin(fft):
    """A 1003.7 Hz tone from outside with H2 -20 and H3 -26 dBc, noise -116.7 dBV (SNR 110.7 dB), read by Window
    through Hann: each harmonic between bins left its own skirt, read as noise (SNR 53 dB, the noise -59 dBV, no word),
    and the fundamental was the bin's centre (1001.953 Hz at 8k, the harmonics at 2003.9 and 3005.9 Hz). The skirts
    are taken off as the fundamental's leakage is (or SNR reads nothing and the check says why), and the frequency is
    the model's refined one (within the fit's own scatter, 0.005 bin)."""
    raw = _outside_raw(fft, 1003.7, 0.5, harmonics=[(2, -20.0), (3, -26.0)])
    s = cfg(thd={"wave": "Off: listen only", "fft": fft, "fund": "Strongest peak", "fit": "Window", "xtalk": "Off", "win": "Hann"})
    r = E.analyse_thd(raw, s)
    L = r["channels"]["L"]
    tol = max(0.01, 0.005 * FS / fft)
    assert r["fundamentalHz"] == pytest.approx(1003.7, abs=tol)
    hz = {h["n"]: h["hz"] for h in L["harmonics"]}
    assert hz[2] == pytest.approx(2007.4, abs=2 * tol) and hz[3] == pytest.approx(3011.1, abs=3 * tol)
    if L["snr"] is not None:
        assert L["snr"] == pytest.approx(110.7, abs=1.0)
    else:
        assert L["leakageOver"]
        assert any(c["text"].startswith("The tone's leakage through Hann") and "SNR read nothing" in c["text"] for c in r["checks"])
    assert L["thdn"] == pytest.approx(-19.03, abs=0.05)


@pytest.mark.parametrize("f0", [1000.3, 1003.7, 101.7, 5017.3])
@pytest.mark.parametrize("win", ["Hann", "Kaiser 14", "Rectangle", "Equiripple"])
def test_the_fundamental_read_by_window_is_where_the_tone_is_whatever_the_window(win, f0):
    """Audit tones-05-b16-3: fundamentalHz through Kaiser 14 at 8k was up to 0.03 bin off (1000.3 Hz with H2 at -20 dBc
    read 1000.1588), the leakage model's offset, fitted to the bins outside the lobe where the noise and the harmonics'
    skirts lie; Hann with H2 and H3 0.011 bin, Equiripple 0.05. The window's own shape over the tone's top bins reads it."""
    raw = _outside_raw(8192, f0, 0.5, harmonics=[(2, -20.0), (3, -26.0)])
    r = E.analyse_thd(raw, cfg(thd={"wave": "Off: listen only", "fft": 8192, "fund": "Strongest peak", "fit": "Window", "xtalk": "Off", "win": win}))
    assert r["fundamentalHz"] == pytest.approx(f0, abs=0.002 * FS / 8192)


@pytest.mark.parametrize("seed", [3, 4, 5, 6, 7])
@pytest.mark.parametrize("win", ["Hann", "Blackman-Harris"])
@pytest.mark.parametrize("fft", [8192, 32768])
def test_a_typed_fundamental_with_no_tone_there_is_not_moved(fft, win, seed):
    """Audit tones-05-b16-2: Fundamental Typed at 1000 Hz, read by Window, the only tone at 2503.21 Hz: fundamentalHz
    read 996.26 Hz (Hann, 8k), the leakage model's offset of the noise at 1000 Hz taken as a tone's. There is no tone
    to refine: the fundamental stays as typed, as the check says."""
    raw = _outside_raw(fft, 2503.21, 0.5, harmonics=[(2, -20.0)], seed=seed)
    s = cfg(thd={"wave": "Off: listen only", "fft": fft, "fund": "Typed", "fundHz": 1000.0, "fit": "Window", "xtalk": "Off", "win": win})
    r = E.analyse_thd(raw, s)
    assert any("No tone stands clear" in c["text"] for c in r["checks"])
    assert r["fundamentalHz"] == pytest.approx(1000.0, abs=1e-6)


def test_harmonics_crowded_together_read_no_thd_or_snr_and_say_why():
    """Kaiser 14 at 64.5 Hz in an 8k FFT (11 bins up): every harmonic's lobe, 5 bins either side, leaves too few bins
    between them that hold no line, so no harmonic's floor can be read. Each floor was read from its neighbours'
    lobes, and real harmonics read under it. THD and the SNR read nothing, the check says why; THD+N still reads."""
    f = 11 * 48000 / 8192
    s = cfg(thd={"level": -6.0, "fft": 8192, "range": 0, "xtalk": "Off", "freq": f, "win": "Kaiser 14"})
    raw, r = run(make_qa(seed=2, distortion=(2e-3, 2e-3)), s)
    L = r["channels"]["L"]
    assert L["harmonicsUnread"] and L["thd"] is None and L["snr"] is None and L["made"] is None and L["harmonics"] == []
    assert L["thdn"] is not None
    text = [c["text"] for c in r["checks"] if "so few FFT bins up" in c["text"]]
    assert text and "fill the bins between them" in text[0] and "THD and SNR can't be read" in text[0]


def test_the_notch_row_is_given_only_where_thd_n_or_snr_is():
    """gate-b16-n3: Blackman-Harris at 0 dBV, 1000.3 Hz, read by Window at 32k, widened the notch to 189 Hz with THD+N
    and SNR a dash, and the readings printed 'THD+N notch, either side 189.3 Hz': a notch of a figure not given."""
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": 32768, "fund": "Strongest peak", "fit": "Window",
                                                  "xtalk": "Off", "win": "Blackman-Harris"}})
    r = E.analyse_thd(_outside_raw(32768, 1000.3, 1.0), s)
    L = r["channels"]["L"]
    assert L["thdn"] is None and L["snr"] is None and L["notchHz"] > r["notchNominalHz"] * 1.001
    assert not [x for x in readings.readings_rows("thd", r, s["thd"]) if x[0] == "THD+N notch, either side"]


def _cross_worst(win, f, n, h):
    """The most a harmonic's cross term with the tone's skirt puts in its lobe, over the two's phases, by brute force,
    over 2 sqrt(p1 P)."""
    t = np.arange(n) / FS
    w = M.window(win, n)
    lobe = M._LOBE[win]
    k1 = f * n / FS
    k0, kh = int(round(k1)), int(round(h * k1))

    def pw(x):
        return np.abs(np.fft.rfft(w * x)) ** 2
    p1 = pw(np.cos(2 * np.pi * f * t))[k0 - lobe:k0 + lobe + 1].sum()
    worst, ph_ = 0.0, 0.0
    for a1 in np.linspace(0, np.pi, 13):
        for a2 in np.linspace(0, 2 * np.pi, 25):
            a, b = np.cos(2 * np.pi * f * t + a1), 1e-4 * np.cos(2 * np.pi * h * f * t + a2)
            worst = max(worst, abs((pw(a + b) - pw(a) - pw(b))[kh - lobe:kh + lobe + 1].sum()))
            ph_ = pw(b)[kh - lobe:kh + lobe + 1].sum()
    return worst / (2 * math.sqrt(p1 * ph_)), k1, kh, lobe


@pytest.mark.parametrize("win,f,n", [("hann", 27.7, 16384), ("hann", 61.3, 8192), ("kaiser14", 41.1, 8192), ("flattop", 41.1, 8192)])
def test_the_skirts_cross_term_with_a_harmonic_is_bounded_by_the_windows_kernel(win, f, n):
    """tones-r3-1: a harmonic's phase is locked to the tone's, so beside the tone's skirt its lobe holds the two's cross
    term, which no power model of the skirt takes off. skirt_cross bounds it from the window's own kernel, at the worst
    phases: within a few per cent of the worst a search over the phases finds, and never under it."""
    for h in (2, 3):
        worst, k1, kh, lobe = _cross_worst(win, f, n, h)
        g = M.skirt_cross(win, k1, h * k1, kh - lobe, kh + lobe, lobe, n)
        assert worst * 0.999 <= g <= worst * 1.05


@pytest.mark.parametrize("h2", [-80.0, -85.0, -90.0])
def test_a_harmonic_beside_the_tones_skirt_is_no_figure(h2):
    """tones-r3-1: a 27.7 Hz tone at FFT 16384 through Hann leaves -61 dBc in H2's lobe. With the skirt's power taken
    off, H2 at -80 dBc read 2.5 dB either side by the phases, and at -85 or -90 it went under a floor the skirt raised
    while H3 counted: THD read -90.3 dB from H3 alone for a true -79.6. A figure is given only where it is right; else
    THD and the SNR read nothing and say why (harmonics_beside), or, none counted, THD is under a bound that holds."""
    rng = np.random.default_rng(4)
    n, f = 16384, 27.7
    t = np.arange(n) / FS
    x = (np.sin(2 * np.pi * f * t + 0.3) + 10 ** (h2 / 20) * np.sin(2 * np.pi * 2 * f * t + 1.1)
         + 10 ** ((h2 - 10) / 20) * np.sin(2 * np.pi * 3 * f * t + 2.0) + rng.normal(0, 10 ** (-110 / 20) / math.sqrt(2), n))
    true = 10 * math.log10(10 ** (h2 / 10) + 10 ** ((h2 - 10) / 10))
    for top in (10, None):
        r = M.analyse_tone(x, FS, f, 20.0, 20000.0, max_harmonic=top)
        if math.isfinite(r.thd_db):
            assert r.thd_db == pytest.approx(true, abs=1.0)
        elif r.thd_db == -math.inf:                        # none counted: the bound it is under, the skirt's part in it
            assert r.thd_bound_db >= true and not r.harmonics_beside
        else:
            assert r.harmonics_beside and r.harmonics_unread and math.isnan(r.snr_db)


def test_a_tone_clear_of_its_harmonics_still_reads_them():
    """The other side: a 997.3 Hz tone between bins, its skirt far under its harmonics' floors, reads THD as before."""
    rng = np.random.default_rng(5)
    n, f = 16384, 997.3
    t = np.arange(n) / FS
    x = np.sin(2 * np.pi * f * t + 0.3) + 1e-4 * np.sin(2 * np.pi * 2 * f * t + 1.1) + rng.normal(0, 1e-6, n)
    r = M.analyse_tone(x, FS, f, 20.0, 20000.0, max_harmonic=10)
    assert not r.harmonics_beside and r.thd_db == pytest.approx(-80.0, abs=0.5)


def test_thd_beside_the_skirt_is_a_dash_with_its_reason_not_h3_alone():
    """tones-r3-1, through the app: an outside 27.7 Hz tone at 0.5 V, H2 -80 dBc, H3 -90 (THD truly -79.6 dB), FFT
    16384, read by Window through Hann, read THD -90.3 dB from H3 alone, H2 lost beside the skirt. THD and the SNR are
    now a dash, harmonicsBeside says why (not "too few bins up"), THD+N still reads, and Resample reads them."""
    raw = _outside_raw(16384, 27.7, 0.5, harmonics=[(2, -80.0), (3, -90.0)])
    s = cfg(thd={"wave": "Off: listen only", "fft": 16384, "fund": "Strongest peak", "fit": "Window", "xtalk": "Off", "win": "Hann"})
    r = E.analyse_thd(raw, s)
    for c in "LR":
        x = r["channels"][c]
        assert x["thd"] is None or abs(x["thd"] + 79.6) <= 1.0
        assert x["thd"] is None and x["harmonicsBeside"] and x["harmonicsUnread"] and x["snr"] is None
    text = [c["text"] for c in r["checks"]]
    assert any("can't be told from the skirt" in t and "Read the tone by Resample" in t for t in text)
    assert not any("so few FFT bins up" in t for t in text)
    ref = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"fit": "Resample"}}))["channels"]["L"]
    assert ref["thd"] == pytest.approx(-79.6, abs=0.5) and not ref["harmonicsBeside"]


def test_a_device_tone_beside_its_skirt_reads_no_thd_from_h3_alone():
    """tones-r3-1 through a device: Round to FFT bin Off, FFT 32768, Hann, 21.1 Hz, H2 -85 dBc and H3 -95 at 1 V
    (THD truly -84.6 dB): the left input read THD -95.2 dB, H2 under a floor the skirt raised (-93.7 dBc) and H3 alone
    counted. A figure is given only where it is right."""
    A = math.sqrt(2.0)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=0.0, dut_noise=10 ** (-90 / 20),
                        distortion=(2 * 10 ** (-85 / 20) / A, 4 * 10 ** (-95 / 20) / 2), seed=4)
    qa = QA403(fake, settle_s=0.0, input_wiring="balanced")
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["session"].update(dut="device", device="Test", load=10000.0)
    s["thd"].update(freq=21.1, round="Off", level=0.0, range=6, fft=32768, xtalk="Off", win="Hann", fit="Window")
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    for c in "LR":
        x = r["channels"][c]
        assert x["thd"] is None and x["harmonicsBeside"] or x["thd"] == pytest.approx(-84.6, abs=1.0)
    assert r["channels"]["L"]["thd"] is None


def test_the_level_probe_still_reads_a_tone_beside_its_skirt_resampled():
    """A skirt hiding a harmonic leaves THD+N to read: the probe's reading of a tone whose leakage stood too far over
    what it left is still taken again resampled onto a bin, not refused as one too few bins up."""
    rng = np.random.default_rng(6)
    n, f = 16384, 27.7
    t = np.arange(n) / FS
    x = np.sin(2 * np.pi * f * t + 0.3) + 1e-4 * np.sin(2 * np.pi * 2 * f * t + 1.1) + rng.normal(0, 1e-6, n)
    first = M.analyse_tone(x, FS, f, lo=E._probe_lo(f))
    r = E._probe_tone(x, FS, f)
    assert math.isfinite(r.thdn_db) and not (r.harmonics_unread and not r.harmonics_beside)
    assert first.harmonics_beside or not first.harmonics_unread


def test_a_distorting_device_keeps_its_snr_through_kaiser_14_on_a_bin():
    # re-check (batch 22): the scatter rule for a tone on a bin was handed the residual with the harmonics in it as the
    # noise a bin (12000 times the noise with H2 at -70 dBc), so a device with any distortion lost an SNR that Kaiser 14
    # read within 0.05 dB of Hann's: a dash, with a check advising Round to FFT bin On, which was On.
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(3e-3, 0.0))
    qa = QA403(fake, settle_s=0.0, relock_s=0, sample_rate=48000)
    qa.connect()
    qa.arm(18.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"thd": {"freq": 1000.0, "level": 0.0, "fft": 32768, "win": "Kaiser 14", "range": 6}})
    raw = E.ACQUIRE["thd"](E.Ctx(qa, s))
    k14 = E.ANALYSE["thd"](raw, s)["channels"]["L"]
    hann = E.ANALYSE["thd"](raw, ST.validate_patch(s, {"thd": {"win": "Hann"}}))["channels"]["L"]
    assert k14["thd"] is not None and k14["thd"] > -60.0                     # the device distorts
    assert k14["snr"] is not None and not k14.get("leakageOver")
    assert abs(k14["snr"] - hann["snr"]) < 0.3, (k14["snr"], hann["snr"])


def test_a_tone_on_a_bin_beside_its_skirt_is_not_said_to_be_between_bins():
    # re-check (batch 22): Round to FFT bin On puts 20 Hz on bin 14 at 32768 points; through Kaiser 14 its skirt still
    # stands over H2's bins, and the check said the tone "is between bins" and that Round to FFT bin On reads them.
    h2 = -110.0
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=0.0, dut_noise=10 ** (-140 / 20),
                        distortion=(2 * 10 ** (h2 / 20) / math.sqrt(2.0), 4 * 10 ** ((h2 - 10) / 20) / 2), seed=5)
    qa = QA403(fake, settle_s=0.0, input_wiring="balanced")
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["session"].update(dut="device", device="Test", load=10000.0)
    s["thd"].update(freq=20.0, round="On", level=0.0, range=6, fft=32768, xtalk="Off")
    raw = E.acquire_thd(E.Ctx(qa, s))
    r = E.analyse_thd(raw, ST.validate_patch(s, {"thd": {"win": "Kaiser 14", "fit": "Window"}}))
    assert r["channels"]["L"].get("harmonicsBeside")
    said = [c["text"] for c in r["checks"] if "can't be told from the skirt" in c["text"]]
    assert said and "between bins" not in said[0] and "Round to FFT bin" not in said[0], said
    assert "Kaiser 14 leaves a skirt even on a tone on a bin" in said[0] and said[0].endswith("Hann or Blackman-Harris reads them.")
