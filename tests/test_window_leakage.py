"""The window's leakage on readings, and the overlap figures printed with them [design F4/F5 4, 5 and 6]: the
leakage message as a flag on a reading, one recording through
all ten windows twice, the overlap and the effective number of averages wherever blocks are averaged, and the four
costs of the window in use in the result.

The leakage message, its margin (10 dB under the floor, a starting value) and the overlap figures are the program's
own as [design F4/F5 4, 5] asks; the recommended overlaps are [Heinzel 2002, section 10, C.4, D.3.9]; the scatters
the readings are held to are this file's own, read from its runs."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

from app import engine as E
from app import readings
from app import settings as ST
from dac import spectra as S
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS = 48000
N = 65536
K0 = 1366                                   # 1000.5 Hz
FLOOR_DB = -140.0                           # white noise, power a bin, against the tone's (1 V RMS)
MAINS = 60.0


def _recording(offset):
    sigma = 10 ** (FLOOR_DB / 20) * math.sqrt(N / 2)
    noise = np.random.default_rng(5).normal(0.0, sigma, N)
    j = np.arange(N)
    k2 = int(round(2 * (K0 + offset)))
    tone = math.sqrt(2) * np.cos(2 * np.pi * ((k2 * j) % (2 * N)) / (2 * N))
    return tone + noise, sigma, noise


def _density_db(sp, key):
    """The density point as the engine reads it (V^2 a bin), against the noise's own."""
    d = E.noise_density(sp, 0.0, MAINS)["at"][key]
    return 20 * math.log10(d * 1e-9) + 10 * math.log10(sp.bin_hz)


@pytest.mark.parametrize("offset", [0.0, 0.5])
def test_one_recording_through_all_ten_windows(offset):
    """[design F4/F5 6]'s changed test. On a bin: the noise density and THD+N agree across the windows within
    their scatter, the tone's level within each window's error between bins, and nothing is flagged. Half-way between
    bins: the windows whose side lobes stand high read the density high, and exactly those readings carry the leakage
    message. The same for a band reading (THD+N's bins, 20 Hz to 20 kHz less the tone's lobe and a bin), tested on its
    sums: bin by bin, the one bin beside Kaiser 14's lobe flagged a sum of 13,000 bins that reads as the noise does."""
    x, sigma, noise = _recording(offset)
    truth_db = FLOOR_DB
    flagged, departs = set(), set()
    band_flagged, band_departs, band_each = set(), set(), set()
    for name in M.WINDOWS:
        c = M.window_costs(name, N)
        sp = M.spectrum(x, FS, name)
        bins = E.density_bins(sp, MAINS)["10000"]
        k = int(bins.sum())
        sd_db = 10 * math.log10(1 + M.noise_rel_sd(name, k, 1))
        reads_db = _density_db(sp, "10000") - truth_db
        b_ = np.flatnonzero(bins)
        flags = E.leak_limited(sp, (K0 + offset) * sp.bin_hz, 1.0, {"density:10000": (b_, E.floor_per_bin(sp, b_))})
        if flags:
            flagged.add(name)
            assert flags["density:10000"]["leakDbc"] > flags["density:10000"]["floorDbc"] - M.LEAK_MARGIN_DB
        if abs(reads_db) > 4 * sd_db:
            departs.add(name)
        # the band: what it sums against what the noise alone sums through the same window, and the flag on the sums
        kk = np.arange(len(sp.f))
        band_b = np.flatnonzero((sp.f >= 20.0) & (sp.f <= 20000.0) & (np.abs(kk - (K0 + offset)) > M._LOBE[name] + 1))
        sd_band = 10 * math.log10(1 + M.noise_rel_sd(name, len(band_b), 1, median=False))
        nz = M.spectrum(noise, FS, name)
        band_db = 10 * math.log10(sp.pwr[band_b].sum() / nz.pwr[band_b].sum())
        fl = E.floor_per_bin(sp, band_b)
        if E.leak_limited(sp, (K0 + offset) * sp.bin_hz, 1.0, {"thdn": (band_b, fl)}):
            band_flagged.add(name)
        # the hiss is a band's sum too
        assert bool(E.leak_limited(sp, (K0 + offset) * sp.bin_hz, 1.0, {"hiss": (band_b, fl)})) == (name in band_flagged)
        if E.leak_limited(sp, (K0 + offset) * sp.bin_hz, 1.0, {"bin by bin": (band_b, fl)}):
            band_each.add(name)
        if abs(band_db) > 4 * sd_band:
            band_departs.add(name)
        # the tone's level: on a bin its own bin reads it; half-way it reads low by at most the error between bins
        peak_db = 20 * math.log10(sp.amp[K0])
        assert abs(peak_db - (c.between_bins_db if offset else 0.0)) < 0.003, name
        if not offset:
            r = M.analyse_tone(x, FS, K0 * FS / N, window_name=name)
            assert r.level_dbv == pytest.approx(0.0, abs=0.001), name
            band = sigma ** 2 * 19980.0 / (FS / 2)                          # the noise's power in 20 Hz to 20 kHz
            sd_thdn = 10 * math.log10(1 + M.noise_rel_sd(name, int(19980 / (FS / N)), 1, median=False))
            assert abs(r.thdn_db - 10 * math.log10(band)) < 4 * sd_thdn + 0.05, name
    # the band: the summed flag names exactly the windows whose band reading departs; bin by bin named Kaiser 14 too,
    # whose band reads within its scatter (0.09 dB)
    assert band_flagged == band_departs == ({"rect", "bartlett", "hamming", "hann", "blackmanharris", "flattop", "kaiser5",
                                              "kaiser7"} if offset else {"bartlett", "kaiser5", "kaiser7"})
    assert "kaiser14" in band_each and "kaiser14" not in band_departs
    if offset:
        # the flag and the departure name the same windows: the ones whose side lobes fall slowly
        assert flagged == departs == {"rect", "hamming", "flattop", "kaiser5", "kaiser7"}
        for name in departs:
            sp = M.spectrum(x, FS, name)
            assert _density_db(sp, "10000") - truth_db > 1.0, name           # a dB or more (the flat top's 1.1, the rest far more)
    else:
        assert flagged == departs == set()


def make_qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


@pytest.mark.parametrize("hz", [997.3, 683 * FS / 32768])
def test_the_engine_flags_thdn_exactly_where_it_departs(hz):
    """Section 6's test through the engine: one recording (a pure outside tone, between bins and on a bin, read by
    Window) through all ten windows. THD+N carries the message exactly where it departs from the Equiripple's beyond
    its scatter. Bin by bin it was flagged through seven windows between bins (and Kaiser 14 on a bin) where every
    THD+N agreed within 0.11 dB: the one bin beside the lobe moves a sum of 13,000 bins by nothing."""
    read, flagged, departs = {}, set(), set()
    for title in ST.WINDOW_KEYS:
        s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": 32768, "range": 0, "xtalk": "Off",
                                                      "fund": "Strongest peak", "win": title, "fit": "Window"}})
        r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(make_qa(seed=3, hum=[(hz, 0.5)]), s)), s)
        ch = r["channels"]["L"]
        if ch["thdn"] is not None:
            read[title] = (ch["thdn"], ST.WINDOW_KEYS[ch["noiseWindow"]])
        if "thdn" in ((ch["leakLimited"] or {}).get("readings") or []):
            flagged.add(title)
    ref = read["Equiripple"][0]
    for title, (v, key) in read.items():
        sd = 10 * math.log10(1 + M.noise_rel_sd(key, int(19980 / (FS / 32768)), 1, median=False))
        if abs(v - ref) > 4 * sd:
            departs.add(title)
    assert len(read) >= 8                       # THD+N read through most windows (a dash where the leakage stood over it)
    assert flagged == departs


def _outside(win):
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": 32768, "range": 0, "xtalk": "Off",
                                                  "fund": "Strongest peak", "win": win, "fit": "Window"}})
    qa = make_qa(seed=3, hum=[(997.3, 0.5), (3 * 997.3, 0.5e-4)])          # an outside tone between bins, H3 -80 dBc
    return E.ACQUIRE["thd"](E.Ctx(qa, s)), s


def test_the_message_rides_on_the_readings_and_changes_none(monkeypatch):
    raw, s = _outside("Flat top")
    r = E.ANALYSE["thd"](raw, s)
    for c in "LR":
        lk = r["channels"][c]["leakLimited"]
        assert lk and "thdn" in lk["readings"] and lk["window"] == "Flat top"
        assert "limited by the window's leakage" in lk["text"] and "Flat top" in lk["text"]
        assert lk["leakDbc"] > lk["floorDbc"] - M.LEAK_MARGIN_DB and lk["marginDb"] == M.LEAK_MARGIN_DB
        assert lk["toneHz"] == pytest.approx(997.3, abs=0.01)                 # the tone as fitted, not as a bin
        # every harmonic says whether it is limited
        assert all(isinstance(h.get("leakLimited"), bool) for h in r["channels"][c]["harmonics"])
    # THD+N is tested on its sums over its bins, a harmonic bin by bin, and the message says which
    each = r["channels"]["L"]["leakLimited"]["each"]
    assert each["thdn"]["per"] == "band" and all(v["per"] == "bin" for k, v in each.items() if k.startswith("H"))
    rows = readings.readings_rows("thd", r, s["thd"])
    row = next(x for x in rows if x[0] == readings.LEAK_LABEL)
    assert "THD+N" in row[1] and "Flat top" in row[1] and "dBc" in row[1]
    lk = r["channels"]["L"]["leakLimited"]
    assert ("dBc in all" in row[1] and "dBc in all" in lk["text"]) if lk["per"] == "band" else "dBc a bin" in row[1]
    # a flag: with the message switched off every reading is the same
    monkeypatch.setattr(E, "leak_limited", lambda *a, **k: {})
    quiet = E.ANALYSE["thd"](raw, s)
    for c in "LR":
        a, b = dict(r["channels"][c]), dict(quiet["channels"][c])
        assert b["leakLimited"] is None
        a.pop("leakLimited"), b.pop("leakLimited")
        for h in a["harmonics"] + b["harmonics"]:
            h.pop("leakLimited", None)
        assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert not any(x[0] == readings.LEAK_LABEL for x in readings.readings_rows("thd", quiet, s["thd"]))


def test_the_analyzers_own_tone_through_hann_leaks_nothing():
    # on a bin a cosine-sum window leaks nothing into other bins: no reading is flagged, and no row says so
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 32768, "range": 0, "xtalk": "Off"}})
    raw = E.ACQUIRE["thd"](E.Ctx(make_qa(seed=2, distortion=(1e-4, 3e-5)), s))
    r = E.ANALYSE["thd"](raw, s)
    assert all(r["channels"][c]["leakLimited"] is None for c in "LR")
    assert not any(x[0] == readings.LEAK_LABEL for x in readings.readings_rows("thd", r, s["thd"]))
    # the four costs of the window in use at the length in use
    assert r["windowCosts"] == M.window_costs("hann", 32768).to_json()
    assert r["windowCosts"]["enbwBins"] == pytest.approx(1.5, abs=1e-9)


def test_noise_and_hum_flags_the_density_beside_a_tone_and_not_the_hiss_that_holds_it():
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 2, "mains": 60, "win": "Hann"}})
    raw = E.ACQUIRE["noise"](E.Ctx(make_qa(seed=4, hum=[(60.0, 3e-5), (1000.37, 1e-2)]), s))
    r = E.ANALYSE["noise"](raw, s)
    lk = r["channels"]["L"]["leakLimited"]
    assert lk and "density:1000" in lk["readings"] and lk["toneHz"] == pytest.approx(1000.37, abs=0.05)
    # the tone is no mains line: the hiss sums it whole, its leakage with it, and is not limited by it (the hiss reads
    # the tone's -40 dBV through every window); it was flagged through nine of the ten
    assert "hiss" not in lk["readings"]
    assert r["channels"]["L"]["hiss"] == pytest.approx(-40.0, abs=0.05)
    # the tone's own lobe is the tone, not its leakage: the worst leak is a skirt's, far under it
    assert lk["leakDbc"] < -40
    assert r["windowCosts"] == M.window_costs("hann", 32768).to_json()
    # with no tone in the band, nothing to flag
    quiet = E.ANALYSE["noise"](E.ACQUIRE["noise"](E.Ctx(make_qa(seed=4), s)), s)
    assert all(quiet["channels"][c]["leakLimited"] is None for c in "LR")


def test_the_window_costs_name_the_window_the_readings_were_read_through():
    # Rectangle on a tone between bins read by Window: every reading is taken through Hann (noiseWindow), and the costs
    # in the result are Hann's, as the leakage message's window is; the result's window stays the one chosen
    raw, s = _outside("Rectangle")
    r = E.ANALYSE["thd"](raw, s)
    assert r["window"] == "Rectangle" and r["channels"]["L"]["noiseWindow"] == "Hann"
    assert r["windowCosts"] == M.window_costs("hann", 32768).to_json()
    # a window read through itself: its own
    raw, s = _outside("Kaiser 14")
    r = E.ANALYSE["thd"](raw, s)
    assert r["channels"]["L"]["noiseWindow"] == "Kaiser 14"
    assert r["windowCosts"] == M.window_costs("kaiser14", 32768).to_json()


def test_the_density_offset_takes_the_noise_bandwidth_at_the_length_in_use():
    # one definition: enbw_at at the run's length (enbw() is the equiripple's at 4096 points, 0.002 dB away)
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 1, "mains": 60, "win": "Equiripple"}})
    r = E.ANALYSE["noise"](E.ACQUIRE["noise"](E.Ctx(make_qa(seed=4), s)), s)
    want = -10 * math.log10(M.enbw_at("equiripple", 32768) * FS / 32768)
    old = -10 * math.log10(M.enbw("equiripple") * FS / 32768)
    assert r["densityOffsetDb"] == pytest.approx(want, abs=6e-4) and abs(r["densityOffsetDb"] - old) > 1e-3


def test_a_harmonic_is_tested_over_its_own_bins_against_the_clean_floor(monkeypatch):
    # measure: each harmonic's bins (its half-width) and the floor read beside it a bin, without the leakage model's
    # share the lobe's floor holds
    n = 65536
    x, sigma, _ = _recording(0.5)
    sp = M.spectrum(x, FS, "blackmanharris")
    r = M.analyse_tone_spectrum(sp, (K0 + 0.5) * FS / n, 20.0, 20000.0, "none", 5)
    truth = sigma ** 2 / (n / 2)
    floors = dict(r.harmonic_floors_dbc)
    p1 = 10 ** (r.fundamental_dbv / 10)
    assert [h for h, *_ in r.harmonic_reads] == [h for h, _ in r.harmonic_floors_dbc] and r.harmonic_reads
    for h, kh, hw, fl in r.harmonic_reads:
        assert hw == M._LOBE["blackmanharris"] and abs(kh - h * (K0 + 0.5)) <= 3     # searched 2 bins either side of the nearest
        assert 0.4 * truth < fl < 2.5 * truth          # the noise a bin: a median of 32 bins, neighbours correlated
        assert p1 * 10 ** (floors[h] / 10) >= (2 * hw + 1) * fl * (1 - 1e-9)   # the lobe's floor holds the model's error too
    # engine: the bins and floor the harmonics' flags are given are those
    seen, got = [], {}
    real_tone, real_leak = M.analyse_tone_spectrum, E.leak_limited

    def tone(*a, **k):
        out = real_tone(*a, **k)
        seen.append(out)
        return out

    def leak(sp_, f, p, reads, ph=None):
        got.update({k: v for k, v in reads.items() if k.startswith("H")})
        return real_leak(sp_, f, p, reads, ph)

    monkeypatch.setattr(M, "analyse_tone_spectrum", tone)
    monkeypatch.setattr(E, "leak_limited", leak)
    raw, s = _outside("Flat top")
    E.ANALYSE["thd"](raw, s)
    assert "H3" in got
    bins, fl = got["H3"]
    cands = [(kh, hw, f_) for t in seen for h, kh, hw, f_ in t.harmonic_reads if h == 3]
    assert any(list(bins) == list(range(max(kh - hw, 1), kh + hw + 1)) and fl == f_ for kh, hw, f_ in cands)


# ---- the overlap and the effective number of averages [design F4/F5 5] -----------------------------------------------

def test_the_recommended_overlaps_are_heinzels():
    assert M.recommended_overlap("hann", 8192) == pytest.approx(0.500, abs=1e-9)
    assert S.recommended_overlap("hft248d") == pytest.approx(0.841, abs=1e-9)


@pytest.mark.parametrize("name", ["hann", "blackmanharris", "equiripple"])
def test_the_live_views_effective_averages_are_measures(name):
    # one function: the engine's count for live blocks at the Faster hop is measure.effective_averages_of, the same
    # the DAC power averages and block_stats use (it was 1 + (N - 1) hop / fft: 1.875 for 8 blocks at an eighth,
    # where the window's correlation gives 2.433 through Hann)
    n, m = 4096, 8
    hop = n // 8
    blocks = [np.random.default_rng(i).standard_normal(n) for i in range(m)]
    starts = [i * hop for i in range(m)]
    sp = M.average_spectra(blocks, FS, name)
    E.effective_averages(sp, starts)
    want = M.effective_averages_of(M.window(name, n), hop, m)
    assert sp.effective == want and sp.averages == max(1, round(want)) and sp.overlap == pytest.approx(0.875)
    if name == "hann":
        assert want == pytest.approx(2.433, abs=0.001)
    fig = E.averaging_figures(sp, m)
    assert fig == {"overlapPct": 87.5, "effectiveAverages": round(want, 3), "blocksAveraged": m}
    # exponentially weighted: the same function, weighted as the average was
    wts = E.exp_weights({"avgType": "Exponential", "avg": 4}, m)
    spw = M.average_spectra(blocks, FS, name, weights=wts)
    E.effective_averages(spw, starts, None, wts)
    assert spw.effective == pytest.approx(M.effective_averages_of(M.window(name, n), hop, m, wts), rel=1e-12)
    # equal weights through the weighted form are Welch's; without overlap, (sum w)^2 / sum w^2
    w = M.window(name, n)
    assert M.effective_averages_of(w, hop, m, np.ones(m)) == pytest.approx(want, rel=1e-12)
    assert M.effective_averages_of(w, n, m, wts) == pytest.approx(wts.sum() ** 2 / np.dot(wts, wts), rel=1e-12)
    # each block its own capture: overlap nought, the effective number the number averaged
    sp2 = M.average_spectra(blocks, FS, name)
    E.effective_averages(sp2, [i * n for i in range(m)])
    assert sp2.overlap == 0.0 and sp2.effective == m and sp2.averages == m
    # block_stats' overlap and its effective count come from the same function
    st = E.block_stats(np.stack(blocks), FS, name, 20.0, 20000.0, "none", starts)
    assert st["overlap"] == pytest.approx(0.875) and st["effective"] == pytest.approx(want, abs=1e-3)
    assert st["independent"] == max(1, round(want))


def test_a_live_noise_reading_prints_its_overlap_and_a_run_its_count():
    n, m = 8192, 4
    rng = np.random.default_rng(1)
    rec = 1e-5 * rng.standard_normal(n + 3 * (n // 8))
    hop = n // 8
    arrs = {c: np.stack([rec[i * hop:i * hop + n] for i in range(m)]).astype(np.float32) for c in "LR"}
    meta = {"input_range": 0, "fft": n, "avg": m, "overloaded": False, "block_starts": [i * hop for i in range(m)],
            "block_segments": [0] * m, "in_wiring": "balanced", "load_ohms": 0.0, "live": True}
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": n, "avg": m, "mains": 60, "win": "Hann"}})
    r = E.analyse_noise(E.Raw("noise", FS, arrs, meta), s)
    want = M.effective_averages_of(M.window("hann", n), hop, m)
    assert r["overlapPct"] == 87.5 and r["effectiveAverages"] == pytest.approx(want, abs=1e-3) and r["blocksAveraged"] == m
    row = next(x for x in readings.readings_rows("noise", r, s["noise"]) if x[0] == readings.AVERAGING_LABEL)
    assert row[1] == f"87.5 %: {readings.W.sig(r['effectiveAverages'], 3)} averages in effect, of 4 blocks"
    # a run: each block its own capture
    run = E.analyse_noise(E.Raw("noise", FS, arrs, dict(meta, block_starts=[i * n for i in range(m)], live=False)), s)
    assert run["overlapPct"] == 0.0 and run["effectiveAverages"] == m
    row = next(x for x in readings.readings_rows("noise", run, s["noise"]) if x[0] == readings.AVERAGING_LABEL)
    assert row[1] == "0 %: 4 averages, each block its own capture"


def test_the_noise_response_prints_its_overlap():
    n = 1024
    rng = np.random.default_rng(3)
    x = rng.standard_normal(16 * n)
    fr = M.noise_response(x, 0.5 * x, FS, n, 50.0, 20000.0, 6)
    assert fr.overlap == 0.5
    assert fr.effective_averages == pytest.approx(M.effective_averages_of(M.window("hann", n), n // 2, fr.averages), rel=1e-12)
    assert fr.effective_averages < fr.averages
    noises = rng.standard_normal((4, n))
    y = np.repeat(noises, 2, axis=0).ravel()
    pr = M.periodic_noise_response(noises, y, FS, 50.0, 20000.0, 6)
    assert pr.overlap == 0.0 and pr.effective_averages == pr.averages
    assert readings.averaging_text(50.0, fr.effective_averages, fr.averages).startswith("50 %: ")


def test_the_help_has_both_topics():
    topics = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    assert "limited by the window’s leakage" in " ".join(topics["leak_limited"]["paras"])
    assert "effective number of averages" in " ".join(topics["overlap_figures"]["paras"])
