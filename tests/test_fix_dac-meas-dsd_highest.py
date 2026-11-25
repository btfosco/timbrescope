"""The highest usable level of DSD found as L1 is [design 9.1, 9.2; AES17 6.2.1]: a criterion already met at the lowest
level played is a "<" bound there, never a number, and the device's figure is the lower of the two channels, withheld
from the record where that lower one is only a bound (as dac.meas.aes17.max_levels treats L1).

The procedure's arithmetic is driven by planted readings: each level's THD+N and output per channel are given, the
part reading (dsd._thdn) and the output at 0 dB SA-CD (dsd._sacd_v, 1 V here) stand in for the capture."""
import math
from types import SimpleNamespace

import pytest

from dac.meas import dsd as D
from dac.model import MeasInput


class _Notch:
    def describe(self):
        return "notch at the tone"


def _part(name, lvl):
    return SimpleNamespace(name=name, spec=SimpleNamespace(kind="sine", seed=1),
                           sent=SimpleNamespace(profile="high-level", figures={}))


def _run(monkeypatch, plant):
    """plant: {channel: {level dB SA-CD: (THD+N dB, compression dB)}}; every channel plays the same levels."""
    levels = sorted(next(iter(plant.values())))
    parts = {f"dsd:lvl:{D._key_num(lvl)}": _part(f"dsd:lvl:{D._key_num(lvl)}", lvl) for lvl in levels}
    by_part = {id(p): D._level(n) for n, p in parts.items()}

    def thdn(inp, part, ch):
        lvl = by_part[id(part)]
        t_db, comp = plant[ch][lvl]
        amp = math.sqrt(2.0) * 10.0 ** ((lvl + comp) / 20.0)
        return {"tone": SimpleNamespace(amp_v=amp), "res": 10.0 ** (t_db / 10.0), "total": 1.0, "stream": None,
                "analyzer": None, "edge": 20000.0, "notch": _Notch()}

    monkeypatch.setattr(D, "_dsd_parts", lambda inp: parts)
    monkeypatch.setattr(D, "_thdn", thdn)
    monkeypatch.setattr(D, "_sacd_v", lambda inp, ch: (1.0, "planted"))
    monkeypatch.setattr(D, "_streams_record", lambda inp, names: {})
    return D.s2_highest(MeasInput(parts={}, settings={}))


def test_a_first_step_already_past_minus_40_db_is_a_bound_not_a_crossing(monkeypatch):
    """THD+N already -30 dB at the lowest level played (-20 dB SA-CD): the level lies somewhere under it."""
    row = {-20.0: (-30.0, 0.0), -10.0: (-25.0, 0.0), 0.0: (-20.0, 0.0)}
    res = _run(monkeypatch, {"L": row, "R": row})
    for ch in ("L", "R"):
        hi = res.reading("dsdHighest", ch)
        assert hi.value == pytest.approx(-20.0) and hi.bound == "<", (ch, hi.value, hi.bound)
    assert res.record["l1DbSacd"] is None
    assert res.record["l1DbSacdByChannel"] == {"L": None, "R": None}


def test_a_first_step_already_short_of_following_is_a_bound(monkeypatch):
    row = {-20.0: (-80.0, -0.5), -10.0: (-80.0, -0.6), 0.0: (-80.0, -0.7)}
    res = _run(monkeypatch, {"L": row, "R": row})
    for ch in ("L", "R"):
        assert res.reading("dsdHighest", ch).bound == "<"
    assert res.record["l1DbSacd"] is None


_CLEAN = {-20.0: (-90.0, 0.0), 0.0: (-90.0, 0.0), 1.0: (-90.0, 0.0), 2.0: (-90.0, 0.0), D.TOP_DB_SACD: (-90.0, 0.0)}
_LIMITS_AT_1 = {-20.0: (-90.0, 0.0), 0.0: (-50.0, 0.0), 1.0: (-40.0, 0.0), 2.0: (-30.0, 0.0),
                D.TOP_DB_SACD: (-20.0, 0.0)}


@pytest.mark.parametrize("limiting", ["L", "R"])
def test_the_device_figure_is_the_limiting_channels(monkeypatch, limiting):
    """One channel reaches neither criterion by +3.10 dB SA-CD, the other reaches -40 dB THD+N at +1 dB SA-CD: the
    device's highest usable level is +1, whichever channel limits it."""
    other = "R" if limiting == "L" else "L"
    res = _run(monkeypatch, {limiting: _LIMITS_AT_1, other: _CLEAN})
    assert res.reading("dsdHighest", limiting).value == pytest.approx(1.0)
    assert res.reading("dsdHighest", other).value == pytest.approx(D.TOP_DB_SACD)
    assert res.record["l1DbSacd"] == pytest.approx(1.0)
    assert res.record["l1DbSacdByChannel"][limiting] == pytest.approx(1.0)


@pytest.mark.parametrize("bounded", ["L", "R"])
def test_a_bound_on_the_limiting_channel_withholds_the_device_figure(monkeypatch, bounded):
    """One channel past -40 dB already at the lowest level, the other found at +1: the device's level is under -20 dB
    SA-CD, known only as a bound, so the record holds no figure."""
    first = {-20.0: (-30.0, 0.0), 0.0: (-25.0, 0.0), 1.0: (-20.0, 0.0), 2.0: (-15.0, 0.0)}
    found = {k: v for k, v in _LIMITS_AT_1.items() if k <= 2.0}
    other = "R" if bounded == "L" else "L"
    res = _run(monkeypatch, {bounded: first, other: found})
    assert res.reading("dsdHighest", bounded).bound == "<"
    assert res.record["l1DbSacd"] is None


@pytest.mark.parametrize("open_ch", ["L", "R"])
def test_a_channel_that_reaches_neither_below_the_format_top_leaves_the_other_limiting(monkeypatch, open_ch):
    """Levels played to +2 only: a channel that reaches neither is "at least +2", the other found at +1 limits the
    device at +1."""
    clean = {k: v for k, v in _CLEAN.items() if k <= 2.0}
    found = {k: v for k, v in _LIMITS_AT_1.items() if k <= 2.0}
    other = "R" if open_ch == "L" else "L"
    res = _run(monkeypatch, {open_ch: clean, other: found})
    assert res.reading("dsdHighest", open_ch).bound == ">"
    assert res.record["l1DbSacd"] == pytest.approx(1.0)


def test_both_channels_only_at_least_withholds_the_device_figure(monkeypatch):
    clean = {k: v for k, v in _CLEAN.items() if k <= 2.0}
    res = _run(monkeypatch, {"L": clean, "R": clean})
    assert res.reading("dsdHighest", "L").bound == ">"
    assert res.record["l1DbSacd"] is None
