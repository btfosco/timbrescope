"""Before "measure the relock" plays its 1 kHz tone at -10 dBV it is held to the rules the other measurements are held to:
it is for a loopback, as the built-in sequences for cables only are (into a device nobody knows what its output would
reach), and there its level may not pass what a divider before the inputs, or the inputs themselves, take. Where it is refused nothing has played and the sample rate has not been changed. On the simulated analyzer with the demo
flag off and on virtual time (test_measured_wait's)."""
import copy
import dataclasses

import pytest

from app.controller import ApiError
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from test_measured_wait import BY, _during_away, _kept, _native_dir, _real, _script, _spy_arm, ctl  # noqa: F401  (fixtures and helpers)


def _ready(c, monkeypatch, patch, gain=1.0):
    """The bench as `patch` describes it, its hookup confirmed, everything armed, recorded or connected kept in a list."""
    vt = _real(c, monkeypatch)
    if patch:
        c.patch_settings(copy.deepcopy(patch))
    c.qa.transport.dut_gain = gain
    _script(c, monkeypatch, vt)
    did = []
    for name in ("arm", "record"):
        real = getattr(QA403, name)
        monkeypatch.setattr(QA403, name, lambda self, *a, _r=real, _n=name, **kw: (did.append(_n), _r(self, *a, **kw))[1])
    monkeypatch.setattr(c, "connect", lambda **kw: (did.append("connect"), setattr(c.qa, "rate_changed_at", vt.t))[0])
    return did


def _refused(c, did):
    with pytest.raises(ApiError) as e:
        c.measure_relock(by=BY)
    assert did == [], "it had begun before it was refused"
    assert c._relocking is None and not c.qa.armed and not _kept(c)
    assert c.hookup_info()["confirmed"]                    # the confirmation stands: nothing about the hookup changed
    return e.value


@pytest.mark.parametrize("session", [{"load": 8.0, "loadWatts": 5.0}, {"load": 8.0}, {}],
                         ids=["a load rated 5 W", "a load with no rating", "no load given"])
def test_into_a_device_it_is_refused_before_anything_plays(ctl, monkeypatch, session):  # noqa: F811
    # a 30 dB amplifier: -10 dBV puts 10 V across the load, 12 W into 8 ohms
    did = _ready(ctl, monkeypatch, {"path": {"mode": "Unbalanced", "chan": "Left"}, "session": dict({"dut": "device"}, **session)}, gain=31.6)
    e = _refused(ctl, did)
    assert (e.status, e.code) == (409, "wrong_bench")
    assert e.message == ("Measuring the relock is for cables only, with nothing between the outputs and the inputs: the Project "
                         "page says a device is connected. Change what's connected there first.")


def test_into_the_impedance_jig_it_is_refused(ctl, monkeypatch):  # noqa: F811
    did = _ready(ctl, monkeypatch, {"path": {"mode": "Unbalanced"}, "session": {"dut": "jig"}})
    e = _refused(ctl, did)
    assert (e.status, e.code) == (409, "wrong_bench") and "the impedance jig is connected" in e.message


@pytest.mark.parametrize("path,says", [
    ({"extL": -20.0, "extR": -20.0, "extMaxV": 0.1}, "more than the 0.1 V RMS the divider before the inputs takes. Nothing was played."),
    ({"extL": 50.0, "extR": 50.0}, "V peak at the analyzer's inputs, above the 40 V peak this app drives to"),
], ids=["a divider's rating", "a preamplifier into the inputs"])
def test_a_loopback_whose_parts_do_not_take_the_level_is_refused_in_the_words_of_the_others(ctl, monkeypatch, path, says):  # noqa: F811
    did = _ready(ctl, monkeypatch, {"path": path})
    e = _refused(ctl, did)
    assert (e.status, e.code) == (400, "drive_unmet") and says in e.message, e.message
    assert e.message.startswith("Measuring the relock plays 1 kHz at -10 dBV: 0.3162 V ")
    assert e.message.endswith("For this measurement, take out what is fitted before the inputs and set Probe / preamp gain to 0 dB.")


@pytest.mark.parametrize("patch", [{}, {"path": {"pad": 50.0}}, {"path": {"extL": -20.0, "extR": -20.0, "extMaxV": 10.0}},
                                   {"path": {"chan": "Right"}}],
                         ids=["bare", "a 50 dB attenuator", "a divider that takes it", "the right output alone"])
def test_a_loopback_within_every_limit_still_plays_at_the_same_level(ctl, monkeypatch, patch):  # noqa: F811
    levels = []
    arm0 = QA403.arm
    monkeypatch.setattr(QA403, "arm", lambda self, dbv, *a, **kw: (levels.append(dbv), arm0(self, dbv, *a, **kw))[1])
    did = _ready(ctl, monkeypatch, patch, gain=10 ** (float(patch.get("path", {}).get("extL", 0.0)) / 20))
    before = copy.deepcopy(ctl.settings)
    assert ctl.measure_relock(by=BY)["steady"] is True
    assert levels == [-10.0] and "record" in did
    assert ctl.settings["thd"] == before["thd"] and ctl.settings["session"] == before["session"]


# -- what changes between the check and the tone -------------------------------------------------------------------------
def test_a_rating_typed_while_the_clock_is_away_stops_it_before_the_tone(ctl, monkeypatch):  # noqa: F811
    """The rating of a divider isn't one of the hookup's own facts, so typing it leaves the confirmation standing."""
    vt = _real(ctl, monkeypatch)
    ctl.patch_settings({"path": {"extL": -20.0, "extR": -20.0, "extMaxV": 10.0}})
    _script(ctl, monkeypatch, vt)
    arms = _spy_arm(ctl, monkeypatch)
    _during_away(ctl, lambda: ctl.patch_settings({"path": {"extMaxV": 0.1}}))
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert ctl.hookup_info()["confirmed"]                  # (it still stands: only the check asked again stops it)
    assert arms == [] and not _kept(ctl) and ctl._relocking is None and not ctl.qa.armed
    assert e.value.code == "drive_unmet" and "more than the 0.1 V RMS the divider before the inputs takes" in e.value.message


def test_a_rating_typed_during_the_readings_stops_the_tone_and_says_why(ctl, monkeypatch):  # noqa: F811
    def on_read(qa, k):
        seen.append(k)
        if k == 3:
            ctl.patch_settings({"path": {"extMaxV": 0.1}})
    seen = []
    vt = _real(ctl, monkeypatch, on_read=on_read)
    ctl.patch_settings({"path": {"extL": -20.0, "extR": -20.0, "extMaxV": 10.0}})
    ctl.qa.transport.dut_gain = 0.1
    _script(ctl, monkeypatch, vt)
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert seen == [1, 2, 3] and not _kept(ctl) and not ctl.qa.armed
    assert e.value.code == "relock_stopped" and "the divider before the inputs takes" in e.value.message, e.value.message
    assert "nothing was saved" in e.value.message.lower()


# -- the analyzer it was checked on -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("swapped_at", [1, 2], ids=["as the rate changes away", "as it changes back"])
def test_another_analyzer_found_at_a_change_of_rate_is_never_played_into(ctl, monkeypatch, swapped_at):  # noqa: F811
    import app.controller as CT
    vt = _real(ctl, monkeypatch)
    connect = type(ctl).connect
    _script(ctl, monkeypatch, vt)
    monkeypatch.setattr(ctl, "connect", connect.__get__(ctl))
    mine = ctl.qa.info.serial
    opened, armed = [], []

    def make(*a, **kw):
        n = len(opened) + 1
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
        open0 = fake.open
        fake.open = lambda: dataclasses.replace(open0(), serial=mine if n < swapped_at else "0BADCAFE")
        opened.append(fake)
        return QA403(fake, sample_rate=kw["sample_rate"], settle_s=0.0, relock_s=0.0)
    monkeypatch.setattr(CT, "QA403", make)
    arm0 = QA403.arm
    monkeypatch.setattr(QA403, "arm", lambda self, *a, **kw: (armed.append(self.info.serial), arm0(self, *a, **kw))[1])
    rate = ctl.settings["analyzer"]["rate"]
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert len(opened) == swapped_at and armed == []
    assert (e.value.status, e.value.code) == (409, "other_analyzer"), e.value.message
    assert ctl.settings["analyzer"]["rate"] == rate and ctl._relocking is None
    assert not (ctl.store.baselines().get("0BADCAFE") or {})


# -- the two refusals that were wrong ----------------------------------------------------------------------------------------
def test_one_leg_of_a_balanced_output_is_what_a_divider_before_unbalanced_inputs_sees(ctl, monkeypatch):  # noqa: F811
    # -10 dBV between the legs is 0.158 V on one: a divider rated 0.2 V takes it, and one rated 0.15 V doesn't
    path = {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced", "extL": -20.0, "extR": -20.0, "extMaxV": 0.2}
    did = _ready(ctl, monkeypatch, {"path": path}, gain=0.1)
    ctl.qa.transport.wiring = {"IN L": "OUT L", "IN R": "OUT R"}          # one leg of each output
    ctl.patch_settings({"path": {"extMaxV": 0.15}})
    e = _refused(ctl, did)
    assert e.code == "drive_unmet" and "0.1581 V RMS is more than the 0.15 V RMS" in e.message, e.message
    ctl.patch_settings({"path": {"extMaxV": 0.2}})
    levels = _spy_arm(ctl, monkeypatch)
    ctl.measure_relock(by=BY)
    assert len(levels) == 1


@pytest.mark.parametrize("path", [{"chan": "Left", "extL": 0.0, "extR": -20.0, "extMaxV": 0.1}, {"chan": "Left", "extR": 50.0}],
                         ids=["a divider on the other input", "a preamplifier on the other input"])
def test_a_part_on_an_input_this_tone_does_not_use_does_not_refuse_it(ctl, monkeypatch, path):  # noqa: F811
    did = _ready(ctl, monkeypatch, {"path": path})
    assert ctl.measure_relock(by=BY)["steady"] is True and "arm" in did


def test_the_same_part_on_the_input_it_does_use_still_refuses_it(ctl, monkeypatch):  # noqa: F811
    did = _ready(ctl, monkeypatch, {"path": {"chan": "Left", "extL": -20.0, "extMaxV": 0.1}})
    assert _refused(ctl, did).code == "drive_unmet"


def test_at_384_khz_it_is_refused_before_the_rate_changes(ctl, monkeypatch):  # noqa: F811
    did = _ready(ctl, monkeypatch, {})
    ctl.settings["analyzer"]["rate"] = 384000
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert (e.value.status, e.value.code) == (409, "capture_only") and did == [] and ctl._relocking is None
    assert e.value.message.startswith("384 kHz is capture only") and "192 kHz or lower" in e.value.message


# -- measuring the path plays a tone too -------------------------------------------------------------------------------------
def _path(c, monkeypatch, path, session=None):
    vt = _real(c, monkeypatch)
    c.patch_settings({"path": path, **({"session": session} if session else {})})
    _script(c, monkeypatch, vt)
    return _spy_arm(c, monkeypatch)


@pytest.mark.parametrize("what,path,says", [
    ("divider", {"extL": -20.0, "extR": -20.0, "extMaxV": 0.05}, "0.1 V RMS is more than the 0.05 V RMS the divider before the inputs takes"),
    ("divider", {"extMaxV": 0.05}, "0.1 V RMS is more than the 0.05 V RMS the divider before the inputs takes"),
    ("divider", {"pad": 20.0, "extL": -20.0, "extR": -20.0, "extMaxV": 0.05}, "0.1 V RMS is more than the 0.05 V RMS"),
    ("pad", {"pad": 40.0, "extL": -20.0, "extR": -20.0, "extMaxV": 0.05}, "0.1 V RMS is more than the 0.05 V RMS"),
    ("pad", {"pad": 40.0, "extL": 55.0, "extR": 55.0}, "V peak at the analyzer's inputs, above the 40 V peak this app drives to"),
], ids=["a divider's rating", "a rating with no figure yet", "a rating behind an attenuator", "an attenuator, a divider behind it",
        "an attenuator, a preamplifier behind it"])
def test_measuring_the_path_is_refused_where_its_tone_is_more_than_the_parts_take(ctl, monkeypatch, what, path, says):  # noqa: F811
    arms = _path(ctl, monkeypatch, path)
    before = copy.deepcopy(ctl.settings)
    with pytest.raises(ApiError) as e:
        ctl.measure_path(what, by=BY)
    assert (e.value.status, e.value.code) == (400, "drive_unmet") and says in e.value.message, e.value.message
    assert e.value.message.startswith("Measuring the path plays 1 kHz at -20 dBV: ")
    assert arms == [] and ctl.settings == before and ctl.hookup_info()["confirmed"]


@pytest.mark.parametrize("what,path,session", [
    ("divider", {}, None), ("pad", {}, None), ("divider", {"extL": -20.0, "extR": -20.0, "extMaxV": 0.2}, None),
    ("divider", {"chan": "Left", "extL": 0.0, "extR": 55.0}, None), ("pad", {"chan": "Left", "extR": -20.0, "extMaxV": 0.05}, None),
    ("divider", {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced", "extL": -20.0, "extR": -20.0, "extMaxV": 0.06}, None),
    ("divider", {}, {"dut": "device", "load": 8.0, "loadWatts": 0.0001}),
], ids=["bare", "bare, the attenuator", "a divider that takes it", "a preamplifier on the other input", "a divider on the other input",
        "one leg of a balanced output", "a device named on the Project page"])
def test_measuring_the_path_plays_as_before_where_the_parts_take_it(ctl, monkeypatch, what, path, session):  # noqa: F811
    arms = _path(ctl, monkeypatch, path, session)
    assert set(ctl.measure_path(what, by=BY)["gainsDb"]) == ({"L"} if path.get("chan") == "Left" else {"L", "R"})
    assert len(arms) == 1
