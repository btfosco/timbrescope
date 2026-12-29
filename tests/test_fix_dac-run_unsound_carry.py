"""The clock fit a run carries from one part to the next [design 8.4, 8.5] follows the rule its re-analysis follows
(app.dacanalyse): a part whose own first record slipped or holds a glitch is timed by the break as much as by the clock
[design 7.3], so its fit does not become the session's. A part too weak to time itself is then timed alike in the run
and when the run is analysed again.

A 997 Hz part on a DAC 200 ppm fast, one of its 48 kHz frames played twice in the middle of its record; then a 1 kHz
tone at -100 dBFS whose record may have lost frames, which is the case where a weak PCM tone is not taken again between
pilots and the session's fit is the last resort. Simulated analyzer and DAC only."""
import copy
import dataclasses
import functools

import numpy as np
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN
from dac.clock import blocks as B
from dac.signals import make

PPM = 200.0
FS = 192000
FRAME = FS // TA.RATE                      # one frame of the DAC's, in capture frames


def _sine(freq, level):
    return M.spec("sine", TA.RATE, bits=16 if level < -90 else 24, freq=freq, level=level)


def _run(root, strong, slipped=()):
    """A run of the parts named in `strong` (997 Hz at -1 dBFS), those in `slipped` with a frame played twice, and then
    "weak": (the parts as the run gave them, the fit it carries after each, the Raw)."""
    mp = pytest.MonkeyPatch()
    now, ran, carried = {}, {}, {}
    record, part = RUN.Runner._record, RUN.Runner.part

    def repeated(self, n):
        got = record(self, n)
        if n >= 0.4 * FS and now["name"] in slipped:
            m = n // 2
            for side in ("left", "right"):
                x = np.asarray(getattr(got, side), float)
                setattr(got, side, np.concatenate([x[:m], x[m - FRAME:-FRAME]]))
        if n >= 0.4 * FS and now["name"] == "weak":
            got.losses = [{"frame": 100, "frames": 1, "cause": "short", "estimated": False, "filled": False}]
        return got

    def named(self, plan):
        now["name"] = plan.name
        ran[plan.name] = part(self, plan)
        carried[plan.name] = self.session_fit
        return ran[plan.name]
    mp.setattr(RUN.Runner, "_record", repeated)
    mp.setattr(RUN.Runner, "part", named)
    b = TA.Bench(root, fs=FS, ppm=PPM)
    try:
        plans = [RUN.Plan(n, _sine(997.0, -1.0), seconds=1.4, ranges="one") for n in strong]
        plans.append(RUN.Plan("weak", _sine(1000.0, -100.0), seconds=1.0, ranges="one"))
        raw = TA.make_raw(b, "thd", plans, mains=50.0)
    finally:
        b.close()
        mp.undo()
    return ran, carried, raw


def _again(raw, monkeypatch):
    """The parts as the analysis of the saved run gives them."""
    out, real = {}, DA._analysed

    def kept(r, entry, *a, **k):
        got = real(r, entry, *a, **k)
        out[str(entry.get("name"))] = got[0]
        return got
    monkeypatch.setattr(DA, "_analysed", kept)
    DA.clear_cache()
    DA.analyse(raw, TA.settings())
    return out


def _timed(part):
    return part.capture.meta["analysis"]["fit"], None if part.grid is None else round(part.grid.fit.ppm, 6)


def test_a_slipped_parts_fit_is_not_carried_and_the_run_times_a_weak_part_as_its_reanalysis_does(tmp_path, monkeypatch):
    ran, carried, raw = _run(tmp_path, ("t1",), slipped=("t1",))
    a = ran["t1"].capture.meta["analysis"]
    assert a["fit"] == "own" and not a.get("unresolvedHz") and not ran["t1"].capture.meta.get("losses"), a
    assert abs(ran["t1"].grid.fit.ppm - PPM) > 5.0            # timed by the break as much as by the clock
    assert ran["weak"].capture.meta["analysis"]["ownFitRefused"] == "no_strong_line"
    again = _again(raw, monkeypatch)
    assert DA._first_unsound(again["t1"])
    assert _timed(ran["weak"]) == _timed(again["weak"]) == (None, None)
    assert carried["t1"] is None


def test_the_fit_before_a_slipped_part_stays_the_sessions(tmp_path, monkeypatch):
    ran, carried, raw = _run(tmp_path, ("t0", "t1"), slipped=("t1",))
    assert carried["t0"] is ran["t0"].grid.fit and carried["t1"] is carried["t0"]
    again = _again(raw, monkeypatch)
    assert _timed(ran["weak"]) == _timed(again["weak"])
    assert ran["weak"].capture.meta["analysis"]["fit"] == "session"
    assert ran["weak"].grid.fit.ppm == pytest.approx(PPM, abs=0.1)


def test_a_sound_part_still_gives_the_session_its_fit(tmp_path, monkeypatch):
    ran, carried, raw = _run(tmp_path, ("t1",))
    assert carried["t1"] is ran["t1"].grid.fit
    again = _again(raw, monkeypatch)
    assert _timed(ran["weak"]) == _timed(again["weak"])
    assert ran["weak"].capture.meta["analysis"]["fit"] == "session"


# --- the runner's rule and the analysis's, held alike ---------------------------------------------------------------

def _captured(kind, *, seconds=1.4, channels="LR", right=1.0, broken=None, **kw):
    """A part timed by its own lines, its record made from the signal's lines on a DAC PPM fast; `broken`: "slip" (one
    frame played twice) or "glitch" (24 capture frames zeroed) in the middle."""
    sent = make(M.spec(kind, TA.RATE, bits=24, channels=channels, **kw))
    n = int(FS * seconds)
    t = np.arange(n) / FS * (1.0 + PPM * 1e-6)
    rng = np.random.default_rng(3)
    x = {}
    for c, gain in (("L", 1.4), ("R", 1.4 * right)):
        x[c] = 2e-6 * rng.standard_normal(n)
        for ln in sent.lines:
            if ln.channel == c and ln.role in ("tone", "own"):
                x[c] = x[c] + gain * ln.amp * np.cos(2 * np.pi * ln.freq * t + ln.phase)
        if broken == "slip":
            x[c] = np.concatenate([x[c][:n // 2], x[c][n // 2 - FRAME:-FRAME]])
        elif broken == "glitch":
            x[c][n // 2:n // 2 + 24] = 0.0
    cap = M.Capture(fs=FS, left=x["L"], right=x["R"], input_range=6, overloaded=False, spec=sent.spec,
                    digest=sent.digest, meta={"sinceChangeS": 1.0})
    return RUN.analyse_part("p", sent, cap)


PAIR = {"level": -2.0, "params": {"name": "mod"}}
CASES = {"clean": ("sine", {"freq": 997.0, "level": -1.0}, False),
         "slip": ("sine", {"freq": 997.0, "level": -1.0, "broken": "slip"}, True),
         "glitch": ("sine", {"freq": 997.0, "level": -1.0, "broken": "glitch"}, True),
         "right alone, slip": ("sine", {"freq": 997.0, "level": -1.0, "channels": "R", "broken": "slip"}, True),
         "left weaker": ("sine", {"freq": 997.0, "level": -1.0, "right": 3.0, "broken": "slip"}, True),
         "pair": ("pair", PAIR, False),
         "pair, slip": ("pair", dict(PAIR, broken="slip"), True),
         "square": ("square", {}, False)}


@functools.lru_cache(maxsize=None)
def _case(case):
    kind, kw, _ = CASES[case]
    return _captured(kind, **kw)


@pytest.mark.parametrize("dsd", (False, True), ids=("pcm", "dsd"))
@pytest.mark.parametrize("case", CASES)
def test_the_runner_judges_a_record_as_its_analysis_does(case, dsd, monkeypatch):
    part, broke = _case(case), CASES[case][2]
    assert part.capture.meta["analysis"]["fit"] == "own", part.capture.meta["analysis"]
    if dsd:                        # (the same record, held to a DoP carrier frame as a DSD part is)
        part = dataclasses.replace(part, spec=dataclasses.replace(part.spec, fmt="dsd", rate=2822400))
    asked, real = [], B.block_check

    def spy(x, fs, f, fit, **k):
        k.setdefault("single_clock", False)
        asked.append((np.asarray(x).tobytes(), fs, f, fit, k))
        return real(x, fs, f, fit, **k)
    monkeypatch.setattr(B, "block_check", spy)
    got = RUN._broke(part)
    assert part.blocks is None                              # the runner leaves the part as it was
    mine = list(asked)
    del asked[:]
    theirs = copy.copy(part)
    DA._block_check(theirs, False)
    assert got == DA._first_unsound(theirs)
    if not dsd:
        assert got == broke
    tone = DA._strong_tone(part)
    assert RUN._tone_checked(part) == (None if tone is None else tuple(tone[:3]))
    if mine:                                                # (a part that is no sine is not asked)
        assert mine == asked


def test_the_runner_and_the_analysis_choose_the_tone_within_the_same_margin():
    assert RUN.TONE_WITHIN_DB == DA.TONE_WITHIN_DB
