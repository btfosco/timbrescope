"""What plays, and when it stops: the hookup lapsing while live, while the tone between runs plays and between the
measurements of a sequence; the path measured with nothing a run set left on the driver; Stop disarming at once; and
the words that promise a limit saying only what the app keeps to."""
import math
import threading
import time

import pytest

from app import engine as E
from app.controller import Controller
from app.store import Store
from qa403 import QA403
from qa403 import sweep as SW
from qa403.fake import FakeAnalyzer

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -30.0, "range": "Auto"},
         "fr": {"len": 65536, "level": -6.0, "range": 6}, "noise": {"fft": 8192, "range": 0}}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path, config_dir=tmp_path), demo=True, fake_realtime=False)
    c.new_project("Safety")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def playing(c):
    return c.live is not None and c.live.session is not None and c.live.session.running


def wait_live(c, timeout=10.0):
    t = time.monotonic() + timeout
    while time.monotonic() < t and not playing(c):
        time.sleep(0.02)
    return playing(c)


# -- live: the hookup lapsing stops it, and a restart never plays without it (safety-2) -------------------------------

@pytest.mark.parametrize("patch", [{"path": {"pad": 40}}, {"session": {"ceiling": 12.0}}])
def test_live_stops_when_the_hookup_lapses(ctl, patch):
    confirm(ctl)
    ctl.live_start("thd")
    assert wait_live(ctl)
    out = ctl.patch_settings(patch)
    assert not ctl.hookup_info()["confirmed"]
    assert out["liveStopped"] and "hookup" in out["liveStopped"]
    assert ctl.live is None and not ctl.qa.armed
    ctl.patch_settings({"thd": {"fft": 16384}})                    # what restarted live before: nothing to restart now
    assert ctl.live is None and not ctl.qa.armed


@pytest.mark.parametrize("group,key,away", [("session", "device", "Another amplifier"), ("path", "chan", "Left"),
                                             ("path", "mode", "Unbalanced"), ("session", "load", 8.0)])
@pytest.mark.parametrize("back", ["by hand", "by undo"])
def test_a_setting_put_back_doesnt_bring_the_confirmation_back(ctl, group, key, away, back):
    # the confirmation covers the hookup it was given for: once the settings need another it is gone, and putting the
    # setting back, by hand or by Undo, needs a new one before anything plays
    ctl.patch_settings({"session": {"dut": "device", "device": "Phono stage"}})
    confirm(ctl)
    was = ctl.settings[group][key]
    ctl.patch_settings({group: {key: away}})
    assert not ctl.hookup_info()["confirmed"]
    if back == "by hand":
        ctl.patch_settings({group: {key: was}})
    else:
        ctl.undo()
    assert ctl.settings[group][key] == was
    h = ctl.hookup_info()
    assert h["confirmed"] is False and h["confirmedBy"] is None
    with pytest.raises(Exception) as e:
        ctl.run("thd")
    assert getattr(e.value, "code", None) == "hookup_not_confirmed"
    lapsed = [x["text"] for x in ctl.log() if x["kind"] == "hookup" and "Hookup confirmation lapsed" in x["text"]]
    assert len(lapsed) == 1, lapsed


def test_live_listening_never_starts_a_tone_without_the_hookup(ctl):
    ctl.patch_settings({"thd": {"wave": "Off: listen only"}})
    ctl.live_start("thd")                                          # listening needs no hookup
    assert wait_live(ctl)
    out = ctl.patch_settings({"thd": {"wave": "Sine"}})            # the tone turned on: a restart, which would play
    assert out["liveStopped"] and "hookup" in out["liveStopped"]
    assert ctl.live is None and not ctl.qa.armed


def test_live_carries_on_through_a_change_that_keeps_the_hookup(ctl):
    confirm(ctl)
    ctl.live_start("thd")
    assert wait_live(ctl)
    out = ctl.patch_settings({"thd": {"fft": 16384}})
    assert out["liveStopped"] is None and wait_live(ctl) and ctl.qa.armed
    ctl.live_stop()


# -- the tone kept between runs (safety-3) ---------------------------------------------------------------------------

def idle_after_a_run(c):
    c.patch_settings({"analyzer": {"idle": "Keep playing"}})
    confirm(c)
    j = c.run("thd")
    assert c.wait_job(j["id"], 60)["state"] == "done"
    assert c.idle is not None and c.idle.running and c.qa.armed


@pytest.mark.parametrize("patch", [{"path": {"mode": "Unbalanced"}}, {"session": {"dut": "device", "device": "Other amp", "load": 8.0}},
                                   {"path": {"pad": 20}}, {"path": {"chan": "Left"}}, {"thd": {"wave": "Off: listen only"}},
                                   {"thd": {"level": -10.0}}, {"thd": {"freq": 100.0}}])
def test_the_tone_between_runs_stops_when_its_page_or_the_hookup_changes(ctl, patch):
    idle_after_a_run(ctl)
    ctl.patch_settings(patch)
    assert ctl.idle is None and not ctl.qa.armed


def test_the_tone_between_runs_carries_on_through_other_changes(ctl):
    idle_after_a_run(ctl)
    ctl.patch_settings({"thd": {"avg": 2}, "noise": {"fft": 16384}})
    assert ctl.idle is not None and ctl.idle.running and ctl.qa.armed
    ctl.outputs_off()


# -- the tone between runs follows only a Level & distortion run, never on the jig nor past a rating (safety2-8) ------

@pytest.fixture
def bench(tmp_path):
    """A demo controller on a given simulated device, Keep playing set, the hookup confirmed."""
    made = []

    def make(device, patch=None):
        c = Controller(Store(tmp_path / str(len(made)), config_dir=tmp_path / f"cfg{len(made)}"), demo=True, fake_realtime=False)
        made.append(c)
        c.new_project("Idle")
        c.patch_settings({"analyzer": {"demoDevice": device, "settle": 0.1, "idle": "Keep playing"}})
        if patch:
            c.patch_settings(patch)
        c.connect()
        confirm(c)
        return c
    yield make
    for c in made:
        c.outputs_off()
        c.shutdown()


def silent_after(c, meas, because):
    j = c.wait_job(c.run(meas)["id"], 180)
    assert j["state"] == "done", j
    assert c.idle is None and c.status()["outputOn"] is None and not c.qa.armed
    said = [x["text"] for x in c.log() if x["kind"] == "outputs" and "tone between runs wasn't started" in x["text"]]
    assert said and because in said[-1], said
    return j


def test_no_tone_between_runs_after_an_impedance_run_on_the_jig(bench):
    c = bench("Loudspeaker driver", {"imp": {"level": -20.0, "len": 65536}})
    assert c.settings["session"]["dut"] == "jig"
    silent_after(c, "imp", "the impedance jig is connected")


def test_no_tone_between_runs_after_a_run_that_played_nothing(bench):
    c = bench("Push-pull amp", {"session": {"loadWatts": 5.0}, "noise": {"fft": 8192}})
    silent_after(c, "noise", "the run before it was Noise & hum")


def test_no_tone_between_runs_after_a_maximum_output_search(bench):
    c = bench("Push-pull amp", {"maxout": {"fft": 8192}})
    silent_after(c, "maxout", "the run before it was Maximum output")


def test_the_tone_between_runs_follows_a_level_and_distortion_run_at_its_level(bench):
    c = bench("Loopback", {"thd": {"fft": 8192, "level": -20.0, "range": "Auto"}})
    j = c.wait_job(c.run("thd")["id"], 120)
    assert j["state"] == "done"
    assert c.idle is not None and c.idle.running and c.qa.armed
    assert c.idle._tone[1] == pytest.approx(-20.0)
    assert c.status()["outputOn"]


def test_no_tone_between_runs_at_a_level_the_run_showed_too_much_for_the_load(bench):
    c = bench("Push-pull amp", {"session": {"loadWatts": 1.0}, "thd": {"fft": 8192, "level": 0.0, "range": "Auto"}})
    assert c.settings["session"]["load"] == 8.0
    j = silent_after(c, "thd", "the run's level took the output past the 1 W the 8 Ω load is rated for")
    assert any(k["level"] == "bad" and "rated for" in k["text"] for k in j["results"][-1]["checks"])


# -- a sequence: each measurement plays only by the hookup confirmed (safety-4) -------------------------------------

def test_a_sequence_plays_nothing_more_once_the_hookup_lapses(ctl, monkeypatch):
    confirm(ctl)
    noise = E.ACQUIRE["noise"]

    def noise_then_pad(ctx):                                       # the attenuator typed while noise runs
        ctl.patch_settings({"path": {"pad": 40}})
        return noise(ctx)
    monkeypatch.setitem(E.ACQUIRE, "noise", noise_then_pad)
    tones = []
    record = ctl.qa.record

    def spy(n, **kw):
        if kw.get("tone_dbv") is not None:
            tones.append((kw["tone_dbv"], ctl.qa.pad_db))
        return record(n, **kw)
    ctl.qa.record = spy
    j = ctl.run_sequence(["noise", "thd"])
    j = ctl.wait_job(j["id"], 60)
    assert j["state"] != "done" and "hookup" in (j.get("error") or "")
    assert tones == [] and len(j["runIds"]) == 1                    # noise kept; thd never played


# -- measuring the path: the probe as asked, whatever a run left on the driver (safety-5) ----------------------------

def test_measuring_the_path_plays_its_probe_as_asked_after_a_run_through_a_pad(ctl):
    ctl.patch_settings({"path": {"pad": 40}})
    confirm(ctl)
    j = ctl.run("thd")
    assert ctl.wait_job(j["id"], 60)["state"] == "done" and ctl.qa.pad_db == 40
    # the pad measured with it in the loop (the simulated bench has it fitted, as the page says): it reads 40 dB
    got = ctl.measure_path("pad", by="the test")
    assert got["applied"]["pad"] == pytest.approx(40.0, abs=0.05)
    ctl.patch_settings({"path": {"pad": 40}})
    j = ctl.run("thd")
    assert ctl.wait_job(j["id"], 60)["state"] == "done" and ctl.qa.pad_db == 40
    ctl.patch_settings({"path": {"pad": 0}})                       # the pad taken out; a divider measured next
    confirm(ctl)
    played = []
    record = ctl.qa.record

    def spy(n, **kw):
        played.append((kw.get("tone_dbv"), ctl.qa.pad_db, tuple(ctl.qa.ext_db)))
        return record(n, **kw)
    ctl.qa.record = spy
    ctl.measure_path("divider", by="the test")
    assert played == [(-20.0, 0.0, (0.0, 0.0))]                    # -20 dBV played as -20 dBV, read as heard
    assert ctl.qa.output_range < 8 and not ctl.qa.armed


# -- Stop disarms at once (safety-6), and a stopped job ends cancelled (safety-9) -------------------------------------

def held_job(c, monkeypatch, meas, start):
    """Start `meas` with its acquisition held until the test lets it go: (job, entered, go)."""
    entered, go = threading.Event(), threading.Event()
    real = E.ACQUIRE[meas]

    def held(ctx):
        entered.set()
        assert go.wait(10)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, meas, held)
    j = start()
    assert entered.wait(10)
    return j, entered, go


@pytest.mark.parametrize("how", ["outputs_off", "cancel_job"])
def test_stop_disarms_the_outputs_at_once_and_the_job_ends_cancelled(ctl, monkeypatch, how):
    confirm(ctl)
    j, _, go = held_job(ctl, monkeypatch, "fr", lambda: ctl.run("fr"))
    assert ctl.qa.armed
    ctl.outputs_off() if how == "outputs_off" else ctl.cancel_job(j["id"])
    assert not ctl.qa.armed                                        # at once, not when the block has played out
    go.set()
    j = ctl.wait_job(j["id"], 60)
    assert j["state"] == "cancelled" and j["runIds"] == []


def test_a_one_block_measurement_stopped_as_it_plays_ends_cancelled(ctl, monkeypatch):
    confirm(ctl)
    real = E.ACQUIRE["fr"]
    holder = {}

    def stopped_as_it_plays(ctx):                                  # Stop pressed while the block plays: it plays out
        raw = real(ctx)
        holder["job"].cancel.set()
        return raw
    monkeypatch.setitem(E.ACQUIRE, "fr", stopped_as_it_plays)
    j = ctl.run("fr")
    holder["job"] = ctl.jobs[j["id"]]
    j = ctl.wait_job(j["id"], 60)
    assert j["state"] == "cancelled" and j["runIds"] == []


def test_stop_ends_a_repeat_done_with_its_last_whole_pass(ctl, monkeypatch):
    confirm(ctl)
    real = E.ACQUIRE["fr"]
    passes = []
    entered, go = threading.Event(), threading.Event()

    def second_held(ctx):
        passes.append(1)
        if len(passes) == 2:
            entered.set()
            assert go.wait(10)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "fr", second_held)
    j = ctl.repeat("fr")
    assert entered.wait(30)
    ctl.cancel_job(j["id"])
    assert not ctl.qa.armed
    go.set()                                                       # the pass plays nothing: not armed
    j = ctl.wait_job(j["id"], 60)
    assert j["state"] == "done" and len(j["runIds"]) == 1


def test_a_sweep_step_takes_no_further_try_once_stopped():
    for kw in ({"settle_db": 1e-9, "settle_tries": 5}, {"regulate": {"target": -9.0, "tol": 1e-9, "tries": 5}}):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
        qa = QA403(fake, settle_s=0.0, via6_s=0.0)
        qa.connect()
        qa.arm(0.0)
        n = []
        record = qa.record
        qa.record = lambda *a, **k: (n.append(1), record(*a, **k))[1]
        res = SW.frequency_sweep(qa, [1000.0, 2000.0], -10.0, channels="L", delay_frames=fake.latency,
                                 should_stop=lambda: len(n) >= 1, **kw)
        assert len(n) == 1 and len(res.steps) == 1, kw              # the one step taken, as it got; nothing after Stop


def test_a_sweep_stopped_while_a_step_overloads_keeps_the_steps_before_it():
    """Stop (which disarms) landing on a step whose recording overloads: the retry on a higher range is not taken, that
    step is dropped and the steps before it are kept (safety-r1-4: the NotArmed of the retry lost the whole sweep)."""
    for kw in ({}, {"regulate": {"target": -9.0, "tol": 1e-9, "tries": 5}}):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
        qa = QA403(fake, settle_s=0.0, via6_s=0.0)
        qa.connect()
        qa.arm(0.0)
        at, stop = [], []
        record = qa.record

        def spy(*a, **k):
            rec = record(*a, **k)
            if at and at[-1] == 2 and not stop:                    # the third step's first recording: Stop as it plays, and it clipped
                stop.append(1)
                qa.disarm()
                rec.overloaded = True
            return rec
        qa.record = spy
        res = SW.frequency_sweep(qa, [1000.0, 2000.0, 3000.0, 4000.0], -10.0, channels="L", delay_frames=fake.latency,
                                 input_range="auto", should_stop=lambda: bool(stop), progress=lambda k, m, v: at.append(k), **kw)
        assert res.stop_reason == "cancelled" and res.stopped.startswith("cancelled during step"), (kw, res.stopped)
        assert len(res.steps) == 2 and not any(st.overloaded for st in res.steps), kw


# -- the words (safety-1, safety-7) -----------------------------------------------------------------------------------

def test_the_load_rating_check_says_what_the_app_keeps_to(ctl):
    ctl.patch_settings({"session": {"dut": "device", "device": "An amplifier", "load": 8.0, "loadWatts": 1.0}})
    text = " ".join(ctl.hookup_info()["checks"])
    assert "keeps the output under" not in text
    assert "2.828 V RMS" in text and "generator" in text and "red" in text


def test_the_ceiling_is_stated_as_a_peak(ctl):
    info = ctl.hookup_info()
    assert "never above +0.0 dBV at the device" in info["lead"] and "1.41 V peak" in info["lead"]
    ctl.patch_settings({"session": {"ceiling": 6.0}})
    raised = ctl.hookup_info()["checks"][-1]
    assert "2.82 V peak" in raised and "a sine of 2.00 V RMS" in raised and "square of 2.82 V RMS" in raised   # +6 dBV: 1.995 V RMS


def test_the_help_states_what_stop_and_the_ceiling_keep_to():
    """safety-r1-3: a recording under way at Stop plays out for as long as it lasts, which can be far more than a few
    seconds (Level & distortion's one recording of 4194304 frames is 87 s at 48 kHz); safety-r1-6: the handbook states
    the ceiling as a peak."""
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    topics = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    run = " ".join(topics["run"]["paras"])
    assert "a few seconds at most" not in run and f"{(1 << 22) / 48000:.0f} s" in run
    docs = (root / "docs" / "api.md").read_text(encoding="utf-8")
    assert "a few seconds at most" not in docs and "one recording of 87 s" in docs
    safety = " ".join(topics["hb_safety"]["paras"])
    assert "1 V RMS at most" not in safety and "1.41 V peak" in safety


# -- a hookup confirmation belongs to the analyzer it was given on (safety2-2) ----------------------------------------

class _StandIn(FakeAnalyzer):
    """Stands in for the analyzer itself: the controller's non-demo branch gets this, never USB."""


def _real_on_a_stand_in(monkeypatch):
    import app.controller as C
    real = C.QA403

    def driver(transport=None, **kw):
        return real(transport if transport is not None else _StandIn(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=False), **kw)
    monkeypatch.setattr(C, "QA403", driver)


def _hookup_log(c):
    return [e["text"] for e in c.log(0) if e["kind"] == "hookup"]


def test_a_hookup_confirmed_in_demo_mode_never_lets_the_real_outputs_play(ctl, monkeypatch):
    from app.controller import ApiError
    _real_on_a_stand_in(monkeypatch)
    confirm(ctl)
    assert ctl.hookup_info()["confirmed"]
    ctl.patch_settings({"analyzer": {"demo": False}})
    assert type(ctl.qa.transport) is _StandIn and not ctl.settings["analyzer"]["demo"]
    assert not ctl.hookup_info()["confirmed"]
    assert any("demo mode turned off" in t for t in _hookup_log(ctl))
    played = []
    inner = ctl.qa.transport._stream
    ctl.qa.transport._stream = lambda out: (played.append(1), inner(out))[1]
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.status == 409 and e.value.code == "hookup_not_confirmed"
    assert not played and not ctl.qa.armed
    confirm(ctl)                                                    # one confirmed on the analyzer itself
    ctl.patch_settings({"analyzer": {"demo": True}})                # doesn't hold for the simulation either, nor coming back
    assert not ctl.hookup_info()["confirmed"]
    ctl.patch_settings({"analyzer": {"demo": False}})
    assert not ctl.hookup_info()["confirmed"]


def test_connect_with_demo_changed_withdraws_the_hookup(ctl, monkeypatch):
    _real_on_a_stand_in(monkeypatch)
    confirm(ctl)
    ctl.connect(demo=False)
    assert not ctl.hookup_info()["confirmed"]
    assert any("demo mode turned off" in t for t in _hookup_log(ctl))


def test_disconnect_withdraws_the_hookup(ctl):
    confirm(ctl)
    ctl.disconnect()
    assert any(t.startswith("Hookup withdrawn: the analyzer was disconnected") for t in _hookup_log(ctl))
    ctl.connect()
    assert not ctl.hookup_info()["confirmed"]


def test_a_rate_change_keeps_the_hookup(ctl):
    confirm(ctl)
    ctl.patch_settings({"analyzer": {"rate": 96000}})
    assert ctl.qa.sample_rate == 96000
    assert ctl.hookup_info()["confirmed"]
    ctl.connect(rate=48000)
    assert ctl.hookup_info()["confirmed"]


# -- a block past what the analyzer's inputs take stops the outputs, and the hookup is asked again (safety2-6) --------

def limit_words(text):
    """The driver's words for a block past the inputs' limit, both inputs at 70.9 V peak (whichever read higher first)."""
    import re
    return bool(re.fullmatch(r"IN ([LR]) read 70\.9 V peak and IN (?!\1)[LR] 70\.9 V peak, more than the 40 V peak this app "
                             r"lets the analyzer's inputs take: the outputs were silenced\.", text or ""))


@pytest.fixture
def amp34(tmp_path):
    """A power amplifier of 34 dB gain and no rating typed: 0 dBV at the generator puts 50.1 V RMS, 70.9 V peak, on the
    analyzer's inputs. Every single acquisition is logged: whether its outputs played."""
    def factory():
        return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=34.0, realtime=False)
    c = Controller(Store(tmp_path, config_dir=tmp_path), demo=True, fake_realtime=False, fake_factory=factory)
    c.new_project("Safety")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "Power amp"},
                      "thd": {"fft": 8192, "avg": 4, "level": 0.0, "range": 42, "xtalk": "Off"},
                      "fr": {"len": 65536, "level": 0.0, "range": 42}})
    c.connect()
    fake = c.qa.transport
    c.played = []
    inner = fake._stream

    def _stream(out):
        c.played.append(any(out))
        return inner(out)
    fake._stream = _stream
    yield c
    c.shutdown()


def _withdrawn_for_the_limit(c):
    lines = [e["text"] for e in c.log(0) if e["kind"] == "hookup" and e["text"].startswith("Hookup withdrawn: IN ") and "read 70.9 V peak" in e["text"]]
    return (not c.hookup_info()["confirmed"] and not c.qa.armed and "inputLimit" in c.alerts and len(lines) == 1
            and "confirm the hookup again" in lines[0])


def test_a_run_past_the_inputs_limit_is_kept_plays_nothing_more_and_asks_the_hookup_again(amp34):
    c = amp34
    confirm(c)
    j = c.wait_job(c.run("thd")["id"], 60)
    assert j["state"] == "done" and len(j["runIds"]) == 1          # its one block (4 averages of 8192) is kept as read
    assert c.played.count(True) == 1 and limit_words(c.qa.input_over["words"])
    assert _withdrawn_for_the_limit(c)
    with pytest.raises(Exception) as e:                            # nothing more plays until the hookup is confirmed
        c.run("thd")
    assert getattr(e.value, "code", None) == "hookup_not_confirmed"
    c.patch_settings({"thd": {"level": -40.0}})                     # lowered, and confirmed again: it plays
    confirm(c)
    assert c.qa.input_over is None
    j = c.wait_job(c.run("thd")["id"], 60)
    assert j["state"] == "done" and c.played.count(True) == 2 and c.hookup_info()["confirmed"]


def test_a_run_whose_first_block_passes_the_limit_takes_no_other(amp34):
    c = amp34
    c.patch_settings({"thd": {"range": "Auto"}})                   # Auto: a first look on +42 dBV, then the reading
    confirm(c)
    j = c.wait_job(c.run("thd")["id"], 60)
    assert j["state"] == "failed" and limit_words(j["error"])
    assert c.played.count(True) == 1 and _withdrawn_for_the_limit(c)


def test_a_sequence_goes_no_further_than_the_run_past_the_inputs_limit(amp34):
    c = amp34
    confirm(c)
    j = c.wait_job(c.run_sequence(["thd", "fr"])["id"], 60)
    assert j["state"] == "failed" and "hookup" in j["error"] and len(j["runIds"]) == 1
    assert c.played.count(True) == 1 and _withdrawn_for_the_limit(c)


def test_a_repeat_ends_at_the_pass_past_the_inputs_limit_keeping_it(amp34):
    c = amp34
    confirm(c)
    j = c.wait_job(c.repeat("fr")["id"], 60)
    assert j["state"] == "cancelled" and len(j["runIds"]) == 1
    assert c.played.count(True) == 1 and _withdrawn_for_the_limit(c)
    assert any(e["text"].startswith("Cancelled: ") and limit_words(e["text"][11:]) for e in c.log(0))


def _silenced_words(text):
    """The driver's words for a block past the inputs' limit, on any range (+30 dBV clips first, and says so)."""
    import re
    return bool(re.fullmatch(r"IN [LR] read \d+(\.\d+)? V peak.*, more than the 40 V peak this app lets the analyzer's inputs "
                             r"take: the outputs were silenced\.", text or ""))


def quiet_off(monkeypatch):
    """The quiet first reading (0.45.0) switched off: the driver's own stop, behind it, is what these tests are about."""
    from app import idle as I
    monkeypatch.setattr(I, "QUIET", False)


QUIET_WORDS = (" V peak on IN L. The limit is 40 V peak. Lower the level, or fit a divider before IN L and enter its gain as "
               "Probe / preamp gain on the Signal path page. Nothing louder than the quiet first reading was played.")


@pytest.mark.parametrize("meas", ["gen", "wf"])
def test_the_quiet_first_reading_refuses_what_the_driver_would_stop(amp34, meas):
    """With the quiet first reading (0.45.0), the runs below are refused before their level plays: nothing reaches the
    inputs' limit, so the hookup stands and the driver's stop is never needed."""
    c = amp34
    c.patch_settings({"gen": {"range": 42, "duration": 3.0, "level": 0.0, "fft": 8192},
                      "wf": {"source": "The analyzer", "range": 42, "duration": 7.0, "level": 0.0}})
    confirm(c)
    j = c.wait_job(c.run(meas)["id"], 120)
    assert j["state"] == "failed" and j["error"].endswith(QUIET_WORDS) and j["runIds"] == [], j["error"]
    # the true peak, 70.88 V, at least; at most 0.1 V more (the figure is rounded up to a tenth) and 0.05 V for the reading
    true = math.sqrt(2) * 10 ** (34.0 / 20)
    assert true <= float(j["error"].split("would put about ")[1].split(" V")[0]) < true + 0.15
    assert c.hookup_info()["confirmed"] and "inputLimit" not in c.alerts


@pytest.mark.parametrize("rng", [42, 30])
def test_the_signal_generator_past_the_inputs_limit_ends_failed_not_read_on_in_silence(amp34, rng, monkeypatch):
    # gate-b3-1: on a fixed range it read on to the end of its duration after the outputs were silenced, and was kept
    # as done with "back -77.1 dBV": the readings of that silence
    quiet_off(monkeypatch)
    c = amp34
    c.patch_settings({"gen": {"range": rng, "duration": 3.0, "level": 0.0, "fft": 8192}})
    confirm(c)
    j = c.wait_job(c.run("gen")["id"], 60)
    assert j["state"] == "failed" and _silenced_words(j["error"]) and j["runIds"] == []
    assert not c.hookup_info()["confirmed"] and not c.qa.armed and "inputLimit" in c.alerts
    if rng == 42:
        assert limit_words(j["error"]) and _withdrawn_for_the_limit(c)


@pytest.mark.parametrize("rng", [42, 30])
def test_wow_and_flutter_of_its_own_tone_past_the_inputs_limit_ends_failed(amp34, rng, monkeypatch):
    # gate-b3-1: it read the speed of the silence after the outputs stopped and was kept as done ("W&F ±0.0077 %")
    quiet_off(monkeypatch)
    c = amp34
    c.patch_settings({"wf": {"source": "The analyzer", "range": rng, "duration": 7.0, "level": 0.0}})
    confirm(c)
    j = c.wait_job(c.run("wf")["id"], 120)
    assert j["state"] == "failed" and _silenced_words(j["error"]) and j["runIds"] == []
    assert not c.hookup_info()["confirmed"] and not c.qa.armed and "inputLimit" in c.alerts


def test_a_repeat_of_the_signal_generator_keeps_no_pass_read_in_silence(amp34, monkeypatch):
    # its first pass would take another block after the one past the limit: no pass before it, so none is kept
    quiet_off(monkeypatch)
    c = amp34
    c.patch_settings({"gen": {"range": 42, "duration": 3.0, "level": 0.0, "fft": 8192}})
    confirm(c)
    j = c.wait_job(c.repeat("gen")["id"], 60)
    assert j["state"] == "cancelled" and j["runIds"] == []
    assert _withdrawn_for_the_limit(c)
    assert any(e["text"].startswith("Cancelled: ") and limit_words(e["text"][11:]) for e in c.log(0))


def test_live_past_the_inputs_limit_stops_and_says_why(amp34):
    c = amp34
    confirm(c)
    fake = c.qa.transport
    fake.keep_stream_out = True
    c.live_start("thd")
    t = time.monotonic() + 2.0
    while time.monotonic() < t and not (c.live is not None and c.live.error):
        time.sleep(0.02)
    assert c.live is not None and limit_words(c.live.error)
    assert c.status()["outputOn"] is None and _withdrawn_for_the_limit(c)
    assert c.live.public()["running"] is False
    from qa403 import protocol as P
    l, r = P.deinterleave_out(b"".join(fake.stream_out))
    assert not any(l[-2 * P.CHUNK_FRAMES:]) and not any(r[-2 * P.CHUNK_FRAMES:])     # it ended in silence

    c.live_stop()                                                  # listening alone, after it: not stopped for that
    c.patch_settings({"noise": {"fft": 8192, "range": 42}})
    c.live_start("noise")
    time.sleep(0.5)
    assert c.live.error is None and c.live.latest is not None and c.live.session is not None


def test_a_level_sweep_that_climbs_to_the_inputs_limit_isnt_stopped_by_it(amp34):
    # the sweep stops itself short of the inputs' limit from what each step read: a step at it (+29.0 dBV, 39.9 V peak)
    # is no block past it, and the hookup holds
    c = amp34
    c.patch_settings({"tvl": {"from": -12.0, "to": 0.0, "step": 1.0, "fft": 8192, "range": 42}})
    confirm(c)
    j = c.wait_job(c.run("tvl")["id"], 120)
    assert j["state"] == "done" and len(j["runIds"]) == 1
    assert c.qa.input_over is None and c.hookup_info()["confirmed"] and "inputLimit" not in c.alerts


def test_the_stop_and_the_red_check_past_the_inputs_limit_share_one_figure():
    """The red check said 'more than the 40 V peak' from 40.46 V (0.1 dB over), the stop came only past 40.8 V: a block
    of 40.5 V peak was called past the limit in red while live played on and the hookup held."""
    from qa403.analyzer import INPUT_OVER_MARGIN, INPUT_PEAK_LIMIT_V, input_over_of
    for v in (40.0, 40.4, 40.47, 40.5, 40.6, 40.79, 41.0, 70.9):
        stops = input_over_of(((v, False), (1.0, False))) is not None
        red = bool(E.input_peak_checks({"L": {"rmsDbv": 29.0, "peakV": v}}))
        assert stops == red == (v > INPUT_PEAK_LIMIT_V * INPUT_OVER_MARGIN), v
    assert 40.4 < INPUT_PEAK_LIMIT_V * INPUT_OVER_MARGIN < 40.5


def test_a_live_block_of_40_5_v_peak_stops_live_and_asks_the_hookup_again(tmp_path):
    """Live Level & distortion on +42 dBV with 40.6 V peak on the inputs: the red check said it was past the 40 V peak,
    and live played on with the hookup confirmed."""
    import math
    gain = 20 * math.log10(40.6 / math.sqrt(2))

    def factory():
        return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain, realtime=False)
    c = Controller(Store(tmp_path, config_dir=tmp_path), demo=True, fake_realtime=False, fake_factory=factory)
    try:
        c.new_project("Safety")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "Power amp"},
                          "thd": {"fft": 8192, "level": 0.0, "range": 42, "xtalk": "Off"}})
        c.connect()
        confirm(c)
        c.live_start("thd")
        t0 = time.monotonic()
        while time.monotonic() - t0 < 20 and c.hookup_info()["confirmed"]:
            time.sleep(0.05)
        assert not c.hookup_info()["confirmed"] and "inputLimit" in c.alerts and c.status()["outputOn"] is None
        assert c.qa.input_over is not None and 40.4 < c.qa.input_over["peakV"] < 40.8
    finally:
        try:
            c.live_stop()
        except Exception:
            pass
        c.shutdown()


def test_the_words_say_what_the_inputs_limit_keeps_to():
    """The help promised 'never' more than 40 V peak on an input; what is kept is the stop after the first block past it."""
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    topics = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    rng, ceiling = " ".join(topics["range"]["paras"]), " ".join(topics["ceiling"]["paras"])
    assert "never sets a level" not in rng and "the first block that reads past 40.46 V peak" in rng and "withdraws the hookup" in rng
    assert "always knows" not in ceiling and "the hookup is asked again" in ceiling
    assert "asks for the hookup again" in " ".join(topics["hb_safety"]["paras"])
    assert "The analyzer’s inputs read more than they take" in " ".join(topics["alerts"]["paras"])
    # the stop is past 40.46 V (since 0.51.0 said to the hundredth), and only on +30 dBV and up: the lower ranges clip first (safety-04-b3-1, safety-04-b3-3)
    for name in ("range", "ceiling", "hb_safety", "alerts"):
        words = " ".join(topics[name]["paras"])
        assert "past 40.46 V peak" in words and "+30 dBV and up" in words and "more than 40 V peak" not in words, name
    doc = (root / "docs" / "api.md").read_text(encoding="utf-8")
    assert "`inputLimit`" in next(x for x in doc.splitlines() if x.startswith("| `alerts` |"))
    assert "Hookup withdrawn: IN L read" in doc
    safety = doc[doc.index("3. **High voltage.**"):doc.index("4. **The outputs are silent")]
    assert "past 40.46 V peak" in safety and "on +24 dBV and lower the input clips" in safety
    pages = (root / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert 'data-kind="inputLimit"' in pages and "al.inputLimit.where" in pages
    assert Controller.ALERT_TEXT["inputLimit"].startswith("The analyzer's inputs read more than they take")


# -- what the output pill says is what the driver plays (safety2-7, safety2-16) ----------------------------------------

def _realtime(tmp_path, fake_factory=None, **settings):
    c = Controller(Store(tmp_path, config_dir=tmp_path), demo=True, fake_realtime=True, fake_factory=fake_factory)
    c.new_project("Safety")
    c.patch_settings(settings)
    c.connect()
    return c


def _tones_logged(c):
    """Each stream with a signal handed to the simulated analyzer: {t0, end} on time.monotonic()."""
    import numpy as np
    from qa403 import protocol as P
    fake, log = c.qa.transport, []
    inner = fake._stream

    def _stream(out):
        fl, fr = P.deinterleave_out(out)
        if np.any(fl) or np.any(fr):
            t0 = time.monotonic()
            log.append({"t0": t0, "end": t0 + len(fl) / c.qa.sample_rate})
        return inner(out)
    fake._stream = _stream
    return log


def test_a_tone_withdrawn_while_the_analyzer_waits_to_play_never_starts(tmp_path):
    # the run's range change starts a 2 s wait before its tone; the hookup is withdrawn half a second in
    c = _realtime(tmp_path, analyzer={"settle": 2.0}, thd={"level": -10.0, "fft": 16384, "avg": 1, "range": 6, "xtalk": "Off"})
    try:
        confirm(c)
        log = _tones_logged(c)
        c.qa.set_input_range(42)
        j = c.run("thd")
        time.sleep(0.5)
        c.revoke_hookup()
        j = c.wait_job(j["id"], 30)
        time.sleep(0.2)
        assert log == [] and j["state"] == "cancelled"
        assert c.status()["outputOn"] is None and not c.qa.playing
    finally:
        c.shutdown()


@pytest.mark.parametrize("how", ["outputs_off", "revoke_hookup"])
def test_a_block_that_plays_out_after_a_stop_is_said_until_it_ends(tmp_path, how):
    # Stop and the withdrawal disarm at once, but the block already handed to the analyzer plays to its end: the pill
    # says so until then, and not a moment after the job has ended
    c = _realtime(tmp_path, analyzer={"settle": 0.1}, thd={"level": -10.0, "fft": 32768, "avg": 2, "range": 6, "xtalk": "Off"})
    try:
        confirm(c)
        log = _tones_logged(c)
        j = c.run("thd")
        t = time.monotonic() + 20
        while not log and time.monotonic() < t:
            time.sleep(0.005)
        assert log
        time.sleep(0.3)
        getattr(c, how)()
        assert not c.qa.armed
        said = []
        while c.job_info(j["id"])["state"] in ("running", "waiting"):
            said.append((time.monotonic(), c.status()["outputOn"], c.quit_question()))
            time.sleep(0.05)
        end = log[0]["end"]
        assert len(log) == 1 and said and end - said[0][0] > 0.3
        assert all(on and on.startswith("measuring · Level & distortion") for t, on, _ in said if t < end - 0.1)
        assert all(q == c.QUIT_JOB_QUESTION for _, _, q in said)
        assert c.status()["outputOn"] is None and c.quit_question() is None and not c.qa.playing
    finally:
        c.shutdown()


@pytest.mark.parametrize("fault", ["unplugged", "the stream stalls"])
def test_live_that_has_ended_by_itself_isnt_said_to_play(tmp_path, fault):
    from qa403.errors import TransferError
    c = _realtime(tmp_path, lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=True),
                  analyzer={"settle": 0.1, "reconnect": "Off"}, path={"mode": "Unbalanced"}, thd={"level": -20.0, "fft": 8192})
    try:
        confirm(c)
        c.live_start("thd")
        assert wait_live(c)
        assert c.status()["outputOn"].startswith("continuous mode · 1000 Hz · -20.0 dBV") and c.quit_question() == c.QUIT_TONE_QUESTION
        fake = c.qa.transport
        if fault == "unplugged":
            fake.unplug_after_chunks = fake.stream_chunks + 3
        else:
            def stalled(*a, **k):
                raise TransferError("the stream stalled (simulated)")
            fake._process = stalled
        t = time.monotonic() + 3
        while time.monotonic() < t and (c.status()["outputOn"] is not None or c.quit_question() is not None):
            time.sleep(0.05)
        assert c.live is not None and c.live.error                  # still there, saying why, until Stop
        assert c.status()["outputOn"] is None and c.quit_question() is None
    finally:
        c.shutdown()


def test_live_whose_analysis_failed_once_is_still_said_to_play(tmp_path):
    """An analysis that raises leaves live mode's error set and its stream, and so its tone, running: the pill and the
    question on quitting go on saying so."""
    c = _realtime(tmp_path, lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=True),
                  analyzer={"settle": 0.1}, path={"mode": "Unbalanced"}, thd={"level": -20.0, "fft": 8192})
    try:
        confirm(c)
        c.live_start("thd")
        assert wait_live(c)
        lv, real, n = c.live, c.live.analyse, []

        def once(settings):
            n.append(1)
            if len(n) == 1:
                raise RuntimeError("simulated analysis fault")
            return real(settings)
        lv.analyse = once
        t = time.monotonic() + 5
        while time.monotonic() < t and len(n) < 3:
            time.sleep(0.05)
        assert len(n) >= 3 and lv.error == "analysis failed: simulated analysis fault"
        assert lv.session.running and c.qa.armed                    # the tone plays on
        assert c.status()["outputOn"].startswith("continuous mode · 1000 Hz · -20.0 dBV") and c.quit_question() == c.QUIT_TONE_QUESTION
    finally:
        c.shutdown()


def test_the_tone_between_runs_isnt_said_to_play_once_the_analyzer_is_lost(tmp_path):
    c = _realtime(tmp_path, analyzer={"settle": 0.1, "reconnect": "Off"}, thd={"fft": 8192, "level": -30.0, "range": 6})
    try:
        idle_after_a_run(c)
        assert c.status()["outputOn"] == "idle tone" and c.quit_question() == c.QUIT_TONE_QUESTION
        fake = c.qa.transport
        fake.unplug_after_chunks = fake.stream_chunks + 3
        t = time.monotonic() + 3
        while time.monotonic() < t and c.idle.running:
            time.sleep(0.05)
        assert c.idle is not None and not c.idle.running            # still there: nothing has stopped it
        assert c.status()["outputOn"] is None and c.quit_question() is None
    finally:
        c.shutdown()


# -- live: a level change while a range change waits no longer holds it off, and Stop fades out at once (safety2-9) ---

def _plays_dbv(sess):
    import math
    g = sess._gen
    return round(20 * math.log10(max(g.amp, 1e-9) / math.sqrt(2)), 1)


def _stop_fades_at_once(c, sess):
    from qa403 import live as L, protocol as P
    fake = c.qa.transport
    fake.stream_out, fake.keep_stream_out = [], True
    t0 = time.monotonic()
    c.outputs_off()
    assert time.monotonic() - t0 < 1.0 and not sess.running and not sess.stats.stop_late
    fl, fr = P.deinterleave_out(b"".join(fake.stream_out))
    tail = L.TAIL_CHUNKS * P.CHUNK_FRAMES
    assert len(fl) > tail and not any(fl[-tail:]) and not any(fr[-tail:])


def test_live_a_level_nudge_while_auto_range_waits_lets_the_range_change(tmp_path):
    # Range on Auto, a 20 dB device: the level is raised until the input clips, live asks for the top range, and the
    # level is nudged once more while the stream ends for that change. It used to stay on 0 dBV for good, clipping
    # behind a frozen reading, and Stop took 5 s to silence the tone.
    from qa403 import protocol as P
    c = _realtime(tmp_path, lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=20.0, realtime=True),
                  analyzer={"settle": 0.1}, path={"mode": "Unbalanced"}, session={"dut": "device", "device": "Stage"},
                  thd={"level": -40.0, "fft": 8192, "range": "Auto"})
    try:
        confirm(c)
        c.live_start("thd")
        assert wait_live(c)
        lv, fake = c.live, c.qa.transport
        t = time.monotonic() + 10
        while time.monotonic() < t and lv.seq < 3:
            time.sleep(0.02)
        assert c.qa.input_range == 0 and lv.seq >= 3
        n0 = len(fake.writes)
        c.patch_settings({"thd": {"level": -18.0}})            # +2 dBV at the inputs: the 0 dBV range clips
        t = time.monotonic() + 5
        while time.monotonic() < t and lv._range_asked is None:
            time.sleep(0.002)
        assert lv._range_asked == 42
        c.patch_settings({"thd": {"level": -17.5}})            # while the stream ends for the range change
        seq0, t0 = lv.seq, time.monotonic()
        while time.monotonic() < t0 + 2 and (P.REG_INPUT_RANGE, P.input_range_index(42)) not in fake.writes[n0:]:
            time.sleep(0.01)
        assert (P.REG_INPUT_RANGE, P.input_range_index(42)) in fake.writes[n0:]
        while time.monotonic() < t0 + 4 and lv.seq < seq0 + 3:
            time.sleep(0.02)
        assert lv.seq >= seq0 + 3 and c.qa.input_range > 0 and not lv.session._registers      # updates come again
        assert lv.meta["dbv"] == -17.5 and not lv.meta["overloaded"]
        assert _plays_dbv(lv.session) == -17.5 and c.status()["outputOn"].startswith("continuous mode · 1000 Hz · -17.5 dBV")
        _stop_fades_at_once(c, lv.session)
    finally:
        c.shutdown()


def test_live_two_quick_level_changes_play_the_second_as_the_status_says(tmp_path):
    # the first change needs another output range (the stream restarts), the second fits the range still in use: it
    # used to go on playing -20 dBV while the status said whatever the page said next
    c = _realtime(tmp_path, analyzer={"settle": 0.1}, path={"mode": "Unbalanced"}, thd={"level": -30.0, "fft": 8192, "range": 6})
    try:
        confirm(c)
        c.live_start("thd")
        assert wait_live(c)
        time.sleep(1.0)
        sess = c.live.session
        assert c.qa.output_range == -12
        c.patch_settings({"thd": {"level": -5.0}})
        c.patch_settings({"thd": {"level": -20.0}})
        t = time.monotonic() + 3
        while time.monotonic() < t and (sess.stats.segments < 2 or sess._ending or _plays_dbv(sess) != -20.0):
            time.sleep(0.02)
        assert _plays_dbv(sess) == -20.0 and c.qa.output_range == -12 and not sess._registers
        assert c.status()["outputOn"].startswith("continuous mode · 1000 Hz · -20.0 dBV")
        c.patch_settings({"thd": {"level": -5.0}})
        t = time.monotonic() + 3
        while time.monotonic() < t and (sess._ending or _plays_dbv(sess) != -5.0):
            time.sleep(0.02)
        assert _plays_dbv(sess) == -5.0 and c.qa.output_range == -2
        assert c.status()["outputOn"].startswith("continuous mode · 1000 Hz · -5.0 dBV")
        _stop_fades_at_once(c, sess)
    finally:
        c.shutdown()


# -- Only the outputs the confirmed hookup names play ---------------------------------------------------------------------
import numpy as np                                                          # noqa: E402
from qa403 import NotArmed                                                  # noqa: E402
from qa403.dut import OutputStage                                           # noqa: E402
from qa403.dut import Jig                                                   # noqa: E402


def _armed_for(channels):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=False)
    qa = QA403(fake, settle_s=0.0, via6_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(0.0, channels=channels)
    streams = []
    inner = fake.stream
    fake.stream = lambda out, *a: streams.append(out) or inner(out, *a)
    return qa, fake, streams


def test_the_driver_refuses_a_signal_on_an_output_it_wasnt_armed_for():
    # armed for the hookup's outputs (OUT L alone): a tone or a waveform on OUT R is refused before anything streams
    qa, fake, streams = _armed_for("L")
    assert qa.armed_channels == "L"
    with pytest.raises(NotArmed, match="OUT R is not among the outputs the confirmed hookup names"):
        qa.record(8192, tone_hz=1000.0, tone_dbv=-20.0, channels="LR")
    with pytest.raises(NotArmed, match="OUT R"):
        qa.record(8192, tone_hz=1000.0, tone_dbv=-20.0, channels="R")
    x = 0.1 * np.sin(2 * np.pi * 1000 * np.arange(8192 + 2 * qa_lead(qa)) / qa.sample_rate)
    with pytest.raises(NotArmed, match="OUT R"):
        qa.record_waveform(8192, left=x, right=x)
    assert streams == []
    qa.record(8192, tone_hz=1000.0, tone_dbv=-20.0, channels="L")         # the output it was armed for plays
    qa.record_waveform(8192, left=x, right=np.zeros_like(x))                # and silence on the other is no signal
    qa.record(8192)                                                         # nothing playing needs no arming at all
    assert len(streams) == 3
    with pytest.raises(ValueError):
        qa.arm(0.0, channels="B")
    qa.arm(0.0)                                                             # by default both, as before
    qa.record(8192, tone_hz=1000.0, tone_dbv=-20.0, channels="LR")


def qa_lead(qa):
    from qa403 import signals
    return signals.lead_frames(qa.sample_rate)


def test_live_refuses_a_tone_on_an_output_it_wasnt_armed_for_and_fades_out_when_re_armed_without_it():
    qa, fake, _ = _armed_for("R")
    with pytest.raises(NotArmed, match="OUT L"):
        qa.live(block=8192, tone_hz=1000.0, tone_dbv=-20.0, channels="L")
    z = np.zeros(4800)
    with pytest.raises(NotArmed, match="OUT L"):
        qa.live(block=8192, waveform=(0.1 * np.sin(2 * np.pi * 1000 * np.arange(4800) / 48000), z))
    with qa.live(block=8192, tone_hz=1000.0, tone_dbv=-20.0, channels="R", queue_blocks=2, wait_when_full=True) as sess:
        with pytest.raises(NotArmed, match="OUT L"):
            sess.set_tone(1000.0, -20.0, "LR")
        for _ in range(3):
            assert sess.next_block(10) is not None
        assert sess._tone is not None
        qa.arm(0.0, channels="L")                                           # armed again, for the other output alone
        for _ in range(3):
            assert sess.next_block(10) is not None
        assert sess._tone is None                                           # what played on OUT R faded out


def _armed_log(c):
    """The outputs the driver was armed for at each stream that carried a signal."""
    log = []
    fake = c.qa.transport
    inner = fake.stream

    def stream(out, *a):
        if np.any(np.frombuffer(out, dtype=np.uint8)) and c.qa.ceiling_dbv is not None:
            log.append(c.qa.armed_channels)
        return inner(out, *a)
    fake.stream = stream
    return log


@pytest.mark.parametrize("chan", ["Left", "Right"])
def test_runs_arm_only_the_outputs_the_hookup_names(tmp_path, chan):
    holder = {}

    def factory():
        holder["stage"] = OutputStage(r_ohm=1.0, l_h=20e-6, load_ohm=8.0)
        return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_out=holder["stage"], realtime=False)
    c = Controller(Store(tmp_path, config_dir=tmp_path), demo=True, fake_realtime=False, fake_factory=factory)
    try:
        c.new_project("Outputs")
        c.patch_settings(QUICK)
        c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8}, "path": {"chan": chan},
                          "thd": {"level": -20.0}, "zout": {"load2": 4, "pts": "1", "fft": 8192}})
        c.connect()
        confirm(c)
        want = {"Left": "L", "Right": "R"}[chan]
        log = _armed_log(c)
        assert c.wait_job(c.run("thd")["id"], 60)["state"] == "done"
        assert log and set(log) == {want}
        # a stop for the load swap disarms; the job carries on armed for the same output alone
        del log[:]
        job = c.run("zout")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and c.job_info(job["id"])["state"] != "waiting":
            time.sleep(0.05)
        holder["stage"].load_ohm = 4.0
        c.continue_job(job["id"], by="test")
        assert c.wait_job(job["id"], 60)["state"] == "done"
        assert log and set(log) == {want}
    finally:
        c.shutdown()


def test_the_impedance_jig_is_armed_for_out_l_alone_whatever_channels_says(tmp_path):
    # its hookup names OUT L (OUT R stays open), with Generator channels on Both as with any other
    c = Controller(Store(tmp_path, config_dir=tmp_path), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(jig=Jig(1000.0, r=8.0), realtime=False))
    try:
        c.new_project("Jig")
        c.connect()
        c.patch_settings({"session": {"dut": "jig", "device": "8 ohm resistor", "rs": 1000}, "imp": {"len": 65536},
                          "path": {"mode": "Unbalanced", "chan": "Both"}})
        assert "OUT R stay open" in " ".join(c.hookup_info()["checks"])
        assert Controller.hookup_outputs(c.settings) == "L"
        confirm(c)
        log = _armed_log(c)
        assert c.wait_job(c.run("imp")["id"], 60)["state"] == "done"
        assert log and set(log) == {"L"}
        del log[:]
        r = c.measure_path("divider", by="test")                            # the path's probe too: OUT L alone
        assert r["channels"] == "L" and set(r["gainsDb"]) == {"L"} and set(log) == {"L"}
    finally:
        c.shutdown()
