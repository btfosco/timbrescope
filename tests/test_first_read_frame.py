"""The window's frame and the parts every measurement page shares, as first-time readers needed them (0.40.0), run in
JavaScriptCore as tests/test_window_js.py runs the window, on the simulated analyzer:

1. The status bar names its two figures as what they are: the input range, and the output range while the outputs
   play; silent, it says "generator off" in that place and gives no output figure; no bare "in"/"out", no "armed".
2. The hookup's state has one name, "Hookup confirmed", in the bar, the page header and the Project page; the header's
   button says what it clears, and its hover holds on a page that plays nothing.
3. The Graph's (i) opens the graph's help, never the result cards', on every measurement page.
4. A run that needs what the project does not give (Output & input impedance a device, Impedance the jig) says so
   before Run, in the run line and the empty graph, with the way to the Project page; Run is still refused as before.
5. Stop and Cancel say what becomes of the run under way."""
import html
import json
import re

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_window_js import window_js  # noqa: E402  (skips off macOS)

import dac.native as N  # noqa: E402
from app.client import Client  # noqa: E402
from app.controller import ApiError, Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("First read")
    c.connect()
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def js(app, body, ui=None, state=None):
    c, ctl, tmp = app
    return window_js(tmp, body, state or ctl.state(), c.schema(), ui)


# a canvas whose every drawing call does nothing (the page stand-in has none), so that the graph draws through
CANVAS = ("var __fake = new Proxy(function () {}, { get: function (t, k) { if (k === 'measureText') return function () { return { width: 10 }; };"
          " return k in t ? t[k] : __fake; }, set: function (t, k, v) { t[k] = v; return true; }, apply: function () { return __fake; } });"
          " var __el0 = __el; __el = function (id) { var e = __el0(id); e.getContext = function () { return __fake; }; return e; };"
          " for (var k in __els) delete __els[k];")


def text(h):
    return html.unescape(re.sub(r"<[^>]+>", "", h))


# ---- 1. the status bar ----------------------------------------------------------------------------------------------------

def test_the_status_bar_names_the_input_range_and_the_output_range_always(app):
    c, ctl, tmp = app
    st = ctl.state()
    a = st["analyzer"]
    sg = lambda v: ("+" if v > 0 else "") + str(v).replace("-", "−")
    for out_on in (None, "1 kHz sine"):                 # silent or playing: the same two settings, never a generator state
        st["analyzer"]["outputOn"] = out_on
        foot = js(app, "return QA.pages.foot();", state=st)
        words = text(foot)
        assert f"input range {sg(a['inputRange'])} dBV · output range {sg(a['outputRange'])} dBV" in words, words
        assert "generator off" not in words and "armed" not in words and " in +" not in words, words
        assert 'title="The ranges set now; a run sets those its page states"' in html.unescape(foot)


# ---- 2. the hookup's one name ---------------------------------------------------------------------------------------------

def test_the_hookup_state_has_one_name_and_its_clear_says_what_it_clears(app):
    c, ctl, tmp = app
    c.confirm_hookup(key=c.hookup()["key"], by="the window test")
    for page in ("thd", "pop"):                        # one that plays, one that only listens
        ans = js(app, "QA.S.server.view.page = " + json.dumps(page) + "; return [QA.pages.bar(), QA.pages.titlebar()];")
        bar, head = (html.unescape(x) for x in ans)
        assert "✓ Hookup confirmed" in text(bar), page
        assert "Hookup confirmed" in text(head) and "Hookup checked" not in text(bar + head), page
        btn = re.search(r'<button[^>]*data-act="hookup-revoke"[^>]*>([^<]*)</button>', head)
        assert btn and btn.group(1) == "Clear confirmation", head
        assert 'title="Withdraw it: the next run that plays asks for the hookup again"' in head
        assert "next tone" not in head
    proj = text(js(app, "QA.S.server.view.page = 'session'; return QA.panels('session');"))
    assert "Hookup confirmationHookup confirmed " in proj.replace("\n", ""), proj[:400]
    c.revoke_hookup()
    proj = text(js(app, "QA.S.server.view.page = 'session'; return QA.panels('session');"))
    assert "Not confirmed: asked for before anything plays" in proj


# ---- 3. the Graph's (i) ---------------------------------------------------------------------------------------------------

def test_the_graph_info_opens_the_graphs_help_on_every_measurement_page(app):
    pages = js(app, "return QA.MEAS;")
    ans = js(app, CANVAS + "var out = {}; QA.MEAS.forEach(function (p) { QA.S.server.view.page = p; QA.graph.invalidate();"
                  " try { QA.graph.render(p); } catch (e) { out[p] = 'threw ' + e; return; }"
                  " var h = document.getElementById('graphHead').innerHTML, m = /data-topic=\"([^\"]+)\"[^>]*aria-label=\"About this graph\"/.exec(h);"
                  " out[p] = m ? m[1] : null; }); return out;")
    assert set(ans) == set(pages)
    assert all(v == "graph" for v in ans.values()), ans
    assert "readings" not in ans.values()


# ---- 4. a prerequisite said before Run ------------------------------------------------------------------------------------

def test_a_missing_prerequisite_is_said_before_run_with_the_way_to_the_project_page(app):
    c, ctl, tmp = app
    st = ctl.state()
    z, i = st["needs"]["zout"], st["needs"]["imp"]
    assert z == "Output impedance measures a device: name it, and its load, on the Project page."
    assert i.startswith("Impedance needs the jig")
    for page, need in (("zout", z), ("imp", i)):
        line = text(js(app, "QA.S.server.view.page = " + json.dumps(page) + "; return QA.pages.runLine(" + json.dumps(page) + ");"))
        assert line == "Not run yet · " + need, line
        empty = js(app, CANVAS + "QA.S.server.view.page = " + json.dumps(page) + "; QA.graph.invalidate(); QA.graph.render(" + json.dumps(page) + ");"
                        " return document.getElementById('plotEmpty').innerHTML;")
        assert text(empty).startswith("No run yet. " + need) and 'data-page="session"' in empty and "Open the Project page" in empty, empty
    # Run is refused as before, with the same words
    c.confirm_hookup(key=c.hookup()["key"], by="the window test")
    with pytest.raises(ApiError) as e:
        ctl.run("zout")
    assert e.value.code == "zout_setup" and str(e.value.message) == z
    # given what it needs, nothing is said
    c.set(session={"dut": "device", "device": "An amplifier", "load": 8.0}, zout={"load2": 4.0})
    assert ctl.state()["needs"]["zout"] is None


# ---- 5. Stop and Cancel say the outcome -----------------------------------------------------------------------------------

def test_stop_and_cancel_say_where_the_outcome_is_told_and_the_page_tells_it(app):
    c, ctl, tmp = app
    assert js(app, "return [QA.stopSays({kind: 'measure'}), QA.stopSays({kind: 'characterise'}, true)];") == [
        "Stops the run; the page then says what was saved", "Cancels it; the page then says what was saved"]
    st = ctl.state()
    for ids, words in ((["r0003"], "Stopped. Saved: run r0003. A run cut short says so on its page, ungraded."),
                       ([], "Stopped. Nothing from it was saved.")):
        st["job"] = {"id": "j0009", "kind": "measure", "measurements": ["tvf"], "state": "cancelled", "runIds": ids,
                     "progress": {"measurement": "tvf"}}
        said = text(js(app, "return [QA.pages.stopped('tvf'), QA.pages.stopped('thd')];", state=st)[0])
        other = js(app, "return QA.pages.stopped('thd');", state=st)
        assert said.startswith(words) and other == "", (said, other)
    st["job"]["state"] = "done"                       # a run that ended by itself: nothing to say
    assert js(app, "return QA.pages.stopped('tvf');", state=st) == ""
