"""Nothing of the project open before reaches the next one, a template brings only what it says, and a project opened again
is as it was left (the owner, 23 December 2026): the DAC held, what was read of its checks, a project that could not be put
in, a template's noise limit, its permission to measure with no load and its sample rate, a Connect that fails, 384 kHz
capture, and a test sequence with a name an early version used.

Demo mode only: a simulated analyzer and simulated DACs; nothing is played to the computer's audio devices."""
import copy
import json
from pathlib import Path

import pytest

import app.controller as C
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import AnalyzerNotFound
from qa403.fake import FakeAnalyzer
from test_new_project_asks import DACS
from test_window_js import app  # noqa: F401  (skips off macOS)
from tests.test_check384_flow import Faulty, _native_dir, _short  # noqa: F401
from tests.test_check384_round import _ctl as _ctl_384, _pass_both
from tests.test_dac_controller import checked, digital

SNR = "S/N against the reference"
CURVE = {"name": "Its own", "points": [[20.0, -3.0], [20000.0, 0.0]]}


def _ctl(tmp_path, **kw):
    return Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, **kw)


@pytest.fixture
def ctl(tmp_path):
    c = _ctl(tmp_path)
    yield c
    c.shutdown()


def _file(c):
    return json.loads((Path(c.session.path) / "project.json").read_text(encoding="utf-8"))


def _agree(c):
    """What is in force is what the project's file holds (with nothing kept aside)."""
    return not c._384_wanted and _file(c)["settings"] == json.loads(json.dumps(c.settings))


# -- A1. the DAC held for a project is given back with it -------------------------------------------------------------------------

def _held(c):
    """A project with a DAC measured through an audio device (a simulated one), which is held for the session."""
    c.connect()
    c.new_project("The DAC", {"kind": DACS[0]}, path={"mode": "Balanced"})
    digital(c)
    with c.lock:
        stream = c._dac_hold(c.settings)
    assert stream is not None and c.state()["dac"]["open"] and c.qa.transport.source is not None
    return stream


WAYS = {"made": lambda c, a, b: c.new_project("Amplifier", {"kind": "amp-solid"}, path={"mode": "Balanced"}),
        "made for a DAC": lambda c, a, b: c.new_project("Files", {"kind": DACS[0]}, path={"mode": "Balanced"}),
        "opened": lambda c, a, b: c.open_project(b), "opened again": lambda c, a, b: c.open_project(a),
        "copied": lambda c, a, b: c.save_project_as("A copy"), "closed": lambda c, a, b: c.close_project(),
        "deleted": lambda c, a, b: c.delete_project("The DAC")}


@pytest.mark.parametrize("way", WAYS)
def test_the_dac_held_for_a_project_is_given_back_when_the_project_changes(ctl, way):
    b = ctl.new_project("Other", {"kind": "amp-solid"}, path={"mode": "Balanced"})["path"]
    stream, a, sess = _held(ctl), str(ctl.session.path), ctl.session
    WAYS[way](ctl, a, b)
    st = ctl.state()
    assert ctl._dac_held is None and stream.closed and not st["dac"]["open"] and st["dac"]["heldDevice"] is None
    assert ctl.qa.transport.source is None                                       # an analogue run reads the analyzer's own outputs
    said = [e["text"] for e in sess.data["log"]]                                  # said in the log of the project it was held for
    assert any("given back (its project is no longer open): its settings are as they were found." in t for t in said), said[-4:]


def test_opened_again_the_project_still_has_the_line_that_the_dac_was_given_back(ctl):
    _held(ctl)
    ctl.open_project(str(ctl.session.path))
    ctl.patch_settings({"thd": {"level": -21.0}})                                   # (the project's next save)
    for log in (ctl.session.data["log"], _file(ctl)["log"]):
        assert any("given back (its project is no longer open)" in e["text"] for e in log), [e["text"] for e in log][-4:]
        assert [e["n"] for e in log] == list(range(1, len(log) + 1))


def test_what_the_dac_given_back_left_stays_on_show_in_the_next_project(ctl, monkeypatch):
    _held(ctl)
    with ctl.lock:
        ctl._alert("clipped", "THD+N")
    monkeypatch.setattr(ctl, "_dac_said_back", lambda st: ctl._alert("dacNotPutBack", "Sharp-filter DAC: its volume"))
    ctl.new_project("Next", path={"mode": "Balanced"})
    al = ctl.state()["alerts"]
    assert al["dacNotPutBack"]["where"] == "Sharp-filter DAC: its volume" and "clipped" not in al      # (the last project's own goes)


# -- A2. what was read of a project's runs is not another's --------------------------------------------------------------------------

def test_a_dac_check_of_a_deleted_project_does_not_stand_for_a_new_one_at_the_same_place(ctl):
    def make():
        return ctl.new_project("DAC", {"kind": DACS[0]}, path={"mode": "Balanced"})["path"]
    at = make()
    assert checked(ctl, l1=-0.5) == "r0001" and ctl._dac_last()[2]["dac"]["l1Dbfs"] == -0.5
    assert ctl._dac_not_checked("thd", ctl.settings) is None                       # (passed: it lets a measurement through)
    ctl.delete_project("DAC")
    assert make() == at
    assert checked(ctl, l1=-9.0, paths=[{"name": "rate", "word": "failed"}]) == "r0001"
    assert ctl._dac_last()[2]["dac"]["l1Dbfs"] == -9.0
    assert "failed its path check" in ctl._dac_not_checked("thd", ctl.settings)


def test_whether_a_run_was_cut_short_is_read_from_the_open_projects_own(ctl, monkeypatch):
    """(kept by the project object's id(), which the next project's object can have once the last one is gone)"""
    monkeypatch.setattr(C, "id", lambda o: 7, raising=False)
    for name, cut in (("A", True), ("B", False)):
        ctl.new_project(name, {"kind": DACS[0]}, path={"mode": "Balanced"})
        rid = checked(ctl)
        ctl.session.update_run(rid, incomplete=cut)
        ctl.session.runs[-1].pop("incomplete")                                    # (a run whose line in the index doesn't say)
        assert rid == "r0001" and ctl._incomplete_of(rid) is cut


# -- A3. a project that can't be put in changes nothing of the settings in force -----------------------------------------------------

@pytest.mark.parametrize("closed", (False, True), ids=("one open", "none open"))
@pytest.mark.parametrize("step", ("_save_log_now", "_jobs_used", "_fresh_modes"))
def test_a_new_project_that_cannot_be_put_in_leaves_the_settings_in_force(ctl, monkeypatch, step, closed):
    ctl.new_project("Here", {"kind": "line-valve"}, path={"mode": "Unbalanced"})
    ctl.patch_settings({"thd": {"level": -33.0}, "noise": {"grade": SNR}})
    ctl.patch_settings({"limits": {"on": True, "noise": 71.0}})
    ctl.patch_settings({"noise": {"grade": "Level"}})
    ctl.set_user_weighting("Mine", [[20.0, -10.0], [20000.0, 0.0]])
    here = str(ctl.session.path)
    if closed:
        ctl.close_project()
    was, real, left = copy.deepcopy(ctl.settings), getattr(ctl, step), [1]

    def fails(*a, **k):
        if left[0]:
            left[0] -= 1
            raise RuntimeError("it failed there")
        return real(*a, **k)
    monkeypatch.setattr(ctl, step, fails)
    with pytest.raises(RuntimeError, match="it failed there"):
        ctl.new_project("Next", path={"mode": "Balanced"})
    keep = ctl.session.data if ctl.session is not None else ctl._no_project
    assert ctl.settings == was and keep["noiseLimitAs"] == {"limit": 71.0, "level": False}
    assert ctl.session is None or str(ctl.session.path) == here
    ctl.new_project("Next one", path={"mode": "Balanced"})                          # and nothing is left in the way
    ctl.open_project(here)
    assert ctl.settings == was and _file(ctl)["settings"]["thd"]["level"] == -33.0


# -- B4. a template's noise limit is what it was set as --------------------------------------------------------------------------------

def _by_snr(c, value=90.0):
    """The noise limit set as an S/N in dB, and Noise & hum then graded by the level."""
    c.patch_settings({"noise": {"grade": SNR}})
    c.patch_settings({"limits": {"on": True, "noise": value}})
    c.patch_settings({"noise": {"grade": "Level"}})
    assert c.session.data["noiseLimitAs"] == {"limit": value, "level": False}


def test_a_template_holds_what_its_noise_limit_was_set_as(ctl, tmp_path):
    ctl.new_project("Here", path={"mode": "Balanced"})
    _by_snr(ctl)
    ctl.save_template("Mine")
    f = ctl.export_setup(str(tmp_path / "Mine"))["path"]
    as_set = {"limit": 90.0, "level": False}
    assert ctl.store.templates()["Mine"]["noiseLimitAs"] == ctl.setup()["noiseLimitAs"] == as_set
    ctl.new_project("New", path={"mode": "Balanced"}, template="Mine")              # a new project
    assert ctl.settings["limits"]["noise"] == 90.0 and ctl.settings["noise"]["grade"] == "Level"
    assert ctl.session.data["noiseLimitAs"] == _file(ctl)["noiseLimitAs"] == as_set
    for name, apply in (("By name", lambda: ctl.apply_template("Mine")), ("By file", lambda: ctl.import_setup(f))):
        ctl.new_project(name, path={"mode": "Balanced"})                          # an open one: by its name, or by a file
        apply()
        assert ctl.settings["limits"]["noise"] == 90.0 and ctl.session.data["noiseLimitAs"] == _file(ctl)["noiseLimitAs"] == as_set
        ctl.undo()                                                                  # (and Undo puts back what it was)
        assert ctl.settings["limits"]["noise"] == -110.0 and ctl.session.data["noiseLimitAs"] == {"limit": -110.0, "level": True}


def test_the_same_figure_set_as_the_other_quantity(ctl):
    """90 in force as a level (nonsense, but typed), and a template's 90 as an S/N: its own."""
    ctl.new_project("Here", path={"mode": "Balanced"})
    _by_snr(ctl)
    ctl.save_template("Mine")
    ctl.new_project("Open", path={"mode": "Balanced"})
    ctl.patch_settings({"limits": {"noise": 90.0}})
    assert ctl.session.data["noiseLimitAs"]["level"] is True
    ctl.apply_template("Mine")
    assert ctl.session.data["noiseLimitAs"] == _file(ctl)["noiseLimitAs"] == {"limit": 90.0, "level": False}


@pytest.mark.parametrize("limit,said", (("90", 90.0), (90.0, "90"), ("90", "90")))
def test_a_template_whose_noise_limit_is_a_number_written_as_text(ctl, limit, said):
    """The settings check takes "90" as 90: what it was set as is still its own, not +90 dBV that every level passes."""
    ctl.store.save_template("Text", {"format": "qa403-setup", "settings": {"limits": {"on": True, "noise": limit}, "noise": {"grade": "Level"}},
                                     "noiseLimitAs": {"limit": said, "level": False}})
    as_set = {"limit": 90.0, "level": False}
    ctl.new_project("New", path={"mode": "Balanced"}, template="Text")
    assert ctl.settings["limits"]["noise"] == 90.0 and ctl.session.data["noiseLimitAs"] == _file(ctl)["noiseLimitAs"] == as_set
    ctl.new_project("Open", path={"mode": "Balanced"})
    ctl.apply_template("Text")
    assert ctl.settings["limits"]["noise"] == 90.0 and ctl.session.data["noiseLimitAs"] == _file(ctl)["noiseLimitAs"] == as_set


@pytest.mark.parametrize("says", (None, "S/N", {"limit": 90.0, "level": "no"}, {"limit": 80.0, "level": False}, {"level": False}))
def test_a_template_that_does_not_say_is_taken_as_its_page_grades(ctl, says):
    """One from an earlier version, or one whose record is not of its limit."""
    for grade, level in (("Level", True), (SNR, False)):
        t = {"format": "qa403-setup", "settings": {"limits": {"on": True, "noise": 90.0}, "noise": {"grade": grade}}}
        ctl.store.save_template("Old", t if says is None else dict(t, noiseLimitAs=says))
        ctl.new_project("New", template="Old", location=None)
        assert ctl.session.data["noiseLimitAs"] == {"limit": 90.0, "level": level}
        ctl.delete_project("New")
        ctl.new_project("Open")
        ctl.apply_template("Old")
        assert ctl.session.data["noiseLimitAs"] == {"limit": 90.0, "level": level}
        ctl.delete_project("Open")


# -- B5. nor does it allow a measurement with no load -------------------------------------------------------------------------------------

def test_a_template_does_not_allow_a_measurement_with_no_load(ctl):
    ctl.new_project("Line stage", {"kind": "line-solid", "dut": "device"}, path={"mode": "Balanced"})
    ctl.patch_settings({"zout": {"openOk": True, "load2": 600.0}})
    ctl.save_template("Line")
    got = ctl.new_project("Valve amplifier", {"kind": "amp-valve", "dut": "device"}, path={"mode": "Balanced"}, template="Line")
    assert ctl.settings["zout"]["openOk"] is False is _file(ctl)["settings"]["zout"]["openOk"] and ctl.settings["zout"]["load2"] == 600.0
    said = "Open-circuit measurement was not turned on, because it depends on the device"
    assert got["ignored"] == [said] and ctl.apply_template("Line")["ignored"] == [said]          # the same words in an open project
    assert any(said in e["text"] for e in ctl.log())
    # one that does not allow it says nothing
    ctl.save_template("Off")
    assert ctl.new_project("Another", path={"mode": "Balanced"}, template="Off")["ignored"] == []


# -- B6. the analyzer follows once, and the project is whole though it can't ---------------------------------------------------------------

def _fast(c):
    c.store.save_template("96k", {"format": "qa403-setup", "settings": {
        "analyzer": {"rate": 96000}, "thd": {"level": -12.0}, "limits": {"on": True, "noise": 80.0}, "noise": {"grade": SNR}}, "userWeighting": CURVE})


@pytest.mark.parametrize("rate,times", ((96000, 0), (48000, 1), (192000, 1)))
def test_the_analyzer_follows_a_template_once(ctl, monkeypatch, rate, times):
    ctl.new_project("Here", path={"mode": "Balanced"})
    ctl.connect()
    ctl.patch_settings({"analyzer": {"rate": rate}})
    _fast(ctl)
    n, real = [], ctl.connect
    monkeypatch.setattr(ctl, "connect", lambda *a, **k: (n.append(ctl.settings["analyzer"]["rate"]), real(*a, **k))[1])
    ctl.new_project("From it", path={"mode": "Balanced"}, template="96k")
    assert n == [96000] * times and ctl.qa.connected and ctl.qa.sample_rate == 96000
    assert ctl.undo_info()["undo"] is None                                          # (a new project: nothing to undo)


def test_a_project_from_a_template_is_whole_though_the_analyzer_is_gone(tmp_path):
    there = [True]

    def make():
        if not there[0]:
            raise AnalyzerNotFound("No QA403 on USB (simulated, for a test).")
        return FakeAnalyzer(realtime=False)
    c = _ctl(tmp_path, fake_factory=make)
    try:
        c.new_project("Here", path={"mode": "Balanced"})
        c.connect()
        _fast(c)
        there[0] = False
        got = c.new_project("From it", path={"mode": "Balanced"}, template="96k")
        s = c.settings
        assert got["name"] == "From it" and got["ignored"] == [] and c.session.name == "From it"
        assert (s["analyzer"]["rate"], s["thd"]["level"], s["limits"]["noise"], s["userWeighting"]) == (96000, -12.0, 80.0, CURVE)
        assert _agree(c) and _file(c)["noiseLimitAs"] == {"limit": 80.0, "level": False}
        st = c.state()
        assert c.qa is None and "No QA403 on USB" in st["error"]                   # as opening a project says it
        said = [e["text"] for e in c.log()]
        assert any(t.startswith("The analyzer couldn't be opened at 96 kHz for this project") for t in said)
        assert any(t.startswith("Project settings applied from ") for t in said)
        # as opening a project says it: the same in the answer, the state and the log
        path = got["path"]
        there[0] = True
        c.new_project("Between", path={"mode": "Balanced"})
        c.connect()
        there[0] = False
        c.open_project(path)
        assert c.qa is None and c.state()["error"] == st["error"]
    finally:
        c.shutdown()


# -- B7. the name beside the fields --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fields", ({"name": "Another", "device": "Amp"}, ["name"], "device"))
def test_a_name_among_the_fields_is_refused_in_words(app, fields):  # noqa: F811
    from app.client import ClientError
    c, ctl_, _ = app
    n = len(c.request("GET", "/api/v1/projects")["projects"])
    with pytest.raises(ClientError) as e:
        c.request("POST", "/api/v1/projects", {"name": "One", "fields": fields})
    assert e.value.code == "bad_request" and "fields" in e.value.message
    assert len(c.request("GET", "/api/v1/projects")["projects"]) == n


# -- C8. a Connect that fails ------------------------------------------------------------------------------------------------------------------

def _full(self):
    raise OSError(28, "No space left on device")


def test_a_rate_that_neither_connects_nor_is_saved_is_not_in_force(tmp_path, monkeypatch):
    c = _ctl(tmp_path, fake_factory=lambda: (_ for _ in ()).throw(AnalyzerNotFound("No QA403 found (the test's stand-in).")))
    try:
        c.new_project("A", path={"mode": "Balanced"})
        real = type(c.session).save
        monkeypatch.setattr(type(c.session), "save", _full)
        with pytest.raises(ApiError) as e:
            c.connect(rate=96000)
        assert e.value.code == "analyzer_not_found" and "(the disk is full)" in e.value.message and "The settings have not changed." in e.value.message
        assert c.settings["analyzer"]["rate"] == 48000 and c.error == e.value.message
        monkeypatch.setattr(type(c.session), "save", real)
        assert _agree(c)
        c._save_settings()                                                         # (nor written by the next save)
        assert _file(c)["settings"]["analyzer"]["rate"] == 48000
        # a save that only failed the first time is made before the failure is told
        n = [1]

        def once(self):
            n[0] -= 1
            return _full(self) if n[0] >= 0 else real(self)
        monkeypatch.setattr(type(c.session), "save", once)
        with pytest.raises(ApiError) as e:
            c.connect(rate=96000)
        assert "saved" not in e.value.message and c.settings["analyzer"]["rate"] == 96000 and _agree(c)
    finally:
        c.shutdown()


@pytest.fixture
def two_units(monkeypatch):
    """The simulated analyzer has passed its 384 kHz check. The real one is a stand-in: not found, or there with its own check
    passed or not ({"there", "passed"}, changed by the test)."""
    real, unit = C.QA403, {"there": False, "passed": False}

    def made(*a, **kw):
        if not a and "transport" not in kw:
            if not unit["there"]:
                raise AnalyzerNotFound("No QA403 found (the test's stand-in).")
            return real(FakeAnalyzer(realtime=False), **dict(kw, settle_s=0.0, relock_s=0.0))
        return real(*a, **kw)
    monkeypatch.setattr(C, "QA403", made)

    def state(self):
        up = self.qa is not None and self.qa.connected
        ok = bool(up and (self.settings["analyzer"]["demo"] or unit["passed"]))
        return {"available": ok, "words": "Passed" if ok else "Not checked on this analyzer" if up else "No analyzer is connected",
                "case": "passed" if ok else "notChecked" if up else "notConnected"}
    monkeypatch.setattr(Controller, "capture_384_state", state)
    return unit


ASKS = {"connect": lambda c: c.connect(demo=False, rate=384000),
        "settings": lambda c: c.patch_settings({"analyzer": {"demo": False, "rate": 384000, "capture384": "On"}})}


@pytest.mark.parametrize("how", ASKS)
def test_384_khz_checked_on_one_analyzer_is_not_saved_for_the_other(ctl, two_units, how):
    ctl.new_project("A", path={"mode": "Balanced"})
    ctl.connect()
    ctl.patch_settings({"analyzer": {"capture384": "On", "rate": 192000}})
    with pytest.raises(ApiError) as e:                                               # the other is not found: nothing says it may
        ASKS[how](ctl)
    assert e.value.code == "analyzer_not_found"
    for s in (ctl.settings, _file(ctl)["settings"]):
        assert (s["analyzer"]["demo"], s["analyzer"]["rate"], s["analyzer"]["capture384"]) == (False, 192000, "Off")
    assert _agree(ctl)
    two_units["there"] = True                                                      # found now: at the rate the project has
    ctl.connect()
    assert ctl.qa.sample_rate == 192000 and _agree(ctl)


@pytest.mark.parametrize("passed", (True, False), ids=("passed", "not checked"))
@pytest.mark.parametrize("how", ASKS)
def test_it_is_judged_by_the_analyzer_that_answers(ctl, two_units, how, passed):
    two_units.update(there=True, passed=passed)
    ctl.new_project("A", path={"mode": "Balanced"})
    ctl.connect()
    ctl.patch_settings({"analyzer": {"capture384": "On", "rate": 192000}})
    ASKS[how](ctl)
    want = (384000, "On") if passed else (192000, "Off")
    assert (ctl.settings["analyzer"]["rate"], ctl.settings["analyzer"]["capture384"]) == want and ctl.qa.sample_rate == want[0]
    assert _agree(ctl)


@pytest.mark.parametrize("live", (False, True), ids=("", "Continuous mode on"))
def test_384_khz_in_force_but_not_saved_is_said_so(ctl, two_units, monkeypatch, live):
    """The change is saved at 192 kHz, the analyzer that answers has passed its check, and the project's file can't be
    written then: the answer and the error line say so, and Continuous mode's end doesn't take the line's place."""
    two_units.update(there=True, passed=True)
    ctl.new_project("A", path={"mode": "Balanced"})
    ctl.connect()
    if live:
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
        ctl.live_start("thd")
    real, n = type(ctl.session).save, [0]

    def once(self):
        n[0] += 1
        return real(self) if n[0] == 1 else _full(self)
    monkeypatch.setattr(type(ctl.session), "save", once)
    got = ctl.patch_settings({"analyzer": {"demo": False, "rate": 384000, "capture384": "On"}}, person=True)
    assert got["settings"]["analyzer"]["rate"] == 384000 and _file(ctl)["settings"]["analyzer"]["rate"] == 192000
    said = "Connected, but the project file couldn't be written (the disk is full). The 384 kHz setting is not saved."
    assert ctl.state()["error"] == said and got["notes"] == [said] and bool(got["liveStopped"]) is live
    monkeypatch.setattr(type(ctl.session), "save", real)
    ctl._save_settings()                                                           # and the next save has it
    assert _agree(ctl)


def test_a_projects_own_384_khz_waits_for_the_analyzer_that_passed_it(ctl, two_units):
    """(as before) left at 384 kHz, and Connect with the other analyzer alone: its settings are not lost."""
    a = ctl.new_project("A", path={"mode": "Balanced"})["path"]
    ctl.connect()
    ctl.patch_settings({"analyzer": {"capture384": "On", "rate": 384000}})
    with pytest.raises(ApiError):
        ctl.connect(demo=False)
    assert ctl.settings["analyzer"]["rate"] == 192000 and _file(ctl)["settings"]["analyzer"]["rate"] == 384000      # kept aside
    ctl.connect(demo=True)
    ctl.open_project(a)
    assert (ctl.settings["analyzer"]["rate"], ctl.settings["analyzer"]["capture384"]) == (384000, "On")


# -- C9. 384 kHz capture left On at a lower rate --------------------------------------------------------------------------------------------------

def _state_384(c):
    s = c.get_settings()
    return s["analyzer"]["rate"], s["analyzer"]["capture384"], s["dac"]["capture"]


def test_384_khz_capture_comes_back_as_it_was_left_only_where_its_check_has_passed(tmp_path):
    left = (48000, "On", 384000)
    c = _ctl_384(tmp_path, {})
    try:
        c.new_project("Wide")
        c.connect()
        _pass_both(c)
        c.patch_settings({"analyzer": {"rate": 48000, "capture384": "On"}, "dac": {"capture": 384000}})
        assert _state_384(c) == left
        a = str(c.session.path)
        c.new_project("Between", path={"mode": "Balanced"})
        c.open_project(a)                                                          # opened again on the same unit, connected
        assert _state_384(c) == left and _agree(c)
        c.connect()                                                               # and connected again
        assert _state_384(c) == left
    finally:
        c.shutdown()

    def after(serial, firmware=60):
        d = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, project=a,
                       fake_factory=lambda: Faulty(serial=serial, firmware=firmware))
        try:
            assert _state_384(d) == (48000, "Off", 192000)                         # no analyzer yet: not offered ...
            d.patch_settings({"noise": {"fft": 16384}})
            kept = _file(d)["settings"]
            assert (kept["analyzer"]["capture384"], kept["dac"]["capture"]) == ("On", 384000)        # ... and not lost
            d.connect()
            return _state_384(d)
        finally:
            d.shutdown()
    assert after("FAKE_0001") == left
    before = Path(a, "project.json").read_text(encoding="utf-8")
    assert after("FAKE_0001", firmware=61) == (48000, "Off", 192000)               # its check was with other firmware
    Path(a, "project.json").write_text(before, encoding="utf-8")
    assert after("FAKE_0009") == (48000, "Off", 192000)                             # another unit


# -- C10. a test sequence whose name an early version used ------------------------------------------------------------------------------------------

def test_a_sequence_of_ones_own_named_headphone_stays_the_projects(ctl):
    assert ctl.save_recipe({"name": "Headphone", "device": "headphone", "steps": [{"meas": "thd", "limit": -70.0}]})["id"] == "headphone"
    a = ctl.new_project("Mine", {"kind": "headphone"}, path={"mode": "Balanced"})["path"]
    ctl.new_project("Between", path={"mode": "Balanced"})
    ctl.open_project(a)
    assert ctl.settings["session"]["kind"] == "headphone" and ctl.limit_defaults()["name"] == "Headphone"
    ctl.delete_recipe("headphone")                                                  # not here: saved, as any other's
    ctl.close_project()
    ctl.open_project(a)
    assert ctl.settings["session"]["kind"] == "headphone"
    # a project of an early version, whose "headphone" was the program's own: Manual mode, as before
    ctl.close_project()
    f = Path(a) / "project.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    del data["settings"]["session"]["ratedLoad"]
    f.write_text(json.dumps(data), encoding="utf-8")
    ctl.open_project(a)
    assert ctl.settings["session"]["kind"] == ""
    assert ST.SCHEMA["session"]["ratedLoad"]                                        # (what tells the two apart)
