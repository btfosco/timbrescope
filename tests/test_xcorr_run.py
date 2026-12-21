"""Cross-correlation on Noise & hum, through the controller, on the simulated analyzer: an ordinary run of both inputs
with three figures added (the noise, SNR, the density at 1 kHz), each the ordinary one's counterpart. Each run stops
once for the splitter at the bench and is stamped as made with it only when continued; the hookup and every other page
are main's. The added figures: measured at 5 sigma, upper bounds below; withheld where an input overloaded, where the
ordinary figure was not made, where too few bins and averages are summed, where the signal contradicts the splitter,
and on a run without the stamp; carried by the card, the readings, the CSV, the summary, the comparison and a limit."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app import xcorr as X
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer

SPLIT = {"IN L": "OUT L±", "IN R": "OUT L±"}
QUICK = {"analyzer": {"settle": 0.1}, "noise": {"fft": 16384, "range": 0}}


class Noise:
    """A device's noise of RMS `rms` volts: one output split (the same on both inputs), two channels (each its own), or
    split with IN R reversed."""

    def __init__(self, rms, split=True, seed=11, reversed_r=False, open_r=False):
        self.rms, self.split, self.seed, self.rev, self.open = rms, split, seed, reversed_r, open_r

    def volts(self, ch, fs, t0, n):
        k = int(round(t0 * fs))
        v = np.random.default_rng([self.seed, k, 0 if self.split or ch == "L" else 1]).normal(0.0, self.rms, n)
        if self.open and ch == "R":
            return np.zeros(n)                       # IN R open: nothing of the device on it
        return -v if self.rev and ch == "R" else v


def _ctl(tmp_path, wiring=SPLIT, source=None, seed=5, **kw):
    def fake():
        f = FakeAnalyzer(wiring=wiring, seed=seed, **kw)
        f.source = source
        return f
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=fake)
    c.new_project("X-corr")
    c.patch_settings(QUICK)
    c.connect()
    return c


def _run(c, m="noise", answer=True):
    """A run, continuing (or cancelling) the splitter's stop where it comes: (the job, the prompts it stopped at)."""
    if not c.hookup_info()["confirmed"]:
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test bench")
    job = c.run(m)
    asked = []
    for _ in range(10):
        j = c.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            break
        asked.append(j.get("prompt") or {})
        if answer:
            c.continue_job(job["id"], by="test bench")
        else:
            c.cancel_job(job["id"])
    return j, asked


def _results(c, avg=8, **noise):
    c.patch_settings({"noise": dict({"avg": avg, "avgType": X.NAME}, **noise)})
    j, asked = _run(c)
    assert j["state"] == "done", j
    return c.results("noise"), asked


def _ordinary(r):
    r = dict(r)
    for k in ("xcorr", "summary", "checks"):
        r.pop(k, None)
    sp = dict((r.get("graph") or {}).get("spectrum") or {})
    for k in ("Xmx", "Xmn", "Xav", "Xres"):
        sp.pop(k, None)
    r["graph"] = dict(r.get("graph") or {}, spectrum=sp)
    return r


def test_the_run_stops_once_for_the_splitter_and_is_stamped_only_when_continued(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-6))
    try:
        key = c.hookup_info()["key"]
        c.patch_settings({"noise": {"avg": 4, "avgType": X.NAME}})
        assert c.hookup_info()["key"] == key and "|split" not in key        # the project's hookup is untouched
        got, asked = _results(c, 4)
        assert len(asked) == 1 and asked[0].get("step") == "splitter"
        assert asked[0]["steps"] == list(E.XCORR_STEPS) and asked[0]["text"]
        stamp = got["results"]["xcorr"]["splitter"]
        assert stamp["by"].startswith("test bench") and stamp["at"]
        # cancelled: nothing is read
        j, _ = _run(c, answer=False)
        assert j["state"] in ("cancelled", "failed") and c.results("noise")["runId"] == got["runId"]
    finally:
        c.shutdown()


def test_the_ordinary_figures_are_those_of_the_same_blocks_with_power(tmp_path):
    c = _ctl(tmp_path, source=Noise(1e-6))
    try:
        got, _ = _results(c)
        x = got["results"]
        assert x["xcorr"]["shown"] and set(x["xcorr"]["figures"]) == {"noise", "snr", "density"}
        c.patch_settings({"noise": {"avgType": "Power"}})
        p = c.run_results(got["runId"], "now")["results"]
        assert "xcorr" not in p and _ordinary(x) == _ordinary(p)
    finally:
        c.shutdown()


def test_each_figure_is_the_ordinary_ones_counterpart_when_everything_is_shared(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-5))                # far over the inputs' own noise: all of it shared
    try:
        c.patch_settings({"noise": {"extGain": 20.0}})
        got, _ = _results(c, 16)
        x, L = got["results"]["xcorr"], got["results"]["channels"]["L"]
        f = x["figures"]
        assert x["check"]["outcome"] == "agrees" and f["noise"]["bound"] is None
        assert abs(f["noise"]["value"] - L["rms"]) <= f["noise"]["sigma"] + 0.15
        assert abs(f["snr"]["value"] - L["snr"]) <= f["noise"]["sigma"] + 0.15
        d, dd = f["density"], L["density"]
        assert abs(20 * math.log10(d["value"] / dd["at"]["1000"])) <= d["sigma"] + 0.5
        # the referral: the input-referred density, 20 dB down, as the ordinary one
        assert d["input"] == pytest.approx(d["value"] / 10, rel=1e-3) and dd["input"]["1000"] == pytest.approx(dd["at"]["1000"] / 10, rel=1e-2)
        cards = {g["id"]: g for g in got["present"]["figures"]}
        ordinary = next(iter(cards["noise"]["per"].values()))
        crossed = cards["xnoise"]["per"]["L×R"]
        assert abs(crossed["value"] - ordinary["value"]) <= f["noise"]["sigma"] + 0.15        # both referred by the gain
        assert crossed["alt"].startswith("± ") and crossed["alt"] != "± 0.0 dB"            # a small sigma to two places
        from app import runpage as RP
        rec = c.run_record(got["runId"])
        assert "both inputs on one output, by a splitter" in RP.Page("noise", dict(rec, results=got["results"]), got["present"]).run_line()
    finally:
        c.shutdown()


def test_a_quiet_device_gives_bounds_that_hold_resting_on_the_splitter(tmp_path):
    held, seeds = 0, range(8)
    for sd in seeds:
        c = _ctl(tmp_path / str(sd), source=Noise(3e-8, seed=sd), seed=sd)
        try:
            got, _ = _results(c)
            x = got["results"]["xcorr"]
            assert x["check"]["outcome"] == "nothing to go by" and x["restsOnHookup"] and x["shown"]
            fg = x["figures"]["noise"]
            assert fg["bound"] == "<" and x["figures"]["snr"]["bound"] == ">"
            if sd == 0:
                card = next(f for f in got["present"]["figures"] if f["id"] == "xnoise")
                assert "rests on the splitter" in card["note"] and card["per"]["L×R"]["text"].startswith("<")
                assert "rest on the splitter acknowledged" in c.run_csv(got["runId"], analysis="measured")
                assert "cross-correlated <" in got["results"]["summary"]
            held += fg["value"] >= 20 * math.log10(3e-8 * math.sqrt(19980 / 24000))
        finally:
            c.shutdown()
    assert held == len(seeds)


@pytest.mark.parametrize("case,reason", [("one input open", "levels differ"), ("one input reversed", "reversed")])
def test_the_signal_contradicts_an_open_or_reversed_input(tmp_path, case, reason):
    c = _ctl(tmp_path, source=Noise(3e-5, open_r=case == "one input open", reversed_r=case == "one input reversed"))
    try:
        got, _ = _results(c)
        x = got["results"]["xcorr"]
        assert x["check"]["outcome"] == "contradicts" and x["check"]["reason"] == reason and not x["shown"]
        card = next(f for f in got["present"]["figures"] if f["id"] == "xnoise")
        assert card["per"]["L×R"]["standing"] == "withheld"
        # the card's own few words are this reason, never another kind of run's
        assert card["said"]["reason"] == {"levels differ": "the inputs' levels differ", "reversed": "one input is reversed"}[reason]
        assert all("stream" not in str((f.get("said") or {}).get("reason")) for f in got["present"]["figures"])
        assert "withheld" in c.run_csv(got["runId"], analysis="measured")
    finally:
        c.shutdown()


def test_two_channels_under_the_inputs_noise_have_nothing_to_go_by(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-7, split=False))
    try:
        got, _ = _results(c)
        assert got["results"]["xcorr"]["check"]["outcome"] == "nothing to go by"
    finally:
        c.shutdown()


def test_withheld_where_an_input_overloaded_or_too_few_bins_and_averages(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-5))
    try:
        got, _ = _results(c, 2, fft=1024, band="Custom", lo=960.0, hi=1000.0)     # one bin, two averages
        f = got["results"]["xcorr"]["figures"]
        assert f["noise"]["value"] is None and "too few" in f["noise"]["withheld"]
        card = next(g for g in got["present"]["figures"] if g["id"] == "xnoise")
        assert card["said"]["reason"] == "too few bins and averages", card["said"]
    finally:
        c.shutdown()
    c = _ctl(tmp_path / "b", source=Noise(3.0))                                 # clips the 0 dBV range
    try:
        got, _ = _results(c, 4)
        assert got["results"]["overloaded"]
        f = got["results"]["xcorr"]["figures"]
        assert f["noise"]["value"] is None and "overloaded" in f["noise"]["withheld"]
        assert next(g for g in got["present"]["figures"] if g["id"] == "xnoise")["said"]["reason"] == "an input overloaded"
    finally:
        c.shutdown()


def test_the_csv_the_comparison_and_a_limit_carry_the_figures(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-8))
    try:
        c.patch_settings({"noise": {"avg": 4}})
        j, _ = _run(c)
        plain = c.results("noise")["runId"]
        got, _ = _results(c, 4)
        crossed = got["runId"]
        got2, _ = _results(c, 4)
        fg = got["results"]["xcorr"]["figures"]["noise"]
        assert fg["bound"] == "<"
        csv = c.run_csv(crossed, analysis="measured")
        # the card's line and the readings' row, each with its bound
        assert any(l.startswith('"Noise, unweighted, RMS (cross-correlated)",<') for l in csv.splitlines())
        assert any(l.startswith("reading,") and fg["name"] in l and "< " in l for l in csv.splitlines())
        assert any(l.startswith("SNR re 0.0 dBV (cross-correlated),>") for l in csv.splitlines())
        t = c.compare("noise", [plain, crossed], analysis="measured")
        assert f"{crossed} has cross-correlated figures, {plain} not" in t["analysisWords"]
        two = c.compare("noise", [crossed, got2["runId"]], analysis="measured")
        row = next(r for r in two["rows"] if r["reading"] == fg["name"])
        assert row["deltaL"] is None                                       # two bounds: no change made
        # a limit over a bound: not judged, never a fail
        c.edit_limit_rule({"rule": {"meas": "noise", "reading": fg["name"], "channel": "LR", "min": None, "max": fg["value"] - 10.0, "margin": 0.0}})
        # (0.44.0: the run on show keeps its saved verdict, which has no such rule; today's limits grade it on request)
        assert not [x for x in (c.results("noise")["verdict"] or {}).get("more") or [] if x.get("reading") == fg["name"]]
        c.patch_settings({"limits": {"on": True}})       # (a verdict in force: limits on, as a grade is shown)
        got = c.set_analysis("noise", "as measured", regrade=True, run=c.current["noise"])
        # (0.52.0: a "<" bound above an "at most" limit is not judged, and with nothing failed the run is not judged as a
        # whole, the cause named: it read PASS on its own limit with this rule "not read" before)
        assert got["verdict"] is None and got["gradedAgainst"] == "today"
        assert set(got["ungraded"]) == {"L", "R"} and all(fg["name"] in w and "is only known to be under" in w
                                                         for w in got["ungraded"].values()), got["ungraded"]
    finally:
        c.shutdown()


def test_a_saved_run_without_the_stamp_withholds_them_when_recalculated(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-6))
    try:
        c.patch_settings({"noise": {"avg": 4}})
        _run(c)
        rid = c.results("noise")["runId"]
        c.patch_settings({"noise": {"avgType": X.NAME}})
        x = c.run_results(rid, "now")["results"]["xcorr"]
        assert not x["shown"] and "splitter" in x["withheld"]
        from app import xcorr_cards as XK
        cards = XK.figures(c.run_results(rid, "now")["results"], {}, {})
        assert cards and all(f["short"] == "no splitter at its start" for f in cards), cards
    finally:
        c.shutdown()


def test_a_sequence_asks_for_the_splitter_out_before_its_next_ordinary_step(tmp_path):
    """Two cross-correlated steps stop once for the splitter; the ordinary step after them stops for it to be taken
    out; a cross-correlated step after that stops for it again."""
    c = _ctl(tmp_path, source=Noise(1e-6))
    try:
        cross = {"noise": {"avg": 4, "avgType": X.NAME}}
        rid = c.save_recipe({"name": "Cross-correlated, then ordinary", "steps": [
            {"meas": "noise", "name": "Noise, cross-correlated", "settings": cross},
            {"meas": "noise", "name": "Noise, cross-correlated again", "settings": cross},
            {"meas": "noise", "name": "Noise, ordinary", "settings": {"noise": {"avg": 4, "avgType": "Power"}}},
            {"meas": "noise", "name": "Noise, cross-correlated once more", "settings": cross}]}, None, "replace")["id"]
        if not c.hookup_info()["confirmed"]:
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test bench")
        job = c.run_recipe(rid, show=False, every=False)
        asked = []
        for _ in range(12):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            p = j.get("prompt") or {}
            asked.append((p.get("step"), p.get("restore"), p.get("recipeStep")))
            if p.get("step") == "restore":
                assert p["steps"] == E.XCORR_BACK["steps"] and "splitter" in p["text"], p
            c.continue_job(job["id"], by="test bench")
        assert j["state"] == "done", (asked, j.get("error"))
        assert [a[:2] for a in asked] == [("splitter", None), ("restore", "splitter"), ("splitter", None)], asked
        assert asked[1][2] == 2                                     # asked before the third step, the ordinary one
        assert c.results("noise")["results"]["xcorr"]["splitter"]   # the last step's run, stamped by its own stop
    finally:
        c.shutdown()


def test_the_snr_beside_another_meter_says_its_noise_is_the_rms_one(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-6))
    try:
        got, _ = _results(c, 8, detector="Average")
        assert got["results"]["detector"] == "Average"
        assert got["results"]["xcorr"]["figures"]["snr"]["name"] == "SNR, RMS noise (cross-correlated)"
        card = next(f for f in got["present"]["figures"] if f["id"] == "xsnr")
        assert card["name"].endswith(", RMS noise (cross-correlated)"), card["name"]
        c.patch_settings({"noise": {"detector": "RMS"}})
        got, _ = _results(c, 8)
        assert got["results"]["xcorr"]["figures"]["snr"]["name"] == "SNR (cross-correlated)"
        name = next(f for f in got["present"]["figures"] if f["id"] == "xsnr")["name"]
        assert name.startswith("SNR") and name.endswith(" (cross-correlated)") and "RMS noise" not in name, name
    finally:
        c.shutdown()


def test_a_sequence_step_stops_for_the_splitter(tmp_path):
    c = _ctl(tmp_path, source=Noise(1e-6))
    try:
        rid = c.save_recipe({"name": "Cross-correlated noise", "steps": [
            {"meas": "noise", "name": "Noise, cross-correlated", "settings": {"noise": {"avg": 4, "avgType": X.NAME}}}]},
            None, "replace")["id"]
        if not c.hookup_info()["confirmed"]:
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test bench")
        job = c.run_recipe(rid, show=False, every=False)
        steps = []
        for _ in range(10):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            steps.append((j.get("prompt") or {}).get("step"))
            c.continue_job(job["id"], by="test bench")
        assert "splitter" in steps and j["state"] == "done", (steps, j.get("error"))
        assert c.results("noise")["results"]["xcorr"]["splitter"]
        # the sequence's summary carries the run's summary line, the added figure in it
        import json
        assert "cross-correlated" in json.dumps(c.recipe_runs()[-1], ensure_ascii=False)
    finally:
        c.shutdown()


def test_level_and_distortion_and_a_converter_project_refuse_the_choice():
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"thd": {"avg": 4, "avgType": X.NAME}})
    s = ST.validate_patch(ST.defaults(), {"dac": {"source": next(iter(ST.DAC_DIGITAL))}})
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"noise": {"avg": 4, "avgType": X.NAME}})
    assert "DAC" in str(e.value)


def test_live_mode_shows_the_ordinary_average_and_one_line():
    s = ST.validate_patch(ST.defaults(), {"noise": {"avg": 4, "avgType": X.NAME, "fft": 4096}})
    blocks = np.random.default_rng(1).normal(0, 1e-5, (4, 4096))
    raw = E.Raw("noise", 48000, {"L": blocks, "R": blocks}, {"live": True, "input_range": 0, "overloaded": False})
    r = E.ANALYSE["noise"](raw, s)
    assert r["xcorr"] == {"live": True, "words": E.XCORR_LIVE_WORDS} and any(k.get("id") == "xcorr.live" for k in r["checks"])
    s2 = ST.validate_patch(s, {"noise": {"avgType": "Power"}})
    p = E.ANALYSE["noise"](raw, s2)
    assert _ordinary(r) == _ordinary(p)
