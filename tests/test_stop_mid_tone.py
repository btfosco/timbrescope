"""A Stop while a tone plays: the tone stops at once (the rest of it is never handed to the analyzer), and the run ends
as a Stop always has: cancelled, with what was read before it kept where the measurement keeps what it has (readings by
hand, a sweep), and a recipe's earlier steps kept.

Demo mode only: the simulated analyzer, unpaced; nothing is played to the computer's audio devices."""
import pytest

import dac.native as N
from app import engine as E
from app import imd as I
from app import settings as ST
from app.controller import Controller
from app.store import Store
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _controller(tmp_path, **settings):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("Stop")
    c.patch_settings(dict({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}}, **settings))
    c.connect()
    c.qa.settle_s = 0.0
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    return c


def _stop_in_a_tone(c, when):
    """Press Stop two chunks into the first tone handed over once when() holds; the chunks sent after it, counted."""
    seen = {"after": 0, "stopped": False}

    def hook(i):
        if seen["stopped"]:
            seen["after"] += 1
        elif when() and i == 2:
            seen["stopped"] = True
            c.cancel_job(c.job.id)
    c.qa.transport.on_chunk = hook
    return seen


def test_a_stop_during_a_reading_by_hand_keeps_the_readings_before_it(tmp_path):
    c = _controller(tmp_path, trend={"by": "By hand", "what": "Volume, o'clock", "fft": 8192, "level": -10.0})
    n = len(c.runs())
    typed = []
    seen = _stop_in_a_tone(c, lambda: len(typed) == 3)
    job = c.run("trend")
    for _ in range(10):
        j = c.wait_job(job["id"], 60)
        if j["state"] != "waiting":
            break
        typed.append(str(8 + 2 * len(typed)))
        c.continue_job(j["id"], by="the test", answer=typed[-1])
    assert seen["stopped"] and seen["after"] == 0
    assert j["state"] == "cancelled", j
    assert len(c.runs()) == n + 1                                   # the run is kept, cut short
    r = c.results("trend")["results"]
    assert r["hand"]["labels"] == ["8", "10"] and r["stopped"] == "cancelled"


def test_a_stop_during_a_sweeps_step_keeps_the_steps_before_it():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "SMPTE", "mode": "Sweep", "from": -50, "to": -10, "step": 10,
                                                  "fft": 32768, "floor": "Off"}})
    asked = {"stop": False}
    streams = []

    def hook(i):
        if i == 0:
            streams.append(1)
        if len(streams) == 3 and i == 2:                           # the third step's tone, part way
            asked["stop"] = True
            qa.disarm()
    fake.on_chunk = hook
    raw = I.acquire(E.Ctx(qa, s, should_stop=lambda: asked["stop"]))
    assert raw.meta["cancelled"] is True and raw.meta["stopped"].startswith("cancelled"), raw.meta
    assert len(I.analyse(raw, s)["steps"]) == 2
    qa.close()


def test_a_stop_during_a_recipes_step_keeps_the_steps_before_it(tmp_path):
    c = _controller(tmp_path)
    rid = c.save_recipe({"name": "Two", "steps": [{"meas": "thd", "name": "One"}, {"meas": "thd", "name": "Two"}]})["id"]
    n = len(c.runs())
    seen = _stop_in_a_tone(c, lambda: len(c.runs()) == n + 1)
    job = c.run_recipe(rid)
    j = c.wait_job(job["id"], 120)
    assert seen["stopped"] and seen["after"] == 0
    assert j["state"] == "cancelled" and not j.get("error"), j
    assert len(c.runs()) == n + 1                                   # the first step's run kept


# ---- the driver itself: nothing more handed over once the outputs are disarmed ----------------------------------------

def test_the_stop_is_asked_while_it_waits_for_a_slot_and_while_it_drains():
    """The USB transport (it can't run here without the analyzer): read from its source."""
    import inspect
    from qa403 import transport as T
    body = inspect.getsource(T.UsbTransport._stream)
    wait_loop = body.split("while not free_out.acquire")[1].split("t_out, t_in")[0]
    drain = body.split("while not finished.wait")[1].split("finally:")[0]
    assert "stopped(i)" in wait_loop and "stopped(" in drain
    # the last check and the submit are one step with respect to a disarm: both under the gate a disarm takes
    gate = body.split("for i, chunk in enumerate(chunks):")[1].split("frames = ")[0]
    assert "with held" in gate and gate.index("with held") < gate.index("stop_asked()") < gate.index("submit(t_out)")


def test_a_disarm_waits_for_a_chunk_being_handed_over():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0)
    assert hasattr(qa, "arm_gate")
    with qa.arm_gate:                    # a chunk being handed over: a disarm from another thread waits for it
        import threading
        t = threading.Thread(target=qa.disarm)
        t.start()
        t.join(0.2)
        assert t.is_alive() and qa.ceiling_dbv == 0.0
    t.join(2)
    assert not t.is_alive() and qa.ceiling_dbv is None
    qa.close()
