"""Three-tone intermodulation for a DAC project (0.50.0): three equal sine tones written into the test file as one more
fixed signal of the Intermodulation set, analysed by the analogue page's Three-tone code and shown by its
presentation.

Where the expected numbers come from: the level rule of the pairs (dac.signals.tones: a signal that is not one sine
takes the level of a sine with the same peak, so three equal tones meeting at −1 dBFS are each 20 log10(3) dB under
it, −10.54 dBFS); the two sets of tones of the setting "Three-tone frequencies"; and, for the products, the simulated
DAC's own polynomial (dac.sim.dac: y = v + a2 v^2 / P + a3 v^3 / P^2), whose products are worked out here by the
trigonometric identities, independently of the program's analysis."""
import json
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

SECOND = "8.6, 9.725 and 19.313 kHz"


def test_the_two_sets_are_the_briefed_tones_and_the_kind_is_a_tonal_one():
    assert S.THREE_TONES == {"9, 10.05 and 20 kHz": (9000.0, 10050.0, 20000.0), SECOND: (8600.0, 9725.0, 19313.0)}
    assert S.KINDS["three-tone"] == "tones" and "three-tone" in model.KINDS_PCM
    # the second set lies wholly under 0.45 of 44.1 kHz; the first does not
    assert max(S.THREE_TONES[SECOND]) < 0.45 * 44100 < max(S.THREE_TONES["9, 10.05 and 20 kHz"])
    # as asked: f2 − f1 = 1125 Hz, f3 − f2 − f1 = 988 Hz, and the four low products 12 Hz or more from every multiple of
    # 50 Hz and of 60 Hz
    f1, f2, f3 = S.THREE_TONES[SECOND]
    lows = sorted((2 * f2 - f3, f3 - f2 - f1, f2 - f1, f3 - 2 * f1))
    assert lows == [137.0, 988.0, 1125.0, 2113.0]
    assert min(abs(f - m * mains) for f in lows for mains in (50, 60) for m in range(1, 50)) == 12.0


def _as_run(name, rate, dither="tpdf", seconds=1.4, capture=192000):
    """A set's tones as played at `rate`, and the grid the run reads them on: the fewest whole periods of the signal
    lasting `seconds` (dac.run.reading_periods; 1.4 s, the default Acquisition length), on the grid for the capture rate.
    (hz, grid rate, grid length, band top, the tones' images to the top and the screen's clearance past it)."""
    from app import engine  # noqa: F401
    from app import imd as I
    from dac import run as RUN
    from dac.clock import resample as RS
    from dac.meas import spectra as SP
    S.clear_cache()
    sig = S.make(spec("three-tone", rate, bits=24, level=-1.0, dither=dither,
                      params=dict(zip(("f1", "f2", "f3"), S.THREE_TONES[name]))))
    hz = sorted(ln.freq for ln in sig.lines if ln.channel == "L")
    k, _ = RUN.reading_periods(seconds, sig)
    gfs = RS.grid_rate(rate, capture, kind="pcm")
    n = k * RS.grid_period(sig.period, rate, gfs)
    top = min(0.45 * capture, gfs / 2)
    images = [(im[0], "an image") for im in SP._tone_images(hz, rate, top + (I.CLEAR_BINS - 0.5) * gfs / n)]
    return hz, gfs, n, top, images


DAC_RATES = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000)


def test_the_rates_are_every_pcm_rate_the_dac_page_offers():
    from app import settings as ST
    assert ST.DAC_RATES == DAC_RATES


@pytest.mark.parametrize("mains", (50.0, 60.0))
@pytest.mark.parametrize("rate", DAC_RATES)
def test_the_second_set_marks_no_product_on_the_mains_and_leaves_none_out_but_for_the_band(rate, mains):
    from app import engine  # noqa: F401
    from app import imd as I
    hz, gfs, n, top, images = _as_run(SECOND, rate)
    ps = I.three_products(hz, gfs, n, 3, mains, top, images)
    assert not [p["name"] for p in ps if p["mains"]]
    assert not [(p["name"], p["why"]) for p in ps if p["on"] not in (None, "band")]       # no image, tone or product
    assert max(hz) < 0.45 * 44100                                                         # every tone, as played


@pytest.mark.parametrize("rate", DAC_RATES)
def test_the_default_set_marks_four_products_on_50_hz_mains_and_none_on_60_hz(rate):
    from app import engine  # noqa: F401
    from app import imd as I
    hz, gfs, n, top, images = _as_run("9, 10.05 and 20 kHz", rate)
    on50 = {p["name"]: p["mains"] for p in I.three_products(hz, gfs, n, 3, 50.0, top, images) if p["mains"]}
    assert on50 == {"2 f2 − f3": 2, "f3 − f2 − f1": 19, "f2 − f1": 21, "f3 − 2 f1": 40}
    assert not [p for p in I.three_products(hz, gfs, n, 3, 60.0, top, images) if p["mains"]]


@pytest.mark.parametrize("rate", (352800, 384000, 705600, 768000))
@pytest.mark.parametrize("name", tuple(S.THREE_TONES))
def test_both_sets_are_made_undithered_at_the_highest_rates_and_peak_on_frame_0(rate, name):
    """With dither off at 352.8 kHz and above, each set is made (no tone a submultiple of the rate), each tone a number at
    −10.54 dBFS, the three peaks meeting on frame 0 at −1 dBFS before rounding."""
    S.clear_cache()
    sig = S.make(spec("three-tone", rate, bits=24, level=-1.0, dither="off",
                      params=dict(zip(("f1", "f2", "f3"), S.THREE_TONES[name]))))
    lines = sorted((ln for ln in sig.lines if ln.channel == "L"), key=lambda ln: ln.freq)
    assert [round(20 * math.log10(ln.amp), 4) for ln in lines] == [-10.5424] * 3
    assert EACH_DBFS == pytest.approx(-10.5424, abs=1e-4)
    top = L.full_scale(24) * 10 ** (-1 / 20)
    frame0 = int(abs(sig.frames(0, 1)[0, 0]))
    assert abs(frame0 - top) <= 0.5 and frame0 == int(np.abs(sig.frames(0, sig.period)).max())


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
                                    "threetone"]
    three = ps[-1]
    assert three.spec.kind == "three-tone" and three.spec.level == -1.0      # fixed: not the generator level
    assert (three.spec.p("f1"), three.spec.p("f2"), three.spec.p("f3")) == hz
    assert three.ranges == "one" and not three.pilots
    assert DS.part_words("threetone") == "Three tones"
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
        raw = TA.make_raw(b, "imd", [RUN.Plan("threetone", sp, seconds, "one")], mains=float(mains))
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
    assert len(warn) == 1 and warn[0]["level"] == "warn" and warn[0]["reason"] == "product-on-mains"
    assert "lie on multiples of the 50 Hz mains" in warn[0]["text"] and "f2 − f1 (1049." in warn[0]["text"]
    # counted: Three-tone IMD holds every product read alone, those on the mains among them
    assert c["totals"]["imd"]["productsRead"] == 22 and c["totals"]["imd"]["productsSeen"] == 22
    # the second set is clear of every multiple of 50 Hz and of 60 Hz read: nothing marked, no warning
    for mains in (50, 60):
        resm, gotm, _ = _three_run(tmp_path / f"m{mains}", S.THREE_TONES[SECOND], mains=mains, a2=0.01, seconds=1.4)
        assert not any(p["mains"] for p in gotm.record["three"]["channels"]["L"]["products"])
        assert not [k for k in resm["checks"] if k.get("id") == "three.mains"]
    # one product alone on a mains multiple: its warning in the singular (on 60 Hz mains, the middle tone moved so that
    # f2 − f1 lies at 1080 Hz, the 18th multiple)
    res60, got60, _ = _three_run(tmp_path / "c", (9000.0, 10080.0, 20000.0), mains=60, a2=0.01)
    on60 = {p["name"]: p["mains"] for p in got60.record["three"]["channels"]["L"]["products"] if p["mains"]}
    assert on60 == {"f2 − f1": 18}
    assert [k["text"] for k in res60["checks"] if k.get("id") == "three.mains"] == [
        "Three-tone's f2 − f1 (" + f"{next(p['hz'] for p in got60.record['three']['channels']['L']['products'] if p['mains']):.1f}"
        + " Hz, the 18th multiple) lies on a multiple of the 60 Hz mains: a hum or buzz line there reads as the product. "
        "It is read and counted in the totals; the page marks it in its products table."]


def test_each_product_s_threshold_is_set_for_both_inputs_as_the_analogue_page_sets_it(_native, tmp_path, monkeypatch):
    """A stereo run tests each product on two channels: its detection threshold is set for twice the products read
    alone, on the analogue page (a run at one level, both channels) and on a DAC's alike."""
    from app import engine  # noqa: F401
    from app import imd as I
    from tests import test_imd_three as T3
    seen = []
    real = I.analyse_three_block

    def spy(x, fs, hz, rel, how=None):
        seen.append((np.array(x), fs, list(hz), list(rel), dict(how or {})))
        return real(x, fs, hz, rel, how)
    monkeypatch.setattr(I, "analyse_three_block", spy)
    T3.run(T3.qa_with(distortion=(T3.A2, T3.A3)))
    analogue = [h for *_x, h in seen]
    assert analogue and all(h["family"] == 2 for h in analogue)
    seen.clear()
    res, got, dac = _three_run(tmp_path, S.THREE_TONES["9, 10.05 and 20 kHz"])      # (a clean DAC: bounds alone)
    assert [h["family"] for *_x, h in seen] == [2, 2]
    # the same capture read with the analogue page's family: every product's threshold the DAC's
    x, fs, hz, rel, how = seen[0]
    same = real(x, fs, hz, rel, dict(how, family=analogue[0]["family"]))
    lone = real(x, fs, hz, rel, dict(how, family=1))
    mine = got.record["three"]["channels"]["L"]["products"]
    assert [p.get("boundDbc") for p in mine] == [p.get("boundDbc") for p in same["products"]]
    assert sum(p.get("boundDbc") is not None for p in mine) > 10
    assert [p.get("boundDbc") for p in mine] != [p.get("boundDbc") for p in lone["products"]]


def test_a_product_on_a_tone_s_image_is_marked_end_to_end_and_images_are_listed_past_the_band_s_top(_native, tmp_path,
                                                                                                    monkeypatch):
    """Through spectra.three_tone on a simulated DAC at 48 kHz: with 9, 10.05 and 19.95 kHz, f2 + 2 f1 (28.05 kHz) falls
    on the upper tone's image (48 − 19.95 kHz): marked, its why the image, left out of every total. The images are
    listed to the band's top and the screen's clearance past it, as the pairs list theirs."""
    from app import engine  # noqa: F401
    from app import imd as I
    from dac.meas import spectra as SP
    tops = []
    real = SP._tone_images

    def spy(tones, rate, top):
        tops.append(top)
        return real(tones, rate, top)
    monkeypatch.setattr(SP, "_tone_images", spy)
    lens = []
    real3 = I.analyse_three_block
    monkeypatch.setattr(I, "analyse_three_block", lambda x, fs, *a: (lens.append((len(x), fs)), real3(x, fs, *a))[1])
    res, got, dac = _three_run(tmp_path, (9000.0, 10050.0, 19950.0), a2=0.01, a3=0.02)
    three = got.record["three"]
    for ch in "LR":
        c = three["channels"][ch]
        by = {p["name"]: p for p in c["products"]}
        p = by["f2 + 2 f1"]
        assert p["on"] == "image" and p["dbc"] is None, p
        assert p["why"].startswith("on an image of the upper tone (48 kHz − 19.95 kHz = 28.05 kHz")
        assert c["totals"]["imd"]["productsRead"] == 22 - sum(1 for q in c["products"] if q["on"])
    assert tops == [pytest.approx(three["bandHz"] + (I.CLEAR_BINS - 0.5) * fs / n) for n, fs in lens]
    assert three["bandHz"] == pytest.approx(0.45 * 192000)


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


# ---------------------------------------------------------------------------------------------------------------------
# A whole run on a simulated DAC project: the page, the stored run, the limits, the set made before, the rest unchanged
# ---------------------------------------------------------------------------------------------------------------------

def _controller(root, **dac):
    from app.controller import Controller
    from app.store import Store
    from tests.test_dac_window_pages import dac_checked
    ctl = Controller(Store(root / "d", config_dir=root / "c"), demo=True, fake_realtime=False)
    ctl.new_project("Three tones")
    ctl.connect()
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"mains": 50},
                        "dac": dict({"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.5}, **dac)})
    info = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(info["checks"]), by="the three-tone test", key=info.get("key"))
    dac_checked(ctl)
    return ctl


def _run(ctl, m="imd"):
    job = ctl.run(m)
    for _ in range(8):
        job = ctl.wait_job(job["id"], 600)
        if job["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="the three-tone test")
    assert job["state"] == "done", job
    return ctl.results(m)


@pytest.fixture(scope="module")
def runs(_native, tmp_path_factory):
    """Two fresh projects on the same simulated DAC: a run with the three tones, and the same run with the plan as it
    was before them (the part left out of the plan). (ctl, now, before, the run's id in ctl.)"""
    from app import dacsource as DS
    ctl = _controller(tmp_path_factory.mktemp("three_now"))
    old = _controller(tmp_path_factory.mktemp("three_before"))
    try:
        now = _run(ctl)
        rid = ctl.current["imd"]
        real = DS.plans
        mp = pytest.MonkeyPatch()
        mp.setattr(DS, "plans", lambda meas, s, **kw: [p for p in real(meas, s, **kw) if p.name != "threetone"])
        try:
            before = _run(old)
        finally:
            mp.undo()
        yield ctl, now, before, rid
    finally:
        ctl.shutdown()
        old.shutdown()


def _procs(res):
    return {p["procedure"]: p for p in res["results"]["dac"]["results"]}


def _unequal_dac(mp):
    """The first demo DAC made with channels 1 dB apart and a little second- and third-order distortion."""
    from dac.sim import presets as PS
    from dac.sim.dac import SimulatedDac
    dev, _mk = PS.DEMO_DACS[0]
    mp.setattr(PS, "DEMO_DACS", ((dev, lambda: SimulatedDac(
        name="Unequal DAC", full_scale_v=2.0, ppm=12.3, drift_ppm_per_s=0.002, wander_ppm=0.001, wander_hz=0.05, seed=11,
        filter="sharp", noise_v=2.0e-6, a2=3e-4, a3=1e-3, channel_gain_db=(0.0, -1.0))),) + PS.DEMO_DACS[1:])


def _with_and_without(root, *, l1=-0.5, unequal=False, **dac):
    """The same run twice on fresh projects with the same simulated DAC, seed and settings: with the three tones, and
    with the plan as it was before them (the part left out of the plan; checked once against version 0.49.0's own
    code, whose results it equals field for field). (now, before)."""
    from app import dacsource as DS
    from tests.test_dac_window_pages import dac_checked
    mp = pytest.MonkeyPatch()
    try:
        if unequal:
            _unequal_dac(mp)
        got = []
        for drop in (False, True):
            ctl = _controller(root / ("before" if drop else "now"), **dac)
            try:
                if l1 != -0.5:
                    dac_checked(ctl, l1=l1)
                if drop:
                    real = DS.plans
                    mp.setattr(DS, "plans", lambda meas, s, **kw: [p for p in real(meas, s, **kw) if p.name != "threetone"])
                got.append(_run(ctl))
            finally:
                ctl.shutdown()
        return got[0], got[1]
    finally:
        mp.undo()


def _without_part(o, name="threetone"):
    """o with every mention of the part taken out: its key in a dict, its name in a list, ", name" in a sentence and
    a "; name checked ..." clause."""
    import re
    if isinstance(o, dict):
        return {k: _without_part(v, name) for k, v in o.items() if k != name}
    if isinstance(o, list):
        return [_without_part(v, name) for v in o if v != name]
    if isinstance(o, str):
        return re.sub(rf"; {name} checked by [^;]*?(\.?)(?=;|$)", r"\1", o.replace(f", {name}", ""))
    return o


def _unchanged(before, now):
    """Every procedure of the Intermodulation run but Three-tone's own, whole (readings, series, checks, summary,
    record), the run's clock and its checks, as before the part. Two procedures read every part: K5 skips the three
    tones as it skips the multitone (its list of parts skipped names them); continuity proves the stream of every
    record, so it names the new record too, and is otherwise as before."""
    a, b = _procs(before), _procs(now)
    assert set(b) == set(a)
    for name, p in a.items():
        if name == "spectra.three_tone":
            continue
        q = b[name]
        assert set(q) == set(p), name
        for k in p:
            if name == "turnback.k5_methods" and k == "record":
                assert q[k]["methods"]["skipped"] == p[k]["methods"]["skipped"] + ["threetone"]
                assert dict(q[k]["methods"], skipped=None) == dict(p[k]["methods"], skipped=None)
            elif name == "path.continuity" and k in ("summary", "checks", "record"):
                assert _without_part(q[k]) == p[k], (name, k)
            else:
                assert q[k] == p[k], (name, k)
    assert now["results"]["dac"]["clock"] == before["results"]["dac"]["clock"]
    ca = [c for c in before["results"]["checks"]]
    cb = [_without_part(c) for c in now["results"]["checks"] if c.get("id") != "three.mains"]
    assert cb == ca


@pytest.fixture(scope="module")
def unequal_runs(_native, tmp_path_factory):
    """Generator level −6 dBFS, the maximum input level 6 dB under full scale, the channels 1 dB apart: the pairs'
    tones each under the three tones' −10.54 dBFS, so the three tones are the loudest part of the set."""
    return _with_and_without(tmp_path_factory.mktemp("unequal"), l1=-6.0, unequal=True, level=-6.0)


@pytest.fixture(scope="module")
def file_runs(_native, tmp_path_factory):
    return _with_and_without(tmp_path_factory.mktemp("files"), source="Test files", player="This computer")


def test_every_result_the_set_gave_before_is_unchanged_bit_for_bit(runs):
    ctl, now, before, rid = runs
    # before the part was played, Three-tone is a dash, not measured; every other result as before
    assert all(r["value"] is None and r["reason"] == "not measured in this run"
               for r in _procs(before)["spectra.three_tone"]["readings"])
    _unchanged(before, now)
    parts = [x["name"] for x in ctl.session.raw(rid).meta["parts"]]
    assert parts[-1] == "threetone" and parts[:-1] == ["pair:hf", "pair:mod", "pair:60-7k", "pair:19-20k", "pair:700-1700",
                                                   "multitone"]


def test_on_the_test_file_route_every_result_the_set_gave_before_is_unchanged(file_runs):
    now, before = file_runs
    _unchanged(before, now)
    assert any(r["value"] is not None for r in _procs(now)["spectra.three_tone"]["readings"])


def test_with_the_three_tones_the_loudest_part_the_clock_and_every_other_result_are_as_before(unequal_runs):
    now, before = unequal_runs
    _unchanged(before, now)
    # the clock is still timed on a part the set held before, never on the three tones
    assert now["results"]["dac"]["clock"]["fromPart"] != "threetone"


def test_the_three_tones_are_played_on_the_range_a_pair_at_the_same_peak_takes(runs):
    ctl, now, before, rid = runs
    parts = {x["name"]: x for x in ctl.session.raw(rid).meta["parts"]}
    # the same −1 dBFS peak as the 19 and 20 kHz pair: the inputs' protection picks the same range for it
    assert parts["threetone"]["range"] == parts["pair:19-20k"]["range"] and not parts["threetone"]["overloaded"]
    assert parts["threetone"]["spec"]["level"] == -1.0


def test_the_page_shows_the_analogue_cards_tones_products_table_and_markers(runs):
    from app import present as PR
    ctl, now, before, rid = runs
    p = PR.present("imd", now)
    by = {f["id"]: f for f in p["figures"]}
    cards = [f["name"] for f in p["figures"] if f["card"] and f["id"].startswith("three")]
    assert cards == ["Three-tone IMD", "Second-order IMD", "Third-order IMD", "Triple beat"]
    assert [by[k]["name"] for k in ("threeTone1", "threeTone2", "threeTone3")] == ["Lower tone", "Middle tone", "Upper tone"]
    assert by["threeImd"]["topic"] == "card_imd3" and by["threeBeat"]["topic"] == "card_imd3_beat"
    assert dict(by["threeImd"]["detail"])["Tones"] == "9, 10.05 and 20 kHz, equal"
    assert dict(by["threeImd"]["detail"])["Level"].startswith("−1 dBFS")
    for k in ("threeTone1", "threeTone2", "threeTone3"):
        assert all(c["unit"] == "dBFS" for c in by[k]["per"].values())
    t = next(x for x in p["tables"] if x["id"] == "products3")
    assert t["head"] == ["Product", "Group", "Frequency", "dB", "dBV", "dB", "dBV", "Note"] and len(t["rows"]) == 22
    assert t["note"].startswith("f1, f2 and f3 are the lower, middle and upper tone. dB against the three tones, their RMS sum")
    assert by["threeImd"]["table"] == "products3" and by["threeImd"]["rows"] == list(range(22))
    # the pairs' table is the page's first, as before
    assert p["tables"][0]["id"] == "products"
    # a product on the 50 Hz mains: marked in its row, and the run warns
    row = next(r for r in t["rows"] if r[0] == "f2 − f1")
    assert row[-1] == "On the 21st multiple of the 50 Hz mains: may include hum"
    assert any(c.get("id") == "three.mains" for c in now["results"]["checks"])
    # the signal named by its tones as played and its level; the markers' data for the tone's spectrum
    st = next(x for x in p["stimuli"] if x["id"] == "threetone")
    assert st["name"] == "9, 10.05 and 20 kHz at −1 dBFS"
    assert p["three"]["stimulus"] == "threetone" and len(p["three"]["hz"]) == 3
    assert len(p["three"]["channels"]["L"]["products"]) == 22 and p["three"]["channels"]["L"]["tone1"] is not None


def test_the_mains_warning_is_named_as_the_analogue_run_s_in_the_window_and_the_report(runs):
    """The run's warning for products on a mains multiple is the check "Products clear of the mains", with the four
    totals as what it bears on, in the window and the report; an analogue Three-tone run names its own warning the same."""
    from app import present as PR
    from app import report as RP
    from tests import test_imd_three as T3
    ctl, now, before, rid = runs
    k = [c for c in PR.present("imd", now)["checks"] if c["family"] == "imdmains"]
    assert len(k) == 1 and k[0]["name"] == "Products clear of the mains" and k[0]["topic"] == "check_imdmains"
    assert k[0]["affects"] == ["threeImd", "threeD2", "threeD3", "threeBeat"] and k[0]["reason"] == "product-on-mains"
    assert k[0]["cell"] == "a product on the mains" and k[0]["verdict"] == "cannot tell"
    # (the report's line: its verdict's mark and word, never "reason not recorded")
    line = next(x for x in RP._check_lines(now["results"], above=False) if "Hz mains" in x)
    assert line.startswith("? inconclusive: Three-tone's ")
    r, s, raw = T3.run(T3.qa_with(distortion=(T3.A2, T3.A3)), mains=50)
    a = [c for c in PR.present("imd", {"meas": "imd", "results": r, "settings": s})["checks"] if "Hz mains" in str(c.get("evidence"))]
    assert len(a) == 1 and a[0]["family"] == "imdmains" and a[0]["name"] == k[0]["name"]
    assert a[0]["affects"] == ["imd", "d2", "d3", "beat"] and a[0]["cell"] == k[0]["cell"]


def test_a_limit_grades_each_total_and_the_stored_run_reads_back_and_regrades(runs):
    from app import limits as LM
    ctl, now, before, rid = runs
    stored = ctl.run_results(rid)
    rule = lambda name, mx: [{"meas": "imd", "reading": name, "channel": "LR", "min": None, "max": mx, "margin": 0.0}]  # noqa: E731
    seen = json.loads(json.dumps(stored["results"]))
    for r in _procs({"results": seen})["spectra.three_tone"]["readings"]:
        if r["key"].startswith("three") and r["unit"] == "dB":
            r.update(value=-50.0, bound=None)              # (a total read over the noise, for the rule to fail)
    for name in ("Three-tone IMD", "Second-order IMD", "Third-order IMD", "Triple beat"):
        # the clean simulated DAC: every total a bound under the noise, which meets a rule of −60 dB
        assert LM.grade_rules("imd", stored["results"], rule(name, -60.0))[0]["state"] == "pass", name
        g = LM.grade_rules("imd", seen, rule(name, -60.0))[0]
        assert g["state"] == "fail" and g["values"]["L"] == -50.0, (name, g)
        assert LM.grade_rules("imd", seen, rule(name, -40.0))[0]["state"] == "pass", name
    # read back from the project as stored: the same readings and the same page
    from app import present as PR
    assert _procs(stored)["spectra.three_tone"]["readings"] == _procs(now)["spectra.three_tone"]["readings"]
    assert [f["id"] for f in PR.present("imd", stored)["figures"]] == [f["id"] for f in PR.present("imd", now)["figures"]]


@pytest.mark.parametrize("name,key", [("Three-tone IMD", "threeImd"), ("Second-order IMD", "threeD2"),
                                      ("Third-order IMD", "threeD3"), ("Triple beat", "threeBeat")])
def test_a_limit_grades_a_total_s_range_by_its_upper_end_and_a_figure_unrounded(runs, name, key):
    """As on the analogue page: a total between −81 and −78 dB (products under the noise could add 3 dB) is not judged
    against a limit of −80 dB that cuts it (0.52.0: it failed before), fails one of −82 dB and passes one of −77.5 dB;
    −100.6 dB, printed −101 dB, fails a limit of −101 dB; a bound is graded as read, unrounded."""
    from app import limits as LM
    ctl, now, before, rid = runs
    rule = [{"meas": "imd", "reading": name, "channel": "LR", "min": None, "max": -80.0, "margin": 0.0}]

    def with_(**fields):
        seen = json.loads(json.dumps(now["results"]))
        for r in _procs({"results": seen})["spectra.three_tone"]["readings"]:
            if r["key"] == key:
                r.update(dict(bound=None, interval=None, standing=None), **fields)
        return seen
    ranged = with_(value=-81.0, interval=[-81.0, -78.0], standing={"word": "interval", "marginDb": None, "ownDb": None,
                                                                    "text": "3 of 22 products under the noise"})
    from app.readings import readings_rows
    row = next(r for r in readings_rows("imd", ranged) if r[0] == name)
    assert row[1] == "−81 dB (between −81 and −78 dB)"
    g = LM.grade_rules("imd", ranged, rule)[0]
    assert g["state"] == "not read" and g["ok"] is None and set(g["unsure"]) == {"L", "R"}, g
    assert "the limit lies inside the range −81.0 to −78.0 dB" in g["unsure"]["L"]
    g = LM.grade_rules("imd", ranged, [dict(rule[0], max=-82.0)])[0]
    assert g["state"] == "fail" and g["values"] == {"L": -81.0, "R": -81.0}, g
    assert LM.grade_rules("imd", ranged, [dict(rule[0], max=-77.5)])[0]["state"] == "pass"
    edge = with_(value=-100.6)
    assert next(r for r in readings_rows("imd", edge) if r[0] == name)[1] == "−101 dB"
    g = LM.grade_rules("imd", edge, [dict(rule[0], max=-101.0)])[0]
    assert g["state"] == "fail" and g["values"]["L"] == pytest.approx(-100.6), g
    bound = with_(value=-100.6, bound="<")
    assert next(r for r in readings_rows("imd", bound) if r[0] == name)[1] == "< −100 dB"
    assert LM.grade_rules("imd", bound, [dict(rule[0], max=-100.5)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", bound, [dict(rule[0], max=-101.0)])[0]["state"] == "not read"


def _cells(f):
    """A figure's cells channel by channel, a cell for both counted for each."""
    return {c: f["per"]["LR"] for c in "LR"} if "LR" in f["per"] else dict(f["per"])


def test_channels_that_differ_keep_their_own_figures_and_a_withheld_one_its_reason(unequal_runs):
    from app import present as PR
    now, before = unequal_runs
    by = {f["id"]: f for f in PR.present("imd", now)["figures"]}
    three = _procs(now)["spectra.three_tone"]
    for i in (1, 2, 3):
        c = _cells(by[f"threeTone{i}"])
        assert c["L"]["unit"] == c["R"]["unit"] == "dBFS"
        # the channels 1 dB apart: each its own level, as read
        assert c["L"]["value"] - c["R"]["value"] == pytest.approx(1.0, abs=0.05)
        for ch in "LR":
            r = next(r for r in three["readings"] if r["key"] == f"threeTone{i}" and r["channel"] == ch)
            assert c[ch]["value"] == pytest.approx(r["value"], abs=1e-9)
    # the clock's gate withholds L alone, then both alike: each withheld cell where it was withheld, the other's figure
    # where it was not
    why = "withheld: a slip in the stream was found in the record of three tones (7.3)"
    for chans in ("L", "LR"):
        res = json.loads(json.dumps(now))
        for r in _procs(res)["spectra.three_tone"]["readings"]:
            if r["key"] == "threeImd" and r["channel"] in chans:
                r.update(value=None, bound=None, interval=None, standing=None, reason=why)
        c = _cells({f["id"]: f for f in PR.present("imd", res)["figures"]}["threeImd"])
        assert [c[ch]["standing"] == "withheld" and c[ch]["why"].startswith("withheld: a slip") and c[ch]["value"] is None
                for ch in "LR"] == [True, chans == "LR"], chans
        if chans == "L":
            assert c["R"]["value"] is not None


def test_without_the_dac_s_full_scale_each_tone_is_in_dbv_and_equal_channels_are_one_figure(runs):
    from app import present as PR
    ctl, now, before, rid = runs
    res = json.loads(json.dumps(now))
    three = _procs(res)["spectra.three_tone"]["record"]["three"]
    three["fullScaleV"] = {"L": None, "R": None}
    for k in ("tone1", "tone2", "tone3"):
        three["channels"]["R"][k] = three["channels"]["L"][k]
    by = {f["id"]: f for f in PR.present("imd", res)["figures"]}
    for i in (1, 2, 3):
        f = by[f"threeTone{i}"]
        assert list(f["per"]) == ["LR"], f["per"]
        assert f["per"]["LR"]["unit"] == "dBV" and f["per"]["LR"]["value"] == pytest.approx(three["channels"]["L"][f"tone{i}"])


def test_a_run_made_before_three_tone_is_shown_as_it_was(runs):
    from app import present as PR
    ctl, now, before, rid = runs
    old = json.loads(json.dumps(before))
    old["results"]["dac"]["results"] = [p for p in old["results"]["dac"]["results"] if p["procedure"] != "spectra.three_tone"]
    p = PR.present("imd", old)
    assert not [f for f in p["figures"] if f["id"].startswith("three")]
    assert not [t for t in p["tables"] if t["id"] == "products3"] and "three" not in p


def test_test_files_written_before_three_tone_are_played_without_it_and_the_page_says_so(_native, tmp_path):
    """A set written for a player by a version before Three-tone (here: the plan without its part) holds every other
    part: the run plays that set, nothing forces new files, every other result is read, and the page says Three-tone
    is not in these files and what to do."""
    from app import dacsource as DS
    from app import present as PR
    ctl = _controller(tmp_path, source="Test files", player="This computer")
    try:
        real = DS.plans
        mp = pytest.MonkeyPatch()
        mp.setattr(DS, "plans", lambda meas, s, **kw: [p for p in real(meas, s, **kw) if p.name != "threetone"])
        try:
            man = ctl.dac_testfiles(str(tmp_path / "older set"), ["imd"])
        finally:
            mp.undo()
        names = [f["name"] for f in man["files"]]
        assert "threetone" not in names and "pair:700-1700" in names
        res = _run(ctl)
        raw = ctl.session.raw(ctl.current["imd"])
        assert [x["name"] for x in raw.meta["notInSet"]] == ["threetone"]
        assert [x["name"] for x in raw.meta["parts"]] == names                 # the older set's own files, played
        p = PR.present("imd", res)
        card = next(f for f in p["figures"] if f["id"] == "threeImd")
        assert card["card"] and all(c["value"] is None for c in card["per"].values())
        words = ("not in these test files, which were written before Three-tone was added: write the test files again "
                 "to measure it")
        assert all(c["why"] == words for c in card["per"].values())
        assert {"id": "threeImd", "name": "Three-tone IMD", "why": words} in [
            {k: x[k] for k in ("id", "name", "why")} for x in p["missing"]]
        # everything else works as before: the pairs and the multitone read
        assert [f for f in p["figures"] if f["id"] == "pairProducts:60-7k"][0]["per"]
        assert not [f for f in p["figures"] if f["id"] in ("threeD2", "threeTone1")]
        procs = _procs(res)
        assert any(r["value"] is not None for r in procs["spectra.x17_multitone"]["readings"])
        # a set written now holds the three tones, and a run plays them
        man2 = ctl.dac_testfiles(str(tmp_path / "new set"), ["imd"])
        assert [f["name"] for f in man2["files"]][-1] == "threetone"
    finally:
        ctl.shutdown()


def test_old_test_files_played_by_hand_after_the_setting_changed_name_no_tone_that_was_not_played(_native, tmp_path,
                                                                                                    monkeypatch):
    """Test files written with the default tones; the setting is then changed to the second set; the person plays the old
    files on a player ("I play them": the demo's person here plays from the old folder). The old track is accepted, as
    every track of a set is (its header holds its number alone), but no total is read against tones that were not
    played, and nothing names the setting's frequencies as played: the card says the files hold the other set and what
    to do."""
    from app import dacsource as DS
    from app import present as PR
    from dac.meas import spectra as SP
    ctl = _controller(tmp_path, source="Test files", player="I play them")
    try:
        old = tmp_path / "old set"
        ctl.dac_testfiles(str(old), ["imd"])
        ctl.patch_settings({"dac": {"threeTones": SECOND}})
        real = DS.demo_player
        monkeypatch.setattr(DS, "demo_player", lambda folder, sim, **kw: (lambda play: (lambda n, where=None: play(n, old)))(
            real(folder, sim, **kw)))
        res = _run(ctl)
        why = SP.THREE_OTHER_WORDS.format(played="9, 10.05 and 20 kHz", asked=SECOND)
        assert why == ("the test files played hold other Three-tone frequencies, 9, 10.05 and 20 kHz, than the setting, "
                       "8.6, 9.725 and 19.313 kHz: write the test files again, or set Three-tone frequencies back to 9, "
                       "10.05 and 20 kHz")
        three = _procs(res)["spectra.three_tone"]
        assert three["record"]["three"] is None and three["record"]["playedOther"] == "9, 10.05 and 20 kHz"
        assert all(r["value"] is None and r["reason"] == why for r in three["readings"]) and not three["series"]
        p = PR.present("imd", res)
        card = next(f for f in p["figures"] if f["id"] == "threeImd")
        assert all(c["why"] == why for c in card["per"].values())
        assert "three" not in p and not [t for t in p["tables"] if t["id"] == "products3"]
        assert next(x for x in p["stimuli"] if x["id"] == "threetone")["name"] == "three tones at −1 dBFS"
        words = json.dumps({k: p[k] for k in ("figures", "stimuli", "tables", "missing")}, ensure_ascii=False)
        assert "8.6, 9.725 and 19.313 kHz" not in words.replace(why, "")
        # the pairs and the multitone, the same on both sets of files, are read
        assert any(r["value"] is not None for r in _procs(res)["spectra.x17_multitone"]["readings"])
    finally:
        ctl.shutdown()


def test_a_stored_run_read_back_after_the_setting_changed_keeps_its_own_tones(runs):
    from app import present as PR
    ctl, now, before, rid = runs
    was = ctl.settings["dac"].get("threeTones")
    ctl.patch_settings({"dac": {"threeTones": SECOND}})
    try:
        stored = ctl.run_results(rid)
        p = PR.present("imd", stored)
        assert dict(next(f for f in p["figures"] if f["id"] == "threeImd")["detail"])["Tones"] == "9, 10.05 and 20 kHz, equal"
        assert next(x for x in p["stimuli"] if x["id"] == "threetone")["name"] == "9, 10.05 and 20 kHz at −1 dBFS"
        assert _procs(stored)["spectra.three_tone"]["readings"] == _procs(now)["spectra.three_tone"]["readings"]
    finally:
        ctl.patch_settings({"dac": {"threeTones": was}})


def test_the_three_tones_spectrum_is_a_view_of_its_own_drawn_from_the_capture_with_its_markers(runs, unequal_runs):
    """The view Three-tone spectrum: the three tones' capture drawn for display (app.dacdisplay), in dBFS where the run
    fitted the DAC's full scale, its tones' and products' levels for the markers in the same unit; the pairs' view
    holds the pairs alone, and (0.52.0) the page's Spectrum draws each other signal of the set from its capture."""
    from app import present as PR
    ctl, now, before, rid = runs
    got = ctl.results("imd")
    disp = got["display"]["spectrum"]
    # (0.52.0: each other signal of the set drawn too, in the Spectrum view: tests/test_small_points_052.py)
    assert "threetone" in disp and disp["threetone"]["unit"] == "dBFS"
    assert disp["threetone"]["hz"] == [9000.0, 10050.0, 20000.0] and disp["threetone"]["toneHz"] is None
    p = PR.present("imd", got)
    views = {v["id"]: v for v in p["views"]}
    assert views["three"]["name"] == "Three-tone spectrum" and views["three"]["trace"] == "full"
    # (0.52.0: the Spectrum view draws each other signal of the set from its raw capture, Three-tone in a view of its own;
    # it was drawn as the run kept it, the stems of a narrow scale: tests/test_small_points_052.py)
    assert views["spectrum"]["trace"] == "full" and views["spectrum"]["per"]["threetone"] == "none"
    assert p["three"]["unit"] == "dBFS"
    for c in "LR":
        ch = p["three"]["channels"][c]
        # (each −10.54 dBFS as written, read against the full scale the run fitted: within a dB, and equal)
        assert all(ch[k] == pytest.approx(-10.54, abs=1.0) for k in ("tone1", "tone2", "tone3"))
        assert max(ch[k] for k in ("tone1", "tone2", "tone3")) - min(ch[k] for k in ("tone1", "tone2", "tone3")) < 0.1
        assert len(ch["products"]) == 22 and all("level" in q for q in ch["products"])
    res = unequal_runs[0]["results"]          # (a DAC with a little distortion: products read, each a stem)
    stems = [s for q in res["dac"]["results"] for s in q.get("series") or [] if "threetone" in str(s.get("key"))]
    assert stems and all(s["view"] == "three" for s in stems)
    assert not [s for s in (res["graph"]["views"].get("imd") or {}).get("series") or [] if "threetone" in str(s.get("key"))]


def test_without_the_dac_s_full_scale_the_three_tones_spectrum_and_its_markers_are_in_dbv(runs, unequal_runs):
    from app import dacdisplay as DD
    from app import present as PR
    ctl, _now, before, rid = runs
    now = unequal_runs[0]                     # (a DAC with a little distortion: products read, each with its level)
    raw = ctl.session.raw(rid)
    entry = next(x for x in raw.meta["parts"] if x["name"] == "threetone")
    was = dict(entry["meta"])
    try:
        entry["meta"].pop("fitFullScaleV", None)
        assert "threetone" in DD.kept(raw)
        sp = DD.part_spectrum(raw, "threetone", ctl.settings)
        assert sp["unit"] == "dBV"
    finally:
        entry["meta"].clear()
        entry["meta"].update(was)
    res = json.loads(json.dumps(now))
    _procs(res)["spectra.three_tone"]["record"]["three"]["fullScaleV"] = {"L": None, "R": None}
    p = PR.present("imd", res)
    three = _procs(res)["spectra.three_tone"]["record"]["three"]
    assert p["three"]["unit"] == "dBV"
    assert p["three"]["channels"]["L"]["tone1"] == pytest.approx(three["channels"]["L"]["tone1"])
    read = [q for q in three["channels"]["L"]["products"] if q.get("dbv") is not None]
    assert read and all(m["level"] == pytest.approx(q["dbv"]) for q, m in zip(
        three["channels"]["L"]["products"], p["three"]["channels"]["L"]["products"]) if q.get("dbv") is not None)



# ---------------------------------------------------------------------------------------------------------------------
# The closing read's points: one scale for one part, withheld everywhere, the picture, nothing decided for the rest,
# the set heard told soundly, a range without an upper end
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def distorted(_native, tmp_path_factory):
    """One run on the simulated DAC with a little distortion and channels 1 dB apart (products read on both), its
    controller kept open for its raw capture. (ctl, results, run id)."""
    mp = pytest.MonkeyPatch()
    _unequal_dac(mp)
    ctl = _controller(tmp_path_factory.mktemp("distorted"))
    try:
        got = _run(ctl)
        yield ctl, got, ctl.current["imd"]
    finally:
        ctl.shutdown()
        mp.undo()


def _again(ctl, rid, *, gain_v, fit=True):
    """The run analysed again from its capture as the window analyses it, with the DAC check's gain to full scale set
    to gain_v volts on both channels, and the three tones' full-scale fit kept or taken out. (results, raw)."""
    import copy
    from app import dacanalyse as DA
    from app import engine as E
    raw0 = ctl.session.raw(rid)
    meta = copy.deepcopy(raw0.meta)
    entry = next(x for x in meta["parts"] if x["name"] == "threetone")
    if not fit:
        entry["meta"].pop("fitFullScaleV", None)
    g = 20.0 * math.log10(gain_v)
    meta.update(gainDbVfs=g, gainDbVfsByChannel={"L": g, "R": g})
    raw = E.Raw(raw0.meas, raw0.fs, raw0.arrays, meta)
    DA.clear_cache()
    try:
        return DA.analyse(raw, ctl.settings), raw
    finally:
        DA.clear_cache()


def _spectra_of(raw, settings, monkeypatch):
    """The three tones' display spectra, channel by channel, as app.dacdisplay scales them (flat-top window, so a
    tone's peak is its level within a hundredth of a dB wherever it falls between bins), and the display's unit."""
    import copy
    from app import dacdisplay as DD
    s = copy.deepcopy(settings)
    s["thd"]["win"] = "Flat top"
    seen = {}
    real = DD.E.spectrum_graph
    monkeypatch.setattr(DD.E, "spectrum_graph", lambda sps, *a, **kw: (seen.update(sps), real(sps, *a, **kw))[1])
    out = DD.part_spectrum(raw, "threetone", s)
    return seen, out["unit"]


def _volts_of(text):
    """The volts written beside a level in a readings cell: "−10.5 dBFS (594 mV)" gives 0.594."""
    import re
    m = re.search(r"\(([\d.]+) (mV|µV|V)\b", text)
    return float(m.group(1)) * {"V": 1.0, "mV": 1e-3, "µV": 1e-6}[m.group(2)]


@pytest.mark.parametrize("fit", [True, False], ids=["a fit that differs from the gain", "a gain and no fit"])
def test_n1_every_level_of_the_part_is_on_one_scale(distorted, monkeypatch, fit):
    """With a full-scale fit that differs from the DAC check's gain (the gain here 10 % over it), and with a gain and no
    fit: each tone's card, its row in the readings with the volts beside it, the spectrum's peak and the marker agree to
    0.01 dB, on one full scale (the fit), or all in dBV where there is no fit; each product's marker agrees with its row
    in the products table."""
    from app import present as PR
    from app.readings import readings_rows
    ctl, got, rid = distorted
    fsv0 = _procs(got)["spectra.three_tone"]["record"]["three"]["fullScaleV"]
    res, raw = _again(ctl, rid, gain_v=1.1 * fsv0["L"], fit=fit)
    three = next(p for p in res["dac"]["results"] if p["procedure"] == "spectra.three_tone")["record"]["three"]
    unit = "dBFS" if fit else "dBV"
    ref = {c: 20.0 * math.log10(three["fullScaleV"][c]) if fit else 0.0 for c in "LR"}
    if fit:
        assert three["fullScaleV"] == pytest.approx(fsv0)
    else:
        assert three["fullScaleV"] == {"L": None, "R": None}
    p = PR.present("imd", {"meas": "imd", "results": res, "settings": ctl.settings})
    by = {f["id"]: f for f in p["figures"]}
    rows = {r[0]: r for r in readings_rows("imd", res)}
    sps, sp_unit = _spectra_of(raw, ctl.settings, monkeypatch)
    assert p["three"]["unit"] == sp_unit == unit
    for k, c in enumerate("LR"):
        for i, name in ((1, "Lower tone"), (2, "Middle tone"), (3, "Upper tone")):
            dbv = three["channels"][c][f"tone{i}"]
            want = dbv - ref[c]
            card = _cells(by[f"threeTone{i}"])[c]
            assert card["unit"] == unit and card["value"] == pytest.approx(want, abs=0.01), (c, i, card)
            assert p["three"]["channels"][c][f"tone{i}"] == pytest.approx(want, abs=0.01)
            cell = rows[name][1 + k]
            assert cell.split(" (")[0].endswith(unit), cell
            if fit:      # (the volts beside it, as measured: printed to three figures)
                assert 20.0 * math.log10(_volts_of(cell)) == pytest.approx(dbv, abs=0.05), cell
            sp = sps[c]
            f0 = three["hz"][i - 1]
            near = (sp.f > f0 - 20.0) & (sp.f < f0 + 20.0)
            assert 20.0 * math.log10(float(sp.amp[near].max())) == pytest.approx(want, abs=0.01), (c, i)
        prods = p["three"]["channels"][c]["products"]
        read = [(q, m) for q, m in zip(three["channels"][c]["products"], prods) if q.get("dbv") is not None]
        assert read
        t = next(x for x in p["tables"] if x["id"] == "products3")
        for q, m in read:
            assert m["level"] == pytest.approx(q["dbv"] - ref[c], abs=0.01)
            row = next(r for r in t["rows"] if r[0] == q["name"])
            assert float(row[4 + 2 * k].split()[0].replace("−", "-")) == pytest.approx(q["dbv"], abs=0.05)


@pytest.fixture(scope="module")
def steered(_native, tmp_path_factory):
    """The Intermodulation set as a run plays it, on a simulated DAC whose clock wanders (some 220 ns of scatter against
    the fit: over the 100 ns gate), captured without and with its seventh part, the three tones. (settings, raw)."""
    from app import dacsource as DS
    from tests import test_dac_app_analyse as TA
    b = TA.Bench(tmp_path_factory.mktemp("steered"), fs=96000, wander_ppm=2.5, wander_hz=5.0)
    s = TA.settings(acquisitionS=1.0)
    try:
        plans = DS.plans("imd", s, l1_dbfs=-0.5)
        assert plans[-1].name == "threetone" and len(plans) == 7
        raw = TA.make_raw(b, "imd", plans, l1=-0.5, l2=1.9)
    finally:
        b.close()
    return s, raw


def _without_three(raw):
    from app import engine as E
    meta = dict(raw.meta, parts=[x for x in raw.meta["parts"] if x["name"] != "threetone"])
    return E.Raw(raw.meas, raw.fs, {k: v for k, v in raw.arrays.items() if not k.startswith("threetone")}, meta)


def test_n4_a_steered_three_tone_part_never_times_the_run(steered, monkeypatch):
    """Six usable parts that give no block report (each timed by its own lines alone) and a seventh, the three tones, on
    a steered clock: the run does what it did without the seventh part (the offset-only clock and no gate), so every
    other procedure is as without it; the three tones are read on the clock the run has."""
    from app import dacanalyse as DA
    s, raw = steered
    real = DA._block_check
    monkeypatch.setattr(DA, "_block_check", lambda part, single: real(part, single) if part.name == "threetone"
                        else (None, "no tone to time"))
    DA.clear_cache()
    try:
        now = DA.analyse(raw, s)
        DA.clear_cache()
        before = DA.analyse(_without_three(raw), s)
    finally:
        DA.clear_cache()
    assert now["dac"]["clock"] == before["dac"]["clock"]
    assert now["dac"]["clock"].get("fromPart") != "threetone"
    a = {p["procedure"]: p for p in before["dac"]["results"]}
    b = {p["procedure"]: p for p in now["dac"]["results"]}
    for name, q in a.items():
        if name in ("spectra.three_tone", "path.continuity", "turnback.k5_methods"):
            continue
        assert b[name]["readings"] == q["readings"], name
        assert b[name]["summary"] == q["summary"], name
    assert any(r["value"] is not None for r in b["spectra.three_tone"]["readings"])


def test_n2_and_the_steered_clock_withholds_the_products_table_and_the_markers_too(steered):
    """Where the run withholds the three tones' totals (the clock's gate, the run's clock steered), the products table
    gives no figure (its place says the cause the cards give) and the markers give none either."""
    from app import dacanalyse as DA
    from app import present as PR
    s, raw = steered
    DA.clear_cache()
    try:
        res = DA.analyse(raw, s)
    finally:
        DA.clear_cache()
    three = next(p for p in res["dac"]["results"] if p["procedure"] == "spectra.three_tone")
    gated = [r for r in three["readings"] if r["key"] == "threeImd"]
    assert gated and all(r["value"] is None and "clock" in r["reason"] for r in gated), gated
    p = PR.present("imd", {"meas": "imd", "results": res, "settings": s})
    card = _cells(next(f for f in p["figures"] if f["id"] == "threeImd"))
    why = card["L"]["why"]
    assert "clock" in why
    t = next(x for x in p["tables"] if x["id"] == "products3")
    assert t["rows"] == [] and t["empty"].lower().startswith(why[:40].lower()), t
    for c in "LR":
        m = p["three"]["channels"][c]
        assert m["withheld"] == card[c]["why"]
        assert all(q["dbc"] is None and q["level"] is None and q["boundDbc"] is None for q in m["products"])
        for i in (1, 2, 3):
            tc = _cells(next(f for f in p["figures"] if f["id"] == f"threeTone{i}"))[c]
            if tc["value"] is None:
                assert m[f"tone{i}"] is None and m["tonesWithheld"][f"tone{i}"] == tc["why"]


def test_n3_the_three_tone_spectrum_s_picture_through_the_api(runs, tmp_path):
    """"PNG" on the view Three-tone spectrum sends the part threetone as the stimulus: the picture is drawn from its
    capture, as a tone's is on the other DAC pages, through the API route."""
    from tests.test_api_edges import req
    from app.server import AppServer
    ctl, now, before, rid = runs
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        assert srv.port != 8403
        st, b = req(srv, "POST", "/api/v1/export/png", {"runId": rid, "view": "three", "stimulus": "threetone"})
        assert st == 200, b
        assert b["bytes"] > 1000 and "_three_" in b["path"] and "threetone" in b["path"]
        from pathlib import Path
        assert Path(b["path"]).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        st, b = req(srv, "POST", "/api/v1/export/png", {"runId": rid, "view": "three", "stimulus": "pair:hf"})
        assert st == 400, b                      # (the page's other parts draw no picture of their own here)
    finally:
        srv.stop()


def test_n4_files_missed_before_the_new_part_are_refused_in_the_words_used_before(_native, tmp_path, monkeypatch):
    """On the test-file route, the six files before the three tones played, each missed with its pilot heard: the run is
    refused before the seventh plays, in the words a set without it was refused with, whatever the seventh would give."""
    from app import dacsource as DS
    why = "the pilot was heard but held too short a time"
    ctl = _controller(tmp_path, source="Test files", player="This computer")
    try:
        real = DS._FileListener.part
        played = []

        def part(self, plan, entry, sent):
            played.append(plan.name)
            if plan.name != "threetone":
                raise DS._NotHeard(why + ".", [{"kind": "short", "why": why}])
            return real(self, plan, entry, sent)
        monkeypatch.setattr(DS._FileListener, "part", part)
        job = ctl.run("imd")
        for _ in range(8):
            job = ctl.wait_job(job["id"], 600)
            if job["state"] != "waiting":
                break
            ctl.continue_job(job["id"], by="the three-tone test")
        names = ["pair:hf", "pair:mod", "pair:60-7k", "pair:19-20k", "pair:700-1700", "multitone"]
        assert played == names, played
        words = " ".join(DS.LEFT_OUT_WORDS.format(part=DS.part_words(n), plays=1, why=why) for n in names)
        assert job["state"] != "done" and words in json.dumps(job, ensure_ascii=False), job
    finally:
        ctl.shutdown()


def _synthetic(hz_played, *, asked=None, fs=48000, seconds=2.0, ppm=0.0, gains=(1.0, 1.0), noise=1e-6, extra=(),
               fit=False, seed=4):
    """A Three-tone part made by hand: three tones (each 0.3 V RMS) at hz_played, on a DAC clock ppm off, each channel
    times its gain (a negative one: opposite polarity), white noise, and extra (Hz, V RMS) lines on both channels alike;
    the part asks for `asked` (the setting's tones). fit: the part carries the run's clock fit, as a run's grid does."""
    import types
    from dac.model import Capture, ClockFit, Part
    asked = asked or hz_played
    sp = spec("three-tone", 48000, bits=24, level=-1.0, params=dict(zip(("f1", "f2", "f3"), asked)))
    n = int(fs * seconds)
    t = np.arange(n) / fs
    rng = np.random.default_rng(seed)
    tones = sum(0.3 * math.sqrt(2) * np.sin(2 * np.pi * f * (1 + ppm * 1e-6) * t + i) for i, f in enumerate(hz_played))
    common = sum(v * math.sqrt(2) * np.sin(2 * np.pi * f * t) for f, v in extra) if extra else 0.0
    left = gains[0] * tones + common + noise * rng.standard_normal(n)
    right = gains[1] * tones + common + noise * rng.standard_normal(n)
    cap = Capture(fs, left, right, 0, False, sp, "made by hand", {})
    grid = types.SimpleNamespace(fit=ClockFit.of(fs, 48000, ppm=ppm), periods=1, fs=48000) if fit else None
    return Part("threetone", sp, None, cap, grid=grid)


DEFAULT_HZ, SECOND_HZ = SETS[0][1], SETS[1][1]


def _three_of(part):
    from dac.meas import spectra as SP
    from dac.model import MeasInput
    return SP.three_tone(MeasInput(parts={"threetone": part}, settings={"mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}, analyzer=None, l1_dbfs=None,
                                   l2_v=None, record={}))


def _names_no_frequency(res, hz):
    words = json.dumps(res.to_json(), ensure_ascii=False)
    return not any(w in words for f in hz for w in (f"{f:g} Hz", f"{f / 1000:g} kHz", f"{f / 1000:g},"))


def test_n5_channels_of_opposite_polarity_are_told_apart_channel_by_channel():
    from dac.meas import spectra as SP
    # the other set played in antiphase: summed, the channels cancel; each alone holds it
    p = _synthetic(SECOND_HZ, asked=DEFAULT_HZ, gains=(1.0, -1.0))
    assert SP._three_heard(p) == ("other", (SETS[1][0], SETS[0][0]))
    # the setting's own tones in antiphase, beside three common-mode lines at the other set's places: never "the other set"
    p = _synthetic(DEFAULT_HZ, gains=(1.0, -1.0), extra=[(f, 1e-4) for f in SECOND_HZ])
    assert SP._three_heard(p)[0] != "other"
    assert SP._three_heard(_synthetic(DEFAULT_HZ, gains=(1.0, -1.0)))[0] == "asked"


@pytest.mark.parametrize("fit", [True, False], ids=["the run's clock fit", "no fit: the offset the run allows"])
def test_n5_a_dac_clock_500_ppm_off_in_a_noisy_10_second_capture(fit):
    from dac.meas import spectra as SP
    # 500 ppm moves 20 kHz by 10 Hz, a hundred bins of a 10 s record
    p = _synthetic(SECOND_HZ, asked=DEFAULT_HZ, ppm=500.0, seconds=10.0, noise=1e-4, fit=fit)
    assert SP._three_heard(p) == ("other", (SETS[1][0], SETS[0][0]))
    res = _three_of(p)
    assert res.record["playedOther"] == SETS[1][0] and res.record["three"] is None
    assert SP._three_heard(_synthetic(DEFAULT_HZ, ppm=500.0, seconds=10.0, noise=1e-4, fit=fit))[0] == "asked"


def test_n5_three_weak_lines_at_the_setting_s_places_beside_the_other_set_give_the_plain_result():
    from dac.meas import spectra as SP
    p = _synthetic(SECOND_HZ, asked=DEFAULT_HZ, extra=[(f, 3e-4) for f in DEFAULT_HZ])   # (60 dB under the tones)
    assert SP._three_heard(p) == ("unsure", None)
    res = _three_of(p)
    assert res.record["three"] is None and res.record["absent"] == SP.THREE_NOT_FOUND
    assert all(r.value is None and r.reason == "a tone was not found" for r in res.readings)
    assert _names_no_frequency(res, DEFAULT_HZ) and "playedOther" not in res.record


def test_n5_a_noisy_capture_with_neither_set_gives_the_plain_result():
    from dac.meas import spectra as SP
    p = _synthetic(DEFAULT_HZ, gains=(0.0, 0.0), noise=1e-3, seconds=10.0)
    assert SP._three_heard(p) == ("neither", None)
    res = _three_of(p)
    assert res.record["three"] is None and res.record["absent"] == SP.THREE_NOT_FOUND
    assert all(r.value is None and r.reason == "a tone was not found" for r in res.readings)
    assert _names_no_frequency(res, DEFAULT_HZ)


def test_n5_where_the_other_set_is_confirmed_the_record_the_display_and_the_description_say_so(_native, tmp_path,
                                                                                                monkeypatch):
    """Old test files (the default tones) played after the setting changed to the second set: the signal's record, the
    record's row of it and the display of the capture give none of the setting's frequencies as played, and say the
    files hold the other set; the page shows the one line under the cards that its documents say it shows."""
    from app import dacsource as DS
    from app import dacviews as DV
    from app import present as PR
    ctl = _controller(tmp_path, source="Test files", player="I play them")
    try:
        old = tmp_path / "old set"
        ctl.dac_testfiles(str(old), ["imd"])
        ctl.patch_settings({"dac": {"threeTones": SECOND}})
        real = DS.demo_player
        monkeypatch.setattr(DS, "demo_player", lambda folder, sim, **kw: (lambda play: (lambda n, where=None: play(n, old)))(
            real(folder, sim, **kw)))
        res = _run(ctl)
        sig = res["results"]["dac"]["record"]["signals"]["threetone"]
        assert "the test files played hold the other Three-tone frequencies, 9, 10.05 and 20 kHz" in sig["description"]
        assert not any(w in json.dumps(sig, ensure_ascii=False).replace(json.dumps(sig.get("spec")), "")
                       for w in ("8600", "9725", "19313", "8.6 kHz"))
        row = next(r for r in DV._record_rows(res["results"], DV._Levels(res["results"])) if r[0] == "Signal threetone")
        assert "other Three-tone frequencies, 9, 10.05 and 20 kHz" in row[1] and "8600" not in row[1]
        disp = (res.get("display") or {}).get("spectrum") or {}
        if "threetone" in disp:
            assert disp["threetone"]["hz"] is None and disp["threetone"]["playedOther"] == "9, 10.05 and 20 kHz"
        p = PR.present("imd", res)
        assert not [f for f in p["figures"] if f["card"] and f["id"] == "threeImd" and f["id"] not in
                    [x["id"] for x in p["missing"]]]
        assert [x["id"] for x in p["missing"] if x["id"].startswith("three")] == ["threeImd"]
    finally:
        ctl.shutdown()


def test_n6_a_range_without_an_upper_end_is_not_judged_by_a_maximum(runs):
    from app import limits as LM
    from app.readings import readings_rows
    ctl, now, before, rid = runs
    seen = json.loads(json.dumps(now["results"]))
    for r in _procs({"results": seen})["spectra.three_tone"]["readings"]:
        if r["key"] == "threeImd":
            r.update(value=-81.0, bound=None, interval=[-81.0, None],
                     standing={"word": "interval", "marginDb": None, "ownDb": None, "text": "products under the noise"})
    row = next(r for r in readings_rows("imd", seen) if r[0] == "Three-tone IMD")
    assert row[1] == "> −81 dB (its range has no upper end, so it is not judged against a maximum)", row
    rule = [{"meas": "imd", "reading": "Three-tone IMD", "channel": "LR", "min": None, "max": -80.0, "margin": 0.0}]
    g = LM.grade_rules("imd", seen, rule)[0]
    assert g["state"] == "not read" and not g["values"], g
    # an "at least" is met by what the range is at least, as any ">" bound meets one
    assert LM.grade_rules("imd", seen, [dict(rule[0], min=-90.0, max=None)])[0]["state"] == "pass"
