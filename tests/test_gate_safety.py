"""Safety and files at the API's edge: the output ceiling holds in the analyzer's characterisation as in every run, the
test-file route never deletes or writes over a caller's own files, the paths the API takes are whole paths, and the
export's serial number goes in only on an explicit yes, over HTTP and through the client.

A demo Controller over the simulated analyzer (unpaced), with a Store and a config folder in the test's own temporary
folder; AppServer on port 0 and Client for the HTTP ones. Nothing plays to the computer's audio devices."""
import json
import math
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import export as XP
from app.client import Client, ClientError
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from qa403 import protocol as P
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from conftest import char_confirm  # noqa: E402

SERIAL = "FAKE_0001"                          # the simulated analyzer's
SINE_PEAK_AT_0DBV = math.sqrt(2.0)            # volts: a sine's peak at 0 dBV, the ceiling unless a project raises it


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Safety")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def wait_state(c, jid, states, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def finish(c, job, timeout=30.0):
    j = wait_state(c, job["id"], ("done", "failed", "cancelled"), timeout)
    assert j["state"] == "done", j
    return j


# ---- the output ceiling in the characterisation ----------------------------------------------------------------------

def _spy_outputs(monkeypatch):
    """Every arming of the driver, and the largest sample (volts at the device) the simulated analyzer was asked to
    play, read from the very bytes sent to it. Patched on the classes: the characterisation may make the driver again."""
    armed, peaks = [], []
    arm = QA403.arm

    def spy_arm(self, ceiling_dbv=0.0, *a, **k):
        armed.append(float(ceiling_dbv))
        return arm(self, ceiling_dbv, *a, **k)
    stream = FakeAnalyzer.stream

    def spy_stream(self, out, in_flight=None):
        rng = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
        slot0, slot1 = self.cal.dac_db[rng]
        frac_l, frac_r = P.deinterleave_out(out)
        pad = 10 ** (-float(self.pad_db) / 20)
        v = max(float(np.max(np.abs(P.dac_to_volts(frac_l, rng, slot1)))),
                float(np.max(np.abs(P.dac_to_volts(frac_r, rng, slot0))))) * pad
        peaks.append(v)
        return stream(self, out, in_flight)
    monkeypatch.setattr(QA403, "arm", spy_arm)
    monkeypatch.setattr(FakeAnalyzer, "stream", spy_stream)
    return armed, peaks


def _characterise(c, steps):
    # the sheet's confirmation, at the loudest level the sheet offers under the project's ceiling
    lv = max(x["dbv"] for x in c.characterisation()["sheet"]["levels"] if x["enabled"])
    job = c.characterise(by="test at the bench", steps=steps, level=lv, confirm=char_confirm(c, lv))
    while True:
        j = wait_state(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j
        # the polarity's prompt needs a choice (a plain Continue is never one): left for another time, as before
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"],
                       choice="skip" if j["prompt"].get("needs") == "choice" else None)
        wait_state(c, job["id"], ("running", "done", "failed", "cancelled"))


def _loopback_ready(c, ceiling=None):
    patch = {"dac": {"source": "Analyzer outputs"}, "path": {"mode": "Unbalanced"}}
    if ceiling is not None:
        patch["session"] = {"ceiling": ceiling}
    c.patch_settings(patch)
    c.qa.settle_s = 0.0


def test_at_the_default_ceiling_the_characterisation_never_arms_or_plays_above_it(ctl, monkeypatch):
    armed, peaks = _spy_outputs(monkeypatch)
    _loopback_ready(ctl)
    j = _characterise(ctl, ["loopback"])
    assert j["state"] == "done", j
    fig = ctl.characterisation()["figures"]
    # the outputs were never armed above the project's ceiling, and nothing above it reached the simulated analyzer
    assert armed and max(armed) <= 0.0
    assert peaks and max(peaks) <= SINE_PEAK_AT_0DBV * (1 + 1e-5), max(peaks)
    assert max(peaks) > 0.9 * SINE_PEAK_AT_0DBV          # it did play, up to the ceiling
    # the points whose tone would pass it are dashes with their reason, naming the ceiling that would let them play
    above = fig["aboveCeiling"]
    assert fig["ceilingDbv"] == 0.0 and above
    harm = {a["what"]: a["toneDbv"] for a in above if a["step"] == "harmonics"}
    assert harm["2 dB under +12 dBV"] == pytest.approx(10.0) and harm["2 dB under +6 dBV"] == pytest.approx(4.0)
    assert "8 dB under +6 dBV" not in harm and "12|2" not in fig["harmonics"] and "6|2" not in fig["harmonics"]
    # the point half a decibel under +6 dBV (+5.5 dBV) is left out by the ceiling, never played; the one under 0 dBV fits
    assert harm["0.5 dB under +6 dBV"] == pytest.approx(5.5) and "6|0.5" not in fig["harmonics"]
    assert "0.5 dB under 0 dBV" not in harm and "0|0.5" in fig["harmonics"]
    assert {a["step"] for a in above} >= {"harmonics", "lowFreq", "imd", "rangeSteps", "clip"}
    words = " ".join(n["text"] for n in j["results"][0]["checks"])
    # (every run's level is the sheet's, and its notes name the sheet's level that reads them)
    assert ("Harmonics not read where the tone would pass the level this run played to, 0 dBV at the device: "
            "0.5 dB under +6 dBV, 2 dB under +6 dBV") in words
    assert "The level +10.0 dBV, chosen on the sheet, reads them" in words   # what would let those harmonics play
    assert "Clip points not read" in words and "The level +16.5 dBV, chosen on the sheet, reads them" in words
    assert "project's ceiling" not in words
    # the points that fit ran as before: the lower distances on the lower ranges were read
    assert {"0|2", "6|8", "12|14", "18|20"} <= set(fig["harmonics"])
    # the range steps above the ceiling were read with the tone at the ceiling, and say so
    steps = [a for a in above if a["step"] == "rangeSteps"]
    assert steps and all(a["readAtDbv"] == 0.0 for a in steps) and "12|18" in fig["rangeStepsDb"]
    started = next(e["text"] for e in ctl.log() if "Characterisation started" in e["text"])
    assert "up to 0 dBV" in started and "whatever" not in started          # (zero said "0 dBV")


def test_with_the_ceiling_raised_and_the_hookup_confirmed_for_it_every_step_plays(ctl, monkeypatch):
    armed, peaks = _spy_outputs(monkeypatch)
    _loopback_ready(ctl, ceiling=17.5)
    assert "17.5" in ctl.hookup_info()["key"]                      # a raised ceiling is part of the hookup confirmed
    j = _characterise(ctl, ["loopback"])
    assert j["state"] == "done", j
    fig = ctl.characterisation()["figures"]
    assert max(armed) == pytest.approx(16.5) and fig["ceilingDbv"] == pytest.approx(16.5)
    assert fig["aboveCeiling"] == []
    assert {"6|2", "12|2", "18|8"} <= set(fig["harmonics"])      # +4 and +10 dBV tones, which 0 dBV leaves out
    assert max(peaks) > SINE_PEAK_AT_0DBV * 5                     # louder than 0 dBV, as the raised ceiling allows
    assert max(peaks) <= math.sqrt(2.0) * 10 ** (16.5 / 20) * (1 + 1e-5)
    assert not any("ceiling" in c["text"] for c in j["results"][0]["checks"])


def test_a_ceiling_raised_part_way_lets_the_steps_that_fit_play_and_dashes_the_rest(ctl, monkeypatch):
    # (the sheet's levels are 0, +10 and +16.5 dBV, each held to an open project's ceiling: a ceiling
    # of +10 dBV lets the +10 dBV level play, the points above it dashed)
    armed, peaks = _spy_outputs(monkeypatch)
    _loopback_ready(ctl, ceiling=10.0)
    j = _characterise(ctl, ["loopback"])
    assert j["state"] == "done", j
    fig = ctl.characterisation()["figures"]
    assert max(armed) == pytest.approx(10.0) and max(peaks) <= math.sqrt(2.0) * 10 ** (10.0 / 20) * (1 + 1e-5)
    assert fig["aboveCeiling"] and all(a["toneDbv"] > 10.0 for a in fig["aboveCeiling"])
    assert {"6|2", "12|2"} <= set(fig["harmonics"]) and "12|0.5" not in fig["harmonics"]
    clip = {a["what"] for a in fig["aboveCeiling"] if a["step"] == "clip"}
    assert "+12 dBV" in clip and "0" in fig["clipDbv"] and "6" in fig["clipDbv"]


def test_at_the_default_ceiling_every_step_and_each_rate_change_stays_under_it(ctl, monkeypatch):
    """Not the loopback alone: the shorted inputs and the rate wait change the capture rate inside the job, which makes
    the driver again and arms it again (Controller._rate_in_job), and the swap and the rate wait play tones of their
    own. All of it is held to the 0 dBV ceiling, each arming and each sample the simulated analyzer was asked for. The
    shorted inputs are read with the outputs disarmed, so their changes of rate arm nothing. Since 0.37.0 the outputs
    are disarmed before every change of rate inside the job (the rate wait's own too) and armed again only to read a
    part that plays, under the ceiling: no change of rate is made while armed, and none arms."""
    from app import characterise as CH
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)                    # 87 s on the bench; a second is enough here
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))           # one change of rate each way is the point
    armed, peaks = _spy_outputs(monkeypatch)
    changes = []                                                    # (rate, armings made by that change, armed before it)
    rate_in_job = Controller._rate_in_job

    def spy_rate(self, ctx, rate):
        was, before, was_armed = int(self.qa.sample_rate), len(armed), bool(self.qa.armed)
        out = rate_in_job(self, ctx, rate)
        if int(rate) != was:
            changes.append((int(rate), armed[before:], was_armed))
        return out
    monkeypatch.setattr(Controller, "_rate_in_job", spy_rate)
    _loopback_ready(ctl)
    j = _characterise(ctl, ["shorted", "loopback", "rate-wait", "swap", "polarity"])
    assert j["state"] == "done", j
    assert {r for r, _, _ in changes} >= {48000, 96000}             # the rate did change inside the job, both ways
    assert all(all(x <= 0.0 for x in a) for _, a, _ in changes), changes    # nothing armed above it, ever
    assert all(len(a) == (1 if on else 0) for _, a, on in changes), changes  # armed again once if it was armed, else not
    assert all(not on and a == [] for _, a, on in changes), changes     # no change while armed, and none arms
    assert armed and max(armed) <= 0.0, armed                           # the parts that play were armed for, under it
    assert peaks and max(peaks) <= SINE_PEAK_AT_0DBV * (1 + 1e-5), max(peaks)
    fig = ctl.characterisation()["figures"]
    assert {"shorted", "loopback", "rate-wait", "swap"} <= set(fig["stepsRun"])
    assert fig["ceilingDbv"] == 0.0


def test_the_written_rule_on_the_ceiling_names_the_characterisation_and_how_far_it_plays():
    """README's Safety, the help's ceiling topic and settings.ceiling's docstring say what the program does: a level
    typed at the generator stays at 0 dBV, except the analyzer's own characterisation, in loopback with nothing
    connected, which plays its fixed tones up to a raised ceiling, at most its own loudest tone."""
    from app import settings as ST
    top = f"+{Controller.char_arm_dbv():.1f} dBV"
    assert top == "+16.5 dBV"
    root = Path(__file__).resolve().parent.parent
    safety = (root / "README.md").read_text(encoding="utf-8").split("## Safety", 1)[1].split("\n## ", 1)[0]
    topics = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    ceiling = " ".join(topics["ceiling"]["paras"])
    doc = " ".join(ST.ceiling.__doc__.split())
    for where, words in (("README", " ".join(safety.split())), ("help", ceiling), ("settings.ceiling", doc)):
        assert "characterisation" in words and "loopback" in words and top in words, where


def test_the_refusal_without_the_sheets_confirmation_says_where_to_get_it(ctl):
    # (the page's hookup no longer starts a characterisation, so its refusal is the sheet's)
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}, "path": {"mode": "Unbalanced"}})
    with pytest.raises(ApiError) as e:
        ctl.characterise()
    assert e.value.code == "confirm_needed" and "GET /api/v1/analyzer/characterisation" in e.value.message
    assert "whatever" not in e.value.message


# ---- the test-file route: a caller's own files are never deleted or written over ----------------------------------

def _testfile_settings(c):
    c.patch_settings({"dac": {"acquisitionS": 0.25, "zero": "Dither alone (AES17)"}})


def test_the_route_refuses_a_folder_with_someone_elses_manifest_and_deletes_nothing(ctl, tmp_path):
    _testfile_settings(ctl)
    folder = tmp_path / "mine"
    folder.mkdir()
    notes = folder / "notes.txt"
    notes.write_text("my own notes")
    mf = folder / "manifest.json"
    mf.write_text(json.dumps({"version": 1, "files": [{"path": "notes.txt"}]}))
    with pytest.raises(ApiError) as e:
        ctl.dac_testfiles(str(folder), ["noise"])
    assert e.value.status == 409 and e.value.code == "files_in_the_way" and "manifest.json" in e.value.message
    assert notes.read_text() == "my own notes" and mf.exists()
    assert sorted(p.name for p in folder.iterdir()) == ["manifest.json", "notes.txt"]       # nothing written either
    # over HTTP the same
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        with pytest.raises(ClientError) as e:
            Client(srv.url, srv.token).dac_testfiles(path=str(folder), measurements=["noise"])
        assert e.value.status == 409 and e.value.code == "files_in_the_way"
    finally:
        srv.stop()
    assert notes.read_text() == "my own notes" and mf.exists()


def test_the_route_replaces_its_own_earlier_set_and_leaves_the_rest_of_the_folder(ctl, tmp_path):
    _testfile_settings(ctl)
    folder = tmp_path / "files"
    first = ctl.dac_testfiles(str(folder), ["noise"])
    mine = folder / "my notes.txt"
    mine.write_text("kept")
    again = ctl.dac_testfiles(str(folder), ["noise"])
    assert [f["path"] for f in again["files"]] == [f["path"] for f in first["files"]]
    assert mine.read_text() == "kept"
    for f in again["files"]:
        assert (folder / f["path"]).is_file()
    # a file under a name the set would take, not part of an earlier set of the program's: refused, untouched
    other = tmp_path / "other"
    other.mkdir()
    squat = other / first["files"][0]["path"]
    squat.write_bytes(b"someone's own")
    with pytest.raises(ApiError) as e:
        ctl.dac_testfiles(str(other), ["noise"])
    assert e.value.code == "files_in_the_way" and squat.name in e.value.message
    assert squat.read_bytes() == b"someone's own" and sorted(p.name for p in other.iterdir()) == [squat.name]


# ---- paths are whole paths -------------------------------------------------------------------------------------------

def test_a_relative_path_is_refused_by_the_test_files_and_the_export_and_nothing_lands_in_the_apps_folder(
        ctl, tmp_path, monkeypatch):
    _testfile_settings(ctl)
    here = tmp_path / "cwd"
    here.mkdir()
    monkeypatch.chdir(here)
    with pytest.raises(ApiError) as e:
        ctl.dac_testfiles("files", ["noise"])
    assert e.value.status == 400 and e.value.code == "bad_path" and "full path" in e.value.message
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192, "avg": 2, "level": -6.0, "snr": "Measured"}})
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, path="take.wav")
    assert e.value.status == 400 and e.value.code == "bad_path"
    assert list(here.iterdir()) == []
    # whole paths (and ~) are taken as before, and no path still means the project's own folder
    assert ctl.export_run_audio(rid, path=str(tmp_path / "take.wav"))["path"] == str(tmp_path / "take.wav")
    assert ctl.export_run_audio(rid)["path"].startswith(str(ctl.session.path / "recordings"))
    assert ctl.dac_testfiles(str(tmp_path / "files"), ["noise"])["folder"] == str(tmp_path / "files")


# ---- the export's serial number: only on an explicit yes ------------------------------------------------------------

def test_the_serial_goes_in_only_on_an_explicit_yes_over_get_and_through_the_client(ctl, tmp_path):
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192, "avg": 2, "level": -6.0, "snr": "Measured"}})
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()

    def get(query):
        req = urllib.request.Request(srv.url + f"/api/v1/runs/{rid}/audio.wav" + query)
        req.add_header("Authorization", "Bearer " + srv.token)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))
    try:
        for yes in ("1", "true", "TRUE", "True", "tRuE"):
            status, wav = get(f"?serial={yes}")
            assert status == 200 and XP.parse_notes(XP.read_wav(wav)[2]["ICMT"]).get(XP.K_SERIAL) == SERIAL, yes
        for left_out in ("", "?serial="):
            status, wav = get(left_out)
            assert status == 200 and SERIAL.encode() not in wav, left_out
        for other in ("no", "0", "false", "False", "yes", "on", "off", "2", "true1", " ", " 1", "true ", "1 ", "\t1"):
            status, body = get("?serial=" + urllib.request.quote(other))
            assert status == 400 and body["error"]["code"] == "bad_query" and "serial" in body["error"]["message"], other
        c = Client(srv.url, srv.token)
        for yes in (True, "1", "true", "TRUE"):
            assert SERIAL.encode() in c.run_audio(rid, serial=yes), yes
        for no in (False, None):
            assert SERIAL.encode() not in c.run_audio(rid, serial=no), no
        for other in ("no", "0", "false", "yes", 1, 0, 2.0, [], " 1", "true ", " true"):
            with pytest.raises(ClientError) as e:
                c.run_audio(rid, serial=other)
            assert e.value.status == 400 and e.value.code == "bad_query", other
            with pytest.raises(ClientError):
                c.export_run_audio(rid, path=str(tmp_path / "x.wav"), serial=other)
        assert not (tmp_path / "x.wav").exists()
        asked = c.export_run_audio(rid, path=str(tmp_path / "y.wav"), serial="true")
        assert asked["serialIncluded"] is True and SERIAL not in json.dumps(asked)
    finally:
        srv.stop()
