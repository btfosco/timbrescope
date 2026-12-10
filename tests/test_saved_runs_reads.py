"""A saved run's recording is read off the window's path (app.reads): whatever needs it (an analysis again under today's
settings, a spectrum's columns for another axis, a zoomed stretch, an overlay analysed as the page is set) never holds
the program's lock while it is read, so the window's state, its other pages and Stop answer meanwhile; the page says
what is being read; a newer change takes the place of an older one and an older result never lands over a newer one; a
failure leaves the last good analysis and says why; a script that asks and waits gets what it always got.

The reads are made slow by a test hook (the analysis or the columns wrapped to wait for an event the test sets), never
by sleeping in the program."""
from __future__ import annotations

import threading
import time

import pytest

from app import engine as E


@pytest.fixture()
def two(tmp_path):
    """A controller on the simulated analyzer with two Level & distortion runs of an amplifier, the second on show."""
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved runs", {"dut": "device", "device": "Amplifier"})
    c.patch_settings({"analyzer": {"settle": 0.1, "demoDevice": "Push-pull amp"}, "session": {"load": 8},
                      "thd": {"fft": 16384, "level": -20.0}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    ids = []
    for lv in (-20.0, -10.0):
        c.patch_settings({"thd": {"level": lv}})
        assert c.wait_job(c.run("thd")["id"], 120)["state"] == "done"
        ids.append(c.current["thd"])
    c.disconnect()
    yield c, ids
    c.shutdown()


def _held(monkeypatch, key="thd"):
    """The analysis of `key` held until the event is set (the test's hook); each call counted."""
    gate, calls, real = threading.Event(), [], E.ANALYSE[key]

    def slow(raw, s):
        calls.append(dict(s.get(key) or {}))
        assert gate.wait(30), "the test never let the analysis go"
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, key, slow)
    return gate, calls


def _answers_soon(fn, within=1.0):
    """fn() run in a thread: its answer if it came within `within` seconds, else the string 'waited'."""
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("v", fn()), daemon=True)
    t.start()
    t.join(within)
    return box.get("v", "waited")


def _until(cond, timeout=20.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_a_changed_analysis_setting_never_holds_the_window_while_the_run_is_analysed_again(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")              # (analysed again under today's settings, at once: not held yet)
    before = c.results("thd")["results"]
    gate, calls = _held(monkeypatch)
    try:
        # the change answers at once, and so does everything else while the recording is read
        assert _answers_soon(lambda: c.patch_settings({"thd": {"win": "Flat top"}})) != "waited"
        assert _until(lambda: len(calls) == 1)
        assert _answers_soon(lambda: c.state()) != "waited"
        assert _answers_soon(lambda: c.set_view({"page": "noise"})) != "waited"
        st = c.state()
        assert [(r["page"], r["for"], r["run"]) for r in st["reading"]] == [("thd", "analysis", ids[1])]
        assert st["analysing"] == {"thd": ids[1]}
        # the page keeps the last analysis, marked as such, till the new one is in
        now = c.results("thd", wait=False)
        assert now["analysis"] == "analysed again" and now["results"]["summary"] == before["summary"]
        assert now["reading"][0]["for"] == "analysis"
    finally:
        gate.set()
    assert _until(lambda: not c.state()["reading"])
    done = c.results("thd")
    assert "reading" not in done and done["analysis"] == "analysed again"
    assert calls[0]["win"] == "Flat top"


def test_a_script_that_asks_and_waits_still_gets_the_new_analysis(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")
    gate, calls = _held(monkeypatch)
    c.patch_settings({"thd": {"win": "Flat top"}})
    threading.Timer(0.5, gate.set).start()
    got = c.results("thd")                               # (a script's GET /results: it waits for the read, the lock free)
    assert "reading" not in got and got["analysis"] == "analysed again" and len(calls) == 1


def test_a_second_change_takes_the_place_of_the_first_and_the_older_result_never_lands(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")
    gates, calls, real = [threading.Event(), threading.Event()], [], E.ANALYSE["thd"]

    def slow(raw, s):
        n = len(calls)
        calls.append(s["thd"]["win"])
        assert gates[min(n, 1)].wait(30)
        out = real(raw, s)
        out["summary"] = "analysis " + str(n + 1)
        return out
    monkeypatch.setitem(E.ANALYSE, "thd", slow)
    c.patch_settings({"thd": {"win": "Flat top"}})
    assert _until(lambda: len(calls) == 1)
    c.patch_settings({"thd": {"win": "Blackman-Harris"}})           # while the first is at work
    c.patch_settings({"thd": {"win": "Hann"}})                      # ... and again: the one between never starts
    gates[1].set()                                                  # (the newest would land first, were it running)
    time.sleep(0.2)
    assert len(calls) == 1                                          # one at a time: the newest waits for the one at work
    gates[0].set()                                                  # the first ends: its result is dropped
    assert _until(lambda: not c.state()["reading"])
    assert calls == ["Flat top", "Hann"]                            # no pile: the middle change was never analysed
    got = c.results("thd")
    assert got["results"]["summary"] == "analysis 2"


def test_show_as_measured_while_it_is_read_drops_the_read(two, monkeypatch):
    c, ids = two
    gate, calls = _held(monkeypatch)
    c.set_analysis("thd", "analysed again", wait=False)
    assert _until(lambda: len(calls) == 1)
    c.set_analysis("thd", "as measured")
    assert not c.state()["reading"]
    gate.set()
    time.sleep(0.3)
    assert c.results("thd")["analysis"] == "as measured"


def test_a_failed_analysis_again_leaves_the_last_good_one_and_says_why(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")
    good = c.results("thd")["results"]["summary"]

    def broken(raw, s):
        raise ValueError("no tone in the band")
    monkeypatch.setitem(E.ANALYSE, "thd", broken)
    c.patch_settings({"thd": {"win": "Flat top"}})
    assert _until(lambda: not c.state()["reading"])
    got = c.results("thd")
    assert got["analysis"] == "analysed again" and got["results"]["summary"] == good
    assert "Couldn't analyse" in got["readFailed"] and ids[1] in got["readFailed"]


def test_opening_another_run_while_one_is_analysed_again_never_shows_its_result(two, monkeypatch):
    c, ids = two
    gate, calls = _held(monkeypatch)
    c.set_analysis("thd", "analysed again", wait=False)
    assert _until(lambda: len(calls) == 1)
    c.open_run(ids[0], wait=False)
    gate.set()
    time.sleep(0.3)
    got = c.results("thd")
    assert got["runId"] == ids[0] and got["analysis"] == "as measured" and "reading" not in got


def test_a_zoom_and_an_overlay_analysed_again_are_read_with_the_lock_free(two, monkeypatch):
    c, ids = two
    gate, calls = _held(monkeypatch)
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("ov", c.run_results(ids[0], "now")), daemon=True)
    t.start()
    assert _until(lambda: len(calls) == 1)
    assert _answers_soon(lambda: c.state()) != "waited"
    assert [(r["for"], r["run"]) for r in c.state()["reading"]] == [("overlay", ids[0])]
    gate.set()
    t.join(10)
    assert box["ov"]["results"] and box["ov"]["runId"] == ids[0]
    # a zoom: the columns of a stretch, read the same way
    held, real = threading.Event(), c._columns
    seen = []

    def slow_columns(m, raw, s):
        seen.append(1)
        assert held.wait(30)
        return real(m, raw, s)
    monkeypatch.setattr(c, "_columns", slow_columns)
    t = threading.Thread(target=lambda: box.setdefault("z", c.spectrum_zoom("thd", 900.0, 1100.0)), daemon=True)
    t.start()
    assert _until(lambda: seen)
    assert _answers_soon(lambda: c.state()) != "waited"
    assert [r["for"] for r in c.state()["reading"]] == ["zoom"]
    held.set()
    t.join(10)
    assert box["z"]["spectrum"]


def test_the_spectrum_on_another_axis_is_read_off_the_window_s_path_and_the_stored_one_shown_meanwhile(two, monkeypatch):
    c, ids = two
    held, real, seen = threading.Event(), c._columns, []

    def slow_columns(m, raw, s):
        seen.append(1)
        assert held.wait(30)
        return real(m, raw, s)
    monkeypatch.setattr(c, "_columns", slow_columns)
    c.patch_settings({"thd": {"fscale": "Linear"}})
    now = _answers_soon(lambda: c.results("thd", wait=False))
    assert now != "waited" and now["analysis"] == "as measured"
    assert [r["for"] for r in now["reading"]] == ["axis"]
    assert not now["results"]["graph"]["spectrum"].get("lin")      # the stored columns meanwhile, on their own axis
    stamp = c.state()["stamps"]["thd"]
    held.set()
    assert _until(lambda: c.state()["stamps"]["thd"] != stamp)     # its stamp moves when it is in: the window fetches it
    got = c.results("thd", wait=False)
    assert "reading" not in got and got["results"]["graph"]["spectrum"].get("lin") and got["drawnAgain"] is True
    assert c.state()["readsLanded"]["thd"] >= 1


def test_a_past_run_says_the_external_gain_it_was_measured_through_or_that_it_kept_none(two):
    c, ids = two
    got = c.results("thd")
    assert got["measuredWith"] == {"extGain": 0.0}
    rec = c.session.run_record(ids[1])
    rec["settings"]["thd"].pop("extGain")                        # a run saved before the setting existed
    c.session.update_run(ids[1], settings=rec["settings"])
    c.open_run(ids[1])
    assert c.results("thd")["measuredWith"] == {"extGain": None}
