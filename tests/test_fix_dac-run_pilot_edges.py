"""The signal between two pilots is read only clear of where the pilots sound, not only of where they are timed
[design 8.5].

Each pilot is timed PILOT_TRIM_S inside where its envelope stands; the pilot sounds out to that edge and its fade. A
placing of the signal that lands in that strip (planted: the cross-correlation's answer moved 70 ms toward a pilot) must
be refused, not read: digital zero would read the pilot. The bench and helpers are test_dac_run's; the planted figures
are this file's own."""
import numpy as np
import pytest

from dac import model as M
from dac import run as RUN
from dac.model import spec
from test_dac_run import RATE, Bench, _native_dir, state_root  # noqa: F401

OFF_S = 0.07


def _part(state_root, monkeypatch, shift_s):
    placed = RUN._placed

    def moved(*a, **k):
        fit, how = placed(*a, **k)
        a0, a1, a2 = fit.a
        return M.ClockFit(fit.fs_capture, fit.rate, (a0 + shift_s, a1, a2), fit.sigma_s, fit.source), how
    monkeypatch.setattr(RUN, "_placed", moved)
    b = Bench(state_root, ppm=-47.1, range_dbv=0)
    try:
        return b.runner(first_on_top=False).part(RUN.Plan("zero", spec("zero", RATE), seconds=0.5, ranges="one",
                                                          pilots=True))
    finally:
        b.close()


@pytest.mark.parametrize("shift_s", [OFF_S, -OFF_S], ids=["into-the-first-pilot", "into-the-second-pilot"])
def test_a_span_placed_inside_a_pilots_trimmed_edge_is_refused(state_root, monkeypatch, shift_s):
    part = _part(state_root, monkeypatch, shift_s)
    m = part.capture.meta
    left = np.abs(np.asarray(part.capture.left, float))
    if "signalSpan" in m:
        k0, k1 = m["signalSpan"]
        # what was read holds pilot: its peak against the record's (the pilots')
        assert left[k0:k1].max() < 1e-3 * left.max(), (m["pilots"]["spans"], m["signalSpan"])
    assert "signalSpan" not in m and part.grid is None
    assert m["pilots"]["why"].startswith("The pilots could not time the DAC's clock")
    assert m["analysis"]["why"][0].startswith("The pilots could not time the DAC's clock")


def test_a_span_placed_right_is_still_read(state_root, monkeypatch):
    """The check leaves a placing that is right alone."""
    part = _part(state_root, monkeypatch, 0.0)
    m = part.capture.meta
    assert "signalSpan" in m and m["analysis"]["fit"] == "pilots"
    k0, k1 = m["signalSpan"]
    left = np.abs(np.asarray(part.capture.left, float))
    assert left[k0:k1].max() < 1e-3 * left.max()
