"""What the review of the analogue program held in place: the live count of averages as ruled (the window's own
overlap correlation, Welch's count), Level & distortion's readings unchanged by the work that made it fast again at
large sizes, and the window caches safe from two threads at once."""
import hashlib
import json
import math
import sys
import threading
import time
import tracemalloc

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import measure as M

FS = 48000


def _faster_hop(fft):
    """The live Faster rate's hop (the controller's: an eighth of the block or a quarter second, whichever is more)."""
    return max(256, min(fft, max(fft // 8, FS // 4)))


def _live_blocks(x, fft, n):
    hop = _faster_hop(fft)
    starts = [i * hop for i in range(n)]
    return [x[s:s + fft] for s in starts], starts


def _exp_setting(avg_type, fft):
    """(Averages, blocks held): Power 8 blocks; Exponential Averages 8 at 32,768 points and 4 at 65,536, holding
    EXP_KEEP time constants of blocks (the settings the count was measured at)."""
    avg = 8 if avg_type == "Power" or fft == 32768 else 4
    n = avg if avg_type == "Power" else max(1, min(avg * E.EXP_KEEP, E.MAX_FRAMES // fft))
    return avg, n


def _welch(win, fft, hop, n, weights=None):
    """Welch's count worked out here from the window itself, independently of the program: (sum a)^2 over
    sum_i sum_j a_i a_j c(|i - j| hop)^2, c the overlap correlation."""
    w = M.window(win, fft)
    a = np.ones(n) if weights is None else np.asarray(weights, dtype=float)
    ww = float(np.dot(w, w))
    c = [1.0] + [float(np.dot(w[:fft - k * hop], w[k * hop:]) / ww) if k * hop < fft else 0.0 for k in range(1, n)]
    den = sum(a[i] * a[j] * c[abs(i - j)] ** 2 for i in range(n) for j in range(n))
    return float(a.sum() ** 2 / den)


# The counts the review measured (the count report's table): (window, FFT, averaging) -> the count used
RULED = {("hann", 32768, "Power"): 6, ("hann", 65536, "Power"): 3,
         ("blackmanharris", 32768, "Power"): 8, ("blackmanharris", 65536, "Power"): 4,
         ("flattop", 32768, "Power"): 8, ("flattop", 65536, "Power"): 7,
         ("hann", 32768, "Exponential"): 11, ("hann", 65536, "Exponential"): 3,
         ("blackmanharris", 32768, "Exponential"): 14, ("blackmanharris", 65536, "Exponential"): 4,
         ("flattop", 32768, "Exponential"): 14, ("flattop", 65536, "Exponential"): 6}


@pytest.mark.parametrize("win,fft,avg_type", sorted(RULED))
def test_live_count_is_the_windows_exact_figure(win, fft, avg_type):
    # the owner's ruling: live blocks at the Faster hop count as Welch's effective number from the window's own overlap
    # correlation, weighted as an exponential average weighs them; not 1 + (N - 1) hop / FFT, and not, under
    # exponential weights, average_spectra's count, which ignores the overlap
    avg, n = _exp_setting(avg_type, fft)
    weights = E.exp_weights({"avgType": avg_type, "avg": avg}, n)
    x = np.random.default_rng(1).standard_normal(_faster_hop(fft) * (n - 1) + fft)
    blocks, starts = _live_blocks(x, fft, n)
    sp = E.effective_averages(M.average_spectra(blocks, FS, win, "power", weights), starts, [0] * n, weights)
    exact = _welch(win, fft, _faster_hop(fft), n, weights)
    assert sp.effective == pytest.approx(exact, rel=1e-9)
    assert sp.averages == max(1, round(exact)) == RULED[(win, fft, avg_type)]
    if avg_type == "Power":
        # the noise readings' block statistics print the same count
        bs = E.block_stats(np.array(blocks), FS, win, 20.0, 20000.0, "none", starts, [0] * n)
        assert bs["effective"] == pytest.approx(exact, abs=1e-3) and bs["independent"] == round(exact)


def _old_count(sp, starts, segments=None, weights=None):
    """The count before the ruling, planted to show the simulation below can fail: 1 + (N - 1) hop / FFT, and under
    exponential weights average_spectra's own count (it returned early: N blocks were not N averages there)."""
    n = int(sp.averages)
    if n < 2 or not starts or len(starts) != n:
        return sp
    hop = E.block_hop(starts, segments, sp.nfft)
    if hop < sp.nfft:
        sp.averages = max(1, int(round(1 + (n - 1) * hop / sp.nfft)))
    return sp


DENS = 10e-9                        # V/sqrt(Hz): white noise of this density on each block


def _density_error(count, avg_type, trials=24):
    """Live Noise & hum's density at 10 kHz (a third octave of 3,160 bins, no mains line in it) through Hann at 65,536
    points, as the analysis forms it (power average, the count, the median over the median-to-mean factor), of white
    noise of known density: the error of the mean power it stands for, dB."""
    fft = 65536
    avg, n = _exp_setting(avg_type, fft)
    weights = E.exp_weights({"avgType": avg_type, "avg": avg}, n)
    sig = DENS * math.sqrt(FS / 2)
    rng = np.random.default_rng(20261123)
    got = []
    for _ in range(trials):
        x = sig * rng.standard_normal(_faster_hop(fft) * (n - 1) + fft)
        blocks, starts = _live_blocks(x, fft, n)
        sp = count(M.average_spectra(blocks, FS, "hann", "power", weights), starts, [0] * n, weights)
        got.append(E.noise_density(sp, 0.0, None)["at"]["10000"] * 1e-9)
    return 10.0 * math.log10(float(np.mean(np.square(got))) / DENS ** 2)


@pytest.mark.parametrize("avg_type", ["Power", "Exponential"])
def test_live_noise_density_reads_true(avg_type):
    # with the ruled count the density reads within 0.15 dB of the truth (the review: -0.002 dB under Power, -0.08 dB
    # under Exponential, the rest the median-to-mean step's chi-squared assumption); the old count reads it 0.25 dB
    # high under Power and 0.36 dB low under Exponential (too few averages, then too many)
    assert abs(_density_error(E.effective_averages, avg_type)) < 0.15
    assert abs(_density_error(_old_count, avg_type)) > 0.15


def _live_noise_through_the_analysis(runs=4):
    """Live Noise & hum, Exponential, Averages 4 at 65,536 points through Hann, as the live bench hands it to the
    analysis: blocks cut at the live bench's own Faster hop (LiveBench._hop) as many as it keeps (LiveBench._keep),
    live meta, through E.ANALYSE["noise"]. (the effective averages printed, the hop, the blocks, the density error dB)"""
    import types
    from app.controller import LiveBench
    fft = 65536
    g = ST.validate_patch(ST.defaults(), {"noise": {"fft": fft, "avg": 4, "avgType": "Exponential", "win": "Hann",
                                                    "liveHop": "Faster"}})
    hop = LiveBench._hop(types.SimpleNamespace(qa=types.SimpleNamespace(sample_rate=FS)), g["noise"])
    m = LiveBench._keep(g["noise"])
    rng = np.random.default_rng(3)
    sig = DENS * math.sqrt(FS / 2)
    got, eff = [], None
    for _ in range(runs):
        arrs = {}
        for c in "LR":
            x = sig * rng.standard_normal(hop * (m - 1) + fft)
            arrs[c] = np.stack([x[i * hop:i * hop + fft] for i in range(m)])
        meta = {"input_range": 0, "fft": fft, "avg": 4, "overloaded": False, "block_starts": [i * hop for i in range(m)],
                "block_segments": [0] * m, "in_wiring": "balanced", "load_ohms": 0.0, "live": True}
        r = E.ANALYSE["noise"](E.Raw("noise", FS, arrs, meta), g)
        eff = r["effectiveAverages"]
        got += [r["channels"][c]["density"]["at"]["10000"] * 1e-9 for c in "LR"]
    return eff, hop, m, 10.0 * math.log10(float(np.mean(np.square(got))) / DENS ** 2)


def test_live_noise_through_the_analysis_reads_true(monkeypatch):
    # the same through the analysis itself, so that the analysis passing the exponential weights and the blocks' starts
    # to the count, and the live bench's hop, are held too: the result prints Welch's count for the hop the live bench
    # uses, and the density reads within 0.15 dB of the truth
    eff, hop, m, err = _live_noise_through_the_analysis()
    weights = E.exp_weights({"avgType": "Exponential", "avg": 4}, m)
    assert eff == pytest.approx(_welch("hann", 65536, hop, m, weights), abs=1e-3)
    assert abs(err) < 0.15
    # planted: the count before the ruling (7 averages for 16 overlapping blocks) reads it 0.36 dB low
    monkeypatch.setattr(E, "effective_averages", _old_count)
    assert abs(_live_noise_through_the_analysis()[3]) > 0.15


# ---- Level & distortion read exactly as before the speed work ---------------------------------------------------------

def _thd_raw(f0, noise_v, harmonics=True, fft=32768, blocks=2, seed=7):
    """A Level & distortion run's recording, made here: a 0 dBV tone at f0 (between bins unless f0 is on one), H2 at
    -100 and H3 at -110 dBc (or none), hum at 50 and 150 Hz, white noise noise_v a sample."""
    hd = 1.0 if harmonics else 0.0
    rng = np.random.default_rng(seed)
    t = np.arange(blocks * fft) / FS
    arr = {}
    for c in "LR":
        x = (math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3) + hd * 1e-5 * math.sqrt(2) * np.sin(4 * np.pi * f0 * t + 1.0)
             + hd * 10 ** -5.5 * math.sqrt(2) * np.sin(6 * np.pi * f0 * t + 2.0) + 2e-6 * np.sin(2 * np.pi * 50.0 * t)
             + 1e-6 * np.sin(2 * np.pi * 150.0 * t + 0.5) + noise_v * rng.standard_normal(len(t)))
        arr[c] = x.reshape(blocks, fft)
    meta = {"tone": True, "f": f0, "dbv": 0.0, "channels": "LR", "fft": fft, "avg": blocks, "out_wiring": "balanced",
            "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0],
            "input_range": 6, "output_range": -2, "overloaded": False, "block_starts": [i * fft for i in range(blocks)]}
    return E.Raw("thd", FS, arr, meta)


def _noise_raw(fft=32768, blocks=2, seed=8):
    """A Noise & hum run's recording: white noise, hum, and a tone standing clear in the band (for the leakage message)."""
    rng = np.random.default_rng(seed)
    t = np.arange(blocks * fft) / FS
    arr = {c: (1e-6 * np.sin(2 * np.pi * 50.0 * t) + 1e-3 * np.sin(2 * np.pi * 3001.3 * t)
               + 3e-7 * rng.standard_normal(len(t))).reshape(blocks, fft) for c in "LR"}
    meta = {"input_range": 0, "fft": fft, "avg": blocks, "overloaded": False, "block_starts": [i * fft for i in range(blocks)],
            "block_segments": [0] * blocks, "in_wiring": "balanced", "load_ohms": 0.0}
    return E.Raw("noise", FS, arr, meta)


def _jd(o):
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


CASES = [("thd", "Hann", 1234.567, 3e-7), ("thd", "Blackman-Harris", 1234.567, 3e-7), ("thd", "Flat top", 997.3, 3e-7),
         ("thd", "Kaiser 14", 1000.48828125, 3e-7), ("thd", "Equiripple", 1234.567, 3e-7), ("thd", "Kaiser 7", 1234.567, 3e-7),
         ("thd", "Equiripple", 997.3, 1e-8, False), ("thd", "Kaiser 14", 1234.567, 1e-8, False),
         ("noise", "Hann", None, None), ("noise", "Equiripple", None, None)]

# sha256 of each case's whole result (graph included), worked out by the code before the speed work (the review's
# commit), and THD+N on the left (Level & distortion) as a figure to read beside it when a digest differs. A
# deliberate change to a reading changes these with it, and says so in docs/changes.md. The five cases off a bin moved
# in 0.23.0 by words alone: their check's "Round to the FFT" became "Round to FFT bin" (the terminology, part 1)
GOLDEN = {
    "thd Hann 1234.57": ("9babc1840b758dc5611de5e08bce7512bf94db70d69cf9836d5401b46b7625aa", -99.489),
    "thd Blackman-Harris 1234.57": ("aff45db0b1e4de06e94bf3ad1b408a93c5e02da1134416f53fac03b3ee4858fd", -99.489),
    "thd Flat top 997.3": ("2518c39516993043e7fec470ce337cfa85f76af16ea3192563d463be961bb54f", None),
    "thd Kaiser 14 1000.49": ("190692fb14f055025ba5a076e7849188e2cdf1ac9537aaed17b6029a346ab1ab", -99.484),
    "thd Equiripple 1234.57": ("0ddb0e8c32236a6bec446e827ebdd18d1fd5238d6e740063f22bd385373e653a", -99.488),
    "thd Kaiser 7 1234.57": ("9328d308dfb8d6bce34512245fe791c57f0ef4cfc2a225c5b9ef47a747722164", -99.489),
    "thd Equiripple 997.3 pure": ("aa3dcc60cd7baa5d41bbbf97ab80cb52a5449dc59059784e8dc5f2b908171bac", -116.017),
    "thd Kaiser 14 1234.57 pure": ("715ebd973ca9b7642b582d51e83304795482ba6604923e37a273c9493435c858", -116.019),
    "noise Hann": ("3bd8d3914b410f8b138baeed009dbdec096627ca0f8d5da755137c8b33ae82ca", None),
    "noise Equiripple": ("fe1cb586c8973cff956d70c1f4dd1b42d24553b0363de5fcca56b9540f0d9147", None),
}


# (and why a check is not confirmed, its reason: a code beside its words, never a figure)
CHECK_FIELDS = ("id", "outcome", "affects", "channel", "reason", "reasons")


def _digest(case):
    meas, win, f0, noise_v = case[:4]
    raw = _thd_raw(f0, noise_v, *case[4:]) if meas == "thd" else _noise_raw()
    s = ST.validate_patch(ST.defaults(), {meas: {"win": win, "fft": 32768, "avg": 2}})
    r = E.ANALYSE[meas](raw, s)
    # what each check bears on (its id, outcome, the figures and channel it affects) is said beside it, never a figure:
    # hashed as before it was given
    kept = dict(r, checks=[{k: v for k, v in c.items() if k not in CHECK_FIELDS} for c in r.get("checks") or []])
    # (0.52.0) a channel's figures as measured, kept beside the stored ones for grading, are hashed as before they were
    # given: the stored figures are the ones this test holds
    if isinstance(kept.get("channels"), dict):
        kept["channels"] = {c: ({k: v for k, v in ch.items() if k != "exact"} if isinstance(ch, dict) else ch)
                            for c, ch in kept["channels"].items()}
    text = json.dumps(kept, sort_keys=True, default=_jd)
    return hashlib.sha256(text.encode()).hexdigest(), r


def _case_key(case):
    meas, win, f0 = case[:3]
    return (f"{meas} {win} {f0:g}" + (" pure" if case[4:] == (False,) else "")) if f0 else f"{meas} {win}"


READING_KEYS = {"thd": ("level", "thd", "thdn", "snr", "noiseLevel", "leakageDbc"),
                "noise": ("rms", "a", "c", "itu468", "snr")}


def _readings(r, c, meas):
    """A channel's readings as the result prints them: the main figures, the densities at 100 Hz, 1 kHz and 10 kHz,
    and the names of the readings the leakage message flags."""
    ch = r["channels"][c]
    dens = (ch.get("density") or {}).get("at") or {}
    flags = sorted((ch.get("leakLimited") or {}).get("readings") or [])
    return [ch.get(k) for k in READING_KEYS[meas]] + [dens.get(f) for f in ("100", "1000", "10000")] + [flags]


# The same cases' readings from the same code, beside the digests: a digest hashes every float of the result, so a
# numpy or pocketfft upgrade that moves a last digit anywhere changes it; these say whether any reading moved
READINGS = {
    "thd Hann 1234.57": {"L": [0.0, -99.59, -99.489, 115.877, -115.877, -128.72, 2.191, None, 1.906, ["thdn"]],
        "R": [-0.0, -99.588, -99.488, 115.883, -115.883, -128.71, 2.467, None, 1.975, ["thdn"]]},
    "thd Blackman-Harris 1234.57": {"L": [0.0, -99.589, -99.489, None, None, -112.16, None, None, None, ["H2", "H3", "thdn"]],
        "R": [-0.0, -99.587, -99.487, None, None, -112.16, None, None, None, ["H2", "H3", "thdn"]]},
    "thd Flat top 997.3": {"L": [-0.0, -99.586, None, None, None, -93.64, None, None, None, ["H2", "H3"]],
        "R": [-0.0, -99.586, None, None, None, -93.64, None, None, None, ["H2", "H3"]]},
    "thd Kaiser 14 1000.49": {"L": [0.0, -99.585, -99.484, 115.875, -115.875, -141.02, 2.36, None, 1.898, ["thdn"]],
        "R": [0.0, -99.587, -99.487, 115.883, -115.883, -141.02, 2.748, None, 1.958, ["thdn"]]},
    "thd Equiripple 1234.57": {"L": [0.0, -99.589, -99.488, 115.853, -115.853, -133.78, None, None, None, ["H2", "H3", "thdn"]],
        "R": [-0.0, -99.586, -99.485, 115.866, -115.866, -133.49, None, None, None, ["H2", "H3", "thdn"]]},
    "thd Kaiser 7 1234.57": {"L": [0.0, -99.59, -99.489, 115.877, -115.877, -128.72, 2.191, None, 1.906, ["thdn"]],
        "R": [-0.0, -99.588, -99.488, 115.883, -115.883, -128.71, 2.467, None, 1.975, ["thdn"]]},
    "thd Equiripple 997.3 pure": {"L": [-0.0, None, -116.017, 116.017, -116.017, -132.98, None, None, None, ["thdn"]],
        "R": [-0.0, None, -116.016, 116.016, -116.016, -133.08, None, None, None, ["thdn"]]},
    "thd Kaiser 14 1234.57 pure": {"L": [0.0, None, -116.019, 116.019, -116.019, -129.51, None, None, None, ["thdn"]],
        "R": [-0.0, None, -116.019, 116.019, -116.019, -129.51, None, None, None, ["thdn"]]},
    "noise Hann": {"L": [-63.01, -61.782, -63.462, -54.372, 63.01, 2.341, 1.856, 1.901, []],
        "R": [-63.01, -61.782, -63.462, -54.372, 63.01, 2.187, 2.003, 1.936, []]},
    "noise Equiripple": {"L": [-63.01, -61.782, -63.462, -54.372, 63.01, None, 1.632, 1.897, []],
        "R": [-63.01, -61.782, -63.462, -54.372, 63.01, None, 1.806, 1.926, []]},
}


def _step(v):
    """One unit in the last digit v is printed to (a hundredth of a dB at the coarsest)."""
    s = repr(float(v))
    return 10.0 ** -max(len(s.split(".")[1]) if "." in s and "e" not in s else 0, 2)


def _readings_differ(got, want):
    """The readings that differ by more than one unit in their last printed digit (a rounding a library's last digit
    can flip), or where a dash or a flag came or went: [(index, got, want)]."""
    out = []
    for i, (a, b) in enumerate(zip(got, want)):
        if isinstance(b, list) or a is None or b is None:
            if a != b:
                out.append((i, a, b))
        elif abs(float(a) - float(b)) > _step(b) * 1.0001:
            out.append((i, a, b))
    return out


def test_readings_compare_finds_a_moved_reading():
    want = [0.0, -99.59, -99.489, 115.877, -115.877, -128.72, 2.191, None, 1.906, ["thdn"]]
    assert _readings_differ(list(want), want) == []
    assert _readings_differ([0.0, -99.59, -99.490, 115.877, -115.877, -128.71, 2.191, None, 1.906, ["thdn"]], want) == []
    assert _readings_differ([0.0, -99.59, -99.487, 115.877, -115.877, -128.72, 2.191, None, 1.906, ["thdn"]], want)
    assert _readings_differ([0.0, -99.59, -99.489, 115.877, -115.877, -128.72, None, None, 1.906, ["thdn"]], want)
    assert _readings_differ([0.0, -99.59, -99.489, 115.877, -115.877, -128.72, 2.191, None, 1.906, []], want)
    assert _readings_differ([0.02, -99.59, -99.489, 115.877, -115.877, -128.72, 2.191, None, 1.906, ["thdn"]], want)


@pytest.mark.parametrize("case", CASES, ids=_case_key)
def test_readings_as_before_the_speed_work(case):
    digest, r = _digest(case)
    key = _case_key(case)
    moved = {c: _readings_differ(_readings(r, c, case[0]), READINGS[key][c]) for c in "LR"}
    assert not moved["L"] and not moved["R"], f"readings moved (index, now, before): {moved}"
    # the readings agree to their last printed digit: a digest that differs now is a last digit moved somewhere in
    # the result (the graph, the costs), as a numpy or pocketfft upgrade can move one, or a field outside the readings
    assert digest == GOLDEN[key][0], "the readings agree to their last digit, but the whole result's digest differs"


def test_the_cases_carry_the_leakage_message():
    # the cases above reach the leakage message's exact test (not only its bound), so the digests cover it
    _, r = _digest(("thd", "Equiripple", 997.3, 1e-8, False))
    assert r["channels"]["L"]["leakLimited"] is not None and "thdn" in r["channels"]["L"]["leakLimited"]["readings"]


def test_density_bins_worked_out_once_per_channel(monkeypatch):
    # the density and the leakage message read the same bins: worked out once (twice doubled the analysis's time at a
    # million points, each a line-skirt mask over every bin)
    calls = []
    real = E.density_bins
    monkeypatch.setattr(E, "density_bins", lambda *a, **k: calls.append(1) or real(*a, **k))
    raw = _thd_raw(1234.567, 3e-7)
    E.ANALYSE["thd"](raw, ST.validate_patch(ST.defaults(), {"thd": {"win": "Hann", "fft": 32768, "avg": 2}}))
    assert len(calls) == 2
    calls.clear()
    # (the project's mains at the hum's 50 Hz: at the other nominal the density is read again with both, as it was)
    s = ST.validate_patch(ST.defaults(), {"noise": {"win": "Hann", "fft": 32768, "avg": 2, "mains": 50}})
    r = E.ANALYSE["noise"](_noise_raw(), s)
    assert r["channels"]["L"]["leakLimited"] is None and len(calls) == 2


def _exact_flags(sp, tone_hz, tone_power, reads, phase):
    """engine.leak_limited with measure.leakage_limited run over every bin (no bound first): the reference."""
    out = {}
    t = float(tone_hz) / sp.bin_hz
    lv = 10.0 * math.log10(float(tone_power))
    own = M._LOBE.get(sp.window, 2) + 1
    for name, (bins, floor) in reads.items():
        bins = np.asarray(bins, dtype=float)
        bins = bins[(np.abs(bins - t) > own) & (np.abs(bins + t) > own)]
        if not len(bins) or not floor > 0:
            continue
        fl = 10.0 * math.log10(float(floor))
        summed = name in E.LEAK_SUMMED
        chk = M.leakage_limited(sp.window, sp.nfft, t, lv, bins, fl, scale="power", tone_phase=phase,
                                combine="sum" if summed else "each")
        if chk.any:
            out[name] = {"leakDbc": E.num(float(chk.worst_db) - lv, 1),
                         "floorDbc": E.num((chk.floor_total_db if summed else fl) - lv, 1), "per": "band" if summed else "bin"}
    return out


def test_leakage_message_bound_leaves_every_flag(monkeypatch):
    # the bound only leaves out bins (and sums) the exact test could not flag: every flag and figure as the exact
    # test over every bin gives them, over windows, tones, floors and phases
    rng = np.random.default_rng(11)
    exact_calls = []
    real = M.leakage_limited
    monkeypatch.setattr(M, "leakage_limited", lambda *a, **k: exact_calls.append(len(a[4])) or real(*a, **k))
    checked = flagged = 0
    for win in M.WINDOWS:
        sp = M.spectrum(rng.standard_normal(8192) * 1e-7, FS, win)
        for f in (997.3, 41.3, 15000.2):
            band = np.flatnonzero((sp.f >= 20) & (sp.f <= 20000) & (np.abs(sp.f - f) > 10) & (sp.f > 0))
            k2 = int(2 * f / sp.bin_hz)
            for floor_dbc in (-90, -130, -170, -210):
                for phase in (None, 0.7):
                    fl = 10 ** (floor_dbc / 10)
                    reads = {"thdn": (band, fl), "density:1000": (np.flatnonzero((sp.f > 891) & (sp.f < 1122)), fl),
                             "H2": (np.arange(k2 - 3, k2 + 4), fl)}
                    want = _exact_flags(sp, f, 1.0, reads, phase)
                    assert E.leak_limited(sp, f, 1.0, reads, phase) == want
                    checked += 1
                    flagged += bool(want)
    assert flagged and flagged < checked
    # and the bound did leave work out: THD+N through Hann at 262,144 points (the notch 55 bins either side), the
    # floor 140 dB a bin under the tone, is never tested bin by bin (that was the leakage message's time at a million)
    exact_calls.clear()
    sp = M.spectrum(rng.standard_normal(1 << 18) * 1e-7, FS, "hann")
    band = np.flatnonzero((sp.f >= 20) & (sp.f <= 20000) & (np.abs(sp.f - 997.3) > 10))
    assert E.leak_limited(sp, 997.3, 1.0, {"thdn": (band, 1e-14)}, None) == {} and exact_calls == []


@pytest.mark.parametrize("win", M.WINDOWS)
def test_leak_bound_bounds_the_leak(win):
    rng = np.random.default_rng(5)
    for n in (64, 1001, 4096, 32768):
        x = np.concatenate((rng.uniform(-3 * n, 3 * n, 4000), rng.uniform(-30, 30, 2000), np.arange(0, n, 0.37)))
        assert np.all(M.leak_bound(win, n, x) >= M.leak_ratio(win, n, x))


@pytest.mark.parametrize("win", ["rect", "kaiser14", "equiripple"])
def test_leak_bound_bounds_the_leak_over_many_chunks(win):
    # at 262,144 points the table (1,048,599 samples) is read in five chunks from its far end, the running maximum
    # carried from each to the next: the bound holds over every bin, and between bins near the tone and far out
    n = 1 << 18
    tab = M._leak_table(win, n)
    assert len(tab) > 4 * M._LEAK_BOUND_CHUNK
    rng = np.random.default_rng(6)
    x = np.concatenate((np.arange(n // 2 + 1, dtype=float), rng.uniform(0, n / 2, 20000), rng.uniform(-200, 200, 4000)))
    assert np.all(M.leak_bound(win, n, x) >= M.leak_ratio(win, n, x))


def test_leak_envelope_is_the_same_in_any_chunks(monkeypatch):
    # the envelope worked out a few hundred samples at a time equals the one worked out in one piece, digit for digit:
    # a running maximum not carried (or carried wrong) between chunks would put the bound under the leak far out
    for win in M.WINDOWS:
        for n in (4096, 4095):
            M._LEAK_BOUNDS.pop((win, n), None)
            monkeypatch.setattr(M, "_LEAK_BOUND_CHUNK", 1 << 30)
            d1, e1 = M._leak_envelope(win, n)
            M._LEAK_BOUNDS.pop((win, n), None)
            monkeypatch.setattr(M, "_LEAK_BOUND_CHUNK", 777)
            d2, e2 = M._leak_envelope(win, n)
            M._LEAK_BOUNDS.pop((win, n), None)
            assert np.array_equal(d1, d2) and np.array_equal(e1, e2), (win, n)


def test_row_medians_are_nanmedians():
    rng = np.random.default_rng(1)
    for _ in range(100):
        p = rng.lognormal(size=(int(rng.integers(1, 60)), 64)) * 10.0 ** int(rng.integers(-20, 0))
        p[rng.random(p.shape) < rng.random() * 0.7] = np.nan
        p = p[np.sum(~np.isnan(p), axis=1) >= 1]
        assert np.array_equal(E._row_medians(p), np.array([np.nanmedian(r) for r in p]))


def _complex_table(name, n):
    """The leak table as it was made before the speed work: complex for every window, its imaginary part kept."""
    w, s1 = M._applied(name, n)
    st, g = M.LEAK_TABLE_STEPS, M.LEAK_TABLE_TAPS // 2 + 1
    count = (n // 2 + 1) * st + 2 * g + 1
    i = np.arange(count) - g
    tab = np.empty(count, dtype=complex)
    j = np.arange(n)
    for p in range(st):
        sel = np.flatnonzero(i % st == p)
        m = (i[sel] - p) // st
        d = p / st
        Y = np.fft.fft(w * np.exp(-2j * np.pi * d * j / n)) if p else np.fft.fft(w)
        tab[sel] = Y[m % n] * np.where(m % 2, -1.0, 1.0) * np.exp(1j * np.pi * d)
    return tab / s1


def test_real_tables_hold_the_complex_tables_real_parts():
    # where the window's first sample is zero the table keeps K's real part alone (half the memory at a million
    # points): the same digits as the complex table's real part, and that table's imaginary part only rounding
    for name in M.WINDOWS:
        for n in (64, 1001, 4096):
            old, new = _complex_table(name, n), M._leak_table(name, n)
            if M.window(name, n)[0] == 0.0:
                assert new.dtype == float and np.array_equal(new, old.real), (name, n)
                assert np.max(np.abs(old.imag)) < 1e-15
            else:
                assert new.dtype == complex and np.array_equal(new, old), (name, n)
    assert M._leak_table("hann", 1 << 16).nbytes == M._leak_table("kaiser7", 1 << 16).nbytes // 2


def _kernel_reference(name, n, offset_bins):
    """window_kernel as it was before it worked in chunks and before its tables were real: the whole input at once,
    over the complex table."""
    tab = _complex_table(name, n)
    x = np.asarray(offset_bins, dtype=float)
    flat = x.ravel()
    r = np.round(flat / n)
    xr = flat - n * r
    flip = (r.astype(np.int64) % 2 == 1) if n % 2 else None
    neg = xr < 0
    pos = np.abs(xr) * M.LEAK_TABLE_STEPS + (M.LEAK_TABLE_TAPS // 2 + 1)
    i0 = np.floor(pos)
    t = pos - i0
    i0 = i0.astype(np.int64)
    out = np.empty(len(flat), dtype=complex)
    tq, inv = (np.unique(np.round(t, 13), return_inverse=True) if len(flat) > 4 * M.LEAK_TABLE_TAPS else (None, None))
    if tq is not None and len(tq) <= 8:
        wts = M._lagrange(np.minimum(tq, 1.0 - 1e-16))
        for q in range(len(tq)):
            sel = np.flatnonzero(inv == q) if len(tq) > 1 else slice(None)
            base = i0[sel]
            acc = np.zeros(len(base) if len(tq) > 1 else len(flat), dtype=complex)
            for a, off in enumerate(M._TAP_AT):
                acc += wts[q, a] * tab[base + off]
            out[sel] = acc
    else:
        for s0 in range(0, len(flat), M._LEAK_CHUNK):
            sl = slice(s0, s0 + M._LEAK_CHUNK)
            out[sl] = np.einsum("ij,ij->i", M._lagrange(t[sl]), tab[i0[sl, None] + M._TAP_AT[None, :]])
    out = np.where(neg, np.conj(out), out)
    if flip is not None:
        out = np.where(flip, -out, out)
    return out.reshape(x.shape)


@pytest.mark.parametrize("win", ["hann", "kaiser14", "equiripple", "rect"])
def test_kernel_in_chunks_is_the_kernel_digit_for_digit(win):
    rng = np.random.default_rng(3)
    for n in (1001, 65536):
        for x in (np.arange(n // 2 + 7) - 0.3, np.abs(np.arange(-n // 2, n) - 17) + 0.123456789, np.arange(n) * 1.0,
                  np.arange(n) + 0.25, (np.arange(70000) % 9) * 0.5 + 0.125, rng.uniform(-3 * n, 3 * n, 5000),
                  rng.uniform(-20, 20, 40), np.array(3.7), np.arange(200).reshape(10, 20) - 0.5):
            got, want = M.window_kernel(win, n, x), _kernel_reference(win, n, x)
            assert got.shape == want.shape and np.array_equal(got.real, want.real)
            if M.window(win, n)[0] == 0.0:                 # a real table: no imaginary part but the old one's rounding
                assert not np.any(got.imag) and np.max(np.abs(want.imag), initial=0.0) < 1e-15
            else:
                assert np.array_equal(got, want)


def _traced_peak(fn):
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        fn()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_large_transforms_hold_less_memory():
    # at 262,144 points: the window's costs held 27 window-lengths of doubles at once (now 15), the leakage table's
    # making 13.5 beside the table (now 8.5), and the kernel over every bin 13 doubles an offset (now a chunk's worth)
    n = 1 << 18
    w = M.window("hann", n)
    assert _traced_peak(lambda: M.window_costs_of(w, "hann")) < 18 * 8 * n
    M._LEAK_TABLES.pop(("hann", n), None)
    tab_bytes = ((n // 2 + 1) * M.LEAK_TABLE_STEPS + 2 * (M.LEAK_TABLE_TAPS // 2 + 1) + 1) * 16
    assert _traced_peak(lambda: M._leak_table("hann", n)) - tab_bytes < 10 * 8 * n
    x = np.arange(2 * n) - 0.37
    assert _traced_peak(lambda: M.window_kernel("hann", n, x)) < 6 * 8 * len(x)


# ---- The window caches under two threads -------------------------------------------------------------------------

class _SlowIter:
    """An iterator that yields to the other thread after each key it hands out."""

    def __init__(self, it):
        self.it = it

    def __iter__(self):
        return self

    def __next__(self):
        k = next(self.it)
        time.sleep(0.0003)
        return k


class _SlowDict(dict):
    """A cache that yields to the other thread in the middle of each look-up, eviction and insertion, where an
    eviction racing another (a KeyError) happens if the cache is not under its lock."""

    def __iter__(self):
        return _SlowIter(super().__iter__())

    def __contains__(self, key):
        found = super().__contains__(key)
        time.sleep(0.0003)
        return found

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        time.sleep(0.001)


@pytest.mark.parametrize("cache,work", [
    ("_CHEB_CACHE", lambda i: M._chebyshev(20 + (i * 7) % 10, 170.0)),
    ("_APPLIED", lambda i: M._applied("hann", 64 + (i * 7) % 6)),
    ("_COSTS", lambda i: M.window_costs("hann", 16 + i % 70)),
    ("_LEAK_BOUNDS", lambda i: M._leak_envelope("hann", 64 + (i * 7) % 20)),
])
def test_caches_under_two_threads(monkeypatch, cache, work):
    # GET /windows works out costs on the HTTP thread while an analysis reads the same caches: each look-up, insertion
    # and eviction is under one lock, so two threads hammering one never raise
    monkeypatch.setattr(M, cache, _SlowDict())
    errors = []
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)

    def hammer(k):
        try:
            for i in range(400):
                work(i + 37 * k)
        except Exception as e:                     # noqa: BLE001 (the failure is what the test looks for)
            errors.append(repr(e))

    try:
        th = [threading.Thread(target=hammer, args=(k,)) for k in range(2)]
        for t in th:
            t.start()
        for t in th:
            t.join()
    finally:
        sys.setswitchinterval(old)
    assert errors == []
