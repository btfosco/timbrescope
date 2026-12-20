"""An overlay of the run on show says "now shown" in the graph's legend, and never while the page shows a continuous
reading, running or stopped: the page then draws that reading, not the run (0.46.0). In a rendering browser
(tests/browser.py), on the simulated analyzer."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402
from test_saved_runs_browser import READY, UNTIL, _async  # noqa: E402

pytestmark = need_browser

LEGEND = UNTIL + r"""
  var chip = function () { var b = document.querySelector('#graphHead [data-act="overlay-remove"][data-id="__ID__"]'); return b ? b.textContent + ' | ' + b.title : null; };
  var shown = await until(function () { var t = chip(); return t && t.indexOf('now shown') >= 0 ? t : null; });
  // the stopped continuous view of the page held, as the state carries it: the run is not what is drawn
  QA.S.server.liveFrozen = { measurement: 'thd', at: new Date().toISOString(), canKeep: true };
  QA.render(); QA.renderNow();
  var frozen = chip();
  return { shown: shown, frozen: frozen };
"""


def test_an_overlay_of_the_run_on_show_says_so_but_not_beside_a_continuous_reading(tmp_path):
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.new_project("Overlay shown", {"dut": "device", "device": "Amplifier"})
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 16384}})
        ctl.connect()
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
        assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
        rid = ctl.current["thd"]
        ctl.disconnect()
        ctl.set_overlays("thd", [rid])                   # laid over the graph, then the same run on show
        ctl.set_view({"page": "thd"})
        with Browser(tmp_path / "browser") as b:
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": _async(LEGEND.replace("__ID__", rid))}], timeout=180)[0]
        assert "now shown" in got["shown"] and "This run is now the one shown" in got["shown"], got
        assert got["frozen"] is not None and "now shown" not in got["frozen"] and "now the one shown" not in got["frozen"], got
    finally:
        ctl.shutdown()
        srv.stop()
