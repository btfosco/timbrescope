"""Uninstall Timbrescope (app/uninstall.py): what is moved, what never is, every cause for which it is refused, and that only
the person can start it. Every test has a home folder and a Trash of its own in a temporary folder; with the real home folder
the function refuses under pytest."""
import json
import os
import plistlib
import pwd
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import app.__main__ as MAIN
import app.store as SR
from app import menus as MN
from app import recipes as RC
from app import uninstall as UN
from app.client import Client, ClientError
from app.controller import ApiError, Controller
from app.server import ROUTES, AppServer
from app.store import Store
from dac.sink import restore as RS
from qa403.errors import TransferError

ROOT = Path(__file__).resolve().parents[1]
APP = "Applications/Timbrescope.app"
PINNED = [f"Library/Caches/{UN.IDENTIFIER}", ".timbrescope", f"Library/WebKit/{UN.IDENTIFIER}", f"Library/HTTPStorages/{UN.IDENTIFIER}",
          f"Library/HTTPStorages/{UN.IDENTIFIER}.binarycookies", f"Library/Saved Application State/{UN.IDENTIFIER}.savedState",
          f"Library/Preferences/{UN.IDENTIFIER}.plist"]
OTHERS = {"Library/WebKit/org.python.python/x", "Library/Preferences/com.example.plist", "Library/Caches/Timbrescope/native/lib.dylib",
          ".matplotlib/fontlist.json", "Documents/Timbrescope/P.qa403/project.json", "Documents/Timbrescope/P.qa403/runs/r0001.json", "Music/a.wav"}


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
            (at / "prefs.json").write_text("{}")
        else:
            at.write_text("x")
    for other in OTHERS:
        (home / other).parent.mkdir(parents=True, exist_ok=True)
        (home / other).write_text("x")
    make_app(home / "Applications")
    return home


def start_of(home: Path) -> UN.Started:
    return UN.started(home / APP / "Contents" / "MacOS" / "Timbrescope")


def left_in(home: Path) -> set:
    return {str(p.relative_to(home)) for p in home.rglob("*") if p.is_file() or p.is_symlink()}


def look(home: Path, keep=False, projects=None, app=None) -> UN.Plan:
    return UN.check(home, keep, [home / "Documents" / "Timbrescope"] if projects is None else projects, home.parent / "Trash", app or start_of(home))


def refusal(home: Path, **kw) -> UN.Refused:
    """Why it is refused; nothing was moved, and there is something to do about it."""
    before = left_in(home)
    with pytest.raises(UN.Refused) as e:
        UN.carry_out(look(home, **kw))
    assert left_in(home) == before and not (home.parent / "Trash").exists() and e.value.remedy
    return e.value


# ---- what goes ------------------------------------------------------------------------------------------------------

def test_the_list_is_this_one():
    assert [x[0] for x in UN.ITEMS] == PINNED and [x[2] for x in UN.ITEMS] == ["temporary", "settings"] + ["window"] * 5
    assert UN.KEPT_WITH_SETTINGS == ("settings", "window")           # with the settings kept: the app and its own caches alone
    assert f'bundle_identifier="{UN.IDENTIFIER}"' in (ROOT / "scripts" / "make_installer.py").read_text(encoding="utf-8")


def test_the_readme_lists_what_goes_and_nothing_else():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    part = text[text.index("## Remove it"):]
    part = part[:part.index("\n## ")]
    assert re.findall(r"^\s*- `~/([^`]+)`", part, re.M) == PINNED
    assert "`~/Library/Caches/Timbrescope`" not in re.findall(r"^\s*- (`[^`]+`)", part, re.M)


def test_the_app_goes_first_then_all_that_is_its_own_and_nothing_else(mac, tmp_path):
    before, trash = left_in(mac), tmp_path / "Trash"
    done = UN.carry_out(look(mac))
    assert done.moved == [mac / APP] + [mac / p for p in PINNED] and done.left == [] and UN.done_words(done) is None
    assert left_in(mac) == OTHERS
    assert len(list(trash.iterdir())) == len(PINNED) + 1 and len(left_in(trash)) == len(before) - len(OTHERS)       # moved, not deleted


def test_keep_my_settings_moves_the_app_and_its_caches_alone(mac):
    done = UN.carry_out(look(mac, keep=True))
    assert done.moved == [mac / APP, mac / PINNED[0]] and all((mac / p).exists() for p in PINNED[1:])


def test_a_name_that_is_in_the_trash_already_is_not_written_over(mac, tmp_path):
    trash = tmp_path / "Trash"
    (trash / "Timbrescope.app").mkdir(parents=True)
    UN.carry_out(look(mac, keep=True))
    assert (trash / "Timbrescope 2.app" / "Contents").is_dir() and not list((trash / "Timbrescope.app").iterdir())


# ---- what the app writes at the top of its own folder -----------------------------------------------------------------

def test_a_file_of_somebody_else_s_leaves_the_settings_folder_where_it_is(mac):
    (mac / ".timbrescope" / "my notes.txt").write_text("mine")
    done = UN.carry_out(look(mac))
    why = "it contains files that Timbrescope did not create (my notes.txt)"
    assert done.left == [(mac / ".timbrescope", why)] and done.moved == [mac / APP] + [mac / p for p in PINNED if p != ".timbrescope"]
    title, text = UN.done_words(done)
    assert title == "Timbrescope was uninstalled, but some items were not moved" and f"{mac / '.timbrescope'}: {why}" in text and str(mac / APP) in text
    asked = UN.asked_words(mac, mac / APP, False, mac / "Documents" / "Timbrescope")
    assert f"{mac / '.timbrescope'}: {why}" in asked.split("These stay:")[1]        # said before the answer too


def twins():
    """A sequence with two levels whose labels are the same once the second is cut to its 60 characters: it passes the first check,
    and the list of sequences can't show it."""
    choices = [{"id": "a", "label": "1 V", "volts": 1.0}]
    return json.dumps({"name": "Twins", "levels": {"p": {"label": "x" * 59, "default": "a", "choices": choices},
                                                   "q": {"label": "x" * 59 + " y", "default": "a", "choices": choices}},
                       "steps": [{"meas": "thd", "settings": {"thd": {"level": {"level": "dBV", "param": k}}}} for k in ("p", "q")]})


NOT_LISTED = [("twins.json", twins()), ("odd.json", '{"levels": true, "picks": {}, "steps": 1}'), ("far.json", '{"version": 1%s, "name": "F", "steps": []}' % ("0" * 400))]


@pytest.mark.parametrize("name,content", NOT_LISTED + [
    ("notes.txt", "mine"), ("notes.json", "[1, 2]"), ("list.json", '{"shopping": ["milk"]}'), ("torn.json", '{"name": "Mine", "st'), ("not utf-8.json", b"\xff\xfe{"),
    ("My amp.json", '{"name": "My amp", "steps": [{"meas": "thd"}]}'), ("newer.json", '{"version": 99, "name": "N", "steps": []}'), (".builtin-ids.old", "x"), ("sub", None)])
def test_a_file_that_is_no_sequence_of_the_app_s_keeps_the_settings_folder(mac, name, content):
    settings, folder = mac / ".timbrescope", mac / ".timbrescope" / "recipes"
    Store(mac / "Documents" / "Timbrescope", config_dir=settings)
    assert UN.foreign(settings) == []
    if content is None:
        (folder / name).mkdir()
    else:
        (folder / name).write_bytes(content if isinstance(content, bytes) else content.encode())
    done = UN.carry_out(look(mac))
    why = f"it contains files that Timbrescope did not create (recipes/{name})"
    assert done.moved[0] == mac / APP and settings.is_dir()
    text = UN.done_words(done)[1]
    assert f"{settings}: {why}" in text and "in the Finder" not in text       # (it holds the person's files: no word to throw it away)
    assert f"{settings}: {why}" in UN.asked_words(mac, mac / APP, False, mac / "Documents" / "Timbrescope").split("These stay:")[1]


@pytest.mark.parametrize("name,content", NOT_LISTED + [("mine.json", '{"name": "Mine", "steps": [{"meas": "thd"}]}')])
def test_the_list_of_sequences_and_the_uninstall_agree_on_what_a_sequence_is(mac, name, content):
    """What the app calls unreadable is somebody's own file; nothing about one file raises."""
    settings = mac / ".timbrescope"
    store = Store(mac / "Documents" / "Timbrescope", config_dir=settings)
    if name == "twins.json":
        RC.check(json.loads(content), idle=True)                     # (raises nothing)
    (settings / "recipes" / name).write_text(content)
    c = Controller(store, demo=True)
    try:
        bad = [b["file"] for b in c.recipe_unreadable()]
        assert [f"recipes/{x}" for x in bad] == UN.foreign(settings) == ([] if name == "mine.json" else [f"recipes/{name}"])
    finally:
        c.shutdown()


def test_a_link_among_the_sequences_or_in_their_place_keeps_the_settings_folder(mac, tmp_path):
    settings = mac / ".timbrescope"
    Store(mac / "Documents" / "Timbrescope", config_dir=settings)
    one = next((settings / "recipes").glob("*.json"))
    (settings / "recipes" / "linked.json").symlink_to(one)
    assert UN.foreign(settings) == ["recipes/linked.json"]
    (settings / "recipes" / "linked.json").unlink()
    (settings / "recipes").rename(tmp_path / "recipes")
    (settings / "recipes").symlink_to(tmp_path / "recipes")
    assert UN.foreign(settings) == ["recipes"]


def test_the_finder_is_not_named_for_what_was_left_after_a_replaced_folder(mac):
    """Another folder in a target's place stops the move there: what comes after it was not looked at, so no word to throw it away."""
    plan = look(mac)
    at = mac / PINNED[2]
    at.rename(mac / "elsewhere")
    at.mkdir()
    done = UN.carry_out(plan)
    assert done.moved == [mac / APP, mac / PINNED[0], mac / PINNED[1]] and [p for p, _ in done.left] == [mac / p for p in PINNED[2:]]
    text = UN.done_words(done)[1]
    assert "Finder" not in text and "Could not be moved" not in text
    assert f"{at}: it was replaced during the uninstall" in text and f"{mac / PINNED[3]}: uninstalling stopped at {at}" in text


def test_the_finder_is_named_for_what_an_error_left_alone(mac):
    (mac / ".timbrescope" / "my notes.txt").write_text("mine")
    plan, stuck = look(mac), mac / PINNED[2]
    move = plan.move

    def moved(path):
        if path == stuck:
            raise PermissionError(1, "Operation not permitted")
        move(path)
    title, text = UN.done_words(UN.carry_out(plan._replace(move=moved)))
    by_error, others = text.split("Not moved:")
    assert f"Could not be moved:\n{stuck}: Operation not permitted\nYou can move these items to the Trash in the Finder." in by_error
    assert str(mac / ".timbrescope") in others and "Finder" not in others


START = """import sys, time
import app.__main__ as M
def headless(srv):
    c = srv.ctl
    c.new_project('Mine', {'dut': 'none'})
    c.confirm_hookup([True] * len(c.hookup_info()['checks']), by='test')
    c.wait_job(c.run('thd')['id'], 120)
    c.set_prefs({'followRuns': False})
    c.save_template('T')
    c.save_preset('thd', 'P')
    c.save_recipe({'name': 'Mine too', 'steps': [{'meas': 'thd'}]})
    from app import export
    export.unit_label(c.store, 'S1')
    return 0
M._headless = headless
sys.exit(M.main(['--demo', '--headless', '--port', '0']))"""


def test_everything_the_app_writes_there_is_on_the_list(tmp_path):
    """The app run, and its source read: a new file at the top of ~/.timbrescope has to be named in app.uninstall.WRITTEN, or
    the folder would stay behind as somebody else's."""
    env = {**os.environ, "HOME": str(tmp_path), "MPLCONFIGDIR": str(tmp_path / ".timbrescope" / "matplotlib"), "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}
    r = subprocess.run([sys.executable, "-c", START], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    there = set(os.listdir(tmp_path / ".timbrescope"))
    assert {"api.json", "events.log", "crash.log", "prefs.json", "recent.json", "recipes", "templates.json", "presets.json", "units.json"} <= there
    assert UN.foreign(tmp_path / ".timbrescope") == []
    # and in the folder of sequences: the built-in ones, their list, the person's own, one brought over from an old version, one
    # moved out of a built-in one's way, a write cut short; the source writes there under these names alone
    recipes = tmp_path / ".timbrescope" / "recipes"
    builtin = sorted(p.stem for p in recipes.glob("*.json"))
    assert {".builtin-ids", "mine-too.json"} <= set(os.listdir(recipes)) and len(builtin) > 5
    builtin.remove("mine-too")
    os.unlink(recipes / f"{builtin[0]}.json")
    (recipes / "mine-too.json").rename(recipes / f"{builtin[0]}.json")
    (tmp_path / ".timbrescope" / "recipes.json").write_text(json.dumps({"Old one": {"name": "Old one", "steps": [{"meas": "thd"}]}}))
    Store(tmp_path / "projects", config_dir=tmp_path / ".timbrescope")
    (recipes / f"{builtin[0]}.json.0123456789abcdef.tmp").write_text("{")
    (recipes / ".builtin-ids.0123456789abcdef.tmp").write_text("x")
    assert {f"{builtin[0]}-2.json", "old-one.json", f"{builtin[0]}.json"} <= set(os.listdir(recipes)) and UN.foreign(tmp_path / ".timbrescope") == []
    source = (ROOT / "app" / "store.py").read_text(encoding="utf-8")
    source = source[source.index("def _marked("):source.index("    def parts(self)")]
    assert set(re.findall(r'(?:self\.recipe_dir|\bd) / (f?"[^"]+"|\w+)', source)) == {'f"{rid}.json"', 'f"{rid}-{k}.json"', 'f"{new}.json"', "BUILTIN_LIST"}
    assert not [p for p in (ROOT / "app").rglob("*.py") if p.name not in ("store.py", "uninstall.py") and re.search(r"recipe_dir\s*/|RECIPE_FOLDER", p.read_text(encoding="utf-8"))]
    named = set()
    for p in [*(ROOT / "app").rglob("*.py"), ROOT / "scripts" / "make_app.py"]:
        text = p.read_text(encoding="utf-8")
        named |= set(re.findall(r'(?:\bconfig_dir|CONFIG_DIR|\.timbrescope"?) ?/ ?"([^"{]+)"', text))
        named |= {x + ".json" for x in re.findall(r'self\._write\("(\w+)"', text)}
        named |= set(re.findall(r"HOME/\.timbrescope/([\w.]+)", text))
    # by a name of their own: the store's folder of sequences, the exports' table of labels, a write cut short
    from app import export as XP
    named |= {SR.RECIPE_FOLDER, XP.UNITS_FILE, XP.UNREADABLE_STEM + "-2.json", "api.tmp", "events.log.3", "prefs.json.0123456789abcdef.tmp"}
    named |= {k + ".json" for k in Store(tmp_path / "s")._mem}
    assert {"app.log", "window.json", "webview", "dac", "matplotlib", "presets.json", "recipes.json.migrated"} <= named
    assert [n for n in sorted(named) if not any(re.fullmatch(w, n) for w in UN.WRITTEN)] == []


# ---- what is refused, and then nothing moves -------------------------------------------------------------------------

def test_the_app_that_can_t_be_moved(mac, monkeypatch):
    app, start = mac / APP, start_of(mac)
    app.parent.chmod(0o555)
    try:
        e = refusal(mac)
    finally:
        app.parent.chmod(0o755)
    assert e.say == f"You don’t have permission to move {app}." and e.remedy == UN.FINDER == (
        "In the Finder, move Timbrescope to the Applications folder. Open it from there, and choose Uninstall Timbrescope again.")
    app.chmod(0o555)
    try:
        assert "permission to move" in refusal(mac).say
    finally:
        app.chmod(0o755)
    # opened by macOS from a temporary copy; from the disk image; from another disk that can't be written
    apart = start._replace(bundle=Path("/private/var/folders/x/AppTranslocation/1-2/d/Timbrescope.app"))
    e = refusal(mac, app=apart)
    assert "temporary copy" in e.say and e.remedy == UN.FINDER
    with monkeypatch.context() as m:
        m.setattr(UN.os, "statvfs", lambda p: type("V", (), {"f_flag": os.ST_RDONLY})())
        e = refusal(mac, app=start._replace(bundle=Path("/Volumes/Timbrescope 1/Timbrescope.app")))
        assert "running from the disk image" in e.say and e.remedy == (
            "This copy is not installed. Quit Timbrescope and eject the disk image. To uninstall a copy in the Applications folder, open that copy.")
        assert refusal(mac).remedy == UN.FINDER


def test_the_app_is_the_one_that_runs(mac, tmp_path):
    app, start = mac / APP, start_of(mac)
    app.rename(tmp_path / "old.app")
    make_app(app.parent)                                             # (a newer one put in its place while it runs)
    e = refusal(mac, app=start)
    assert "was replaced after you opened Timbrescope" in e.say and str(app) in e.say
    # started through a link: to the app, or to a folder on the way
    (tmp_path / "link").symlink_to(app.parent)
    through = UN.started(tmp_path / "link" / "Timbrescope.app" / "Contents" / "MacOS" / "Timbrescope")
    assert through.linked and through.bundle == app and not start_of(mac).linked
    assert "opened from a symbolic link" in refusal(mac, app=through).say
    other = make_app(tmp_path / "b", "com.example.app")
    assert UN.started(other / "Contents" / "MacOS" / "Timbrescope").bundle is None and UN.started().bundle is None and UN.started("/python").bundle is None
    with pytest.raises(UN.Refused, match="runs from a checkout"):
        UN.check(mac, True, [], tmp_path / "Trash", UN.started())


def test_the_program_s_own_path_is_macos_s():
    assert os.path.realpath(UN._program()).startswith(os.path.realpath(sys.base_prefix)) if sys.platform == "darwin" else UN._program() == sys.executable


@pytest.mark.parametrize("place", [".timbrescope", "Library/WebKit/" + UN.IDENTIFIER])
def test_what_is_not_plainly_its_own(mac, tmp_path, place):
    at, elsewhere = mac / place, tmp_path / "elsewhere"
    at.rename(elsewhere)
    at.symlink_to(elsewhere)
    assert f"{at} is a symbolic link" in refusal(mac).say
    at.unlink()
    at.symlink_to(at)                                                # a link to itself
    assert "is a symbolic link" in refusal(mac).say
    at.unlink()
    at.write_text("x")
    assert refusal(mac).say == f"{at} is not a folder, so Timbrescope did not create it."
    at.unlink()
    elsewhere.rename(at)
    at.chmod(0o555)                                                  # (a folder can't be moved from under a new one without it)
    try:
        assert refusal(mac).say == f"You don’t have permission to move {at}."
    finally:
        at.chmod(0o755)
    if place == ".timbrescope":
        assert look(mac, keep=True)                                  # what stays is not looked at


def test_a_folder_on_the_way_that_is_a_link(mac, tmp_path):
    (mac / "Library").rename(tmp_path / "elsewhere")
    (mac / "Library").symlink_to(tmp_path / "elsewhere")
    assert f"{mac / 'Library'} is a symbolic link" in refusal(mac, keep=True).say
    (mac / "Library").unlink()
    (tmp_path / "elsewhere").rename(mac / "Library")
    start = start_of(mac)
    (mac / "Applications").rename(tmp_path / "apps")
    (mac / "Applications").symlink_to(tmp_path / "apps")
    assert "a symbolic link" in refusal(mac, keep=True, app=start).say


def test_a_loop_of_links_and_any_other_error_is_a_refusal(mac, monkeypatch):
    for err in (RuntimeError("Symlink loop from 'x'"), OSError(5, "Input/output error", "/x")):
        with monkeypatch.context() as m:
            m.setattr(UN, "_own", lambda *a: (_ for _ in ()).throw(err))
            assert "could not check all the items" in refusal(mac).say


def test_another_user_s_file(mac, monkeypatch):
    real, at = os.lstat, mac / ".timbrescope"

    def lstat(p, *a, **kw):
        st = real(p, *a, **kw)
        return type("S", (), {"st_uid": st.st_uid + 1, "st_dev": st.st_dev, "st_ino": st.st_ino, "st_mode": st.st_mode})() if Path(p) == at else st
    monkeypatch.setattr(UN.os, "lstat", lstat)
    with pytest.raises(UN.Refused, match="belongs to another user"):
        look(mac)
    assert look(mac, keep=True)


@pytest.mark.parametrize("where", [".timbrescope", APP + "/Contents", "Library/Caches/" + UN.IDENTIFIER])
def test_a_project_in_it(mac, where):
    at = mac / where / "sub"
    at.mkdir()
    for name, folder in (("Old.qa403", True), ("OLD.QA403", True), ("Packed.Qa403", False), ("project.json", False), ("session.json", False), ("Session.JSON", False)):
        (at / name).mkdir() if folder else (at / name).write_text("{}")
        e = refusal(mac)
        assert "it contains a project, " in e.say and str(at) in e.say, name
        (at / name).rmdir() if folder else (at / name).unlink()
    # the projects folder itself, there or around it; a project that is not there any more
    top, cant = mac / (APP if where.startswith(APP) else where), "can’t be moved to the Trash because"
    assert refusal(mac, projects=[at]).say == f"{top} {cant} it contains {at}, where projects are saved."
    assert refusal(mac, projects=[top]).say == f"{top} {cant} projects are saved in it."
    assert refusal(mac, projects=[mac]).say == f"{mac / APP} {cant} it is inside {mac}, where projects are saved."
    assert refusal(mac, projects=[at / "Gone.qa403"]).say == f"{top} {cant} it contains a project, {at / 'Gone.qa403'}."
    assert look(mac)


@pytest.mark.parametrize("name", ["project.json", "session.json", "SESSION.JSON"])
def test_a_project_around_it(mac, name):
    (mac / "Applications" / name).write_text("{}")
    e = refusal(mac)
    assert "it is inside a project, " in e.say and str(mac / "Applications") in e.say
    (mac / "Applications" / name).unlink()
    (mac / name).write_text("{}")
    assert "it is inside a project, " in refusal(mac).say


def test_an_app_kept_in_a_project_s_folder(mac):
    (mac / "Applications").rename(mac / "Mine.QA403")
    (mac / "Applications").mkdir()
    e = refusal(mac, app=UN.started(mac / "Mine.QA403" / "Timbrescope.app" / "Contents" / "MacOS" / "Timbrescope"))
    assert "it is inside a project, " in e.say


def test_a_folder_in_it_that_can_t_be_read(mac):
    for where in (".timbrescope", APP + "/Contents"):
        at = mac / where / "sub"
        at.mkdir()
        at.chmod(0o000)
        try:
            e = refusal(mac)
        finally:
            at.chmod(0o755)
        assert f"{at} can’t be read" in e.say and "can’t check it for projects" in e.say
        at.rmdir()


# ---- the move itself ------------------------------------------------------------------------------------------------

def test_a_folder_swapped_after_the_check_stays_and_all_after_it(mac, tmp_path):
    plan, at = look(mac), mac / PINNED[2]
    at.rename(tmp_path / "old")
    at.mkdir()
    (at / "mine").write_text("x")
    done = UN.carry_out(plan)
    assert done.moved == [mac / APP, mac / PINNED[0], mac / PINNED[1]] and [p for p, _ in done.left] == [mac / p for p in PINNED[2:]]
    assert "replaced during the uninstall" in done.left[0][1] and (at / "mine").exists()
    title, text = UN.done_words(done)
    assert title.startswith("Timbrescope was uninstalled, but") and all(str(p) in text for p in done.moved) and all(f"{p}: {why}" in text for p, why in done.left)


def test_the_app_swapped_after_the_check_stays_and_everything_with_it(mac, tmp_path):
    plan, before = look(mac), left_in(mac)
    (mac / APP).rename(tmp_path / "old.app")
    make_app(mac / "Applications")
    done = UN.carry_out(plan)
    assert done.moved == [] and left_in(mac) == before and len(done.left) == len(PINNED) + 1
    title, text = UN.done_words(done)
    assert title == "Timbrescope was not uninstalled" and "Nothing was moved." in text and str(mac / APP) in text


@pytest.mark.parametrize("error", [PermissionError(1, "Operation not permitted"), ValueError("odd"), KeyboardInterrupt()])
def test_a_move_that_fails(mac, error):
    plan, before = look(mac), left_in(mac)

    def fails(at):
        def move(path, real=plan.move):
            if path == at:
                raise error
            real(path)
        return plan._replace(move=move)
    done = UN.carry_out(fails(mac / APP))
    assert done.moved == [] and left_in(mac) == before and "was not uninstalled" in UN.done_words(done)[0]
    done = UN.carry_out(fails(mac / PINNED[1]))
    title, text = UN.done_words(done)
    assert "was uninstalled, but some items" in title and str(mac / PINNED[1]) in text and not (mac / APP).exists()
    if isinstance(error, OSError):                                   # the rest is still its own, and goes
        assert [p for p, _ in done.left] == [mac / PINNED[1]] and "Operation not permitted" in text
    else:                                                            # nobody foresaw it: nothing more is touched
        assert [p for p, _ in done.left] == [mac / p for p in PINNED[1:]] and (str(error) or "KeyboardInterrupt") in text


# ---- where it goes --------------------------------------------------------------------------------------------------

def test_with_the_account_s_own_home_it_is_always_this_mac_s_trash(tmp_path, monkeypatch):
    own = Path(pwd.getpwuid(os.getuid()).pw_dir)
    assert UN._way(own.resolve(), tmp_path / "Trash", []) is UN._to_the_trash
    asked = []
    monkeypatch.setattr(SR, "_system_trash", asked.append)
    UN._to_the_trash(tmp_path)
    assert asked == [tmp_path]
    monkeypatch.setattr(UN, "_own", lambda *a: pytest.fail("the real home folder was looked at"))
    monkeypatch.setattr(UN, "_the_app", lambda *a: pytest.fail("the real app was looked at"))
    for home in (own, tmp_path / "link"):
        if home != own:
            home.symlink_to(own)
        with pytest.raises(RuntimeError, match="refused"):
            UN.check(home, True, [], tmp_path / "Trash")


def test_a_stand_in_trash_takes_only_what_is_in_the_stand_in_home_and_on_its_disk(mac, tmp_path, monkeypatch):
    elsewhere = make_app(tmp_path / "Applications")
    with pytest.raises(UN.Refused, match="is not in the home folder in use"):
        look(mac, keep=True, app=UN.started(elsewhere / "Contents" / "MacOS" / "Timbrescope"))
    with pytest.raises(UN.Refused, match="needs a folder in the Trash’s place"):
        UN.check(mac, True, [], None, start_of(mac))
    with pytest.raises(UN.Refused, match="on another disk"):
        UN._way(mac, tmp_path / "Trash", [UN.Target(mac / APP, (os.stat(mac).st_dev + 1, 5))])
    assert elsewhere.exists() and (mac / APP).exists()
    # a rename and nothing else: never a copy that is deleted afterwards
    monkeypatch.setattr(SR.shutil, "move", lambda *a: pytest.fail("copied"))
    assert UN.carry_out(look(mac)).left == []


# ---- what the running app says against it ----------------------------------------------------------------------------

@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "home" / "Documents" / "Timbrescope", config_dir=tmp_path / "home" / ".timbrescope"), demo=True, fake_realtime=True)
    c.new_project("P", {"dut": "none"})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    yield c
    c.shutdown()


def against(ctl) -> str:
    with pytest.raises(UN.Refused) as e:
        ctl.uninstall_refusal()
    with pytest.raises(UN.Refused):
        ctl.uninstall_begin()
    assert not getattr(ctl, "_closing", False)
    return e.value.words()


def test_a_measurement_or_continuous_mode(ctl):
    ctl.uninstall_refusal()
    job = ctl.run("thd")
    assert "A measurement is running" in against(ctl) and "before you uninstall Timbrescope" in against(ctl)
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 30)
    ctl.live_start("thd")
    assert "Continuous mode is running" in against(ctl)
    ctl.live_stop()
    until = time.monotonic() + 20
    while ctl._output_on() is not None and time.monotonic() < until:
        time.sleep(0.05)
    ctl.uninstall_refusal()


def test_a_held_audio_device_and_the_outputs(ctl, monkeypatch):
    ctl.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter"}})
    with ctl.lock:
        ctl._dac_hold(ctl.settings)
    assert "is held for DAC measurements. Release it" in against(ctl)
    ctl.dac_release()
    ctl.uninstall_refusal()
    with monkeypatch.context() as m:
        m.setattr(ctl, "_output_on", lambda: "idle tone")
        assert "The outputs are on (idle tone). Turn them off" in against(ctl)


def test_settings_of_a_device_still_to_be_put_back(ctl):
    folder = ctl.store.config_dir / "dac" / ctl.DAC_DEVICES
    folder.mkdir(parents=True, exist_ok=True)
    p = RS.record_path(folder, "gone-dac")
    RS.atomic_write_json(p, RS.RestoreRecord("gone-dac", "A Lost DAC", {"rate": 48000}, "file:" + str(folder / "sim-devices.json")).to_json())
    said = against(ctl)
    assert "Timbrescope changed the settings of A Lost DAC for a measurement" in said and "Connect the device" in said
    with pytest.raises(UN.Refused, match="A Lost DAC"):              # and once more, after the shutdown
        ctl.uninstall_records()
    p.write_text("{ torn")
    assert "can’t read the saved settings of an audio device" in against(ctl) and str(p) in against(ctl)
    p.unlink()
    ctl.uninstall_refusal()


@pytest.fixture
def served(ctl):
    srv = AppServer(ctl, port=0, api_file=None).start()
    yield Client(url=srv.url, token=srv.token), srv
    srv.stop()


@pytest.mark.parametrize("path,body,name,words", [
    ("/api/v1/runs/r0001/audio", {"path": "x.wav"}, "post_run_audio", "A file is being written"),
    ("/api/v1/export/png", {"runId": "r0001"}, "post_export_png", "A file is being written"),
    ("/api/v1/setup/export", {"path": "x.json"}, "post_setup_export", "A file is being written"),
    ("/api/v1/project/export", {"path": "x.zip"}, "post_project_export", "A file is being written"),
    ("/api/v1/report", {"format": "pdf"}, "post_report", "A report is being written"),
    ("/api/v1/diagnostics/bundle", {}, "post_diagnostics_bundle", "The diagnostics are being written")])
def test_a_file_a_report_an_archive_or_the_diagnostics_being_written(served, monkeypatch, path, body, name, words):
    """The request itself is under way, whatever it writes."""
    from app.server import Handler
    c, srv = served
    name = next(n for m, pattern, n, _ in ROUTES if m == "POST" and re.fullmatch(pattern, path))
    begun, go_on = threading.Event(), threading.Event()

    def slow(self, *a):
        begun.set()
        go_on.wait(20)
        self._json(200, {})
    monkeypatch.setattr(Handler, name, slow)
    srv.nothing_at_work()
    t = threading.Thread(target=lambda: c.request("POST", path, body), daemon=True)
    t.start()
    assert begun.wait(20)
    with pytest.raises(UN.Refused, match=words):
        srv.nothing_at_work()
    go_on.set()
    t.join(20)
    srv.nothing_at_work()


def test_an_archive_begun_without_a_request(ctl):
    with ctl._exporting():
        assert "A project is being exported" in against(ctl)
    ctl.reports_writing += 1
    assert "A report of this project is being written" in against(ctl)
    ctl.reports_writing -= 1
    ctl.uninstall_refusal()


# ---- only the person ------------------------------------------------------------------------------------------------

def test_no_request_carries_it_out_or_arms_it(served):
    c, srv = served
    assert [p for _, p, name, _ in ROUTES if "uninstall" in p + name] == []
    for method in ("GET", "POST"):
        with pytest.raises(ClientError) as e:
            c.request(method, "/api/v1/uninstall", {"confirm": "Timbrescope"} if method == "POST" else None)
        assert e.value.status == 404
    with pytest.raises(ClientError) as e:
        c.request("POST", "/api/v1/window/command", {"command": "uninstall"})
    assert "uninstall" not in Controller.WINDOW_COMMANDS and not hasattr(Client, "uninstall") and not hasattr(srv, "uninstall")
    page = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "app" / "ui" / "js").glob("*.js"))
    assert "uninstall" not in page.lower()


def test_the_menu_calls_it_itself_and_only_in_the_installed_app(monkeypatch):
    pytest.importorskip("webview")
    called = []
    assert MN.build(None, lambda: called.append(1))[-1].title != MN.APP_MENU and MN.build(None)[-1].title != MN.APP_MENU
    monkeypatch.setattr(MN, "installed_app", lambda: True)
    menu = MN.build(None, lambda: called.append(1))[-1]
    assert menu.title == "__app__" and [x.title for x in menu.items] == ["Uninstall Timbrescope"]
    menu.items[0].function()
    assert called == [1] and "uninstall" not in MN.commands().values()
    assert MN.build(None)[-1].title != MN.APP_MENU                   # (without a window's own command there is none)


# ---- the whole way --------------------------------------------------------------------------------------------------

@pytest.fixture
def way(served, tmp_path, monkeypatch):
    """The command over a running app: (it, the texts it asked with, what it told, what it said last). `answer` is the person's."""
    c, srv = served
    home = (tmp_path / "home").resolve()
    make_app(home / "Applications")
    monkeypatch.setattr(UN, "_started", start_of(home))
    asked, told, last = [], [], []
    u = UN.Uninstalling(srv, lambda: None, on_main=lambda f: f(), last=lambda *a: last.append(a), home=home, trash=tmp_path / "Trash",
                        ask=lambda words: asked.append((words(True), words(False))) or u.answer, tell=lambda *a: told.append(a))
    u.answer, u.asked, u.told, u.said = None, asked, told, last
    return u


def test_cancel_leaves_everything_as_it_is(way):
    way.chosen()
    assert len(way.asked) == 1 and way.told == [] and way.keep is None and not way.srv.held and not way.srv.quit_event.wait(0.5)
    kept, all_goes = way.asked[0]
    home, folder = way.home, way.ctl.store.root
    goes, stays = kept.split("These stay:")
    assert re.findall(r"^/.*", goes, re.M) == [str(home / APP), str(home / PINNED[0])]
    assert re.findall(r"^/.*", stays, re.M) == [f"{folder} (your projects folder)"] + [str(home / p) for p in PINNED[1:]]
    goes, stays = all_goes.split("These stay:")
    assert re.findall(r"^/.*", goes, re.M) == [str(home / p) for p in [APP] + PINNED]
    assert re.findall(r"^/.*", stays, re.M) == [f"{folder} (your projects folder)"]
    assert "from a source checkout on this Mac, it will lose these settings too" in all_goes and "source checkout" not in kept
    assert "presets" in all_goes and "sequences" in all_goes and "characterisation" in all_goes


def test_chosen_it_quits_and_no_request_changes_anything_any_more(way, served):
    c, srv = served
    way.answer = True
    way.chosen()
    assert way.keep is True and way.told == [] and srv.held and srv.quit_event.wait(5)
    with pytest.raises(ApiError, match="quitting"):
        way.ctl.new_project("Late")
    with pytest.raises(ClientError) as e:
        c.request("PATCH", "/api/v1/prefs", {"followRuns": False})
    assert e.value.status == 409 and c.request("GET", "/api/v1")["version"]      # who runs here is still answered: another start finds it
    trouble = MAIN._shut_down(way.ctl, srv, "test", 0, answering=True)
    assert trouble == [] and c.request("GET", "/api/v1")["version"]
    way.finish(trouble)
    assert way.said == [] and not (way.home / APP).exists() and (way.home / ".timbrescope" / "events.log").exists()


def settings_in(home: Path) -> Path:
    folder = home / ".timbrescope"
    folder.mkdir(exist_ok=True)
    (folder / "prefs.json").write_text("{}")
    return folder


def test_what_the_question_said_would_stay_stays(way):
    """A folder listed as staying, for a file in it that isn't the app's: it stays, though the file goes before the answer."""
    folder = settings_in(way.home)
    (folder / "my notes.txt").write_text("mine")
    way.answer, real = False, way.ask

    def meanwhile(words):
        answer = real(words)
        (folder / "my notes.txt").unlink()
        return answer
    way.ask = meanwhile
    way.chosen()
    assert way.told == [] and f"{folder}: it contains files" in way.asked[0][1].split("These stay:")[1]
    way.finish()
    assert not (way.home / APP).exists() and (folder / "prefs.json").exists()
    (title, text), = way.said
    assert title == "Timbrescope was uninstalled, but some items were not moved"
    assert f"{folder}: it was listed as staying" in text and "in the Finder" not in text


def test_another_settings_folder_than_the_one_there_at_the_answer_stays(way):
    folder = settings_in(way.home)
    way.answer = False
    way.chosen()
    assert way.told == [] and way.keep is False
    folder.rename(way.home / "elsewhere")                            # during the shutdown: another folder in its place
    folder.mkdir()
    (folder / "events.log").write_text("another's")
    way.finish()
    assert not (way.home / APP).exists() and (folder / "events.log").exists()
    text = way.said[0][1]
    assert f"{folder}: it was replaced after you chose Uninstall" in text and "in the Finder" not in text


def test_a_settings_folder_made_after_the_answer_stays(way):
    folder = settings_in(way.home)
    folder.rename(way.home / "elsewhere")
    way.answer = False
    way.chosen()
    folder.mkdir(exist_ok=True)
    # (the running app may have made it again by itself, before the answer)
    way.answered = way.answered._replace(targets=[t for t in way.answered.targets if t.path != folder])
    way.finish()
    assert folder.is_dir() and f"{folder}: it was created after you chose Uninstall" in way.said[0][1]


@pytest.mark.parametrize("keep", [False, True])
def test_what_macos_writes_for_the_window_while_the_app_closes_goes_too(way, keep):
    """macOS puts a new preferences file in the old one's place, and makes the folder of the window's state, as an app closes:
    those listed go all the same, and there is no last alert. With the settings kept, only the temporary files were listed."""
    cache, web, cookies, state, prefs = (way.home / p for p in (PINNED[0], PINNED[2], PINNED[4], PINNED[5], PINNED[6]))
    for p in (web, prefs.parent, cookies.parent):
        p.mkdir(parents=True, exist_ok=True)
    prefs.write_text("old")
    way.answer = keep
    way.chosen()
    assert way.told == [] and way.keep is keep
    new = prefs.with_name("new")                                     # (as macOS does it: written beside it, then put in its place)
    new.write_text("new")
    os.replace(new, prefs)
    web.rename(way.home / "elsewhere")
    for p in (web, cache, state):
        p.mkdir(parents=True)
    cookies.write_text("x")
    way.finish()
    assert way.said == [] and not (way.home / APP).exists() and not cache.exists()
    assert [p.exists() for p in (web, cookies, state, prefs)] == [keep] * 4


def test_a_link_put_in_a_window_file_s_place_while_the_app_closes_moves_nothing(way, tmp_path):
    prefs = way.home / PINNED[6]
    prefs.parent.mkdir(parents=True)
    prefs.write_text("old")
    way.answer = False
    way.chosen()
    (tmp_path / "mine").write_text("mine")
    prefs.unlink()
    prefs.symlink_to(tmp_path / "mine")
    way.finish()
    assert way.said[0][0] == "Timbrescope was not uninstalled" and "is a symbolic link" in way.said[0][1]
    assert (way.home / APP).exists() and prefs.is_symlink()


def test_a_folder_that_held_another_s_file_when_the_person_answered_stays(way):
    folder = settings_in(way.home)
    real = way.ask

    def meanwhile(words):
        real(words)
        (folder / "my notes.txt").write_text("mine")                 # (put there while the question is up, gone before the end)
        return False
    way.ask = meanwhile
    way.chosen()
    (folder / "my notes.txt").unlink()
    way.finish()
    assert folder.is_dir() and f"{folder}: when you chose Uninstall, it contained files that Timbrescope did not create" in way.said[0][1]


def test_nothing_goes_that_the_question_did_not_name(way):
    folder = settings_in(way.home)
    way.ask = lambda words: False                                    # an answer to a question that was never put into words
    way.chosen()
    way.finish()
    assert way.said[0][0] == "Timbrescope was not uninstalled" and (way.home / APP).exists() and folder.exists()


def test_what_starts_while_the_question_is_up_stops_it(way):
    way.answer = True
    real = way.ask

    def meanwhile(words):
        way.ctl.run("thd")
        return real(words)
    way.ask = meanwhile
    way.chosen()
    (title, text), = way.told
    assert title == "Timbrescope can’t be uninstalled now" and "A measurement is running" in text and text.endswith("Nothing was moved.")
    assert way.keep is None and not way.srv.held and not way.srv.quit_event.is_set() and (way.home / APP).exists()


def test_another_timbrescope_on_this_mac(way, monkeypatch):
    way.another = lambda: {"pid": 77, "port": 8499}
    way.chosen()
    assert "Another copy of Timbrescope is running on this Mac (pid 77, port 8499)" in way.told[0][1] and "Quit it" in way.told[0][1] and way.asked == []
    # one that came up between the answer and the end: nothing is moved either
    way.keep = True
    way.finish()
    assert way.said[0][0] == "Timbrescope was not uninstalled" and "Another copy of Timbrescope" in way.said[0][1] and (way.home / APP).exists()
    # a program of the same app that is not this process's own
    way.another = lambda: None
    monkeypatch.setattr(UN, "_other_programs", lambda bundle, mine_too: [4711])
    way.chosen()
    assert "pid 4711" in way.told[1][1]


def test_another_timbrescope_is_found_as_a_start_finds_one(tmp_path, served, monkeypatch):
    c, srv = served
    api = tmp_path / "api.json"
    api.write_text(json.dumps({"url": srv.url, "token": srv.token, "pid": 5}))
    monkeypatch.setattr(MAIN.Path, "home", lambda: tmp_path)         # (a home of its own: the usual port is not looked at)
    assert MAIN._another_instance(api, srv.port, srv.port) is None   # its own
    assert MAIN._another_instance(api, 1, 0)["port"] == srv.port     # another, by the API file
    assert MAIN._another_instance(tmp_path / "none", 1, srv.port)["port"] == srv.port      # and by its port
    assert MAIN._another_instance(tmp_path / "none", 1, 0) is None


def test_programs_of_the_app_are_found_among_the_processes(tmp_path):
    app = make_app(tmp_path.resolve())
    prog = app / "Contents" / "MacOS" / "Timbrescope"
    prog.write_text("#!/bin/sh\nsleep 60\n")
    prog.chmod(0o755)
    p = subprocess.Popen(["sleep", "60"])
    q = subprocess.Popen(["exec -a '%s' sleep 60" % prog], shell=True, executable="/bin/bash")
    try:
        time.sleep(0.5)
        assert UN._other_programs(app, mine_too=True) == [q.pid] and UN._other_programs(app, mine_too=False) == []
    finally:
        for x in (p, q):
            x.kill()
            x.wait()


@pytest.mark.parametrize("trouble", [["a measurement was still running after 10 s"], ["RuntimeError: x"]])
def test_a_shutdown_that_failed_moves_nothing(way, trouble):
    way.keep = False
    way.finish(trouble)
    title, text = way.said[0]
    assert title == "Timbrescope was not uninstalled" and trouble[0] in text and text.endswith("Nothing was moved.") and (way.home / APP).exists()


def test_the_shutdown_says_what_did_not_end(ctl, monkeypatch):
    class Srv:
        def stop(self):
            pass
    monkeypatch.setattr(ctl, "SHUTDOWN_WAIT_S", 0.1)
    ctl.reports_writing += 1
    try:
        assert MAIN._shut_down(ctl, Srv(), "test", 0) == ["a report or an export was still being written"]
    finally:
        ctl.reports_writing -= 1

    class Broken:
        def stopping(self, cause):
            pass

        def stopped(self, code):
            pass

        def shutdown(self):
            raise RuntimeError("stuck")
    broken = Broken()
    assert MAIN._shut_down(broken, Srv(), "test", 0) == ["RuntimeError: stuck"]
    assert MAIN._shut_down(broken, Srv(), "test", 0, answering=True) == ["it had already been shut down"]          # (a logout came first: nothing is moved)


def test_a_stream_that_did_not_stop_and_a_project_not_saved_stop_it(way, monkeypatch):
    """Both are logged at most, and the app shuts down all the same; but it isn't moved to the Trash after them."""
    ctl = way.ctl
    settings_in(way.home)
    way.answer = False
    way.chosen()

    def stuck():
        raise TransferError("The analyzer's stream has not stopped.")

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    ctl._log("app", "a line not saved yet")
    monkeypatch.setattr(ctl.qa, "close", stuck)
    monkeypatch.setattr(ctl.session, "save", full)
    trouble = MAIN._shut_down(ctl, way.srv, "test", 0, answering=True)
    assert trouble == ["the connection to the analyzer did not close", "the project could not be saved (No space left on device)"]
    assert ctl.qa is None and ctl.session is None                    # (shut down as ever)
    way.finish(trouble)
    assert way.said[0][0] == "Timbrescope was not uninstalled" and "No space left on device" in way.said[0][1] and (way.home / APP).exists()


def test_any_error_of_the_analyzer_s_close_stops_it(way, monkeypatch):
    def broken():
        raise RuntimeError("LIBUSB_ERROR_OTHER [-99]")
    ctl = way.ctl
    monkeypatch.setattr(ctl.qa, "close", broken)
    logged = []
    monkeypatch.setattr(ctl, "_log", lambda kind, text, *a, real=ctl._log, **k: logged.append(text) or real(kind, text, *a, **k))
    trouble = MAIN._shut_down(ctl, way.srv, "test", 0, answering=True)
    assert trouble == ["the connection to the analyzer did not close (LIBUSB_ERROR_OTHER [-99])"] and ctl.qa is None
    assert "The connection to the analyzer did not close (LIBUSB_ERROR_OTHER [-99])" in logged


RUN = """import builtins, json, sys
from pathlib import Path
import app.__main__ as M, app.controller as C, app.uninstall as U, app.menus
prog, mode, log = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
M.installed_app = lambda: True
U._started = U.started(prog)
M._on_main = lambda f: f()
said = []
M._alert = lambda title, text: said.append([title, text])
def window(srv, smoke, timeout, merged, shard, uninstalling):
    srv.ctl.new_project('Mine', {'dut': 'none'})
    uninstalling.ask = lambda words: bool(words(mode == 'keep')) and mode == 'keep'
    uninstalling.tell = lambda *a: said.append(['TOLD', *a])
    uninstalling.chosen()
    return 0
M._window = window
move = U.os.rename
class Late:                                         # once the app is in the Trash nothing more can be loaded from it
    def find_spec(self, name, path=None, target=None):
        raise AssertionError('loaded after the move: ' + name)
def rename(a, b):
    move(a, b)
    if not isinstance(sys.meta_path[0], Late):
        sys.meta_path.insert(0, Late())
U.os.rename = rename
if mode == 'headless':
    U.Uninstalling = lambda *a, **k: said.append(['MADE'])
    M._headless = lambda srv: 0
code = M.main(['--demo', '--no-connect', '--port', '0'] + (['--headless'] if mode == 'headless' else []))
sys.meta_path[:] = [x for x in sys.meta_path if not isinstance(x, Late)]
log.write_text(json.dumps(said))
sys.exit(code)"""


def run_it(tmp_path, mode, break_it=None):
    home, trash, log = (tmp_path / "home").resolve(), tmp_path / "Trash", tmp_path / "said.json"
    app = make_app(home / "Applications")
    if break_it:
        break_it(home)
    env = {**os.environ, "HOME": str(home), "TIMBRESCOPE_TRASH": str(trash), "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}
    env.pop("PYTEST_CURRENT_TEST", None)
    r = subprocess.run([sys.executable, "-c", RUN, str(app / "Contents" / "MacOS" / "Timbrescope"), mode, str(log)], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return home, trash, app, json.loads(log.read_text()), r.stdout


@pytest.mark.parametrize("mode", ["keep", "all"])
def test_the_app_shuts_down_moves_itself_first_and_writes_nothing_after(tmp_path, mode):
    """The whole way in a process of its own: the start, the answer, the shutdown with its last lines in the log, then the move,
    after which nothing is loaded from the app any more."""
    home, trash, app, said, out = run_it(tmp_path, mode)
    assert said == [] and f"Uninstalled. Moved to the Trash: {app}" in out, out
    assert not app.exists() and (trash / "Timbrescope.app").is_dir()
    settings = (home if mode == "keep" else trash) / ".timbrescope"
    assert "Stopped (exit 0)" in (settings / "events.log").read_text(encoding="utf-8") and (home / ".timbrescope").exists() is (mode == "keep")
    assert (home / "Documents" / "Timbrescope" / "Mine.qa403" / "project.json").is_file()


def test_what_speaks_against_it_is_told_and_the_app_goes_on(tmp_path):
    home, trash, app, said, out = run_it(tmp_path, "all", lambda home: (home / "Applications" / "project.json").write_text("{}"))
    assert said[0][:2] == ["TOLD", "Timbrescope can’t be uninstalled now"] and "it is inside a project, " in said[0][2] and app.exists() and not trash.exists()


def test_without_a_window_there_is_no_such_command(tmp_path):
    home, trash, app, said, out = run_it(tmp_path, "headless")
    assert said == [] and app.exists() and not trash.exists()


# ---- the alert ------------------------------------------------------------------------------------------------------

ALERT = """import json
import AppKit
AppKit.NSApplication.sharedApplication().setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
from app import uninstall as U
words = lambda keep: 'KEPT' if keep else 'ALL'
alert, switch, target = U.make_alert(words)
out = {'title': str(alert.messageText()), 'buttons': [str(b.title()) for b in alert.buttons()], 'keys': [str(b.keyEquivalent()) for b in alert.buttons()],
       'switch': [str(switch.title()), int(switch.state()), str(alert.informativeText())]}
switch.setState_(0); switch.sendAction_to_(switch.action(), switch.target()); out['off'] = str(alert.informativeText())
print(json.dumps(out))"""


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's own alert")
def test_the_alert_is_macos_s_with_cancel_as_the_button_return_presses():
    pytest.importorskip("AppKit")
    r = subprocess.run([sys.executable, "-c", ALERT], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"title": "Uninstall Timbrescope?", "buttons": ["Uninstall", "Cancel"], "keys": ["", "\r"],
                                    "switch": ["Keep my settings", 1, "KEPT"], "off": "ALL"}


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's own alert")
def test_the_answer_is_read_from_the_button_and_the_switch(monkeypatch):
    AppKit = pytest.importorskip("AppKit")

    class Switch:
        on = 1

        def state(self):
            return self.on

    class Alert:
        answer = AppKit.NSAlertSecondButtonReturn

        def buttons(self):
            return [None, None]

        def runModal(self):
            return self.answer
    alert, switch = Alert(), Switch()
    monkeypatch.setattr(UN, "make_alert", lambda words: (alert, switch, Switch()))
    monkeypatch.setattr(AppKit, "NSApp", type("A", (), {"activateIgnoringOtherApps_": lambda self, on: None})())
    assert UN.ask(str) is None
    alert.answer = AppKit.NSAlertFirstButtonReturn
    assert UN.ask(str) is True
    switch.on = 0
    assert UN.ask(str) is False
