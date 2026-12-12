"""Check 2 gives no bound under the idle tone's line near half the rate when power stands at its prediction that a
stronger line beside it kept from being taken as a line [design 5.5, check 2].

Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped, saying
why, when no C compiler can build the compiled loop. The planted line (four bins from the prediction) is the
program's own."""
import pytest

from conftest import need_native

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


def test_check2_gives_no_bound_under_a_line_hidden_by_a_stronger_one_beside_it(native, monkeypatch):
    p = P.profile("quiet", DSD64)
    base = C.check2_idle_tone(p, True, dcs=[0.25])
    half = base.figures["nearHalfRate"][0]
    assert half["seen"] and half["dbSacd"] is not None
    known = half["dbSacd"]
    # plant a line a thousand times stronger four bins above the prediction (as a Hann window spreads a line on a bin,
    # a quarter of it in each bin beside it): the bins beside the real line now stand high, so it is not taken as a line
    real = C._S.power_average

    def planted(*a, **kw):
        sp = real(*a, **kw)
        hb = int(round(0.375 * DSD64 / sp.bin_hz))
        top = 1000.0 * float(sp.pwr[hb])
        for d, share in ((3, 0.25), (4, 1.0), (5, 0.25)):
            sp.pwr[hb + d] += share * top
        return sp
    monkeypatch.setattr(C._S, "power_average", planted)
    o = C.check2_idle_tone(p, True, dcs=[0.25])
    row = o.figures["nearHalfRate"][0]
    assert not row["seen"]
    # its own row gives no bound under the power known to be there
    assert row["underDbSacd"] is None or row["underDbSacd"] >= known, (row, known)
