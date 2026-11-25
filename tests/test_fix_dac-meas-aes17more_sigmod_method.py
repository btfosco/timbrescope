"""[AES17 6.4.4] with [design 10.1]: the design takes the clause's rectifier as the envelope of the tone's band, scaled
by 2√2/π, and calls that meeting the clause. The program works it band by band to first order in what is not the tone,
which is its method, stated in each reading's notes, not a departure on every band and the headline. A band about an
odd multiple of the tone that crosses the capture's reach is still a departure (it is rectified only as far as the
reach), and the reading still matches an independent full-wave rectifier there."""
import importlib
import math

from dac.meas import aes17more as M

from test_dac_aes17_more import _get, _inp, _native_dir  # noqa: F401

_L = importlib.import_module("test_fix_dac-model_sigmod_limits")

FIRST_ORDER = "first order in what is not the tone"


def _sig(res, ch):
    return [r for r in res.readings if r.key.startswith("sigModNoise") and r.channel == ch]


def test_the_first_order_working_is_the_method_not_a_departure():
    p, _, _ = _L._part(192000, 3, 0.01)
    res = M.signal_mod_noise(_inp({"sigmod": p}, l1_dbfs=0.0))
    for ch in "LR":
        rs = _sig(res, ch)
        assert len(rs) == 12, [r.key for r in rs]          # eleven third-octave bands and the headline
        for r in rs:
            assert not any(FIRST_ORDER in d for d in r.departures), (r.key, r.departures)
            assert any(FIRST_ORDER in n for n in r.notes), (r.key, r.notes)
            # no band crosses the 86.4 kHz reach at 192 kHz capture (8 x 9998 + 100 Hz lies wholly past it)
            assert not any("reaches past" in d for d in r.departures), (r.key, r.departures)


def test_a_band_cut_at_the_reach_still_departs_and_reads_right():
    fs = 156000
    p, f0, secs = _L._part(fs, 7, 0.01)
    want = _L._rectified_100hz_db(fs, f0, secs, 7, 0.01)
    assert abs(want - 20 * math.log10(2 * 0.01 / (7 * math.pi))) < 0.02, want
    res = M.signal_mod_noise(_inp({"sigmod": p}, l1_dbfs=0.0))
    for ch in "LR":
        assert abs(_get(res, "sigModNoise:100", ch).value - want) < 0.1
        for r in _sig(res, ch):
            assert any(d.startswith("AES17 6.4.4:") and "7 times the tone" in d and "70.2 kHz" in d
                       for d in r.departures), (r.key, r.departures)
            assert not any(FIRST_ORDER in d for d in r.departures), (r.key, r.departures)
            assert not r.named.startswith("AES17"), (r.key, r.named)
