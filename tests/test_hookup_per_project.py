"""A hookup confirmation counts only for the project its checks were read for (the owner, 23 December 2026: "4 B"). The key
that GET /hookup gives names the project beside the hookup, so the key read in one project confirms nothing in another whose
wiring and checks are the same, whichever way the other came to be open; and it says nothing of the project: no folder, no
name, no serial number. Simulated analyzer only."""
import json
import re
import shutil
from pathlib import Path

import pytest

from app import hookupdraw  # noqa: F401  (the drawing the answers carry)
from app.client import Client, ClientError
from app.controller import Controller
from app.server import AppServer
from app.store import Store

BY = "Sam, at the bench"
OTHER = "another project is open"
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


def refused(b, hk, words=OTHER):
    """The key read in another project is refused, saying why, with nothing recorded, logged or played."""
    now = b.c.hookup()
    assert now["checks"] == hk["checks"] and now["key"] != hk["key"] and now["confirmed"] is False
    lines = len(b.c.log())
    with pytest.raises(ClientError) as e:
        send(b.c, hk)
    assert (e.value.status, e.value.code) == (409, "hookup_changed") and f"({words})" in e.value.message, e.value.message
    assert b.c.hookup()["confirmed"] is False and b.ctl.hookup is None
    assert not [x for x in b.c.log()[lines:] if x["kind"] == "hookup"]
    with pytest.raises(ClientError) as e:
        b.c.run("thd")
    assert e.value.code == "hookup_not_confirmed"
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
    assert bench.c.hookup()["key"] == a["key"]


def test_the_ticks_are_refused_in_a_project_that_was_there_already(bench):
    pb, b = first(bench, "B")
    bench.c.new_project("A", **AMP)
    a = bench.c.hookup()
    bench.c.open_project(pb["path"])
    refused(bench, a)
    assert send(bench.c, b)["confirmed"]


def test_a_project_closed_and_opened_again_keeps_its_key_and_is_confirmed_again(bench):
    """As before: the key is the same, and the confirmation ended with the project closed (or opened again while open)."""
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    bench.c.close_project()
    closed = bench.c.hookup()
    assert closed["checks"] == a["checks"] and closed["key"] != a["key"] and not closed["confirmed"]
    with pytest.raises(ClientError) as e:
        send(bench.c, a)
    assert e.value.code == "hookup_changed" and "(no project is open)" in e.value.message, e.value.message
    bench.c.open_project(pa["path"])
    again = bench.c.hookup()
    assert again["key"] == a["key"] and not again["confirmed"]
    with pytest.raises(ClientError) as e:                           # what was read with none open is not this project's
        send(bench.c, closed)
    assert e.value.code == "hookup_changed" and "(a project has been opened)" in e.value.message, e.value.message
    assert send(bench.c, a)["confirmed"]
    bench.c.open_project(pa["path"])                                # opened again while it is open
    again = bench.c.hookup()
    assert again["key"] == a["key"] and not again["confirmed"]


def test_a_copy_made_by_the_app_is_another_project(bench):
    pa, a = first(bench)
    for runs in (True, False):
        bench.c.open_project(pa["path"])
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
    """A step that has the bench rewired carries the confirmation over by Continue: under the project's own key still."""
    _, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    quick = {"fft": 8192, "avg": 1}
    rid = bench.c.save_recipe({"name": "Rewired", "steps": [{"meas": "thd", "settings": {"thd": quick}},
                                                             {"meas": "thd", "settings": {"thd": quick, "path": {"chan": "Left"}}}]})["id"]
    j = bench.c.run_recipe(rid, wait=True)
    assert j["state"] == "waiting", j
    j = bench.c.wait(bench.c.continue_job(j["id"], by=BY)["id"])
    assert j["state"] == "done" and len(bench.c.runs()) == 2, j
    was, now = a["key"].split("|"), bench.ctl.job.hookup_key.split("|")
    assert now[-1] == was[-1] and now != was and now[2] == "L"


def test_the_app_started_again_has_no_confirmation_and_the_same_keys(bench):
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    pb = bench.c.new_project("B", **AMP)
    b = bench.c.hookup()
    bench.stop()
    bench.start()
    bench.c.connect(demo=True)
    bench.c.open_project(pa["path"])
    assert bench.c.hookup()["key"] == a["key"] and not bench.c.hookup()["confirmed"]
    refused(bench, b)
    bench.c.open_project(pb["path"])
    assert bench.c.hookup()["key"] == b["key"]
    refused(bench, a)


def test_a_folder_copied_by_hand_is_another_project_and_one_moved_is_the_same(bench):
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
    assert bench.c.hookup()["key"] == a["key"]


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
    assert e.value.code == "hookup_changed" and f"({OTHER})" in e.value.message
    assert send(bench.c, now)["confirmed"]
    # what changes in the one project is still said by name, the DAC's and the analyzer's
    bench.c.set(dac={"fullScaleV": 3.0})
    with pytest.raises(ClientError) as e:
        send(bench.c, now)
    assert "the DAC's stated full-scale output, from 2 V to 3 V" in e.value.message and OTHER not in e.value.message


def test_another_project_wired_otherwise_is_said_as_another_project(bench):
    _, a = first(bench)
    bench.c.new_project("B", **dict(AMP, load=4))
    with pytest.raises(ClientError) as e:
        send(bench.c, a)
    assert e.value.code == "hookup_changed" and f"({OTHER})" in e.value.message


# -- what the key says of the project --------------------------------------------------------------------------------------
def test_the_key_says_nothing_of_the_project_but_which_it_is(bench):
    import getpass
    p, a = first(bench, "Quillfeather 7", serial="SN-55512", operator="Ottoline", model="Zephyr", device="")
    mark = re.fullmatch(r".*\|project ([0-9a-f]{16})", a["key"])
    assert mark, a["key"]
    said = a["key"].lower()
    for x in ("quillfeather", "sn-55512", "ottoline", "zephyr", ".qa403", str(bench.tmp).lower(), "/", getpass.getuser().lower() + "|"):
        assert x not in said, x
    assert p["who"] not in a["key"] and bench.ctl.session.data["created"] not in a["key"]
    # other names and serials in the same project: the same mark
    bench.c.edit_project(name="Another name", serial="SN-1", operator="Nobody")
    assert bench.c.hookup()["key"] == a["key"]


def test_a_key_from_before_the_project_was_in_it_is_refused(bench):
    """A key a script saved from an earlier version names no project: its checks are read again."""
    _, a = first(bench)
    old = dict(a, key=a["key"].rsplit("|project ", 1)[0])
    refused(bench, old, "a project has been opened")


def test_no_confirmation_is_taken_from_a_project_s_file(bench):
    """No version saved the confirmation in the project's file, only its line in the log: whatever a file holds, a project
    opens unconfirmed, and its file is not written to for the key's sake."""
    pa, a = first(bench)
    assert send(bench.c, a)["confirmed"]
    bench.c.close_project()
    f = Path(pa["path"]) / "project.json"
    d = json.loads(f.read_text())
    assert "hookup" not in d and [x for x in d["log"] if x["text"].startswith("Hookup confirmed")]
    d["hookup"] = {"key": a["key"], "at": "2026-12-01T10:00:00", "by": BY}
    d.pop("createdUtc")                                             # (as a project of an early version has none)
    f.write_text(json.dumps(d))
    was = {k: v for k, v in d.items() if k not in ("log", "logCount")}
    bench.c.open_project(pa["path"])
    now = bench.c.hookup()
    assert not now["confirmed"] and re.search(r"\|project [0-9a-f]{16}$", now["key"])
    bench.c.close_project()
    assert {k: v for k, v in json.loads(f.read_text()).items() if k in was} == was
    bench.c.open_project(pa["path"])
    assert bench.c.hookup()["key"] == now["key"]
