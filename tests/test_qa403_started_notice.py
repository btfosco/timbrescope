"""QA403.on_started, the notice that an acquisition's samples are flowing (what starts a test file's player in step
with the record): given to the one acquisition it is for, never left on the shared transport; told once; a listener's
fault never breaks an acquisition, on the simulated analyzer as on the real one; and on the real one the listener runs
outside the USB event pump (the transport only stamps the time and signals).

The simulated analyzer only, and the real transport's notice in isolation: no hardware, no sound."""
import threading
import time

import pytest

from qa403 import QA403
from qa403 import transport as T
from qa403.errors import TransferError
from qa403.fake import FakeAnalyzer


def _qa(fake=None):
    fake = fake or FakeAnalyzer(realtime=False, seed=1)
    qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    return fake, qa


def test_the_notice_is_the_acquisitions_own_never_a_field_left_on_the_transport():
    fake, qa = _qa()
    seen = []

    def told(frames, at=None):
        seen.append((frames, getattr(fake, "on_started", None)))
    qa.on_started = told
    qa.record(4096)
    assert seen == [(0, None)]                        # told once, and nothing set on the shared transport


def test_a_listener_that_raises_never_breaks_the_simulated_acquisition():
    fake, qa = _qa()

    def bad(frames, at=None):
        raise RuntimeError("the listener's own fault")
    qa.on_started = bad
    rec = qa.record(4096)                             # as the real transport: the fault is the listener's alone
    assert len(rec.left) == 4096
    assert fake._whole_buffer is False


def test_no_second_notice_during_the_flush_after_a_failed_tone():
    class Failing(FakeAnalyzer):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.n = 0

        def stream(self, out, in_flight=None, **kw):
            self.n += 1
            if self.n == 1:
                started = kw.get("started")
                if started is not None:
                    started(0)
                raise TransferError("the analyzer stopped taking samples")
            return super().stream(out, in_flight, **kw)
    fake, qa = _qa(Failing(realtime=False, seed=1))
    qa.arm(0.0)
    seen = []
    qa.on_started = lambda frames, at=None: seen.append(frames)
    with pytest.raises(TransferError):
        qa.record(4096, tone_hz=1000.0, tone_dbv=-20.0)
    assert seen == [0] and fake.n == 2               # the silent flush after it was told nothing


def test_the_real_transport_stamps_and_signals_and_the_listener_runs_off_the_pump():
    told = []
    pump = threading.current_thread()

    def listener(frames, at=None):
        told.append((frames, at, threading.current_thread() is pump))
        raise RuntimeError("never breaks the acquisition")
    notice = T.StartNotice(listener)
    t0 = time.monotonic()
    notice.signal(2048)                               # what the USB callback does: a stamp and a signal, nothing more
    notice.close()
    assert len(told) == 1
    frames, at, on_pump = told[0]
    assert frames == 2048 and at is not None and t0 <= at <= time.monotonic() and on_pump is False
    notice.signal(2048)                               # once only
    assert len(told) == 1
