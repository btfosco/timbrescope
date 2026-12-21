"""A DAC run works out, before each part plays, the peak the DAC will put on each of the analyzer's inputs, and
refuses the part, and the run with it, when that peak is past the point where a record of it is stopped
(qa403.analyzer.input_over_of: more than INPUT_PEAK_LIMIT_V by more than INPUT_OVER_DB, 40.46 V), on every route: the
audio-device route, test files this computer plays, test files the person plays (app.dacsource: check_full_scale,
peak_on_inputs, _peaks_before, the runner's before_play, _FileListener._peak_check).

Simulated analyzer and simulated DAC only: nothing is played to the computer's audio devices. The DACs' full scales are
set here so that the loudest part's predicted peak lies just under or just past the stop point; a gain declared before
the inputs (Signal path) is put on the simulated DAC's volts as a divider fitted there would. A run the prediction
passes is held to the branch's head on a fixed simulated unit and DAC (tests/peak_golden.py)."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

import app.engine  # noqa: F401  (the measurement modules are loaded through the engine, as the program does)
import dac.native as N
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac import signals
from dac.run import Plan
from dac.sim.presets import DEMO_DACS
from qa403.analyzer import INPUT_OVER_MARGIN, INPUT_PEAK_LIMIT_V, QA403
from qa403.fake import FakeAnalyzer

import peak_golden as G

FS = 48000
SHARP = "sim-sharp-filter"
STOP = INPUT_PEAK_LIMIT_V * INPUT_OVER_MARGIN          # 40.46 V: past it a record is stopped
WHEN = "20 Dec 2026, 21:05"
ROUTES = ("direct", "computer", "person")


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _settings(route, ext=None):
    s = ST.defaults()
    s["dac"].update({"source": "Audio device" if route == "direct" else "Test files", "device": SHARP,
                     "acquisitionS": 0.3, "checks": "Rate, level and continuity", "capture": FS,
                     "player": "I play them" if route == "person" else "This computer"})
    s["noise"]["mains"] = 50
    if ext is not None:
        s["path"]["extL"] = s["path"]["extR"] = float(ext)
    return s


def _parts(monkeypatch, names, meas="thd"):
    """The run plays these parts of its own plans, in this order, 0.3 s each."""
    real = DS.plans

    def few(m, s, **kw):
        by = {p.name: p for p in real(m, s, **kw)}
        return [Plan(n, by[n].spec, seconds=0.3, ranges="one", pilots=by[n].pilots) for n in names]
    monkeypatch.setattr(DS, "plans", few)
    return [p for p in few(meas, _settings("direct"), l1_dbfs=0.0)]


def _ratio(plan, pilot):
    sig = signals.make(plan.spec)
    r = max(float(sig.figures.true_peak), float(sig.figures.peak_formula))
    return max(r, 10 ** (-20 / 20)) if pilot else r


def _rms_for(peak_v, plan, pilot=False):
    """The full-scale RMS volts that put peak_v on an input with this part (its pilot too on the file route)."""
    return peak_v / (math.sqrt(2.0) * _ratio(plan, pilot))


class Bench:
    """One run's bench: the simulated analyzer, the DAC (full scale `actual` volts RMS, a divider of `divider_db`
    before the inputs), the saved check's L2 `check` (L1 0 dBFS; None: no check), what was played and asked."""

    def __init__(self, monkeypatch, tmp_path, route, *, actual, check=None, ext=None, divider_db=None, settle_s=0.02):
        self.route, self.tmp = route, Path(tmp_path)
        self.s = _settings(route, ext)
        self.fake = FakeAnalyzer(realtime=False, seed=5)
        self.qa = QA403(self.fake, sample_rate=FS, settle_s=settle_s, relock_s=0.0)
        self.qa.connect()
        E.set_bench(self.qa, self.s)
        self.plays, self.asked = [], []
        div = 10 ** (float(divider_db if divider_db is not None else (ext or 0.0)) / 20.0)

        def fitted(dac):
            dac.full_scale_v = float(actual)
            volts, play = dac.volts, dac.play
            dac.volts = lambda ch, fs, t0, n: np.asarray(volts(ch, fs, t0, n), float) * div
            dac.play = lambda **kw: (self.plays.append(kw.get("start_s")), play(**kw))[1]
            return dac
        if route == "direct":
            made = DS.sink_from_settings

            def sink(*a, **kw):
                got = made(*a, **kw)
                for _, dac in got._devices:
                    fitted(dac)
                return got
            monkeypatch.setattr(DS, "sink_from_settings", sink)
        self.ctx = E.Ctx(qa=self.qa, settings=self.s)
        self.ctx.dac_state_dir = self.tmp / "state"
        self.ctx.dac_files_dir = self.tmp / "files"
        self.ctx.dac_levels = None if check is None else {"l1Dbfs": 0.0, "l2V": float(check), "l2VByChannel": None}
        self.ctx.dac_check_when = None if check is None else WHEN
        if route != "direct":
            dac = fitted(next(make for dev, make in DEMO_DACS if dev.id == SHARP)())
            if route == "computer":
                self.ctx.dac_player = self.player = DS.file_player(self.s, self.qa, self.tmp / "copies", sim_dac=dac)
                self.halts = []
                halt = self.player.halt
                self.player.halt = lambda: (self.halts.append(len(self.plays)), halt())[1]
            else:
                person = DS.demo_player(self.tmp / "files", dac, qa=self.qa)

                def pause(words, details):
                    self.asked.append(details["number"])
                    person(details["number"])
                self.ctx.pause = pause

    def run(self, meas="thd"):
        return DS.acquire(self.ctx, meas)


def _words(part, volts, channel, source, then):
    return DS.PEAK_WORDS.format(part=DS.part_words(part), volts=volts, channel=channel, limit=40.0,
                                source=DS.PEAK_SOURCE_WORDS[source].format(when=WHEN), then=DS.PEAK_THEN_WORDS[then])


# ---- the threshold and the arithmetic -------------------------------------------------------------------------------

def test_the_threshold_is_the_stops_own_unrounded():
    from qa403.analyzer import input_over_of
    assert STOP == pytest.approx(40.4632, abs=1e-4)
    for v in (STOP - 1e-9, STOP, STOP + 1e-9, 40.4, 40.5, 56.0):
        stopped = input_over_of(((v, False), (0.0, False))) is not None
        assert DS.over_stop_point(v) is stopped, v       # predicted as a record of it would be stopped, not before


def test_the_full_scale_from_the_check_is_l2_raised_by_l1_with_the_gain_before_each_input(tmp_path):
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=FS, relock_s=0.0)
    qa.connect()
    s = _settings("direct", ext=-6.0)
    E.set_bench(qa, s)
    ctx = E.Ctx(qa=qa, settings=s)
    d = DS.dac_settings(s)
    ctx.dac_levels = {"l1Dbfs": -1.0, "l2V": 20.0, "l2VByChannel": {"L": 20.0, "R": 21.0}}
    got = DS.check_full_scale(ctx, d, "thd")
    div = 10 ** (-6.0 / 20)
    assert got["L"] == pytest.approx(20.0 * 10 ** (1 / 20) * math.sqrt(2) * div)
    assert got["R"] == pytest.approx(21.0 * 10 ** (1 / 20) * math.sqrt(2) * div)
    # one L2 for both where the check kept none per channel; none for the check itself, for DSD, or from the maker's
    ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 20.0}
    assert DS.check_full_scale(ctx, d, "thd") == {"L": pytest.approx(20 * math.sqrt(2) * div),
                                                    "R": pytest.approx(20 * math.sqrt(2) * div)}
    assert DS.check_full_scale(ctx, d, "dac") is None
    assert DS.check_full_scale(ctx, dict(d, format="DSD"), "thd") is None
    ctx.dac_levels = {"l1Dbfs": None, "l2V": None}
    assert DS.check_full_scale(ctx, dict(d, fullScaleV=30.0), "thd") is None
    qa.close()


def test_a_worked_figure():
    """t1 (997 Hz at -1 dBFS, dithered) through a DAC whose check found L2 = 30 V at L1 = 0 dBFS: 30 x sqrt 2 x its
    peak (about 0.891 of full scale) is 37.8 V on each input, under the stop point; at 34 V it is 42.9 V, past it."""
    plan = next(p for p in DS.plans("thd", _settings("direct"), l1_dbfs=0.0) if p.name == "t1")
    sent = signals.make(plan.spec)
    r = max(float(sent.figures.true_peak), float(sent.figures.peak_formula))
    assert r == pytest.approx(10 ** (-1 / 20), abs=2e-4)
    for l2, over in ((30.0, False), (34.0, True)):
        full = {c: (l2 * math.sqrt(2), "check") for c in "LR"}
        c, v, source = DS.peak_on_inputs(plan, sent, full)
        assert v == pytest.approx(l2 * math.sqrt(2) * r) and DS.over_stop_point(v) is over
    assert DS.peak_on_inputs(plan, sent, {}) is None                       # nothing known: nothing refused


# ---- just under, just past: every route and player ------------------------------------------------------------------

@pytest.mark.parametrize("route", ROUTES)
def test_just_under_the_stop_point_plays_as_before(monkeypatch, tmp_path, route):
    """The loudest part predicted 0.15 V under the stop point from the saved check: not refused, it plays. The DAC is
    1.5 dB under its check here: a test file's signal starts at full level straight after the header's silence, and
    the sharp filter's ringing puts its first peak about 1 dB over the signal's true peak (the record's own stop would
    end the run on it, as it does today; noticed, not changed)."""
    ps = _parts(monkeypatch, ("t20", "t1"))
    pilot = route != "direct"
    l2 = _rms_for(STOP - 0.15, ps[1], pilot)
    b = Bench(monkeypatch, tmp_path, route, actual=l2 * 10 ** (-1.5 / 20), check=l2)
    raw = b.run()
    assert [r["name"] for r in raw.meta["parts"]] == ["t20", "t1"]
    assert b.qa.input_over is None
    rng = raw.meta["parts"][1]["range"]
    assert rng >= 30                                    # read where 40 V can be read


@pytest.mark.parametrize("route", ROUTES)
def test_just_past_the_stop_point_is_refused_before_anything_plays(monkeypatch, tmp_path, route):
    ps = _parts(monkeypatch, ("t20", "t1"))
    pilot = route != "direct"
    l2 = _rms_for(STOP + 0.15, ps[1], pilot)
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=l2)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.code == DS.CODE_PEAK == "dac_peak_over_limit"
    v = l2 * math.sqrt(2) * _ratio(ps[1], pilot)
    assert e.value.words == _words("t1", f"{v:.3g}", "L", "check", "before")
    assert e.value.details["peakV"] == pytest.approx(v, abs=1e-3) and e.value.details["part"] == "t1"
    assert b.plays == [] and b.asked == [] and b.qa.input_over is None      # nothing played, nobody asked


def test_the_refusal_in_full():
    plan = next(p for p in DS.plans("dac", _settings("direct"), l1_dbfs=0.0) if p.name == "ladder:0")
    r = DS.peak_refusal(plan, ("L", 45.25, "check"), "before", WHEN)
    assert r.words == ("Level step 0 dBFS would put 45.2 V peak on IN L, more than the 40 V peak this app lets the "
                       "analyzer's inputs take (worked out from the DAC's full scale as the DAC check of "
                       f"{WHEN} measured it): the run was refused before anything played. Lower the DAC's output "
                       "level, or put an attenuator after the DAC and enter its loss under Probe / preamp gain on the "
                       "Signal path page, then run the DAC check again.")
    assert "the last DAC check measured it" in DS.peak_refusal(plan, ("R", 45.25, "check"), "before").words
    # the API's code with its own status, as the controller answers it
    from app.controller import Controller
    from app import server as SV
    err = Controller._dac_error(r)
    assert (err.status, err.code, err.message) == (409, "dac_peak_over_limit", r.words)
    assert "dac_peak_over_limit" in {x.code for x in SV.DAC_REFUSALS}


# ---- a figure measured in this run beyond the check's ---------------------------------------------------------------

def test_direct_an_earlier_part_shows_a_larger_full_scale_and_the_louder_part_is_not_played(monkeypatch, tmp_path):
    """The check's L2 passes; the DAC was turned up 6 dB since: t20 plays and shows the full scale, t1 is refused
    before it plays, from that part's figure."""
    ps = _parts(monkeypatch, ("t20", "t1"))
    l2 = _rms_for(STOP + 0.5, ps[1])
    b = Bench(monkeypatch, tmp_path, "direct", actual=l2, check=l2 / 2)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["source"] == "part" and e.value.details["part"] == "t1"
    assert e.value.words.startswith("Tone at −1 dB would put ")
    assert "as an earlier part of this run measured it): it was not played, the DAC's stream was stopped" in e.value.words
    assert len(b.plays) == 1 and b.qa.input_over is None          # t20 alone played; t1 never started


@pytest.mark.parametrize("route", ("computer", "person"))
def test_files_the_files_own_pilot_shows_a_larger_full_scale_and_the_run_ends_at_once(monkeypatch, tmp_path, route):
    """The check's L2 passes (the span is on the range it predicts, +24 dBV, where the input clips first and a record
    past 40 V can't be seen); the DAC was turned up since: the file's own pilot, read with the span, predicts the
    signal past the stop point, and the run ends there, by the route's means: this computer's player stopped at once,
    the person told to stop theirs. Today the run took a further record on +36 dBV and stopped on that."""
    ps = _parts(monkeypatch, ("t1",))
    l2 = _rms_for(STOP + 0.5, ps[0])
    # on the person's route the analyzer's relays take long enough that the span stays where the onset was heard
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=l2 / 2.2, settle_s=0.02 if route == "computer" else 0.3)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    then = "computer-pilot" if route == "computer" else "person-pilot"
    assert e.value.details["source"] == "pilot", e.value.words
    assert e.value.words.endswith(DS.PEAK_THEN_WORDS[then] + ". Lower the DAC's output level, or put an attenuator "
                                  "after the DAC and enter its loss under Probe / preamp gain on the Signal path page, "
                                  "then run the DAC check again.")
    assert "as this file's pilot measured it" in e.value.words
    assert b.qa.input_over is None                      # the record's own stop never saw it (+24 dBV clips first)
    if route == "computer":
        assert b.halts == [1] and not b.player._running         # halted at once, after its one play
        assert "stop the player now" not in e.value.words
    else:
        assert b.asked == [1] and "stop the player now; no other file is asked for" in e.value.words


def test_files_an_earlier_files_pilot_refuses_a_later_part_before_it_is_asked_for(monkeypatch, tmp_path):
    ps = _parts(monkeypatch, ("t20", "t1"))
    l2 = _rms_for(STOP + 0.5, ps[1], True)
    b = Bench(monkeypatch, tmp_path, "person", actual=l2, check=l2 / 1.5)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["part"] == "t1" and e.value.details["source"] == "earlier-pilot"
    assert "as an earlier file's pilot in this run measured it): it is not asked for, nor any file after it." in e.value.words
    assert b.asked == [1]                                # file 2 never asked for


# ---- no check, a divider, a later louder part -----------------------------------------------------------------------

@pytest.mark.parametrize("route", ROUTES)
def test_no_check_figure_runs_as_today(monkeypatch, tmp_path, route):
    """With no saved check and nothing measured yet in the run, the first part is not refused on that ground: a part
    past the limit plays, and the record past it ends the run in today's words."""
    ps = _parts(monkeypatch, ("t1",))
    l2 = _rms_for(STOP * 1.1, ps[0])
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=None)
    with pytest.raises(E.MeasureError) as e:
        b.run()
    assert not isinstance(e.value, DS.Refusal) or e.value.code != DS.CODE_PEAK
    assert "more than the 40 V peak this app lets the analyzer's inputs take" in str(e.value)
    assert b.qa.input_over is not None                  # the stop after the record, as today


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("ext, refused", [(-6.0, False), (-0.5, True)])
def test_a_divider_declared_before_the_inputs(monkeypatch, tmp_path, route, ext, refused):
    """The check's L2 is at the DAC (the recordings divided by the declared gain); the inputs see it through the
    divider: 45 V at the DAC's full scale is 22.6 V at the inputs behind 6 dB (plays), 42.7 V behind 0.5 dB (refused)."""
    ps = _parts(monkeypatch, ("t20", "t1"))
    pilot = route != "direct"
    l2 = _rms_for(45.0, ps[1], pilot)
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=l2, ext=ext)
    if not refused:
        raw = b.run()
        assert [r["name"] for r in raw.meta["parts"]] == ["t20", "t1"] and b.qa.input_over is None
        return
    with pytest.raises(DS.Refusal) as e:
        b.run()
    v = 45.0 * 10 ** (ext / 20)
    assert e.value.details["peakV"] == pytest.approx(v, abs=1e-3)
    assert b.plays == [] and b.asked == []


@pytest.mark.parametrize("route", ROUTES)
def test_a_later_louder_part_refuses_the_run_before_the_first_plays(monkeypatch, tmp_path, route):
    """Only the last part (t1, -1 dBFS) is past the stop point; t60 and t20 are far under. Known from the check before
    the first part plays, the whole run is refused then, naming t1: the person never plays half a set."""
    ps = _parts(monkeypatch, ("t60", "t20", "t1"))
    l2 = _rms_for(STOP + 1.0, ps[2], route != "direct")
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=l2)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["part"] == "t1" and "the run was refused before anything played" in e.value.words
    assert b.plays == [] and b.asked == []


def test_the_dac_check_itself_is_judged_by_its_own_parts_not_by_an_older_check(monkeypatch, tmp_path):
    """The DAC check measures the full scale anew: an older check's figure past the limit refuses nothing (the DAC may
    have been turned down since); the check's own earlier parts guard its ladder."""
    ps = _parts(monkeypatch, ("t20", "ladder:-6", "ladder:0"), meas="dac")
    l2 = _rms_for(STOP + 0.5, ps[2])
    b = Bench(monkeypatch, tmp_path, "direct", actual=l2, check=l2 * 3)
    with pytest.raises(DS.Refusal) as e:
        b.run("dac")
    assert e.value.details["part"] == "ladder:0" and e.value.details["source"] == "part"
    assert len(b.plays) == 2 and b.qa.input_over is None


# ---- a run the prediction passes: as on the branch's head ------------------------------------------------------------

@pytest.mark.parametrize("case", G.CASES, ids=lambda c: G.key(*c))
def test_a_run_not_refused_is_the_heads_own(case, tmp_path):
    """The whole Raw (plans, every part's record, its samples' digests) and the analysed result, on a fixed simulated
    unit and DAC, on both routes and with each player, with and without a saved check and with a divider declared:
    those the branch's head made (tests/data/dac_peak_golden.json, from tests/peak_golden.py before this change)."""
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))[G.key(*case)]
    route, levels, ext, meas = case
    raw, s = G.run(route, levels, ext, tmp_path, meas=meas)
    got = json.loads(json.dumps(G.whole(raw, s)))
    assert got["arrays"] == want["arrays"]
    assert got["meta"] == want["meta"]
    assert got["result"] == want["result"]
