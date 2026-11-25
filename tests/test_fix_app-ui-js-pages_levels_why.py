"""The DAC page's level tiles, from a run on show: a level the clock's gate or a break in the stream shown as a dash
gives the reason the check recorded with it [design 8.4, 7.3]; an upper bound under L1 is rounded outward, so the figure
printed still holds [design errata E20]."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import BODY_DAC, _plant, _rows, _tiles, window_js, app     # noqa: E402,F401  (app: the fixture)


def _extra(c, ctl, tmp, res):
    body = "QA.S.results.dac = { runId: 'r0009', results: " + json.dumps(res) + " };" + BODY_DAC
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ans["errors"] == []
    return ans["extra"]


def test_the_level_tiles_give_the_reason_the_check_recorded(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    why1 = "the clock's gate: an excess scatter of 140 ns, a leakage of −61.2 dBc (clock, DAC plus analyzer)"
    why2 = "withheld for a break in the stream (7.3)"
    res["dac"]["record"].update(l1Dbfs=None, l2V=None, l2VByChannel={}, l1Why=why1, l2Why=why2)
    res["dac"].update(l1Dbfs=None, l2V=None)
    by = {key: _rows(t) for key, label, t in _tiles(_extra(c, ctl, tmp, res))}
    assert by["dac_l1"] == [("—", "", why1)]
    assert by["dac_l2"] == [("—", "", why2)]


def test_an_upper_bound_under_l1_is_rounded_outward(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["record"].update(l1Dbfs=None, l1UnderDbfs=-12.68, l2V=None, l2VByChannel={})
    res["dac"].update(l1Dbfs=None, l2V=None)
    by = {key: _rows(t) for key, label, t in _tiles(_extra(c, ctl, tmp, res))}
    assert by["dac_l1"][0][:2] == ("<−12.6", "dBFS")
