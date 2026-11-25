"""The window's transforms on the oldest NumPy the package supports (pyproject: numpy>=1.26). NumPy 1.26's
np.fft.fft and np.fft.ifft take no `out` argument (it came in 2.0); here they are replaced by functions with 1.26's
signature, so a call that passes `out` fails as it would there."""
import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

_FFT, _IFFT = np.fft.fft, np.fft.ifft


def _fft_126(a, n=None, axis=-1, norm=None):
    return _FFT(a, n, axis, norm)


def _ifft_126(a, n=None, axis=-1, norm=None):
    return _IFFT(a, n, axis, norm)


@pytest.fixture
def numpy_126(monkeypatch):
    monkeypatch.setattr(np.fft, "fft", _fft_126)
    monkeypatch.setattr(np.fft, "ifft", _ifft_126)
    # cold: nothing kept from an earlier test in this process (the caches are put back as they were after)
    saved = [(c, dict(c)) for c in (M._COSTS, M._LEAK_TABLES, M._LEAK_BOUNDS, M._APPLIED)]
    for c, _ in saved:
        c.clear()
    yield
    for c, kept in saved:
        c.clear()
        c.update(kept)


def test_the_window_costs_on_numpy_126(numpy_126):
    with pytest.raises(TypeError):
        np.fft.fft(np.ones(8), out=np.empty(8, dtype=complex))      # as 1.26 does
    c = M.window_costs("hann", 4096)
    assert c.enbw_bins == pytest.approx(1.5, abs=1e-9)
    assert c.main_lobe_bins == pytest.approx(4.0, abs=1e-3)
    assert c.highest_side_lobe_db == pytest.approx(-31.47, abs=0.01)


def test_a_leakage_lookup_on_numpy_126(numpy_126):
    r = float(M.leak_ratio("hann", 4096, 2.5))
    assert r == pytest.approx(abs(complex(M._dtft(M._applied("hann", 4096)[0], 2.5)[0])) / 2048.0, rel=1e-6)


def test_level_and_distortion_on_numpy_126(numpy_126):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=2, distortion=(1e-4, 3e-5))
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 32768, "range": 0, "xtalk": "Off"}})
    r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(q, s)), s)
    for c in "LR":
        assert r["channels"][c]["thdn"] is not None
    assert r["windowCosts"]["enbwBins"] == pytest.approx(1.5, abs=1e-9)
