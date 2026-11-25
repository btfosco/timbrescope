"""GET /state's dac block carries why L1 or L2 has no figure (docs/api.md, GET /state, the dac block): the reason the
DAC check recorded with a level the clock's gate or a break in the stream made a dash [design 8.4, 7.3], so the DAC
page can give it when no run is on show; None when the level was found.

Demo mode only: a dac run planted in the project as the controller keeps one (no run made)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import _generic, app, DEVICE                  # noqa: E402,F401  (app: the fixture)
from app import engine as E                                        # noqa: E402

WHY1 = "the clock's gate: an excess scatter of 140 ns, a leakage of −61.2 dBc (clock, DAC plus analyzer)"
WHY2 = "withheld for a break in the stream (7.3)"


def _plant(c, ctl, **rec):
    c.set(dac={"source": "Audio device", "device": DEVICE})
    res = _generic()
    res["dac"]["record"].update(rec)
    res["dac"].update({k: rec[k] for k in ("l1Dbfs", "l2V") if k in rec})     # as the run keeps them beside the record
    with ctl.lock:
        ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), res, None)


def test_the_state_gives_the_recorded_reason_for_a_missing_l1_and_l2(app):
    c, ctl, _ = app
    _plant(c, ctl, l1Dbfs=None, l2V=None, l2VByChannel={}, l1Why=WHY1, l2Why=WHY2)
    d = c.state()["dac"]
    assert d["l1Dbfs"] is None and d["l2V"] is None
    assert d.get("l1Why") == WHY1 and d.get("l2Why") == WHY2


def test_a_level_found_has_no_reason(app):
    c, ctl, _ = app
    _plant(c, ctl)
    d = c.state()["dac"]
    assert d["l1Dbfs"] is not None and d["l1Why"] is None and d["l2Why"] is None
