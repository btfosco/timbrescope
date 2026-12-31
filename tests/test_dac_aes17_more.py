"""AES17's remaining measurements [design 10.1, 8.3; design T10]: dac.meas.aes17more.

Parts are built here by a local helper over the simulated DAC (dac.sim.dac.capture) and the clock functions
(dac.clock.fit, to_grid, split), as dac.run.analyse_part builds them. A DAC at 0 ppm takes a one-clock fit whose
time origin is the DAC's (a0 = the capture's start), so the grid's frames are the signal's; the pair test fits the
clock from the capture, at an offset.

Where the expected numbers come from: each clause's stimulus, band and stop rule are AES17-2020's, cited at each
test. The expected levels are computed here from what was planted (polynomial products by trigonometric identity,
hum lines, a gain step, an amplitude modulation, a zero-order hold's sin x / x images) or from the simulator's own
filter curve; the unchanging-noise spread is [design errata E17]'s statistic, checked here by Monte Carlo."""
import json
import math
import os
import re

import numpy as np
import pytest

from dac import meas
from dac import signals
from dac import spectra as S
from dac.capture import Characterisation, characterisation_from, lowest_range, peak_dbv, under_range_db
from dac.clock import coherent as C
from dac.clock import fit as FIT
from dac.clock import resample as RS
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, GridRecord, MeasInput, Part, Result, spec
from dac.sim.dac import SimulatedDac, capture, filter_response, lines_of
from conftest import run_native_dir  # noqa: E402

RATE = 48000
T0 = 0.25                     # the capture starts this long after the play, clear of the filter's start transient
SETTINGS = {"dac": {"supply": "The maker's supply", "control": "No volume control", "bandEdge": 20000.0,
                    "notchQ": 3.0, "temperatureC": 23.0, "warmupMin": 5.0, "emphasis": "No emphasis control"},
            "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    # the resampler may build the compiled library: never under the home folder
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _sig(kind, rate=RATE, **kw):
    return signals.make(spec(kind, rate, **kw))


def _part(name, sig, dac, *, fs=RATE, periods=1, seconds=None, fit="dac", meta=None, noise_dbv=-116.0, seed=1):
    """Play sig on dac from time 0, capture from T0, and analyse onto the grid: fit, to_grid, split."""
    rate = sig.spec.rate
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    span_s = seconds if seconds is not None else periods * sig.period / rate
    n = int(math.ceil(span_s * fs * 1.001)) + 1024
    left, right = capture(dac, fs, T0, n, analyzer_noise_dbv=noise_dbv, seed=seed)
    if fit == "fit":
        cf = FIT.fit(left, right, fs, rate, sig.lines)
    else:
        cf = ClockFit.of(fs, rate, a0=T0, source="unity")
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)))
    cap = Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest, meta=dict(meta or {}))
    if seconds is not None:
        g = RS.to_grid(cap, cf, 0, rate, kind="pcm")
    else:
        g = RS.to_grid(cap, cf, sig.period, rate, periods=periods, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


def _inp(parts, **kw):
    return MeasInput(parts=dict(parts), settings=kw.pop("settings", SETTINGS), **kw)


# The run's departures as dac.meas.aes17.run_departures words them (one function for both modules)
CAPTURE_48K = ("AES17 5.2.5: captured at 48 kHz, under 192 kHz, so the low-pass as a sum of bins may take in what "
               "folds into the band")
L1_UNKNOWN = "AES17 6.2.1: L1 is not known in this run, so each level was played and read against full scale (0 dBFS)"
NO_IDLE_70 = ("AES17 6.4.5: the idle channel noise was not measured first (6.4.2: digital zero was not played), so "
              "whether the levels go on below it is not shown; the lowest level played is −70 dB re L1")


_WORDS = re.compile(r"^(?:[<>] )?−?\d+(?:\.\d+)?(?: \S.*|°)?$|^— \(.+\)$")


def _readable(res: Result):
    """[design T19]: every reading a number, a bound or a dash with its reason; no exponent notation; never 'passed'
    [design 0, rule 2]; a reading named 'AES17 <clause>' has no departures [design 0, rule 3]."""
    assert isinstance(res, Result) and res.readings
    for r in res.readings:
        w = r.words()
        assert _WORDS.match(w), (r.key, w)
        assert "e+" not in w and "e-" not in w and "passed" not in w.lower(), (r.key, w)
        assert "-" not in w.split(" (")[0], (r.key, w)          # the minus sign is U+2212
        if r.named.startswith("AES17"):
            assert not r.departures, (r.key, r.departures)
        if r.is_dash:
            assert r.reason
    assert "passed" not in res.summary.lower()


def _get(res, key, ch):
    r = res.reading(key, ch)
    assert r is not None, (key, ch, [x.key for x in res.readings])
    return r


# ---- [AES17 6.3.5, 6.3.6]: the pairs against their products' analytic levels -------------------------------------------

def test_diff_freq_and_mod_dist_agree_with_the_products_analytic_levels():
    a2, a3 = 1e-3, 1e-3
    hf = _sig("pair", params={"name": "hf"})
    mod = _sig("pair", params={"name": "mod"})
    d = SimulatedDac(a2=a2, a3=a3, ppm=50.0)
    p_hf = _part("pair:hf", hf, d, fs=192000, periods=2, fit="fit")
    p_mod = _part("pair:mod", mod, SimulatedDac(a2=a2, a3=a3, ppm=-37.3), fs=96000, fit="fit")
    # the analyzer's own sidebands in loopback and its shorted-input noise [design 7.6], both of which its two bands
    # hold [AES17 5.2.11], so the modulation figure has a standing
    under = under_range_db(peak_dbv(max(abs(p_mod.capture.left))), p_mod.capture.input_range)
    cz = characterisation_from({"imdBaseline": [{"range": p_mod.capture.input_range, "underDb": u,
                                                 "L": {"41": -125.0}, "R": {"41": -125.0}}
                                                for u in (0.5, under, under + 20.0)],
                                "noise": [{"range": p_mod.capture.input_range, "rate": p_mod.capture.fs,
                                           "L": -116.0, "R": -116.0}]})
    inp = _inp({"pair:hf": p_hf, "pair:mod": p_mod}, analyzer=cz.to_json())

    res = meas.run("aes17more.diff_freq", inp)
    _readable(res)
    u = hf.lines[0].amp                        # each tone's peak, fraction of full scale
    grow = 1.0 + 2.25 * a3 * u * u             # the 18 kHz tone itself grows by the cubic term
    # the products of y = x + a2 x^2 + a3 x^3 on two tones of peak u, by trigonometric identity (computed here):
    # a2 u^2 at the difference, 3/4 a3 u^3 at each third-order product; summed and referred to the lower tone as
    # [AES17 6.3.5] defines the ratio
    want_2k = 20 * math.log10(a2 * u / grow)
    want_3rd = 20 * math.log10(0.75 * a3 * u * u / grow)
    want = 10 * math.log10(10 ** (want_2k / 10) + 2 * 10 ** (want_3rd / 10))
    for ch in "LR":
        r = _get(res, "diffFreq", ch)
        assert abs(r.value - want) < 0.3, (ch, r.value, want)
        assert r.bound is None and r.standing.word == "not judged"
        assert any("5.2.11" in x for x in r.departures) and r.named == "by the method of AES17 6.3.5"
        assert abs(_get(res, "diffFreqBand:2k", ch).value - want_2k) < 0.3
        assert abs(_get(res, "diffFreqBand:16k", ch).value - want_3rd) < 0.3
        assert abs(_get(res, "diffFreqBand:22k", ch).value - want_3rd) < 0.3

    res = meas.run("aes17more.mod_dist", inp)
    _readable(res)
    ul, uh = mod.lines[0].amp, [ln.amp for ln in mod.lines if ln.freq > 1000][0]
    grow = 1.0 + a3 * (1.5 * ul * ul + 0.75 * uh * uh)
    # each sideband a2 ul uh against the upper tone uh, two of them summed by power [AES17 6.3.6]; computed here
    want = 20 * math.log10(a2 * ul / grow) + 10 * math.log10(2.0)
    for ch in "LR":
        r = _get(res, "modDist", ch)
        assert abs(r.value - want) < 0.3, (ch, r.value, want)
        own = _get(res, "modDistAnalyzer", ch)
        assert abs(own.value - (-125.0 + 10 * math.log10(2.0))) < 0.01
        assert r.standing.word == "verified"


def test_diff_freq_says_where_the_capture_cannot_reach_22_khz():
    hf = _sig("pair", params={"name": "hf"})
    p = _part("pair:hf", hf, SimulatedDac(a2=1e-3), fs=RATE, periods=2)
    res = M.diff_freq(_inp({"pair:hf": p}))
    _readable(res)
    r = _get(res, "diffFreq", "L")
    assert r.bound == ">" and any("22" in d and "reach" in d for d in r.departures)
    # the bound carries the analyzer's margin as the complete total does [AES17 5.2.11], and keeps its ">"
    assert r.standing.word == "not judged" and any(d.startswith("AES17 5.2.11") for d in r.departures)
    assert _get(res, "diffFreqBand:22k", "L").is_dash and "beyond the capture" in _get(res, "diffFreqBand:22k", "L").reason


# ---- [AES17 6.3.7] gain non-linearity ----------------------------------------------------------------------------------

def test_gain_nonlinearity_finds_a_planted_gain_error_and_stops_by_the_rule():
    # idle noise about -81.5 dBV CCIR-RMS on a 2 V DAC (-83.2 dBV white plus 1.67 dB [design Appendix B]): the tone
    # in its band comes within 5 dB of it at -85 dB re L1, where [AES17 6.3.7] stops
    noise_v = 10 ** (-83.2 / 20.0)
    planted = lambda dbfs: 1.0 if -82.5 < dbfs < -77.5 else 0.0     # +1 dB at -80 dBFS only
    parts = {}
    for i, db in enumerate(range(-5, -95, -5)):
        sig = _sig("sine", freq=997.0, level=float(db))
        parts[f"lin:{db}"] = _part(f"lin:{db}", sig, SimulatedDac(noise_v=noise_v, gain_error_db=planted, seed=i + 1))
    parts["zero"] = _part("zero", _sig("zero"), SimulatedDac(noise_v=noise_v, seed=99), seconds=1.0)
    res = M.gain_nonlinearity(_inp(parts, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        at80 = _get(res, "gainNonlinearity:-80", ch)
        assert abs(at80.value - 1.0) < 0.05, at80.value
        for db in range(-5, -85, -5):
            if db != -80:
                assert abs(_get(res, f"gainNonlinearity:{db}", ch).value) < 0.05, db
        assert _get(res, "gainNonlinearity:-5", ch).value == 0.0
        # the stop: -85 is the first step within 5 dB of the idle noise [AES17 6.3.7]; -90 was played but is
        # [design 10.2]'s, not read here
        assert any("the last step" in n for n in _get(res, "gainNonlinearity:-85", ch).notes)
        assert res.reading("gainNonlinearity:-90", ch) is None
        head = _get(res, "gainNonlinearity", ch)
        assert abs(head.value - 1.0) < 0.05 and any("−80 dB" in n for n in head.notes)
        # everything [AES17 6.3.7] asks was met but the capture rate behind the band sums [AES17 5.2.5], one of the
        # run's departures every reading shares with dac.meas.aes17, and the analyzer's accuracy [AES17 5.2.11]: the
        # reference was read on the +6 dBV range and the steps on 0 dBV with no characterised step between them
        # [design 7.2 item 7], and its own gain non-linearity is never characterised
        step = ("AES17 5.2.11: the step between the +6 dBV and 0 dBV input ranges is not characterised (7.2 item 7), "
                "so levels read on them are compared as read")
        assert head.departures == (CAPTURE_48K, step, M.LIN_ACCURACY_UNKNOWN), head.departures
        assert head.named == "by the method of AES17 6.3.7"
        # the band is the frequency-domain band-pass [AES17 6.3.7] allows [AES17 5.2.10], its width stated: no
        # 5.2.9 departure [design errata E4]. 231 Hz is a third octave about 997 Hz, 997 (2^(1/6) - 2^(-1/6))
        assert any("frequency-domain band-pass (AES17 5.2.10)" in n and "231 Hz wide" in n for n in head.notes), head.notes
        assert res.record["gainNonlinearity"][ch]["stopDb"] == -85
    # without digital zero, the noise under the lowest step stands in, and stops at the same step; [AES17 6.3.7]
    # measures the idle channel noise first, so the stand-in is a departure, on every step as well
    no_zero = {k: v for k, v in parts.items() if k != "zero"}
    res2 = M.gain_nonlinearity(_inp(no_zero, l1_dbfs=0.0))
    assert res2.record["gainNonlinearity"]["L"]["stopDb"] == -85
    assert any("stands in" in n for n in _get(res2, "gainNonlinearity", "L").notes)
    assert M.IDLE_STANDS_IN in _get(res2, "gainNonlinearity", "L").departures
    assert M.IDLE_STANDS_IN in _get(res2, "gainNonlinearity:-40", "R").departures
    assert M.IDLE_STANDS_IN not in _get(res, "gainNonlinearity", "L").departures
    # an unstated supply is a departure [AES17 4.2], and the figure is no longer under the standard's name
    res3 = M.gain_nonlinearity(_inp(parts, settings={"dac": {}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}))
    h = _get(res3, "gainNonlinearity", "L")
    assert any(d.startswith("AES17 4.2") for d in h.departures) and h.named == "by the method of AES17 6.3.7"
    # steps of 10 dB, not 5: a departure by [AES17 6.3.7], and the name follows
    coarse = {k: v for k, v in parts.items() if k == "zero" or int(k.split(":")[1]) % 10 == 5}   # -5, -15, ...
    h = _get(M.gain_nonlinearity(_inp(coarse)), "gainNonlinearity", "L")
    assert any(d.startswith("AES17 6.3.7: steps of up to 10 dB") for d in h.departures), h.departures
    assert h.named == "by the method of AES17 6.3.7"


def test_gain_nonlinearity_band_stays_within_500_hz_at_every_capture_rate_and_length():
    # [AES17 6.3.7]: a frequency-domain band-pass no wider than 500 Hz. The band is fixed in hertz (231 Hz); with the
    # window's main lobe either side, at the coarsest bins band_sum reads with (the shortest reading allowed, 0.25 s)
    # and at every capture rate, it still spans under 500 Hz.
    lo, hi = M._level_band(997.0)
    assert abs((hi - lo) - 230.9) < 0.1 and M.LIN_BAND_MOST_HZ == 500.0
    for fs in (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000):
        for secs in (0.25, 1.4, 60.0):
            n = C.remainder_block(int(secs * fs), fs)
            skirt = 2 * S.LOBE_BINS["hann"] * fs / n
            assert (hi - lo) + skirt < M.LIN_BAND_MOST_HZ, (fs, secs, skirt)


def test_gain_nonlinearity_band_too_wide_departs_on_every_channel():
    # [AES17 6.3.7]: a tone away from 997 Hz (4 kHz) widens the band past 500 Hz. The departure is each channel's own,
    # on the headline and on every step, the first channel's as well as the second's (and said once, not twice)
    parts = {f"lin:{d}": _part(f"lin:{d}", _sig("sine", freq=4000.0, level=float(d)),
                               SimulatedDac(noise_v=1e-6, seed=i + 1))
             for i, d in enumerate((-5, -10, -15))}
    res = M.gain_nonlinearity(_inp(parts, l1_dbfs=0.0))
    lo, hi = M._level_band(4000.0)
    assert hi - lo > M.LIN_BAND_MOST_HZ
    for ch in "LR":
        for key in ("gainNonlinearity", "gainNonlinearity:-10"):
            wide = [d for d in _get(res, key, ch).departures if d.startswith("AES17 6.3.7: the band-pass is")]
            assert len(wide) == 1 and wide[0].endswith("wide, over 500 Hz"), (ch, key, wide)


# ---- [AES17 6.4.4] signal modulation noise: 0.4999 times the band-edge, 5 dB down, third octaves 50 to 500 Hz ----------

def test_signal_mod_noise_of_a_pure_tone_shows_nothing_in_the_bands():
    sig = _sig("sigmod")
    assert abs(sig.lines[0].freq - 9998.0) < 0.01
    p = _part("sigmod", sig, SimulatedDac())
    res = meas.run("aes17more.signal_mod_noise", _inp({"sigmod": p}))
    _readable(res)
    for ch in "LR":
        bands = [r for r in res.readings if r.key.startswith("sigModNoise:") and r.channel == ch]
        assert len(bands) == 11                                 # 50 Hz to 500 Hz in thirds
        assert all(not r.is_dash and r.value < -120.0 for r in bands), [(r.key, r.value) for r in bands]
        assert _get(res, "sigModNoise", ch).value < -120.0


def test_signal_mod_noise_reads_a_planted_modulation_at_its_level():
    # a tone amplitude-modulated by 0.1 % at 100 Hz, on the grid. The full-wave rectifier of [AES17 6.4.4] leaves
    # (2 / pi) A (1 + m cos), the mean of |cos| being 2 / pi: its 100 Hz line has RMS (2 / pi) A m / sqrt(2), against
    # the tone's RMS A / sqrt(2): 20 log10(2 m / pi), derived here
    sig = _sig("sigmod")
    m = 1e-3
    n = 2 * sig.period
    t = np.arange(n) / RATE
    f0, a = sig.lines[0].freq, 2.0 * math.sqrt(2) * sig.lines[0].amp
    x = a * (1.0 + m * np.cos(2 * math.pi * 100.0 * t)) * np.cos(2 * math.pi * f0 * t + sig.lines[0].phase)
    g = GridRecord(fs=RATE, left=x, right=x.copy(), period=sig.period, periods=2,
                   fit=ClockFit.of(RATE, RATE, source="unity"), start_t=0.0)
    cap = Capture(fs=RATE, left=x, right=x, input_range=6, overloaded=False, spec=sig.spec, digest=sig.digest)
    p = Part("sigmod", sig.spec, sig, cap, grid=g, split=C.split(g, sig))
    res = M.signal_mod_noise(_inp({"sigmod": p}))
    _readable(res)
    got = _get(res, "sigModNoise:100", "L").value
    assert abs(got - 20 * math.log10(2 * m / math.pi)) < 0.05, got          # -63.9 dB
    assert _get(res, "sigModNoise:200", "L").value < got - 60


# ---- [AES17 6.4.5] low-level noise modulation [design T10] -------------------------------------------------------------

def _lowmod(noise_v, seed, db):
    sig = _sig("sine", freq=41.0, level=float(db))
    return _part(f"lowmod:{db}", sig, SimulatedDac(noise_v=noise_v, seed=seed), seed=seed)


def test_noise_mod_low_unchanging_noise_reads_within_the_printed_expectation_and_growing_noise_is_found():
    noise_v = 30e-6
    parts = {f"lowmod:{db}": _lowmod(noise_v, i + 1, db) for i, db in enumerate((-40, -50, -60, -70))}
    res = meas.run("aes17more.noise_mod_low", _inp(parts))
    _readable(res)
    for ch in "LR":
        head = _get(res, "noiseModLow", ch)
        exp = _get(res, "noiseModLowExpected", ch)
        freqs = [r for r in res.readings if r.key.startswith("noiseModLow:") and r.channel == ch]
        assert len(freqs) == 21 and freqs[0].key == "noiseModLow:200" and freqs[-1].key == "noiseModLow:20000"
        assert 0.0 < head.value <= exp.value, (head.value, exp.value)
        # the mean over frequencies against the mean range of four readings of the band's spread (2.059 sd, the
        # expected range of four normal samples, a textbook constant)
        dof = res.record["noiseModLow"][ch]["dof"]
        mean_range = 2.059 * M.spread_sd_db(dof)
        mean = float(np.mean([r.value for r in freqs]))
        assert abs(mean / mean_range - 1.0) < 0.35, (mean, mean_range)
    assert "Within what unchanging noise would read" in res.summary
    # the analyzer is not characterised here: the figure is not judged against it and says so [AES17 5.2.11]
    head = _get(res, "noiseModLow", "L")
    assert head.standing.word == "not judged" and head.named == "by the method of AES17 6.4.5"
    assert any(d.startswith("AES17 5.2.11") for d in head.departures)
    assert "not judged" in res.summary
    # a noise that grows with level: the -40 dB step 6 dB noisier
    grown = dict(parts)
    grown["lowmod:-40"] = _lowmod(2.0 * noise_v, 11, -40)
    res = M.noise_mod_low(_inp(grown))
    _readable(res)
    for ch in "LR":
        head = _get(res, "noiseModLow", ch)
        assert head.value > _get(res, "noiseModLowExpected", ch).value
        freqs = [r for r in res.readings if r.key.startswith("noiseModLow:") and r.channel == ch]
        assert len(freqs) == 21 and freqs[0].key == "noiseModLow:200" and freqs[-1].key == "noiseModLow:20000"
        assert all(r.value > 4.0 for r in freqs)
    assert "beyond what unchanging noise would read" in res.summary


def _noise_cz(parts, dbv):
    """A characterisation whose shorted-input noise (20 Hz to 20 kHz) is dbv on every range and rate the parts use."""
    rows = {(p.capture.input_range, p.capture.fs) for p in parts.values()}
    return characterisation_from({"noise": [{"range": r, "rate": fs, "L": dbv, "R": dbv} for r, fs in rows]})


def test_noise_mod_low_hidden_by_the_analyzers_noise_is_a_bound_under_the_method_name():
    # the DAC's noise 10 dB higher at -40 than at the other levels. With the analyzer's noise 20 dB under the DAC's
    # the change is read in full and verified; with it 20 dB over, the analyzer's unchanging noise squeezes the ratio
    # towards nothing, so the figure is a ">" bound, carries [AES17 5.2.11], and the summary never says "within"
    def run(analyzer_dbv):
        parts = {f"lowmod:{db}": _part(f"lowmod:{db}", _sig("sine", freq=41.0, level=float(db)),
                                       SimulatedDac(noise_v=1e-6 * (10 ** 0.5 if db == -40 else 1.0), seed=i + 1),
                                       seed=i + 1, noise_dbv=analyzer_dbv)
                 for i, db in enumerate((-40, -50, -60, -70))}
        return M.noise_mod_low(_inp(parts, analyzer=_noise_cz(parts, analyzer_dbv).to_json()))

    clear = run(-140.0)
    _readable(clear)
    for ch in "LR":
        head = _get(clear, "noiseModLow", ch)
        assert head.value > 8.0 and head.bound is None and head.standing.word == "verified"
        # verified: no 5.2.11 departure. Those left are the run's: the capture rate [AES17 5.2.5], L1 not known
        # [AES17 6.2.1] and no idle channel noise measured first, so the stop is not shown [AES17 6.4.5]
        assert not any(d.startswith("AES17 5.2.11") for d in head.departures), head.departures
        assert set(head.departures) == {CAPTURE_48K, L1_UNKNOWN, NO_IDLE_70}, head.departures
    assert "beyond what unchanging noise would read" in clear.summary

    masked = run(-96.0)
    _readable(masked)
    for ch in "LR":
        head = _get(masked, "noiseModLow", ch)
        assert head.bound == ">" and head.words().startswith("> ")
        assert head.standing.word == "limited by the analyzer"
        assert head.named == "by the method of AES17 6.4.5"
        assert any(d.startswith("AES17 5.2.11") for d in head.departures)
        freqs = [r for r in masked.readings if r.key.startswith("noiseModLow:") and r.channel == ch]
        assert freqs and all(r.bound == ">" and r.standing.word == "limited by the analyzer" for r in freqs)
    assert "Within" not in masked.summary and "may hide a change" in masked.summary


def test_noise_mod_low_says_where_the_levels_depart_from_the_clause():
    # [AES17 6.4.5] asks for 41 Hz from -40 dB re L1 down in 10 dB steps: here from -30 in 20 dB steps
    parts = {f"lowmod:{db}": _lowmod(30e-6, i + 1, db) for i, db in enumerate((-30, -50, -70))}
    head = _get(M.noise_mod_low(_inp(parts)), "noiseModLow", "L")
    assert any(d.startswith("AES17 6.4.5: the levels start at −30 dB") for d in head.departures), head.departures
    assert any(d.startswith("AES17 6.4.5: steps of up to 20 dB") for d in head.departures), head.departures


def test_noise_band_degrees_of_freedom_predict_the_readings_scatter():
    # white noise read as noise_mod_low reads it (1 s at 48 kHz, 100 Hz bands): the scatter of a band's level in dB
    # over 300 records against the figure the degrees of freedom give, within 10 % (a chi-square statistic of the
    # program's own use [design 10.1]; the scatter itself is measured here)
    fs, n = 48000, 48000
    rng = np.random.default_rng(5)
    nb = C.remainder_block(n, fs)
    got = []
    for _ in range(300):
        sp = S.power_average(rng.standard_normal(n), fs, nb, window="hann", overlap=S.recommended_overlap("hann"))
        got.append([10 * math.log10(S.band_power(sp, f - 50.0, f + 50.0)) for f in (500.0, 5000.0, 15000.0)])
    sd = float(np.mean(np.std(np.array(got), axis=0)))
    want = M.spread_sd_db(M.band_dof(sp, 100.0))
    assert abs(sd / want - 1.0) < 0.1, (sd, want)
    # a band of one bin or less has twice the effective averages
    assert M.band_dof(sp, sp.bin_hz / 2) == 2 * sp.effective_averages


def test_noise_mod_expectation_is_its_statistic_checked_by_monte_carlo():
    # [design 10.1] quotes 1.7 dB for 1.4 s readings and 0.25 dB for 60 s. No usual statistic of unchanging noise
    # gives both (the largest of 21 at 95 %: 1.83 and 0.279; one frequency at 99 %: 1.62 and 0.247; five levels at
    # 99 %: 1.69 and 0.258). [design errata E17] settles it: the figure is the one the largest of the 21 frequencies'
    # ratios stays under 95 % of the time, which this module prints (NOISE_MOD_CONFIDENCE of the largest of 21, four
    # levels, 100 Hz bands, 2 B T degrees of freedom), asserted to 0.005 dB, and checked against a Monte Carlo of
    # chi-square readings to 0.02 dB.
    want = {1.4: 1.830, 60.0: 0.279}
    rng = np.random.default_rng(7)
    for secs, fig in want.items():
        dof = 2 * 100.0 * secs
        got = M.unchanging_spread_db(dof, 4, 21)
        assert abs(got - fig) < 0.005, (secs, got)
        x = 10 * np.log10(rng.chisquare(dof, size=(40000, 21, 4)) / dof)
        mc = float(np.quantile((x.max(axis=2) - x.min(axis=2)).max(axis=1), M.NOISE_MOD_CONFIDENCE))
        assert abs(got - mc) < 0.02, (secs, got, mc)
    # the 1.4 s reading as band_sum's blocks really hold it: fewer degrees of freedom than 2 B T, a larger figure
    # (about 2.0 dB, [design errata E17])
    fs = 192000
    x = np.random.default_rng(3).standard_normal(int(1.4 * fs))
    sp = S.power_average(x, fs, C.remainder_block(len(x), fs), window="hann", overlap=S.recommended_overlap("hann"))
    dof = M.band_dof(sp, 100.0)
    assert 0.75 < dof / (2 * 100.0 * 1.4) < 0.95, dof
    assert 1.83 < M.unchanging_spread_db(dof, 4, 21) < 2.2
    # the range of two normals: its 95 % point is 1.96 sqrt(2) = 2.772 deviations
    assert abs(M.range_quantile(0.95, 2) - 2.772) < 0.005


# ---- [AES17 6.5.1] power line, [AES17 6.4.3] out-of-band noise ---------------------------------------------------------

HUM = ((50.0, 1e-3), (100.0, 5e-4), (150.0, 3e-4), (200.0, 2e-4), (250.0, 1e-4))   # Hz, peak volts (M = 1 to 5)


def _hum_stage(dac, v, span):
    # mains on the analyzer's clock, added at the output
    for f, a in HUM:
        v = v + (a * np.cos(2 * math.pi * f * span.t))[:, None]
    return v


@pytest.fixture(scope="module")
def zero192():
    d = SimulatedDac(noise_v=10e-6)
    d.final_stages.insert(0, _hum_stage)
    return _part("zero", _sig("zero"), d, fs=192000, seconds=1.5)


def test_power_line_reads_planted_hum_and_its_multiples_from_the_remainder(zero192):
    res = meas.run("aes17more.power_line", _inp({"zero": zero192}))
    _readable(res)
    total = 10 * math.log10(sum(a * a / 2 for _, a in HUM))
    for ch in "LR":
        for h, (f, a) in enumerate(HUM, start=1):
            r = _get(res, f"powerLine:{h}", ch)
            assert abs(r.value - 10 * math.log10(a * a / 2)) < 0.1, (h, r.value)
        r = _get(res, "powerLine", ch)
        assert abs(r.value - total) < 0.05 and r.unit == "dBV"
        # [AES17 6.5.1, 5.2.10]: the band-pass's width is stated, half the mains frequency at most; the expected
        # levels are the planted lines', each and their RMS sum
        want = "a frequency-domain band-pass (AES17 5.2.10) 25 Hz wide, half the mains frequency"
        assert any(want in n for n in r.notes), r.notes
        assert any(want in n for n in _get(res, "powerLine:3", ch).notes)
        assert not any("5.2.9" in d for d in r.departures)
        assert _get(res, "powerLineReL2", ch).is_dash         # L2 not given
    res = M.power_line(_inp({"zero": zero192}, l2_v=2.0))
    assert abs(_get(res, "powerLineReL2", "L").value - (total - 20 * math.log10(2.0))) < 0.05


def _mains_cz(part, own_l, own_r=None, mains=50.0, rate=None, noise=None):
    """A characterisation holding the analyzer's own power-line figure from its shorted inputs [design 7.6] on the
    part's range and capture rate (or `rate`): five band levels per channel, dBV."""
    row = {"range": part.capture.input_range, "rate": rate or part.capture.fs, "mainsHz": mains, "L": list(own_l),
           "R": list(own_r if own_r is not None else own_l)}
    readings = {"mains": [row]}
    if noise is not None:
        readings["noise"] = [{"range": part.capture.input_range, "rate": part.capture.fs, "L": noise, "R": noise}]
    return characterisation_from(readings)


def _hum_db():
    return [10 * math.log10(a * a / 2) for _, a in HUM]


def test_power_line_is_judged_by_the_three_times_rule_against_the_analyzers_own_figure(zero192):
    # [AES17 5.2.11] with the analyzer's own power-line figure from its shorted inputs [design 7.6], as vectors
    # [design 11.2]: far under the reading, verified with no 5.2.11 departure; within the margin, an interval; no
    # smaller than the reading, a "<" bound at the sum of the two
    from dac.standing import interval
    hum = _hum_db()
    total = 10 * math.log10(sum(10 ** (h / 10) for h in hum))
    for under, word in ((20.0, "verified"), (5.0, "interval"), (-3.0, "bound")):
        own = [h - under for h in hum]
        own_total = 10 * math.log10(sum(10 ** (o / 10) for o in own))
        res = M.power_line(_inp({"zero": zero192}, analyzer=_mains_cz(zero192, own).to_json(), l2_v=2.0,
                                record={"l2BasisRange": {"": zero192.capture.input_range}}))
        _readable(res)
        for ch in "LR":
            assert res.record["powerLine"][ch]["ownDbv"] == pytest.approx(own)
            for key, own_db in [(f"powerLine:{h}", own[h - 1]) for h in range(1, 6)] + [("powerLine", own_total),
                                                                                       ("powerLineReL2", own_total - 20 * math.log10(2.0))]:
                r = _get(res, key, ch)
                assert r.standing.word == word, (under, key, r.standing)
                assert r.standing.own_db == pytest.approx(own_db), (key, r.standing.own_db, own_db)
                margin = [d for d in r.departures if d.startswith("AES17 5.2.11")]
                assert M.POWER_LINE_OWN_UNKNOWN not in r.departures and M.POWER_LINE_OWN_OLDER not in r.departures
                if word == "verified":
                    assert not margin and r.bound is None and r.interval is None, (key, r.departures)
                else:
                    assert margin == ["AES17 5.2.11: the analyzer is not three times better than this figure"], margin
            r = _get(res, "powerLine", ch)
            if word == "interval":
                assert r.bound is None and r.interval == pytest.approx(interval(total, own_total), abs=0.02)
                assert abs(r.value - total) < 0.05
            if word == "bound":
                assert r.bound == "<" and abs(r.value - interval(total, own_total)[1]) < 0.05, r.words()
            assert any("the analyzer's own power-line figure in these bands" in n for n in r.notes), r.notes


def test_power_line_is_not_judged_without_the_analyzers_own_figure_and_says_what_supplies_it(zero192):
    # no characterisation, or one of another capture rate: not judged, and the departure says no characterisation
    # holds the figure
    hum = _hum_db()
    for analyzer in (None, _mains_cz(zero192, hum, rate=48000).to_json()):
        res = M.power_line(_inp({"zero": zero192}, analyzer=analyzer, l2_v=2.0))
        _readable(res)
        for ch in "LR":
            for key in ("powerLine", "powerLine:1", "powerLineReL2"):
                r = _get(res, key, ch)
                assert r.standing.word == "not judged" and r.named == "by the method of AES17 6.5.1", (key, r.standing)
                assert M.POWER_LINE_OWN_UNKNOWN in r.departures, r.departures
            assert res.record["powerLine"][ch]["ownDbv"] is None
    # a characterisation made before the figure was read (its JSON has no mainsDbv) still loads, and the reading says
    # a new characterisation would supply it; its noise, taken as white, is printed beside as before
    old = _noise_cz({"zero": zero192}, -116.0).to_json()
    assert "mainsDbv" not in old
    old = json.loads(json.dumps(old))
    assert Characterisation.from_json(old).mains_dbv == {}
    res = M.power_line(_inp({"zero": zero192}, analyzer=old, l2_v=2.0))
    _readable(res)
    for ch in "LR":
        for key in ("powerLine", "powerLine:1", "powerLineReL2"):
            r = _get(res, key, ch)
            assert r.standing.word == "not judged", (key, r.standing)
            assert M.POWER_LINE_OWN_OLDER in r.departures and M.POWER_LINE_OWN_UNKNOWN not in r.departures
        assert "a new characterisation" in M.POWER_LINE_OWN_OLDER and "would supply it" in M.POWER_LINE_OWN_OLDER
        assert any("taken as white; its own power-line figure is not in its characterisation" in n
                   for n in _get(res, "powerLine", ch).notes)
    # a characterisation holding no shorted-input figures at all (its shorted step never ran, as one of loopback
    # figures only) was not made before the figure existed: it says no characterisation holds it, not "made before"
    for readings in ({"clip": [{"range": zero192.capture.input_range, "L": 0.46, "R": 0.48}]},
                     {"noise": [{"range": zero192.capture.input_range, "rate": 48000, "L": -116.0, "R": -116.0}]}):
        cz = characterisation_from(readings).to_json()
        assert "mainsDbv" not in cz
        res = M.power_line(_inp({"zero": zero192}, analyzer=cz, l2_v=2.0))
        _readable(res)
        for ch in "LR":
            for key in ("powerLine", "powerLine:1", "powerLineReL2"):
                r = _get(res, key, ch)
                assert r.standing.word == "not judged", (key, r.standing)
                assert M.POWER_LINE_OWN_UNKNOWN in r.departures and M.POWER_LINE_OWN_OLDER not in r.departures, (
                    readings, r.departures)
    # and the same characterisation with the figure added judges the reading
    both = dict(old, mainsDbv=_mains_cz(zero192, [h - 20 for h in hum]).to_json()["mainsDbv"])
    res = M.power_line(_inp({"zero": zero192}, analyzer=both))
    assert {_get(res, "powerLine", ch).standing.word for ch in "LR"} == {"verified"}


def test_power_line_takes_the_projects_mains_from_the_analyzers_figures(zero192):
    # the characterisation holds both mains frequencies; a reading at 60 Hz takes the 60 Hz figure, never the 50 Hz one
    cz = characterisation_from({"mains": [
        {"range": zero192.capture.input_range, "rate": zero192.capture.fs, "mainsHz": m, "L": [lv] * 5, "R": [lv] * 5}
        for m, lv in ((50.0, -100.0), (60.0, -170.0))]})
    settings = dict(SETTINGS, mainsHz=60.0)
    res = M.power_line(_inp({"zero": zero192}, analyzer=cz.to_json(), settings=settings))
    for ch in "LR":
        assert res.record["powerLine"][ch]["ownDbv"] == [-170.0] * 5
        assert _get(res, "powerLine:1", ch).standing.own_db == -170.0


def test_oob_noise_reads_the_band_to_the_capture_reach_and_never_under_the_standard_name(zero192):
    res = meas.run("aes17more.oob_noise", _inp({"zero": zero192}))
    _readable(res)
    floor = 10 ** (-116.0 / 20)
    # white noise from 26 kHz [AES17 5.2.6] to the capture's reach, 0.45 of 192 kHz [design 12.8]: the planted noise
    # (its RMS given over 20 Hz to 20 kHz) and the analyzer's, scaled by bandwidth
    want = 10 * math.log10((10e-6 ** 2 + floor ** 2) * (86400.0 - 26000.0) / 19980.0)
    for ch in "LR":
        r = _get(res, "oobNoise", ch)
        assert abs(r.value - want) < 0.2, (r.value, want)
        assert r.named == "by the method of AES17 6.4.3, in part"
        assert any("86.4 kHz" in d for d in r.departures)


# ---- [AES17 6.2.5] gain stability --------------------------------------------------------------------------------------

def test_parts_the_runner_could_not_grid_carry_its_reason():
    # the parts as dac.run.analyse_part leaves them: noise alone, no grid, the reason in meta["analysis"]["why"]
    from dac import run as RUN
    sig = _sig("sine", bits=24, level=-6.0, freq=997.0)
    rng = np.random.default_rng(3)
    parts = {}
    for k in range(2):
        cap = Capture(fs=RATE, left=rng.standard_normal(RATE) * 1e-6, right=rng.standard_normal(RATE) * 1e-6,
                      input_range=0, overloaded=False, spec=sig.spec, digest=sig.digest, meta={})
        parts[f"stab:{k}"] = RUN.analyse_part(f"stab:{k}", sig, cap)
        assert parts[f"stab:{k}"].grid is None
    why = parts["stab:0"].capture.meta["analysis"]["why"]
    assert why and "could not time" in why[0]
    res = meas.run("aes17more.gain_stability", _inp(parts))
    _readable(res)
    r = res.reading("gainStability", "L") or res.readings[0]
    assert r.is_dash and why[0].rstrip(".") in r.reason, r.reason
    pair = _sig("pair", params={"name": "hf"})
    cap = Capture(fs=RATE, left=rng.standard_normal(RATE) * 1e-6, right=rng.standard_normal(RATE) * 1e-6,
                  input_range=0, overloaded=False, spec=pair.spec, digest=pair.digest, meta={})
    p = RUN.analyse_part("pair:hf", pair, cap)
    assert p.grid is None
    res = meas.run("aes17more.diff_freq", _inp({"pair:hf": p}))
    _readable(res)
    r = res.readings[0]
    assert r.is_dash and r.reason.startswith(M.NOT_ANALYSED)
    assert cap.meta["analysis"]["why"][0].rstrip(".") in r.reason, r.reason


def test_gain_stability_reads_a_planted_slow_drift():
    sig = _sig("sine", freq=997.0, level=-6.0)
    parts = {}
    for n, (vol, at) in enumerate(((0.0, 0.0), (0.02, 30.0), (0.05, 60.0))):
        parts[f"stab:{n}"] = _part(f"stab:{n}", sig, SimulatedDac(volume_db=vol, seed=n + 1), meta={"atS": at})
    res = meas.run("aes17more.gain_stability", _inp(parts))
    _readable(res)
    for ch in "LR":
        r = _get(res, "gainStability", ch)
        assert abs(r.value - 0.05) < 0.005, r.value
        assert any("not an hour" in d for d in r.departures)
        # [AES17 6.2.5] names no band-pass; [AES17 5.2.9] allows one for a noisy device where it is noted: a note,
        # not a departure [design errata E4]
        assert ("read through a band-pass about the tone (AES17 5.2.9, noted): 888 Hz to 1120 Hz, 231 Hz wide "
                "(a third octave about the tone, as a sum of bins)") in r.notes, r.notes
        assert not any("5.2.9" in d for d in r.departures)
        assert not any("re L1" in d for d in r.departures)          # played at -6 dB as asked
    # played at -10 dB, not [AES17 6.2.5]'s -6: a departure saying so
    low = {"stab:0": _part("stab:0", _sig("sine", freq=997.0, level=-10.0), SimulatedDac(seed=1), meta={"atS": 0.0}),
           "stab:1": _part("stab:1", _sig("sine", freq=997.0, level=-10.0), SimulatedDac(seed=2), meta={"atS": 30.0})}
    r = _get(M.gain_stability(_inp(low)), "gainStability", "L")
    assert any(d == "AES17 6.2.5: the tone at −10 dB re L1, not −6 dB" for d in r.departures), r.departures
    # without times the hour can't be shown
    for p in parts.values():
        p.capture.meta.pop("atS")
    res = M.gain_stability(_inp(parts))
    assert any("not recorded" in d for d in _get(res, "gainStability", "L").departures)


# ---- [AES17 6.8.3, 6.8.4] phase and group delay ------------------------------------------------------------------------

def test_phase_delay_linear_phase_is_constant_and_minimum_phase_varies():
    sig = _sig("multitone", params={"record_s": 0.5})
    got = {}
    for name in ("sharp", "minimum"):
        p = _part("multitone", sig, SimulatedDac(filter=name), fs=96000, periods=20)
        res = meas.run("aes17more.phase_delay", _inp({"multitone": p}))
        _readable(res)
        got[name] = res
        r = _get(res, "groupDelayVariation", "L")
        assert r.named == "a reading of AES17 6.8.4" and any("6.8.1" in d for d in r.departures)
    assert _get(got["sharp"], "groupDelayVariation", "L").value < 0.2
    assert abs(_get(got["sharp"], "phaseLinearity", "L").value) < 0.2
    # the minimum-phase filter's group delay varies as its own response says (between adjacent tones, within 2 %):
    # g = -d phi / d f by neighbouring differences, as [AES17 6.8.4] allows, from the simulator's own filter curve
    f = np.array(sorted({ln.freq for ln in sig.lines if 20.0 <= ln.freq <= 20000.0}))
    ph = np.unwrap(np.angle(filter_response("minimum", f, RATE)))
    gd = -np.diff(ph) / np.diff(2 * np.pi * f) * 1e6
    want = float(gd.max() - gd.min())
    assert want > 10.0
    for ch in "LR":
        r = _get(got["minimum"], "groupDelayVariation", ch)
        assert abs(r.value / want - 1.0) < 0.02, (r.value, want)
        assert abs(_get(got["minimum"], "phaseLinearity", ch).value) > 1.0
    # separate tones carry no common time without a triggered capture [AES17 6.8.1]
    res = M.phase_delay(_inp({"f:997:-20": got["sharp"]}))
    assert _get(res, "groupDelayVariation", "").is_dash


# ---- [AES17 6.6.7] images ----------------------------------------------------------------------------------------------

def _sinc(u):
    return abs(math.sin(math.pi * u) / (math.pi * u))


def test_images_of_the_zero_order_hold_read_near_sin_x_over_x_and_the_sharp_filter_gives_a_bound():
    ref = _sig("sine", freq=997.0, level=-20.0)
    tones = (1000.0, 5000.0, 16000.0)
    parts = {"t20": _part("t20", ref, SimulatedDac(filter="none"), fs=192000)}
    for f in tones:
        parts[f"image:{_ksig(f)}"] = _part(f"image:{_ksig(f)}", _sig("sine", freq=f, level=-20.0),
                                           SimulatedDac(filter="none"), fs=192000)
    res = meas.run("aes17more.images", _inp(parts))
    _readable(res)
    f_ref = ref.lines[0].freq
    for f in tones:
        f0 = parts[f"image:{_ksig(f)}"].sent.lines[0].freq
        # [AES17 6.6.7] expresses each step as the level after the filters relative to the reference: negative, in
        # dB. A DAC with no filter holds each sample (a zero-order hold), whose response is sin x / x (a textbook
        # result): the image at RATE - f0 against the 997 Hz reference, computed here
        want = 20 * math.log10(_sinc((RATE - f0) / RATE) / _sinc(f_ref / RATE))
        narrow = _get(res, f"imageNarrow:{_ksig(f)}", "L")
        assert narrow.bound is None and abs(narrow.value - want) < 0.1, (f, narrow.value, want)
        wide = _get(res, f"images:{_ksig(f)}", "L")
        assert wide.bound is None and narrow.value < wide.value < 0.0
        assert wide.named == "by the method of AES17 6.6.7, in part"
        # the 24 kHz start lies where [AES17 5.2.6] sets no response: a note; the reach is the departure
        assert any("24 kHz" in n for n in wide.notes) and any("notch Q 3, second-order" in n for n in wide.notes)
        assert not any("24 kHz" in d for d in wide.departures), wide.departures
        assert "AES17 5.2.6: the high-pass reaches 86.4 kHz" in wide.departures
        # 1, 5 and 16 kHz are far wider apart than [AES17 6.6.7]'s third-octave steps
        assert any(d.startswith("AES17 6.6.7: the sweep steps by up to") for d in wide.departures), wide.departures
        # and [AES17 6.6.7] sweeps from 20 Hz to the band-edge
        assert "AES17 6.6.7: the sweep starts at 1000 Hz, not 20 Hz" in wide.departures
        assert "AES17 6.6.7: the sweep ends at 16000 Hz, under 20000 Hz" in wide.departures
    largest = _get(res, "images", "L")
    assert largest.value == max(_get(res, f"images:{_ksig(f)}", "L").value for f in tones)
    assert res.record["images"]["highPassFromHz"] == 24000.0
    # the sharp filter's images (100 dB down) stand under the noise of the wide sum: an "at most" bound
    sharp = {"t20": _part("t20", ref, SimulatedDac(), fs=192000),
             "image:1000": _part("image:1000", _sig("sine", freq=1000.0, level=-20.0), SimulatedDac(), fs=192000)}
    res = M.images(_inp(sharp))
    _readable(res)
    r = _get(res, "images:1000", "L")
    assert r.bound == "<" and r.value < -80.0
    assert r.words().startswith("< ")
    assert _get(res, "images", "L").bound == "<"


def _ksig(f):
    return str(int(f))


def test_images_are_a_dash_where_no_image_of_a_tone_lies_within_the_captures_reach():
    """Per tone [AES17 6.6.7; design 10.1]: a DAC at 192 kHz captured at 192 kHz puts every image of a tone under
    20 kHz at 172 kHz or more,
    past the 86.4 kHz the capture is read to: a dash saying so, never a bound from the noise in the sum. At 96 kHz the
    1 kHz tone's first image is at 95 kHz (past it: a dash) and the 16 kHz tone's at 80 kHz (read); the largest is
    taken over the tones read."""
    for rate, tones, read in ((192000, (1000.0, 16000.0), ()), (96000, (1000.0, 16000.0), (16000.0,))):
        ref = _sig("sine", rate=rate, freq=997.0, level=-20.0)
        parts = {"t20": _part("t20", ref, SimulatedDac(), fs=192000)}
        for f in tones:
            parts[f"image:{_ksig(f)}"] = _part(f"image:{_ksig(f)}", _sig("sine", rate=rate, freq=f, level=-20.0),
                                               SimulatedDac(), fs=192000)
        res = M.images(_inp(parts))
        _readable(res)
        for f in tones:
            for key in (f"images:{_ksig(f)}", f"imageNarrow:{_ksig(f)}"):
                r = _get(res, key, "L")
                if f in read:
                    assert not r.is_dash, (rate, key, r.reason)
                else:
                    assert r.is_dash and r.bound is None, (rate, key, r.words())
                    assert "within the capture's reach" in r.reason and "86.4 kHz" in r.reason, r.reason
                    # at 96 kHz the first image (95 kHz) is in a 384 kHz capture's reach; at 192 kHz (191 kHz) in none
                    assert ("a capture at 384 kHz reaches it" in r.reason) == (rate == 96000), r.reason
        largest = _get(res, "images", "L")
        if read:
            assert largest.value == _get(res, f"images:{_ksig(read[0])}", "L").value
        else:
            assert largest.is_dash and "no image of any tone" in largest.reason


# ---- [AES17 6.6.8] overload: a 997 Hz tone at +3 dB re L1 --------------------------------------------------------------

def test_overload_is_a_dash_with_its_reason_unless_l1_is_3_db_under_full_scale():
    res = meas.run("aes17more.overload", _inp({}, l1_dbfs=0.0))
    _readable(res)
    r = _get(res, "overloadLevel", "")
    assert r.is_dash and "less than 3 dB under full scale" in r.reason
    assert _get(M.overload(_inp({})), "overloadLevel", "").reason.startswith("L1")
    # L1 at -6 dBFS: the tone at -3 dBFS, read with its THD+N and its shortfall from L2 + 3 dB; the expected THD+N
    # is the planted cubic's third harmonic, a3 u^3 / 4 against u, computed here
    a3 = 1e-3
    sig = _sig("sine", freq=997.0, level=-3.0)
    p = _part("over", sig, SimulatedDac(a3=a3))
    l2 = 2.0 * 10 ** (-6.0 / 20)
    res = M.overload(_inp({"over": p}, l1_dbfs=-6.0, l2_v=l2))
    _readable(res)
    u = sig.lines[0].amp
    want = 20 * math.log10(0.25 * a3 * u * u)
    for ch in "LR":
        assert abs(_get(res, "overloadThdn", ch).value - want) < 0.5
        assert abs(_get(res, "overloadShortfall", ch).value) < 0.05
        r = _get(res, "overloadLevel", ch)
        assert "997 Hz at 3 dB re L1 (−3 dBFS)" in r.notes and not any("6.6.8" in d for d in r.departures)
    # the same part read with L1 at -8 dBFS: it was played 5 dB over L1, and the note says what was played
    res = M.overload(_inp({"over": p}, l1_dbfs=-8.0, l2_v=l2))
    r = _get(res, "overloadLevel", "L")
    assert "997 Hz at 5 dB re L1 (−3 dBFS)" in r.notes, r.notes
    # the output level is the program's own companion to the clause's THD+N: it keeps the departure, under no name
    assert "AES17 6.6.8: the tone at 5 dB re L1, not 3 dB" in r.departures and r.named == ""
    assert _get(res, "overloadThdn", "L").named == "by the method of AES17 6.6.8"


# ---- the registry, absent parts, and the band reader -----------------------------------------------------------------

PROCEDURES = ("diff_freq", "mod_dist", "gain_nonlinearity", "signal_mod_noise", "noise_mod_low", "power_line",
              "gain_stability", "phase_delay", "oob_noise", "images", "overload")


def test_every_procedure_runs_through_the_registry_and_says_what_was_not_measured():
    for name in PROCEDURES:
        res = meas.run(f"aes17more.{name}", _inp({}, l1_dbfs=-10.0))
        assert res.procedure == f"aes17more.{name}"
        _readable(res)
        assert all(r.is_dash for r in res.readings)
        assert any("not measured in this run" in r.reason for r in res.readings), name


def test_the_noise_bands_read_the_remainder_as_band_sum_does(zero192):
    sp = M._rem_spec(zero192, "L")
    for lo, hi in ((150.0, 250.0), (9950.0, 10050.0)):
        want = C.band_parts(zero192.split, "L", lo, hi, fs=zero192.grid.fs)[1]
        assert abs(S.band_power(sp, lo, hi) / want - 1.0) < 1e-12


# ---- clause details: the pairs' level, the 6.4.5 bands and stop, shared departures, the hour, the high-pass ------------

def test_the_pairs_are_played_at_l1_or_depart():
    # [AES17 6.3.5, 6.3.6] set the pair's peak at a sine's peak at L1 (its level 0 dB re L1, [design 9.1];
    # [design errata E6])
    for name, proc in (("hf", M.diff_freq), ("mod", M.mod_dist)):
        for level, off in ((0.0, False), (-1.0, True)):
            sig = _sig("pair", level=level, params={"name": name})
            p = _part(f"pair:{name}", sig, SimulatedDac(a2=1e-4), periods=2 if name == "hf" else 1)
            res = proc(_inp({f"pair:{name}": p}, l1_dbfs=0.0))
            _readable(res)
            clause = "6.3.5" if name == "hf" else "6.3.6"
            want = f"AES17 {clause}: the pair at −1 dB re L1, not 0 dB"
            head = _get(res, "diffFreq" if name == "hf" else "modDist", "L")
            assert (want in head.departures) == off, (name, level, head.departures)


def _fifth_power(k):
    """A stage adding k v^5 to the output: the fifth harmonic of a low tone grows as its level to the fifth."""
    def stage(dac, v, span):
        return v + k * v ** 5
    return stage


def test_noise_mod_low_keeps_the_tones_harmonics_in_its_bands():
    # neither of [AES17 6.4.5]'s filters (a notch at 41 Hz and a band-pass, or a frequency-domain band-pass of
    # 100 Hz) takes the tone's harmonics out [design errata E3]. A fifth-order bend puts 41 Hz's fifth harmonic,
    # 205 Hz, in the 200 Hz band at -40 dB re L1 and nowhere at -50: the band reads it, and the ratio there shows the
    # change. The expected ratio is the harmonic's power as planted over the planted noise in 100 Hz: k v^5 on a tone
    # of peak A puts k A^5 / 16 at five times it (a trigonometric identity), about 2.26 uV peak here, computed from
    # what was planted and not from the line the reading itself fits
    k = 2e3
    parts = {}
    for i, db in enumerate((-40, -50)):
        d = SimulatedDac(noise_v=1e-6, seed=i + 1)
        d.extra_stages.append(_fifth_power(k))
        parts[f"lowmod:{db}"] = _part(f"lowmod:{db}", _sig("sine", freq=41.0, level=float(db)), d, seed=i + 1)
    res = M.noise_mod_low(_inp(parts, l1_dbfs=0.0))
    _readable(res)
    p40 = parts["lowmod:-40"]
    a = 2.0 * math.sqrt(2) * p40.sent.lines[0].amp             # the tone's peak volts on the 2 V (RMS) DAC
    h5 = k * a ** 5 / 16
    noise_100hz = 10 * math.log10((1e-6 ** 2 + 10 ** (-116 / 10)) * 100.0 / 19980.0)
    assert 20 * math.log10(h5 / math.sqrt(2)) > noise_100hz + 20.0           # the harmonic stands well over the noise
    for ch in "LR":
        at200 = _get(res, "noiseModLow:200", ch)
        want = 10 * math.log10((h5 * h5 / 2 + 10 ** (noise_100hz / 10)) / 10 ** (noise_100hz / 10))
        assert abs(at200.value - want) < 1.5, (ch, at200.value, want)
        assert at200.value > 15.0
        assert any("41 Hz line alone taken out" in n for n in at200.notes)
        # a band holding no harmonic reads the noise alone, as before
        assert _get(res, "noiseModLow:1000", ch).value < 3.0


def test_noise_mod_low_goes_on_until_the_tone_is_below_the_idle_noise():
    # [AES17 6.4.5] measures the idle channel noise first, then lowers the tone 10 dB at a time until it is below it
    # [design errata E2]. A noisy DAC (1 mV in 20 kHz, about -58 dBV CCIR-RMS, 1.67 dB over -60 dBV): -70 dB re L1
    # puts the tone (-64 dBV on a 2 V DAC) under it
    noise_v = 1e-3
    parts = {f"lowmod:{db}": _part(f"lowmod:{db}", _sig("sine", freq=41.0, level=float(db)),
                                   SimulatedDac(noise_v=noise_v, seed=i + 1), fs=192000, seed=i + 1, noise_dbv=-140.0)
             for i, db in enumerate((-40, -50, -60, -70))}
    parts["zero"] = _part("zero", _sig("zero"), SimulatedDac(noise_v=noise_v, seed=9), fs=192000, seconds=1.0,
                          noise_dbv=-140.0)
    cz = _noise_cz(parts, -140.0).to_json()
    full = M.noise_mod_low(_inp(parts, l1_dbfs=0.0, analyzer=cz))
    _readable(full)
    for ch in "LR":
        head = _get(full, "noiseModLow", ch)
        rec = full.record["noiseModLow"][ch]
        assert rec["belowIdle"] is True and rec["lowestDb"] == -70
        assert rec["lowestToneDbv"] < rec["idleDbv"] < -55.0
        # every clause met, the analyzer clear by far: under the standard's name (192 kHz capture, L1 known)
        assert head.named == "AES17 6.4.5" and not head.departures, head.departures
        assert any("idle channel noise from digital zero" in n for n in head.notes)
    # a level played after the first whose tone is under the idle noise is not read ([AES17 6.4.5] stops there), and
    # the notes say which levels were played and which read
    past = dict(parts)
    past["lowmod:-80"] = _part("lowmod:-80", _sig("sine", freq=41.0, level=-80.0), SimulatedDac(noise_v=noise_v, seed=7),
                               fs=192000, seed=7, noise_dbv=-140.0)
    beyond = M.noise_mod_low(_inp(past, l1_dbfs=0.0, analyzer=cz))
    _readable(beyond)
    for ch in "LR":
        rec = beyond.record["noiseModLow"][ch]
        assert rec["levelsPlayedDb"] == [-40, -50, -60, -70, -80] and rec["levelsReadDb"] == [-40, -50, -60, -70]
        assert rec["firstBelowIdleDb"] == -70 and rec["lowestDb"] == -70
        for r in (x for x in full.readings if x.channel == ch and x.key.startswith("noiseModLow")):
            got = _get(beyond, r.key, ch)
            assert got.value == r.value, (r.key, got.value, r.value)         # the -80 dB level changed nothing
        said = [n for n in _get(beyond, "noiseModLow", ch).notes if "played" in n]
        assert said and "read down to −70 dB, the first whose tone is under the idle channel noise" in said[0], said
        assert "(−80 dB played but not read)" in said[0], said
    # stopped short at -60 dB re L1, where the tone is still over the idle noise
    short = M.noise_mod_low(_inp({k: v for k, v in parts.items() if k != "lowmod:-70"}, l1_dbfs=0.0, analyzer=cz))
    head = _get(short, "noiseModLow", "L")
    assert any(d.startswith("AES17 6.4.5: the levels stop at −60 dB re L1, where the tone (") and
               "is not yet below the idle channel noise" in d for d in head.departures), head.departures
    assert head.named == "by the method of AES17 6.4.5"
    # no digital zero: the stop can't be shown, and the lowest level played is named
    no_zero = M.noise_mod_low(_inp({k: v for k, v in parts.items() if k != "zero"}, l1_dbfs=0.0, analyzer=cz))
    assert NO_IDLE_70 in _get(no_zero, "noiseModLow", "R").departures
    assert NO_IDLE_70 in _get(no_zero, "noiseModLow:1000", "R").departures


def test_every_reading_carries_the_runs_departures_as_aes17_words_them():
    # one departures function for both modules, so an undithered stimulus [AES17 5.1.3], a band-edge other than
    # 20 kHz at 48 kHz [AES17 4.3] and the notch's Q ([AES17 5.2.8], where the reading uses it) depart here as in
    # dac.meas.aes17
    sig = _sig("sine", freq=997.0, level=-6.0, dither="off")
    stab = {f"stab:{n}": _part(f"stab:{n}", sig, SimulatedDac(seed=n + 1), meta={"atS": 30.0 * n}) for n in range(2)}
    st = {"dac": dict(SETTINGS["dac"], bandEdge=22000.0, notchQ=5.0), "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
    r = _get(M.gain_stability(_inp(stab, l1_dbfs=0.0, settings=st)), "gainStability", "L")
    assert "AES17 5.1.3: the stimulus is not dithered" in r.departures
    assert "AES17 4.3: the band-edge is 22000 Hz, not 20000 Hz" in r.departures
    assert CAPTURE_48K in r.departures
    assert not any(d.startswith("AES17 5.2.8") for d in r.departures)        # no notch in this reading
    over = _part("over", _sig("sine", freq=997.0, level=-3.0), SimulatedDac(a3=1e-3))
    r = _get(M.overload(_inp({"over": over}, l1_dbfs=-6.0, l2_v=1.0, settings=st)), "overloadThdn", "L")
    assert "AES17 5.2.8: the notch's Q is 5, outside 1.2 to 3" in r.departures
    # the two modules' words are the same strings
    from dac.meas import aes17 as A17
    inp = _inp(stab, l1_dbfs=0.0, settings=st)
    assert set(A17.run_departures(inp, stab["stab:0"], notch=False)) <= set(r.departures) | set(
        _get(M.gain_stability(inp), "gainStability", "L").departures)


def test_gain_stability_an_hour_at_a_minute_meets_the_clause():
    # the fence-post of [design errata E9]: [AES17 6.2.5] reads an hour at most a minute apart; sixty readings a
    # minute apart span 59 minutes first to last, and each stands for its minute, so that meets the hour.
    # Fifty-nine readings do not
    import dataclasses as dc
    base = _part("stab:0", _sig("sine", freq=997.0, level=-6.0), SimulatedDac(seed=1))

    def at(n):
        return {f"stab:{k}": dc.replace(base, name=f"stab:{k}", capture=dc.replace(base.capture, meta={"atS": 60.0 * k}))
                for k in range(n)}

    r = _get(M.gain_stability(_inp(at(60), l1_dbfs=0.0)), "gainStability", "L")
    assert not any("not an hour" in d for d in r.departures), r.departures
    r = _get(M.gain_stability(_inp(at(59), l1_dbfs=0.0)), "gainStability", "L")
    assert "AES17 6.2.5: read over 59 min (first to last reading, and one interval), not an hour" in r.departures


def test_the_high_pass_starts_follow_the_band_edge(zero192):
    # [AES17 5.2.6]'s high-pass is flat from 1.3 times a band-edge other than 20 kHz; the images' sum starts at the
    # same share over it as 24 kHz is over 20 kHz (the program's own choice for 6.6.7 [design 10.1])
    st = {"dac": dict(SETTINGS["dac"], bandEdge=40000.0), "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
    res = M.oob_noise(_inp({"zero": zero192}, settings=st))
    _readable(res)
    assert res.record["oobNoise"]["fromHz"] == pytest.approx(52000.0)
    narrow = _get(res, "oobNoise", "L").value
    wide = _get(M.oob_noise(_inp({"zero": zero192})), "oobNoise", "L").value
    # white noise: the band 52 to 86.4 kHz holds 34.4/60.4 of 26 to 86.4 kHz
    assert narrow - wide == pytest.approx(10 * math.log10(34400.0 / 60400.0), abs=0.1)
    assert M.images_from_hz(20000.0) == 24000.0 and M.images_from_hz(40000.0) == pytest.approx(48000.0)
    # and images() itself takes the band-edge from the settings: its sum from 48 kHz, under [AES17 5.2.6]'s 52 kHz
    parts = {"t20": _part("t20", _sig("sine", freq=997.0, level=-20.0), SimulatedDac(filter="none"), fs=192000),
             "image:1000": _part("image:1000", _sig("sine", freq=1000.0, level=-20.0), SimulatedDac(filter="none"),
                                 fs=192000)}
    res = M.images(_inp(parts, settings=st))
    _readable(res)
    assert res.record["images"]["highPassFromHz"] == pytest.approx(48000.0)
    r = _get(res, "images:1000", "L")
    assert any(n.startswith("high-pass as a sum of bins from 48 kHz to ") for n in r.notes), r.notes
    # 48 kHz lies between the band-edge and [AES17 5.2.6]'s 52 kHz, where the clause sets no response: a note
    assert any(n.startswith("the high-pass sum starts at 48 kHz, between the band-edge and 52 kHz") for n in r.notes)
    assert not any("starts at" in d and "high-pass" in d for d in r.departures), r.departures
    assert not any("24 kHz" in d or "26 kHz" in d for d in r.departures + r.notes), r.departures


def test_phase_and_overload_say_what_their_clauses_say():
    # [AES17 6.8.3]: the multitone at -20 dB re L1, and its graph in the clause's own words, "+x/-y degrees from f1
    # to f2" (6.8.3 gives this form itself; 5.5.3's general form is "±range")
    sig = _sig("multitone", level=-10.0, params={"record_s": 0.5})
    p = _part("multitone", sig, SimulatedDac(filter="minimum"), fs=96000, periods=20)
    res = M.phase_delay(_inp({"multitone": p}, l1_dbfs=0.0))
    _readable(res)
    r = _get(res, "phaseLinearity", "L")
    assert "AES17 6.8.3: the multitone at −10 dB re L1, not −20 dB" in r.departures
    form = res.record["phaseDelay"]["L"]["phaseForm"]
    assert re.match(r"^(\+\d[\d.]*|0)/(−\d[\d.]*|0)° from \d[\d.]* Hz to \d[\d.]* Hz$", form), form
    assert r.notes[0] == form + " (clause 6.8.3's form)" and form in res.summary
    up, down = res.record["phaseDelay"]["L"]["phaseAboveDeg"], res.record["phaseDelay"]["L"]["phaseBelowDeg"]
    assert up > 0 > down and r.value in (up, down)
    # [AES17 6.6.8]: THD+N over 20 % (-14 dB) is a strong sign of rollover; 20 log10(0.2) = -13.98 dB
    assert M.OVERLOAD_ROLLOVER_DB == pytest.approx(-13.98, abs=0.01)
    for a3, rolled in ((1e-3, False), (8.0, True)):
        over = _part("over", _sig("sine", freq=997.0, level=-3.0), SimulatedDac(a3=a3))
        res = M.overload(_inp({"over": over}, l1_dbfs=-6.0, l2_v=1.0))
        _readable(res)
        r = _get(res, "overloadThdn", "L")
        assert (r.value > M.OVERLOAD_ROLLOVER_DB) == rolled, r.value
        assert res.record["overload"]["rollover"]["L"] is rolled
        assert r.notes[0].endswith("sign of rollover (clause 6.6.8's sign)") and ("no sign" in r.notes[0]) == (not rolled)
        assert ("Rollover strongly indicated" in res.summary) == rolled


def test_each_procedure_writes_its_own_claim_into_its_label_before_any_view_relabels_it():
    """Rule 3 held where the reading is made, not only by app.dacanalyse's relabel: every label a procedure here
    returns already says its `named` claim and no other (aes17.labelled leaves it as it is), a claimed reading's label
    carries the claim's words, and a dash's label names no clause."""
    from dac.meas import aes17 as A17
    sig = _sig("sine", freq=997.0, level=-6.0)
    stab = {f"stab:{n}": _part(f"stab:{n}", sig, SimulatedDac(seed=n + 1), meta={"atS": 30.0 * n}) for n in range(2)}
    over = {"over": _part("over", _sig("sine", freq=997.0, level=-3.0), SimulatedDac(a3=1e-3))}
    edge = {"dac": dict(SETTINGS["dac"], bandEdge=22000.0), "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}     # a departure: "by the method of"
    seen = set()
    for proc, parts, kw in ((M.gain_stability, stab, {}), (M.gain_stability, stab, {"settings": edge}),
                            (M.overload, over, {"l2_v": 1.0}), (M.overload, over, {"l2_v": 1.0, "settings": edge}),
                            (M.gain_nonlinearity, {}, {})):
        for r in proc(_inp(parts, l1_dbfs=0.0 if proc is not M.overload else -6.0, **kw)).readings:
            assert r.label == A17.labelled(r.label, r.named), (r.key, r.label, r.named)
            # a dash, and a companion reading of the program's own beside the clause's figure (the overload test's
            # output level and shortfall), claim nothing
            if r.is_dash or r.key in ("overloadLevel", "overloadShortfall"):
                assert r.named == "" and "AES17" not in r.label, (r.key, r.label)
            else:
                assert r.named and r.named in r.label, (r.key, r.label, r.named)
                seen.add(A17.claim_form(r.named))
    assert A17.CLAIM_METHOD in seen, seen
