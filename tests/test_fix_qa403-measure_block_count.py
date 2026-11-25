"""The noise block statistics carry Welch's effective number of averages for a spectrum's bin [design F4/F5 5],
taken from the window's overlap correlation. The broadband readings the panel lists are more correlated than a
bin when blocks overlap heavily: eight rectangular blocks at 87.5 % overlap are 1.97 averages for a bin and about 1.5
for the band's noise (the simulation below). The help must say the count is a bin's, not that the readings amount
to that many independent ones."""
import json
import pathlib

import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M

FS = 48000
N = 1024


def test_the_count_is_a_bins_and_the_band_readings_are_fewer():
    starts = [k * N // 8 for k in range(8)]
    rng = np.random.default_rng(0)
    x = rng.standard_normal(starts[-1] + N)
    st = E.block_stats(np.stack([x[s:s + N] for s in starts]), FS, "rect", 20.0, 20000.0, "none", starts, [0] * 8)
    assert st["effective"] == pytest.approx(1.969, abs=1e-3) and st["independent"] == 2
    # the band's power over the eight blocks, simulated: as steady as about 1.5 independent readings, not 2
    w = M.window("rect", N)
    f = np.fft.rfftfreq(N, 1 / FS)
    band = (f >= 20) & (f <= 20000)
    one, mean = [], []
    for _ in range(3000):
        y = rng.standard_normal(starts[-1] + N)
        p = [float(np.sum(np.abs(np.fft.rfft(y[s:s + N] * w))[band] ** 2)) for s in starts]
        one.append(p[0])
        mean.append(np.mean(p))
    assert np.var(one) / np.var(mean) == pytest.approx(1.49, abs=0.12)


def test_the_help_names_the_count_as_a_bins():
    help_ = json.loads((pathlib.Path(E.__file__).parent / "ui" / "help.json").read_text())
    text = " ".join(help_["topics"]["noise_blocks"]["paras"])
    assert "how many independent blocks they amount to" not in text
    assert "bin" in text and "fewer" in text
