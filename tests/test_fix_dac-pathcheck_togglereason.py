"""[design 0, rule 2]: the toggle's count, where it is a dash, carries the check's own reason: the toggles stopping
short, a start that is not 12 bits, or a shorter word's dither the noise can't rule out."""
from __future__ import annotations

from dac.meas import run as meas_run
from dac.model import MeasInput

from tests.test_dac_pathcheck import _native_dir, _toggles  # noqa: F401  (the module's fixture)


def _reading(parts, bits=24):
    res = meas_run("path.toggle", MeasInput(parts={f"toggle:{k}": p for k, p in parts.items()},
                                            settings={"dac": {"bits": bits}}))
    return res.readings[0], res.checks[0]


def test_toggles_that_stop_short_say_so():
    rd, pc = _reading(_toggles(12, 20, noise_dbv=-150.0))
    assert rd.value is None, rd
    assert "the toggles stop at bit 20 of 24" in rd.reason, rd.reason
    assert "not found on every channel" not in rd.reason, rd.reason


def test_toggles_that_start_at_13_bits_say_so():
    rd, pc = _reading(_toggles(13, 15, noise_dbv=-150.0))
    assert rd.value is None, rd
    assert "start at bit 13" in rd.reason and "no toggle could be read" not in rd.reason, rd.reason


def test_a_shorter_words_dither_is_the_reason_where_it_is():
    # over the default analyzer floor (about -122 dBFS) the toggles past bit 21 are what a 21-bit dither explains, and
    # stopping at 23 the criterion's count is not found either: a dash, and the dither is named
    rd, pc = _reading(_toggles(12, 23))
    assert rd.value is None, rd
    assert "dithers to" in rd.reason and "stop at bit 23" in rd.reason, rd.reason


def test_a_count_found_is_still_a_number():
    # control: a full run over a quiet analyzer gives the count, and the dither case the criterion's count
    rd, pc = _reading(_toggles(12, 24, noise_dbv=-150.0))
    assert pc.word == "confirmed" and rd.value == 24, (rd, pc.detail)
    rd, pc = _reading(_toggles(12, 24))
    assert rd.value == 24 and any("proves" in n for n in rd.notes), (rd, pc.detail)
