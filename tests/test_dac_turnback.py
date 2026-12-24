"""The second two-clock method, blocks turned back by their own fundamental (dac.clock.turnback, [design 8.6]),
and check K5's comparison of it with the resampling method [design 10.4 K5, Decision 16]: [design T27].

The method is the program's own [design 8.6], after the idea of an open-source analyzer the design studied
(Phonalyser, which has no publication). Where the expected figures come from: a third harmonic set at -130.0 dBc reads
-129.8 to -130.3 dBc at every offset [design 8.6]; the rules it is held to (the phase measured on every block, one
angle a lobe, weights of strength times h^2) [design 8.6]; HFT248D, its 84.1 % overlap, its 5.6512-bin noise
bandwidth and its first zero at 11 bins [Heinzel 2002, D.3.9, Table 2]; the offsets of [design 13.3, T3]; the
agreement within 0.5 dB, a starting value [design 15.2]; the power series of a cubic and square law, and the
vector sum's loss exp(-h^2 var) for a scattered reference, worked here."""
import ast
import math
import os
from pathlib import Path

import numpy as np
import pytest

from dac import meas
from dac import run as RUN
from dac import signals
from dac import spectra as S
from dac import thresholds as T
from dac.clock import turnback as TB
from dac.errors import Refused
from dac.model import Capture, ClockFit, MeasInput, Result, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

FS = 192000
START_S = 0.1           # the capture starts after the sharp filter's start transient has died away
# [design T27]'s analyzer floor. The reading's own scatter falls with the line's margin over the noise in its lobe: at
# the simulator's usual -116 dBV a -130 dBc third harmonic of a 2 V tone stands about 28 dB over it and scatters by some
# 0.3 dB, which would test the noise rather than the method. At -130 dBV it stands about 40 dB over it (under 0.05 dB).
T27_NOISE_DBV = -130.0
T27_S = 1.0
# [design T3]'s offsets run here (a subset, for time: 0.6 s a part through dac.run.analyse_part): zero, a small one, a
# round and a not-round one each way, and the largest; one of them with drift
T3_SUBSET = ((0.0, 0.0), (0.1, 0.0), (-50.0, 0.0), (1000.0, 0.1), (-123.7, 0.0))


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    """The compiled resampler (dac.run.analyse_part) builds into a temp folder, never under the home folder."""
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _sine(level=-1.0, freq=997.0):
    return signals.make(spec("sine", 48000, level=level, freq=freq))


def _a3_for(dbc, amp):
    """The cubic coefficient giving a third harmonic dbc under the fundamental for a tone of peak `amp` (fraction of
    full scale): y = x + a3 x^3 makes a3 amp^3 / 4 at 3f and amp + 3 a3 amp^3 / 4 at f."""
    r = 10.0 ** (dbc / 20.0)
    return 4.0 * r / (amp * amp * (1.0 - 3.0 * r))


def _a2_for(dbc, amp):
    """y = x + a2 x^2 makes a2 amp^2 / 2 at 2f (and nothing at f)."""
    return 2.0 * 10.0 ** (dbc / 20.0) / amp


def _h3_truth(a3, amp):
    return 20.0 * math.log10(abs(a3) * amp ** 3 / 4.0 / (amp + 3.0 * a3 * amp ** 3 / 4.0))


def _play(sig, seconds, *, noise_dbv=T27_NOISE_DBV, **dac_kw):
    dac = SimulatedDac(filter="sharp", **dac_kw)
    dac.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    return capture(dac, FS, START_S, int(seconds * FS), analyzer_noise_dbv=noise_dbv)


def _part(name, sig, seconds=1.1, *, fit=None, noise_dbv=-116.0, **dac_kw):
    """A part as the runner leaves it: the capture through dac.run.analyse_part (its own clock fit, the grid, the
    split), or with `fit` when that is a pilots' fit."""
    left, right = _play(sig, seconds, noise_dbv=noise_dbv, **dac_kw)
    cap = Capture(fs=FS, left=left, right=right, input_range=18, overloaded=False, spec=sig.spec, digest=sig.digest)
    return RUN.analyse_part(name, sig, cap, fit=fit)


def _inp(parts):
    return MeasInput(parts=dict(parts), settings={"dac": {}, "mainsHz": 50.0, "path": {"extL": 0.0, "extR": 0.0}})


def _readable(res: Result):
    assert isinstance(res, Result)
    for r in res.readings:
        w = r.words()
        assert w
        if r.is_dash:
            assert r.reason and r.reason.strip(), r
        else:
            assert math.isfinite(r.value), r
        assert "e+" not in w and "e-" not in w, w
    for c in res.checks:
        assert c.word in ("confirmed", "not shown", "cannot tell", "failed") and c.word != "passed"
        assert c.detail and "e-" not in c.detail and "e+" not in c.detail, c.detail


# ---------------------------------------------------------------------------------------------------------------------
# [design T27, 8.6], the method alone: a third harmonic set at -130.0 dBc reads -129.8 to -130.3 dBc wherever the
# tone falls
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ppm,drift,wander", [(0.0, 0.0, 0.0), (0.0, 0.1, 0.0), (100.0, 0.0, 0.0),
                                              (100.0, 5.0, 0.0), (1000.0, 0.0, 0.0), (1000.0, 0.1, 0.0),
                                              (-1000.0, 0.0, 2.0)])
def test_t27_third_harmonic_at_minus_130_reads_true_at_every_offset(ppm, drift, wander):
    sig = _sine()
    amp, f = sig.lines[0].amp, sig.lines[0].freq
    a3 = _a3_for(-130.0, amp)
    assert _h3_truth(a3, amp) == pytest.approx(-130.0, abs=1e-9)
    left, _ = _play(sig, T27_S, ppm=ppm, drift_ppm_per_s=drift, wander_ppm=wander, a3=a3)
    r = TB.turnback(left, FS, f)
    h3 = next(ln for ln in r["lines"] if ln["h"] == 3)
    assert -130.3 <= h3["dbc"] <= -129.8, (ppm, drift, wander, h3["dbc"])          # [design 8.6]
    assert h3["overNoiseDb"] > 30.0, h3
    assert r["lines"][0]["dbc"] == 0.0 and r["lines"][0]["h"] == 1
    # no resampling and no fit: the tone was found where the offset put it, from its own phase block to block
    if not wander:
        assert r["f0Hz"] == pytest.approx(f * (1.0 + ppm * 1e-6), abs=0.01 + abs(drift) * 1e-6 * f * T27_S)
        assert h3["hz"] == pytest.approx(3.0 * r["f0Hz"], rel=1e-12)
    # the window of [design 8.6] at its recommended overlap, 84.1 % for HFT248D [Heinzel 2002, D.3.9]
    assert r["window"] == "hft248d" and r["overlap"] == pytest.approx(0.841, abs=1e-9)
    assert r["hop"] == round(r["blockFrames"] * (1.0 - 0.841))
    assert r["blocks"] >= TB.MIN_BLOCKS
    # nothing planted at the second harmonic: it stands nowhere near 20 dB over the noise in its lobe
    h2 = next(ln for ln in r["lines"] if ln["h"] == 2)
    assert h2["overNoiseDb"] < T.METHODS_MIN_OVER_NOISE_DB and h2["dbc"] < -150.0


def test_the_phase_is_measured_in_every_block_not_carried_forward():
    # a DAC whose clock wanders: a phase carried forward open-loop from the first block at the record's mean
    # frequency loses the harmonic's coherence; the method measures it afresh in every block and keeps it
    sig = _sine()
    amp, f = sig.lines[0].amp, sig.lines[0].freq
    a3 = _a3_for(-130.0, amp)
    left, _ = _play(sig, T27_S, ppm=37.3, wander_ppm=600.0, wander_hz=1.0, a3=a3)
    r = TB.turnback(left, FS, f)
    assert -130.3 <= r["lines"][2]["dbc"] <= -129.8, r["lines"][2]
    # the same blocks turned back open-loop (the record's mean frequency, the first block's phase): the harmonic,
    # spread by the wander, reads about 3 dB low; so it is the per-block measurement that keeps it
    n, hop = r["blockFrames"], r["hop"]
    w = S.window("hft248d", n)
    m = r["blocks"]
    c = np.arange(n) - n / 2.0
    f0 = r["f0Hz"]
    th0 = None
    acc3 = acc1 = 0j
    for b in range(m):
        blk = left[b * hop:b * hop + n] * w
        t_b = (b * hop + n / 2.0) / FS
        d1 = np.sum(blk * np.exp(-2j * np.pi * f0 * c / FS))
        d3 = np.sum(blk * np.exp(-2j * np.pi * 3 * f0 * c / FS))
        if th0 is None:
            th0 = np.angle(d1)
        th = th0 + 2.0 * np.pi * f0 * t_b - 2.0 * np.pi * f0 * (n / 2.0) / FS
        acc1 += d1 * np.exp(-1j * th)
        acc3 += d3 * np.exp(-3j * th)
    open_loop = 20.0 * math.log10(abs(acc3) / abs(acc1))
    assert open_loop < -131.0, open_loop


def test_several_lines_set_the_reference_by_strength_and_harmonic_number():
    # the two-tone polarity signal: f and 2f at one level. Both time the blocks; 2f with four times the weight
    sig = signals.make(spec("polarity-two-tone", 48000, freq=500.0))
    f1, f2 = sorted({ln.freq for ln in sig.lines})
    left, _ = _play(sig, 1.2, ppm=-1000.0, a3=1e-5)
    r = TB.turnback(left, FS, f1, others=[f2])
    assert 1 in r["referenceHarmonics"] and 2 in r["referenceHarmonics"]
    assert r["lines"][1]["reference"] and r["lines"][1]["dbc"] == pytest.approx(0.0, abs=0.01)
    assert not any(ln["shared"] for ln in r["lines"])          # 2f is a harmonic of f, not a line of its own
    assert any("weighted by its power and the square of its harmonic number" in nt for nt in r["notes"])
    # a weak harmonic never sets the reference
    assert not r["lines"][9]["reference"]


def test_several_lines_set_the_reference_weighted_by_power_and_h_squared():
    # [design 8.6]'s weighting, checked number for number on each block's DFTs set by hand: the fundamental (power 9)
    # and a second harmonic (power 1) whose own angle wanders by delta from block to block. Weights of power x h^2 give
    # the second line 4 / 13 of the say; weights of 1, of h, of power x h, of h^2 or of power alone would give 1/2,
    # 2/11, 2/11, 4/5 or 1/10, each far outside the bound
    rng = np.random.default_rng(7)
    m = 60
    th = rng.uniform(-np.pi, np.pi, m)
    delta = 0.05 * rng.standard_normal(m)
    D = np.empty((m, 3), dtype=complex)
    D[:, 0] = 3.0 * np.exp(1j * th)
    D[:, 1] = 1.0 * np.exp(1j * (2.0 * th + 0.7 + 2.0 * delta))
    D[:, 2] = 1e-6 * np.exp(1j * rng.uniform(-np.pi, np.pi, m))           # too weak to time anything
    harm = np.array([1.0, 2.0, 3.0])
    p = np.array([9.0, 1.0, 1e-12])
    noise = np.full(3, 1e-4)
    over = 10.0 * np.log10(p / noise)
    theta, ref, var = TB._reference(D, harm, p, noise, over)
    assert ref == [0, 1]
    psi = np.angle(np.sum(D[:, 1] * np.exp(-2j * th)))
    est = ((np.angle(D[:, 1]) - psi - 2.0 * th + np.pi) % (2.0 * np.pi) - np.pi) / 2.0     # line 2's angle, less th
    for share, right in ((4.0 / 13.0, True), (0.5, False), (2.0 / 11.0, False), (0.8, False), (0.1, False)):
        ok = bool(np.max(np.abs(theta - (th + share * est))) < 1e-9)
        assert ok is right, share
    # the angle's variance per block from the noise: sum(w^2 noise / (2 p h^2)) / sum(w)^2
    w = np.array([9.0, 4.0])
    want = float(np.sum(w ** 2 * noise[:2] / (2.0 * p[:2] * harm[:2] ** 2)) / np.sum(w) ** 2)
    assert var == pytest.approx(want, rel=1e-12)


def test_one_angle_for_each_harmonics_whole_lobe():
    # [design 8.6]: each harmonic's lobe is turned back by one angle, h times the block's, so the vector sum keeps the
    # window's own shape across the lobe: |Y(k)| in proportion to |W(k - u)|. A ramp of angle across the bins (each bin
    # turned as if it were harmonic k / u of its own) spreads the lobe's edges and fails the same test
    f = 997.0
    t = np.arange(int(0.5 * FS)) / FS
    x = np.cos(2 * np.pi * f * t + 0.3) + 1e-3 * np.cos(2 * np.pi * 3 * f * t + 1.0)
    n = TB.block_length(FS, f)
    hop = int(round(n * (1.0 - 0.841)))
    m = TB.block_count(len(x), n)
    w = S.window("hft248d", n)
    c = np.arange(n) - n / 2.0
    theta = np.array([np.angle(np.sum(x[b * hop:b * hop + n] * w * np.exp(-2j * np.pi * f * c / FS)))
                      for b in range(m)])
    harm = np.array([1.0, 3.0])
    u = harm * f * n / FS
    reach = 20
    first = np.round(u).astype(int) - reach
    width = 2 * reach + 1
    Y = TB._turn_back(x, n, hop, m, w, theta, harm, first, width)
    lobe = S.LOBE_BINS["hft248d"]

    def shape_error(Yi, i):
        span = first[i] + np.arange(width)
        sel = np.abs(span - u[i]) <= lobe
        W = np.abs(np.exp(-2j * np.pi * np.outer(span[sel] - u[i], c) / n) @ w)
        sel2 = W > 1e-6 * W.max()
        ratio = np.abs(Yi[sel][sel2]) / W[sel2]
        return float(np.std(ratio) / np.mean(ratio))

    for i in range(2):
        assert shape_error(Y[i], i) < 1e-6, i
    # the ramp, built from the same blocks, for the test's own sake: it must fail
    Yr = np.zeros(width, dtype=complex)
    for b in range(m):
        X = np.fft.rfft(x[b * hop:b * hop + n] * w)
        X[1::2] *= -1.0
        span = first[0] + np.arange(width)
        Yr += X[span] * np.exp(-1j * theta[b] * span / u[0])
    assert shape_error(Yr, 0) > 1e-3


def test_the_scatter_of_a_weakly_timed_reference_is_put_back():
    # a tone only about 23 dB over the noise in each block times the blocks with some scatter, which takes
    # exp(-h^2 var) from harmonic h in the vector sum: about 1 dB at h = 10. That loss is put back (lossDb), so
    # a tenth harmonic set at -5.00 dBc reads it, on average over four noises; without it, it reads about -6 dBc
    f = 997.0
    t = np.arange(FS) / FS
    # per-block SNR of 23 dB (HFT248D's NENBW 5.6512 bins [Heinzel 2002, D.3.9, eq. 195])
    sigma = math.sqrt(16384 / (4 * 5.6512 * 10 ** 2.3))
    reads = []
    for seed in range(4):
        rng = np.random.default_rng(seed)
        x = np.cos(2 * np.pi * f * t + 0.3) + 10 ** (-5.0 / 20) * np.cos(2 * np.pi * 10 * f * t + 1.1) + \
            sigma * rng.standard_normal(len(t))
        r = TB.turnback(x, FS, f)
        h10 = r["lines"][9]
        assert h10["h"] == 10 and not h10["reference"] and 0.8 < h10["lossDb"] < 1.3, h10
        reads.append(h10["dbc"])
    assert float(np.mean(reads)) == pytest.approx(-5.0, abs=0.25), reads


def test_a_line_of_another_kind_in_a_harmonics_lobe_is_marked_shared():
    sig = _sine()
    f = sig.lines[0].freq
    left, _ = _play(sig, T27_S)
    r = TB.turnback(left, FS, f, others=[3.0 * f + 30.0])      # a line 30 Hz from the third harmonic
    assert r["lines"][2]["shared"] and not r["lines"][1]["shared"]


def test_a_line_whose_lobe_overlaps_a_harmonics_is_shared():
    # two lobes of +/-11 bins (HFT248D's first zero [Heinzel 2002, D.3.9]) overlap while their centres stand under 2 x
    # 11 + 2 bins apart. A line on the DAC's clock 12.8 bins from the third harmonic, 30 dB over it, adds to its lobe:
    # it is shared, not read as the harmonic's own level. Further out it neither shares nor moves the harmonic
    f = 997.0
    t = np.arange(FS) / FS
    rng = np.random.default_rng(5)
    base = np.cos(2 * np.pi * f * t + 0.3) + 1e-6 * np.cos(2 * np.pi * 3 * f * t + 1.0) + 1e-9 * rng.standard_normal(FS)
    lobe = S.LOBE_BINS["hft248d"]

    def with_line(d):
        return base + 10 ** (-90 / 20) * np.cos(2 * np.pi * (3 * f + d) * t + 0.2)

    # a record too short for longer blocks (four of about 16000 frames): 150 Hz is some 12.5 bins, inside; 400 Hz
    # some 33, clear
    short = 25000
    for d, shared in ((150.0, True), (400.0, False)):
        r = TB.turnback(with_line(d)[:short], FS, f, others=[3 * f + d])
        bins = d * r["blockFrames"] / FS
        assert (bins <= 2 * lobe + 2) is shared, (d, bins)
        h3 = r["lines"][2]
        assert h3["shared"] is shared, (d, bins, h3)
        if not shared:
            assert h3["dbc"] == pytest.approx(-120.0, abs=0.05), (d, h3)
    # a record long enough: the blocks are lengthened until the line 150 Hz off stands clear of the harmonic's lobe
    # with noise between (block_length's `apart`), and the harmonic reads its own level
    r = TB.turnback(with_line(150.0), FS, f, others=[3 * f + 150.0])
    assert 150.0 * r["blockFrames"] / FS >= 2 * (lobe + 2) + TB.SPACING_GAP_BINS
    h3 = r["lines"][2]
    assert not h3["shared"] and h3["dbc"] == pytest.approx(-120.0, abs=0.05), h3


def test_low_tones_are_turned_back_at_the_programs_reading_length():
    # [design 8.6] serves every signal with a tone: at the program's 1.4 s reading, a 41 Hz tone's record (2 s) holds
    # four blocks once they are shortened to fit, and a 20 Hz tone's (1.8 s) two blocks of the shortest length that
    # keeps its harmonics two lobes and SPACING_GAP_BINS apart
    lobe = S.LOBE_BINS["hft248d"] + 2
    for f, blocks in ((41.0, TB.MIN_BLOCKS), (60.0, TB.MIN_BLOCKS), (20.0, TB.MIN_BLOCKS_SHORT)):
        sig = signals.make(spec("sine", 48000, level=-1.0, freq=f))
        frames = RUN.record_frames(T.ACQUISITION_S_DEFAULT, sig, FS)
        n = TB.block_length(FS, f, frames=frames)
        assert TB.block_count(frames, n) >= blocks, (f, n, frames)
        assert f * n / FS >= 2 * lobe + TB.SPACING_GAP_BINS and n % TB.NICE == 0, (f, n)
    # a record that holds its four power-of-two blocks keeps them
    assert TB.block_length(FS, 997.0, frames=FS) == TB.block_length(FS, 997.0)


def test_bad_arguments_and_refusals():
    sig = _sine()
    f = sig.lines[0].freq
    left, right = _play(sig, 0.3)
    with pytest.raises(ValueError):
        TB.turnback(np.stack([left, right], axis=1), FS, f)
    with pytest.raises(ValueError):
        TB.turnback(left, FS, f, window="rect")                 # side lobes not far down
    with pytest.raises(ValueError):
        TB.turnback(left, FS, -1.0)
    with pytest.raises(Refused) as e:
        TB.turnback(left[:6000], FS, f)                         # not two blocks of the shortest length allowed
    assert e.value.code == "record_short" and e.value.words
    noise = np.random.default_rng(3).standard_normal(FS) * 1e-6
    with pytest.raises(Refused) as e:
        TB.turnback(noise, FS, f)                               # no tone to time the blocks by
    assert e.value.code == "no_strong_line" and "over the noise in each block" in e.value.words


# ---------------------------------------------------------------------------------------------------------------------
# [design T27, 10.4 K5] against the resampling method, through dac.run.analyse_part, at offsets of [design T3]
# ---------------------------------------------------------------------------------------------------------------------

# More of [design T3] (label: tone Hz, ppm, drift ppm/s, wander ppm, seconds; None is the program's reading length, 1.4
# s, as dac.run.record_frames sizes the capture): the lowest tones at that length, the highest, the largest offset the
# other way, and slow random wander
T3_MORE = (("41 Hz", 41.0, -50.0, 0.0, 0.0, None), ("20 Hz", 20.0, 0.01, 0.0, 0.0, None),
           ("20 kHz", 20000.0, 200.0, 0.0, 0.0, 1.1), ("-1000 ppm", 997.0, -1000.0, 0.0, 0.0, 1.1),
           ("wander", 997.0, 37.0, 0.0, 2.0, 1.1))


def _reading_s(sig, seconds):
    return seconds if seconds is not None else RUN.record_frames(T.ACQUISITION_S_DEFAULT, sig, FS) / FS


@pytest.fixture(scope="module")
def t3_parts():
    sig = _sine()
    amp = sig.lines[0].amp
    kw = {"a2": _a2_for(-110.0, amp), "a3": _a3_for(-100.0, amp)}
    out = {f"{ppm} ppm": _part("t1", sig, ppm=ppm, drift_ppm_per_s=drift, **kw) for ppm, drift in T3_SUBSET}
    for label, f, ppm, drift, wander, seconds in T3_MORE:
        s = _sine(freq=f)
        a = s.lines[0].amp
        out[label] = _part("t1", s, _reading_s(s, seconds), ppm=ppm, drift_ppm_per_s=drift, wander_ppm=wander,
                           a2=_a2_for(-110.0, a), a3=_a3_for(-100.0, a))
    return out


def test_t27_the_two_methods_agree_at_offsets_of_t3(t3_parts):
    assert {"41 Hz", "20 Hz", "20 kHz", "-1000 ppm", "wander"} <= set(t3_parts)
    for ppm, part in t3_parts.items():
        assert part.split is not None and part.capture.meta["analysis"]["fit"] == "own", ppm
        res = meas.run("turnback.k5_methods", _inp({"t1": part}))
        _readable(res)
        assert [c.word for c in res.checks] == ["confirmed"], (ppm, res.checks)
        assert res.checks[0].name == "two two-clock methods: t1"
        for ch in "LR":
            (tone,) = res.record["methods"]["parts"]["t1"]["channels"][ch]
            assert tone["turnback"] is not None and tone["turnback"]["blocks"] >= 2, (ppm, ch, tone)
            rows = {r["h"]: r for r in tone["lines"]}
            for h, want in ((2, -110.0), (3, -100.0)):
                row = rows[h]
                assert row["compared"], (ppm, ch, row)
                assert abs(row["diffDb"]) <= T.METHODS_TOL_DB, (ppm, ch, row)
                # both read the level set ([design T3]'s harmonic tolerance, a starting value [design 15.2])
                assert row["turnbackDbc"] == pytest.approx(want, abs=T.OFFSET_TOL_HARMONIC_DB), (ppm, ch, row)
                assert row["resamplingDbc"] == pytest.approx(want, abs=T.OFFSET_TOL_HARMONIC_DB), (ppm, ch, row)
            # nothing planted above the third: those lines are too weak to compare
            top = max(rows)
            assert top >= 4 and not rows[top]["compared"] and "over the noise in its lobe" in rows[top]["why"]
            r = res.reading(f"methodsDiff:t1", ch)
            assert r.value is not None and abs(r.value) <= T.METHODS_TOL_DB and r.unit == "dB"
        # traces of both methods for the graph
        keys = {s.key for s in res.series}
        assert any(k.endswith(":resampling") for k in keys) and any(k.endswith(":turnback") for k in keys)
        assert all(s.view == TB.VIEW and s.y_unit == "dBc" for s in res.series)
        assert "agree within 0.5 dB" in res.summary


def test_a_planted_disagreement_is_reported_failed():
    # the resampling method given a wrong fit (pilots that put the DAC 200 ppm off where it is not): its lines no
    # longer sit on the grid's bins and its harmonics read high; the turned-back blocks, sharing nothing with the fit,
    # read them true. [design Decision 16]: the disagreement is reported
    sig = _sine()
    amp = sig.lines[0].amp
    wrong = ClockFit.of(FS, 48000, ppm=200.0, source="pilots: a wrong fit, planted")
    part = _part("t1", sig, fit=wrong, a2=_a2_for(-110.0, amp), a3=_a3_for(-100.0, amp))
    assert part.capture.meta["analysis"]["fit"] == "given"
    res = meas.run("turnback.k5_methods", _inp({"t1": part}))
    _readable(res)
    (c,) = res.checks
    assert c.word == "failed", c
    assert "Decision 16" in c.detail and "by resampling (8.2)" in c.detail and "turned back (8.6)" in c.detail
    assert abs(c.figures["largestDiffDb"]) > T.METHODS_TOL_DB
    for ch in "LR":
        r = res.reading("methodsDiff:t1", ch)
        assert abs(r.value) > T.METHODS_TOL_DB
    assert "disagree" in res.summary and "Decision 16" in res.summary


def test_a_wrong_fit_on_a_dac_with_no_harmonics_is_failed():
    # the likeliest fault of the resampling method: a wrong fit on a clean DAC. Its harmonics then read at -117 dBc
    # (2 ppm) or higher, while the turned-back blocks read nothing over their noise. A line the resampling method
    # puts 20 dB or more over the noise in the turned-back lobe is compared even though the turned-back sum has it
    # under its noise, and the two disagree
    sig = _sine()
    for ppm in (2.0, 20.0):
        part = _part("t1", sig, fit=ClockFit.of(FS, 48000, ppm=ppm, source="pilots: a wrong fit, planted"))
        res = meas.run("turnback.k5_methods", _inp({"t1": part}))
        _readable(res)
        (c,) = res.checks
        assert c.word == "failed", (ppm, c)
        rows = {r["h"]: r for t in res.record["methods"]["parts"]["t1"]["channels"]["L"] for r in t["lines"]}
        h2 = rows[2]
        assert h2["compared"] and h2["overNoiseDb"] < T.METHODS_MIN_OVER_NOISE_DB, h2
        assert h2["resamplingOverLobeNoiseDb"] >= T.METHODS_MIN_OVER_NOISE_DB and h2["diffDb"] < -T.METHODS_TOL_DB


# [design T27] and K5 for tone pairs ([design 10.4 K5]: "for tones and tone pairs"), at the program's reading length,
# through a cubic nonlinearity: their products and the other tone's harmonics lie near some harmonics, and the DAC's
# images near others
PAIRS = (("mod", 37.0), ("700-1700", 1000.0), ("hf", 37.0))


@pytest.fixture(scope="module")
def pair_parts():
    out = {}
    for name, ppm in PAIRS:
        sig = signals.make(spec("pair", 48000, params={"name": name}))
        amp = max(ln.amp for ln in sig.lines)
        out[name] = _part("t1", sig, _reading_s(sig, None), ppm=ppm, a3=_a3_for(-100.0, amp))
    return out


def test_t27_pairs_agree_and_shared_lines_are_not_compared(pair_parts):
    for name, part in pair_parts.items():
        res = meas.run("turnback.k5_methods", _inp({"t1": part}))
        _readable(res)
        assert [c.word for c in res.checks] == ["confirmed"], (name, res.checks)
        for ch in "LR":
            tones = res.record["methods"]["parts"]["t1"]["channels"][ch]
            assert len(tones) == 2 and all(t["turnback"] is not None for t in tones), \
                (name, ch, [t["why"] for t in tones])
            for t in tones:
                for r in t["lines"]:
                    if r["compared"]:
                        assert abs(r["diffDb"]) <= T.METHODS_TOL_DB, (name, ch, t["toneHz"], r)
            # each pair's lower tone: its third harmonic, set at -100 dBc, compared and agreeing
            h3 = next(r for r in tones[0]["lines"] if r["h"] == 3)
            assert h3["compared"] and h3["turnbackDbc"] == pytest.approx(-100.0, abs=T.OFFSET_TOL_HARMONIC_DB), h3
    # the "mod" pair's image of 41 Hz about 48 kHz, 47959 Hz, lies 1 Hz from the sixth harmonic of 7993 Hz: shared,
    # never compared (it read some 50 dB apart by the two methods when it was)
    res = meas.run("turnback.k5_methods", _inp({"t1": pair_parts["mod"]}))
    hi = res.record["methods"]["parts"]["t1"]["channels"]["L"][1]
    h6 = next(r for r in hi["lines"] if r["h"] == 6)
    assert hi["toneHz"] == pytest.approx(7993.0) and h6["shared"] and not h6["compared"], h6
    assert h6["turnbackDbc"] - h6["resamplingDbc"] > 10.0      # the image is in the turned-back lobe


def test_a_part_with_a_tone_that_could_not_be_read_says_cannot_tell(pair_parts, monkeypatch):
    # the "hf" pair's two tones both agree; when the turned-back method cannot read the lower one, half the signal is
    # unchecked and the part's word says so, with that tone's reason in the detail
    res = meas.run("turnback.k5_methods", _inp({"t1": pair_parts["hf"]}))
    assert res.checks[0].word == "confirmed"
    real = TB.turnback

    def refuse_low(x, fs, f0, *a, **kw):
        if f0 < 19000.0:
            raise Refused("record_short", "The record is too short for this tone (planted).")
        return real(x, fs, f0, *a, **kw)

    monkeypatch.setattr(TB, "turnback", refuse_low)
    res = meas.run("turnback.k5_methods", _inp({"t1": pair_parts["hf"]}))
    _readable(res)
    (c,) = res.checks
    assert c.word == "cannot tell", c
    assert "planted" in c.detail and "agree within" in c.detail
    assert "cannot tell on t1" in res.summary
    # the upper tone's largest difference is not the channel's or the part's: with the lower tone unread, the largest
    # difference is not known
    for ch in "LR":
        r = res.reading("methodsDiff:t1", ch)
        assert r.is_dash and "planted" in r.reason, r
    assert "largestDiffDb" not in c.figures, c.figures


def test_weak_lines_give_cannot_tell():
    # a clean DAC with a noisy output: no harmonic stands 20 dB over the noise in its lobe
    sig = _sine()
    part = _part("t1", sig, noise_v=20e-6)
    res = meas.run("turnback.k5_methods", _inp({"t1": part}))
    _readable(res)
    assert [c.word for c in res.checks] == ["cannot tell"]
    for ch in "LR":
        r = res.reading("methodsDiff:t1", ch)
        assert r.is_dash and "over the noise in its lobe" in r.reason
    # a tone too weak to time the blocks by: cannot tell, with the turned-back method's own words
    quiet = _sine(level=-140.0)
    part = _part("t1", quiet, 1.1, fit=ClockFit.of(FS, 48000, source="pilots: the session's"))
    res = meas.run("turnback.k5_methods", _inp({"t1": part}))
    _readable(res)
    assert [c.word for c in res.checks] == ["cannot tell"], res.checks
    assert "could not be turned back" in res.checks[0].detail


def test_parts_without_a_grid_or_a_tone():
    sig = _sine()
    rng = np.random.default_rng(1)
    n = 48000
    cap = Capture(fs=48000, left=rng.standard_normal(n) * 1e-6, right=rng.standard_normal(n) * 1e-6, input_range=0,
                  overloaded=False, spec=sig.spec, digest=sig.digest, meta={})
    part = RUN.analyse_part("t1", sig, cap)
    assert part.grid is None
    why = cap.meta["analysis"]["why"]
    res = meas.run("turnback.k5_methods", _inp({"t1": part}))
    _readable(res)
    assert res.checks[0].word == "cannot tell" and why[0].rstrip(".") in res.checks[0].detail
    r = res.reading("methodsDiff:t1", "L")
    assert r.is_dash and r.reason.startswith(TB.NOT_ANALYSED)
    # no part with a tone at all: one dash with its reason
    res = meas.run("turnback.k5_methods", _inp({}))
    _readable(res)
    assert not res.checks and res.readings[0].is_dash and res.readings[0].reason == TB.NO_TONE


def test_registered_and_constants_are_the_thresholds_own():
    assert meas.MODULES["turnback"] == "dac.clock.turnback"
    assert meas.get("turnback.k5_methods") is TB.k5_methods
    assert TB.METHODS_TOL_DB is T.METHODS_TOL_DB and TB.METHODS_MIN_OVER_NOISE_DB is T.METHODS_MIN_OVER_NOISE_DB
    # the block length puts the harmonics four lobes apart, with room for the noise beside each
    n = TB.block_length(FS, 997.0)
    assert 997.0 / (FS / n) >= TB.SPACING_LOBES * (S.LOBE_BINS["hft248d"] + 2) and n & (n - 1) == 0


def test_the_method_shares_nothing_with_the_first():
    # [design 8.6]: the turned-back method reads the raw capture with nothing of the fit, the resampler or the
    # simulator; only K5's comparison reads the resampling method's split (dac.clock.coherent), on its own side
    tree = ast.parse((Path(__file__).resolve().parent.parent / "dac" / "clock" / "turnback.py").read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.update(f"{node.module}.{a.name}" for a in node.names)
    for bad in ("dac.clock.fit", "dac.clock.resample", "dac.clock.blocks", "dac.sim", "dac.run", "app", "scipy"):
        assert not any(m == bad or m.startswith(bad + ".") for m in mods), (bad, mods)
    # and turnback() itself never touches the split's module
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "turnback")
    names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    assert "_CO" not in names
