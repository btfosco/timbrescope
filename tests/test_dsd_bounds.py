"""Arguments out of their bounds are refused in plain words: none reads past an array, leaves a result unwritten or keeps a
loop from ending."""
import importlib
import signal
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import need_native, run_native_dir
from dac.dsd import figures as F
from dac.dsd import pieces as PC
from dac.dsd import profiles as P
from dac.files import dop

RATES = (2822400, 3072000, 5644800, 6144000, 11289600, 12288000, 22579200, 24576000, 45158400, 49152000)


@pytest.fixture(autouse=True)
def ends():
    """A call that never ends fails here after 20 s."""
    def late(*_a):
        raise RuntimeError("it did not end")
    was = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, 20.0)
    yield
    signal.setitimer(signal.ITIMER_REAL, 0.0)
    signal.signal(signal.SIGALRM, was)


@pytest.fixture
def probe(monkeypatch):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
    need_native("the profile scripts' probe")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts" / "dac_profiles"))
    prior = sys.modules.pop("profile_probe", None)
    yield importlib.import_module("profile_probe")
    sys.modules.pop("profile_probe", None)
    if prior is not None:
        sys.modules["profile_probe"] = prior


@pytest.mark.parametrize("what", ("c", "g", "clip"))
@pytest.mark.parametrize("off", (-1, 1))
def test_the_probe_is_handed_as_many_coefficients_as_the_loop_has_states(probe, monkeypatch, what, off):
    loop = P.profile("quiet", 2822400).loop
    fields = {k: list(getattr(loop, k)) for k in ("c", "g", "clip")}
    fields[what] = fields[what][:off] if off < 0 else fields[what] + [0.0]
    monkeypatch.setattr(probe, "lib", lambda: pytest.fail("the compiled probe was called"))
    bent = SimpleNamespace(order=loop.order, b0=loop.b0, step=loop.step, **fields)
    with pytest.raises(ValueError, match=f"{loop.order} values of {what}"):
        probe.run(np.zeros(8), bent, 1.0, 1, 0)
    if what == "clip":
        with pytest.raises(ValueError, match="values of clip"):
            probe.run(np.zeros(8), loop, 1.0, 1, 0, clip=fields["clip"])


def test_a_run_of_the_probe_has_a_length_and_pieces(probe):
    loop = P.profile("quiet", 2822400).loop
    for n, piece in ((-1, None), (8, -4), (8, 0)):
        with pytest.raises(ValueError, match="pieces of"):
            probe.run_source(lambda a, b: np.zeros(b - a), n, loop, 1.0, 1, 0, piece=piece, keep_bits=True)
    assert probe.run_source(lambda a, b: np.zeros(b - a), 8, loop, 1.0, 1, 0, piece=3)["done"] == 8


@pytest.mark.parametrize("piece", (0, -1, -4096))
def test_a_stream_is_read_in_pieces_of_a_sample_or_more(piece):
    bits = np.random.default_rng(1).integers(0, 2, 64 * 200, dtype=np.uint8)
    with pytest.raises(ValueError, match="1 sample or more"):
        PC.decimate(bits, 2822400, 44100, piece=piece)
    with pytest.raises(ValueError, match="1 sample or more"):
        PC.modulation_peak(bits, piece=piece)
    with pytest.raises(ValueError, match="1 sample or more"):
        list(dop.bit_pieces(bits, piece)[2])


def test_a_decimator_no_double_can_hold_is_refused():
    for reject in (320.0, 400.0):
        with pytest.raises(ValueError, match="no filter in double precision"):
            F.design(2822400, 44100, None, reject)
    for reject in (0.0, -150.0, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="number of dB above 0"):
            F.design(2822400, 44100, None, reject)


@pytest.mark.parametrize("rate", RATES)
def test_the_decimators_asked_for_are_still_made(rate):
    out = 44100 if rate % 44100 == 0 else 48000
    for reject in (F.REJECT_DB, 200.0, 250.0, 280.0):
        assert all(s.stop_db <= -reject - 1.0 for s in F.design(rate, out, None, reject))
