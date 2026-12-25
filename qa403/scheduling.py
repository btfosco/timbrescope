"""The turn a live session's threads get beside the rest of the program and beside other programs (qa403.live).

Two things, both for the process this runs in, neither needing anything installed or any right: how soon the interpreter
takes its lock from a thread that computes (quick_turns), and the class macOS schedules one thread in (user_interactive)."""
from __future__ import annotations

import contextlib
import ctypes
import sys
import threading
from typing import Iterator

# A thread that wants the interpreter's lock waits this long for one that computes in Python: 5 ms by default, and one
# transfer needs several such turns in the 10.7 ms it lasts at 192 kHz. Beside a thread of plain Python the simulated
# stream ran dry 98 times in 8 s at 5 ms, and never at this.
SWITCH_S = 0.0005
QOS_CLASS_USER_INTERACTIVE = 0x21                      # <sys/qos.h>

_lock, _sessions = threading.Lock(), 0
_was = _ours = 0.0                                     # the interval before the first session, and the one set for it


@contextlib.contextmanager
def quick_turns() -> Iterator[None]:
    """The interpreter's switch interval at SWITCH_S while any session is in here (it is one figure for the whole process),
    and what it was again after the last, unless something else has set it meanwhile: then that stands."""
    global _sessions, _was, _ours
    counted = False
    try:
        with _lock:
            _sessions += 1
            counted = True
            if _sessions == 1:
                _was = _ours = sys.getswitchinterval()
                sys.setswitchinterval(SWITCH_S)
                _ours = sys.getswitchinterval()
        yield
    finally:
        if counted:
            with _lock:
                _sessions -= 1
                if not _sessions and sys.getswitchinterval() in (_ours, SWITCH_S):
                    sys.setswitchinterval(_was)


def user_interactive() -> bool:
    """Ask macOS to schedule the calling thread as one a person waits on. False, and nothing else, where it can't be had."""
    try:
        ask = ctypes.CDLL(None).pthread_set_qos_class_self_np
        ask.argtypes, ask.restype = (ctypes.c_uint, ctypes.c_int), ctypes.c_int
        return ask(QOS_CLASS_USER_INTERACTIVE, 0) == 0
    except Exception:                                  # noqa: BLE001  (another system, or refused: as it was)
        return False
