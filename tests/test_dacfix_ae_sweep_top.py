"""A sweep "from 20 Hz to the upper band-edge" [AES17 6.2.3, 6.3.2, 6.6.7] reaches its ends within what AES17 allows a
generator's frequency, ±0.05 % [AES17 5.1.4], which holds every tone moved onto a bin of its loop; a sweep asked to
end up to 1 % short of the band-edge falls short of the clause and says so."""
import pytest

from dac import grid as G


def _custom(first, last):
    return [first] + [f for f in G.aes17_sweep("octave", 20000.0, 48000) if first < f < last] + [last]


@pytest.mark.parametrize("last, says", [(19850.0, "19850 Hz"), (19980.0, "19980 Hz")])
def test_a_sweep_asked_to_end_just_short_of_the_band_edge_departs(last, says):
    got = G.aes17_sweep_shortfalls(_custom(20.0, last), "octave", 20000.0, 48000)
    assert len(got) == 1 and "ends at " + says in got[0] and "20000 Hz" in got[0], got


def test_a_sweep_asked_to_start_just_over_20_hz_departs():
    got = G.aes17_sweep_shortfalls(_custom(20.15, 20000.0), "octave", 20000.0, 48000)
    assert len(got) == 1 and "starts at 20.15 Hz" in got[0] and "not 20 Hz" in got[0], got


@pytest.mark.parametrize("rate", (44100, 48000, 88200, 96000, 176400, 192000))
def test_a_full_sweep_as_moved_onto_its_loops_meets_the_clause(rate):
    for step in ("octave", "third"):
        for edge in (15000.0, 20000.0):
            played = []
            for f in G.aes17_sweep(step, edge, rate):
                n, k = G.loop_length(rate, f, edges=(20.0, edge))
                played.append(G.bin_freq(rate, n, k))
            assert G.aes17_sweep_shortfalls(played, step, edge, rate) == [], (rate, step, edge)
