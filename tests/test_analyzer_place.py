"""The analyzer's own place, and a top bar that says where you are (0.54.0).

With no project open the window shows one of two places: Projects (the list, the welcome screen) or Analyzer (the
Analyzer page, less every setting a project saves). The analyzer chip opens the Analyzer page whether or not a project
is open. The bar always says which place is on show and offers the other; with a project open it has the project's name
and "Projects", which closes the project exactly as Close project does and is off while the program would refuse that.
The serial number is not in the bar.

Simulated analyzer only; no sound."""
import html
import json
import re

import pytest

from app import menus as MN
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from browser import Browser, need_browser
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

SHOWN = ["Analyzer characterisation", "Connection", "New releases", "Front panel",                       # the left stack, then the right
         "384 kHz check", "Demo mode", "Diagnostics", "Scripts and the API", "Appearance"]
LEFT_OUT = ["Analyzer sample rate", "Generator safety", "Analyzer settling"]
LINE = ("The sample rate, the settling times, the generator’s safety settings, automatic reconnection and the demo device "
        "are saved in each project. Open a project to change them.")
PART2 = "Part 2 plays through a DAC. To run it, open a project, confirm the DAC’s hookup and run a DAC check."
CLOSES = ("Closes this project and shows the Projects page. Its settings and saved runs are not affected. Its hookup confirmation, "
          "Undo and Redo history and graph overlays are cleared. Any unsaved continuous reading is lost.")
SERIAL = "A7F3C2E19B40"


def text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def titles(h):
    return [html.unescape(t) for t in re.findall(r'<div class="panel[^"]*" data-panel="[^"]*"[^>]*>.*?<b>([^<]*)</b>', h, re.S)]


def draw(tmp, c, st, body, ui=None):
    return window_js(tmp, body, json.loads(json.dumps(st)), c.schema(), ui or {})


def char(ctl):
    return ("QA.S.char = " + json.dumps(json.loads(json.dumps(ctl.characterisation()))) + "; QA.S.c384 = "
            + json.dumps(json.loads(json.dumps(ctl.check_384_info()))) + "; ")


# -- the place, in the API ------------------------------------------------------------------------------------------------

def test_the_view_says_which_of_the_two_places_is_on_show_with_no_project_open(app):
    c, ctl, tmp = app
    assert c.view() == {"page": "projects"} and ctl.state()["view"] == {"page": "projects"}
    assert c.view("analyzer") == {"page": "analyzer"} and ctl.state()["view"] == {"page": "analyzer"}
    assert c.view("projects") == {"page": "projects"}
    # a project's own page is accepted as before: the page the next project opens on; the place on show stays
    c.view("analyzer")
    assert c.view("noise") == {"page": "analyzer"}
    c.new_project("One", dut="none")
    assert c.view() == {"page": "noise"}
    assert c.view("analyzer") == {"page": "analyzer"}
    # closing shows the list, whatever page was open; deleting too
    c.request("POST", "/api/v1/project/close", {})
    assert c.view() == {"page": "projects"}
    c.view("analyzer")
    c.new_project("Two", dut="none")
    c.request("DELETE", "/api/v1/project", {"confirm": "Two"})
    assert c.view() == {"page": "projects"}


def test_the_list_of_projects_is_never_shown_over_an_open_project(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    with pytest.raises(ApiError) as e:
        ctl.set_view({"page": "projects"})
    assert (e.value.status, e.value.code) == (409, "project_open")
    assert "POST /api/v1/project/close" in str(e.value)
    assert ctl.state()["project"]["name"] == "One" and c.view() == {"page": "thd"}
    with pytest.raises(ApiError) as e:
        ctl.set_view({"page": "nowhere"})
    assert e.value.code == "bad_page"


def _refusal(ctl):
    try:
        ctl.close_project()
    except ApiError as e:
        return {"code": e.code, "say": str(e)}
    return None


def test_the_state_says_why_a_project_cannot_be_closed_in_the_refusals_own_words(app):
    c, ctl, tmp = app
    assert ctl.state()["closeRefused"] is None
    c.connect(demo=True)
    c.new_project("One", dut="none")
    assert ctl.state()["closeRefused"] is None
    # a report being written
    rev = ctl.rev
    with ctl.lock:
        ctl.reports_writing += 1
        ctl._bump()
    try:
        said = ctl.state()["closeRefused"]
        assert said == _refusal(ctl) == {"code": "busy", "say": "A report of this project is being written: wait for it before you close the project."}
    finally:
        with ctl.lock:
            ctl.reports_writing -= 1
            ctl._bump()
    assert ctl.rev > rev and ctl.state()["closeRefused"] is None
    # a job waiting at its prompt
    job = c.request("POST", "/api/v1/analyzer/check384", {"part": "quiet"})
    said = ctl.state()["closeRefused"]
    assert said == _refusal(ctl) and said["say"] == f"A measurement is running (job {job['id']}): wait for it or cancel it before you close the project."
    assert ctl.state()["project"]["name"] == "One"
    c.request("POST", f"/api/v1/jobs/{job['id']}/cancel", {})
    ctl.wait_job(job["id"], 30)
    assert ctl.state()["closeRefused"] is None and ctl.close_project() == {"closed": True}


def test_a_report_starting_and_ending_reaches_the_window_at_once(app, monkeypatch):
    from app import report as RP
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("One", dut="none")
    ctl.patch_settings({"thd": {"fft": 32768}, "analyzer": {"settle": 0.1}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    ctl.wait_job(ctl.run("thd")["id"], 60)
    seen = []
    write = RP._write_report

    def spy(*a, **k):
        seen.append((ctl.rev, ctl.state()["closeRefused"]))
        return write(*a, **k)
    monkeypatch.setattr(RP, "_write_report", spy)
    before = ctl.rev
    c.request("POST", "/api/v1/report", {"format": "csv"})
    assert seen and seen[0][0] > before and seen[0][1]["say"].startswith("A report of this project is being written")
    assert ctl.rev > seen[0][0] and ctl.state()["closeRefused"] is None


# -- the Analyzer page with no project open ----------------------------------------------------------------------------------

@pytest.mark.parametrize("connected", [True, False])
def test_the_page_shows_what_belongs_to_the_analyzer_and_leaves_out_what_a_project_saves(app, connected):
    c, ctl, tmp = app
    if connected:
        c.connect(demo=True)
    ctl.set_view({"page": "analyzer"})
    got = draw(tmp, c, ctl.state(), char(ctl) + "return { panels: QA.panels('analyzer'), title: QA.pages.titlebar() };")
    h = got["panels"]
    assert titles(h) == SHOWN
    assert text(re.search(r'<p class="place-note[^>]*>(.*?)</p>', h, re.S).group(1)) == LINE
    # not one control of a setting a project saves: Demo mode's own two buttons are all that writes a setting
    assert set(re.findall(r'data-set="([^"]+)"', h)) == {"analyzer.demo"}
    assert "Automatic reconnection" not in text(h) and "Demo device" not in text(h) and "chosen below" not in text(h)
    assert "sample-rate bar" not in text(h)                       # (not on this page: nothing points at it)
    # every way on from here leads somewhere with no project open
    assert set(re.findall(r'data-page="([^"]+)"', h)) <= {"projects", "analyzer"}
    assert "project’s device" not in text(got["title"]) and "<h1>Analyzer</h1>" in got["title"]
    # with a project open, the whole page, as before
    c.new_project("One", dut="none")
    ctl.set_view({"page": "analyzer"})
    h = draw(tmp, c, ctl.state(), char(ctl) + "return QA.panels('analyzer');")
    assert set(titles(h)) == set(SHOWN + LEFT_OUT) and "place-note" not in h
    assert {"analyzer.rate", "analyzer.settle", "analyzer.relock", "analyzer.outRange", "analyzer.idle", "analyzer.reconnect"} <= set(re.findall(r'data-set="([^"]+)"', h))


def test_what_the_line_names_is_what_a_project_puts_back(app):
    """The settings the page leaves out are those that opening a project replaces; Demo mode is not one of them."""
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    path = ctl.state()["project"]["path"]
    left = {"rate": 96000, "relock": 20, "settle": 1.0, "outRange": 8, "idle": "Keep playing", "reconnect": "Off", "demoDevice": "Line stage"}
    ctl.patch_settings({"analyzer": left})
    ctl.close_project()
    back = {"rate": 48000, "relock": "Measured", "settle": "Measured", "outRange": "Auto", "idle": "Off", "reconnect": "On", "demoDevice": "Loopback"}
    ctl.patch_settings({"analyzer": back})
    ctl.patch_settings({"analyzer": {"demo": True}})
    ctl.open_project(path)
    a = ctl.state()["settings"]["analyzer"]
    assert {k: a[k] for k in left} == left and a["demo"] is True


def test_the_384_checks_second_part_says_what_it_needs_in_place_of_its_button(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    ctl.set_view({"page": "analyzer"})
    st = ctl.state()
    h = draw(tmp, c, st, char(ctl) + "return QA.panels('analyzer');")
    assert re.findall(r'data-act="c384-run"[^>]*data-part="(\w+)"', h) == ["quiet"]
    assert PART2 in text(h)
    # part 1 passed: the characterisation's own list says the same, on this page and on the card
    both = draw(tmp, c, st, char(ctl) + """QA.S.char.check384.parts[0].state = 'passed'; QA.S.char.check384.parts[0].made = '2026-12-01T10:00:00';
      return QA.charRows() + QA.charCard('welcome');""")
    assert 'data-part="dac"' not in both and text(both).count(PART2) == 2
    # the program itself refuses it, as it always has
    ctl.patch_settings({"dac": {"source": "Audio device"}})
    with pytest.raises(ApiError) as e:
        ctl.check_384("dac")
    assert e.value.code == "no_project"
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    # with a project open the button is there
    c.new_project("One", dut="none")
    ctl.set_view({"page": "analyzer"})
    h = draw(tmp, c, ctl.state(), char(ctl) + "return QA.panels('analyzer');")
    assert re.findall(r'data-act="c384-run"[^>]*data-part="(\w+)"', h) == ["quiet", "dac"] and PART2 not in text(h)


# -- the bar ------------------------------------------------------------------------------------------------------------------

def bar(tmp, c, st):
    return draw(tmp, c, st, "return QA.pages.bar();")


def test_the_bar_says_which_place_is_on_show_and_offers_the_other(app):
    c, ctl, tmp = app
    for here, there in (("projects", "analyzer"), ("analyzer", "projects")):
        ctl.set_view({"page": here})
        h = bar(tmp, c, ctl.state())
        place = re.search(r'<div class="seg place".*?</div>', h, re.S).group(0)
        assert text(place) == "Projects Analyzer"
        assert re.findall(r'data-page="(\w+)"[^>]*aria-current="page"', place) == [here]
        assert re.search(rf'<button[^>]*data-act="nav" data-page="{there}"[^>]*>', place)
        assert "No project open" not in h and 'class="chip proj"' not in h and "project-close" not in h


def test_with_a_project_open_the_bar_has_its_name_and_projects_which_closes_it(app):
    c, ctl, tmp = app
    c.new_project("Line stage", dut="none")
    st = ctl.state()
    h = bar(tmp, c, st)
    assert 'class="chip proj" data-act="nav" data-page="session"' in h and 'class="seg place"' not in h
    b = re.search(r'<button[^>]*data-act="project-close"[^>]*>(.*?)</button>', h, re.S)
    assert text(b.group(1)) == "Projects" and f'title="{CLOSES}"' in b.group(0) and " disabled" not in b.group(0)
    # refused by the program: off, its hover the refusal's own words
    say = "A measurement is running (job j0001): wait for it or cancel it before you close the project."
    h = bar(tmp, c, dict(st, closeRefused={"code": "busy", "say": say}))
    b = re.search(r'<button[^>]*data-act="project-close"[^>]*>', h).group(0)
    assert " disabled" in b and f'title="{say}"' in b


@pytest.mark.parametrize("project", [False, True])
def test_the_serial_number_is_on_the_analyzer_page_and_not_in_the_bar(app, project):
    c, ctl, tmp = app
    c.connect(demo=True)
    if project:
        c.new_project("One", dut="none")
    ctl.set_view({"page": "analyzer"})
    st = json.loads(json.dumps(ctl.state()))
    st["analyzer"].update(serial=SERIAL, demo=False)
    st["settings"]["analyzer"]["demo"] = False
    h = bar(tmp, c, st)
    chip = re.search(r'<button[^>]*class="chip num"[^>]*data-page="analyzer".*?</button>', h, re.S).group(0)
    assert SERIAL not in h and "serial" not in chip.lower()
    assert text(chip) == "QA403 connected · 48 kHz"
    assert 'title="The analyzer this window uses (QA403 · connected · 48 kHz): open its page"' in chip
    assert "serial " + SERIAL in text(draw(tmp, c, st, "return QA.panels('analyzer');"))
    st["analyzer"]["demo"] = True
    h = bar(tmp, c, st)
    assert SERIAL not in h and "Demo simulated QA403 · 48 kHz" in text(h)
    st["analyzer"] = {"connected": False, "demo": False, "error": None, "outputOn": None, "reconnecting": False}
    h = bar(tmp, c, st)
    assert "Not connected" in text(h) and SERIAL not in h


def test_a_job_with_no_project_open_can_be_stopped_from_the_bar(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    assert 'data-act="stop"' not in bar(tmp, c, ctl.state())
    job = c.request("POST", "/api/v1/analyzer/check384", {"part": "quiet"})
    try:
        for page in ("projects", "analyzer"):
            ctl.set_view({"page": page})
            h = bar(tmp, c, ctl.state())
            assert 'data-act="stop"' in h and 'data-act="run"' not in h
    finally:
        c.request("POST", f"/api/v1/jobs/{job['id']}/cancel", {})
        ctl.wait_job(job["id"], 30)


def test_the_go_menu_lists_projects_and_the_analyzer(app):
    c, ctl, tmp = app
    assert MN.GO[0] == ("Projects", "page-projects", "", False)
    assert ("Analyzer", "page-analyzer", "", False) in MN.GO


# -- a state that arrives late ---------------------------------------------------------------------------------------------------

def test_a_project_closed_while_a_page_was_being_asked_for_shows_the_list(app):
    """The window holds the page it asked for until a state shows it. A close must not be drawn as that page."""
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    open_ = json.loads(json.dumps(ctl.state()))
    ctl.close_project()
    shut = json.loads(json.dumps(ctl.state()))
    got = window_js_async(tmp, "QA.S.server = null; QA.get = function () { return new Promise(function () {}); };"
                               " var a = %s, b = %s; QA.applyState(a);"
                               " QA.put = function () { return new Promise(function () {}); };"
                               " QA.actions.nav({ dataset: { page: 'analyzer' } });"
                               " QA.applyState(b); done(QA.page());" % (json.dumps(open_), json.dumps(shut)), open_, c.schema())
    assert got == "projects"


# -- in the window ---------------------------------------------------------------------------------------------------------------

READY = "!!(window.QA && QA.S && QA.S.server && QA.S.help && document.querySelector('#bar .chip'))"
WAIT = "var until = async function (f) { for (var i = 0; i < 200; i++) { if (f()) return true; await new Promise(function (r) { setTimeout(r, 50); }); } throw new Error('waited for ' + f); };"
HERE = """{ page: QA.page(), place: (document.querySelector('#bar .place [aria-current]') || {}).textContent || null,
  name: (document.querySelector('#bar .chip.proj') || {}).textContent || null, title: document.title,
  welcome: !document.getElementById('welcome').classList.contains('hidden'), panels: !document.getElementById('panels').classList.contains('hidden'),
  nav: !document.getElementById('nav').classList.contains('hidden') }"""


def do(js):
    return {"eval": "(async function () { " + WAIT + " var click = function (s) { var b = document.querySelector(s); if (!b) throw new Error('no ' + s); if (b.disabled) throw new Error('off: ' + s); b.click(); }; "
                    + js + " })()"}


@pytest.fixture
def served(tmp_path):
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.connect()
    with Browser(tmp_path / "b") as b:
        yield ctl, srv, b
    ctl.shutdown()
    srv.stop()


@need_browser
def test_the_chip_opens_the_analyzer_page_from_the_list_and_projects_leads_back(served):
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    got = b.run(url, 1280, 900, READY, [
        do("return " + HERE + ";"),
        do("click('#bar .chip[data-page=analyzer]'); await until(function () { return QA.page() === 'analyzer'; }); QA.renderNow(); return " + HERE + ";"),
        do("await until(function () { return document.querySelector('#pageExtra .kv-cal'); });"
           " return Array.prototype.map.call(document.querySelectorAll('#panels .panel .panel-head b'), function (e) { return e.textContent; });"),
        # (the Go menu's items, as the menu bar sends them)
        do("var off = QA.usable().off, r = QA.command('page-projects'); await until(function () { return QA.page() === 'projects'; }); QA.renderNow();"
           " return { off: off.filter(function (x) { return /^page-(projects|analyzer|session)$/.test(x); }), r: r, at: " + HERE + ", offThere: QA.usable().off.indexOf('page-projects') >= 0 };"),
        do("QA.command('page-analyzer'); await until(function () { return QA.page() === 'analyzer'; }); return true;")])
    assert got[0] == {"page": "projects", "place": "Projects", "name": None, "title": "QA403 · Projects", "welcome": True, "panels": False, "nav": False}
    there = {"page": "analyzer", "place": "Analyzer", "name": None, "title": "QA403 · Analyzer", "welcome": False, "panels": True, "nav": False}
    assert got[1] == there and got[2] == SHOWN
    assert got[3]["off"] == ["page-session", "page-analyzer"] or set(got[3]["off"]) == {"page-session", "page-analyzer"}
    assert got[3]["r"] is True and got[3]["at"] == got[0] and got[3]["offThere"] is True
    # a reload keeps the place on show, either one
    assert b.run(url, 1280, 900, READY, [do("QA.renderNow(); return " + HERE + ";")]) == [there]
    ctl.set_view({"page": "projects"})
    assert b.run(url, 1280, 900, READY, [do("QA.renderNow(); return " + HERE + ";")]) == [got[0]]


@need_browser
def test_projects_closes_the_project_as_close_project_does_and_is_off_while_a_job_runs(served):
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    ctl.new_project("One", {"dut": "none"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    assert ctl.hookup_info()["confirmed"]
    job = ctl.check_384("quiet")
    ctl.set_view({"page": "analyzer"})
    got = b.run(url, 1280, 900, READY, [
        # its prompt is up: off, saying why; the menu's item off; a press changes nothing
        do("var e = document.querySelector('#bar [data-act=project-close]'); var r = { off: e.disabled, why: e.title, menu: QA.usable().off.indexOf('page-projects') >= 0, cmd: QA.command('page-projects') };"
           " e.click(); await new Promise(function (x) { setTimeout(x, 400); }); r.at = " + HERE + "; return r;")])[0]
    assert got["off"] and got["menu"] and got["cmd"] is False and got["at"]["name"] == "One"
    assert got["why"] == f"A measurement is running (job {job['id']}): wait for it or cancel it before you close the project."
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 30)
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    got = b.run(url, 1280, 900, READY, [
        do("await until(function () { return !document.querySelector('#bar [data-act=project-close]').disabled; });"
           " var why = document.querySelector('#bar [data-act=project-close]').title; click('#bar [data-act=project-close]');"
           " await until(function () { return !QA.S.server.project; }); QA.renderNow(); return { why: why, at: " + HERE + " };")])[0]
    assert got["why"] == CLOSES
    assert got["at"] == {"page": "projects", "place": "Projects", "name": None, "title": "QA403 · Projects", "welcome": True, "panels": False, "nav": False}
    # closing ends the hookup's confirmation, as ever; what was set is in the project
    assert ctl.session is None and ctl.hookup is None


@need_browser
def test_the_384_check_with_no_project_shows_its_prompt_in_both_places_and_its_figures(served):
    """Part 1 plays nothing. It runs from the page; its prompt and its progress are on show wherever the person goes."""
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    ctl.set_view({"page": "analyzer"})
    armed = []
    arm = ctl.qa.arm
    ctl.qa.arm = lambda *a, **k: armed.append(a) or arm(*a, **k)
    got = b.run(url, 1280, 900, READY, [
        do("await until(function () { return document.querySelector('[data-act=c384-run][data-part=quiet]'); }); click('[data-act=c384-run][data-part=quiet]');"
           " await until(function () { return document.querySelector('#banners .banner.wait'); }); return document.querySelector('#banners .banner.wait').textContent;"),
        do("click('#bar [data-page=projects]'); await until(function () { return QA.page() === 'projects' && document.querySelector('#welcome .banner.wait'); });"
           " var e = document.querySelector('#welcome .banner.wait').getBoundingClientRect(); return { top: e.top, stop: !!document.querySelector('#bar [data-act=stop]') };"),
        do("click('#welcome .banner.wait [data-act=job-continue]'); await until(function () { return QA.S.server.job.state !== 'waiting'; });"
           " click('#bar .chip[data-page=analyzer]'); await until(function () { return QA.page() === 'analyzer'; });"
           " for (var i = 0; i < 1200 && QA.jobActive(QA.S.server.job); i++) await new Promise(function (r) { setTimeout(r, 100); });"
           " await until(function () { return document.querySelector('#panels [data-act=c384-view]'); }); click('#panels .panel [data-act=c384-view]');"
           " await until(function () { return document.querySelector('#sheet .c384-dialog'); });"
           " var d = document.querySelector('#sheet .c384-dialog').textContent; click('#sheet [data-act=c384-view]'); return { state: QA.S.server.job.state, d: d.slice(0, 200) };")], timeout=240)
    assert got[0].startswith("The 384 kHz check") and got[1]["top"] < 300 and got[1]["stop"]
    assert got[2]["state"] == "done" and "384 kHz check results" in got[2]["d"] and "sample-rate bar" not in got[2]["d"]
    assert armed == []


@need_browser
def test_nothing_that_plays_starts_with_no_project_but_through_the_sheet(served):
    """Every control of the page pressed, in both places: the analyzer's outputs are never armed and no job starts but the
    384 kHz check's silent part; Characterise opens its sheet, whose Start waits for its own confirmation."""
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    ctl.set_view({"page": "analyzer"})
    armed = []
    arm = ctl.qa.arm
    ctl.qa.arm = lambda *a, **k: armed.append(a) or arm(*a, **k)
    got = b.run(url, 1280, 900, READY, [
        do("await until(function () { return document.querySelector('[data-act=char-open]'); });"
           " var acts = Array.prototype.map.call(document.querySelectorAll('#panels button[data-act], #bar button[data-act]'), function (e) { return e.dataset.act + (e.dataset.part ? ':' + e.dataset.part : ''); });"
           " return acts.filter(function (x, i) { return acts.indexOf(x) === i; }).sort();"),
        do("return ['run', 'once', 'repeat', 'check'].map(function (k) { return QA.command(k); });"),
        do("click('[data-act=char-open]'); await until(function () { return document.querySelector('#sheet .char-dialog'); });"
           " var s = document.querySelector('#sheet [data-act=char-start]'); var r = { off: s.disabled }; QA.actions['char-start'](); await new Promise(function (x) { setTimeout(x, 300); });"
           " r.job = !!QA.S.server.job; click('#sheet [data-act=char-cancel]'); await until(function () { return document.getElementById('sheet').classList.contains('hidden'); }); r.page = QA.page(); return r;")])
    # (the acts that start a job, of all there are: the sheet's opening and the check's silent part)
    assert {a for a in got[0] if a.split(":")[0] in ("run", "single", "repeat", "live", "recipe-run", "c384-run", "char-open", "char-start")} == {"char-open", "c384-run:quiet"}
    assert got[1] == [False] * 4
    assert got[2] == {"off": True, "job": False, "page": "analyzer"} and armed == [] and ctl.job is None
    for call in (lambda: ctl.run("thd"), lambda: ctl.live_start("thd")):
        with pytest.raises(ApiError) as e:
            call()
        assert e.value.code == "no_project"


@need_browser
def test_demo_mode_disconnect_and_the_topics_work_with_no_project(served):
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    ctl.set_view({"page": "analyzer"})
    got = b.run(url, 1280, 900, READY, [
        do("click('#panels [data-act=disconnect]'); await until(function () { return !QA.S.server.analyzer.connected; }); QA.renderNow(); return document.querySelector('#banners').textContent;"),
        do("click('#panels [data-act=connect-demo]'); await until(function () { return QA.S.server.analyzer.connected; }); return QA.S.server.analyzer.demo;"),
        do("click('#panels [data-panel=check384] [data-topic=check384]'); await until(function () { return document.querySelector('#infoPop .pop-more'); }); click('#infoPop .pop-more'); await until(function () { return document.querySelector('#guide .topic'); }); return document.querySelector('#guide .topic .tt').textContent;"),
        do("click('#panels [data-act=theme][data-v=light]'); return until(function () { return document.getElementById('app').classList.contains('light'); });")])
    assert "Connect in demo mode" in got[0] and got[1] is True and got[2] == "384 kHz check" and got[3] is True


@need_browser
@pytest.mark.parametrize("width", [1280, 1440])
def test_nothing_in_the_bar_is_cut_or_wraps(served, width):
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    look = do("QA.renderNow(); QA.barFit(document.getElementById('bar')); var bar = document.getElementById('bar'), cut = [];"
              " Array.prototype.forEach.call(bar.querySelectorAll('button, .chip > *, .seg'), function (e) { if (e.getClientRects().length && !e.closest('.proj') && e.scrollWidth > e.clientWidth + 1) cut.push(e.textContent); });"
              " return { over: bar.scrollWidth - bar.clientWidth, h: bar.getBoundingClientRect().height, cut: cut, side: document.documentElement.scrollWidth - document.documentElement.clientWidth };")
    out = []
    for page in ("projects", "analyzer"):
        ctl.set_view({"page": page})
        out += b.run(url, width, 900, READY, [look])
    ctl.new_project("Push-pull EL84 amplifier, second unit, after the new output transformers", {"dut": "none"})
    for page in ("thd", "session", "analyzer"):
        ctl.set_view({"page": page})
        out += b.run(url, width, 900, READY, [look])
    for o in out:
        assert o["over"] <= 1 and o["h"] <= 60 and o["cut"] == [] and o["side"] <= 0, out


# -- a project opened, closed or changed under a sheet --------------------------------------------------------------------------

UNDER = """
  var S0 = %s, S1 = %s, C = %s; QA.S.server = null; QA.get = function () { return new Promise(function () {}); };
  QA.post = function (p) { return Promise.resolve(JSON.parse(JSON.stringify(C))); };
  QA.S.char = C; QA.applyState(S0);
  %s
  QA.applyState(S1);
  var sh = QA.S.ui.sheet || null;
  done({ charSheet: !!QA.S.ui.charSheet, sheet: !!sh, ticks: sh && sh.checks, before: sh && sh.beforeOk, toast: (QA.S.ui.toast || {}).text || null });"""
CHAR_UP = """await QA.actions['char-open']({ dataset: {} }); QA.actions['char-level']({ dataset: { v: '10' } }); QA.pages.sheet();
  QA.S.ui.charSheet.checks.forEach(function (x, i) { QA.actions['char-check']({ dataset: { i: String(i) } }); });
  if (!QA.S.ui.charSheet.checks.length || !QA.S.ui.charSheet.checks.every(Boolean)) throw new Error('not ticked');"""
HOOKUP_UP = """QA.actions.check(); QA.S.ui.sheet.before = 'Warm it up.'; QA.S.ui.sheet.beforeOk = true;
  QA.S.ui.sheet.checks.forEach(function (x, i) { QA.actions['hookup-check']({ dataset: { i: String(i) }, checked: true }); });
  if (!QA.S.ui.sheet.checks.length || !QA.S.ui.sheet.checks.every(Boolean)) throw new Error('not ticked');"""


def _state(ctl):
    return json.loads(json.dumps(ctl.state()))


def _under(app_, up, change, start=None):
    c, ctl, tmp = app_
    c.connect(demo=True)
    if start:
        c.new_project(start, dut="none")
    s0, ch = _state(ctl), json.dumps(json.loads(json.dumps(ctl.characterisation())))
    change(c, ctl)
    return window_js_async(tmp, UNDER % (json.dumps(s0), json.dumps(_state(ctl)), ch, up), s0, c.schema())


def _again(c, ctl):
    path = ctl.state()["project"]["path"]
    ctl.close_project()
    ctl.open_project(path)


def test_the_characterisation_sheet_closes_whenever_a_project_is_opened_and_says_why(app):
    got = _under(app, CHAR_UP, lambda c, ctl: c.new_project("One", dut="none"))
    assert not got["charSheet"] and got["toast"] == "The sheet closed because a project was opened."


def test_the_characterisation_sheet_closes_though_the_project_was_closed_again_before_the_window_heard(app):
    def there_and_back(c, ctl):
        c.new_project("One", dut="none")
        ctl.close_project()
    got = _under(app, CHAR_UP, there_and_back)
    assert not got["charSheet"] and got["toast"] == "The sheet closed because a project was opened and closed."


def test_a_state_older_than_the_close_leaves_the_sheet_the_close_opened(app):
    """The button's own way: the sheet is up before the window hears that its project closed. A state from before the close,
    and the one that says it, leave it; the next project opened closes it."""
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("One", dut="none")
    s0 = _state(ctl)
    ctl.close_project()
    s1, ch = _state(ctl), json.dumps(json.loads(json.dumps(ctl.characterisation())))
    c.new_project("Two", dut="none")
    s2 = _state(ctl)
    got = window_js_async(tmp, """
      var C = %s, out = []; QA.S.server = null; QA.get = function () { return new Promise(function () {}); };
      QA.post = function () { return Promise.resolve(JSON.parse(JSON.stringify(C))); }; QA.S.char = C;
      QA.applyState(%s); await QA.actions['char-open']({ dataset: {} });
      [%s, %s, %s].forEach(function (s) { QA.applyState(s); out.push(!!QA.S.ui.charSheet); }); done(out);"""
                          % (ch, json.dumps(s0), json.dumps(s0), json.dumps(s1), json.dumps(s2)), s0, c.schema())
    assert got == [True, True, False]


@pytest.mark.parametrize("change, words", [
    (lambda c, ctl: ctl.close_project(), "The sheet closed because the project was closed."),
    (lambda c, ctl: c.new_project("Two", dut="none"), "The sheet closed because another project was opened.")])
def test_a_hookup_sheet_never_stays_up_over_a_project_it_was_not_opened_for(app, change, words):
    got = _under(app, HOOKUP_UP, change, start="One")
    assert not got["sheet"] and got["toast"] == words


def test_a_hookup_sheets_ticks_are_cleared_when_its_project_was_closed_and_opened_again(app):
    got = _under(app, HOOKUP_UP, _again, start="One")
    assert got["sheet"] and got["ticks"] and not any(got["ticks"]) and got["before"] is False
    assert got["toast"] == "The checks were cleared because the project was opened again. Confirm the hookup again."


@need_browser
def test_a_project_opened_by_a_second_window_or_by_a_script_closes_a_sheet_with_a_level_ticked(served):
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    ctl.new_project("A DAC", {"dut": "device", "device": "A DAC"})
    ctl.patch_settings({"dac": {"source": "Test files"}, "session": {"ceiling": 16.5}})
    path = ctl.state()["project"]["path"]
    ctl.close_project()
    ctl.set_view({"page": "analyzer"})
    armed = []
    arm = ctl.qa.arm
    ctl.qa.arm = lambda *a, **k: armed.append(a) or arm(*a, **k)
    up = ("await until(function () { return !QA.S.server.project && document.querySelector('[data-act=char-open]'); }); click('[data-act=char-open]');"
          " await until(function () { return QA.S.ui.charSheet && document.querySelector('#sheet:not(.hidden) .char-level:not(.on)') && !document.querySelector('#sheet .char-level.on'); });"
          " click('[data-act=char-level][data-v=\"10\"]');"
          " var tick = function (i) { return document.querySelector('#sheet [data-act=char-check][data-i=\"' + i + '\"]'); }; await until(function () { return tick(2); });"
          " for (var i = 0; i < 3; i++) { tick(i).click(); await until(function () { return tick(i).checked; }); }"
          " await until(function () { return !document.querySelector('#sheet [data-act=char-start]').disabled; });")
    after = (" await until(function () { return QA.S.server.project; }); QA.renderNow(); QA.actions['char-start'](); await new Promise(function (x) { setTimeout(x, 300); });"
             " return { sheet: !!QA.S.ui.charSheet, shown: !document.getElementById('sheet').classList.contains('hidden'), source: !!document.querySelector('[data-act=char-analyzer-source]'),"
             " toast: document.getElementById('toast').textContent, job: !!QA.S.server.job };")
    got = b.run(url, 1280, 900, READY, [
        # (a script's request, as POST /projects/open is sent by any: the window's own code has no part in it)
        do(up + " await QA.post('/api/v1/projects/open', { path: %s });" % json.dumps(path) + after),
        do("await QA.post('/api/v1/project/close', {}); await until(function () { return !QA.S.server.project; }); await QA.put('/api/v1/view', { page: 'analyzer' }); " + up
           + " var f = document.createElement('iframe'); f.src = location.href; document.body.appendChild(f); await until(function () { var q = f.contentWindow.QA; return q && q.S && q.S.server && q.S.server.recent; });"
             " f.contentWindow.QA.actions['project-open']({ dataset: { path: %s } });" % json.dumps(path) + after)])
    want = {"sheet": False, "shown": False, "source": False, "toast": "The sheet closed because a project was opened.", "job": False}
    assert got == [want, want]
    assert armed == [] and ctl.job is None and ctl.settings["dac"]["source"] == "Test files"


# -- what plays is always shown ----------------------------------------------------------------------------------------------------

def test_with_no_project_the_bar_shows_the_generator_while_the_analyzer_plays(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    pill = lambda h: re.search(r'<(?:button|span)[^>]*class="pill num[^"]*".*?</(?:button|span)>(?:\s*</button>)?', h, re.S)      # noqa: E731
    assert pill(bar(tmp, c, ctl.state())) is None                      # nothing plays and nothing runs
    job = c.request("POST", "/api/v1/analyzer/check384", {"part": "quiet"})
    try:
        st = _state(ctl)
        assert "Generator off" in text(bar(tmp, c, st)) and "outputs-off" not in bar(tmp, c, st)
        st["analyzer"]["outputOn"] = "measuring"
        h = bar(tmp, c, st)
        assert 'data-act="outputs-off"' in h and "Generator on · measuring · Stop" in text(h) and 'data-act="stop"' in h
        # the same words and controls as inside a project
        inside = dict(st, project={"name": "One", "path": "/x/One.qa403", "runs": 0}, view={"page": "analyzer"})
        assert re.search(r'<button[^>]*data-act="outputs-off".*?Stop</span></button>', h, re.S).group(0) in bar(tmp, c, inside)
    finally:
        c.request("POST", f"/api/v1/jobs/{job['id']}/cancel", {})
        ctl.wait_job(job["id"], 30)


def test_a_running_characterisations_output_is_named_without_an_empty_part(app, monkeypatch):
    c, ctl, tmp = app
    c.connect(demo=True)
    seen = []
    from qa403.analyzer import QA403
    real = QA403.record
    monkeypatch.setattr(QA403, "record", lambda self, *a, **k: seen.append(ctl._output_on()) or real(self, *a, **k))
    hk = ctl.characterisation()["sheet"]["levels"][0]["hookup"]
    job = ctl.characterise(by="t", steps=["swap"], level=0, confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])})["id"]
    for _ in range(3000):
        j = ctl.wait_job(job, 0.02)
        if j["state"] == "waiting":
            try:
                ctl.continue_job(job, by="t", prompt=j["prompt"]["n"])
            except ApiError:
                pass
        if j["state"] in ("done", "failed", "cancelled"):
            break
    assert j["state"] == "done" and "measuring" in seen and not any(x and x.rstrip().endswith("·") for x in seen), seen


# -- the smaller points ------------------------------------------------------------------------------------------------------------

def test_close_project_and_new_project_are_off_with_the_refusals_words(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    say = "A report of this project is being written: wait for it before you close the project."
    for shut in (None, {"code": "busy", "say": say}):
        h = draw(tmp, c, dict(ctl.state(), closeRefused=shut), "return QA.panels('session');")
        tags = re.findall(r'<button[^>]*data-act="project-close"[^>]*>', h)
        assert len(tags) == 2
        for t in tags:
            assert (" disabled" in t) is bool(shut) and (f'title="{say}"' in t) is bool(shut), t


def test_projects_waits_for_the_settings_still_being_saved(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    got = window_js_async(tmp, """
      var log = [], free; QA.post = function (p) { log.push(p); return Promise.resolve({ closed: true }); };
      QA._pending.add(new Promise(function (r) { free = r; }).then(function () { log.push('saved'); QA._pending.clear(); }));
      var p = QA.actions['project-close']({ dataset: {} }); log.push('pressed'); free(); await p; done(log);""", _state(ctl), c.schema())
    assert got == ["pressed", "saved", "/api/v1/project/close"]


def test_a_close_names_the_project_it_was_pressed_for_and_closes_no_other(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    st = _state(ctl)
    got = window_js_async(tmp, """
      var sent = [], free; QA.post = function (p, b) { sent.push([p, b]); return Promise.resolve({ closed: true }); };
      QA._pending.add(new Promise(function (r) { free = r; }).then(function () { QA._pending.clear(); }));
      var p = QA.actions['project-close']({ dataset: {} });
      QA.S.server.project = { name: 'Two', path: '/elsewhere/Two' };            // another window opens another meanwhile
      free(); await p; done(sent);""", st, c.schema())
    assert got == [["/api/v1/project/close", {"project": st["project"]["path"]}]]
    with pytest.raises(ApiError) as e:                                              # and the program closes nothing then
        ctl.close_project(project=st["project"]["path"] + " other")
    assert e.value.status == 409 and e.value.code == "project_changed" and ctl.state()["project"]["name"] == "One"
    assert ctl.close_project(project=st["project"]["path"]) == {"closed": True} and ctl.state()["project"] is None


def test_the_card_never_points_at_the_sample_rate_bar_with_no_project_open(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    item = "return QA.char384Item({ available: true, checkedAt: '2026-12-01T10:00:00', parts: [] }).lines.join(' ');"
    for place in ("projects", "analyzer"):
        ctl.set_view({"page": place})
        said = draw(tmp, c, ctl.state(), item)
        assert "sample-rate bar" not in said and "can be chosen as a project’s sample rate" in said, place
    c.new_project("One", dut="none")
    assert "can be chosen in the sample-rate bar" in draw(tmp, c, ctl.state(), item)


@pytest.mark.parametrize("asked", ["projects", "analyzer"])
def test_a_late_answer_for_a_place_is_dropped_once_a_project_is_open(app, asked):
    c, ctl, tmp = app
    ctl.set_view({"page": "analyzer" if asked == "projects" else "projects"})
    s0 = _state(ctl)
    c.new_project("One", dut="none")
    got = window_js_async(tmp, """
      var answer; QA.S.server = null; QA.get = function () { return new Promise(function () {}); }; QA.applyState(%s);
      QA.put = function () { return new Promise(function (r) { answer = r; }); };
      var p = QA.actions.nav({ dataset: { page: '%s' } }); QA.applyState(%s); answer({ page: '%s' }); await p; done(QA.page());"""
                          % (json.dumps(s0), asked, json.dumps(_state(ctl)), asked), s0, c.schema())
    assert got == "thd"


def test_the_words_of_both_places_pass_the_window_words_guard(app):
    """The guard's own pages have a project open (tests/test_window_words.py): the bar, the page and its lines with none
    open are read here, their texts, hovers and names, by the same rules."""
    from test_window_words import RETIRED, RETIRED_WORDS, offences
    c, ctl, tmp = app
    c.connect(demo=True)
    said = []
    for page in ("projects", "analyzer"):
        ctl.set_view({"page": page})
        h = draw(tmp, c, ctl.state(), char(ctl) + "return QA.pages.bar() + (QA.place() === 'analyzer' ? QA.pages.titlebar() + QA.pages.banners() + QA.panels('analyzer') : '');")
        said += [(t, "text") for t in (text(x) for x in re.split(r"</(?:div|p|button|b|span|h1|li)>", h)) if t]
        said += [(html.unescape(t), "title") for t in re.findall(r'(?:title|aria-label)="([^"]*)"', h) if t]
    assert (LINE, "text") in said and ("⚠ " + PART2, "text") in said and len(said) > 80
    bad = [(t, w, offences(t, w)) for t, w in said if "/" not in t and offences(t, w)]
    bad += [(t, w, "retired") for t, w in said if any(r in t for r in RETIRED) or RETIRED_WORDS.search(t)]
    assert not bad, bad
