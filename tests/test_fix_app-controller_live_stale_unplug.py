"""A Live reader whose session fails as Stop or Disconnect ends it (its block read failing with Unplugged once the
session is stopping) waits for the controller's lock no longer than the session is current: Stop returns at once
rather than after the three seconds it gives the reader to end, and the stale failure is not published afterwards:
the hookup confirmed stays confirmed, the analyzer stays connected, nothing says it was lost and no looking for it
starts (the stop-aware locking of LiveBench._lock_unless_stopped; the program's own).

Demo mode only: a Controller over the simulated analyzer, nothing played to the computer's audio devices."""
import threading
import time

import pytest

import dac.native as N
from app.controller import Controller
from app.store import Store
from qa403 import Unplugged
from qa403 import live as L


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Stale")
    c.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0}})
    c.connect()
    c.reconnect_demo = True                            # a stale loss would start the looking: let it, to be seen
    yield c
    c.shutdown()


def _fails_when_stopped(monkeypatch):
    """Every block read after the test says so waits for the session to be stopping, then fails as an unplugged one."""
    go, failed = threading.Event(), threading.Event()
    real = L.LiveSession.next_block

    def next_block(self, timeout=None):
        if not go.is_set():
            return real(self, timeout)
        end = time.monotonic() + 10
        while not self._stopping and time.monotonic() < end:
            time.sleep(0.005)
        failed.set()
        raise Unplugged("the transfer failed: the analyzer stopped answering")
    monkeypatch.setattr(L.LiveSession, "next_block", next_block)
    return go, failed


def _live(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.live_start("noise")
    end = time.monotonic() + 30
    while ctl.live is None or ctl.live.session is None:
        assert time.monotonic() < end, "live never started"
        time.sleep(0.01)
    return ctl.live


def _not_lost(ctl, lv):
    lv.reader.join(5)
    assert not lv.reader.is_alive()
    time.sleep(0.1)
    assert ctl.qa is not None and ctl.qa.connected
    assert ctl.hookup is not None, "a stale failure withdrew the hookup"
    assert ctl.error is None, ctl.error
    assert ctl._reconnect is None or not ctl._reconnect.is_alive()
    assert not any("Lost the analyzer" in e.get("text", "") for e in ctl.log())


def test_stop_returns_at_once_and_a_stale_unplug_is_not_published(ctl, monkeypatch):
    go, failed = _fails_when_stopped(monkeypatch)
    lv = _live(ctl)
    go.set()
    time.sleep(0.2)                                    # the reader is in its block read
    t0 = time.monotonic()
    ctl.live_stop()
    took = time.monotonic() - t0
    assert failed.is_set()
    assert took < 1.5, f"Stop took {took:.1f} s: the reader held it waiting for the lock"
    _not_lost(ctl, lv)


def test_a_session_that_fails_on_its_own_still_says_the_analyzer_was_lost(ctl, monkeypatch):
    go = threading.Event()
    real = L.LiveSession.next_block

    def next_block(self, timeout=None):
        if go.is_set():
            raise Unplugged("the transfer failed: the analyzer stopped answering")
        return real(self, timeout)
    monkeypatch.setattr(L.LiveSession, "next_block", next_block)
    ctl.reconnect_demo = False
    lv = _live(ctl)
    go.set()
    lv.reader.join(10)
    assert not lv.reader.is_alive()
    assert lv.error and ctl.hookup is None
    assert any("Lost the analyzer" in e.get("text", "") for e in ctl.log())
