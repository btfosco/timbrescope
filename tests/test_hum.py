"""Hum split from hiss, what a THD+N reading is made of, and the hum by itself over two cycles of the mains."""
import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS, N = 48000, 32768


def blocks(parts, noise=1e-4, n_blocks=4, seed=3, gaps=()):
    """Blocks of hum (parts: [(Hz, volts peak, phase)]) and white noise; gaps: frames skipped before each later block."""
    rng = np.random.default_rng(seed)
    t = np.arange(N * (n_blocks + 1)) / FS
    x = sum(a * np.sin(2 * np.pi * f * t + ph) for f, a, ph in parts) + noise * rng.standard_normal(len(t))
    starts = [k * N + (sum(gaps[:k]) if gaps else 0) for k in range(n_blocks)]
    return np.stack([x[s:s + N] for s in starts])


def spectrum(b):
    return M.average_spectra(list(b), FS, "hann", "power", None)


def test_hum_is_split_from_hiss_and_its_make_up_named():
    fm = 59.97                                                      # the mains is never quite its nominal
    b = blocks([(fm, 1e-3, 0.4), (2 * fm, 2e-3, 1.0), (3 * fm, 2e-4, 0.0)])
    sp = spectrum(b)
    h = E.hum_split(sp, 60.0, 20.0, 20000.0, "none")
    assert [l["n"] for l in h["lines"]] == [1, 2, 3]
    assert M.db_power(h["power"]) == pytest.approx(10 * np.log10((1e-3 ** 2 + 2e-3 ** 2 + 2e-4 ** 2) / 2), abs=0.05)
    total = 10 ** (E._band_rms(sp, 20.0, 20000.0, "none") / 10)
    assert M.db_power(total - h["power"]) == pytest.approx(10 * np.log10(1e-8 * 19980 / 24000), abs=0.3)      # the hiss: the white noise in the band
    assert E.hum_kind(h)["name"] == "twice the mains: ripple" and "ripple" in E.hum_kind(h)["text"]
    # A-weighted, the hum is tens of dB less (60 Hz -26 dB, 120 Hz -16 dB): the split is in the band's own weighting
    ha = E.hum_split(sp, 60.0, 20.0, 20000.0, "A")
    assert M.db_power(ha["power"]) == pytest.approx(M.db_power(h["power"]) - 17.0, abs=1.5)
    for parts, name in (([(60.0, 2e-3, 0)], "the mains frequency itself"), ([(60.0, 1e-3, 0), (180.0, 1e-3, 0), (300.0, 8e-4, 0)], "odd multiples of the mains"),
                        ([(60.0 * k, 5e-4, 0.3 * k) for k in range(1, 25)], "a buzz")):
        assert E.hum_kind(E.hum_split(spectrum(blocks(parts)), 60.0, 20.0, 20000.0, "none"))["name"] == name
    # no hum: nothing counted, though noise alone has bins that poke up
    quiet = E.hum_split(spectrum(blocks([])), 60.0, 20.0, 20000.0, "none")
    assert quiet["power"] == 0.0 and quiet["lines"] == [] and E.hum_kind(quiet) is None
    # a tone being measured: a multiple that falls on it or on a harmonic is the tone's, not hum
    tone = blocks([(120.0, 1.0, 0), (240.0, 1e-3, 0), (60.0, 1e-3, 0)])
    ht = E.hum_split(spectrum(tone), 60.0, 20.0, 20000.0, "none", f0=120.0)
    assert [l["n"] for l in ht["lines"]] == [1] and M.db_power(ht["power"]) == pytest.approx(-63.0, abs=0.1)


def test_the_hum_by_itself_over_two_mains_cycles():
    fm = 59.97
    parts = [(fm, 1e-3, 0.4), (2 * fm, 2e-3, 1.0), (3 * fm, 2e-4, 0.0)]
    b = blocks(parts)
    lines = E.hum_split(spectrum(b), 60.0, 20.0, 20000.0, "none")["lines"]
    c = E.mains_cycle({"L": b, "R": 0.5 * b}, FS, 60.0, {"L": lines, "R": lines})
    assert c["locked"] and c["hz"] == pytest.approx(fm, abs=0.005) and c["ms"] == pytest.approx(2000 / fm, rel=1e-3) and len(c["L"]) == E.HUM_FOLD_POINTS
    th = 4 * np.pi * (np.arange(E.HUM_FOLD_POINTS) + 0.5) / E.HUM_FOLD_POINTS
    true = 1e-3 * np.sin(th) + 2e-3 * np.sin(2 * th + 1.0 - 0.8) + 2e-4 * np.sin(3 * th - 1.2)       # time zero: the 60 Hz part rising through zero
    err = np.sqrt(np.mean((np.array(c["L"]) - true) ** 2))
    assert err < 0.02 * np.sqrt(np.mean(true ** 2))                  # the noise (1e-4 RMS a sample) averaged to a few percent of that
    assert c["pp"]["L"] == pytest.approx(true.max() - true.min(), rel=0.03) and c["pp"]["R"] == pytest.approx(c["pp"]["L"] / 2, rel=0.01)
    # blocks that don't follow on from each other, and the mains frequency itself weak: locked to the 120 Hz line, yet
    # the 60 Hz part is kept whole (each block lined up on the right one of the line's two places)
    b2 = blocks([(2 * fm, 2e-3, 1.0), (fm, 3e-4, 0.0)], n_blocks=3, gaps=(0, 777, 999))
    l2 = E.hum_split(spectrum(b2), 60.0, 20.0, 20000.0, "none")["lines"]
    c2 = E.mains_cycle({"L": b2, "R": b2}, FS, 60.0, {"L": l2, "R": l2})
    y = np.array(c2["L"])
    amp = lambda k: np.hypot(np.dot(y, np.sin(k * th)), np.dot(y, np.cos(k * th))) * 2 / len(y)
    assert amp(1) == pytest.approx(3e-4, rel=0.05) and amp(2) == pytest.approx(2e-3, rel=0.02)
    # no hum: nothing to lock to, and it says so
    q = blocks([])
    c3 = E.mains_cycle({"L": q, "R": q}, FS, 60.0, {"L": [], "R": []})
    assert not c3["locked"] and c3["hz"] == 60.0 and max(abs(v) for v in c3["L"]) < 5e-5


def measured(hum, meas, **settings):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=hum)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.defaults()
    s[meas].update(settings)
    return E.ANALYSE[meas](E.ACQUIRE[meas](E.Ctx(qa, s)), s)


def test_noise_and_hum_reports_hum_hiss_and_the_mains_cycle():
    r = measured([(60.0, 2e-5), (120.0, 1e-4), (180.0, 1e-5)], "noise", fft=32768, avg=4, range=0)
    for c in "LR":
        ch = r["channels"][c]
        assert ch["hum"] == pytest.approx(20 * np.log10(np.sqrt(2e-5 ** 2 + 1e-4 ** 2 + 1e-5 ** 2)), abs=0.3)
        assert ch["hiss"] < ch["hum"] - 20 and ch["humShare"] > 0.99 and ch["humKind"]["name"] == "twice the mains: ripple"
        assert [l["n"] for l in ch["humLines"]] == [1, 2, 3] and ch["humPp"] == pytest.approx(2 * 1.414 * 1.1e-4, rel=0.25)
    assert r["mainsHz"] == pytest.approx(60.0, abs=0.01) and r["graph"]["mains"]["locked"] and len(r["graph"]["mains"]["L"]) == 480
    rows = {row[0]: row[1:] for row in readings_rows("noise", r)}
    assert rows["Hum is mostly"] == ["twice the mains: ripple"] * 2 and rows["Hum's share of the noise"][0] == "100 %" and "Hiss (the rest)" in rows
    quiet = measured(None, "noise", fft=32768, avg=4, range=0)
    ch = quiet["channels"]["L"]
    assert ch["hum"] is None and ch["humShare"] == 0 and ch["hiss"] == pytest.approx(ch["rms"], abs=0.01) and ch["humKind"] is None and ch["humPp"] is None
    assert quiet["mainsHz"] is None and not quiet["graph"]["mains"]["locked"]


def test_thd_n_says_what_it_is_made_of():
    # a clean loopback at 0 dBV: noise, nearly all of it
    r = measured(None, "thd", fft=32768, range=6, level=0.0, xtalk="Off")
    m = r["channels"]["L"]["made"]
    assert m["most"] == "noise" and m["share"]["noise"] > 0.8 and m["share"]["hum"] == 0 and m["hum"] is None
    assert sum(m["share"].values()) == pytest.approx(1.0, abs=0.01)
    # hum of -70 dB against the tone: the THD+N is hum, and the reading says which kind
    r = measured([(120.0, 3.16e-4)], "thd", fft=32768, range=6, level=0.0, xtalk="Off")
    ch = r["channels"]["L"]
    m = ch["made"]
    assert ch["thdn"] == pytest.approx(-70.0, abs=0.3) and m["most"] == "hum" and m["share"]["hum"] > 0.98 and m["hum"] == pytest.approx(-70.0, abs=0.3)
    assert m["humKind"]["name"] == "twice the mains: ripple" and [l["n"] for l in m["humLines"]] == [2]
    rows = {row[0]: row[1:] for row in readings_rows("thd", r)}
    assert rows["THD+N is made of: hum"][0].startswith("100 % (-70.") or rows["THD+N is made of: hum"][0].startswith("99 % (-70.")
    # distortion: the simulator's second harmonic at -60 dB
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(1e-3, 0.0))
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.defaults()
    s["thd"].update(fft=32768, range=6, level=0.0, xtalk="Off")
    ch = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)["channels"]["L"]
    m = ch["made"]
    assert m["most"] == "thd" and m["share"]["thd"] > 0.98 and m["thd"] == pytest.approx(ch["thd"], abs=0.1) and ch["thd"] < -55



def test_made_of_gives_hum_and_noise_together_where_the_bins_are_too_coarse_to_split_them():
    """FFT 4096 (11.7 Hz bins) with a residual nearly all 60 Hz hum: 'made of' read 100 % noise and no hum, with
    nothing saying the bins were too coarse. The two now come together, flagged, and 8192 still splits them."""
    hum = [(60.0, 1e-4), (120.0, 3e-5), (180.0, 5e-5)]
    r = measured(hum, "thd", fft=4096, avg=4, range=0, level=-6.0, xtalk="Off")
    ch = r["channels"]["L"]
    m = ch["made"]
    assert m["humCoarse"] and m["hum"] is None and m["noise"] is None and m["share"]["hum"] is None and m["share"]["noise"] is None
    assert m["most"] == "humNoise" and m["share"]["humNoise"] > 0.99 and m["humNoise"] == pytest.approx(ch["thdn"], abs=0.1)
    assert sum(v for v in m["share"].values() if v is not None) == pytest.approx(1.0, abs=0.01)
    rows = {row[0]: row[1:] for row in readings_rows("thd", r)}
    assert rows["THD+N is made of: hum"] == ["—", "—"] and rows["THD+N is made of: noise"] == ["—", "—"]
    assert rows["THD+N is made of: hum and noise, not told apart"][0].startswith("100 %")
    from app.headline import headline
    assert "hum and noise (the bins too coarse to tell them apart)" in headline("thd", r)["text"]
    m = measured(hum, "thd", fft=8192, avg=4, range=0, level=-6.0, xtalk="Off")["channels"]["L"]["made"]
    assert not m["humCoarse"] and m["most"] == "hum" and m["share"]["hum"] > 0.99

def test_what_lies_above_the_audio_band():
    fs, n = 192000, 65536
    rng = np.random.default_rng(5)
    t = np.arange(n) / fs
    x = np.sin(2 * np.pi * 1000.0 * t) + 1e-5 * rng.standard_normal(n)
    sp = M.spectrum(x, fs, "hann")
    quiet = E.out_of_band(sp, 20000.0, 1000.0, 60.0)
    assert quiet["from"] == 20000.0 and quiet["to"] == pytest.approx(86400.0) and not quiet["suspect"] and quiet["rms"] < -95
    # an oscillation at 61.3 kHz, 60 dB under the tone: found, flagged, and it is in no 20 kHz reading
    y = x + 1e-3 * np.sin(2 * np.pi * 61300.0 * t)
    spy = M.spectrum(y, fs, "hann")
    o = E.out_of_band(spy, 20000.0, 1000.0, 60.0)
    assert o["suspect"] and o["peak"]["hz"] == pytest.approx(61300.0, abs=5) and o["peak"]["dbv"] == pytest.approx(-63.0, abs=0.3) and o["rms"] == pytest.approx(-63.0, abs=0.3)
    assert E._band_rms(spy, 20.0, 20000.0, "none") == pytest.approx(E._band_rms(sp, 20.0, 20000.0, "none"), abs=0.01)
    chk = E.out_of_band_checks({"L": {"oob": o}, "R": {"oob": quiet}})
    assert len(chk) == 1 and "61.3 kHz" in chk[0]["text"] and "oscillating" in chk[0]["text"] and "left" in chk[0]["text"]
    # a harmonic of the signal up there is distortion, not an oscillation
    h = x + 1e-3 * np.sin(2 * np.pi * 61000.0 * t)
    assert not E.out_of_band(M.spectrum(h, fs, "hann"), 20000.0, 1000.0, 60.0)["suspect"]
    # at 48 kHz there is nothing up there to see
    assert E.out_of_band(M.spectrum(x[::4], 48000, "hann"), 20000.0, 1000.0, 60.0) is None


def test_hiss_alone_gets_no_hum_and_the_kind_does_not_change_with_the_weighting():
    # pure white noise, one spectrum: a hum kind used to be named in about half of such runs
    named = 0
    for seed in range(12):
        sp = M.spectrum(blocks([], seed=seed, n_blocks=1)[0], FS, "hann")
        h = E.hum_split(sp, 60.0, 20.0, 20000.0, "none")
        named += E.hum_kind(h) is not None and (h["power"] > 0)
        assert len(h["lines"]) <= 1, seed                                 # at most a stray line, never a diagnosis's worth
    assert named <= 1
    # one hum, its kind the same under every weighting (it was 'the mains itself' under C and 'a buzz' under A)
    parts = [(60.0, 1e-4, 0.1), (120.0, 3e-5, 0.5), (180.0, 3e-5, 0.9)] + [(60.0 * k, 1e-5, 0.2 * k) for k in range(7, 21)]
    sp = spectrum(blocks(parts, noise=2e-6))
    kinds = {wt: E.hum_kind(E.hum_split(sp, 60.0, 20.0, 20000.0, wt))["name"] for wt in ("none", "A", "C", "468")}
    assert len(set(kinds.values())) == 1, kinds
    # a line between bins reads its own level (the peak bin read 1.4 dB low)
    sp = spectrum(blocks([(50.0, 1e-3, 0.3)], noise=1e-5))
    line = [l for l in E.hum_split(sp, 50.0, 20.0, 20000.0, "none")["lines"] if l["n"] == 1][0]
    assert line["dbv"] == pytest.approx(20 * np.log10(1e-3 / np.sqrt(2)), abs=0.15)
    assert E.hum_lines(sp, 50.0)[0]["dbv"] == pytest.approx(line["dbv"], abs=0.05)
    # bins too coarse to read a ring beside any multiple say so, instead of 'no hum'
    sp = M.spectrum(blocks([(60.0, 1e-3, 0)], n_blocks=1)[0][:512], FS, "hann")            # 94 Hz bins
    h = E.hum_split(sp, 60.0, 20.0, 20000.0, "none")
    assert h["coarse"] and h["lines"] == []


def test_the_hum_fold_withholds_a_peak_to_peak_the_noise_would_set():
    """A73: the fold's extremes read hiss as hum (1 uV in 2.5 uV of hiss: +3.4 dB), and the frequency came from one block."""
    from app import engine as E
    fs, n = 48000, 32768
    rng = np.random.default_rng(11)
    t = (np.arange(4 * n)) / fs
    hum = 1e-6 * np.sin(2 * np.pi * 60.03 * t)
    strong = (hum * 20 + 2.5e-6 * rng.standard_normal(4 * n)).reshape(4, n)
    weak = (hum * 0.2 + 2.5e-6 * rng.standard_normal(4 * n)).reshape(4, n)
    lines = {"L": [{"n": 1, "hz": 60.0, "dbv": -100.0, "above": 20.0, "p": 1e-10}], "R": []}
    cs = E.mains_cycle({"L": strong, "R": strong}, fs, 60.0, lines)
    assert cs["locked"] and abs(cs["hz"] - 60.03) < 0.02                      # the frequency over every block, to a hundredth
    assert cs["pp"]["L"] == pytest.approx(40e-6, rel=0.1) and cs["residual"]["L"] < 1e-6
    cw = E.mains_cycle({"L": weak, "R": weak}, fs, 60.0, lines)
    assert cw["pp"]["L"] is None                                                # 0.2 uV of hum in 2.5 uV of hiss: no peak to peak claimed


def _white(rng, n, floor_dbv=-116.7):
    """White noise whose 20 Hz - 20 kHz power is floor_dbv."""
    return rng.normal(0.0, 10 ** (floor_dbv / 20) * np.sqrt((FS / 2) / 19980.0), n)


def test_a_hum_family_at_the_other_nominal_is_said_and_never_read_as_hiss():
    """tones2-1: 50, 100 and 150 Hz pickup (-78.7 dBV of hum over -116.7 dBV of hiss) on a project left at Mains 60
    read 'hiss, with no hum to speak of', the lines listed as spurs, and no check, at most FFT sizes; the reverse never
    had one. The mains as read is said, the hum at the project's withheld, and the lines named as the other's mains."""
    from app.headline import headline
    for project, fam, sizes in ((60, 50.0, ((32768, 1), (32768, 4), (65536, 1), (131072, 1))), (50, 60.0, ((32768, 1), (65536, 1)))):
        hum = [(fam, 1e-4), (2 * fam, 3e-5), (3 * fam, 5e-5)]
        for fft, avg in sizes:
            r = measured(hum, "noise", fft=fft, avg=avg, range=0, mains=project)
            why = (project, fft, avg)
            assert any(f"Set Mains to {fam:g} Hz" in k["text"] for k in r["checks"]), why
            assert r["mainsFound"] == {"L": None, "R": None}, why
            text = headline("noise", r)["text"]
            assert "no hum to speak of" not in text and f"stand at {fam:g} Hz, not the project’s {project}" in text, (why, text)
            for c in "LR":
                ch = r["channels"][c]
                assert ch["hum"] is None and ch["hiss"] is None and ch["humShare"] is None and ch["humOther"] == pytest.approx(fam, abs=0.05), why
                for sp in ch["spurs"]:
                    if min(abs(sp["hz"] - k * fam) for k in (1, 2, 3)) < 1.0:
                        assert sp["what"].startswith("mains × ") and sp["what"].endswith(f"({fam:g} Hz)"), (why, sp)
            rows = {row[0]: row[1:] for row in readings_rows("noise", r)}
            assert rows["Hum is mostly"][0].startswith(f"not read: the mains reads {fam:g} Hz") and rows["Hiss (the rest)"][0] == "—", why
    # the project's own mains: no check, the hum read
    r = measured([(60.0, 1e-4), (120.0, 3e-5), (180.0, 5e-5)], "noise", fft=32768, avg=1, range=0)
    assert not any("Set Mains" in k["text"] for k in r["checks"]) and r["channels"]["L"]["hum"] == pytest.approx(-78.7, abs=0.3)
    assert r["mainsFound"]["L"] == pytest.approx(60.0, abs=0.05) and "humOther" not in r["channels"]["L"]


def _inputs_raw(xs, fft):
    return E.Raw("noise", FS, {c: np.asarray(x, np.float32).reshape(-1, fft) for c, x in zip("LR", xs)},
                 {"input_range": 0, "fft": fft, "avg": 1, "overloaded": False, "block_starts": [0], "block_segments": [0],
                  "in_wiring": "balanced", "load_ohms": 0.0})


def test_one_noise_bin_near_the_other_nominal_is_no_mains():
    """tones-01-b6-1: pure noise, no hum, project Mains 60: one noise bin near 50 Hz in either input said 'the mains here
    reads 50 Hz', told the person to set Mains to 50 Hz and blanked that input's hiss, in 1 run in 750. The other
    nominal's mains is taken from two of its multiples at one mains, or one standing far clearer than noise makes."""
    s = ST.defaults()
    s["noise"].update(fft=32768, avg=1, mains=60)
    for seed in (133, 624, 940, 2904):                       # the runs that fired
        rng = np.random.default_rng(910000 + seed)
        r = E.analyse_noise(_inputs_raw([_white(rng, 32768).astype(np.float32).astype(float) for _ in "LR"], 32768), s)
        assert not any("Set Mains" in k["text"] for k in r["checks"]), seed
        for c in "LR":
            ch = r["channels"][c]
            assert "humOther" not in ch and ch["hiss"] == pytest.approx(-116.7, abs=0.3), (seed, c)
    # a single 50 Hz line well clear (pickup with no multiples) is still said
    t = np.arange(32768) / FS
    line = 1e-5 * np.sqrt(2) * np.sin(2 * np.pi * 50.0 * t)
    rng = np.random.default_rng(5)
    r = E.analyse_noise(_inputs_raw([line + _white(rng, 32768) for _ in "LR"], 32768), s)
    assert any("Set Mains to 50 Hz" in k["text"] for k in r["checks"])


def test_live_says_the_other_mains_only_where_the_update_before_found_it_too():
    """gate-b6-n6: live re-reads several times a second, so a chance find of the other nominal's mains on noise flashed
    the warning and blanked the hum tiles for an update every few minutes. Live says it only where the update before
    found it too; a run says it at once."""
    from app.controller import LiveBench
    s = ST.defaults()
    s["noise"].update(fft=32768, avg=1, mains=60)
    t = np.arange(32768) / FS
    x = sum(v * np.sqrt(2) * np.sin(2 * np.pi * k * 50.0 * t + 0.3) for k, v in ((1, 1e-4), (2, 3e-5), (3, 5e-5)))
    hum = [x + _white(np.random.default_rng(3 + k), 32768) for k in range(2)]
    quiet = [_white(np.random.default_rng(9 + k), 32768) for k in range(2)]
    said = lambda r: any("Set Mains to 50 Hz" in k["text"] for k in r["checks"])       # noqa: E731
    assert said(E.analyse_noise(_inputs_raw(hum, 32768), s))                           # a run: at once
    lb = LiveBench.__new__(LiveBench)
    lb.meas, src = "noise", {"x": hum}
    lb.raw = lambda: _inputs_raw(src["x"], 32768)
    first = lb.analyse(s)
    assert not said(first) and "humOther" not in first["channels"]["L"] and first["channels"]["L"]["hiss"] is not None
    assert said(lb.analyse(s)) and lb.analyse(s)["channels"]["L"]["humOther"] == pytest.approx(50.0, abs=0.05)
    src["x"] = quiet                                                                    # gone: the hold starts again
    assert not said(lb.analyse(s))
    src["x"] = hum
    assert not said(lb.analyse(s)) and said(lb.analyse(s))
    # Level & distortion's check holds the same way
    th = ST.defaults()
    th["thd"].update(fft=32768)
    th["noise"]["mains"] = 60
    tone = 0.5 * np.sqrt(2) * np.sin(2 * np.pi * E.signals.bin_centred(1000.0, FS, 32768) * t)
    meta = {"tone": True, "f": E.signals.bin_centred(1000.0, FS, 32768), "dbv": -6.0, "channels": "LR", "fft": 32768, "avg": 1,
            "out_wiring": "balanced", "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0,
            "ext_db": [0.0, 0.0], "input_range": 6, "output_range": 8, "overloaded": False, "block_starts": [0]}
    tr = lambda: E.Raw("thd", FS, {c: np.asarray(tone + h, np.float32).reshape(1, -1) for c, h in zip("LR", hum)}, dict(meta))  # noqa: E731
    assert said(E.analyse_thd(tr(), th))
    lt = LiveBench.__new__(LiveBench)
    lt.meas, lt.raw = "thd", tr
    assert not said(lt.analyse(th)) and said(lt.analyse(th))


def test_a_mains_read_off_the_other_nominal_is_named_by_its_nominal():
    """tones-01-b6-2: a 50 Hz family standing at 50.6 Hz (or 49.4) on a project at 60: the check said 'the mains here
    reads 50 Hz' while the headline, Other peaks and the readings named 51 Hz (49 Hz). All name the nominal, the one
    Mains can be set to."""
    from app.headline import headline
    s = ST.defaults()
    s["noise"].update(fft=32768, avg=1, mains=60)
    t = np.arange(32768) / FS
    for fam in (49.4, 50.6):
        x = sum(v * np.sqrt(2) * np.sin(2 * np.pi * k * fam * t + 0.3) for k, v in ((1, 1e-4), (2, 3e-5), (3, 5e-5)))
        rng = np.random.default_rng(11)
        r = E.analyse_noise(_inputs_raw([x + _white(rng, 32768) for _ in "LR"], 32768), s)
        assert any("Set Mains to 50 Hz" in k["text"] for k in r["checks"]), fam
        assert "stand at 50 Hz, not the project’s 60" in headline("noise", r)["text"], fam
        named = [sp["what"] for sp in r["channels"]["L"]["spurs"] if sp["what"].startswith("mains")]
        assert named and all(w.endswith("(50 Hz)") for w in named), (fam, named)
        rows = {row[0]: row[1:] for row in readings_rows("noise", r)}
        assert rows["Hum is mostly"][0].startswith("not read: the mains reads 50 Hz, not the project’s 60"), fam


def test_level_and_distortion_says_the_mains_reads_at_the_other_nominal():
    """tones2-1: the same 50 Hz hum on a 1 kHz tone, project at 60: 'THD+N is made of' read noise 100 %, no check."""
    from app.headline import headline
    hum = [(50.0, 1e-4), (100.0, 3e-5), (150.0, 5e-5)]
    r = measured(hum, "thd", fft=32768, range=0, level=-6.0, xtalk="Off")
    assert any("Set Mains to 50 Hz" in k["text"] for k in r["checks"])
    m = r["channels"]["L"]["made"]
    assert m["humOther"] == pytest.approx(50.0, abs=0.05) and m["most"] == "humNoise" and m["share"]["noise"] is None and m["share"]["humNoise"] > 0.99
    assert all(sp["what"] != "spur" for sp in r["channels"]["L"]["spurs"] if min(abs(sp["hz"] - k * 50.0) for k in (1, 2, 3)) < 1.0)
    assert "hum and noise (the mains reads 50 Hz, not the project’s 60)" in headline("thd", r)["text"]
    rows = {row[0]: row[1:] for row in readings_rows("thd", r)}
    assert rows["THD+N is made of: noise"][0] == "—" and rows["THD+N is made of: hum and noise, not told apart"][0].startswith("100 %")
    # a tone of its own at 50 Hz (or 100) is the tone, not a mains: no check
    for f in (50.0, 100.0):
        r = measured(None, "thd", fft=32768, range=0, level=-6.0, xtalk="Off", freq=f)
        assert not any("Set Mains" in k["text"] for k in r["checks"]) and not r["channels"]["L"]["made"].get("humOther"), f


def test_noise_alone_seldom_reads_a_mains_and_ripple_reads_it_from_its_own_lines():
    """tones2-18: a single bin 10 dB over the median within 1.5 Hz 'found' a mains in 1 to 2.7 % of noise-only spectra
    (the skirt of a line outside the search too); with ripple only (120 and 240 Hz) the multiples were then sought off
    their lines and one was lost. The clearest multiple, a peak, through a gate set at 1 in 1000."""
    n = 32768
    found = 0
    for seed in range(400):
        x = _white(np.random.default_rng(7000 + seed), n).astype(np.float32).astype(float)
        found += E.measured_mains(M.spectrum(x, FS, "hann"), 60.0) is not None
    assert found <= 2, found
    t = np.arange(n) / FS
    hum = sum(v * np.sqrt(2) * np.sin(2 * np.pi * f * t + 0.3) for f, v in ((120.0, 10e-6), (240.0, 5e-6)))
    for seed in (921, 932):                                   # 'mains' at 57.86 and 62.26 Hz; the 240 Hz line lost
        sp = M.spectrum((hum + _white(np.random.default_rng(5000 + seed), n)).astype(np.float32).astype(float), FS, "hann")
        mm = E.measured_mains(sp, 60.0)
        assert mm is None or abs(mm - 60.0) < 0.05, (seed, mm)
        assert sorted(l["n"] for l in E.hum_split(sp, mm or 60.0, 20.0, 20000.0, "none")["lines"]) == [2, 4], seed
    # a line's skirt from outside the search is a slope, not the mains: 50 Hz alone, looked for at 60
    sp = M.spectrum(1e-4 * np.sqrt(2) * np.sin(2 * np.pi * 50.0 * t) + _white(np.random.default_rng(3), n), FS, "hann")
    assert E.measured_mains(sp, 60.0) is None and E.measured_mains(sp, 50.0) == pytest.approx(50.0, abs=0.02)


def test_other_peaks_names_the_multiples_of_the_mains_as_read():
    """tones2-24: a buzz of multiples 1 to 20 of a mains really at 59.95 Hz: Noise & hum counted all twenty as hum while
    Other peaks called the high ones 'spur' (named against the nominal 60)."""
    for n in (131072, 262144):
        t = np.arange(n) / FS
        x = sum(1e-5 * np.sqrt(2) * np.sin(2 * np.pi * k * 59.95 * t + 0.3) for k in range(1, 21)) + _white(np.random.default_rng(2), n)
        raw = E.Raw("noise", FS, {"L": x.reshape(1, n).astype(np.float32), "R": x.reshape(1, n).astype(np.float32)},
                    {"input_range": 0, "fft": n, "avg": 1, "overloaded": False, "block_starts": [0], "block_segments": [0], "in_wiring": "balanced", "load_ohms": 0.0})
        s = ST.defaults()
        s["noise"].update(fft=n)
        ch = E.analyse_noise(raw, s)["channels"]["L"]
        assert len(ch["humLines"]) == 20 and len(ch["spurs"]) == 10, n
        for sp in ch["spurs"]:
            k = round(sp["hz"] / 59.95)
            assert sp["what"] == f"mains × {k}", (n, sp)


def _density_controller(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_noise=2e-5))
    c.new_project("Density", {"dut": "device", "device": "A line stage"})
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "xtalk": "Off"}})
    c.connect()
    return c


def _density_run(c, m):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the density test")
    j = c.wait_job(c.run(m)["id"], 300)
    assert j["state"] == "done", j.get("error")
    return c.run_record(j["runIds"][-1])["results"]


def _step(text):
    """The step a printed figure is rounded to: 140 -> 10, 142 -> 1, 141.7 -> 0.1."""
    t = text.split()[0]
    if "." in t:
        return 10.0 ** -len(t.split(".")[1])
    z = len(t) - len(t.rstrip("0"))
    return 10.0 ** z


def test_the_noise_density_is_printed_no_finer_than_the_reading_resolves(tmp_path):
    """Audit reports2-25: the density at 1 kHz is the median of a third octave's clean bins, which at FFT 8192 and one
    average read anywhere from 99 to 300 nV/√Hz for noise of 142, printed to 0.01. Each figure now carries its 95 %
    half-width and is printed to the smallest power of ten at least a tenth of it; the truth lies within it."""
    from app.readings import density_text
    assert density_text(141.7, 87.0) == "140 nV/√Hz" and density_text(141.7, 8.0) == "142 nV/√Hz"
    assert density_text(141.7, None) == "142 nV/√Hz" and density_text(14.17, None) == "14.2 nV/√Hz" and density_text(None, 3.0) == "—"
    c = _density_controller(tmp_path)
    try:
        c.patch_settings({"noise": {"fft": 8192, "avg": 1}})
        got = []
        for _ in range(24):
            r = _density_run(c, "noise")
            d = r["channels"]["L"]["density"]
            got.append((d["at"]["1000"], d["atHw"]["1000"], r["channels"]["L"]["rms"]))
        truth = 10 ** (np.mean([g[2] for g in got]) / 20) / np.sqrt(20000 - 20) * 1e9
        assert truth == pytest.approx(141.7, abs=1.0)
        for v, hw, _ in got:
            assert hw > 0 and _step(density_text(v, hw)) >= hw / 10 - 1e-9, (v, hw, density_text(v, hw))
        # about 95 % within: 112 and 114 of 120 runs with the skirts masked to the floor and to the ring beside each
        # line, so 21 of these 24 is within the binomial's own scatter (the mask now keeps the noise-only multiples'
        # neighbours, more bins, a narrower half-width)
        assert sum(abs(v - truth) <= hw for v, hw, _ in got) >= 21
        c.patch_settings({"noise": {"fft": 32768, "avg": 8}})
        d = _density_run(c, "noise")["channels"]["L"]["density"]
        assert 1.0 <= d["atHw"]["1000"] < 10.0 and _step(density_text(d["at"]["1000"], d["atHw"]["1000"])) == 1.0
        # the readings' row with the tone on follows the same rule (a 400 Hz tone, its harmonics clear of 1 kHz's third octave)
        c.patch_settings({"thd": {"freq": 400.0, "fft": 32768}})
        r = _density_run(c, "thd")
        row = next(q for q in readings_rows("thd", r) if q[0] == "Noise spectral density at 1 kHz, tone on")
        d = r["channels"]["L"]["density"]
        assert row[1] == density_text(d["at"]["1000"], d["atHw"]["1000"]) and _step(row[1]) >= d["atHw"]["1000"] / 10
    finally:
        c.shutdown()


def test_spurs_and_hum_lines_from_noise_alone_are_held_to_one_measurement_in_1000():
    """tones2-13: Other peaks listed a spur in 4.5 to 5 % of clean spectra (gated at 1 in 20 spectra) and hum_split a
    hum line in 0.5 % (1 in 100), against ruling 4's 0.1 % a measurement; both are now one in 2000 spectra, the two
    channels sharing 0.1 %. A clean bin-centred 1 kHz tone at 0 dBV over -116.7 dBV of noise, and the noise alone, FFT
    32768: seeded, so the counts are fixed."""
    n = N
    f0 = round(1000.0 / (FS / n)) * FS / n
    t = np.arange(n) / FS
    tone = np.sqrt(2) * np.sin(2 * np.pi * f0 * t)
    spur_tone = spur_noise = hum = 0
    for seed in range(400):
        nz = _white(np.random.default_rng(1000 + seed), n)
        sp_t = M.spectrum((tone + nz).astype(np.float32).astype(float), FS, "hann")
        sp_n = M.spectrum(nz.astype(np.float32).astype(float), FS, "hann")
        spur_tone += len(E.spurs(sp_t, f0, 60.0)) > 0
        spur_noise += len(E.spurs(sp_n, None, 60.0)) > 0
        hum += len(E.hum_split(sp_n, 60.0, 20.0, 20000.0, "none")["lines"]) > 0
    assert spur_tone <= 2 and spur_noise <= 2 and hum <= 2, (spur_tone, spur_noise, hum)
    # a line 16 dB over a bin's noise on one spectrum is still listed
    sp = M.spectrum(_white(np.random.default_rng(5), n) + 10 ** (-116.7 / 20) * np.sqrt((FS / 2) / 19980.0) * np.sqrt(2 * 1.5 / (n / 2)) * 10 ** (16 / 20) * np.sqrt(2)
                    * np.sin(2 * np.pi * 5000.0 * t), FS, "hann")
    assert any(abs(s["hz"] - 5000.0) < 5 for s in E.spurs(sp, None, 60.0))


def _noise_raw(fft, avg, lines, floor_dbv=-110.0, seed=7):
    rng = np.random.default_rng(seed)
    n = fft * avg
    t = np.arange(n) / FS
    arr = {}
    for k, c in enumerate("LR"):
        x = _white(rng, n, floor_dbv)
        for f, v in lines:
            x = x + v * np.sqrt(2) * np.sin(2 * np.pi * f * t + 0.3 + 0.7 * k)
        arr[c] = x.reshape(avg, fft).astype(np.float32)
    meta = {"input_range": 0, "fft": fft, "avg": avg, "overloaded": False, "block_starts": [i * fft for i in range(avg)],
            "block_segments": [0] * avg, "in_wiring": "balanced", "load_ohms": 0.0}
    return E.Raw("noise", FS, arr, meta)


def test_the_hiss_beside_a_strong_hum_is_the_hiss_not_the_hum_s_skirt():
    """tones2-3: hiss built in at -110.0 dBV, hum at 59.97, 60.02 or 50.03 Hz (never on a bin) with its 2nd and 3rd
    multiples. Hiss was the band less the hum's lobes, so each line's skirt past its lobe read as hiss (Hann: 6 to 26 dB
    high, Rectangle 31) and the figure was held 60 dB under the total. Now: within 0.5 dB through the low-skirt windows;
    through Rectangle and Bartlett within a dB or a dash with the reason; the 100 Hz density within 15 % (or its own
    stated half-width) or a dash."""
    truth_d = 10 ** (-110.0 / 20) / np.sqrt(19980) * 1e9
    cases = [(32768, 1, "Hann"), (32768, 4, "Hann"), (131072, 1, "Hann"), (32768, 4, "Blackman-Harris"), (32768, 4, "Kaiser 14"),
             (32768, 4, "Rectangle"), (32768, 4, "Bartlett")]
    covered = 0
    for hum_dbv in (-60.0, -50.0):                     # -58.7 and -48.7 dBV with the 2nd and 3rd
        v = 10 ** (hum_dbv / 20)
        for mains in (59.97, 60.02, 50.03):
            lines = [(mains, v), (2 * mains, 0.5 * v), (3 * mains, 0.3 * v)]
            hum_true = 10 * np.log10(sum(a * a for _, a in lines))
            for fft, avg, win in cases:
                s = ST.validate_patch(ST.defaults(), {"noise": {"fft": fft, "avg": avg, "mains": 50 if mains < 55 else 60, "win": win}})
                r = E.analyse_noise(_noise_raw(fft, avg, lines), s)
                L = r["channels"]["L"]
                why = (hum_dbv, mains, fft, avg, win, L["hiss"], L["hum"])
                assert L["hum"] == pytest.approx(hum_true, abs=0.1), why
                if win in ("Rectangle", "Bartlett"):
                    assert (L["hiss"] is None and L["hissCovered"]) or abs(L["hiss"] + 110.0) <= 1.0, why
                    if L["hiss"] is None:
                        covered += 1
                        row = {row[0]: row[1:] for row in readings_rows("noise", r)}["Hiss (the rest)"]
                        assert row[0].startswith("— (the hum’s skirts through this window hide the hiss"), row
                else:
                    assert L["hiss"] is not None and abs(L["hiss"] + 110.0) <= 0.5, why
                # the 100 Hz figure: within 15 %, or within the 95 % half-width it gives itself (16 bins in a third of
                # an octave at one average scatter by a quarter with no hum at all), or a dash
                d, hw = L["density"]["at"]["100"], L["density"]["atHw"]["100"]
                assert d is None or abs(d - truth_d) <= max(0.15 * truth_d, hw), (why, d, hw, truth_d)
    assert covered >= 1                                 # Rectangle at -48.7 dBV: the skirts cover the band


def test_the_hiss_beside_a_strong_hum_through_the_kaiser_windows_and_over_a_pink_floor():
    """tones2-3 (again): the Kaiser windows' skirts were modelled from a 1024-point transform and taken as nothing past
    512 bins, so a strong hum's far skirt read as hiss: Kaiser 5 read -110 dBV of hiss as -83.5 with -18.7 dBV of hum,
    Kaiser 7 as -98.3, and neither gave a dash. And the floor put under the skirts was the block medians read flat, so a
    pink hiss (rising toward the bass, where the skirts are) read 2 dB low through Kaiser 7 and 1 dB high through Hann.
    Now: within 0.5 dB or a dash with hissCovered, at every hum, white or pink."""
    for hum_dbv in (-60.0, -50.0, -40.0, -30.0, -20.0):        # -58.7 to -18.7 dBV with the 2nd and 3rd
        v = 10 ** (hum_dbv / 20)
        lines = [(59.97, v), (2 * 59.97, 0.5 * v), (3 * 59.97, 0.3 * v)]
        for win in ("Kaiser 5", "Kaiser 7"):
            s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 4, "mains": 60, "win": win}})
            L = E.analyse_noise(_noise_raw(32768, 4, lines), s)["channels"]["L"]
            why = (hum_dbv, win, L["hiss"], L["hissCovered"])
            assert (L["hiss"] is None and L["hissCovered"]) or abs(L["hiss"] + 110.0) <= 0.5, why
            if hum_dbv == -60.0:
                assert L["hiss"] is not None, why        # a modest hum leaves the hiss to read
    # pink hiss: the truth is the same record read with no hum in it
    n = 32768 * 4
    t = np.arange(n) / FS
    for seed in (0, 1):
        rng = np.random.default_rng(seed)
        arr0, arr1 = {}, {}
        for k, c in enumerate("LR"):
            w = rng.normal(0, 1, n)
            X = np.fft.rfft(w)
            f = np.fft.rfftfreq(n, 1 / FS)
            f[0] = f[1]
            w = np.fft.irfft(X / np.sqrt(f / 1000.0), n)
            w *= 10 ** (-110.0 / 20) * np.sqrt((FS / 2) / 19980.0) / np.std(w)
            x = w + sum(a * np.sqrt(2) * np.sin(2 * np.pi * hz * t + 0.3 + 0.7 * k)
                        for hz, a in ((59.97, 10 ** (-50 / 20)), (119.94, 10 ** (-56 / 20)), (179.91, 10 ** (-60 / 20))))
            arr0[c] = w.reshape(4, 32768).astype(np.float32)
            arr1[c] = x.reshape(4, 32768).astype(np.float32)
        meta = {"input_range": 0, "fft": 32768, "avg": 4, "overloaded": False, "block_starts": [i * 32768 for i in range(4)],
                "block_segments": [0] * 4, "in_wiring": "balanced", "load_ohms": 0.0}
        for win in ("Hann", "Kaiser 7", "Blackman-Harris"):
            s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 4, "mains": 60, "win": win}})
            truth = E.analyse_noise(E.Raw("noise", FS, arr0, meta), s)["channels"]["L"]["rms"]
            L = E.analyse_noise(E.Raw("noise", FS, arr1, meta), s)["channels"]["L"]
            why = (seed, win, L["hiss"], truth)
            assert (L["hiss"] is None and L["hissCovered"]) or abs(L["hiss"] - truth) <= 0.5, why


def test_the_kaiser_windows_far_skirts_are_modelled():
    """The Kaiser windows' leakage far out: the window's own transform at the length in use, not nothing (it was 0
    past 512 bins); since the long-window model was retired (decision 2A) it is that transform, to a part in 10^6."""
    for name in ("kaiser5", "kaiser7", "kaiser14"):
        n, pad = 65536, 4
        W = np.abs(np.fft.rfft(M.window(name, n), n * pad))
        W /= W[0]
        for nu in (300.25, 600.5, 1000.25, 5000.5):         # on the padded transform's grid, well short of N / 2
            true = W[int(round(nu * pad))]
            assert float(M.leak_ratio(name, n, nu)) == pytest.approx(true, rel=1e-6), (name, nu)
