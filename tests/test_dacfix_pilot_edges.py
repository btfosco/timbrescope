"""A wide, loud signal between two pilots (the full-scale headroom sequence at 44.1 kHz): its pilots' inner edges can't
be seen beside it in blocks long enough to part the pilots from it, so each is found from its own pilot: the first's end
where the record stops following it, the second's start by its length from where it falls silent. A dip within a pilot
is no edge, and frames lost between the pilots leave the signal's place unknown: refused, with the reason. Simulated DAC
and analyzer only."""
import numpy as np
import pytest

from dac import model as M
from dac import run as RUN

from test_dac_run import _native_dir  # noqa: F401
from test_dacfix_clock import _headroom_part

FS = 48000


def _in_the_record(monkeypatch, change):
    """The recording of the two pilots as change(x) leaves each channel."""
    take = RUN.Runner._take_pilots

    def taken(self, *a, **k):
        rec, got = take(self, *a, **k)
        rec.left, rec.right = change(np.asarray(rec.left, float)), change(np.asarray(rec.right, float))
        return rec, got
    monkeypatch.setattr(RUN.Runner, "_take_pilots", taken)


def _second_pilot_ends(x):
    """The frame the second pilot ends at: the last one over a tenth of its peak."""
    end = int(np.flatnonzero(np.abs(x) > 1e-2)[-1]) + 1                  # (0.2 V peak, over noise of microvolts)
    assert np.abs(x[end - FS // 2:end]).max() == pytest.approx(0.2, rel=0.5)
    return end


def _dip(before_end_s):
    def change(x):
        k = _second_pilot_ends(x) - int(before_end_s * FS)
        y = x.copy()
        y[k:k + int(0.012 * FS)] *= 0.05
        return y
    return change


def test_a_dip_near_the_second_pilots_end_moves_no_edge(tmp_path, monkeypatch):
    """A 12 ms dip 60 ms before the end was taken for the end, both edges 60 ms early with it, and a signal placed 55 ms
    into the first pilot was read."""
    _in_the_record(monkeypatch, _dip(0.06))
    m = _headroom_part(tmp_path, monkeypatch, -0.055).capture.meta
    assert "signalSpan" not in m and "does not lie between the pilots" in m["pilots"]["why"], m["pilots"]


def test_a_signal_placed_right_is_read_beside_such_a_dip(tmp_path, monkeypatch):
    _in_the_record(monkeypatch, _dip(0.06))
    m = _headroom_part(tmp_path, monkeypatch, 0.0).capture.meta
    assert "signalSpan" in m and m["analysis"]["fit"] == "pilots", m["pilots"]


@pytest.mark.parametrize("lost_s", [0.025, 0.08])
def test_frames_lost_between_the_pilots_refuse_the_placing(tmp_path, monkeypatch, lost_s):
    def change(x):
        k = _second_pilot_ends(x) - int(1.15 * FS)              # in the signal, 0.15 s before the second pilot
        return np.concatenate([x[:k], x[k + int(lost_s * FS):], np.zeros(int(lost_s * FS))])
    _in_the_record(monkeypatch, change)
    m = _headroom_part(tmp_path, monkeypatch, 0.0).capture.meta
    assert "signalSpan" not in m, m["pilots"]
    assert "shorter than it should be between the ends" in m["pilots"]["why"] and "Frames were lost there" in m["pilots"]["why"], m["pilots"]


def _pilots(late_s, dips=()):
    """Two 1 s pilots of 997 Hz with 10 ms raised-cosine fades, 2 s of loud noise between them, late_s of silence before
    and 0.25 s after: (the record, the frame the first begins at, the frame the second ends at)."""
    ramp = 0.5 - 0.5 * np.cos(np.pi * (np.arange(480) + 0.5) / 480)
    p = 0.1 * np.cos(2.0 * np.pi * 997.0 * np.arange(FS) / FS)
    p[:480] *= ramp
    p[-480:] *= ramp[::-1]
    lead = int(round(late_s * FS))
    x = np.concatenate([np.zeros(lead), p, 1.2 * np.random.default_rng(1).standard_normal(2 * FS), p, np.zeros(FS // 4)])
    for t in dips:
        k = lead + 3 * FS + int(t * FS)
        x[k:k + 480] *= 0.05
    return x, lead, lead + 4 * FS


@pytest.mark.parametrize("late_s", [0.1, 0.1033, 0.107])
@pytest.mark.parametrize("dips", [(), (0.93,), (0.95, 0.97)])
def test_the_second_pilots_end_is_found_to_a_millisecond(late_s, dips):
    """Half amplitude is the middle of the 10 ms fade, 5 ms before the pilot ends."""
    x, _, ends = _pilots(late_s, dips)
    got = RUN._second_pilot_end(x, x, FS, 997.0, RUN._pilot_spans(x, x, FS, 997.0))
    assert abs(got - (ends - 240)) < 48, ends - got


@pytest.mark.parametrize("late_s", [0.1, 0.1033, 0.107])
@pytest.mark.parametrize("dips", [(), (-2.05,)])
def test_the_first_pilots_end_is_found_to_two_milliseconds_beside_the_signal(late_s, dips):
    """The same half amplitude, the signal beginning at once after the pilot; a dip 50 ms before its end is no end."""
    x, begins, _ = _pilots(late_s, dips)
    fit = M.ClockFit.of(FS, FS)
    got = RUN._first_pilot_end(x, x, FS, fit, 997.0, RUN._pilot_spans(x, x, FS, 997.0))
    assert abs(got - (begins + FS - 240)) < 96, got - begins - FS
