"""Cross-correlation averaging through the controller, on the simulated analyzer: one device output split to both
inputs (the fake's wiring), or the device's noise common to both (an injected source). The analyzer's own noise,
drawn for each input apart, falls as derived with 4, 16 and 64 averages; noise common to both does not; a tone and its
harmonics read as the power average reads them; two signals, or one input open, fail the same-signal check and show
the power average, flagged; a run that can't be made with it is refused before anything plays."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app import xcorr as X
from app.controller import Controller
from app.store import Store
from qa403.fake import FakeAnalyzer

SPLIT = {"IN L": "OUT L±", "IN R": "OUT L±"}
QUICK = {"analyzer": {"settle": 0.1}, "path": {"chan": "Left"},
         "thd": {"fft": 16384, "level": -6.0, "range": 6, "xtalk": "Off"}, "noise": {"fft": 16384, "range": 0}}


class Common:
    """A device's noise of RMS `rms` volts, the same on both inputs (one output split), seeded by the source's time."""

    def __init__(self, rms):
        self.rms = rms

    def volts(self, ch, fs, t0, n):
        return np.random.default_rng([11, int(round(t0 * fs))]).normal(0.0, self.rms, n)


def _ctl(tmp_path, wiring=SPLIT, source=None, **kw):
    def fake():
        f = FakeAnalyzer(wiring=wiring, seed=5, **kw)
        f.source = source
        return f
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=fake)
    c.new_project("X-corr")
    c.patch_settings(QUICK)
    c.connect()
    return c


def _confirm(c):
    if not c.hookup_info()["confirmed"]:
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test bench")


def _run(c, m):
    _confirm(c)
    j = c.wait_job(c.run(m)["id"], 120)
    assert j["state"] == "done", j
    return c.results(m)


def _again(c, m, rid, avg_type):
    """The saved run recalculated with another Averaging type (an analysis setting: the same blocks)."""
    c.patch_settings({m: {"avgType": avg_type}})
    return c.run_results(rid, "now")["results"]


@pytest.mark.parametrize("n", [4, 16, 64])
def test_the_analyzer_s_own_noise_falls_as_derived(tmp_path, n):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"thd": {"avg": n}})
        got = _run(c, "thd")
        rid = got["runId"]
        power = got["results"]["channels"]["L"]["noiseLevel"]
        x = _again(c, "thd", rid, X.NAME)
        assert x["averaging"] == X.NAME and x["xcorr"]["check"]["outcome"] == "passed"
        # the noise bins hold some thousands of independent bins: their sum scatters by about 1 %, and 0.3 dB is more
        # than five of its standard deviations at every seed
        assert x["channels"]["L"]["noiseLevel"] - power == pytest.approx(-X.suppression_db(n), abs=0.3)
        assert x["xcorr"]["suppressionDb"] == pytest.approx(X.suppression_db(n), abs=0.01)
        # the simulated device adds no noise of its own: all of what is left is the residual, said as a bound
        assert x["channels"]["L"]["xcorr"]["noise"]["standing"] == "under"
    finally:
        c.shutdown()


@pytest.mark.parametrize("n", [4, 16, 64])
def test_noise_common_to_both_inputs_does_not_fall(tmp_path, n):
    c = _ctl(tmp_path, source=Common(1e-5))           # some 16 dB over the analyzer's own on the 0 dBV range
    try:
        c.patch_settings({"noise": {"avg": n}})
        got = _run(c, "noise")
        power = got["results"]["channels"]["L"]["unweighted"]
        x = _again(c, "noise", got["runId"], X.NAME)
        assert x["xcorr"]["check"]["outcome"] == "passed" and x["averaging"] == X.NAME
        assert x["channels"]["L"]["unweighted"] == pytest.approx(power, abs=0.3)
        assert x["channels"]["L"]["xcorr"]["unweighted"]["standing"] == "clear"
    finally:
        c.shutdown()


def test_a_tone_and_its_harmonics_read_as_the_power_average(tmp_path):
    c = _ctl(tmp_path, distortion=(1e-4, 3e-4))
    try:
        c.patch_settings({"thd": {"avg": 16}})
        got = _run(c, "thd")
        p = got["results"]["channels"]["L"]
        x = _again(c, "thd", got["runId"], X.NAME)["channels"]["L"]
        assert x["level"] == pytest.approx(p["level"], abs=0.01)
        hp = {h["n"]: h["dbc"] for h in p["harmonics"] if h["dbc"] is not None}
        hx = {h["n"]: h["dbc"] for h in x["harmonics"] if h["dbc"] is not None}
        assert hp and set(hp) <= set(hx)
        for k in hp:
            assert hx[k] == pytest.approx(hp[k], abs=0.3), k
        # the analyzer's distortion of one signal is alike on both inputs: it stays
        assert x["thd"] == pytest.approx(p["thd"], abs=0.2)
    finally:
        c.shutdown()


@pytest.mark.parametrize("wiring", [{"IN L": "OUT L±", "IN R": "OUT R±"}, {"IN L": "OUT L±", "IN R": None}],
                         ids=["two signals", "one input open"])
def test_two_signals_or_an_open_input_fail_and_show_the_power_average_flagged(tmp_path, wiring):
    c = _ctl(tmp_path, wiring=wiring)
    try:
        c.patch_settings({"thd": {"avg": 4, "avgType": X.NAME}})
        got = _run(c, "thd")
        r = got["results"]
        assert r["xcorr"]["applied"] is False and r["xcorr"]["check"]["outcome"] == "failed"
        assert r["averaging"] == "Power"
        ck = next(k for k in r["checks"] if k.get("id") == "xcorr.same")
        assert ck["level"] == "bad" and ck["outcome"] == "failed" and "not a cross-correlation" in ck["text"]
        p = got["present"]
        assert "Not cross-correlated" in p["pageNote"]
        assert all("Power average" in (f.get("note") or "") for f in p["figures"])
        row = next(k for k in p["checks"] if k["name"] == "One signal on both inputs")
        assert row["verdict"] == "failed"
    finally:
        c.shutdown()


def test_a_device_quieter_than_the_floor_is_not_believed_and_its_bound_is_said(tmp_path):
    c = _ctl(tmp_path, source=Common(1e-9))
    try:
        c.patch_settings({"noise": {"avg": 4, "avgType": X.NAME}})
        r = _run(c, "noise")["results"]
        assert r["xcorr"]["check"]["outcome"] == "unconfirmed" and r["xcorr"]["applied"] is False
        ck = next(k for k in r["checks"] if k.get("id") == "xcorr.same")
        assert ck["outcome"] == "cannot tell" and "under" in ck["text"] and "dBV" in ck["text"]
        assert "averaging" not in r or r["averaging"] != X.NAME
    finally:
        c.shutdown()


def test_the_cards_show_one_device_channel_named_and_say_they_are_cross_correlated(tmp_path):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"path": {"chan": "Right"}, "thd": {"avg": 16, "avgType": X.NAME}})
        got = _run(c, "thd")
        r, p = got["results"], got["present"]
        assert r["xcorr"]["channel"] == "R"
        # (the fake's splitter carries OUT L: the generator played OUT R, so IN L and IN R carry nothing alike)
        assert r["xcorr"]["applied"] is False
    finally:
        c.shutdown()
    c = _ctl(tmp_path / "b", wiring={"IN L": "OUT R±", "IN R": "OUT R±"})
    try:
        c.patch_settings({"path": {"chan": "Right"}, "thd": {"avg": 16, "avgType": X.NAME}})
        got = _run(c, "thd")
        r, p = got["results"], got["present"]
        assert r["xcorr"]["applied"] is True and r["xcorr"]["channel"] == "R"
        ids = [f["id"] for f in p["figures"]]
        assert "match" not in ids and "xtalk" not in ids
        for f in p["figures"]:
            assert list(f["per"]) == ["R"], f["id"]
        snr = next(f for f in p["figures"] if f["id"] == "snr")
        assert snr["note"] == "Cross-correlated, 16 averages"
        assert snr["per"]["R"]["text"].startswith(">") and snr["per"]["R"]["standing"] == "limited by the analyzer"
        assert "right channel" in p["pageNote"] and "not its distortion" in p["pageNote"]
        wide = next(f for f in p["figures"] if f["id"] == "rmsWide")
        assert "not cross-correlated" in wide["per"]["R"]["why"]
        assert r["crosstalk"] is None and r["match"] is None
    finally:
        c.shutdown()


def test_a_run_that_can_t_be_cross_correlated_is_refused_before_anything_plays(tmp_path):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"path": {"chan": "Both"}, "thd": {"avg": 4, "avgType": X.NAME}})
        _confirm(c)
        j = c.wait_job(c.run("thd")["id"], 60)
        assert j["state"] == "failed" and "Generator channels to Left or Right" in str(j)
    finally:
        c.shutdown()
    s = ST.defaults()
    s = ST.validate_patch(s, {"noise": {"avg": 4, "avgType": X.NAME}, "path": {"chan": "Left"}})
    assert E.xcorr_refusal("noise", s) is None
    # a converter project's runs never read the averaging type (its panels do not show it): made as always
    s = ST.validate_patch(s, {"path": {"chan": "Both"}})
    assert "Left or Right" in E.xcorr_refusal("noise", s)
    s["dac"] = dict(s.get("dac") or {}, source=next(iter(ST.DAC_DIGITAL)))
    assert E.xcorr_refusal("noise", s) is None


def test_the_choice_is_offered_on_the_two_pages_only_and_power_stays_the_default():
    assert X.NAME in ST.SCHEMA["thd"]["avgType"].choices and X.NAME in ST.SCHEMA["noise"]["avgType"].choices
    assert X.NAME not in ST.SCHEMA["gen"]["avgType"].choices
    assert ST.defaults()["thd"]["avgType"] == ST.defaults()["noise"]["avgType"] == "Power"
    # offered when Averages is above 1, as every averaging type is
    s = ST.validate_patch(ST.defaults(), {"thd": {"avg": 4, "avgType": X.NAME}})
    assert s["thd"]["avgType"] == X.NAME and ST.SCHEMA["thd"]["avgType"].relevant(s["thd"])
    assert not ST.SCHEMA["thd"]["avgType"].relevant(dict(s["thd"], avg=1))
    assert math.isfinite(X.suppression_db(4))


def test_choosing_it_asks_for_the_splitter_and_the_confirmation_again(tmp_path):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"session": {"dut": "device"}})
        _confirm(c)
        was = c.hookup_info()
        assert was["confirmed"] and "|split" not in was["key"]
        c.patch_settings({"noise": {"avg": 4, "avgType": X.NAME}})
        now = c.hookup_info()
        assert not now["confirmed"] and now["key"].endswith("|split L|demo")
        assert any("splitter" in line and "IN L+ and IN R+" in line and "right output is connected to nothing" in line
                   for line in now["checks"])
        d = now["drawing"]
        assert [b["id"] for b in d["blocks"]] == ["out", "dev", "split", "in"]
        pins = {p["id"]: p for b in d["blocks"] for p in b["pins"]}
        for x in d["leads"]:
            assert pins[x["from"]]["ch"] == pins[x["to"]]["ch"] == x["ch"], x
        assert {x["to"] for x in d["leads"] if x["from"].startswith("split:")} == {"IN L+", "IN L−", "IN R+", "IN R−"}
        assert "splitter to both inputs, from none to the left output" in c._hookup_key_change_words(was["key"], now["key"])
        # back to Power: the hookup of before, confirmed again as any change is
        c.patch_settings({"noise": {"avgType": "Power"}})
        assert c.hookup_info()["key"] == was["key"]
    finally:
        c.shutdown()


def test_the_csv_the_readings_and_the_comparison_say_it(tmp_path):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"thd": {"avg": 4}})
        plain = _run(c, "thd")["runId"]
        c.patch_settings({"thd": {"avgType": X.NAME}})
        crossed = _run(c, "thd")["runId"]
        csv = c.run_csv(crossed, analysis="measured")
        assert "Cross-correlation" in csv and "the left channel on IN L and IN R, 4 averages" in csv
        t = c.compare("thd", [plain, crossed], analysis="measured")
        assert f"{crossed} cross-correlated, {plain} not" in t["analysisWords"] and "Cross-correlation" in t["differs"]
        assert "Averaging type" in t["differs"]
    finally:
        c.shutdown()


def test_every_route_a_person_or_a_program_has_sets_it(tmp_path):
    c = _ctl(tmp_path)
    try:
        # a preset of the page, saved with it and applied after the page was set back to Power
        c.patch_settings({"noise": {"avg": 4, "avgType": X.NAME}})
        c.save_preset("noise", "Cross-correlated noise")
        c.patch_settings({"noise": {"avgType": "Power"}})
        c.apply_preset("noise", "Cross-correlated noise")
        assert c.get_settings()["noise"]["avgType"] == X.NAME
        # a setup carrying it
        c.patch_settings({"thd": {"avgType": "Power"}})
        c.apply_setup({"format": "qa403-setup", "settings": {"thd": {"avg": 4, "avgType": X.NAME}}})
        assert c.get_settings()["thd"]["avgType"] == X.NAME
        # a Test sequence step that sets it: the step's run is cross-correlated
        c.patch_settings({"thd": {"avgType": "Power"}, "noise": {"avgType": "Power"}})
        rid = c.save_recipe({"name": "Cross-correlated noise", "steps": [
            {"meas": "noise", "name": "Noise, cross-correlated", "settings": {"noise": {"avg": 4, "avgType": X.NAME}}}]},
            None, "replace")["id"]
        _confirm(c)
        job = c.run_recipe(rid, show=False, every=False)
        for _ in range(10):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            c.continue_job(job["id"], by="test bench")
        assert j["state"] == "done", j.get("error")
        r = c.results("noise")["results"]
        assert "xcorr" in r and r["xcorr"]["averages"] == 4
    finally:
        c.shutdown()
