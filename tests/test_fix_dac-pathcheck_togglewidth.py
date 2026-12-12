"""The toggle check gives the bits in use by the standard's criterion, with the width the noise proves beside it
[AES17 6.7.3 b; design 6.2].

[AES17 6.7.3 b] credits a bit when its toggle moves the level by 3 dB or more ([design 6.2]: by 3 to 9 dB). A path that
dithers to a shorter word with TPDF dither keeps the toggles' mean, so only the record's noise shows it, and over an
analyzer's floor of about -122 dBFS the noise proves only some 21 bits kept on a perfect 24-bit DAC. The count is not
then a dash: the reading gives the criterion's count (24 here), and beside it the width the noise proves and that a
path dithered to it would read the same. The word stays "cannot tell" there; a path dithered to 20 bits is never
"confirmed", and a quiet analyzer still confirms a perfect path. Parts are built with tests/test_dac_pathcheck.py's
helpers."""
from __future__ import annotations

import pytest

from dac import native as N
from dac import pathcheck as PC
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sim.faults import fault
from test_dac_pathcheck import _toggles
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _toggle_result(parts):
    return meas_run("path.toggle", MeasInput(parts={f"toggle:{k}": p for k, p in parts.items()},
                                             settings={"dac": {"bits": 24}}))


def test_a_perfect_dac_over_the_analyzers_floor_gives_the_criterions_count_and_the_proven_width():
    res = _toggle_result(_toggles())
    pc = res.checks[0]
    assert pc.word == "cannot tell", pc.detail
    f = pc.figures
    assert f["bitsByCriterion"] == 24 and f["bitsByCriterionFound"], f
    # the width the noise proves, as before: no word length is carried from it (bitsInUseFound false)
    assert f["bitsInUse"] is not None and f["bitsInUse"] < 24 and not f["bitsInUseFound"], f
    rd = res.readings[0]
    assert not rd.is_dash and rd.value == 24, rd
    assert any(f"a path dithered to {f['bitsInUse']} bits would read the same" in n for n in rd.notes), rd.notes
    assert f"the noise proves {f['bitsInUse']} of them kept" in pc.detail, pc.detail


def test_a_path_dithered_to_20_bits_is_never_confirmed():
    pc = _toggle_result(_toggles(noise_dbv=-150.0, faults=[fault("add-dither", word=20)])).checks[0]
    assert pc.word != "confirmed", pc.detail
    assert pc.figures["bitsInUse"] is not None and pc.figures["bitsInUse"] <= 20, pc.figures
    assert any(c["ditheredFrom"] is not None for c in pc.figures["channels"].values()), pc.figures


def test_a_perfect_dac_over_a_quiet_analyzer_is_confirmed_with_every_bit_proven():
    res = _toggle_result(_toggles(noise_dbv=-150.0))
    pc = res.checks[0]
    assert pc.word == "confirmed", pc.detail
    assert pc.figures["bitsInUse"] == 24 and pc.figures["bitsByCriterion"] == 24, pc.figures
    assert res.readings[0].value == 24 and not any("dithered" in n for n in res.readings[0].notes)
