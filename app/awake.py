"""The app kept from App Nap while it listens. macOS slows an app whose window is covered and that plays nothing, and a run
that listens has to take what the analyzer sends as it comes. The same hold as the window's self-test takes
(app.__main__, _self_test_stays_out_of_the_way), for the length of one job. It doesn't keep the computer from sleeping."""
from __future__ import annotations

import contextlib
from typing import Iterator


@contextlib.contextmanager
def awake(why: str) -> Iterator[None]:
    """No App Nap in here; where the system's call isn't to be had, nothing happens and nothing fails."""
    info = hold = None
    try:
        import Foundation
        info = Foundation.NSProcessInfo.processInfo()
        hold = info.beginActivityWithOptions_reason_(Foundation.NSActivityUserInitiatedAllowingIdleSystemSleep, why)
    except Exception:                                  # noqa: BLE001  (a precaution: the job runs all the same)
        pass
    try:
        yield
    finally:
        if hold is not None:
            try:
                info.endActivity_(hold)
            except Exception:                          # noqa: BLE001
                pass
