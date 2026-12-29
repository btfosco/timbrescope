"""The clock fit a run carries from one part to the next [design 8.4, 8.5] follows the rule its re-analysis follows
(app.dacanalyse): a part whose own first record slipped or holds a glitch is timed by the break as much as by the clock
[design 7.3], so its fit does not become the session's. A part too weak to time itself is then timed alike in the run
and when the run is analysed again.

997 Hz parts on a DAC some 200 ppm fast (1 ppm more at each part, so a fit says whose it is), some with a break planted
in a record; then a 1 kHz tone at -100 dBFS whose record may have lost frames, which is the case where a weak PCM tone is
not taken again between pilots and the session's fit is the last resort. The runner's fit is never asked for in between, as no run asks for it: the weak part walks back through
the parts before it. Simulated analyzer and DAC only."""
import copy
import dataclasses
import functools

import numpy as np
import pytest

import dac.native as N
import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from conftest import need_native, run_native_dir
from dac import model as M
from dac import run as RUN
from dac.clock import blocks as B
from dac.signals import make
from dac.sim.dac import SimulatedDac
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink

PPM = 200.0
FS = 192000
FRAME = FS // TA.RATE                      # one frame of the DAC's, in capture frames
DSD64 = 2822400
WEAK_DSD = -120.0


def _sine(freq, level):
    return M.spec("sine", TA.RATE, bits=16 if level < -90 else 24, freq=freq, level=level)


# what is planted in a record: (its kind, capture frames, where in the record), and the check's word for it
SLIP = ("repeat", FRAME, 0.5)              # one frame of the DAC's played twice: "failed", a slip
GLITCH = ("mute", 24, 0.5)                 # 24 capture frames at nought: "failed", a glitch
SLIP_DSD = ("repeat", 2, 0.5)              # two capture frames, over the one DoP carrier frame a DSD part is held to
UNSURE = ("repeat", 1, 0.5)                # one capture frame repeated in a short record (0.6 s): "cannot tell"


def _planted(x, kind, k, at):
    x = np.array(x, float)
    n, m = len(x), int(len(x) * at)
    if kind == "mute":
        x[m:m + k] = 0.0
        return x
    return np.concatenate([x[:m], x[m - k:n - k]])


class DsdBench(TA.Bench):
    """The same bench with a DAC that takes DSD64 over DoP, 0 dB SA-CD 6 dB under PCM full scale."""

    def __init__(self, root, *, fs, ppm):
        super().__init__(root, fs=fs, ppm=ppm)
        self.stream.close()
        self.dac = SimulatedDac(name="Test DAC", ppm=ppm, noise_v=2e-6, seed=3, dsd={"accepts": True, "level_db": -6.0})
        self.device = Device(id=TA.DEV, name="Test DAC", transport="usb", channels=2, rates=(176400,),
                             formats=("int24",), volume=False, mute=False, dop=True)
        self.sink = SimulatedSink([(self.device, self.dac)], root / "dsd", guard=False,
                                  now=lambda: float(self.fake.source_time_s))
        self.sink.on_open = lambda d, x: setattr(self.fake, "source", x)
        self.stream = self.sink.open(OpenRequest(TA.DEV, DSD64, 24, carrier="dop"))


def _dsd_sine(freq, level, seed=4):
    return M.spec("sine", DSD64, bits=1, fmt="dsd", freq=freq, level=level, seed=seed, profile="quiet", dither="tpdf")


def _run(root, strong, broken=None, *, dsd=False):
    """A run of the parts in `strong`, {name: (seconds, ranges)}, at 997 Hz near full scale, and then "weak". `broken`:
    {(name, which record: 0 the first, 1 the range up, 2 the first range again): what is planted in it}. (The parts as
    the run gave them, the block checks it made up to the weak part and for it, the Raw.)"""
    broken = dict(broken or {})
    mp = pytest.MonkeyPatch()
    now, ran, checks = {}, {}, {}
    record, part, check = RUN.Runner._record, RUN.Runner.part, B.block_check

    def planted(self, n):
        got = record(self, n)
        if n >= 0.4 * FS:
            how = broken.pop((now["name"], now["record"]), None)
            now["record"] += 1
            if how is not None:
                got.left, got.right = _planted(got.left, *how), _planted(got.right, *how)
            if now["name"] == "weak" and not dsd:
                got.losses = [{"frame": 100, "frames": 1, "cause": "short", "estimated": False, "filled": False}]
        return got

    def named(self, plan):
        now.update(name=plan.name, record=0)
        b.dac.ppm = PPM + len(ran)
        checks[plan.name] = 0
        ran[plan.name] = part(self, plan)
        return ran[plan.name]

    def counted(*a, **k):
        checks[now["name"]] += 1
        return check(*a, **k)
    mp.setattr(RUN.Runner, "_record", planted)
    mp.setattr(RUN.Runner, "part", named)
    mp.setattr(B, "block_check", counted)
    b = (DsdBench if dsd else TA.Bench)(root, fs=FS, ppm=PPM)
    try:
        # (each DSD part a stream of its own: one is played once)
        plans = [RUN.Plan(n, _dsd_sine(997.0, -6.0, i) if dsd else _sine(997.0, -1.0), seconds=secs, ranges=ranges)
                 for i, (n, (secs, ranges)) in enumerate(strong.items())]
        plans.append(RUN.Plan("weak", _dsd_sine(1000.0, WEAK_DSD) if dsd else _sine(1000.0, -100.0), seconds=1.0,
                              ranges="one"))
        raw = TA.make_raw(b, "thd", plans, mains=50.0)
    finally:
        b.close()
        mp.undo()
    assert not broken, f"never planted: {sorted(broken)}"
    for name in strong:                         # each timed by its own lines, so each could give the session its fit
        a = ran[name].capture.meta["analysis"]
        assert a["fit"] == "own" and not a.get("unresolvedHz") and not ran[name].capture.meta.get("losses"), a
    weak = ran["weak"].capture.meta
    assert weak["analysis"]["ownFitRefused"] == "no_strong_line" and not weak.get("retakenWithPilots")
    return ran, checks, raw


def _again(raw, monkeypatch, **dac):
    """The parts as the analysis of the saved run gives them."""
    out, real = {}, DA._analysed

    def kept(r, entry, *a, **k):
        got = real(r, entry, *a, **k)
        out[str(entry.get("name"))] = got[0]
        return got
    monkeypatch.setattr(DA, "_analysed", kept)
    DA.clear_cache()
    DA.analyse(raw, TA.settings(**dac))
    return out


def _timed(part):
    return part.capture.meta["analysis"]["fit"], None if part.grid is None else round(part.grid.fit.ppm, 6)


def _alike(run, monkeypatch, **dac):
    """(The weak part's timing, which the analysis of the saved run gives it too; the parts as that analysis has them;
    the parts as the run gave them)."""
    ran, checks, raw = run
    again = _again(raw, monkeypatch, **dac)
    assert _timed(ran["weak"]) == _timed(again["weak"])
    # a run makes no block check of its own until a part needs the session's fit
    assert not any(n for name, n in checks.items() if name != "weak"), checks
    return _timed(ran["weak"]), again, ran


ONE = (1.4, "one")


@pytest.mark.parametrize("how", (SLIP, GLITCH), ids=("slip", "glitch"))
def test_a_broken_parts_fit_is_not_carried(tmp_path, monkeypatch, how):
    timed, again, ran = _alike(_run(tmp_path, {"t1": ONE}, {("t1", 0): how}), monkeypatch)
    assert DA._first_unsound(again["t1"])
    if how is SLIP:
        assert abs(ran["t1"].grid.fit.ppm - PPM) > 5.0            # timed by the break as much as by the clock
    assert timed == (None, None)                                  # no fit, so no reading of it


@pytest.mark.parametrize("broken", ((), ("t1",), ("t1", "t2")), ids=("none", "the last", "the last two"))
def test_the_weak_part_gets_the_latest_sound_parts_fit(tmp_path, monkeypatch, broken):
    # the last is broken by a slip, the one before it by a glitch
    names = ("t0", "t2", "t1") if len(broken) == 2 else ("t0", "t1")
    how = {("t1", 0): SLIP, ("t2", 0): GLITCH}
    timed, again, ran = _alike(_run(tmp_path, {n: ONE for n in names}, {(n, 0): how[(n, 0)] for n in broken}),
                               monkeypatch)
    assert {n for n in names if DA._first_unsound(again[n])} == set(broken)
    whose = "t0" if broken else "t1"
    assert timed == ("session", round(ran[whose].grid.fit.ppm, 6))
    assert timed[1] == pytest.approx(PPM + names.index(whose), abs=0.1)


@pytest.mark.parametrize("which", (1, 2), ids=("up", "again"))
def test_a_slip_in_a_record_that_is_not_the_first_leaves_the_parts_fit_the_sessions(tmp_path, monkeypatch, which):
    # the fit is the first record's, which is sound
    timed, again, ran = _alike(_run(tmp_path, {"t1": (1.4, "two")}, {("t1", which): SLIP}), monkeypatch)
    assert [(n, w) for n, w, _ in DA._broken({"t1": again["t1"]})] == [("t1", ("", "up", "again")[which])]
    assert timed == ("session", round(ran["t1"].grid.fit.ppm, 6))
    assert timed[1] == pytest.approx(PPM, abs=0.1)


def test_a_part_whose_check_cannot_tell_still_gives_the_session_its_fit(tmp_path, monkeypatch):
    # only a slip, a gap or a glitch found withholds it, in the run as in its analysis
    timed, again, ran = _alike(_run(tmp_path, {"t0": ONE, "t1": (0.6, "one")}, {("t1", 0): UNSURE}), monkeypatch)
    assert again["t1"].blocks["word"] == "cannot tell"
    assert timed == ("session", round(ran["t1"].grid.fit.ppm, 6))
    assert abs(timed[1] - ran["t0"].grid.fit.ppm) > 0.5


@pytest.fixture(scope="module")
def native():
    """The compiled modulator, built in a temporary folder; skipped without a C compiler."""
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
        yield
    finally:
        mp.undo()
        N.reset()


def test_a_dsd_streams_break_is_not_carried(native, tmp_path, monkeypatch):
    # a DSD stream is never taken again between pilots, so its weak part always turns to the session's fit
    run = _run(tmp_path, {"t0": ONE, "t1": ONE}, {("t1", 0): SLIP_DSD}, dsd=True)
    timed, again, ran = _alike(run, monkeypatch, format="DSD")
    assert DA._first_unsound(again["t1"]) and not DA._first_unsound(again["t0"])
    assert timed == ("session", round(ran["t0"].grid.fit.ppm, 6))
    assert timed[1] == pytest.approx(PPM, abs=0.1)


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


def _held_alike(part, monkeypatch):
    """The runner's answer on a part's first record, the analysis's the same, from the same call of the block check on
    the same tone."""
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
    tone = DA._strong_tone(part)
    assert RUN._tone_checked(part) == (None if tone is None else tuple(tone[:3]))
    if mine:                                                # (a part that is no sine is not asked)
        assert mine == asked
    return got, mine


@pytest.mark.parametrize("case", CASES)
def test_the_runner_judges_a_record_as_its_analysis_does(case, monkeypatch):
    part = _case(case)
    assert part.capture.meta["analysis"]["fit"] == "own", part.capture.meta["analysis"]
    assert _held_alike(part, monkeypatch)[0] == CASES[case][2]


@pytest.mark.parametrize("how", (None, SLIP_DSD), ids=("clean", "slip"))
def test_the_runner_judges_a_dsd_record_as_its_analysis_does(native, tmp_path, monkeypatch, how):
    b = DsdBench(tmp_path, fs=FS, ppm=PPM)
    record = RUN.Runner._record

    def planted(self, n):
        got = record(self, n)
        if how is not None and n >= 0.4 * FS:
            got.left, got.right = _planted(got.left, *how), _planted(got.right, *how)
        return got
    try:
        with monkeypatch.context() as mp:
            mp.setattr(RUN.Runner, "_record", planted)
            part = RUN.Runner(b.qa, b.stream, mains_hz=50.0).part(
                RUN.Plan("t", _dsd_sine(997.0, -6.0), seconds=1.4, ranges="one"))
    finally:
        b.close()
    assert part.capture.meta["analysis"]["fit"] == "own" and isinstance(part.sent, M.DsdStream)
    broke, calls = _held_alike(part, monkeypatch)
    assert broke == (how is not None)
    assert [k["rate"] for *_, k in calls] == [176400]       # held to one DoP carrier frame


@pytest.mark.parametrize("since", (None, "2.5", "soon", "", [1.0], float("nan"), float("inf"), "nan"), ids=repr)
@pytest.mark.parametrize("case", ("clean", "slip"))
def test_a_time_since_the_range_change_that_is_no_figure_is_none(case, since, monkeypatch):
    # as the analysis takes it: the record is checked all the same, without that time
    part = _case(case)
    part = dataclasses.replace(part, capture=dataclasses.replace(
        part.capture, meta=dict(part.capture.meta, sinceChangeS=since)))
    broke, calls = _held_alike(part, monkeypatch)
    assert broke == CASES[case][2]
    assert [k["since_change_s"] for *_, k in calls] == [2.5 if since == "2.5" else None]


@pytest.mark.parametrize("amp", (None, "loud", float("nan"), float("inf"), "0.5"), ids=repr)
@pytest.mark.parametrize("sides", ("L", "R", "LR"))
def test_a_tone_that_came_back_with_no_figure_is_the_weaker(sides, amp, monkeypatch):
    part = _case("slip")
    lines = {c: [dataclasses.replace(lf, amp_v=amp) if c in sides and lf.line.role == "tone" else lf for lf in ls]
             for c, ls in part.split.lines.items()}
    part = dataclasses.replace(part, split=dataclasses.replace(part.split, lines=lines))
    assert _held_alike(part, monkeypatch)[0] is True
    if len(sides) == 1:
        assert RUN._tone_checked(part)[1] == ("R" if sides == "L" else "L")


def test_the_runner_and_the_analysis_choose_the_tone_within_the_same_margin():
    assert RUN.TONE_WITHIN_DB == DA.TONE_WITHIN_DB
