"""Three-tone: which products are read. A product on a mains multiple is read, counted and marked, and the run warns as
CCIF's does; collisions are screened against every product of orders 2 and 3 from 0 Hz to half the rate and every
harmonic of each tone; a lower tone too near 0 Hz is refused; Maximum IMD order offers Standard and 2 alone; a product
under the noise is given below its detection threshold, and a rule grades a total's unrounded upper end."""
import math

import pytest

from app import engine as E
from app import imd as I
from app import limits as LM
from app import present_pages as PP
from app.readings import readings_rows
from qa403 import signals

from test_imd_three import A2, A3, qa_with, run


def rows_of(hz, fs, n, top=3, mains=0.0):
    return {p["name"]: p for p in I.three_products(hz, fs, n, top, mains)}


# ---- A1: a product on a mains multiple ----------------------------------------------------------------------------------

def test_a_product_on_a_mains_multiple_is_read_counted_marked_and_warned():
    """On 50 Hz mains Cordell's f2 − f1 (1051 Hz, the 21st multiple) and f3 − f2 − f1 (951 Hz, the 19th) are read and kept
    in the totals, as CCIF's 1 kHz product is; each row says so, the table marks it, and a check after the run names
    them. On 60 Hz mains nothing is marked."""
    r50, _, _ = run(qa_with(distortion=(A2, A3)), mains=50)
    r60, _, _ = run(qa_with(distortion=(A2, A3)), mains=60)
    L50, L60 = r50["channels"]["L"], r60["channels"]["L"]
    rows = {p["name"]: p for p in L50["products"]}
    for nm, m in (("f2 − f1", 21), ("f3 − f2 − f1", 19)):
        assert rows[nm]["on"] is None and rows[nm]["dbc"] is not None
        assert rows[nm]["mains"] == m and rows[nm]["hum"] == f"on the {m}st multiple of the 50 Hz mains".replace("19st", "19th")
    for k in I.THREE_TOTALS:
        assert L50["totals"][k]["productsRead"] == L60["totals"][k]["productsRead"]
        assert L50["totals"][k]["imd"] == pytest.approx(L60["totals"][k]["imd"], abs=0.2)
    assert not any(p["mains"] for p in L60["products"])
    warn = [c["text"] for c in r50["checks"] if "mains" in c["text"] and "Three-tone's" in c["text"]]
    assert len(warn) == 1 and "f2 − f1 (1051.0 Hz" in warn[0] and "the 21st" in warn[0] and "f3 − f2 − f1 (950.7 Hz" in warn[0]
    assert "read and counted in the totals" in warn[0]
    assert not any("Three-tone's" in c["text"] for c in r60["checks"])
    t = PP.analogue("imd", r50, {})["tables"][0]
    assert t["head"][-1] == "Note"
    row = next(x for x in t["rows"] if x[0] == "f2 − f1")
    assert row[-1] == "On the 21st multiple of the 50 Hz mains: may include hum" and row[3] != "—"


def test_the_mains_mark_reaches_as_far_as_the_reading_does():
    """The read sums a lobe of 4 bins either side of a peak it seeks a bin either way: a mains line 6 to 8 bins off adds
    to it, so the mark reaches 8.5 bins; 9.7 bins off is clear."""
    fs, n = 48000, 65536
    b = fs / n
    k1, k3 = 12288, 27307                         # 9 kHz, about 20 kHz
    base = round(1000 / b)                        # the bin nearest 1 kHz, 0.33 bins under it
    near = rows_of([k1 * b, (k1 + base + 7) * b, k3 * b], fs, n, mains=50.0)
    far = rows_of([k1 * b, (k1 + base + 10) * b, k3 * b], fs, n, mains=50.0)
    assert near["f2 − f1"]["on"] is None and near["f2 − f1"]["mains"] == 20
    assert far["f2 − f1"]["on"] is None and far["f2 − f1"]["mains"] is None


# ---- A2: collisions, whatever the order read ----------------------------------------------------------------------------

@pytest.mark.parametrize("bins, fs, n, top, name, why", [
    ((1001, 1601, 3802), 48000, 32768, 2, "f3 − f2", "on 2 f2 − f1"),            # f3 − f2 on a third-order product, order 2 read
    ((4002, 9374, 10742), 48000, 32768, 3, "f3 + f1", "on 2 f2 − f1"),           # 2 f2 − f1 just past the band's top
    ((331, 1447, 5088), 48000, 32768, 3, "f3 − f2", "on the lower tone's 11th harmonic"),
])
def test_a_product_beside_another_product_or_any_harmonic_is_left_out(bins, fs, n, top, name, why):
    b = fs / n
    rows = rows_of([k * b for k in bins], fs, n, top)
    assert rows[name]["on"] in ("product", "harmonic") and rows[name]["why"] == why


@pytest.mark.parametrize("tones, top, name, other", [
    ((1000.5, 10299.3, 11302.7), 3, "2 f2 + f1", "f3 + f2"),                    # f2 + f3 outside the band, 4 bins off
    ((5000.0, 5007.3, 10004.4), 3, "f2 − f1", "f3 − 2 f1"),                     # near 0 Hz, 4 bins off (f3 − f2 − f1 6 bins off)
    ((4000.0, 6000.0, 17000.0), 2, "f2 − f1", "2 f1 − f2"),                     # order 2 read: 2 f1 − f2 on it all the same
])
def test_a_product_beside_one_outside_the_band_or_of_an_order_not_read_is_left_out(tones, top, name, other):
    fs, n = 48000, 65536
    hz = [signals.bin_centred(f, fs, n) for f in tones]
    rows = rows_of(hz, fs, n, top)
    assert rows[name]["on"] == "product" and rows[name]["why"] == "on " + other


def test_a_run_with_order_2_reads_none_of_the_colliding_second_order_products():
    r, _, _ = run(qa_with(distortion=(A2, A3)), tf1=4000.0, tf2=6000.0, tf3=17000.0, maxOrder=2)
    rows = {p["name"]: p for p in r["channels"]["L"]["products"]}
    assert rows["f2 − f1"]["on"] == "product" and rows["f2 − f1"]["dbc"] is None
    assert all(p["order"] == 2 for p in r["channels"]["L"]["products"])


# ---- A3: a lower tone too near 0 Hz -------------------------------------------------------------------------------------

def test_a_lower_tone_under_20_hz_or_9_bins_is_refused_before_anything_plays():
    b = 192000 / 32768
    why = I.three_refusal([2 * b, 7000.0, 17000.0], 192000, 32768)
    assert why and why.startswith("The lower tone (11.7 Hz) lies too near 0 Hz to be read whole") and "9 bins up" in why
    assert "52.7 Hz at this FFT size and rate" in why and why.endswith("or a larger FFT size.")
    low = I.three_refusal([signals.bin_centred(15.0, 48000, 65536), 7000.0, 17000.0], 48000, 65536)
    assert low and "at least 20 Hz" in low and low.endswith("Choose a higher frequency.")
    assert I.three_refusal([signals.bin_centred(20.0, 48000, 65536), 7000.0, 17000.0], 48000, 65536) is None
    played = []
    qa = qa_with()
    orig = qa.record_waveform
    qa.record_waveform = lambda *a, **k: played.append(1) or orig(*a, **k)
    with pytest.raises(E.MeasureError, match="lies too near 0 Hz"):
        run(qa, tf1=15.0, tf2=7000.0, tf3=17000.0)
    assert not played


# ---- A4: Maximum IMD order ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("stored", [3, 5, 7, 9])
def test_an_order_kept_from_another_type_is_read_as_standard(stored):
    assert I.three_max_order({"maxOrder": stored}) == 3
    assert I.spec(I.THREE, {"maxOrder": stored})["max_order"] == 3


def test_with_order_2_the_triple_beat_card_says_why_it_is_not_read():
    r, _, _ = run(qa_with(distortion=(A2, A3)), maxOrder=2)
    cards = {f["id"]: f for f in PP.analogue("imd", r, {})["figures"]}
    for fid in ("d3", "beat"):
        cell = next(iter(cards[fid]["per"].values()))
        assert cell["why"] == "not read: up to order 2 chosen", (fid, cell)


# ---- A5: bounds and grading ---------------------------------------------------------------------------------------------

def test_a_product_under_the_noise_is_given_below_its_detection_threshold():
    """A clean loopback: each product read alone lies under the noise; the table's bound is the detection threshold
    (the gate times the noise), not the noise."""
    r, _, _ = run(qa_with())
    L = r["channels"]["L"]
    t = PP.analogue("imd", r, {})["tables"][0]
    for p in L["products"]:
        if p["on"] is not None:
            continue
        assert p["dbc"] is None and p["boundDbc"] is not None
        g = 10 ** (p["seenDb"] / 10) - 1
        assert p["boundDbc"] == pytest.approx(p["floorDbc"] + 10 * math.log10(g), abs=0.15)
        row = next(x for x in t["rows"] if x[0] == p["name"])
        assert row[3] == "< " + PP._db(PP.PR._outward(p["boundDbc"], 0, True), 0)


def _with_total(r, k, imd, imd_max, bound):
    for c in "LR":
        t = r["channels"][c]["totals"][k]
        t.update(imd=imd, imdMax=imd_max, bound=bound, productsRead=5, productsSeen=2 if imd is not None else 0)
    return r


def _rule(r, label, mx):
    return LM.grade("imd", r, {"imd": 0.0}, {"rules": LM.check_rules([{"meas": "imd", "reading": label, "channel": "LR", "max": mx}])})


def test_a_rule_grades_a_range_by_its_upper_end_and_a_bound_unrounded():
    """A total shown as a range (−90.0 to −80.0 dB) is graded by the whole range: wholly over a limit it fails, wholly
    under it passes, and (0.52.0, one rule for every limit) cut by it, it is not judged (it failed before); a bound of
    −79.96 dB is printed "< −79.9 dB" and does not pass an 'at most −80 dB' rule."""
    r, _, _ = run(qa_with(distortion=(A2, A3)))
    _with_total(r, "d2", -90.0, -80.0, -95.0)
    row = next(x for x in readings_rows("imd", r) if x[0] == "Second-order IMD")
    assert row[1].replace("-", "−").startswith("−90.0 to −80.0 dB")
    assert _rule(r, "Second-order IMD", -85.0) is None                        # cut: not judged (0.52.0)
    rules = LM.check_rules([{"meas": "imd", "reading": "Second-order IMD", "channel": "LR", "max": -85.0}])
    assert LM.grade_rules("imd", r, rules)[0]["state"] == "not read"
    assert _rule(r, "Second-order IMD", -91.0)["more"][0]["state"] == "fail"   # wholly over the limit
    assert _rule(r, "Second-order IMD", -79.0)["pass"] is True
    _with_total(r, "beat", None, None, -79.96)
    row = next(x for x in readings_rows("imd", r) if x[0] == "Triple beat")
    assert row[1].replace("-", "−") == "< −79.9 dB"
    # (a bound settles a rule on its passing side alone; since 0.52.0 one it can't settle leaves the verdict not judged)
    assert _rule(r, "Triple beat", -80.0) is None
    rules = LM.check_rules([{"meas": "imd", "reading": "Triple beat", "channel": "LR", "max": -80.0}])
    assert LM.grade_rules("imd", r, rules)[0]["state"] == "not read"
    assert set(LM.ungraded("imd", r, {"imd": 0.0}, {"rules": rules})) == {"L", "R"}
    assert _rule(r, "Triple beat", -79.0)["pass"] is True


def test_the_help_says_what_the_level_means_for_three_tones():
    """D5: the three peaks added equal the peak of a sine at the level set."""
    import json as _json
    from pathlib import Path
    topic = _json.loads((Path(__file__).resolve().parent.parent / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    paras = " ".join(topic["topics"]["imd_three"]["paras"])
    assert "the three tones’ peaks added equal the peak of a sine at the level set" in paras


def test_a_product_a_bin_above_the_last_mains_multiple_read_is_marked_on_it():
    # 48 kHz on 65536 points, 50 Hz mains: f2 − f1 is 4097 bins, 3000.73 Hz, one bin above the 60th multiple (3 kHz, the
    # last one read): its reading takes 3000 Hz in, so it is marked
    b = 48000 / 65536
    rows = {p["name"]: p for p in I.three_products([11001 * b, 15098 * b, 27307 * b], 48000, 65536, 3, 50.0)}
    assert rows["f2 − f1"]["on"] is None and rows["f2 − f1"]["mains"] == 60
    # and a product clear of every multiple up to 3 kHz is not
    assert I.three_mains_multiple(3025.0, 48000, 65536, 50.0) is None
    assert I.three_mains_multiple(3049.9, 48000, 65536, 50.0) is None      # (the 61st is past the last one read)
