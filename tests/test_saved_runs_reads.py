"""A saved run's recording is read off the window's path (app.reads): whatever needs it (an analysis again under today's
settings, a spectrum's columns for another axis, a zoomed stretch, an overlay analysed as the page is set) never holds
the program's lock while it is read, so the window's state, its other pages and Stop answer meanwhile; the page says
what is being read; a newer change takes the place of an older one and an older result never lands over a newer one; a
failure leaves the last good analysis and says why; a script that asks and waits gets what it always got, or a clear
refusal.

The reads are made slow by a test hook (the analysis or the columns wrapped to wait for an event the test sets), and
the tests wait on events (a read's end, the hook's "started"), never on sleeps or timers."""
from __future__ import annotations

import threading
import types

import pytest

from app import engine as E
from app import reads as RD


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


class Hold:
    """The analysis of `key` held by the test: each call is counted, says it started, and waits for its own gate."""

    def __init__(self, monkeypatch, key="thd"):
        self.real, self.calls, self.started, self.gates = E.ANALYSE[key], [], [], []
        self.active, self.most, self._lk = 0, 0, threading.Lock()
        for _ in range(8):
            self.started.append(threading.Event())
            self.gates.append(threading.Event())
        monkeypatch.setitem(E.ANALYSE, key, self)
        self.key = key

    def __call__(self, raw, s):
        with self._lk:
            n = len(self.calls)
            self.calls.append(dict(s.get(self.key) or {}))
            self.active += 1
            self.most = max(self.most, self.active)
        self.started[n].set()
        try:
            assert self.gates[n].wait(30), "the test never let the analysis go"
            return self.real(raw, s)
        finally:
            with self._lk:
                self.active -= 1

    def go(self, n=None):
        for g in (self.gates if n is None else [self.gates[n]]):
            g.set()


def _soon(fn, within=1.0):
    """fn() run in a thread: its answer if it came within `within` seconds, else the string 'waited'."""
    box, done = {}, threading.Event()
    threading.Thread(target=lambda: (box.setdefault("v", fn()), done.set()), daemon=True).start()
    return box["v"] if done.wait(within) else "waited"


def _read(c, slot):
    with c.lock:
        return c._reads.find(slot)


def _ended(r, within=20.0):
    assert r is not None and r.ended.wait(within), r


def test_a_changed_analysis_setting_never_holds_the_window_while_the_run_is_analysed_again(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")              # (analysed again under today's settings, at once: not held yet)
    before = c.results("thd")["results"]
    h = Hold(monkeypatch)
    try:
        assert _soon(lambda: c.patch_settings({"thd": {"win": "Flat top"}})) != "waited"
        assert h.started[0].wait(10)
        assert _soon(lambda: c.state()) != "waited"
        assert _soon(lambda: c.set_view({"page": "noise"})) != "waited"
        st = c.state()
        assert [(r["page"], r["for"], r["run"]) for r in st["reading"]] == [("thd", "analysis", ids[1])]
        assert st["analysing"] == {"thd": ids[1]} and "thd.win" in st["reading"][0]["keys"]
        now = c.results("thd", wait=False)
        assert now["analysis"] == "analysed again" and now["results"]["summary"] == before["summary"]
        assert now["reading"][0]["for"] == "analysis"
        r = _read(c, ("analysis", "thd"))
    finally:
        h.go()
    _ended(r)
    done = c.results("thd")
    assert "reading" not in done and done["analysis"] == "analysed again" and h.calls[0]["win"] == "Flat top"


def test_a_script_that_asks_and_waits_gets_the_new_analysis_and_one_that_waits_too_long_is_told(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")
    h = Hold(monkeypatch)
    c.patch_settings({"thd": {"win": "Flat top"}})
    assert h.started[0].wait(10)
    monkeypatch.setattr(type(c), "READ_WAIT_S", 0.3)
    from app.controller import ApiError
    with pytest.raises(ApiError) as e:                   # (never the answer from before the wait as if it were today's)
        c.results("thd")
    assert e.value.status == 503 and e.value.code == "still_reading"
    monkeypatch.setattr(type(c), "READ_WAIT_S", 600.0)
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("got", c.results("thd")), daemon=True)
    t.start()
    h.go()
    t.join(20)
    assert "reading" not in box["got"] and box["got"]["analysis"] == "analysed again" and len(h.calls) == 1


def test_a_second_change_takes_the_place_of_the_first_and_the_older_result_never_lands(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")
    h = Hold(monkeypatch)
    c.patch_settings({"thd": {"win": "Flat top"}})
    assert h.started[0].wait(10)
    first = _read(c, ("analysis", "thd"))
    c.patch_settings({"thd": {"win": "Blackman-Harris"}})           # while the first is at work
    middle = _read(c, ("analysis", "thd"))
    c.patch_settings({"thd": {"win": "Hann"}})                      # ... and again: the one between never starts
    _ended(middle, 2.0)                                             # (it ended at once, replaced)
    assert middle.state == "superseded" and len(h.calls) == 1        # one at a time: the newest waits for the one at work
    newest = _read(c, ("analysis", "thd"))
    h.go(1)
    h.go(0)                                                         # the first ends: its result is dropped
    _ended(first)
    _ended(newest)
    assert [x["win"] for x in h.calls] == ["Flat top", "Hann"]       # no pile: the middle change was never analysed
    assert c.results("thd")["results"]["window"] == "Hann" and h.most == 1


def test_a_unit_changed_while_it_is_analysed_again_never_throws_the_analysis_away(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")
    h = Hold(monkeypatch)
    c.patch_settings({"thd": {"win": "Flat top"}})
    assert h.started[0].wait(10)
    r = _read(c, ("analysis", "thd"))
    c.patch_settings({"thd": {"units": "dBu"}})                      # drawn only: nothing of the read moves
    assert _read(c, ("analysis", "thd")) is r
    h.go()
    _ended(r)
    got = c.results("thd")
    assert r.state == "done" and got["results"]["window"] == "Flat top" and len(h.calls) == 1


def test_show_as_measured_then_analyse_again_never_runs_two_analyses_of_one_page_at_once(two, monkeypatch):
    c, ids = two
    h = Hold(monkeypatch)
    c.set_analysis("thd", "analysed again", wait=False)
    assert h.started[0].wait(10)
    first = _read(c, ("analysis", "thd"))
    c.set_analysis("thd", "as measured")
    assert not c.state()["reading"]
    for _ in range(5):                                               # replaced again and again while the first is at work
        c.set_analysis("thd", "analysed again", wait=False)
        c.set_analysis("thd", "as measured")
    c.set_analysis("thd", "analysed again", wait=False)
    last = _read(c, ("analysis", "thd"))
    assert len(h.calls) == 1 and h.most == 1                         # the worker known to the slot: nothing beside it
    readers = [t for t in threading.enumerate() if t.name.startswith("qa403-read-")]
    assert len(readers) == 1, readers                                # no pile of waiting threads
    h.go()
    _ended(first)
    _ended(last)
    assert len(h.calls) == 2 and h.most == 1 and c.results("thd")["analysis"] == "analysed again"


def test_a_read_always_ends_whatever_goes_wrong_around_it(two, monkeypatch):
    c, ids = two
    calls, fired = [], threading.Event()

    def bad_changed():
        calls.append(1)
        if len(calls) == 2:                                          # (the state's bump as the read starts: it raises)
            fired.set()
            raise RuntimeError("the state could not be told")
        c._bump()
    monkeypatch.setattr(c._reads, "changed", bad_changed)
    c.set_analysis("thd", "analysed again", wait=False)
    assert fired.wait(10)                                            # (the fault fired before it is taken away)
    monkeypatch.setattr(c._reads, "changed", c._bump)
    c.patch_settings({"thd": {"win": "Flat top"}})                  # the next read of the slot: never stuck behind it
    got = _soon(lambda: c.results("thd"), within=30)
    assert got != "waited" and got["analysis"] == "analysed again" and got["results"]["window"] == "Flat top"
    assert not c.state()["reading"]
    # a thread that cannot be started ends its read as failed, through its apply, as any failed read: the page says so
    monkeypatch.setattr(RD.threading.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("no thread")))
    c.patch_settings({"thd": {"win": "Hann"}})
    with c.lock:
        assert not c._reads.public() and not c._reads.workers
    got = c.results("thd")
    assert "no thread" in got.get("readFailed", "") and got["readFailedKeys"] == ["thd.win"] and got["results"]["window"] == "Flat top"


def test_a_failed_analysis_again_keeps_the_last_good_one_and_says_which_setting_it_could_not_apply(two, monkeypatch):
    c, ids = two
    c.set_analysis("thd", "analysed again")
    good = c.results("thd")["results"]["summary"]
    found = threading.Event()

    def fails(raw, s):                                               # (it fails once the test has found the read, never before)
        assert found.wait(30), "the test never found the read"
        raise ValueError("no tone in the band")
    monkeypatch.setitem(E.ANALYSE, "thd", fails)
    c.patch_settings({"thd": {"win": "Flat top"}})
    r = _read(c, ("analysis", "thd"))
    found.set()
    _ended(r)
    got = c.results("thd")
    assert got["analysis"] == "analysed again" and got["results"]["summary"] == good
    assert "Couldn't analyse" in got["readFailed"] and ids[1] in got["readFailed"] and got["readFailedKeys"] == ["thd.win"]


def test_analyse_again_now_on_a_run_whose_recording_is_gone_says_so_even_with_an_earlier_analysis_on_show(two, monkeypatch):
    from app.controller import ApiError
    c, ids = two
    c.set_analysis("thd", "analysed again")
    c.patch_settings({"thd": {"win": "Flat top"}})
    c.results("thd")
    monkeypatch.setattr(c.session, "raw", lambda rid: (_ for _ in ()).throw(FileNotFoundError("gone")))
    c.patch_settings({"thd": {"win": "Hann"}})
    with pytest.raises(ApiError) as e:
        c.set_analysis("thd", "analysed again")
    assert e.value.status == 409 and e.value.code == "no_recording" and "gone" in e.value.message


def test_opening_another_run_or_trashing_it_while_it_is_analysed_again_never_shows_lists_or_keeps_it(two, monkeypatch):
    c, ids = two
    h = Hold(monkeypatch)
    c.set_analysis("thd", "analysed again", wait=False)
    assert h.started[0].wait(10)
    r = _read(c, ("analysis", "thd"))
    c.open_run(ids[0], wait=False)
    assert not c.state()["reading"]
    h.go(0)
    _ended(r)
    got = c.results("thd")
    assert got["runId"] == ids[0] and got["analysis"] == "as measured" and "reading" not in got
    # the run on show to the Trash while its analysis again is read: dropped, nothing of it shown or cached
    c.set_analysis("thd", "analysed again", wait=False)
    assert h.started[1].wait(10)
    r = _read(c, ("analysis", "thd"))
    c.delete_run(ids[0])
    assert not c.state()["reading"]
    h.go(1)
    _ended(r)
    assert r.state == "superseded" and ids[0] not in c.session._raw_cache


def test_a_read_waits_while_a_measurement_captures(two, monkeypatch):
    c, ids = two
    h = Hold(monkeypatch)
    with c.lock:
        c.job = types.SimpleNamespace(state="running", id="jtest", kind="measure", capture=None, public=lambda: None)
    try:
        c.set_analysis("thd", "analysed again", wait=False)
        r = _read(c, ("analysis", "thd"))
        assert not h.started[0].wait(1.5) and r.state == "held"      # (the measurement's capture comes first, said so)
        assert [x["state"] for x in c.state()["reading"]] == ["held"]
        # the window's form never sits on a held read: an overlay asked so answers at once, saying it waits
        from app.controller import ApiError
        with pytest.raises(ApiError) as e:
            with c.at_once():
                c.run_results(ids[0], "now")
        assert e.value.code == "held_for_measurement"
    finally:
        with c.lock:
            c.job = None
            c._reads.calm.notify_all()
    assert h.started[0].wait(10)
    h.go()
    _ended(r)
    assert r.state == "done"


def test_a_zoom_and_an_overlay_analysed_again_are_read_with_the_lock_free(two, monkeypatch):
    c, ids = two
    h = Hold(monkeypatch)
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("ov", c.run_results(ids[0], "now")), daemon=True)
    t.start()
    assert h.started[0].wait(10)
    assert _soon(lambda: c.state()) != "waited"
    assert [(r["for"], r["run"]) for r in c.state()["reading"]] == [("overlay", ids[0])]
    h.go()
    t.join(20)
    assert box["ov"]["results"] and box["ov"]["runId"] == ids[0]
    held, started, real = threading.Event(), threading.Event(), c._columns

    def slow_columns(m, raw, s):
        started.set()
        assert held.wait(30)
        return real(m, raw, s)
    monkeypatch.setattr(c, "_columns", slow_columns)
    t = threading.Thread(target=lambda: box.setdefault("z", c.spectrum_zoom("thd", 900.0, 1100.0)), daemon=True)
    t.start()
    assert started.wait(10)
    assert _soon(lambda: c.state()) != "waited"
    assert [r["for"] for r in c.state()["reading"]] == ["zoom"]
    held.set()
    t.join(20)
    assert box["z"]["spectrum"]


def test_an_overlay_that_follows_a_newer_analysis_is_graded_with_that_analysis_s_own_limits(two, monkeypatch):
    c, ids = two
    c.patch_settings({"limits": {"on": True, "thd": -20.0}})
    h = Hold(monkeypatch)
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("first", c.run_results(ids[0], "now")), daemon=True)
    t.start()
    assert h.started[0].wait(10)
    c.patch_settings({"limits": {"thd": -30.0}, "thd": {"win": "Flat top"}})
    registered, start = threading.Event(), c._reads.start

    def counted(*a, **k):                                            # (the second request's read: registered first)
        rd = start(*a, **k)
        if a[0] == ("overlay", ids[0]):
            registered.set()
        return rd
    monkeypatch.setattr(c._reads, "start", counted)
    t2 = threading.Thread(target=lambda: box.setdefault("second", c.run_results(ids[0], "now")), daemon=True)
    t2.start()
    assert registered.wait(10)
    h.go()
    t.join(20)
    t2.join(20)
    for k in ("first", "second"):
        assert box[k]["results"]["window"] == "Flat top" and box[k]["verdict"]["limit"] == -30.0, (k, box[k]["verdict"])


def test_a_zoom_asked_in_one_project_never_lands_in_another(two, monkeypatch, tmp_path):
    from app.controller import ApiError
    c, ids = two
    real = c._read_here
    proj_a = c.session.path

    def switch_then_read(*a, **k):                                  # (another project opened between asking and reading)
        c.new_project("Another", {"dut": "none"})
        return real(*a, **k)
    monkeypatch.setattr(c, "_read_here", switch_then_read)
    with pytest.raises(ApiError) as e:
        c.spectrum_zoom("thd", 900.0, 1100.0, ids[0])
    assert e.value.code == "project_changed" and c.session.path != proj_a
    assert c._ident("x") != (str(proj_a), 0, "x")


def test_the_recordings_cache_reads_a_recording_once_and_keeps_nothing_of_a_run_gone_to_the_trash(two, monkeypatch):
    from app import store as STO
    c, ids = two
    sess, rid = c.session, ids[0]
    with sess._raw_lock:
        sess._raw_cache.clear()
    gate, started, n, real = threading.Event(), threading.Event(), [], STO.read_capture

    def slow_read(p):                                              # (read, then held before it is kept)
        n.append(1)
        raw = real(p)
        started.set()
        assert gate.wait(30)
        return raw
    monkeypatch.setattr(STO, "read_capture", slow_read)
    got = []
    ts = [threading.Thread(target=lambda: got.append(sess.raw(rid)), daemon=True) for _ in range(2)]
    for t in ts:
        t.start()
    assert started.wait(10)
    c.delete_run(rid)                                               # gone to the Trash while it is read
    gate.set()
    for t in ts:
        t.join(20)
    assert len(n) == 1 and len(got) == 2 and got[0] is got[1]       # one read for both
    assert rid not in sess._raw_cache                               # nothing cached of a run no longer there


def test_the_spectrum_on_another_axis_is_read_off_the_window_s_path_and_the_stored_one_shown_meanwhile(two, monkeypatch):
    c, ids = two
    held, started, real = threading.Event(), threading.Event(), c._columns

    def slow_columns(m, raw, s):
        started.set()
        assert held.wait(30)
        return real(m, raw, s)
    monkeypatch.setattr(c, "_columns", slow_columns)
    c.patch_settings({"thd": {"fscale": "Linear"}})
    now = _soon(lambda: c.results("thd", wait=False))
    assert now != "waited" and now["analysis"] == "as measured"
    assert [r["for"] for r in now["reading"]] == ["axis"]
    assert not now["results"]["graph"]["spectrum"].get("lin")      # the stored columns meanwhile, on their own axis
    r = _read(c, ("axis", f"thd:{ids[1]}"))
    stamp = c.state()["stamps"]["thd"]
    held.set()
    _ended(r)
    assert c.state()["stamps"]["thd"] != stamp                     # its stamp moves when it is in: the window fetches it
    got = c.results("thd", wait=False)
    assert "reading" not in got and got["results"]["graph"]["spectrum"].get("lin") and got["drawnAgain"] is True
    assert c.state()["readsLanded"]["thd"] >= 1


def test_a_past_run_is_drawn_with_the_external_gain_it_was_measured_through_and_zero_where_it_kept_none(two):
    c, ids = two
    got = c.results("thd")
    assert got["measuredWith"] == {"extGain": 0.0} and got["extGainShown"] == 0.0
    c.patch_settings({"thd": {"extGain": 6.0}})
    c.set_analysis("thd", "as measured")
    got = c.results("thd")
    lv = got["results"]["channels"]["L"]["level"]
    card = next(f for f in got["present"]["figures"] if f["id"] == "level")
    assert got["extGainShown"] == 0.0 and abs(card["per"]["L"]["value"] - lv) < 1e-9     # its own 0 dB, not today's 6
    c.set_analysis("thd", "analysed again")
    got = c.results("thd")
    card = next(f for f in got["present"]["figures"] if f["id"] == "level")
    assert got["extGainShown"] == 6.0 and abs(card["per"]["L"]["value"] - (got["results"]["channels"]["L"]["level"] - 6.0)) < 1e-9
    assert "less the +6.0 dB DUT gain" in got["present"]["pageNote"]
    rec = c.session.run_record(ids[1])
    rec["settings"]["thd"].pop("extGain")                        # a run saved before the setting existed
    c.session.update_run(ids[1], settings=rec["settings"])
    c.open_run(ids[1])
    got = c.results("thd")
    assert got["measuredWith"] == {"extGain": None} and got["extGainShown"] == 0.0


def test_a_read_starts_beside_a_live_view(two, monkeypatch):
    """A live view is not a measurement's capture: a saved run opens and is analysed again beside it, as in 0.17.1."""
    c, ids = two
    h = Hold(monkeypatch)
    with c.lock:
        c.live = types.SimpleNamespace(meas="noise", public=lambda: None, apply=lambda o, n: None)
    try:
        c.set_analysis("thd", "analysed again", wait=False)
        assert h.started[0].wait(10)
    finally:
        h.go()
        with c.lock:
            c.live = None


def test_the_window_s_form_answers_at_once_and_then_from_what_the_read_kept(two, monkeypatch):
    from app.controller import ApiError
    c, ids = two
    h = Hold(monkeypatch)
    with pytest.raises(ApiError) as e:
        with c.at_once():
            c.run_results(ids[0], "now")                              # (no measurement: still being read, at once)
    assert e.value.code == "still_reading"
    assert h.started[0].wait(10)
    r = _read(c, ("overlay", ids[0]))
    h.go()
    _ended(r)
    with c.at_once():
        got = _soon(lambda: c.run_results(ids[0], "now"))           # (asked again: from what the read kept, at once)
    assert got != "waited" and got["results"] and len(h.calls) == 1


def test_the_window_s_form_is_told_why_a_read_failed_and_never_made_to_ask_for_ever(two, monkeypatch):
    """An overlay whose analysis fails, asked in the window's form: told to ask again, then told why (once), with one
    analysis made; a request that waits afterwards reads the recording again and is told why itself."""
    from app.controller import ApiError
    c, ids = two
    made = []

    def fails(raw, s):
        made.append(1)
        raise ValueError("no tone found in the band")
    monkeypatch.setitem(E.ANALYSE, "thd", fails)
    with pytest.raises(ApiError) as e:
        with c.at_once():
            c.run_results(ids[0], "now")
    assert e.value.code == "still_reading"
    r = _read(c, ("overlay", ids[0]))
    if r is not None:                                                 # (None: it has ended already)
        _ended(r)
    with pytest.raises(ApiError) as e:
        with c.at_once():
            c.run_results(ids[0], "now")                              # (asked again: why, and nothing read again)
    assert e.value.code == "analysis_failed" and "no tone found in the band" in e.value.message and len(made) == 1
    assert not c.state()["reading"]
    with pytest.raises(ApiError) as e:                                # (a request that waits: read again, told why)
        c.run_results(ids[0], "now")
    assert e.value.code == "analysis_failed" and len(made) == 2
    with c.lock:
        assert not c._reads.kept                                      # (a failure nobody was told to ask for is not kept)


def test_every_wait_has_one_limit_and_then_a_clear_answer(two, monkeypatch):
    from app.controller import ApiError
    c, ids = two
    held, real = threading.Event(), c._columns
    monkeypatch.setattr(c, "_columns", lambda m, raw, s: (held.wait(30), real(m, raw, s))[1])
    c.patch_settings({"thd": {"fscale": "Linear"}})
    monkeypatch.setattr(type(c), "READ_WAIT_S", 0.3)
    try:
        with pytest.raises(ApiError) as e:                            # (an overlay as measured, its columns never read)
            c.run_results(ids[0], "measured")
        assert e.value.status == 503 and e.value.code == "still_reading"
    finally:
        held.set()


def test_a_csv_of_one_project_never_takes_another_s_figures(two, monkeypatch):
    from app.controller import ApiError
    c, ids = two
    real = c.run_results

    def switch_then(*a, **k):                                         # (another project opened while it is read)
        got = real(*a, **k)
        c.new_project("Another", {"dut": "none"})
        return got
    monkeypatch.setattr(c, "run_results", switch_then)
    with pytest.raises(ApiError) as e:
        c.run_csv(ids[0], "now")
    assert e.value.code == "project_changed"
