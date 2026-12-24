"""The noise the analyzer's two inputs share, measured with both shorted as part of the characterisation: what
cross-correlation averaging cannot remove (and, in opposite polarity, takes from the device's own noise). The estimate
and its stated uncertainty on the simulated analyzer, whose inputs can be made to share a signed fraction of their
noise; mains lines apart; a record that will not do, with its cause; saved per rate and range and shown on the Analyzer
page; and that nothing the characterisation, the simulation or cross-correlation read before has moved.

Demo mode only: a simulated analyzer (unpaced); nothing is played to the computer's audio devices."""
import copy
import dataclasses
import hashlib
import html
import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

import char_golden as G
from app import characterise as CH
from app import xcorr as X
from dac import capture as C
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from test_characterise_kept import _full
from test_hookup_sheet import NAMES
from test_window_js import app, window_js  # noqa: F401  (skips off macOS)

BEFORE = json.loads((Path(__file__).parent / "data" / "shared_input_noise_before.json").read_text(encoding="utf-8"))
RATES = (48000, 96000, 192000)
OPEN = {"IN L": None, "IN R": None}
OLD = "Not measured: this characterisation was made before version 0.6x. Run it again."


def _unit(rate, seed=7, wiring=OPEN, **kw):
    fake = FakeAnalyzer(realtime=False, seed=seed, wiring=dict(wiring), **kw)

    def make(r):
        qa = QA403(fake, sample_rate=r, settle_s=0.0, relock_s=0.0)
        qa.connect()
        return qa
    return fake, make(rate), make


def _shorted(seed=7, record=None, **kw):
    """The shorted inputs' part alone on a simulated unit, as the run makes it: its figures (at 48 kHz, every rate's
    noise in them)."""
    fake, qa, make = _unit(48000, seed, **kw)
    return CH.run(G._Ctx(qa, fake, make), steps=["shorted"])


@pytest.fixture(scope="module")
def runs():
    """One run of the shorted inputs for each shared fraction tried."""
    return {f: _shorted(shared_noise=f) for f in (0.0, 0.01, -0.01, -0.1)}


# ---- the simulated analyzer -----------------------------------------------------------------------------------------

def test_the_simulated_analyzer_gives_what_it_gave_sample_for_sample_with_nothing_shared():
    """The default (and an explicit nought): every sample of silent and playing captures at each rate as version 0.59.0
    made them, by digest."""
    for rate in RATES:
        for kw in ({}, {"shared_noise": 0.0}):
            fake, qa, _ = _unit(rate, **kw)
            real, h = fake.stream, hashlib.sha256()

            def stream(*a, **k):
                d = real(*a, **k)
                h.update(d)
                return d
            fake.stream = stream
            for rng in (0, 18, 42):
                qa.set_input_range(rng)
                qa.record(CH._chunks(rate * 1.4))
            fake.wiring, fake.hum, fake.dut_noise = {"IN L": "OUT L", "IN R": "OUT R"}, [(60.0, 1e-5)], 1e-5
            qa.arm(0.0, output="unbalanced", channels="LR")
            qa.record(16384, tone_hz=997.0, tone_dbv=-10.0, channels="LR")
            assert h.hexdigest() == BEFORE["captures"][str(rate)], (rate, kw)


def test_the_simulated_inputs_share_the_signed_fraction_asked_for_at_their_own_level():
    for f in (0.3, -0.3, 1.0, -1.0):
        fake, qa, _ = _unit(48000, shared_noise=f)
        qa.set_input_range(0)
        r = qa.record(65536)
        assert np.corrcoef(r.left, r.right)[0, 1] == pytest.approx(f, abs=0.02)
        for x in (r.left, r.right):
            assert 20 * math.log10(np.std(x)) == pytest.approx(-116.7 + 10 * math.log10(24000 / 19980), abs=0.1)
    with pytest.raises(ValueError):
        FakeAnalyzer(shared_noise=1.2)


# ---- the estimate ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("f", (0.0, 0.01, -0.01, -0.1))
def test_what_the_inputs_share_is_recovered_within_its_uncertainty_at_every_rate(runs, rate, f):
    """Each range's figure within four of its own standard deviations (so are the A-weighted and CCIR-RMS ones), the mean
    over the eight ranges within four of the mean's, and every standard deviation under 1 %."""
    fig = runs[f]["byRate"][str(rate)]
    at = [fig["sharedNoise"][f"{r}|{rate}"] for r in C.RANGES_DBV]
    for wt in ("none", "A", "CCIR-RMS"):
        got = [e["noise"][wt] for e in at]
        assert all(abs(g["share"] - f) < 4 * g["shareSd"] for g in got), (wt, [(g["share"], g["shareSd"]) for g in got])
        mean, sd = np.mean([g["share"] for g in got]), math.sqrt(sum(g["shareSd"] ** 2 for g in got)) / len(got)
        assert abs(mean - f) < 4 * sd, (wt, mean, sd)
        assert np.median([g["shareSd"] for g in got]) < 0.01, wt
    assert max(e["noise"]["none"]["shareSd"] for e in at) < 0.01
    # its level, signed in volts squared: the fraction of the noise the phase reads on the same range
    for e, r in zip(at, C.RANGES_DBV):
        g = e["noise"]["none"]
        level = 10 ** (np.mean([fig["noiseDbv"][f"{r}|{rate}"][c] for c in "LR"]) / 10)
        assert g["power"] == pytest.approx(g["share"] * level, rel=0.1, abs=0.002 * level)
        assert e["blocks"] == 4 and e["blockLen"] / rate == pytest.approx(0.341, abs=0.001) and e["band"] == [20.0, 20000.0]


@pytest.mark.parametrize("rate", RATES)
def test_ten_per_cent_in_opposite_polarity_is_measured_and_nothing_shared_is_a_bound(runs, rate):
    for r in C.RANGES_DBV:
        g = runs[-0.1]["byRate"][str(rate)]["sharedNoise"][f"{r}|{rate}"]["noise"]["none"]
        assert g["measured"] and g["polarity"] == "opposite" and g["under"] is None and g["power"] < 0
        assert g["dbv"] == pytest.approx(10 * math.log10(-g["power"]), abs=0.01)
        g = runs[0.0]["byRate"][str(rate)]["sharedNoise"][f"{r}|{rate}"]["noise"]["none"]
        assert not g["measured"] and g["polarity"] is None
        assert g["under"] == pytest.approx(abs(g["share"]) + 3 * g["shareSd"]) and 0.01 < g["under"] < 0.05
        assert g["dbv"] == pytest.approx(10 * math.log10(abs(g["power"]) + 3 * g["powerSd"]), abs=0.01)


def test_the_stated_spread_is_the_spread_it_has():
    """Over seeded trials: the standard deviation the blocks' scatter gives is the one the figure has, with nothing shared
    and with a third of the noise shared, for the weighted figures and a mains frequency's multiples too."""
    g = np.random.default_rng(3)
    for f in (0.0, 0.33):
        got = []
        for _ in range(120):
            s, a, b = g.normal(0.0, 1e-6, (3, 67584))
            o = X.shared_noise(math.sqrt(1 - f) * a + math.sqrt(f) * s, math.sqrt(1 - f) * b + math.sqrt(f) * s, 48000, 20.0, 20000.0)
            got.append([[x["share"], x["shareSd"]] for x in (*o["noise"].values(), o["mains"]["60"])])
        got = np.array(got)
        for i in range(got.shape[1]):
            seen, said = got[:, i, 0].std(ddof=1), math.sqrt((got[:, i, 1] ** 2).mean())
            assert said == pytest.approx(seen, rel=0.25), (f, i)
            assert got[:, i, 0].mean() == pytest.approx(f, abs=4 * seen / math.sqrt(120))


def test_a_hum_line_shared_at_full_strength_is_kept_apart_from_the_noise():
    """Hum in both inputs 10 dB over their noise: the noise figure still reads nothing shared, and the line's own part
    stands by itself, measured, at the hum's level (the simulated pickup is 0.7 rad apart on the two inputs: cos 0.7 of
    it is in phase)."""
    for rate in RATES:
        for hz in (50.0, 60.0):
            fake, qa, _ = _unit(rate, wiring={"IN L": "OUT L", "IN R": "OUT R"}, hum=[(hz, 4.5e-6), (3 * hz, 1.5e-6)])
            qa.set_input_range(0)
            e = CH.shared_noise_of(qa.record(CH._chunks(rate * 1.4)))
            n, m = e["noise"]["none"], e["mains"][str(int(hz))]
            assert not n["measured"] and abs(n["share"]) < 4 * n["shareSd"] and n["shareSd"] < 0.01, (rate, hz, n)
            assert m["measured"] and m["polarity"] == "same" and m["share"] == pytest.approx(math.cos(0.7), abs=0.02)
            assert m["power"] == pytest.approx(math.cos(0.7) * (4.5e-6 ** 2 + 1.5e-6 ** 2), rel=0.05)
            # (Hann's side lobes of the lines still show in the bands beside them, under 300 Hz)
            assert all(abs(rho) < 6 * sd for lo, _, rho, sd in e["spectrum"] if lo > 300), e["spectrum"]
    g = np.random.default_rng(4)
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    hum = 5e-6 * np.sin(2 * np.pi * 60.03 * np.arange(67584) / 48000)
    o = X.shared_noise(a + hum, b - hum, 48000, 20.0, 20000.0)
    assert o["mains"]["60"]["share"] == pytest.approx(-1.0, abs=0.01) and o["mains"]["60"]["polarity"] == "opposite"
    assert abs(o["noise"]["none"]["share"]) < 4 * o["noise"]["none"]["shareSd"]
    # hum so far over the noise that the window's side lobes of it would count as noise: not read, never misread
    with pytest.raises(X.NotRead) as e:
        X.shared_noise(a + 20 * hum, b - 20 * hum, 48000, 20.0, 20000.0)
    assert e.value.why == "hum" and "mains hum" in CH.SHARED_WHY["hum"]


def test_the_spectrum_shows_where_the_sharing_is():
    """Noise shared under 1 kHz alone: the bands under it read it, those over it nothing; every band wide enough for its
    spread, without a gap, from 20 Hz to 20 kHz."""
    g = np.random.default_rng(6)
    s, a, b = g.normal(0.0, 1e-6, (3, 67584))
    low = np.fft.irfft(np.where(np.fft.rfftfreq(67584, 1 / 48000) < 1000.0, np.fft.rfft(s), 0.0), 67584)
    spec = X.shared_noise(a + 3 * low, b + 3 * low, 48000, 20.0, 20000.0)["spectrum"]
    assert spec[0][0] == 20.0 and spec[-1][1] == 20000.0 and all(x[1] == y[0] for x, y in zip(spec, spec[1:]))
    assert len(spec) > 15
    assert all(rho == pytest.approx(0.9, abs=0.1) for lo, hi, rho, sd in spec if hi < 950)
    assert all(abs(rho) < 6 * sd for lo, hi, rho, sd in spec if lo > 1200)


@pytest.mark.parametrize("click", (1e-4, 5e-4))
def test_a_click_in_both_inputs_widens_the_spread_and_is_not_taken_for_a_measurement(click):
    """The whole band moving together in one block (a click both inputs pick up, a sixth of the record's noise and four
    times it): its own scatter is taken, not the groups' as if they were independent, and it stays a bound."""
    g = np.random.default_rng(8)
    a, b = g.normal(0.0, 1e-6, (2, 67584))
    quiet = X.shared_noise(a, b, 48000, 20.0, 20000.0)["noise"]["none"]
    a[24000] += click
    b[24000] += click
    n = X.shared_noise(a, b, 48000, 20.0, 20000.0)["noise"]["none"]
    assert n["share"] > 0.08 and n["powerSd"] > 10 * quiet["powerSd"]
    assert not n["measured"] and n["polarity"] is None and n["share"] < n["under"] <= 1.0


# ---- a record that will not do --------------------------------------------------------------------------------------

def _spoilt(monkeypatch, how):
    real = QA403.record

    def record(self, n, **kw):
        r = real(self, n, **kw)
        return how(r) if self.input_range == 6 else r
    monkeypatch.setattr(QA403, "record", record)


@pytest.mark.parametrize("why, how, words", [
    ("overloaded", lambda r: dataclasses.replace(r, overloaded=True),
     "an input overloaded with the inputs shorted. Check the shorting caps, then characterise again."),
    ("gap", lambda r: dataclasses.replace(r, right=np.where(np.arange(len(r.right)) // 2048 == 9, 0.0, r.right)),
     "IN R returned the same value many times in a row, so part of the record is missing."),
    ("notFinite", lambda r: dataclasses.replace(r, left=np.where(np.arange(len(r.left)) == 100, np.nan, r.left)),
     "IN L returned values that are not numbers."),
    ("short", lambda r: dataclasses.replace(r, left=r.left[:40000], right=r.right[:40000]), "the record was too short.")])
def test_a_broken_or_overloaded_record_reads_not_measured_with_its_cause(monkeypatch, why, how, words):
    _spoilt(monkeypatch, how)
    fake, qa, make = _unit(48000)
    out = CH.run(G._Ctx(qa, fake, make), steps=["shorted"]) if why == "overloaded" else None
    if out is None:
        qa.set_input_range(6)
        e = CH.shared_noise_of(qa.record(CH._chunks(48000 * 1.4)))
        fig = _full(sharedNoise={"0|48000": {"notMeasured": why, "channel": e["channel"]}, "6|48000": e})
        assert e["notMeasured"] == why
        assert CH.shared_line(fig, 48000)["words"].startswith("Not measured on every input range: ")
    else:
        fig = out["byRate"]["48000"]
        assert fig["sharedNoise"]["6|48000"] == {"notMeasured": "overloaded", "channel": None}
        assert "6|48000" not in fig["noiseDbv"]
        assert "Not measured on the +6 dBV range: " in CH.shared_line(fig, 48000)["words"]
    line = CH.shared_line(fig, 48000)
    assert line["words"].endswith(words), line
    row = next(x for x in CH.shared_table(fig, [48000])["byRate"]["48000"]["rows"] if x["range"] == 6)
    assert row["noise"] is None and row["why"] + "." == words


# ---- nothing the program read before has moved ------------------------------------------------------------------------

def _as_before(rec, fs, rng):
    """What 0.59.0 made of one record (its loop's body, copied)."""
    row, mains = {}, {}
    for c, x in zip("LR", (rec.left, rec.right)):
        v = CH._noise_dbv(x, fs)
        if v is not None:
            row[c] = v
        for m in CH.MAINS_HZ:
            mains.setdefault(f"{m:g}", {})[c] = CH.mains_bands_dbv(x, fs, m)
    return row, mains


def test_the_phase_makes_the_captures_and_the_figures_it_made_bit_for_bit(monkeypatch):
    """The same 24 captures, of the same length, in the same order; every figure computed from exactly those samples, bit
    for bit as computed before; and equal to the ones version 0.59.0 stored."""
    real, seen = QA403.record, []

    def record(self, n, **kw):
        r = real(self, n, **kw)
        seen.append(((self.sample_rate, self.input_range, n), r))
        return r
    monkeypatch.setattr(QA403, "record", record)
    fig = _shorted()
    assert [list(k) for k, _ in seen] == BEFORE["frames"]
    for (rate, rng, _), r in seen:
        row, mains = _as_before(r, rate, rng)
        key = f"{rng}|{rate}"
        assert fig["noiseDbv"][key] == row and fig["mainsDbv"][key] == mains, key
        assert fig["noiseDbv"][key] == pytest.approx(BEFORE["noiseDbv"][key], rel=1e-12), key
        for m, by in BEFORE["mainsDbv"][key].items():
            for c in "LR":
                assert fig["mainsDbv"][key][m][c] == pytest.approx(by[c], rel=1e-12), key
    assert fig["notes"] == [] or all("shared" not in n for n in fig["notes"])


def test_cross_correlation_averaging_reads_what_it_read():
    """app.xcorr's figures for a fixed pair of records, as version 0.59.0 made them."""
    g = np.random.default_rng(11)
    s, a, b = g.normal(0, 1e-6, (3, 6 * 8192))
    x = X.Cross(list((s + a).reshape(6, -1)), list((s + 0.7 * b).reshape(6, -1)), 48000.0, "hann", 5.5)
    got = x.band((x.f >= 20) & (x.f <= 20000))
    want = {"p": 8.492026924396276e-13, "sd": 1.2840976252679113e-14, "pa": 1.6823332427225543e-12, "pb": 1.2432960415231931e-12,
            "im": -6.0545647826299915e-15, "sdIm": 8.384875024431528e-15, "bins": 3410}
    assert got == pytest.approx(want, rel=1e-9, abs=0)
    assert X.figure(got["p"], got["sd"])["value"] == -120.71
    assert float(x.magnitude_db().sum()) == pytest.approx(-633531.3099413158, rel=1e-12)
    assert X.check_band(x, 20, 20000)["coherence"] == 0.5872


# ---- saved with the characterisation ------------------------------------------------------------------------------------

def test_saved_per_rate_and_range_with_the_shorted_inputs_and_replaced_with_them(tmp_path, runs):
    """Every range at every rate in each rate's record, as its noise is; a run without the shorted inputs carries it over;
    the shorted inputs run again replace it; a record from before says so until then."""
    from app.store import Store
    store = Store(tmp_path / "p", config_dir=tmp_path / "c")
    for r, fig in runs[-0.1]["byRate"].items():
        assert set(fig["sharedNoise"]) == {f"{x}|{y}" for x in C.RANGES_DBV for y in RATES} == set(fig["noiseDbv"])
        CH.keep(store, int(r), "unbalanced", copy.deepcopy(fig), unit="U")
    got = CH.kept(store, 96000, "unbalanced", unit="U")
    assert got["sharedNoise"] == runs[-0.1]["byRate"]["96000"]["sharedNoise"]
    json.dumps(got, allow_nan=False)
    loop = _full(stepsRun=["loopback"], rate=96000)
    for k in ("noiseDbv", "mainsDbv", "channelDiff", "polarity", "polarityKnown"):
        loop.pop(k)
    loop["parts"] = {"loopback": loop["parts"]["loopback"]}
    CH.keep(store, 96000, "unbalanced", loop, unit="U")
    assert CH.kept(store, 96000, "unbalanced", unit="U")["sharedNoise"] == got["sharedNoise"]
    CH.keep(store, 96000, "unbalanced", copy.deepcopy(runs[0.0]["byRate"]["96000"]), unit="U")
    assert CH.kept(store, 96000, "unbalanced", unit="U")["sharedNoise"] == runs[0.0]["byRate"]["96000"]["sharedNoise"]
    # a record from before, and what it says until the shorted inputs are measured again
    CH.keep(store, 48000, "balanced", _full(wiring="balanced"), unit="U")
    old = CH.kept(store, 48000, "balanced", unit="U")
    assert "sharedNoise" not in old and CH.shared_line(old, 48000) == {"state": "notMeasured", "words": OLD}
    CH.keep(store, 48000, "balanced", dict(copy.deepcopy(runs[0.0]["byRate"]["48000"]), wiring="balanced"), unit="U")
    assert CH.shared_line(CH.kept(store, 48000, "balanced", unit="U"), 48000)["state"] == "under"


def test_no_standing_moves_and_a_dac_run_is_handed_the_record_without_it(runs):
    shared = runs[-0.1]["byRate"]["48000"]["sharedNoise"]
    a, b = _full(), _full(sharedNoise=shared)
    assert CH.standing(a, "unbalanced", firmware=60) == CH.standing(b, "unbalanced", firmware=60)
    assert CH.dac_rate_state(a, "unbalanced", 48000, firmware=60) == CH.dac_rate_state(b, "unbalanced", 48000, firmware=60)
    assert CH.for_dac(b, "unbalanced", firmware=60) == (a, None) and "sharedNoise" in b


def test_a_record_without_the_shorted_inputs_has_no_line_and_no_table():
    fig = _full(stepsRun=["loopback", "swap"])
    assert CH.shared_line(fig, 48000) is None and CH.shared_line(None, 48000) is None
    assert CH.shared_table(fig, RATES) is None


# ---- the words ----------------------------------------------------------------------------------------------------------

def _fig(share, sd=0.006, of=1e-12):
    return X.shared_figure({"p": share * of, "sd": sd * of, "rho": share, "rhoSd": sd, "of": of})


def _record(shares, rate=48000):
    e = lambda s: {"noise": {"none": _fig(s)}, "mains": {"50": _fig(0.0), "60": _fig(0.0)}}    # noqa: E731
    return _full(sharedNoise={f"{r}|{rate}": e(s) for r, s in zip(C.RANGES_DBV, shares)})


@pytest.mark.parametrize("shares, state, words", [
    ([0.0] * 8, "under", "Under 1.8 % of an input’s noise power on every input range."),
    ([0.0, 0.0291] + [0.0] * 6, "under", "Under 4.8 % of an input’s noise power on every input range."),
    ([0.05] * 8, "measured", "5.0 % of an input’s noise power, in the same polarity, on every input range."),
    ([-0.041] + [0.0] * 7, "measured", "4.1 ± 0.6 % of an input’s noise power, in opposite polarity, on the 0 dBV range; under "
                                       "1.8 % on the other input ranges."),
    ([-0.041, -0.052, 0.08, 0.0, 0.0, 0.0, 0.0, 0.0], "measured",
     "8.0 ± 0.6 % of an input’s noise power, in the same polarity, on the +12 dBV range; 4.1 to 5.2 %, in opposite polarity, on "
     "the 0 and +6 dBV ranges; under 1.8 % on the other input ranges.")])
def test_the_line_says_what_was_measured_and_bounds_the_rest(shares, state, words):
    assert CH.shared_line(_record(shares), 48000) == {"state": state, "words": words}


def test_a_figure_is_signed_with_its_spread_and_a_bound_is_rounded_up():
    assert CH.shared_words(_fig(-0.041)) == {"share": "−4.1 ± 0.6 %", "level": "−133.9 dBV"}
    assert CH.shared_words(_fig(0.041)) == {"share": "+4.1 ± 0.6 %", "level": "−133.9 dBV"}
    assert CH.shared_words(_fig(0.00301)) == {"share": "under 2.2 %", "level": "under −136.7 dBV"}
    assert CH.shared_words(_fig(1.0, 1e-9))["share"] == "+100.0 ± 0.1 %"
    # five standard deviations are a measurement, a hair under them a bound
    assert _fig(0.03, 0.006)["measured"] and not _fig(0.0299, 0.006)["measured"]


# ---- on the Analyzer page ------------------------------------------------------------------------------------------------

def _text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _shown(tmp, ctl, char, pre="", rate=96000):
    return window_js(tmp, NAMES + """QA.S.char = %s; QA.S.ui.dates = 'Day first'; %s
      var page = QA.charRows(), welcome = QA.charCard('welcome');
      QA.S.ui.charView = { rate: %d, wiring: 'unbalanced' };
      return { page: page, welcome: welcome, results: QA.charReadoutSheet() };""" % (json.dumps(char), pre, rate), ctl.state(), {})


def _rows(h):
    return re.findall(r'<li class="char-shared">(.*?)</li>', h, re.S)


def test_the_card_shows_each_rate_s_line_and_the_results_each_range(app, runs):  # noqa: F811
    c, ctl, tmp = app
    assert json.loads(json.dumps(ctl.characterisation()))["sharedNoise"] == {} or ctl.qa is not None
    c.connect(demo=True)
    serial = ctl.qa.info.serial

    def own(r, f=None):
        # a record holding its own rate's noise alone, so that each rate's is its own here
        mine = lambda d: {k: v for k, v in d.items() if k.endswith(f"|{r}")}    # noqa: E731
        fig = _full(rate=r)
        fig["noiseDbv"] = mine(fig["noiseDbv"])
        return fig if f is None else dict(fig, sharedNoise=mine(runs[f]["byRate"][str(r)]["sharedNoise"]))
    CH.keep(ctl.store, 48000, "unbalanced", own(48000), unit=serial)                       # one from before
    CH.keep(ctl.store, 96000, "unbalanced", own(96000, -0.1), unit=serial)
    CH.keep(ctl.store, 192000, "unbalanced", own(192000, 0.0), unit=serial)
    char = json.loads(json.dumps(ctl.characterisation()))
    by = char["sharedNoise"]["unbalanced"]
    # each rate from its own record; the other wiring has none
    assert by["48000"] == {"state": "notMeasured", "words": OLD}
    assert (by["96000"]["state"], by["192000"]["state"]) == ("measured", "under")
    assert char["sharedNoise"]["balanced"] == {str(r): None for r in RATES}
    got = _shown(tmp, ctl, char)
    for where in ("page", "welcome"):
        rows = _rows(got[where])
        assert len(rows) == 1
        t = _text(rows[0])
        assert t.startswith("Noise shared by the inputs") and 'data-topic="char_shared"' in rows[0]
        assert "Common to both inputs: cross-correlation cannot remove it." in t
        for r in RATES:
            assert f"{r // 1000} kHz {by[str(r)]['words']}" in t.replace(" ", " "), t
        for verdict in ("passed", "failed", "limit", "within", "healthy", "not judged"):
            assert verdict not in t
    assert serial not in got["page"] and serial not in got["results"]
    # the results: a row per range, the figure signed, its level, the mains lines apart
    table = re.search(r'data-name="Noise shared by the inputs">(.*?)</div></div>', got["results"], re.S).group(1)
    assert "Share of the noise Level Share at mains lines Level at mains lines" in _text(table)
    cells = char["readouts"]["96000"]["sharedNoise"]["byRate"]["96000"]["rows"]
    assert [x["range"] for x in cells] == list(C.RANGES_DBV)
    for x in cells:
        assert x["noise"]["share"].startswith("−") and x["noise"]["share"] in html.unescape(table) and x["noise"]["level"] in table
    # with Show descriptions off the line goes, the figures stay
    off = _rows(_shown(tmp, ctl, char, "QA.S.ui.why = false;")["page"])[0]
    assert "cross-correlation cannot remove it" not in off and by["96000"]["words"].split(" ")[0] in _text(off)
    # a record from before says so in its results too
    assert OLD in _text(_shown(tmp, ctl, char, rate=48000)["results"])


def test_the_help_says_what_it_is_why_it_matters_and_what_it_does_not_cover():
    t = json.loads((Path(CH.__file__).parent / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["char_shared"]
    text = " ".join(t["paras"])
    assert t["title"] == CH.SHARED_NAME
    for part in ("removes only the noise that the inputs do not share", "opposite polarity is subtracted", "one standard deviation",
                 "no limit", "current noise", "hum picked up by the cables"):
        assert part in text, part
