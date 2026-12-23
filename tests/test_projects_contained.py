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
                                        ("project.json", '{"version": "2.0.1", "settings": {"x": 1}}'), ("session.json", '{"user": 1}'), ("project.json", '{"version": 99, "settings": {"session": {}}}'),
                                        ("project.json", '{"version": 99, "created": "2030-01-01T00:00:00", "settings": {}, "runs": [], "log": []}')))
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
    assert (seen is not None and bool(seen["error"])) if holds == "not json" or '"version": 99, "created"' in holds else seen is None


def test_a_link_to_a_project_is_not_deleted(ctl, tmp_path):
    real = made(ctl, "Real", folder=tmp_path / "elsewhere")["Real"]
    link = ctl.store.root / "Link.qa403"
    link.symlink_to(real, target_is_directory=True)
    ctl.store._write("recent", [])
    r = ctl.delete_projects(ask(ctl, link))
    assert r["deleted"] == [] and codes(r) == [("Real", "not_a_project")] and "a link to another folder" in r["failed"][0]["say"]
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


@pytest.mark.parametrize("name", ("Web site", "Web site.qa403"))
def test_a_folder_that_holds_a_link_to_a_project_file_is_not_deleted(ctl, tmp_path, name):
    """Its project file is another project's, read through a link: the folder is not one of the app's projects, listed or open."""
    real = made(ctl, "Real", folder=tmp_path / "elsewhere")["Real"]
    ctl.store._write("recent", [])
    at = ctl.store.root / name
    at.mkdir()
    (at / "work.txt").write_text("mine")
    (at / "project.json").symlink_to(real / "project.json")
    r = ctl.delete_projects(ask(ctl, at))
    assert r["deleted"] == [] and codes(r) == [("Real", "not_a_project")] and "project file is a link" in r["failed"][0]["say"]
    assert sorted(x.name for x in at.iterdir()) == ["project.json", "work.txt"]                     # (nothing put there either)
    with pytest.raises(SR.NotDeletable), ctl.store.held_to_delete(at):
        pass
    ctl.open_project(str(at))
    with pytest.raises(ApiError) as e:
        ctl.delete_project("Real")
    assert (e.value.status, e.value.code) == (409, "not_a_project") and ctl.session.path == at and (at / "work.txt").is_file()
    ctl.close_project()
    # nor is it a project that keeps the folder round it from being deleted: the project it shows is elsewhere
    outer = made(ctl, "Outer")["Outer"]
    (outer / name).mkdir()
    (outer / name / "project.json").symlink_to(real / "project.json")
    assert ctl.delete_projects(ask(ctl, outer))["deleted"] == [str(outer)] and (real / "project.json").is_file()


def test_a_project_inside_is_found_as_opening_finds_it(ctl, tmp_path):
    """Its file's name in other letters: the project of that folder on a volume that ignores case, no project on one that doesn't."""
    a = made(ctl, "Outer")["Outer"]
    b = made(ctl, "Inner", folder=a / "old")["Inner"]
    (b / "project.json").rename(b / "aside")
    (b / "aside").rename(b / "Project.json")
    try:
        opens = SR.read_project(b).name == "Inner"
    except SR.SessionUnreadable:
        opens = False
    r = ctl.delete_projects(ask(ctl, a))
    assert codes(r) == ([("Outer", "holds_a_project")] if opens else []) and a.is_dir() is b.is_dir() is opens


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
    assert r["deleted"] == [str(at["Buffer"])] and codes(r) == [("Amp", "project_changed")] and "contains a different project" in r["failed"][0]["say"]
    assert (at["Amp"] / "project.json").is_file()
    for bad in (5, [1], True):
        with pytest.raises(ApiError) as e:
            ctl.delete_projects([dict(shown[0], who=bad)])
        assert e.value.code == "bad_request"
    assert ctl.delete_projects([{"path": str(at["Amp"]), "confirm": "Amp"}])["deleted"] == [str(at["Amp"])]      # a script that sends no identity


def test_a_project_listed_as_unreadable_is_not_deleted_once_another_is_there(ctl, tmp_path):
    """The list gave it no identity (`who` null): sent back so, it matches no project. A request without the key is a script's."""
    at = made(ctl, "Amp")["Amp"]
    whole = (at / "project.json").read_text()
    (at / "project.json").write_text("not json")
    shown = ask(ctl, at)
    assert shown == [{"path": str(at), "confirm": "Amp", "who": None}]
    assert codes(ctl.delete_projects(shown)) == [("Amp", "not_a_project")]                           # (still unreadable)
    (at / "project.json").write_text(whole)
    assert codes(ctl.delete_projects(shown)) == [("Amp", "project_changed")] and (at / "project.json").is_file()
    assert ctl.delete_projects([{"path": str(at), "confirm": "Amp"}])["deleted"] == [str(at)]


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
    {"A.qa403/project.json": "not json"}, {"A.qa403/project.json": [1]}, {"A.qa403/deep/project.json": GOOD}, {"A.qa403/project.json": GOOD, "B/x": "1"},
    {"A.qa403/project.json": GOOD, "A.qa403/x": "1", "A.qa403/x/y": "2"}, {"A.qa403/project.json": dict(GOOD, trash=[{"id": "../../x"}])}),
    ids=("at the top", "./", "../", "newer", "unreadable", "a list", "too deep", "two folders", "a file and a folder", "a path for an id"))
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


RUN = {"id": "r0001", "meas": "thd", "created": "2026-11-10T09:23:27", "summary": "x", "verdict": None}
DAMAGED = {"a run without its measurement": {"runs": [{"id": "r0001"}]}, "a measurement that is no name": {"runs": [dict(RUN, meas=["thd"])]},
           "one of several": {"runs": [RUN, {"id": "r0002"}]}, "runs null": {"runs": None}, "runs an object": {"runs": {}}, "log null": {"log": None},
           "log an object": {"log": {}}, "log count a word": {"logCount": "x"}, "log count null": {"logCount": None}, "trash null": {"trash": None},
           "simulations null": {"references": None}, "sequence runs a number": {"recipeRuns": 5}, "sequence runs an object": {"recipeRuns": {"a": 1}},
           "settings a number": {"settings": 5}, "the project's own null": {"settings": {"session": None}}, "version a word": {"version": "x"}, "version null": {"version": None}}


@pytest.fixture
def confirmed(ctl):
    """An open project with the hookup confirmed and something saved in it."""
    ctl.connect()
    ctl.new_project("Here", {"dut": "none"}, path={"mode": "Balanced"})
    ctl.patch_settings({"thd": {"freq": 440.0}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    return ctl


def as_before(ctl, here):
    """The project that was open is open, with its settings, and the window can draw it."""
    st = ctl.state()
    return ctl.session is not None and ctl.session.path == here and st["project"]["name"] == "Here" and st["settings"]["thd"]["freq"] == 440.0


@pytest.mark.parametrize("what", DAMAGED)
def test_a_damaged_project_is_refused_before_anything_changes(confirmed, tmp_path, what):
    ctl, here = confirmed, confirmed.session.path
    data = dict(GOOD, **DAMAGED[what])
    f = archive(tmp_path, {"A.qa403/project.json": data})
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    with pytest.raises(ApiError) as e:
        ctl.import_project(str(f))
    assert (e.value.status, e.value.code) == (400, "bad_archive") and sorted(str(p) for p in tmp_path.rglob("*")) == before
    at = tmp_path / "B.qa403"
    at.mkdir()
    (at / "project.json").write_text(json.dumps(data))
    with pytest.raises(ApiError) as e:
        ctl.open_project(str(at))
    assert (e.value.status, e.value.code) == (409, "session_unreadable")
    assert as_before(ctl, here) and ctl.hookup_info()["confirmed"] and [p.name for p in at.iterdir()] == ["project.json"]
    assert str(at) not in [r["path"] for r in ctl.store.recent()]


STEPS = ("_jobs_used", "_left_out", "_fresh_modes", "_analyzer_follows", "_save_log_now", "project_info")     # of putting a project in, first to last


@pytest.mark.parametrize("times", (1, 99), ids=("once", "each time"))
@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("way", ("a .zip", "a folder"))
def test_a_failure_while_a_project_is_put_in_leaves_none_half_in(confirmed, tmp_path, monkeypatch, way, step, times):
    """Whatever fails after the new project is there: it is not open, the hookup is asked for again, and an archive leaves nothing.
    (A folder is read only after the open project's log is saved: failing there, nothing has begun.)"""
    ctl, here = confirmed, confirmed.session.path
    f = archive(tmp_path, {"A.qa403/project.json": dict(GOOD, runs=[RUN], runCount=1)})
    other = tmp_path / "B.qa403"
    other.mkdir()
    (other / "project.json").write_text(json.dumps(GOOD))
    left, was = [times], getattr(ctl, step)

    def fails(*a, **k):
        if left[0]:
            left[0] -= 1
            raise RuntimeError("it failed there")
        return was(*a, **k)
    monkeypatch.setattr(ctl, step, fails)
    with pytest.raises(RuntimeError, match="it failed there"):
        ctl.import_project(str(f)) if way == "a .zip" else ctl.open_project(str(other))
    monkeypatch.setattr(ctl, step, was)
    assert ctl.session is None or as_before(ctl, here)
    st = ctl.state()
    begun = not (way == "a folder" and step == "_save_log_now")
    assert bool(st["hookup"]["confirmed"]) is not begun and (ctl.hookup is None) is begun and st["settings"]["thd"]["freq"] == 440.0
    assert [p.name for p in ctl.store.root.iterdir()] == ["Here.qa403"] and [r["name"] for r in ctl.store.recent() if r["exists"] is False] == []
    assert not [k for k in SR._HELD if "A.qa403" in k or "B.qa403" in k]                              # (let go of: another program may open it)
    ctl.open_project(str(here))
    assert as_before(ctl, here)
    assert ctl.import_project(str(f))["name"] == "It" and ctl.session.runs[0]["id"] == "r0001"


def test_what_took_the_imported_folders_place_is_not_removed(ctl, tmp_path, monkeypatch):
    f = archive(tmp_path, {"A.qa403/project.json": GOOD})

    def replaced(path):
        Path(path).rename(tmp_path / "moved away")
        Path(path).mkdir()
        (Path(path) / "work.txt").write_text("mine")
        raise RuntimeError("no")
    monkeypatch.setattr(ctl, "open_project", replaced)
    with pytest.raises(RuntimeError):
        ctl.import_project(str(f))
    assert (ctl.store.root / "A.qa403" / "work.txt").read_text() == "mine" and (tmp_path / "moved away" / "project.json").is_file()


# -- projects of every version -------------------------------------------------------------------------------------------------------

WRITTEN = {"version": 1, "created": "2026-11-10T09:23:27", "runs": [], "runCount": 0, "log": [], "logCount": 0}     # what every version wrote at the start


@pytest.mark.parametrize("name,holds", (("Old.qa403", {}), ("Old.qa403", {"settings": {}}), ("Old.qa403", {"settings": None}), ("Old.qa403", {"settings": {"thd": {"freq": 440.0}}}),
                                        ("2026-11-10_092327_old", WRITTEN), ("2026-11-10_092327_old", dict(WRITTEN, settings={"thd": {"freq": 440.0}}))))
def test_a_project_file_without_the_projects_own_settings_opens_with_the_defaults(ctl, tmp_path, name, holds):
    """As before 0.56.0: what the file doesn't hold is at its default. By path, from the list, and in an archive."""
    at = ctl.store.root / name
    at.mkdir()
    (at / "project.json").write_text(json.dumps(holds))
    entry = known(ctl, at)
    assert entry and entry["name"] == Path(name).stem and entry["who"] and "error" not in entry
    f = archive(tmp_path, {f"{name}/project.json": holds})
    ctl.open_project(entry["path"])
    assert ctl.session.path == at and ctl.state()["settings"]["session"]["dut"] == SR.ST.defaults()["session"]["dut"]
    assert ctl.settings["thd"]["freq"] == ((holds.get("settings") or {}).get("thd") or SR.ST.defaults()["thd"])["freq"]
    ctl.import_project(str(f))
    copy = ctl.session.path
    assert copy != at and known(ctl, copy)
    ctl.close_project()
    assert ctl.delete_projects(ask(ctl, at, copy)) == {"deleted": [str(at), str(copy)], "failed": []}


def test_another_programs_file_is_not_listed_nor_deleted_though_it_was_opened(ctl, tmp_path):
    at = ctl.store.root / "Web site"
    at.mkdir()
    (at / "project.json").write_text(json.dumps({"name": "x", "dependencies": {}}))
    assert known(ctl, at) is None and codes(ctl.delete_projects([{"path": str(at), "confirm": "x"}])) == [("Web site", "no_such_project")]
    ctl.open_project(str(at))                                                                         # (by its path: as before 0.56.0)
    ctl.patch_settings({"thd": {"freq": 440.0}})
    with pytest.raises(ApiError) as e:
        ctl.delete_project(ctl.session.name)
    assert (e.value.status, e.value.code) == (409, "not_a_project") and ctl.session.path == at
    ctl.close_project()
    assert known(ctl, at) is None and at.is_dir() and json.loads((at / "project.json").read_text())["dependencies"] == {}
    # nor does it keep a project round it from being deleted
    outer = made(ctl, "Outer")["Outer"]
    at.rename(outer / "Web site")
    assert ctl.delete_projects(ask(ctl, outer))["deleted"] == [str(outer)]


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
