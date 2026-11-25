"""The guard tests of test_dac_sim_sink clean up after themselves without signalling a bare process number once their
guard is known to be gone: by then the system may have handed that number to an unrelated process. The tests are run
here with the module's `os` replaced by one whose probe says a number is in use again once its process is gone, and
which records, instead of sending, any signal aimed at such a number (the program's own check)."""
import os
import signal

import test_dac_sim_sink as mod


class _ReusedPids:
    """`os` as the test module sees it, except kill: once a process is gone and has been reported gone `grace` times,
    its number is reported as running again (reused), and a signal sent to such a number is recorded, not sent."""

    def __init__(self, grace):
        self.grace = grace
        self.reported = {}
        self.gone_seen = set()
        self.sent = []

    def __getattr__(self, name):
        return getattr(os, name)

    def _really_gone(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False

    def kill(self, pid, sig):
        if pid in self.gone_seen:
            if sig != 0:
                self.sent.append((pid, sig))
                self.gone_seen.discard(pid)               # the unrelated process would now be dead
                self.gone_seen.add(-pid)
            return None
        if -pid in self.gone_seen:
            raise ProcessLookupError(pid)
        if self._really_gone(pid):
            if self.reported.get(pid, 0) >= self.grace:
                self.gone_seen.add(pid)
                return self.kill(pid, sig)
            self.reported[pid] = self.reported.get(pid, 0) + 1
            raise ProcessLookupError(pid)
        return os.kill(pid, sig)


def test_the_clean_close_test_sends_no_signal_to_its_reaped_guards_number(tmp_path, monkeypatch):
    fake = _ReusedPids(grace=0)
    monkeypatch.setattr(mod, "os", fake)
    mod.test_a_clean_close_restores_removes_the_record_and_dismisses_the_guard(tmp_path)
    assert fake.sent == []


def test_the_crash_test_sends_no_signal_to_its_guards_number_once_seen_gone(tmp_path, monkeypatch):
    fake = _ReusedPids(grace=2)                              # the body's own wait sees it gone
    monkeypatch.setattr(mod, "os", fake)
    mod.test_after_a_guarded_session_is_killed_the_guard_leaves_the_state_file_as_found(tmp_path)
    assert [s for s in fake.sent if s[1] == signal.SIGKILL] == []
