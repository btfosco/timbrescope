"""The DAC result's record and reach [design 11.1; AES17 3.7, 4.1, 4.4, 4.5, 5.1.3; design F4/F5 5]: app.dacanalyse
and app.dacviews.

What the record carries (the conditions, the input word length, the device check's gain, each part's averaging at the
default block and at the blocks a procedure reads it in), and the procedures each run reaches where their parts are
played. One short session on a simulated DAC serves every test here (test_dac_app_analyse's bench and Raw helper), so
the file stays quick.

Where the expected numbers come from: the effective number of averages is computed here from Hann's overlap
correlation [Heinzel 2002, section 10, eq. 27; C.4] by Welch's variance formula for overlapping segments; the
harmonics and levels are those planted in the simulated DAC (its third-order bend, the known:<deg> parts' -80 dBc);
the agreement limits are the program's own [design 10.4 K4, K5]."""
import pytest

from app import dacanalyse as DA
from app import dacviews as V
from app import engine as E
from dac import model as M
from dac import run as RUN
from dac.model import spec
from test_dac_app_analyse import RATE, Bench, _native_dir, _readable, _shape, _sine, make_raw, settings  # noqa: F401

KNOWN_DBC = -80.0                 # the injected second harmonic of the known:<deg> parts, against the tone
# [design F4/F5 5] by its own arithmetic: Hann blocks at 50 % overlap correlate 1/6 with the next block (0.167,
# [Heinzel 2002, eq. 27; C.4]) and not at all further on, so N blocks count as N / (1 + 2 (1 - 1/N) (1/6)^2).
# F4/F5 5 writes n / (1 + 2 Σ ρⱼ) with ρⱼ the correlation of the blocks' power estimates, which for noise is the
# square of Heinzel's overlap correlation (eq. 27), hence (1/6)^2; the (1 - 1/N) factor is Welch's finite-count form
# of the variance of overlapped segments (a textbook result), which the program also uses (qa403.measure's
# effective_averages_of); F4/F5's form is its limit for many blocks
HANN_RHO_50 = 1.0 / 6.0
EFF_TOL = 1e-3


def _welch_eff(n):
    return n / (1.0 + 2.0 * (1.0 - 1.0 / n) * HANN_RHO_50 ** 2) if n > 1 else 1.0


def _known(deg):
    return spec("known-distortion", RATE, bits=24, level=-6.0, freq=997.0,
                params={"h": 2, "ratio_db": KNOWN_DBC, "phase_deg": float(deg), "level_of": "tone"})


@pytest.fixture(scope="module")
def reach_raw(tmp_path_factory):
    """One short session on a DAC with a little third-order bend, captured at 96 kHz (a capture at the DAC's own rate
    folds the images next to harmonics near half the rate onto them): t1 (thd), t60 and zero (noise, and the device
    check's zero), three known:<deg> parts (K4, played under dac.checks "All"), the 41 + 7993 Hz pair (imd) and
    lvl:-1 on two ranges (tvl)."""
    b = Bench(tmp_path_factory.mktemp("reach"), fs=96000, a3=1e-3)
    plans = [RUN.Plan("t1", _sine(-1.0), 0.3, "one"), RUN.Plan("t60", _sine(-60.0), 0.4, "one"),
             RUN.Plan("zero", spec("zero", RATE, bits=24, dither="tpdf", zero="dither"), 0.4, "one", pilots=True)]
    plans += [RUN.Plan(f"known:{d}", _known(d), 0.25, "one") for d in (0, 120, 240)]
    plans += [RUN.Plan("pair:mod", spec("pair", RATE, bits=24, level=-2.0, params={"name": "mod"}), 0.4, "one"),
              RUN.Plan("lvl:-1", _sine(-1.0), 0.25, "two")]
    try:
        raw = make_raw(b, "noise", plans)
    finally:
        b.close()
    return raw


def _subset(raw, meas, names, **meta):
    """The same captures as a run of `meas` that played only these parts (the Raw's arrays are read by part name)."""
    return E.Raw(meas, raw.fs, raw.arrays, {**raw.meta, **meta,
                                            "parts": [e for e in raw.meta["parts"] if e["name"] in names]})


def _result(res, name):
    return M.Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == name))


def _record_rows(res):
    rows = V.readings_rows(res)
    i = [row[0] for row in rows].index("Route")
    return {row[0]: row[1] for row in rows[i:]}


# ---------------------------------------------------------------------------------------------------------------------
# The record's conditions and word lengths [design 11.1; AES17 3.7, 4.1, 4.4, 4.5, 5.1.3]
# ---------------------------------------------------------------------------------------------------------------------

def test_the_record_carries_the_conditions_and_the_input_word_length_only_when_known(reach_raw, monkeypatch):
    raw = _subset(reach_raw, "dac", ("t60",))
    monkeypatch.setitem(DA.PROCEDURES, "dac", ["aes17.max_levels"])      # the record is the run's whatever ran: quick
    assert {"emphasis", "temperatureC", "warmUp"} <= set(DA.RECORD_ITEMS)
    assert not {"inputBits", "bitsInUse"} & set(DA.RECORD_ITEMS)          # not on every run
    # 0 is "not stated" for the input word length and the temperature; the warm-up and emphasis as the settings give
    rec = DA.analyse(raw, settings(inputBits=0, temperatureC=0.0, emphasis=""))["dac"]["record"]    # the shared settings state both
    assert "inputBits" not in rec and "bitsInUse" not in rec
    assert rec["emphasis"] == DA.EMPHASIS_NOT_STATED == "Not stated"
    assert rec["temperatureC"] is None
    assert rec["warmUp"] == {"statedMin": 5.0, "timed": False}
    # stated: the input word length, the emphasis, the room temperature, the warm-up; the toggle's figure from the Raw
    raw2 = E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "bitsInUse": 20})
    rec2 = DA.analyse(raw2, settings(inputBits=16, emphasis="Off, as the maker recommends", temperatureC=23.5,
                                     warmupMin=30.0))["dac"]["record"]
    assert rec2["inputBits"] == 16 and rec2["bitsInUse"] == 20
    assert rec2["emphasis"] == "Off, as the maker recommends"
    assert rec2["temperatureC"] == 23.5 and rec2["warmUp"] == {"statedMin": 30.0, "timed": False}


def _thdn_departures(res, ch="L"):
    r = M.Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == "aes17.thdn"))
    return [d for d in r.reading("thdn", ch).departures if d.startswith("AES17 5.1.3")]


def test_the_5_1_3_departure_follows_the_input_word_length_the_record_carries(reach_raw, monkeypatch):
    """[AES17 5.1.3] dithers at the DAC's input word length [AES17 3.7; design errata E8]: the 24-bit stimulus
    departs when the record says the DAC takes 16 bits, as stated or as the [AES17 6.7.3] toggle found it, and not
    when it says 24."""
    raw = _subset(reach_raw, "thd", ("t1",))
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["aes17.thdn"])            # end to end through analyse, one procedure
    assert {e["spec"]["bits"] for e in raw.meta["parts"]} == {24}
    same = DA.analyse(raw, settings(inputBits=24))
    assert same["dac"]["record"]["inputBits"] == 24 and _thdn_departures(same) == []
    stated = DA.analyse(raw, settings(inputBits=16))
    deps = _thdn_departures(stated)
    assert deps and "16 bits (as stated)" in deps[0], deps
    assert "AES17 5.1.3" in stated["dac"]["record"]["departures"]
    found = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "bitsInUse": 16}), settings())
    deps = _thdn_departures(found)
    assert deps and "16 bits (as the 6.7.3 toggle found it)" in deps[0], deps
    # the stated length goes before the toggle's (aes17.input_word_length's order)
    both = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "bitsInUse": 16}), settings(inputBits=24))
    assert _thdn_departures(both) == []


# ---------------------------------------------------------------------------------------------------------------------
# [design 9.1]: full scale in volts from the device check's gain, on every later run
# ---------------------------------------------------------------------------------------------------------------------

def test_a_later_run_takes_full_scale_from_the_gain_its_meta_carries(reach_raw, monkeypatch):
    """The controller carries the last device check's gain into a later run's meta (app.dacsource): that run's record
    keeps it and its views take full scale from it, as the window does, not from L2 raised by L1."""
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["aes17.thdn"])
    gain = {"L": 6.02, "R": 5.5}
    # L1 under full scale on a DAC compressing there: L2 raised by L1 would read low
    res = DA.analyse(_subset(reach_raw, "thd", ("t1",), l1Dbfs=-6.0, l2V=0.944, gainDbVfs=6.02,
                             gainDbVfsByChannel=gain), settings())
    rec = res["dac"]["record"]
    assert rec["gainDbVfsByChannel"] == gain and rec["gainDbVfs"] == 6.02
    lv = V._Levels(res)
    assert lv.full_scale_from("L") == V.FULL_SCALE_FROM_GAIN
    assert lv.full_scale_v("L") == pytest.approx(10.0 ** (6.02 / 20.0), rel=1e-9)
    assert lv.full_scale_v("R") == pytest.approx(10.0 ** (5.5 / 20.0), rel=1e-9)
    assert V.FULL_SCALE_FROM_GAIN in _record_rows(res)["Full scale (the volts beside each dBFS level)"]
    # without the gain: L2 raised by L1, and the row says so
    bare = DA.analyse(_subset(reach_raw, "thd", ("t1",), l1Dbfs=-6.0, l2V=0.944), settings())
    assert "gainDbVfs" not in bare["dac"]["record"]
    assert V._Levels(bare).full_scale_from("L") == V.FULL_SCALE_FROM_L2
    # a device check measures afresh: an earlier check's gain in its meta is not kept when it measured none itself
    monkeypatch.setitem(DA.PROCEDURES, "dac", ["aes17.max_levels"])
    chk = DA.analyse(_subset(reach_raw, "dac", ("t60",), gainDbVfs=-40.0, gainDbVfsByChannel={"L": -40.0}),
                     settings())["dac"]["record"]
    assert "gainDbVfs" not in chk and "gainDbVfsByChannel" not in chk


# ---------------------------------------------------------------------------------------------------------------------
# [design F4/F5 5]: each part's remainder spectrum, its overlap and effective averages
# ---------------------------------------------------------------------------------------------------------------------

def test_the_remainder_averaging_figures_match_their_own_arithmetic():
    """48000 samples at 96 kHz: 10 Hann blocks of 8192 at 50 % (9.524 effective); the same record read in blocks of
    16384 has 4 (3.840 effective); a block longer than the record is refused. Both figures from _welch_eff above."""
    nb, blocks, ov, eff = DA._remainder_averages(48000, 96000, "hann")
    assert (nb, blocks) == (8192, 10) and 100.0 * ov == pytest.approx(50.0, abs=0.1)
    assert eff == pytest.approx(9.524, abs=EFF_TOL) and eff == pytest.approx(_welch_eff(10), abs=EFF_TOL)
    nb, blocks, ov, eff = DA._remainder_averages(48000, 96000, "hann", 16384)
    assert (nb, blocks) == (16384, 4) and 100.0 * ov == pytest.approx(50.0, abs=0.1)
    assert eff == pytest.approx(3.840, abs=EFF_TOL) and eff == pytest.approx(_welch_eff(4), abs=EFF_TOL)
    with pytest.raises(ValueError):
        DA._remainder_averages(48000, 96000, "hann", 65536)


def test_each_part_s_points_carry_the_default_block_s_and_each_procedure_s_own(reach_raw):
    """The points figures are the band sums' default block's; [AES17 6.3.6]'s 40 Hz bands read the pair in longer
    blocks, and
    the part's points carry that procedure's own blocks and effective averages beside, as the report prints them."""
    from dac.clock import coherent as C
    DA.clear_cache()    # so the only pair:mod in the cache is the part this analysis split, not an older one
    res = DA.analyse(_subset(reach_raw, "imd", ("pair:mod",)), settings())
    e = res["dac"]["record"]["points"]["pair:mod"]
    p = next(p for p, _r, _d in DA._CACHE.values() if p.name == "pair:mod")
    n_rec, fs = len(p.split.remainder["L"]), int(p.grid.fs)
    # the record's own periods and rate agree with the remainder that was split (the grid holds a whole number of
    # periods, dac.clock.resample.to_grid)
    assert e["periods"] and e["periodFrames"] and e["gridFs"], e
    assert (e["periods"] * e["periodFrames"], e["gridFs"]) == (n_rec, fs), (e, n_rec, fs)
    hop = e["remainderPoints"] // 2
    assert e["remainderPoints"] == C.remainder_block(n_rec, fs)
    assert e["remainderBlocks"] == 1 + (n_rec - e["remainderPoints"]) // hop
    assert e["overlapPct"] == pytest.approx(50.0, abs=0.1)
    assert e["effectiveAverages"] == pytest.approx(_welch_eff(e["remainderBlocks"]), abs=EFF_TOL)
    own = [o for o in e["ownBlocks"] if o["procedure"] == "aes17more.mod_dist"]
    assert len(own) == 1, e["ownBlocks"]
    o = own[0]
    # 40 Hz bands want a bin no wider than 5 Hz: longer blocks than the default, so fewer of them
    assert o["remainderPoints"] > e["remainderPoints"] and fs / o["remainderPoints"] <= 40.0 / 8.0
    assert o["remainderBlocks"] == 1 + (n_rec - o["remainderPoints"]) // (o["remainderPoints"] // 2)
    assert o["remainderBlocks"] < e["remainderBlocks"]
    assert o["effectiveAverages"] == pytest.approx(_welch_eff(o["remainderBlocks"]), abs=EFF_TOL)
    assert o["overlapPct"] == pytest.approx(50.0, abs=0.1)
    row = _record_rows(res)["Points of pair:mod"]
    assert (f"remainder at the default block: {e['remainderBlocks']} blocks of {e['remainderPoints']} points"
            in row), row
    assert (f"read by {V._procedure_title('aes17more.mod_dist')} in longer blocks: {o['remainderBlocks']} blocks of "
            f"{o['remainderPoints']} points, overlap 50 %") in row, row


# ---------------------------------------------------------------------------------------------------------------------
# Reach: the procedures each run calls where their parts are played
# ---------------------------------------------------------------------------------------------------------------------

def test_noise_runs_k1_and_k5_on_its_idle_noise(reach_raw):
    assert {"checks.k1_analyzer", "checks.k5_chain", "checks.k5_split"} <= set(DA.PROCEDURES["noise"])
    res = DA.analyse(_subset(reach_raw, "noise", ("t60", "zero")), settings())
    _shape(res)
    _readable(res)
    k1 = _result(res, "checks.k1_analyzer")
    assert not k1.reading("k1IdleNoise", "L").is_dash and k1.reading("k1IdleNoise", "L").unit == "dBV CCIR-RMS"
    assert not k1.reading("k1DynamicRange", "L").is_dash
    chain = _result(res, "checks.k5_chain")
    assert not chain.reading("k5Chain:idleNoise:zero", "L").is_dash
    assert abs(chain.reading("k5ChainDiff:idleNoise:zero", "L").value) <= 0.1      # CHAIN_AGREE_DB
    split = _result(res, "checks.k5_split")
    assert not split.reading("k5Split:band:zero", "L").is_dash
    assert [c.word for c in split.checks] == ["confirmed", "confirmed"]
    # the headline and repeatability stand as they were: X23 last, the headline the noise's own
    assert res["dac"]["headline"][0] == "idleNoise" and res["dac"]["results"][-1]["procedure"] == DA.REPEAT_PROCEDURE
    assert not res["dac"]["gated"]
    # [AES17 6.5.1]'s bands, half the mains frequency (30 Hz at 60 Hz), read digital zero in longer blocks: the record
    # says so beside the default block's figures
    own = res["dac"]["record"]["points"]["zero"]["ownBlocks"]
    assert any(o["procedure"] == "aes17more.power_line" for o in own), own


def test_the_device_check_draws_its_spectrum_view_from_digital_zero(reach_raw):
    """plots.DAC_VIEW_MAP names "spectrum" for the dac page: the mains products on digital zero [AES17 6.5.1;
    design 12.3] draw it."""
    assert "aes17more.power_line" in DA.PROCEDURES["dac"]
    res = DA.analyse(_subset(reach_raw, "dac", ("t60", "zero")), settings())
    sp = res["graph"]["views"].get("spectrum")
    assert sp and sp["series"] and {s["channel"] for s in sp["series"]} == {"L", "R"}
    assert sp["x"]["unit"] == "Hz" and len(sp["series"][0]["x"]) == 5
    assert not _result(res, "aes17more.power_line").reading("powerLine", "L").is_dash
    # a check that played no zero: a dash saying so, and the rest of the check stands
    bare = DA.analyse(_subset(reach_raw, "dac", ("t60",)), settings())
    pl = _result(bare, "aes17more.power_line")
    assert pl.readings and all(x.is_dash and x.reason == M.NOT_MEASURED for x in pl.readings)
    assert bare["dac"]["headline"][0] == "l1Dbfs"


def test_thd_runs_x13_and_k4_and_k4_is_a_dash_without_known_parts(reach_raw, monkeypatch):
    assert {"spectra.x13_folding", "checks.k4_known"} <= set(DA.PROCEDURES["thd"])
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["aes17.thdn", "spectra.x13_folding", "checks.k4_known"])
    res = DA.analyse(_subset(reach_raw, "thd", ("t1",)), settings())
    x13 = _result(res, "spectra.x13_folding")
    r = x13.reading("foldCandidates:t1", "L")
    assert r is not None and not r.is_dash        # at 48 kHz no harmonic of 997 Hz to the 10th lies above 24 kHz
    k4 = _result(res, "checks.k4_known")
    assert all(x.is_dash and x.reason == M.NOT_MEASURED for x in k4.readings) and k4.readings
    assert res["dac"]["headline"][0] == "thdn"
    # with the known:<deg> parts (played under dac.checks "All"): the circle's radius is the harmonic as sent
    known = DA.analyse(_subset(reach_raw, "thd", ("known:0", "known:120", "known:240")), settings())
    _readable(known)
    k4 = _result(known, "checks.k4_known")
    for ch in ("L", "R"):
        # the centre: this DAC makes no second harmonic of its own, so it lies far under the clock's leakage and the
        # gate [design 8.4] shows it as a dash saying so; the radius is the injected harmonic, well clear of it
        # [design 10.4 K4]
        c = k4.reading("k4Centre", ch)
        assert not c.is_dash or "clock" in c.reason, c
        assert k4.reading("k4Radius", ch).value == pytest.approx(KNOWN_DBC, abs=0.5), ch
        assert abs(k4.reading("k4RadiusError", ch).value) <= 0.5               # KNOWN_AGREE_DB
    assert [c.word for c in k4.checks] == ["confirmed", "confirmed"]


def test_tvl_runs_k2_on_its_levels_read_on_two_ranges(reach_raw):
    assert "checks.k2_ranges" in DA.PROCEDURES["tvl"]
    res = DA.analyse(_subset(reach_raw, "tvl", ("lvl:-1",)), settings())
    _readable(res)
    k2 = _result(res, "checks.k2_ranges")
    # the DAC's third harmonic, read on the first range and compared with the reading one range up [design 7.2]
    h3 = k2.reading("k2Harmonic:h3:lvl:-1", "L")
    assert h3 is not None and not h3.is_dash and -80.0 < h3.value < -60.0, h3
    d3 = k2.reading("k2Diff:h3:lvl:-1", "L")
    # the difference between ranges is far under the harmonic: a figure, or a dash from the clock's gate [design 8.4]
    # when it
    # lies under the clock's leakage, as on a simulated DAC whose two ranges agree
    assert d3 is not None and ((not d3.is_dash and d3.value < h3.value) or "clock" in d3.reason), d3
    assert [c.name for c in k2.checks] == ["K2 two ranges (lvl:-1)"]
    assert res["dac"]["headline"] == ["gainNonlinearity"]
    assert res["dac"]["results"][-1]["procedure"] == DA.REPEAT_PROCEDURE


def test_imd_runs_the_two_two_clock_methods_on_its_pairs(reach_raw):
    assert "turnback.k5_methods" in DA.PROCEDURES["imd"]
    res = DA.analyse(_subset(reach_raw, "imd", ("pair:mod",)), settings())
    _readable(res)
    k5 = _result(res, "turnback.k5_methods")
    assert "pair:mod" in k5.record["methods"]["parts"]
    # the pair's third harmonics (of 41 Hz, and of 7993 Hz under half the rate) stand over the noise: compared, and
    # the two two-clock methods [design 8.2, 8.6; design T27] agree on a DAC whose only fault is its bend
    figs = [x for x in k5.readings if not x.is_dash]
    assert figs and all(abs(x.value) <= 0.5 for x in figs), [(x.key, x.value, x.reason) for x in k5.readings]
    assert [c.word for c in k5.checks] == ["confirmed"], [(c.name, c.word, c.detail) for c in k5.checks]
    assert "methods" in res["graph"]["views"] and res["dac"]["headline"][0] == "diffFreq"
