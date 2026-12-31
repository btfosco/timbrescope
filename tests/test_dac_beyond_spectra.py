"""Measurements beyond the standard [design 10.2: X1 to X5, X9 to X13, X16, X17, X25; design T1, T11; design
Appendix B's ripple echoes]: dac.meas.spectra.

Parts are built here over the simulated DAC (dac.sim.dac.capture) and the clock functions (to_grid, split), as
dac.run.analyse_part builds them: a DAC at 0 ppm takes a one-clock fit whose time origin is the DAC's, so the grid's
frames are the signal's. Faults are planted (a gain error at -100 dBFS, a saturating interpolator, a fourth-order
term, compression at full scale, a pass-band ripple) and each test asserts its figure with a stated tolerance.

Where the expected numbers come from: [design Appendix B]'s figures, read through dac.checkvalues.B (peaks between
samples, 20 log10 cos(pi / d), by [Dunn AN-5 pp. 39-40]'s reasoning; the ripple echoes [Dunn AN-5 p. 94]; the 16-bit
dynamic range and A-weighted white noise); the ideal SNR 6.02 N + 1.76 dB behind ENOB [MT-013 p. 11] with the
dithered floor 3.01 - 6.02 N dBFS [Dunn AN-5 p. 109]; products of planted polynomial terms by trigonometric identity;
image and folding frequencies by arithmetic; everything else the planted fault itself, computed here. The figures'
definitions beyond AES17 are the design's [design 10.2], not a standard's."""
import dataclasses
import math
import os
import re

import numpy as np
import pytest

from dac import meas, signals
from dac.capture import lowest_range, peak_dbv
from dac.checkvalues import B
from dac.clock import coherent as C
from dac.clock import resample as RS
from dac.meas import spectra as X
from dac.model import Capture, ClockFit, GridRecord, MeasInput, Part, Result, spec
from dac.sim.dac import SimulatedDac, capture, lines_of, response_u
from conftest import run_native_dir  # noqa: E402

T0 = 0.25                     # the capture starts this long after the play, clear of the filter's start transient
SETTINGS = {"dac": {"supply": "The maker's supply", "bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                    "path": {"extL": 0.0, "extR": 0.0}}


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


def _sig(kind, rate=48000, **kw):
    return signals.make(spec(kind, rate, **kw))


def _part(name, sig, dac, *, fs=96000, periods=1, noise_dbv=-116.0, seed=1):
    """Play sig on dac from time 0, capture from T0, and analyse onto the grid: fit, to_grid, split."""
    rate = sig.spec.rate
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int(math.ceil(periods * sig.period / rate * fs * 1.001)) + 1024
    left, right = capture(dac, fs, T0, n, analyzer_noise_dbv=noise_dbv, seed=seed)
    cf = ClockFit.of(fs, rate, a0=T0, source="unity")
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)))
    cap = Capture(fs=fs, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec,
                  digest=sig.digest)
    g = RS.to_grid(cap, cf, sig.period, rate, periods=periods, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=g, split=C.split(g, sig))


def _inp(parts, **kw):
    return MeasInput(parts=dict(parts), settings=kw.pop("settings", SETTINGS), **kw)


_WORDS = re.compile(r"^(?:[<>] )?−?\d+(?:\.\d+)?(?: \S.*|°)?$|^— \(.+\)$")


def _readable(res: Result):
    """[design T19] and [design 10.2]: every reading a number, a bound or a dash with its reason; no exponent
    notation; never 'passed'; none under AES17's name [design 0, rule 3]."""
    assert isinstance(res, Result) and res.readings
    for r in res.readings:
        w = r.words()
        assert _WORDS.match(w), (r.key, w)
        assert "e+" not in w and "e-" not in w and "passed" not in w.lower(), (r.key, w)
        assert "-" not in w.split(" (")[0], (r.key, w)          # the minus sign is U+2212
        assert r.named == "" and not r.label.startswith("AES17"), (r.key, r.named, r.label)
        if r.is_dash:
            assert r.reason
    assert "passed" not in res.summary.lower()


def _get(res, key, ch="L"):
    r = res.reading(key, ch)
    assert r is not None, (key, ch, [x.key for x in res.readings])
    return r


# ---- parts shared by several tests ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def tones16():
    """X1's recordings: 1 kHz at 0, -1, -60 and -90 dB re L1 (L1 at 0 dBFS), 16 bits with TPDF dither, on a perfect
    DAC (no noise of its own) captured at 96 kHz; t60 long enough for the quasi-peak meter (2 s)."""
    out = {}
    for name, db, periods in (("t0", 0.0, 1), ("t1", -1.0, 1), ("t60", -60.0, 5), ("t90", -90.0, 1)):
        sig = _sig("sine", bits=16, freq=1000.0, level=db)
        out[name] = _part(name, sig, SimulatedDac(), periods=periods)
    return out


@pytest.fixture(scope="module")
def wide192():
    sig = _sig("sine", rate=44100, freq=19100.0, level=-1.0)
    return _part("wide", sig, SimulatedDac(a2=1e-4, a3=1e-4, filter="slow"), fs=192000)


# ---- [design T1]: a gain error at -100 dBFS reads in X5 ------------------------------------------------------------------

def test_t1_gain_error_at_minus_100_dbfs_reads_in_linearity():
    planted = lambda dbfs: 0.5 if -102.0 < dbfs < -98.0 else 0.0     # +0.5 dB at -100 dBFS only
    parts = {}
    for i, db in enumerate((-5, -20, -60, -100)):
        sig = _sig("sine", freq=1000.0, level=float(db))
        parts[f"lin:{db}"] = _part(f"lin:{db}", sig, SimulatedDac(gain_error_db=planted, seed=i + 1), fs=48000)
    res = meas.run("spectra.x5_linearity", _inp(parts))
    _readable(res)
    for ch in "LR":
        assert abs(_get(res, "linearity:-100", ch).value - 0.5) < 0.2
        for db in (-5, -60):
            assert abs(_get(res, f"linearity:{db}", ch).value) < 0.05, db
        assert _get(res, "linearity:-20", ch).value == 0.0
        head = _get(res, "linearity", ch)
        assert abs(head.value - 0.5) < 0.2 and any("−100 dBFS" in n for n in head.notes)
        assert _get(res, "linearityStd", ch).value > 0.15          # the planted step shows in the spread
        assert not _get(res, "linearityFitted", ch).is_dash
    assert any(s.view == "linearity" for s in res.series)


def test_x5_reads_against_the_level_nearest_minus_20_dbfs_when_l1_is_under_full_scale():
    # the tvl run plays lin:<db> at L1 + db: with L1 at -1 dBFS no part is at -20 dBFS; the one at -21 dBFS is the
    # reference, said so, and a +0.5 dB error planted at -36 dBFS reads against it
    l1 = -1.0
    planted = lambda dbfs: 0.5 if -37.0 < dbfs < -35.0 else 0.0
    parts = {}
    for i, db in enumerate(range(-5, -45, -5)):
        sig = _sig("sine", freq=1000.0, level=l1 + db)
        parts[f"lin:{db}"] = _part(f"lin:{db}", sig, SimulatedDac(gain_error_db=planted, seed=i + 1), fs=48000)
    res = meas.run("spectra.x5_linearity", _inp(parts, l1_dbfs=l1))
    _readable(res)
    for ch in "LR":
        assert _get(res, "linearity:-21", ch).value == 0.0
        assert abs(_get(res, "linearity:-36", ch).value - 0.5) < 0.1
        assert abs(_get(res, "linearity:-6", ch).value) < 0.05
        head = _get(res, "linearity", ch)
        assert abs(head.value - 0.5) < 0.1
        assert any("−21 dBFS" in n and "nearest −20 dBFS" in n for n in head.notes), head.notes
        assert not _get(res, "linearityStd", ch).is_dash


# ---- [design T11]: a saturating interpolator is reported as clipping [design 10.2 X12] -----------------------------------

def test_t11_saturating_interpolator_is_reported_as_clipping_and_a_clean_dac_is_not():
    # B["peaks_between_db"]: 20 log10(1 / cos 45°) = 3.01 dB [design Appendix B; Dunn AN-5 pp. 39-40]
    form = _sig("peaks-between", params={"divisor": 4})             # largest samples on the highest code: +3.01 dB between
    ref = _sig("peaks-between", level=0.0, params={"divisor": 4})   # the same tone 3.01 dB lower
    assert abs(20 * math.log10(form.lines[0].amp / ref.lines[0].amp) - B["peaks_between_db"][4]) < 0.01
    got = {}
    for label, dac in (("clean", lambda: SimulatedDac()), ("saturating", lambda: SimulatedDac(headroom_db=0.0))):
        parts = {"peaks:4": _part("peaks:4", form, dac(), periods=4000),
                 "peaks:ref": _part("peaks:ref", ref, dac(), periods=4000)}
        res = meas.run("spectra.x12_peaks", _inp(parts))
        _readable(res)
        got[label] = res
    sat, clean = got["saturating"], got["clean"]
    for ch in "LR":
        # a shortfall against the -3.01 dB copy ...
        assert _get(sat, "peaksCompression:4", ch).value < -1.0
        assert abs(_get(clean, "peaksCompression:4", ch).value) < X.COMPRESSION_SEEN_DB
        # ... and products at three quarters of the rate (36 kHz), far over the clean DAC's (its filter's images)
        ps, pc = _get(sat, "peaksProducts:4", ch), _get(clean, "peaksProducts:4", ch)
        assert any("36000 Hz" in n for n in ps.notes)
        assert ps.value > pc.value + 40.0
        assert sat.record["clipping"][ch] is True and sat.record["peaks"][ch]["4"]["clips"]
        assert clean.record["clipping"][ch] is False
        assert any("clips between samples" in n for n in _get(sat, "peaksCompression:4", ch).notes)
    assert "clipping seen" in sat.summary and "no clipping seen" in clean.summary


def _peaks_ref(d):
    # the divisor-d form's peak is 20 log10(1 / cos(pi / d)) over full scale [Dunn AN-5 pp. 39-40]; its reference the
    # same tone 3.01 dB lower
    return _sig("peaks-between", level=20 * math.log10(1 / math.cos(math.pi / d)) - 20 * math.log10(math.sqrt(2)),
                params={"divisor": d})


def test_x12_judges_each_form_only_against_a_reference_at_its_own_frequency():
    # a DAC that holds each sample (no oversampling filter) and clips nothing: its sin x / x response (a zero-order
    # hold's, a textbook result) differs between
    # 12, 8 and 6 kHz, so judged against the 12 kHz reference the 8 and 6 kHz forms would read +0.5 and +0.7 dB
    def run(names):
        parts = {}
        for n in names:
            d = int(n.split(":")[-1]) if n != "peaks:ref" else 4
            sig = _sig("peaks-between", params={"divisor": d}) if n.count(":") == 1 and n != "peaks:ref" else \
                (_sig("peaks-between", level=0.0, params={"divisor": 4}) if n == "peaks:ref" else _peaks_ref(d))
            parts[n] = _part(n, sig, SimulatedDac(filter="none"), periods=4000)
        res = meas.run("spectra.x12_peaks", _inp(parts))
        _readable(res)
        return res
    forms = ["peaks:4", "peaks:6", "peaks:8"]
    one = run(forms + ["peaks:ref"])
    for ch in "LR":
        assert abs(_get(one, "peaksCompression:4", ch).value) < X.COMPRESSION_SEEN_DB
        for d in (6, 8):
            r = _get(one, f"peaksCompression:{d}", ch)
            assert r.is_dash and "same frequency" in r.reason and f"peaks:ref:{d}" in r.reason, r.words()
            # without the lower copy the tone's images can't be taken out: the products are a dash saying so
            p = _get(one, f"peaksProducts:{d}", ch)
            assert p.is_dash and f"peaks:ref:{d}" in p.reason and "images" in p.reason, p.words()
            # no verdict without the lower copy: the DAC's own distortion at those lines can't be told from clipping
            assert one.record["peaks"][ch][str(d)]["clips"] is None
        assert one.record["clipping"][ch] is False and one.record["notJudged"][ch] == [6, 8]
    assert "no clipping seen" in one.summary and "Not judged at 1/6, 1/8 of the rate" in one.summary
    every = run(forms + ["peaks:ref", "peaks:ref:6", "peaks:ref:8"])
    for ch in "LR":
        for d in (4, 6, 8):
            assert abs(_get(every, f"peaksCompression:{d}", ch).value) < X.COMPRESSION_SEEN_DB, d
        assert every.record["clipping"][ch] is False
    # the oob run plays the same-frequency references
    from app import dacsource as DS
    plans = {p.name: p for p in DS.plans("oob", {"dac": {"rate": 48000, "bits": 24}, "oob": {"what": "Peaks and headroom"}})}
    for d in (6, 8):
        ref, form = signals.make(plans[f"peaks:ref:{d}"].spec), signals.make(plans[f"peaks:{d}"].spec)
        assert abs(ref.lines[0].freq - form.lines[0].freq) < 1e-9
        assert abs(20 * math.log10(form.lines[0].amp / ref.lines[0].amp) - 3.01) < 0.01


def test_x12_headroom_square_finds_where_the_ringing_clips_and_whether_it_wraps():
    # the square's ringing takes it about 1.1 dB over full scale at full code: a DAC with 0.3 dB of headroom clips there
    lo = _sig("headroom-square", params={"fraction": 0.5})
    hi = _sig("headroom-square", params={"fraction": 1.0})
    for mode in ("clip", "wrap"):
        parts = {f"headroom:square:{f}": _part(f"headroom:square:{f}", s, SimulatedDac(headroom_db=0.3,
                                                                                        headroom_mode=mode), periods=200)
                 for f, s in ((0.5, lo), (1.0, hi))}
        res = meas.run("spectra.x12_peaks", _inp(parts))
        _readable(res)
        rec = res.record["headroom"]["square"]["L"]
        assert rec["clips"] is True and rec["wraps"] is (mode == "wrap"), (mode, rec)
        r = _get(res, "headroomClip:square")
        assert r.bound is None and abs(r.value - 0.3) < 0.15, (mode, r.value)
        assert ("wraps" if mode == "wrap" else "clips") in res.summary
    parts = {f"headroom:square:{f}": _part(f"headroom:square:{f}", s, SimulatedDac(), periods=200)
             for f, s in ((0.5, lo), (1.0, hi))}
    r = _get(meas.run("spectra.x12_peaks", _inp(parts)), "headroomClip:square")
    assert r.bound == ">" and r.value > 0.8                         # no clipping up to the ringing's own peak


# ---- [design Appendix B]: the echoes a ripple implies [Dunn AN-5 p. 94] --------------------------------------------------

def test_ripple_echoes_are_appendix_b_values():
    pair, single = X.ripple_echo_db(0.05)
    assert abs(pair - B["ripple_echo_db"]["pair_each"]) < 0.1
    assert abs(single - B["ripple_echo_db"]["single"]) < 0.1
    with pytest.raises(ValueError):
        X.ripple_echo_db(0.0)


def test_x10_reads_a_planted_ripple_and_its_echoes_from_periodic_noise():
    # periodic noise through a pass band with a pair of echoes 0.5 ms away: a 2 kHz ripple of 0.05 dB peak to peak
    # (ripple and echoes as [Dunn AN-5 p. 94] relates them; the echo sizes worked out here)
    nz = _sig("noise", level=-20.0, params={"record_s": 1.0})
    p, rate, fs = nz.period, 48000, 192000
    g = p * fs // rate
    r = 10 ** (0.05 / 20.0)
    a = (r - 1) / (r + 1) / 2.0                     # each echo of the pair: 1 + 2a cos(2 pi f tau) peaks at 0.05 dB
    k = np.arange(1, (p + 1) // 2)
    xg = np.zeros(g // 2 + 1, complex)
    xg[k] = np.fft.fft(nz.ideal[:, 0])[k] * (1 + 2 * a * np.cos(2 * np.pi * k * rate / p * 0.5e-3)) * (g / p)
    rec = np.tile(np.fft.irfft(xg, g) * 1e-6, 6)
    grid = GridRecord(fs=fs, left=rec, right=rec.copy(), period=g, periods=6,
                      fit=ClockFit.of(fs, rate, source="unity"), start_t=0.0)
    cap = Capture(fs=fs, left=rec, right=rec, input_range=0, overloaded=False, spec=nz.spec, digest=nz.digest)
    part = Part(name="noise:periodic", spec=nz.spec, sent=nz, capture=cap, grid=grid, split=C.split(grid, nz))
    res = meas.run("spectra.x10_filter", _inp({"noise:periodic": part}))
    _readable(res)
    assert abs(_get(res, "ripple").value - 0.05) < 0.002
    assert abs(_get(res, "ripplePeriod").value - 2000.0) < 20.0
    assert abs(_get(res, "echoTime").value - 0.5) < 0.005
    assert abs(_get(res, "echoPair").value - B["ripple_echo_db"]["pair_each"]) < 0.2
    assert abs(_get(res, "echoSingle").value - B["ripple_echo_db"]["single"]) < 0.2


def test_x10_on_the_simulated_filters_finds_their_edges_and_stop_band():
    nz = _sig("noise", level=-20.0, params={"record_s": 1.0})
    tones = {f"filter:{int(f)}": _sig("sine", freq=f, level=-20.0) for f in (1000.0, 15000.0)}
    got = {}
    for name in ("sharp", "slow"):
        parts = {"noise:periodic": _part("noise:periodic", nz, SimulatedDac(filter=name), fs=192000, periods=8)}
        parts.update({n: _part(n, s, SimulatedDac(filter=name), fs=192000) for n, s in tones.items()})
        res = meas.run("spectra.x10_filter", _inp(parts, settings={"dac": {"doesNotOversample": name == "slow"},
                                                                  "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}}))
        _readable(res)
        got[name] = res
    sharp, slow = got["sharp"], got["slow"]
    # the sharp filter is flat to 0.4535 of the rate (21.77 kHz) and 100 dB down at half the rate (the simulator's
    # own filter, dac.sim.dac [design 13.1])
    assert abs(_get(sharp, "passEdge").value - 21.77) < 0.1
    assert abs(_get(sharp, "atHalfRate").value - 100.0) < 3.0
    assert _get(sharp, "ripple").value < 0.01 and abs(_get(sharp, "passDeviation").value) < 0.01
    st = _get(sharp, "stopAtten:1")
    assert st.value > 80.0 and st.bound == ">"       # the sharp filter's stop band is under the noise's floor
    assert any("analyzer's own input ripple" in n for n in st.notes)
    # the slow filter falls early: its edge for 0.1 dB is where its own response is 0.1 dB down (15.37 kHz), and it is
    # not 100 dB down at half the rate
    lo, hi = 0.2, 0.45
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if 20 * math.log10(abs(response_u("slow", np.array([mid]))[0])) > -X.PASS_EDGE_DEV_DB:
            lo = mid
        else:
            hi = mid
    assert abs(_get(slow, "passEdge").value - lo * 48.0) < 0.05
    assert _get(slow, "atHalfRate").value < 40.0
    assert any(s.role == "reference" and "sin x / x" in s.label for s in slow.series)
    assert not any("sin x / x" in s.label for s in sharp.series)
    assert any(s.role == "reference" and "floor" in s.label for s in sharp.series)
    assert any(s.key.startswith("filter:L:tones") for s in sharp.series)


def test_x10_a_tones_image_counts_toward_the_stop_band_beside_the_noise():
    # the periodic noise through a sharp filter meets its floor in the stop band ("more than" about 85 dB); a stepped
    # tone's image read clearly higher than that bound is a figure, and it sets the least stop-band attenuation
    nz = _sig("noise", level=-20.0, params={"record_s": 1.0})
    parts = {"noise:periodic": _part("noise:periodic", nz, SimulatedDac(filter="sharp"), fs=192000, periods=8)}
    for f in (1000.0, 20000.0):
        parts[f"filter:{int(f)}"] = _part(f"filter:{int(f)}", _sig("sine", freq=f, level=-20.0),
                                          SimulatedDac(filter="slow"), fs=192000)
    res = meas.run("spectra.x10_filter", _inp(parts))
    _readable(res)
    h = np.abs(response_u("slow", np.array([28000.0 / 48000, 1000.0 / 48000])))
    want = -20 * math.log10(h[0] / h[1])               # the 20 kHz tone's image at 28 kHz, re the response at 1 kHz
    for ch in "LR":
        st = _get(res, "stopAtten:1", ch)
        assert st.bound is None and abs(st.value - want) < 0.5, (st.words(), want)
        assert any("28000 Hz, an image of a stepped tone" in n for n in st.notes), st.notes
        assert any("images of the stepped tones" in n for n in st.notes)
    # without the tones the same noise gives only the bound
    alone = meas.run("spectra.x10_filter", _inp({"noise:periodic": parts["noise:periodic"]}))
    assert _get(alone, "stopAtten:1").bound == ">" and _get(alone, "stopAtten:1").value > 80.0


def test_x10_tones_alone_far_from_1_khz_give_no_pass_band_figures_against_1_khz():
    parts = {f"filter:{int(f)}": _part(f"filter:{int(f)}", _sig("sine", freq=f, level=-20.0),
                                       SimulatedDac(filter="slow"), fs=192000) for f in (15000.0, 20000.0)}
    res = meas.run("spectra.x10_filter", _inp(parts))
    _readable(res)
    for key in ("passEdge", "passDeviation", "ripple"):
        r = _get(res, key)
        assert r.is_dash and "third of an octave of 1 kHz" in r.reason, (key, r.words())
    st = _get(res, "stopAtten:1")
    assert not st.is_dash and any("re the tone at 15000 Hz" in n for n in st.notes), st.notes
    assert not any("re the response at 1 kHz" in n for n in st.notes)


# ---- [design 10.2 X1, X2] on a perfect 16-bit dithered path --------------------------------------------------------------

def test_x2_perfect_16_bit_dithered_path_reads_enob_about_15_2_bits(tones16):
    # 15.2 bits: the dithered floor 3.01 - 6.02 N dBFS [Dunn AN-5 p. 109] put through ENOB = (SINAD - 1.76) / 6.02
    # [MT-013 p. 11] gives N - 0.8; derived here and in [design 10.2 X2], not printed in either source
    res = meas.run("spectra.x2_figures", _inp(tones16))
    _readable(res)
    for ch in "LR":
        enob = _get(res, "enob", ch)
        assert abs(enob.value - 15.2) < 0.2, enob.value
        assert any("N − 0.8" in n and "15.2 bits" in n for n in enob.notes)
        assert any("back-off" in n for n in enob.notes)
        # the back-off puts the -60 dB tone on the same footing: its SINAD is 60 dB less, and the noise-limited path
        # reads the same ENOB at either level
        assert abs(_get(res, "sinad:-60", ch).value - (_get(res, "sinad", ch).value - 60.0)) < 0.3
        assert abs(_get(res, "enob:-60", ch).value - enob.value) < 0.05
        assert abs(_get(res, "excessNoise", ch).value) < 1.0         # the ideal floor of 16 bits, near enough
        assert _get(res, "sfdr", ch).bound == ">"                    # a dithered path's largest spur is a bin of noise
    assert res.reading("snrBits") is None                            # bits as dB over 6 only when asked
    asked = meas.run("spectra.x2_figures", _inp(tones16, settings={"dac": {"bitsAsDbOver6": True}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}))
    assert "not ENOB" in _get(asked, "snrBits").label


def test_x2_headline_comes_from_the_highest_level_part_that_reads(tones16):
    # t0 overloaded the analyzer's input: the headline figures come from t1, not a dash from the first part listed
    parts = dict(tones16)
    t0 = parts["t0"]
    parts["t0"] = dataclasses.replace(t0, capture=dataclasses.replace(t0.capture, overloaded=True))
    res = meas.run("spectra.x2_figures", _inp(parts))
    _readable(res)
    for ch in "LR":
        assert _get(res, "sinad:0", ch).is_dash
        for key in ("sinad", "enob", "snr"):
            r = _get(res, key, ch)
            assert not r.is_dash and r.value == _get(res, f"{key}:-1", ch).value, (key, r.words())
            assert any("the part at −1 dB re L1" in n for n in r.notes)
        assert len([r for r in res.readings if r.key == "enob" and r.channel == ch]) == 1
        # one row per level in the views: each level's labels say the level, so no two keys share a label
        labs = [r.label for r in res.readings if r.channel == ch and r.key.startswith("sinad:")]
        assert len(labs) == len(set(labs)) >= 2 and all("re L1" in x for x in labs), labs
        assert "−1 dB re L1" in _get(res, "sinad", ch).label


def test_x2_excess_noise_is_against_the_dithered_floor_even_for_an_undithered_part():
    # [design 10.2 X2]: "the ideal dithered floor for the word length"; an undithered 16-bit path is quieter than it by
    # the ratio of rounding alone (LSB^2/12, uniform quantisation error) to TPDF and rounding (LSB^2/4, [Dunn AN-5
    # p. 109]), 4.77 dB
    sig = _sig("sine", bits=16, freq=997.0, level=-1.0, dither="off")
    res = meas.run("spectra.x2_figures", _inp({"t1": _part("t1", sig, SimulatedDac(), periods=1)}))
    r = _get(res, "excessNoise")
    assert "dithered floor" in r.label
    assert abs(r.value - 10 * math.log10(1 / 3)) < 1.0, r.value
    assert any("undithered" in n for n in r.notes)


def test_ideal_dithered_floor_matches_appendix_b():
    for rate, want in B["dither_silence_16_dbfs"].items():
        assert abs(X.ideal_floor_dbfs(16, True, 20.0, 20000.0, rate) - want) < 0.05
    assert abs(-X.ideal_floor_dbfs(16, True, 0.0, 24000.0, 48000) - B["tpdf_sine_snr_16_db"]) < 0.05
    assert abs(X.enob_bits(B["tpdf_sine_snr_16_db"], 0.0) - (16 - 0.8)) < 0.02


def test_x1_floors_are_labelled_with_their_noise_bandwidth(tones16):
    res = meas.run("spectra.x1_spectra", _inp(tones16))
    _readable(res)
    floor = _get(res, "floor:0")
    assert any("1.5 bins" in n and "not in one bin" in n for n in floor.notes)
    assert abs(res.record["spectra"]["t0"]["L"]["nbwBins"] - B["nbw_bins"]["hann"]) < 1e-3
    views = {s.view for s in res.series}
    assert {"spectrum", "spectrum-near", "spectrum-log", "density"} <= views
    for s in res.series:
        if s.key.endswith(":floor") or s.view == "density":
            assert "noise bandwidth" in s.label and "points" in s.label and "averages" in s.label, s.label
            assert len(s.x) <= X.DISPLAY_CELLS
    dc = [s for s in res.series if s.view == "spectrum-log" and s.kind == "band"]
    assert dc and "spread of DC" in dc[0].label
    near = [s for s in res.series if s.view == "spectrum-near" and s.kind == "stem" and s.channel == "L"]
    assert near and any(abs(x - 1000.0) < 1.0 for x in near[0].x)
    # the -90 dB tone's floor is the 16-bit dither's, the same as the full-level tone's: a floor, not a line
    assert abs(_get(res, "floor:-90").value - floor.value) < 1.0
    # and its level is the 16-bit TPDF density (-93.32 dBFS in 24 kHz [Dunn AN-5 p. 109]) in the window's noise
    # bandwidth (1.5 bins for Hann [Heinzel 2002, C.4, eq. 71]), not in one bin, which would read 1.76 dB lower
    for ch in "LR":
        nbw = res.record["spectra"]["t0"][ch]["nbwHz"]
        want = X.ideal_floor_dbfs(16, True, 0.0, 24000.0, 48000) - 10 * math.log10(24000.0) + 10 * math.log10(nbw)
        assert abs(_get(res, "floor:0", ch).value - want) < 0.2, (ch, _get(res, "floor:0", ch).value, want)


def test_x3_variants_name_their_band_weighting_and_detector(tones16):
    res = meas.run("spectra.x3_variants", _inp(tones16))
    _readable(res)
    reach = _get(res, "thdnReach")
    assert "43.2 kHz" in reach.label and any("real reach" in n for n in reach.notes)
    assert not _get(res, "thdn22k4").is_dash and "22.4 kHz" in _get(res, "thdn22k4").label
    for key, words in (("drA", "A-weighting"), ("drUnweighted", "unweighted"), ("dr468Qp", "468")):
        r = _get(res, key)
        assert not r.is_dash and r.value > 80.0, (key, r.words())
        assert any(words in n for n in r.notes) and any(n.startswith("detector") for n in r.notes)
    # quasi-peak with the 468 weighting [BS.468-4] reads the noise higher than A-weighted RMS
    assert _get(res, "dr468Qp").value < _get(res, "drA").value - 5.0
    # every dynamic range has a standing in words: the quasi-peak one "not judged" (the analyzer's own quasi-peak noise
    # is not characterised), never a reading with no standing beside judged neighbours
    for ch in "LR":
        for key in ("drA", "drUnweighted", "dr468Qp"):
            assert _get(res, key, ch).standing is not None, (key, ch)
        qp = _get(res, "dr468Qp", ch)
        assert qp.standing.word == "not judged", qp
        from app import dacviews as DV
        assert "not judged" in DV.cell(qp), DV.cell(qp)
    assert _get(res, "crosstalkFull").reason == "not measured in this run"
    # [design Appendix B]: a 16-bit dithered signal at 48 kHz, 94.12 dB unweighted; A-weighting white noise takes
    # 2.05 dB off it ([design errata E13])
    for ch in "LR":
        dr = B["dr16"][48000]["unweighted"]
        assert abs(_get(res, "drUnweighted", ch).value - dr) < 0.1, _get(res, "drUnweighted", ch).value
        assert abs(_get(res, "drA", ch).value - (dr - B["white_weighted_db"]["a"])) < 0.1, _get(res, "drA", ch).value


def test_x3_quasi_peak_reads_on_the_thd_runs_own_t60():
    # [design 10.2 X3]: the thd run plays t60 for at least two of the quasi-peak meter's settling times, whatever
    # dac.acquisitionS is: a t60 of
    # that length reads the 468-weighted quasi-peak dynamic range; one read for a short dac.acquisitionS (whole 1 s periods of
    # 997 Hz: 1 s for any acquisitionS up to 1 s) is a dash
    from app import dacsource as DS
    from dac.run import reading_periods
    from qa403 import measure as QM
    for read_s in (0.5, 1.4):
        s = {"dac": {"rate": 48000, "bits": 16, "dither": "Triangular", "acquisitionS": read_s}}
        t60 = next(p for p in DS.plans("thd", s) if p.name == "t60")
        assert t60.seconds >= 2 * QM.QP_SETTLE_S, read_s
        assert next(p for p in DS.plans("thd", s) if p.name == "t20").seconds == read_s
    sig = signals.make(t60.spec)
    got = {}
    for name, secs in (("played", t60.seconds), ("acquisitionS", 0.5)):
        part = _part("t60", sig, SimulatedDac(), periods=reading_periods(secs, sig)[0])
        got[name] = _get(meas.run("spectra.x3_variants", _inp({"t60": part})), "dr468Qp")
    assert not got["played"].is_dash and 75.0 < got["played"].value < 90.0, got["played"].words()
    assert got["acquisitionS"].is_dash and "quasi-peak" in got["acquisitionS"].reason


def _leak(k, k_into_r=None):
    """A leak of k into the left channel from the right, and of k_into_r (default k) into the right from the left."""
    k_r = k if k_into_r is None else k_into_r

    def stage(dac, v, span):
        out = v.copy()
        out[:, 0] += k * v[:, 1]
        out[:, 1] += k_r * v[:, 0]
        return out
    return stage


def test_x3_crosstalk_at_full_level_reads_a_planted_leakage_from_the_xtalk_runs_parts():
    # the xtalk run plays AES17's parts at -20 dB re L1 [AES17 6.5.2] and X3's at full level (xt:<hz>:<ch>:0); a
    # leakage of -80 dB
    # between the channels reads from the full-level ones, and the -20 dB ones never make a second reading
    from app import dacanalyse as DA
    from app import dacsource as DS
    assert "spectra.x3_variants" in DA.PROCEDURES["xtalk"]
    s = {"dac": {"rate": 48000, "bits": 24}, "xtalk": {"pts": "Custom", "list": "1k", "start": 20.0, "stop": 20000.0}}
    plans = DS.plans("xtalk", s, l1_dbfs=-1.0)
    assert {p.name for p in plans} >= {"xt:1000:L", "xt:1000:R", "xt:1000:L:0", "xt:1000:R:0"}
    parts = {}
    for p in plans:
        d = SimulatedDac()
        d.extra_stages.append(_leak(1e-4, 10 ** (-70.0 / 20.0)))     # -80 dB into L, -70 dB into R: unequal
        parts[p.name] = _part(p.name, signals.make(p.spec), d)
    res = meas.run("spectra.x3_variants", _inp(parts, l1_dbfs=-1.0))
    _readable(res)
    labels = set()
    for ch, want in (("L", -80.0), ("R", -70.0)):
        rs = [r for r in res.readings if r.key == "crosstalkFull:1000" and r.channel == ch]
        assert len(rs) == 1 and rs[0].bound is None and abs(rs[0].value - want) < 0.3, [r.words() for r in rs]
        assert any("0 dB re L1" in n for n in rs[0].notes)
        labels.add(rs[0].label)
    # one label on both channels (a row of the views has one), naming no channel: the column says which took it
    assert len(labels) == 1 and not re.search(r"\b[LR]\b", labels.pop()), labels
    low = meas.run("spectra.x3_variants", _inp({n: p for n, p in parts.items() if n.count(":") == 2}, l1_dbfs=-1.0))
    assert "not at full level" in _get(low, "crosstalkFull:1000", "R").reason


def test_x4_carries_the_noise_limited_part_to_full_scale():
    parts = {}
    for db in (0, -20, -40, -60):
        sig = _sig("sine", freq=1000.0, level=float(db))
        parts[f"lvl:{db}"] = _part(f"lvl:{db}", sig, SimulatedDac(noise_v=1e-5, a3=1e-4), fs=48000)
    res = meas.run("spectra.x4_parts", _inp(parts))
    _readable(res)
    # [design 10.2 X4]: noise of -100 dBV in 20 kHz under a 2 V full scale (+6.02 dBV): -106.0 dB, the dynamic
    # range's other face
    assert abs(_get(res, "noiseLimitedFs").value - (-100.0 - 20 * math.log10(2.0))) < 0.5
    for db in (-20, -40, -60):
        assert abs(_get(res, f"residualDbv:{db}").value + 100.0) < 0.5
    assert _get(res, "thdPart:0").value > _get(res, "noisePart:0").value   # at full level the harmonics lead


# ---- [design 10.2 X9, X13]: the wide view and folding --------------------------------------------------------------------

def test_x9_reach_at_192_khz_capture_is_86_4_khz(wide192):
    res = meas.run("spectra.x9_wide", _inp({"wide": wide192}))
    _readable(res)
    r = _get(res, "wideReach")
    assert abs(r.value - 86.4) < 1e-9 and r.words() == "86.4 kHz"
    assert all("90 kHz" not in w for w in [x.words() for x in res.readings] + [n for x in res.readings for n in x.notes])
    img = _get(res, "wideImage")
    assert img.bound is None and -40.0 < img.value < -20.0            # the slow filter leaves 25 kHz's image high
    assert any(s.view == "spectrum" and max(s.x) > 80000 for s in res.series)


def test_x13_marks_folding_candidates_by_the_folding_rate(wide192):
    res = meas.run("spectra.x13_folding", _inp({"wide": wide192}))
    _readable(res)
    assert _get(res, "foldCandidates:wide").value == 9                # every harmonic from the second folds at 44.1 kHz
    r = _get(res, "fold:wide:2")
    assert "candidate" in " ".join(r.notes) and re.search(r"folded to 590\d Hz", r.label)   # 44.1 kHz less 38.2
    over = meas.run("spectra.x13_folding", _inp({"wide": wide192}, settings={"dac": {"foldingRate": 352800},
                                                                             "mainsHz": 50.0,
                                                                                                 "path": {"extL": 0.0, "extR": 0.0}}))
    assert _get(over, "foldCandidates:wide").value == 0               # an 8 x oversampling DAC folds none in reach


# ---- [design 10.2 X11]: impulse and step ---------------------------------------------------------------------------------

def test_x11_peaks_by_oversampling_and_the_folding_label():
    imp = _sig("impulse", params={"record_s": 1.4})
    sq = _sig("square")
    sharp = {"impulse": _part("impulse", imp, SimulatedDac(), fs=192000, periods=4),
             "square": _part("square", sq, SimulatedDac(), fs=192000, periods=20)}
    res = meas.run("spectra.x11_impulse", _inp(sharp))
    _readable(res)
    assert _get(res, "impulsePeak").value >= _get(res, "impulsePeakSamples").value - 1e-9
    # a step of samples through a sharp filter overshoots about 13 % (more than a continuous step's 9 %, the Gibbs
    # overshoot, a textbook figure)
    assert 8.0 < _get(res, "stepOvershoot").value < 16.0
    assert not res.record["foldedNearNyquist"]
    assert any(s.view == "impulse" for s in res.series)
    # the waveform is a fraction of the full-scale peak, never AES17's "FS" (an RMS level only, [AES17 3.12.2] NOTE 2)
    assert {s.y_unit for s in res.series if s.view == "impulse"} == {"fraction of full-scale peak"}
    nos = meas.run("spectra.x11_impulse", _inp({"impulse": _part("impulse", imp, SimulatedDac(filter="none"),
                                                                 fs=192000, periods=4)},
                                               settings={"dac": {"fullScaleV": 2.0}, "mainsHz": 50.0,
                                                                   "path": {"extL": 0.0, "extR": 0.0}}))
    _readable(nos)
    assert any("may be the analyzer's" in n for n in _get(nos, "impulsePeak").notes)
    assert nos.record["foldedNearNyquist"]["impulse"] == ["L", "R"]


# ---- [design 10.2 X16, X17]: pairs and multitones ------------------------------------------------------------------------

def _fourth(b4):
    def stage(dac, v, span):
        pk = dac._peaks()[None, :]
        return v + b4 * pk * (v / pk) ** 4
    return stage


def test_x16_finds_planted_third_and_fourth_order_products():
    hf = _sig("pair", params={"name": "hf"})
    a3, b4 = 1e-3, 3e-4
    d = SimulatedDac(a3=a3)
    d.extra_stages.append(_fourth(b4))
    res = meas.run("spectra.x16_pairs", _inp({"pair:hf": _part("pair:hf", hf, d, fs=192000, periods=2)}))
    _readable(res)
    u = hf.lines[0].amp
    grow = 1.0 + 2.25 * a3 * u * u                                   # the 20 kHz tone itself grows by the cubic term
    want3 = 20 * math.log10(0.75 * a3 * u * u / grow)
    want4 = 20 * math.log10(0.75 * b4 * u ** 3 / grow)
    for ch in "LR":
        for key, f in (("2f1-1f2", 16000.0), ("-1f1+2f2", 22000.0)):
            r = _get(res, f"pairProduct:hf:{key}", ch)
            assert r.bound is None and abs(r.value - want3) < 0.5, (key, r.value, want3)
            assert f"{int(f / 1000)}" in r.label
        r4 = _get(res, "pairProduct:hf:-2f1+2f2", ch)
        assert r4.bound is None and abs(r4.value - want4) < 1.0, (r4.value, want4)
        assert any("outside AES17's" in n for n in r4.notes)
        assert "IEC 60268-2" in _get(res, "iecDiffFreq:hf", ch).label
    # IEC 60268-2's difference-frequency figure (as [Dunn AN-5 pp. 121-123] and [design 10.2 X16]
    # describe it): a planted second-order term's product over the two tones' sum
    a2 = 1e-3
    sec = meas.run("spectra.x16_pairs", _inp({"pair:hf": _part("pair:hf", hf, SimulatedDac(a2=a2), fs=192000,
                                                               periods=2)}))
    u1, u2 = (ln.amp for ln in hf.lines if ln.channel == "L")
    want = 20 * math.log10(a2 * u1 * u2 / (u1 + u2))
    for ch in "LR":
        r = _get(sec, "iecDiffFreq:hf", ch)
        assert r.bound is None and abs(r.value - want) < 0.5, (r.words(), want)
    clean = meas.run("spectra.x16_pairs", _inp({"pair:hf": _part("pair:hf", hf, SimulatedDac(a3=a3), fs=192000,
                                                                 periods=2)}))
    assert _get(clean, "pairProduct:hf:-2f1+2f2").bound == "<"          # not there without the fourth-order term


def test_x17_multitone_residue_rises_with_distortion():
    mt = _sig("multitone", params={"record_s": 1.0})
    got = {}
    for name, a3 in (("clean", 0.0), ("bent", 1e-3)):
        res = meas.run("spectra.x17_multitone", _inp({"multitone": _part("multitone", mt, SimulatedDac(a3=a3),
                                                                         periods=2, noise_dbv=-140.0)}))
        _readable(res)
        got[name] = _get(res, "multitoneResidue").value
    assert got["bent"] > got["clean"] + 15.0
    assert "notched noise" in _get(res, "notchDepth").reason


def test_x17_notch_depth_of_notched_noise_falls_with_distortion():
    # the signal library makes no notched noise yet: the library's periodic noise with 4 to 5 kHz taken out, by hand
    nz = _sig("noise", level=-20.0, params={"record_s": 1.0})
    spec_ = np.fft.rfft(nz.ideal[:, 0])
    f = np.arange(len(spec_)) * 48000.0 / nz.period
    spec_[(f > 4000.0) & (f < 5000.0)] = 0.0
    ideal = np.repeat(np.fft.irfft(spec_, nz.period)[:, None], 2, axis=1)
    sig = dataclasses.replace(nz, ideal=ideal, codes=np.round(ideal).astype(np.int32))
    got = {}
    for name, a in (("clean", 0.0), ("bent", 1e-2)):
        part = _part("noise:notched", sig, SimulatedDac(a2=a, a3=a), periods=8)
        res = meas.run("spectra.x17_multitone", _inp({"noise:notched": part}))
        _readable(res)
        r = _get(res, "notchDepth:noise:notched")
        assert any(re.search(r"the notch from 40\d\d Hz to 49\d\d Hz", n) for n in r.notes), r.notes
        got[name] = r.value
    assert got["clean"] > 80.0 and got["clean"] > got["bent"] + 20.0, got


# ---- [design 10.2 X25]: compression against frequency --------------------------------------------------------------------

def test_x25_reads_a_planted_compression_near_full_scale_and_marks_images():
    planted = lambda dbfs: -0.5 if dbfs > -3.0 else 0.0                # 0.5 dB short near full scale only
    got = {}
    for name, ge in (("planted", planted), ("clean", None)):
        parts = {}
        for hz in (1000.0, 19000.0):
            for fam, lv in (("sweep0", 0.0), ("sweep20", -20.0)):
                sig = _sig("sine", freq=hz, level=lv)
                parts[f"{fam}:{int(hz)}"] = _part(f"{fam}:{int(hz)}", sig, SimulatedDac(gain_error_db=ge,
                                                                                         filter="slow"))
        res = meas.run("spectra.x25_compression", _inp(parts))
        _readable(res)
        got[name] = res
    for ch in "LR":
        for hz in (1000, 19000):
            assert abs(_get(got["planted"], f"compression:{hz}", ch).value + 0.5) < 0.05
            assert abs(_get(got["clean"], f"compression:{hz}", ch).value) < 0.02
        assert abs(_get(got["planted"], "compression", ch).value + 0.5) < 0.05
    # through the slow filter the 19 kHz tone's image (29 kHz) is barely attenuated: it is in the wide THD+N, marked
    r = _get(got["clean"], "thdnWide0:19000")
    assert any("image not yet attenuated" in n for n in r.notes)
    assert 19000.0 in [round(x) for x in got["clean"].record["imagesMarked"]["L"]] or \
        any(abs(x - 19000.0) < 5 for x in got["clean"].record["imagesMarked"]["L"])
    assert not any("image not yet" in n for n in _get(got["clean"], "thdnWide0:1000").notes)


# ---- every procedure through dac.meas.run ---------------------------------------------------------------------------------

def test_every_procedure_runs_through_meas_run_with_nothing_measured():
    for name in X.PROCEDURES:
        res = meas.run(f"spectra.{name}", _inp({}))
        _readable(res)
        assert res.procedure == f"spectra.{name}"
        assert all(r.is_dash and "not measured in this run" in r.reason for r in res.readings), name


def test_every_procedure_reads_its_parts_readably(tones16, wide192):
    parts = dict(tones16)
    parts["wide"] = wide192
    parts["lvl:0"] = tones16["t0"]
    parts["lin:-20"] = _part("lin:-20", _sig("sine", freq=1000.0, level=-20.0), SimulatedDac(), fs=48000)
    parts["lin:-5"] = _part("lin:-5", _sig("sine", freq=1000.0, level=-5.0), SimulatedDac(), fs=48000)
    parts["noise:periodic"] = _part("noise:periodic", _sig("noise", level=-20.0, params={"record_s": 1.0}),
                                    SimulatedDac(), fs=96000, periods=4)
    parts["filter:1000"] = _part("filter:1000", _sig("sine", freq=1000.0, level=-20.0), SimulatedDac())
    parts["impulse"] = _part("impulse", _sig("impulse", params={"record_s": 1.4}), SimulatedDac(), periods=2)
    parts["peaks:4"] = _part("peaks:4", _sig("peaks-between", params={"divisor": 4}), SimulatedDac(), periods=400)
    parts["peaks:ref"] = _part("peaks:ref", _sig("peaks-between", level=0.0, params={"divisor": 4}), SimulatedDac(),
                               periods=400)
    parts["pair:mod"] = _part("pair:mod", _sig("pair", params={"name": "mod"}), SimulatedDac(a2=1e-4))
    parts["multitone"] = _part("multitone", _sig("multitone", params={"record_s": 1.0}), SimulatedDac(), periods=2)
    parts["sweep0:1000"] = tones16["t0"]
    parts["sweep20:1000"] = parts["filter:1000"]
    for name in X.PROCEDURES:
        res = meas.run(f"spectra.{name}", _inp(parts, l1_dbfs=0.0))
        _readable(res)
        assert any(not r.is_dash for r in res.readings), name
        assert res.record.get("parts") is not None and res.record.get("named") == "", name
        assert all(not s.label.startswith("AES17") for s in res.series)


def test_the_line_seen_rule_is_one_constant():
    # [design 11.2]: X1 to X25 and AES17's procedures call a line seen by the same rule, held in dac.meas.aes17
    from dac.meas import aes17 as A
    from dac.meas import spectra as SP
    assert SP.LINE_SEEN_OVER_NOISE_DB is A.LINE_SEEN_OVER_NOISE_DB and SP.FLOOR_MEET_DB == A.LINE_SEEN_OVER_NOISE_DB


# ---- faults an end-to-end run over every rate can show: tone images, peaks, pilots, bounds, bands ------------------------
# Each test plants the case and holds the module to the design's rule for it.

RATES = (44100, 48000, 88200, 96000, 176400, 192000)     # the DAC rates a 192 kHz capture serves [design 12.2, 7.1]
REACH_192K = 0.45 * 192000                                # dac.filters.highpass_top at 192 kHz: 86.4 kHz [design 2.3]


def _pair_tones(name, rate):
    sig = _sig("pair", rate=rate, params={"name": name})
    ts = sorted({ln.freq for ln in sig.lines if ln.role == "tone" and ln.channel == "L"})
    return ts[0], ts[-1], sig


def test_f1_products_on_a_tones_image_are_found_by_arithmetic_for_every_pair_and_rate():
    # [design 10.2 X16, 8.3; design errata E15]: a product m f1 + n f2 on j rate +- f1 or f2 can't be told from the
    # filter's image. Every pair of [design 5.3] at
    # every rate, by arithmetic independent of the module: exactly the hf pair's 1f1+3f2 and 2f1+2f2 and the
    # 19-20k pair's 3f1+1f2, at 48 and 96 kHz (2 x 48k - 18k = 78 kHz, 2 x 48k - 20k = 76 kHz, 96k - 19k = 77 kHz)
    from dac.signals import AES17_PAIRS
    tol = 1.0                                             # Hz: under one bin of any record the pairs are read on
    found = {}
    for name in AES17_PAIRS:
        for rate in RATES:
            f1, f2, _ = _pair_tones(name, rate)
            images = X._tone_images((f1, f2), rate, REACH_192K + 100.0)
            for o, m, n, f in X._products(f1, f2, REACH_192K):
                truth = any(abs(f - (j * rate + s * t)) <= tol for t in (f1, f2) for j in range(1, 5) for s in (-1, 1))
                assert (X._image_at(f, images, tol) is not None) == truth, (name, rate, m, n, f)
                if truth:
                    found.setdefault((name, rate), set()).add((m, n))
    assert found == {("hf", 48000): {(1, 3), (2, 2)}, ("hf", 96000): {(1, 3), (2, 2)},
                     ("19-20k", 48000): {(3, 1)}, ("19-20k", 96000): {(3, 1)}}, found


@pytest.mark.parametrize("rate", (48000, 96000))
def test_f1_a_clean_dac_sums_no_tone_image_as_a_product(rate):
    # on a distortion-free DAC 1f1+3f2 and 2f1+2f2 read -100 dB (the sharp filter's stop band); summed, they would
    # give -97 dB. They are the 18 and 20 kHz tones' images: left out, said so, and nothing is summed
    # [design errata E15]
    _, _, hf = _pair_tones("hf", rate)
    res = meas.run("spectra.x16_pairs", _inp({"pair:hf": _part("pair:hf", hf, SimulatedDac(), fs=192000, periods=2)}))
    _readable(res)
    for ch in "LR":
        for key, img in (("1f1+3f2", "18 kHz"), ("2f1+2f2", "20 kHz")):
            r = _get(res, f"pairProduct:hf:{key}", ch)
            assert r.is_dash and "image of the tone" in r.reason and img in r.reason, r.words()
        total = _get(res, "pairProducts:hf", ch)
        # [design 10.2 X16, 11.2]: no product stands over the noise, so the pair's figure is a "<" bound (not a dash,
        # not a figure)
        # at the RMS sum of the products' own bounds; the two on the tones' images are in neither
        prods = [r for r in res.readings if r.channel == ch and r.key.startswith("pairProduct:hf:")]
        bounds = [r for r in prods if not r.is_dash]
        assert bounds and all(r.bound == "<" for r in bounds), [r.words() for r in prods]
        want = 10 * math.log10(sum(10 ** (r.value / 10) for r in bounds))
        assert total.bound == "<" and abs(total.value - want) < 1e-9, (total.words(), want)
        assert len([r for r in prods if r.is_dash]) == 2
        assert any(f"RMS sum of the {len(bounds)} products' own bounds" in n for n in total.notes), total.notes
        assert any("left out" in n and "f1 + 3f2 at 78 kHz" in n and "2f1 + 2f2 at 76 kHz" in n for n in total.notes), \
            total.notes
        assert {x["product"] for x in res.record["onImages"]["hf"][ch]} == {"f1 + 3f2", "2f1 + 2f2"}
        # the products clear of the images are still bounds under the noise, as before
        assert _get(res, "pairProduct:hf:-2f1+2f2", ch).bound == "<"
    assert all(not (1 <= x < 90000 and abs(x - 78000) < 5) for s in res.series for x in s.x)


def _peaks_parts(dac_fn, rate=48000, fs=192000, divisors=(4, 6, 8), seconds=None, ref_dac_fn=None):
    """Each form and its lower copy 3.01 dB down ([design Appendix B]'s peak, 20 log10(1/cos(pi/d)), less 3.01 dB), read
    for 4000 periods or for about seconds; the lower copy on ref_dac_fn's DAC when given."""
    parts = {}
    for d in divisors:
        form = _sig("peaks-between", rate=rate, params={"divisor": d})
        over = 20 * math.log10(1 / math.cos(math.pi / d))
        ref = _sig("peaks-between", rate=rate, level=over - 20 * math.log10(math.sqrt(2)), params={"divisor": d})
        n = 4000 if seconds is None else max(200, int(round(seconds * rate / form.period)))
        parts[f"peaks:{d}"] = _part(f"peaks:{d}", form, dac_fn(), fs=fs, periods=n)
        parts[f"peaks:ref:{d}"] = _part(f"peaks:ref:{d}", ref, (ref_dac_fn or dac_fn)(), fs=fs, periods=n)
    return parts


@pytest.mark.parametrize("rate", RATES)
def test_f2_a_linear_dac_with_a_100_db_stop_band_gives_a_bound_for_the_products(rate):
    # on a DAC with no distortion (44.1 to 96 kHz) the lines at odd multiples of a d-th of the rate read -95 to
    # -100 dBc: they are the tone's own images, the filter's 100 dB stop band. They are readings of their own, named
    # so, and the products are the change from the lower copy [design errata E14]: a "<" bound at every rate. At
    # 176.4 and 192 kHz a quarter-rate tone has no odd multiple within the 86.4 kHz reach: a dash saying so
    res = meas.run("spectra.x12_peaks", _inp(_peaks_parts(SimulatedDac, rate=rate, seconds=0.08)))
    _readable(res)
    for ch in "LR":
        for d in (4, 6, 8):
            f0 = rate / d
            p = _get(res, f"peaksProducts:{d}", ch)
            assert res.record["peaks"][ch][str(d)]["clips"] is False, (rate, d)
            if 3 * f0 > REACH_192K:
                assert p.is_dash and "no odd multiple of the tone lies within the capture's reach" in p.reason, \
                    (rate, d, p.words())
                continue
            assert p.bound == "<" and p.value < -120.0, (rate, d, p.words())
            h = d - 1                                  # the first image, rate - rate/d
            if h * f0 <= REACH_192K:
                line = _get(res, f"peaksLine:{d}:{h}", ch)
                assert line.bound is None and -102.0 < line.value < -97.0, (rate, d, line.words())
                assert any("the tone's own image falls here" in n for n in line.notes), line.notes
        if rate == 48000:
            assert any("harmonic 3" in n for n in _get(res, "peaksLine:8:3", ch).notes)
    assert "no clipping seen" in res.summary


@pytest.mark.parametrize("rate", (44100, 96000))
def test_f2_ordinary_distortion_is_a_product_figure_but_not_clipping(rate):
    # a smooth cubic term (third harmonic near -106 dBc, no clip at all) does not scale with the tone either (it grows
    # by the ratio cubed), so its change stands over the noise and must not be called "clips between samples". The
    # change is still the figure; clipping is called only beyond what a third-order law gives the same lines (the
    # program's own rule [design 10.2 X12; design errata E14])
    res = meas.run("spectra.x12_peaks", _inp(_peaks_parts(lambda: SimulatedDac(a3=1e-5), rate=rate, seconds=0.08)))
    _readable(res)
    for ch in "LR":
        for d in (4, 6, 8):
            v = res.record["peaks"][ch][str(d)]
            p = _get(res, f"peaksProducts:{d}", ch)
            assert p.bound is None and -125.0 < p.value < -105.0, (rate, d, p.words())
            assert v["clips"] is False and v["productsSeen"] is True and v["productsClipping"] is False, (rate, d, v)
            assert "ordinary distortion" in v["words"], v["words"]
            assert any("not called clipping" in n for n in p.notes), p.notes
    assert "no clipping seen" in res.summary and "clipping seen (" not in res.summary


def test_f2_a_flat_gain_step_between_the_copies_still_cancels_the_images():
    # two copies read with a 0.05 dB flat gain difference (as two ranges may differ) would leave the -100 dBc images
    # times that error (-140 dBc), which must not be called clipping. The lower copy is scaled by the tone's own ratio
    # as read, so a flat step cancels with the images [design errata E14]
    step = 10 ** (0.05 / 20)
    res = meas.run("spectra.x12_peaks", _inp(_peaks_parts(SimulatedDac, seconds=0.25, divisors=(4, 6),
                                                          ref_dac_fn=lambda: SimulatedDac(full_scale_v=2.0 * step))))
    _readable(res)
    for ch in "LR":
        for d in (4, 6):
            assert abs(_get(res, f"peaksCompression:{d}", ch).value + 0.05) < 0.01   # the step is in the shortfall
            p = _get(res, f"peaksProducts:{d}", ch)
            assert p.bound == "<" and p.value < -135.0, (d, p.words())
            assert res.record["peaks"][ch][str(d)]["clips"] is False


def test_f2_the_codes_own_change_counts_a_line_above_half_the_rate_at_its_size_as_read():
    # the codes' change at bin 3 of the eighth-rate forms (-140 dBc, worked out here from the codes alone), counted at
    # full scale with no filter on each of 18, 30, 66 and 78 kHz (three of them in the 100 dB stop band), would put the
    # bound at -124 dBc. Each line above half the rate counts it at the size the line was read at
    rate, d = 48000, 8
    parts = _peaks_parts(SimulatedDac, rate=rate, seconds=0.25, divisors=(d,))
    form, ref = parts[f"peaks:{d}"].sent, parts[f"peaks:ref:{d}"].sent
    cf, cr = (np.fft.rfft(s.codes[:, 0].astype(float)) for s in (form, ref))
    change3 = 20 * math.log10(abs(cf[3] - cf[1] / cr[1] * cr[3]) / abs(cf[1]))
    assert -145.0 < change3 < -135.0, change3
    res = meas.run("spectra.x12_peaks", _inp(parts))
    p = _get(res, f"peaksProducts:{d}")
    assert p.bound == "<" and p.value < -127.0, p.words()
    p_l = parts[f"peaks:{d}"]
    tone, rtone = X._tone(p_l, "L"), X._tone(parts[f"peaks:ref:{d}"], "L")
    chg = X._change_products(p_l, parts[f"peaks:ref:{d}"], "L", tone, rtone)
    own_dbc = 10 * math.log10(chg.own / (0.5 * tone.amp_v ** 2))
    assert change3 - 0.5 < own_dbc < change3 + 2.0, (own_dbc, change3)       # once in band, the rest under it


def _soft_clip(knee_db, soft):
    """A soft clip above full scale as a simulator stage (the hook dac.sim.faults uses): above the knee (dB over the
    full-scale peak) the waveform bends as knee + soft tanh(excess / soft), soft a share of the knee. Like the
    simulator's saturating interpolator it acts on the waveform raised to a fine grid and band-limits what it changes,
    so the products don't fold (headroom_db is set far out of reach only for the context it gives the span)."""
    from dac.sim import dac as SD

    def law(v, lim):
        a = np.abs(v)
        k = soft * lim
        return np.where(a > lim, np.sign(v) * (lim + k * np.tanh((a - lim) / k)), v)

    def stage(dac, v, span):
        lim = dac._peaks() * 10.0 ** (knee_db / 20.0)
        r = max(1, int(math.ceil(SD.CLIP_FINE_HZ / span.fs)))
        h = SD._clip_kernel(r)
        out = v.copy()
        for c in range(v.shape[1]):
            up = np.zeros(len(v) * r)
            up[::r] = v[:, c]
            fine = SD._conv_same(up, h)
            change = law(fine, lim[c]) - fine
            if change.any():
                out[:, c] += SD._conv_same(change, h / h.sum())[::r]
        return out
    return stage, law


def test_f2_a_planted_soft_clip_above_full_scale_gives_its_products():
    knee_db, soft = 1.0, 0.3
    stage, law = _soft_clip(knee_db, soft)

    def dac():
        d = SimulatedDac(headroom_db=20.0)
        d.extra_stages.append(stage)
        return d
    res = meas.run("spectra.x12_peaks", _inp(_peaks_parts(dac, divisors=(4,))))
    _readable(res)
    # the planted products, computed here by FFT of the clip law: the soft clip's odd harmonics of the 12 kHz tone,
    # whose peak is 3.01 dB over full scale,
    # at 36, 60 and 84 kHz (the reach), re the clipped tone; the lower copy peaks at full scale, under the knee
    th = 2 * np.pi * np.arange(8192) / 8192
    y = law(10 ** (B["peaks_between_db"][4] / 20) * np.cos(th), 10 ** (knee_db / 20))
    c = 2 * np.fft.rfft(y)[:8] / len(y)
    planted = 10 * math.log10(sum(abs(c[h]) ** 2 for h in (3, 5, 7)) / abs(c[1]) ** 2)
    assert -80.0 < planted < -30.0
    for ch in "LR":
        p = _get(res, "peaksProducts:4", ch)
        assert p.bound is None and abs(p.value - planted) < 0.5, (p.words(), planted)
        assert res.record["peaks"][ch]["4"]["clips"] is True
        assert res.record["peaks"][ch]["4"]["productsClipping"] is True
        assert "products at odd multiples" in res.record["peaks"][ch]["4"]["words"]
    assert "clipping seen" in res.summary


def _mls_between_pilots(rate, read_s, fs):
    """Pilot, the full-scale headroom sequence, pilot, laid out as dac.run lays them [design 8.5], through a DAC with no
    headroom limit, captured from before the first pilot."""
    from dac import run as RUN
    from dac import thresholds as T
    sig = _sig("headroom-mls", rate=rate, params={"fraction": 1.0})
    pil = _sig("pilot", rate=rate)
    n_p, guard = int(round(T.PILOT_S * rate)), int(math.ceil(RUN.PILOT_GUARD_S * rate))
    _, rs = RUN.reading_periods(read_s, sig)
    n_sig = 2 * guard + int(math.ceil(rs * rate)) + 4
    codes = np.concatenate([RUN._faded(pil.frames(0, n_p), rate), sig.frames(0, n_sig),
                            RUN._faded(pil.frames(n_p, n_p), rate)])
    d = SimulatedDac(noise_v=1e-6)
    t0 = 0.1
    d.play(rate=rate, bits=24, frames=RUN._array_frames(codes), lines=[], start_s=t0, length=len(codes))
    left, right = capture(d, fs, 0.0, int((len(codes) / rate + 0.3) * fs))
    return left, right, float(pil.lines[0].freq), (t0, t0 + n_p / rate), (t0 + (n_p + n_sig) / rate,
                                                                          t0 + (2 * n_p + n_sig) / rate)


@pytest.mark.parametrize("read_s", (0.25, 1.4))
def test_f3_both_pilots_are_found_round_the_full_scale_sequence_at_every_rate(read_s):
    # the case: the full-scale sequence has as much power within the pilot's 10 ms envelope blocks as the -20 dBFS
    # pilot itself; were the pilots not found, the part would be timed by the session's clock and placed by
    # correlation 0.22 s before the signal, its averaged period holding the pilot's tail, and read as a false clip
    from dac import run as RUN
    fs = 48000                                            # the pilots' envelope is the same at any capture rate
    # every rate on the short reading; the long one (whose wider blocks take the second pass) at the slowest, a middle
    # and the fastest rate, to keep the file quick
    for rate in (RATES if read_s < 1.0 else (44100, 96000, 192000)):
        left, right, hz, first, last = _mls_between_pilots(rate, read_s, fs)
        (a0, a1), (b0, b1) = RUN._pilot_spans(left, right, fs, hz)
        assert first[0] <= a0 / fs < a1 / fs <= first[1], (rate, a0 / fs, a1 / fs, first)
        assert last[0] <= b0 / fs < b1 / fs <= last[1], (rate, b0 / fs, b1 / fs, last)
        assert (a1 - a0) / fs > 0.7 and (b1 - b0) / fs > 0.7, rate


def test_f3_a_sequence_whose_periods_disagree_is_a_dash_not_a_clip():
    # a grid that holds something besides the repeated signal (here the first 30 % of one period replaced by what
    # played before it) departs from the half-level copy by far more than 1 % of its peak. The module refuses the
    # waveform, naming the part, and draws no verdict
    rate = 48000
    parts = {f"headroom:mls:{f}": _part(f"headroom:mls:{f}", _sig("headroom-mls", rate=rate, params={"fraction": f}),
                                        SimulatedDac(), periods=2) for f in (0.5, 1)}
    inp = _inp(parts, settings={"dac": {"fullScaleV": 2.0}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}})
    good = _get(meas.run("spectra.x12_peaks", inp), "headroomClip:mls")
    assert good.bound == ">" and good.value > 6.0, good.words()
    g = parts["headroom:mls:1"].grid
    cut = int(0.3 * g.period)
    g.left[:cut] = 0.05 * np.sin(2 * np.pi * 997.0 * np.arange(cut) / g.fs)      # a pilot's tail at -20 dBFS
    res = meas.run("spectra.x12_peaks", inp)
    _readable(res)
    r = _get(res, "headroomClip:mls", "L")
    assert r.is_dash and "headroom:mls:1" in r.reason and "periods disagree" in r.reason, r.words()
    assert "L" not in res.record["headroom"].get("mls", {})
    assert _get(res, "headroomClip:mls", "R").bound == ">"                           # the other channel is untouched


def test_f3_the_headroom_sequence_between_pilots_through_dac_run_reads_no_clip_at_44_1_khz(tmp_path):
    # end to end in the dac package: the runner plays each fraction between two pilots (as the oob plan asks), the
    # pilots time both, and a DAC with no headroom limit reads a bound, not "clips at +1.6 dB FS peak"
    from dac import run as RUN
    from dac.sink.base import Device, OpenRequest
    from dac.sink.simulated import SimulatedSink
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    rate, fs = 44100, 48000
    fake = FakeAnalyzer(seed=5)
    qa = QA403(fake, sample_rate=fs, settle_s=0.1, relock_s=0.0)
    qa.connect()
    dac = SimulatedDac(name="Test DAC", ppm=5.0, noise_v=1e-6)
    dev = Device(id="sim-x12", name="Test DAC", transport="usb", channels=2, rates=RATES, formats=("int16", "int24"),
                 volume=False, mute=False)
    sink = SimulatedSink([(dev, dac)], tmp_path / "sink", guard=False, now=lambda: float(fake.source_time_s))
    sink.on_open = lambda d, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest("sim-x12", rate, 24))
    try:
        runner = RUN.Runner(qa, stream)
        parts = {}
        for f in (0.5, 1):
            name = f"headroom:mls:{f}"
            parts[name] = runner.part(RUN.Plan(name, spec("headroom-mls", rate, params={"fraction": f}), seconds=0.25,
                                               ranges="one", pilots=True))
            assert parts[name].capture.meta["analysis"]["fit"] == "pilots", parts[name].capture.meta["analysis"]
    finally:
        stream.close()
    assert fake.voiced_with_source == 0
    res = meas.run("spectra.x12_peaks", _inp(parts, settings={"dac": {"fullScaleV": 2.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}))
    _readable(res)
    for ch in "LR":
        r = _get(res, "headroomClip:mls", ch)
        assert r.bound == ">" and r.value > 6.0, r.words()
        assert res.record["headroom"]["mls"][ch]["clips"] is False


def test_f9_a_harmonic_sum_under_the_noise_in_its_bins_is_a_bound():
    # at -80 dB re L1 a DAC with no harmonics has only noise in the harmonics' bins (it would read -75.9 dB as a
    # figure): a "<" bound there [design 11.2], and still a figure where the harmonics stand clear (a3 at full level)
    parts = {f"lvl:{db}": _part(f"lvl:{db}", _sig("sine", freq=1000.0, level=float(db)),
                                SimulatedDac(noise_v=1e-6, seed=i + 1), fs=48000)
             for i, db in enumerate((0, -40, -80))}
    res = meas.run("spectra.x4_parts", _inp(parts))
    _readable(res)
    for ch in "LR":
        for db in (0, -40, -80):
            r = _get(res, f"thdPart:{db}", ch)
            assert r.bound == "<" and any("a bound" in n for n in r.notes), (db, r.words())
        assert _get(res, "thdnInParts:-80", ch).bound is None          # the THD+N itself is a reading
    dist = meas.run("spectra.x4_parts", _inp({"lvl:0": _part("lvl:0", _sig("sine", freq=1000.0, level=0.0),
                                                             SimulatedDac(noise_v=1e-6, a3=1e-4), fs=48000)}))
    r = _get(dist, "thdPart:0")
    assert r.bound is None and r.value > -100.0, r.words()


def test_f10_the_quarter_rate_tone_above_20_khz_says_so_at_every_rate():
    # peaksThdn:4 at 88.2 and 96 kHz: the tone (22.05 or 24 kHz) lies above the 20 kHz band the THD+N is taken in, and
    # the dash says that, not "the residual is empty"
    for rate in RATES:
        res = meas.run("spectra.x12_peaks", _inp({"peaks:4": _part("peaks:4", _sig("peaks-between", rate=rate,
                                                                                      params={"divisor": 4}),
                                                                     SimulatedDac(), fs=192000, periods=400)}))
        _readable(res)
        r = _get(res, "peaksThdn:4")
        if rate / 4 <= 20000.0:
            assert r.bound is None and not r.is_dash and r.value < -90.0, (rate, r.words())
        else:
            assert r.is_dash and "lies above the band" in r.reason and "20 kHz" in r.reason, (rate, r.words())
            assert "empty" not in r.reason


def test_x25_an_image_under_the_noise_is_a_bound_not_a_dash():
    # the same class in X25: an image of the full-scale tone that does not stand over the noise in its bin is a "<"
    # bound [design 11.2], not a dash ("under the noise in its bin")
    t0 = _part("sweep0:1000", _sig("sine", freq=1000.0, level=0.0), SimulatedDac(), fs=192000, noise_dbv=-40.0)
    t20 = _part("sweep20:1000", _sig("sine", freq=1000.0, level=-20.0), SimulatedDac(), fs=192000, noise_dbv=-40.0)
    res = meas.run("spectra.x25_compression", _inp({"sweep0:1000": t0, "sweep20:1000": t20}))
    _readable(res)
    r = _get(res, "image0:1000")
    assert r.bound == "<" and any("47000 Hz" in n for n in r.notes), r.words()


def test_x25_names_every_image_in_the_wide_band_not_only_the_rate_less_the_tone():
    # X25's wide-band THD+N names every image it holds, not only the one at the rate less the tone: for 8 kHz at
    # 48 kHz on a slow filter the image at 56 kHz (the rate plus the tone) is in the 20 Hz to 86.4 kHz band too and
    # weighs as much
    t0 = _part("sweep0:8000", _sig("sine", freq=8000.0, level=0.0), SimulatedDac(filter="slow"), fs=192000)
    res = meas.run("spectra.x25_compression", _inp({"sweep0:8000": t0}))
    _readable(res)
    for ch in "LR":
        notes = _get(res, "thdnWide0:8000", ch).notes
        assert any("an image not yet attenuated (40000 Hz" in n for n in notes), notes        # as before
        assert any("the tone's image at 56 kHz" in n for n in notes), notes
        assert not any("the tone's image at 40 kHz" in n for n in notes), notes               # named once
        assert _get(res, "image0:8000", ch).bound is None                                    # the reading as it was


def test_x3_thdn_to_the_reach_names_the_tones_images_it_holds():
    # the same class in X3: THD+N to the capture's reach holds the tone's own images (47 and 49 kHz for 1 kHz at
    # 48 kHz), which a slow filter leaves strong; they read as distortion there, so the figure names them (X25's mark)
    t1 = _part("t1", _sig("sine", freq=1000.0, level=-1.0), SimulatedDac(filter="slow"), fs=192000)
    res = meas.run("spectra.x3_variants", _inp({"t1": t1}))
    _readable(res)
    r = _get(res, "thdnReach")
    assert any("the tone's image at 47 kHz" in n and "not distortion" in n for n in r.notes), r.notes
    assert not any("image" in n for n in _get(res, "thdnNarrow").notes)      # none within 20 kHz


# ---- the kept bins: the same set as the split [design 8.3, 5.1] ----------------------------------------------------------

def _averaged_part(sig, mains_hz, fs=96000, periods=2):
    """A part split by period average with the project's mains, as dac.run.analyse_part splits it (capture meta
    "mainsHz" and split's mains=)."""
    dac = SimulatedDac()
    rate = sig.spec.rate
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int(math.ceil(periods * sig.period / rate * fs * 1.001)) + 1024
    left, right = capture(dac, fs, T0, n, analyzer_noise_dbv=-116.0)
    cap = Capture(fs=fs, left=left, right=right, input_range=0, overloaded=False, spec=sig.spec, digest=sig.digest,
                  meta={"mainsHz": mains_hz})
    g = RS.to_grid(cap, ClockFit.of(fs, rate, a0=T0, source="unity"), sig.period, rate, periods=periods, kind="pcm")
    split = C.split(g, sig, method="period-average", mains=(float(mains_hz),))
    return Part(name="t", spec=sig.spec, sent=sig, capture=cap, grid=g, split=split)


def _given_back(part, ch):
    """The bins of the period the split really gave back to the remainder: those its coherent period holds nothing
    in while the plain period average does."""
    g = int(part.grid.period)
    x = np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)
    plain = np.abs(np.fft.rfft(C.period_average(x, g)))
    coh = np.abs(np.fft.rfft(part.split.coherent[ch][:g]))
    return set(np.nonzero((coh < 1e-9 * plain.max()) & (plain > 1e-9 * plain.max()))[0].tolist())


def test_kept_bins_are_the_bins_the_split_gave_back_with_its_own_mains_and_kept_lines():
    # a 100 Hz tone, on the second multiple of 50 Hz mains: the split keeps its bin coherent (signal_bins), so the
    # bins spectra reports as given back must leave it out too; and with the project's mains at 50 Hz the split gave
    # nothing back near 60 Hz's multiples, so neither may the report
    sig = _sig("sine", freq=100.0, level=-20.0)
    part = _averaged_part(sig, 50.0)
    f0 = sig.lines[0].freq
    g, fs = int(part.grid.period), int(part.grid.fs)
    tone_bin = int(round(f0 * g / fs))
    for ch in "LR":
        kept = set(X.kept_bins(part, ch).tolist())
        assert kept == _given_back(part, ch), (sorted(kept), sorted(_given_back(part, ch)))
        assert tone_bin not in kept and {tone_bin - 1, tone_bin + 1} <= kept     # the hum beside it was given back
        sixty = {int(round(60.0 * h * g / fs)) for h in range(1, 6)}
        assert not sixty & kept, sorted(sixty & kept)
    assert set(X.kept_bins(part).tolist()) == set(X.kept_bins(part, "L").tolist()) | set(X.kept_bins(part, "R").tolist())
    # the readings take the whole average where the split gave bins back, and say so
    assert X._split(part) is not part.split and X._kept_note(part)


def test_x10_leaves_out_the_bins_the_split_gave_back_and_only_those():
    # periodic noise of about 10 Hz bins read for six periods at a 96 kHz capture whose project mains is 50 Hz: the
    # record is shorter than the one the period was made clear for, so the split gave the 50 Hz family's bins back.
    # Hum planted on the bin by 100 Hz (locked to the period, so it survives the average): the response leaves out
    # exactly the bins kept_bins gives back, keeps 60 Hz's multiples (the split gave nothing back there), and the hum
    # does not show in h
    nz = _sig("noise", level=-20.0, params={"record_s": 4.0, "near_frames": 4800})
    rate, fs, periods = 48000, 96000, 6
    dac = SimulatedDac()
    dac.play(rate=rate, bits=nz.spec.bits, frames=nz.frames, lines=lines_of(nz), start_s=0.0)
    n = int(math.ceil(periods * nz.period / rate * fs * 1.001)) + 1024
    left, right = capture(dac, fs, T0, n, analyzer_noise_dbv=-116.0)
    step = rate / nz.period
    hum_hz = round(100.0 / step) * step
    hum = 3e-2 * np.cos(2 * math.pi * hum_hz * (T0 + np.arange(n) / fs))
    cap = Capture(fs=fs, left=left + hum, right=right + hum, input_range=0, overloaded=False, spec=nz.spec,
                  digest=nz.digest, meta={"mainsHz": 50.0})
    g = RS.to_grid(cap, ClockFit.of(fs, rate, a0=T0, source="unity"), nz.period, rate, periods=periods, kind="pcm")
    part = Part(name="noise:periodic", spec=nz.spec, sent=nz, capture=cap, grid=g,
                split=C.split(g, nz, method="period-average", mains=(50.0,)))
    assert abs(fs / int(part.grid.period) - step) < 1e-9
    fifty = {int(round(50.0 * h / step)) for h in range(1, 6)}
    sixty = {int(round(60.0 * h / step)) for h in range(1, 6)}
    hum_bin = int(round(hum_hz / step))
    for ch in "LR":
        kept = set(X.kept_bins(part, ch).tolist())
        assert fifty <= kept and hum_bin in kept and not sixty & kept, (sorted(kept), sorted(sixty & kept))
        d = X.noise_response(part, ch)
        bins = set(np.rint(d["f"] / step).astype(int).tolist())
        assert not bins & kept, sorted(bins & kept)
        assert sixty <= bins, sorted(sixty - bins)
        # the hum stands nowhere (left in, it stands about 24 dB over): below 1 kHz no point is more than 3 dB over
        # the median response there
        db = 20 * np.log10(d["h"][d["f"] < 1000.0])
        assert float(np.max(db) - np.median(db)) < 3.0, float(np.max(db) - np.median(db))


def test_a_tone_on_a_usb_frame_rate_leaves_nothing_given_back():
    # a sixth of 48 kHz is 8 kHz, a USB frame rate: the peaks-between form at d = 6 has its only line there, which the
    # split keeps, so nothing was given back and the readings take the part's own split, with no note
    sig = _sig("peaks-between", params={"divisor": 6})
    part = _averaged_part(sig, 50.0, periods=4000)
    assert part.split.method == "period-average"
    assert X.kept_bins(part).size == 0 and _given_back(part, "L") == set()
    assert X._split(part) is part.split and X._kept_note(part) == []
