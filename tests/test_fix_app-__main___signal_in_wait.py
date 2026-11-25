"""The headless app's stop signal arriving while the main thread is inside the quit event's own wait.

threading.Event.wait holds the event's (plain, not re-entrant) lock for a moment on its way in and out of the wait. A
Python signal handler runs on the main thread, so a handler that sets that same event at that moment waits for a lock
its own thread holds, for ever: no shutdown, the analyzer never let go. The child below makes that moment certain (the
signal is sent while the lock is held) and the app must still stop, say why, shut down and exit within the deadline."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CHILD = r'''
import os, signal, sys, threading, time
import app.__main__ as M

class Ctl:
    said = False
    def stopping(self, cause):                  # said once, the first cause, as the controller does
        if not self.said:
            self.said = True
            print("STOPPING", cause, flush=True)
    def shutdown(self):
        print("SHUTDOWN", flush=True)
    def stopped(self, code):
        print("STOPPED", code, flush=True)

class QuitEvent(threading.Event):
    """An Event whose first wait has the stop signal delivered while the event's lock is held, as it is for a moment
    in every wait."""
    sent = False
    def wait(self, timeout=None):
        if not self.sent:
            self.sent = True
            with self._cond:
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(0.2)                 # the handler runs here, the lock held
        return super().wait(timeout)

class Srv:
    def __init__(self):
        self.ctl, self.quit_event = Ctl(), QuitEvent()
    def stop(self):
        print("SERVER STOPPED", flush=True)

srv = Srv()
code = M._headless(srv)
M._shut_down(srv.ctl, srv, "the API's loop ended", code)
sys.stdout.flush()
os._exit(code)
'''


def test_a_stop_signal_while_the_quit_event_s_lock_is_held_still_shuts_the_app_down(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen([sys.executable, "-c", CHILD], cwd=str(tmp_path), env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        out, _ = p.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        raise AssertionError("the app hung on a stop signal taken inside the quit event's wait:\n" + out)
    assert p.returncode == 0, out
    lines = [ln for ln in out.splitlines() if ln.split(" ", 1)[0] in ("STOPPING", "SHUTDOWN", "SERVER", "STOPPED")]
    assert lines == ["STOPPING a signal to stop (SIGTERM)", "SHUTDOWN", "SERVER STOPPED", "STOPPED 0"], out
