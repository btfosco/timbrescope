"""What the impulse and step response must not be fooled by: a recording that is not whole, a clock that wanders, a silence
that holds the filter's own ringing, interference that repeats in step with the sweeps, distortion's copies beside true
ringing, and channels with nothing on them. Every truth here is planted by tests/response_player.py's formulas or by the
fault put in, never read with the code under test."""
import math

import numpy as np
import pytest

import response_player as RP
from dac import response as R
from dac import signals as S
from dac.errors import SignalRefused
from dac.model import SignalSpec

LEVELS = (-40.0, -60.0, -80.0)
START = 0.25


def made(rate=48000, window=0.1, sweeps=1, length=2.0, level=-20.0, start=20.0, **more):
    return S.make(SignalSpec(kind="response", rate=rate, bits=24, level=level, seed=3,
                             params=dict(dict(windowS=window, sweeps=sweeps, f1=start, lengthS=length), **more)))


def captured(sig, filt, fs=96000, start=START, more=0.0, **kw):
    """One channel's record of the file played through the filter planted, on another clock."""
    lay, rate = sig.layout, sig.layout.rate
    player = {k: kw.pop(k) for k in ("latency_s", "a2", "a3", "device") if k in kw}
    wave, first = RP.play(sig.codes[:, 0], 24, rate, filt, **player)
    seconds = lay.end_mark[1] / rate + 0.5 - start + more
    return RP.capture(wave, first, rate, fs, **dict(dict(ppm=30.0, noise_v=3e-6, start_s=start, seconds=seconds), **kw))


def analysed(sig, y, fs=96000, start=START, levels=LEVELS, right=None):
    if right is None:
        return R.analyse(y, 1e-7 * np.random.default_rng(0).normal(size=len(y)), fs, sig.layout, start * sig.layout.rate,
                         levels, channels=("L",))
    return R.analyse(y, right, fs, sig.layout, start * sig.layout.rate, levels, channels=("L", "R"))


def heard(sig, filt, fs=96000, start=START, levels=LEVELS, more=0.0, **kw):
    return analysed(sig, captured(sig, filt, fs, start, more, **kw), fs, start, levels)


def seconds_of(sig, span, share=0.5):
    return (span[0] + share * (span[1] - span[0])) / sig.layout.rate


# ---- what is read, and no more ---------------------------------------------------------------------------------------

def test_the_end_mark_is_no_part_of_what_the_sweep_is_read_from():
    """The end mark made 40 dB louder in the recording moves nothing (a sweep of 9.4 s: a length the transform's own
    rounding would lengthen by 250 ms)."""
    sig = made(window=0.6, length=9.4)
    y = captured(sig, RP.MinimumPhase())
    plain = analysed(sig, y).channels["L"]
    loud = y.copy()
    loud[int((sig.layout.end_mark[0] / 48000 - START + 0.003) * 96000):] *= 100.0
    got = analysed(sig, loud).channels["L"]
    far = np.abs(plain.trace[0]) > 0.05
    assert np.max(np.abs(got.trace[1][far] - plain.trace[1][far])) < 0.5
    for k in ("stepOvershootPct", "stepRiseUs"):
        # (a louder mark is timed more closely, so the clock moves by what it was uncertain by)
        assert got.step[k] == pytest.approx(plain.step[k], abs=plain.step_tol[k] + got.step_tol[k])


# ---- a recording that is not whole --------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate,frames", [(48000, 24), (44100, 22), (96000, 48), (48000, -24), (48000, 1), (48000, 480)])
@pytest.mark.parametrize("where", [0, -1])
def test_frames_lost_in_a_silence_are_a_slip_whatever_their_number(rate, frames, where):
    """24 frames at 48 kHz are half a cycle of the marks' tone, all but 1.5 us."""
    sig = made(rate, length=4.0)
    r = heard(sig, RP.MinimumPhase(), fs=192000 if rate > 48000 else 96000,
              lose=[(seconds_of(sig, sig.layout.silences[where]), frames)])
    assert r.broken and not r.channels
    assert str(abs(frames)) in r.broken and ("lost" if frames > 0 else "twice") in r.broken


@pytest.mark.parametrize("share,frames", [(0.4, 24), (0.7, 1), (0.6, 480), (0.55, 48), (0.1, 96)])
def test_a_slip_inside_a_sweep_that_a_second_one_in_the_silence_cancels_is_found(share, frames):
    sig = made(length=4.0)
    lay = sig.layout
    r = heard(sig, RP.MinimumPhase(), lose=[(seconds_of(sig, lay.sweeps[0], share), frames),
                                           (seconds_of(sig, lay.silences[1]), -frames)])
    assert r.broken and not r.channels


@pytest.mark.parametrize("at,long", [(0.1, 0.05), (0.02, 0.02), (1.5, 0.15), (2.5, 0.5), (1.0, 0.11), (2.0, 0.8), (1.2, 0.01), (3.0, 3.0)])
def test_a_mute_of_any_length_anywhere_in_a_sweep_is_found(at, long):
    """In the first moments of the sweep, longer than its neighbours can show, and one that lasts to the sweep's end."""
    sig = made(length=4.0)
    t = sig.layout.sweeps[0][0] / 48000 + at
    r = heard(sig, RP.MinimumPhase(), mute=[(t, min(long, 3.95 - at))])
    assert r.broken and not r.channels


def test_the_sweep_that_is_not_whole_is_named():
    sig = made(sweeps=3, length=2.0)
    r = heard(sig, RP.MinimumPhase(), mute=[(seconds_of(sig, sig.layout.sweeps[1]), 0.02)])
    assert "sweep 2" in r.broken
    r = heard(sig, RP.MinimumPhase(), lose=[(seconds_of(sig, sig.layout.silences[2]), 24)])
    assert "sweep 2" in r.broken and "sweep 3" in r.broken


@pytest.mark.parametrize("filt", [RP.MinimumPhase(), RP.Linear(0.08), RP.Linear(0.09, edge=0.3), RP.Ringing(0.1, 0.01, 3000.0),
                                  RP.Ringing(0.1, 0.1, 3000.0), RP.Ringing(0.1, 0.05, 300.0), RP.Ringing(0.005, 0.1, 1100.0)])
@pytest.mark.parametrize("length", [1.0, 4.0, 10.0])
def test_a_whole_recording_through_any_filter_is_whole(filt, length):
    """A filter that ends the band low, or rings within it, is no dropout and no slip."""
    r = heard(made(length=length), filt, highpass_hz=3.0)
    assert not r.broken, r.broken


# ---- a clock that wanders ------------------------------------------------------------------------------------------------

WANDERS = {"one cycle in 90 s": lambda s: 1e-6 * 90.0 / (2 * math.pi) * (1.0 - np.cos(2 * math.pi * s / 90.0)),
           "warm-up": lambda s: 2e-6 * (s - 30.0 * (1.0 - np.exp(-s / 30.0)))}


@pytest.mark.parametrize("noise_v", [2.4e-5, 2.4e-4])
@pytest.mark.parametrize("name", WANDERS)
def test_a_clock_that_wanders_is_followed_and_is_no_slip(name, noise_v):
    """Six sweeps over 90 s: 1 ppm of excursion is 29 us, more than a cycle at the top of the band."""
    sig = made(window=0.25, sweeps=6, length=12.5)
    filt = RP.Linear(0.2)
    r = heard(sig, filt, noise_v=noise_v, wander=WANDERS[name], levels=(-40.0, -50.0, -60.0))
    assert not r.broken, r.broken
    c = r.channels["L"]
    # (its share of the band: 1 % of it is 0.1 dB over the top octave)
    assert c.peak_v == pytest.approx(2.83 * 2 * filt.edge, rel=0.01), "the top octave is whole"
    for t in c.times:
        for v, tol, side in ((t.before_s, t.before_tol_s, -1), (t.after_s, t.after_tol_s, 1)):
            assert v == pytest.approx(filt.truth(t.level_db, 48000, side), abs=tol + 3e-5), (t.level_db, side)


@pytest.mark.parametrize("window,noise_v", [(0.6, 2.4e-4), (0.6, 2.4e-5), (5.0, 2.4e-4)])
def test_noise_makes_no_slip_of_a_whole_recording(window, noise_v):
    for seed in range(1, 4):
        r = heard(made(window=window, length=6.0), RP.MinimumPhase(), noise_v=noise_v, seed=seed)
        assert not r.broken, (seed, r.broken)


def test_a_clock_too_unsteady_to_show_a_lost_sample_is_said_to_be_and_the_figures_stand():
    """A rate that walks at random, 0.3 ppm in a second, over silences of 11 s: some 5 us at their ends."""
    from dac.meas import response as MR
    rng = np.random.default_rng(0)
    rate = np.cumsum(rng.normal(0.0, 0.3 * math.sqrt(0.01), 6000))
    ahead = np.cumsum(rate) * 0.01 * 1e-6
    sig, filt = made(window=5.0, sweeps=2, length=6.0), RP.Linear(0.2)
    r = heard(sig, filt, wander=lambda s: np.interp(s, 0.01 * np.arange(6000), ahead), noise_v=3e-5, levels=(-60.0,))
    assert r.unsure and not r.broken
    for side in ("before", "after"):
        assert getattr(r.channels["L"].times[0], side + "_s") == pytest.approx(filt.truth(-60.0, 48000, 1), rel=0.01)
    k = MR._check(r, ["L"])
    assert (k.word, k.reason) == ("cannot tell", "timing-coarse") and "The figures are given" in k.detail


@pytest.mark.parametrize("noise_v,db", [(1e-3, -75.0), (1e-2, -55.0)])
def test_a_noisy_recording_is_still_timed(noise_v, db):
    """Noise 23 dB under the marks in 20 kHz: each is still timed to its half cycle, and a loss of one frame shows."""
    sig = made(window=0.3, length=6.0)
    r = heard(sig, RP.MinimumPhase(), noise_v=noise_v)
    assert not r.broken and not r.unsure and r.channels["L"].floor_db < db
    lost = heard(sig, RP.MinimumPhase(), noise_v=noise_v, lose=[(seconds_of(sig, sig.layout.silences[0]), 1)])
    assert not lost.channels and "1 frame lost" in lost.broken


# ---- the floor -----------------------------------------------------------------------------------------------------------

def far_top(c, beyond=0.05):
    """The highest the envelope reaches further than `beyond` from the peak: noise alone, for a filter shorter than that."""
    x, y = c.trace
    return float(np.max(y[np.abs(x) > beyond]))


def test_a_filter_s_ringing_in_the_silence_is_not_taken_for_the_floor():
    """A resonance near the marks' own frequency: the mark leaves a tail in the silence after it."""
    sig = made(window=1.0, length=6.0)
    truth = far_top(heard(sig, RP.Ringing(1e-9, 0.1, 1100.0), noise_v=2.4e-5).channels["L"])      # (the same without it)
    c = heard(sig, RP.Ringing(0.005, 0.1, 1100.0), noise_v=2.4e-5).channels["L"]
    assert c.floor_db == pytest.approx(truth, abs=3.0)


@pytest.mark.parametrize("sweeps", [1, 4])
@pytest.mark.parametrize("kind", ["white", "lines in step"])
def test_the_floor_is_what_the_noise_reaches_in_the_window(sweeps, kind):
    sig = made(window=0.5, sweeps=sweeps, length=4.0)
    lay = sig.layout
    each = (lay.sweeps[1][0] - lay.sweeps[0][0]) / 48000 if sweeps > 1 else 5.0
    ratio = 1.0 + 30e-6
    # (whole cycles a sweep, on the DAC's own clock: they add in step whatever is averaged)
    lines = [(round(hz * each) / each * ratio, 4e-5, 0.3 * i) for i, hz in enumerate((1000.0, 8000.0, 17000.0))]
    kw = dict(noise_v=2.4e-5) if kind == "white" else dict(noise_v=3e-6, lines=lines)
    c = heard(sig, RP.MinimumPhase(), **kw).channels["L"]
    assert -4.0 < far_top(c) - c.floor_db < 1.0
    if sweeps > 1 and kind == "white":
        assert c.lowered_db == pytest.approx(6.0, abs=1.0)
    elif sweeps > 1:
        assert c.lowered_db < 2.0, "lines in step are not lowered"


@pytest.mark.parametrize("over", [1.0, 3.0, 5.5])
def test_a_level_closer_than_6_db_to_the_floor_has_no_time(over):
    sig, filt = made(window=0.5, length=4.0), RP.MinimumPhase()
    y = captured(sig, filt, noise_v=2.4e-4)
    floor = analysed(sig, y).channels["L"].floor_db
    t, = analysed(sig, y, levels=(floor + over,)).channels["L"].times
    assert t.before_s is None and t.after_s is None and t.after_why == t.before_why == R.BELOW_FLOOR


# ---- distortion's copies --------------------------------------------------------------------------------------------------

def rests(t, side):
    """A time as read, or the reason there is none."""
    v, why = getattr(t, side + "_s"), getattr(t, side + "_why")
    return v if v is not None else why


@pytest.mark.parametrize("length", [2.0, 4.0])
def test_a_filter_with_no_distortion_loses_no_ringing_to_the_copies_places(length):
    """The second to the fifth harmonics' places (0.2 to 0.9 s) all lie on its true ringing."""
    sig, filt = made(window=1.2, length=length), RP.Linear(1.0)
    c = heard(sig, filt, levels=(-60.0, -80.0, -90.0)).channels["L"]
    read = 0
    for t in c.times:
        truth = filt.truth(t.level_db, 48000, -1)
        got = rests(t, "before")
        assert isinstance(got, str) or got == pytest.approx(truth, rel=0.02), t.level_db
        read += not isinstance(got, str)
        assert isinstance(got, str) is False or "distortion" in got or "tell" in got
    assert read >= 2


def test_a_fifth_harmonic_alone_is_not_read_as_ringing():
    sig = made(window=0.6, length=2.0)
    c = heard(sig, RP.MinimumPhase(), device=RP.only_order(5, 1e-3)).channels["L"]
    place = sig.layout.sweep_s * math.log(5) / math.log(sig.layout.f2 / sig.layout.f1)
    t = next(t for t in c.times if t.level_db == -80.0)
    got = rests(t, "before")
    assert isinstance(got, str) or got < 0.5 * place, "a copy read as ringing"
    # (the player's own overshoot puts lower orders beside it, far under it)
    assert max(c.echoes, key=lambda e: e["levelDb"])["order"] == 5


# ---- the channels, each on its own -----------------------------------------------------------------------------------------

def bad_channel(kind, n):
    if kind == "zeros":
        return np.zeros(n)
    k = np.arange(n) / 96000.0
    if kind == "interference":
        return 0.2 * np.sin(2 * np.pi * 60.0 * k) + 0.2 * np.sin(2 * np.pi * 997.0 * k) \
            + 3e-6 * np.random.default_rng(5).normal(size=n)
    return 3e-6 * np.random.default_rng(5).normal(size=n)


@pytest.mark.parametrize("side", ["L", "R"])
@pytest.mark.parametrize("kind", ["zeros", "interference", "noise"])
def test_a_channel_with_no_signal_takes_nothing_from_the_other(kind, side):
    sig, filt = made(), RP.Ringing(0.1, 0.01, 15000.0)
    y = captured(sig, filt)
    bad = bad_channel(kind, len(y))
    r = analysed(sig, y if side == "R" else bad, right=bad if side == "R" else y)
    good = "L" if side == "R" else "R"
    assert not r.broken and set(r.channels) == {good}
    assert r.channels[good].times[1].after_s == pytest.approx(filt.truth(-60.0, 48000, 1), rel=0.03)


def test_two_channels_of_unequal_delay_each_give_their_own_response():
    sig, filt = made(window=0.6), RP.Linear(0.5)
    y = captured(sig, filt)
    late = captured(sig, filt, latency_s=0.35)
    r = analysed(sig, y, right=late)
    assert set(r.channels) == {"L", "R"}
    for c in r.channels.values():
        for side, v in ((-1, c.times[-1].before_s), (1, c.times[-1].after_s)):
            assert v == pytest.approx(filt.truth(-80.0, 48000, side), rel=0.02)
    assert abs(r.channels["R"].heard_s - r.channels["L"].heard_s) == pytest.approx(0.35, abs=1e-3)


# ---- the envelope and the step --------------------------------------------------------------------------------------------

def test_the_envelope_of_a_ring_at_2_khz_has_no_ripple():
    filt = RP.Ringing(0.1, 0.015, 2000.0)
    c = heard(made(window=0.06, length=4.0), filt).channels["L"]
    x, y = c.trace_even
    m = (x > 0.005) & (x < 0.05)
    # (each point is the highest of its step, no more than the step's own fall over the formula)
    away = y[m] - 20 * np.log10(filt.amp * np.exp(-x[m] / filt.tau))
    assert np.ptp(away) < 0.5


@pytest.mark.parametrize("filt", [RP.MinimumPhase(), RP.Linear(0.05), RP.Ringing(0.3, 0.002, 2000.0)])
def test_the_envelope_is_0_db_at_the_impulse_s_peak_and_no_higher(filt):
    """No higher, that is, than its own taps' envelope is: a minimum-phase filter's stands highest a little after its
    largest swing."""
    h, _ = filt.taps(48000)
    size = 1 << 18
    H = np.fft.fft(h, size)
    H[size // 2:] = 0.0
    own = np.abs(np.fft.ifft(2.0 * H))
    top = 20 * math.log10(np.max(own) / own[int(np.argmax(np.abs(h)))])
    c = heard(made(length=4.0), filt).channels["L"]
    x, y = c.trace
    assert y[x == 0] == 0.0 and np.max(y) == pytest.approx(top, abs=0.15)


@pytest.mark.parametrize("filt", [RP.Linear(0.05), RP.Linear(0.45), RP.Linear(0.45, edge=0.2)])
def test_the_step_of_a_long_filter_is_read_over_the_whole_of_it(filt):
    """Its own step, by the running sum of its taps: overshoot, rise time, and a ring at the edge of its band."""
    h, peak = filt.taps(48000)
    s = np.cumsum(h) / np.sum(h)
    fs = RP.UP * 48000
    up = lambda v: np.interp(v, s[peak - 200:peak + 200], np.arange(400.0))          # noqa: E731
    c = heard(made(window=0.5, length=4.0), filt, highpass_hz=1.5).channels["L"]
    assert c.step["stepOvershootPct"] == pytest.approx(100 * (np.max(s) - 1.0), abs=0.1)
    assert c.step["ringKhz"] == pytest.approx(filt.edge * 48.0, rel=0.003)
    mid = s[peak - 60 if filt.edge > 0.3 else peak - 100:peak + 100]
    rise = (np.flatnonzero(mid >= 0.9)[0] - np.flatnonzero(mid >= 0.1)[0]) / fs * 1e6
    assert c.step["stepRiseUs"] == pytest.approx(rise, abs=2.7) and up(0.5) > 0


@pytest.mark.parametrize("hz,tau", [(15000.0, 0.01), (15000.0, 0.1), (3000.0, 0.1), (19000.0, 0.0005)])
def test_the_ringing_frequency_of_a_planted_ring(hz, tau):
    c = heard(made(window=1.0 if tau > 0.05 else 0.2, length=4.0), RP.Ringing(0.1, tau, hz)).channels["L"]
    assert c.step["ringKhz"] == pytest.approx(hz / 1000.0, rel=0.01)


# ---- the file's peak ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", [44100, 48000])
def test_the_file_s_true_peak_is_that_of_the_codes_written(rate):
    sig = made(rate, length=1.0, level=-3.0)
    a, b = sig.layout.sweeps[0]
    x = sig.codes[max(0, a - 2000):b + 2000, 0] / float(1 << 23)
    n = len(x)
    X = np.zeros(8 * n + 1, dtype=complex)
    X[:n // 2 + 1] = np.fft.rfft(x)[:n // 2 + 1]
    peak = float(np.max(np.abs(np.fft.irfft(X, 16 * n) * 16)))
    assert sig.figures.true_peak == pytest.approx(peak, rel=0.003) and peak > 1.1 * 10 ** (-3.0 / 20.0)


def test_a_file_whose_peak_between_samples_is_over_full_scale_is_refused():
    with pytest.raises(SignalRefused, match="over full scale"):
        made(48000, length=1.0, level=-1.0)


@pytest.mark.parametrize("window,length", [(0.3, 4.0), (0.5, 4.0), (1.5, 0.0)])
def test_the_step_is_the_same_whichever_way_a_sweep_goes_on_a_dac_that_distorts(window, length):
    """The second harmonic's copy is no part of the step, before the peak or outside the window, and where it lies after the
    peak in the window no figure rests on it; and a clock's ratio read a little wrong, which bends the response one way for a
    sweep that rises and the other for one that falls, would show here."""
    got = {}
    for way in ("Up", "Down"):
        sig = made(window=window, length=length, direction=way)
        for a2 in (0.0, 0.05):
            got[way, a2] = heard(sig, RP.Linear(0.2), a2=a2).channels["L"]
        assert any(e["order"] == 2 and e["levelDb"] > -80.0 for e in got[way, 0.05].echoes)
    a = got["Up", 0.0]
    for key, b in got.items():
        if key == ("Down", 0.05) and window == 0.5:
            assert b.step_order == 2 and b.step["stepOvershootPct"] is None and b.step["ringKhz"] == pytest.approx(a.step["ringKhz"], abs=0.1)
            continue
        for k in a.step:
            if a.step[k] is not None:
                assert abs(b.step[k] - a.step[k]) <= a.step_tol[k] + b.step_tol[k], (key, k, a.step, b.step)
        # (two decimals of a percent: what the page writes)
        assert abs(b.step["stepOvershootPct"] - a.step["stepOvershootPct"]) <= 0.02, key


def test_a_mark_s_ratio_is_read_to_a_thousandth_of_a_ppm():
    from dac.clock import marks as MK
    sig = made(length=4.0)
    lay = sig.layout
    for ppm in (0.0, 30.0, -100.0):
        y = captured(sig, RP.Linear(0.2), ppm=ppm, noise_v=0.0)
        m = MK.fit_marks(y, 96000, 48000, lay.start_mark, lay.end_mark, START * 48000)
        for one in (m.start, m.end):
            assert 1e6 * (one.ratio - 1.0) == pytest.approx(ppm, abs=0.002)


def test_a_time_reads_the_same_from_the_record_and_from_the_result():
    from dac import response as R, text as T
    t = R.Times(-90.0, before_s=0.196504, after_s=0.0124502)
    j = {"beforeMs": R._ms(t.before_s), "afterMs": R._ms(t.after_s)}
    assert T.num(j["beforeMs"], "ms") == T.num(1000.0 * t.before_s, "ms") == "197 ms"
    assert T.num(j["afterMs"], "ms") == T.num(1000.0 * t.after_s, "ms") == "12.5 ms"
