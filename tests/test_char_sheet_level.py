"""The Characterise sheet asks the person how loud the run may play (0.54.0): no level is chosen when it opens and Start
waits for one; each level's ticks and key are the characterisation's own hookup at that level, and clear when it changes;
each level says, for the wiring chosen, up to what DAC output voltage THD+N and harmonics are judged, worked out from the
procedure's own points; the choice is off where nothing ticked plays above 0 dBV, with 0 dBV's confirmation; a script
that names no level still plays to 0 dBV; and no tone above 0 dBV plays before the cabling has been checked in that run.

Demo mode only: a simulated analyzer (unpaced); nothing is played to the computer's audio devices."""
import json
import math
import re
import time

import numpy as np
import pytest

import char_golden as G
import dac.native as N
from app import characterise as CH
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from dac import capture as C
from qa403 import protocol as P
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from conftest import quick_settle
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

LEVELS = (0.0, 10.0, 16.5)
WIRINGS = ("unbalanced", "balanced")


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    quick_settle(c)
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _sheet(c):
    return json.loads(json.dumps(c.characterisation()))["sheet"]


def _hook(c, level):
    return next(x for x in _sheet(c)["levels"] if x["dbv"] == level)["hookup"]


def _confirm(c, level):
    hk = _hook(c, level)
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


# -- the API: no level chosen, its own default unchanged ----------------------------------------------------------------

def test_the_api_says_no_level_is_chosen_and_keeps_its_own_default(ctl, monkeypatch):
    sheet = _sheet(ctl)
    assert sheet["level"] is None and sheet["defaultLevel"] == 0.0
    assert [x["dbv"] for x in sheet["levels"]] == list(LEVELS) and list(CH.SHEET_LEVELS_DBV) == list(LEVELS)
    assert [x["vrms"] for x in sheet["levels"]] == [pytest.approx(10 ** (v / 20), abs=1e-4) for v in LEVELS]
    armed = []
    arm = QA403.arm
    monkeypatch.setattr(QA403, "arm", lambda self, dbv=0.0, *a, **k: armed.append(float(dbv)) or arm(self, dbv, *a, **k))
    # a request that names no level plays to 0 dBV, on 0 dBV's confirmation ...
    j = _through(ctl, ctl.characterise(by="test", steps=["swap"], confirm=_confirm(ctl, 0.0)))
    assert j["state"] == "done" and armed and max(armed) == 0.0
    # ... and no other level's
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["swap"], confirm=_confirm(ctl, 10.0))
    assert e.value.code == "hookup_changed"


def _through(c, job, timeout=300.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        if j["state"] == "waiting":
            p = j["prompt"]
            kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
            try:
                c.continue_job(job["id"], by="test", prompt=p["n"], **kw)
            except ApiError:                                 # (answered already: the job is on its way)
                pass
        time.sleep(0.005)
    raise AssertionError(c.job_info(job["id"]))


# -- what each level covers -----------------------------------------------------------------------------------------------

CLIP_AT_NAME = 9.03         # the simulated unit's converter correction (dB) at which its lower input clips just at a range's name


def _record(wiring, level, over=None):
    """The procedure's own record at `level` on the fixed simulated unit, at 48 kHz; `over`: the unit made to clip this far
    over each range's name (dB), in place of the simulated unit's own 0.57."""
    fake = FakeAnalyzer(realtime=False, distortion=G.DISTORTION, seed=G.SEED, **({} if over is None else {"adc_db": CLIP_AT_NAME + over}))

    def make(r):
        qa = QA403(fake, sample_rate=r, settle_s=0.0, relock_s=0.0)
        qa.connect()
        qa.input_wiring = wiring
        return qa
    qa = make(48000)
    qa.arm(level, output=wiring, channels="LR")
    ctx = G._Ctx(qa, fake, make, wiring)
    try:
        return CH.run(ctx, steps=["loopback"], rates=[48000])
    finally:
        ctx.qa.close()


@pytest.mark.parametrize("wiring", WIRINGS)
@pytest.mark.parametrize("level", LEVELS)
def test_what_a_level_covers_is_what_the_procedures_record_judges(wiring, level):
    out = _record(wiring, level)
    got = CH.level_covers(wiring, level)
    ch = C.Characterisation.from_json(out)

    def judged(tone, c):
        rng = C.lowest_range(tone)
        lbs = [ch.loopback(rng, rng - tone, h, c, f) for f, hs in ((997.0, CH.HARMONICS), (20.0, (2,))) for h in hs]
        return all(lb is not None and not lb["heldNearerTop"] for lb in lbs)
    to = got["judgedToDbv"]
    for c in "LR":
        assert all(judged(t / 10.0, c) for t in range(-200, int(round(to * 10)) + 1)), (wiring, level)
        assert not judged(to + 0.1, c)
    assert got["judgedToV"] == pytest.approx(10 ** (to / 20), abs=1e-4)
    assert got["clipRanges"] == sorted(int(k) for k in out["clipDbv"])
    low = [a["what"] for a in out["aboveCeiling"] if a["step"] == "rangeSteps"]
    name = lambda r: f"{r:+d} dBV" if r else "0 dBV"          # noqa: E731
    assert [f"{name(lo)} to {name(hi)}" for lo, hi in got["quieterSteps"]] == low


def test_the_sentences_per_wiring_and_level(ctl):
    said = {(w, x["dbv"]): x["covers"][w]["words"] for x in _sheet(ctl)["levels"] for w in WIRINGS}
    # (one line for each level: the voltage and nothing more, the owner's word of 22 December 2026)
    assert said == {
        ("unbalanced", 0.0): "DAC outputs up to 0.94 V RMS.", ("unbalanced", 10.0): "DAC outputs up to 3.16 V RMS.",
        ("unbalanced", 16.5): "DAC outputs up to 3.16 V RMS.", ("balanced", 0.0): "DAC outputs up to 0.94 V RMS.",
        ("balanced", 10.0): "DAC outputs up to 3.16 V RMS.", ("balanced", 16.5): "DAC outputs up to 6.30 V RMS."}
    notes = ["Above the highest DAC output shown for a level, harmonics are shown as “not judged”, and THD+N is shown as “not judged” "
             "or “limited by the analyzer”.",
             "Harmonics of a tone below 1.58 mV RMS, such as a −90 dBFS tone from a DAC, are “not judged”, whichever level you "
             "choose on the sheet.",
             "The highest DAC outputs shown on the sheet assume equal levels on both channels. If one channel is louder, it sets "
             "the input range for both, and the quieter channel may be “not judged”."]
    assert _sheet(ctl)["levelNotes"] == {"unbalanced": notes, "balanced": notes}


def _not_judged(ch, level_to):
    """The tones, dBV, from -56 to a level's figure whose harmonics the record `ch` gives no figure to judge by, on the range a
    DAC run reads each on by that record: a loopback figure must have been measured at least as near the range's top."""
    missed = []
    for i in range(-56 * 50, int(round(level_to * 50)) + 1):
        tone = i / 50
        rng = C.lowest_range(tone, ch)
        lbs = [ch.loopback(rng, rng - tone, h, c, f) for c in "LR" for h, f in ((3, 997.0), (2, 20.0))]
        if any(lb is None or lb["heldNearerTop"] for lb in lbs):
            missed.append(tone)
    return missed


@pytest.mark.parametrize("over", (0.02, 0.2, 0.37, 0.578, 0.76, 1.4))
@pytest.mark.parametrize("wiring", WIRINGS)
@pytest.mark.parametrize("level", LEVELS)
def test_every_tone_under_a_levels_figure_is_judged_on_a_unit_that_clips_above_each_ranges_name(wiring, level, over):
    """The promise of the sheet, through the procedure's own record on a simulated unit that clips this far over its
    ranges' names (docs/protocol.md's corrections: 0.37 to 0.76 dB): its clip points as found, its points as read."""
    out = _record(wiring, level, over)
    ch, covers = C.Characterisation.from_json(out), CH.level_covers(wiring, level)
    assert sorted(ch.clip_dbv) == sorted(str(r) for r in covers["clipRanges"])
    assert all(v == pytest.approx(int(r) + over, abs=0.05) for r, v in ch.clip_dbv.items())
    assert _not_judged(ch, covers["judgedToDbv"]) == []
    # The cap of the choice (dac.capture.held_dbv) is in force where it gives a tone a figure, and nowhere else: never on
    # +18 dBV or above, where no clip point and no point so near the top is measured at any level ...
    assert all(int(r) <= 12 for r in ch.clip_dbv) and not any(ch.has_harmonics_at(r, 0.5) for r in (18, 24, 30, 36, 42))
    # ... nor on +12 dBV with unbalanced inputs, where a tone near the top is judged on neither range
    for r in map(int, ch.clip_dbv):
        capped = ch.has_harmonics_at(r, 0.5)
        assert capped is (r < 12 or wiring == "balanced")
        if over > 0.55:
            tone = r + over - 1.03                       # (over the name less half a decibel, a decibel under the clip point)
            up = C.RANGES_DBV[C.RANGES_DBV.index(r) + 1]
            assert C.lowest_range(tone, ch) == (up if capped else r)
            lb = ch.loopback(up, up - tone, 3, "L", 997.0)
            assert lb["heldNearerTop"] is not capped


@pytest.mark.parametrize("wiring", WIRINGS)
@pytest.mark.parametrize("level,over,bands", ((0.0, -0.02, [(-1.0, -0.5)]), (0.0, -0.3, [(-1.3, -0.5)]),
                                              (10.0, -0.02, []), (10.0, -0.2, []), (10.0, -0.6, [(-2.0, -1.6), (4.0, 4.4)])))
def test_what_happens_on_a_unit_that_clips_under_a_ranges_name(wiring, level, over, bands):
    """The limit of that promise, written down (no such unit is known). At 0 dBV the clip search's 0 dBV tone overloads the
    lowest range and its clip point is saved: a tone from a decibel under it to the level's figure is read on +6 dBV,
    where 0 dBV played no point near enough. At any level, more than half a decibel under the name overloads the nearest
    point, which is left out: a tone nearer the top than the next one, 2 dB under, is not judged. Nothing else is lost."""
    ch = C.Characterisation.from_json(_record(wiring, level, over))
    assert ch.clip_dbv["0"] == pytest.approx(over, abs=0.05)
    missed = _not_judged(ch, CH.level_covers(wiring, level)["judgedToDbv"])
    left = [x for x in missed if not any(lo - 0.06 < x < hi + 0.06 for lo, hi in bands)]
    assert left == []
    for lo, hi in bands:
        inside = [x for x in missed if lo - 0.06 < x < hi + 0.06]
        assert inside[0] == pytest.approx(lo, abs=0.06) and inside[-1] == pytest.approx(hi, abs=0.06)
        assert len(inside) == round((inside[-1] - inside[0]) * 50) + 1            # (all of it)


def test_the_covers_follow_the_procedures_points(monkeypatch):
    """Moved with the procedure, never a figure typed in: with the generator held cleaner the clean points stop lower."""
    monkeypatch.setattr(CH, "_COVERS", {})
    monkeypatch.setattr(CH, "GEN_UNDER_MIN_DB", 14.0)
    assert CH.level_covers("unbalanced", 16.5)["judgedToDbv"] == 4.0


# -- which parts play above 0 dBV, and the check of the cabling before them ------------------------------------------------

def _spy(monkeypatch):
    """What the simulated analyzer plays, block by block, taken from the converter codes it is handed (nothing of the
    program's own say about it), and every check of the cabling, in order: ("tone", dBV of a sine with the block's peak,
    across a pair of outputs where the bench is wired in pairs) and ("check", passed), with the prompts answered ("prompt", its step)."""
    seen = []
    process, check = FakeAnalyzer._process, CH._cabling_check

    def played(self, out, *a, **k):
        rng = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
        left, right = P.deinterleave_out(out)
        slot0, slot1 = self.cal.dac_db[rng]
        pk = max(float(np.max(np.abs(P.dac_to_volts(left, rng, slot1)))), float(np.max(np.abs(P.dac_to_volts(right, rng, slot0)))))
        if pk > 0:
            seen.append(("tone", 20 * math.log10(pk * (2.0 if any(str(x).endswith("±") for x in self.wiring.values()) else 1.0) / math.sqrt(2))))
        return process(self, out, *a, **k)

    def checked(job, swapped):
        found = check(job, swapped)
        seen.append(("check", not found))
        return found
    monkeypatch.setattr(FakeAnalyzer, "_process", played)
    monkeypatch.setattr(CH, "_cabling_check", checked)
    return seen


def _loud_only_after_a_check(seen):
    """No tone above 0 dBV unless the last check of the cabling passed, with no prompt that changes it since."""
    good = False
    for kind, v in seen:
        if kind == "check":
            good = v
        elif kind == "prompt" and not v.startswith("rate-wait"):       # (the settling time leaves the loopback as it is)
            good = False
        elif kind == "tone" and v > 0.02:
            assert good, (v, seen[:20])


CHOICES = [(["shorted", "loopback", "swap", "polarity"], "own"), (["loopback"], None), (["swap"], None), (["rate-wait"], None),
           (["loopback", "rate-wait"], None), (["rate-wait", "swap"], "own"), ([], "own"), (["loopback", "swap"], "other")]


@pytest.mark.parametrize("wiring", WIRINGS)
@pytest.mark.parametrize("steps,base", CHOICES, ids=lambda x: "+".join(x) or "none" if isinstance(x, list) else str(x))
def test_no_tone_above_0_dbv_plays_before_the_cabling_has_been_checked(ctl, monkeypatch, wiring, steps, base):
    """Each choice of parts at the loudest level, every tone of the run seen: the parts said to need no level play none
    above 0 dBV, and what plays above it plays only on a cabling checked in that run."""
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))
    # (the clock's own timing runs, its tone among those seen; only the seconds it counts are fewer)
    timed = []
    timing = Controller._time_relock
    monkeypatch.setattr(Controller, "_time_relock", lambda self, *a, **k: timed.append(1) or timing(self, *a, **k))
    for name, secs in (("RELOCK_POLL_S", 0.02), ("RELOCK_STEADY_S", 0.1), ("RELOCK_AWAY_S", 0.02)):
        monkeypatch.setattr(Controller, name, secs)
    seen = _spy(monkeypatch)
    pause = Controller._pause

    def paused(self, job, qa, w, text, info, *a, **k):
        seen.append(("prompt", str(info.get("step"))))
        return pause(self, job, qa, w, text, info, *a, **k)
    monkeypatch.setattr(Controller, "_pause", paused)
    baseline = None if base is None else wiring if base == "own" else [w for w in WIRINGS if w != wiring][0]
    j = _through(ctl, ctl.characterise(by="test", steps=steps, baseline=baseline, wiring=wiring, level=16.5,
                                       confirm=_confirm(ctl, 16.5)))
    assert j["state"] == "done", j
    tones = [v for k, v in seen if k == "tone"]
    assert tones
    _loud_only_after_a_check(seen)
    assert (max(tones) > 0.02) is ("loopback" in steps), max(tones)
    assert bool(timed) is ("rate-wait" in steps)
    if set(steps) & {"loopback", "swap", "rate-wait"}:
        assert ("check", True) in seen


@pytest.mark.parametrize("wiring", WIRINGS)
def test_a_cabling_put_right_after_a_returned_prompt_is_checked_again_before_it_plays_loud(ctl, monkeypatch, wiring):
    """The loopback connected crossed at first: the check fails, its prompt returns, and nothing above 0 dBV plays until
    the check made after the second answer has passed."""
    monkeypatch.setattr(CH, "CHAR_RATES", (48000,))
    seen = _spy(monkeypatch)
    step, legs = ("loopback", "") if wiring == "unbalanced" else ("loopback-balanced", "±")
    right = Controller._CHAR_DEMO_WIRING[step]
    asked = []

    class Bench(dict):                                       # the bench as the person leaves it: crossed the first time
        def __getitem__(self, k):
            if k == step:
                asked.append(k)
                seen.append(("prompt", k))
                return {"IN L": "OUT R" + legs, "IN R": "OUT L" + legs} if len(asked) == 1 else dict(right)
            return dict.__getitem__(self, k)
    monkeypatch.setattr(Controller, "_CHAR_DEMO_WIRING", Bench(Controller._CHAR_DEMO_WIRING))
    j = _through(ctl, ctl.characterise(by="test", steps=["loopback"], wiring=wiring, level=16.5, confirm=_confirm(ctl, 16.5)))
    assert j["state"] == "done" and len(asked) == 2, (j, asked)
    assert [v for k, v in seen if k == "check"] == [False, True]
    _loud_only_after_a_check(seen)
    assert max(v for k, v in seen if k == "tone") > 16.0


def test_a_check_that_cannot_be_made_fails_the_step_and_nothing_is_measured(monkeypatch):
    """The outputs held under the check's own tone (no level the sheet offers does that): the step fails and says so. It
    was passed over, and the loopback then went on unchecked."""
    fake = FakeAnalyzer(realtime=False, seed=G.SEED)
    qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    qa.arm(-12.0, output="unbalanced", channels="LR")
    seen = _spy(monkeypatch)
    ctx = G._Ctx(qa, fake, lambda r: qa, "unbalanced")
    ctx.set_rate = None
    with pytest.raises(Exception, match="The cabling could not be checked. The check plays −8.0 dBV, but the outputs are now limited to −12.0 dBV"):
        CH.run(ctx, steps=["loopback"])
    assert [k for k, _ in seen] == []
    qa.close()


# -- a DAC's run judged against the record, beside what the sheet says ---------------------------------------------------------

def _dac(monkeypatch, volts, noise_v):
    """The first simulated DAC with this full-scale output, its own noise this many volts."""
    from dac.sim import presets as PR
    (dev, _), rest = PR.DEMO_DACS[0], PR.DEMO_DACS[1:]
    monkeypatch.setattr(PR, "DEMO_DACS", ((dev, lambda: PR.SimulatedDac(
        name="Sharp-filter DAC", full_scale_v=volts, ppm=12.3, drift_ppm_per_s=0.002, wander_ppm=0.001, wander_hz=0.05, seed=11,
        filter="sharp", noise_v=noise_v)),) + rest)


def _standings(o, out):
    """Every reading's standing under its key and channel, wherever it sits in a run's results."""
    if isinstance(o, dict):
        st = o.get("standing")
        if "key" in o and isinstance(st, dict):
            out[(o["key"], o.get("channel"))] = st["word"]
        for v in o.values():
            _standings(v, out)
    elif isinstance(o, list):
        for v in o:
            _standings(v, out)
    return out


QUIET, NOISY = 2e-6, 2e-4
# the loudest tone (t0, −0.5 dBFS) half a decibel over the level's limit and the next (t1, 1 dB under it) as far under, for
# each limit there is; then a loudest tone just above a change of input range (BAND: under the range's name less half a
# decibel no more, and still a decibel under the clip point measured on the simulated unit), the ordinary 2 V DAC's
# −0.5 dBFS tone among them, 5.52 dBV
EDGE = lambda dbv: 10 ** ((dbv + 1.0) / 20)          # noqa: E731
BAND = lambda rng: EDGE(rng - 0.96)                  # noqa: E731
RUNS = [("unbalanced", 0.0, EDGE(-0.5), NOISY), ("unbalanced", 10.0, EDGE(10.0), QUIET), ("unbalanced", 16.5, EDGE(10.0), NOISY),
        ("balanced", 0.0, EDGE(-0.5), QUIET), ("balanced", 10.0, EDGE(10.0), NOISY), ("balanced", 16.5, EDGE(16.0), QUIET),
        ("unbalanced", 10.0, 2.0, QUIET), ("balanced", 10.0, 2.0, NOISY), ("unbalanced", 16.5, BAND(0), QUIET),
        ("balanced", 10.0, BAND(0), QUIET), ("balanced", 16.5, BAND(12), QUIET)]


@pytest.mark.parametrize("wiring,level,volts,noise", RUNS, ids=lambda x: f"{x:g}" if isinstance(x, float) else x)
def test_a_dac_run_is_judged_as_the_sheet_says(monkeypatch, wiring, level, volts, noise):
    """A simulated DAC's Level & distortion, end to end, against the record a characterisation at this level saves: at each
    tone level its harmonics are judged exactly where level_covers and the sheet's notes say they are, just above a change
    of input range included."""
    arm = QA403.arm
    with monkeypatch.context() as m:
        m.setattr(QA403, "arm", lambda self, dbv=0.0, *a, **k: arm(self, min(dbv, level), *a, **k))
        rec, firmware = G.record(G.RATE, wiring, check=True)
    covers = CH.level_covers(wiring, level)
    assert rec["ceilingDbv"] == level and covers["clipRanges"] == sorted(int(k) for k in rec["clipDbv"])
    _dac(monkeypatch, volts, noise)
    res = G.dac_result(rec, firmware, "thd", wiring, dac_rate=48000)["results"]
    tones = {k: v["channels"]["L"]["toneDbv"] for k, v in res["dac"]["record"]["twoRanges"].items()}
    assert {"t0", "t1", "t20", "t60", "t90"} <= set(tones)
    ranges = {k: v["range"] for k, v in res["dac"]["record"]["twoRanges"].items()}
    got, band, seen = _standings(res, {}), {}, set()
    for tone, dbv in tones.items():
        # just above a change of input range: past the last point under a range's top, and a decibel under the clip point
        # measured there. Such a tone is read on the next range up (0.55.0; before, on that range, and not judged)
        band[tone] = [r for r, clip in ((int(k), float(v)) for k, v in rec["clipDbv"].items()) if r - 0.5 < dbv <= clip - 1.0]
        assert ranges[tone] == min(r for r in (0, 6, 12, 18, 24) if dbv <= r - 0.5), (tone, dbv)
        judged = -56.0 <= dbv <= covers["judgedToDbv"]
        for c in "LR":
            words = {got[(f"k1H{h}:{tone}", c)] for h in range(2, 11)}
            assert ("not judged" not in words) if judged else (words == {"not judged"}), (tone, dbv, words, judged)
            seen.add((tone, judged))
            if dbv > covers["judgedToDbv"]:
                # what a louder tone shows instead: "not judged", or "limited by the analyzer" near its own noise
                assert got[(f"k1Thdn:{tone}", c)] == ("not judged" if noise == NOISY else "limited by the analyzer"), tone
    if tones["t0"] < covers["judgedToDbv"]:
        assert [k for k in band if band[k]] == ["t0"] and ("t0", True) in seen and ranges["t0"] == band["t0"][0] + 6
        assert volts != 2.0 or 1.88 < 10 ** (tones["t0"] / 20) < 1.90
    else:
        assert not any(band.values()) and (("t1", True) in seen and ("t0", False) in seen), tones
        assert -0.6 < tones["t1"] - covers["judgedToDbv"] < -0.4 and 0.4 < tones["t0"] - covers["judgedToDbv"] < 0.6
    assert ("t90", False) in seen                                   # (a −90 dBFS step: under 1.58 mV with every one of these DACs)


def test_the_parts_that_need_a_level_are_those_that_play_above_0_dbv(ctl):
    sheet = _sheet(ctl)
    assert sheet["levelFor"] == ["unbalanced", "balanced"] and sheet["levelOff"] == "The ticked parts play nothing above 0 dBV."
    for w in WIRINGS:
        assert [CH.loudest_tone_dbv("loopback", w, lv) for lv in LEVELS] == list(LEVELS)
        assert CH.loudest_tone_dbv("swap", w) == -8.0 and CH.loudest_tone_dbv("rate-wait", w) == -2.0
        assert CH.loudest_tone_dbv("shorted", w) is None and CH.loudest_tone_dbv("polarity", w) is None
    assert Controller.RELOCK_TONE_DBV <= 0.0 and ST.CEILING_DBV == 0.0       # the clock's tone, the baseline's own ceiling
    words = {k: x["words"] for x in sheet["cablingCheck"] for k in x["for"]}
    assert words["unbalanced"] == words["balanced"] == (
        "Each time you connect cables for the DAC characterisation, they are first checked with a quiet tone (−8 dBV). Nothing "
        "plays above 0 dBV until the check has passed.")
    assert words["rate-wait"] == "Before the settling time is measured, the cabling is checked with a quiet tone (−8 dBV)."


# -- the window ----------------------------------------------------------------------------------------------------------------

WINDOW = """
  var C = %s, W = '%s', posts = []; QA.S.char = C;
  QA.post = function (p, b) {
    if (p === '/api/v1/analyzer/characterise/prepare') return Promise.resolve(JSON.parse(JSON.stringify(C)));
    posts.push([p, JSON.parse(JSON.stringify(b || {}))]); return Promise.resolve({ id: 'j1' });
  };
  var act = function (a, d) { return QA.actions[a]({ dataset: d || {} }); };
  var look = function () {
    var h = QA.pages.sheet(), sh = QA.S.ui.charSheet;
    return { html: h, level: sh.level, key: sh.key, ticks: sh.checks.slice(),
             start: !/data-act="char-start" disabled/.test(h),
             why: (h.match(/id="charStartWhy">([^<]*)</) || [])[1] || '',
             off: (h.match(/char-level-off">([^<]*)</) || [])[1] || '',
             on: (h.match(/<button[^>]*class="char-level on"[^>]*data-v|data-v="[^"]*" class="char-level on"/g) || []).length };
  };
  var tickAll = function () { QA.pages.sheet(); QA.S.ui.charSheet.checks.forEach(function (x, i) { act('char-check', { i: String(i) }); QA.pages.sheet(); }); };
  await act('char-open', { wiring: W });
  var out = {};
  %s
  done(out);"""


def _window(app_, script, wiring="unbalanced", setup=None):
    c, ctl_, tmp = app_
    c.connect(demo=True)
    if setup:
        setup(c, ctl_)
    char = json.loads(json.dumps(ctl_.characterisation()))
    return window_js_async(tmp, WINDOW % (json.dumps(char), wiring, script), ctl_.state(), {}), char


def _words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&#39;", "'").replace("&amp;", "&")


@pytest.mark.parametrize("wiring", WIRINGS)
def test_the_sheet_opens_with_no_level_and_start_waits_saying_why(app, wiring):  # noqa: F811
    got, char = _window(app, "out.open = look(); await act('char-start'); out.posts = posts;", wiring)
    o = got["open"]
    assert o["level"] is None and o["key"] is None and o["ticks"] == [] and o["on"] == 0
    assert not o["start"] and o["why"] == "Choose a level first." and not o["off"]
    assert 'aria-checked="true"' not in re.search(r'class="char-levels".*?</div>', o["html"], re.S).group(0)
    assert 'data-act="char-check"' not in o["html"]                    # no hookup to confirm before a level is chosen
    assert got["posts"] == []                                           # nor is anything sent
    # every level's sentences in view, for the wiring chosen
    said = [_words(x) for x in re.findall(r'class="char-level-words">(.*?)</span></button>', o["html"], re.S)]
    assert [x.replace(" ", "") for x in said] == [lv["covers"][wiring]["words"].replace(" ", "") for lv in char["sheet"]["levels"]]
    assert "they are first checked with a quiet tone" in _words(o["html"])
    assert "Each one shows the highest DAC output at which THD+N and harmonics are judged." in _words(o["html"])
    assert ("Balanced outputs are measured across the pair." in o["html"]) is (wiring == "balanced")
    # nothing stands between the three levels and the next heading: what a level leaves out is in the help
    assert "char-level-note" not in o["html"] and "not judged" not in o["html"]


def test_a_box_drawn_for_another_level_never_ticks_the_level_chosen_since(app):  # noqa: F811
    """+10 dBV's boxes are still on the screen for a moment after +16.5 dBV is chosen: a press on one of them is
    dropped, and a box gives its own state, never the opposite of what was stored."""
    got, char = _window(app, """
      act('char-level', { v: '10' }); var ten = look().key;
      act('char-level', { v: '16.5' }); var k = QA.S.ui.charSheet.key;                 // chosen, not yet drawn again
      act('char-check', { i: '0', key: ten }); out.stale = look(); out.keys = [ten, k];
      act('char-check', { i: '99', key: k }); out.beyond = look();
      act('char-check', { i: '0', key: k }); out.own = look();
      QA.actions['char-check']({ dataset: { i: '0', key: k }, checked: true }); out.same = look();
      QA.actions['char-check']({ dataset: { i: '1', key: k }, checked: false }); out.unticked = look();""")
    ten, k = got["keys"]
    assert ten and k and ten != k
    assert got["stale"]["level"] == 16.5 and got["stale"]["key"] == k and not any(got["stale"]["ticks"])
    assert not any(got["beyond"]["ticks"]) and len(got["beyond"]["ticks"]) == len(got["stale"]["ticks"])
    assert got["own"]["ticks"][0] is True and not any(got["own"]["ticks"][1:])
    assert got["same"]["ticks"] == got["own"]["ticks"] == got["unticked"]["ticks"]
    assert f'data-act="char-check" data-i="0" data-key="{k}"' in got["own"]["html"].replace("&#39;", "'")


def test_a_levels_ticks_and_key_are_its_own_and_clear_when_it_changes(app):  # noqa: F811
    got, char = _window(app, """
      act('char-level', { v: '10' }); out.ten = look(); tickAll(); out.ticked = look();
      act('char-level', { v: '16.5' }); out.top = look();
      act('char-level', { v: '10' }); out.back = look(); tickAll();
      act('char-level', { v: '0' }); out.zero = look(); tickAll(); out.zeroTicked = look();
      act('char-level', { v: '10' }); tickAll(); await act('char-start'); out.posts = posts;""")
    hk = {lv["dbv"]: lv["hookup"] for lv in char["sheet"]["levels"]}
    for name, lv, n in (("ten", 10.0, 3), ("top", 16.5, 3), ("back", 10.0, 3), ("zero", 0.0, 2)):
        g = got[name]
        assert g["level"] == lv and g["key"] == hk[lv]["key"] and g["ticks"] == [False] * n and not g["start"], name
        assert len(hk[lv]["checks"]) == n and g["on"] == 1 and not g["why"]
        for words in hk[lv]["checks"] + [hk[lv]["lead"]]:
            assert words.replace(" ", "") in _words(g["html"]).replace(" ", ""), words
    assert got["ticked"]["start"] and got["zeroTicked"]["start"]
    (path, body), = got["posts"]
    assert path == "/api/v1/analyzer/characterise" and body["level"] == 10
    assert body["confirm"] == {"key": hk[10.0]["key"], "checks": [True] * 3} and body["steps"][:3] == ["shorted", "loopback", "swap"]


def test_a_level_above_the_projects_limit_is_greyed_and_one_the_limit_falls_under_is_dropped(app):  # noqa: F811
    def quiet(c, ctl_):
        c.new_project("Limited", dut="device", device="A line stage")
        c.set(session={"ceiling": 10.0})
    got, _ = _window(app, """
      act('char-level', { v: '16.5' }); out.greyed = look();
      act('char-level', { v: '10' }); tickAll(); out.ten = look();
      QA.S.char.sheet.levels[1].enabled = false; out.dropped = look();                 // the limit lowered elsewhere meanwhile
      await act('char-start'); out.posts = posts;""", setup=quiet)
    g = got["greyed"]
    assert g["level"] is None and not g["start"] and g["why"]
    assert re.search(r'data-v="16.5"[^>]*disabled title="Above this project', g["html"])
    assert not re.search(r'data-v="(0|10)"[^>]*disabled', g["html"])
    assert "+16.5 dBV is above this project’s Generator level limit" in g["html"]
    assert got["ten"]["start"]
    d = got["dropped"]                                                     # none chosen: never another level in its place
    assert d["level"] is None and d["ticks"] == [] and not d["start"] and d["why"] and got["posts"] == []


OFF = """
  act('char-level', { v: '10' }); tickAll();
  act('char-tick', { key: '%(dac)s' }); out.off = look();                              // the DAC part unticked
  act('char-level', { v: '16.5' }); out.still = look();
  tickAll(); out.ready = look(); await act('char-start'); out.posts = posts;
  QA.S.ui.charSheet = null; await act('char-open', { wiring: W });
  act('char-level', { v: '0' }); tickAll(); act('char-tick', { key: '%(dac)s' }); out.zeroOff = look();
  act('char-tick', { key: '%(dac)s' }); out.again = look();                            // ticked again: asked for again
  ['%(dac)s', 'baseline', 'polarity'].forEach(function (k) { act('char-tick', { key: k }); }); out.none = look();
  act('char-tick', { key: 'rate-wait' }); out.wait = look();"""


@pytest.mark.parametrize("wiring", WIRINGS)
def test_where_nothing_plays_above_0_dbv_the_choice_is_off_with_0_dbvs_confirmation(app, wiring):  # noqa: F811
    got, char = _window(app, OFF % {"dac": wiring}, wiring)
    hk = char["sheet"]["levels"][0]["hookup"]
    for name in ("off", "still"):
        g = got[name]
        assert g["off"] == "The ticked parts play nothing above 0 dBV." and g["on"] == 0 and g["level"] is None, name
        assert g["html"].count('title="The ticked parts play nothing above 0 dBV."') == 3
        assert g["key"] == hk["key"] and g["ticks"] == [False, False] and not g["start"] and not g["why"]
    assert got["ready"]["start"]
    (_, body), = got["posts"]
    assert body["level"] == 0 and body["confirm"] == {"key": hk["key"], "checks": [True, True]}
    assert "loopback" not in body["steps"] and body["baseline"] == wiring
    assert got["zeroOff"]["ticks"] == [False, False]                       # confirmed for the DAC part, which has gone: asked again
    a = got["again"]
    assert a["level"] is None and a["ticks"] == [] and not a["start"] and a["why"] == "Choose a level first."
    assert got["none"]["off"] == "Nothing is ticked." and not got["none"]["start"]
    assert "Before the settling time is measured, the cabling is checked" in _words(got["wait"]["html"])
    assert "first checked with a quiet tone" not in _words(got["off"]["html"])


# -- a confirmation never outlives the choice it was given for ----------------------------------------------------------------

LIMITED = """
  var low = JSON.parse(JSON.stringify(QA.S.char)), whole = QA.S.char;
  low.sheet.levels.forEach(function (x) { if (x.dbv > 0) x.enabled = false; });"""


@pytest.mark.parametrize("wiring", WIRINGS)
def test_a_confirmation_ends_in_the_step_that_ends_its_choice_not_at_the_next_drawing(app, wiring):  # noqa: F811
    """No drawing between the presses: the part unticked and ticked again, or the level greyed and offered again, leaves
    neither the level nor its ticks, and Start sends nothing."""
    got, char = _window(app, """
      var bare = function () { var sh = QA.S.ui.charSheet; return [sh.level, sh.key, sh.checks.length]; };
      act('char-level', { v: '16.5' }); tickAll(); out.ready = look();
      act('char-tick', { key: W }); act('char-tick', { key: W });
      out.unticked = bare(); await act('char-start');
      act('char-level', { v: '10' }); tickAll();
      %s
      QA.charTake(QA.charAsk(), low); QA.charTake(QA.charAsk(), whole);                // the limit lowered and raised meanwhile
      out.greyed = bare(); await act('char-start'); out.posts = posts;
      act('char-level', { v: '0' }); tickAll(); act('char-tick', { key: W }); out.off = QA.S.ui.charSheet.checks.slice();
      act('char-tick', { key: W }); out.again = look();""" % LIMITED, wiring)
    assert got["ready"]["start"]
    assert got["unticked"] == [None, None, 0] and got["greyed"] == [None, None, 0] and got["posts"] == []
    # 0 dBV too: chosen for the DAC part, its ticks are not those of a run without that part
    assert got["off"] == [False, False]
    assert got["again"]["level"] is None and got["again"]["ticks"] == [] and not got["again"]["start"]
