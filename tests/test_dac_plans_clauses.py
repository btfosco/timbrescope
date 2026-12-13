"""The DAC runs' plans against AES17's clauses and the design's decisions (app.dacsource.plans, plan_notes, acquire):
the levels of [AES17 6.2.8, 6.3.5, 6.3.6 and 6.8.3] (each -20 dB re the maximum input level, or a pair's peak that of
a sine at it); idle noise measured first for [AES17 6.3.7 and 6.4.5], whose levels go on down to a floor by word
length; the sweeps of [AES17 6.2.3, 6.3.2, 6.5.2 and 6.6.7] from 20 Hz to the band-edge, an octave or a third at
most; the band-edge held by every tone [AES17 3.4, 4.3]; the DAC's input word length [AES17 5.1.3, 3.7]; the parts
the readings of [design 10.2, 10.4] need (X7's pilots, X8's floor, X15's zero and lower tone, X16's pairs, K4); the
offsets of [design 10.2 X8] and the low-level tone's frequency [design 10.2 X6; design 5.1], whose defaults are the
program's own choice; the stab parts' times on the test-file route [AES17 6.2.5].

Plans are checked by their descriptions; a few short demo runs (a simulated DAC through the simulated analyzer, at
48 kHz capture) check what is told, kept and read. The end-to-end noise-modulation run is in test_dac_plans_nmod."""
import math
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac import grid as G
from dac import thresholds as T
from dac import signals
from dac.meas import aes17 as A17
from dac.meas import aes17more as AM
from dac.meas import checks as CK
from dac.meas import lowlevel as LL
from dac.signals import exact as EX
from dac.sink.base import to_stream
from dac.sim.presets import DEMO_DACS
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

FS = 48000
SHARP = "sim-sharp-filter"


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _settings(**dac):
    s = ST.defaults()
    s["dac"].update(dac)
    s["noise"]["mains"] = 50
    return s


def _by(meas, s, **kw):
    return {p.name: p for p in DS.plans(meas, s, **kw)}


def _analyzer():
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=FS, settle_s=0.02, relock_s=0.0)
    qa.connect()
    return fake, qa


def _ctx(qa, s, tmp_path, **kw):
    ctx = E.Ctx(qa=qa, settings=s, **kw)
    ctx.dac_state_dir = tmp_path / "state"
    return ctx


# ---- AES17's levels [AES17 6.2.8, 6.3.5, 6.3.6, 6.8.3] ---------------------------------------------------------------

def test_the_pairs_play_at_l1_the_multitone_and_polarity_at_l1_less_20():
    """[AES17 6.3.5, 6.3.6]: each pair's peak that of a sine at L1 (they played 1 dB under it); [AES17 6.8.3]: the
    multitone at -20 dB re L1 (it played at -10); [AES17 6.2.8]: polarity at -20 dB re L1 (it played at -1).
    [design 10.2 X16]'s other pairs at the DAC group's level, as the jitter tones are."""
    s = _settings(acquisitionS=0.5, level=-6.0)
    imd = _by("imd", s, l1_dbfs=-3.0)
    for n in ("pair:hf", "pair:mod"):
        assert imd[n].spec.level == pytest.approx(-3.0 + AM.PAIR_LEVEL_DB) == pytest.approx(-3.0), n
    assert imd["multitone"].spec.level == pytest.approx(-3.0 + AM.PHASE_LEVEL_DB) == pytest.approx(-23.0)
    for n in ("pair:60-7k", "pair:19-20k", "pair:700-1700"):
        assert imd[n].spec.level == -6.0 and imd[n].spec.p("name") == n.split(":")[1], n
        assert n.split(":")[1] in signals.AES17_PAIRS
    thd = _by("thd", s, l1_dbfs=-3.0)
    assert thd["pol:two-tone"].spec.level == pytest.approx(-3.0 + A17.POLARITY_LEVEL_DB) == pytest.approx(-23.0)
    # [AES17 6.2.8 a]: the burst too, at the same level, between pilots (a gated tone is no sine to time the clock by
    # [design 8.5])
    assert thd["pol:burst"].spec.kind == "polarity-burst" and thd["pol:burst"].pilots
    assert thd["pol:burst"].spec.level == pytest.approx(-23.0)
    # a pair at L1 = 0 dBFS is made (its peak that of a full-scale sine, lowered to the highest code, [AES17 3.12.1])
    sig = signals.make(_by("imd", s)["pair:hf"].spec)
    assert sig.figures.peak_formula <= 1.0 and max(ln.freq for ln in sig.lines) <= 20000.0


def test_tvl_and_nmod_measure_the_idle_noise_first_whatever_zero_and_dither_say():
    """[AES17 6.3.7 and 6.4.5]: the idle channel noise [AES17 6.4.2] is measured first: digital zero as [AES17 3.14] has
    it (dither alone, between pilots), even with dither off and all-zero codes chosen for the run's own zero."""
    for kw in ({}, {"dither": "Off", "zero": "All-zero codes"}):
        s = _settings(acquisitionS=0.5, **kw)
        s["nmod"]["what"] = "Low-level noise modulation (6.4.5)"
        for meas in ("tvl", "nmod"):
            ps = DS.plans(meas, s)
            z = ps[0]
            assert z.name == "zero", (meas, kw)
            assert z.spec.kind == "zero" and z.spec.zero == "dither" and z.spec.dither == "tpdf" and z.pilots
            assert [p.name for p in ps].count("zero") == 1


def test_nmods_levels_go_down_in_10_db_steps_to_the_floor_by_word_length():
    """[AES17 6.4.5]: from -40 dB re L1 down 10 dB at a time until the tone is under the idle noise, which the plan
    can't know: it goes to LOWMOD_DOWN_TO_DB (-100 dB at 16 bits, -130 dB at 24, the program's own floors) and
    noise_mod_low stops reading where the tone falls under the idle noise. The tone at 41 Hz [AES17 6.4.5]."""
    assert DS.LOWMOD_DOWN_TO_DB == {16: -100.0, 24: -130.0}
    for bits, floor in ((16, -100), (24, -130), (20, -130)):
        s = _settings(bits=bits, acquisitionS=0.5)
        s["nmod"]["what"] = "Low-level noise modulation (6.4.5)"
        ps = [p for p in DS.plans("nmod", s, l1_dbfs=-2.0) if p.name.startswith("lowmod:")]
        dbs = [float(p.name.split(":")[1]) for p in ps]
        assert dbs[0] == AM.NOISE_MOD_TOP_DB == -40.0 and dbs[-1] == floor, bits
        assert all(a - b == AM.NOISE_MOD_STEP_DB == 10.0 for a, b in zip(dbs, dbs[1:]))
        for p, db in zip(ps, dbs):
            assert p.spec.freq == AM.NOISE_MOD_FREQ_HZ and p.spec.level == pytest.approx(-2.0 + db)
    assert DS.lowmod_levels(16) == [float(-k) for k in range(40, 101, 10)]


def test_the_floors_follow_the_input_word_length_the_tones_are_dithered_at():
    """dac.inputBits 16 on a 24-bit stream: the tones are dithered at 16 bits, so the idle noise is 16-bit dither's and
    nmod stops at 16 bits' floor (-100 dB re L1), tvl's linearity steps at -100 too; with dither off the stream's
    24 bits set it (-130, -125)."""
    for kw, mod, lin in (({"inputBits": 16}, -100.0, -100.0), ({"inputBits": 16, "dither": "Off"}, -130.0, -125.0),
                         ({}, -130.0, -125.0)):
        s = _settings(bits=24, acquisitionS=0.5, **kw)
        s["nmod"]["what"] = "Low-level noise modulation (6.4.5)"
        lows = [float(p.name.split(":")[1]) for p in DS.plans("nmod", s) if p.name.startswith("lowmod:")]
        lins = [float(p.name.split(":")[1]) for p in DS.plans("tvl", s) if p.name.startswith("lin:")]
        assert lows[-1] == mod and lins[-1] == lin, kw


# ---- the sweeps [AES17 6.2.3, 6.3.2, 6.5.2, 6.6.7; 5.3, 5.4] ---------------------------------------------------------

def _freqs(ps, suffix):
    return [float(p.name.split(":")[1]) for p in ps if p.name.endswith(suffix)]


@pytest.mark.parametrize("rate", (44100, 48000, 96000, 192000))
def test_the_default_sweeps_meet_their_clauses_at_every_rate(rate):
    """[AES17 6.2.3 and 6.3.2] (an octave at most, 997 Hz among them), [AES17 6.5.2] (an octave at most) and
    [AES17 6.6.7] (a third of an octave at most), each from 20 Hz to the upper band-edge:
    dac.grid.aes17_sweep_shortfalls finds nothing to print for the default settings, and the tvf points 'ISO' (octaves)
    alike."""
    s = _settings(rate=rate, acquisitionS=0.5)
    s["oob"]["what"] = "Images"
    tvf = DS.plans("tvf", s)
    for suffix in (":-20", ":-1"):
        f = _freqs(tvf, suffix)
        assert G.aes17_sweep_shortfalls(f, "octave", 20000.0, rate, ref_hz=997.0) == [], (rate, suffix, f)
        assert G.aes17_sweep_shortfalls(f, "third", 20000.0, rate) == [], (rate, suffix, f)   # ISO3, the default
        assert 997.0 in f and 1000.0 not in f
    s["tvf"]["pts"] = "ISO"
    f = _freqs(DS.plans("tvf", s), ":-20")
    assert G.aes17_sweep_shortfalls(f, "octave", 20000.0, rate, ref_hz=997.0) == [] and 997.0 in f
    xt = DS.plans("xtalk", s)
    for suffix in (":L", ":R", ":L:0", ":R:0"):
        f = [float(p.name.split(":")[1]) for p in xt if p.name.endswith(suffix) and p.name.count(":") ==
             suffix.count(":") + 1]
        assert G.aes17_sweep_shortfalls(f, "octave", 20000.0, rate) == [] and f[0] == 20.0, (rate, suffix, f)
    im = [float(p.name.split(":")[1]) for p in DS.plans("oob", s) if p.name.startswith("image:")]
    assert G.aes17_sweep_shortfalls(im, "third", 20000.0, rate) == [] and im[0] == 20.0, (rate, im)
    # the page's From and To don't narrow the AES17 sweep from a digital source, and the result says so
    s["tvf"].update(pts="ISO", start=100.0, stop=10000.0)
    f = _freqs(DS.plans("tvf", s), ":-1")
    assert f[0] == 20.0 and f[-1] == 20000.0
    notes = DS.plan_notes("tvf", s, DS.plans("tvf", s))
    assert any("do not narrow it" in n and "100 Hz to 10000 Hz" in n for n in notes), notes
    assert not any("narrow" in n for n in DS.plan_notes("tvf", _settings(rate=rate), DS.plans("tvf", _settings(rate=rate))))


def test_points_of_ones_own_get_the_ends_and_997_hz_added():
    """Any other choice of points keeps the person's (under the band-edge and 0.49 of the rate) with 20 Hz, the
    sweep's top and, for the response, 997 Hz added where missing, and the result says what was added."""
    s = _settings(acquisitionS=0.5)
    s["tvf"].update(pts="Custom", list="50, 1k, 5k, 30k")
    f = _freqs(DS.plans("tvf", s), ":-20")
    assert f == [20.0, 50.0, 997.0, 1000.0, 5000.0, 20000.0]
    notes = DS.plan_notes("tvf", s, DS.plans("tvf", s))
    assert any(n.startswith("20 Hz, 997 Hz, 20000 Hz played beside the points chosen: AES17 6.2.3 and 6.3.2") for n in notes)
    s["tvf"]["list"] = "20, 997, 20k"
    assert _freqs(DS.plans("tvf", s), ":-1") == [20.0, 997.0, 20000.0]
    assert not any("beside the points" in n for n in DS.plan_notes("tvf", s, DS.plans("tvf", s)))


@pytest.mark.parametrize("rate", (96000, 192000))
def test_a_40_khz_band_edge_holds_every_tone_under_it(rate):
    """[AES17 4.3, 3.4]: with bandEdge 40 kHz no tone of a tvf part lies above 40 kHz as made (at 192 kHz a
    40 kHz tone with no edge given moves up to 40001.95 Hz). The edge reaches each tonal description; with the
    default 20 kHz edge no description carries it and every digest is as it was."""
    s = _settings(rate=rate, acquisitionS=0.5, bandEdge=40000.0)
    ps = DS.plans("tvf", s)
    asked = [p.spec.freq for p in ps]
    assert max(asked) == 40000.0 and min(asked) == 20.0
    for p in ps:
        assert p.spec.p("band_edge_hz") == 40000.0
        if p.spec.freq >= 30000.0:
            sig = signals.make(p.spec)
            assert max(ln.freq for ln in sig.lines) <= 40000.0, (p.name, [ln.freq for ln in sig.lines])
    signals.clear_cache()


# Digests of default parts as the plans made them before the band-edge was passed on to each description, pinned
# then: a default description is unchanged, so a run kept before is analysed the same [design 5.1].
DIGESTS = {
    (96000, "tvf", "f:20000:-20"): "sha256:cc13fae4eb967ebee8ba0e9fccb480c75b9d8de2f9463b2e3a2f8c076b6d3470",
    (96000, "tvf", "f:20:-20"): "sha256:7affa01a0bdd6b0acc044e12b5d34e1d0e80d2b40337d002e33bffbf9288dd3b",
    (96000, "thd", "t0"): "sha256:0d20b20147835a76c63ace446bed679f75c2c2dec2d027bf8f4c661e5cd45a66",
    (192000, "tvf", "f:20000:-20"): "sha256:c11a4800ab6de5ebd332f728d0abe074b5a6e0d6da19096e074f819010249710",
    (44100, "thd", "t20"): "sha256:edf75f678249172e9afeaf7fed9d755864e7da6205d553bac387f9fce4d42d6d",
    (48000, "noise", "zero"): "sha256:ef9fa9738ec4e08bbade08c57fedd5939db5d902cd3a43ec55a42011796794d0",
    (48000, "jtest", "hi:20000"): "sha256:6842470bd28a61a24d7ff2de82771425ef3f4c38c29f6f894111cb628426ae85",
}


# The 18 + 20 kHz pair at 48 kHz has new codes since the band-edge was passed on, on two counts: it plays at L1
# [AES17 6.3.5], not 1 dB under, and its 20 kHz tone now stays at or under the band-edge (it was made at 17999.1 +
# 20000.6 Hz, digest sha256:906e871b...; now 18000.9 + 19999.4 Hz). A run of it kept before is told its codes differ
# from the digest recorded (app.dacanalyse). Pinned here so that a later change to it shows.
PAIR_HF_48K = "sha256:123d88ad95e76a43e744c45575e3856f4c3488846351e17346faba391830a1aa"


def test_the_high_pairs_tones_stay_under_the_edge_and_its_digest_is_pinned():
    p = _by("imd", _settings(rate=48000, bits=24, acquisitionS=1.4))["pair:hf"]
    sig = signals.make(p.spec)
    assert max(ln.freq for ln in sig.lines) <= 20000.0
    assert sig.digest == PAIR_HF_48K
    signals.clear_cache()


def test_at_the_default_edge_no_description_carries_it_and_digests_stay():
    for (rate, meas, name), digest in DIGESTS.items():
        s = _settings(rate=rate, bits=24, acquisitionS=1.4)
        p = _by(meas, s)[name]
        assert signals.make(p.spec).digest == digest, (rate, name)
    s = _settings(acquisitionS=0.5)
    for k in ("oob", "lowlevel"):
        s[k]["what"] = "All"
    s["nmod"]["what"] = "Both"
    for meas in DS.DAC_ONLY + ("thd", "tvf", "tvl", "xtalk", "imd"):
        for p in DS.plans(meas, s):
            assert p.spec.p("band_edge_hz") is None or p.spec.kind == "sigmod", (meas, p.name)
    signals.clear_cache()


# ---- the DAC's input word length [AES17 5.1.3, 3.7] ------------------------------------------------------------------

OWN_LENGTH = {"toggle:12": 24, "toggle:24": 24, "sublsb": 24, "n1": 17, "n": 16, "lowbits:offset": 20,
              "zero:codes": 24}


def test_a_stated_word_length_under_the_streams_dithers_at_it():
    """dac.inputBits 16 on a 24-bit stream: every dithered tonal part is made at 16 bits
    [AES17 5.1.3: dither at the input word length], so its triangular dither is +-1 LSB of 16 bits (+-256 of the
    stream's codes) and every code it sends a multiple of 256; parts with a word length of their own, undithered ones
    and the exact signals keep theirs. The result says so."""
    s = _settings(bits=24, inputBits=16, acquisitionS=0.5)
    dac = _by("dac", s)
    for n in ("left", "t20", "ladder:0", "zero"):
        assert dac[n].spec.bits == 16 and dac[n].spec.dither == "tpdf", n
    for n, bits in OWN_LENGTH.items():
        assert dac[n].spec.bits == bits, n
    zero = signals.make(dac["zero"].spec)
    sent = to_stream(zero.codes, 16, 24)
    assert set(np.unique(sent)) <= {-256, 0, 256} and np.count_nonzero(sent) > len(sent) // 4
    t20 = signals.make(dac["t20"].spec)
    assert np.all(to_stream(t20.codes, 16, 24) % 256 == 0)
    s["lowlevel"]["what"] = "All"
    low = _by("lowlevel", s)
    assert low["floor"].spec.bits == 16 and low["trunc"].spec.bits == 16
    # [design 5.2 and 5.3]: the exact module's dithered signals alike, the slow offset sweep "at the device's full word
    # length"; the tone on an offset with its offset in LSBs of that word (a half, a quarter, an eighth of 2^15)
    for n in ("slow", "slow:under"):
        assert low[n].spec.bits == 16 and low[n].spec.dither == "tpdf", n
    offs = {n: p for n, p in low.items() if n.startswith("offset:")}
    assert sorted(offs) == ["offset:16384", "offset:4096", "offset:8192"]
    assert all(p.spec.bits == 16 and p.spec.p("offset_lsb") == int(n.split(":")[1]) for n, p in offs.items())
    assert DS.offset_dc_words(offs["offset:16384"], DS.dac_settings(s)).startswith(
        "It plays a DC offset of +0.5 of full scale")
    assert low["staircase"].spec.bits == 24 and low["lowtone"].spec.bits == 24          # defined by their codes
    imd = _by("imd", s)
    assert imd["multitone"].spec.bits == 16 and imd["pair:hf"].spec.bits == 16            # [AES17 6.8.3, 6.3.5]
    mt = signals.make(imd["multitone"].spec)
    assert np.all(to_stream(mt.codes, 16, 24) % 256 == 0)
    s["oob"]["what"] = "All"
    oob = _by("oob", s)
    assert oob["noise:periodic"].spec.bits == 16
    for n, p in oob.items():
        if n.startswith(("peaks:", "headroom:")) or n in ("impulse", "square"):
            assert p.spec.bits == 24, n                    # defined by their codes, never dithered [design 5.2]
    # with dither off for the run nothing undithered is made at the input word length (X8's floor and the truncation
    # tone are dithered whatever the run's dither, so at 16 bits still)
    off = _settings(bits=24, inputBits=16, acquisitionS=0.5, dither="Off")
    off["lowlevel"]["what"] = "All"
    for p in DS.plans("lowlevel", off):
        assert p.spec.bits == (16 if p.spec.dither == "tpdf" else 24), p.name
    assert {p.name for p in DS.plans("lowlevel", off) if p.spec.dither == "tpdf"} == {"floor", "trunc"}
    assert _by("imd", off)["multitone"].spec.bits == 24
    s["jtest"]["bits"] = 24
    jt = _by("jtest", s)
    assert jt["jtest"].spec.bits == 24 and jt["hi:20000"].spec.bits == 16
    notes = DS.plan_notes("dac", s, list(dac.values()))
    assert notes == [DS.INPUT_WORD_WORDS.format(n=16, how="as stated", w=24, k=8)]
    # given by keyword (the toggle's, carried from the last device check), and said so
    by = _by("thd", _settings(bits=24, acquisitionS=0.5), input_bits=20)
    assert by["t1"].spec.bits == 20 and by["known:0"].spec.bits == 20
    notes = DS.plan_notes("thd", _settings(bits=24), list(by.values()), input_bits=20)
    assert "as the 6.7.3 toggle found it in the last device check" in notes[0]
    # a stated length over the stream's, or equal to it, is not used (aes17 departs for the first)
    over = _settings(bits=24, inputBits=32)
    assert _by("thd", over)["t1"].spec.bits == 24
    assert DS.plan_notes("thd", over, DS.plans("thd", over)) == [DS.INPUT_WORD_OVER_WORDS.format(n=32, w=24)]
    assert _by("thd", _settings(bits=24, inputBits=24))["t1"].spec.bits == 24
    assert DS.input_word_length(_settings(inputBits=18), {"bitsInUse": 20}) == (18, "stated")
    assert DS.input_word_length(_settings(), {"bitsInUse": 20}) == (20, "toggle")
    assert DS.input_word_length(_settings(), {}) == (None, "")
    signals.clear_cache()


def test_a_carried_toggle_figure_lands_in_the_raw_and_the_parts_play_at_it(tmp_path, monkeypatch):
    """ctx.dac_levels["bitsInUse"] (the last device check's [AES17 6.7.3] figure) goes into the Raw's meta as
    bitsInUse, and with no stated length the run's dithered parts are made and played at it on the 24-bit stream. A stand-in for
    plans() that takes l1_dbfs alone (as tests write them) still runs."""
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3, zero="Dither alone (AES17)")
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_levels = {"bitsInUse": 20}
    raw = DS.acquire(ctx, "noise")
    assert raw.meta["bitsInUse"] == 20
    assert {r["name"]: r["spec"]["bits"] for r in raw.meta["parts"]} == {"zero": 20, "t60": 20}
    assert any("as the 6.7.3 toggle found it" in n for n in raw.meta["planNotes"])
    assert raw.arrays["t60:L"].size and np.max(np.abs(raw.arrays["t60:L"])) > 1e-4       # it played
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: plans(meas, s, l1_dbfs=l1_dbfs)[:1])
    monkeypatch.setattr(DS, "_acquire_direct", lambda *a: [])
    raw = DS.acquire(ctx, "noise")
    assert raw.meta["bitsInUse"] == 20 and raw.meta["plans"][0]["spec"]["bits"] == 24
    assert fake.voiced_with_source == 0


# ---- the parts the readings of [design 10.2, 10.4] need --------------------------------------------------------------

def test_the_readings_no_plan_reached_have_their_parts():
    """[design 10.2] X7's staircase between pilots (it has no tone to fit the clock by); X8's floor (1 kHz at -80 dBFS,
    dithered) under Idle tones and All only; X15's digital zero and the high tone again 20 dB lower; X16's three other
    pairs; K4's known-distortion parts, only with dac.checks All."""
    s = _settings(acquisitionS=0.5, level=-3.0)
    s["lowlevel"]["what"] = "All"
    low = _by("lowlevel", s)
    assert low["staircase"].pilots and low["staircase"].spec.kind == "staircase"
    fl = low[LL.FLOOR_PART]
    assert (fl.spec.freq, fl.spec.level, fl.spec.dither, fl.pilots) == (1000.0, LL.FLOOR_DBFS, "tpdf", True)
    for what, has in (("Idle tones", True), ("Low-level tone", False), ("Staircase", False)):
        s["lowlevel"]["what"] = what
        assert (LL.FLOOR_PART in _by("lowlevel", s)) is has, what
    jt = _by("jtest", s)
    lower = jt["hi:20000:-20"]
    assert lower.spec.freq == jt["hi:20000"].spec.freq and lower.spec.level == pytest.approx(-23.0)
    assert jt["zero"].spec.zero == "dither" and jt["zero"].pilots
    # named as x15_jitter reads a second level: hi:<hz>:<dB>
    from dac.model import MeasInput
    assert [(n, f, lv) for n, _, f, lv in LL._tone_parts(MeasInput(parts={n: object() for n in jt}, settings={}))] == [
        ("hi:20000", 20000.0, None), ("hi:20000:-20", 20000.0, -20.0), ("mid:10000", 10000.0, None)]
    thd = _by("thd", s, l1_dbfs=-2.0)
    known = {n: p for n, p in thd.items() if n.startswith("known:")}
    assert sorted(float(n.split(":")[1]) for n in known) == [0.0, 90.0, 180.0, 270.0]
    assert len(known) >= CK.KNOWN_MIN_PHASES
    for n, p in known.items():
        sp = p.spec
        assert sp.kind == "known-distortion" and sp.p("level_of") == "tone" and sp.level == pytest.approx(-3.0)
        assert sp.p("phase_deg") == float(n.split(":")[1]) and sp.p("ratio_db") == DS.KNOWN_RATIO_DBC
        assert sp.p("h") == DS.KNOWN_H and sp.freq == DS.REF_HZ
    sig = signals.make(known["known:90"].spec)
    assert any(ln.role == "harmonic" and ln.order == DS.KNOWN_H for ln in sig.lines)
    assert not any(n.startswith("known:") for n in _by("thd", _settings(checks="Rate, level and continuity")))
    signals.clear_cache()


# ---- the offsets [design 10.2 X8] and the low-level tone [design 10.2 X6, 5.1] ---------------------------------------

def test_the_default_offsets_are_a_half_a_quarter_and_an_eighth_of_full_scale():
    # the program's default offsets for [design 10.2 X8]; the design names no fractions
    for bits in (16, 24):
        s = _settings(bits=bits, acquisitionS=0.5)
        s["lowlevel"]["what"] = "Tone on an offset"
        ps = DS.plans("lowlevel", s)
        fs = 2 ** (bits - 1)
        assert [p.spec.p("offset_lsb") for p in ps] == [fs // 2, fs // 4, fs // 8]
        assert [p.name for p in ps] == [f"offset:{fs // 2}", f"offset:{fs // 4}", f"offset:{fs // 8}"]
        assert all(p.spec.kind == "offset-tone" for p in ps)
        assert DS.plan_notes("lowlevel", s, ps) == []


def test_one_offset_at_full_scale_is_lowered_under_it_and_said_so():
    """'One offset' plays lowlevel.offset; at -1.0 or +1.0 the sum of the offset, the tone's peak and the dither's
    1 LSB would pass full scale, so it is lowered to the largest that fits, every code of the signal inside the word,
    and the result says so. 0.5 plays as asked."""
    for x in (-1.0, 1.0):
        s = _settings(acquisitionS=0.5)
        s["lowlevel"].update(what="Tone on an offset", offsetPlan="One offset", offset=x)
        ps = DS.plans("lowlevel", s)
        assert len(ps) == 1
        lsb = ps[0].spec.p("offset_lsb")
        assert abs(lsb) < 2 ** 23 and abs(lsb) > 0.99 * 2 ** 23 and math.copysign(1, lsb) == x
        sig = signals.make(ps[0].spec)
        assert sig.codes.min() >= -2 ** 23 and sig.codes.max() <= 2 ** 23 - 1
        notes = DS.plan_notes("lowlevel", s, ps)
        assert len(notes) == 1 and notes[0].startswith(f"The offset asked, {'+' if x > 0 else '−'}1 of full scale")
        assert f"offset:{lsb} plays" in notes[0] and "the largest that fits" in notes[0]
    s["lowlevel"]["offset"] = 0.5
    ps = DS.plans("lowlevel", s)
    assert [p.name for p in ps] == ["offset:4194304"] and DS.plan_notes("lowlevel", s, ps) == []
    signals.clear_cache()


def test_the_dc_level_is_worded_in_volts_where_full_scale_is_known():
    p = _by("lowlevel", dict(_settings(), lowlevel={"what": "Tone on an offset"}))["offset:4194304"]
    d = DS.dac_settings(_settings())
    two = 20 * math.log10(2.0)
    w = DS.offset_dc_words(p, d, {"l1Dbfs": -1.0, "l2V": 2.0 * 10 ** (-1 / 20)})
    assert w == ("It plays a DC offset of +0.5 of full scale, +1.41 V DC at the DAC's output (from the device check's "
                 "L1 and L2).")
    # full scale in volts as X8's own "DC level at the output" takes it (lowlevel._fs_output_v): L2 raised by L1
    # first, whatever the device check's gain says, so the volts told before the part are the volts its result shows
    # (0.125 x sqrt(2) x 1.6 x 10^(2/20) = 0.356 V; the gain of +6 dB(V/FS) would say 0.353 V)
    eighth = _by("lowlevel", dict(_settings(), lowlevel={"what": "Tone on an offset"}))["offset:1048576"]
    levels = {"l1Dbfs": -2.0, "l2V": 1.6, "gainDbVfs": 6.0}
    w = DS.offset_dc_words(eighth, d, levels)
    assert "+0.356 V DC" in w and "from the device check's L1 and L2" in w, w
    from dac.model import MeasInput
    fs_v, _ = LL._fs_output_v(MeasInput(parts={}, settings={"dac": d}, l1_dbfs=-2.0, l2_v=1.6))
    assert DS.full_scale_volts(d, levels)[0] == pytest.approx(fs_v, rel=1e-12)
    assert "from the maker's full scale" in DS.offset_dc_words(p, dict(d, fullScaleV=2.0), {})
    assert DS.offset_dc_words(p, d, {}) == "It plays a DC offset of +0.5 of full scale."
    assert DS.offset_dc_words(p, d, {"gainDbVfs": two}) == "It plays a DC offset of +0.5 of full scale."
    assert DS.offset_dc_words(_by("thd", _settings())["t1"], d, {"l1Dbfs": 0.0, "l2V": 2.0}) == ""


def test_the_dc_level_is_told_before_each_offset_part_plays(tmp_path):
    """[design 10.2 X8]: the DC level is stated before it plays: in the words the run tells as each offset part starts
    (the audio-device route), in volts where the last device check's L1 and L2 give full scale."""
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3)
    s["lowlevel"].update(what="Tone on an offset", offsetPlan="One offset", offset=0.25)
    said = []
    ctx = _ctx(qa, s, tmp_path, progress=lambda k, n, w: said.append(w))
    ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}
    raw = DS.acquire(ctx, "lowlevel")
    dc = ("It plays a DC offset of +0.25 of full scale, +0.707 V DC at the DAC's output (from the device check's L1 "
          "and L2).")
    # the run's opening words name every DC level before anything plays
    assert said[0] == DS.DC_RUN_WORDS.format(parts=dc.replace("It plays", "offset:2097152 plays"))
    first = next(i for i, w in enumerate(said) if w.startswith("Part 1 of 1: offset:2097152"))
    assert first == 1 and said[first] == "Part 1 of 1: offset:2097152. " + dc
    assert raw.meta["dcWords"] == {"offset:2097152": dc}
    # ... and the level stays in every word told while the part plays (the runner's "Playing ..." and "Capturing ..."
    # would otherwise replace it as the stream starts), up to "Captured"
    during = said[first:said.index("Captured")]
    assert len(during) >= 3 and any(w.startswith("Playing offset:2097152") for w in during), during
    assert all(w.endswith(dc) for w in during), during
    assert said[-1] == "Captured"
    assert fake.voiced_with_source == 0


def test_the_dc_level_is_told_when_the_file_is_asked_for_and_stab_files_are_timed(tmp_path):
    """The test-file route: the DC level is in the words that ask for the offset's file. And each stab part's time
    from the first ([AES17 6.2.5]; gain_stability and [design 10.2] X18 read meta atS), from the computer's clock as the
    reading is taken, since no stream counts the time between plays on this route; the meta says so."""
    fake, qa = _analyzer()
    dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    asked = []

    def pause(words, details):
        asked.append(words)
        player(details["number"])
    s = _settings(source="Test files", acquisitionS=0.3, fullScaleV=2.0)
    s["lowlevel"].update(what="Tone on an offset", offsetPlan="One offset", offset=0.125)
    ctx = _ctx(qa, s, tmp_path, pause=pause)
    ctx.dac_files_dir = folder
    DS.acquire(ctx, "lowlevel")
    # the DC level it plays, said before the play
    assert asked == ["It plays a DC offset of +0.125 of full scale, +0.354 V DC at the DAC's output (from the maker's full "
                     "scale). Play track 1, Tone on an offset, on the player now"]
    s = _settings(source="Test files", acquisitionS=0.3)
    s["trend"].update(duration=0.3, every=0.3)
    ticks = iter((100.0, 160.5, 999.0))
    ctx = _ctx(qa, s, tmp_path, pause=pause)
    ctx.dac_files_dir = tmp_path / "trend"
    player = DS.demo_player(ctx.dac_files_dir, dac, qa=qa)
    ctx.clock = lambda: next(ticks)
    raw = DS.acquire(ctx, "trend")
    rows = [r for r in raw.meta["parts"] if r["name"].startswith("stab:")]
    assert [r["meta"]["atS"] for r in rows] == [0.0, 60.5]
    assert all(r["meta"]["atSWords"] == DS.STAB_FILE_TIME_WORDS for r in rows)
    assert fake.voiced_with_source == 0


def test_every_file_part_carries_its_time_from_the_computers_clock(tmp_path):
    """[design 10.2] X18 reads the clock's drift over the run from every part's time (meta atS): on the test-file
    route each part's time from the first is from the computer's clock as it is read, the stab parts' way, and the
    meta says so (only stab parts had carried a time, and X18 was a dash in every run)."""
    fake, qa = _analyzer()
    dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    ctx = _ctx(qa, _settings(source="Test files", acquisitionS=0.3, zero="Dither alone (AES17)"), tmp_path,
               pause=lambda words, details: player(details["number"]))
    ctx.dac_files_dir = folder
    ticks = iter((50.0, 72.25, 999.0))
    ctx.clock = lambda: next(ticks)
    raw = DS.acquire(ctx, "noise")
    rows = raw.meta["parts"]
    assert [r["name"] for r in rows] == ["zero", "t60"]
    assert [r["meta"]["atS"] for r in rows] == [0.0, 22.25]
    assert all(r["meta"]["atSWords"] == DS.STAB_FILE_TIME_WORDS for r in rows)
    assert fake.voiced_with_source == 0


def _burst_run(tmp_path, monkeypatch, inverted):
    """The thd run cut to its burst, on the demo's sharp-filter DAC, both channels inverted on the way when asked."""
    from dac.sim.faults import fault
    from dac.sink import simulated as SS
    made, plans = DS.sink_from_settings, DS.plans

    def sink(*a, **kw):
        out = made(*a, **kw)
        if inverted:
            out.faults = SS._faults([fault("polarity", channels="LR")])
        return out

    def burst(meas, s, **kw):
        return [p for p in plans(meas, s, **kw) if p.name == "pol:burst"]
    monkeypatch.setattr(DS, "sink_from_settings", sink)
    monkeypatch.setattr(DS, "plans", burst)
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3, checks="Rate, level and continuity")
    raw = DS.acquire(_ctx(qa, s, tmp_path), "thd")
    from app import dacanalyse as DA
    return DA.analyse(raw, s)


@pytest.mark.parametrize("inverted", (False, True))
def test_the_burst_is_played_and_reads_the_polarity_either_way(tmp_path, monkeypatch, inverted):
    """[AES17 6.2.8 a]: the burst (5 cycles of 997 Hz on, 20 off) at -20 dB re L1, between pilots. Played (no plan
    had played it, and 'Polarity by the burst' was a dash on every run), it reads non-inverting on
    the simulated DAC and inverting with both channels inverted; its record is continuous by its pilots, its edges
    never taken for splices."""
    from dac.model import Result
    res = _burst_run(tmp_path, monkeypatch, inverted)
    pol = Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == "aes17.polarity"))
    word = "inverting" if inverted else "non-inverting"
    for ch in ("L", "R"):
        r = pol.reading("polarityBurst", ch)
        assert r.value == (180.0 if inverted else 0.0), (ch, r.reason)
        assert r.notes[0] == f"{word}, in the words clause 6.2.8 reports polarity in"
    assert pol.record["polarity"] == {"L": word, "R": word}
    cont = next(p for p in res["dac"]["paths"] if p["name"] == "continuity")
    assert cont["word"] == "confirmed" and cont["figures"]["byPilots"] == ["pol:burst"], cont["detail"]
    assert "predictor" not in cont["figures"]["parts"]["pol:burst"]


@pytest.mark.parametrize("rate", (44100, 48000))
def test_the_low_tone_near_1_khz_keeps_the_mains_and_usb_lines_clear(rate):
    """[design 10.2 X6, 5.1]: lowlevel.toneAt's second choice plays the low-level tone at the frequency nearest 1 kHz
    whose loop keeps 50 and 60 Hz to the fifth harmonic and the USB frame rates (1 and 8 kHz) clear of its bins in the
    reading (dac.grid.mains_clear); 1 kHz itself, the default, sits on the USB line. A note names the frequency."""
    s = _settings(rate=rate, acquisitionS=1.4)
    s["lowlevel"].update(what="Low-level tone", toneAt=DS.LOWTONE_AT[1])
    p = _by("lowlevel", s)["lowtone"]
    f = p.spec.freq
    assert f != 1000.0 and abs(f - 1000.0) < 25.0
    sig = signals.make(p.spec)
    assert sig.lines[0].freq == pytest.approx(f, abs=1e-9)                   # held exactly, as the 1 kHz tone is
    # the clearance counted here by hand, not with the helper the code uses: averaged in step over the whole periods in
    # the reading, the record's bins are rate / (periods x N) apart and the period's own every `periods` of them; each
    # line of [design 5.1]'s list lies more than 3 record bins (T.MAINS_CLEAR_BINS, [design 5.1]) from the nearest of
    # the period's bins
    lines = [m * h for m in (50.0, 60.0) for h in range(1, 6)] + [1000.0, 8000.0]
    periods = int(p.seconds * rate // sig.period)
    bin_hz = rate / (periods * sig.period)
    for x in lines:
        y = x / bin_hz
        assert abs(y - periods * round(y / periods)) > 3.0, (x, y, periods)
    assert T.MAINS_CLEAR_BINS == 3
    s["lowlevel"]["toneAt"] = DS.LOWTONE_AT[0]
    one_k = _by("lowlevel", s)["lowtone"]
    assert one_k.spec.freq is None and not G.mains_clear(rate, signals.make(one_k.spec).period, record_s=1.4)
    notes = DS.plan_notes("lowlevel", dict(s, lowlevel=dict(s["lowlevel"], toneAt=DS.LOWTONE_AT[1])), [p])
    assert notes == [DS.LOWTONE_CLEAR_WORDS.format(f=DS._X.num(f, "Hz", n=6), secs="1.4 s")]
    assert DS._X.num(f, "Hz", n=6) in notes[0]
    signals.clear_cache()


# ---- end to end: the level sweep measures idle noise first -----------------------------------------------------------

def test_a_demo_level_sweep_measures_the_idle_noise_first(tmp_path, monkeypatch):
    """[AES17 6.3.7] on a 24-bit simulated DAC, short readings: digital zero is played first, so gain_nonlinearity reads
    the idle channel noise from it and no longer departs with IDLE_STANDS_IN."""
    from app import dacanalyse as DA
    monkeypatch.setattr(DS, "TVL_LEVELS", (0.0, -10.0))
    monkeypatch.setattr(DS, "LIN_DOWN_TO_DB", {16: -15.0, 24: -15.0})
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3, bits=24)
    raw = DS.acquire(_ctx(qa, s, tmp_path), "tvl")
    assert [r["name"] for r in raw.meta["parts"]][:2] == ["zero", "lvl:0"]
    res = DA.analyse(raw, s)
    gn = next(r for r in res["dac"]["results"] if r["procedure"] == "aes17more.gain_nonlinearity")
    deps = {d for rd in gn["readings"] for d in rd.get("departures") or ()}
    assert gn["readings"] and AM.IDLE_STANDS_IN not in deps
    assert all(gn["record"]["gainNonlinearity"][c]["idleDbv"] is not None for c in "LR")
    notes = [n for rd in gn["readings"] for n in rd.get("notes") or ()]
    assert any(n.startswith(AM.IDLE_FROM_ZERO) for n in notes)
    assert fake.voiced_with_source == 0
