"""Check 5 keeps the tone's harmonics in the error it reads [design 5.5, check 5; Norsworthy & Rich 1993, §III, §VII]:
a dominant third harmonic is an error locked to the signal, not noise.

Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped, saying
why, when no C compiler can build the compiled loop. The planted fault (a cubic bend in front of the loop) is the
program's own."""
import pytest

from conftest import need_native

from dac import levels as L
from dac.dsd import checks as C
from dac.dsd import profiles as P
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400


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


def test_check5_reads_a_dominant_third_harmonic_as_a_pattern_in_the_error(native, monkeypatch):
    # a profile whose error passes check 5 as it stands ...
    p = P.profile("high-level", 5644800)
    base = C.check5_error_waveform(p, True)
    assert base.word == "confirmed"
    # ... and the same loop with a cubic bend in front of it: a third harmonic at -40 dB re the 0 dB SA-CD tone, far
    # over the noise, is an error locked to the signal and is not noise-like
    a = L.amp_of_sacd(0.0) * C._half(p)
    k = 4.0 * 1e-2 / a ** 2
    real = C.modulate
    monkeypatch.setattr(C, "modulate", lambda x, loop, d: real(x - k * x ** 3, loop, d))
    o = C.check5_error_waveform(p, True)
    assert o.word == "failed", o.detail
    row = next(r for r in o.figures["inputs"] if r["levelDbSacd"] == 0.0)
    assert abs(row["ppOverRmsDb"] - row["gaussianDb"]) > C.PP_TOL_DB
    # silence is the same run either way
    assert o.figures["inputs"][0] == base.figures["inputs"][0]
