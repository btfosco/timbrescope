"""Characterising the analyzer from inside a project (0.54.0): one button, "Close the project and characterise…", with what
it does listed under it, and Reopen afterwards.

The analyzer is characterised with no project open. In a project the Analyzer page's section shows what is saved and that
one button. It closes the project by the route every close takes (refused, nothing else is done), shows the Analyzer page
and opens the sheet for the project's input wiring, no level chosen. The program offers the project again in one step with
the close (GET /state's reopen), so nothing after it can lose the offer; the page shows it as "Reopen <name>" until any
project is opened or its folder is gone. A project opened again asks for its hookup again. What a close drops is said in
the same words wherever a control closes a project, and the list of projects is "Projects" wherever a person reads.

Simulated analyzer only; no sound."""
import html
import json
import re
import shutil
import time
from pathlib import Path

import pytest

from app import client as CL
from app import server as SV
from app.controller import ApiError, Controller
from app.store import Store
from browser import need_browser
from test_analyzer_place import READY, char, do, served, text  # noqa: F401  (served: a fixture)
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

ROOT = Path(__file__).resolve().parents[1]
BUTTON = "Close the project and characterise…"
STAYS = "Its settings and its saved runs stay saved."
CLEARS = "Its hookup confirmation, its Undo history and its graph overlays are cleared."
LOST = "A continuous reading that was not saved is lost."
CONNECT = "Connect the analyzer first."


def listed(name, wiring):
    return ["The outputs go silent and this project closes. " + STAYS, CLEARS + " " + LOST,
            f"The sheet “Characterise this analyzer” opens, set to this project’s input wiring: {wiring} inputs. The project’s "
            "Generator level limit does not apply to it: the sheet asks how loud the analyzer may play.",
            f"Afterwards, “Reopen {name}” on the Analyzer page opens the project again. Its hookup is then confirmed again "
            "before anything plays."]


def confirm(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")


def start(ctl, **kw):
    """The characterisation started as its sheet starts it, at 0 dBV: its job's id."""
    hk = ctl.characterisation()["sheet"]["levels"][0]["hookup"]
    return ctl.characterise(by="the test", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])}, level=0, **kw)["id"]


def refusal(f):
    with pytest.raises(ApiError) as e:
        f()
    return {"code": e.value.code, "say": str(e.value)}


# -- the API ------------------------------------------------------------------------------------------------------------------

def test_the_close_offers_the_project_again_only_when_it_is_asked_to(app):
    c, ctl, tmp = app
    c.new_project("Line stage", dut="none")
    assert ctl.state()["reopen"] is None
    c.request("POST", "/api/v1/project/close", {})
    assert ctl.state()["reopen"] is None and c.view() == {"page": "projects"}
    c.open_project(ctl.store.recent()[0]["path"])
    path = ctl.state()["project"]["path"]
    assert c.close_project(reopen=True) == {"closed": True}
    st = c.request("GET", "/api/v1/state")
    assert st["project"] is None and st["view"] == {"page": "analyzer"}
    assert st["reopen"] == {"name": "Line stage", "path": path, "wiring": "balanced", "refused": None}
    # closed again with none open: the offer stands, asked for or not
    for kw in ({}, {"reopen": True}):
        c.close_project(**kw)
        assert ctl.state()["reopen"]["name"] == "Line stage"


def test_a_refused_close_does_nothing_more(app, monkeypatch):
    c, ctl, tmp = app
    c.new_project("Line stage", dut="none")
    c.connect(demo=True)
    c.view("noise")
    confirm(ctl)

    def same():
        st = ctl.state()
        assert st["project"]["name"] == "Line stage" and st["reopen"] is None and st["view"] == {"page": "noise"}
        return st
    assert refusal(lambda: ctl.close_project(reopen="yes"))["code"] == "bad_request"
    assert same()["hookup"]["confirmed"]
    ctl.reports_writing += 1
    r = refusal(lambda: ctl.close_project(reopen=True))
    assert r["code"] == "busy" and "report" in r["say"] and same()["closeRefused"] == r and same()["hookup"]["confirmed"]
    ctl.reports_writing -= 1
    job = ctl.check_384("quiet")["id"]
    r = refusal(lambda: ctl.close_project(reopen=True))
    assert r["code"] == "busy" and same()["closeRefused"] == r
    ctl.cancel_job(job)
    ctl.wait_job(job, 30)
    # a project that cannot be saved is not closed either
    monkeypatch.setattr(ctl, "_save_settings", lambda: (_ for _ in ()).throw(OSError("the disk is full")))
    with pytest.raises(OSError):
        ctl.close_project(reopen=True)
    same()


def test_once_the_project_has_closed_the_offer_stands_whatever_fails_after(app, monkeypatch):
    c, ctl, tmp = app
    c.new_project("Line stage", dut="none")
    c.connect(demo=True)
    monkeypatch.setattr(ctl, "_analyzer_follows", lambda a: (_ for _ in ()).throw(RuntimeError("lost")))
    with pytest.raises(RuntimeError):
        ctl.close_project(reopen=True)
    st = ctl.state()
    assert st["project"] is None and st["reopen"]["name"] == "Line stage" and st["view"] == {"page": "analyzer"}


@pytest.mark.parametrize("path, wiring", [({"mode": "Unbalanced"}, "unbalanced"), ({"mode": "Balanced"}, "balanced"),
                                          ({"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}, "unbalanced"),
                                          ({"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}, "balanced")])
def test_the_offer_carries_the_projects_input_wiring(app, path, wiring):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    c.set(path=path)
    ctl.close_project(reopen=True)
    assert ctl.state()["reopen"]["wiring"] == wiring


def test_the_offer_goes_when_any_project_is_opened_or_its_folder_is_gone(app):
    c, ctl, tmp = app
    c.new_project("Another", dut="none")
    other = ctl.state()["project"]["path"]

    def shut(name):
        c.new_project(name, dut="none")
        path = ctl.state()["project"]["path"]
        ctl.close_project(reopen=True)
        assert ctl.state()["reopen"]["path"] == path
        return path
    one = shut("One")
    c.open_project(other)                               # another one
    assert ctl.state()["reopen"] is None
    c.close_project()                                   # closed plainly: nothing comes back
    assert ctl.state()["reopen"] is None
    shut("Two")
    c.new_project("Three", dut="none")                  # one made
    assert ctl.state()["reopen"] is None
    c.open_project(one)
    ctl.close_project(reopen=True)
    c.open_project(one)                                 # itself
    assert ctl.state()["reopen"] is None
    # its folder gone: no offer, and an offer pressed before the window heard of it is refused and brings the window up to date
    gone = shut("Four")
    shutil.rmtree(gone)
    rev = ctl.rev
    assert refusal(lambda: ctl.open_project(gone))["code"] == "no_such_project"
    assert ctl.rev > rev and ctl.state()["reopen"] is None
    # deleted in the program: it was open, so there was no offer, and there is none after
    c.new_project("Five", dut="none")
    c.request("DELETE", "/api/v1/project", {"confirm": "Five"})
    assert ctl.state()["reopen"] is None


def test_the_offer_is_not_carried_over_a_relaunch_where_the_project_is_the_first_recent_one(tmp_path):
    def make():
        return Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    ctl = make()
    ctl.new_project("One", {"dut": "none"})
    ctl.close_project(reopen=True)
    ctl.shutdown()
    ctl = make()
    st = ctl.state()
    assert st["reopen"] is None and st["view"] == {"page": "projects"} and st["recent"][0]["name"] == "One" and st["recent"][0]["exists"]
    ctl.shutdown()


def test_the_offer_waits_while_a_characterisation_runs_and_stands_after_it_ends_fails_or_is_stopped(app, monkeypatch):
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("One", dut="none")
    path = ctl.state()["project"]["path"]
    ctl.close_project(reopen=True)

    def free():
        r = ctl.state()["reopen"]
        return r["name"] == "One" and r["refused"] is None
    # stopped at its first prompt; while it waits, the very refusal that opening a project gets
    job = start(ctl, steps=["shorted"])
    ctl.wait_job(job, 0.2)
    assert ctl.state()["reopen"]["refused"] == refusal(lambda: ctl.open_project(path))
    assert ctl.state()["reopen"]["refused"]["code"] == "busy"
    ctl.cancel_job(job)
    ctl.wait_job(job, 30)
    assert ctl.job_info(job)["state"] == "cancelled" and free()
    # failed
    from app import characterise as CH
    real = CH.run
    monkeypatch.setattr(CH, "run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the analyzer went away")))
    job = start(ctl, steps=["shorted"])
    ctl.wait_job(job, 30)
    assert ctl.job_info(job)["state"] == "failed" and free()
    monkeypatch.setattr(CH, "run", real)
    # ended
    job = start(ctl, steps=["shorted"])
    for _ in range(2000):
        j = ctl.job_info(job)
        if j["state"] == "waiting":
            ctl.continue_job(job, by="the test", prompt=j["prompt"]["n"])
        if j["state"] in ("done", "failed", "cancelled"):
            break
        ctl.wait_job(job, 0.05)
    assert ctl.job_info(job)["state"] == "done" and free()


def test_what_a_close_drops_and_what_stays_saved_are_what_the_words_say(app):
    """The trace behind the words: the hookup confirmation, the Undo steps, the overlays and a continuous reading that was
    not saved go; every setting and every run is there when the project is opened again, which asks for its hookup again."""
    c, ctl, tmp = app
    c.new_project("One", dut="none", device="A line stage")
    c.connect(demo=True)
    c.set(thd={"fft": 16384, "avg": 1}, path={"mode": "Unbalanced"}, session={"ceiling": 6.0})
    confirm(ctl)
    ids = []
    for _ in range(2):
        job = ctl.run("thd")["id"]
        ctl.wait_job(job, 60)
        assert ctl.job_info(job)["state"] == "done", ctl.job_info(job)
        ids.append(ctl.state()["current"]["thd"])
    ctl.set_overlays("thd", [ids[0]])
    ctl.live_start("thd")
    for _ in range(200):
        if ctl.live is not None and ctl.live.latest is not None:
            break
        time.sleep(0.02)
    ctl.live_stop()
    st = ctl.state()
    assert st["hookup"]["confirmed"] and st["history"]["undo"] and st["overlays"]["thd"] == [ids[0]] and st["liveFrozen"]["canKeep"]
    settings, path = json.loads(json.dumps(st["settings"])), st["project"]["path"]
    ctl.close_project(reopen=True)
    assert ctl.hookup is None and not ctl.qa.armed and ctl.state()["liveFrozen"] is None and ctl.live is None and ctl.idle is None
    ctl.open_project(path)
    st = ctl.state()
    assert st["view"] == {"page": "analyzer"} and st["reopen"] is None
    assert not st["hookup"]["confirmed"] and not st["history"]["undo"] and st["overlays"]["thd"] == [] and st["liveFrozen"] is None
    assert json.loads(json.dumps(st["settings"])) == settings and [r["id"] for r in st["runs"]] == ids
    assert refusal(lambda: ctl.run("thd"))["code"].startswith("hookup")


def test_with_the_project_closed_neither_its_limit_nor_its_dac_source_reaches_the_sheet(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("A DAC", dut="device", device="A DAC")
    c.set(dac={"source": "Test files"}, path={"mode": "Unbalanced"})
    sheet = ctl.characterisation()["sheet"]
    assert sheet["playsBlocked"] and [lv["enabled"] for lv in sheet["levels"]] == [True, False, False]
    # a script may still ask inside a project, and is refused as before above its limit
    c.set(dac={"source": "Analyzer outputs"})
    hk = ctl.characterisation()["sheet"]["levels"][1]["hookup"]
    r = refusal(lambda: ctl.characterise(confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])}, level=10))
    assert r["code"] == "level_above_ceiling"
    c.set(dac={"source": "Test files"})
    ctl.close_project(reopen=True)
    sheet = ctl.characterisation()["sheet"]
    assert not sheet["playsBlocked"] and all(lv["enabled"] for lv in sheet["levels"]) and sheet["level"] is None


# -- the window's own code -----------------------------------------------------------------------------------------------------

SECTION = """var h = QA.charRows(), b = h.match(/<button type="button" class="run" data-act="project-characterise"([^>]*)>([^<]*)</) || [];
  return { html: h, attrs: b[1] || null, words: b[2] || null, page: QA.panels('analyzer') };"""


def section(tmp, c, ctl, pre="", st=None):
    return window_js(tmp, char(ctl) + pre + SECTION, st or json.loads(json.dumps(ctl.state())), c.schema())


def items(h):
    return [text(x) for x in re.findall(r"<li>(.*?)</li>", re.search(r'id="charCloseDoes">(.*?)</ol>', h, re.S).group(1), re.S)]


@pytest.mark.parametrize("path, wiring", [({"mode": "Unbalanced"}, "unbalanced"), ({"mode": "Balanced"}, "balanced"),
                                          ({"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}, "unbalanced"),
                                          ({"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}, "balanced")])
def test_in_a_project_one_button_with_all_it_does_in_view(app, path, wiring):
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("EL84 & friends", dut="none")
    c.set(path=path)
    # (a choice made on the card before the project was opened is not the project's wiring)
    got = section(tmp, c, ctl, "QA.S.ui.charPick = { v: '%s' };" % ("balanced" if wiring == "unbalanced" else "unbalanced"))
    h = got["html"]
    assert got["words"] == BUTTON and "disabled" not in got["attrs"] and 'aria-describedby="charCloseDoes"' in got["attrs"]
    assert items(h) == listed("EL84 & friends", wiring)
    assert "This one button does all of this, in order:" in text(h) and "<details" not in h.split('id="charCloseDoes"')[1]
    # the saved states as before, and no other way to the sheet: neither its button nor the choice of wiring
    assert h.count('class="char-kind-head"') == 4 and 'data-topic="char_in_project"' in h
    assert 'data-act="char-open"' not in got["page"] and 'data-act="char-pick"' not in got["page"] and "Reopen" not in text(got["page"].replace(h, ""))
    # with none open the section is as it was
    ctl.close_project()
    got = section(tmp, c, ctl)
    assert got["words"] is None and 'data-act="char-open"' in got["html"] and 'data-act="char-pick"' in got["html"]


def test_the_button_is_off_with_its_cause_whenever_the_close_or_the_sheet_would_be_refused(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")

    def off(got, why):
        assert got["words"] == BUTTON and " disabled" in got["attrs"], got["attrs"]
        assert f'title="{html.escape(why)}"' in got["attrs"]
        assert text(re.search(r'class="hint warn char-close-why">(.*?)</div>', got["html"], re.S).group(1)) == why
        assert items(got["html"]) == listed("One", "balanced")          # what it does stays in view
    got = section(tmp, c, ctl)                                           # no analyzer
    off(got, CONNECT)
    assert "No analyzer is connected" in text(got["html"])
    c.connect(demo=True)
    assert " disabled" not in section(tmp, c, ctl)["attrs"]
    job = ctl.check_384("quiet")["id"]
    off(section(tmp, c, ctl), refusal(ctl.close_project)["say"])
    ctl.cancel_job(job)
    ctl.wait_job(job, 30)
    ctl.reports_writing += 1
    off(section(tmp, c, ctl), refusal(ctl.close_project)["say"])
    ctl.reports_writing -= 1
    # the analyzer lost since the section's figures were read
    st = json.loads(json.dumps(ctl.state()))
    st["analyzer"]["connected"] = False
    off(section(tmp, c, ctl, st=st), CONNECT)
    # a DAC as the project's signal source turns nothing off: it goes with the project, and the section doesn't speak of it
    c.set(dac={"source": "Test files"})
    got = section(tmp, c, ctl)
    assert " disabled" not in got["attrs"] and "Signal source" not in text(got["html"])


PRESS = """
  %s
  var C = QA.S.char, posts = [], fails = [], REFUSE = %s;
  QA.fail = function (e) { fails.push(e.message); };
  QA.post = function (p, b) {
    posts.push([p, JSON.parse(JSON.stringify(b || {}))]);
    if (p === REFUSE) return Promise.reject(Object.assign(new Error('Refused: ' + p), { code: 'busy' }));
    return Promise.resolve(p === '/api/v1/analyzer/characterise/prepare' ? JSON.parse(JSON.stringify(C)) : { closed: true });
  };
  QA.S.ui.charPick = { v: 'unbalanced' };
  var first = QA.actions['project-characterise']({ dataset: {} }), second = QA.actions['project-characterise']({ dataset: {} });
  await first; await second;
  var sh = QA.S.ui.charSheet || null;
  done({ posts: posts, fails: fails, pick: QA.S.ui.charPick || null, sheet: sh && { wiring: sh.wiring, base: sh.baselineWiring, level: sh.level, checks: sh.checks, key: sh.key, ticks: sh.ticks } });"""


def press(app_, refuse=None):
    c, ctl, tmp = app_
    c.connect(demo=True)
    c.new_project("One", dut="none")
    c.set(path={"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})
    return window_js_async(tmp, PRESS % (char(ctl), json.dumps(refuse)), json.loads(json.dumps(ctl.state())), c.schema())


CLOSE, PREPARE = "/api/v1/project/close", "/api/v1/analyzer/characterise/prepare"


def test_the_button_closes_first_then_opens_the_sheet_for_the_projects_wiring_with_no_level(app):
    got = press(app)
    assert got["posts"] == [[CLOSE, {"reopen": True}], [PREPARE, {}]] and got["fails"] == []       # pressed twice: once
    sh = got["sheet"]
    assert sh["wiring"] == sh["base"] == "balanced" and sh["level"] is None and sh["checks"] == [] and sh["key"] is None
    assert sh["ticks"]["balanced"] and sh["ticks"]["baseline"] and not sh["ticks"].get("unbalanced")
    assert got["pick"] is None                                                                      # the card follows the project


def test_a_refused_close_shows_the_refusal_and_stops_there(app):
    got = press(app, CLOSE)
    assert got["posts"] == [[CLOSE, {"reopen": True}]] and got["fails"] == ["Refused: " + CLOSE]
    assert got["sheet"] is None and got["pick"] == {"v": "unbalanced"}


def test_a_sheet_that_cannot_open_after_the_close_says_why(app):
    # (the offer stands: it was recorded with the close, test_once_the_project_has_closed_…)
    got = press(app, PREPARE)
    assert [p for p, _ in got["posts"]] == [CLOSE, PREPARE] and got["fails"] == ["Refused: " + PREPARE] and got["sheet"] is None


def test_the_analyzer_page_offers_the_project_again_with_the_cause_while_it_cannot(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("EL84 & friends", dut="none")
    path = ctl.state()["project"]["path"]
    ctl.close_project(reopen=True)

    def row():
        got = window_js(tmp, char(ctl) + "return { page: QA.panels('analyzer'), list: QA.pages.welcome(), pick: QA.charPick() };",
                        json.loads(json.dumps(ctl.state())), c.schema())
        m = re.search(r'<div class="place-reopen">.*?</div>', got["page"], re.S)
        assert path not in got["page"] and "place-reopen" not in got["list"]                 # no path; on the Analyzer page alone
        return got, m and m.group(0)
    got, r = row()
    assert text(r).startswith("You closed EL84 & friends to characterise the analyzer. Reopen EL84 & friends")
    assert 'data-act="project-reopen"' in r and "disabled" not in r and got["page"].startswith('<div class="place-reopen">')
    assert got["pick"] == "balanced"                         # the card stands at the wiring of the project that was closed
    job = start(ctl, steps=["shorted"])
    got, r = row()
    why = refusal(lambda: ctl.open_project(path))["say"]
    assert "disabled" in r and text(r).endswith(why)
    ctl.cancel_job(job)
    ctl.wait_job(job, 30)
    assert "disabled" not in row()[1]
    c.close_project()
    ctl._reopen = None
    assert row()[1] is None


def test_every_control_that_closes_a_project_says_the_same_true_thing(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    c.connect(demo=True)
    got = window_js(tmp, char(ctl) + "return { bar: QA.pages.bar(), project: QA.panels('session'), section: QA.charRows() };",
                    json.loads(json.dumps(ctl.state())), c.schema())
    tips = [html.unescape(t) for h in (got["bar"], got["project"]) for t in re.findall(r'data-act="project-close"[^>]*title="([^"]*)"', h)]
    does = " ".join((STAYS, CLEARS, LOST))
    assert tips == ["Closes this project and shows the list of projects. " + does] * 2 + [
        "Closes this project and shows the list of projects, where you make a new one. " + does]
    said = text(got["section"])
    assert STAYS in said and CLEARS in said and LOST in said
    topics = json.loads((ROOT / "app/ui/help.json").read_text(encoding="utf-8"))["topics"]
    assert does in " ".join(topics["project"]["paras"])
    assert "Everything is saved." not in " ".join(tips) + said


# -- the list of projects is "Projects" -----------------------------------------------------------------------------------------

def test_no_sentence_a_person_reads_says_welcome_screen(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    page = window_js(tmp, "return QA.panels('session');", json.loads(json.dumps(ctl.state())), c.schema())
    choice = re.search(r'aria-label="On startup">(.*?)</div>', page, re.S).group(1)
    assert re.findall(r">([^<]+)</button>", choice) == ["Projects", "Last project"]
    assert re.findall(r'data-v="(\w+)"', choice) == ["false", "true"]                       # what is stored stays
    said = {p: (ROOT / p).read_text(encoding="utf-8") for p in ("app/ui/help.json", "app/ui/terms.json", "README.md", "docs/api.md",
                                                               "docs/api-reference.md", "app/__main__.py", "app/client.py", "app/server.py", "app/menus.py")}
    for f in sorted((ROOT / "app/ui/js").glob("*.js")):
        if f.name != "selftest.js":                                                          # (its steps' names are the self-test's log)
            said[f.name] = re.sub(r"(?m)(^|\s)//.*$", "", f.read_text(encoding="utf-8"))     # (comments are not read by a person using it)
    for where, t in said.items():
        assert not re.search(r"welcome (screen|page)", t, re.I), (where, re.search(r".{60}welcome (screen|page).{40}", t, re.I | re.S))
    assert SV is not None and "show the list of projects" in CL.Client.close_project.__doc__


# -- in the window ---------------------------------------------------------------------------------------------------------------

LOOK = """{ project: (QA.S.server.project || {}).name || null, page: QA.page(), sheet: !!document.querySelector('#sheet:not(.hidden) .char-dialog'),
  offer: (document.querySelector('.place-reopen [data-act=project-reopen]') || {}).textContent || null,
  off: !!(document.querySelector('.place-reopen [data-act=project-reopen]') || {}).disabled }"""


@need_browser
def test_the_whole_way_there_and_back(served):  # noqa: F811
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    ctl.new_project("EL84, unit 2", {"dut": "none"})
    ctl.patch_settings({"path": {"mode": "Unbalanced"}, "thd": {"avg": 8}})
    confirm(ctl)
    ctl.set_view({"page": "analyzer"})
    got = b.run(url, 1280, 900, READY, [
        do("await until(function () { return document.querySelector('[data-act=project-characterise]'); });"
           " document.querySelector('.char-close').scrollIntoView(); click('[data-act=project-characterise]'); await until(function () { return QA.S.ui.charSheet && !QA.S.server.project; }); QA.renderNow();"
           " var sh = QA.S.ui.charSheet, dlg = document.querySelector('#sheet .char-dialog'); return { at: " + LOOK + ", wiring: sh.wiring, level: sh.level,"
           " greyed: dlg.querySelectorAll('.char-level:disabled').length, on: dlg.querySelectorAll('.char-level.on').length,"
           " start: dlg.querySelector('[data-act=char-start]').disabled, why: (document.getElementById('charStartWhy') || {}).textContent }; "),
        do("click('#sheet [data-act=char-cancel]'); await until(function () { return !QA.S.ui.charSheet; }); QA.renderNow(); return " + LOOK + ";"),
        # (in view at once, though the button stood far down the project's page)
        do("var r = document.querySelector('.place-reopen').getBoundingClientRect(); return r.top >= 0 && r.bottom <= window.innerHeight;")])
    offer = {"project": None, "page": "analyzer", "sheet": False, "offer": "Reopen EL84, unit 2", "off": False}
    assert got[0] == {"at": dict(offer, sheet=True), "wiring": "unbalanced", "level": None, "greyed": 0, "on": 0, "start": True,
                      "why": "Choose how loud it may play first."}
    assert got[1] == offer and got[2] is True and ctl.session is None and ctl.hookup is None
    # after a reload; and while a characterisation runs, off, with the cause
    job = start(ctl, steps=["shorted"])
    got = b.run(url, 1280, 900, READY, [
        do("await until(function () { return document.querySelector('.place-reopen'); }); QA.renderNow(); return " + LOOK + ";")])
    assert got == [dict(offer, off=True)]
    ctl.cancel_job(job)
    ctl.wait_job(job, 30)
    got = b.run(url, 1280, 900, READY, [
        do("await until(function () { return document.querySelector('.place-reopen'); }); QA.renderNow(); return " + LOOK + ";"),
        do("click('[data-act=project-reopen]'); await until(function () { return QA.S.server.project; }); await until(function () { return document.querySelector('[data-act=project-characterise]'); });"
           " QA.renderNow(); return { at: " + LOOK + ", confirmed: QA.S.server.hookup.confirmed, avg: QA.S.server.settings.thd.avg }; ")])
    assert got[0] == offer
    assert got[1] == {"at": {"project": "EL84, unit 2", "page": "analyzer", "sheet": False, "offer": None, "off": False}, "confirmed": False, "avg": 8}


@need_browser
@pytest.mark.parametrize("width", [1280, 1440])
def test_the_button_its_list_and_the_offer_are_whole_in_the_window(served, width):  # noqa: F811
    ctl, srv, b = served
    url = f"http://127.0.0.1:{srv.port}/"
    ctl.new_project("Push-pull EL84 amplifier, unit 2, after the new output transformer", {"dut": "none"})
    ctl.set_view({"page": "analyzer"})
    cut = ("QA.renderNow(); var bad = []; document.querySelectorAll('%s').forEach(function (e) { var r = e.getBoundingClientRect(), p = e.closest('.panel, #panels').getBoundingClientRect();"
           " if (!r.width || e.scrollWidth > e.clientWidth + 1 || r.right > p.right + 1) bad.push(e.className + ' ' + e.textContent.slice(0, 40)); }); return bad.concat(QA.unreadable());")
    got = b.run(url, width, 900, READY, [
        do("await until(function () { return document.querySelector('[data-act=project-characterise]'); });" + cut % ".char-close, .char-close button.run, .char-close li"),
        do("click('[data-act=project-characterise]'); await until(function () { return QA.S.ui.charSheet && document.querySelector('.place-reopen'); });"
           " click('#sheet [data-act=char-cancel]'); await until(function () { return !QA.S.ui.charSheet; });" + cut % ".place-reopen, .place-reopen > *")])
    assert got == [[], []]
