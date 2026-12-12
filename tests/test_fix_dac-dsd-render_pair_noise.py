"""A stream's in-band noise figure [design 5.5 "Every stream's own figures": THD+N and noise in 20 Hz to 20 kHz] does
not count the signal's own lines as noise when the signal is not one sine: a 700 + 1700 Hz pair of equal amplitudes at
0 dB SA-CD (by its peak [design 9.1]) carries 0.0625 of power, -3.01 dB SA-CD, which must not be read as noise.

The planted stream is a float signal (the pair plus white noise of known RMS), so the noise it should read is known:
white noise of variance s^2 at rate fs puts s^2 (20000 - 20) / (fs / 2) into 20 Hz to 20 kHz. The rendered stream is
read against the -3 dB SA-CD the pair's power would read as. Everything that runs the modulator points
TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped, saying why, when no C compiler can build the
compiled loop."""
import math

import numpy as np
import pytest

from conftest import need_native

from dac import model as M
from dac.dsd import figures as F
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
PERIOD = 28224                     # 10 ms at 2.8224 MHz: 7 and 17 cycles of 700 and 1700 Hz


def _pair_plus_noise(n, sigma, seed=41):
    t = np.arange(n) / DSD64
    pair = 0.25 * np.sin(2 * np.pi * 700.0 * t) + 0.25 * np.sin(2 * np.pi * 1700.0 * t)
    return pair + sigma * np.random.default_rng(seed).standard_normal(n)


@pytest.mark.parametrize("period,how", [(PERIOD, "exact"), (0, "windowed")])
def test_the_pairs_lines_are_not_read_as_noise(period, how):
    sigma = 1e-6
    x = _pair_plus_noise(1 << 19, sigma)
    f = F.stream_figures(x, DSD64, period=period, lines_hz=[[700.0, 1700.0]])
    assert f["inBand"]["how"] == how
    want = F.db_sacd(sigma ** 2 * (20000.0 - 20.0) / (DSD64 / 2.0))
    assert f["noiseDbSacd"] == pytest.approx(want, abs=1.0)


def test_each_channel_takes_out_its_own_lines_only():
    n = 1 << 19
    x = _pair_plus_noise(n, 1e-6)
    other = 1e-6 * np.random.default_rng(43).standard_normal(n)     # a channel that carries no line
    f = F.stream_figures(np.c_[x, other], DSD64, period=PERIOD, lines_hz=[[700.0, 1700.0], []])
    want = F.db_sacd(1e-12 * (20000.0 - 20.0) / (DSD64 / 2.0))
    for ch in ("L", "R"):
        assert f["channels"][ch]["noiseDbSacd"] == pytest.approx(want, abs=1.0), ch
    # without the lines given, the pair's power is all there is in the band (-3.01 dB SA-CD): the figure as it was
    g = F.stream_figures(x, DSD64, period=PERIOD)
    assert g["noiseDbSacd"] == pytest.approx(10 * math.log10(0.5), abs=0.01)


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield folder
        N.reset()


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    import os
    if "TIMBRESCOPE_NATIVE_DIR" not in os.environ:
        monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path / "native"))


def test_a_rendered_pair_reads_the_modulators_noise_not_its_own_lines(native):
    from dac.dsd import render as R
    st = R.render(M.spec("pair", DSD64, bits=1, fmt="dsd", params={"name": "700-1700"}, level=0.0, profile="quiet",
                         seed=3), seconds=0.3)
    assert {round(l.freq) for l in st.lines} == {700, 1700}
    # the modulator fed zero, from the same profile: the in-band noise the pair's stream should read near
    idle = R.render(M.spec("zero", DSD64, bits=1, fmt="dsd", profile="quiet", seed=3), seconds=0.3)
    for ch in ("L", "R"):
        nz = st.figures["channels"][ch]["noiseDbSacd"]
        assert nz is not None and nz < -100.0, ch
        assert nz == pytest.approx(idle.figures["channels"][ch]["noiseDbSacd"], abs=6.0), ch
