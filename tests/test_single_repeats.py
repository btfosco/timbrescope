"""When a recording that lost frames is made again, what a run counts of it, and what is not judged for it (issue #11).
The simulated analyzer is told to lose frames at a place (lose_in), and every acquisition is written down as it is made."""
import threading
import types

import numpy as np
import pytest

import dac.native as N
from app import characterise as CH
from app import check384 as CK
from app import dacanalyse as DA
from app import engine as E
from app import lost as LO
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from dac import model as DM
from dac import pathcheck as PCK
from qa403 import QA403
from qa403 import acquisitions as A
from qa403 import sweep as SW
from qa403.fake import FakeAnalyzer

CHUNK = 2048
LOSS = {"frame": 3 * CHUNK, "frames": 3000}
LOSSES = [{"frame": 4096, "frames": 3000, "cause": "stream", "estimated": True, "filled": False, "withinFrames": 1,
           "placeWithinFrames": 2048}]


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def analyzer(fs=48000, ceiling=0.0, **kw):
    fake = FakeAnalyzer(seed=1, **kw)
    qa = QA403(fake, sample_rate=fs, relock_s=0, settle_s=0)
    qa.connect()
    qa.arm(ceiling)
    return qa, fake


@pytest.fixture
def made(monkeypatch):
    """Every acquisition as it is made: {"hz", "dbv", "n", "rec"}. `made.lose`: which lose frames (a function of the entry
    and how many like it there were before)."""
    class Made(list):
        lose = staticmethod(lambda e, before: False)
    out, real = Made(), QA403._play_once

    def once(self, n, out_l, out_r, tone_hz=None, tone_dbv=None, **k):
        e = {"hz": tone_hz, "dbv": tone_dbv, "n": n}
        e["rec"] = rec = real(self, n, out_l, out_r, tone_hz=tone_hz, tone_dbv=tone_dbv, **k)
        before = sum(x["hz"] == tone_hz and x["dbv"] == tone_dbv and x["n"] == n for x in out)
        out.append(e)
        rec.losses = [dict(x) for x in LOSSES] if out.lose(e, before) else []
        return rec
    monkeypatch.setattr(QA403, "_play_once", once)
    return out


def settings(**patch):
    return ST.validate_patch(ST.defaults(), dict({"analyzer": {"settle": 0.1}}, **patch))


def count(made, dbv, n=None):
    return sum(e["dbv"] is not None and abs(e["dbv"] - dbv) < 1e-6 and (n is None or e["n"] == n) for e in made)


# -- a second one never plays what the first would have ended ------------------------------------------------------------------------

def test_a_record_that_overloaded_is_not_made_again(made):
    qa, fake = analyzer(dut_gain_db=20.0)
    qa.set_input_range(0)
    made.lose = lambda e, before: True
    rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)            # +10 dBV into the 0 dBV range
    assert rec.overloaded and not rec.over_input and rec.losses and not rec.repeated and len(made) == 1


def test_a_level_past_the_runs_own_limit_is_not_played_again(made):
    """The divider or the load's rating allows less than the analyzer's inputs would take: the run ends after such a record."""
    qa, _ = analyzer()
    s = settings()
    made.lose = lambda e, before: True
    limit = E.input_limit_dbv(s)
    ctx = E.Ctx(qa, s)
    with A.acquiring(again=LO.goes_on(ctx)):
        assert qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0).repeated
        hot = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
        hot.left = hot.left * 10 ** ((limit + 10.5) / 20)                     # as if the device had put 0.5 dB more there
        assert not LO.goes_on(ctx)(hot)
        hot.left = hot.left * 10 ** (-1.0 / 20)
        assert LO.goes_on(ctx)(hot)


LEVELS = [-40.0, -30.0, -20.0, -10.0]


@pytest.mark.parametrize("stop", ["THD+N", "level"])
def test_a_stepped_sweep_that_a_step_ends_does_not_play_it_again(made, stop):
    """THD+N over its stop, or the inputs over the level the sweep may reach: the step is the last one, lossy or not."""
    # (a device whose gain rises by 6 dB at -20 dBV: the sweep can't foresee the level it reads there)
    qa, fake = analyzer(distortion=(0.2, 0.0) if stop == "THD+N" else (0.0, 0.0))
    kw = {"stop_thdn_db": -40.0} if stop == "THD+N" else {"stop_level_dbv": -18.0}
    if stop == "level":
        once = QA403._play_once

        def louder(self, *a, **k):
            rec = once(self, *a, **k)
            if k.get("tone_dbv") == -20.0:
                rec.left, rec.right = rec.left * 2, rec.right * 2
            return rec
        qa._play_once = louder.__get__(qa)
    sweep = lambda: SW.level_sweep(qa, LEVELS, 1000.0, n=16384, input_range=6, **kw)      # noqa: E731
    clean = sweep()
    assert clean.stopped and len(clean.steps) < len(LEVELS)
    clean_made, last = len(made), made[-1]["dbv"]
    del made[:]
    made.lose = lambda e, before: e["dbv"] == last
    with A.counted() as t:
        again = sweep()
    assert again.stopped and len(made) == clean_made and (t["repeated"], t["withLosses"]) == (0, 1)
    del made[:]
    made.lose = lambda e, before: e["dbv"] == LEVELS[0] and not before        # (one it goes on from is made again)
    with A.counted() as t:
        sweep()
    assert len(made) == clean_made + 1 and (t["repeated"], t["withLosses"]) == (1, 0)


def test_an_imd_sweep_that_a_step_ends_does_not_play_it_again(made):
    qa, _ = analyzer(distortion=(0.2, 0.05))
    s = settings(imd={"mode": "Sweep", "from": -30, "to": 0, "step": 10, "stopAt": 1, "range": 6})
    E.ACQUIRE["imd"](E.Ctx(qa, s))
    clean = [e["n"] for e in made]
    peaks = [float(np.abs(e["rec"].left).max()) for e in made]
    top = max(peaks)
    del made[:]
    made.lose = lambda e, before: float(np.abs(e["rec"].left).max()) > 0.95 * top
    raw = E.ACQUIRE["imd"](E.Ctx(qa, s))
    assert len(made) == len(clean) and raw.meta["acquisitions"] == {"repeated": 0, "withLosses": 1}


def test_an_input_that_does_not_play_is_looked_at_before_the_same_plays_again(made):
    """A sweep on one output holds the other input to what it read: past the line there, nothing plays at that level again."""
    from app import idle
    qa, fake = analyzer()
    watch = idle.Watch(qa, "L")
    made.lose = lambda e, before: True
    assert watch.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-20.0, channels="L").repeated
    n = len(made)
    real = QA403._play_once

    def hot(self, *a, **k):
        rec = real(self, *a, **k)
        rec.right = rec.right * 0 + 60.0 * np.sin(2 * np.pi * 1000.0 * np.arange(len(rec.right)) / rec.fs)
        return rec
    QA403._play_once = hot
    try:
        try:
            watch.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-20.0, channels="L")
        except idle.Held:
            pass
    finally:
        QA403._play_once = real
    assert len(made) == n + 1


def test_the_probe_of_a_square_that_would_go_past_the_line_is_not_played_again(made):
    qa, _ = analyzer(dut_gain_db=40.0)
    s = settings(wave={"vpp": 1.0})                                         # 50 V peak at the inputs, played at a tenth
    made.lose = lambda e, before: True
    with pytest.raises(E.MeasureError, match="puts about 50"):
        E.ACQUIRE["wave"](E.Ctx(qa, s))
    assert len(made) == 1 and made[0]["rec"].losses


def test_a_run_that_would_end_at_a_record_does_not_play_it_again(made):
    """A short piece before a sweep is held to what the run may reach (engine: "play the whole of it")."""
    qa, _ = analyzer()
    seen = []

    def check(rec):
        seen.append(rec)
        raise E.MeasureError("too loud")
    made.lose = lambda e, before: True
    with A.acquiring(again=LO.passes(check)):
        rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-20.0)
    assert seen == [rec] and not rec.repeated and len(made) == 1


# -- may it, and then what it needs first -----------------------------------------------------------------------------------------

def test_nothing_is_prepared_for_a_second_one_that_is_not_made(made):
    qa, _ = analyzer()
    made.lose = lambda e, before: True
    done = []
    with A.counted() as t, A.acquiring(again=lambda rec: True, before=lambda: done.append(1)):
        with A.acquiring(again=False):
            qa.record(8 * CHUNK)
        assert done == [] and t["repeated"] == 0
        assert qa.record(8 * CHUNK).repeated and done == [1] and t["repeated"] == 1


def test_a_second_one_that_is_refused_is_not_counted(made):
    qa, _ = analyzer()
    made.lose = lambda e, before: True

    def veto(rec):
        qa.arm(-60.0)
        return True
    with A.counted() as t, A.acquiring(again=veto):
        with pytest.raises(Exception):
            qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=-10.0)
    assert t == {"repeated": 0, "withLosses": 0, "losses": []}


# -- the counts are those of the records that a run keeps -------------------------------------------------------------------------------

def test_a_record_not_used_after_all_is_taken_off_with_exactly_its_own(made):
    qa, _ = analyzer()
    made.lose = lambda e, before: True
    with A.counted() as t:
        a, b, c = (qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=x) for x in (-30.0, -20.0, -10.0))
        assert (t["repeated"], t["withLosses"]) == (3, 3)
        A.replaced(a)
        A.replaced(a, None)                                       # once, however often it is told
        assert (t["repeated"], t["withLosses"]) == (2, 2) and [e["of"][1] for e in t["losses"]] == [-20.0, -10.0]
        A.replaced(c)
        assert [e["of"][1] for e in t["losses"]] == [-20.0]
        with A.acquiring(kept=False):
            d = qa.record(8 * CHUNK)
        A.replaced(d)
        assert (t["repeated"], t["withLosses"]) == (1, 1)


DEVICE = {"dut": "device", "device": "An amplifier", "load": 8.0}
PROBED = {"thd": {"thd": {"fft": 16384, "level": -20.0, "range": "Auto"}},
          "fr": {"fr": {"len": 65536, "level": -20.0, "range": "Auto"}},
          "xtalk": {"xtalk": {"range": "Auto", "method": "Sweep"}},
          "zout": {"zout": {"range": "Auto", "load2": 4.0, "pts": "1"}, "session": DEVICE},
          "wave": {"wave": {"range": "Auto", "vpp": 0.3}},
          "gen": {"gen": {"range": "Auto", "level": -20.0}}}


@pytest.mark.parametrize("m", sorted(PROBED))
def test_a_loss_in_a_record_that_only_finds_the_range_is_none_of_the_runs(made, m):
    qa, _ = analyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    s = settings(**PROBED[m])
    ctx = E.Ctx(qa, s, pause=lambda words, details: qa.arm(0.0))
    E.ACQUIRE[m](ctx)
    clean, longest = [e["n"] for e in made], max(e["n"] for e in made)
    assert clean[0] < longest                                                  # the first is a probe
    del made[:]
    made.lose = lambda e, before: len(made) <= 2                               # it, and the one made in its place
    raw = E.ACQUIRE[m](ctx)
    assert raw.meta["acquisitions"] == {"repeated": 0, "withLosses": 0} and "acquisitionLosses" not in raw.meta


AGAIN = {"thd": {"thd": {"fft": 16384, "level": -20.0, "range": "Auto", "avg": 2}},
         "fr": {"fr": {"len": 65536, "level": -20.0, "range": "Auto"}},
         "imd": {"imd": {"range": "Auto", "level": -20.0}},
         "xtalk": {"xtalk": {"range": "Auto", "method": "Sweep"}},
         "wave": {"wave": {"range": "Auto", "vpp": 0.3}}}


@pytest.mark.parametrize("m", sorted(AGAIN))
def test_a_record_thrown_away_for_a_higher_range_takes_its_losses_with_it(made, m):
    """The run's own block overloads on the range that was found, and is read again higher: what it lost is none of the run's."""
    qa, _ = analyzer()
    s = settings(**AGAIN[m])
    E.ACQUIRE[m](E.Ctx(qa, s))
    longest, plain = max(e["n"] for e in made), len(made)
    del made[:]
    over = []

    def lose(e, before):
        if e["n"] == longest and not over:
            over.append(e)
            e["rec"].overloaded = True
            return True
        return False
    made.lose = lose
    raw = E.ACQUIRE[m](E.Ctx(qa, s))
    assert over and len(made) > plain and raw.meta["acquisitions"] == {"repeated": 0, "withLosses": 0}


def test_two_records_of_the_same_name_are_two(made):
    qa, _ = analyzer()
    made.lose = lambda e, before: True
    with A.counted() as t:
        qa.record(8 * CHUNK)
        qa.record(8 * CHUNK)
    assert LO.note(t).startswith("Parts of 2 recordings may be missing: ")


def test_one_loss_is_said_once_on_the_step_that_took_it(made):
    """The 384 kHz check and the baseline run inside the characterisation's own count."""
    qa, _ = analyzer()
    made.lose = lambda e, before: True
    with A.counted() as outside:
        with A.counted() as inside:
            qa.record(8 * CHUNK)
    assert inside["withLosses"] == 1 and outside == {"repeated": 0, "withLosses": 0, "losses": []}


# -- series that follow on each other ----------------------------------------------------------------------------------------------------

def test_a_steps_readings_that_have_to_agree_follow_each_other(made):
    """A step that settles: a lossy try is none of those that agree, no second one is put between them, and the step keeps
    a whole one."""
    qa, _ = analyzer()
    sweep = lambda: SW.level_sweep(qa, [-20.0], 1000.0, n=16384, input_range=6, settle_db=0.1, settle_tries=5)      # noqa: E731
    sweep()
    assert len(made) == 2                                                      # two that agree
    del made[:]
    made.lose = lambda e, before: before == 1
    with A.counted() as t:
        sweep()
    # the first whole, the second lossy, then two that agree: never the lossy one's repeat in between
    assert [bool(e["rec"].losses) for e in made] == [False, True, False, False] and not any(e["rec"].repeated for e in made)
    assert t == {"repeated": 0, "withLosses": 0, "losses": []}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Test")
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "level": -6.0, "range": 6}, "limits": {"on": True, "thd": -20.0}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    yield c
    c.shutdown()


def test_the_clock_is_not_timed_from_a_reading_that_may_have_lost_frames(ctl, made):
    """No reading is made again (each is timed from the change), a lossy one is left out, and where they all are, no figure."""
    ctl.RELOCK_POLL_S, ctl.RELOCK_MAX_S = 0.01, 0.5
    qa = ctl.qa
    made.lose = lambda e, before: True
    qa.arm(0.0)
    qa.rate_changed_at = None                                                  # (timed from now)
    reads, figure, outcome = ctl._time_relock(qa, "LR", threading.Event(), lambda: True)
    assert (reads, figure, outcome) == ([], None, "lost")
    assert made and not any(e["rec"].repeated for e in made)


def test_the_pairs_that_compare_two_ranges_are_not_made_again(made, monkeypatch):
    """Low, high, low, high at even times, so that a drift cancels."""
    qa, _ = analyzer()
    monkeypatch.setattr(CH, "_top_dbv", lambda job: -20.0)

    def tone(job, rng, f, dbv):
        qa.set_input_range(rng)
        rec = qa.record(8 * CHUNK, tone_hz=1000.0, tone_dbv=dbv, channels="LR")
        return rec, 8 * CHUNK, int(round(rec.tone_hz * 8 * CHUNK / rec.fs))
    monkeypatch.setattr(CH, "_tone", tone)
    job = types.SimpleNamespace(qa=qa, above=[], progress=lambda *a: None, note=lambda *a: None, failed=lambda *a: None,
                                readings={"rangeSteps": []}, extra={"rangeStepRepeatDb": {}})
    made.lose = lambda e, before: True
    with A.counted() as t:
        CH._range_steps(job)
    pairs = len(job.extra["rangeStepRepeatDb"])
    assert pairs == 7 and len(made) == 4 * pairs and (t["repeated"], t["withLosses"]) == (0, 4 * pairs)


# -- no figure from one without a word ---------------------------------------------------------------------------------------------------

def quiet_part(lost=None):
    rows = [{"id": "noise", "figure": "Noise", "verdict": "pass", "value": 1.0}]
    return CK.record(rows, "1.0", ["a note"], lost=lost)


def test_a_384_khz_check_of_a_lossy_recording_is_neither_passed_nor_failed():
    part = quiet_part("Part of a recording may be missing: up to 50 ms.")
    assert part["passed"] is False and [r["verdict"] for r in part["rows"]] == ["not judged"]
    assert part["notes"][0].startswith("Part of a recording may be missing") and part["notes"][1:] == ["a note"]
    assert CK.part_state(part, "1.0", "quiet") == "notJudged"
    assert CK.part_state(quiet_part(), "1.0", "quiet") != "notJudged"


def test_a_path_gain_is_not_saved_from_a_lossy_recording(ctl, made):
    was = dict(ctl.settings["path"])
    made.lose = lambda e, before: True
    with pytest.raises(ApiError) as e:
        ctl.measure_path("divider", by="the test")
    assert e.value.code == "recording_lost" and dict(ctl.settings["path"]) == was


# -- a DAC run's checks ------------------------------------------------------------------------------------------------------------------

class Part:
    def __init__(self, name, chans=("L",)):
        self.name, self.driven, self.capture = name, chans, types.SimpleNamespace(input_range=0)


def judged(name, check, lossy, parts, record=None, **inp):
    given = DM.MeasInput(parts={n: Part(n) for n in parts}, settings={"dac": {}}, record=dict(record or {}), **inp)
    res = DM.Result(procedure=name, checks=[DM.PathCheck(check, "confirmed", "It held.")], record={})
    DA._lossy_checks(res, name, given, [(n, "") for n in lossy])
    return res.checks[0].word == "confirmed"


def test_a_check_whose_full_scale_comes_from_a_lossy_recording_is_not_judged(monkeypatch):
    monkeypatch.setattr(PCK, "_driven", lambda p: p.driven)
    monkeypatch.setattr(PCK, "_main_line", lambda p, ch: types.SimpleNamespace(amp=1.0))
    monkeypatch.setattr(PCK, "full_scale_v", lambda p, ch=None: 2.0)
    for name, check, own in (("path.sublsb", "word length (sub-LSB tone)", "sublsb"), ("path.dither", "word length (dither)", "n1")):
        assert not judged(name, check, ["t20"], [own, "t20", "t0"]), name         # this run's t20 is the scale
        assert judged(name, check, ["t0"], [own, "t20", "t0"]), name              # t0 is not used where t20 is there
        assert not judged(name, check, ["t0"], [own, "t0"]), name                 # and is where it isn't
        # the gain this run's own level check read from t20, or an earlier check's from another run
        gain = {"gainDbVfsByChannel": {"L": 6.0}, "gainBasisRange": 0}
        assert not judged(name, check, ["t20"], [own, "t20"], dict(gain, **{PCK.LEVELS_NOW: {}})), name
        assert judged(name, check, ["t20"], [own, "t20"], gain), name
        assert not judged(name, check, [], [own], dict(gain, earlierLevelsLost=True)), name
    assert not judged("path.rate", "rate", ["t0"], ["ratecheck", "t0"]) and judged("path.rate", "rate", ["t0"], ["ratecheck", "t20", "t0"])


def test_two_ranges_not_judged_leaves_no_verdict_and_counts_what_is_left():
    figs = {"channels": {"L": {"moved": {"moved": True}, "harmonics": {"2": {"limitedByAnalyzer": True, "difference": 1.0}}}}}
    checks = [DM.PathCheck("K2 two ranges (t1)", "cannot tell", "L: limited.", dict(figs)), DM.PathCheck("K2 two ranges (t0)", "confirmed", "Fine.", {"channels": {}})]
    r = DM.Reading("k2Harmonic:h2:t1", "Harmonic 2", -100.0, "dBc", channel="L",
                   standing=DM.Standing("limited by the analyzer", 1.0, -101.0, "Only 1 dB over."), notes=("not limited by the analyzer (7.2 item 4).", "stays"))
    res = DM.Result(procedure="checks.k2_ranges", readings=[r], checks=checks, summary="Two ranges: 1 cannot tell, 1 confirmed.",
                    record={"twoRanges": {c.name: c.figures for c in checks}})
    inp = DM.MeasInput(parts={"t0": Part("t0"), "t1": Part("t1")}, settings={}, record={})
    DA._lossy_checks(res, "checks.k2_ranges", inp, [("t1", "")])
    assert [c.word for c in res.checks] == ["not shown", "confirmed"] and res.summary == "Two ranges: 1 not shown, 1 confirmed."
    row = res.checks[0].figures["channels"]["L"]
    assert "moved" not in row and row["harmonics"]["2"] == {"limitedByAnalyzer": "not judged", "difference": 1.0}
    assert res.record["twoRanges"]["K2 two ranges (t1)"]["channels"]["L"] == row
    assert res.readings[0].standing is None and res.readings[0].notes == ("stays",) and res.readings[0].value == -100.0
    record = {"twoRanges": {"t1": {"channels": {"L": {"harmonics": {"2": {}}}}}}}
    DA._two_ranges_answers(record, [res], inp.parts)
    assert record["twoRanges"]["t1"]["channels"]["L"]["harmonics"]["2"]["limitedByAnalyzer"] == "not judged"


# -- what the window says ------------------------------------------------------------------------------------------------------------------

def test_the_window_gives_how_many_were_made_again_and_nothing_judged_is_called_graded(ctl, made):
    n = [0]

    def once(e, before):
        n[0] += e["n"] >= 16384
        return e["n"] >= 16384 and n[0] == 1
    made.lose = once
    ctl.wait_job(ctl.run("thd")["id"], 90)
    r = ctl.results("thd")
    assert r["results"]["acquisitions"] == {"repeated": 1, "withLosses": 0}
    assert r["present"]["repeated"] == "1 recording repeated after lost frames" and r["verdict"]["pass"]
    made.lose = lambda e, before: False
    ctl.wait_job(ctl.run("thd")["id"], 90)
    assert "repeated" not in ctl.results("thd")["present"]
    made.lose = lambda e, before: e["n"] >= 16384
    j = ctl.wait_job(ctl.run("thd")["id"], 90)
    csv = ctl.run_csv(j["runIds"][0]).replace("\r", "")
    assert "verdict,Not judged: Part of a recording may be missing.\n" in csv and "graded against" not in csv

