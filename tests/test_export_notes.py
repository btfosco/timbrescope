"""F10's export [design F10 step 1, 5, 6]: a run's WAV carries its own scale and a random unit label, in the file
and in a text file beside it, the serial number only when asked, never a host name, user name or path; a second form
scaled to the input range; and the WAV is not the kept record (32-bit float rounds).

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder.

Everything asserted is the program's own export as [design F10 step 1, 5] asks for it; the WAV itself is the RIFF
WAVE format; the ADC's full count by the range comes from the driver's own table (qa403)."""
import copy
import getpass
import json
import math
import os
import time
from pathlib import Path

import numpy as np
import pytest

from app import export as XP
from app.capture import wav_header
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import protocol as P

SERIAL = "FAKE_0001"                          # the simulated analyzer's


def finish(c, job, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            assert j["state"] == "done", j
            return j
        time.sleep(0.01)
    raise AssertionError(f"job never finished: {c.job_info(job['id'])}")


def thd_run(c, **thd):
    c.patch_settings({"thd": dict({"fft": 8192, "avg": 2, "level": -6.0, "snr": "Measured"}, **thd)})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    return finish(c, c.run("thd"))["runIds"][0]


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Export")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


def samples_and_rest(wav: bytes):
    """The data chunk's bytes and everything else (the header and the notes): the samples are what the run recorded,
    so a short name met by chance among them would be no leak; the rest is searched for every name."""
    n = int.from_bytes(wav[40:44], "little")
    assert wav[36:40] == b"data"
    return wav[44:44 + n], wav[:44] + wav[44 + n:]


def test_the_file_and_the_text_beside_it_carry_the_scale_and_the_unit_label_and_nothing_of_the_machine(ctl, tmp_path):
    rid = thd_run(ctl)
    out = ctl.export_run_audio(rid)
    wav_path, txt_path = Path(out["path"]), Path(out["notesPath"])
    assert txt_path == wav_path.with_suffix(".txt") and txt_path.exists()
    wav, text = wav_path.read_bytes(), txt_path.read_text(encoding="utf-8")
    fs, data, info = XP.read_wav(wav)
    assert fs == 48000 and data.shape == (out["frames"], 2)
    # the scale read back from the WAV's chunk and from the text file is the scale used
    assert XP.volts_at_one(info["ICMT"]) == XP.volts_at_one(text) == out["voltsAtOne"] == 1.0
    assert info["ICMT"] == text and info["ISFT"] == XP.SOFTWARE
    notes = XP.parse_notes(text)
    assert notes[XP.K_RATE] == "48000 Hz" and notes[XP.K_RUN] == rid and notes[XP.K_PART] == "main"
    assert notes[XP.K_RANGE] == f"{ctl.run_record(rid)['results']['inputRange']:+d} dBV" and "(thd)" in notes[XP.K_MEAS]
    # the unit's label, the one the program keeps for this unit, and not its serial
    label = XP.unit_label(ctl.store, SERIAL)
    assert label.startswith(XP.LABEL_PREFIX) and out["unitLabel"] == label and notes[XP.K_UNIT] == label
    assert label.encode() in wav and SERIAL.encode() not in wav and SERIAL not in text and XP.K_SERIAL not in notes
    # no host name, user name or path, as bytes anywhere in the WAV and the text file
    samples, rest = samples_and_rest(wav)
    names = {os.uname().nodename, os.uname().nodename.split(".")[0], getpass.getuser()}
    paths = {str(tmp_path), str(Path.home()), str(ctl.session.path), str(wav_path.parent), os.sep + "Users" + os.sep,
             "/private/", "/var/", "/tmp/"}
    for s in names | paths:
        b = s.encode()
        assert b not in rest and s not in text, s
        if len(b) >= 6:                                              # longer names: not even among the samples
            assert b not in samples, s
    # the notes in a normalised export: the peak is what 1.0 stands for
    loud, li = ctl.run_audio(rid, normalise=True)
    lt = XP.read_wav(loud)[2]["ICMT"]
    assert XP.volts_at_one(lt) == li["voltsAtOne"] == pytest.approx(li["peakV"], rel=1e-5) and "normalised" in lt


def test_the_serial_goes_in_only_when_asked_each_time(ctl):
    rid = thd_run(ctl)
    asked = ctl.export_run_audio(rid, serial=True)
    wav, text = Path(asked["path"]).read_bytes(), Path(asked["notesPath"]).read_text(encoding="utf-8")
    assert SERIAL.encode() in wav and XP.parse_notes(text)[XP.K_SERIAL] == SERIAL and asked["serialIncluded"] is True
    again = ctl.export_run_audio(rid)                                # not asked this time: not there, though asked before
    wav2 = Path(again["path"]).read_bytes()
    assert SERIAL.encode() not in wav2 and SERIAL not in Path(again["notesPath"]).read_text() and again["serialIncluded"] is False
    assert SERIAL.encode() not in ctl.run_audio(rid)[0] and SERIAL.encode() in ctl.run_audio(rid, serial=True)[0]
    assert np.array_equal(XP.read_wav(wav)[1], XP.read_wav(wav2)[1])     # the samples are the same either way
    assert SERIAL not in str(again) and SERIAL not in str(asked)    # the answer never names it


def adc_top(rng, cal_db):
    """The ADC's full count in volts at the analyzer's input, as the driver converts counts (qa403.protocol), not
    through app.export."""
    return float(P.adc_to_volts(np.array([P.FULL_SCALE]), rng, cal_db)[0])


def test_the_range_form_stays_within_one_and_its_factor_gives_the_volts_back(ctl):
    # a full-range input, by figures independent of app.export: qa403's table (a full-scale sine's peak, sqrt2 x the
    # range's name) and the most the range records (the ADC's full count by the calibration, here the simulated
    # analyzer's: 9.6 dB on IN L, 9.593 on IN R), behind no gain and behind a 10:1 divider before IN L
    cal = {r: (9.6, 9.593) for r in P.INPUT_RANGES_DBV}
    adc = {str(r): [adc_top(r, cal[r][0]), adc_top(r, cal[r][1])] for r in P.INPUT_RANGES_DBV}
    t = np.arange(4800) / 48000.0
    for rng in P.INPUT_RANGES_DBV:
        table, top = math.sqrt(2.0) * 10 ** (rng / 20.0), adc_top(rng, cal[rng][0])
        assert top > table                                            # the ADC reaches past the table's sine
        for ext in ([0.0, 0.0], [-20.0, 0.0]):
            full = XP.range_scale_v([rng], ext, adc)
            for peak in (table, top):
                x = peak / 10 ** (ext[0] / 20) * np.sin(2 * np.pi * 1000.0 * t + 0.3)
                x[100], x[101] = peak / 10 ** (ext[0] / 20), -peak / 10 ** (ext[0] / 20)        # the very peaks
                x = x.astype(np.float32).astype(np.float64)          # as a DAC run keeps its captures (float32)
                pairs = XP.notes(run_id="r0001", measurement="thd", title="Level", part="main", rate=48000,
                                 volts_at_one=full, scale="range", ranges=[rng], ext_db=ext, label="U-TEST", adc=adc)
                fs, d, info = XP.read_wav(XP.wav_bytes(x, x * 0.5, 48000, full, pairs, "r0001"))
                assert np.abs(d).max() <= 1.0, (rng, ext, peak)
                back = d.astype(np.float64) * XP.volts_at_one(info["ICMT"])
                assert np.all(np.abs(back[:, 0] - x) <= np.abs(x) * 2.0 ** -23 + 1e-30)    # float32 rounding, no more
            assert np.abs(d[:, 0]).max() == pytest.approx(1.0, abs=2e-6)   # the ADC's full count is 1.0 (to 0.00002 dB)
            assert "the ADC's full count" in info["ICMT"]
    # a run kept without the calibration's figures: the clip point (the unit's own where a characterisation has one)
    # with RANGE_FORM_SPARE_DB to spare, which holds the simulated analyzer's ADC top
    from dac.capture import Characterisation
    for rng in P.INPUT_RANGES_DBV:
        full = XP.range_scale_v([rng], [0.0, 0.0])
        assert full >= adc_top(rng, 9.6) and full == pytest.approx(math.sqrt(2.0) * 10 ** ((rng + 0.5 + 1.0) / 20), rel=1e-12)
    own = Characterisation.from_json({"clipDbv": {"0": 0.7}})
    assert XP.range_scale_v([0], [0.0, 0.0], None, own) == pytest.approx(math.sqrt(2.0) * 10 ** (1.7 / 20), rel=1e-12)
    assert XP.range_scale_v([0], [-20.0, 0.0], adc) == pytest.approx(10 * adc_top(0, 9.6), rel=1e-5)
    assert XP.range_scale_v([0, 12], [0.0, 0.0], adc) == pytest.approx(adc_top(12, 9.6), rel=1e-5)   # the highest range of a run
    assert XP.range_scale_v([], [0.0, 0.0]) is None
    # through the controller: a run near the top of its range, exported both ways; 1.0 is the connected unit's ADC
    # top on the run's range, as its calibration (read here from the driver, not app.export) gives it
    rid = thd_run(ctl, range=0, level=-1.0)
    assert ctl.run_record(rid)["analyzer"]["adcPeakV"]["0"] == pytest.approx([adc_top(0, d) for d in ctl.qa.calibration.adc_db[0]])
    volts, vi = ctl.run_audio(rid)
    ranged, ri = ctl.run_audio(rid, scale="range")
    assert vi["scale"] == "volts" and ri["scale"] == "range" and ri["inputRange"] == [0]
    tops = [adc_top(0, d) for d in ctl.qa.calibration.adc_db[0]]
    assert ri["voltsAtOne"] >= max(tops) and ri["voltsAtOne"] == pytest.approx(max(tops), rel=1e-5)
    dv, dr = XP.read_wav(volts)[1].astype(np.float64), XP.read_wav(ranged)[1].astype(np.float64)
    assert np.abs(dr).max() <= 1.0 < np.abs(dv).max()               # over 1 V peak in volts, within 1.0 in the range form
    factor = XP.volts_at_one(XP.read_wav(ranged)[2]["ICMT"])
    assert np.all(np.abs(dr * factor - dv) <= np.abs(dv) * 2.0 ** -22 + 1e-30)
    assert "the ADC's full count, by the unit's calibration" in XP.read_wav(ranged)[2]["ICMT"]
    out = ctl.export_run_audio(rid, scale="range")
    assert out["path"].endswith(f"{rid}_thd_range.wav") and XP.volts_at_one(Path(out["notesPath"]).read_text()) == factor
    for bad in (dict(scale="dBFS"), dict(scale="range", normalise=True)):
        with pytest.raises(ApiError) as e:
            ctl.run_audio(rid, **bad)
        assert e.value.status == 400 and e.value.code == "bad_scale"


def test_a_run_kept_without_the_calibration_or_the_gain_in_its_recording_takes_them_as_it_was_taken(ctl, monkeypatch):
    # behind a 10:1 divider before IN L, a run whose recording doesn't record the gain (as a DAC run's doesn't) and
    # whose record has no ADC figures (kept before they were recorded): the gain comes from the run's own settings,
    # the full scale from the range's clip point with RANGE_FORM_SPARE_DB to spare
    ctl.patch_settings({"path": {"extL": -20.0}})
    rid = thd_run(ctl, range=0, level=-1.0)
    raw = ctl.session.raw(rid)
    real = ctl.run_record

    def kept_before(r):
        rec = copy.deepcopy(real(r))
        rec["analyzer"].pop("adcPeakV", None)
        return rec
    monkeypatch.setattr(ctl, "run_record", kept_before)
    monkeypatch.setitem(raw.meta, "ext_db", None)
    assert ctl.session.raw(rid).meta.get("ext_db") is None and "adcPeakV" not in ctl.run_record(rid)["analyzer"]
    ctl.patch_settings({"path": {"extL": 0.0}})                      # the settings now are not the run's
    ranged, ri = ctl.run_audio(rid, scale="range")
    assert ri["extDb"] == [-20.0, 0.0]
    assert ri["voltsAtOne"] == pytest.approx(10 * math.sqrt(2.0) * 10 ** ((0 + 0.5 + XP.RANGE_FORM_SPARE_DB) / 20), rel=1e-12)
    fs, d, info = XP.read_wav(ranged)
    assert np.abs(d).max() <= 1.0 and XP.K_GAIN in XP.parse_notes(info["ICMT"])
    assert "clip point" in XP.parse_notes(info["ICMT"])[XP.K_RANGE_PEAK]


def test_the_notes_never_write_over_a_text_file_of_someone_s_own_and_a_failed_notes_write_names_the_notes(ctl, tmp_path, monkeypatch):
    rid = thd_run(ctl)
    mine = tmp_path / "out" / "mix.txt"
    mine.parent.mkdir()
    mine.write_text("my own notes\n")
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, path=str(tmp_path / "out" / "mix.wav"))
    assert e.value.status == 409 and e.value.code == "notes_in_the_way" and "mix.txt" in e.value.message
    assert mine.read_text() == "my own notes\n" and not (tmp_path / "out" / "mix.wav").exists()   # nothing written
    # an earlier export's notes are written over, as its WAV is
    first = ctl.export_run_audio(rid, path=str(tmp_path / "out" / "take.wav"))
    again = ctl.export_run_audio(rid, path=str(tmp_path / "out" / "take.wav"), scale="range")
    assert again["notesPath"] == first["notesPath"] and "full count" in Path(again["notesPath"]).read_text()
    # the notes can't be written: the error names the notes, and the WAV is not left without them [design F10 step 1, 5]
    real = Path.write_text

    def refuse(self, *a, **k):
        if self.suffix == ".txt":
            raise PermissionError("read-only")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", refuse)
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, path=str(tmp_path / "out" / "other.wav"))
    assert not (tmp_path / "out" / "other.wav").exists() and "other.txt" in e.value.message
    assert "Couldn't write its notes" in e.value.message and "Nothing was written" in e.value.message


def test_the_unit_gets_its_label_when_first_seen_and_the_status_shows_it(tmp_path):
    cfg = tmp_path / "config"
    c = Controller(Store(tmp_path / "projects", config_dir=cfg), demo=True, fake_realtime=False)
    try:
        assert not (cfg / XP.UNITS_FILE).exists()
        c.connect()                                                  # first seen: given its label, before any export
        got = json.loads((cfg / XP.UNITS_FILE).read_text())["labels"]
        assert list(got) == [SERIAL] and got[SERIAL].startswith(XP.LABEL_PREFIX)
        st = c.status()
        assert st["unitLabel"] == got[SERIAL] == XP.unit_label(c.store, SERIAL) and st["serial"] == SERIAL
    finally:
        c.shutdown()


def test_two_units_get_two_labels_and_one_unit_keeps_its_label(tmp_path):
    cfg = tmp_path / "cfg"
    a = Store(tmp_path / "p1", config_dir=cfg)
    one, two = XP.unit_label(a, "QA403-00123"), XP.unit_label(a, "QA403-00124")
    assert one != two and one == XP.unit_label(a, "QA403-00123")
    b = Store(tmp_path / "p2", config_dir=cfg)                       # another session on the same machine
    assert XP.unit_label(b, "QA403-00123") == one and XP.unit_label(b, "QA403-00124") == two
    assert "00123" not in one and "00123" not in two
    # random, not made from the serial: another machine's settings give the same unit another label
    other = Store(tmp_path / "p3", config_dir=tmp_path / "elsewhere")
    assert XP.unit_label(other, "QA403-00123") != one
    # without a config folder (as tests run) the labels live in memory, and nothing is written
    mem = Store(tmp_path / "p4")
    got = XP.unit_label(mem, "QA403-00123")
    assert got == XP.unit_label(mem, "QA403-00123") and got != one and not (tmp_path / "p4" / XP.UNITS_FILE).exists()
    assert XP.unit_label(a, "") is None and XP.unit_label(a, None) is None


def test_the_wav_is_not_the_record_it_rounds_and_no_more_and_the_old_samples_are_unchanged(ctl):
    rid = thd_run(ctl)
    wav, info = ctl.run_audio(rid)
    raw = ctl.session.raw(rid)
    x = np.stack([np.asarray(raw.arrays["L"], dtype=np.float64).ravel(), np.asarray(raw.arrays["R"], dtype=np.float64).ravel()], axis=1)
    d = XP.read_wav(wav)[1].astype(np.float64)
    err = np.abs(d - x)
    assert np.all(err <= np.abs(x) * 2.0 ** -24 + 1e-45)            # float32's rounding to nearest, and no more
    if raw.arrays["L"].dtype == np.float64:
        assert err.max() > 0                                          # and it does round: the WAV is not the record
    # the export as it was before the notes: the same header fields and the same samples at the same place, so a reader
    # that assumes the data at byte 44, or skips chunks it doesn't know, reads what it read before
    old = wav_header(48000, info["frames"]) + x.astype("<f4").tobytes()
    n = info["frames"] * 8
    assert wav[8:44] == old[8:44] and wav[44:44 + n] == old[44:] and len(wav) > len(old)
    assert int.from_bytes(wav[4:8], "little") == len(wav) - 8 and wav[44 + n:44 + n + 4] == b"LIST"
    assert np.array_equal(XP.read_wav(wav)[1], np.frombuffer(old[44:], "<f4").reshape(-1, 2))


def test_where_a_runs_input_range_is_read_from(ctl, monkeypatch):
    # a DAC run's parts, each with its own range (and the one up or again); a one-shot run's input_range; a sweep's steps
    # and its floor; else the result's inputRange
    dac = {"parts": [{"name": "t0", "range": 6, "upRange": 12}, {"name": "toggle:12", "range": 0}]}
    assert XP.run_ranges(dac, {}, "main") == [6] and XP.run_ranges(dac, {}, "toggle:12:") == [0]
    assert XP.run_ranges(dac, {}, "t0@up:") == [12] and XP.run_ranges(dac, {}, "gone:") == [0, 6, 12]
    assert XP.run_ranges({"input_range": 18}, {"inputRange": 0}) == [18]
    assert XP.run_ranges({"steps": [{"input_range": 0}, {"input_range": 12}, {"input_range": 0}], "floor_ranges": [6]}) == [0, 6, 12]
    assert XP.run_ranges({}, {"inputRange": 24}) == [24] and XP.run_ranges({}, {}) == []
    # a run with no range recorded can't take the range form, and says so; the volts form still works
    rid = thd_run(ctl)
    monkeypatch.setattr(XP, "run_ranges", lambda meta, results=None, part=None: [])
    with pytest.raises(ApiError) as e:
        ctl.run_audio(rid, scale="range")
    assert e.value.status == 409 and e.value.code == "no_range"
    assert XP.parse_notes(XP.read_wav(ctl.run_audio(rid)[0])[2]["ICMT"])[XP.K_RANGE] == "not recorded with this run"


def test_the_scale_and_the_serial_reach_the_export_over_http_and_through_the_client(ctl, tmp_path):
    # [design F10 step 1, 5] asks for both options by an option that says what it does: the route and the client must
    # carry them, not only the controller (both had once been refused or ignored over HTTP)
    import urllib.request
    from app.client import Client, ClientError
    from app.server import AppServer
    rid = thd_run(ctl)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(srv.url, srv.token)
        notes = lambda wav: XP.parse_notes(XP.read_wav(wav)[2]["ICMT"])
        plain, ranged = c.run_audio(rid), c.run_audio(rid, scale="range")
        assert XP.volts_at_one(XP.read_wav(plain)[2]["ICMT"]) == 1.0 and SERIAL.encode() not in plain
        factor = XP.volts_at_one(XP.read_wav(ranged)[2]["ICMT"])
        assert factor == pytest.approx(ctl.run_audio(rid, scale="range")[1]["voltsAtOne"], rel=1e-12) and factor != 1.0
        assert notes(ranged)[XP.K_SCALE] != notes(plain)[XP.K_SCALE]
        assert notes(c.run_audio(rid, serial=True))[XP.K_SERIAL] == SERIAL and SERIAL.encode() not in c.run_audio(rid)
        # the GET's file name says which form it is
        req = urllib.request.Request(srv.url + f"/api/v1/runs/{rid}/audio.wav?scale=range")
        req.add_header("Authorization", "Bearer " + srv.token)
        with urllib.request.urlopen(req, timeout=60) as r:
            assert f'filename="{rid}_thd_range.wav"' in r.headers["Content-Disposition"]
        # the POST: the range form, named so, and the serial only when asked with true
        out = c.export_run_audio(rid, scale="range")
        assert out["scale"] == "range" and out["path"].endswith(f"{rid}_thd_range.wav") and out["voltsAtOne"] == factor
        asked = c.export_run_audio(rid, path=str(tmp_path / "asked.wav"), serial=True)
        assert asked["serialIncluded"] is True and SERIAL in Path(asked["notesPath"]).read_text(encoding="utf-8")
        loose = c.request("POST", f"/api/v1/runs/{rid}/audio", {"path": str(tmp_path / "loose.wav"), "serial": "false"})
        assert loose["serialIncluded"] is False and SERIAL.encode() not in Path(loose["path"]).read_bytes()
        assert SERIAL not in str(asked) and SERIAL not in str(out)
        with pytest.raises(ClientError) as e:
            c.export_run_audio(rid, scale="dBFS")
        assert e.value.status == 400 and e.value.code == "bad_scale"
    finally:
        srv.stop()


# ---- the table of unit labels: an export never fails for it, and earlier labels are never lost -----------------------

def test_a_label_that_cant_be_kept_never_stops_an_analogue_runs_export(ctl, tmp_path, monkeypatch):
    import app.store as store_mod
    rid = thd_run(ctl)
    (tmp_path / "config" / XP.UNITS_FILE).unlink()                   # the unit's label must now be written again
    real = store_mod._dump

    def refuse(path, obj, *a, **k):
        if Path(path).name == XP.UNITS_FILE:
            raise PermissionError(13, "Permission denied")
        return real(path, obj, *a, **k)
    monkeypatch.setattr(store_mod, "_dump", refuse)
    wav, info = ctl.run_audio(rid)                                   # was a 500 for any analogue run
    assert info["unitLabelKept"] is False and info["unitLabel"].startswith(XP.LABEL_PREFIX)
    assert any("could not be saved" in w for w in info["unitLabelWords"])
    unit = XP.parse_notes(XP.read_wav(wav)[2]["ICMT"])[XP.K_UNIT]
    assert unit == f"{info['unitLabel']} ({XP.LABEL_NOT_KEPT})" and SERIAL not in unit
    out = ctl.export_run_audio(rid, path=str(tmp_path / "out" / "a.wav"))
    assert out["unitLabelKept"] is False and Path(out["path"]).exists()
    assert XP.LABEL_NOT_KEPT in Path(out["notesPath"]).read_text(encoding="utf-8")
    assert out["unitLabel"] != info["unitLabel"]                     # made for each export alone, kept nowhere
    assert not (tmp_path / "config" / XP.UNITS_FILE).exists()
    assert any("could not be saved" in e["text"] for e in ctl.log())
    # over HTTP the same: the GET answers the file, not a 500
    from app.server import AppServer
    import urllib.request
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        req = urllib.request.Request(srv.url + f"/api/v1/runs/{rid}/audio.wav")
        req.add_header("Authorization", "Bearer " + srv.token)
        with urllib.request.urlopen(req, timeout=60) as r:
            assert r.status == 200 and XP.LABEL_NOT_KEPT.encode() in r.read()
    finally:
        srv.stop()


@pytest.mark.parametrize("damaged", [b"{not json", b"[1, 2]", b'{"labels": ["U-AAAA"]}', b"\xff\xfe\x00 not text",
                                     b'{"labels": {"QA403-1": 5}}'])
def test_a_label_table_that_cant_be_read_is_set_aside_never_written_over(tmp_path, damaged):
    from app.store import Store
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / XP.UNITS_FILE).write_bytes(damaged)
    said = []
    got = XP.unit_label(Store(tmp_path / "p", config_dir=cfg), "QA403-00123", said)
    aside = cfg / (XP.UNREADABLE_STEM + ".json")
    assert aside.read_bytes() == damaged                             # every earlier label still there, as it was
    assert json.loads((cfg / XP.UNITS_FILE).read_text())["labels"] == {"QA403-00123": got}
    assert len(said) == 1 and aside.name in said[0] and XP.UNITS_FILE in said[0]
    # a second damaged table goes beside the first, never over it
    (cfg / XP.UNITS_FILE).write_bytes(b"{again")
    XP.unit_label(Store(tmp_path / "p", config_dir=cfg), "QA403-00124", said)
    assert aside.read_bytes() == damaged and (cfg / (XP.UNREADABLE_STEM + "-2.json")).read_bytes() == b"{again"


def test_a_label_table_that_cant_be_opened_is_left_as_it_is_and_the_export_still_goes_out(ctl, tmp_path):
    if os.geteuid() == 0:
        pytest.skip("the superuser reads any file")
    rid = thd_run(ctl)
    units = tmp_path / "config" / XP.UNITS_FILE
    before = units.read_bytes()
    units.chmod(0)
    try:
        with pytest.raises(OSError):
            XP.unit_label(ctl.store, "QA403-00999")
        wav, info = ctl.run_audio(rid)
        assert info["unitLabelKept"] is False and XP.LABEL_NOT_KEPT.encode() in wav
    finally:
        units.chmod(0o644)
    assert units.read_bytes() == before                              # neither written over nor moved
    assert not (tmp_path / "config" / (XP.UNREADABLE_STEM + ".json")).exists()


def test_a_label_table_set_aside_at_connect_is_said_in_the_log(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / XP.UNITS_FILE).write_text("{damaged")
    c = Controller(Store(tmp_path / "projects", config_dir=cfg), demo=True, fake_realtime=False)
    try:
        c.connect()
        assert (cfg / (XP.UNREADABLE_STEM + ".json")).read_text() == "{damaged"
        assert any(XP.UNREADABLE_STEM in e["text"] for e in c.log())
        assert c.status()["unitLabel"].startswith(XP.LABEL_PREFIX)
    finally:
        c.shutdown()
