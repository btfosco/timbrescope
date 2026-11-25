"""[AES17 6.3.7]: the steps go on "until the rms level at the output of the band-pass filter is within 5 dB of the
idle channel noise level". A run whose steps end well above that departs from the clause, and under [design 0,
rule 3] so does every step it exports, not the headline alone."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _get, _inp, _native_dir, _part, _readable, _sig  # noqa: F401

FS = 192000          # no capture-rate departure [AES17 5.2.5], so a complete run would carry the full name


def test_a_sweep_stopped_short_departs_on_the_headline_and_every_step():
    noise_v = 1e-6
    parts = {f"lin:{d}": _part(f"lin:{d}", _sig("sine", freq=997.0, level=float(d)),
                               SimulatedDac(noise_v=noise_v, seed=i + 1), fs=FS)
             for i, d in enumerate(range(-5, -55, -5))}
    parts["zero"] = _part("zero", _sig("zero"), SimulatedDac(noise_v=noise_v, seed=99), fs=FS, seconds=0.5)
    res = M.gain_nonlinearity(_inp(parts, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        rec = res.record["gainNonlinearity"][ch]
        last = _get(res, "gainNonlinearity:-50", ch)
        lvl = float([n for n in last.notes if n.startswith("tone ")][0].split()[1].replace("−", "-"))
        assert rec["stopDb"] is None and lvl - rec["idleDbv"] > 40.0, (lvl, rec["idleDbv"])
        short = [d for d in _get(res, "gainNonlinearity", ch).departures if "the steps played end at" in d]
        assert len(short) == 1, _get(res, "gainNonlinearity", ch).departures
        for d in range(-5, -55, -5):
            r = _get(res, f"gainNonlinearity:{d}", ch)
            assert short[0] in r.departures, (d, r.departures)
            assert r.named == "by the method of AES17 6.3.7", (d, r.named)
