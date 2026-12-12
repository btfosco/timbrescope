"""[AES17 5.2.6]: the high-pass's passband runs from 26 kHz (1.3 times another band-edge) and its stop band to the
band-edge; between them the clause sets nothing. The images' sum starting at 24 kHz lies in that open stretch, so it is
a note; the sum's reach short of 200 kHz is the departure."""
import pytest

from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac
from tests.test_dac_aes17_more import _get, _inp, _part, _readable, _sig
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    # the resampler may build the compiled library: never under the home folder
    import os
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def test_the_24_khz_start_is_a_note_and_the_reach_a_departure():
    parts = {"t20": _part("t20", _sig("sine", freq=997.0, level=-20.0), SimulatedDac(filter="none"), fs=192000),
             "image:1000": _part("image:1000", _sig("sine", freq=1000.0, level=-20.0), SimulatedDac(filter="none"),
                                 fs=192000)}
    res = M.images(_inp(parts, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        r = _get(res, "images:1000", ch)
        assert not r.is_dash
        assert not any("starts at 24 kHz" in d for d in r.departures), r.departures
        assert "AES17 5.2.6: the high-pass reaches 86.4 kHz" in r.departures, r.departures
        assert any("24 kHz" in n and "5.2.6" in n for n in r.notes), r.notes
        assert r.named == "by the method of AES17 6.6.7, in part", r.named
