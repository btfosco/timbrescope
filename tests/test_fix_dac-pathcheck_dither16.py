"""[design 6.2], the third way: a path that adds 16-bit dither and rounds to 16 bits is not "no rounding to 16 bits".

Dither keeps the signals' mean levels, so the tone dithered for 17 bits shows no harmonics and no shift, and the low-bits
pair comes out intact; the sub-LSB tone comes through, but over the idle noise of a 16-bit dithered word, which is
[design 6.2]'s "reduced with dither" (the second way). The check may not confirm on that: it cannot tell a shorter word
dithered from a DAC whose own noise is that high, and says so on each driven channel."""
from __future__ import annotations

from dac import pathcheck as PC
from dac.sim.faults import fault

from tests.test_dac_pathcheck import _low_parts, _native_dir, _part, _make, TONE  # noqa: F401  (the module's fixture)


def _dithered_parts(word=16):
    flt = [fault("add-dither", word=word)]
    parts = _low_parts(None)
    return {nm: _part(nm, p.sent, faults=flt, fit="unity") for nm, p in parts.items()}


def test_a_path_dithered_to_16_bits_is_not_confirmed_by_the_third_way():
    parts = _dithered_parts()
    pc = PC.dither_way(parts["n1"], parts["n"], parts["lowbits:offset"], parts["lowbits:plain"], parts["sublsb"],
                       full_scale_v=2.0)
    assert pc.word == "cannot tell", pc.detail
    chans = pc.figures["channels"]
    assert set(chans) == {"L", "R"}, chans
    for ch, f in chans.items():
        assert f["word"] == "cannot tell", (ch, f)
        assert f["seen"].get("sublsb") == "reduced with dither" and f.get("ditherFloor"), (ch, f["seen"])
        assert f["rule"] is None, (ch, f)
    assert "16-bit dithered word" in pc.detail, pc.detail
