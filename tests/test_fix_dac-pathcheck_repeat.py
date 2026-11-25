"""The level check against the same DAC's earlier run allows for what a reading repeats to over minutes
[design 6.2, 7.3; design 15.2, the row for 7.2 item 3; design 0, rule 2].

A reading repeats to 0.1 dB over minutes [design 7.3, last bullet], and two readings may differ by three times their
repeatability [design 15.2, 7.2 item 3]. The same DAC, untouched, checked again some minutes later may read 0.1 dB
apart, so a difference past the 0.05 dB starting value [design 15.2, 6.2] but within 0.3 dB is "cannot tell", never
"failed" (a failed device check stops every later DAC measurement). Within 0.05 dB stays "confirmed"; a real change of
volume (1 dB, 6 dB) still fails. The same rule holds for the gain at a linear drive. Plain figures, no simulation."""
from __future__ import annotations

from dac import pathcheck as PC

V = 2.0


def _v(db: float) -> float:
    return V * 10 ** (db / 20.0)


def test_a_difference_within_the_readings_spread_over_minutes_is_cannot_tell():
    pc = PC.level(_v(-0.15), None, V)
    assert pc.word == "cannot tell", pc.detail
    assert "−0.15 dB" in pc.detail and "repeat to over minutes" in pc.detail, pc.detail
    assert "volume or level change" not in pc.detail, pc.detail
    # the gain at a linear drive held the same way
    pc = PC._level({"L": V, "R": V}, None, {"L": V, "R": V}, gains={"L": (-0.15, 0.0), "R": (0.0, 0.0)})
    assert pc.word == "cannot tell", pc.detail
    assert "gain −0.15 dB" in pc.detail, pc.detail


def test_within_the_starting_value_is_confirmed_and_a_real_change_still_fails():
    assert PC.level(_v(-0.04), None, V).word == "confirmed"
    for db in (-0.5, -1.0, -6.0):
        pc = PC.level(_v(db), None, V)
        assert pc.word == "failed", (db, pc.detail)
        assert "volume or level change" in pc.detail, pc.detail
    pc = PC._level({"L": V, "R": V}, None, {"L": V, "R": V}, gains={"L": (-1.0, 0.0), "R": (0.0, 0.0)})
    assert pc.word == "failed", pc.detail
