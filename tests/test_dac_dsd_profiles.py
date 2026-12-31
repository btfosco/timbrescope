"""The plain DSD profiles, rendering a description to a stream and DoP feeds [design 4.4, 5.4, 5.5, 9.2,
Decision 10; design T16, T28].

Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped, saying
why, when no C compiler can build the compiled loop (the plain reference would take minutes here). The profiles'
own definitions (their noise transfer functions and measured figures) need no loop.

Where the expected figures come from: the profiles' levels, margins and clip multiples are the program's own,
measured by simulation [design 5.5] (scripts/dac_profiles/); +3.10 dB SA-CD is the format's limit, a modulation
level of 20/28 [SA-CD Part 2 D.3.1]; 0 dB SA-CD decodes at half the full modulation [SA-CD Part 2 D.2; design T16];
a one is plus [SA-CD Part 2 E.4]; DoP's markers alternate 0x05 and 0xFA [DoP 1.1 §2]; a droop planted in front of
the loop is worked out here from its own formula."""
import math

import numpy as np
import pytest

from dac import model as M
from dac import thresholds as T
from dac.checkvalues import B
from dac.dsd import figures as F
from dac.dsd import ntf as NT
from dac.dsd import profiles as P
from dac.errors import SignalRefused
from dac.files import dop
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
DSD64_48 = 3072000


# ---------------------------------------------------------------------------------------------------------------------
# Fixtures: the compiled loop in a temporary folder, and streams shared by several tests
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        from dac import native as N
        N.reset()
        _need_native(N)
        yield folder
        N.reset()


def _need_native(N):
    """Skipped where no C compiler is found or the compiled library is turned off; with a compiler, a build or
    known-answer check that fails is a failure, not a skip."""
    if N.available():
        return
    if N.switched_off():
        pytest.skip(f"the compiled modulator loop is turned off: {N.unavailable_reason()}")
    compiler, why = N.find_compiler()
    if compiler is None:
        pytest.skip(f"no compiled modulator loop can be built here: {why}")
    pytest.fail(f"a C compiler ({compiler}) is here but the compiled modulator loop is not available: "
                f"{N.unavailable_reason()}")


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    # whatever a test touches, nothing is built outside a temporary folder
    import os
    if "TIMBRESCOPE_NATIVE_DIR" not in os.environ:
        monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path / "native"))


def render(spec, seconds=1.0, **kw):
    from dac.dsd import render as R
    return R.render(spec, seconds=seconds, **kw)


def dsd(kind, rate=DSD64, **kw):
    return M.spec(kind, rate, bits=1, fmt="dsd", **kw)


@pytest.fixture(scope="module")
def quiet_0db(native):
    return render(dsd("sine", level=0.0, profile="quiet"))


@pytest.fixture(scope="module")
def high_0db(native):
    return render(dsd("sine", level=0.0, profile="high-level"))


def signal_proper(st, c=0):
    return st.bits[st.lead:len(st.bits) - st.tail, c]


def decoded_line(st, line, c=0):
    """The complex amplitude of a line in the decoded stream, over whole periods from the first sample of the signal
    proper (sample `lead`, frame 0 of the period): the decimator is centred, so its output n is the stream at n M."""
    fam = 44100 if st.rate % 44100 == 0 else 48000
    m = st.rate // fam
    y = F.decimate(st.bits[:, c], st.rate, fam)
    n_per = st.period // m
    start = st.lead // m
    reps = (len(y) - st.tail // m - start) // n_per
    seg = y[start:start + reps * n_per]
    k = line.cycles * reps
    X = np.fft.rfft(seg)[k] * 2.0 / seg.size
    return X


# ---------------------------------------------------------------------------------------------------------------------
# The profiles themselves (no loop needed)
# ---------------------------------------------------------------------------------------------------------------------

def test_every_rate_has_both_profiles_measured():
    assert set(P.PROFILES) == {(n, r) for n in P.NAMES for r in T.DSD_RATES}
    for (name, rate), p in P.PROFILES.items():
        assert p.name == name and p.rate == rate
        assert math.isfinite(p.highest_db_sacd) and p.highest_db_sacd <= P.FORMAT_HIGHEST_DB + 1e-12
        assert math.isfinite(p.snr_db) and p.snr_db > 80.0
        assert 0.0 < p.max_state < math.inf
        assert p.measured and f"Measured {'31 December' if rate > 12288000 else '24 November'} 2026" in p.measured
        assert p.about and "dB SA-CD" in p.about
        assert p.early == (p.order + 1) // 2
        assert p.dither.pp > 0
        # the stated margin under the lowest failing level, found on at least 20 seeds a level ([design 5.5]: a failure
        # can come late in a run and differ between levels 0.02 dB apart, so a few seeds are not enough)
        if p.first_fail_db is not None:
            assert p.highest_db_sacd <= p.first_fail_db - P.MARGIN_DB + 1e-9
        assert P.RUNS >= 20 and f"{P.RUNS} seeds" in p.measured and P.CONFIRM_RUNS >= P.RUNS
        assert p.later_clips_per_s >= 0.0 and p.overloads_per_s >= 0.0
    for rate in T.DSD_RATES:
        # [design 5.5]: a quiet one for levels to about +0.8 dB SA-CD and a high-level one that reaches +3.10 dB SA-CD
        # [SA-CD Part 2 D.3.1]
        assert P.profile("high-level", rate).highest_db_sacd == pytest.approx(B["dsd"]["plus310_sacd_db"], abs=1e-9)
        assert P.profile("quiet", rate).highest_db_sacd >= 0.8
        assert P.profile("quiet", rate).snr_db > P.profile("high-level", rate).snr_db
    # [design 5.5]: about 120 to 126 dB in 20 kHz at DSD64 for the quiet one (by the program's own figures)
    assert 119.0 <= P.profile("quiet", DSD64).snr_db <= 127.0
    # the higher rates take what they offer on purpose, and say so
    for name in P.NAMES:
        for lo, hi in ((DSD64, 5644800), (5644800, 11289600), (11289600, 22579200), (22579200, 45158400),
                       (DSD64_48, 6144000), (6144000, 12288000), (12288000, 24576000), (24576000, 49152000)):
            a, b = P.profile(name, lo), P.profile(name, hi)
            assert b.hinf < a.hinf and b.snr_db > a.snr_db
            assert "gentler filter" in b.about and "lower noise" in b.about


def test_every_profile_ntf_is_accepted_with_its_zeros_where_designed():
    for (name, rate), p in P.PROFILES.items():
        ok, why = NT.accept_loop(p.loop)
        assert ok, (name, rate, why)
        assert NT.has_dc_zero(p.loop), (name, rate)
        assert p.order == (7 if name == "quiet" else 5)
        zeros, poles, k = NT.ntf_zpk(p.loop)
        f = np.sort(np.abs(np.angle(zeros))) * rate / (2 * np.pi)
        # the DC zero and each pair at its designed frequency, all inside the audio band
        assert f[0] < 1.0
        assert np.allclose(f[1::2], p.zeros_hz, atol=1.0) and np.allclose(f[2::2], p.zeros_hz, atol=1.0)
        assert np.all(f <= T.UPPER_BAND_EDGE_HZ)
        assert np.max(np.abs(poles)) < 1.0
        grid = np.linspace(0.0, rate / 2.0, 4001)
        assert float(np.max(np.abs(NT.ntf_of(p.loop, grid, rate)))) == pytest.approx(p.hinf, abs=0.005)


def test_clip_levels_hold_the_last_integrator_near_its_swing_and_the_early_ones_far_over_theirs():
    for (name, rate), p in P.PROFILES.items():
        clip = p.loop.clip
        assert all(math.isfinite(c) and c > 0 for c in clip)
        swing = P.DESIGNS[(name, rate)].swing
        assert len(swing) == p.order
        times = [c / s for c, s in zip(clip, swing)]
        # the last integrator clips just over its own largest swing, every earlier state far over its own [design 5.5]
        assert times[-1] == pytest.approx(P.LAST_CLIP_TIMES, rel=0.01) and 1.2 <= P.LAST_CLIP_TIMES <= 1.5
        assert all(a > b for a, b in zip(times, times[1:]))
        assert min(times[:-1]) >= P.EARLIER_CLIP_TIMES
        # the swings were taken near the highest level: the last state is the filter's largest, its clipper over
        # what the long runs at the highest level saw (none clipped there) and under the watch on the filter state
        assert abs(P.DESIGNS[(name, rate)].clip_from_db - p.highest_db_sacd) <= 0.1 + 1e-9
        assert max(swing) == swing[-1] and p.max_state <= clip[-1] < T.MOD_STATE_WATCH_TIMES * p.max_state
        assert p.later_clips_per_s == 0.0


# Runs just over a profile's highest level that run away early (a 1 kHz sine on the family's grid as the profiles were
# measured with, started at full level, the dither seed as given): (profile, rate, dB SA-CD, seed, samples run, void).
RUNAWAYS = [("quiet", DSD64, 2.7, 41, 100000, True), ("quiet", DSD64, 3.0, 8, 260000, True),
            ("high-level", DSD64, 3.8, 5, 50000, True), ("high-level", DSD64, 3.6, 13, 60000, False)]


def _grid_sine(rate, db, n):
    from dac import grid as G
    fam = 44100 if rate % 44100 == 0 else 48000
    frames, k = G.loop_length(fam, 1000.0)
    per = frames * (rate // fam)
    i = np.arange(n, dtype=np.int64)
    return 0.5 * 10 ** (db / 20.0) * np.cos(2 * np.pi * ((k * i) % per) / per)


def test_in_a_runaway_the_later_integrators_clip_first(native):
    # [design 5.5] "Clipping integrators, the later ones first": in a run that goes wrong the first clip is on a state
    # after the early ones (it is counted and the stream goes on), never on an early one (which voids the run)
    from dac.dsd.modulate import modulate
    from dac.dsd.reference import Dither
    for name, rate, db, seed, n, void in RUNAWAYS:
        p = P.profile(name, rate)
        assert db > p.highest_db_sacd
        x = _grid_sine(rate, db, n)

        def clips(m):
            return modulate(x[:m], p.loop, Dither(p.dither.pp, seed)).clips

        whole = clips(n)
        assert sum(whole) > 0, (name, db, seed)
        assert any(c > 0 for c in whole[:p.early]) is void, (name, db, seed, whole)
        lo, hi = 0, n                       # the shortest prefix with any clip
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if sum(clips(mid)) > 0:
                hi = mid
            else:
                lo = mid
        first = clips(hi)
        assert sum(first) > 0 and all(c == 0 for c in first[:p.early]), (name, db, seed, first)
        assert first[-1] > 0, (name, db, seed, first)


def test_every_profile_bears_check_1s_dc_up_to_its_highest_level(native):
    # [design 5.5] check 1 runs DC of 0.5, 0.6 and 0.7 of full modulation from the zero state. A DC is judged by its
    # peak like any signal: over a profile's highest level as a peak (highest_amp) it is outside what the profile bears
    from dac.dsd.modulate import modulate
    from dac.dsd.reference import Dither
    assert P.profile("high-level", DSD64).highest_amp == pytest.approx(T.DSD_SACD_REF_AMP * 10 ** (3.1 / 20), rel=1e-12)
    for (name, rate), p in P.PROFILES.items():
        for dc in sorted({min(v, p.highest_amp) for v in (0.5, 0.6, 0.7)}):
            r = modulate(np.full(rate, dc), p.loop, Dither(p.dither.pp, 1))
            assert all(c == 0 for c in r.clips[:p.early]), (name, rate, dc, r.clips)
            assert r.max_state <= T.MOD_STATE_WATCH_TIMES * p.max_state, (name, rate, dc)
            # the stream's mean is the DC asked for ([design 5.5] cross-checks; [Reiss 2008, eq. 32]), to within its
            # idle noise
            assert float(np.mean(2.0 * r.bits - 1.0)) == pytest.approx(dc, abs=2e-3), (name, rate, dc)


def test_profile_lookup_refuses_unknown_names_and_rates():
    with pytest.raises(ValueError):
        P.profile("loud", DSD64)
    with pytest.raises(ValueError):
        P.profile("quiet", 44100)
    assert P.fingerprint(P.profile("quiet", DSD64)) != P.fingerprint(P.profile("quiet", DSD64_48))


def test_refusals_before_anything_runs():
    from dac.dsd import render as R
    with pytest.raises(ValueError):
        R.render(M.spec("sine", 44100), seconds=1.0)                     # PCM
    with pytest.raises(ValueError):
        R.render(M.spec("sine", 2822000, bits=1, fmt="dsd"), seconds=1.0)  # not a DSD rate
    with pytest.raises(SignalRefused) as e:
        R.render(dsd("jtest"), seconds=1.0)
    assert e.value.code == "unknown_kind"
    with pytest.raises(ValueError):
        R.render(dsd("sine"), seconds=0.0)
    for name in P.NAMES:
        hi = P.profile(name, DSD64).highest_db_sacd
        with pytest.raises(SignalRefused) as e:
            R.render(dsd("sine", level=hi + 0.5, profile=name), seconds=1.0)
        assert e.value.code == "above_profile_level"
    # noise is set by its RMS but judged by its peak [design 5.5]: four standard deviations stand 9 dB over a sine of
    # that RMS, so noise at -5 dB SA-CD is over the high-level profile's +3.10
    with pytest.raises(SignalRefused) as e:
        R.render(dsd("noise", level=-5.0, profile="high-level"), seconds=0.5)
    assert e.value.code == "above_profile_level" and e.value.details["level"] > 3.5


# ---------------------------------------------------------------------------------------------------------------------
# Rendering (the compiled loop)
# ---------------------------------------------------------------------------------------------------------------------

def test_t16_zero_db_sacd_decodes_at_half_of_full_modulation(quiet_0db, high_0db):
    for st in (quiet_0db, high_0db):
        assert st.figures["toneDbSacd"] == pytest.approx(0.0, abs=0.05)
        (line,) = [l for l in st.lines if l.channel == "L"]
        assert line.freq == pytest.approx(1000.0, rel=1e-4)
        assert line.amp == pytest.approx(T.DSD_SACD_REF_AMP, rel=1e-12)
        for c in (0, 1):
            X = decoded_line(st, line, c)
            # half the maximum amplitude, within 0.05 dB ([design T16]; [SA-CD Part 2 D.2]), at the phase the line
            # says (polarity: a one is plus [SA-CD Part 2 E.4])
            assert 20 * math.log10(abs(X) / 0.5) == pytest.approx(0.0, abs=0.05)
            assert abs(np.angle(X * np.exp(-1j * line.phase))) < 0.01
        assert st.figures["levelCorrection"]["measuredDb"] is not None


def test_asked_level_after_the_correction(native):
    st = render(dsd("sine", level=-6.0, profile="high-level", freq=15000.0), seconds=0.5)
    assert st.figures["toneDbSacd"] == pytest.approx(-6.0, abs=0.01)
    (line,) = [l for l in st.lines if l.channel == "R"]
    X = decoded_line(st, line, 1)
    assert 20 * math.log10(abs(X) / line.amp) == pytest.approx(0.0, abs=0.01)
    # the line decodes at the phase it states, counted from the first sample of the signal proper
    assert abs(np.angle(X * np.exp(-1j * line.phase))) < 0.005
    corr = st.figures["levelCorrection"]
    # the reading left almost nothing to do. The real loops are flat in band to 0.005 dB, so this cannot show that
    # either half of the correction acts: the two tests after this one plant a droop for that
    assert abs(corr["measuredDb"]) < 0.05


# Every profile's signal transfer is flat in band to within 0.005 dB, so on the real loops an error in either half of
# the level correction hides under the 0.01 dB tolerance. These tests give the loop a droop in band that the tests
# know exactly: a zero-phase filter in front of the modulator, H(f) = 0.6 + 0.4 cos(2 pi f D / rate), D = 35 samples
# (1 at DC, 0.757 at 15 kHz, 0.667 at 18 kHz, 0.605 at 20 kHz at DSD64). The level must still come out as asked.
_DROOP_D = 35


def _droop(f, rate):
    return 0.6 + 0.4 * np.cos(2.0 * np.pi * np.asarray(f, dtype=np.float64) * _DROOP_D / rate)


def _drooping_modulate(R):
    real = R.modulate

    def modulate(x, loop, dither=None, **kw):
        x = np.asarray(x, dtype=np.float64)
        y = 0.6 * x
        y[_DROOP_D:] += 0.2 * x[:-_DROOP_D]
        y[:-_DROOP_D] += 0.2 * x[_DROOP_D:]
        return real(y, loop, dither, **kw) if dither is not None else real(y, loop, **kw)
    return modulate


def test_the_linear_model_corrects_a_droop_in_band_line_by_line(native, monkeypatch):
    # the loop droops (the filter above) and the linear model knows it (stf_of includes the droop): the division
    # brings each line back on its own, and the measured step is left almost nothing to do
    import types
    from dac.dsd import render as R
    monkeypatch.setattr(R, "modulate", _drooping_modulate(R))
    monkeypatch.setattr(R, "_NT", types.SimpleNamespace(
        stf_of=lambda loop, f, rate: NT.stf_of(loop, f, rate) * _droop(f, rate)))
    # a pair at 18 and 20 kHz: the droop differs by 0.84 dB between its lines, which one measured gain cannot mend
    st = R.render(dsd("pair", params={"name": "hf"}, level=-6.0, profile="high-level"), seconds=0.5)
    assert len({round(l.freq) for l in st.lines}) == 2
    assert -20 * math.log10(_droop(20000.0, DSD64) / _droop(18000.0, DSD64)) > 0.8
    for c, ch in enumerate("LR"):
        for l in [l for l in st.lines if l.channel == ch]:
            X = decoded_line(st, l, c)
            assert 20 * math.log10(abs(X) / l.amp) == pytest.approx(0.0, abs=0.01)
            assert abs(np.angle(X * np.exp(-1j * l.phase))) < 0.005
    assert abs(st.figures["levelCorrection"]["measuredDb"]) < 0.05
    # a sine: the division alone sets its level, so the reading finds nothing left
    st = R.render(dsd("sine", level=-6.0, profile="high-level", freq=15000.0), seconds=0.5)
    (line,) = [l for l in st.lines if l.channel == "L"]
    assert 20 * math.log10(abs(decoded_line(st, line, 0)) / line.amp) == pytest.approx(0.0, abs=0.01)
    corr = st.figures["levelCorrection"]
    droop_db = -20 * math.log10(_droop(line.freq, DSD64))
    assert droop_db > 2.0                                             # the correction matters here
    assert corr["linearDb"] == pytest.approx(droop_db, abs=0.01)
    assert abs(corr["measuredDb"]) < 0.05 and abs(corr["appliedDb"]) < 0.05


def test_with_the_linear_division_off_the_measured_step_alone_brings_the_level_back(native, monkeypatch):
    # the loop droops but the linear model is told it is flat (stf_of 1): the reading must find the droop and the one
    # adjustment must take it out, in the right direction
    import types
    from dac.dsd import render as R
    monkeypatch.setattr(R, "modulate", _drooping_modulate(R))
    monkeypatch.setattr(R, "_NT", types.SimpleNamespace(
        stf_of=lambda loop, f, rate: np.ones(np.shape(f), dtype=np.complex128)))
    st = R.render(dsd("sine", level=-6.0, profile="high-level", freq=15000.0), seconds=0.5)
    assert st.figures["toneDbSacd"] == pytest.approx(-6.0, abs=0.01)
    for c, ch in enumerate("LR"):
        (line,) = [l for l in st.lines if l.channel == ch]
        assert 20 * math.log10(abs(decoded_line(st, line, c)) / line.amp) == pytest.approx(0.0, abs=0.01)
    corr = st.figures["levelCorrection"]
    droop_db = 20 * math.log10(_droop(15000.0, DSD64))                # about -2.4 dB
    assert corr["linearDb"] == pytest.approx(0.0, abs=1e-12)
    assert corr["measuredDb"] == pytest.approx(droop_db, abs=0.02)
    assert corr["appliedDb"] == pytest.approx(-droop_db, abs=0.02)


def test_t28_same_spec_same_bits_other_seed_differs(native):
    for name in P.NAMES:
        s = dsd("sine", level=-3.0, profile=name)
        a, b = render(s, seconds=0.2), render(s, seconds=0.2)
        assert a.digest == b.digest and np.array_equal(a.bits, b.bits)
        assert a.digest == M.digest(s, a.bits)
        c = render(s.with_(seed=2), seconds=0.2)
        assert c.digest != a.digest and not np.array_equal(c.bits[a.lead:-a.tail], a.bits[a.lead:-a.tail])
        # the two channels carry their own dither
        assert not np.array_equal(signal_proper(a, 0), signal_proper(a, 1))


def test_highest_level_runs_a_second_without_a_void_and_with_its_recorded_overloads(native):
    for name in P.NAMES:
        p = P.profile(name, DSD64)
        st = render(dsd("sine", level=p.highest_db_sacd, profile=name, seed=1), seconds=1.0)
        assert st.counts["void"] is False and st.counts["watch"]["ok"] is True
        assert st.counts["overloads"] == p.overloads_1s
        assert all(c == 0 for c in st.counts["clips"][:p.early])
        assert st.figures["toneDbSacd"] == pytest.approx(p.highest_db_sacd, abs=0.05)


def test_quiet_noise_is_its_stated_snr(quiet_0db):
    p = P.profile("quiet", DSD64)
    assert -quiet_0db.figures["noiseDbSacd"] == pytest.approx(p.snr_db, abs=2.0)
    assert quiet_0db.figures["thdnDb"] < -110.0


def test_format_limits_at_zero_db_sacd(quiet_0db, high_0db):
    for st in (quiet_0db, high_0db):
        f = st.figures
        assert f["peakModulation"] <= T.DSD_MOD_LIMIT + 1e-12
        assert f["peakModulationWhole"] <= T.DSD_MOD_LIMIT + 1e-12
        assert f["longTermDbSacd"] <= T.DSD_LONG_TERM_DB
        assert f["longTermDbSacd"] == pytest.approx(0.0, abs=0.05)      # a 0 dB SA-CD sine is 0 dB SA-CD long-term
        assert f["limitsOk"]["peakModulation"] and f["limitsOk"]["longTerm"]


def test_layout_lead_fades_and_the_silence_pattern(quiet_0db):
    st = quiet_0db
    rate = st.rate
    pattern = dop.silence_bits(st.bits.shape[0], 2)
    sil = int(math.ceil(0.5 * rate / 64)) * 64
    fade = st.lead - sil
    assert sil >= 0.5 * rate and 0 < fade <= T.DSD_FADE_S * rate
    assert st.tail == st.lead and len(st.bits) % 16 == 0 and st.lead % 16 == 0
    assert np.array_equal(st.bits[:sil], pattern[:sil])
    assert np.array_equal(st.bits[-sil:], pattern[:sil])
    # the modulator's output begins after the pattern, and the signal proper holds the asked seconds
    assert not np.array_equal(st.bits[sil:sil + 4096], pattern[:4096])
    assert len(st.bits) - st.lead - st.tail == int(math.ceil(1.0 * rate / 64)) * 64
    assert st.figures["profile"]["name"] == "quiet" and st.profile == "quiet"


def test_dop_feed_markers_unbroken_from_lead_to_tail(quiet_0db):
    from dac.dsd.render import dop_feed
    from dac.sink import base
    feed = dop_feed(quiet_0db)
    assert feed.carrier == "dop" and feed.signal is quiet_0db and feed.bits == T.DOP_WORD_BITS == 24
    assert feed.length == len(quiet_0db.bits) // 16 and feed.channels == 2
    assert feed.carrier_rate == quiet_0db.rate // 16
    words = feed.frames(0, feed.length)
    assert bool(np.all(dop.frame_marked(words)))
    marks = (words.astype(np.int64) & 0xFFFFFF) >> 16
    assert marks[0, 0] == 0x05 and np.all(marks[1::2] == 0xFA) and np.all(marks[0::2] == 0x05)
    lock = dop.lock_states(words)
    assert not lock[T.DOP_LOCK_MARKERS - 2] and np.all(lock[T.DOP_LOCK_MARKERS - 1:])
    # locked well inside the lead's silence pattern, before the signal fades in
    assert T.DOP_LOCK_MARKERS * 16 < quiet_0db.lead
    bits, rep = dop.unpack(words)
    assert rep["locked"] and np.array_equal(bits, quiet_0db.bits)
    # the sink's own door gives the same feed
    assert isinstance(base.signal_feed(quiet_0db), type(feed))


def test_cache_returns_the_same_bits_and_remakes_a_damaged_entry(native, tmp_path):
    s = dsd("sine", level=-10.0, seed=7)
    a = render(s, seconds=0.2, cache_dir=tmp_path)
    files = sorted(tmp_path.glob("dsd-*.npz"))
    assert len(files) == 1
    b = render(s, seconds=0.2, cache_dir=tmp_path)
    assert b.digest == a.digest and np.array_equal(b.bits, a.bits)
    assert b.lines == a.lines and b.counts["overloads"] == a.counts["overloads"]
    assert b.figures["toneDbSacd"] == pytest.approx(a.figures["toneDbSacd"], abs=1e-12)
    # a different length is another entry
    render(s, seconds=0.3, cache_dir=tmp_path)
    assert len(sorted(tmp_path.glob("dsd-*.npz"))) == 2
    # a damaged entry (its bits no longer give its digest) is made again
    with np.load(files[0]) as z:
        n, packed, meta = z["n"], z["packed"].copy(), z["meta"]
    packed[len(packed) // 2] ^= 0xFF
    with open(files[0], "wb") as f:
        np.savez(f, n=n, packed=packed, meta=meta)
    c = render(s, seconds=0.2, cache_dir=tmp_path)
    assert c.digest == a.digest and np.array_equal(c.bits, a.bits)


def test_other_kinds(native):
    # silence is the pattern itself, start to end
    st = render(dsd("silence"), seconds=0.1)
    assert np.array_equal(st.bits, dop.silence_bits(len(st.bits), 2)) and st.period == 8 and not st.lines
    # the modulator fed zero: no lines, its mean the DC asked (zero) to within its noise
    st = render(dsd("zero"), seconds=0.2)
    assert not st.lines and abs(st.figures["meanDc"]) < 1e-3 and st.counts["overloads"] == 0
    assert st.figures["noiseDbSacd"] < -110.0
    # a pair: its lines from the PCM library's description, on the family's grid
    st = render(dsd("pair", params={"name": "hf"}, level=-6.0), seconds=0.3)
    assert len(st.lines) == 4 and {round(l.freq, -2) for l in st.lines} == {18000.0, 20000.0}
    for l in st.lines:
        assert l.amp == pytest.approx(0.5 * 10 ** (-6 / 20) / 2, rel=1e-9)
        assert l.freq == pytest.approx(l.cycles * st.rate / st.period, rel=1e-12)
    # the polarity burst: its cycles read from the PCM library's line (25 M for M bursts), gated at the DSD rate
    from dac.signals import tones
    pcm = tones.make(M.spec("polarity-burst", 44100, dither="off", level=-20.0))
    st = render(dsd("polarity-burst"), seconds=0.3)
    assert {l.cycles for l in st.lines} == {pcm.lines[0].cycles} and pcm.lines[0].cycles % 25 == 0
    assert st.period == pcm.period * 64
    # the burst's line, about 5/25 of the tone, as it decodes
    X = decoded_line(st, st.lines[0])
    assert 20 * math.log10(abs(X) / st.lines[0].amp) == pytest.approx(0.0, abs=0.05)
    assert st.lines[0].amp == pytest.approx(0.5 * 5 / 25, rel=0.05)
    # noise is set by its RMS (as the level of a sine with that RMS): in 20 Hz to 20 kHz it reads that level less
    # the share of its power the PCM description puts outside that band (its band runs to half the family's rate)
    from dac.dsd import render as R
    from dac.signals import exact
    s = dsd("noise", level=-20.0)
    st = render(s, seconds=0.5)
    pcm = exact.make(R._pcm_helper(s, 44100, 0.5))
    X = np.abs(np.fft.rfft(pcm.ideal[:, 0])) ** 2
    f = np.arange(X.size) * 44100.0 / pcm.period
    share = float(np.sum(X[(f >= 20.0) & (f <= 20000.0)]) / np.sum(X))
    assert st.figures["noiseDbSacd"] == pytest.approx(-20.0 + 10 * math.log10(share), abs=0.05) and not st.lines
    # one channel driven: the other carries the modulator fed zero, or the pattern with zero "codes"
    st = render(dsd("sine", channels="L", level=-3.0), seconds=0.2)
    assert {l.channel for l in st.lines} == {"L"}
    assert st.figures["channels"]["R"]["toneDbSacd"] is None
    st = render(dsd("sine", channels="L", zero="codes", level=-3.0), seconds=0.2)
    assert np.array_equal(st.bits[:, 1], dop.silence_bits(len(st.bits), 1)[:, 0])
    # the 48 kHz family: periods on the 48 kHz grid
    st = render(dsd("sine", DSD64_48, level=-3.0), seconds=0.2)
    assert st.period % 64 == 0 and st.lines[0].freq == pytest.approx(1000.0, rel=1e-4)
    assert st.figures["toneDbSacd"] == pytest.approx(-3.0, abs=0.05)


def test_a_runaway_is_not_issued(native, monkeypatch):
    # plant a profile whose watch is far too tight: the stream is refused as unstable, or kept when asked
    import dataclasses
    from dac.dsd import render as R
    p = P.profile("quiet", DSD64)
    monkeypatch.setitem(P.PROFILES, ("quiet", DSD64), dataclasses.replace(p, max_state=p.max_state / 100.0))
    with pytest.raises(SignalRefused) as e:
        R.render(dsd("sine", level=0.0, profile="quiet"), seconds=0.1)
    assert e.value.code == "unstable"
    st = R.render(dsd("sine", level=0.0, profile="quiet"), seconds=0.1, allow_unstable=True)
    assert st.counts["watch"]["ok"] is False and st.counts["void"] is False
    # an early clipper planted low: the run is void
    loop = dataclasses.replace(p.loop, clip=(1e-3,) + tuple(p.loop.clip[1:]))
    monkeypatch.setitem(P.PROFILES, ("quiet", DSD64), dataclasses.replace(p, loop=loop))
    st = R.render(dsd("sine", level=0.0, profile="quiet"), seconds=0.1, allow_unstable=True)
    assert st.counts["void"] is True and st.counts["clips"][0] > 0


def test_an_unstable_stream_kept_in_the_cache_is_not_issued_without_allow_unstable(native, monkeypatch, tmp_path):
    # [design 5.5] "a stream that fails is not issued": a runaway kept in the cache when allow_unstable was given is
    # refused to a later caller who didn't give it, and still given to one who did
    import dataclasses
    from dac.dsd import render as R
    p = P.profile("quiet", DSD64)
    monkeypatch.setitem(P.PROFILES, ("quiet", DSD64), dataclasses.replace(p, max_state=p.max_state / 100.0))
    s = dsd("sine", level=0.0, profile="quiet")
    with pytest.raises(SignalRefused) as e:
        R.render(s, seconds=0.1, cache_dir=tmp_path)
    assert e.value.code == "unstable" and not list(tmp_path.glob("dsd-*.npz"))
    kept = R.render(s, seconds=0.1, cache_dir=tmp_path, allow_unstable=True)
    assert kept.counts["watch"]["ok"] is False and len(list(tmp_path.glob("dsd-*.npz"))) == 1
    with pytest.raises(SignalRefused) as e:
        R.render(s, seconds=0.1, cache_dir=tmp_path)
    assert e.value.code == "unstable"
    again = R.render(s, seconds=0.1, cache_dir=tmp_path, allow_unstable=True)
    assert again.digest == kept.digest
    # an early clip kept in the cache is refused the same way
    loop = dataclasses.replace(p.loop, clip=(1e-3,) + tuple(p.loop.clip[1:]))
    monkeypatch.setitem(P.PROFILES, ("quiet", DSD64), dataclasses.replace(p, loop=loop))
    assert R.render(s, seconds=0.1, cache_dir=tmp_path, allow_unstable=True).counts["void"] is True
    with pytest.raises(SignalRefused) as e:
        R.render(s, seconds=0.1, cache_dir=tmp_path)
    assert e.value.code == "unstable"


# The higher rates: their 128- and 256-sample sections, periods, level correction and DoP ([design T16] at every rate;
# [DoP 1.1 §3])
@pytest.mark.parametrize("name, rate", [("high-level", 11289600), ("quiet", 12288000), ("quiet", 5644800)])
def test_higher_rates_render_at_their_level_in_whole_sections_with_dop(native, name, rate):
    from dac.dsd.render import dop_feed
    fam = 44100 if rate % 44100 == 0 else 48000
    secs = 0.1 if fam == 44100 else 0.45      # a whole period of 1 kHz on the grid: 99 ms at 44.1 kHz, 417 ms at 48
    st = render(dsd("sine", rate, level=0.0, profile=name), seconds=secs)
    unit = rate // fam
    assert unit in (128, 256)
    assert st.figures["toneDbSacd"] == pytest.approx(0.0, abs=0.05)
    (line,) = [l for l in st.lines if l.channel == "L"]
    assert line.freq == pytest.approx(1000.0, rel=1e-4) and line.amp == pytest.approx(T.DSD_SACD_REF_AMP, rel=1e-12)
    for c in (0, 1):
        X = decoded_line(st, line, c)
        assert 20 * math.log10(abs(X) / 0.5) == pytest.approx(0.0, abs=0.05)
        assert abs(np.angle(X * np.exp(-1j * line.phase))) < 0.01
    # every section a whole number of the rate's multiple; the pattern for at least half a second
    sil = int(math.ceil(0.5 * rate / unit)) * unit
    fade = st.lead - sil
    assert st.lead % unit == 0 and st.tail == st.lead and sil >= 0.5 * rate and 0 < fade <= T.DSD_FADE_S * rate
    assert fade % unit == 0 and st.period % unit == 0
    assert len(st.bits) - st.lead - st.tail == int(math.ceil(secs * rate / unit)) * unit
    pattern = dop.silence_bits(st.bits.shape[0], 2)
    assert np.array_equal(st.bits[:sil], pattern[:sil]) and np.array_equal(st.bits[-sil:], pattern[:sil])
    # the format's limits at 0 dB SA-CD [design 5.4; SA-CD Part 2 D.3.1]
    assert st.figures["peakModulation"] <= T.DSD_MOD_LIMIT + 1e-12
    assert st.figures["peakModulationWhole"] <= T.DSD_MOD_LIMIT + 1e-12
    assert st.counts["void"] is False and st.counts["watch"]["ok"] is True
    # DoP: markers alternate unbroken over the whole stream [DoP 1.1 §2], and give the bits back
    words = dop_feed(st).frames(0, len(st.bits) // 16)
    marks = (words.astype(np.int64) & 0xFFFFFF) >> 16
    assert marks[0, 0] == 0x05 and np.all(marks[0::2] == 0x05) and np.all(marks[1::2] == 0xFA)
    bits, rep = dop.unpack(words)
    assert rep["locked"] and np.array_equal(bits, st.bits)
