"""Three-tone intermodulation for a DAC project (0.50.0): three equal sine tones written into the test file as one more
fixed signal of the Intermodulation set, analysed by the analogue page's Three-tone code and shown by its
presentation.

Where the expected numbers come from: the level rule of the pairs (dac.signals.tones: a signal that is not one sine
takes the level of a sine with the same peak, so three equal tones meeting at −1 dBFS are each 20 log10(3) dB under
it, −10.54 dBFS); the two sets of tones of the setting "Three-tone frequencies"; and, for the products, the simulated
DAC's own polynomial (dac.sim.dac: y = v + a2 v^2 / P + a3 v^3 / P^2), whose products are worked out here by the
trigonometric identities, independently of the program's analysis."""
import math

import numpy as np
import pytest

from dac import dither as D
from dac import levels as L
from dac import model
from dac import signals as S
from dac.model import spec

RATES = (44100, 48000, 96000, 192000)
BITS = (16, 24)
SETS = tuple(S.THREE_TONES.items())
EACH_DBFS = -1.0 - 20.0 * math.log10(3.0)            # −10.54 dBFS


def _three(rate, bits, hz, level=-1.0, **kw):
    S.clear_cache()
    return S.make(spec("three-tone", rate, bits=bits, level=level, params=dict(zip(("f1", "f2", "f3"), hz)), **kw))


# ---------------------------------------------------------------------------------------------------------------------
# The signal as written into the file
# ---------------------------------------------------------------------------------------------------------------------

def test_the_two_sets_are_the_briefed_tones_and_the_kind_is_a_tonal_one():
    assert S.THREE_TONES == {"9, 10.05 and 20 kHz": (9000.0, 10050.0, 20000.0),
                             "8.5, 9.57 and 19.03 kHz": (8500.0, 9570.0, 19030.0)}
    assert S.KINDS["three-tone"] == "tones" and "three-tone" in model.KINDS_PCM
    # the second set lies wholly under 0.45 of 44.1 kHz, where a slow filter rolls off; the first does not
    assert max(S.THREE_TONES["8.5, 9.57 and 19.03 kHz"]) < 0.45 * 44100 < max(S.THREE_TONES["9, 10.05 and 20 kHz"])


@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("bits", BITS)
@pytest.mark.parametrize("name,hz", SETS)
def test_three_tones_on_bins_each_at_minus_10_54_dbfs_and_the_peak_at_minus_1_dbfs(rate, bits, name, hz):
    sig = _three(rate, bits, hz)
    fs = L.full_scale(bits)
    for ch in "LR":
        lines = sorted((ln for ln in sig.lines if ln.channel == ch), key=lambda ln: ln.freq)
        assert len(lines) == 3 and all(ln.role == "tone" for ln in lines)
        for ln, want in zip(lines, hz):
            # on a bin of the loop, co-prime with it, and within the library's move of the frequency asked
            assert ln.freq == pytest.approx(ln.cycles * rate / sig.period, rel=1e-12)
            assert math.gcd(ln.cycles, sig.period) == 1
            assert abs(ln.freq - want) <= 1e-4 * want
            # each tone's peak a third of the −1 dBFS sine's: −10.54 dBFS
            assert 20 * math.log10(ln.amp) == pytest.approx(EACH_DBFS, abs=1e-6)
        # the frequencies as played: the 20 kHz tone never moved past the band-edge
        assert lines[-1].freq <= max(hz[-1], 20000.0) + 1e-9
    # every component measured on the codes themselves: one period's DFT at each tone's bin
    x = sig.codes[:, 0].astype(float)
    X = np.fft.rfft(x) * 2.0 / sig.period
    for ln in (ln for ln in sig.lines if ln.channel == "L"):
        assert 20 * math.log10(abs(X[ln.cycles]) / fs) == pytest.approx(EACH_DBFS, abs=0.01 if bits == 16 else 1e-4)
    # the peak by formula is the −1 dBFS sine's; the samples written, dither included, over many passes of the
    # fresh dither, stand no more than the dither's peak and the rounding over it, far from the highest code
    assert sig.figures.peak_formula == pytest.approx(10 ** (-1 / 20), rel=1e-12)
    frames = sig.frames(0, 40 * sig.period)
    top = fs * 10 ** (-1 / 20)
    assert np.abs(frames).max() <= math.floor(top + D.TPDF_PEAK_LSB + 0.5)
    assert np.abs(frames).max() < fs - 1                     # it cannot clip
    assert 20 * math.log10(np.abs(frames).max() / fs) <= -1.0 + 20 * math.log10(1 + 1.5 / top)


def test_a_three_tone_signal_needs_rising_tones_and_takes_no_freq():
    with pytest.raises(ValueError, match="rising"):
        _three(48000, 24, (10050.0, 9000.0, 20000.0))
    with pytest.raises(ValueError, match="f1, f2 and f3"):
        S.clear_cache()
        S.make(spec("three-tone", 48000, freq=1000.0))
    # with no params, the first set
    S.clear_cache()
    sig = S.make(spec("three-tone", 48000))
    assert [round(ln.freq, -1) for ln in sig.lines if ln.channel == "L"] == [9000.0, 10050.0, 20000.0]


# ---------------------------------------------------------------------------------------------------------------------
# The setting and the plan: one more fixed signal of the Intermodulation set, played last
# ---------------------------------------------------------------------------------------------------------------------

def _dac_settings(**dac):
    from app import settings as ST
    s = ST.defaults()
    s["dac"].update({"source": "Audio device", "format": "PCM", "rate": 48000, "bits": 24}, **dac)
    return s


def test_the_setting_offers_the_two_sets_the_first_by_default_with_pcm_only():
    from app import settings as ST
    f = ST.SCHEMA["dac"]["threeTones"]
    assert f.label == "Three-tone frequencies" and f.kind == "run" and f.topic == "dac_three_tones"
    assert tuple(f.choices) == tuple(S.THREE_TONES) and f.default == "9, 10.05 and 20 kHz"
    assert ("dac", "threeTones") in ST.DAC_RUN_KEYS
    assert f.relevant({"format": "PCM"}) and not f.relevant({"format": "DSD"})


@pytest.mark.parametrize("name,hz", SETS)
def test_the_imd_set_ends_with_three_tones_at_minus_1_dbfs_and_every_other_part_as_before(name, hz):
    from app import dacsource as DS
    ps = DS.plans("imd", _dac_settings(threeTones=name, level=-6.0))
    assert [p.name for p in ps] == ["pair:hf", "pair:mod", "pair:60-7k", "pair:19-20k", "pair:700-1700", "multitone",
                                    "three"]
    three = ps[-1]
    assert three.spec.kind == "three-tone" and three.spec.level == -1.0      # fixed: not the generator level
    assert (three.spec.p("f1"), three.spec.p("f2"), three.spec.p("f3")) == hz
    assert three.ranges == "one" and not three.pilots
    assert DS.part_words("three") == "Three tones"
    # the other parts' descriptions do not depend on the new setting
    other = DS.plans("imd", _dac_settings(threeTones=SETS[1 - SETS.index((name, hz))][0], level=-6.0))
    assert [p.spec for p in other[:-1]] == [p.spec for p in ps[:-1]]


def test_the_dsd_set_has_no_three_tone():
    from app import dacsource as DS
    ps = DS.plans("imd", _dac_settings(format="DSD"))
    assert [p.name for p in ps] == ["dsd:pair:hf", "dsd:pair:mod"]


# ---------------------------------------------------------------------------------------------------------------------
# The analysis: the analogue page's code on the DAC's grid, against the products worked out independently
# ---------------------------------------------------------------------------------------------------------------------

from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module")
def _native(tmp_path_factory):
    import dac.native as N
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    mp.delenv(N.ENV_SWITCH, raising=False)
    N.reset()
    yield
    mp.undo()
    N.reset()


def _three_run(tmp_path, hz, *, rate=48000, fs=192000, mains=60, a2=0.0, a3=0.0, filt="sharp", seconds=1.0):
    """The three-tone part alone, played by a simulated DAC of known polynomial through the simulated analyzer, and
    analysed as a DAC Intermodulation run (tests/test_dac_app_analyse's bench and Raw)."""
    from app import dacanalyse as DA
    from dac import run as RUN
    from tests import test_dac_app_analyse as TA
    b = TA.Bench(tmp_path, fs=fs, rate=rate, a3=a3)
    b.dac.a2, b.dac.filter = float(a2), filt
    try:
        sp = spec("three-tone", rate, bits=24, level=-1.0, params=dict(zip(("f1", "f2", "f3"), hz)))
        raw = TA.make_raw(b, "imd", [RUN.Plan("three", sp, seconds, "one")], mains=float(mains))
    finally:
        b.close()
    s = TA.settings(rate=rate)
    s["noise"]["mains"] = mains
    res = DA.analyse(raw, s)
    got = model.Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == "spectra.three_tone"))
    return res, got, b.dac


WORST = []                     # the largest difference of each run against the independent computation, dB


def _expected(three, ch, dac, a2, a3):
    """Each product's level in dB against the three tones' RMS sum, from y = v + a2 v^2 / P + a3 v^3 / P^2 by the
    product-to-sum identities: f_i +- f_j at a2 A_i A_j / P; 2 f_i +- f_j at (3/4) a3 A_i^2 A_j / P^2; f_i +- f_j +- f_k
    at (3/2) a3 A_i A_j A_k / P^2. The tones' input amplitudes A_i are taken from their levels as measured, less the
    a3 term's own share of each (3/4 A_i^3 + 3/2 A_i sum A_j^2, over P^2)."""
    P = dac.full_scale_v * math.sqrt(2.0)
    c = three["channels"][ch]
    out_amp = [math.sqrt(2.0) * 10 ** (c[k] / 20) for k in ("tone1", "tone2", "tone3")]
    A = list(out_amp)
    for _ in range(4):
        A = [out_amp[i] / (1 + a3 / P ** 2 * (0.75 * A[i] ** 2 + 1.5 * sum(A[j] ** 2 for j in range(3) if j != i)))
             for i in range(3)]
    ref = sum(a * a / 2 for a in out_amp)
    exp = {}
    for p in c["products"]:
        co = [abs(v) for v in p["coeff"]]
        idx = [i for i in range(3) if co[i]]
        if sum(co) == 2:
            amp = a2 / P * A[idx[0]] * A[idx[1]]
        elif len(idx) == 3:
            amp = 1.5 * a3 / P ** 2 * A[0] * A[1] * A[2]
        else:
            i2 = next(i for i in idx if co[i] == 2)
            j = next(i for i in idx if co[i] == 1)
            amp = 0.75 * a3 / P ** 2 * A[i2] ** 2 * A[j]
        exp[p["name"]] = 10 * math.log10(amp * amp / 2 / ref) if amp > 0 else -math.inf
    return exp, ref


@pytest.mark.parametrize("name,hz", SETS)
def test_a_known_polynomial_gives_each_product_and_each_total_within_a_tenth_of_a_db(_native, tmp_path, name, hz):
    a2, a3 = 0.01, 0.02
    res, got, dac = _three_run(tmp_path, hz, a2=a2, a3=a3)
    three = got.record["three"]
    worst = 0.0
    for ch in "LR":
        exp, ref = _expected(three, ch, dac, a2, a3)
        c = three["channels"][ch]
        assert c["refDb"] == pytest.approx(10 * math.log10(ref), abs=0.01)    # the three tones' RMS sum as measured
        n_read = 0
        sums = {"imd": 0.0, "d2": 0.0, "d3": 0.0, "beat": 0.0}
        for p in c["products"]:
            if p["on"] is not None:
                assert p["dbc"] is None
                continue
            n_read += 1
            assert p["dbc"] is not None, p                     # every product the polynomial makes stands clear
            worst = max(worst, abs(p["dbc"] - exp[p["name"]]))
            assert p["dbc"] == pytest.approx(exp[p["name"]], abs=0.1), (ch, p["name"])
            pw = 10 ** (exp[p["name"]] / 10)
            sums["imd"] += pw
            sums["d2" if p["order"] == 2 else "d3"] += pw
            if p["cls"] == "beat":
                sums["beat"] += pw
        assert n_read == len(c["products"]) == 22
        for key, k, label in (("threeImd", "imd", "Three-tone IMD"), ("threeD2", "d2", "Second-order IMD"),
                              ("threeD3", "d3", "Third-order IMD"), ("threeBeat", "beat", "Triple beat")):
            r = got.reading(key, ch)
            assert r.label == label and r.unit == "dB" and r.bound is None
            assert r.value == pytest.approx(10 * math.log10(sums[k]), abs=0.1), (ch, key)
            assert c["totals"][k]["imd"] == pytest.approx(r.value, abs=1e-3)
        # each tone's level in dBFS against the run's full scale (equal tones, a sharp filter: each −10.54 dBFS, the
        # a3 term's compression aside)
        for i in (1, 2, 3):
            r = got.reading(f"threeTone{i}", ch)
            assert r.unit in ("dBFS", "dBV")
    WORST.append(worst)
    assert worst < 0.1


def test_a_slow_filter_lowers_the_upper_tone_and_the_reference_is_the_tones_as_measured(_native, tmp_path):
    hz = S.THREE_TONES["9, 10.05 and 20 kHz"]
    res, got, dac = _three_run(tmp_path, hz, rate=44100, fs=96000, a3=0.02, filt="slow")
    three = got.record["three"]
    for ch in "LR":
        c = three["channels"][ch]
        # the slow filter's fall, (u / 0.45)^10 dB at u = f / rate (dac.sim.dac): about 3.3 dB at 20 kHz, nil at 9 kHz
        half = 10 * math.log10(2.0)                  # the half-power point at 0.45 of the rate
        assert c["tone1"] - c["tone3"] == pytest.approx(half * (three["hz"][2] / 44100 / 0.45) ** 10
                                                        - half * (three["hz"][0] / 44100 / 0.45) ** 10, abs=0.05)
        ref = sum(10 ** (c[k] / 10) for k in ("tone1", "tone2", "tone3"))
        assert c["refDb"] == pytest.approx(10 * math.log10(ref), abs=0.01)
        exp, _ = _expected(three, ch, dac, 0.0, 0.02)
        for p in c["products"]:
            if p["on"] is None and p["order"] == 3:
                assert p["dbc"] == pytest.approx(exp[p["name"]], abs=0.1), p["name"]
        assert got.reading("threeTone3", ch).value < got.reading("threeTone1", ch).value - 3.0


def test_a_product_on_a_mains_multiple_is_counted_marked_and_warned(_native, tmp_path):
    hz = S.THREE_TONES["9, 10.05 and 20 kHz"]
    res, got, dac = _three_run(tmp_path, hz, mains=50, a2=0.01, a3=0.02)
    c = got.record["three"]["channels"]["L"]
    on = {p["name"]: p for p in c["products"] if p["mains"]}
    # f2 − f1 near 1050 Hz, f3 − f2 − f1 near 950 Hz, 2 f2 − f3 near 100 Hz: the 21st, 19th and 2nd multiples
    assert {"f2 − f1", "f3 − f2 − f1", "2 f2 − f3"} <= set(on)
    assert all(p["on"] is None and p["dbc"] is not None for p in on.values())
    assert on["f2 − f1"]["hum"] == "on the 21st multiple of the 50 Hz mains"
    warn = [k for k in res["checks"] if k.get("id") == "three.mains"]
    assert len(warn) == 1 and warn[0]["level"] == "warn"
    assert "lie on multiples of the 50 Hz mains" in warn[0]["text"] and "f2 − f1 (1049." in warn[0]["text"]
    # counted: Three-tone IMD holds every product read alone, those on the mains among them
    assert c["totals"]["imd"]["productsRead"] == 22 and c["totals"]["imd"]["productsSeen"] == 22
    # the second set is clear of every multiple of 50 Hz read; at 60 Hz its triple beat f3 − f2 − f1 lies at 960 Hz,
    # the 16th multiple, and is marked and warned the same way
    res50, got50, _ = _three_run(tmp_path / "b", S.THREE_TONES["8.5, 9.57 and 19.03 kHz"], mains=50, a2=0.01)
    assert not any(p["mains"] for p in got50.record["three"]["channels"]["L"]["products"])
    assert not [k for k in res50["checks"] if k.get("id") == "three.mains"]
    res60, got60, _ = _three_run(tmp_path / "c", S.THREE_TONES["8.5, 9.57 and 19.03 kHz"], mains=60, a2=0.01)
    on60 = {p["name"]: p["mains"] for p in got60.record["three"]["channels"]["L"]["products"] if p["mains"]}
    assert on60 == {"f3 − f2 − f1": 16}
    assert [k["text"] for k in res60["checks"] if k.get("id") == "three.mains"] == [
        "Three-tone's f3 − f2 − f1 (" + f"{next(p['hz'] for p in got60.record['three']['channels']['L']['products'] if p['mains']):.1f}"
        + " Hz, the 16th multiple) lies on a multiple of the 60 Hz mains: a hum or buzz line there reads as the product. "
        "It is read and counted in the totals; the page marks it in its products table."]


def test_a_product_on_an_image_or_on_another_product_is_marked_and_left_out_of_the_totals():
    """The DAC's own treatment of images through the analogue screen (app.imd.three_products' images), and one product
    on another (tones equally spaced, so f2 − f1 and f3 − f2 fall together): each marked, its why said, not counted."""
    from app import engine  # noqa: F401
    from app import imd as I
    fs, n = 48000, 48000
    t = np.arange(n) / fs
    hz = [9000.0, 10050.0, 20000.0]
    x = sum(0.3 * np.cos(2 * np.pi * f * t) for f in hz)
    x = x + 0.01 * x ** 2 + 0.003 * np.cos(2 * np.pi * 19050.0 * t)       # a line at 19.05 kHz, the "image"
    images = [(19050.0, "on an image of the lower tone (28.05 kHz − 9 kHz = 19.05 kHz)")]
    got = I.analyse_three_block(x, fs, hz, [1.0, 1.0, 1.0], {"max_order": 3, "ref": "rms", "band_hz": 21600.0,
                                                             "images": images})
    by = {p["name"]: p for p in got["products"]}
    assert by["f2 + f1"]["on"] == "image" and by["f2 + f1"]["why"] == images[0][1] and by["f2 + f1"]["dbc"] is None
    left = [p for p in got["products"] if p["on"]]
    assert got["totals"]["imd"]["productsRead"] == 22 - len(left)
    assert got["totals"]["d2"]["productsRead"] == sum(1 for p in got["products"] if p["order"] == 2 and not p["on"])
    # equally spaced tones: f2 − f1 and f3 − f2 fall together, each on the other
    hz = [9000.0, 10000.0, 11000.0]
    x = sum(0.3 * np.cos(2 * np.pi * f * t) for f in hz)
    got = I.analyse_three_block(x + 0.01 * x ** 2, fs, hz, [1.0, 1.0, 1.0], {"max_order": 3, "ref": "rms",
                                                                             "band_hz": 21600.0, "images": []})
    by = {p["name"]: p for p in got["products"]}
    assert by["f2 − f1"]["on"] == by["f3 − f2"]["on"] == "product" and by["f2 − f1"]["dbc"] is None
    assert got["totals"]["d2"]["productsRead"] == sum(1 for p in got["products"] if p["order"] == 2 and not p["on"])
    # without the DAC's arguments, the analogue screen as before: 0.45 of the rate, no image
    plain = I.three_products(hz, fs, n, 3, 0.0)
    assert not any(p["on"] == "image" for p in plain)
    assert I.three_products(hz, fs, n, 3, 0.0) == I.three_products(hz, fs, n, 3, 0.0, None, None)
