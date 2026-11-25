"""[AES17 6.2.1]: the level is raised until THD+N reaches -40 dB or the output falls 0.3 dB short, and the maximum input
level is the level at that point; steps above it are no part of the method [design 9.1]. A dash at a ladder step above
a channel's crossing leaves that channel's L1 standing on the steps read under it. A channel whose crossing was not
reached before its dash is still not read, and the lower of the two channels is withheld. Simulated DAC only."""
import pytest

from dac import meas
from dac.meas import aes17 as A

import tests.test_dac_aes17 as TA
from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)

A3 = -0.069         # a soft clip: THD+N reaches -40 dB between -3 and -2 dBFS (test_dac_aes17's truth)


@pytest.fixture(scope="module")
def ladder():
    return TA._ladder({"filter": "sharp", "noise_v": 2e-6, "a3": A3}, (-4, -3, -2, -1, 0))


def _dash_at(monkeypatch, name, ch):
    real = A._thdn

    def planted(ctx, part, c):
        if part.name == name and c == ch:
            raise A._Dash("the analyzer's input was overloaded on this capture")
        return real(ctx, part, c)

    monkeypatch.setattr(A, "_thdn", planted)


def test_a_dash_above_the_crossing_keeps_the_channels_l1(ladder, monkeypatch):
    clean = meas.run("aes17.max_levels", TA._inp(ladder))
    _dash_at(monkeypatch, "ladder:0", "R")
    res = meas.run("aes17.max_levels", TA._inp(ladder))
    for ch in ("L", "R"):
        r = res.reading("l1Dbfs", ch)
        assert not r.is_dash, (ch, r.reason)
        assert r.value == pytest.approx(clean.reading("l1Dbfs", ch).value, abs=1e-9)
    assert any("ladder:0" in n for n in res.reading("l1Dbfs", "R").notes), res.reading("l1Dbfs", "R").notes
    overall = res.reading("l1Dbfs")
    assert overall is not None and not overall.is_dash, overall
    assert overall.value == pytest.approx(clean.reading("l1Dbfs").value, abs=1e-9)
    assert res.record["l1Dbfs"] == pytest.approx(overall.value, abs=1e-9)
    for ch in ("L", "R"):
        assert not res.reading("l2V", ch).is_dash, res.reading("l2V", ch).reason


def test_a_dash_under_the_crossing_still_withholds_the_lower_of_the_two(ladder, monkeypatch):
    _dash_at(monkeypatch, "ladder:-3", "R")
    res = meas.run("aes17.max_levels", TA._inp(ladder))
    r = res.reading("l1Dbfs", "R")
    assert r.is_dash and "ladder:-3" in r.reason, r
    overall = res.reading("l1Dbfs")
    assert overall is not None and overall.is_dash and "not known" in overall.reason, overall
    assert res.record["l1Dbfs"] is None
    assert res.reading("l2V", "L").is_dash
