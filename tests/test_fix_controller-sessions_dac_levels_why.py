"""The DAC page with no run on show says the DAC as set now, L1 and L2 for later runs from GET /state's dac block: a level the clock's gate or a break in
the stream made a dash gives the reason the check recorded with it there too [design 8.4, 7.3] (docs/api.md, GET
/state, the dac block: l1Why, l2Why); and GET /api/v1/dac's route help names the two fields.

Demo mode only: a dac run planted in the project as the controller keeps one (no run made)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import BODY_DAC, DEVICE, _generic, window_js, app   # noqa: E402,F401  (app: the fixture)
from app import engine as E                                                           # noqa: E402

WHY1 = "the clock's gate: an excess scatter of 140 ns, a leakage of −61.2 dBc (clock, DAC plus analyzer)"
WHY2 = "withheld for a break in the stream (7.3)"


def _plant(c, ctl, **rec):
    c.set(dac={"source": "Audio device", "device": DEVICE})
    res = _generic()
    res["dac"]["record"].update(rec)
    res["dac"].update({k: rec[k] for k in ("l1Dbfs", "l2V") if k in rec})     # as the run keeps them beside the record
    with ctl.lock:
        ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), res, None)


def test_with_no_run_on_show_the_levels_for_later_runs_give_the_reason_the_state_carries(app):
    import html
    c, ctl, tmp = app
    _plant(c, ctl, l1Dbfs=None, l2V=None, l2VByChannel={}, l1Why=WHY1, l2Why=WHY2)
    st = ctl.state()
    assert st["dac"]["l1Why"] == WHY1 and st["dac"]["l2Why"] == WHY2
    ans = window_js(tmp, BODY_DAC, st, c.schema())
    assert ans["errors"] == []
    ex = html.unescape(ans["extra"])
    assert f"Maximum input level, used by the measurements</th><td class=\"w\"><span class=\"dash\">— ({WHY1})" in ex
    assert "Maximum output level, used by the measurements</th><td class=\"w\"><span class=\"dash\">— (withheld for a break in the stream)" in ex
    assert "(7.3)" not in ex                                           # (a clause number never in the window)


def test_the_dac_route_s_help_names_why_l1_or_l2_has_no_figure():
    from app.server import ROUTES
    doc = next(d for m, pat, name, d in ROUTES if m == "GET" and pat == r"/api/v1/dac")
    assert "l1Why" in doc and "l2Why" in doc
