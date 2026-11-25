"""A job is seen to have ended only once its ending is done, even when a step of that ending fails: docs/api.md (the
hookup lapses when the bench changes; a job's end is its `done`), and the ending kept under the controller's lock from
the moment the job's end is set (the program's own way).

- A failure between setting the job's end and taking the lock over (a recipe's end notes) never lets another thread
  see the job ended while its ending is still to come.
- A failure keeping the recipe run (the project's file not written) still withdraws the hookup the bench change made
  stale and ends the job, so a waiter is answered at once.

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import threading

from app.controller import Controller
from app.store import Store
from qa403.fake import FakeAnalyzer

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0, "range": 6, "xtalk": "Off"},
         "noise": {"fft": 8192, "range": 0}}


def _controller(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    c.new_project("Endings", {"dut": "device"})
    c.patch_settings(QUICK)
    c.connect()
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    return c


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def _finish(c, jid, timeout=5.0):
    for _ in range(10):
        j = c.wait_job(jid, timeout)
        if j["state"] != "waiting":
            return j
        c.continue_job(jid, by="the test")
    return j


def test_a_failing_end_note_never_shows_the_job_ended_before_its_ending(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    try:
        rid = c.save_recipe({"name": "Noise only", "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False}]})["id"]
        _confirm(c)
        seen, failed = [], threading.Event()

        def broken_notes(job):
            failed.set()
            raise RuntimeError("the note couldn't be made")
        monkeypatch.setattr(c, "_end_notes", broken_notes)
        disarm = c.qa.disarm

        def watched_disarm(*a, **k):
            # the worker's disarm as it handles the failure: another thread looks at the job meanwhile
            if threading.current_thread().name == "qa403-app-job" and failed.is_set() and not seen:
                job = c.job

                def look():
                    seen.append((c.job_info(job.id)["state"], job.done.is_set()))
                t = threading.Thread(target=look, daemon=True)
                t.start()
                t.join(0.5)
                if not seen:
                    seen.append("held")
            return disarm(*a, **k)
        c.qa.disarm = watched_disarm
        job = c.run_recipe(rid, show=False)
        j = _finish(c, job["id"], 30)
        assert j["state"] == "failed", j
        assert seen, "the worker never disarmed after the failure"
        for s in seen:
            assert s == "held" or s[0] in ("running", "waiting") or s[1], f"the job was seen ended before its ending: {s}"
    finally:
        c.shutdown()


def test_a_recipe_run_not_kept_still_withdraws_the_hookup_and_ends_the_job(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    try:
        rid = c.save_recipe({"name": "Into 4", "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False},
            {"meas": "thd", "name": "Into 4", "load": 4.0, "settings": {"thd": {"wave": "Sine", "fft": 8192}}, "limit": False}]})["id"]
        _confirm(c)

        def not_kept(job, state=None):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(c, "_keep_recipe_run", not_kept)
        job = c.run_recipe(rid, show=False)
        j = _finish(c, job["id"], 5)
        assert c.jobs[job["id"]].done.is_set(), "the job never ended: a waiter waits out its time"
        assert j["state"] == "failed" and "No space left on device" in (j.get("error") or ""), j
        assert not c.hookup_info()["confirmed"]          # withdrawn as it ended: the bench was changed
    finally:
        c.shutdown()
