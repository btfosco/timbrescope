"""What deleting, importing and opening a project may touch (0.56.0): Delete moves only a real project, the one that was
shown, and nothing with another project in it; a .zip is checked before it is a project of the projects folder; no name
read from a project's own files leads outside its folder.

Demo mode only. Everything is in the test's own folder, the "outside" among it; no test reaches this computer's Trash."""
import fcntl
import json
import os
import zipfile
from pathlib import Path

import pytest

from app import store as SR
from app.controller import ApiError, Controller
from app.store import Store


@pytest.fixture(autouse=True)
def _no_real_trash(monkeypatch):
    monkeypatch.setattr(SR, "_system_trash", lambda p: pytest.fail(f"the computer's own Trash was asked for {p}"))


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "Timbrescope", config_dir=tmp_path / "c", trash=tmp_path / "Trash"), demo=True, fake_realtime=False)
    yield c
    c.shutdown()


def made(ctl, *names, folder=None):
    out = {}
    for n in names:
        ctl.new_project(n, path={"mode": "Balanced"}, folder=str(folder) if folder else None)
        out[n] = ctl.session.path
    ctl.close_project()
    return out


def known(ctl, path):
    return next((p for p in ctl.projects()["known"] if p["path"] == str(path)), None)


def ask(ctl, *paths):
    """What the window sends for these: each project's path, name and identity, as the list gave them."""
    got = [known(ctl, p) for p in paths]
    return [{"path": str(p), "confirm": e["name"], "who": e.get("who")} for p, e in zip(paths, got)]


def codes(r):
    return [(f["name"], f["code"]) for f in r["failed"]]


# -- deleting ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,holds", (("project.json", '{"name": "web", "targets": {}}'), ("project.json", "{}"), ("project.json", "[1]"), ("project.json", "not json"),
                                        ("project.json", '{"version": "2.0.1", "settings": {"x": 1}}'), ("session.json", '{"user": 1}'), ("project.json", '{"version": 99, "settings": {"session": {}}}')))
def test_a_folder_with_a_file_named_like_a_projects_is_never_deleted(ctl, tmp_path, name, holds):
    at = ctl.store.root / "Web site"
    at.mkdir()
    (at / name).write_text(holds)
    (at / "work.txt").write_text("mine")
    seen = known(ctl, at)                                                       # (the list is never lost for such a file)
    r = ctl.delete_projects([{"path": str(at), "confirm": seen["name"] if seen else "Web site"}])
    assert r["deleted"] == [] and len(r["failed"]) == 1 and (at / "work.txt").read_text() == "mine"
    assert not (tmp_path / "Trash").exists() or not list((tmp_path / "Trash").iterdir())
    # a file of something else is not listed as a project; one that can't be read, or of a newer version, is, saying so
    assert (seen is not None and bool(seen["error"])) if holds == "not json" or '"version": 99' in holds else seen is None


def test_a_link_to_a_project_is_not_deleted(ctl, tmp_path):
    real = made(ctl, "Real", folder=tmp_path / "elsewhere")["Real"]
    link = ctl.store.root / "Link.qa403"
    link.symlink_to(real, target_is_directory=True)
    ctl.store._write("recent", [])
    r = ctl.delete_projects(ask(ctl, link))
    assert r["deleted"] == [] and codes(r) == [("Real", "not_a_project")] and "a link to a folder" in r["failed"][0]["say"]
    assert link.is_symlink() and (real / "project.json").is_file()
    with pytest.raises(OSError):
        SR.to_trash(link, tmp_path / "Trash")
    assert link.is_symlink()


def test_a_project_with_another_inside_it_is_not_deleted(ctl, tmp_path):
    a = made(ctl, "Outer")["Outer"]
    b = made(ctl, "Inner", folder=a / "reports" / "old")["Inner"]
    for open_ in (True, False):
        if open_:
            ctl.open_project(str(b))
        r = ctl.delete_projects(ask(ctl, a))
        assert r["deleted"] == [] and codes(r) == [("Outer", "holds_a_project")] and a.is_dir() and b.is_dir()
        if open_:
            assert ctl.session.path == b
            ctl.close_project()
    # the open one is never taken along, though its project file is gone; nor is a folder that can't be looked into
    ctl.open_project(str(b))
    (b / "project.json").rename(tmp_path / "aside.json")
    r = ctl.delete_projects(ask(ctl, a))
    assert codes(r) == [("Outer", "holds_a_project")] and "the open project, Inner" in r["failed"][0]["say"] and b.is_dir()
    (tmp_path / "aside.json").rename(b / "project.json")
    ctl.close_project()
    (a / "reports").chmod(0)
    try:
        assert codes(ctl.delete_projects(ask(ctl, a))) == [("Outer", "not_deleted")] and a.is_dir()
    finally:
        (a / "reports").chmod(0o755)
    # the open project's own Delete the same, before it is closed
    ctl.open_project(str(a))
    with pytest.raises(ApiError) as e:
        ctl.delete_project("Outer")
    assert (e.value.status, e.value.code) == (409, "holds_a_project") and ctl.session.path == a and b.is_dir()
    ctl.close_project()
    SR.shutil.rmtree(b)
    assert ctl.delete_projects(ask(ctl, a))["deleted"] == [str(a)] and (tmp_path / "Trash" / "Outer.qa403" / "project.json").is_file()


def test_the_project_is_held_from_the_check_until_it_is_moved(ctl, tmp_path, monkeypatch):
    """Another process can't open it between the two: the lock that says a project is in use is this program's until then."""
    at = made(ctl, "One", "Two")
    move, tried = SR.to_trash, []

    def moving(path, folder=None):
        fd = os.open(Path(path) / SR.IN_USE_FILE, os.O_RDWR | os.O_CREAT)     # (as another process opening it would)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            tried.append("opened")
        except OSError:
            tried.append("refused")
        finally:
            os.close(fd)
        move(path, folder)
    monkeypatch.setattr(SR, "to_trash", moving)
    assert ctl.delete_projects(ask(ctl, at["One"]))["deleted"] == [str(at["One"])] and tried == ["refused"]
    ctl.open_project(str(at["Two"]))
    ctl.delete_project("Two")
    assert tried == ["refused", "refused"] and not [k for k in SR._HELD if str(ctl.store.root.resolve()) in k]      # (let go of)
    # held by another process at the check: named, and nothing moved
    three = made(ctl, "Three")["Three"]
    fd = os.open(three / SR.IN_USE_FILE, os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        r = ctl.delete_projects(ask(ctl, three))
    finally:
        os.close(fd)
    assert codes(r) == [("Three", "project_in_use")] and three.is_dir() and len(tried) == 2


def test_a_project_moved_away_while_it_was_being_opened_is_not_open(ctl, monkeypatch):
    """The other side of it: a process that read the project just before it was moved finds it gone, and opens nothing."""
    at = made(ctl, "One")["One"]
    hold = SR.Session.hold

    def late(self):
        SR.shutil.rmtree(at, ignore_errors=True)
        return hold(self)
    monkeypatch.setattr(SR.Session, "hold", late)
    with pytest.raises(KeyError):
        ctl.store.open_project(at)


def test_a_project_replaced_by_another_of_its_name_is_not_deleted(ctl, tmp_path):
    at = made(ctl, "Amp", "Buffer")
    shown = ask(ctl, at["Amp"], at["Buffer"])
    assert all(isinstance(p["who"], str) and p["who"] for p in shown) and shown[0]["who"] != shown[1]["who"]
    ctl.open_project(str(at["Buffer"]))                                          # (opened, changed and closed: the same project)
    ctl.patch_settings({"thd": {"freq": 440.0}})
    ctl.close_project()
    at["Amp"].rename(tmp_path / "put aside")
    assert made(ctl, "Amp")["Amp"] == at["Amp"]
    r = ctl.delete_projects(shown)
    assert r["deleted"] == [str(at["Buffer"])] and codes(r) == [("Amp", "project_changed")] and "another project" in r["failed"][0]["say"]
    assert (at["Amp"] / "project.json").is_file()
    for bad in (5, [1], True):
        with pytest.raises(ApiError) as e:
            ctl.delete_projects([dict(shown[0], who=bad)])
        assert e.value.code == "bad_request"
    assert ctl.delete_projects([{"path": str(at["Amp"]), "confirm": "Amp"}])["deleted"] == [str(at["Amp"])]      # a script that sends no identity


def test_one_that_was_moved_is_reported_moved_though_the_list_could_not_be_written(ctl, tmp_path, monkeypatch):
    at = made(ctl, "One", "Two")
    monkeypatch.setattr(ctl.store, "_write", lambda *a: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    r = ctl.delete_projects(ask(ctl, at["One"]))
    assert r == {"deleted": [str(at["One"])], "failed": []} and (tmp_path / "Trash" / "One.qa403").is_dir()
    assert known(ctl, at["One"]) is None                                        # (not listed: its folder is gone)
    monkeypatch.undo()
    monkeypatch.setattr(SR, "_system_trash", lambda p: pytest.fail("the computer's own Trash"))
    ctl.open_project(str(at["Two"]))
    monkeypatch.setattr(ctl.store, "forget", lambda p: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    assert ctl.delete_project("Two") == {"deleted": str(at["Two"])}


def test_the_trashs_part_never_writes_over_a_broken_link(tmp_path):
    trash = tmp_path / "Trash"
    trash.mkdir()
    (trash / "P.qa403").symlink_to(tmp_path / "gone")
    (tmp_path / "P.qa403").mkdir()
    SR.to_trash(tmp_path / "P.qa403", trash)
    assert (trash / "P 2.qa403").is_dir() and (trash / "P.qa403").is_symlink()


# -- a .zip ------------------------------------------------------------------------------------------------------------------------

def archive(tmp_path, files):
    f = tmp_path / "in.zip"
    with zipfile.ZipFile(f, "w") as z:
        for n, data in files.items():
            z.writestr(n, data if isinstance(data, str) else json.dumps(data))
    return f


GOOD = {"version": 1, "settings": {"session": {"name": "It"}}, "runs": [], "log": []}


@pytest.mark.parametrize("files", (
    {"project.json": GOOD}, {"./project.json": GOOD}, {"../project.json": GOOD}, {"A.qa403/project.json": dict(GOOD, version=2)},
    {"A.qa403/project.json": "not json"}, {"A.qa403/project.json": {}}, {"A.qa403/deep/project.json": GOOD}, {"A.qa403/project.json": GOOD, "B/x": "1"},
    {"A.qa403/project.json": GOOD, "A.qa403/x": "1", "A.qa403/x/y": "2"}, {"A.qa403/project.json": dict(GOOD, trash=[{"id": "../../x"}])}),
    ids=("at the top", "./", "../", "newer", "unreadable", "empty", "too deep", "two folders", "a file and a folder", "a path for an id"))
def test_an_archive_that_is_no_project_leaves_nothing_behind(ctl, tmp_path, files):
    f = archive(tmp_path, files)
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    for folder in (None, str(tmp_path / "other" / "place")):
        with pytest.raises(ApiError) as e:
            ctl.import_project(str(f), folder)
        assert (e.value.status, e.value.code) == (400, "bad_archive") and ".import" not in e.value.message, e.value.message
        assert sorted(str(p) for p in tmp_path.rglob("*")) == before and ctl.session is None


def test_a_file_that_is_no_zip_and_an_archive_whose_project_does_not_open_leave_nothing(ctl, tmp_path, monkeypatch):
    (tmp_path / "in.zip").write_text("no zip")
    with pytest.raises(ApiError) as e:
        ctl.import_project(str(tmp_path / "in.zip"))
    assert (e.value.status, e.value.code) == (400, "bad_archive")
    f = archive(tmp_path, {"A.qa403/project.json": GOOD})
    monkeypatch.setattr(ctl, "open_project", lambda p: (_ for _ in ()).throw(ApiError(409, "session_unreadable", "no")))
    with pytest.raises(ApiError) as e:
        ctl.import_project(str(f))
    assert e.value.code == "session_unreadable" and list(ctl.store.root.iterdir()) == []


def test_an_archive_that_is_a_project_is_moved_into_place_whole(ctl, tmp_path):
    f = archive(tmp_path, {"A.qa403/project.json": GOOD, "A.qa403/reports/x.txt": "r"})
    for want in ("A.qa403", "A (2).qa403"):
        ctl.import_project(str(f))
        assert ctl.session.path == ctl.store.root / want and (ctl.session.path / "reports" / "x.txt").read_text() == "r"
    assert sorted(p.name for p in ctl.store.root.iterdir()) == ["A (2).qa403", "A.qa403"]


# -- the names in a project's own files ----------------------------------------------------------------------------------------------

def outside(tmp_path):
    d = tmp_path / "outside"
    d.mkdir()
    for n in ("mine.json", "mine.npz"):
        (d / n).write_text("mine")
    return d


@pytest.mark.parametrize("where", ("trash", "runs", "references"))
@pytest.mark.parametrize("how", ("absolute", "up", "odd"))
def test_a_project_that_names_a_file_elsewhere_is_not_opened(ctl, tmp_path, where, how):
    at, out = made(ctl, "P")["P"], outside(tmp_path)
    rid = {"absolute": str(out / "mine"), "up": "../../../outside/mine", "odd": 5}[how]
    f = at / "project.json"
    d = json.loads(f.read_text())
    d[where] = [{"id": rid, "meas": "thd"}]
    f.write_text(json.dumps(d))
    with pytest.raises(ApiError) as e:
        ctl.open_project(str(at))
    assert (e.value.status, e.value.code) == (409, "session_unreadable") and ctl.session is None
    assert [p.read_text() for p in sorted(out.iterdir())] == ["mine", "mine"]


@pytest.mark.parametrize("how", ("absolute", "up"))
def test_no_move_or_delete_of_a_run_reaches_outside_the_project(ctl, tmp_path, how):
    """The same with the index changed after it was opened, or the folder itself led elsewhere."""
    at, out = made(ctl, "P")["P"], outside(tmp_path)
    ctl.open_project(str(at))
    s, rid = ctl.session, {"absolute": str(out / "mine"), "up": "../../../outside/mine"}[how]
    s.data["trash"] = [{"id": rid, "meas": "thd"}]
    s.data["runs"] = [{"id": rid, "meas": "thd"}]
    s.data["references"] = [{"id": rid}]
    for do in (s.empty_trash, lambda: s.restore_run(rid), lambda: s.delete_run(rid), lambda: s.delete_reference(rid), lambda: s.raw(rid),
               lambda: s.run_record(rid), lambda: s.reference(rid), lambda: s.update_run(rid, note="x")):
        with pytest.raises((KeyError, ValueError, OSError)):
            do()
    assert [p.read_text() for p in sorted(out.iterdir())] == ["mine", "mine"] and sorted(p.name for p in out.iterdir()) == ["mine.json", "mine.npz"]


def test_a_trash_folder_that_is_a_link_elsewhere_is_not_emptied(ctl, tmp_path):
    at, out = made(ctl, "P")["P"], outside(tmp_path)
    (out / "r0001.json").write_text("mine")
    (at / "trash").symlink_to(out, target_is_directory=True)
    f = at / "project.json"
    d = json.loads(f.read_text())
    d["trash"] = [{"id": "r0001", "meas": "thd", "summary": ""}]
    f.write_text(json.dumps(d))
    ctl.open_project(str(at))
    with pytest.raises(ApiError) as e:
        ctl.empty_trash()
    assert e.value.status in (400, 409, 500) and (out / "r0001.json").read_text() == "mine" and [r["id"] for r in ctl.session.trash] == ["r0001"]
