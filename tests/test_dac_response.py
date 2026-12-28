"""The impulse and step response of a DAC from one test file (dac.signals.response, dac.clock.marks, dac.response): the
file as made, the rate difference taken out by its marks, the envelope, the ringing times, the floor and the harmonics'
echoes, against filters planted by a formula (tests/response_player.py), never against the code under test."""
import json
import math

import numpy as np
import pytest

import response_player as RP
from dac import response as R
from dac import signals as S
from dac.model import SignalSpec
from dac.signals import response as SR

LEVELS = (-40.0, -60.0, -80.0)


def made(rate=48000, window=0.1, sweeps=1, length=2.0, level=-20.0, start=20.0):
    return S.make(SignalSpec(kind="response", rate=rate, bits=24, level=level, seed=3,
                             params=dict(windowS=window, sweeps=sweeps, f1=start, lengthS=length)))


def heard(sig, filt, fs=96000, start=0.25, channel=0, levels=LEVELS, more=0.0, **kw):
    """The file played through the filter planted and captured on another clock, as dac.response reads it."""
    lay, rate = sig.layout, sig.layout.rate
    player = {k: kw.pop(k) for k in ("latency_s", "a2", "a3") if k in kw}
    wave, first = RP.play(sig.codes[:, 0], 24, rate, filt, **player)
    seconds = lay.end_mark[1] / rate + 0.5 - start + more
    y = RP.capture(wave, first, rate, fs, **dict(dict(ppm=30.0, noise_v=3e-6, start_s=start, seconds=seconds), **kw))
    quiet = 1e-7 * np.random.default_rng(0).normal(size=len(y))
    return R.analyse(y, quiet, fs, lay, start * rate, levels, channels=("L",))


# ---- the file --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", [44100, 48000, 88200, 96000])
def test_the_file_holds_mark_silence_sweep_silence_mark_at_every_rate(rate):
    sig = made(rate, window=0.2, sweeps=2, length=2.0)
    lay, x = sig.layout, sig.codes / float(1 << 23)
    assert sig.codes.shape == (lay.total, 2) and lay.rate == rate
    assert lay.f1 == 20.0 and 0.9 * rate / 2 < lay.f2 < rate / 2
    assert lay.start_mark[0] >= rate, "a second at least before the first mark in which nothing matters"
    ends = [lay.start_mark] + [s for pair in zip(lay.silences, lay.sweeps) for s in pair] + [lay.silences[-1], lay.end_mark]
    assert all(a[1] <= b[0] for a, b in zip(ends, ends[1:])), "one after the other"
    assert len(lay.sweeps) == 2 and all((b - a) / rate >= 0.2 for a, b in lay.silences)
    for a, b in lay.silences:
        assert np.max(np.abs(x[a + 8:b - 8])) < 4 / float(1 << 23), "dither alone"
    for a, b in lay.sweeps:
        assert 20 * math.log10(np.max(np.abs(x[a:b]))) == pytest.approx(-20.0, abs=0.05)
        assert np.max(np.abs(x[a:a + 4])) < 1e-3 and np.max(np.abs(x[b - 2:b])) < 1e-3, "faded at both ends"
    assert np.array_equal(sig.codes[:, 0], sig.codes[:, 1]) or np.corrcoef(sig.codes[:, 0], sig.codes[:, 1])[0, 1] > 0.999


def test_the_sweep_is_as_long_as_its_window_asks_and_a_longer_one_can_be_asked():
    short, one, long = (made(window=w, length=0.0).layout.sweep_s for w in (0.01, 1.0, 15.0))
    assert short <= one < long <= 60.0
    assert made(window=0.1, length=7.0).layout.sweep_s == pytest.approx(7.0, abs=0.01)
    lay = made(window=1.0, length=0.0).layout
    assert SR.echo_lead(lay.sweep_s, 2, lay.f1, lay.f2) > 1.0, "the second harmonic's echo lies outside the window"


def test_the_layout_says_all_that_the_manifest_states():
    d = json.loads(json.dumps(made(window=0.2, sweeps=2).layout.to_json()))
    assert {"levelDbfs", "startHz", "stopHz", "sweepS", "sweeps", "marks", "silences", "sweepAt", "windowS"} <= set(d)
    assert d["sweeps"] == 2 == len(d["sweepAt"]) and len(d["silences"]) == 3 and set(d["marks"]) >= {"hz", "start", "end"}


# ---- the rate difference and the ringing times ------------------------------------------------------------------------

@pytest.mark.parametrize("rate,fs", [(44100, 96000), (48000, 96000), (88200, 192000), (96000, 192000)])
def test_the_ringing_of_a_planted_filter_is_read_at_every_rate(rate, fs):
    filt = RP.Linear(0.08)
    c = heard(made(rate), filt, fs, highpass_hz=1.5).channels["L"]
    for t in c.times:
        for v, own, side in ((t.before_s, t.own_before_s, -1), (t.after_s, t.own_after_s, 1)):
            truth = filt.truth(t.level_db, rate, side)
            if truth > 3 * own:
                assert v == pytest.approx(truth, rel=0.04), (t.level_db, side)
    assert c.times[-1].before_s > 3 * c.times[-1].own_before_s, "the longest was the filter's own"


@pytest.mark.parametrize("ppm,drift", [(-100.0, 0.0), (100.0, 0.0), (40.0, 0.5), (-60.0, -0.5)])
def test_a_clock_off_by_100_ppm_and_drifting_moves_nothing(ppm, drift):
    sig, filt = made(length=4.0), RP.Ringing(0.1, 0.01, 15000.0)
    still = heard(sig, filt, ppm=0.0).channels["L"]
    c = heard(sig, filt, ppm=ppm, drift=drift).channels["L"]
    for a, b in zip(still.times, c.times):
        assert b.after_s == pytest.approx(a.after_s, abs=max(a.after_tol_s, b.after_tol_s))
        assert b.after_s == pytest.approx(filt.truth(a.level_db, 48000, 1), rel=0.03)
    for k, tol in (("stepOvershootPct", 0.05), ("stepRiseUs", 0.05), ("ringKhz", 0.05)):
        assert c.step[k] == pytest.approx(still.step[k], abs=tol), k


def test_a_filter_that_rings_only_after_its_peak_has_no_ringing_before_it():
    c = heard(made(), RP.Ringing(0.1, 0.01, 15000.0)).channels["L"]
    for t in c.times:
        assert t.before_own and t.before_s is None and t.before_most_s < 2 * t.own_before_s and not t.after_own and t.after_s > 20 * t.before_most_s


def test_the_time_a_player_takes_to_start_is_no_part_of_the_response():
    sig, filt = made(), RP.Ringing(0.1, 0.01, 15000.0)
    a, b = heard(sig, filt).channels["L"], heard(sig, filt, latency_s=0.2, more=0.3).channels["L"]
    for x, y in zip(a.times, b.times):
        assert y.after_s == pytest.approx(x.after_s, abs=2 * x.after_tol_s)


def test_a_time_that_reaches_the_end_of_the_window_is_beyond_it():
    c = heard(made(window=0.02), RP.Ringing(0.1, 0.02, 15000.0)).channels["L"]
    t = c.times[-1]
    assert t.after_s is None and t.after_why == R.BEYOND_WINDOW and t.before_own and t.before_most_s < 2e-3


# ---- the floor --------------------------------------------------------------------------------------------------------

def test_a_level_under_the_floor_has_no_time_and_says_so():
    c = heard(made(), RP.Ringing(0.1, 0.01, 15000.0), noise_v=2.4e-4, levels=(-40.0, -100.0)).channels["L"]
    assert -100.0 < c.floor_db < -40.0
    seen, under = c.times
    assert seen.after_s is not None and under.after_s is None and under.before_s is None
    assert under.after_why == under.before_why == R.BELOW_FLOOR and under.over_floor_db < 0 < seen.over_floor_db


def test_the_floor_falls_by_3_db_as_the_sweeps_double_and_dB_for_dB_with_the_level():
    filt, noisy = RP.MinimumPhase(), dict(noise_v=2.4e-4)
    one, four = (heard(made(sweeps=n), filt, **noisy).channels["L"] for n in (1, 4))
    assert one.lowered_db == pytest.approx(0.0, abs=0.01) and four.lowered_db == pytest.approx(6.0, abs=0.1)
    assert one.floor_db - four.floor_db == pytest.approx(6.0, abs=1.0)
    loud = heard(made(level=-10.0), filt, **noisy).channels["L"]
    assert one.floor_db - loud.floor_db == pytest.approx(10.0, abs=1.0)


# ---- the harmonics' echoes -------------------------------------------------------------------------------------------

def test_the_echoes_are_placed_marked_and_no_time_is_read_off_them():
    """a2 x^2 of a sine of amplitude a gives a second harmonic a2 a / 2 of it: at a2 = 0.02 and -20 dBFS, -60 dB. The
    sweep's inverse holds a harmonic at that ratio."""
    sig = made(window=0.6, length=4.0)
    lay = sig.layout
    at = lay.sweep_s * math.log(2) / math.log(lay.f2 / lay.f1)
    assert at < 0.6
    clean = heard(sig, RP.MinimumPhase()).channels["L"]
    c = heard(sig, RP.MinimumPhase(), a2=0.02).channels["L"]
    assert not clean.echoes
    e = c.echoes[0]
    assert e["order"] == 2 and e["atMs"] == pytest.approx(1000 * at, abs=1.0) and e["inWindow"]
    # (re the peak, which the filter lowers from the 2.83 V a flat band gives)
    assert e["levelDb"] == pytest.approx(-60.0 - 20 * math.log10(c.peak_v / 2.83), abs=1.5)
    flat = RP.Linear(0.01)
    assert heard(sig, flat).channels["L"].peak_v == pytest.approx(2.83 * 2 * flat.edge, rel=0.01), "its share of the band"
    # (the copy stands over -60 and -80 dB before the peak: no time is given that would end on it, and none is shortened)
    for a, b in zip(clean.times, c.times):
        assert b.after_s == pytest.approx(a.after_s, abs=1e-4), "nothing falls after the peak"
        if b.level_db > e["levelDb"]:
            assert b.before_s == pytest.approx(a.before_s, abs=1e-4)
        else:
            assert b.before_s is None and b.before_why == R.COPY.format(order=2) and b.before_order == 2
            assert b.to_json()["beforeCode"] == R.CODE_COPY


def test_an_echo_outside_the_window_is_listed_as_outside():
    c = heard(made(window=0.1, length=4.0), RP.MinimumPhase(), a2=0.02).channels["L"]
    assert c.echoes and not any(e["inWindow"] for e in c.echoes)


# ---- a recording that is not whole -----------------------------------------------------------------------------------

@pytest.mark.parametrize("fault,word", [(dict(lose=[(6.0, 480)]), "lost"), (dict(lose=[(6.0, -480)]), "repeated"),
                                        (dict(mute=[(6.5, 0.05)]), "")])
def test_a_stretch_lost_repeated_or_silent_gives_no_figure(fault, word):
    sig = made(length=4.0)
    a, b = sig.layout.sweeps[0]
    assert a / 48000 < 6.0 < 6.55 < b / 48000, "the fault lies in the sweep"
    r = heard(sig, RP.MinimumPhase(), **fault)
    assert r.broken and not r.channels and word in r.broken


def test_the_perfect_wire_is_the_least_any_time_reads():
    r = heard(made(), RP.MinimumPhase(half=0.0003))
    for t in r.channels["L"].times:
        assert t.own_after_s > 0 and t.own_before_s > 0
    assert r.own_step["stepOvershootPct"] == pytest.approx(8.95, abs=0.2), "a band-limited step's own (Gibbs)"


@pytest.mark.parametrize("text,want", [("-40, -60", [-40.0, -60.0]), ("−80; -40 -80", [-40.0, -80.0]),
                                       ("", list(R.LEVELS_DEFAULT))])
def test_the_levels_typed(text, want):
    assert R.levels_of(text) == want
