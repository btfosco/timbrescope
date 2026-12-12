"""The toggle at 48 kHz reads its tone at a quarter of the rate, 12 kHz, a multiple of the USB frame rate: a USB
frame-rate line in the toggle's bin is not taken for the DAC's own fall [design 8.3; design 0, rule 2; AES17 6.7.3 b].

[design 8.3]: the lines at the USB frame rates (1 kHz and 8 kHz) are on a third clock and not the DAC's. The toggle's
1, 1, 0, 0 pattern is fixed by [AES17 6.7.3 b], so its tone can't be moved clear of 12 kHz as [design 5.1] keeps
averaged signals clear. A line of -140 dBFS at 12 kHz, on the DAC's clock (adaptive-mode USB), adds to the toggles'
tones with a phase of its own in each record: here in step with the toggles up to bit 23's and at 150 degrees to bit
24's (-141.5 dBFS), so bit 24's toggle reads some 15 dB under bit 23's, outside 3 to 9 dB by more than the noise could
move it. The line is read in the same check's toneless record (digital
zero), so a fall it can explain is "cannot tell", never "failed", and the count by the standard's criterion is not
taken past it; the reading says the toggle's bin may include the USB frame-rate line.

The control: a path that keeps 16 bits, with the same line, still fails: bit 17's record holds only the line, more
than 20 dB under bit 16's toggle, a fall the line can't explain. Parts are built with tests/test_dac_pathcheck.py's
helpers (a SimulatedDac at 2 V, the analyzer's default floor, about -122 dBFS in 20 kHz); the line is added to each
record on the DAC's grid. The figures are the test's own."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.model import MeasInput
from dac.sim.faults import fault
from test_dac_pathcheck import FULL_V, _make, _part
from conftest import run_native_dir  # noqa: E402

SECONDS = 1.4
LINE_DBFS = -140.0


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _with_line(part, turn):
    """The part with a 12 kHz line of LINE_DBFS added on the grid: `turn` radians from the toggle's own phase in the
    record (None: the phase of a toneless record, 0)."""
    g = part.grid
    n = len(g.left)
    k = np.arange(n)
    amp = FULL_V * np.sqrt(2.0) * 10 ** (LINE_DBFS / 20.0)
    out = {}
    for side in ("left", "right"):
        x = np.asarray(getattr(g, side), dtype=float)
        ph = 0.0 if turn is None else float(np.angle(np.fft.rfft(x)[n // 4])) + turn
        out[side] = x + amp * np.cos(2.0 * np.pi * k / 4.0 + ph)
    return dataclasses.replace(part, grid=dataclasses.replace(g, **out))


def _run(faults=()):
    parts = {f"toggle:{k}": _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}), seconds=SECONDS, fit="unity",
                                  faults=faults)
             for k in range(12, 25)}
    for k in range(12, 24):
        parts[f"toggle:{k}"] = _with_line(parts[f"toggle:{k}"], 0.0)
    parts["toggle:24"] = _with_line(parts["toggle:24"], 5.0 * np.pi / 6.0)
    parts["zero"] = _with_line(_part("zero", _make("zero", dither="off", zero="codes"), seconds=SECONDS,
                                     fit="unity"), None)
    return PC.toggle(MeasInput(parts=parts, settings={"dac": {"bits": 24}}))


def test_a_usb_line_in_the_toggles_bin_is_cannot_tell_not_a_fault():
    res = _run()
    pc = res.checks[0]
    assert pc.word == "cannot tell", pc.detail
    assert "USB frame-rate line" in pc.detail, pc.detail
    # the count by the standard's criterion is not taken past the toggle the line can explain: no 23
    rd = res.readings[0]
    assert rd.value != 23, (rd.value, pc.figures)
    assert "USB frame-rate line" in (rd.words() if rd.is_dash else " ".join(rd.notes)), rd
    assert pc.figures["usbLine"]["hz"] == pytest.approx(12000.0), pc.figures


def test_a_path_that_keeps_16_bits_still_fails_beside_the_line():
    pc = _run([fault("keep-bits", keep=16, rule="floor")]).checks[0]
    assert pc.word == "failed", pc.detail
    assert pc.figures["bitsByCriterion"] == 16, pc.figures
