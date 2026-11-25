"""[AES17 6.7.3 b, 3.7, 5.1.3; design errata E8]: the toggle's count of bits in use stands as a word length only where
each channel's count is the length found ("confirmed" or "failed"). One channel failing at its kept word beside
another whose toggles went under the noise is not a count of the stereo path's bits: the check's detail and its
reading never state the smaller count as exact, and a record naming one channel's count alone carries none.

Toggle parts come from the simulated DAC through tests/test_dac_pathcheck.py's helpers: one set through a path keeping
16 bits (the toggle fails there on both channels), one set through a DAC whose noise hides the toggles early (cannot
tell); the check reads the first for L and the second for R. The controller runs in demo mode with
tests/test_dac_controller.py's helpers."""
import types

import pytest

from app import dacsource as DS
from dac import dither as D
from dac import pathcheck as PC
from dac.sim.faults import fault
from test_dac_controller import SLOW, checked, ctl, digital  # noqa: F401
from test_dac_pathcheck import FULL_V, _native_dir, _toggles  # noqa: F401

TOGGLE = "word length (toggle)"


@pytest.fixture(scope="module")
def mixed():
    """(the parts, a stand-in for the check's per-channel reader): L reads the 16-bit path's toggles, R the noisy
    DAC's."""
    kept = _toggles(12, 18, faults=[fault("keep-bits", keep=16, rule=D.RULES[0])])
    noisy = _toggles(12, 18, dac_kw={"noise_v": FULL_V * 10 ** (-60.0 / 20.0)})
    return kept, {p.name: noisy[k] for k, p in kept.items()}


@pytest.fixture
def check(mixed, monkeypatch):
    kept, noisy_by_name = mixed
    real = PC._Rec
    monkeypatch.setattr(PC, "_Rec", lambda part, ch: real(noisy_by_name[part.name] if ch == "R" else part, ch))
    return kept


def test_one_channel_failed_beside_one_under_the_noise_is_no_exact_count(check):
    pc = PC.wordlength_toggle(check, 24)
    per = pc.figures["channels"]
    assert per["L"]["word"] == "failed" and per["L"]["bitsInUse"] == 16, per["L"]
    assert per["R"]["word"] == "cannot tell" and per["R"]["bitsInUse"] < 16, per["R"]
    n = per["R"]["bitsInUse"]
    assert pc.word == "failed"
    assert not pc.detail.startswith(f"{n} bits in use"), pc.detail       # R's lower bound, not the path's count
    inp = types.SimpleNamespace(parts_like=lambda pfx: {f"toggle:{k}": p for k, p in check.items()},
                                settings={"dac": {"bits": 24}})
    rd = next(r for r in PC.toggle(inp).readings if r.key == "bitsInUse")
    assert rd.is_dash or rd.bound, rd.words()                           # no plain number standing for the count


def test_a_record_naming_one_channels_count_alone_carries_no_word_length(ctl):
    digital(ctl, device=SLOW)
    per = {"L": {"bitsInUse": 20, "word": "failed"}}
    checked(ctl, paths=[{"name": TOGGLE, "word": "failed", "figures": {"bitsInUse": 20, "bits": 24, "channels": per}}])
    with ctl.lock:
        levels, s = ctl._dac_levels(), ctl.settings
    assert levels["bitsInUse"] is None and DS.input_word_length(s, levels) == (None, "")
    per = {"L": {"bitsInUse": 20, "word": "failed"}, "R": {"bitsInUse": 24, "word": "confirmed"}}
    checked(ctl, paths=[{"name": TOGGLE, "word": "failed", "figures": {"bitsInUse": 20, "bits": 24, "channels": per}}])
    with ctl.lock:
        assert ctl._dac_levels()["bitsInUse"] == 20
