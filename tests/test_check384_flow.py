"""384 kHz capture follows the connected analyzer's own 384 kHz check (the owner, 15 December 2026: "gray it out if
either: (a) char fails on it; (b) no char has ever been run"; "the analyzer needs to have a DAC attached for char in
order to ungray the 384k capture"). Every case through the route a person or a program uses (the controller's own
calls, HTTP): never run, each part failed figure by figure, the other part missing, another unit, other firmware,
another project; and the analyzer never plays at 384 kHz (the simulated analyzer's count of buffers that weren't
silence there stays at none).

Demo mode only: the simulated analyzer, unpaced, a simulated DAC on the test-file route played by the simulated
player; nothing reaches the computer's audio, and the store and config are the test's own."""
import math
import time

import numpy as np
import pytest

import dac.native as N
from app import check384 as CK
from app.client import Client, ClientError
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from qa403 import protocol as P
from qa403.fake import FakeAnalyzer
from conftest import quick_settle
from tests.test_dac_controller import checked, confirm


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture(autouse=True)
def _short(monkeypatch):
    """Shorter records than the bench's (the readings are the same, only fewer of them)."""
    monkeypatch.setattr(CK, "QUIET_RECORD_S", 0.35)
    monkeypatch.setattr(CK, "STREAM_S", 1.0)
    monkeypatch.setattr(CK, "RANGES", (0, 18, 42))


class Faulty(FakeAnalyzer):
    """The simulated analyzer with one fault at 384 kHz (or none): each makes one figure of one part fail."""

    def __init__(self, fault=None, serial="FAKE_0001", firmware=60, **kw):
        super().__init__(**kw)
        self.fault, self.serial = fault, serial
        self.status[P.REG_FIRMWARE] = firmware
        if fault == "rate":
            self.block_time = lambda frames, fs: frames / (fs * (1 - 3000e-6))

    fail_opens = 0                                       # the next this many opens fail (the analyzer lost), for a test

    def open(self):
        if self.fail_opens > 0:
            self.fail_opens -= 1
            from qa403 import AnalyzerNotFound
            raise AnalyzerNotFound("No QA403 on USB (simulated, for a test).")
        info = super().open()
        return type(info)(info.manufacturer, info.product, self.serial, info.configuration_before)

    def stream(self, *a, **kw):
        if self.fault == "slow" and P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)] == P.CAPTURE_RATE:
            time.sleep(0.15)                             # (the 384 kHz stretch long enough to act in, for a test)
        return super().stream(*a, **kw)

    def open_stream(self, depth):
        st = super().open_stream(depth)
        if self.fault == "blocks" and P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)] == P.CAPTURE_RATE:
            st.stats.underruns = 1                       # the stream gapped once
        return st

    def _at_input(self, v, name, fs, in_range, adc_db, started, frames_before, rng, connected):
        if fs == P.CAPTURE_RATE:
            t = (frames_before + np.arange(len(v))) / fs
            if self.fault == "noise":
                v = v + rng.normal(0.0, 10 ** (-100 / 20) * math.sqrt((fs / 2) / 19980.0), len(v))
            elif self.fault == "line":
                v = v + 10 ** (-90 / 20) * math.sqrt(2) * np.sin(2 * math.pi * 63210.0 * t)
            elif self.fault == "level":
                v = v * 10 ** (0.5 / 20)
            elif self.fault == "thdn":
                v = v + 0.05 * np.sign(v) * v ** 2
            elif self.fault == "noise80" and not connected:     # a line at 50 kHz: in the 80 kHz band, under the line limit
                v = v + 10 ** (-110 / 20) * math.sqrt(2) * np.sin(2 * math.pi * 50000.0 * t)
            elif self.fault == "level20k" and connected and len(v) > 64 and np.mean(np.abs(np.diff(np.sign(v)))) > 0.08:
                v = v * 10 ** (0.5 / 20)                        # a tone high in frequency (many crossings): 0.5 dB high
            elif self.fault == "silent" and connected:
                v = v * 0.0
        if self.fault == "silentHigh" and connected and len(v) > 64 and np.mean(np.abs(np.diff(np.sign(v)))) > 0.08:
            v = v * 0.0                                         # the 19.1 kHz tone never arrives, at either rate
        return super()._at_input(v, name, fs, in_range, adc_db, started, frames_before, rng, connected)

    def _from_source(self, out, started, frames_before, rng, source_t0):
        fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        if self.fault in ("swap", "silentDac", "muted384") and self.source is not None and (fs == P.CAPTURE_RATE or self.fault == "silentDac"):
            real, swap = self.source, self.fault == "swap"

            class Other:                                 # the channels swapped at 384 kHz, or a DAC that plays nothing
                def __getattr__(self, k):
                    return getattr(real, k)

                def volts(self, ch, f, t0, n):
                    if not swap:
                        return np.zeros(n)
                    return real.volts("R" if ch == "L" else "L", f, t0, n)
            self.source = Other()
            try:
                return super()._from_source(out, started, frames_before, rng, source_t0)
            finally:
                self.source = real
        if self.fault == "hz" and fs == P.CAPTURE_RATE and self.source is not None:
            real = self.source

            class Fast:                                  # the analyzer's clock 500 ppm off at 384 kHz
                def __getattr__(self, k):
                    return getattr(real, k)

                def volts(self, ch, f, t0, n):
                    return real.volts(ch, f * (1 + 500e-6), t0, n)
            self.source = Fast()
            try:
                return super()._from_source(out, started, frames_before, rng, source_t0)
            finally:
                self.source = real
        return super()._from_source(out, started, frames_before, rng, source_t0)


def _wait(c, jid, states, timeout=300.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def _make(tmp_path, fault=None, name="c", **kw):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: Faulty(fault, **kw))
    quick_settle(c)
    c.connect()
    c.qa.settle_s = 0.0
    return c


def _run(c, part):
    """One part through the controller as a person runs it: started, its prompt answered, to its end."""
    job = c.check_384(part, by="test")
    j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
    assert j["state"] == "waiting" and j["prompt"]["step"] == part and j["prompt"]["steps"]
    c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    return _wait(c, job["id"], ("done", "failed", "cancelled"))


def _dac_ready(c):
    """A project with a simulated DAC on the test-file route, played by the simulated player, checked and confirmed
    as for any DAC test."""
    if c.session is None:
        c.new_project("DAC")
    c.patch_settings({"dac": {"source": "Test files", "acquisitionS": 0.5}})
    checked(c)
    confirm(c)


def _refused(c):
    with pytest.raises(ApiError) as e:
        c.patch_settings({"analyzer": {"capture384": "On"}})
    assert e.value.code == "not_available" and e.value.status == 409
    return e.value


def test_never_checked_it_is_greyed_out_saying_so_and_refused_with_those_words(tmp_path):
    c = _make(tmp_path)
    try:
        st = c.state()["capture384"]
        assert st["available"] is False and st["case"] == "notChecked" and c.state()["capture384Available"] is False
        e = _refused(c)
        assert "not checked on this analyzer" in str(e) and e.extra.get("case") == "notChecked"
        with pytest.raises(ApiError):
            c.patch_settings({"analyzer": {"rate": 384000}})
        c.new_project("P")
        c.patch_settings({"dac": {"source": "Test files"}})
        with pytest.raises(ApiError) as e:
            c.patch_settings({"dac": {"capture": 384000}})
        assert "not checked on this analyzer" in str(e.value)
        assert c.qa.transport.registers.get(P.REG_SAMPLE_RATE) != 3     # the register that selects 384 kHz: never written
    finally:
        c.shutdown()


def test_both_parts_passed_offer_it_nothing_plays_at_384_and_a_run_names_the_check(tmp_path):
    c = _make(tmp_path)
    try:
        j = _run(c, "quiet")
        assert j["state"] == "done" and j["results"][0]["passed"] is True, j["results"]
        assert c.qa.sample_rate == 48000 and c.get_settings()["analyzer"]["capture384"] == "Off"   # put back
        st = c.capture_384_state()
        assert not st["available"] and st["case"] == "partMissing" and "Part 2 of 2 (with a DAC)" in st["words"]
        _refused(c)
        _dac_ready(c)
        j = _run(c, "dac")
        assert j["state"] == "done" and j["results"][0]["passed"] is True, j["results"]
        rows = {r["id"]: r for r in j["results"][0]["rows"]}
        assert rows["level1k|L"]["at384"] == pytest.approx(rows["level1k|L"]["at192"], abs=0.05)
        assert rows["hz|L"]["at192"] == pytest.approx(997.0, abs=0.05)
        st = c.capture_384_state()
        assert st["available"] and st["case"] == "passed" and st["checkedAt"]
        info = c.check_384_info()
        assert [p["state"] for p in info["parts"]] == ["passed", "passed"] and len(info["notMeasured"]) == 4
        assert "FAKE_0001" not in str(info)                                 # the serial never in it
        # now offered: turned on, a run that listens at 384 kHz, its record naming the check it rested on
        c.patch_settings({"analyzer": {"capture384": "On"}})
        c.patch_settings({"analyzer": {"rate": 384000}, "noise": {"fft": 16384}})
        assert c.qa.sample_rate == 384000 and c.qa.capture_only
        c.patch_settings({"dac": {"source": "Analyzer outputs"}})
        confirm(c)
        r = _wait(c, c.run("noise")["id"], ("done", "failed", "cancelled"))
        assert r["state"] == "done"
        rec = c.run_record(r["runIds"][0])
        assert rec["analyzer"]["rate"] == 384000 and rec["analyzer"]["check384"]["checkedAt"] == st["checkedAt"]
        from app import readings as RD                                       # and a report can say it
        assert ", 384 kHz check passed " + st["checkedAt"][:10] in RD.analyzer_line([rec], c)
        with pytest.raises(ApiError) as e:                                   # the capture-only refusals, as they were
            c.run("thd")
        assert e.value.code == "capture_only"
        assert c.qa.transport.voiced_at_384 == 0
    finally:
        c.shutdown()


def test_part_two_is_not_judged_by_the_levels_of_a_dac_check_that_may_have_lost_frames(tmp_path, monkeypatch):
    """The level each input should read is the DAC check's own: with a gap in a recording of that check it may be wrong."""
    c = _make(tmp_path)
    try:
        _dac_ready(c)
        levels = Controller._dac_levels
        monkeypatch.setattr(Controller, "_dac_levels", lambda self, *a: dict(levels(self, *a) or {}, levelsLost=True))
        j = _run(c, "dac")
        assert j["state"] == "done" and j["results"][0]["passed"] is False, j["results"]
        why = "This part uses levels from the DAC check, and part of a recording in that check may be missing."
        assert f"not judged. {why} Run DAC: device and path again, then this part." in str(j["results"]), j["results"]
        part = next(p for p in c.check_384_info()["parts"] if p["key"] == "dac")
        assert part["state"] == "notJudged" and {r["verdict"] for r in part["rows"]} == {"not judged"} and part["notes"][0].startswith(why)
        st = c.capture_384_state()
        assert st["case"] == "notJudged" and st["words"] == "Part 2 of 2 (with a DAC) not judged: repeat the DAC check"
        assert why in st["why"] and "Closing other programs" not in st["why"]
        # with the levels of a DAC check without one, the same part counts
        monkeypatch.setattr(Controller, "_dac_levels", levels)
        assert _run(c, "dac")["results"][0]["passed"] is True
    finally:
        c.shutdown()


@pytest.mark.parametrize("fault,part,row", [("noise", "quiet", "noise|20000|0|L"), ("line", "quiet", "line|L"),
                                            ("blocks", "quiet", "blocks"), ("rate", "quiet", "rate"),
                                            ("level", "dac", "level1k|L"), ("hz", "dac", "hz|L"),
                                            ("thdn", "dac", "thdn|L")])
def test_each_figure_that_fails_keeps_the_rate_greyed_out_and_keeps_its_figures(tmp_path, fault, part, row):
    c = _make(tmp_path, fault)
    try:
        other = "dac" if part == "quiet" else "quiet"
        if other == "dac":
            _dac_ready(c)
        # the other part passes (but more noise at 384 kHz shows in the DAC's THD+N too, rightly)
        assert _run(c, other)["results"][0]["passed"] is (fault != "noise")
        if part == "dac":                                                    # (the shorted inputs withdrew the hookup)
            _dac_ready(c)
        j = _run(c, part)
        res = j["results"][0]
        assert j["state"] == "done" and res["passed"] is False
        rows = {r["id"]: r for r in res["rows"]}
        assert rows[row]["verdict"] == "fail", rows[row]
        st = c.capture_384_state()
        assert st["case"] == "failed" and st["words"].startswith("Its 384 kHz check failed on ")
        e = _refused(c)
        assert "its 384 kHz check failed on" in str(e)
        kept = {p["key"]: p for p in c.check_384_info()["parts"]}[part]
        assert kept["state"] == "failed" and {r["id"]: r for r in kept["rows"]}[row]["verdict"] == "fail"
        assert c.qa.transport.voiced_at_384 == 0
    finally:
        c.shutdown()


def _pass_both(c):
    assert _run(c, "quiet")["results"][0]["passed"]
    _dac_ready(c)                                    # (the shorted inputs withdrew the hookup: confirmed again)
    assert _run(c, "dac")["results"][0]["passed"]
    assert c.capture_384_state()["available"]


def test_another_unit_and_other_firmware_are_not_checked_whatever_was_kept(tmp_path):
    c = _make(tmp_path)
    try:
        _pass_both(c)
        c.patch_settings({"analyzer": {"capture384": "On"}})
        c.patch_settings({"analyzer": {"rate": 384000}})
        path = c.session.path
    finally:
        c.shutdown()
    # the same store, another unit: its own check, never run; a project saved at 384 kHz comes up at 192 kHz
    d = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: Faulty(serial="FAKE_0002"), project=str(path))
    try:
        assert d.get_settings()["analyzer"]["rate"] == 192000 and d.get_settings()["analyzer"]["capture384"] == "Off"
        d.connect()
        st = d.capture_384_state()
        assert not st["available"] and st["case"] == "notChecked"
        _refused(d)
        assert d.qa.transport.registers.get(P.REG_SAMPLE_RATE) != 3
    finally:
        d.shutdown()
    # the first unit with other firmware: counts as not made
    e = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: Faulty(firmware=61))
    try:
        e.connect()
        st = e.capture_384_state()
        assert not st["available"] and st["case"] == "otherFirmware" and st["words"] == "Checked with other firmware"
        assert "other firmware" in str(_refused(e))
    finally:
        e.shutdown()
    # and the first unit as it was: still checked, in any project or none
    f = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: Faulty())
    try:
        f.connect()
        assert f.capture_384_state()["available"]
        f.new_project("Another")
        assert f.capture_384_state()["available"]
    finally:
        f.shutdown()


def test_a_unit_swapped_while_at_384_goes_back_to_192(tmp_path):
    which = {"serial": "FAKE_0001"}
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: Faulty(serial=which["serial"]))
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        c.qa.settle_s = 0.0
        _pass_both(c)
        c.patch_settings({"analyzer": {"capture384": "On"}})
        c.patch_settings({"analyzer": {"rate": 384000}})
        c.patch_settings({"dac": {"source": "Analyzer outputs"}})
        which["serial"] = "FAKE_0003"
        c.connect()                                                          # another unit answers
        a = c.get_settings()["analyzer"]
        assert c.qa.info.serial == "FAKE_0003" and a["rate"] == 192000 and a["capture384"] == "Off"
        assert c.qa.sample_rate == 192000
        assert any("The settings asked for the 384 kHz sample rate, greyed out for this analyzer (Not checked on this analyzer)"
                   in e["text"] for e in c.log())
    finally:
        c.shutdown()


def test_a_setup_and_a_preset_that_ask_for_it_are_applied_without_it_and_say_why(tmp_path):
    c = _make(tmp_path)
    try:
        c.new_project("P")
        out = c.apply_setup({"format": "qa403-setup", "settings": {"analyzer": {"capture384": "On", "rate": 384000},
                                                                   "noise": {"fft": 16384}}})
        assert any("384 kHz sample rate is greyed out (Not checked on this analyzer)" in x for x in out["ignored"])
        assert c.get_settings()["analyzer"]["rate"] != 384000 and c.get_settings()["noise"]["fft"] == 16384
        s = c.get_settings()["dac"]
        c.store.save_presets({"dac": {"Wide": {"settings": dict(s, capture=384000)}}})
        got = c.apply_preset("dac", "Wide")
        assert any("dac.capture: The 384 kHz sample rate is greyed out: not checked on this analyzer" in x for x in got["ignored"])
        assert c.get_settings()["dac"]["capture"] == 192000
    finally:
        c.shutdown()


def test_a_program_reads_it_runs_each_part_and_reads_the_results_over_http(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                     fake_factory=lambda: Faulty())
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        cl.set(analyzer={"settle": 0.1})
        cl.connect(demo=True)
        got = cl.check384()
        assert got["available"] is False and got["case"] == "notChecked" and [p["key"] for p in got["parts"]] == ["quiet", "dac"]
        with pytest.raises(ClientError) as e:
            cl.set(analyzer={"capture384": "On"})
        assert e.value.code == "not_available" and "not checked on this analyzer" in str(e.value)
        with pytest.raises(ClientError) as e:
            cl.run_check384("loud")
        assert e.value.code == "bad_request"
        with pytest.raises(ClientError) as e:                            # with a DAC needs a DAC as the source
            cl.run_check384("dac")
        assert e.value.code == "dac_source_needed"
        job = cl.run_check384("quiet", by="script")
        j = _wait(ctl, job["id"], ("waiting",))
        cl.continue_job(job["id"], by="script", prompt=j["prompt"]["n"])
        j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] == "done"
        got = cl.check384()
        assert got["case"] == "partMissing" and got["parts"][0]["state"] == "passed"
        text = cl.check384_csv()
        assert text.splitlines()[0].startswith("part,figure,where,input,at_384_khz,at_192_khz,read_unit,figure_judged")
        assert "Not measured" in text and "173 kHz" in text
    finally:
        ctl.shutdown()
        srv.stop()


def test_cancelled_at_its_prompt_nothing_is_kept(tmp_path):
    c = _make(tmp_path)
    try:
        job = c.check_384("quiet", by="test")
        _wait(c, job["id"], ("waiting",))
        c.cancel_job(job["id"])
        assert _wait(c, job["id"], ("done", "failed", "cancelled"))["state"] == "cancelled"
        assert c.capture_384_state()["case"] == "notChecked" and CK.kept(c.store, "FAKE_0001") is None
        assert c.qa.sample_rate == 48000
    finally:
        c.shutdown()


def test_a_dac_test_at_384_after_the_check_plays_nothing_from_the_analyzer(tmp_path):
    c = _make(tmp_path)
    try:
        _pass_both(c)
        c.patch_settings({"dac": {"capture": 384000}})
        from app import dacsource as DS
        from app import engine as E
        orig = DS.plans
        DS.plans = lambda meas, s, l1_dbfs=None, **kw: [p for p in orig(meas, s, l1_dbfs=l1_dbfs, **kw) if p.name == "t60"]
        try:
            j = _wait(c, c.run("noise")["id"], ("done", "failed", "cancelled"))
        finally:
            DS.plans = orig
        assert j["state"] == "done", j.get("error")
        assert c.qa.sample_rate == 384000 and c.qa.transport.voiced_at_384 == 0
        assert c.run_record(j["runIds"][0])["analyzer"]["check384"]["case"] == "passed"
    finally:
        c.shutdown()
