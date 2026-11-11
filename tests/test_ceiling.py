"""The ceiling a project may raise: a level typed at the generator stays at or under 1 V RMS whatever the project
allows; above that the generator only goes where the gain has been measured first (a level set at the device's output,
the Maximum output search), never past the project's ceiling, and never to more than the inputs may take."""
import pytest

from app import engine as E
from app import maxout as MO
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import QA403
from qa403.errors import AboveCeiling
from qa403.fake import FakeAnalyzer


def device(gain_db=6.0, clip_v=None, **session):
    """A simulated device of little gain (a line stage), and settings for a project about it."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain_db, dut_clip_v=clip_v)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": dict({"dut": "device", "device": "Line stage", "load": 10000.0}, **session),
                                          "thd": {"drive": "Output volts", "outV": 7.5, "fft": 8192, "xtalk": "Off", "range": "Auto"}})
    return qa, s


def spy(qa):
    played = []
    rec = qa.record

    def record(n, **kw):
        if kw.get("tone_dbv") is not None:
            played.append(kw["tone_dbv"])
        return rec(n, **kw)
    qa.record = record
    return played


def test_the_ceiling_is_1_v_unless_the_project_raises_it_and_never_on_the_jig():
    s = ST.defaults()
    assert ST.ceiling(s) == ST.CEILING_DBV == 0.0
    s = ST.validate_patch(s, {"session": {"dut": "device", "ceiling": 12.0}})
    assert ST.ceiling(s) == 12.0
    s["session"]["dut"] = "jig"
    assert ST.ceiling(s) == 0.0
    for bad in (-1.0, 18.0):                                        # not below 1 V here, not past what the outputs give
        with pytest.raises(ST.SettingsError):
            ST.validate_patch(ST.defaults(), {"session": {"ceiling": bad}})


def test_a_level_typed_at_the_generator_stays_under_1_v_whatever_the_project_allows():
    qa, s = device(ceiling=12.0)
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"thd": {"drive": "Generator", "level": 3.0}})
    assert "ceiling" in str(e.value)
    s = ST.validate_patch(s, {"thd": {"drive": "Generator", "level": 0.0}})
    assert E.arm_dbv("thd", s) == 0.0                               # typed at the generator: armed to 1 V, no more
    assert E.arm_dbv("gen", s) == 0.0 and E.arm_dbv("wave", s) == 0.0 and E.arm_dbv("trend", s) == 0.0
    s["thd"]["drive"] = "Output volts"
    assert E.arm_dbv("thd", s) == 12.0 and E.arm_dbv("maxout", s) == 12.0
    s["wave"]["drive"] = "Output volts"
    assert E.arm_dbv("wave", s) == 12.0
    s["session"]["ceiling"] = 0.0
    assert E.arm_dbv("thd", s) == 0.0 and E.arm_dbv("maxout", s) == 0.0
    qa.arm(E.arm_dbv("gen", ST.validate_patch(s, {"session": {"ceiling": 12.0}})), output="balanced")
    with pytest.raises(AboveCeiling):                               # and the driver holds it there
        qa.record(8192, tone_hz=1000, tone_dbv=3.0)


def test_a_target_that_takes_more_than_1_v_in_is_refused_until_the_project_raises_its_ceiling():
    qa, s = device(gain_db=6.0)                                     # 7.5 V out takes +11.5 dBV in
    qa.arm(E.arm_dbv("thd", s), output="balanced")
    played = spy(qa)
    with pytest.raises(E.MeasureError) as e:
        E.acquire_thd(E.Ctx(qa, s))
    assert "+0.0 dBV ceiling" in str(e.value) and max(played) <= E.PROBE_MAX_DBV      # only the probe played
    s = ST.validate_patch(s, {"session": {"ceiling": 12.0}})
    qa.arm(E.arm_dbv("thd", s), output="balanced")
    del played[:]
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    d = r["drive"]
    assert d["ceilingDbv"] == 12.0 and d["generatorDbv"] == pytest.approx(11.5, abs=0.05)
    assert r["channels"]["L"]["fundamental"] == pytest.approx(17.5, abs=0.05)         # 7.5 V RMS at the device's output
    assert 0.0 < max(played) <= 12.0
    quiet = [p for p in played if p <= E.PROBE_MAX_DBV]
    assert played[:len(quiet)] == quiet and len(quiet) >= 1         # the probe came first, and quietly
    s["thd"]["outV"] = 9.0                                          # +13.1 dBV in: past this project's ceiling too
    with pytest.raises(E.MeasureError) as e:
        E.acquire_thd(E.Ctx(qa, s))
    assert "+12.0 dBV ceiling" in str(e.value)


def test_no_ceiling_lets_a_target_put_more_on_the_inputs_than_they_take():
    qa, s = device(gain_db=20.0, ceiling=17.5)
    s["thd"]["outV"] = 30.0                                         # 42.4 V peak at the inputs
    qa.arm(E.arm_dbv("thd", s), output="balanced")
    played = spy(qa)
    with pytest.raises(E.MeasureError) as e:
        E.acquire_thd(E.Ctx(qa, s))
    assert "40 V" in str(e.value) and "Nothing was played" in str(e.value) and played == []


def test_the_search_for_maximum_output_climbs_past_1_v_only_as_far_as_the_project_allows():
    def go(ceiling, top):
        qa, s = device(gain_db=0.0, clip_v=6.0, ceiling=ceiling)    # unity gain, clipping softly towards 6 V peak
        s = ST.validate_patch(s, {"maxout": {"fft": 8192, "top": top}})
        qa.arm(E.arm_dbv("maxout", s), output="balanced")
        played = spy(qa)
        raw = MO.acquire(E.Ctx(qa, s))
        return MO.analyse(raw, s), played
    r, played = go(0.0, 17.5)                                       # the project's ceiling bounds the search, whatever At most says
    assert not r["channels"]["L"]["reached"] and max(played) <= 0.0
    r, played = go(17.5, 17.5)
    L = r["channels"]["L"]
    assert L["reached"] and 1.0 < L["volts"] < 4.3 and 0.0 < L["genDbv"] < 13.0
    assert played[0] <= 0.0                                         # it starts where a typed level may be, with the gain unknown
    steps = [b - a for a, b in zip(played, played[1:]) if b > a]
    assert max(steps) <= MO.COARSE_DB + 1e-6                        # and never climbs by more than a coarse step


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Ceiling")
    c.patch_settings({"analyzer": {"settle": 0.1}, "maxout": {"fft": 8192, "top": 6.0}})
    c.connect()
    yield c
    c.shutdown()


def finish(ctl, job):
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "done", j
    return j


def test_raising_the_ceiling_asks_for_the_hookup_again_with_a_line_about_it(ctl):
    info = ctl.hookup_info()
    assert info["ceilingDbv"] == 0.0 and not any("ceiling" in c for c in info["checks"])
    ctl.confirm_hookup([True] * len(info["checks"]), by="test")
    j = finish(ctl, ctl.run("maxout"))                              # a loopback never distorts: the search ends at the ceiling
    r = ctl.results("maxout")["results"]
    assert max(st["dbv"] for st in r["steps"]) == pytest.approx(0.0, abs=1e-6)
    ctl.patch_settings({"session": {"ceiling": 6.0}})
    raised = ctl.hookup_info()
    assert not raised["confirmed"] and raised["ceilingDbv"] == 6.0 and len(raised["checks"]) == len(info["checks"]) + 1
    assert "raised to +6 dBV" in raised["checks"][-1] and "2.00 V RMS" in raised["checks"][-1] and "+6.0 dBV" in raised["lead"]
    with pytest.raises(ApiError) as e:
        ctl.run("maxout")
    assert e.value.code == "hookup_not_confirmed"
    ctl.confirm_hookup([True] * len(raised["checks"]), by="test")
    finish(ctl, ctl.run("maxout"))
    r = ctl.results("maxout")["results"]
    assert max(st["dbv"] for st in r["steps"]) == pytest.approx(6.0, abs=1e-6)
    assert not ctl.status()["armed"]
    rec = ctl.run_record(ctl.results("maxout")["runId"])
    assert rec["settings"]["session"]["ceiling"] == 6.0             # the ceiling it ran under goes with the run
    ctl.patch_settings({"session": {"ceiling": 0.0}})
    assert not ctl.hookup_info()["confirmed"]                       # another hookup again: what was confirmed was the raised one


def test_a_square_set_at_the_output_goes_past_1_v_only_with_the_ceiling_raised():
    from app import wave as W
    qa, s = device(gain_db=6.0)
    s = ST.validate_patch(s, {"wave": {"drive": "Output volts", "outVpp": 12.0, "range": "Auto"}})     # 6 V pp in: +6.5 dBV as a sine
    qa.arm(E.arm_dbv("wave", s), output="balanced")
    with pytest.raises(E.MeasureError) as e:
        W.acquire(E.Ctx(qa, s))
    assert "+0.0 dBV" in str(e.value) and "Only the probe played" in str(e.value)
    s = ST.validate_patch(s, {"session": {"ceiling": 9.0}})
    qa.arm(E.arm_dbv("wave", s), output="balanced")
    raw = W.acquire(E.Ctx(qa, s))
    assert raw.meta["vpp"] == pytest.approx(6.0, rel=0.01) and raw.meta["drive"]["target"] == 12.0
