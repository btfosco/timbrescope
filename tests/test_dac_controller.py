"""The controller's DAC work [design 12.3, 12.4, 12.6, 12.2, 4.1, 7.1, 7.6]: the DAC hookup and its key, the
refusals, the stream held for the session and put back, restore records left by a session that died, GET /state's
dac block, the controller's DAC methods behind the routes of [design 12.6], and the characterisation as a job.

Everything runs in demo mode: a Controller over the simulated analyzer (unpaced) with a Store and a config folder in
the test's own temporary folder, its methods called directly. Nothing plays to the computer's audio devices.

The behaviour tested is the program's own [design 12]; the few figures (dBFS against a full-scale sine [AES17
3.12.3], a 10:1 divider's 20 dB, the word length a planted path keeps) are worked out here or planted."""
import json
import time

import pytest

import dac.native as N
from app import characterise as CH
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from dac.sim.presets import DEMO_DACS
from dac.sink import restore as RS
from dac.sink.simulated import STATE_FILE, default_state, read_states
from conftest import char_confirm, whole_characterisation  # noqa: E402

SHARP, SLOW = "sim-sharp-filter", "sim-slow-filter"
QUICK = {"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0}}
SLOW_NAME = next(dev.name for dev, _ in DEMO_DACS if dev.id == SLOW)


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _store(tmp_path):
    return Store(tmp_path / "projects", config_dir=tmp_path / "config")


@pytest.fixture
def ctl(tmp_path):
    c = Controller(_store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("DAC")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def confirm(c, by="test"):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=by)


def digital(c, **dac):
    c.patch_settings({"dac": dict({"source": "Audio device"}, **dac)})


def wait_state(c, jid, states, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def checked(c, l1=-0.5, l2=1.99, **dac):
    """A `dac` run (the DAC check) kept in the project for the device and format the settings name as they stand: the
    record's L1 and L2 as given."""
    res = {"summary": "", "checks": [], "channels": {"L": {"gainDbVfs": 6.02}, "R": {"gainDbVfs": 6.0}},
           "dac": {"record": {"l1Dbfs": l1, "l2V": l2, "l2VByChannel": {"L": l2, "R": 2.0}},
                   "paths": [{"name": "rate", "word": "confirmed"}], "clock": {"ppm": -47.1, "driftPpmPerS": -0.003},
                   "sentence": "The path is exact.", "l1Dbfs": l1, "l2V": l2}}
    res["dac"].update(dac)
    return c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), res, None)["id"]


# ---- the DAC hookup [design 12.3] ----------------------------------------------------------------------------------------

def test_the_dac_hookup_key_follows_route_device_format_and_output_and_lapses_when_it_changes(ctl):
    assert not ctl.hookup_info()["key"].startswith("dac|")           # the analyzer's outputs: the analogue hookup
    digital(ctl)
    info = ctl.hookup_info()
    # (last in the key, the project that is open: tests/test_hookup_per_project.py)
    assert info["key"].rsplit("|project ", 1)[0] == f"dac|Audio device|{SHARP}|PCM|Unbalanced|in balanced|demo" and info["dac"]
    checks = info["checks"]
    assert len(checks) == 5                                           # [design 12.3]'s five
    assert "nothing is connected to the analyzer's outputs" in checks[0]
    assert "no amplifier, loudspeakers or headphones" in checks[1] and "−50 dBFS" in checks[1]
    assert "0 dB for the session" in checks[2] and "put back" in checks[2]
    assert checks[3].endswith(", and nothing over ±40 V (peak, DC included) reaches the analyzer except through a divider rated for it.") and "sole use" in checks[4] and "Sharp-filter DAC" in checks[4]
    keys = [info["key"]]
    for patch, words in (({"device": SLOW}, f"the DAC, from “{SHARP}” to “{SLOW}”"),
                         ({"format": "DSD"}, "the format, from PCM to DSD"),
                         ({"output": "Balanced"}, "the DAC's output, from Unbalanced to Balanced"),
                         ({"source": "Test files"}, "where the signal comes from, from Audio device to Test files")):
        confirm(ctl)
        assert ctl.hookup_info()["confirmed"]
        ctl.patch_settings({"dac": patch})
        info = ctl.hookup_info()
        assert not info["confirmed"] and info["key"] not in keys     # another key: the confirmation is withdrawn
        keys.append(info["key"])
        assert words in ctl.log()[-1]["text"]                        # and the log names what changed
    assert keys[-1].rsplit("|project ", 1)[0] == "dac|Test files|test-files|DSD|Balanced|in balanced|player This computer|demo"
    assert "player" in ctl.hookup_info()["checks"][4]
    # a confirmation sent with the key of checks read before a change is refused, naming the part that changed
    stale = ctl.hookup_info()["key"]
    ctl.patch_settings({"dac": {"format": "PCM"}})
    with pytest.raises(ApiError) as e:
        ctl.confirm_hookup([True] * 5, by="test", key=stale)
    assert e.value.code == "hookup_changed" and "the format, from DSD to PCM" in e.value.message
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    assert not ctl.hookup_info()["key"].startswith("dac|")


def test_dac_measurements_are_refused_without_a_digital_source_or_the_dac_hookup(ctl):
    with pytest.raises(ApiError) as e:                               # a DAC-only measurement, the analyzer's outputs
        ctl.dac_check()
    assert e.value.status == 400 and e.value.code == "dac_source_needed" and "Audio device or File playback" in e.value.message
    confirm(ctl)                                                     # the analogue hookup is not the DAC's
    digital(ctl)
    with pytest.raises(ApiError) as e:                               # a DAC-capable one with a digital source
        ctl.run("thd")
    assert e.value.status == 409 and e.value.code == "dac_hookup_not_confirmed"
    if "dac" in ST.MEASUREMENTS:                                     # registered: the DAC hookup is asked too
        with pytest.raises(ApiError) as e:
            ctl.dac_check()
        assert e.value.code == "dac_hookup_not_confirmed"
    with pytest.raises(ApiError) as e:                               # live mode is not offered for a digital source
        ctl.live_start("thd")
    assert e.value.status == 409 and e.value.code == "dac_live_not_offered" and "digital source" in e.value.message
    with pytest.raises(ApiError) as e:
        ctl.live_start("noise")
    assert e.value.code == "dac_live_not_offered"
    assert ctl.live is None and not ctl.qa.armed


# ---- GET /state's dac block, the devices, the setup ----------------------------------------------------------------------

def test_state_has_the_dac_block_with_the_simulated_dacs_and_the_silent_measurements(ctl):
    st = ctl.state()["dac"]
    assert [d["id"] for d in st["devices"]] == [SHARP, SLOW, "sim-dsd", "sim-dsd512"] and st["demo"]
    assert st["source"] == "Analyzer outputs" and st["route"] is None and not st["open"] and st["restorePending"] == []
    for k in ("readback", "soleUse", "checks", "checkedAt", "l1Dbfs", "l2V", "gainDbVfs", "ppm", "driftPpmPerS",
              "dsdOffsetDb", "sentence"):
        assert k in st
    # silent: the measurements in which the analyzer plays nothing, from engine.needs_tone under the settings in force
    assert st["silent"] == [m for m in ST.MEASUREMENTS if not E.needs_tone(m, ctl.settings)] and "noise" in st["silent"]
    assert "thd" not in st["silent"]
    ctl.patch_settings({"trend": {"signal": "Listen"}})              # the one list follows the settings in force
    assert "trend" in ctl.state()["dac"]["silent"]
    digital(ctl, device=SLOW)
    st = ctl.dac_info()
    assert st["route"] == "Audio device" and st["device"]["id"] == SLOW and st["device"]["volume"]
    assert [d["id"] for d in ctl.audio_devices()["devices"]] == [SHARP, SLOW, "sim-dsd", "sim-dsd512"]
    assert ctl.audio_devices()["source"] == "Audio device" and ctl.audio_devices()["demo"]


def test_an_exported_setup_leaves_out_the_dac_device_and_an_imported_one_never_sets_it(ctl, tmp_path):
    digital(ctl, device="sim-dsd", format="DSD")
    setup = ctl.setup()
    assert "device" not in setup["settings"]["dac"]                  # this computer's own (ST.SETUP_PRIVATE)
    assert setup["settings"]["dac"]["source"] == "Audio device" and setup["settings"]["dac"]["format"] == "DSD"
    p = ctl.export_setup(str(tmp_path / "s.json"))["path"]
    assert "sim-dsd" not in open(p, encoding="utf-8").read()
    setup["settings"]["dac"]["device"] = SLOW                        # a setup from elsewhere that names one
    ctl.apply_setup(setup)
    assert ctl.settings["dac"]["device"] == "sim-dsd"


# ---- restore records left by a session that died [design 4.1] ------------------------------------------------------------

def _plant(config):
    """What a crash leaves: the slow-filter DAC set to unity and held, its record of how it was found; and a record for
    a device that isn't attached."""
    folder = config / "dac" / Controller.DAC_DEVICES
    folder.mkdir(parents=True)
    state_file = folder / STATE_FILE
    dev = next(d for d, _ in DEMO_DACS if d.id == SLOW)
    found = default_state(dev)
    changed = dict(found, rate=96000, volumeDb={"L": 0.0, "R": 0.0})
    RS.atomic_write_json(state_file, {SLOW: changed})
    keep = {k: found[k] for k in ("rate", "physical", "volumeDb", "muted", "soleUse")}
    for did, name in ((SLOW, dev.name), ("usb-gone", "A DAC not attached")):
        rec = RS.RestoreRecord(did, name, keep, f"sim:{state_file}", pid=999999)
        RS.atomic_write_json(RS.record_path(folder, did), rec.to_json())     # no writer's lock: the writer is gone
    return folder, state_file, found


def test_a_restore_record_left_by_a_crash_is_applied_at_start_and_one_for_an_absent_device_is_kept(tmp_path):
    folder, state_file, found = _plant(tmp_path / "config")
    c = Controller(_store(tmp_path), demo=True, fake_realtime=False)
    try:
        now = read_states(state_file)[SLOW]
        assert now["volumeDb"] == found["volumeDb"] == {"L": -12.0, "R": -12.0} and now["rate"] == 44100
        assert not RS.record_path(folder, SLOW).exists()             # applied, and removed
        assert c.alerts["dacRestored"]["where"] == SLOW_NAME          # the person is told
        assert any(SLOW_NAME in e["text"] and "put back" in e["text"] for e in c.log())
        pend = c.dac_info()["restorePending"]
        assert [p["deviceId"] for p in pend] == ["usb-gone"] and pend[0]["why"] == "the device is not attached"
        assert RS.record_path(folder, "usb-gone").exists()
        assert c.dac_dismiss("usb-gone")["dismissed"] == ["usb-gone"]
        assert not RS.record_path(folder, "usb-gone").exists() and c.dac_info()["restorePending"] == []
    finally:
        c.shutdown()


def test_a_restore_record_naming_a_file_outside_the_dac_folder_is_refused_at_start_and_said(tmp_path):
    folder, state_file, found = _plant(tmp_path / "config")
    outside = tmp_path / "someone's settings.json"
    outside.write_text(json.dumps({SLOW: {"rate": 96000}}))
    before = outside.read_bytes()
    rec = RS.read_record(RS.record_path(folder, SLOW))
    rec.applier = f"sim:{outside}"
    RS.atomic_write_json(RS.record_path(folder, SLOW), rec.to_json())
    c = Controller(_store(tmp_path), demo=True, fake_realtime=False)
    try:
        assert outside.read_bytes() == before                         # never written to
        assert RS.record_path(folder, SLOW).exists()                  # kept, for the person to see and dismiss
        assert "dacRestored" not in c.alerts
        assert any(SLOW_NAME in e["text"] and "not put back" in e["text"] and "outside the program's DAC folder"
                   in e["text"] for e in c.log())
        assert SLOW in {p["deviceId"] for p in c.dac_info()["restorePending"]}
        assert c.dac_dismiss(SLOW)["dismissed"] == [SLOW] and outside.read_bytes() == before
    finally:
        c.shutdown()


def test_without_demo_no_device_is_attached_and_every_record_is_kept(tmp_path):
    folder, state_file, _ = _plant(tmp_path / "config")
    c = Controller(_store(tmp_path), demo=False, fake_realtime=False)
    try:
        assert read_states(state_file)[SLOW]["volumeDb"] == {"L": 0.0, "R": 0.0}     # nothing applied
        assert {p["deviceId"] for p in c.dac_info()["restorePending"]} == {SLOW, "usb-gone"}
        assert "dacRestored" not in c.alerts
        assert c.audio_devices()["devices"] == [] and "not built yet" in c.audio_devices()["words"]
    finally:
        c.shutdown()


# ---- a DAC run: the capture rate, the held stream, the context, the playback, Release ------------------------------------

def _register_like(monkeypatch):
    """The program's register makes needs_tone False for a DAC run [design 12.4]; the test says so itself, so it does
    not lean on the register."""
    was = E.needs_tone
    monkeypatch.setattr(E, "needs_tone", lambda m, s: False if (m in ST.DAC_ONLY or (m in ST.DAC_CAPABLE and ST.dac_digital(s)))
                        else was(m, s))


def test_a_dac_run_switches_the_capture_rate_holds_the_device_and_release_puts_it_back(ctl, monkeypatch, tmp_path):
    _register_like(monkeypatch)
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if p.name == "t60"])
    seen = []

    def acquire(ctx):
        seen.append({k: getattr(ctx, k, None) for k in ("sink", "dac_state_dir", "dac_files_dir", "dac_cache_dir",
                                                         "characterisation", "dac_levels")})
        seen[-1]["fs"] = ctx.qa.sample_rate
        return DS.acquire(ctx, "noise")
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    # an earlier dac run's record (L1 and L2) for this DAC and format, and a characterisation kept for this unit at the
    # DAC's capture rate
    sess = ctl.session
    digital(ctl, device=SLOW, acquisitionS=0.25)
    serial = ctl.qa.info.serial if ctl.qa.info else ""
    # unbalanced inputs: the wiring characterisations are made for in this version (a balanced one is "not built",
    # and none is handed to a DAC run)
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    checked(ctl)                       # (since 0.51.0 a DAC check is its input wiring's own: made with the inputs the run reads)
    wiring = ST.wiring(ctl.settings["path"])["in"]                 # kept by the input wiring the run reads with
    # (a whole one, current for this unit's firmware: one out of date is not handed to a DAC run)
    kept = whole_characterisation(192000, wiring, ctl.qa.firmware)
    CH.keep(ctl.store, 192000, wiring, kept, unit=serial)
    confirm(ctl)
    assert ctl.qa.sample_rate == 48000
    job = ctl.run("noise")
    j = wait_state(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    # [design 7.1]: switched to the DAC's capture rate through the settings, and said with the run
    assert ctl.qa.sample_rate == 192000 == ctl.settings["analyzer"]["rate"] == seen[0]["fs"]
    raw = sess.raw(j["runIds"][0])
    assert raw.meta["captureSwitched"] == {"fromHz": 48000, "toHz": 192000} and "captureWords" not in raw.meta
    # the context: the held stream, the folders under the config folder, the unit's characterisation, L1 and L2
    got = seen[0]
    stream = got["sink"]
    assert stream is not None and stream.device.id == SLOW and not stream.closed
    cfg = tmp_path / "config" / "dac"
    assert (got["dac_state_dir"], got["dac_files_dir"], got["dac_cache_dir"]) == (cfg / "devices", cfg / "files", cfg / "cache")
    assert got["characterisation"]["noiseDbv"]["0|192000"]["L"] == -118.0
    # the check's measured gain (its channels', as GET /state gives the window) goes with L1 and L2 into the run's meta,
    # so the run's full scale in volts comes from it as the window's does
    # (with the range whose basis L2 is on: none kept by this check, planted as such) [design 7.2 item 7]
    assert got["dac_levels"] == {"l1Dbfs": -0.5, "l2V": 1.99, "l2VByChannel": {"L": 1.99, "R": 2.0},
                                 "l2BasisRange": None,
                                 "gainDbVfs": 6.02, "gainDbVfsByChannel": {"L": 6.02, "R": 6.0},
                                 "gainSource": None, "gainBasisRange": None,
                                 "bitsInUse": None, "leadIn": None}
    assert raw.meta["gainDbVfs"] == 6.02 and raw.meta["gainDbVfsByChannel"] == {"L": 6.02, "R": 6.0}
    assert raw.meta["device"]["id"] == SLOW and raw.meta["readback"]["volumeDb"] == {"L": 0.0, "R": 0.0}
    # [design 12.6]: the job's progress carries the playback
    pb = j["progress"]["playback"]
    assert pb["device"] == SLOW_NAME and pb["seconds"] > 0.2 and pb["underruns"] == 0
    assert ctl.qa.transport.voiced_with_source == 0                 # the analyzer's outputs played nothing
    # held for the session: open, sole use, unity; the state file says so too; a second run plays on the same stream
    info = ctl.dac_info()
    assert info["open"] and info["soleUse"] and info["heldDevice"] == SLOW
    assert info["readback"]["volumeDb"] == {"L": 0.0, "R": 0.0}
    assert info["l1Dbfs"] == -0.5 and info["l2V"] == 1.99 and info["ppm"] == -47.1 and info["gainDbVfs"] == 6.02
    assert info["checks"] == [{"name": "rate", "word": "confirmed"}] and info["sentence"] == "The path is exact."
    state_file = cfg / "devices" / STATE_FILE
    assert read_states(state_file)[SLOW]["volumeDb"] == {"L": 0.0, "R": 0.0}
    assert RS.record_path(cfg / "devices", SLOW).exists()
    j2 = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"))
    assert j2["state"] == "done" and seen[1]["sink"] is stream and "captureSwitched" not in sess.raw(j2["runIds"][0]).meta
    # Release: the device back as found, the record gone
    out = ctl.dac_release()
    assert out["released"] and out["device"] == SLOW and out["restored"] is True and not out["dac"]["open"]
    back = read_states(state_file)[SLOW]
    found = default_state(next(d for d, _ in DEMO_DACS if d.id == SLOW))
    assert back["volumeDb"] == found["volumeDb"] and back["rate"] == found["rate"] and back["soleUse"] is None
    assert not RS.record_path(cfg / "devices", SLOW).exists() and stream.closed
    assert ctl.dac_release()["released"] is False


def test_a_dac_run_refused_by_the_device_says_why_before_any_job_starts(ctl, monkeypatch):
    _register_like(monkeypatch)
    digital(ctl, device="sim-sharp-filter", format="DSD")           # no DoP on that DAC
    checked(ctl)
    confirm(ctl)
    assert ctl.settings["analyzer"]["rate"] == 48000
    with pytest.raises(ApiError) as e:
        ctl.run("noise")
    assert e.value.status == 400 and e.value.code == "dac_format_not_offered" and ctl.job is None
    # nothing left changed by a refusal: the capture rate is as it was ([design 7.1]'s switch is made for a run only)
    assert ctl.settings["analyzer"]["rate"] == 48000 == ctl.qa.sample_rate
    digital(ctl, device="usb-nowhere", format="PCM")
    checked(ctl)
    confirm(ctl)
    with pytest.raises(ApiError) as e:
        ctl.run("noise")
    assert e.value.status == 409 and e.value.code == "dac_device_gone" and not ctl.dac_info()["open"]
    assert ctl.settings["analyzer"]["rate"] == 48000 == ctl.qa.sample_rate


def test_quitting_gives_the_held_device_back(tmp_path):
    c = Controller(_store(tmp_path), demo=True, fake_realtime=False)
    c.connect()
    digital(c, device=SLOW)
    with c.lock:
        stream = c._dac_hold(c.settings)
    state_file = tmp_path / "config" / "dac" / "devices" / STATE_FILE
    assert read_states(state_file)[SLOW]["volumeDb"] == {"L": 0.0, "R": 0.0} and c.dac_info()["open"]
    guard = stream.guard
    assert guard is not None and guard.alive()                       # [design 4.1]: a guard watches the held device
    try:
        c.shutdown()
        assert stream.closed and read_states(state_file)[SLOW]["volumeDb"] == {"L": -12.0, "R": -12.0}
        assert read_states(state_file)[SLOW]["soleUse"] is None and RS.read_records(state_file.parent) == []
        assert not guard.alive()                                     # told "clean", it has gone
    finally:
        guard.kill()


def test_in_demo_the_test_file_route_is_played_by_the_simulated_player(ctl, monkeypatch):
    _register_like(monkeypatch)
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if p.name == "t60"])
    raws = []

    def acquire(ctx):
        raws.append(DS.acquire(ctx, "noise"))
        return raws[-1]
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    ctl.patch_settings({"dac": {"source": "Test files", "acquisitionS": 0.3}, "analyzer": {"rate": 192000}})
    checked(ctl)
    confirm(ctl)
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert "playback" not in j["progress"] and j["prompt"] is None   # nobody was asked: the program played it
    assert any("simulated player plays each part as it comes up" in e["text"] for e in ctl.log())
    m = raws[0].meta
    assert m["route"] == "Test files" and m["parts"][0]["meta"]["header"]["number"] == 1
    assert m["parts"][0]["meta"]["play"]["tries"] == 1
    assert ctl.qa.transport.source is None                           # the simulated DAC let go of once it played
    assert ctl.qa.transport.voiced_with_source == 0
    assert ctl.jobs[j["id"]].dac_player is None
    # with the person playing the files (dac.player "I play them") the demo's player stands in for them at each ask
    ctl.patch_settings({"dac": {"player": "I play them"}})
    checked(ctl)                               # a check counts for the player it was made with (and the hookup too)
    confirm(ctl)
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert any("simulated player plays file 1" in e["text"] for e in ctl.log())
    assert raws[1].meta["parts"][0]["meta"]["header"]["number"] == 1
    assert ctl.qa.transport.source is None


def test_a_stop_halts_the_program_s_player_at_once(ctl):
    from app.controller import Job
    halted = []

    class Player:
        def halt(self):
            halted.append(True)
    job = Job("j1", "run", ["noise"])
    job.dac_player = Player()
    with ctl.lock:
        ctl._silence_job(job)                  # Stop, Outputs off and a withdrawn hookup all come here
    assert halted == [True]
    job.state = "done"
    with ctl.lock:
        ctl._silence_job(job)                  # a job no longer running: nothing more
    assert halted == [True]


# ---- the methods that need no hardware ------------------------------------------------------------------------------------

def test_dac_signal_answers_the_four_figures_of_a_minus_1_dbfs_sine(ctl):
    out = ctl.dac_signal({"kind": "sine", "rate": 48000, "bits": 24, "level": -1.0, "freq": 997.0})
    db = out["figures"]["db"]
    assert db["rmsDbfs"] == pytest.approx(-1.0, abs=0.001)          # dBFS: the RMS against a full-scale sine
    assert db["peakFormulaDb"] == pytest.approx(-1.0, abs=0.001)    # its peak, a fraction of full scale, in dB
    assert db["largestSampleDb"] == pytest.approx(-1.0, abs=0.01) and db["largestSampleDb"] <= db["peakFormulaDb"] + 1e-6
    assert db["truePeakDb"] == pytest.approx(-1.0, abs=0.01)
    assert out["asSent"]["thdnDb"] is not None and out["digest"]
    with pytest.raises(ApiError) as e:
        ctl.dac_signal({"kind": "sine", "rate": 48000, "bits": 24, "level": 1.0})      # over full scale
    assert e.value.code == "bad_signal"
    with pytest.raises(ApiError) as e:
        ctl.dac_signal("sine")
    assert e.value.code == "bad_request"


def test_dac_testfiles_writes_the_files_and_their_manifest(ctl, tmp_path):
    ctl.patch_settings({"dac": {"acquisitionS": 0.25, "zero": "Dither alone (AES17)"}})
    folder = tmp_path / "files"
    out = ctl.dac_testfiles(str(folder), ["noise"])
    names = [f["name"] for f in out["files"]]
    assert names == ["zero", "t60"] and out["folder"] == str(folder) and out["format"] == "PCM 48 kHz 24-bit"
    man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert [f["name"] for f in man["files"]] == names
    for f in out["files"]:
        assert (folder / f["path"]).is_file() and f["container"] == "wav"
    # the project's recordings folder when no path is given; two measurements' shared parts written once
    out = ctl.dac_testfiles(measurements=["noise", "thd"])
    names = [f["name"] for f in out["files"]]
    assert len(names) == len(set(names)) and {"zero", "t60", "t0", "pol:two-tone"} <= set(names)
    assert out["folder"].startswith(str(ctl.session.path / "recordings"))
    with pytest.raises(ApiError) as e:
        ctl.dac_testfiles(str(folder), ["fr"])
    assert e.value.code == "bad_measurement"


def test_dac_testfiles_are_the_parts_a_run_plays_at_the_word_length_carried_from_the_check(ctl, tmp_path):
    from dac.signals import make
    # no length stated, the last check's toggle found 20 bits in use on the 24-bit stream: a run dithers its tonal parts
    # at 20 bits (acquire), so the files written for an outside player must be those same parts, digest for digest
    ctl.patch_settings({"dac": {"acquisitionS": 0.25, "zero": "Dither alone (AES17)"}})
    checked(ctl, paths=[{"name": "word length (toggle)", "word": "failed", "figures": {"bitsInUse": 20}}])
    with ctl.lock:
        levels, s = ctl._dac_levels(), ctl.settings
    assert levels["bitsInUse"] == 20 and DS.input_word_length(s, levels) == (20, "toggle")
    out = ctl.dac_testfiles(str(tmp_path / "files"), ["noise"])
    played = {p.name: p.spec for p in DS.plans("noise", s, l1_dbfs=levels["l1Dbfs"], input_bits=20)}
    written = {f["name"]: f for f in out["files"]}
    assert set(written) == set(played) == {"zero", "t60"}
    for name, spec in played.items():
        assert spec.bits == 20 and written[name]["spec"]["bits"] == 20, name
        assert written[name]["digest"] == make(spec).digest, name


# ---- characterising the analyzer as a job [design 7.6] -------------------------------------------------------------------

def test_characterise_runs_as_a_job_with_its_prompts_answered_and_keeps_its_figures(ctl, monkeypatch):
    armed = []
    run = CH.run
    monkeypatch.setattr(CH, "run", lambda ctx, keys: (armed.append(ctx.qa.ceiling_dbv), run(ctx, keys))[1])
    digital(ctl)
    with pytest.raises(ApiError) as e:                               # it plays from the analyzer's outputs: loopback only
        ctl.characterise()
    assert e.value.code == "dac_source_set"                          # (the source's gate first)
    # the steps cable the inputs unbalanced (shorting caps on IN−): the figures are kept for unbalanced inputs
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}, "path": {"mode": "Unbalanced"}})
    with pytest.raises(ApiError) as e:
        ctl.characterise()
    assert e.value.code == "confirm_needed"                          # (only on its sheet's confirmation)
    ctl.qa.settle_s = 0.0                                            # the simulated analyzer settles at once
    assert ctl.characterisation()["figures"] is None
    confirm(ctl)                                                     # the page's hookup, which the start withdraws
    assert ctl.hookup_info()["confirmed"]
    job = ctl.characterise(by="test at the bench", steps=["shorted", "loopback", "polarity"], confirm=char_confirm(ctl))
    assert not ctl.hookup_info()["confirmed"]
    asked = []
    while True:
        j = wait_state(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        asked.append(j["prompt"]["step"])
        assert j["prompt"]["text"] and j["prompt"]["measurement"] == "characterise"
        ctl.continue_job(job["id"], by="test", choice="skip" if j["prompt"]["step"] == "polarity" else None,
                         prompt=j["prompt"]["n"])
        wait_state(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert asked == ["shorted", "loopback", "polarity"]
    # the rate changed inside the job for each capture rate's noise, and back again
    assert ctl.qa.sample_rate == 48000 == ctl.settings["analyzer"]["rate"]
    got = ctl.characterisation()
    fig = got["figures"]
    assert got["rate"] == 48000 and got["wiring"] == "unbalanced" and [s["key"] for s in got["steps"]] == list(CH.STEP_KEYS)
    assert fig["ratesRead"] == [48000, 96000, 192000] and set(fig["stepsRun"]) == {"shorted", "loopback"}
    assert {"0|48000", "0|96000", "0|192000"} <= set(fig["noiseDbv"]) and fig["harmonics"]
    serial = ctl.qa.info.serial if ctl.qa.info else ""
    assert not serial or serial not in json.dumps(got)               # the serial is only ever a key in the baselines
    assert not ctl.hookup_info()["confirmed"] and not ctl.qa.armed   # the bench was rewired: the hookup is asked again
    assert ctl.qa.transport.wiring == {"IN L": "OUT L±", "IN R": "OUT R±"}     # the demo's bench as it was
    assert "Characterised" in j["results"][0]["summary"]
    # armed to the level chosen on its sheet (0 dBV unless another is chosen), never to the characterisation's own
    # loudest tone (+16.5 dBV); the points that need more are left out, each said, and the person is told as it starts
    # what it plays up to and which level would let every step play. Nothing is armed as it
    # starts, before the first prompt (the shorted inputs play nothing): only the loopback's prompt arms the outputs
    assert armed == [None] and Controller.char_arm_dbv() == pytest.approx(16.5, abs=1e-9)
    assert fig["ceilingDbv"] == 0.0 and fig["aboveCeiling"] and all(a["toneDbv"] > 0.0 for a in fig["aboveCeiling"])
    started = next(e["text"] for e in ctl.log() if "Characterisation started" in e["text"])
    assert "up to 0 dBV, the level chosen on its sheet" in started and "+16.5 dBV chosen on the sheet lets every step play" in started
    assert "whatever the project's ceiling" not in started


# ---- the analyzer's outputs under a DAC hookup, recipes, Repeat, the prompt, the check [design 12.3, 12.5, 12.6] ---------

def test_measurements_that_play_from_the_analyzer_are_refused_while_a_dac_is_the_source(ctl):
    """[design 12.3]: the DAC hookup leaves the analyzer's outputs unconnected, so it never covers a tone of the
    analyzer's own."""
    digital(ctl)
    confirm(ctl)
    assert ctl.hookup_info()["confirmed"] and ctl.hookup_info()["key"].startswith("dac|")
    for m in ("fr", "maxout", "gen", "wave"):
        with pytest.raises(ApiError) as e:
            ctl.run(m)
        assert e.value.status == 409 and e.value.code == "dac_source_set", m
        # (changed on purpose: since 0.16.0 Maximum output, the Signal generator and Square & triangle answer as Frequency
        # response does) a page not read on a DAC project answers with its own line: why, and where it is read
        assert e.value.message.startswith("Not read on a DAC project."), m
        assert {"fr": "Stepped frequency sweep", "maxout": "DAC: device and path", "gen": "Level & distortion", "wave": "Out-of-band tests"}[m] in e.value.message, m
    with pytest.raises(ApiError) as e:
        ctl.run_sequence(["fr"])
    assert e.value.code == "dac_source_set"
    with pytest.raises(ApiError) as e:
        ctl.measure_path("pad")
    assert e.value.code == "dac_source_set"
    assert ctl.job is None and not ctl.qa.armed and ctl.qa.transport.voiced_with_source == 0


def _noise_from_dac(monkeypatch, keys=("noise",)):
    """A DAC run of the given keys that plays one short part, analysed to a stub; the capture rate of each kept."""
    _register_like(monkeypatch)
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if p.name == "t60"])
    rates = []

    def acquire(ctx):
        rates.append(ctx.qa.sample_rate)
        return DS.acquire(ctx, "noise")
    for k in keys:
        monkeypatch.setitem(E.ACQUIRE, k, acquire)
        monkeypatch.setitem(E.ANALYSE, k, lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    return rates


def test_a_recipe_step_that_is_a_dac_run_is_refused_as_a_run_would_be_and_captures_at_the_dac_rate(ctl, monkeypatch):
    rates = _noise_from_dac(monkeypatch)
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl, device=SLOW, acquisitionS=0.25)
    rid = ctl.save_recipe({"name": "DAC noise only", "session": {"dut": "device"},
                           "steps": [{"meas": "noise", "name": "Noise", "settings": {}}]}, None, "replace")["id"]
    with pytest.raises(ApiError) as e:                               # the DAC hookup, asked before anything starts
        ctl.run_recipe(rid, show=False)
    assert e.value.status == 409 and e.value.code == "dac_hookup_not_confirmed" and ctl.job is None
    confirm(ctl)
    with pytest.raises(ApiError) as e:                               # [design 12.6]: not checked for this device
        ctl.run_recipe(rid, show=False)
    assert e.value.code == "dac_not_checked" and "Step 1, Noise" in e.value.message and ctl.job is None
    checked(ctl)
    assert ctl.qa.sample_rate == 48000
    j = wait_state(ctl, ctl.run_recipe(rid, show=False)["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert rates == [192000]                                        # [design 7.1], as a Run switches it
    assert ctl.settings["analyzer"]["rate"] == ctl.qa.sample_rate == 48000       # and back after the sequence, as every setting
    assert ctl.session.raw(j["runIds"][-1]).meta["captureSwitched"] == {"fromHz": 48000, "toHz": 192000}
    assert ctl.dac_info()["open"] and ctl.dac_info()["heldDevice"] == SLOW


def test_a_recipe_step_that_plays_from_the_analyzer_is_refused_while_a_dac_is_the_source(ctl):
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl)
    confirm(ctl)
    rid = ctl.save_recipe({"name": "Response", "session": {"dut": "device"},
                           "steps": [{"meas": "fr", "name": "Response", "settings": {}}]}, None, "replace")["id"]
    with pytest.raises(ApiError) as e:
        ctl.run_recipe(rid, show=False)
    assert e.value.code == "dac_source_set" and "Step 1, Response" in e.value.message and ctl.job is None


def test_a_repeat_of_a_dac_run_says_the_capture_rate_switch_with_its_run(ctl, monkeypatch):
    rates = _noise_from_dac(monkeypatch, keys=("xtalk",))
    digital(ctl, device=SLOW, acquisitionS=0.25)
    checked(ctl)
    confirm(ctl)
    job = ctl.repeat("xtalk", show=False)
    end = time.monotonic() + 30
    while not rates and time.monotonic() < end:
        time.sleep(0.01)
    while ctl.jobs[job["id"]].cycle < 1 and time.monotonic() < end:
        time.sleep(0.01)
    ctl.cancel_job(job["id"])
    j = wait_state(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done" and j["runIds"], j
    assert set(rates) == {192000}
    assert ctl.session.raw(j["runIds"][-1]).meta["captureSwitched"] == {"fromHz": 48000, "toHz": 192000}


def test_a_dac_run_waiting_at_a_prompt_stops_when_its_dac_hookup_changes(ctl, monkeypatch):
    _register_like(monkeypatch)
    played = []

    def acquire(ctx):
        ctx.pause("Set the DAC's filter to sharp, then Continue.", {"measurement": "noise"})
        played.append(True)                                          # nothing more plays after a lapsed hookup
        return E.Raw("noise", ctx.qa.sample_rate, {}, {})
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "x", "checks": [], "channels": {"L": {}, "R": {}}})
    digital(ctl, device=SLOW)
    checked(ctl)
    confirm(ctl)
    jid = ctl.run("noise", show=False)["id"]
    j = wait_state(ctl, jid, ("waiting", "done", "failed", "cancelled"))
    assert j["state"] == "waiting", j
    ctl.patch_settings({"dac": {"output": "Balanced"}})              # the DAC's hookup key changes while it waits
    assert not ctl.hookup_info()["confirmed"]
    # (since 0.30.0 a DAC run is stopped at once when its hookup lapses, waiting or not: a Continue after it finds the
    # job already ended)
    try:
        ctl.continue_job(jid, by="test", prompt=j["prompt"]["n"])
    except ApiError as e:
        assert "isn't waiting" in e.message
    j = wait_state(ctl, jid, ("done", "failed", "cancelled"))
    assert j["state"] != "done" and played == []
    assert "hookup" in (j.get("error") or "") + (j.get("cancelReason") or "") + json.dumps(j.get("results"))


def test_a_dac_measurement_needs_the_dac_checked_for_the_device_and_format_in_force(ctl, monkeypatch):
    _noise_from_dac(monkeypatch)
    digital(ctl, device=SLOW, acquisitionS=0.25)
    confirm(ctl)
    with pytest.raises(ApiError) as e:                               # [design 12.6]: no dac run at all
        ctl.run("noise")
    assert e.value.status == 409 and e.value.code == "dac_not_checked" and SLOW_NAME in e.value.message and SLOW not in e.value.message   # (by its name, 0.17.1)
    assert ctl.settings["analyzer"]["rate"] == 48000 and not ctl.dac_info()["open"]     # nothing changed, nothing held
    digital(ctl, device=SHARP)
    checked(ctl, l1=-0.5)                                            # another DAC's check is not this one's
    digital(ctl, device=SLOW)
    confirm(ctl)
    with pytest.raises(ApiError) as e:
        ctl.run("noise")
    assert e.value.code == "dac_not_checked"
    assert ctl.dac_info()["l1Dbfs"] is None and "Not checked" in ctl.dac_info()["checkedWords"]


def test_l1_and_l2_are_the_checked_dacs_own_for_its_format(ctl, monkeypatch):
    digital(ctl, device=SHARP)
    checked(ctl, l1=-0.5, l2=2.0)
    digital(ctl, device=SLOW)
    checked(ctl, l1=-1.5, l2=1.5)
    digital(ctl, device=SHARP)                                       # the earlier check, not the last made
    with ctl.lock:
        assert ctl._dac_levels()["l1Dbfs"] == -0.5 and ctl._dac_levels()["l2V"] == 2.0
    assert ctl.dac_info()["l1Dbfs"] == -0.5 and "checkedWords" not in ctl.dac_info()
    digital(ctl, device=SLOW)
    assert ctl.dac_info()["l1Dbfs"] == -1.5
    digital(ctl, device=SLOW, rate=96000)                            # the same DAC at another format: not known
    with ctl.lock:
        assert ctl._dac_levels() is None
    info = ctl.dac_info()
    assert info["l1Dbfs"] is None and info["checks"] == [] and "96 kHz" in info["checkedWords"]
    # the record's own device and format words count over the settings it was made with
    digital(ctl, device=SHARP, rate=48000)
    checked(ctl, l1=-3.0, device={"id": SLOW, "name": SLOW_NAME}, format="PCM 96 kHz 24-bit")
    digital(ctl, device=SLOW, rate=96000)
    assert ctl.dac_info()["l1Dbfs"] == -3.0


def test_a_held_dac_is_given_back_when_the_source_goes_back_to_the_analyzer_outputs(ctl, monkeypatch):
    rates = _noise_from_dac(monkeypatch)
    digital(ctl, device=SLOW, acquisitionS=0.25)
    checked(ctl)
    confirm(ctl)
    j = wait_state(ctl, ctl.run("noise")["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done" and rates == [192000] and ctl.dac_info()["open"]
    assert ctl.qa.transport.source is not None                       # demo: the held DAC is what the inputs hear
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    info = ctl.dac_info()
    assert not info["open"] and ctl.qa.transport.source is None      # given back: analogue runs read the analyzer again
    state_file = ctl.store.config_dir / "dac" / "devices" / STATE_FILE
    assert read_states(state_file)[SLOW]["volumeDb"] == {"L": -12.0, "R": -12.0}
    assert any("given back" in e["text"] for e in ctl.log())
    confirm(ctl)                                                     # an analogue run reads the analyzer's own outputs
    ctl.patch_settings({"thd": {"fft": 8192}})
    j = wait_state(ctl, ctl.run("thd")["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done" and ctl.qa.transport.voiced_with_source == 0


def test_a_record_kept_at_a_real_start_is_applied_once_demo_mode_attaches_its_device(tmp_path):
    folder, state_file, found = _plant(tmp_path / "config")
    c = Controller(_store(tmp_path), demo=False, fake_realtime=False)
    try:
        assert {p["deviceId"] for p in c.dac_info()["restorePending"]} == {SLOW, "usb-gone"}
        c.patch_settings({"analyzer": {"demo": True}})               # the simulated DACs are attached now
        assert read_states(state_file)[SLOW]["volumeDb"] == found["volumeDb"]
        assert not RS.record_path(folder, SLOW).exists() and c.alerts["dacRestored"]["where"] == SLOW_NAME
        pend = c.dac_info()["restorePending"]
        assert [p["deviceId"] for p in pend] == ["usb-gone"] and pend[0]["why"] == "the device is not attached"
    finally:
        c.shutdown()


# ---- the toggle's word length carried to later runs [AES17 6.7.3 b, 5.1.3; design errata E8] -----------------------------

def test_the_toggles_bits_in_use_are_carried_from_the_dac_check_and_none_without_one(ctl, monkeypatch):
    with ctl.lock:                                                   # a project with no dac run: nothing to carry
        assert (ctl._dac_levels() or {}).get("bitsInUse") is None
    plans = DS.plans                                                 # the check's toggles alone, at 16 bits: quick
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if p.name.startswith("toggle:")])
    digital(ctl, device=SLOW, acquisitionS=0.25, bits=16, checks="All")
    confirm(ctl)
    j = wait_state(ctl, ctl.dac_check(show=False)["id"], ("done", "failed", "cancelled"), timeout=60)
    assert j["state"] == "done", j
    res = ctl.run_record(j["runIds"][0])["results"]["dac"]
    toggle = next(c for c in res["paths"] if c["name"] == "word length (toggle)")
    assert toggle["word"] == "confirmed" and toggle["figures"]["bitsInUse"] == 16   # the simulated DAC keeps all 16
    with ctl.lock:
        levels = ctl._dac_levels()
    assert levels["bitsInUse"] == toggle["figures"]["bitsInUse"]
    # a later check whose toggle found a shorter word: the later one is carried; one with no toggle carries None
    checked(ctl, paths=[{"name": "word length (toggle)", "word": "failed", "figures": {"bitsInUse": 14}}])
    with ctl.lock:
        assert ctl._dac_levels()["bitsInUse"] == 14
    checked(ctl)
    with ctl.lock:
        assert ctl._dac_levels()["bitsInUse"] is None
    # a toggle that couldn't tell (bit 24 under the DAC's noise) or wasn't shown to the stream's bits gives a lower bound,
    # not the word length: dithering later runs at 23 bits would put twice the LSB's dither on a DAC that takes 24
    for word in ("cannot tell", "not shown"):
        checked(ctl, paths=[{"name": "word length (toggle)", "word": word, "figures": {"bitsInUse": 23, "bits": 24}}])
        with ctl.lock:
            assert ctl._dac_levels()["bitsInUse"] is None, word


# ---- a DAC run's recording exported behind a gain before the inputs [design F10 step 1, 5] -------------------------------

def test_a_dac_runs_export_takes_the_gain_before_the_inputs_out_of_its_scale_and_says_so(ctl, monkeypatch):
    import numpy as np
    from app import export as XP
    from qa403 import protocol as P
    plans = DS.plans                                                 # one toggle part at 16 bits: quick
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if p.name.startswith("toggle:")][:1])
    digital(ctl, device=SLOW, acquisitionS=0.25, bits=16, checks="All")
    ctl.patch_settings({"path": {"extL": -20.0}})                    # a 10:1 divider before IN L
    confirm(ctl)
    j = wait_state(ctl, ctl.dac_check(show=False)["id"], ("done", "failed", "cancelled"), timeout=60)
    assert j["state"] == "done", j
    rid = j["runIds"][0]
    part = next(p for p in ctl.run_audio(rid)[1]["parts"] if p != "main")
    volts, vi = ctl.run_audio(rid, part=part)
    ranged, ri = ctl.run_audio(rid, part=part, scale="range")
    # the driver divided IN L's capture by the divider; the export says so and scales by it
    assert vi["extDb"] == ri["extDb"] == [-20.0, 0.0]
    dv = XP.read_wav(volts)[1].astype(np.float64)
    assert np.abs(dv[:, 0]).max() == pytest.approx(10 * np.abs(dv[:, 1]).max(), rel=0.05)    # the same tone both sides
    notes = XP.parse_notes(XP.read_wav(ranged)[2]["ICMT"])
    assert notes[XP.K_GAIN].startswith("IN L -20 dB, IN R +0 dB")
    # 1.0 is ten times IN L's ADC top on the part's range, by the unit's calibration (read from the driver here)
    rng = ri["inputRange"][-1]
    top_l = float(P.adc_to_volts(np.array([P.FULL_SCALE]), rng, ctl.qa.calibration.adc_db[rng][0])[0])
    assert ri["voltsAtOne"] == pytest.approx(10 * top_l, rel=1e-5) and ri["voltsAtOne"] >= 10 * top_l
    assert np.abs(XP.read_wav(ranged)[1]).max() <= 1.0


def test_a_converter_sweep_plays_one_pass_whatever_levels_the_analogue_sweep_left_listed(ctl, monkeypatch):
    """(closing G6c) the analogue Stepped frequency sweep's extra levels (tvf.nest), kept in the settings, made a
    converter sweep play once per level, though the window says its levels are the test's own and the plan counts one
    pass. A converter run makes one pass."""
    passes = []

    def acquire(ctx):
        passes.append(1)
        return E.Raw("tvf", 192000, {}, {"source": "dac"})
    monkeypatch.setitem(E.ACQUIRE, "tvf", acquire)
    monkeypatch.setitem(E.ANALYSE, "tvf", lambda raw, s: {"summary": "DAC sweep", "checks": [], "channels": {"L": {}, "R": {}}, "steps": []})
    ctl.patch_settings({"tvf": {"nest": "-20, -40"}})
    digital(ctl, device=SLOW, acquisitionS=0.25)
    checked(ctl)
    confirm(ctl)
    assert [lab for lab, _ in E.nest_plan("tvf", ctl.settings)] == [""]
    j = wait_state(ctl, ctl.run("tvf")["id"], ("done", "failed", "cancelled"))
    assert len(passes) == 1, (passes, j)


def test_the_plan_before_run_opens_nothing_plays_nothing_and_is_no_run_s_plan(ctl, monkeypatch):
    """(check of 0.31.0) the plan shown before Run (GET /state's dac.plan) builds specifications only: no sink, device,
    player or acquisition is reached, and it goes through the planner's own entry, never DS.plans, which watches what a
    run plays (the format-family tests record it to prove nothing plays before a hookup is confirmed)."""
    def never(*a, **k):
        raise AssertionError("the plan before Run reached a device, a player or an acquisition")
    for name in ("sink_for", "sink_from_settings", "file_player", "demo_player", "_open", "acquire"):
        monkeypatch.setattr(DS, name, never)
    for m in ("tvf", "xtalk", "trend"):
        monkeypatch.setitem(E.ACQUIRE, m, never)
    seen = []
    real = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: (seen.append(a[0]), real(*a, **k))[1])
    digital(ctl, device=SLOW)
    plan = ctl.state()["dac"]["plan"]
    assert set(plan) == {"tvf", "xtalk", "trend", "impulse", "lowlevel"} and plan["lowlevel"] == {"offsets": []} and plan["tvf"]["points"] > 0 and plan["trend"]["samples"] > 0
    # (the volts of the offsets are planned with nothing opened either)
    ctl.patch_settings({"lowlevel": {"what": "All"}, "dac": {"fullScaleV": 2.0}})
    offs = ctl.state()["dac"]["plan"]["lowlevel"]["offsets"]
    assert [(o["asked"], o["played"], o["from"]) for o in offs] == [(x, x, "maker") for x in (0.5, 0.25, 0.125)] and offs[0]["volts"] == pytest.approx(2 ** 0.5)
    assert seen == [] and ctl._dac_held is None
