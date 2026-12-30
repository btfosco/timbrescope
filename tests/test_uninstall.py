"""Uninstall Timbrescope (app/uninstall.py): what is moved, what never is, when it is refused, and its dialog. Every test has
a home folder and a Trash of its own in a temporary folder; with the real home folder the function refuses under pytest."""
import os
import plistlib
import pwd
import subprocess
import sys
from pathlib import Path

import pytest

import app.controller as CTL
import app.store as SR
from app import menus as MN
from app import uninstall as UN
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from browser import Browser, need_browser

ROOT = Path(__file__).resolve().parents[1]
WEB = [p for p, _, kind in UN.ITEMS if kind == "window"]
CACHES = [p for p, _, kind in UN.ITEMS if kind == "temporary"]


@pytest.fixture(autouse=True)
def _no_real_trash(monkeypatch):
    monkeypatch.setattr(SR, "_system_trash", lambda p: pytest.fail(f"the computer's own Trash was asked for {p}"))


def make_app(folder: Path, identifier=UN.IDENTIFIER) -> Path:
    app = folder / "Timbrescope.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "Timbrescope").write_text("x")
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": identifier}))
    return app


@pytest.fixture
def mac(tmp_path):
    """A home folder with all that the app writes, things of other programs beside it, and projects."""
    home = (tmp_path / "home").resolve()
    for place, folder, _ in UN.ITEMS:
        at = home / place
        at.parent.mkdir(parents=True, exist_ok=True)
        if folder:
            at.mkdir()
            (at / "x").write_text("x")
        else:
            at.write_text("x")
    for other in ("Library/WebKit/org.python.python/x", "Library/Preferences/com.example.plist", ".matplotlib/fontlist.json",
                  "Documents/Timbrescope/P.qa403/project.json", "Documents/Timbrescope/P.qa403/runs/r0001.json", "Music/a.wav"):
        (home / other).parent.mkdir(parents=True, exist_ok=True)
        (home / other).write_text("x")
    make_app(home / "Applications")
    return home


def left_in(home: Path) -> set:
    return {str(p.relative_to(home)) for p in home.rglob("*") if p.is_file()}


OTHERS = {"Library/WebKit/org.python.python/x", "Library/Preferences/com.example.plist", ".matplotlib/fontlist.json",
          "Documents/Timbrescope/P.qa403/project.json", "Documents/Timbrescope/P.qa403/runs/r0001.json", "Music/a.wav"}


def test_the_list_is_fixed_and_every_place_is_the_app_s_own():
    for place, _, kind in UN.ITEMS:
        assert not place.startswith("/") and ".." not in Path(place).parts and kind in ("settings", "window", "temporary")
        assert Path(place).name in (".timbrescope", "Timbrescope") or Path(place).name.startswith(UN.IDENTIFIER), place
    assert f'bundle_identifier="{UN.IDENTIFIER}"' in (ROOT / "scripts" / "make_installer.py").read_text(encoding="utf-8")


def test_it_moves_the_app_and_all_that_is_its_own_and_nothing_else(mac, tmp_path):
    before, trash = left_in(mac), tmp_path / "Trash"
    done = UN.carry_out(mac, trash, mac / "Applications" / "Timbrescope.app", projects=[mac / "Documents" / "Timbrescope"])
    assert done == {"moved": [p for p, *_ in UN.ITEMS] + ["Timbrescope.app"], "left": []} and UN.left_words(done) == ""
    assert left_in(mac) == OTHERS
    assert len(list(trash.iterdir())) == len(UN.ITEMS) + 1 and len(left_in(trash)) == len(before) - len(OTHERS)      # moved, not deleted
    assert UN.carry_out(mac, trash, None) == {"moved": [], "left": []}      # a second time there is nothing


def test_keep_my_settings_leaves_the_settings_and_what_the_window_saved(mac, tmp_path):
    done = UN.carry_out(mac, tmp_path / "Trash", mac / "Applications" / "Timbrescope.app", keep_settings=True)
    assert done["moved"] == CACHES + ["Timbrescope.app"]
    assert all((mac / p).exists() for p in [".timbrescope", *WEB])


@pytest.mark.parametrize("place", [".timbrescope", "Library/WebKit/" + UN.IDENTIFIER])
def test_what_is_not_plainly_its_own_stays(mac, tmp_path, place):
    at, trash = mac / place, tmp_path / "Trash"
    elsewhere = tmp_path / "elsewhere"
    at.rename(elsewhere)

    def tried(projects=()):
        done = UN.carry_out(mac, trash, None, projects=projects)
        (why,) = [x["why"] for x in done["left"] if x["what"] == place]
        assert place not in done["moved"] and os.path.lexists(at) and f"“{at.name}” in your home folder was left" in UN.left_words(done)
        return why
    at.symlink_to(elsewhere)                                         # a link
    assert tried() == "it is a link to another place" and (elsewhere / "x").exists()
    at.unlink()
    at.write_text("x")                                               # a file where there should be a folder
    assert tried() == "it is not what the app writes there"
    at.unlink()
    elsewhere.rename(at)
    (at / "sub" / "Old.qa403").mkdir(parents=True)                   # a project somewhere in it
    assert tried() == "there is a project in it"
    (at / "sub" / "Old.qa403").rmdir()
    (at / "sub" / "project.json").write_text("{}")
    assert tried() == "there is a project in it"
    (at / "sub" / "project.json").unlink()
    assert tried([at / "sub"]) == tried([at]) == tried([at.parent]) == "your projects are there"      # the projects folder in it, it, or around it


def test_a_folder_on_the_way_that_is_a_link_is_not_followed(mac, tmp_path):
    (mac / "Library" / "WebKit").rename(tmp_path / "elsewhere")
    (mac / "Library" / "WebKit").symlink_to(tmp_path / "elsewhere")
    done = UN.carry_out(mac, tmp_path / "Trash", None)
    assert {"what": "Library/WebKit/" + UN.IDENTIFIER, "why": "it is a link to another place"} in done["left"]
    assert (tmp_path / "elsewhere" / UN.IDENTIFIER / "x").exists()


def test_an_app_that_can_t_be_moved_is_said_and_the_rest_is_moved(mac, tmp_path, monkeypatch):
    app = mac / "Applications" / "Timbrescope.app"
    assert UN.why_the_app_stays(app) is None
    app.parent.chmod(0o555)
    try:
        done = UN.carry_out(mac, tmp_path / "Trash", app)
    finally:
        app.parent.chmod(0o755)
    assert done["left"] == [{"what": "Timbrescope.app", "why": "you don’t have permission to move it"}] and len(done["moved"]) == len(UN.ITEMS)
    assert app.exists() and "Drag Timbrescope to the Trash yourself." in UN.left_words(done)
    with monkeypatch.context() as m:
        m.setattr(UN.os, "statvfs", lambda p: type("V", (), {"f_flag": os.ST_RDONLY})())
        assert UN.why_the_app_stays(app).startswith("it was opened from the disk image")
    # (the move itself refused, for a cause that could not be seen before)
    monkeypatch.setattr(UN, "move_to_trash", lambda p, t: (_ for _ in ()).throw(PermissionError(1, "Operation not permitted")))
    done = UN.carry_out(mac, tmp_path / "Trash", app)
    assert done["moved"] == [] and done["left"] == [{"what": "Timbrescope.app", "why": "Operation not permitted"}]


def test_only_timbrescope_s_own_app_is_taken_for_it(tmp_path):
    ours, other = make_app(tmp_path / "a"), make_app(tmp_path / "b", "com.example.app")
    assert UN.app_bundle(ours / "Contents" / "MacOS" / "Timbrescope") == ours.resolve()
    assert UN.app_bundle(other / "Contents" / "MacOS" / "Timbrescope") is None and UN.app_bundle() is None and UN.app_bundle("/python") is None
    done = UN.carry_out(tmp_path / "h", tmp_path / "Trash", other)
    assert done["left"][0]["why"] == "it is not Timbrescope’s own app" and other.exists()


def test_the_real_home_folder_is_refused_under_test(tmp_path, monkeypatch):
    monkeypatch.setattr(UN, "own", lambda *a: pytest.fail("the real home folder was looked at"))
    with pytest.raises(RuntimeError, match="refused"):
        UN.carry_out(pwd.getpwuid(os.getuid()).pw_dir, tmp_path / "Trash", None)
    with pytest.raises(ValueError, match="Trash"):                   # and a stand-in home never goes with this Mac's own Trash
        UN.carry_out(tmp_path, None, None)


# ---- through the API ------------------------------------------------------------------------------------------------

@pytest.fixture
def served(tmp_path):
    ctl = Controller(Store(tmp_path / "home" / "Documents" / "Timbrescope", config_dir=tmp_path / "home" / ".timbrescope"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    from app.client import Client
    yield Client(url=srv.url, token=srv.token), ctl, srv
    ctl.shutdown()
    srv.stop()


@pytest.fixture
def installed(monkeypatch, tmp_path):
    app = make_app(tmp_path / "home" / "Applications")
    monkeypatch.setattr(CTL, "installed_app", lambda: True)
    monkeypatch.setattr(MN, "installed_app", lambda: True)
    monkeypatch.setattr(UN, "app_bundle", lambda program=None: app)
    return app


def refused(c, code="busy") -> str:
    from app.client import ClientError
    said = c.uninstall_info()["refused"]
    assert said["code"] == code
    with pytest.raises(ClientError) as e:
        c.uninstall("Timbrescope")
    assert e.value.status == 409 and e.value.code == code
    return said["say"]


def test_a_checkout_has_no_such_command(served):
    c, ctl, srv = served
    assert c.state()["app"]["installed"] is False and c.uninstall_info()["installed"] is False
    assert "runs from a checkout" in refused(c, "not_installed") and srv.uninstall is None
    assert "uninstall" not in MN.commands().values() and MN.menus() == MN.MENUS


def test_the_installed_app_has_it_in_the_menu_named_after_it(installed):
    pytest.importorskip("webview")
    assert MN.commands()["Uninstall Timbrescope"] == "uninstall" and MN.plan({"off": ["uninstall"]})["uninstall"] == (False, False)
    menu = MN.build(None)[-1]
    assert menu.title == "__app__" and [x.title for x in menu.items] == ["Uninstall Timbrescope"]


def test_it_is_refused_while_anything_runs_plays_or_is_held(served, installed, monkeypatch):
    c, ctl, srv = served
    assert c.uninstall_info() == {"installed": True, "refused": None, "appStays": None, "projectsFolder": "Timbrescope"}

    class Job:
        id, kind, state = "j0001", "run", "running"
    for state, kind in (("running", "run"), ("waiting", "recipe"), ("running", "characterise"), ("running", "capture")):
        job = Job()
        job.state, job.kind = state, kind
        with monkeypatch.context() as m:
            m.setattr(ctl, "job", job)
            with ctl.lock:
                say = ctl._uninstall_refused()
        assert say["code"] == "busy" and "before you uninstall Timbrescope" in say["say"], (state, kind)
    with monkeypatch.context() as m:
        m.setattr(ctl, "_output_on", lambda: "idle tone")
        assert refused(c) == "The outputs are on (idle tone): turn them off before you uninstall Timbrescope."
    with monkeypatch.context() as m:
        m.setattr(ctl, "live", object())
        with ctl.lock:
            assert "Continuous mode is running" in ctl._uninstall_refused()["say"]
    with monkeypatch.context() as m:
        dev = type("D", (), {"name": "A DAC"})()
        m.setattr(ctl, "_dac_held", {"stream": type("S", (), {"device": dev})()})
        with ctl.lock:
            assert ctl._uninstall_refused()["say"] == "A DAC is held for DAC measurements: release it before you uninstall Timbrescope."
    with monkeypatch.context() as m:
        m.setattr(ctl, "_exports", 1)
        assert "being exported" in refused(c)
    assert srv.uninstall is None and c.uninstall_info()["refused"] is None


def test_asked_for_it_quits_and_nothing_new_starts(served, installed):
    from app.client import ClientError
    c, ctl, srv = served
    for bad in ("", "yes"):
        with pytest.raises(ClientError):
            c.uninstall(bad)
    with pytest.raises(ClientError):
        c.request("POST", "/api/v1/uninstall", {"confirm": "Timbrescope", "keepSettings": "no"})
    assert srv.uninstall is None and not srv.quit_event.is_set()
    assert c.uninstall("Timbrescope", keep_settings=True) == {"quitting": True, "keepSettings": True}
    assert srv.quit_event.wait(5) and srv.uninstall["keep_settings"] is True and srv.uninstall["bundle"] == installed
    assert ctl.store.root in srv.uninstall["projects"]
    with pytest.raises(ApiError, match="quitting"):
        ctl.new_project("Late")


RUN = """import sys, threading
from pathlib import Path
import app.__main__ as M, app.controller as C, app.uninstall as U
app = Path(sys.argv[1])
C.installed_app = lambda: True
U.app_bundle = lambda program=None, was=U.app_bundle: was(app / 'Contents' / 'MacOS' / 'Timbrescope')
def headless(srv):
    srv.ctl.new_project('Mine', {'dut': 'none'})
    plan = srv.ctl.uninstall('Timbrescope', sys.argv[2] == 'keep')
    srv.uninstall = plan
    return 0
M._headless = headless
sys.exit(M.main(['--demo', '--no-connect', '--headless', '--port', '0']))"""


@pytest.mark.parametrize("keep", [False, True])
def test_the_app_moves_itself_last_and_writes_nothing_after(tmp_path, keep):
    """The whole way in a process of its own: the start, the shutdown with its last lines in the log, then the move."""
    home, trash = tmp_path / "home", tmp_path / "Trash"
    app = make_app(home / "Applications")
    env = {**os.environ, "HOME": str(home), "TIMBRESCOPE_TRASH": str(trash), "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}
    r = subprocess.run([sys.executable, "-c", RUN, str(app), "keep" if keep else "all"], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "Uninstalled. Moved to the Trash: " in r.stdout and "Left where it was" not in r.stdout, r.stdout + r.stderr
    assert not app.exists() and (trash / "Timbrescope.app").is_dir()
    settings = (home if keep else trash) / ".timbrescope"
    assert "Stopped (exit 0)" in (settings / "events.log").read_text(encoding="utf-8") and (home / ".timbrescope").exists() is keep
    assert (home / "Documents" / "Timbrescope" / "Mine.qa403" / "project.json").is_file()


# ---- the dialog -----------------------------------------------------------------------------------------------------

LOOK = """(async () => { const until = async (f) => { for (let i = 0; i < 400; i++) { if (f()) return; await new Promise((r) => setTimeout(r, 25)); } throw new Error('not in time: ' + f); };
const box = () => document.querySelector('#sheet:not(.hidden) .uninstall-dialog'), goes = () => Array.from(box().querySelectorAll('li')).map((e) => e.textContent), B = (a) => box().querySelector('[data-act="' + a + '"]');
%s })()"""
READY = "!!(window.QA && QA.S && QA.S.server && QA.S.help && document.querySelector('.welcome'))"


@need_browser
def test_the_dialog(tmp_path, served, installed, monkeypatch):
    c, ctl, srv = served
    with Browser(tmp_path / "b") as b:
        got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": LOOK % """
          const out = { usable: QA.usable().off.indexOf('uninstall') < 0, sent: QA.command('uninstall') }; await until(box);
          out.head = box().querySelector('h2').firstChild.textContent; out.goes = goes(); out.text = box().textContent; out.again = QA.command('uninstall');
          const go = B('uninstall-go'), no = B('uninstall-cancel'), css = (e) => getComputedStyle(e);
          out.filled = Array.from(box().querySelectorAll('.primary')).map((e) => e.textContent); out.go = [go.textContent, go.className, css(go).color === css(go).borderColor, css(go).backgroundColor !== css(no).backgroundColor];
          const sw = box().querySelector('input'); out.first = document.activeElement === sw; out.keep = [sw.checked, sw.getAttribute('role'), sw.closest('label').textContent];
          sw.click(); await until(() => goes().length === 2); out.kept = goes();
          document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await until(() => !box()); QA.command('uninstall'); await until(box); out.fresh = goes().length;
          box().querySelector('input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); await until(() => !box()); return out;"""}])[0]
        assert srv.uninstall is None                                 # Escape and Return both leave everything as it is
        assert got["usable"] and got["sent"] is True and got["again"] is False and got["head"] == "Uninstall Timbrescope?"
        assert got["goes"][0] == "The app" and len(got["goes"]) == got["fresh"] == 4 and got["kept"] == ["The app", "Its temporary files"]
        assert "projects are not touched" in got["text"] and "“Timbrescope”" in got["text"] and "/" not in got["text"].replace("/>", "")
        assert got["filled"] == ["Cancel"] and got["go"] == ["Move to the Trash", "plain danger", True, True]
        assert got["first"] and got["keep"] == [False, "switch", "Keep my settings"]
        # it can't be done now: the cause, and no way on; and an app that can't be moved is not on the list
        ctl._exports = 1
        with monkeypatch.context() as m:
            m.setattr(UN, "why_the_app_stays", lambda bundle: "you don’t have permission to move it")
            got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": LOOK % "QA.command('uninstall'); await until(box); return [box().querySelector('.hint.bad').textContent, B('uninstall-go').disabled, box().querySelector('.hint.warn').textContent, goes()[0]];"}])[0]
        ctl._exports = 0
        assert got == ["✗ A project is being exported: wait for it before you uninstall Timbrescope.", True,
                       "⚠ The app itself can’t be moved: you don’t have permission to move it. After Timbrescope quits, drag it to the Trash.",
                       "Its settings and logs, with your presets, your own sequences and the analyzer’s characterisation"]
        # begun meanwhile: the app refuses, and the dialog says why
        got = b.run(srv.url + "/", 1440, 900, READY, [{"eval": LOOK % """QA.command('uninstall'); await until(box); const was = QA.post; QA.post = (p, x) => (p === '/api/v1/uninstall' ? Promise.reject(new Error('busy')) : was(p, x));
          const u = QA.S.ui.uninstall; B('uninstall-go').click(); await until(() => QA.S.ui.uninstall !== u && !B('uninstall-go').disabled); QA.post = was; box().querySelector('input').click(); B('uninstall-go').click(); await until(() => B('uninstall-go').disabled); return B('uninstall-go').textContent;"""}])[0]
        assert got == "Moving to the Trash" and srv.quit_event.wait(5) and srv.uninstall["keep_settings"] is True


@need_browser
def test_a_checkout_s_window_opens_no_such_dialog(tmp_path, served):
    c, ctl, srv = served
    with Browser(tmp_path / "b") as b:
        assert b.run(srv.url + "/", 1440, 900, READY, [{"eval": LOOK % "return [QA.usable().off.indexOf('uninstall') >= 0, QA.command('uninstall'), !!box()];"}])[0] == [True, False, False]
