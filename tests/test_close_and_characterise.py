"""Characterising the analyzer from inside a project (0.54.0): one button, "Close the project and characterise", with what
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
from conftest import quick_settle
from browser import need_browser
from test_analyzer_place import READY, char, do, served, text  # noqa: F401  (served: a fixture)
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

ROOT = Path(__file__).resolve().parents[1]
BUTTON = "Close the project and characterise"
STAYS = "Its settings and saved runs are not affected."
CLEARS = "Its hookup confirmation, Undo and Redo history and graph overlays are cleared."
LOST = "Any unsaved continuous reading is lost."
CONNECT = "Connect the analyzer first."


def listed(name, wiring):
    return ["The outputs turn off and this project closes. " + STAYS, CLEARS + " " + LOST,
            f"The sheet “Characterise this analyzer” opens with {wiring} inputs selected, as in this project. The project’s "
            "Generator level limit does not apply. You choose the level on the sheet.",
            f"To return to this project, click “Reopen {name}” on the Analyzer page. Each page then shows its "
            "latest run. You confirm the hookup again before anything plays."]


def confirm(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")


def start(ctl, **kw):
    """The characterisation started as its sheet starts it, at 0 dBV: its job's id."""
    hk = ctl.characterisation()["sheet"]["levels"][0]["hookup"]
    return ctl.characterise(by="the test", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])}, level=0, **kw)["id"]


def leave(ctl):
    """The project closed as Close the project and characterise closes it: the one that is open, named."""
    return ctl.close_project(reopen=True, project=ctl.state()["project"]["path"])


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
    assert c.close_project(reopen=True, project=path) == {"closed": True}
    st = c.request("GET", "/api/v1/state")
    assert st["project"] is None and st["view"] == {"page": "analyzer"}
    assert dict(st["reopen"], id=None) == {"id": None, "name": "Line stage", "path": path, "wiring": "balanced", "refused": None}
    # closed again with none open: the offer stands, asked for or not
    for kw in ({}, {"reopen": True, "project": path}):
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
    r = refusal(lambda: leave(ctl))
    assert r["code"] == "busy" and "report" in r["say"] and same()["closeRefused"] == r and same()["hookup"]["confirmed"]
    ctl.reports_writing -= 1
    job = ctl.check_384("quiet")["id"]
    r = refusal(lambda: leave(ctl))
    assert r["code"] == "busy" and same()["closeRefused"] == r
    ctl.cancel_job(job)
    ctl.wait_job(job, 30)
    # a project that cannot be saved is not closed either
    monkeypatch.setattr(ctl, "_save_settings", lambda: (_ for _ in ()).throw(OSError("the disk is full")))
    with pytest.raises(OSError):
        leave(ctl)
    same()


def test_once_the_project_has_closed_the_offer_stands_whatever_fails_after(app, monkeypatch):
    c, ctl, tmp = app
    c.new_project("Line stage", dut="none")
    c.connect(demo=True)
    monkeypatch.setattr(ctl, "_analyzer_follows", lambda: (_ for _ in ()).throw(RuntimeError("lost")))
    with pytest.raises(RuntimeError):
        leave(ctl)
    st = ctl.state()
    assert st["project"] is None and st["reopen"]["name"] == "Line stage" and st["view"] == {"page": "analyzer"}


@pytest.mark.parametrize("path, wiring", [({"mode": "Unbalanced"}, "unbalanced"), ({"mode": "Balanced"}, "balanced"),
                                          ({"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}, "unbalanced"),
                                          ({"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}, "balanced")])
def test_the_offer_carries_the_projects_input_wiring(app, path, wiring):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    c.set(path=path)
    leave(ctl)
    assert ctl.state()["reopen"]["wiring"] == wiring


def test_the_offer_goes_when_any_project_is_opened_or_its_folder_is_gone(app):
    c, ctl, tmp = app
    c.new_project("Another", dut="none")
    other = ctl.state()["project"]["path"]

    def shut(name):
        c.new_project(name, dut="none")
        path = ctl.state()["project"]["path"]
        leave(ctl)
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
    leave(ctl)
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
    leave(ctl)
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
    leave(ctl)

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
    leave(ctl)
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
    leave(ctl)
    sheet = ctl.characterisation()["sheet"]
    assert not sheet["playsBlocked"] and all(lv["enabled"] for lv in sheet["levels"]) and sheet["level"] is None


# -- the button and Reopen act on the project they name --------------------------------------------------------------------------

def test_a_close_with_reopen_names_its_project_and_closes_no_other(app):
    c, ctl, tmp = app
    c.new_project("A", dut="none")
    a = ctl.state()["project"]["path"]
    assert refusal(lambda: ctl.close_project(reopen=True))["code"] == "bad_request"          # it says which
    c.new_project("B", dut="none")                                                           # another window's, meanwhile
    c.connect(demo=True)
    confirm(ctl)
    r = refusal(lambda: ctl.close_project(reopen=True, project=a))
    assert r == {"code": "project_changed", "say": "Another project, B, is open now. Nothing was closed."}
    st = ctl.state()
    assert st["project"]["name"] == "B" and st["hookup"]["confirmed"] and st["reopen"] is None and st["view"]["page"] == "thd"
    assert ctl.close_project(reopen=True, project=st["project"]["path"]) == {"closed": True}


def test_a_close_with_reopen_and_no_project_open_changes_nothing(app):
    c, ctl, tmp = app
    c.new_project("A", dut="none")
    a = ctl.state()["project"]["path"]
    ctl.set_view({"page": "noise"})
    ctl.close_project()
    rev = ctl.rev
    assert ctl.close_project(reopen=True, project=a) == {"closed": True}
    st = ctl.state()
    assert ctl.rev == rev and st["view"] == {"page": "projects"} and st["reopen"] is None
    ctl.open_project(a)
    assert ctl.state()["view"] == {"page": "noise"}


def test_reopen_names_its_offer_and_is_refused_once_a_project_is_open_or_the_offer_is_gone(app):
    c, ctl, tmp = app
    c.new_project("A", dut="none")
    a = ctl.state()["project"]["path"]
    leave(ctl)
    first = ctl.state()["reopen"]["id"]
    c.new_project("B", dut="none")
    r = refusal(lambda: ctl.open_project(reopen=first))
    assert r["code"] == "project_open" and "B" in r["say"] and ctl.state()["project"]["name"] == "B"
    leave(ctl)
    second = ctl.state()["reopen"]
    assert second["name"] == "B" and second["id"] != first
    r = refusal(lambda: ctl.open_project(reopen=first))                                      # the older offer: never B's project
    assert r["code"] == "offer_gone" and ctl.state()["project"] is None and ctl.state()["reopen"] == second
    assert c.open_project(reopen=second["id"])["name"] == "B" and ctl.state()["project"]["path"] != a


@pytest.mark.parametrize("what", ["moved", "another there", "unreadable", "renamed inside"])
def test_the_offer_is_checked_against_the_project_itself(app, what):
    """Whenever the state is read: a folder gone or renamed, or with another project in it, ends the offer; a project
    whose name was changed meanwhile is offered under the name it has."""
    c, ctl, tmp = app
    c.new_project("Another", dut="none")
    other = Path(ctl.state()["project"]["path"])
    c.new_project("Line stage", dut="none")
    here = Path(ctl.state()["project"]["path"])
    leave(ctl)
    offer = ctl.state()["reopen"]
    assert offer["name"] == "Line stage"
    if what == "moved":
        here.rename(here.with_name("Line stage, old.qa403"))
    elif what == "another there":
        shutil.rmtree(here)
        shutil.copytree(other, here)
    elif what == "unreadable":
        (here / "project.json").write_text("{", encoding="utf-8")
    else:
        d = json.loads((here / "project.json").read_text(encoding="utf-8"))
        d["settings"]["session"]["name"] = "Line stage, revised"
        (here / "project.json").write_text(json.dumps(d), encoding="utf-8")
        assert ctl.state()["reopen"] == dict(offer, name="Line stage, revised")
        return
    rev = ctl.rev
    assert ctl.state()["reopen"] is None and ctl.rev > rev                                   # every window hears of it
    assert refusal(lambda: ctl.open_project(reopen=offer["id"]))["code"] == "offer_gone"
    if what == "moved":                                                                      # (put back: it is not offered again)
        here.with_name("Line stage, old.qa403").rename(here)
        assert ctl.state()["reopen"] is None


def test_a_refusal_to_open_a_project_says_another_only_where_one_is_open(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("One", dut="none")
    path = ctl.state()["project"]["path"]
    job = ctl.check_384("quiet")["id"]
    assert refusal(lambda: ctl.open_project(path))["say"].endswith("before you open another project.")
    ctl.cancel_job(job)
    ctl.wait_job(job, 30)
    leave(ctl)
    job = ctl.check_384("quiet")["id"]
    try:
        assert refusal(lambda: ctl.open_project(path))["say"].endswith("before you open a project.")
        assert ctl.state()["reopen"]["refused"]["say"].endswith("before you open a project.")
    finally:
        ctl.cancel_job(job)
        ctl.wait_job(job, 30)


def test_no_refusal_to_close_says_relock(app):
    import threading
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    ctl._relocking = threading.Event()
    try:
        say = ctl.state()["closeRefused"]["say"]
        assert "relock" not in say and say.startswith("The sample-rate settling time is being measured")
        assert refusal(ctl.close_project)["say"] == say
    finally:
        ctl._relocking = None


# -- a close leaves silence ------------------------------------------------------------------------------------------------------

@pytest.fixture
def paced(tmp_path):
    """The simulated analyzer at real time: a block lasts as long as the real one's."""
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=True)
    ctl.connect()
    quick_settle(ctl)
    yield ctl
    ctl.shutdown()


def _playing(ctl, n=65536):
    """A block already handed to the analyzer (1.4 s), on a thread of its own, as a stop that gave up waiting leaves it."""
    import threading
    ctl.qa.settle_s = 0.0
    ctl.qa.arm(0.0, output="unbalanced", channels="LR")

    def play():
        try:
            ctl.qa.record(n, tone_hz=1000.0, tone_dbv=-20.0, channels="LR")
        except Exception:                                    # noqa: BLE001  (disarmed: the rest of it is not sent)
            pass
    th = threading.Thread(target=play, daemon=True)
    th.start()
    for _ in range(400):
        if ctl.qa.playing:
            break
        time.sleep(0.005)
    assert ctl.qa.playing
    return th


def test_a_close_answers_only_once_nothing_sounds(paced, monkeypatch):
    ctl = paced
    ctl.new_project("One", {"dut": "none"})
    # (a transport that cannot be stopped part way: the block plays to its end)
    monkeypatch.setattr("qa403.analyzer._takes_stop", lambda t: False)
    th = _playing(ctl)
    assert ctl.close_project() == {"closed": True}
    assert not ctl.qa.playing and not ctl.qa.armed and ctl.state()["analyzer"]["outputOn"] is None
    th.join(5)


def test_a_close_that_cannot_confirm_silence_is_refused_and_the_project_stays_open(paced, monkeypatch):
    ctl = paced
    ctl.new_project("One", {"dut": "none"})
    monkeypatch.setattr(Controller, "CHAR_PREPARE_WAIT_S", 0.2)
    monkeypatch.setattr(Controller, "_still_sounding", lambda self, readers: True)
    r = refusal(lambda: leave(ctl))
    st = ctl.state()
    assert r["code"] == "still_playing" and st["project"]["name"] == "One" and st["reopen"] is None and not ctl.qa.armed


# -- in demo mode, a closed project's device goes with it ------------------------------------------------------------------------

@pytest.mark.parametrize("project", [{"analyzer": {"demoDevice": "Push-pull amp"}, "session": {"dut": "device", "device": "An amplifier"}},
                                     {"dac": {"source": "Audio device"}, "session": {"dut": "device", "device": "A DAC"}}], ids=["amplifier", "DAC"])
def test_with_the_project_closed_the_simulated_analyzer_is_a_bare_loopback(app, project, monkeypatch):
    from app import characterise as CH
    monkeypatch.setattr(CH, "CHAR_RATES", (48000,))
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("A demo", dut="none")
    ctl.patch_settings(project)
    path, own = ctl.state()["project"]["path"], ctl.qa.transport.dut_gain
    subtitle = lambda: text(window_js(tmp, "return QA.pages.titlebar();", json.loads(json.dumps(ctl.state())), c.schema()))     # noqa: E731
    ctl.set_view({"page": "analyzer"})
    assert ("EL84" in subtitle()) if "analyzer" in project else ("simulated DAC" in subtitle())
    leave(ctl)
    assert subtitle().endswith("A simulated QA403, wired as a balanced stereo loopback"), subtitle()
    assert ctl.qa.transport.dut_gain == 1.0 and ctl.qa.transport.source is None
    job = start(ctl, steps=["loopback"])
    asked = 0
    for _ in range(6000):
        j = ctl.wait_job(job, 0.05)
        if j["state"] == "waiting":
            asked += 1
            ctl.continue_job(job, by="the test", prompt=j["prompt"]["n"])
        if j["state"] in ("done", "failed", "cancelled"):
            break
    assert j["state"] == "done" and asked == 1, j                     # the cabling check passed the first time
    # opened again, the project has its own device back
    ctl.open_project(path)
    assert ctl.settings["analyzer"]["demoDevice"] == project.get("analyzer", {}).get("demoDevice", "Loopback")
    assert ctl.qa.transport.dut_gain == own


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
    assert "When you click this button:" in text(h) and "<details" not in h.split('id="charCloseDoes"')[1]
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
        assert text(re.search(r'class="hint warn char-close-why">(.*?)</div>', got["html"], re.S).group(1)) == "⚠ " + why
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
  done({ path: QA.S.server.project.path, posts: posts, fails: fails, pick: QA.S.ui.charPick || null, sheet: sh && { wiring: sh.wiring, base: sh.baselineWiring, level: sh.level, checks: sh.checks, key: sh.key, ticks: sh.ticks } });"""


def press(app_, refuse=None):
    c, ctl, tmp = app_
    c.connect(demo=True)
    c.new_project("One", dut="none")
    c.set(path={"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})
    return window_js_async(tmp, PRESS % (char(ctl), json.dumps(refuse)), json.loads(json.dumps(ctl.state())), c.schema())


CLOSE, PREPARE = "/api/v1/project/close", "/api/v1/analyzer/characterise/prepare"


def test_the_button_closes_first_then_opens_the_sheet_for_the_projects_wiring_with_no_level(app):
    got = press(app)
    assert got["posts"] == [[CLOSE, {"reopen": True, "project": got["path"]}], [PREPARE, {}]] and got["fails"] == []       # pressed twice: once
    sh = got["sheet"]
    assert sh["wiring"] == sh["base"] == "balanced" and sh["level"] is None and sh["checks"] == [] and sh["key"] is None
    assert sh["ticks"]["balanced"] and sh["ticks"]["baseline"] and not sh["ticks"].get("unbalanced")
    assert got["pick"] is None                                                                      # the card follows the project


def test_the_sheet_is_drawn_from_what_is_read_after_the_close(app):
    """The state that says the project is closed can come while the sheet's own figures are on their way: the window then asks
    for them again, and the sheet was drawn from those of the project just closed till that answer came, levels greyed
    by a Generator level limit that no longer applies. Every answer here comes in the order given, none by the clock."""
    c, ctl, tmp = app
    c.connect(demo=True)
    c.new_project("One", dut="none")
    figures = lambda: json.dumps(ctl.characterisation())          # noqa: E731
    before, st = figures(), json.loads(json.dumps(ctl.state()))
    leave(ctl)
    after, shut = figures(), json.loads(json.dumps(ctl.state()))
    assert [x["enabled"] for x in json.loads(before)["sheet"]["levels"]] == [True, False, False]
    got = window_js_async(tmp, """
      var before = %s, after = %s, shut = %s, asked = [], copy = function (x) { return JSON.parse(JSON.stringify(x)); };
      QA.S.char = before; QA.renderNow = function () {};
      QA.get = function (p) { return new Promise(function (res) { asked.push([p, res]); }); };
      QA.post = function (p) {
        if (p !== '/api/v1/analyzer/characterise/prepare') return Promise.resolve({ closed: true });
        QA.applyState(copy(shut));                             // the close's state, while the sheet's figures are read
        return Promise.resolve(copy(after));
      };
      var greyed = function () { return (QA.pages.sheet().match(/class="char-level[^>]*disabled/g) || []).length; };
      await QA.actions['project-characterise']({ dataset: {} });
      var out = { open: !!QA.S.ui.charSheet, greyed: greyed(), said: /Generator level limit/.test(QA.pages.sheet()) };
      var later = asked.filter(function (a) { return a[0] === '/api/v1/analyzer/characterisation'; });
      out.later = later.length; var last = copy(after); last.unit.label = 'read last'; later[later.length - 1][1](last);
      for (var k = 0; k < 50; k++) await Promise.resolve();
      out.last = QA.S.char.unit.label; out.after = greyed(); done(out);""" % (before, after, json.dumps(shut)), st, c.schema())
    assert got == {"open": True, "greyed": 0, "said": False, "later": 1, "last": "read last", "after": 0}


def test_reopen_pressed_twice_asks_once_and_names_its_offer(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    leave(ctl)
    st = json.loads(json.dumps(ctl.state()))
    got = window_js_async(tmp, """
      var posts = []; QA.put = function () { return Promise.resolve({ page: 'analyzer' }); };
      QA.post = function (p, b) { posts.push([p, b]); return Promise.resolve({ project: { name: 'One' } }); };
      var a = QA.actions['project-reopen']({ dataset: {} }), b = QA.actions['project-reopen']({ dataset: {} }); await a; await b;
      done(posts);""", st, c.schema())
    assert got == [["/api/v1/projects/open", {"reopen": st["reopen"]["id"]}]]


def test_reopen_and_the_button_drawn_for_something_gone_do_nothing(app):
    """A button still on the screen for a moment after the state changed acts on what it was drawn for, or not at all."""
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    inside = json.loads(json.dumps(ctl.state()))
    leave(ctl)
    st = json.loads(json.dumps(ctl.state()))
    row = window_js_async(tmp, "done(QA.reopenRow());", st, c.schema())
    assert f'data-act="project-reopen" data-id="{st["reopen"]["id"]}"' in row
    got = window_js_async(tmp, """
      var posts = []; QA.put = function () { return Promise.resolve({ page: 'analyzer' }); };
      QA.post = function (p, b) { posts.push([p, b]); return Promise.resolve({ project: { name: 'One' } }); };
      await QA.actions['project-reopen']({ dataset: { id: 'an-older-offer' } });
      done(posts);""", st, c.schema())
    assert got == []
    got = window_js_async(tmp, """
      var posts = []; QA.post = function (p, b) { posts.push([p, b]); return Promise.resolve({ closed: true }); };
      await QA.actions['project-characterise']({ dataset: { change: String(QA.S.server.projectChange - 1) } });
      done(posts);""", inside, c.schema())
    assert got == []


def test_the_offer_is_looked_at_again_when_the_window_comes_to_the_front(app):
    c, ctl, tmp = app
    c.new_project("One", dut="none")
    path = ctl.state()["project"]["path"]
    leave(ctl)
    st = json.loads(json.dumps(ctl.state()))
    shutil.move(path, path + ".moved")
    got = window_js_async(tmp, """
      var asked = [], after = %s; QA.get = function (p) { asked.push(p); return p === '/api/v1/state' ? Promise.resolve(after) : new Promise(function () {}); };
      var row = function () { return QA.reopenRow().indexOf('project-reopen') >= 0; }, out = [row()];
      (__w.focus || []).forEach(function (f) { f(); }); await null; await null; await null; out.push(row(), asked[0]);
      asked.length = 0; (__w.focus || []).forEach(function (f) { f(); }); out.push(asked.length); done(out);""" % json.dumps(json.loads(json.dumps(ctl.state()))),
                          st, c.schema(), pre="var __w = {}; window.addEventListener = function (k, f) { (__w[k] = __w[k] || []).push(f); };")
    assert got == [True, False, "/api/v1/state", 0]                  # (with nothing offered the state is not asked for)


def test_a_sheet_asked_for_as_a_project_was_opened_meanwhile_does_not_open(app):
    """Between the close and the sheet another window opens B: no sheet over B."""
    c, ctl, tmp = app
    c.connect(demo=True)
    ch = json.dumps(json.loads(json.dumps(ctl.characterisation())))
    c.new_project("B", dut="none")
    got = window_js_async(tmp, """
      QA.get = function () { return new Promise(function () {}); }; QA.post = function () { return Promise.resolve(%s); };
      await QA.actions['char-open']({ dataset: {} }); done({ sheet: !!QA.S.ui.charSheet, toast: (QA.S.ui.toast || {}).text });""" % ch,
                          json.loads(json.dumps(ctl.state())), c.schema())
    assert got == {"sheet": False, "toast": "The sheet did not open because a project was opened."}


def test_a_refused_close_shows_the_refusal_and_stops_there(app):
    got = press(app, CLOSE)
    assert got["posts"] == [[CLOSE, {"reopen": True, "project": got["path"]}]] and got["fails"] == ["Refused: " + CLOSE]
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
    leave(ctl)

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
    assert tips == ["Closes this project and shows the Projects page. " + does] * 2 + [
        "Closes this project and shows the Projects page, where you make a new one. " + does]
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
    choice = re.search(r'aria-label="On startup"[^>]*>(.*?)</div>', page, re.S).group(1)
    assert re.findall(r">([^<]+)</button>", choice) == ["Projects", "Last project"]
    assert re.findall(r'data-v="(\w+)"', choice) == ["false", "true"]                       # what is stored stays
    said = {p: (ROOT / p).read_text(encoding="utf-8") for p in ("app/ui/help.json", "app/ui/terms.json", "README.md", "docs/api.md",
                                                               "docs/api-reference.md", "app/__main__.py", "app/client.py", "app/server.py", "app/menus.py")}
    for f in sorted((ROOT / "app/ui/js").glob("*.js")):
        if f.name != "selftest.js":                                                          # (its steps' names are the self-test's log)
            said[f.name] = re.sub(r"(?m)(^|\s)//.*$", "", f.read_text(encoding="utf-8"))     # (comments are not read by a person using it)
    for where, t in said.items():
        assert not re.search(r"welcome (screen|page)", t, re.I), (where, re.search(r".{60}welcome (screen|page).{40}", t, re.I | re.S))
    assert SV is not None and "show the Projects page" in CL.Client.close_project.__doc__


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
                      "why": "Choose a level first."}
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


@need_browser
def test_a_demo_project_with_a_device_closed_by_the_button_is_characterised_on_a_bare_loopback(served, monkeypatch):  # noqa: F811
    """The whole way in the window: the amplifier the project simulates goes with it, so the check of the cabling passes the
    first time, and the characterisation ends."""
    from app import characterise as CH
    monkeypatch.setattr(CH, "CHAR_RATES", (48000,))
    ctl, srv, b = served
    ctl.new_project("An amplifier", {"dut": "device", "device": "EL84"})
    ctl.patch_settings({"analyzer": {"demoDevice": "Push-pull amp"}, "path": {"mode": "Unbalanced"}})
    ctl.set_view({"page": "analyzer"})
    assert ctl.qa.transport.dut_gain > 1.0
    got = b.run(f"http://127.0.0.1:{srv.port}/", 1280, 900, READY, [
        do("await until(function () { return document.querySelector('[data-act=project-characterise]'); }); click('[data-act=project-characterise]');"
           " await until(function () { return QA.S.ui.charSheet && !QA.S.server.project && document.querySelector('#sheet:not(.hidden) .char-level'); }); QA.renderNow();"
           " var sub = document.getElementById('titlebar').textContent;"
           " for (var k of ['baseline', 'polarity', 'check384']) { if (QA.S.ui.charSheet.ticks[k]) { click('#sheet [data-act=char-tick][data-key=' + k + ']'); await until(function () { return !QA.S.ui.charSheet.ticks[k]; }); } }"
           " click('#sheet [data-act=char-level][data-v=\"10\"]'); var tick = function (i) { return document.querySelector('#sheet [data-act=char-check][data-i=\"' + i + '\"]'); };"
           " await until(function () { return tick(2); }); for (var i = 0; i < 3; i++) { tick(i).click(); await until(function () { return tick(i).checked; }); }"
           " await until(function () { return !document.querySelector('#sheet [data-act=char-start]').disabled; }); click('#sheet [data-act=char-start]');"
           " await until(function () { return QA.jobActive(QA.S.server.job) && !QA.S.ui.charSheet; }); return sub;")])
    assert "A simulated QA403, wired as a balanced stereo loopback" in got[0]
    asked, job = [], ctl.job.id
    for _ in range(6000):
        j = ctl.wait_job(job, 0.05)
        if j["state"] == "waiting":
            asked.append(j["prompt"]["step"])
            ctl.continue_job(job, by="the test", prompt=j["prompt"]["n"])
        if j["state"] in ("done", "failed", "cancelled"):
            break
    assert j["state"] == "done" and asked == ["shorted", "loopback", "swap"], (j, asked)
    assert ctl.state()["reopen"]["name"] == "An amplifier"
