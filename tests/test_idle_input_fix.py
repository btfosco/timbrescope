"""The check of the input that doesn't play (app.idle), as two readings of 0.42.0's first build found it: never worse than
0.41.0 (an overloaded block refused as 0.41.0 refuses it before the idle input is read; a hold in the probe refuses at
once; every block checked before any use), and the figure within its two assumptions (a path linear between levels,
nothing else at or beside the test frequencies): bursts by their own peak, steady tones by one joint fit, true peaks,
the path's own rise, the Stepped frequency sweep's rises watched, figures rounded up; and what a run cut short says.

Simulated analyzer only."""
import math
import types

import numpy as np
import pytest

from app import engine as E
from app import idle as I
from tests.idle_bench import GAIN_DB, Bench, HOOKUPS, bench, dbv, said
from tests.test_idle_input_hold import CAREFUL, DRIVEN, IMD, TVL, r_peak, run

FS, N = 48000, 8192
QA = types.SimpleNamespace(ext_db=(0.0, 0.0), sample_rate=FS)


def rec_of(right, left=None, n=None):
    left = np.zeros(N if right is None or np.ndim(right) != 1 else len(right)) if left is None else left
    return types.SimpleNamespace(left=left, right=right, fs=FS, input_range=42, overloaded=False)


# -- 1. never worse than main --------------------------------------------------------------------------------------------------

def test_an_overloading_careful_move_is_refused_as_before_without_playing_it_again():
    """IN R, 12 dB hotter than IN L and not entered, clips on the range the Careful approach climbs on, well under the
    line: refused as 0.41.0 refuses an overload, the overloading level played once, never again on +42 dBV."""
    from qa403 import QA403
    from app import settings as ST
    fake = Bench({"IN R": 12.0}, wiring={"IN L": "OUT L", "IN R": "OUT L"}, dut_gain_db=GAIN_DB)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left", "mode": "Unbalanced"}, "tvf": CAREFUL(2.0)})
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv("tvf", s), output="unbalanced", channels="L")
    played = []
    real = qa.record

    def record(n, *a, **kw):
        played.append((kw.get("tone_dbv"), qa.input_range))
        return real(n, *a, **kw)
    qa.record = record
    with pytest.raises(E.MeasureError, match="overloaded"):
        run(qa, s, "tvf")
    last = played[-1][0]
    assert sum(1 for lv, _ in played if lv == last) == 1 and played[-1][1] != 42


def test_a_hold_in_the_probe_s_ladder_refuses_at_once():
    """The playing input hears nothing yet at the first rung, IN R would take 141 V at the next: refused there, with
    the figure, and nothing more acquired (0.41.0's first build stopped the ladder and took a longer reading of the
    same rung, which could pass as a probe)."""
    from qa403 import QA403
    from app import settings as ST
    fake = Bench({"IN L": -70.0, "IN R": 60.0}, wiring={"IN L": "OUT L", "IN R": "OUT L"}, dut_gain_db=GAIN_DB)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left", "mode": "Unbalanced"}, "thd": DRIVEN["thd"](1.0)})
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv("thd", s), output="unbalanced", channels="L")
    levels = []
    real = qa.record

    def record(n, *a, **kw):
        levels.append((kw.get("tone_dbv"), n))
        return real(n, *a, **kw)
    qa.record = record
    with pytest.raises(E.MeasureError, match="probe's next step") as e:
        run(qa, s, "thd")
    c, v = said(e.value)
    assert c == "R" and v > 100 and str(e.value).endswith("Nothing louder than the probe was played.")
    assert levels == [(E.probe_level(0.0, E.PROBE_RUNGS_DB[0]), E.tone_n(E.TRIM_FFT, 1000.0, FS))]


@pytest.mark.parametrize("bad", ["none", "scalar", "2d", "empty", "short", "unequal", "nan"])
def test_every_block_is_checked_before_any_use(bad):
    """None, a scalar, two dimensions, empty, short of the length asked for, unequal to the other input, not finite:
    unknown, nothing louder, no crash."""
    x = np.random.default_rng(2).normal(0, 1e-3, N)
    right, left = {"none": (None, np.zeros(N)), "scalar": (np.float64(0.1), np.zeros(N)), "2d": (np.zeros((2, N)), np.zeros(N)),
                   "empty": (np.zeros(0), np.zeros(0)), "short": (x[:-5], np.zeros(N - 5)), "unequal": (x, np.zeros(N - 1)),
                   "nan": (np.where(np.arange(N) == 3, np.nan, x), np.zeros(N))}[bad]
    seen = I.look(QA, types.SimpleNamespace(left=left, right=right, fs=FS, input_range=42, overloaded=False), "L", 1.0,
                  [1000.0], n=N)
    assert seen["inputs"]["R"] is None and I.figure(seen, 1.01) == ("R", None)


@pytest.mark.parametrize("case", ["no lines", "short", "bad fs", "bad peak"])
def test_no_line_a_short_block_or_a_figure_that_isn_t_a_number_is_unknown(case):
    x = 0.1 * np.sin(2 * np.pi * 1000.0 * np.arange(N) / FS)
    rec = rec_of(x)
    lines, peak = [1000.0], 1.0
    if case == "no lines":
        lines = [float("nan")]
    elif case == "short":
        rec = rec_of(x[:8])
    elif case == "bad fs":
        rec.fs = float("nan")
    else:
        peak = float("nan")
    seen = I.look(QA, rec, "L", peak, lines, n=None)
    assert I.figure(seen, 2.0) == ("R", None)


def test_output_impedance_s_second_pass_reads_the_first_pass_at_its_own_length():
    """A first pass whose recordings came back truncated (both inputs alike) is unknown, and the swap is refused."""
    from app import zout as Z
    from app import idle
    t = np.arange(N) / FS
    st = types.SimpleNamespace(raw=(0.01 * np.sin(2 * np.pi * 1000 * t)[:-64], 0.01 * np.sin(2 * np.pi * 1000 * t)[:-64], 0),
                               freq_hz=1000.0, input_range=12, overloaded=False, n=N, averages=1)
    qa = types.SimpleNamespace(ext_db=(0.0, 0.0), sample_rate=FS)
    with pytest.raises(E.MeasureError, match="could not measure the level at IN R"):
        Z._hold_second_pass(qa, types.SimpleNamespace(steps=[st]), "L", -20.0, 8.0, 800.0, 100000.0)
    assert idle.HOLDS


def test_after_a_hold_a_level_sweep_acquires_nothing_more():
    """No refining step and no noise floor after the sweep ended for an input that doesn't play."""
    qa, s, played = bench("bridged", "tvl", dict(TVL(20.0), floor="On"))
    raw = run(qa, s, "tvl")
    assert raw.meta.get("heldShort") and "fL" not in raw.arrays
    assert all(lv is not None for lv, _ in played)                       # no silent block: no floor
    assert not raw.meta.get("refined")


# -- 2. the figure, within its assumptions ---------------------------------------------------------------------------------------

def test_a_foreign_tone_a_bin_away_from_a_half_bin_tone_can_t_halve_the_figure():
    """The reports' case: 0.5 V halfway between bins, 0.83 V a bin higher opposing it at the record's centre: the two
    lobe bins both read two thirds of the tone. The fit leaves the line's band unexplained, so the block is charged
    by its own peak: never under the 51 V possible after a 100-fold rise."""
    t = np.arange(N) / FS
    f = (170 + 0.5) * FS / N
    for ph in np.linspace(0, 2 * np.pi, 16, endpoint=False):
        x = 0.5 * np.sin(2 * np.pi * f * t) + 0.8333 * np.sin(2 * np.pi * (f + FS / N) * t + ph)
        hit = I.figure(I.look(QA, rec_of(x), "L", 1.0, [f]), 100.0)
        truth = np.max(np.abs(50 * np.sin(2 * np.pi * f * t) + 0.8333 * np.sin(2 * np.pi * (f + FS / N) * t + ph)))
        assert hit is not None and hit[1] >= truth


def test_a_quarter_rate_residual_is_read_at_its_true_peak():
    """What is left beside a 1 kHz tone, a sine at a quarter of the rate whose samples fall at 45 degrees, reads 0.707
    of its peak sample by sample: counted at its true peak."""
    t = np.arange(N) / FS
    x = 0.01 * np.sin(2 * np.pi * 1000 * N // FS * FS / N * t) + 41.0 * np.sin(2 * np.pi * FS / 4 * t + np.pi / 4)
    a, w, _ = I.look(QA, rec_of(x), "L", 1.0, [1000 * N // FS * FS / N])["inputs"]["R"]
    assert a + w >= 40.9 and np.max(np.abs(x)) < 30


def test_a_path_that_expands_is_extrapolated_by_its_own_rise():
    """IN R's return rose 2 dB for 1 dB of the generator (an expander), to 35 V: the next 1 dB is held as 44.1 V, not as
    a 1 dB rise (39.3 V)."""
    t = np.arange(N) / FS
    f = 1000 * N // FS * FS / N
    p0, p1 = 1.0, 10 ** (1 / 20)
    first = I.look(QA, rec_of(35 / 10 ** (2 / 20) * np.sin(2 * np.pi * f * t)), "L", p0, [f])
    second = I.look(QA, rec_of(35 * np.sin(2 * np.pi * f * t)), "L", p1, [f], prev=first)
    hit = I.figure(second, p1 * 10 ** (1 / 20))
    assert hit is not None and hit[0] == "R" and hit[1] == pytest.approx(35 * 10 ** (2 / 20), rel=0.01)
    assert second["inputs"]["R"][2] == pytest.approx(2.0, abs=0.01)


def test_a_stepped_frequency_sweep_s_rises_after_the_level_is_set_are_watched(monkeypatch):
    """Level regulation or the Careful approach raise the generator during the sweep: every acquisition goes through the
    watch. Here the sweep would come up 3 dB on its second step, which would put 47.9 V on IN R: it ends there, said
    as its stop, and the run has no verdict."""
    from qa403 import sweep as SW
    from app import controller as C
    real = SW.frequency_sweep
    seen_qa = []

    def sweep(qa, pts, dbv_, **kw):
        seen_qa.append(qa)
        res = SW.SweepResult("frequency", [])
        try:
            for i, f in enumerate(pts[:2]):
                kw["progress"](i, len(pts), f)
                qa.record(8192, tone_hz=f, tone_dbv=dbv_ + 3.0 * i, channels="L")
        except SW._StopNow:
            res.stopped, res.stop_reason = "cancelled during step 2 of 3", "cancelled"
        return res
    monkeypatch.setattr(SW, "frequency_sweep", sweep)
    qa, s, played = bench("bridged", "tvf", dict(DRIVEN["tvf"](12.0), regulate="On"))
    with pytest.raises(E.MeasureError, match="Step 2 would put about"):     # nothing was kept: refused with its words
        run(qa, s, "tvf")
    assert isinstance(seen_qa[0], I.Watch) and r_peak(qa) < 35
    assert C._cut_short({"stopped": I.stop_words("step 2", "R", 47.9)})
    monkeypatch.setattr(SW, "frequency_sweep", real)


@pytest.mark.parametrize("v, said_", [(40.0001, "40.01"), (40.04, "40.04"), (56.56, "56.6"), (1234.2, "1235")])
def test_a_figure_past_the_line_is_rounded_up(v, said_):
    assert I.volts(v) == said_


# -- 4. what a run cut short says -------------------------------------------------------------------------------------------------

def test_a_level_sweep_cut_short_stores_what_it_reached_and_has_no_verdict():
    from app import controller as C
    qa, s, played = bench("bridged", "tvl", TVL(20.0))
    raw = run(qa, s, "tvl")
    top = max(st["dbv"] for st in raw.meta["steps"])
    assert raw.meta["drive"]["generatorDbv"] == pytest.approx(top) and raw.meta["drive"]["endsAtCeiling"] is False
    assert raw.meta["note"] is None and raw.meta.get("heldShort")
    res = E.ANALYSE["tvl"](raw, s)
    assert C._cut_short(res)


def test_an_imd_sweep_cut_to_one_step_is_still_a_sweep():
    """IMD set from 15 V: IN R takes 42 V at the first step's next one, so one step is kept, and the run is still a
    sweep, with what it reached and no verdict."""
    from app import controller as C
    qa, s, played = bench("bridged", "imd", IMD(20.0, fromV=13.0))
    raw = run(qa, s, "imd")
    assert len(raw.meta["steps"]) == 1 and raw.meta.get("heldShort")
    assert raw.meta["drive"]["generatorDbv"] == pytest.approx(raw.meta["steps"][0]["dbv"])
    res = E.ANALYSE["imd"](raw, s)
    assert res["mode"] == "Sweep" and C._cut_short(res)


# -- the last round: unknown is unknown, nothing after a hold in refining, no verdict when held, rounded up --------------------

class _Spoiled:
    """A driver whose recordings from the `at`-th on are changed by `spoil(rec)`; `on()` (a callable) may switch it."""

    def __init__(self, qa, spoil, at=1, on=None):
        self._qa, self.spoil, self.at, self.on, self.count = qa, spoil, at, on, 0

    def __getattr__(self, name):
        return getattr(self._qa, name)

    def _do(self, rec):
        self.count += 1
        if self.count >= self.at and (self.on is None or self.on()):
            rec = self.spoil(rec)
        return rec

    def record(self, n, *a, **kw):
        return self._do(self._qa.record(n, *a, **kw))

    def record_waveform(self, n, *a, **kw):
        return self._do(self._qa.record_waveform(n, *a, **kw))


def _with(rec, **kw):
    return type(rec)(**dict(vars(rec), **kw))


@pytest.mark.parametrize("case", ["short", "no line"])
def test_a_short_block_or_one_with_no_line_is_recorded_as_unreadable(case):
    x = 0.1 * np.sin(2 * np.pi * 1000.0 * np.arange(N) / FS)
    rec = rec_of(x[:32]) if case == "short" else rec_of(x)
    seen = I.look(QA, rec, "L", 1.0, [1000.0] if case == "short" else [float("nan")])
    assert seen["inputs"]["R"] is None and seen["bad"] == ["R"]


def test_a_level_sweep_whose_recorded_frequency_isn_t_a_number_stops_without_a_crash():
    """The 6th acquisition comes back with its frequency not a number: unknown for IN R, the sweep ends there, the block
    isn't kept, and nothing raises."""
    qa, s, played = bench("bridged", "tvl", TVL(12.0))
    raw = E.ACQUIRE["tvl"](E.Ctx(_Spoiled(qa, lambda r: _with(r, tone_hz=float("nan")), at=6), s))
    assert "could not be measured" in raw.meta["stopped"] and raw.meta.get("heldShort")
    assert np.all(np.isfinite(raw.arrays["L"])) and np.all(np.isfinite(raw.arrays["R"]))


def test_the_trim_s_block_with_a_frequency_that_isn_t_a_number_is_refused_naming_the_input():
    qa, s, played = bench("bridged", "thd", DRIVEN["thd"](1.0))
    with pytest.raises(E.MeasureError, match="could not measure the level at IN R"):
        E.ACQUIRE["thd"](E.Ctx(_Spoiled(qa, lambda r: _with(r, tone_hz=float("nan")), at=3), s))


def _clipping(hookup_wiring=None):
    from qa403 import QA403
    from app import settings as ST
    fake = Bench({}, wiring={"IN L": "OUT L", "IN R": "OUT L"}, dut_gain_db=GAIN_DB, dut_clip_v=6.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    return qa


def test_a_hold_while_a_level_sweep_refines_is_what_it_says_and_nothing_follows(monkeypatch):
    """IN R comes back unreadable once the sweep is refining its THD+N marks: no noise floor after it, nothing bad kept,
    and the run says the hold."""
    from qa403 import sweep as SW
    from app import settings as ST
    calls = []
    real = SW.level_sweep

    def counting(*a, **kw):
        calls.append(1)
        return real(*a, **kw)
    monkeypatch.setattr(SW, "level_sweep", counting)
    qa = _clipping()
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left", "mode": "Unbalanced"},
                                          "tvl": dict(TVL(9.0), fromV=2.0, floor="On")})
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv("tvl", s), output="unbalanced", channels="L")
    played = []
    rec = qa.record

    def record(n, *a, **kw):
        played.append(kw.get("tone_dbv"))
        return rec(n, *a, **kw)
    qa.record = record
    spoiled = _Spoiled(qa, lambda r: _with(r, right=np.full_like(r.right, np.nan)), on=lambda: len(calls) > 1)
    raw = E.ACQUIRE["tvl"](E.Ctx(spoiled, s))
    assert len(calls) > 1                                           # it refined
    assert raw.meta.get("heldShort") and "could not be measured" in raw.meta["stopped"]
    assert "fL" not in raw.arrays and all(v is not None for v in played)
    assert np.all(np.isfinite(raw.arrays["R"]))


def test_a_hold_while_imd_refines_is_what_it_says_and_nothing_follows(monkeypatch):
    from app import imd as IM
    from app import settings as ST
    flag = []
    real = IM._bracket_1pct

    def bracket(*a, **kw):
        flag.append(1)
        return real(*a, **kw)
    monkeypatch.setattr(IM, "_bracket_1pct", bracket)
    qa = _clipping()
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left", "mode": "Unbalanced"},
                                          "imd": dict(IMD(12.0, fromV=0.2), floor="On")})
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv("imd", s), output="unbalanced", channels="L")
    played = []
    rec = qa.record

    def record(n, *a, **kw):
        played.append(kw.get("tone_dbv"))
        return rec(n, *a, **kw)
    qa.record = record
    spoiled = _Spoiled(qa, lambda r: _with(r, right=np.full_like(r.right, np.nan)), on=lambda: bool(flag))
    raw = E.ACQUIRE["imd"](E.Ctx(spoiled, s))
    assert flag and raw.meta.get("heldShort") and "could not be measured" in raw.meta["stopped"]
    assert "fL" not in raw.arrays and all(v is not None for v in played)
    assert np.all(np.isfinite(raw.arrays["R"]))


def test_a_held_step_of_a_sequence_has_no_verdict_and_a_stop_on_failure_stops_there(tmp_path, monkeypatch):
    """A step the check ended early is saved with no verdict (a PASS was saved before) and, where the sequence stops on a
    failed step, the sequence stops there and says why; the step after it doesn't run."""
    from app.controller import Controller
    from app.store import Store
    from tests.test_app_controller import QUICK, confirm
    real = E.ANALYSE["thd"]

    def held(raw, s):
        out = real(raw, s)
        return dict(out, stopped=I.stop_words("step 3", "R", 45.0))
    monkeypatch.setitem(E.ANALYSE, "thd", held)
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Held")
        c.patch_settings(QUICK)
        c.connect()
        steps = [{"meas": "thd", "name": "Distortion", "limit": -10, "onFail": "stop", "settings": {"thd": {"fft": 8192}}},
                 {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}}]
        rid = c.save_recipe({"name": "Held", "steps": steps}, None, "replace")["id"]
        confirm(c)
        job = c.run_recipe(rid, show=False, every=False)
        j = c.wait_job(job["id"], 120)
        assert j["state"] == "done", j.get("error")
        assert [r["step"] for r in j["results"]] == [0] and j["results"][0]["verdict"] is None
        assert "it ended early to keep IN R within the 40 V peak limit" in (j["recipe"].get("note") or j.get("note") or str(j))
    finally:
        c.shutdown()


def test_maximum_output_keeps_its_figure_whole_and_says_it_rounded_up():
    from app import maxout as MO
    whys = MO._unplayed_named({"L": "unplayed"}, types.SimpleNamespace(stop=("R", 40.0004)))
    assert whys["L"] == "unplayed R 40.0004"
    out = MO._point([{"thd": -60.0, "gen": -20.0, "out": 10.0, "compressed": False, "overloaded": False, "floor": None,
                      "bound": None}], "thd", -40.0, 8.0, 0.0, stop=whys["L"], recorded=True)
    assert "40.01 V peak on IN R" in out.get("whyMore", "")
