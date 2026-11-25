"""[design 6.2], the sub-LSB tone: a clean tone over a low noise does not show the path keeps 24 bits.

A path that dithers to 18 or 20 bits keeps the -110 dBFS tone at its level and adds no harmonics (TPDF dither keeps
the mean of the signal); its noise, about -106 and -118 dBFS in 20 Hz to 20 kHz at 48 kHz (6.02 N - 3.01 dB under
full scale to half the rate [design Appendix B], in the share of the band), is far under the 16-bit word's. The check
may not call either a true 24-bit path, nor confirm it."""
from __future__ import annotations

import pytest

from dac import pathcheck as PC
from dac.sim.faults import fault

from tests.test_dac_pathcheck import FULL_V, TONE, _make, _native_dir, _part  # noqa: F401  (the module's fixture)


@pytest.mark.parametrize("word", (18, 20))
def test_a_path_dithered_to_18_or_20_bits_is_not_confirmed_as_24_bits(word):
    sub = _part("sublsb", _make("sublsb", freq=TONE), faults=[fault("add-dither", word=word)], fit="unity")
    pc = PC.sublsb(sub, FULL_V)
    assert pc.word != "confirmed", (word, pc.figures.get("way"), pc.detail)
    assert "true 24-bit" not in pc.detail and "24-bit path" not in pc.detail, (word, pc.detail)
    # what it saw is reported: the tone, the limits of the harmonics not seen, the noise
    f = pc.figures
    assert f["way"] == "clean" and f["harmonicLimitsDbc"] and "toneDbfs" in f and "noiseDbfs" in f, f
    assert "dBc" in pc.detail and "in the band" in pc.detail, pc.detail


def _printed_limit(detail):
    import re
    m = re.search(r"each under (\S+) dBc", detail)
    assert m, detail
    return float(m.group(1).replace("−", "-"))


def test_the_printed_harmonic_limit_holds_the_stored_one(monkeypatch):
    # "each under" a figure is a bound: it is rounded up, so a limit of -24.6 dBc never reads "under -25 dBc"
    seen = {"way": "clean", "sentDbfs": -110.0, "toneDbfs": -110.0, "toneHz": TONE, "noiseDbfs": -130.0,
            "l16Dbfs": -94.1, "harmonicLimitsDbc": {"2": -30.2, "3": -24.6}}
    monkeypatch.setattr(PC, "_sub_way", lambda *a, **k: dict(seen))
    pc = PC._sublsb_ch(None, FULL_V, "L")
    assert _printed_limit(pc.detail) >= -24.6, pc.detail


@pytest.mark.parametrize("word", (18, 20))
def test_the_printed_limit_holds_on_a_simulated_path(word):
    sub = _part("sublsb", _make("sublsb", freq=TONE), faults=[fault("add-dither", word=word)], fit="unity")
    pc = PC.sublsb(sub, FULL_V)
    for ch, c in (pc.figures.get("channels") or {"": pc.figures}).items():
        # each channel's own sentence ("L: ..."), or the one sentence both channels share
        own = pc.detail.split(f"{ch}: ", 1)[1].split(" R: ", 1)[0] if ch and f"{ch}: " in pc.detail else pc.detail
        worst = max(c["harmonicLimitsDbc"].values())
        assert _printed_limit(own) >= worst, (ch, worst, own)
