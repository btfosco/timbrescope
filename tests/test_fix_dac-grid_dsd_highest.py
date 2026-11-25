"""The device's highest usable level of DSD is the lower of the two channels, found as L1 is [design 9.1, 9.2; AES17
6.2.1]: it is a figure only when the lower of the two is known exactly. A channel known only to lie under some level
("<") may lie under the other's exact figure, and a channel not read at all may too, so either withholds the figure.
The summary gives the device's figure, not the left channel's.

The procedure's arithmetic is driven by planted readings, as in the other tests of dsd.s2_highest: each level's THD+N
and output per channel are given (None: that level could not be read on that channel)."""
import math
from types import SimpleNamespace

import pytest

from dac.meas import dsd as D
from dac.model import MeasInput


class _Notch:
    def describe(self):
        return "notch at the tone"


def _part(name):
    return SimpleNamespace(name=name, spec=SimpleNamespace(kind="sine", seed=1),
                           sent=SimpleNamespace(profile="high-level", figures={}))


def _run(monkeypatch, plant):
    """plant: {channel: {level dB SA-CD: (THD+N dB, compression dB) or None}}; every channel plays the same levels."""
    levels = sorted(next(iter(plant.values())))
    parts = {f"dsd:lvl:{D._key_num(lvl)}": _part(f"dsd:lvl:{D._key_num(lvl)}") for lvl in levels}
    by_part = {id(p): D._level(n) for n, p in parts.items()}

    def thdn(inp, part, ch):
        lvl = by_part[id(part)]
        if plant[ch][lvl] is None:
            raise D._Dash("the tone could not be read")
        t_db, comp = plant[ch][lvl]
        amp = math.sqrt(2.0) * 10.0 ** ((lvl + comp) / 20.0)
        return {"tone": SimpleNamespace(amp_v=amp), "res": 10.0 ** (t_db / 10.0), "total": 1.0, "stream": None,
                "analyzer": None, "edge": 20000.0, "notch": _Notch()}

    monkeypatch.setattr(D, "_dsd_parts", lambda inp: parts)
    monkeypatch.setattr(D, "_thdn", thdn)
    monkeypatch.setattr(D, "_sacd_v", lambda inp, ch: (1.0, "planted"))
    monkeypatch.setattr(D, "_streams_record", lambda inp, names: {})
    return D.s2_highest(MeasInput(parts={}, settings={}))


_CLEAN = {-20.0: (-90.0, 0.0), 0.0: (-90.0, 0.0), 1.0: (-90.0, 0.0), 2.0: (-90.0, 0.0), D.TOP_DB_SACD: (-90.0, 0.0)}
_LIMITS_AT_1 = {-20.0: (-90.0, 0.0), 0.0: (-50.0, 0.0), 1.0: (-40.0, 0.0), 2.0: (-30.0, 0.0),
                D.TOP_DB_SACD: (-20.0, 0.0)}
# the levels under +2 could not be read, and at +2 THD+N is already past -40 dB: the level lies somewhere under +2
_UNDER_2 = {-20.0: None, 0.0: None, 1.0: None, 2.0: (-30.0, 0.0), D.TOP_DB_SACD: (-20.0, 0.0)}


@pytest.mark.parametrize("bounded", ["L", "R"])
def test_a_bound_above_the_other_channels_figure_still_withholds_the_device_figure(monkeypatch, bounded):
    """One channel exact at +1, the other only known to lie under +2: that one may lie under +1, so the lower of the
    two is not known."""
    other = "R" if bounded == "L" else "L"
    res = _run(monkeypatch, {bounded: _UNDER_2, other: _LIMITS_AT_1})
    hi = res.reading("dsdHighest", bounded)
    assert hi.bound == "<" and hi.value == pytest.approx(2.0)
    assert res.reading("dsdHighest", other).value == pytest.approx(1.0)
    assert res.record["l1DbSacd"] is None


@pytest.mark.parametrize("unread", ["L", "R"])
def test_a_channel_not_read_at_all_withholds_the_device_figure(monkeypatch, unread):
    other = "R" if unread == "L" else "L"
    res = _run(monkeypatch, {unread: {k: None for k in _LIMITS_AT_1}, other: _LIMITS_AT_1})
    assert res.reading("dsdHighest", unread).is_dash
    assert res.record["l1DbSacd"] is None


def test_the_summary_gives_the_limiting_channel(monkeypatch):
    """Left reaches neither by +3.10 dB SA-CD, right reaches -40 dB THD+N at +1: the summary gives +1, not +3.10."""
    res = _run(monkeypatch, {"L": _CLEAN, "R": _LIMITS_AT_1})
    assert res.record["l1DbSacd"] == pytest.approx(1.0)
    assert res.summary == "Highest usable level: 1 dB SA-CD, the lower of the two channels.", res.summary


def test_a_withheld_figure_is_not_summarised_as_a_number(monkeypatch):
    res = _run(monkeypatch, {"L": _LIMITS_AT_1, "R": _UNDER_2})
    assert res.record["l1DbSacd"] is None
    assert res.summary == "Highest usable level: L 1 dB SA-CD; R < 2 dB SA-CD.", res.summary


def test_two_exact_channels_still_give_the_lower(monkeypatch):
    found_2 = {-20.0: (-90.0, 0.0), 0.0: (-60.0, 0.0), 1.0: (-50.0, 0.0), 2.0: (-40.0, 0.0),
               D.TOP_DB_SACD: (-30.0, 0.0)}
    res = _run(monkeypatch, {"L": found_2, "R": _LIMITS_AT_1})
    assert res.record["l1DbSacd"] == pytest.approx(1.0)
