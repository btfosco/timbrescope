"""The two clocks' fit [design 8.1; design T3], block phases [design 7.3, 8.4], pilots and alignment [design 8.5]:
dac.clock.fit against the simulated DAC on its own clock (dac.sim), captured with the analyzer's floor. The fit
itself is the program's own method [design 8.1]; the Cramer-Rao bounds it is held to are computed here by the
textbook formula for tones of unknown phase in white noise.

Tolerances. The fitted offset must be within 1e-4 ppm of the truth and the drift within 10 %, except where the noise
alone sets a wider bound: then six times the Cramer-Rao bound of the case (computed here from the tones' levels, the
noise and the record, both channels), stated per case by crb() below. At a 2 s record of 48 kHz capture with the
analyzer's floor of -116 dBV, the 20 Hz and 41 Hz tones are noise-limited for the drift (one part in 10^4 ppm per
second is about 1 bound at 20 Hz); 997 Hz and 20 kHz meet the plain figures by orders of magnitude.
"""
import math

import numpy as np
import pytest

from dac import model as M
from dac import thresholds as T
from dac.checkvalues import B
from dac.clock import fit as F
from dac.errors import Refused
from dac.signals import make
from dac.sim.dac import SimulatedDac, capture, lines_of

FS = 48000
RATE = 48000
REC = 2 * FS                 # a 2 s record ([design T3]: drift inside a 2 s record)
T0 = 1.0                     # capture starts a second after the play: the sharp filter's start has rung down
FLOOR_DBV = -116.0           # dac.sim.capture's analyzer floor in 20 Hz to 20 kHz
FULL_V = 2.0                 # the simulated DAC's full scale, volts RMS
PPM_TOL = 1e-4               # [design T3]: the fitted offset, ppm (a tolerance this file fixes)
DRIFT_SHARE = 0.10           # [design T3]: the fitted drift, a share of the truth (a tolerance this file fixes)
TIMES_CRB = 6.0              # where the noise sets the bound: this many times the Cramer-Rao bound


def _sig(kind, freq=None, level=-1.0, rate=RATE, **params):
    kw = {"params": params} if params else {}
    if kind == "pair":
        return make(M.spec("pair", rate, **kw))
    return make(M.spec(kind, rate, freq=freq, level=level, **kw))


def _played(sig, start_s=0.0, **dac_kw):
    d = SimulatedDac(**dac_kw)
    d.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=start_s)
    return d


def _sigma_v(noise_v=0.0, fs=FS):
    """The white noise per capture sample: the analyzer's floor plus the DAC's own, each given in 20 Hz to 20 kHz."""
    floor = 10.0 ** (FLOOR_DBV / 20.0)
    return math.sqrt(floor ** 2 + noise_v ** 2) * math.sqrt((fs / 2.0) / 19980.0)


def crb(lines, n=REC, sigma=None, drift=True, channels=2, fs=FS):
    """The Cramer-Rao bounds of (offset at capture frame 0 in ppm, drift in ppm per s) for tones [(peak volts, Hz)]
    on each of `channels` channels, white noise sigma per sample, the phases unknown (each tone's own)."""
    sigma = _sigma_v(fs=fs) if sigma is None else sigma
    u = (np.arange(n) - (n - 1) / 2.0) / fs
    g = np.stack([u, u * u]) - np.stack([u, u * u]).mean(axis=1, keepdims=True)
    info = np.zeros((2, 2))
    for a, f in lines:
        info += channels * (a * a / (2 * sigma * sigma)) * (2 * math.pi * f) ** 2 * (g @ g.T)
    sc = (n - 1) / 2.0 / fs
    if not drift:
        return 1e6 / math.sqrt(info[0, 0]), 0.0
    cov = np.linalg.inv(info)
    v = np.array([1.0, -2.0 * sc])
    return 1e6 * math.sqrt(v @ cov @ v), 2e6 * math.sqrt(cov[1, 1])


def _tones(sig):
    """(peak volts, Hz) of each distinct tone of a signal, as the DAC plays it (sharp filter: flat in the band)."""
    out = {}
    for ln in sig.lines:
        out[ln.freq] = ln.amp * FULL_V * math.sqrt(2.0)
    return [(a, f) for f, a in out.items()]


def _check(sig, ppm, drift, *, joint=True, tones=None, noise_v=0.0, case="", fs=FS, rec=REC):
    d = _played(sig, ppm=ppm, drift_ppm_per_s=drift, noise_v=noise_v)
    left, right = capture(d, fs, T0, rec)
    cf = F.fit(left, right, fs, sig.spec.rate, sig.lines, joint=joint)
    s_ppm, s_drift = crb(tones or _tones(sig), n=rec, sigma=_sigma_v(noise_v, fs), fs=fs)
    tol_ppm = max(PPM_TOL, TIMES_CRB * s_ppm)
    tol_drift = max(DRIFT_SHARE * abs(drift), TIMES_CRB * s_drift)
    true_ppm = ppm + drift * T0          # the DAC's offset at capture frame 0: the drift ran for T0 before it
    assert abs(cf.ppm - true_ppm) <= tol_ppm, (case, cf.ppm - true_ppm, tol_ppm)
    assert abs(cf.drift_ppm_per_s - drift) <= tol_drift, (case, cf.drift_ppm_per_s - drift, tol_drift)
    return cf, d


def _a0_err(cf, d, mod_s):
    true = float(d.dac_time(T0) - d.dac_time(0.0))
    return (cf.a[0] - true + mod_s / 2.0) % mod_s - mod_s / 2.0


# ---------------------------------------------------------------------------------------------------------- [design T3]

def test_every_offset_at_997_hz():
    sig = _sig("sine", 997.0)
    f = sig.lines[0].freq
    for ppm in T.OFFSETS_PPM:
        cf, d = _check(sig, ppm, 0.01, case=ppm)
        assert cf.source == "tone 997 Hz"
        assert cf.fs_capture == FS and cf.rate == RATE
        # a0 agrees with the signal as sent, modulo one cycle for a single tone
        assert abs(_a0_err(cf, d, 1.0 / f)) < 1e-9, ppm


def test_every_offset_at_20_khz_converges_from_the_nominal_ratio():
    sig = _sig("sine", 20000.0)
    for ppm in T.OFFSETS_PPM:
        _check(sig, ppm, 0.1, case=ppm)


def test_tones_and_drifts():
    """20 Hz, 41 Hz, 997 Hz, 20 kHz and the 41 + 7993 Hz pair at drifts of 0.001, 0.01 and 0.1 ppm per second, each case
    at one of [design T3]'s offsets in turn (the non-round ones among them). The tolerances, by case: offset 1e-4 ppm
    and drift 10 % at 997 Hz, 20 kHz and the pair; at 20 Hz and 41 Hz the drift's bound is the noise's (crb())."""
    sigs = [_sig("sine", 20.0), _sig("sine", 41.0), _sig("sine", 997.0), _sig("sine", 20000.0), _sig("pair", name="mod")]
    offsets = [p for p in T.OFFSETS_PPM if p != 0]
    i = 0
    for sig in sigs:
        for drift in (0.001, 0.01, 0.1):
            ppm = offsets[i % len(offsets)]
            i += 1
            _check(sig, ppm, drift, case=(sig.spec.kind, sig.lines[0].freq, ppm, drift))
    # the noise-limited cases really are: the 20 Hz drift bound is wider than 10 % of 0.001 ppm/s
    assert TIMES_CRB * crb(_tones(sigs[0]))[1] > DRIFT_SHARE * 0.001
    assert TIMES_CRB * crb(_tones(sigs[2]))[1] < DRIFT_SHARE * 0.001


def test_the_specifications_capture_rate_with_a_44k1_dac_at_the_largest_offsets():
    """[design 7.1]'s 192 kHz capture of a 44.1 kHz DAC, [design T3]'s +-1000 ppm, for 20 kHz and the 41 + 7993 Hz pair,
    from a 0.5 s record; and 20 Hz at +-1000 ppm (2 s at 48 kHz). Tolerances as [design T3] (1e-4 ppm, drift 10 %), or
    six times the bound where the noise sets it (crb())."""
    for sig in (_sig("sine", 20000.0, rate=44100), _sig("pair", rate=44100, name="mod")):
        for ppm in (1000.0, -1000.0):
            _check(sig, ppm, 0.1, fs=192000, rec=96000, case=(sig.spec.kind, sig.lines[-1].freq, ppm))
    low = _sig("sine", 20.0)
    for ppm in (1000.0, -1000.0):
        _check(low, ppm, 0.1, case=(20.0, ppm))


def test_joint_fit_uses_both_lines_of_an_equal_pair():
    """[design 8.1]: "all components fitted jointly". In the 19 + 20 kHz pair the two lines are equal, so each carries
    about as much timing (least squares weighs a line by its power times f^2: 361 to 400). Planted: the 19 kHz line
    arrives on a ratio 0.5 ppm off the 20 kHz line's. The joint fit lands 361 / 761 = 0.474 of the way from the 20 kHz
    line's offset to the 19 kHz line's; the fit by the highest line alone stays on the 20 kHz line's."""
    sig = _sig("pair", name="19-20k")
    f19, f20 = sorted({ln.freq for ln in sig.lines})
    share = f19 ** 2 / (f19 ** 2 + f20 ** 2)
    ppm, apart = -50.0, 0.5
    t = np.arange(REC) / FS
    rng = np.random.default_rng(9)
    chans = []
    for ph in (0.4, 1.9):
        x = np.zeros(REC)
        for ln in sig.lines:
            if ln.channel == "L":
                p = ppm + (apart if ln.freq == f19 else 0.0)
                x += ln.amp * math.sqrt(2.0) * np.cos(2.0 * math.pi * ln.freq * (1.0 + p * 1e-6) * t + ph)
        chans.append(x + 1e-6 * rng.standard_normal(REC))
    joint = F.fit_report(chans[0], chans[1], FS, RATE, sig.lines, joint=True)
    hr = F.fit_report(chans[0], chans[1], FS, RATE, sig.lines, joint=False)
    assert joint.clock.source == "joint" and joint.timed_hz == (f19, f20)
    assert hr.timed_hz == (f20,) and hr.reference_hz == f20 and hr.clock.source.startswith("tone ")
    assert abs(hr.clock.ppm - ppm) < 1e-3, hr.clock.ppm
    where = (joint.clock.ppm - ppm) / apart
    assert abs(where - share) < 0.02, (where, share)


def test_non_round_offset_without_drift():
    sig = _sig("sine", 997.0)
    d = _played(sig, ppm=271.828)
    left, right = capture(d, FS, T0, REC)
    cf = F.fit(left, right, FS, RATE, sig.lines, drift=False)
    assert cf.a[2] == 0.0
    assert abs(cf.ppm - 271.828) < PPM_TOL


def test_joint_fit_on_the_pair_is_not_thrown_by_the_stronger_low_tone():
    """[design 8.1]: never the strongest alone. 41 Hz is 12 dB over 7993 Hz [AES17 6.3.6], but carries 49 times less
    timing. With a noisy DAC the 41 Hz tone alone times the
    clock badly; the joint fit follows 7993 Hz and stays within its bound."""
    sig = _sig("pair", name="mod")
    tones = _tones(sig)
    (a41, f41), (a8k, f8k) = sorted(tones, key=lambda t: t[1])
    assert abs(20 * math.log10(a41 / a8k) - 12.04) < 0.01
    noise = 1e-4                                    # the DAC's own noise, V RMS in 20 Hz to 20 kHz
    sigma = _sigma_v(noise)
    s_joint = crb(tones, sigma=sigma)[0]
    s_8k = crb([(a8k, f8k)], sigma=sigma)[0]
    s_41 = crb([(a41, f41)], sigma=sigma)[0]
    assert s_41 > 40 * s_8k                         # the strongest alone would time the clock 49 times worse
    ppm, drift = -123.7, 0.01
    d = _played(sig, ppm=ppm, drift_ppm_per_s=drift, noise_v=noise)
    left, right = capture(d, FS, T0, REC)
    true = ppm + drift * T0
    joint = F.fit(left, right, FS, RATE, sig.lines, joint=True)
    high = F.fit(left, right, FS, RATE, sig.lines, joint=False)
    low = F.fit(left, right, FS, RATE, [ln for ln in sig.lines if ln.freq == f41])
    assert joint.source == "joint"
    assert high.source == "tone 7993 Hz"
    assert low.source == "tone 41 Hz"
    assert abs(joint.ppm - true) < TIMES_CRB * s_joint
    assert abs(high.ppm - true) < TIMES_CRB * s_8k
    assert abs(joint.ppm - high.ppm) < s_8k            # the low tone moves the joint fit by a small part of the bound
    assert abs(low.ppm - true) > abs(joint.ppm - true)  # the strongest alone is further out


def test_phase_origin_of_a_pair_agrees_with_the_signal_as_sent():
    """Captured from an odd moment, the pair's a0 is the DAC time of capture frame 0 modulo the signal's period (the
    cross-correlation picks the right cycle of 7993 Hz among 7993 in the period), not modulo one cycle of it."""
    sig = _sig("pair", name="mod")
    tp = sig.period / RATE
    for t0, ppm in ((1.37, 50.0), (2.718, -1000.0)):
        d = _played(sig, ppm=ppm, drift_ppm_per_s=0.01)
        left, right = capture(d, FS, t0, REC)
        rep = F.fit_report(left, right, FS, RATE, sig.lines)
        cf = rep.clock
        assert rep.a0_modulo_s == pytest.approx(tp, rel=1e-12)     # 41 and 7993 cycles share no factor
        true = float(d.dac_time(t0) - d.dac_time(0.0))
        err = (cf.a[0] - true + tp / 2) % tp - tp / 2
        assert abs(err) < 1e-9, (t0, err)
        assert 0.0 <= cf.a[0] < tp


def test_phase_origin_is_given_modulo_the_lines_own_repeat():
    """The 19 + 20 kHz pair at 48 kHz has 1632 and 1718 cycles in its period: both even, so its lines repeat every
    half period and nothing in the capture tells the two halves apart. a0 is given modulo that half (and says so),
    right modulo it from every start, never a half period out of a range the caller can't tell is ambiguous."""
    sig = _sig("pair", name="19-20k")
    tp = sig.period / RATE
    g = math.gcd(*{int(ln.cycles) for ln in sig.lines})
    assert g == 2
    span = tp / g
    for t0 in (1.3, 1.37, 2.718, 1.0 + 0.6 * tp):
        d = _played(sig, ppm=50.0, drift_ppm_per_s=0.01)
        left, right = capture(d, FS, t0, FS)
        rep = F.fit_report(left, right, FS, RATE, sig.lines)
        assert rep.a0_modulo_s == pytest.approx(span, rel=1e-12)
        true = float(d.dac_time(t0) - d.dac_time(0.0))
        err = (rep.clock.a[0] - true + span / 2) % span - span / 2
        assert abs(err) < 1e-9, (t0, err)
        assert 0.0 <= rep.clock.a[0] < span, (t0, rep.clock.a[0], span)
    # a single tone: one cycle
    one = _sig("sine", 997.0)
    d = _played(one, ppm=3.0)
    left, right = capture(d, FS, T0, FS)
    assert F.fit_report(left, right, FS, RATE, one.lines).a0_modulo_s == pytest.approx(1.0 / one.lines[0].freq)


def test_unity():
    u = F.unity(192000, 44100)
    assert u.a == (0.0, 1.0, 0.0)
    assert u.ppm == 0.0 and u.drift_ppm_per_s == 0.0
    assert u.source == "unity" and u.fs_capture == 192000 and u.rate == 44100
    k = np.array([0.0, 1.0, 192000.0])
    assert np.allclose(u.dac_time(k), k / 192000.0, rtol=0, atol=1e-15)
    assert np.allclose(u.capture_frame(u.dac_time(k)), k, rtol=0, atol=1e-9)


# -------------------------------------------------------------------------------------------- block phases [design 8.4]

def test_block_phases_level_phase_and_a_planted_slip():
    sig = _sig("sine", 997.0)
    d = _played(sig, ppm=37.3, drift_ppm_per_s=0.01)
    left, right = capture(d, FS, T0, REC)
    rep = F.fit_report(left, right, FS, RATE, sig.lines)
    cf = rep.clock
    bp = F.block_phases(left, FS, sig.lines[0].freq, cf, 0.17, interference=rep.interference_hz)
    # each block the whole number of the tone's cycles nearest 0.17 s [design errata E19]
    cycle = FS / (sig.lines[0].freq * cf.a[1])
    blk = round(round(0.17 * FS / cycle) * cycle)
    nb = REC // blk
    assert len(bp["t"]) == len(bp["phase"]) == len(bp["level"]) == len(bp["time_s"]) == nb
    assert abs(bp["t"][0] - (blk - 1) / 2 / FS) < 1e-12
    peak = sig.lines[0].amp * FULL_V * math.sqrt(2)
    assert np.all(np.abs(20 * np.log10(bp["level"] / peak)) < 0.001)
    # a0 consistent with the signal as sent: each block's phase is the line's phase as sent (0 for the sine)
    assert np.all(np.abs(np.angle(np.exp(1j * (bp["phase"] - sig.lines[0].phase)))) < 1e-5)
    assert float(np.sqrt(np.mean(bp["time_s"] ** 2))) < 1e-10
    assert abs(cf.sigma_s - float(np.sqrt(np.mean(bp["time_s"] ** 2)))) < 1e-15
    # one capture sample lost half way: every later block reads one capture frame ahead of the earlier ones
    slipped = np.delete(left, REC // 2 + 1234)
    bs = F.block_phases(slipped, FS, sig.lines[0].freq, cf, 0.17)
    step = bs["time_s"][-1] - bs["time_s"][0]
    assert abs(step - 1.0 / FS) < 0.01 / FS, step


def test_block_phases_needs_the_other_strong_lines_alongside():
    """Without a window a block leaks the pair's 41 Hz into 7993 Hz's phase; fitted alongside, it does not."""
    sig = _sig("pair", name="mod")
    d = _played(sig, ppm=-50.0)
    left, right = capture(d, FS, T0, REC)
    cf = F.fit(left, right, FS, RATE, sig.lines)
    plain = F.block_phases(left, FS, 7993.0, cf, 0.17)
    both = F.block_phases(left, FS, 7993.0, cf, 0.17, others=[41.0])
    rms = lambda b: float(np.sqrt(np.mean(b["time_s"] ** 2)))
    assert rms(plain) > 1e-9
    assert rms(both) < 1e-11
    assert cf.sigma_s < 1e-11                           # fit() gives block_phases the other strong lines


def _hum(x, fs, hz, dbv, phase):
    k = np.arange(len(x))
    return x + 10.0 ** (dbv / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * hz * k / fs + phase)


def test_lines_on_other_clocks_beside_the_tone():
    """[design 8.3]: the ratio does not move mains hum or the USB frame rates. A 1 kHz line at -100 dBV, on the
    analyzer's clock, three hertz from a -1 dBFS 997 Hz tone at [design 7.1]'s 192 kHz: the offset stays within [design
    T3]'s 1e-4 ppm over a 1 s record, and sigma_s at what the noise gives (unmodelled, the line moved the offset by 8e-4
    ppm and sigma_s to 0.27 ns). The same line from a USB host whose clock is 100 ppm off (1000.1 Hz) too. And a 1 mV
    line at 1 kHz beside a -70 dBFS tone can't take the coarse search over (it gave 3071 ppm for 20)."""
    fs = 192000
    sig = _sig("sine", 997.0, rate=48000)
    ppm, drift = 20.0, 0.01
    d = _played(sig, ppm=ppm, drift_ppm_per_s=drift)
    left, right = capture(d, fs, T0, fs)
    true = ppm + drift * T0
    clean = F.fit(left, right, fs, 48000, sig.lines)
    for hz in (1000.0, 1000.1):
        rep = F.fit_report(_hum(left, fs, hz, -100.0, 0.3), _hum(right, fs, hz, -100.0, 1.1), fs, 48000, sig.lines)
        assert 1000.0 in rep.interference_hz and 50.0 in rep.interference_hz
        assert abs(rep.clock.ppm - true) < PPM_TOL, (hz, rep.clock.ppm - true)
        assert abs(rep.clock.drift_ppm_per_s - drift) < DRIFT_SHARE * drift, hz
        assert rep.clock.sigma_s < 5 * clean.sigma_s + 1e-12, (hz, rep.clock.sigma_s, clean.sigma_s)
        assert rep.unresolved_hz == ()
    # over 0.25 s (4 Hz bins) 1 kHz is within the fit's resolution of 997 Hz: not fitted alongside, and named
    # [design 8.3]
    short = F.fit_report(left[:fs // 4], right[:fs // 4], fs, 48000, sig.lines)
    assert 1000.0 in short.unresolved_hz and 1000.0 not in short.interference_hz
    weak =_sig("sine", 997.0, level=-70.0, rate=48000)
    d = _played(weak, ppm=ppm)
    left, right = capture(d, fs, T0, fs)
    cf = F.fit(_hum(left, fs, 1000.0, -60.0, 0.3), _hum(right, fs, 1000.0, -60.0, 1.1), fs, 48000, weak.lines,
               drift=False)
    assert abs(cf.ppm - ppm) < 0.05, cf.ppm
    # over 0.5 s (2 Hz bins) the 1 kHz line's lobe reaches the bins 997 Hz could peak in, and outweighs the tone
    # there: the tone is refused as too weak to time ([design 8.5], the pilots), never timed by the other line
    # (3009 ppm)
    left, right = left[:fs // 2], right[:fs // 2]
    with pytest.raises(Refused) as e:
        F.fit(_hum(left, fs, 1000.0, -60.0, 0.3), _hum(right, fs, 1000.0, -60.0, 1.1), fs, 48000, weak.lines,
              drift=False)
    assert e.value.code == "no_strong_line"


def test_interference_list_keeps_clear_of_the_signals_lines():
    got = F.interference_hz(48000, 48000, [997.0])
    assert got == sorted(got)
    assert set(got) == {50.0, 100.0, 150.0, 200.0, 250.0, 60.0, 120.0, 180.0, 240.0, 300.0, 1000.0, 8000.0}
    # a line within a bin of the record (1 Hz for 1 s) is not fitted alongside: it can't be told from the signal's
    assert 50.0 not in F.interference_hz(48000, 48000, [50.4])
    assert 50.0 in F.interference_hz(48000, 48000, [51.5])
    assert 1000.0 not in F.interference_hz(48000, 4800, [997.0])     # 0.1 s: 10 Hz bins
    # above the analyzer's own filter, nothing
    assert 8000.0 not in F.interference_hz(16000, 16000, [])


def test_sigma_grows_with_planted_slow_wander():
    """sigma_s is the RMS of the reference tone's block timings after the fit [design 8.4]: with slow wander planted it
    grows, and reads the wander the quadratic leaves, block-averaged, within 25 %."""
    sig = _sig("sine", 997.0)
    blk = round(0.17 * FS)
    nb = REC // blk
    sigmas = []
    for w in (0.0, 0.003, 0.03):
        d = _played(sig, ppm=12.3, drift_ppm_per_s=0.01, wander_ppm=w, wander_hz=1.0, seed=7)
        left, right = capture(d, FS, T0, REC)
        cf = F.fit(left, right, FS, RATE, sig.lines)
        sigmas.append(cf.sigma_s)
        if w:
            # the truth: the DAC's time less the best quadratic, averaged over each block
            k = np.arange(nb * blk)
            tau = d.dac_time(T0 + k / FS) - d.dac_time(T0)
            s = k / FS
            A = np.stack([np.ones_like(s), s, s * s], axis=1)
            res = tau - A @ np.linalg.lstsq(A, tau, rcond=None)[0]
            res = res.reshape(nb, blk).mean(axis=1)
            res -= res.mean()
            truth = float(np.sqrt(np.mean(res ** 2)))
            assert abs(cf.sigma_s / truth - 1.0) < 0.25, (w, cf.sigma_s, truth)
    assert sigmas[0] < 1e-11
    assert sigmas[1] > 20 * sigmas[0]
    assert sigmas[2] > 5 * sigmas[1]


# -------------------------------------------------------------------------------------------------- pilots [design 8.5]

def test_from_pilots_three_seconds_apart_with_drift():
    pilot = make(M.spec("pilot", RATE))
    assert abs(pilot.lines[0].freq - T.PILOT_HZ) < 1e-9
    ppm, drift = -123.7, 0.05
    d = SimulatedDac(ppm=ppm, drift_ppm_per_s=drift)
    one = int(T.PILOT_S * RATE)
    # pilot, two seconds of nothing, pilot: their centres 3 s apart
    d.play(rate=RATE, bits=24, frames=pilot.frames, lines=lines_of(pilot), start_s=0.0, length=one)
    d.play(rate=RATE, bits=24, frames=pilot.frames, lines=lines_of(pilot), start_s=3.0, length=one)
    n = 4 * FS
    left, right = capture(d, FS, 0.0, n)
    edge = FS // 10
    spans = ((edge, FS - edge), (3 * FS + edge, 4 * FS - edge))
    rep = F.pilots_report(np.stack([left, right], axis=1), FS, RATE, spans)
    cf = rep.clock
    assert cf == F.from_pilots(np.stack([left, right], axis=1), FS, RATE, spans)
    a = pilot.lines[0].amp * FULL_V * math.sqrt(2)
    s_ppm = crb([(a, T.PILOT_HZ)], n=FS - 2 * edge, drift=False)[0]
    assert abs(cf.ppm - ppm) < max(PPM_TOL, 10 * s_ppm)                # extrapolated to frame 0 from 0.5 s
    assert abs(cf.drift_ppm_per_s - drift) < DRIFT_SHARE * drift
    assert cf.source == "pilots"                                       # ClockFit's source when the pilots give it
    assert "3 s apart" in rep.note and "+0.15 ppm" in rep.note
    assert math.isnan(rep.a0_modulo_s)                                 # a0 is left for align()
    gap = 3.0
    moved = drift * gap * 1e-6                       # the ratio's change between the pilots
    # [design 8.5]: "the drift between the two as its bound". The assumption (dac.thresholds, [design 8.5]): the
    # timing by which a ratio that moved from the first pilot's value to the second's in one step departs from the
    # straight line between them at the second pilot, where the pilots' check reads it [design 7.3], the step taken
    # anywhere in the gap. Worked here from that model, not from the module's constant.
    t = np.linspace(0.0, gap, 300001)
    ends = []
    for at in np.linspace(0.0, gap, 41):
        step = np.where(t < at, 0.0, moved)
        dev = np.concatenate([[0.0], np.cumsum(((step - moved * t / gap)[1:] + (step - moved * t / gap)[:-1]) / 2
                                               * np.diff(t))])
        ends.append(abs(float(dev[-1])))
    bound = max(ends)
    assert bound == pytest.approx(moved * gap / 2.0, rel=1e-3)
    assert cf.sigma_s >= bound * 0.99
    assert cf.sigma_s < bound * 1.01 + 1e-11
    # one channel alone gives the same
    one_ch = F.from_pilots(left, FS, RATE, spans)
    assert abs(one_ch.ppm - cf.ppm) < 1e-3
    # interpolated across the gap, the DAC's time matches the truth to well under a nanosecond (a0 is 0: the
    # signal is placed by align())
    k = np.array([2.0 * FS])
    true = float(d.dac_time(2.0) - d.dac_time(0.0))
    assert abs(float(cf.dac_time(k)[0]) - true) < 1e-9


def test_from_pilots_refuses_a_span_with_no_pilot():
    pilot = make(M.spec("pilot", RATE))
    d = SimulatedDac(ppm=1.0)
    d.play(rate=RATE, bits=24, frames=pilot.frames, lines=lines_of(pilot), start_s=0.0, length=RATE)
    left, _ = capture(d, FS, 0.0, 3 * FS)
    with pytest.raises(Refused) as e:
        F.from_pilots(left, FS, RATE, ((4800, 43200), (2 * FS + 4800, 3 * FS - 4800)))
    assert e.value.code == "pilot_missing"
    with pytest.raises(ValueError):
        F.from_pilots(left, FS, RATE, ((2 * FS, 3 * FS), (0, FS)))


def test_align_recovers_a_known_lag_of_a_noise_burst():
    rng = np.random.default_rng(5)
    burst = np.concatenate([np.zeros(500), rng.standard_normal(3000), np.zeros(500)])
    for lag in (0, 137, -45, 999):
        got = np.zeros(6000)
        lo = 1000 + lag
        got[lo:lo + len(burst)] = burst
        got += 0.3 * rng.standard_normal(len(got))
        assert F.align(burst, got, 2500) == lag + 1000
    # an inverted path aligns too
    assert F.align(burst, -np.roll(np.pad(burst, (0, 100)), 37), 100) == 37
    with pytest.raises(ValueError):
        F.align(burst, burst, -1)


def test_align_through_the_simulated_dac():
    """A noise burst played 300 frames into a capture at the DAC's own rate on one clock: align finds 300."""
    rng = np.random.default_rng(11)
    codes = np.zeros((6000, 2), dtype=np.int64)
    codes[:4000] = (rng.standard_normal((4000, 2)) * 2 ** 20).astype(np.int64)
    d = SimulatedDac()
    d.play(rate=RATE, bits=24, frames=lambda a, n: _slice(codes, a, n), lines=(), start_s=300 / FS, length=6000)
    left, right = capture(d, FS, 0.0, 8000)
    sent = codes[:4000].astype(float)
    assert F.align(sent, np.stack([left, right], axis=1), 1000) == 300
    assert F.align(sent[:, 0], left, 1000) == 300


def _slice(codes, a, n):
    out = np.zeros((n, 2), dtype=np.int64)
    lo, hi = max(a, 0), min(a + n, len(codes))
    if hi > lo:
        out[lo - a:hi - a] = codes[lo:hi]
    return out


# ----------------------------------------------------------------------------------------------------- refusals, errors

def test_no_strong_line_is_refused():
    sig = _sig("sine", 997.0)
    silent = SimulatedDac()
    left, right = capture(silent, FS, T0, FS)
    with pytest.raises(Refused) as e:
        F.fit(left, right, FS, RATE, sig.lines)
    assert e.value.code == "no_strong_line"
    # a tone at -100 dBFS: predicted scatter between blocks some 200 ns, over the 10 ns of [design 8.5]
    weak = _sig("sine", 997.0, level=-100.0)
    d = _played(weak)
    left, right = capture(d, FS, T0, FS)
    with pytest.raises(Refused):
        F.fit(left, right, FS, RATE, weak.lines)
    # at -60 dBFS (a few ns) it is timed
    mid = _sig("sine", 997.0, level=-60.0)
    d = _played(mid, ppm=50.0)
    left, right = capture(d, FS, T0, FS)
    cf = F.fit(left, right, FS, RATE, mid.lines, drift=False)
    assert abs(cf.ppm - 50.0) < 0.01


def _scatter_ns(dbfs, f_hz, block_s=0.17):
    """[design 7.3]: a tone of RMS level S in noise of density n over blocks of T seconds scatters by n / (S sqrt(2T))
    radians, sqrt(2) times that between two blocks, over 2 pi f in time. n: the analyzer's -116 dBV in 20 Hz to 20 kHz;
    S on the simulated DAC's 2 V full scale."""
    n = 10.0 ** (FLOOR_DBV / 20.0) / math.sqrt(19980.0)
    s = FULL_V * 10.0 ** (dbfs / 20.0)
    return 1e9 * math.sqrt(2.0) * n / (s * math.sqrt(2.0 * block_s)) / (2.0 * math.pi * f_hz)


def test_the_ten_nanosecond_line_of_8_5():
    """[design 8.5]: a tone is too weak to time when its predicted scatter between blocks [design 7.3] is over 10 ns. At
    997 Hz that line falls at -73.3 dBFS: -72 dBFS (8.6 ns) is timed, -75 dBFS (12.2 ns) refused. [design Appendix B]:
    41 Hz at -40 dB scatters by 5.3 ns, and is timed."""
    assert _scatter_ns(-72.0, 997.0) == pytest.approx(8.6, abs=0.05)
    assert _scatter_ns(-75.0, 997.0) == pytest.approx(12.2, abs=0.05)
    assert _scatter_ns(-40.0, 41.0) == pytest.approx(B["between_blocks_ns"]["41hz_m40"], abs=0.05)
    assert _scatter_ns(-72.0, 997.0) < T.WEAK_TONE_SCATTER_S * 1e9 < _scatter_ns(-75.0, 997.0)
    for dbfs, f, timed in ((-72.0, 997.0, True), (-75.0, 997.0, False), (-40.0, 41.0, True)):
        sig = _sig("sine", f, level=dbfs)
        d = _played(sig, ppm=50.0)
        left, right = capture(d, FS, T0, FS)
        if timed:
            cf = F.fit(left, right, FS, RATE, sig.lines, drift=False)
            assert cf.source == f"tone {f:g} Hz", (dbfs, f)
            assert abs(cf.ppm - 50.0) < 1.0, (dbfs, f, cf.ppm)
        else:
            with pytest.raises(Refused) as e:
                F.fit(left, right, FS, RATE, sig.lines)
            assert e.value.code == "no_strong_line", (dbfs, f)


def test_a_signal_with_no_lines_goes_to_the_pilots():
    """[design 8.5]: noise, like digital zero, takes its ratio from the pilots: the same refusal as a tone too weak to
    time."""
    noise = make(M.spec("noise", RATE, params={"record_s": 1.0}))
    assert not noise.lines
    x = np.random.default_rng(2).standard_normal(FS) * 0.1
    with pytest.raises(Refused) as e:
        F.fit(x, x, FS, RATE, noise.lines)
    assert e.value.code == "no_strong_line"


def test_sigma_is_a_dash_with_fewer_than_two_blocks():
    """[design 8.4]: sigma is printed with every result; from a record shorter than two blocks there is none to print,
    and it is not a number (a dash) rather than a perfect 0."""
    sig = _sig("sine", 997.0)
    d = _played(sig, ppm=5.0)
    blk = round(0.17 * FS)
    left, right = capture(d, FS, T0, 2 * blk - 1)
    cf = F.fit(left, right, FS, RATE, sig.lines, drift=False)
    assert math.isnan(cf.sigma_s)
    assert abs(cf.ppm - 5.0) < 1e-3
    assert cf.to_json()["sigmaS"] is None
    left, right = capture(d, FS, T0, 2 * blk)
    cf = F.fit(left, right, FS, RATE, sig.lines, drift=False)
    assert math.isfinite(cf.sigma_s) and cf.sigma_s < 1e-10


def test_bad_arguments():
    sig = _sig("sine", 997.0)
    x = np.zeros(1000)
    with pytest.raises(ValueError):
        F.fit(x, np.zeros(999), FS, RATE, sig.lines)
    with pytest.raises(ValueError):
        F.block_phases(x, FS, 997.0, F.unity(FS, RATE), 1.0)


def test_keeping_the_hums_columns_between_steps_changes_no_figure(monkeypatch):
    """The lines on other clocks' cos and sin columns don't move with the clock, so they are kept between Gauss-Newton
    steps (HUM_KEEP_BYTES) rather than made afresh at every step, which cost 6.6 s of a 34 s run. The fit is the same
    to the last bit with them kept, kept in part (a budget of one chunk) and not kept at all."""
    fs = 192000
    sig = _sig("sine", 997.0, rate=48000)
    d = _played(sig, ppm=20.0, drift_ppm_per_s=0.01)
    left, right = capture(d, fs, T0, fs)
    left, right = _hum(left, fs, 1000.0, -100.0, 0.3), _hum(right, fs, 1000.1, -100.0, 1.1)
    full = F.HUM_KEEP_BYTES
    got = []
    for keep in (full, F.CHUNK * 60 * 8, 0):            # all kept, one chunk's matrix kept, none
        monkeypatch.setattr(F, "HUM_KEEP_BYTES", keep)
        rep = F.fit_report(left, right, fs, 48000, sig.lines)
        got.append((rep.clock.a, rep.clock.sigma_s, rep.interference_hz))
    a, b, c = got
    assert a == b == c and len(a[2]) > 2
    a = (a[0], a[1], tuple(h for h in a[2] if abs(h - 997.0) > 2.0))
    # a block-by-block reading through the lines on other clocks (block_phases' interference) is the same too
    fit = M.ClockFit(fs, 48000, a[0], a[1], "tone")
    got = []
    for keep in (full, 0):
        monkeypatch.setattr(F, "HUM_KEEP_BYTES", keep)
        got.append(F.block_phases(left, fs, sig.lines[0].freq, fit, 0.17, interference=a[2])["time_s"])
    x, y = got
    assert np.array_equal(x.view(np.int64), y.view(np.int64))
