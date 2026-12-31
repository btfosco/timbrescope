"""The DAC's routes over HTTP [design 12.6]: the devices, the DAC hookup, the DAC check and what GET /dac then says,
Release, the test files and their manifest, a signal read as sent, the characterisation as a job answered at its
prompts, the refusals with their codes and statuses (as docs/api.md lists them), and the command line's new commands.

Where the expected numbers come from: the simulated DAC's own presets (2 V at full scale, its clock offset), the
test-file header of [design 4.3], and [design Appendix B]'s dithered-silence and peaks-between figures (read through
dac.checkvalues.B; their sources are [Dunn AN-5 pp. 109-110] and [Dunn AN-5 pp. 39-40]).

Everything runs in demo mode (a Controller over the simulated analyzer, unpaced, its Store and config folder in the
test's own temporary folder) behind an AppServer on a free port, called through app.client.Client; the one call
outside demo has the analyzer's connect replaced, as tests/test_api_edges.py does, so no hardware is ever looked for.
Nothing plays to the computer's audio devices."""
import fcntl
import json
import math
import os
import wave
from pathlib import Path

import pytest

import dac.native as N
from app import client as CL
from app import dacsource as DS
from app import server as SV
from app.client import Client, ClientError
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from dac import errors as DE
from dac.checkvalues import B
from dac.model import WORDS
from dac.sim.presets import DEMO_DACS
from dac.sink import restore as RS
from dac.sink.simulated import STATE_FILE, default_state, read_states
from conftest import char_confirm  # noqa: E402

SHARP, SLOW, DSD = "sim-sharp-filter", "sim-slow-filter", "sim-dsd"
SLOW_DEV, SLOW_SIM = next((dev, make()) for dev, make in DEMO_DACS if dev.id == SLOW)
BY = "the DAC API test, at the bench"
QUICK_CHECK = {"source": "Audio device", "device": SLOW, "checks": "Rate, level and continuity", "acquisitionS": 0.25}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    c = Client(srv.url, srv.token)
    c.new_project("DAC over HTTP", dut="none")
    c.set(analyzer={"settle": 0.1})
    c.connect(demo=True)
    yield c, ctl, srv, tmp_path
    ctl.shutdown()
    srv.stop()


def confirm(c):
    return c.confirm_hookup(by=BY, key=c.hookup()["key"])


def refused(f, *a, **kw):
    with pytest.raises(ClientError) as e:
        f(*a, **kw)
    return e.value


def short_check(monkeypatch, keep=("left", "right", "t20", "ladder:0")):
    """The DAC check with fewer parts: the guided check on each channel, one level and full scale (L1, L2, the clock
    and the channels are found from these; the rate check and the ladder's lower steps are left out to keep it quick)."""
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if meas != "dac" or p.name in keep])


# ---- the devices, the DAC hookup, the DAC check, GET /dac, Release ------------------------------------------------------

def test_the_dac_is_checked_over_http_and_released_back_as_it_was_found(app, monkeypatch):
    c, ctl, srv, tmp = app
    short_check(monkeypatch)
    devs = c.audio_devices()
    assert [d["id"] for d in devs["devices"]] == [SHARP, SLOW, DSD, "sim-dsd512"] and devs["demo"] is True
    assert devs["source"] == "Analyzer outputs" and "words" not in devs
    slow = next(d for d in devs["devices"] if d["id"] == SLOW)
    assert slow["volume"] is True and slow["dop"] is False and 192000 in slow["rates"]
    # the DAC's own measurement with the analyzer's outputs as the source: 400, before anything else is asked
    e = refused(c.dac_check)
    assert (e.status, e.code) == (400, "dac_source_needed") and "Audio device or File playback" in e.message
    c.set(dac=QUICK_CHECK)
    h = c.hookup()                                         # the DAC's own hookup: [design 12.3]'s five checks, its key
    assert h["dac"] is True and h["confirmed"] is False
    assert h["key"].rsplit("|project ", 1)[0] == f"dac|Audio device|{SLOW}|PCM|Unbalanced|in balanced|demo" and len(h["checks"]) == 5
    assert "nothing is connected to the analyzer's outputs" in h["checks"][0] and "0 dB for the session" in h["checks"][2]
    assert "sole use" in h["checks"][4] and SLOW_DEV.name in h["checks"][4]
    e = refused(c.dac_check)
    assert (e.status, e.code) == (409, "dac_hookup_not_confirmed")
    before = c.dac()
    assert before["route"] == "Audio device" and before["device"]["id"] == SLOW and before["open"] is False
    assert before["checks"] == [] and before["l1Dbfs"] is None and "Not checked" in before["checkedWords"]
    confirm(c)
    assert c.hookup()["confirmed"] is True
    # [design 12.6]: any other DAC measurement before the DAC check is refused, and nothing starts
    e = refused(c.request, "POST", "/api/v1/run", {"measurement": "nmod", "show": False})
    assert (e.status, e.code) == (409, "dac_not_checked") and "DAC check" in e.message
    assert c.state()["job"] is None and c.dac()["open"] is False
    job = c.request("POST", "/api/v1/dac/check", {"show": False})
    assert job["kind"] == "run" and job["measurements"] == ["dac"]
    j = c.wait(job["id"], 120)
    assert j["state"] == "done", j
    pb = j["progress"]["playback"]                          # [design 12.6]: the job carries the playback's state
    assert pb["device"] == SLOW_DEV.name and pb["seconds"] > 0.2 and pb["underruns"] == 0
    d = c.dac()
    names = [x["name"] for x in d["checks"]]
    assert {"rate", "level", "continuity", "channels"} <= set(names)
    assert all(x["word"] in WORDS for x in d["checks"]) and set(WORDS) == {"confirmed", "not shown", "cannot tell", "failed"}
    words = {x["name"]: x["word"] for x in d["checks"]}
    assert words["continuity"] == "confirmed" and words["channels"] == "confirmed"     # a clean DAC, left to left
    # L1 and L2 of the simulated DAC [design 9.1]: full scale reached (0 dBFS), 2 V RMS at it (its preset), within
    # 0.02 V
    assert d["l1Dbfs"] == pytest.approx(0.0, abs=0.05) and d["l2V"] == pytest.approx(SLOW_SIM.full_scale_v, abs=0.02)
    assert d["gainDbVfs"] == pytest.approx(6.02, abs=0.05)          # 2 V at full scale: 20 log10(2) = 6.02 dBV
    # the clock offset against the analyzer's: the simulated DAC's own -47.1 ppm, within 0.5 ppm
    assert d["ppm"] == pytest.approx(SLOW_SIM.ppm, abs=0.5) and d["driftPpmPerS"] is not None
    assert d["checkedAt"] and d["runId"] == j["runIds"][0] and d["sentence"]
    # held for the session: sole use, the volume at unity, the state file of the simulated device says so too
    assert d["open"] is True and d["soleUse"] is True and d["readback"]["volumeDb"] == {"L": 0.0, "R": 0.0}
    state_file = tmp / "cfg" / "dac" / "devices" / STATE_FILE
    assert read_states(state_file)[SLOW]["volumeDb"] == {"L": 0.0, "R": 0.0}
    assert c.state()["dac"]["checks"] == d["checks"]                 # GET /state carries the same block
    res = c.results("dac")["results"]
    assert res["generic"] == "dac" and res["dac"]["paths"] == d["checks"]
    # Release: the simulated device back as it was found (its own volume, not unity), the stream closed
    out = c.dac_release()
    assert out["released"] is True and out["device"] == SLOW and out["restored"] is True and out["dac"]["open"] is False
    found = default_state(SLOW_DEV)
    back = read_states(state_file)[SLOW]
    assert back["volumeDb"] == found["volumeDb"] != {"L": 0.0, "R": 0.0} and back["soleUse"] is None
    assert c.dac()["open"] is False and c.dac()["readback"] is None
    assert c.dac_release()["released"] is False                      # nothing held: nothing to give back


# ---- restore records kept for a device not attached, dismissed [design 4.1] ---------------------------------------------

def test_a_kept_restore_record_is_dismissed_but_never_one_another_session_holds(app, capsys, monkeypatch):
    c, ctl, srv, tmp = app
    folder = tmp / "cfg" / "dac" / Controller.DAC_DEVICES
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for did, name in (("usb-gone", "A DAC not attached"), ("usb-other", "A DAC not attached either"),
                      ("usb-held", "A DAC another session holds")):
        rec = RS.RestoreRecord(did, name, {"rate": 44100}, f"sim:{folder / STATE_FILE}", pid=999999)
        paths[did] = RS.record_path(folder, did)
        RS.atomic_write_json(paths[did], rec.to_json())                  # what a session that died leaves: no writer's lock
    # another running session: it holds its record's writer's lock (an exclusive flock, on a descriptor of its own)
    fd = os.open(RS.lock_path(paths["usb-held"]), os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        assert RS.writer_running(paths["usb-held"])
        why = {p["deviceId"]: p["why"] for p in c.dac()["restorePending"]}
        assert why == {"usb-gone": "the device is not attached", "usb-other": "the device is not attached",
                       "usb-held": "another session holds the device"}
        assert {p["deviceId"] for p in c.state()["dac"]["restorePending"]} == set(why)
        # one device by its id: only that record goes, nothing is put back
        out = c.dac_dismiss("usb-gone")
        assert out["dismissed"] == ["usb-gone"] and not paths["usb-gone"].exists()
        assert {p["deviceId"] for p in out["dac"]["restorePending"]} == {"usb-other", "usb-held"}
        assert any("dismissed" in e["text"] and "A DAC not attached" in e["text"] for e in c.log())
        # the one another session holds, asked by name: never dismissed
        assert c.dac_dismiss("usb-held")["dismissed"] == [] and paths["usb-held"].exists()
        # every one (the command line): all but the held one
        monkeypatch.setattr(CL, "Client", lambda: Client(srv.url, srv.token))
        assert CL.main(["dac-dismiss"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["dismissed"] == ["usb-other"] and not paths["usb-other"].exists() and paths["usb-held"].exists()
        assert [p["deviceId"] for p in c.dac()["restorePending"]] == ["usb-held"]
        assert c.dac_dismiss()["dismissed"] == []                         # nothing left to dismiss
        e = refused(c.request, "POST", "/api/v1/dac/dismiss", {"device": 7})
        assert (e.status, e.code) == (400, "bad_request")
        e = refused(c.request, "POST", "/api/v1/dac/dismiss", {"id": "usb-held"})
        assert (e.status, e.code) == (400, "bad_request") and e.body["allowed"] == ["device"]
    finally:
        os.close(fd)
    assert not RS.writer_running(paths["usb-held"])                      # that session gone: now it can be dismissed
    assert c.dac_dismiss("usb-held")["dismissed"] == ["usb-held"] and c.dac()["restorePending"] == []


# ---- test files and their manifest --------------------------------------------------------------------------------------

def test_test_files_and_their_manifest_are_written_into_the_folder_asked(app, monkeypatch):
    c, ctl, srv, tmp = app
    c.set(dac={"source": "Test files", "acquisitionS": 0.25, "zero": "Dither alone (AES17)"})
    folder = tmp / "files"
    out = c.dac_testfiles(str(folder), ["noise"])
    names = [f["name"] for f in out["files"]]
    assert names == ["zero", "t60"] and [f["number"] for f in out["files"]] == [1, 2]
    assert out["folder"] == str(folder) and out["measurements"] == ["noise"] and out["format"] == "PCM 48 kHz 24-bit"
    # the header of [design 4.3], as the manifest records it: 1 s of 997 Hz at -20 dBFS, eight symbols of four tones
    hd = out["header"]
    assert hd["pilotHz"] == 997.0 and hd["pilotDbfs"] == -20.0 and hd["pilotS"] == 1.0
    assert hd["tonesHz"] == [1200.0, 1600.0, 2000.0, 2400.0] and hd["symbols"] == 8 and hd["numberBits"] == 12
    man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert [f["name"] for f in man["files"]] == names and man["header"] == hd
    for f in out["files"]:
        with wave.open(str(folder / f["path"]), "rb") as w:            # 24-bit, two channels, at the DAC's rate
            assert (w.getframerate(), w.getsampwidth(), w.getnchannels()) == (48000, 3, 2)
            assert w.getnframes() == f["frames"] and f["headerFrames"] == int(round(hd["seconds"] * 48000))
    # a relative folder is the caller's, made whole by the client
    monkeypatch.chdir(tmp)
    assert c.dac_testfiles("rel", ["noise"])["folder"] == str(tmp / "rel")
    assert (tmp / "rel" / "manifest.json").is_file()
    # the project's recordings folder when none is given; refusals
    assert c.dac_testfiles()["folder"].startswith(c.project()["path"])
    assert refused(c.dac_testfiles, str(folder), ["fr"]).code == "bad_measurement"
    e = refused(c.request, "POST", "/api/v1/dac/testfiles", {"measurements": "noise"})
    assert (e.status, e.code) == (400, "bad_request")
    e = refused(c.request, "POST", "/api/v1/dac/testfiles", {"folder": str(folder)})
    assert (e.status, e.code) == (400, "bad_request") and e.body["allowed"] == ["path", "measurements"]


# ---- a signal read as sent ----------------------------------------------------------------------------------------------

def test_a_signal_is_read_as_sent_with_its_four_figures_and_its_thdn(app):
    c, ctl, srv, tmp = app
    out = c.dac_signal({"kind": "sine", "rate": 48000, "bits": 16, "level": -1.0, "freq": 997.0})
    db = out["figures"]["db"]
    assert db["rmsDbfs"] == pytest.approx(-1.0, abs=0.001)          # dBFS: RMS against a full-scale sine [AES17 3.12.3]
    assert db["peakFormulaDb"] == pytest.approx(-1.0, abs=0.001)
    assert db["largestSampleDb"] == pytest.approx(-1.0, abs=0.01) and db["truePeakDb"] == pytest.approx(-1.0, abs=0.01)
    assert out["lines"][0]["freq"] == 997.0 and out["digest"].startswith("sha256:") and out["period"] == 48000
    # THD+N as sent: triangular dither for 16 bits, 20 Hz to 20 kHz at 48 kHz, is [design Appendix B]'s -94.12 dBFS
    # (3.01 - 6.02 N dBFS scaled to the band [Dunn AN-5 p. 109]); against a tone at -1 dBFS that is -93.12 dB (within
    # 0.2 dB: one second of one seed's dither)
    assert out["asSent"]["thdnDb"] == pytest.approx(B["dither_silence_16_dbfs"][48000] + 1.0, abs=0.2)
    assert out["asSent"]["band"] == [20.0, 20000.0]
    assert c.dac_signal({"kind": "sine", "rate": 48000, "bits": 16, "level": -1.0, "freq": 997.0})["digest"] == out["digest"]
    e = refused(c.dac_signal, {"kind": "sine", "rate": 48000, "bits": 24, "level": 1.0})     # over full scale
    assert (e.status, e.code) == (400, "bad_signal")
    e = refused(c.dac_signal, {"kind": "sine"})                       # a field missing: named in words, not a key's repr
    assert (e.status, e.code) == (400, "bad_signal") and "has no rate" in e.message and "'rate'" not in e.message
    assert (e.status, e.code) == (400, "bad_signal")
    for body in ({"spec": "sine"}, {}):
        e = refused(c.request, "POST", "/api/v1/dac/signal", body)
        assert (e.status, e.code) == (400, "bad_request")


def test_the_four_level_figures_are_each_their_own(app):
    """[design 9.1]: only RMS is in dBFS [AES17 3.12.3]; a signal that isn't one sine is set by its peak. Two signals
    where the figures part."""
    c, ctl, srv, tmp = app
    # a quarter-rate tone with its crests midway between samples: the true peak is [design Appendix B]'s 3.01 dB above
    # the largest code (20 log10 cos 45°, by [Dunn AN-5 pp. 39-40]'s reasoning), while the RMS, the peak by formula
    # and the true peak of one sine are the level asked
    db = c.dac_signal({"kind": "peaks-between", "rate": 48000, "bits": 24, "level": -6.0, "params": {"divisor": 4}})["figures"]["db"]
    assert db["truePeakDb"] - db["largestSampleDb"] == pytest.approx(B["peaks_between_db"][4], abs=0.02)
    assert db["largestSampleDb"] == pytest.approx(-6.0 - B["peaks_between_db"][4], abs=0.02)
    assert db["rmsDbfs"] == pytest.approx(-6.0, abs=0.01) and db["peakFormulaDb"] == pytest.approx(-6.0, abs=0.01)
    # two tones of equal amplitude set by their joint peak at -6 dB: each tone is half that peak, so the RMS against a
    # full-scale sine's is 20 log10(sqrt(2) x 0.5 x peak), 3.01 dB under the peak by formula (computed here)
    out = c.dac_signal({"kind": "pair", "rate": 48000, "bits": 24, "level": -6.0, "params": {"f1": 1000, "f2": 1500}})
    db = out["figures"]["db"]
    a = 10 ** (-6.0 / 20) / 2
    assert db["rmsDbfs"] == pytest.approx(20 * math.log10(math.sqrt(2 * a * a / 2) * math.sqrt(2)), abs=0.01)
    assert db["rmsDbfs"] == pytest.approx(-9.01, abs=0.01)
    amps = [ln["amp"] for ln in out["lines"] if ln["channel"] == "L"]
    assert db["rmsDbfs"] == pytest.approx(20 * math.log10(math.sqrt(sum(x * x for x in amps))), abs=0.01)
    assert db["peakFormulaDb"] == pytest.approx(-6.0, abs=0.01) and db["peakFormulaDb"] - db["rmsDbfs"] > 2.9


# ---- characterising the analyzer as a job, its prompts answered over HTTP ------------------------------------------------

def test_the_characterisation_runs_with_its_prompts_answered_and_its_figures_come_back(app):
    c, ctl, srv, tmp = app
    c.set(dac={"source": "Audio device"})
    e = refused(c.characterise, by=BY)
    assert (e.status, e.code) == (409, "dac_source_set")            # it plays from the analyzer's own outputs
    c.set(dac={"source": "Analyzer outputs"}, path={"mode": "Unbalanced"})
    # ... into its own inputs, nothing between them: started only on its own sheet's confirmation, whose first check
    # says so (the page's hookup no longer starts it)
    e = refused(c.characterise, by=BY)
    assert (e.status, e.code) == (400, "confirm_needed") and "GET /api/v1/analyzer/characterisation" in e.message
    e = refused(c.characterise, by=BY, steps=["nonsense"])
    assert (e.status, e.code) == (400, "bad_request") and "shorted" in e.message
    got = c.characterisation()
    assert got["figures"] is None and "characterise it" in got["words"]
    assert [s["key"] for s in got["steps"]] == ["shorted", "loopback", "rate-wait", "swap", "polarity"]
    ctl.qa.settle_s = 0.0                                            # the simulated analyzer settles at once
    confirm(c)                                                       # the page's hookup, which the start withdraws
    assert c.hookup()["confirmed"] is True
    job = c.characterise(by=BY, confirm=char_confirm(c))
    assert c.hookup()["confirmed"] is False
    assert job["kind"] == "characterise"
    asked = []
    for _ in range(10):
        j = c.wait(job["id"], 120)
        if j["state"] != "waiting":
            break
        p = j["prompt"]
        asked.append(p["step"])
        assert p["measurement"] == "characterise" and p["text"]
        c.continue_job(job["id"], by=BY, choice="skip" if p["step"] == "polarity" else None)
    assert j["state"] == "done", j
    assert asked == ["shorted", "loopback", "swap", "polarity"]     # every default step: all but the rate wait
    got = c.characterisation()
    fig = got["figures"]
    assert got["rate"] == 48000 and got["wiring"] == "unbalanced" and fig is not None
    assert {"shorted", "loopback", "swap"} <= set(fig["stepsRun"]) and fig["ratesRead"] == [48000, 96000, 192000]
    assert {"0|48000", "0|96000", "0|192000"} <= set(fig["noiseDbv"]) and fig["harmonics"] and fig["channelDiff"]
    serial = ctl.qa.info.serial if ctl.qa.info else ""
    assert not serial or serial not in json.dumps(got)               # the serial is a key in the baselines only
    assert c.hookup()["confirmed"] is False                          # the bench was rewired: asked again


# ---- refusals ----------------------------------------------------------------------------------------------------------

def test_outside_demo_the_computers_audio_output_is_refused_as_not_built(app, monkeypatch):
    c, ctl, srv, tmp = app
    monkeypatch.setattr(ctl, "connect", lambda **kw: None)            # the simulated analyzer stays: never a real one
    ctl.settings["analyzer"]["demo"] = False
    monkeypatch.setattr(DS, "_fake_of", lambda qa: None)              # ... and app.dacsource takes it for a real one
    devs = c.audio_devices()
    assert devs["devices"] == [] and devs["demo"] is False and "not built yet" in devs["words"]
    c.set(dac={"source": "Audio device", "device": "a-usb-dac"})
    h = c.hookup()
    assert h["key"].rsplit("|project ", 1)[0] == "dac|Audio device|a-usb-dac|PCM|Unbalanced|in balanced"   # no "|demo"
    confirm(c)
    rate = c.settings()["analyzer"]["rate"]
    e = refused(c.dac_check)
    assert (e.status, e.code) == (409, "dac_not_built") and "not built yet" in e.message
    assert c.state()["job"] is None and c.settings()["analyzer"]["rate"] == rate    # nothing started, nothing left changed
    assert "not built yet" in c.dac()["words"] and c.dac()["open"] is False
    # test files work on a real analyzer now: their route is not refused
    c.set(dac={"source": "Test files"})
    assert c.dac()["device"]["id"] == "test-files" and "words" not in c.dac()


def test_the_dac_refusals_table_matches_the_controller_and_a_stray_refusal_keeps_its_code(app, monkeypatch):
    c, ctl, srv, tmp = app
    table = {e.code: e.status for e in SV.DAC_REFUSALS}
    contract = {"dac_source_needed": 400, "dac_hookup_not_confirmed": 409, "dac_not_checked": 409,
                "dac_path_not_exact": 409, "dac_device_busy": 409, "dac_device_gone": 409,
                "dac_format_not_offered": 400, "dop_not_locked": 409, "dac_not_built": 409,
                "dac_file_not_heard": 409, "dac_no_person": 409, "dac_peak_over_limit": 409, "dac_refused": 409,
                "dac_older_test_files": 409,                                 # (0.52.0: old test files stop the run)
                "dac_file_too_long": 409}                                    # (a file longer than one recording holds)
    assert table == contract                                    # the refusals docs/api.md lists, statuses included
    for code, status in table.items():                                # as the controller answers each from the sink
        assert Controller._dac_error(DE.Refused(code, "words")).status == status, code
    assert Controller._dac_error(DE.NotBuilt("waits for the bench")).code == "dac_not_built"
    codes = {getattr(DS, k) for k in dir(DS) if k.startswith("CODE_")}
    assert codes <= set(table)                                        # every code app.dacsource raises is listed
    # the reference lists each, with its status (scripts/gen_api_reference.py gathers them from the code)
    ref = (Path(__file__).resolve().parents[1] / "docs" / "api-reference.md").read_text(encoding="utf-8")
    for code, status in table.items():
        assert f"| `{code}` | {status} |" in ref, code
    # a refusal that reaches a route unanswered keeps its code, status and condition: never a 500
    monkeypatch.setattr(ctl, "dac_signal", lambda spec: (_ for _ in ()).throw(DE.NotLocked("the DoP stream wasn't locked")))
    e = refused(c.dac_signal, {"kind": "sine"})
    assert (e.status, e.code) == (409, "dop_not_locked") and e.message == "the DoP stream wasn't locked"
    monkeypatch.setattr(ctl, "dac_signal", lambda spec: (_ for _ in ()).throw(
        DS.Refusal(DS.CODE_PATH, "the volume didn't read back at 0 dB", condition="volume")))
    e = refused(c.dac_signal, {"kind": "sine"})
    assert (e.status, e.code, e.body.get("condition")) == (409, "dac_path_not_exact", "volume")
    # a device's refusal that got past app.dacsource: as it would have worded it, an API code with its condition
    monkeypatch.setattr(ctl, "dac_signal", lambda spec: (_ for _ in ()).throw(DE.OpenRefused("busy", "another program has it")))
    e = refused(c.dac_signal, {"kind": "sine"})
    assert (e.status, e.code, e.body.get("condition")) == (409, "dac_device_busy", "busy")
    monkeypatch.setattr(ctl, "dac_signal", lambda spec: (_ for _ in ()).throw(DE.OpenRefused("rate", "the rate read back as 44.1 kHz")))
    e = refused(c.dac_signal, {"kind": "sine"})
    assert (e.status, e.code, e.body.get("condition")) == (409, "dac_path_not_exact", "rate")
    # a code of the sink's own is never answered as if it were an API code: dac_refused, the code behind it as condition
    monkeypatch.setattr(ctl, "dac_signal", lambda spec: (_ for _ in ()).throw(DE.SignalRefused("over_full_scale", "over full scale")))
    e = refused(c.dac_signal, {"kind": "sine"})
    assert (e.status, e.code, e.body.get("condition"), e.message) == (409, "dac_refused", "over_full_scale", "over full scale")
    monkeypatch.setattr(ctl, "dac_signal", lambda spec: (_ for _ in ()).throw(ApiError(400, "bad_signal", "x")))
    assert refused(c.dac_signal, {"kind": "sine"}).code == "bad_signal"
    monkeypatch.setattr(ctl, "dac_signal", lambda spec: (_ for _ in ()).throw(KeyError("a bug")))
    assert refused(c.dac_signal, {"kind": "sine"}).status == 500       # anything else is still a bug, said as one


# ---- the command line ---------------------------------------------------------------------------------------------------

def test_the_command_line_has_each_dac_command(app, monkeypatch, capsys, tmp_path):
    c, ctl, srv, tmp = app
    monkeypatch.setattr(CL, "Client", lambda: Client(srv.url, srv.token))

    def run(*argv):
        code = CL.main(list(argv))
        return code, json.loads(capsys.readouterr().out)

    code, out = run("audio-devices")
    assert code == 0 and [d["id"] for d in out["devices"]] == [SHARP, SLOW, DSD, "sim-dsd512"]
    code, out = run("dac")
    assert code == 0 and out["source"] == "Analyzer outputs"
    code, out = run("dac-signal", "kind=sine", "rate=48000", "bits=24", "level=-1")
    assert code == 0 and out["figures"]["db"]["rmsDbfs"] == pytest.approx(-1.0, abs=0.001) and out["spec"]["kind"] == "sine"
    code, again = run("dac-signal", '{"kind": "sine", "rate": 48000, "bits": 24, "level": -1}')
    assert code == 0 and again["digest"] == out["digest"]
    code, out = run("dac-check")                                       # the analyzer's outputs as the source: refused
    assert code == 1 and out["error"]["code"] == "dac_source_needed" and out["error"]["status"] == 400
    code, out = run("characterise", "--by", BY, "--step", "shorted")
    assert code == 1 and out["error"]["code"] == "confirm_needed"
    code, out = run("characterisation")
    assert code == 0 and out["figures"] is None and out["steps"]
    c.set(dac={"source": "Test files", "acquisitionS": 0.25})
    code, out = run("dac-testfiles", "--path", str(tmp_path / "cli"), "--measurement", "noise", "--measurement", "thd")
    assert code == 0 and out["measurements"] == ["noise", "thd"] and (tmp_path / "cli" / "manifest.json").is_file()
    code, out = run("dac-release")
    assert code == 0 and out["released"] is False
    for bad in (["dac-signal", "kindsine"], ["dac-signal", '{"kind": '], ["dac-testfiles", "noise"]):
        with pytest.raises(SystemExit) as e:                           # said before anything is sent
            CL.main(bad)
        assert e.value.code == 2
    capsys.readouterr()
    # dac-check and characterise parse their options (a parser's view, no call made)
    ns = {}
    real = CL.argparse.ArgumentParser.parse_args

    def grab(self, argv=None, namespace=None):
        ns["a"] = real(self, argv, namespace)
        raise SystemExit(0)
    monkeypatch.setattr(CL.argparse.ArgumentParser, "parse_args", grab)
    for argv, want in ((["dac-check", "--wait", "--no-show"], {"wait": True, "no_show": True}),
                       (["characterise", "--by", "me", "--step", "shorted", "--step", "swap"], {"by": "me", "step": ["shorted", "swap"]}),
                       (["dac-testfiles"], {"path": None, "measurement": None})):
        with pytest.raises(SystemExit):
            CL.main(argv)
        assert {k: getattr(ns["a"], k) for k in want} == want, argv
