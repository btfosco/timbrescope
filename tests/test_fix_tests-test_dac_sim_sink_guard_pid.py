"""The crash-case cleanup of the guard test in test_dac_sim_sink must never signal the guard by its bare process
number once the guard may have left: the guard is the crashed session's child, so once that session is killed the
guard applies its record, leaves, and is reaped by the system, and its number may at once be another process's. The
test's own rule; the guard's behaviour is [design 4.1]."""
import os
import signal
import subprocess
import time

import pytest

import test_dac_sim_sink as mod


class _Forced(Exception):
    pass


def _gone(pid, real_kill):
    try:
        real_kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_crash_cleanup_sends_no_signal_to_a_guard_number_that_may_be_another_process(tmp_path, monkeypatch):
    real_kill, real_popen = os.kill, subprocess.Popen
    children, late = [], []
    child_killed = []

    class Popen(real_popen):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            children.append(self)

    def kill(pid, sig):
        child = children[0] if children else None
        if child is not None and pid == child.pid:
            if sig == signal.SIGKILL:
                child_killed.append(True)
            return real_kill(pid, sig)
        if sig != 0 and child_killed:                            # a guard's number, its session dead
            late.append((pid, sig))                              # recorded, never sent: it may be anyone's now
            return None
        return real_kill(pid, sig)

    def alive(pid):
        if child_killed:                                         # the session is dead: its guard leaves, is reaped,
            t0 = time.monotonic()                                # and its number is taken by another process
            while not _gone(pid, real_kill) and time.monotonic() - t0 < 10:
                time.sleep(0.02)
            return True
        return not _gone(pid, real_kill)

    calls = []

    def records(sink):                                           # the test fails after the guard is up
        calls.append(1)
        raise _Forced()

    monkeypatch.setattr(subprocess, "Popen", Popen)
    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(mod, "_alive", alive)
    monkeypatch.setattr(mod, "_records", records)
    with pytest.raises(_Forced):
        mod.test_after_a_guarded_session_is_killed_the_guard_leaves_the_state_file_as_found(tmp_path)
    monkeypatch.undo()
    assert calls and children and children[0].returncode is not None
    assert late == [], f"signalled a guard number after its session was killed: {late}"
