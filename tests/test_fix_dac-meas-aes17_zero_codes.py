"""[AES17 3.14]: digital zero is dither alone. A part named "zero" that carries all-zero codes is not it: idle channel
noise [AES17 6.4.2], power-line products [AES17 6.5.1] and out-of-band noise [AES17 6.4.3] read on it depart, and
the idle channel noise that low-level noise modulation stops at [AES17 6.4.5; design errata E2] is not taken from it."""
import tests.test_dac_aes17 as TA
import tests.test_dac_aes17_more as TM
from dac import meas
from dac import signals
from dac.meas import aes17more as M
from dac.model import spec
from dac.sim.dac import SimulatedDac

CODES = "all-zero codes"


def _zero(mode, part_fn, **kw):
    sig = signals.make(spec("zero", 48000, zero=mode))
    return part_fn("zero", sig, SimulatedDac(filter="sharp", noise_v=10e-6), **kw)


def test_idle_noise_on_all_zero_codes_departs():
    ok = meas.run("aes17.idle_noise", TA._inp({"zero": _zero("dither", TA._part)}))
    assert not any(CODES in d for d in ok.reading("idleNoise", "L").departures)
    res = meas.run("aes17.idle_noise", TA._inp({"zero": _zero("codes", TA._part)}))
    for ch in "LR":
        r = res.reading("idleNoise", ch)
        assert any(d.startswith("AES17 6.4.2") and CODES in d for d in r.departures), r.departures
        assert r.named != "AES17 6.4.2", r


def test_power_line_and_out_of_band_noise_on_all_zero_codes_depart():
    codes = _zero("codes", TM._part, fs=192000)             # the high-pass of 6.4.3 needs the capture's reach
    for proc, key, clause in (("aes17more.power_line", "powerLine", "6.5.1"),
                              ("aes17more.oob_noise", "oobNoise", "6.4.3")):
        res = meas.run(proc, TM._inp({"zero": codes}))
        r = TM._get(res, key, "L")
        assert any(d.startswith(f"AES17 {clause}") and CODES in d for d in r.departures), (proc, r.departures)


def test_the_idle_stop_is_not_taken_from_all_zero_codes():
    inp = TM._inp({"zero": _zero("codes", TM._part)})
    idle, words = M._idle_dbv(inp, "L", 20000.0, None)
    assert idle is None, (idle, words)
    assert CODES in M._zero_unread(inp)
    good = TM._inp({"zero": _zero("dither", TM._part)})
    assert M._idle_dbv(good, "L", 20000.0, None)[0] is not None
