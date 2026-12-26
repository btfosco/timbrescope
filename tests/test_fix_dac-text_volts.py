"""The volts beside a level in dBFS on a tile are the report's [design 9.1, 12.7]: full scale from the gain the device
check measured, and only without one L2 raised by L1, so a DAC that compresses at L1 reads the same on both."""
import json

import pytest

pytest.importorskip("matplotlib")
from test_dac_window_pages import app, window, _made, _rd, _tiles_against_cells, _native_dir  # noqa: E402,F401

from app import dacviews as DV  # noqa: E402
from app import present as PR  # noqa: E402

GAIN = 6.0206        # dB(V/FS): a full-scale sine makes 2.00 V


def _level_rows(c, ctl, tmp, res):
    return {(k, ch): row for k, ch, row in _tiles_against_cells(c, ctl, tmp, res)}      # each row against DV.cell


def _full_scale_row(res):
    """The report's row of the full scale the volts beside each dBFS level are worked out from."""
    return next(r[1] for r in DV.readings_rows(res) if r[0] == "Full scale (the volts beside each dBFS level)")


def _full_scale_card(res):
    """The DAC check page's card of it, a text for each channel."""
    p = PR.present("dac", {"results": res, "runId": "r1", "appVersion": "0.67.0"})
    return {c: x["text"] for c, x in next(f for f in p["figures"] if f["id"] == "#fullScale")["per"].items()}


def test_under_compression_the_tile_s_volts_come_from_the_measured_gain(app):
    c, ctl, tmp = app
    # L1 at full scale with the output 0.27 dB short of following: L2 is 1.94 V where the gain says 2.00 V
    l1, l2 = 0.0, 1.94
    rs = [_rd("level", -20.0, "dBFS", "verified", "L"), _rd("level", -20.0, "dBFS", "verified", "R")]
    res = _made(rs, l1Dbfs=l1, l2V=l2, record={"l1Dbfs": l1, "l2V": l2, "gainDbVfsByChannel": {"L": GAIN, "R": GAIN}})
    rows = _level_rows(c, ctl, tmp, res)
    assert rows[("level", "L")]["sub"] == "200 mV · verified" and rows[("level", "R")]["sub"] == "200 mV · verified"


def test_a_gain_known_only_as_a_reading_or_on_one_channel_is_taken_as_the_report_takes_it(app):
    c, ctl, tmp = app
    l1, l2 = 0.0, 1.94
    gain = {"key": "gainDbVfs", "label": "Gain", "value": GAIN - 1.0, "unit": "dB(V/FS)", "channel": "L", "bound": None,
            "reason": None, "standing": None}
    rs = [_rd("level", -20.0, "dBFS", "verified", "L"), _rd("level", -20.0, "dBFS", "verified", "R")]
    res = _made(rs, l1Dbfs=l1, l2V=l2, record={"l1Dbfs": l1, "l2V": l2})
    res["dac"]["results"].append({"procedure": "aes17.max_levels", "readings": [gain]})
    rows = _level_rows(c, ctl, tmp, res)
    # a channel with no gain of its own is never given the other's: the right takes the run's one L2, 1.94 V, raised by L1
    assert rows[("level", "L")]["sub"] == "178 mV · verified" and rows[("level", "R")]["sub"] == "194 mV · verified"
    # and the report's own row and the check page's card say the same full scale for each channel, and where it is from
    assert _full_scale_row(res) == f"left 1.78 V, {DV.FULL_SCALE_FROM_GAIN}; right 1.94 V, {DV.FULL_SCALE_FROM_L2}"
    assert _full_scale_card(res) == {"L": "1.78 V", "R": "1.94 V"}


def test_with_l1_only_a_bound_the_gain_still_gives_the_volts(app):
    c, ctl, tmp = app
    rs = [_rd("level", -20.0, "dBFS", "verified", "L")]
    res = _made(rs, l1Dbfs=None, l2V=None, record={"l1Dbfs": None, "l2V": None, "gainDbVfs": GAIN})
    rows = _level_rows(c, ctl, tmp, res)
    assert rows[("level", "L")]["sub"] == "200 mV · verified"


def test_with_no_gain_the_tile_takes_l2_raised_by_l1_as_the_report_does(app):
    c, ctl, tmp = app
    l1, l2 = -0.5, 1.99
    rs = [_rd("level", -20.0, "dBFS", "verified", "L"), _rd("level", -20.0, "dBFS", "verified", "R")]
    res = _made(rs, l1Dbfs=l1, l2V=l2, record={"l1Dbfs": l1, "l2V": l2, "l2VByChannel": {"R": 1.9}})
    rows = _level_rows(c, ctl, tmp, res)
    # L2 saved by channel for the right alone is no figure of the left's: the left has no volts, in the report as here
    assert rows[("level", "L")]["sub"] == "verified" and rows[("level", "R")]["sub"] == "201 mV · verified"
    assert _full_scale_row(res) == f"left not known; right 2.01 V, {DV.FULL_SCALE_FROM_L2}"
    assert _full_scale_card(res) == {"L": "—", "R": "2.01 V"}
    # each channel's own L2, and the run's one L2 for both, each raised by L1
    for by, left, right in (({"L": 1.99, "R": 1.9}, "211 mV", "201 mV"), ({}, "211 mV", "211 mV")):
        res = _made(rs, l1Dbfs=l1, l2V=l2, record=dict({"l1Dbfs": l1, "l2V": l2}, **({"l2VByChannel": by} if by else {})))
        rows = _level_rows(c, ctl, tmp, res)
        assert rows[("level", "L")]["sub"] == left + " · verified" and rows[("level", "R")]["sub"] == right + " · verified"
