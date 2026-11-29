"""A keep-alive exchange and the driver's close: the scratch register's ping (register 0) is one exchange under the
transport's lock, and close marks the driver disconnected under that same lock, so a ping is either over before the
transport closes or never made. A transport opened again after the close (a change of rate, on the simulation's one
transport object) never gets a ping from the driver that let it go: nothing is written to a unit before its serial is
checked."""
import threading

from qa403 import protocol as P
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer


class _Watched:
    """The transport's exchange lock, telling when a thread other than `owner` waits on it."""

    def __init__(self, lock, owner_box, told):
        self._lock, self._owner, self._told = lock, owner_box, told

    def __enter__(self):
        if threading.current_thread() is not self._owner.get("t"):
            self._told.set()
        self._lock.acquire()
        return self

    def __exit__(self, *a):
        self._lock.release()

    def acquire(self, *a, **k):
        if threading.current_thread() is not self._owner.get("t"):
            self._told.set()
        return self._lock.acquire(*a, **k)

    def release(self):
        self._lock.release()


def test_a_ping_under_way_ends_before_the_transport_closes_and_none_reaches_it_after():
    fake = FakeAnalyzer(realtime=False, wiring={"IN L": "OUT L", "IN R": "OUT R"})
    qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    entered, go, seen = threading.Event(), threading.Event(), []
    owner = {}
    fake._io = _Watched(fake._io, owner, go)            # a close that waits on the lock lets the ping go on
    real_write, real_close = fake.write_register, fake.close

    def write(reg, value):
        if reg == P.REG_SCRATCH and threading.current_thread() is owner.get("t"):
            entered.set()
            assert go.wait(5.0)
            seen.append(("ping", fake.is_open))
        return real_write(reg, value)

    def close():
        seen.append(("close", None))
        go.set()                                         # a close that didn't wait: the ping goes on after it
        real_close()
    fake.write_register, fake.close = write, close

    def ping():
        try:
            qa.keepalive()
        except Exception as e:                           # noqa: BLE001  (a ping on a closed transport: said below)
            seen.append(("failed", type(e).__name__))
    a = threading.Thread(target=ping)
    owner["t"] = a
    a.start()
    assert entered.wait(5.0)                             # the ping is under way, inside its exchange
    b = threading.Thread(target=qa.close)
    b.start()
    a.join(5.0)
    b.join(5.0)
    assert not a.is_alive() and not b.is_alive()
    assert seen[0] == ("ping", True), seen               # the ping ended on the open transport, before the close
    assert ("close", None) in seen and ("failed", "Unplugged") not in seen, seen
    # and a keep-alive after the close writes nothing
    fake.write_register = real_write
    writes = []
    fake.write_register = lambda reg, value: (writes.append(reg), real_write(reg, value))[1]
    assert qa.keepalive() is False and writes == []
