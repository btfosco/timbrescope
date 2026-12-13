"""An attenuator after the outputs (Signal path): every level and the ceiling are the device's, the outputs play that
much more, and the hookup has to be confirmed again whenever it is fitted, changed or taken out."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store, _wiring_text
from qa403 import QA403
from qa403 import measure as M
from qa403.errors import AboveCeiling
from qa403.fake import FakeAnalyzer


def bench(pad_fitted=0.0):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    fake.pad_db = pad_fitted                      # what is really on the bench
    qa = QA403(fake, relock_s=0)
    qa.connect()
    return qa, fake


def level(rec):
    return M.analyse_tone(rec.left, rec.fs, rec.tone_hz).level_dbv


def test_the_outputs_play_the_pad_more_and_the_device_gets_the_level_asked():
    qa, fake = bench(pad_fitted=20.0)
    qa.arm(0.0, output="unbalanced")
    qa.pad_db = 20.0
    rec = qa.record(16384, tone_hz=1000.0, tone_dbv=-40.0, channels="LR")
    assert abs(level(rec) - (-40.0)) < 0.01                       # at the device (a loopback through the pad): what was asked
    assert qa.out_scale == pytest.approx(10.0) and rec.output_range == -12       # -20 dBV on the outputs
    fake.pad_db = 0.0                                             # the pad left off the bench: the device would get all of it
    assert abs(level(qa.record(16384, tone_hz=1000.0, tone_dbv=-40.0, channels="LR")) - (-20.0)) < 0.01
    qa.output_wiring = "balanced"                                 # half on each leg, as without a pad, then the pad's share
    assert qa.out_scale == pytest.approx(5.0)


def test_the_ceiling_is_the_devices_and_the_analyzers_own_top_is_said_through_the_pad():
    qa, fake = bench(pad_fitted=40.0)
    qa.arm(-20.0, output="unbalanced")
    qa.pad_db = 40.0
    with pytest.raises(AboveCeiling):                              # above the ceiling at the device, whatever the pad
        qa.record(16384, tone_hz=1000.0, tone_dbv=-19.0, channels="L")
    rec = qa.record(16384, tone_hz=1000.0, tone_dbv=-23.0, channels="L")      # +17 dBV on the output, the top range
    assert rec.output_range == 18 and abs(level(rec) - (-23.0)) < 0.01
    qa.arm(0.0, output="unbalanced")
    with pytest.raises(AboveCeiling) as e:                         # under the ceiling, but +30 dBV is more than the outputs give
        qa.record(16384, tone_hz=1000.0, tone_dbv=-10.0, channels="L")
    assert "40 dB attenuator" in str(e.value) and "-22.5 dBV at most" in str(e.value)


def controller(tmp_path, **settings):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Pad")
    c.patch_settings(dict({"analyzer": {"settle": 0.1}}, **settings))
    c.connect()
    return c


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def done(c, job):
    j = c.wait_job(job["id"], 120)
    assert j["state"] == "done", j
    return j


def test_the_setting_its_limits_and_what_it_means_to_the_engine():
    s = ST.validate_patch(ST.defaults(), {"path": {"pad": 40}})
    assert s["path"]["pad"] == 40.0 and E.pad_db(s) == 40.0 and E.pad_db(ST.defaults()) == 0.0
    for bad in (-1, 61):
        with pytest.raises(ST.SettingsError):
            ST.validate_patch(ST.defaults(), {"path": {"pad": bad}})
    assert E.output_limit_dbv(s) == pytest.approx(18 - 0.5 + 20 * math.log10(2) - 40, abs=0.02)          # balanced: twice a leg, less the pad
    un = ST.validate_patch(s, {"path": {"mode": "Unbalanced"}})
    assert E.output_limit_dbv(un) == pytest.approx(-22.5, abs=0.02)
    assert E.output_limit_dbv(ST.validate_patch(un, {"analyzer": {"outRange": 8}})) == pytest.approx(-32.5, abs=0.02)   # a pinned range is the top
    jig = ST.validate_patch(s, {"session": {"dut": "jig"}})
    assert E.pad_db(jig) == 0.0                                    # the jig is its own network
    assert _wiring_text(s).endswith("through a 40 dB attenuator") and "attenuator" not in _wiring_text(ST.defaults())
    assert ("path", "pad") in ST.SHARED_RUN_KEYS["thd"]              # a pad changed since the run on show: the next run differs


def test_a_run_through_the_pad_reads_the_device_and_the_hookup_is_asked_again(tmp_path):
    c = controller(tmp_path)
    confirm(c)
    c.patch_settings({"thd": {"level": -30.0, "fft": 16384}})
    done(c, c.run("thd"))
    c.patch_settings({"path": {"pad": 40}})                         # fitted: the device would get 100 times less, or 100 times more
    with pytest.raises(ApiError) as e:
        c.run("thd")
    assert e.value.code == "hookup_not_confirmed"
    checks = c.hookup_info()["checks"]
    # nothing is connected here (a loopback), so the line is said of the analyzer's inputs; with a device, of the device
    assert any("attenuator of 40 dB" in t and "without the attenuator in place the inputs would get all of it" in t for t in checks)
    with_device = c.hookup_lines_of(ST.validate_patch(c.settings, {"session": {"dut": "device"}}))
    assert any("attenuator of 40 dB" in t and "without the attenuator in place the device would get all of it" in t for t in with_device)
    confirm(c)
    done(c, c.run("thd"))
    r = c.results("thd")
    ch = r["results"]["channels"]["L"]
    assert abs(ch["gain"]) < 0.02 and abs(ch["level"] - (-30.0)) < 0.02          # the simulated bench has the pad: the gain is the device's
    assert c.qa.pad_db == 40.0 and c.qa.transport.pad_db == 40.0 and c.qa.output_range == 8      # +10 dBV across the pair: +4 dBV a leg
    assert c.run_record(r["runId"])["settings"]["path"]["pad"] == 40.0
    c.patch_settings({"path": {"pad": 0}})                          # taken out again: asked again
    with pytest.raises(ApiError) as e:
        c.run("thd")
    assert e.value.code == "hookup_not_confirmed"


def test_more_than_the_outputs_can_give_is_refused_before_anything_plays(tmp_path):
    c = controller(tmp_path, path={"pad": 40, "mode": "Unbalanced"})
    confirm(c)
    c.patch_settings({"thd": {"level": -20.0}})                      # +20 dBV on a leg: the outputs stop at +17.5
    with pytest.raises(ApiError) as e:
        c.run("thd")
    assert e.value.code == "above_output" and e.value.status == 400 and "-22.5 dBV at most" in e.value.message
    assert c.status()["outputOn"] is None
    c.patch_settings({"thd": {"level": -23.0, "fft": 16384}})
    done(c, c.run("thd"))
    c.patch_settings({"session": {"dut": "device", "device": "An input"}, "zout": {"side": "Input"}})
    confirm(c)
    with pytest.raises(ApiError) as e:                               # the input's impedance wants the outputs' own 100 ohms
        c.run("zout")
    assert e.value.code == "pad_in_the_way"


def test_the_maximum_output_search_stops_where_the_outputs_do(tmp_path):
    c = controller(tmp_path, path={"pad": 40})                      # balanced, as the simulated loopback is: +23.5 dBV across a pair
    confirm(c)
    c.patch_settings({"maxout": {"startLevel": -40.0, "top": 0.0, "fft": 8192}})
    done(c, c.run("maxout"))                                         # not refused: it climbs as far as the outputs give
    r = c.results("maxout")["results"]
    L = r["channels"]["L"]
    assert not L["reached"] and L["genDbv"] == pytest.approx(-16.5, abs=0.11) and abs(L["gain"]) < 0.02
    assert any("what the outputs can give, -16.5 dBV at the device (the attenuator after them)" in ch["text"] for ch in r["checks"]), r["checks"]


def test_measuring_the_path_reads_the_part_itself_whatever_figure_is_set(tmp_path):
    c = controller(tmp_path, path={"pad": 20})
    confirm(c)
    c.patch_settings({"thd": {"level": -30.0, "fft": 16384}})
    done(c, c.run("thd"))                                           # a run fits the 20 dB attenuator on the simulated bench
    confirm(c)
    assert c.qa.transport.pad_db == 20.0
    r = c.measure_path("pad", by="test")                           # the figure set is not applied to the probe: no difference read
    assert r["gainsDb"]["L"] == pytest.approx(-20.0, abs=0.05) and r["gainsDb"]["R"] == pytest.approx(-20.0, abs=0.05)
    assert c.settings["path"]["pad"] == pytest.approx(20.0, abs=0.05) and c.qa.pad_db == 0.0   # the driver left bare until a run sets its own
    c.patch_settings({"path": {"pad": 0, "extL": -20.0, "extR": -20.0}})   # a divider typed; the simulated loop has none
    confirm(c)
    done(c, c.run("thd"))                                           # the attenuator off the simulated bench again
    confirm(c)
    assert c.qa.transport.pad_db == 0.0
    r = c.measure_path("divider", by="test")
    assert abs(r["gainsDb"]["L"]) < 0.05 and abs(r["gainsDb"]["R"]) < 0.05
    assert abs(c.settings["path"]["extL"]) < 0.05 and abs(c.settings["path"]["extR"]) < 0.05
    assert c.qa.ext_db == (0.0, 0.0)                               # the driver left bare until a run sets its own


@pytest.mark.parametrize("back", ["by hand", "by undo"])
def test_the_pad_put_back_doesnt_bring_the_confirmation_back(tmp_path, back):
    # a confirmation covers one hookup: the attenuator taken out withdraws it, and typing the figure back (or Undo)
    # brings back the settings, never the word of the person who confirmed the attenuator was in the lead
    c = controller(tmp_path, session={"dut": "device", "device": "Phono stage"}, path={"pad": 40},
                   thd={"level": -40.0, "fft": 8192})
    try:
        confirm(c)
        assert c.hookup_info()["confirmed"]
        c.patch_settings({"path": {"pad": 0}})                     # taken out
        if back == "by hand":
            c.patch_settings({"path": {"pad": 40}})
        else:
            c.undo()
        assert c.settings["path"]["pad"] == 40.0
        h = c.hookup_info()
        assert h["confirmed"] is False and h["confirmedBy"] is None and h["confirmedAt"] is None
        with pytest.raises(ApiError) as e:
            c.run("thd")
        assert e.value.code == "hookup_not_confirmed"
        lapsed = [e["text"] for e in c.log() if e["kind"] == "hookup" and "Hookup confirmation lapsed" in e["text"]]
        assert len(lapsed) == 1, lapsed                             # said once, when it lapsed: not again as the figure returns
        assert "the attenuator after the outputs, from 40 dB to none" in lapsed[0] and "Confirm it again" in lapsed[0]
    finally:
        c.shutdown()


def test_measuring_the_path_plays_only_the_channels_that_play(tmp_path):
    # Generator channels = Left: the hookup confirmed names OUT L alone, and measuring the path played OUT R too
    from qa403 import protocol as P

    class Outputs(FakeAnalyzer):
        peaks = None

        def _process(self, out, delay, started, frames_before, rng):
            rng_out = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
            l, r = P.deinterleave_out(out)
            d0, d1 = self.cal.dac_db[rng_out]
            pk = self.peaks if self.peaks is not None else {"L": 0.0, "R": 0.0}
            pk["L"] = max(pk["L"], float(np.max(np.abs(P.dac_to_volts(l, rng_out, d1)), initial=0.0)))
            pk["R"] = max(pk["R"], float(np.max(np.abs(P.dac_to_volts(r, rng_out, d0)), initial=0.0)))
            self.peaks = pk
            return super()._process(out, delay, started, frames_before, rng)

    fake = Outputs(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False, fake_factory=lambda: fake)
    try:
        c.new_project("Pad")
        c.patch_settings({"analyzer": {"settle": 0.1}, "path": {"chan": "Left", "extR": -6.0}})
        c.connect()
        confirm(c)
        fake.peaks = None
        r = c.measure_path("pad", by="test")
        assert fake.peaks["L"] > 0.01 and fake.peaks["R"] == 0.0
        assert r["channels"] == "L" and set(r["gainsDb"]) == {"L"} and abs(r["gainsDb"]["L"]) < 0.05
        assert c.session.data["pathMeasured"]["pad"]["channels"] == "L"
        confirm(c)
        fake.peaks = None
        r = c.measure_path("divider", by="test")
        assert fake.peaks["R"] == 0.0 and set(r["gainsDb"]) == {"L"} and set(r["applied"]) == {"extL"}
        assert abs(c.settings["path"]["extL"]) < 0.05 and c.settings["path"]["extR"] == -6.0     # the other as typed
    finally:
        c.shutdown()
