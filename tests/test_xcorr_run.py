"""Cross-correlation through the controller, on the simulated analyzer: an ordinary run of both inputs with the
cross-correlated figures added. The ordinary figures are those of the same blocks with Power; the added ones are
real-part sums with their sigma, measured or bounds; the splitter hookup is asked for on every route and is what the
figures rest on, the signal agreeing, contradicting or having nothing to go by; the CSV, the comparison and a limit
carry the bound; a recalculation of a run made without the splitter withholds them; a converter project refuses the
choice."""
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
QUICK = {"analyzer": {"settle": 0.1}, "path": {"chan": "Left"},
         "thd": {"fft": 16384, "level": -6.0, "range": 6, "xtalk": "Off"}, "noise": {"fft": 16384, "range": 0}}


class Noise:
    """A device's noise of RMS `rms` volts: one output split (the same on both inputs) or two channels (each its own);
    plus a tone common to both where given (volts RMS, Hz)."""

    def __init__(self, rms, split=True, seed=11, tone=None):
        self.rms, self.split, self.seed, self.tone = rms, split, seed, tone

    def volts(self, ch, fs, t0, n):
        k = int(round(t0 * fs))
        v = np.random.default_rng([self.seed, k, 0 if self.split or ch == "L" else 1]).normal(0.0, self.rms, n)
        if self.tone:
            t = (k + np.arange(n)) / fs
            v = v + self.tone[0] * math.sqrt(2) * np.sin(2 * np.pi * self.tone[1] * t)
        return v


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


def _confirm(c):
    if not c.hookup_info()["confirmed"]:
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test bench")


def _run(c, m):
    _confirm(c)
    j = c.wait_job(c.run(m)["id"], 120)
    assert j["state"] == "done", j
    return c.results(m)


def _ordinary(r):
    """A result less what cross-correlation adds."""
    r = dict(r)
    for k in ("xcorr", "summary", "checks"):
        r.pop(k, None)
    sp = dict((r.get("graph") or {}).get("spectrum") or {})
    for k in ("Xmx", "Xmn", "Xav", "Xres"):
        sp.pop(k, None)
    r["graph"] = dict(r.get("graph") or {}, spectrum=sp)
    return r


@pytest.mark.parametrize("m", ["thd", "noise"])
def test_the_ordinary_figures_are_those_of_the_same_blocks_with_power(tmp_path, m):
    c = _ctl(tmp_path, source=Noise(1e-6) if m == "noise" else None, distortion=(1e-4, 3e-4))
    try:
        c.patch_settings({m: {"avg": 8, "avgType": X.NAME}})
        got = _run(c, m)
        x = got["results"]
        assert x["xcorr"]["shown"] and set(x["xcorr"]["figures"])
        c.patch_settings({m: {"avgType": "Power"}})
        p = c.run_results(got["runId"], "now")["results"]
        assert "xcorr" not in p
        assert _ordinary(x) == _ordinary(p)
        # the page: every ordinary figure as with Power, each added one beside the one it is read like
        ids = [f["id"] for f in got["present"]["figures"]]
        assert ids.index("xsnr") == ids.index("snr") + 1 and all(list(f["per"]) != ["L×R"] for f in got["present"]["figures"] if not f["id"].startswith("x"))
    finally:
        c.shutdown()


def test_noise_and_hum_asks_for_the_splitter_and_an_ordinary_run_after_it_for_the_ordinary_hookup(tmp_path):
    c = _ctl(tmp_path, source=Noise(1e-6))
    try:
        c.patch_settings({"session": {"dut": "device"}})
        _confirm(c)
        plain = c.hookup_info()["key"]
        c.patch_settings({"noise": {"avg": 4, "avgType": X.NAME}})
        assert not c.hookup_info()["confirmed"] and c.hookup_info()["key"].endswith("|split L|demo")
        with pytest.raises(ApiError) as e:
            c.run("noise")
        assert e.value.code == "hookup_not_confirmed" and "splitter" in str(e.value.message)
        _run(c, "noise")
        c.patch_settings({"noise": {"avgType": "Power"}})
        assert c.hookup_info()["key"] == plain
    finally:
        c.shutdown()


def test_a_quiet_device_gives_bounds_that_hold_resting_on_the_hookup(tmp_path):
    held = 0
    seeds = range(8)
    for sd in seeds:
        c = _ctl(tmp_path / str(sd), source=Noise(3e-8, seed=sd), seed=sd)
        try:
            c.patch_settings({"noise": {"avg": 8, "avgType": X.NAME}})
            r = _run(c, "noise")["results"]
            x = r["xcorr"]
            assert x["check"]["outcome"] == "nothing to go by" and x["restsOnHookup"] and x["shown"]
            fg = x["figures"]["noise"]
            assert fg["bound"] == "<"
            if sd == 0:                                  # the card's short mark; the sentence in the readings row
                card = next(f for f in c.results("noise")["present"]["figures"] if f["id"] == "xnoise")
                assert "rests on the splitter hookup" in card["note"]
                assert "rest on the splitter hookup confirmed" in c.run_csv(c.results("noise")["runId"], analysis="measured")
            truth = 20 * math.log10(3e-8 * math.sqrt(19980 / 24000))      # the device's noise in 20 Hz to 20 kHz
            held += fg["value"] >= truth
        finally:
            c.shutdown()
    assert held == len(seeds)


def test_a_device_over_the_inputs_noise_is_measured_and_covers_the_truth(tmp_path):
    c = _ctl(tmp_path, source=Noise(3e-6))
    try:
        c.patch_settings({"noise": {"avg": 16, "avgType": X.NAME}})
        r = _run(c, "noise")["results"]
        x = r["xcorr"]
        assert x["check"]["outcome"] == "agrees"
        fg = x["figures"]["noise"]
        assert fg["bound"] is None and fg["sigma"] > 0
        truth = 10 * math.log10((3e-6) ** 2 * (19980 / 24000))
        assert abs(fg["value"] - truth) <= X.K_SIGMA * fg["sigma"] + 0.1
    finally:
        c.shutdown()


def test_two_signals_contradict_where_they_stand_clear_and_have_nothing_to_go_by_where_none_can(tmp_path):
    c = _ctl(tmp_path, wiring={"IN L": "OUT L±", "IN R": "OUT R±"})           # the generator plays the left channel only
    try:
        c.patch_settings({"thd": {"avg": 4, "avgType": X.NAME}})
        got = _run(c, "thd")
        x = got["results"]["xcorr"]
        assert x["check"]["outcome"] == "contradicts" and not x["shown"] and x["withheld"]
        cards = {f["id"]: f for f in got["present"]["figures"]}
        assert cards["xthdn"]["per"]["L×R"]["standing"] == "withheld"
        assert cards["thdn"]["per"]                                       # the ordinary figures stand
    finally:
        c.shutdown()
    c = _ctl(tmp_path / "b", source=Noise(3e-7, split=False))              # two channels each under the inputs' noise
    try:
        c.patch_settings({"noise": {"avg": 8, "avgType": X.NAME}})
        x = _run(c, "noise")["results"]["xcorr"]
        assert x["check"]["outcome"] == "nothing to go by" and x["restsOnHookup"]
    finally:
        c.shutdown()


@pytest.mark.parametrize("case", ["round off", "outside tone"])
def test_an_off_bin_or_outside_tone_agrees(tmp_path, case):
    src = Noise(1e-7, tone=(0.3, 1003.7)) if case == "outside tone" else None
    c = _ctl(tmp_path, source=src)
    try:
        c.patch_settings({"thd": {"avg": 8, "avgType": X.NAME, **({"wave": "Off: listen only"} if src else {"round": "Off"})}})
        x = _run(c, "thd")["results"]["xcorr"]
        assert x["check"]["how"] == "tone" and x["check"]["outcome"] == "agrees", x["check"]
    finally:
        c.shutdown()


@pytest.mark.parametrize("wiring", [{"IN L": "OUT L±", "IN R": None}], ids=["one input open"])
def test_one_input_open_contradicts(tmp_path, wiring):
    c = _ctl(tmp_path, wiring=wiring)
    try:
        c.patch_settings({"thd": {"avg": 4, "avgType": X.NAME}})
        x = _run(c, "thd")["results"]["xcorr"]
        assert x["check"]["outcome"] == "contradicts"
    finally:
        c.shutdown()


def test_the_csv_the_comparison_and_a_limit_carry_the_bound(tmp_path):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"thd": {"avg": 4}})
        plain = _run(c, "thd")["runId"]
        c.patch_settings({"thd": {"avgType": X.NAME}})
        got = _run(c, "thd")
        crossed = got["runId"]
        fg = got["results"]["xcorr"]["figures"]["noise"]
        assert fg["bound"] == "<"                                        # the simulated loopback adds no noise of its own
        csv = c.run_csv(crossed, analysis="measured")
        line = next(l for l in csv.splitlines() if l.startswith("Noise, at the analyzer's inputs (cross-correlated)") or "(cross-correlated)" in l and "Noise" in l)
        assert "<" in line
        snr = next(l for l in csv.splitlines() if l.startswith("SNR (cross-correlated)"))
        assert ">" in snr
        t = c.compare("thd", [plain, crossed], analysis="measured")
        assert f"{crossed} has cross-correlated figures, {plain} not" in t["analysisWords"]
        # a limit over a bound: never a fail, not read
        name = fg["name"]
        c.edit_limit_rule({"rule": {"meas": "thd", "reading": name, "channel": "LR", "min": None, "max": fg["value"] - 10.0, "margin": 0.0}})
        v = c.results("thd")["verdict"]
        more = [x for x in (v or {}).get("more") or [] if x.get("reading") == name]
        assert more and more[0]["state"] == "not read"
    finally:
        c.shutdown()


def test_a_saved_run_made_without_the_splitter_withholds_them_when_recalculated(tmp_path):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"thd": {"avg": 4}})
        rid = _run(c, "thd")["runId"]
        c.patch_settings({"thd": {"avgType": X.NAME}})
        x = c.run_results(rid, "now")["results"]["xcorr"]
        assert not x["shown"] and "splitter" in x["withheld"]
    finally:
        c.shutdown()


def test_a_sequence_step_with_it_asks_for_the_splitter(tmp_path):
    c = _ctl(tmp_path, source=Noise(1e-6))
    try:
        _confirm(c)
        rid = c.save_recipe({"name": "Cross-correlated noise", "steps": [
            {"meas": "noise", "name": "Noise, cross-correlated", "settings": {"noise": {"avg": 4, "avgType": X.NAME}}}]},
            None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every=False)
        asked = []
        for _ in range(10):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            asked.append(" ".join(str(v) for v in (j.get("prompt") or {}).values()))
            if (j.get("prompt") or {}).get("step") == "hookup" or "splitter" in asked[-1]:
                _confirm(c)
            c.continue_job(job["id"], by="test bench")
        assert any("splitter" in a for a in asked), asked
        assert j["state"] == "done", j.get("error")
    finally:
        c.shutdown()


def test_a_converter_project_refuses_the_choice():
    s = ST.defaults()
    s = ST.validate_patch(s, {"dac": {"source": next(iter(ST.DAC_DIGITAL))}})
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"noise": {"avg": 4, "avgType": X.NAME}})
    assert "DAC" in str(e.value)


def test_live_mode_says_it_is_read_when_the_run_is_made():
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left"}, "noise": {"avg": 4, "avgType": X.NAME, "fft": 4096}})
    rng = np.random.default_rng(1)
    blocks = rng.normal(0, 1e-5, (4, 4096))
    raw = E.Raw("noise", 48000, {"L": blocks, "R": blocks}, {"live": True, "input_range": 0, "overloaded": False, "xcorrSplit": "L"})
    r = E.ANALYSE["noise"](raw, s)
    assert r["xcorr"] == {"live": True, "words": E.XCORR_LIVE_WORDS} and any(k.get("id") == "xcorr.live" for k in r["checks"])


def test_a_figure_read_through_another_window_is_cross_correlated_through_that_one(tmp_path):
    c = _ctl(tmp_path)
    try:
        c.patch_settings({"thd": {"avg": 4, "avgType": X.NAME, "win": "Kaiser 5"}})     # leaks: THD+N read through Hann
        r = _run(c, "thd")["results"]
        assert r["channels"]["L"]["noiseWindow"] == "Hann" and r["xcorr"]["window"] == "hann"
        assert r["xcorr"]["figures"]["thdn"]["value"] is not None
    finally:
        c.shutdown()
