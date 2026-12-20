"""Three-tone intermodulation (imd.std "Three-tone"): the signal as played; a device of known second- and third-order
terms whose products are worked out here, independently of the program, product by product and total by total;
products that fall together, on a tone or on a mains multiple, marked and left out; both references; limits on each
new result; a level sweep; a run read back and graded again; the inputs' protection."""
import json
import math

import numpy as np
import pytest

from app import engine as E
from app import imd as I
from app import idle as _idle
from app import limits as LM
from app import present_pages as PP
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403.fake import FakeAnalyzer

A2, A3 = 1e-3, 1e-3                      # the device: y = x + A2 x^2 + A3 x^3, volts (qa403.fake's distortion)


def qa_with(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def settings(**g):
    s = ST.defaults()
    s["imd"].update(dict(std="Three-tone", fft=65536, level=-6.0), **g)
    return s


def run(qa, mains=60, **g):
    s = settings(**g)
    s["noise"]["mains"] = mains
    raw = I.acquire(E.Ctx(qa, s))
    return I.analyse(raw, s), s, raw


# ---- the products of a polynomial, worked out here from trigonometry alone -------------------------------------------

def expected(freqs, amps, a2=A2, a3=A3):
    """{(a, b, c): peak volts} of every product of orders 2 and 3 of x = sum A_i sin(2 pi f_i t) through
    y = x + a2 x^2 + a3 x^3, and each tone's own peak at the output. Second order: a2 A_i A_j at f_i +/- f_j. Third
    order: (3/4) a3 A_i^2 A_j at 2 f_i +/- f_j; (3/2) a3 A_i A_j A_k at f_i +/- f_j +/- f_k. The tones: A_i + a3 (3/4
    A_i^3 + 3/2 A_i sum_j A_j^2)."""
    out = {}

    def put(co, v):
        f = sum(c * f_ for c, f_ in zip(co, freqs))
        if f < 0:
            co = tuple(-c for c in co)
        out[co] = v
    for i in range(3):
        for j in range(i + 1, 3):
            for sgn in (1, -1):
                co = [0, 0, 0]
                co[i], co[j] = 1, sgn
                put(tuple(co), a2 * amps[i] * amps[j])
    for i in range(3):
        for j in range(3):
            if i != j:
                for sgn in (1, -1):
                    co = [0, 0, 0]
                    co[i], co[j] = 2, sgn
                    put(tuple(co), 0.75 * a3 * amps[i] ** 2 * amps[j])
    for s2 in (1, -1):
        for s3 in (1, -1):
            put((1, s2, s3), 1.5 * a3 * amps[0] * amps[1] * amps[2])
    tones = [a + a3 * (0.75 * a ** 3 + 1.5 * a * sum(b * b for k, b in enumerate(amps) if k != i)) for i, a in enumerate(amps)]
    return out, tones


def db(p):
    return 10 * math.log10(p)


def test_the_signal_three_tones_on_bins_at_their_levels_peaking_as_the_sine_of_the_level():
    """Three tones as typed, moved to bins; their amplitudes split the peak of the sine of the level in the ratio of
    their levels (the level means what it means for every IMD signal); a loopback records them so."""
    qa = qa_with()
    r, s, raw = run(qa, tl2=-6.0, tl3=3.0)
    fs, n = qa.sample_rate, 65536
    hz, rel = I.three_tones(fs, n, s["imd"])
    assert [round(f / (fs / n)) * (fs / n) for f in hz] == pytest.approx(hz, abs=1e-6)
    assert hz == pytest.approx([9000.0, 10050.0, 20000.0], abs=fs / n)
    assert rel == pytest.approx([1.0, 10 ** (-6 / 20), 10 ** (3 / 20)])
    amps = I.three_amplitudes(-6.0, rel)
    assert sum(amps) == pytest.approx(math.sqrt(2) * 10 ** (-6 / 20))
    x = raw.arrays["L"][0].astype(float)
    X = np.abs(np.fft.rfft(x)) * 2 / len(x)
    for f, a in zip(hz, amps):
        assert X[int(round(f / (fs / n)))] == pytest.approx(a, rel=2e-3)
    assert 0.9 * sum(amps) < np.max(np.abs(x)) <= sum(amps) * 1.002
    assert I.rms_ratio(s["imd"], fs) == pytest.approx(math.sqrt(sum(a * a for a in amps)) / sum(amps))
    assert I.rms_ratio(settings()["imd"], fs) == pytest.approx(1 / math.sqrt(3))
    L = r["channels"]["L"]
    for i, a in enumerate(amps):
        assert L[f"tone{i + 1}"] == pytest.approx(20 * math.log10(a / math.sqrt(2)), abs=0.02)
    assert L["level"] == pytest.approx(-6.0, abs=0.02)


@pytest.mark.parametrize("levels", [(0.0, 0.0), (-6.0, 3.0)])
def test_every_product_and_every_total_as_the_polynomial_gives_them(levels):
    """A device y = x + 1e-3 x^2 + 1e-3 x^3: each product read alone, and each total (the power sum of its products
    read alone), against the three tones' RMS sum, within 0.1 dB of the trigonometry above."""
    qa = qa_with(distortion=(A2, A3))
    r, s, _ = run(qa, tl2=levels[0], tl3=levels[1])
    hz, rel = I.three_tones(qa.sample_rate, 65536, s["imd"])
    exp, tones = expected(hz, I.three_amplitudes(-6.0, rel))
    ref = sum(t * t / 2 for t in tones)
    L = r["channels"]["L"]
    rows = {p["name"]: p for p in L["products"]}
    assert len(rows) == 22
    sums = {k: 0.0 for k in I.THREE_TOTALS}
    worst = 0.0
    for p in L["products"]:
        co = tuple(p["coeff"])
        v = exp[co]
        if p["on"] is not None:
            assert p["dbc"] is None and p["why"]
            continue
        want = db(v * v / 2 / ref)
        assert p["dbc"] == pytest.approx(want, abs=0.1), (p["name"], p["dbc"], want)
        worst = max(worst, abs(p["dbc"] - want))
        for k in ("imd", "d2" if p["order"] == 2 else "d3") + (("beat",) if p["cls"] == "beat" else ()):
            sums[k] += v * v / 2
    for k in I.THREE_TOTALS:
        assert L["totals"][k]["imd"] == pytest.approx(db(sums[k] / ref), abs=0.1), k
    assert L["imd"] == L["totals"]["imd"]["imd"] and L["beat"] == L["totals"]["beat"]["imd"]
    assert r["reference"] == "the three tones, their RMS sum"
    assert worst < 0.1
    # the defaults: f2 - f1 and f3 - f2 - f1 near 1 kHz are read; f3 + f2 + f1 is outside the band at 48 kHz
    assert rows["f2 − f1"]["on"] is None and 1000 < rows["f2 − f1"]["hz"] < 1100
    assert rows["f3 − f2 − f1"]["on"] is None and rows["f3 − f2 − f1"]["cls"] == "beat"
    assert rows["f3 + f2 + f1"]["on"] == "band"


def test_one_tone_reference_is_the_loudest_and_reads_higher_by_the_power_ratio():
    """IMD reference: the three tones' RMS sum, or one tone, the loudest (tone 3 when they are equal); the same products
    read 10 log(sum of the tones' powers / the loudest's) higher against one tone."""
    qa = qa_with(distortion=(A2, A3))
    r_rms, _, raw = run(qa)
    s1 = settings(ccifRef="One tone")
    r_one = I.analyse(raw, s1)
    assert r_one["reference"] == "the upper tone (the three equal as played)" and r_one["refTone"] == 3
    L0, L1 = r_rms["channels"]["L"], r_one["channels"]["L"]
    for k in I.THREE_TOTALS:
        assert L1["totals"][k]["imd"] - L0["totals"][k]["imd"] == pytest.approx(10 * math.log10(3), abs=0.02)
    r_l, _, _ = run(qa_with(distortion=(A2, A3)), tl2=4.0, ccifRef="One tone")
    assert r_l["reference"] == "the middle tone, the loudest as played" and r_l["refTone"] == 2


def test_products_that_fall_together_or_on_a_tone_are_marked_and_left_out():
    """Equally spaced tones (5, 7 and 9 kHz): f2 - f1 and f3 - f2 fall together, 2 f2 - f1 on tone 3, 2 f2 - f3 on tone
    1. Each such product is marked with the reason and left out of every total; the totals are
    the power sums of the products read alone."""
    qa = qa_with(distortion=(A2, A3))
    r, s, _ = run(qa, tf1=5000.0, tf2=7000.0, tf3=9000.0)
    L = r["channels"]["L"]
    rows = {p["name"]: p for p in L["products"]}
    assert rows["f2 − f1"]["on"] == "product" and rows["f3 − f2"]["on"] == "product"
    assert rows["f2 − f1"]["why"] == "on f3 − f2" and rows["f3 − f2"]["why"] == "on f2 − f1"
    assert rows["2 f2 − f1"]["on"] == "tone" and rows["2 f2 − f1"]["why"] == "on the upper tone"
    assert rows["2 f2 − f3"]["on"] == "tone" and rows["2 f2 − f3"]["why"] == "on the lower tone"
    hz, rel = I.three_tones(qa.sample_rate, 65536, s["imd"])
    exp, tones = expected(hz, I.three_amplitudes(-6.0, rel))
    ref = sum(t * t / 2 for t in tones)
    d2 = sum(exp[tuple(p["coeff"])] ** 2 / 2 for p in L["products"] if p["order"] == 2 and p["on"] is None)
    assert L["totals"]["d2"]["imd"] == pytest.approx(db(d2 / ref), abs=0.1)
    assert L["totals"]["d2"]["productsRead"] == sum(1 for p in L["products"] if p["order"] == 2 and p["on"] is None)
    # the table says why, and the products left out show no level
    t = PP.analogue("imd", r, {})["tables"][0]
    row = next(x for x in t["rows"] if x[0] == "f2 − f1")
    assert row[-1] == "Excluded: on f3 − f2" and row[3] == "—"


def test_a_product_on_a_mains_multiple_is_read_and_marked():
    """On 50 Hz mains Cordell's f2 - f1 (1050 Hz, the 21st multiple) and f3 - f2 - f1 (950 Hz, the 19th) lie where a hum
    line reads as them: read, counted and marked, as CCIF's 1 kHz product is (tests/test_imd_three_screen.py has the
    rest); on 60 Hz mains nothing is marked."""
    r50, _, _ = run(qa_with(distortion=(A2, A3)), mains=50)
    rows = {p["name"]: p for p in r50["channels"]["L"]["products"]}
    assert rows["f2 − f1"]["on"] is None and rows["f2 − f1"]["hum"] == "on the 21st multiple of the 50 Hz mains"
    assert rows["f3 − f2 − f1"]["on"] is None and rows["f3 − f2 − f1"]["mains"] == 19
    r60, _, _ = run(qa_with(distortion=(A2, A3)), mains=60)
    rows = {p["name"]: p for p in r60["channels"]["L"]["products"]}
    assert rows["f2 − f1"]["on"] is None and rows["f3 − f2 − f1"]["on"] is None and not rows["f2 − f1"]["mains"]
    assert r50["channels"]["L"]["totals"]["beat"]["productsRead"] == r60["channels"]["L"]["totals"]["beat"]["productsRead"]


def test_three_tones_that_cannot_be_read_are_refused_before_anything_plays():
    qa = qa_with()
    with pytest.raises(E.MeasureError, match="The lower tone and the middle tone lie closer than"):
        run(qa, tf1=9000.0, tf2=9002.0, tf3=20000.0)
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Three-tone", "tf2": 8000.0}})
    with pytest.raises(ST.SettingsError, match="no rule for moving together"):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Three-tone", "mode": "Frequency"}})


def test_a_clean_loopback_reads_below_the_noise_with_a_bound():
    r, _, _ = run(qa_with())
    L = r["channels"]["L"]
    for k in I.THREE_TOTALS:
        assert L["totals"][k]["imd"] is None and L["totals"][k]["bound"] is not None and L["totals"][k]["bound"] < -100
    cards = {f["id"]: f for f in PP.analogue("imd", r, {})["figures"]}
    assert cards["imd"]["per"]["L"]["standing"] == "below the noise" if "L" in cards["imd"]["per"] else True


def test_a_limit_grades_each_new_result():
    """The IMD limit grades Three-tone IMD; a limit on a reading (a rule) grades Second-order IMD, Third-order IMD and
    Triple beat, each by its own figure."""
    r, _, _ = run(qa_with(distortion=(A2, A3)))
    L = r["channels"]["L"]
    assert E.verdict("imd", r, {"imd": -60.0})["pass"] is True
    assert E.verdict("imd", r, {"imd": -75.0})["pass"] is False
    names = [row[0] for row in readings_rows("imd", r)]
    for label, k in (("Three-tone IMD", "imd"), ("Second-order IMD", "d2"), ("Third-order IMD", "d3"), ("Triple beat", "beat")):
        assert label in names
        v = L["totals"][k]["imd"]
        ok = LM.grade("imd", r, {"imd": 0.0}, {"rules": LM.check_rules([{"meas": "imd", "reading": label, "channel": "LR", "max": v + 1.0}])})
        bad = LM.grade("imd", r, {"imd": 0.0}, {"rules": LM.check_rules([{"meas": "imd", "reading": label, "channel": "LR", "max": v - 1.0}])})
        assert ok["pass"] is True and bad["pass"] is False, label


def test_a_level_sweep_reads_every_step():
    qa = qa_with(distortion=(A2, A3))
    r, _, _ = run(qa, mode="Sweep", step=6.0, floor="Off", **{"from": -18.0, "to": -6.0})
    assert len(r["steps"]) == 3
    for st in r["steps"]:
        x = st["L"]
        assert x["totals"]["beat"]["imd"] is not None and x["d2"] is not None
    # the third order rises 2 dB a dB against the tones, the second 1 dB a dB
    a, b = r["steps"][0]["L"], r["steps"][-1]["L"]
    assert b["d2"] - a["d2"] == pytest.approx(12.0, abs=0.3)
    assert b["d3"] - a["d3"] == pytest.approx(24.0, abs=0.3)
    out = PP.analogue("imd", r, {})
    assert out["gradeFigure"] == "worst"


def test_a_run_read_back_shows_and_grades_as_measured_and_again_with_another_reference():
    qa = qa_with(distortion=(A2, A3))
    r, s, raw = run(qa)
    back = json.loads(json.dumps(r))
    assert PP.analogue("imd", back, {})["figures"][0]["per"] == PP.analogue("imd", r, {})["figures"][0]["per"]
    assert E.verdict("imd", back, {"imd": -60.0}) == E.verdict("imd", r, {"imd": -60.0})
    raw2 = E.Raw(raw.meas, raw.fs, raw.arrays, json.loads(json.dumps(raw.meta)))
    again = I.analyse(raw2, s)
    assert again["channels"]["L"]["totals"] == r["channels"]["L"]["totals"]
    one = I.analyse(raw2, settings(ccifRef="One tone"))
    assert one["channels"]["L"]["imd"] == pytest.approx(r["channels"]["L"]["imd"] + 10 * math.log10(3), abs=0.02)


def test_the_inputs_protection_charges_the_three_tones_as_a_pair_s(monkeypatch):
    """Each block is held by what the inputs that don't play read, at each line of what plays: the three tones are
    given as the lines (their peaks summed, as a pair's two are), and the level is the sine's with the same peak, so a
    step's peak against the inputs' limit is the level's."""
    seen = []
    orig = _idle.Watch.record_waveform

    def spy(self, *a, **kw):
        seen.append(kw.get("lines"))
        return orig(self, *a, **kw)
    monkeypatch.setattr(_idle.Watch, "record_waveform", spy)
    qa = qa_with()
    r, s, _ = run(qa)
    hz, _rel = I.three_tones(qa.sample_rate, 65536, s["imd"])
    assert seen and seen[0] == hz
    seen.clear()
    run(qa_with(), std="CCIF")
    assert len(seen[0]) == 2
