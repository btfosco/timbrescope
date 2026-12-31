"""Measurements beyond the standard, low-level and timing [design 10.2 X6-X8, X14, X15, X18, X22-X24, X26, X27;
design T1, T22, T25, T29]: dac.meas.lowlevel.

Parts are built here by a local helper over the simulated DAC (dac.sim.dac.capture) and the clock functions
(dac.clock.fit, to_grid, split), as dac.run.analyse_part builds them. A DAC at 0 ppm takes a one-clock fit whose time
origin is the DAC's (a0 = the capture's start); the clock test fits the clock from the capture, at an offset.

Where the expected numbers come from: the jitter conversions are [design Appendix B]'s (read through
dac.checkvalues.B), whose sources are each sideband 20 log10(pi f J) for peak J [Dunn AN-5 pp. 22-23, eqs. 7, 8;
Dunn 1992, 3.2, eq. 1; Dunn & Dennis 1994, 3.1 Model 1], the pair from RMS jitter 20 log10(2 pi f J) [Dunn AN-5
p. 23, eq. 9], the sidebands going with their own frequency [Dunn & Dennis 1994, 3.1 Model 2, 3.3.1] and 12 ns
[Dunn & Dennis 1994, 3.3.2]; the J-test's own lines are Appendix B's too [Dunn AN-5 p. 32]. Everything else is what
was planted in the simulated DAC (jitter, idle tones, offsets, legs, lines, noise), computed here."""
import math
import os
import re

import numpy as np
import pytest

from dac import assent as A
from dac import meas
from dac import signals
from dac.capture import lowest_range, peak_dbv
from dac.checkvalues import B
from dac.clock import coherent as C
from dac.clock import fit as FIT
from dac.clock import resample as RS
from dac.meas import lowlevel as M
from dac.model import NOT_MEASURED, Capture, ClockFit, MeasInput, Part, Result, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from dac.sim.faults import FaultyFeed, fault
from conftest import run_native_dir  # noqa: E402

RATE = 48000
T0 = 0.25                     # the capture starts this long after the play, clear of the filter's start transient
SETTINGS = {"dac": {}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}
QUIET = -130.0                # an analyzer floor (dBV in 20 Hz to 20 kHz) for readings far under -150 dBc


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


def _sig(kind, **kw):
    return signals.make(spec(kind, RATE, **kw))


def _part(name, sig, dac, *, fs=RATE, seconds=1.0, fit="dac", noise=-116.0, faults=(), meta=None):
    """Play sig on dac from time 0 (through path faults if given), capture from T0 and analyse onto the grid."""
    rate = sig.spec.rate
    frames, lines = sig.frames, lines_of(sig)
    if faults:
        ff = FaultyFeed(sig.frames, list(faults), bits=sig.spec.bits, rate=rate)
        frames, lines = ff.frames, ff.lines(lines)
    dac.play(rate=rate, bits=sig.spec.bits, frames=frames, lines=lines, start_s=0.0)
    periods = max(2, int(math.ceil(seconds * rate / sig.period)))
    n = int(math.ceil(periods * sig.period / rate * fs * 1.001)) + 1024
    left, right = capture(dac, fs, T0, n, analyzer_noise_dbv=noise)
    cf = FIT.fit(left, right, fs, rate, sig.lines) if fit == "fit" else ClockFit.of(fs, rate, a0=T0, source="unity")
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)))
    cap = Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec, digest=sig.digest,
                  meta=dict(meta or {}))
    g = RS.to_grid(cap, cf, sig.period, rate, periods=periods, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


def _inp(parts, **kw):
    return MeasInput(parts=dict(parts), settings=kw.pop("settings", SETTINGS), **kw)


_EXPONENT = re.compile(r"\d[eE][+\-−]?\d")
_WORDS = re.compile(r"^(?:[<>] )?−?\d+(?:\.\d+)?(?: \S.*|°)?$|^— \(.+\)$")


def _readable(res: Result):
    """[design T19]: every reading a number, a bound or a dash with its reason; no exponent notation; never 'passed';
    nothing here is under AES17's name [design 10.2; design 0, rule 3]."""
    assert isinstance(res, Result) and res.readings
    for r in res.readings:
        w = r.words()
        assert _WORDS.match(w), (r.key, w)
        assert not _EXPONENT.search(w) and "passed" not in w.lower(), (r.key, w)
        assert "-" not in w.split(" (")[0], (r.key, w)
        assert not r.named and "AES17" not in r.label, (r.key, r.named, r.label)
        if r.is_dash:
            assert r.reason
    assert "passed" not in res.summary.lower()


def _get(res, key, ch=""):
    r = res.reading(key, ch)
    assert r is not None, (key, ch, [x.key for x in res.readings])
    return r


# ---- [design T25]: the conversions of [design Appendix B] ---------------------------------------------------------------

def test_t25_jitter_conversions_give_appendix_b():
    j = B["jitter"]
    # the pair from 3.5 ns RMS: -71.6 dB [Dunn AN-5 p. 23, eq. 9]
    assert abs(M.pair_db(12000.0, 3.5e-9) - j["rms3n5_12k_pair_db"]) < 0.05
    # 500 ps peak to peak, -96.1 dB [Dunn 1992, 3.2]
    assert abs(M.sideband_db(20000.0, 250e-12) - j["pp500p_20k_each_db"]) < 0.05
    # 5 ns peak to peak, -80.51 dB [Dunn & Dennis 1994, 3.3.1]
    assert abs(M.sideband_db(12000.0, 2.5e-9) - j["pp5n_12k_each_db"]) < 0.05
    # 12 ns peak to peak, -72.9 dB [Dunn & Dennis 1994, 3.3.2]
    assert abs(M.sideband_db(12000.0, 6e-9) - j["pp12n_12k_each_db"]) < 0.05
    # each side with its own frequency, -85.1 and -77.5 dB [Dunn & Dennis 1994, 3.3.1, Model 2]
    below, above = M.own_frequency_db(12000.0, 4900.0, 2.5e-9)
    assert abs(below - j["own_freq_5n_4k9_12k_db"][0]) < 0.05
    assert abs(above - j["own_freq_5n_4k9_12k_db"][1]) < 0.05
    assert abs(M.pair_db(1e6, 1e-9) - j["rms1n_noise1MHz_db"]) < 0.05
    # a pair unequal as their own frequencies: each side converted with its own frequency gives [design Appendix B]'s
    # 5 ns peak to peak (2.5 ns peak) within 0.05 dB; with the tone's frequency it would read 2.7 ns
    lo_db, hi_db = j["own_freq_5n_4k9_12k_db"]
    own = M.peak_from_pair(12000.0, 4900.0, lo_db, hi_db, own_frequency=True)
    assert abs(20 * math.log10(own / 2.5e-9)) < 0.05, own
    assert abs(20 * math.log10(M.peak_from_pair(12000.0, 4900.0, lo_db, hi_db) / 2.5e-9)) > 0.5
    assert abs(M.peak_from_pair(12000.0, 3000.0, M.sideband_db(12000.0, 1e-9), M.sideband_db(12000.0, 1e-9))
               - 1e-9) < 1e-14
    # the inverses
    assert abs(M.peak_from_sideband(12000.0, j["pp5n_12k_each_db"]) - 2.5e-9) < 2.5e-9 * 0.006
    assert abs(M.rms_from_pair(12000.0, j["rms3n5_12k_pair_db"]) - 3.5e-9) < 3.5e-9 * 0.006


def test_t25_running_total_never_rises_with_frequency_and_sums_the_density():
    rng = np.random.default_rng(5)
    f = np.arange(10.0, 5000.0, 1.5)
    d = np.abs(rng.normal(size=f.size)) * 1e-12 + np.where(np.abs(f - 3000.0) < 2.0, 1e-9, 0.0)
    tot = M.running_total(f, d)
    assert np.all(np.diff(tot) <= 1e-30)
    assert abs(tot[0] - math.sqrt(float(np.sum(d ** 2 * np.gradient(f))))) < 1e-18
    # a pair of sidebands of sinusoidal jitter of peak J, as density, totals J / sqrt(2) (RMS); the running total is
    # the program's own reading [design 10.2 X15; design T25]
    f0, J, fj, cell = 20000.0, 1e-9, 3000.0, 1.0
    offs = np.arange(1.0, 5000.0, cell)
    rel = np.where(offs == fj, 2.0 * (math.pi * f0 * J) ** 2 / cell, 0.0)
    assert abs(M.running_total(offs, M.jitter_density(f0, rel))[0] - J / math.sqrt(2.0)) < 1e-15
    with pytest.raises(ValueError):
        M.running_total(np.array([2.0, 1.0]), np.array([1.0, 1.0]))


# ---- [design T1, 10.2 X15]: sidebands and skirts as jitter --------------------------------------------------------------

def _jitter_parts(ppm=0.0, zero=True, hi_level=None):
    """hi:20000 and mid:10000 (and zero) from a DAC with 1 ns peak of sinusoidal jitter at 3 kHz; at an offset the
    clock is fitted from each tone's capture, as the program does."""
    dac = lambda: SimulatedDac(jitter_sine=(1e-9, 3000.0), ppm=ppm)
    fit = "fit" if ppm else "dac"
    parts = {"hi:20000": _part("hi:20000", _sig("sine", freq=20000.0, level=-1.0, channels="L"), dac(), seconds=2.0,
                               fit=fit),
             "mid:10000": _part("mid:10000", _sig("sine", freq=10000.0, level=-1.0, channels="L"), dac(),
                                seconds=2.0, fit=fit)}
    if hi_level is not None:
        name = f"hi:20000:{hi_level:g}"
        parts[name] = _part(name, _sig("sine", freq=20000.0, level=hi_level, channels="L"), dac(), seconds=2.0,
                            fit=fit)
    if zero:
        parts["zero"] = _part("zero", _sig("zero"), dac())
    return parts


def test_t1_sinusoidal_jitter_reads_as_set_and_passes_the_checks_before_it_is_called_jitter():
    res = meas.run("lowlevel.x15_jitter", _inp(_jitter_parts()))
    _readable(res)
    hi = _get(res, "jitterPeak:20000:3000", "L")
    assert abs(hi.value - 1.0) < 0.05, hi.value                     # the planted 1 ns peak within 5 %
    assert abs(_get(res, "jitterLower:20000:3000", "L").value - M.sideband_db(19999.0, 1e-9)) < 0.1
    # the 20 kHz tone's upper sideband (23 kHz) is past the band-edge: its symmetry is taken from the mid-band
    # tone's pair at the same offset [design 10.2 X15], so the high tone, the more sensitive, is called jitter too
    pairs = res.record["jitter"]["hi:20000"]["L"]["pairs"]
    assert pairs[0]["symmetric"] is True and pairs[0]["symmetryFrom"] == "mid:10000" and pairs[0]["called"]
    assert any("symmetry from mid:10000" in n for n in hi.notes)
    mid = res.record["jitter"]["mid:10000"]["L"]["pairs"][0]
    assert mid["symmetric"] and mid["scales"] and mid["atZero"] is False and mid["called"]
    assert abs(_get(res, "jitter", "L").value - 1.0) < 0.05
    # the skirt as density and its running total: an upper bound in ns RMS, the pair's J / sqrt 2 and a little noise
    sk = _get(res, "jitterSkirt:mid:10000", "L")
    assert sk.bound == "<" and 0.7 < sk.value < 0.75
    tot = [s for s in res.series if s.key == "jitterTotal:mid:10000:L"][0].y
    assert all(a >= b for a, b in zip(tot, tot[1:]))
    assert any("8.4" in n for n in hi.notes)                 # the gate does not apply (about the clock) [design 8.4]


def test_t3_jitter_reads_the_same_with_the_clock_fitted_at_an_offset():
    # [design T3]: the same tolerances as at 0 ppm, the clock fitted from the capture at 37.3 ppm; a second level of
    # the high tone (hi:20000:-20) gives the same J, as jitter's sidebands scale with the tone's level
    res = M.x15_jitter(_inp(_jitter_parts(ppm=37.3, hi_level=-20.0)))
    _readable(res)
    assert abs(_get(res, "jitterPeak:20000:3000", "L").value - 1.0) < 0.05
    assert abs(_get(res, "jitterPeak:20000:-20:3000", "L").value - 1.0) < 0.05
    assert abs(_get(res, "jitter", "L").value - 1.0) < 0.05
    for name in ("hi:20000", "mid:10000", "hi:20000:-20"):
        p = res.record["jitter"][name]["L"]["pairs"][0]
        assert abs(p["offsetHz"] - 3000.0) < 2.0 and p["scales"] and p["called"], (name, p)


def test_without_digital_zero_nothing_is_called_jitter_and_the_headline_says_why():
    res = M.x15_jitter(_inp(_jitter_parts(zero=False)))
    _readable(res)
    head = _get(res, "jitter", "L")
    assert head.is_dash and "digital zero was not played in this measurement" in head.reason
    assert not any(p["called"] for p in res.record["jitter"]["mid:10000"]["L"]["pairs"])


def test_a_pair_unequal_as_their_own_frequencies_converts_each_side_with_its_own():
    # [design Appendix B]'s case planted: 2.5 ns peak at 4.9 kHz on a 12 kHz tone, each side going with its own
    # frequency [Dunn & Dennis 1994, 3.1 Model 2, 3.3.1]; the sides at Appendix B's -85.1 and -77.5 dB, not through
    # the conversion under test
    f0, fj = 12000.0, 4900.0
    below_db, above_db = B["jitter"]["own_freq_5n_4k9_12k_db"]
    a = 2.0 * math.sqrt(2.0) * 10 ** (-1.0 / 20)                      # the -1 dBFS tone's peak volts on a 2 V DAC

    def sides(dac, v, span):
        t = np.asarray(span.t)
        lo = a * 10 ** (below_db / 20) * np.cos(2 * np.pi * (f0 - fj) * t + 0.3)
        hi = a * 10 ** (above_db / 20) * np.cos(2 * np.pi * (f0 + fj) * t + 1.1)
        return v + (lo + hi)[:, None]

    d = SimulatedDac()
    d.extra_stages.append(sides)
    p = _part("mid:12000", _sig("sine", freq=f0, level=-1.0, channels="L"), d, seconds=2.0)
    res = M.x15_jitter(_inp({"mid:12000": p}))
    _readable(res)
    q = [q for q in res.record["jitter"]["mid:12000"]["L"]["pairs"] if abs(q["offsetHz"] - fj) < 2.0][0]
    assert q["symmetryKind"] == "own", q
    r = _get(res, "jitterPeak:12000:4901", "L")                    # the offset read from the lobe, whole hertz
    assert abs(20 * math.log10(r.value / 2.5)) < 0.05, r.value
    assert any("its own frequency" in n for n in r.notes)


def test_sidebands_also_at_digital_zero_are_not_called_jitter():
    # a 3 kHz interference line at -90 dB under the tone's level, there with or without a tone: not jitter
    def hum(dac, v, span):
        return v + 1e-4 * np.cos(2 * np.pi * 7000.0 * np.asarray(span.t))[:, None]

    def make():
        d = SimulatedDac()
        d.extra_stages.append(hum)
        return d

    parts = {"mid:10000": _part("mid:10000", _sig("sine", freq=10000.0, level=-1.0, channels="L"), make(),
                                seconds=2.0),
             "zero": _part("zero", _sig("zero"), make())}
    res = M.x15_jitter(_inp(parts))
    _readable(res)
    p = res.record["jitter"]["mid:10000"]["L"]["pairs"]
    at = [q for q in p if abs(q["offsetHz"] - 3000.0) < 5.0]
    assert at and at[0]["atZero"] is True and not at[0]["called"]
    assert _get(res, "jitter", "L").is_dash


# ---- [design T22, 10.2 X14]: the J-test [Dunn & Dennis 1994, 2.6; Dunn AN-5 p. 32] --------------------------------------

def _jtest_parts(bits, dac):
    return {"jtest": _part("jtest", _sig("jtest", bits=bits), dac, noise=QUIET),
            "jtest:control": _part("jtest:control", _sig("jtest-control", bits=bits), SimulatedDac(), noise=QUIET)}


def test_t22_jtest_through_a_perfect_dac_reads_nothing_beyond_its_own_lines():
    for bits in (24, 16):
        res = meas.run("lowlevel.x14_jtest", _inp(_jtest_parts(bits, SimulatedDac())))
        _readable(res)
        lines = [r for r in res.readings if r.key.startswith("jtest:")]
        assert len(lines) == 2 * 2 * M.JTEST_ORDERS
        for r in lines:
            assert r.bound == "<", (bits, r.key, r.words())         # nothing seen once the own lines are off
            if bits == 24:
                assert r.value < -150.0, (r.key, r.value)
        if bits == 16:
            # before the subtraction the 16-bit form's own lines stood at [design Appendix B]'s figures
            lo, hi = B["jtest"]["lines16_dbc"]
            rec = {round(l["hz"]): l for l in res.record["jtest"]["jtest"]["L"]["lines"]}
            assert abs(rec[11750]["beforeDbc"] - lo) < 0.1 and abs(rec[12250]["beforeDbc"] - hi) < 0.1
        head = _get(res, "jtest", "L")
        assert any("Audio Science Review" in n for n in head.notes)
        assert "susceptibility" not in " ".join(head.notes + (head.label,)).replace("not data-jitter susceptibility", "")
        assert "total" in " ".join(head.notes)                      # no jitter total for this signal


def test_t22_planted_jitter_at_250_hz_is_read():
    res = M.x14_jtest(_inp(_jtest_parts(24, SimulatedDac(jitter_sine=(1e-10, 250.0)))))
    want = M.sideband_db(12000.0, 1e-10)
    for f in ("11750", "12250"):
        r = _get(res, f"jtest:{f}", "L")
        assert r.bound is None and abs(r.value - want) < 0.5, (f, r.value, want)
    assert _get(res, "jtestControl", "L").bound == "<"              # the control, with no jitter, shows nothing


def test_the_jtest_pages_views_are_each_drawn_by_x14_or_x15():
    """[design 12.4, 12.7]: the jtest page's views (app.plots.VIEWS["jtest"]) are the names X14 and X15 write their
    Series under, so none of them draws only the 'nothing to draw' placeholder. The spectrum shows the tone at 0 dBc and
    the planted sideband at its level."""
    from app import plots
    r14 = M.x14_jtest(_inp(_jtest_parts(24, SimulatedDac(jitter_sine=(1e-10, 250.0)))))
    r15 = M.x15_jitter(_inp(_jitter_parts()))
    by = {}
    for s in r14.series + r15.series:
        by.setdefault(s.view, []).append(s)
    assert set(plots.VIEWS["jtest"]) <= set(by), sorted(by)
    assert {s.view for s in r15.series} == {M.VIEW_SKIRT}
    assert {s.view for s in r14.series} == {M.VIEW_SPECTRUM, M.VIEW_SIDEBANDS}
    sp = next(s for s in by[M.VIEW_SPECTRUM] if s.channel == "L")
    assert len(sp.x) <= M.JTEST_SPECTRUM_POINTS and sp.y_unit == "dBc"
    top = int(np.argmax([v if v is not None else -999.0 for v in sp.y]))
    assert abs(sp.x[top] - 12000.0) < 1.0 and abs(sp.y[top]) < 0.1        # the tone, at 0 dBc
    near = [v for f, v in zip(sp.x, sp.y) if abs(f - 11750.0) < 2.0 and v is not None]
    assert near and abs(max(near) - M.sideband_db(12000.0, 1e-10)) < 1.0


def test_t3_jtest_reads_the_same_with_the_clock_fitted_at_an_offset():
    ppm = 37.3
    dac = SimulatedDac(jitter_sine=(1e-10, 250.0), ppm=ppm)
    parts = {"jtest": _part("jtest", _sig("jtest"), dac, noise=QUIET, fit="fit"),
             "jtest:control": _part("jtest:control", _sig("jtest-control"), SimulatedDac(ppm=ppm), noise=QUIET,
                                    fit="fit")}
    res = M.x14_jtest(_inp(parts))
    _readable(res)
    want = M.sideband_db(12000.0, 1e-10)
    for f in ("11750", "12250"):
        r = _get(res, f"jtest:{f}", "L")
        assert r.bound is None and abs(r.value - want) < 0.5, (f, r.value, want)
    assert _get(res, "jtestControl", "L").bound == "<"


def test_jtest_lines_in_both_are_not_caused_by_the_bit_pattern():
    def hum(dac, v, span):
        return v + 3e-7 * np.cos(2 * np.pi * 11000.0 * np.asarray(span.t))[:, None]

    def make():
        d = SimulatedDac()
        d.extra_stages.append(hum)
        return d

    parts = {"jtest": _part("jtest", _sig("jtest"), make(), noise=QUIET),
             "jtest:control": _part("jtest:control", _sig("jtest-control"), make(), noise=QUIET)}
    res = M.x14_jtest(_inp(parts))
    r = _get(res, "jtest:11000", "L")
    assert r.bound is None and any("not caused by the bit pattern" in n for n in r.notes)


# ---- [design T29, 10.2 X8]: idle tones moving with a DC offset [Dunn AN-5 pp. 107-108] ----------------------------------

SLOW_LSB = 65536


def _pulses(a_v, f0=2000.0, kf=1500.0, share=0.6):
    """An idle pattern rich in harmonics: one-sample pulses whose rate moves with the slow sine's offset (f0 + kf x
    its share of the peak), there only while the offset is within `share` of zero."""
    def stage(dac, v, span):
        t = np.asarray(span.t, dtype=float)
        ph = lambda tt: f0 * tt + kf * (1.0 - np.cos(2 * np.pi * tt)) / (2 * np.pi)
        hit = np.floor(ph(t)) != np.floor(ph(t - 1.0 / span.fs))
        on = np.abs(np.sin(2 * np.pi * t)) < share
        v[hit & on] += a_v
        return v
    return stage


def _slow(dac, bits=24):
    peak = SLOW_LSB >> (24 - bits)                  # the same share of full scale at any word length
    p = _part("slow", _sig("slow-sweep", bits=bits, params={"peak_lsb": peak}), dac, seconds=3.0)
    return M.x8_idle_tones(_inp({"slow": p}))


def test_t29_idle_tone_moving_with_the_offset_is_found_in_the_waveform_and_the_autocorrelation():
    """[design T29] asks for an idle tone moving with the offset whose lines are under the spectrum's floor. A sine
    under the floor per bin cannot move the waveform's statistics, so the case under the floor is an impulsive pattern
    moving with the offset (lines under the floor, asserted); the simulator's own idle tone (a sine at -122 dBFS) stands
    over the floor and is read here in the waveform and the autocorrelation (the autocorrelation shows a repeating
    pattern a spectrum hides [Norsworthy & Rich 1993, III]) as well as in the spectrum. T29 itself, with the simulator's
    own spread idle pattern under the floor, is tested in tests/test_dac_cover_t29.py."""
    # the simulator's idle tone (a sine whose frequency follows the offset, at the analyzer's noise level)
    res = _slow(SimulatedDac(idle_tone={"base_hz": 0.0, "dbfs": -122.0, "hz_per_lsb": 30000.0 / SLOW_LSB}))
    _readable(res)
    for ch in "LR":
        assert _get(res, "idleWaveform:slow", ch).value >= 1
        assert _get(res, "idleAutocorr:slow", ch).value >= 1
        assert _get(res, "idleLines:slow", ch).value >= 1                # over the floor: the spectrum sees it too
    # an impulsive pattern moving with the offset whose lines stand under the spectrum's floor
    d = SimulatedDac()
    d.extra_stages.append(_pulses(6 * 1.74e-6))
    res = _slow(d)
    for ch in "LR":
        assert _get(res, "idleLines:slow", ch).value == 0               # under the spectrum's floor
        assert _get(res, "idleSpectrum:slow", ch).bound == "<"
        assert _get(res, "idleWaveform:slow", ch).value >= 1
        assert _get(res, "idleAutocorr:slow", ch).value >= 1
        assert _get(res, "idleCrest:slow", ch).value > 1.0              # impulses stand out of the noise
    assert "stands out" in res.summary


def test_t29_not_accused_with_the_clock_fitted_from_the_capture():
    # the program fits the clock from the slow sweep's -60 dBFS tone, a part in a million or two out: the tone and
    # the slow sine are taken off with their frequencies free, so nothing of them is left to accuse the DAC with
    params = {"peak_lsb": SLOW_LSB, "under_tone": True}
    sig = _sig("slow-sweep", bits=24, params=params)
    p = _part("slow:under", sig, SimulatedDac(ppm=37.3), seconds=3.0, fit="fit")
    assert p.grid.fit.source != "unity"
    res = M.x8_idle_tones(_inp({"slow:under": p}))
    _readable(res)
    for ch in "LR":
        for key in ("idleLines:slow:under", "idleWaveform:slow:under", "idleAutocorr:slow:under"):
            assert _get(res, key, ch).value == 0, (key, ch, res.record["idle"]["slow:under"][ch]["spectrum"])
        assert "Within what unchanging noise gives." in _get(res, "idleNoiseMod:slow:under", ch).notes
    assert res.summary == "Idle tones: nothing found."
    # and through the program's own analysis of a capture (dac.run.analyse_part), at 0 ppm
    from dac.run import analyse_part
    d = SimulatedDac()
    d.play(rate=RATE, bits=24, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    left, right = capture(d, RATE, T0, int(3 * RATE * 1.001) + 1024, analyzer_noise_dbv=-116.0)
    cap = Capture(fs=RATE, left=left, right=right, input_range=lowest_range(peak_dbv(float(np.max(np.abs(left))))),
                  overloaded=False, spec=sig.spec, digest=sig.digest, meta={})
    p = analyse_part("slow:under", sig, cap)
    assert p.grid is not None and p.grid.fit.source != "unity"
    res = M.x8_idle_tones(_inp({"slow:under": p}))
    assert res.summary == "Idle tones: nothing found.", [(r.key, r.channel, r.words()) for r in res.readings]


def test_t29_a_dac_without_idle_tones_is_not_accused():
    for bits in (24, 16):                       # at 16 bits the signal's own dither is in the waveform's reference
        res = _slow(SimulatedDac(), bits=bits)
        _readable(res)
        for ch in "LR":
            for key in ("idleLines:slow", "idleWaveform:slow", "idleAutocorr:slow"):
                assert _get(res, key, ch).value == 0, (bits, key, ch)
        assert res.summary == "Idle tones: nothing found."
    assert _get(res, "idleControl").is_dash and "loopback" in _get(res, "idleControl").reason


def test_idle_tones_floor_from_a_quiet_tone():
    f = _part("floor", _sig("sine", freq=1000.0, level=M.FLOOR_DBFS), SimulatedDac())
    res = M.x8_idle_tones(_inp({"floor": f}, settings={"dac": {"fullScaleV": 2.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}))
    _readable(res)
    v = _get(res, "idleFloor", "L").value
    # the analyzer's -116 dBV in 20 Hz to 20 kHz, white
    assert abs(v - (-116.0)) < 0.3, v
    assert abs(_get(res, "idleFloorDbfs", "L").value - (v - 20 * math.log10(2.0))) < 1e-9


# ---- [design 10.2 X6, X7, X8]: low-level waveforms, the staircase, offsets ----------------------------------------------

def test_x6_low_level_waveform_matches_the_codes_sent():
    p = _part("lowtone", _sig("lowlevel-undithered", bits=16), SimulatedDac(), noise=QUIET)
    res = M.x6_waveform(_inp({"lowtone": p}, settings={"dac": {"fullScaleV": 2.0}}))
    _readable(res)
    for ch in "LR":
        # the fundamental of the three-level codes as sent, on a 2 V RMS DAC (2 sqrt 2 V peak at full scale)
        c = abs(complex(A.lines_at(p.sent, [p.sent.lines[0].freq], ch)[0]))
        want = 20 * math.log10(c * 2.0 * math.sqrt(2) / math.sqrt(2))
        assert abs(_get(res, "lowtone", ch).value - want) < 0.05
        assert abs(_get(res, "lowtoneDbfs", ch).value - (_get(res, "lowtone", ch).value - 20 * math.log10(2.0))) < 1e-9
        assert _get(res, "lowtoneShape", ch).value < 0.05
        assert not res.record["lowtone"][ch]["inverted"]
    assert {s.role for s in res.series} == {"measured", "as sent"}


def test_x7_staircase_is_monotonic_on_a_perfect_dac_and_fails_with_a_missing_code():
    sc = _sig("staircase", bits=16, params={"record_s": 1.4, "half_period_frames": 24})
    res = M.x7_staircase(_inp({"staircase": _part("staircase", sc, SimulatedDac())}))
    _readable(res)
    assert [c.word for c in res.checks] == ["confirmed", "confirmed"]
    for a in range(1, 11):
        assert abs(_get(res, f"staircase:{a}", "L").value - a) < 0.02
    d = SimulatedDac()
    d.code_stages.append(lambda c, f, s: np.where(np.abs(c) == 6, np.sign(c) * 4, c))   # step 6 plays as step 4
    res = M.x7_staircase(_inp({"staircase": _part("staircase", sc, d)}))
    assert [c.word for c in res.checks] == ["failed", "failed"]
    assert "±6" in res.checks[0].detail
    assert abs(_get(res, "staircaseSmallestStep", "L").value - (-1.0)) < 0.1


def test_x8_offset_reads_the_tone_level_moving_with_the_offset():
    offs = (0, 4194303.5)                                     # zero, and the transition at half of full scale
    for a2, want in ((0.0, 0.0), (0.01, 20 * math.log10(1 + 2 * 0.01 * 0.5))):
        parts = {f"offset:{o}": _part(f"offset:{o}", _sig("offset-tone", freq=1000.0, params={"offset_lsb": o}),
                                      SimulatedDac(a2=a2)) for o in offs}
        res = M.x8_offset(_inp(parts))
        _readable(res)
        assert abs(_get(res, "offsetToneSpread", "L").value - want) < 0.005, a2
        assert _get(res, "offsetThd:0", "L").bound == "<"


@pytest.fixture(scope="module")
def _offset_parts():
    """Two offset parts as the plans name them (offset:<lsb>, offset_lsb) and as the settings' form gives them
    (offset, fractions of full scale [design 10.2 X8]): +1/2 and -1/4 of full scale at 16 bits."""
    a = _sig("offset-tone", bits=16, freq=1000.0, params={"offset_lsb": 16384})
    b = _sig("offset-tone", bits=16, freq=1000.0, params={"offset": -0.25})
    return {"offset:16384": _part("offset:16384", a, SimulatedDac()),
            "offset:-8192": _part("offset:-8192", b, SimulatedDac())}


def _dc_notes(res, key):
    return [n for n in _get(res, key, "L").notes if "DC level" in n]


def test_x8_offsets_labelled_in_fractions_of_full_scale_from_either_parameter(_offset_parts):
    res = M.x8_offset(_inp(_offset_parts))
    _readable(res)
    half, quarter = _get(res, "offsetTone:16384", "L"), _get(res, "offsetTone:-8192", "L")
    assert half.label == "Tone on +0.5 of full scale, level"
    assert quarter.label == "Tone on −0.25 of full scale, level"
    assert "The offset: 16384 LSB at 16 bits." in half.notes
    assert "The offset: −8192 LSB at 16 bits." in quarter.notes
    rows = {r["part"]: r for r in res.record["offsets"]["L"]}
    assert rows["offset:16384"]["offsetFs"] == pytest.approx(0.5, abs=1e-9)
    assert rows["offset:-8192"]["offsetFs"] == pytest.approx(-0.25, abs=1e-9)
    assert rows["offset:-8192"]["offsetAskedFs"] == pytest.approx(-0.25)
    assert [r["offsetFs"] for r in res.record["offsets"]["L"]] == sorted(r["offsetFs"] for r in rows.values())
    sr = [s for s in res.series if s.key == "offsetTone:L"][0]
    # a DC fraction of the peak code, never AES17's "FS" (an RMS level only, [AES17 3.12.2] NOTE 2)
    assert sr.x_unit == "fraction of full-scale peak" and sr.x == pytest.approx([-0.25, 0.5])
    assert all(s.x_unit != "FS" for s in res.series), [s.x_unit for s in res.series]
    # a part named by its LSBs with no parameter at all reads its offset from the name
    bare = _offset_parts["offset:16384"]
    import dataclasses
    plain = dataclasses.replace(bare, spec=bare.spec.with_(params={}))
    r2 = M.x8_offset(_inp({"offset:16384": plain}))
    assert r2.record["offsets"]["L"][0]["offsetAskedFs"] == pytest.approx(0.5)


def test_x8_offset_dc_level_from_l2_at_l1_else_the_stated_full_scale(_offset_parts):
    # L2 1.8 V at L1 -1 dBFS: a full-scale sine of 1.8 / 10**(-1/20) V RMS; the DC is the offset times its peak
    fs_v = 1.8 / 10 ** (-1.0 / 20.0)
    res = M.x8_offset(_inp(_offset_parts, l1_dbfs=-1.0, l2_v=1.8, settings={"dac": {"fullScaleV": 3.0}}))
    rows = {r["part"]: r for r in res.record["offsets"]["L"]}
    assert rows["offset:16384"]["dcV"] == pytest.approx(0.5 * math.sqrt(2) * fs_v, rel=1e-9)
    assert rows["offset:-8192"]["dcV"] == pytest.approx(-0.25 * math.sqrt(2) * fs_v, rel=1e-9)
    assert res.record["fullScaleV"] == pytest.approx(fs_v) and res.record["fullScaleFrom"] == "from L2 at L1"
    assert any("1.43 V" in n and "from L2 at L1" in n for n in _dc_notes(res, "offsetTone:16384")), \
        _get(res, "offsetTone:16384", "L").notes
    # no L2: the settings' stated full scale, 2 V RMS: 1.41 V DC at half of full scale
    res = M.x8_offset(_inp(_offset_parts, settings={"dac": {"fullScaleV": 2.0}}))
    rows = {r["part"]: r for r in res.record["offsets"]["L"]}
    assert rows["offset:16384"]["dcV"] == pytest.approx(math.sqrt(2), rel=1e-9)
    assert any("1.41 V" in n and "stated" in n for n in _dc_notes(res, "offsetTone:16384"))
    # neither: no DC anywhere, and no dash for it
    res = M.x8_offset(_inp(_offset_parts))
    _readable(res)
    assert not any(r.is_dash for r in res.readings)
    assert not _dc_notes(res, "offsetTone:16384")
    assert all(r["dcV"] is None for r in res.record["offsets"]["L"]) and res.record["fullScaleV"] is None


def test_x8_offset_says_when_the_offset_was_lowered_to_fit():
    s = _sig("offset-tone", bits=16, freq=1000.0, params={"offset": 1.0})
    res = M.x8_offset(_inp({"offset:32768": _part("offset:32768", s, SimulatedDac())}))
    r = _get(res, "offsetTone:32768", "L")
    assert r.label == "Tone on +0.999 of full scale, level"
    assert any(n.startswith("Asked +1 of full scale: lowered") for n in r.notes), r.notes


def test_x6_notes_name_the_frequency_played():
    p = _part("lowtone", _sig("lowlevel-undithered", bits=16), SimulatedDac(), noise=QUIET)
    notes = _get(M.x6_waveform(_inp({"lowtone": p})), "lowtone", "L").notes
    assert any("Played at 1 kHz, as specification 5.3 defines" in n for n in notes), notes
    assert any("USB frame rate" in n and "averages in step" in n for n in notes), notes
    q = _part("lowtone", _sig("lowlevel-undithered", bits=16, freq=1050.0), SimulatedDac(), noise=QUIET)
    res = M.x6_waveform(_inp({"lowtone": q}))
    _readable(res)
    notes = _get(res, "lowtone", "L").notes
    assert any("Played at 1.05 kHz, not at the 1 kHz specification 5.3" in n for n in notes), notes
    assert not any("USB" in n for n in notes)
    assert _get(res, "lowtone", "L").value is not None


# ---- [design 10.2 X18, X22, X23, X24] -----------------------------------------------------------------------------------

def test_x18_clock_equals_the_simulated_offset():
    p = _part("t20", _sig("sine", freq=1000.0, level=-20.0), SimulatedDac(ppm=37.3), fit="fit")
    res = meas.run("lowlevel.x18_clock", _inp({"t20": p}))
    _readable(res)
    assert abs(_get(res, "clockPpm").value - 37.3) < 0.01
    assert any("whose accuracy is unknown" in n for n in _get(res, "clockPpm").notes)
    assert _get(res, "clockDriftOverTime").is_dash
    # stab parts at known times: the drift over the run
    parts = {}
    for i, (t, ppm) in enumerate(((0.0, 10.0), (60.0, 10.6))):
        parts[f"stab:{i}"] = _part(f"stab:{i}", _sig("sine", freq=1000.0, level=-6.0), SimulatedDac(ppm=ppm),
                                   fit="fit", meta={"atS": t})
    res = M.x18_clock(_inp(parts))
    assert abs(_get(res, "clockDriftOverTime").value - 0.01) < 0.0005


def test_x22_legs_level_match_phase_and_common_part():
    sig = _sig("sine", freq=1000.0, level=-20.0)
    # the cold leg is the hot one inverted, 0.5 dB lower: the hot leg on the left input, the cold on the right
    p = _part("legs", sig, SimulatedDac(channel_gain_db=(0.0, -0.5)),
              faults=(fault("polarity", channels="R"),))
    res = M.x22_legs(_inp({"legs": p}))
    _readable(res)
    assert abs(_get(res, "legMatch").value - 0.5) < 0.01
    assert abs(_get(res, "legPhase").value - 180.0) < 0.1
    # common part over the difference: (1 - g) / (2 (1 + g)) with g the cold leg's gain, derived here from the legs
    # planted
    gg = 10 ** (-0.5 / 20)
    assert abs(_get(res, "legCommon").value - 20 * math.log10((1 - gg) / (2 * (1 + gg)))) < 0.1


def test_x23_repeat_spread_from_parts_and_from_the_record():
    parts = {f"rep:{i}": _part(f"rep:{i}", _sig("sine", freq=1000.0, level=-1.0), SimulatedDac(seed=i + 1))
             for i in range(3)}
    res = M.x23_repeat(_inp(parts))
    _readable(res)
    assert _get(res, "repeatLevelSpread", "L").value < 0.01
    assert _get(res, "repeatThdnSd", "L").value < 1.0
    res = M.x23_repeat(_inp({}, record={"repeat": {"key": "thdn", "unit": "dB", "values": [-100.0, -101.0, -99.0]}}))
    _readable(res)
    assert _get(res, "repeatSpread").value == 2.0 and abs(_get(res, "repeatSd").value - 1.0) < 1e-12


def test_x24_rates_table_from_parts_and_from_the_record():
    parts = {}
    for rate in (44100, 48000):
        sig = signals.make(spec("sine", rate, freq=1000.0, level=-1.0))
        parts[f"rate:{rate}"] = _part(f"rate:{rate}", sig, SimulatedDac())
    sig = _sig("sine", freq=19000.0, level=-1.0)
    parts["rate:48000:19000"] = _part("rate:48000:19000", sig, SimulatedDac(filter="slow"))
    res = M.x24_rates(_inp(parts))
    _readable(res)
    assert abs(_get(res, "rateLevel:44100", "L").value - _get(res, "rateLevel:48000", "L").value) < 0.01
    assert _get(res, "rateResponse:48000:19000", "L").value < -0.1     # the slow filter droops at 19 kHz
    res = M.x24_rates(_inp({}, record={"byRate": {"96000": {"thdn": {"value": -110.0, "unit": "dB"}}}}))
    assert _get(res, "rate:96000:thdn").value == -110.0


# ---- [design 10.2 X26, X27] ---------------------------------------------------------------------------------------------

def _noise_parts(dac):
    return {"t60": _part("t60", _sig("sine", freq=1000.0, level=-60.0, bits=16), dac(1), seconds=2.0, noise=QUIET),
            "zero": _part("zero", _sig("zero", bits=16), dac(3), seconds=2.0, noise=QUIET)}


def test_x26_own_noise_of_a_perfect_16_bit_dac_is_a_bound_well_under_the_dither():
    res = meas.run("lowlevel.x26_own_noise", _inp(_noise_parts(lambda s: SimulatedDac(seed=s))))
    _readable(res)
    for name in ("t60", "zero"):
        for ch in "LR":
            own, dither = _get(res, f"ownNoise:{name}", ch), _get(res, f"ditherNoise:{name}", ch)
            assert own.bound == "<" and own.value < dither.value - 10.0, (name, ch, own.value, dither.value)
            assert abs(dither.value - B["dither_silence_16_dbfs"][48000]) < 0.1
    assert _get(res, "ownNoiseModulation", "L").is_dash


def test_x26_own_noise_of_a_noisy_dac_is_read():
    nv = 10 ** (-100.0 / 20)                       # -100 dBV in 20 Hz to 20 kHz on a 2 V DAC: -106 dBFS
    res = M.x26_own_noise(_inp(_noise_parts(lambda s: SimulatedDac(noise_v=nv, seed=s))))
    for name in ("t60", "zero"):
        r = _get(res, f"ownNoise:{name}", "L")
        assert r.bound is None and abs(r.value - (-100.0 - 20 * math.log10(2.0))) < 0.6, (name, r.value)
    assert abs(_get(res, "ownNoiseModulation", "L").value) < 1.0


def _added(*lines):
    """A stage adding lines (peak volts, Hz) on the DAC's own clock (so a line on the tone's period is locked to it)."""
    def stage(dac, v, span):
        t = np.asarray(span.t)
        return v + sum(a * np.cos(2 * np.pi * f * t + 0.4) for a, f in lines)[:, None]
    return stage


def test_x27_planted_lines_read_with_their_order_and_against_the_integrated_noise():
    sig = _sig("sine", freq=997.0, level=-60.0)                # [design 10.2 X27]'s tone, dithered at 24 bits
    fsv = 2.0 * math.sqrt(2.0)                                 # a full-scale sine's peak volts on a 2 V DAC
    d = SimulatedDac()
    # the third harmonic, and the 29th aliased about 48 kHz to 48000 - 29 x 997 = 19087 Hz, each at -150 dBFS
    d.extra_stages.append(_added((fsv * 10 ** (-150 / 20), 2991.0), (fsv * 10 ** (-150 / 20), 19087.0)))
    res = M.x27_truncation(_inp({"trunc": _part("trunc", sig, d, seconds=2.0, noise=QUIET)}))
    _readable(res)
    seen = {round(x["hz"]): x for x in res.record["truncation"]["L"]["seen"]}
    assert set(seen) == {2991, 19087}, seen
    assert seen[2991]["order"] == 3 and not seen[2991]["aliased"]
    assert seen[19087]["order"] == 29 and seen[19087]["aliased"]
    noise = _get(res, "truncNoise", "L").value
    for x in seen.values():
        assert abs(x["dbfs"] - (-150.0)) < 0.5, x
        assert abs(x["reNoiseDb"] - (x["dbfs"] - noise)) < 0.01, (x, noise)
    assert abs(_get(res, "truncWorst", "L").value - (-150.0)) < 0.5


def test_x27_mains_hum_is_not_read_as_a_tone_related_line():
    # on a 1 s period every 1 Hz bin is a harmonic of 997 Hz: hum at 50 Hz and 150 Hz must not be read as one
    sig = _sig("sine", freq=997.0, level=-60.0)
    for f in (50.0, 150.0, 50.003):
        d = SimulatedDac()
        d.extra_stages.append(_added((1e-7, f)))
        res = M.x27_truncation(_inp({"trunc": _part("trunc", sig, d, seconds=2.0, noise=QUIET)}))
        assert _get(res, "truncLines", "L").value == 0, (f, res.record["truncation"]["L"]["seen"][:3])
        assert _get(res, "truncWorst", "L").bound == "<"
        assert any("mains" in n for n in _get(res, "truncWorst", "L").notes)
    # a stray line off the mains multiples that stands at digital zero too is not the tone's
    d, z = SimulatedDac(), SimulatedDac()
    d.extra_stages.append(_added((1e-7, 333.0)))
    z.extra_stages.append(_added((1e-7, 333.0)))
    parts = {"trunc": _part("trunc", sig, d, seconds=2.0, noise=QUIET), "zero": _part("zero", _sig("zero"), z,
                                                                                        noise=QUIET)}
    res = M.x27_truncation(_inp(parts))
    assert _get(res, "truncLines", "L").value == 0 and res.record["truncation"]["L"]["leftOutAtZero"] == 1
    res = M.x27_truncation(_inp({"trunc": parts["trunc"]}))
    assert _get(res, "truncLines", "L").value == 1                   # without the zero part it is read


def test_x27_truncation_inside_the_dac_shows_tone_related_lines():
    sig = _sig("sine", freq=997.0, level=-60.0)                # dithered at 24 bits
    clean = M.x27_truncation(_inp({"trunc": _part("trunc", sig, SimulatedDac(), seconds=2.0, noise=QUIET)}))
    _readable(clean)
    assert _get(clean, "truncLines", "L").value == 0 and _get(clean, "truncWorst", "L").bound == "<"
    cut = M.x27_truncation(_inp({"trunc": _part("trunc", sig, SimulatedDac(), seconds=2.0, noise=QUIET,
                                                faults=(fault("keep-bits", keep=20, rule="floor"),))}))
    _readable(cut)
    assert _get(cut, "truncLines", "L").value > 10
    top = _get(cut, "truncWorst", "L")
    assert top.bound is None and top.value > _get(clean, "truncWorst", "L").value
    seen = cut.record["truncation"]["L"]["seen"]
    assert any(d["aliased"] for d in seen)                     # aliased harmonics among them


# ---- every procedure through dac.meas.run ---------------------------------------------------------------------------------

PROCEDURES = ("x6_waveform", "x7_staircase", "x8_offset", "x8_idle_tones", "x14_jtest", "x15_jitter", "x18_clock",
              "x22_legs", "x23_repeat", "x24_rates", "x26_own_noise", "x27_truncation")


def test_every_procedure_runs_through_meas_run_and_dashes_without_its_parts():
    for name in PROCEDURES:
        res = meas.run(f"lowlevel.{name}", _inp({}))
        assert res.procedure == f"lowlevel.{name}"
        _readable(res)
        assert any(r.is_dash and r.reason == NOT_MEASURED for r in res.readings), name


def test_a_part_without_a_grid_gives_the_runners_reason():
    from dac.run import analyse_part
    sig = _sig("lowlevel-undithered", bits=16)
    n = 48000
    noise = np.random.default_rng(1).normal(scale=1e-6, size=n)
    cap = Capture(fs=RATE, left=noise, right=noise.copy(), input_range=0, overloaded=False, spec=sig.spec,
                  digest=sig.digest)
    p = analyse_part("lowtone", sig, cap)
    assert p.grid is None
    r = _get(M.x6_waveform(_inp({"lowtone": p})), "lowtone")
    assert r.is_dash and r.reason.startswith(M.NOT_ANALYSED)
