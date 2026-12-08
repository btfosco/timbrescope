"""The DAC page's level cards, from a run on show: a level the clock's gate or a break in the stream shown as a dash
gives the reason the check recorded with it [design 8.4, 7.3]; an upper bound under L1 is rounded outward, so the figure
printed still holds [design errata E20]. (Since 0.14.0 drawn from the run's presentation.)"""
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import _cards, _page, _plant, app     # noqa: E402,F401  (app: the fixture)


def test_the_level_cards_give_the_reason_the_check_recorded(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    why1 = "the clock's gate: an excess scatter of 140 ns, a leakage of −61.2 dBc (clock, DAC plus analyzer)"
    why2 = "withheld for a break in the stream (7.3)"
    res["dac"]["record"].update(l1Dbfs=None, l2V=None, l2VByChannel={}, l1Why=why1, l2Why=why2)
    res["dac"].update(l1Dbfs=None, l2V=None)
    ans, p = _page(c, ctl, tmp, res)
    by = {f["id"]: f for f in p["figures"]}
    assert by["l1Dbfs"]["per"]["LR"]["why"] == why1 and by["l1Dbfs"]["per"]["LR"]["text"] == "—"
    assert by["l2V"]["per"]["LR"]["why"] == "withheld for a break in the stream"        # (its clause number, never in the window)
    page = html.unescape(ans["html"])
    assert "Maximum usable level (the clock's gate" in page and "withheld for a break in the stream" in page


def test_an_upper_bound_under_l1_is_rounded_outward(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["record"].update(l1Dbfs=None, l1UnderDbfs=-12.68, l2V=None, l2VByChannel={})
    res["dac"].update(l1Dbfs=None, l2V=None)
    ans, _ = _page(c, ctl, tmp, res)
    assert _cards(ans["html"])["l1Dbfs"][0][1] == "< −12.6 dBFS"
