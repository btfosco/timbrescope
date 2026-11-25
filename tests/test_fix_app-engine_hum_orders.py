"""The hum check under the AES17-2020 notch [AES17 5.2.8; design Decision 8]: every one of the mains' first six
multiples is held against both the band the notch removes outright and its second-order response, not the nearest
multiple alone, and not only where the tone misses the removed band. A 330 Hz tone on 50 Hz mains weights the 300 Hz
hum 6.07 dB down at Q 3 (its nearest multiple, 350 Hz, is the seventh), and said nothing. A frequency suggested in
place of the tone is clear of all six both ways.

The response is worked here from its definition, |H|^2 = (f^2 - f0^2)^2 / ((f^2 - f0^2)^2 + (f f0 / Q)^2)."""
import math
import re

import pytest

from app import engine as E

Q = 3.0
ORDERS = 6


def _db(f, f0):
    d = (f * f - f0 * f0) ** 2
    return 10 * math.log10(d / (d + (f * f0 / Q) ** 2))


@pytest.mark.parametrize("f0,mains,order,want", [(330.0, 50.0, 6, 6.07), (395.0, 60.0, 6, 6.25)])
def test_a_multiple_past_the_nearest_is_weighted_and_said(f0, mains, order, want):
    assert _db(order * mains, f0) == pytest.approx(-want, abs=0.01)
    texts = [c["text"] for c in E.hum_checks(f0, mains, 4.4, 2.9, 21600.0, Q)]
    hit = [t for t in texts if f"({order * mains:g} Hz)" in t and "weights any hum there" in t]
    assert len(hit) == 1 and f"{want:.3g} dB down" in hit[0], texts


def test_a_tone_on_one_multiple_and_weighting_another_says_both():
    # 260 Hz on 50 Hz mains, 12 Hz removed outright: 250 Hz taken out with the tone, 300 Hz weighted 3.71 dB down
    texts = [c["text"] for c in E.hum_checks(260.0, 50.0, 12.0, 2.9, 21600.0, Q)]
    assert any("sits on the mains' fifth multiple (250 Hz)" in t for t in texts), texts
    assert any("(300 Hz)" in t and "3.71 dB down" in t for t in texts), texts
    # and no frequency is offered that the notch's response would weight a multiple at
    assert not any("would count it" in t for t in texts), texts


def _suggested(texts):
    for t in texts:
        m = re.search(r"([0-9.]+) Hz would count it", t)
        if m:
            return float(m.group(1))
    return None


@pytest.mark.parametrize("mains", [50.0, 60.0])
@pytest.mark.parametrize("notch", [4.4, 12.0])
def test_every_frequency_suggested_is_clear_of_all_six(mains, notch):
    seen = 0
    for n in range(1, ORDERS + 1):
        for off in (0.0, 2.0, -3.0):
            f0 = n * mains + off
            texts = [c["text"] for c in E.hum_checks(f0, mains, notch, 2.9, 21600.0, Q)]
            f = _suggested(texts)
            if f is None:
                continue
            seen += 1
            for m in range(1, ORDERS + 1):
                assert abs(f - m * mains) > notch, (f0, f, m)
                assert _db(m * mains, f) > -3.0, (f0, f, m)
    assert seen >= 6
