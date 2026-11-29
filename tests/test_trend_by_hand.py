"""Readings over time, stepped by hand: something set at the bench before each reading, typed, and read."""
import pytest

from app import engine as E          # noqa: F401 (the engine first: it gathers the measurements' modules)
from app import trend as TR
from app.controller import ApiError, Controller
from app.readings import readings_rows
from app.store import Store
from qa403.fake import FakeAnalyzer


def test_where_typed_entries_go_on_the_graph():
    assert TR.hand_places(["7", "8", "9.5", "10"]) == [7.0, 8.0, 9.5, 10.0]
    assert TR.hand_places(["9 o'clock", "12 o'clock", "3,5 o'clock"]) == [9.0, 12.0, 3.5]        # a unit after a number is let be
    assert TR.hand_places(["-20 dB", "−10 dB", "0 dB"]) == [-20.0, -10.0, 0.0]
    assert TR.hand_places(["V1", "V2"]) is None and TR.hand_places(["1", "1", "2"]) is None      # names; or the same place twice


def controller(tmp_path):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("By hand")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"},
                      "trend": {"by": "By hand", "what": "Volume, o'clock", "fft": 8192, "level": -10.0}})
    c.connect()
    return c


def through(c, job, answers):
    """Continue the job at each stop with the next answer; (job at its end, the prompts shown)."""
    asked, it = [], iter(answers)
    for _ in range(40):
        j = c.wait_job(job["id"], 60)
        if j["state"] != "waiting":
            return j, asked
        asked.append(dict(j["prompt"]))
        typed = next(it, "")
        if typed:
            c.continue_job(j["id"], by="the test", answer=typed)
        else:                                       # nothing more to type: Finish, where it is offered, else a refusal
            try:
                if j["prompt"].get("choices"):
                    c.continue_job(j["id"], by="the test", choice="finish")
                else:
                    c.continue_job(j["id"], by="the test", answer="")
            except ApiError as e:
                assert e.code == "answer_needed" and not j["prompt"].get("choices")
                c.cancel_job(j["id"])
                return c.wait_job(j["id"], 60), asked
    raise AssertionError("it never ended")


def test_a_sweep_stepped_by_hand(tmp_path):
    c = controller(tmp_path)
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j, asked = through(c, c.run("trend"), ["8", "10", "12", "2 o'clock"])
    assert j["state"] == "done", j
    assert len(asked) == 5 and asked[0]["note"] == "Volume, o'clock" and asked[0]["step"] == "hand" and "the outputs off" in asked[0]["text"]
    assert not asked[1].get("choices") and asked[2]["choices"][0]["id"] == "finish" and "Then choose: Finish" in asked[2]["text"]
    r = c.results("trend")["results"]
    h = r["hand"]
    assert h["labels"] == ["8", "10", "12", "2 o'clock"] and h["numeric"] and r["graph"]["t"] == [8.0, 10.0, 12.0, 2.0] and r["points"] == 4
    assert [row["label"] for row in h["rows"]] == h["labels"] and h["rows"][0]["L"]["level"] == pytest.approx(-10.0, abs=0.05)
    assert len(r["graph"]["balance"]) == 4 and abs(r["balance"]["worst"]) < 0.05 and r["balance"]["at"] in h["labels"]
    assert r["summary"].startswith("4 readings by hand against volume, o'clock") and "balance within" in r["summary"]
    assert not c.hookup_info()["confirmed"]                         # it stopped for the bench to be changed
    rows = {row[0]: row[1:] for row in readings_rows("trend", r)}
    assert rows["Reading at 8"][0].startswith("-10.0") and "Balance, R−L, at most" in rows and rows["  at"][0] in h["labels"]
    # names, not numbers: the graph goes by reading
    c.patch_settings({"trend": {"what": "Valve"}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j, asked = through(c, c.run("trend"), ["V1 Mullard", "V2 Brimar", "V3 GE"])
    r = c.results("trend")["results"]
    assert j["state"] == "done" and not r["hand"]["numeric"] and r["graph"]["t"] == [1.0, 2.0, 3.0] and r["hand"]["what"] == "Valve"
    # nothing typed at the start: a Continue with nothing typed is refused (a plain Continue is never an answer), and
    # stopped there nothing is kept
    n = len(c.runs())
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j, _ = through(c, c.run("trend"), [""])
    assert j["state"] == "cancelled" and len(c.runs()) == n
    # stopped while it waits, three readings in: they are the run
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    job = c.run("trend")
    for a in ("1", "2", "3"):
        j = c.wait_job(job["id"], 60)
        assert j["state"] == "waiting"
        c.continue_job(j["id"], by="the test", answer=a)
    j = c.wait_job(job["id"], 60)
    assert j["state"] == "waiting"
    c.cancel_job(job["id"])
    j = c.wait_job(job["id"], 60)
    assert j["state"] == "cancelled" and len(c.runs()) == n + 1 and c.results("trend")["results"]["points"] == 3
    assert any("Stopped while it waited" in k["text"] for k in c.results("trend")["results"]["checks"])
    # by time, as before, now with the balance too
    c.patch_settings({"trend": {"by": "Time", "duration": 2.0}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j, asked = through(c, c.run("trend"), [])
    r = c.results("trend")["results"]
    assert j["state"] == "done" and not asked and "hand" not in r and len(r["graph"]["balance"]) == r["points"] and abs(r["balance"]["worst"]) < 0.05
