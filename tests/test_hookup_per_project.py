"""A hookup confirmation counts only for the project its checks were read for (the owner, 23 December 2026: "4 B"). The key
that GET /hookup gives ends in a mark made at random each time a project comes to be open, or none is, so the key read in one
project confirms nothing in another whose wiring and checks are the same, whichever way the other came to be open, nor in the
same one opened again; and it says nothing of the project: no folder, no name, no serial number. Simulated analyzer only."""
import json
import os
import re
import shutil
import threading
from pathlib import Path

import pytest

from app import hookupdraw  # noqa: F401  (the drawing the answers carry)
from app import client as CLI
from app.client import Client, ClientError
from app.controller import Controller
from conftest import char_confirm
from app.server import AppServer
from app.store import Store

BY = "Sam, at the bench"
OTHER = "These checks were read in another project"
AGAIN = "The project has been opened again since these checks were read"
CLOSED = "The project these checks were read in has been closed"
OPENED = "A project has been opened since these checks were read"
MARK = r"\|(?:no )?project [0-9a-f]{16}$"
AMP = {"dut": "device", "device": "Amp", "load": 8}


class Bench:
    def __init__(self, tmp: Path):
        self.tmp, self.n = tmp, 0
        self.start()

    def start(self, project=None):
        self.n += 1
        self.ctl = Controller(Store(self.tmp / "data", config_dir=self.tmp / "cfg", trash=self.tmp / "trash"), demo=True, fake_realtime=False, project=project)
        self.srv = AppServer(self.ctl, port=0, api_file=self.tmp / f"api{self.n}.json").start()
        self.c = Client(api_file=self.tmp / f"api{self.n}.json")

    def stop(self):
        self.ctl.shutdown()
        self.srv.stop()


@pytest.fixture
def bench(tmp_path):
    b = Bench(tmp_path)
    yield b
    b.stop()


def send(c, hk):
    """The confirmation as a script sends it: the ticks of the checks it read, under the key it read with them."""
    return c.request("POST", "/api/v1/hookup/confirm", {"checks": [True] * len(hk["checks"]), "key": hk["key"], "by": BY})


def said_in(e):
    return (e.body.get("error") or e.body)["say"]


def refused(b, hk, words=OTHER):
    """The key read in another project is refused, saying why, with nothing recorded, logged or played."""
    now = b.c.hookup()
    assert now["checks"] == hk["checks"] and now["key"] != hk["key"] and now["confirmed"] is False
    lines = len(b.c.log())
    with pytest.raises(ClientError) as e:
        send(b.c, hk)
    assert (e.value.status, e.value.code) == (409, "hookup_changed") and e.value.message.startswith(words + ": "), e.value.message
    said = said_in(e.value)                                    # and the window's sentence, with nothing of the API's in it
    assert said.startswith(words + ". ") and "GET" not in said and "key" not in said.replace(words, ""), said
    assert b.c.hookup()["confirmed"] is False and b.ctl.hookup is None
    assert not [x for x in b.c.log()[lines:] if x["kind"] == "hookup"]
    with pytest.raises(ClientError) as e:
        b.c.run("thd")
    assert e.value.code in ("hookup_not_confirmed", "no_project")
    return now


def first(b, name="A", **fields):
    p = b.c.new_project(name, **dict(AMP, **fields))
    b.c.connect(demo=True)
    return p, b.c.hookup()


# -- one test a route -----------------------------------------------------------------------------------------------------
def test_the_ticks_of_one_project_are_refused_in_a_new_one_with_the_same_wiring_and_other_levels(bench):
    """The fault: a script reads A's checks, makes B wired alike with another level, and sends A's ticks."""
    _, a = first(bench)
    bench.c.new_project("B", **AMP)
    bench.c.set(thd={"level": -3.0})
    now = refused(bench, a)
    assert send(bench.c, now)["confirmed"] is True                  # B's own, read in B


def test_a_confirmed_hookup_does_not_pass_to_a_new_project_or_back(bench):
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    bench.c.new_project("B", **AMP)
    refused(bench, a)
    b = bench.c.hookup()
    assert send(bench.c, b)["confirmed"]
    bench.c.open_project(pa["path"])                                # and B's say nothing in A
    refused(bench, b)
    refused(bench, a, AGAIN)


def test_the_ticks_are_refused_in_a_project_that_was_there_already(bench):
    pb, b = first(bench, "B")
    bench.c.new_project("A", **AMP)
    a = bench.c.hookup()
    bench.c.open_project(pb["path"])
    refused(bench, a)
    refused(bench, b, AGAIN)


def test_a_project_closed_and_opened_again_is_confirmed_again_by_its_checks_read_again(bench):
    """Each opening has a mark of its own: what was read before the project was closed, or opened again while it was open,
    is no confirmation of what stands on the bench since; nor is what was read with no project open."""
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    bench.c.close_project()
    closed = refused(bench, a, CLOSED)
    bench.c.open_project(pa["path"])
    refused(bench, a, AGAIN)
    now = refused(bench, closed, OPENED)
    assert send(bench.c, now)["confirmed"]
    bench.c.open_project(pa["path"])                                # opened again while it is open
    refused(bench, now, AGAIN)
    bench.c.close_project()                                         # none open once more: not as before a project was opened
    refused(bench, closed, "A project has been opened and closed since these checks were read")


def test_a_key_read_with_no_project_open_is_refused_after_one_was_opened_and_closed(bench):
    bench.c.connect(demo=True)
    none = bench.c.hookup()
    bench.c.new_project("B", dut="none")
    bench.c.close_project()
    refused(bench, none, "A project has been opened and closed since these checks were read")


def test_a_project_closed_to_characterise_the_analyzer_and_opened_from_the_offer(bench):
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    bench.c.close_project(reopen=True, project=pa["path"])
    refused(bench, a, CLOSED)
    bench.c.open_project(reopen=bench.c.state()["reopen"]["id"])
    refused(bench, a, AGAIN)


def test_two_folders_that_the_disk_numbers_alike_are_two_projects(bench, monkeypatch):
    """A folder copied to another volume, or a backup put back, can have the number of the first, and the times travel with the
    project's file: nothing of the folder or its file says which project a key is for."""
    pa, _ = first(bench)
    bench.c.close_project()
    other = bench.tmp / "volume" / Path(pa["path"]).name
    shutil.copytree(pa["path"], other)
    real = Path.stat

    def alike(self, **kw):
        st = real(self, **kw)
        return os.stat_result((st.st_mode, 4711) + tuple(st)[2:]) if self.suffix == ".qa403" else st
    monkeypatch.setattr(Path, "stat", alike)
    bench.c.open_project(pa["path"])
    a = bench.c.hookup()
    bench.c.open_project(str(other))
    now = bench.c.hookup()
    assert now["checks"] == a["checks"] and now["key"] != a["key"]
    with pytest.raises(ClientError) as e:
        send(bench.c, a)
    assert e.value.code == "hookup_changed" and not bench.c.hookup()["confirmed"]


def test_a_folder_that_cannot_be_looked_at_for_a_moment_leaves_the_key_as_it_was(bench, monkeypatch):
    _, a = first(bench)
    real = Path.stat

    def gone(self, **kw):
        if self.suffix == ".qa403":
            raise OSError("not there just now")
        return real(self, **kw)
    monkeypatch.setattr(Path, "stat", gone)
    assert bench.c.hookup()["key"] == a["key"]
    monkeypatch.setattr(Path, "stat", real)
    assert send(bench.c, a)["confirmed"]


def test_a_copy_made_by_the_app_is_another_project(bench):
    pa, a = first(bench)
    for runs in (True, False):
        bench.c.open_project(pa["path"])
        a = bench.c.hookup()
        assert send(bench.c, a)["confirmed"]
        bench.c.save_project_as(f"Copy {runs}", include_runs=runs)
        refused(bench, a)


def test_a_project_made_from_a_template_is_another_project(bench):
    _, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    bench.c.save_template("T")
    bench.c.new_project("From T", template="T", **AMP)
    refused(bench, a)


def test_a_setup_taken_in_ends_the_confirmation_and_brings_none(bench):
    _, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    setup = bench.c.setup()
    assert a["key"].rsplit("|", 1)[1] not in json.dumps(setup)      # a setup carries no mark of the project it is from
    bench.c.new_project("B", **AMP)
    b = bench.c.hookup()
    assert send(bench.c, b)["confirmed"]
    bench.c.apply_setup(setup)
    assert not bench.c.hookup()["confirmed"]
    refused(bench, a)
    assert send(bench.c, b)["confirmed"]                            # (B's checks are as they were read)
    out = bench.tmp / "Settings.json"                               # and from a file, and a template laid on the open project
    out.write_text(json.dumps(setup))
    bench.c.save_template("T")
    for take in (lambda: bench.ctl.import_setup(str(out)), lambda: bench.ctl.apply_template("T")):
        assert bench.c.hookup()["confirmed"]
        take()
        assert not bench.c.hookup()["confirmed"]
        refused(bench, a)
        assert send(bench.c, bench.c.hookup())["confirmed"]


def test_an_archive_unpacked_is_another_project(bench):
    _, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    out = bench.tmp / "A.zip"
    bench.c.export_project(str(out))
    bench.c.import_project(str(out))
    refused(bench, a)
    one = bench.c.hookup()
    bench.c.import_project(str(out))                                # and unpacked twice, two
    refused(bench, one)


def test_undo_and_redo_bring_no_confirmation_back(bench):
    pa, a = first(bench)
    bench.c.set(path={"pad": 20})
    assert send(bench.c, bench.c.hookup())["confirmed"]
    bench.c.undo()
    assert bench.c.hookup()["key"] == a["key"] and not bench.c.hookup()["confirmed"]
    bench.c.redo()
    assert not bench.c.hookup()["confirmed"]
    bench.c.new_project("B", **AMP)
    for move in (bench.c.undo, bench.c.redo):                       # no step of A's is B's
        try:
            move()
        except ClientError:
            pass
        assert not bench.c.hookup()["confirmed"]
    refused(bench, a)


def test_a_sequence_run_leaves_its_confirmation_in_its_own_project(bench):
    _, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    rid = bench.c.save_recipe({"name": "Two", "steps": [{"meas": "thd", "settings": {"thd": {"fft": 8192, "avg": 1}}},
                                                          {"meas": "noise", "settings": {"noise": {"fft": 8192, "avg": 1}}}]})["id"]
    done = bench.c.run_recipe(rid, wait=True)
    assert done["state"] == "done", done
    assert bench.c.hookup()["key"] == a["key"]
    bench.c.new_project("B", **AMP)
    refused(bench, a)
    with pytest.raises(ClientError) as e:
        bench.c.run_recipe(rid)
    assert e.value.code == "hookup_not_confirmed"


def test_a_wiring_change_confirmed_during_a_sequence_is_its_own_project_s(bench):
    """A step that has the bench rewired carries the confirmation over by Continue: the hookup confirmed is then the one that
    the step sets, of the open project alone, and it goes with it."""
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    quick = {"fft": 8192, "avg": 1}
    rid = bench.c.save_recipe({"name": "Rewired", "steps": [{"meas": "thd", "settings": {"thd": quick}},
                                                             {"meas": "thd", "settings": {"thd": quick, "path": {"chan": "Left"}}}]})["id"]
    j = bench.c.run_recipe(rid, wait=True)
    assert j["state"] == "waiting", j
    for change in (lambda: bench.c.new_project("B", **AMP), lambda: bench.c.open_project(pa["path"]), bench.c.close_project):
        with pytest.raises(ClientError) as e:                       # no change of project under a run that waits
            change()
        assert e.value.code == "busy"
    assert bench.c.hookup()["key"] == a["key"] and bench.c.hookup()["confirmed"]
    j = bench.c.wait(bench.c.continue_job(j["id"], by=BY)["id"])
    assert j["state"] == "done" and len(bench.c.runs()) == 2, j
    now = bench.ctl.job.hookup_key
    assert now != a["key"] and now.split("|")[2] == "L" and now.split("|")[-1] == a["key"].split("|")[-1]
    bench.c.new_project("B", **AMP)
    refused(bench, dict(a, key=now))


def test_the_project_is_not_changed_during_a_run_and_its_confirmation_stands(bench):
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    plays, go = threading.Event(), threading.Event()
    bench.ctl.qa.transport.on_chunk = lambda i: (plays.set(), go.wait(20))      # the run held as it plays
    job = bench.c.run("thd")
    assert plays.wait(20)
    try:
        for change in (lambda: bench.c.new_project("B", **AMP), lambda: bench.c.open_project(pa["path"]), bench.c.close_project):
            with pytest.raises(ClientError) as e:
                change()
            assert e.value.code == "busy"
        assert bench.c.hookup()["key"] == a["key"] and bench.c.hookup()["confirmed"]
    finally:
        go.set()
    assert bench.c.wait(job["id"])["state"] == "done"
    assert bench.c.hookup()["key"] == a["key"] and bench.c.hookup()["confirmed"]


def test_one_confirming_while_another_opens_projects_never_confirms_the_wrong_one(bench):
    """Two callers at once: whatever the order, a confirmation that was taken is of the project whose checks were read."""
    pa, _ = first(bench)
    pb = bench.c.new_project("B", **AMP)
    other, wrong, taken, stop = Client(api_file=bench.tmp / "api1.json"), [], [], threading.Event()

    def switching():
        for k in range(24):
            other.open_project((pa, pb)[k % 2]["path"])
        stop.set()
    t = threading.Thread(target=switching)
    t.start()
    while not stop.is_set():
        with bench.ctl.lock:
            hk, change = bench.ctl.hookup_info(), bench.ctl.project_change
        try:
            got = send(bench.c, hk)
        except ClientError as e:
            assert e.code == "hookup_changed", e
            continue
        taken.append(got["key"] == hk["key"])
        with bench.ctl.lock:                                        # a project opened since: nothing of it is confirmed
            if bench.ctl.project_change != change and bench.ctl.hookup is not None:
                wrong.append(hk["key"])
    t.join()
    assert not wrong and all(taken)
    assert not bench.c.hookup()["confirmed"] or bench.ctl.hookup["key"] == bench.c.hookup()["key"]


def test_the_app_started_again_has_no_confirmation_and_takes_no_key_from_before(bench):
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    said = "The key was not given by the app since it was last started"
    bench.stop()
    bench.start()                                                   # with no project, one opened then
    bench.c.connect(demo=True)
    with pytest.raises(ClientError) as e:
        send(bench.c, a)
    assert e.value.code == "hookup_changed" and e.value.message.startswith(said) and not bench.c.hookup()["confirmed"]
    bench.c.open_project(pa["path"])
    refused(bench, a, said)
    was = bench.c.hookup()
    for how in ("named", "last"):                                   # and with the project opened as it starts, named or the last one
        bench.ctl.store.set_prefs({"openLastAtStart": how == "last"})
        bench.stop()
        bench.start(project=pa["path"] if how == "named" else None)
        bench.c.connect(demo=True)
        assert bench.c.state()["project"]["path"] == pa["path"]
        now = refused(bench, was, said)
        assert send(bench.c, now)["confirmed"]
        was = now


def test_a_folder_copied_by_hand_is_another_project_and_one_moved_is_read_again(bench):
    pa, a = first(bench)
    bench.c.close_project()
    src = Path(pa["path"])
    by_hand = src.with_name("By hand.qa403")
    shutil.copytree(src, by_hand)
    bench.c.open_project(str(by_hand))
    refused(bench, a)
    bench.c.close_project()
    (bench.tmp / "elsewhere").mkdir()
    moved = src.rename(bench.tmp / "elsewhere" / "Renamed.qa403")
    bench.c.open_project(str(moved))
    refused(bench, a, AGAIN)


def test_a_project_deleted_and_made_again_in_its_place_is_another(bench):
    pa, a = first(bench)
    bench.c.delete_project("A")
    assert bench.c.new_project("A", **AMP)["path"] == pa["path"]
    refused(bench, a)


# -- the DAC's hookup ----------------------------------------------------------------------------------------------------
def test_the_ticks_of_a_dac_s_hookup_are_refused_in_another_project_too(bench):
    dac = {"source": "Test files", "player": "I play them", "fullScaleV": 2.0}
    bench.c.new_project("A", dut="none")
    bench.c.connect(demo=True)
    bench.c.set(dac=dac)
    a = bench.c.hookup()
    assert a["dac"] and a["key"].startswith("dac|") and send(bench.c, a)["confirmed"]
    bench.c.new_project("B", dut="none")
    bench.c.set(dac=dac)
    now = bench.c.hookup()
    assert now["checks"] == a["checks"] and now["key"] != a["key"] and not now["confirmed"]
    with pytest.raises(ClientError) as e:
        send(bench.c, a)
    assert e.value.code == "hookup_changed" and e.value.message.startswith(OTHER)
    # nor does the 384 kHz check with a DAC start in B on what was confirmed in A
    with pytest.raises(ClientError) as e:
        bench.c.run_check384("dac")
    assert e.value.code == "dac_hookup_not_confirmed"
    assert send(bench.c, now)["confirmed"]
    with pytest.raises(ClientError) as e:                           # (confirmed in B, it gets as far as the DAC check)
        bench.c.run_check384("dac")
    assert e.value.code == "dac_not_checked"
    # what changes in the one project is still said by name, the DAC's and the analyzer's
    bench.c.set(dac={"fullScaleV": 3.0})
    with pytest.raises(ClientError) as e:
        send(bench.c, now)
    assert "the DAC's stated full-scale output, from 2 V to 3 V" in e.value.message and OTHER not in e.value.message
    assert said_in(e.value).startswith("The hookup changed since its checks were read (the DAC's stated full-scale output, from 2 V to 3 V). ")


def test_another_project_wired_otherwise_is_said_as_another_project(bench):
    _, a = first(bench)
    bench.c.new_project("B", **dict(AMP, load=4))
    with pytest.raises(ClientError) as e:
        send(bench.c, a)
    assert e.value.code == "hookup_changed" and e.value.message.startswith(OTHER)


# -- the characterisation's own sheet ---------------------------------------------------------------------------------------
def test_the_characterisation_s_ticks_are_refused_once_another_project_is_open_or_none(bench):
    """Its sheet has a key of its own (the analyzer and the level): of the project open when it was read, too."""
    bench.c.connect(demo=True)
    none = char_confirm(bench.c)
    pa = bench.c.new_project("A", dut="none")
    a = char_confirm(bench.c)
    assert none["checks"] == a["checks"]

    def no(confirm, words):
        with pytest.raises(ClientError) as e:
            bench.c.characterise(by=BY, steps=["shorted"], confirm=confirm)
        assert (e.value.status, e.value.code) == (409, "hookup_changed") and e.value.message.startswith(words + ": "), e.value.message
        assert bench.ctl.job is None
    no(none, OPENED)
    bench.c.new_project("B", dut="none")
    no(a, OTHER)
    bench.c.open_project(pa["path"])
    no(a, AGAIN)
    bench.c.close_project()
    no(a, CLOSED)
    job = bench.c.characterise(by=BY, steps=["shorted"], confirm=char_confirm(bench.c))
    bench.c.request("POST", f"/api/v1/jobs/{job['id']}/cancel", {})
    bench.c.wait(job["id"])


# -- the window ------------------------------------------------------------------------------------------------------------
def test_the_window_s_sheet_closes_with_a_project_made_again_in_the_same_place(bench, tmp_path):
    from test_window_js import window_js
    first(bench)
    was = bench.ctl.state()
    bench.c.delete_project("A")
    bench.c.new_project("A", **AMP)
    now = bench.ctl.state()
    assert now["project"]["path"] == was["project"]["path"]
    ask = """QA.S.ui.sheet = { action: 'run', meas: 'thd', checks: QA.S.server.hookup.checks.map(function () { return true; }), why: false, key: QA.S.server.hookup.key };
      QA.applyState(%s); return { open: !!QA.S.ui.sheet, said: QA.S.ui.toast && QA.S.ui.toast.text };"""
    got = window_js(tmp_path, ask % json.dumps(now), was, bench.c.schema())
    assert got == {"open": False, "said": "The sheet closed because another project was opened."}
    bench.c.open_project(now["project"]["path"])                    # the same one opened again: it stays, its ticks taken back
    got = window_js(tmp_path, ask % json.dumps(bench.ctl.state()), now, bench.c.schema())
    assert got["open"] is True and "opened again" in got["said"]


# -- what the key says of the project --------------------------------------------------------------------------------------
def test_the_key_says_nothing_of_the_project_and_the_project_s_files_nothing_of_its_mark(bench):
    import getpass
    p, a = first(bench, "Quillfeather 7", serial="SN-55512", operator="Ottoline", model="Zephyr", device="")
    assert re.fullmatch(r"balanced\|balanced\|LR\|device\|\|8\|demo\|project [0-9a-f]{16}", a["key"]), a["key"]
    said = a["key"].lower()
    for x in ("quillfeather", "sn-55512", "ottoline", "zephyr", ".qa403", str(bench.tmp).lower(), "/", getpass.getuser().lower() + "|"):
        assert x not in said, x
    # other names and serials in the same project: the same mark
    bench.c.edit_project(name="Another name", serial="SN-1", operator="Nobody")
    assert bench.c.hookup()["key"] == a["key"]
    # the log says what was confirmed as it did before keys had a mark, in the project's file and all that is made of it
    assert send(bench.c, a)["confirmed"]
    bare = "balanced|balanced|LR|device||8|demo"
    assert [x["key"] for x in bench.c.log() if x["text"].startswith("Hookup confirmed")] == [bare]
    bench.c.set(dac={"source": "Test files", "player": "I play them"})
    assert send(bench.c, bench.c.hookup())["confirmed"]
    assert [x["key"] for x in bench.c.log() if x["text"].startswith("DAC hookup confirmed")] == ["dac|Test files|test-files|PCM|Unbalanced|in balanced|player I play them|demo"]
    mark = a["key"].rsplit(" ", 1)[1]
    bench.c.save_project_as("Copy", include_runs=True)
    bench.c.close_project()
    held = [f for d in ("data", "cfg") for f in (bench.tmp / d).rglob("*") if f.is_file()]
    assert len(held) > 3 and not [f for f in held if mark.encode() in f.read_bytes()]


def test_no_two_openings_share_a_mark(bench):
    pa, a = first(bench)
    seen = [a["key"]]
    for _ in range(3):
        bench.c.open_project(pa["path"])
        seen.append(bench.c.hookup()["key"])
        bench.c.close_project()
        seen.append(bench.c.hookup()["key"])
    assert len(set(seen)) == 7 and all(re.search(MARK, k) for k in seen)


def test_a_key_without_a_project_or_that_is_no_key_says_so(bench):
    """A key saved by an earlier version, or taken from the log, says nothing of a project; and a text that is no key is said to
    be none: never that a project was opened."""
    _, a = first(bench)
    refused(bench, dict(a, key=re.sub(MARK, "", a["key"])), "The key does not say which project its checks were read in")
    for bad in ("nonsense", "|", "project 0123456789abcdef"):
        refused(bench, dict(a, key=bad), "The key sent is not the key of a hookup")
    refused(bench, dict(a, key=re.sub(MARK, "|project 0123456789abcdef", a["key"])), "The key was not given by the app since it was last started")
    bench.c.close_project()
    refused(bench, dict(a, key=re.sub(MARK, "", a["key"])), "The key does not say which project its checks were read in")


def test_every_way_in_needs_the_key(bench, capsys):
    """The route, the Python client and the command line: none confirms without the key of the checks that were read."""
    _, a = first(bench)
    for body in ({}, {"key": None}, {"key": ""}, {"key": 5}):
        with pytest.raises(ClientError) as e:
            bench.c.request("POST", "/api/v1/hookup/confirm", dict({"checks": [True] * len(a["checks"]), "by": BY}, **body))
        assert (e.value.status, e.value.code) == (400, "bad_request") and "key" in e.value.message
    with pytest.raises(ClientError) as e:                           # a client that has read nothing
        Client(api_file=bench.tmp / "api1.json").confirm_hookup(by=BY)
    assert e.value.code == "bad_request" and "Nothing was sent" in e.value.message
    with pytest.raises(SystemExit):
        CLI.main(["confirm", "--by", BY])
    assert "--key" in capsys.readouterr().err
    assert not bench.c.hookup()["confirmed"]


def test_no_confirmation_is_taken_from_a_project_s_file(bench):
    """No version saved the confirmation in the project's file, only its line in the log: whatever a file holds, a project
    opens unconfirmed, and its file is not written to for the key's sake."""
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    bench.c.close_project()
    f = Path(pa["path"]) / "project.json"
    d = json.loads(f.read_text())
    lines = [x for x in d["log"] if x["text"].startswith("Hookup confirmed")]
    assert "hookup" not in d and [x["key"] for x in lines] == [re.sub(MARK, "", a["key"])]
    d["hookup"] = {"key": a["key"], "at": "2026-12-01T10:00:00", "by": BY}
    d.pop("createdUtc")                                             # (as a project of an early version has none)
    f.write_text(json.dumps(d))
    was = {k: v for k, v in d.items() if k != "logCount"}
    bench.c.open_project(pa["path"])
    now = bench.c.hookup()
    assert not now["confirmed"] and now["key"] != a["key"]
    bench.c.close_project()
    kept = json.loads(f.read_text())
    assert {k: v for k, v in kept.items() if k in was and k != "log"} == {k: v for k, v in was.items() if k != "log"}
    assert kept["log"][:len(was["log"])] == was["log"] and not [x for x in kept["log"] if re.search(MARK, str(x.get("key") or ""))]
