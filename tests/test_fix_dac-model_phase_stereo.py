"""[AES17 6.8.3] measures each channel separately, and [AES17 6.8.4]'s group delay is computed from that phase: with
the multitone on both channels at once, leakage from the other channel can move the phase at the common tones, so
both readings carry the departure. A multitone on one channel only does not."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _inp, _native_dir, _part, _sig  # noqa: F401

WORDS = "both channels carried the multitone at once"


def _deps(res, key, ch):
    r = res.reading(key, ch)
    assert r is not None and not r.is_dash, (key, ch, r and r.reason)
    return r.departures


def test_a_stereo_multitone_departs_on_phase_and_group_delay():
    p = _part("multitone", _sig("multitone", params={"record_s": 0.5}), SimulatedDac(filter="minimum"), fs=96000,
              periods=20)
    res = M.phase_delay(_inp({"multitone": p}))
    for ch in "LR":
        for key in ("phaseLinearity", "groupDelayVariation"):
            assert any(d.startswith("AES17 6.8.3:") and WORDS in d for d in _deps(res, key, ch)), (key, ch)


def test_a_multitone_on_one_channel_does_not():
    p = _part("multitone", _sig("multitone", channels="L", params={"record_s": 0.5}), SimulatedDac(filter="minimum"),
              fs=96000, periods=20)
    res = M.phase_delay(_inp({"multitone": p}))
    for key in ("phaseLinearity", "groupDelayVariation"):
        assert not any(WORDS in d for d in _deps(res, key, "L")), key
