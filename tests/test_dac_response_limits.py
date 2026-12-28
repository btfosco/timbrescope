"""What the impulse and step response may claim: a time that the measurement itself sets is not given as the device's, a
frame of the recording's own rate missing from a silence shows, a mute at a sweep's end is found where other sweeps show it
and said to be possible where none does, noise that is there only while something plays is in the floor, a step of the
timing in a silence is not called a loss with certainty, and distortion's copy is not read as a step that does not settle.
Every truth is planted by tests/response_player.py or by the fault put in, never read with the code under test."""
import math

import numpy as np
import pytest

import response_player as RP
from dac import response as R
from dac.meas import response as MR
from test_dac_response_faults import START, analysed, captured, heard, made, seconds_of

LEVELS = (-40.0, -60.0, -80.0, -100.0)


def from_taps(filt, rate, level, side):
    """A filter's ringing time from its own taps: the last instant at which their analytic signal's size is over the level. What
    lies under 50 Hz to 3 kHz is taken out by a smooth slope first, as the envelope is said to hold no low end: a band's end at
    0 Hz rings as its other end does. So this is good for a time over about 20 ms, to some 0.05 ms."""
    h, peak = filt.taps(rate)
    n = 1 << int(math.ceil(math.log2(2 * len(h))))
    H = np.fft.fft(h, n)
    H[n // 2:] = 0.0
    top = abs(np.fft.ifft(2.0 * H)[peak])
    f = np.arange(n) * RP.UP * rate / n
    H *= np.sin(0.5 * np.pi * np.clip(np.log(np.maximum(f, 1e-9) / 50.0) / np.log(60.0), 0.0, 1.0)) ** 2
    a = np.abs(np.fft.ifft(2.0 * H))[:len(h)]
    on = np.flatnonzero(a > top * 10.0 ** (level / 20.0))
    return float(on[-1] - peak if side > 0 else peak - on[0]) / (RP.UP * rate)


def check(r, chans=("L",)):
    return MR._check(r, list(chans))


# ---- 1. the settings of the measurement, and the filter's own times --------------------------------------------------------

@pytest.mark.parametrize("window", [1.0, 1.5])
@pytest.mark.parametrize("length", [4.0, 5.0])
def test_a_ringing_time_does_not_hang_on_the_window_or_the_sweep_s_length(window, length):
    filt = RP.Linear(1.0)
    c = heard(made(window=window, length=length), filt, levels=LEVELS, noise_v=0.0).channels["L"]
    read = 0
    for t in c.times:
        for v, tol, side in ((t.before_s, t.before_tol_s, -1), (t.after_s, t.after_tol_s, 1)):
            if v is not None and v > 2e-2:
                read += 1
                assert v == pytest.approx(from_taps(filt, 48000, t.level_db, side), abs=tol + 5e-5), (t.level_db, side)
    assert read == 4


# ---- 2. the measurement's own times --------------------------------------------------------------------------------------

@pytest.mark.parametrize("way", ["Up", "Down"])
@pytest.mark.parametrize("rate,fs,window,length,start", [
    (48000, 192000, 0.1, 4.0, 200.0), (48000, 96000, 0.1, 2.0, 200.0), (44100, 192000, 0.1, 4.0, 200.0),
    (48000, 192000, 1.0, 4.0, 20.0), (48000, 192000, 0.1, 1.0, 5.0), (48000, 192000, 0.1, 4.0, 20.0)])
def test_a_wire_s_ringing_is_never_given_as_the_device_s(rate, fs, window, length, start, way):
    """A player and a DAC whose filter passes all that is read and rings for 3 ms at 0.9 of the rate only: within the band, a
    wire. A sweep from 200 Hz leaves some -146 dB of its own all over the window, and nothing else stands there."""
    sig = made(rate, window=window, length=length, start=start, direction=way)
    c = heard(sig, RP.Linear(0.003, edge=0.9), fs=fs, levels=(*LEVELS, -120.0, -140.0, -146.0), noise_v=0.0).channels["L"]
    for t in c.times:
        for side in ("before", "after"):
            # (a filter that passes no image is read too, and its own ringing ends at 3 ms)
            assert getattr(t, side + "_s") is None and getattr(t, side + "_why") != R.BEYOND_WINDOW, \
                (t.level_db, side, getattr(t, side + "_s"), getattr(t, f"own_{side}_s"), c.floor_db)


@pytest.mark.parametrize("way", ["Up", "Down"])
def test_what_the_sweep_leaves_all_over_the_window_is_never_given_as_ringing(way):
    """A filter that rings for 3 ms either side and no longer, read at levels down to where the sweep's own remains stand."""
    sig = made(window=0.1, length=4.0, start=200.0, direction=way)
    c = heard(sig, RP.Linear(0.003), fs=192000, levels=(-100.0, -140.0, -146.0, -150.0), noise_v=0.0).channels["L"]
    for t in c.times:
        for side in ("before", "after"):
            v = getattr(t, side + "_s")
            assert (v is None or v < 3.2e-3) and getattr(t, side + "_why") != R.BEYOND_WINDOW, (t.level_db, side, v)


# ---- 3. a frame of the recording's own rate --------------------------------------------------------------------------------

@pytest.mark.parametrize("rate,fs", [(44100, 192000), (48000, 192000), (96000, 192000), (48000, 384000)])
@pytest.mark.parametrize("where", [0, 1])
@pytest.mark.parametrize("more", [False, True])
def test_one_frame_of_the_recording_missing_from_a_silence_shows(rate, fs, where, more):
    sig = made(rate, length=4.0)
    y = captured(sig, RP.MinimumPhase(), fs=fs, more=0.01)
    k = int((seconds_of(sig, sig.layout.silences[where]) - START) * fs)
    y = np.insert(y, k, y[k]) if more else np.delete(y, k)
    r = analysed(sig, y, fs=fs)
    assert r.broken and not r.channels


@pytest.mark.parametrize("rate,fs", [(44100, 96000), (44100, 192000), (48000, 96000), (48000, 192000), (48000, 384000), (88200, 192000),
                                     (96000, 192000), (176400, 192000), (176400, 384000), (192000, 192000), (192000, 384000),
                                     (352800, 384000), (384000, 384000), (352800, 192000), (384000, 192000)])
def test_a_clean_recording_keeps_its_figures_at_every_rate(rate, fs):
    for seed, noise in ((1, 3e-6), (2, 2.4e-4)):
        for filt in (RP.MinimumPhase(), RP.Linear(0.05, edge=min(0.4535, 0.42 * fs / rate))):
            r = heard(made(rate, length=2.0), filt, fs=fs, noise_v=noise, seed=seed, highpass_hz=2.0)
            assert not r.broken and set(r.channels) == {"L"}, (filt.name, noise, r.broken)


# ---- 4. a mute at the end of a sweep ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("way", ["Up", "Down"])
@pytest.mark.parametrize("sweeps,which", [(2, 0), (2, 1), (4, 2)])
@pytest.mark.parametrize("long", [0.06, 0.25, 1.0])
def test_a_mute_at_the_top_of_one_sweep_of_several_is_found(sweeps, which, long, way):
    sig = made(sweeps=sweeps, length=4.0, direction=way)
    a, b = (v / 48000 for v in sig.layout.sweeps[which])
    r = heard(sig, RP.MinimumPhase(), mute=[(b - long if way == "Up" else a - 0.01, long + 0.01)])
    assert r.broken and not r.channels and f"sweep {which + 1}" in r.broken


@pytest.mark.parametrize("way", ["Up", "Down"])
@pytest.mark.parametrize("long", [0.1, 0.25, 0.6])
def test_a_mute_at_the_top_of_the_only_sweep_leaves_continuity_untold(long, way):
    sig = made(length=4.0, direction=way)
    lay = sig.layout
    a, b = (v / 48000 for v in lay.sweeps[0])
    r = heard(sig, RP.MinimumPhase(), mute=[(b - long if way == "Up" else a - 0.01, long + 0.01)])
    ends = lay.f1 * math.exp((lay.sweep_s - long) * math.log(lay.f2 / lay.f1) / lay.sweep_s) / 1000.0
    assert r.channels and not r.broken, "the figures are given"
    k = check(r)
    assert (k.word, k.reason) == ("cannot tell", "ends-early")
    said = float(k.detail.split("ends at ")[1].split(" kHz")[0])
    assert said == pytest.approx(ends, rel=0.03) and "the file goes up to 24 kHz" in k.detail


FILTERS = [RP.Linear(0.05, edge=0.45), RP.Linear(0.0008, edge=0.45, beta=5.0), RP.Linear(0.5, edge=0.45), RP.Linear(0.02, edge=0.5),
           RP.MinimumPhase(edge=0.45)]


@pytest.mark.parametrize("rate,fs", [(44100, 96000), (44100, 192000), (48000, 192000), (88200, 192000), (96000, 192000), (176400, 384000),
                                     (192000, 384000)])
@pytest.mark.parametrize("filt", FILTERS, ids=lambda f: f"{f.name}, {getattr(f, 'edge', '')}")
def test_a_filter_that_ends_near_half_the_rate_is_not_taken_for_a_mute(filt, rate, fs):
    for length, noise in ((1.0, 3e-6), (4.0, 2.4e-4)):
        for way in ("Up", "Down"):
            r = heard(made(rate, length=length, direction=way, window=0.6 if filt.reach[0] > 0.1 else 0.1), filt, fs=fs, noise_v=noise)
            assert not r.broken and "ends at" not in check(r).detail, (length, noise, way, check(r).detail)


@pytest.mark.parametrize("rate,fs", [(192000, 192000), (384000, 384000), (384000, 192000), (176400, 192000)])
def test_a_recording_that_ends_the_band_itself_is_not_taken_for_a_mute(rate, fs):
    r = heard(made(rate, length=4.0), RP.Linear(0.02, edge=0.4535 if fs >= 2 * rate else 0.47 * fs / rate), fs=fs)
    assert not r.broken and "ends at" not in check(r).detail, check(r).detail


# ---- 10. what is no silence ------------------------------------------------------------------------------------------------

class Notch(RP.Filter):
    """A short low-pass less a narrow band of itself: a notch down to nothing at `hz`, 1 / (pi tau) wide."""

    def __init__(self, hz, tau):
        self.hz, self.tau, self.reach, self.name = hz, tau, (0.003, 14.0 * tau), f"notch at {hz:g} Hz"

    def taps(self, rate):
        h, peak = super().taps(rate)
        fs = RP.UP * rate
        n = 1 << int(math.ceil(math.log2(2 * len(h))))
        f = np.fft.rfftfreq(n, 1.0 / fs)
        r = 1.0 / (1.0 + 1j * math.pi * self.tau * (f * f - self.hz ** 2) / np.maximum(f, 1.0))
        return np.fft.irfft(np.fft.rfft(h, n) * (1.0 - r), n)[:len(h)], peak

    def of(self, t, rate):
        return RP.Linear(0.003).of(t, rate) * (np.abs(t) <= 0.003)


NO_SILENCE = [RP.Ringing(0.1, 0.01, 15000.0), RP.Ringing(0.02, 0.01, 15000.0), RP.Ringing(0.3, 0.01, 15000.0), RP.Ringing(0.1, 0.002, 15000.0),
              RP.Ringing(0.1, 0.01, 10000.0), RP.Ringing(0.1, 0.01, 5000.0), Notch(9000.0, 0.002), Notch(9000.0, 0.0002), Notch(3000.0, 0.01),
              RP.Linear(0.003, edge=0.6), RP.Linear(0.0008, edge=0.5, beta=5.0), RP.Linear(0.003, edge=0.9)]


@pytest.mark.parametrize("rate,fs", [(48000, 192000), (96000, 192000), (192000, 384000)])
@pytest.mark.parametrize("filt", NO_SILENCE, ids=lambda f: f"{f.name}, {getattr(f, 'amp', getattr(f, 'edge', getattr(f, 'tau', '')))}")
def test_a_resonance_a_notch_and_an_image_are_no_silence_whatever_the_noise(filt, rate, fs):
    """Two tones cancel for a moment where the sweep passes a resonance that still rings, a notch, or half the rate with its
    own image let through: the recording is whole. Noise in 20 kHz of up to 1 mV, beside a sweep of 0.28 V."""
    for length in (1.0, 4.0):
        for way in ("Up", "Down"):
            sig = made(rate, length=length, direction=way)
            y = captured(sig, filt, fs=fs, noise_v=0.0)
            for noise in (3e-6, 3e-5, 2.4e-4, 1e-3):
                r = analysed(sig, y + np.random.default_rng(1).normal(0.0, noise * math.sqrt(fs / 40000.0), len(y)), fs=fs)
                assert not r.broken, (length, way, noise, r.broken)


@pytest.mark.parametrize("way", ["Up", "Down"])
@pytest.mark.parametrize("noise", [3e-6, 2.4e-4, 1e-3])
@pytest.mark.parametrize("long", [0.002, 0.005, 0.01, 0.03])
@pytest.mark.parametrize("filt", [RP.Ringing(0.02, 0.001, 15000.0), RP.MinimumPhase(), RP.Linear(0.05)], ids=lambda f: f.name)
def test_a_mute_as_short_as_those_is_still_found(filt, long, noise, way):
    """Through the same noise, at places over the band, from its middle to its top; for the resonance to where its band is said
    to end, 3 dB under what its own peak makes of the band's level."""
    sig = made(length=4.0, direction=way)
    a = sig.layout.sweeps[0][0] / 48000
    for share in (0.5, 0.7, 0.8) if isinstance(filt, RP.Ringing) else (0.7, 0.8, 0.9, 0.95):
        r = heard(sig, filt, fs=192000, noise_v=noise, mute=[(a + 4.0 * (share if way == "Up" else 1.0 - share), long)])
        assert r.broken and not r.channels, share


@pytest.mark.parametrize("way", ["Up", "Down"])
def test_a_mute_whose_edge_the_filters_smear_is_found_near_the_band_s_top(way):
    """17 kHz: the edge of a mute rings for some 0.2 ms there, more than a cycle."""
    for share, long in ((0.95, 0.03), (0.95, 0.002), (0.93, 0.1)):
        sig = made(length=4.0, direction=way)
        a = sig.layout.sweeps[0][0] / 48000
        r = heard(sig, RP.MinimumPhase(), fs=192000, mute=[(a + 4.0 * (share if way == "Up" else 1.0 - share), long)])
        assert r.broken and not r.channels, (share, long)


# ---- 6. noise that is there only while something plays ---------------------------------------------------------------------

def under_signal(sig, y, fs, volts, seed=1):
    """`volts` RMS (in 20 kHz) of white noise, only while a sweep plays."""
    n = np.random.default_rng(seed).normal(0.0, volts * math.sqrt(fs / 40000.0), len(y))
    t = np.arange(len(y)) / fs + START
    on = np.zeros(len(y), bool)
    for a, b in sig.layout.sweeps:
        on |= (t > a / sig.layout.rate) & (t < b / sig.layout.rate)
    return y + n * on


@pytest.mark.parametrize("sweeps", [2, 4])
def test_noise_that_is_there_only_under_the_signal_is_in_the_floor_of_several_sweeps(sweeps):
    """The same noise there all the time says what the floor is."""
    sig, filt = made(sweeps=sweeps, length=2.0, window=0.25), RP.Linear(0.2)
    y = captured(sig, filt)
    everywhere = analysed(sig, captured(sig, filt, noise_v=2.4e-4, seed=5), levels=LEVELS).channels["L"]
    c = analysed(sig, under_signal(sig, y, 96000, 2.4e-4), levels=LEVELS).channels["L"]
    assert c.floor_db == pytest.approx(everywhere.floor_db, abs=2.0)
    t = c.times[-1]
    assert t.level_db < everywhere.floor_db and t.after_s is None and t.after_why == t.before_why == R.BELOW_FLOOR


@pytest.mark.parametrize("sweeps", [1, 2])
def test_the_floor_s_line_says_what_is_in_it(sweeps):
    sig = made(sweeps=sweeps)
    c = heard(sig, RP.MinimumPhase()).channels["L"]
    assert (c.floor_sweeps_db is None) == (sweeps == 1)


def test_what_a_wandering_clock_leaves_between_the_sweeps_is_no_noise():
    ahead = lambda s: 1e-6 * 20.0 / (2 * math.pi) * (1.0 - np.cos(2 * math.pi * s / 20.0))          # noqa: E731
    sig, filt = made(window=0.25, sweeps=4, length=4.0), RP.Linear(0.2)
    for kw in (dict(), dict(wander=ahead), dict(drift=0.3)):
        c = heard(sig, filt, noise_v=2.4e-5, **kw).channels["L"]
        assert c.floor_db < c.floor_silences_db + 1.5, kw


# ---- 7. a step of the timing in a silence ------------------------------------------------------------------------------------

@pytest.mark.parametrize("frames", [1.0, -1.0])
def test_a_clock_that_moves_within_a_silence_is_not_called_a_loss_with_certainty(frames):
    """10 ppm off for 2.083 s wholly within a silence: one frame at 48 kHz, as a loss of one would leave it."""
    sig = made(window=1.0, length=4.0)
    a, b = (v / 48000 for v in sig.layout.silences[0])
    from_s, long = 0.5 * (a + b) - 1.0415 - START, 2.083
    r = heard(sig, RP.MinimumPhase(), ppm=0.0, wander=lambda s: np.clip(s - from_s, 0.0, long) / long * frames / 48000)
    assert not r.channels
    k = check(r)
    assert "clock shifted" in k.detail and "cannot show which" in k.detail and k.reason == "timing-step"
    assert "clock shifted" in MR._channel_why(r.verdicts["L"])


# ---- 8. a step beside a harmonic's copy ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("way", ["Up", "Down"])
def test_a_copy_where_the_step_is_read_is_named_and_not_called_unsettled(way):
    """The second harmonic at -60 dB of a 4 s sweep: 391 ms from the peak, in a window of 400 ms."""
    sig = made(window=0.4, length=4.0, direction=way)
    clean, c = (heard(sig, RP.MinimumPhase(), a2=a2).channels["L"] for a2 in (0.0, 0.02))
    notes = {x.key: x for x in MR._step("L", c, {})}
    for k in ("stepOvershootPct", "stepRiseUs", "stepSagPct"):
        if way == "Up":
            assert c.step[k] == pytest.approx(clean.step[k], abs=clean.step_tol[k]), k
        else:
            assert c.step[k] is None and "the echo of harmonic 2 overlaps the step" in notes[k].reason and "settle" not in notes[k].reason
            assert MR._channel_json(c)["stepCode"][k] == "distortion" and MR._channel_json(c)["stepOrder"] == 2
    assert c.step["ringKhz"] == pytest.approx(clean.step["ringKhz"], abs=0.1)
