"""[design 9.2, 4.3]: the DSD level sweep's highest usable level (dsd.s2_highest) with parts the run left out (the
test-file route's record "leftOut": never heard). A level left out below the range S2 reads (under -20 dB SA-CD) is
none of its business; one inside the range stops the search for the threshold there, not the readings above it.

The sweep and the planted compressor are test_dac_dsd_meas's: compression 0, 0, -0.2 and -0.4 dB at 0 to +3 dB
SA-CD, so the output falls 0.3 dB short at +2.5 dB SA-CD."""
import pytest

from tests.test_dac_dsd_meas import MEAS, Player, _dac, _gain_stage, _inp, native, sweep  # noqa: F401

PLANT = {0.0: 0.0, 1.0: 0.0, 2.0: -0.2, 3.0: -0.4}


def _parts(sweep, levels):
    state = {"db": 0.0}
    dac = _dac()
    dac.final_stages.append(_gain_stage(state))
    pl = Player(dac)
    out = {}
    for db in levels:
        state["db"] = PLANT[db]
        out[f"dsd:lvl:{int(db)}"] = pl.part(f"dsd:lvl:{int(db)}", sweep[db])
    return out


def _left(*names):
    return {"leftOut": [{"name": n} for n in names]}


def test_a_quiet_level_left_out_under_s2s_range_changes_nothing(sweep):
    parts = _parts(sweep, PLANT)
    res = MEAS.run("dsd.s2_highest", _inp(parts, record=_left("dsd:lvl:-60")))
    for ch in ("L", "R"):
        hi = res.reading("dsdHighest", ch)
        assert not hi.is_dash and hi.value == pytest.approx(2.5, abs=0.1), hi


def test_a_level_left_out_in_s2s_range_stops_the_threshold_not_the_readings_above_it(sweep):
    parts = _parts(sweep, (0.0, 2.0, 3.0))
    res = MEAS.run("dsd.s2_highest", _inp(parts, record=_left("dsd:lvl:1")))
    for ch in ("L", "R"):
        # every level read is still read, the ones above the gap too
        for db in (0, 2, 3):
            r = res.reading(f"thdnLevel:{db}", ch)
            assert r is not None and not r.is_dash, (db, ch)
        hi = res.reading("dsdHighest", ch)
        # where the output falls short (+2.5) lies over the gap: not found, a bound at the level under it
        assert hi.bound == ">" and hi.value == pytest.approx(0.0, abs=1e-9), hi
        assert "left out" in hi.notes[0]
