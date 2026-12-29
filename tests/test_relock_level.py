"""Before "measure the relock" plays its 1 kHz tone at -10 dBV it is held to the rules the other measurements are held to:
it is for a loopback, as the built-in sequences for cables only are (into a device nobody knows what its output would
reach), and there its level may not pass what a divider before the inputs, or the inputs themselves, take. Where it is refused nothing has played and the sample rate has not been changed. On the simulated analyzer with the demo
flag off and on virtual time (test_measured_wait's)."""
import copy

import pytest

from app.controller import ApiError
from qa403.analyzer import QA403
from test_measured_wait import BY, _kept, _native_dir, _real, _script, ctl  # noqa: F401  (fixtures and helpers)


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
