"""The characterisation's ending [design 7.6]: its figures are kept beside the unit's baselines in one file, read,
merged and written whole; a baseline can't be forgotten while the characterisation runs (since 0.53.0: 409 busy, its
relock figure is what the wait in force follows; docs/api.md, DELETE /api/v1/baseline); and the job ends only once its outputs are
disarmed and a prompted run's hookup withdrawn, so no other job starts on the old confirmation nor is disarmed by the
old job (docs/api.md, the characterisation's completion).

Demo mode only: a Controller over the simulated analyzer."""
import threading
import time

import pytest

import dac.native as N
from app import baseline as BL
from app import characterise as CH
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from conftest import char_confirm  # noqa: E402

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -12.0, "range": 6}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Ending")
    c.patch_settings(QUICK)
    c.patch_settings({"path": {"mode": "Unbalanced"}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _wait(c, jid, states, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def _characterise(c, started=None):
    job = c.characterise(by="test", steps=["loopback"], confirm=char_confirm(c))
    if started is not None:
        started(job["id"])
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(c, job["id"], ("running", "done", "failed", "cancelled"))


def test_a_baseline_is_not_forgotten_while_the_figures_are_kept(ctl, monkeypatch):
    serial, rate = ctl.qa.info.serial, int(ctl.qa.sample_rate)
    wiring = ST.wiring(ctl.settings["path"])["in"]
    allb = ctl.store.baselines()
    allb.setdefault(serial, {})[BL.key(rate, wiring)] = {"at": "earlier", "serial": serial, "rate": rate,
                                                         "wiring": wiring}
    ctl.store.save_baselines(allb)
    ctl._baselines = None
    assert ctl.baseline()["baseline"] is not None
    real = BL._write_all
    seen = {}

    def write_all(store_or_path, allb):
        # the figures read and merged, about to be written: the baseline is forgotten now, from another thread
        if "t" not in seen:
            def forget():
                try:
                    seen["forgot"] = ctl.forget_baseline()
                except ApiError as e:
                    seen["forgot"] = (e.status, e.code)
            seen["t"] = threading.Thread(target=forget)
            seen["t"].start()
            seen["t"].join(1.0)
        return real(store_or_path, allb)
    monkeypatch.setattr(BL, "_write_all", write_all)
    j = _characterise(ctl)
    assert j["state"] == "done", j
    seen["t"].join(10.0)
    assert seen.get("forgot") == (409, "busy")            # refused while the run holds the analyzer
    after = ctl.store.baselines()
    assert BL.key(rate, wiring) in (after.get(serial) or {}), "the baseline was removed during the run"
    assert CH.kept(ctl.store, rate, wiring, unit=serial) is not None      # the new figures are kept


class _Lock:
    """The controller's lock, telling when a thread lets go of it altogether."""

    def __init__(self, inner, on_free):
        self._inner, self._on_free, self._depth = inner, on_free, threading.local()

    def acquire(self, *a, **kw):
        ok = self._inner.acquire(*a, **kw)
        if ok:
            self._depth.n = getattr(self._depth, "n", 0) + 1
        return ok

    def release(self):
        self._depth.n -= 1
        self._inner.release()
        if self._depth.n == 0:
            self._on_free()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *a):
        self.release()


def test_no_job_starts_between_the_characterisation_and_its_cleanup(ctl):
    state = {}

    def on_free():
        jid = state.get("jid")
        job = ctl.jobs.get(jid) if jid else None
        if (job is None or "tried" in state or threading.current_thread() is not job.thread or not job.results
                or job.done.is_set()):
            return
        # the figures are kept and the job's own lock let go, its outputs not yet disarmed nor its hookup withdrawn:
        # a tone job asked for now must not start
        state["tried"] = True
        try:
            ctl.run("thd")
            state["got"] = "started"
        except ApiError as e:
            state["got"] = e.code
    ctl.lock = _Lock(ctl.lock, on_free)
    j = _characterise(ctl, started=lambda jid: state.setdefault("jid", jid))
    assert j["state"] == "done", j
    assert state.get("tried"), "the characterisation's ending was never reached"
    assert state["got"] == "busy", state
    # the prompted characterisation left the bench rewired: the hookup must be confirmed afresh before a tone plays
    assert ctl.hookup is None
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "hookup_not_confirmed"
