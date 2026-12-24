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
import re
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


def _parts(monkeypatch, names, meas="thd", fmt=None):
    """The run plays these parts of its own plans, in this order, 0.3 s each."""
    real = DS.plans

    def few(m, s, **kw):
        by = {p.name: p for p in real(m, s, **kw)}
        return [Plan(n, by[n].spec, seconds=0.3, ranges="one", pilots=by[n].pilots) for n in names]
    monkeypatch.setattr(DS, "plans", few)
    s = _settings("direct")
    if fmt:
        s["dac"]["format"] = fmt
    return [p for p in few(meas, s, l1_dbfs=0.0)]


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


def _words(part, volts, channel, source, then, least=""):
    return DS.PEAK_WORDS.format(part=part, least=least, volts=volts, channel=channel, limit=40.0,
                                source=DS.PEAK_SOURCE_WORDS[source].format(when=WHEN), then=DS.PEAK_THEN_WORDS[then])


ADVICE = ("Lower the DAC's output level, or put an attenuator after the DAC and enter its loss under Probe / preamp gain "
          "on the Signal path page. Then run the DAC check again.")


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
        c, v, source, by_pilot = DS.peak_on_inputs(plan, sent, full)
        assert v == pytest.approx(l2 * math.sqrt(2) * r) and DS.over_stop_point(v) is over and not by_pilot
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
    assert e.value.words == _words("The 997 Hz tone at −1 dBFS", f"{v:.3g}", "L", "check", "before")
    assert e.value.details["peakV"] == pytest.approx(v, abs=1e-3) and e.value.details["part"] == "t1"
    assert b.plays == [] and b.asked == [] and b.qa.input_over is None      # nothing played, nobody asked


def test_the_refusal_in_full():
    plan = next(p for p in DS.plans("dac", _settings("direct"), l1_dbfs=0.0) if p.name == "ladder:0")
    r = DS.peak_refusal(plan, ("L", 45.25, "check", False), "before", WHEN)
    assert r.words == ("The 997 Hz tone at 0 dBFS would put 45.2 V peak on IN L. The limit is 40 V peak. The figure "
                       f"comes from the DAC's full-scale voltage as the DAC check of {WHEN} measured it. Nothing played. "
                       "Lower the DAC's output level, or put an attenuator after the DAC and enter its loss under Probe "
                       "/ preamp gain on the Signal path page. Then run the DAC check again.")
    assert "as the last DAC check measured it" in DS.peak_refusal(plan, ("R", 45.25, "check", False), "before").words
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
    assert e.value.words.startswith("The 997 Hz tone at −1 dBFS would put ")
    assert e.value.words.endswith("as an earlier signal of this run measured it. The signal was not played, and the "
                                  "stream to the DAC was stopped. " + ADVICE)
    assert len(b.plays) == 1 and b.qa.input_over is None          # t20 alone played; t1 never started


@pytest.mark.parametrize("route", ("computer", "person"))
def test_files_a_span_that_clipped_on_24_dbv_its_pilot_whole_is_refused_by_the_pilot_before_any_record_more(
        monkeypatch, tmp_path, route):
    """The check's L2 passes (the span is on the range it predicts, +24 dBV, where the input clips first and a record past
    40 V can't be seen); the DAC was turned up since. The span clipped on the signal after the header, its pilot read
    whole: the pilot's figure refuses the part (the hookup's latch set) before any record more. main's next record, on
    +36 dBV, would have stopped it; the look the record owes is never taken before the pilot is judged."""
    ps = _parts(monkeypatch, ("t1",))
    l2 = _rms_for(STOP + 0.5, ps[0])
    # on the person's route the analyzer's relays take long enough that the span stays where the onset was heard
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=l2 / 2.2, settle_s=0.02 if route == "computer" else 0.3)
    ranges = []
    was = b.qa.set_input_range

    def spy(r):
        ranges.append(int(r))
        return was(r)
    monkeypatch.setattr(b.qa, "set_input_range", spy)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["source"] == "pilot" and e.value.details["started"] is True
    assert b.qa.input_over is not None and b.qa.input_over["predicted"] is True
    assert ranges[-1] == 24 and 30 not in ranges and 36 not in ranges
    if route == "computer":
        assert b.halts == [1] and not b.player._running         # halted at once, after its one play
    else:
        assert b.asked == [1]


@pytest.mark.parametrize("route", ("computer", "person"))
def test_files_a_span_that_clipped_on_24_dbv_owes_a_look_on_30_dbv_before_a_further_record_on_24_dbv(monkeypatch,
                                                                                                      tmp_path, route):
    """As above, the pilot read 20 % low (its figure passes, and the reading's range from it is +24 dBV again): main's next
    record, the reading on +24 dBV, can't show the limit, so the look on +30 dBV comes first; it reads past the limit,
    and the record's own stop ends the run there."""
    ps = _parts(monkeypatch, ("t1",))
    l2 = _rms_for(STOP + 0.5, ps[0])
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=l2 / 2.2, settle_s=0.02 if route == "computer" else 0.3)
    _pilot_reads_high(monkeypatch, k=0.8)
    span = DS._FileListener._span_pilot_rms
    monkeypatch.setattr(DS._FileListener, "_span_pilot_rms",
                        lambda self, rec, hr: (lambda v: None if v is None else 0.8 * v)(span(self, rec, hr)))
    ranges = []
    was = b.qa.set_input_range

    def spy(r):
        ranges.append(int(r))
        return was(r)
    monkeypatch.setattr(b.qa, "set_input_range", spy)
    with pytest.raises(E.MeasureError) as e:
        b.run()
    assert not isinstance(e.value, DS.Refusal)
    assert "more than the 40 V peak this app lets the analyzer's inputs take" in str(e.value)
    assert b.qa.input_over is not None and b.qa.input_over["peakV"] > STOP
    assert ranges[-1] == 30 and 24 in ranges[:-1]          # the look on +30 dBV, after the span on +24 dBV
    if route == "computer":
        assert b.halts == [1] and not b.player._running
    else:
        assert b.asked == [1]


def test_files_an_earlier_files_pilot_refuses_a_later_part_before_it_is_asked_for(monkeypatch, tmp_path):
    ps = _parts(monkeypatch, ("t20", "t1"))
    l2 = _rms_for(STOP + 0.5, ps[1], True)
    b = Bench(monkeypatch, tmp_path, "person", actual=l2, check=l2 / 1.5)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["part"] == "t1" and e.value.details["source"] == "earlier-pilot"
    assert ("as an earlier file's pilot tone in this run measured it. Do not play this file or any file after it. "
            + ADVICE) in e.value.words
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
    assert e.value.details["part"] == "t1" and " Nothing played. " in e.value.words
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


# ---- the words (B7): one string, its sources and its endings ---------------------------------------------------------

def test_the_words_every_source_and_ending():
    plan = next(p for p in DS.plans("thd", _settings("direct"), l1_dbfs=0.0) if p.name == "t1")
    assert DS.PEAK_THEN_WORDS == {
        "before": "Nothing played.",
        "direct": "The signal was not played, and the stream to the DAC was stopped.",
        "computer": "The file was not played, and no other file plays.",
        "person": "Do not play this file or any file after it.",
        "computer-pilot": "The file had started to play, and the player was stopped at once. The inputs may have had "
                          "more than the limit on them.",
        "person-pilot": "Stop your player now: the file has started to play. The inputs may have had more than the "
                        "limit on them."}
    for source, said in (("pilot", "this file's pilot tone"), ("earlier-pilot", "an earlier file's pilot tone in this run"),
                         ("part", "an earlier signal of this run"), ("signal", "an earlier signal of this run")):
        r = DS.peak_refusal(plan, ("L", 41.0, source, False), "computer", WHEN)
        assert r.words == (f"The 997 Hz tone at −1 dBFS would put 41 V peak on IN L. The limit is 40 V peak. The figure "
                           f"comes from the DAC's full-scale voltage as {said} measured it. The file was not played, and "
                           f"no other file plays. {ADVICE}")
    r = DS.peak_refusal(plan, ("R", 47.2, "pilot-clipped", False), "person-pilot", WHEN)
    assert r.words == ("The 997 Hz tone at −1 dBFS would put at least 47.2 V peak on IN R. The limit is 40 V peak. The "
                       "figure comes from the DAC's full-scale voltage as this file's pilot tone, which clipped the input "
                       "range, measured it. Stop your player now: the file has started to play. The inputs may have had "
                       f"more than the limit on them. {ADVICE}")
    assert r.details["atLeast"] is True and r.details["started"] is True
    # a part named as a person would: one channel, a signal of several tones, the pilot that plays with it
    xt = next(p for p in DS.plans("xtalk", _settings("direct"), l1_dbfs=0.0) if p.name == "xt:997:L:0")
    assert DS.peak_part_words(xt) == "The 997 Hz tone at 0 dBFS, left channel only"
    pair = next(p for p in DS.plans("imd", _settings("direct"), l1_dbfs=0.0) if p.name == "pair:hf")
    assert DS.peak_part_words(pair) == "The signal “Two tones, high-frequency pair”"
    assert DS.peak_part_words(xt, by_pilot=True) == ("The 997 Hz pilot tone at −20 dBFS that plays with the 997 Hz tone "
                                                     "at 0 dBFS, left channel only")
    # the API's code says the same string
    from app import server as SV
    msg = next(x.message for x in SV.DAC_REFUSALS if x.code == "dac_peak_over_limit")
    assert msg == DS.PEAK_WORDS.replace("{least}", "").replace("{limit:g}", "40")


# ---- B1: a refusal after the signal has started does what the record's stop does ------------------------------------

def _pilot_reads_high(monkeypatch, k=1.3):
    """The file's pilot as the span reads it made k times high: the prediction from it passes the stop point where the
    record itself, on a range that shows the limit, stays under it (as a part whose peak comes later than its span)."""
    learn = DS._FileListener._learn_pilot

    def high(self, rec, hr, name):
        learn(self, rec, hr, name)
        self._pilot_fs = {c: (v * k, n, h) for c, (v, n, h) in self._pilot_fs.items()}
    monkeypatch.setattr(DS._FileListener, "_learn_pilot", high)


@pytest.mark.parametrize("route", ("computer", "person"))
def test_a_refusal_after_the_file_has_started_latches_the_inputs_as_the_records_stop_does(monkeypatch, tmp_path, route):
    ps = _parts(monkeypatch, ("t1", "t20"))
    l2 = _rms_for(STOP - 6.0, ps[0])               # 34 V peak on the inputs: under the stop point
    b = Bench(monkeypatch, tmp_path, route, actual=l2, check=None)
    _pilot_reads_high(monkeypatch)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    then = "computer-pilot" if route == "computer" else "person-pilot"
    assert e.value.details["started"] is True and e.value.details["source"] == "pilot"
    assert e.value.words.endswith(DS.PEAK_THEN_WORDS[then] + " " + ADVICE)
    over = b.qa.input_over                         # latched as a record past the limit latches it
    assert over is not None and over["predicted"] is True and over["words"] == e.value.words
    assert over["read"].startswith("IN ") and " was due " in over["read"] and over["read"].endswith(
        "V peak from a file that had started to play")
    assert not b.qa.armed
    if route == "computer":
        assert b.halts == [1]                      # this computer's player stopped at once
    else:
        assert b.asked == [1]                      # no other file asked for


def test_a_refusal_before_anything_played_latches_nothing(monkeypatch, tmp_path):
    ps = _parts(monkeypatch, ("t20", "t1"))
    l2 = _rms_for(STOP + 0.5, ps[1], True)
    b = Bench(monkeypatch, tmp_path, "computer", actual=l2, check=l2)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["started"] is False and b.qa.input_over is None and b.plays == []


# ---- B1, through the controller: the job ends, the hookup as the record's stop leaves it ----------------------------

def _wait_job(c, jid, timeout=120.0):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.01)
    raise AssertionError(c.job_info(jid))


@pytest.fixture
def ctl(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("DAC")
    c.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0}})
    c.connect()
    yield c
    c.shutdown()


def _checked_at(c, l2, l1=-0.5):
    res = {"summary": "", "checks": [], "channels": {"L": {}, "R": {}},
           "dac": {"record": {"l1Dbfs": l1, "l2V": l2}, "paths": [], "l1Dbfs": l1, "l2V": l2}}
    c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), res, None)


def _confirmed(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def _noise_of(monkeypatch, names):
    """A DAC Noise & hum run of these parts of Level & distortion's plans, analysed to a stub."""
    was = E.needs_tone
    monkeypatch.setattr(E, "needs_tone", lambda m, s: False if (m in ST.DAC_CAPABLE and ST.dac_digital(s)) else was(m, s))
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None, **kw: [
        Plan(p.name, p.spec, seconds=0.25, ranges="one", pilots=p.pilots)
        for p in plans("thd", s, l1_dbfs=l1_dbfs) if p.name in names])
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})


def test_a_refusal_once_the_file_had_started_withdraws_the_hookup_alerts_and_ends_the_job(ctl, monkeypatch):
    """Test files this computer plays: the file's own pilot predicts its signal past the stop point once the file has
    started (read high here: _pilot_reads_high). The job ends failed in the refusal's words, which say the file had
    started; the hookup is withdrawn and the input-limit alert raised, as a record past the limit does; nothing more
    plays."""
    import dac.sim.presets as PR
    _noise_of(monkeypatch, ("t1", "t20"))
    monkeypatch.setitem(E.ACQUIRE, "noise", lambda ctx: DS.acquire(ctx, "noise"))
    fs_v = 29.4                                    # t1 at -1.5 dBFS: 35 V peak, under the stop point

    def fitted(make):
        def made():
            dac = make()
            dac.full_scale_v = fs_v
            return dac
        return made
    monkeypatch.setattr(PR, "DEMO_DACS", [(dev, fitted(mk)) for dev, mk in PR.DEMO_DACS])
    _pilot_reads_high(monkeypatch)
    ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer", "acquisitionS": 0.25},
                        "analyzer": {"rate": 192000}})
    _checked_at(ctl, fs_v * 10 ** (-0.5 / 20))
    _confirmed(ctl)
    j = _wait_job(ctl, ctl.run("noise", show=False)["id"])
    assert j["state"] == "failed", j
    assert j["error"].endswith(DS.PEAK_THEN_WORDS["computer-pilot"] + " " + ADVICE), j["error"]
    assert not ctl.hookup_info()["confirmed"]
    assert "inputLimit" in ctl.alerts and "was due" in ctl.alerts["inputLimit"]["where"]
    assert any(e["text"].startswith("Hookup withdrawn: IN ") and "from a file that had started to play" in e["text"]
               for e in ctl.log())
    played = [e for e in ctl.log() if "simulated player plays" in e["text"] or "plays file" in e["text"]]
    assert len(played) <= 1                        # file 2 never played
    # the window's banner heads it as worked out, not read, naming the part refused (the file that started may be a
    # quieter one): its head comes with the alert
    from pathlib import Path
    assert ctl.alerts["inputLimit"]["head"] == ("Playback had started. The pilot tone shows that the 997 Hz tone at "
                                                "−1.5 dBFS would exceed the input limit.")
    pages = (Path(__file__).resolve().parent.parent / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert "al.inputLimit.head" in pages and "A file that had started to play would pass" not in pages


def test_the_words_about_the_peak_before_play_say_what_happens():
    """The API's errors table: a test file may already have started when its pilot is judged; the help says how the
    full scale is taken, what the record after a clip is for, and when a wrong cabling is said."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    api = (root / "docs" / "api.md").read_text(encoding="utf-8")
    row = next(ln for ln in api.splitlines() if ln.startswith("| 409 | `dac_peak_over_limit`"))
    assert "it is not played" not in row and "may already have started when its pilot is judged" in row
    help_ = (root / "app" / "ui" / "help.json").read_text(encoding="utf-8")
    for gone in ("as this run, or else the DAC check, measured it", "so its stop sees an excess there too",
                 "before anything is saved"):
        assert gone not in help_, gone
    for said in ("the larger of the two figures on each input", "so that an excess that lasts is seen",
                 "The analyzer checks the cabling of each step before it measures."):
        assert said in help_, said


def test_a_refusal_before_anything_played_keeps_the_hookup_and_ends_a_recipe_at_its_step(ctl, monkeypatch):
    """The audio-device route, the check's figure past the stop point: the first step's run is refused before anything
    plays. The hookup stays confirmed and no alert is raised; the whole recipe ends there, its second step never run
    (a recipe's step that can't run is otherwise kept as couldn't run, and the rest goes on)."""
    _noise_of(monkeypatch, ("t1",))
    tries = []
    monkeypatch.setitem(E.ACQUIRE, "noise", lambda ctx: (tries.append(1), DS.acquire(ctx, "noise"))[1])
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"},
                        "dac": {"source": "Audio device", "device": "sim-slow-filter", "acquisitionS": 0.25}})
    _checked_at(ctl, 40.0)
    _confirmed(ctl)
    rid = ctl.save_recipe({"name": "Two runs", "session": {"dut": "device"},
                           "steps": [{"meas": "noise", "name": "First"}, {"meas": "noise", "name": "Second"}]},
                          None, "replace")["id"]
    j = _wait_job(ctl, ctl.run_recipe(rid, show=False)["id"])
    assert j["state"] == "failed", j
    assert " Nothing played. " in j["error"] and j["error"].startswith("The 997 Hz tone at −1.5 dBFS would put ")
    assert tries == [1]                            # the second step never ran
    assert ctl.hookup_info()["confirmed"] and "inputLimit" not in ctl.alerts
    assert not any("Step 2" in e["text"] for e in ctl.log())


def test_the_384_khz_checks_dac_part_ends_on_a_peak_refusal_and_keeps_nothing(tmp_path, monkeypatch):
    """Part 2 of the 384 kHz check: a DAC part refused for its peak at 384 kHz is not kept as 'not heard at 384 kHz' (a
    failure the check keeps, the job going on): the check ends there in the refusal's words, nothing saved."""
    from app import check384 as CK
    import test_check384_flow as F
    for k, v in (("QUIET_RECORD_S", 0.35), ("STREAM_S", 1.0), ("RANGES", (0, 18, 42))):
        monkeypatch.setattr(CK, k, v)
    c = F._make(tmp_path)
    try:
        F._dac_ready(c)
        real = DS.acquire

        def acquire(ctx, meas):
            if int(ctx.qa.sample_rate) == CK.RATE:
                raise DS.Refusal(DS.CODE_PEAK, "Refused for its peak.")
            return real(ctx, meas)
        monkeypatch.setattr(DS, "acquire", acquire)
        j = F._run(c, "dac")
        assert j["state"] == "failed" and "Refused for its peak." in (j.get("error") or ""), j
        assert not ((CK.kept(c.store, "FAKE_0001") or {}).get("dac"))
    finally:
        c.shutdown()


# ---- B5: the DAC check belongs to the analyzer's input wiring --------------------------------------------------------

def test_a_dac_check_made_with_unbalanced_inputs_is_not_a_balanced_runs_and_it_asks_for_the_check_again(ctl):
    """A check made with unbalanced inputs (one leg of a balanced DAC reads half of what balanced inputs then see): with
    the inputs balanced, nothing of it is taken, not its levels nor the prediction from them, and the run asks for the
    DAC check again in the program's own words; the same check stands again once the inputs are unbalanced. A check
    whose record says no wiring counts as made with unbalanced inputs."""
    from app.controller import ApiError
    ctl.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter"}, "path": {"mode": "Unbalanced"}})
    _checked_at(ctl, 30.0)
    with ctl.lock:
        assert ctl._dac_levels(ctl.settings)["l2V"] == 30.0
    ctl.patch_settings({"path": {"mode": "Balanced"}})
    with ctl.lock:
        assert ctl._dac_levels(ctl.settings) is None and ctl._dac_last(ctl.settings) is None
        why = ctl._dac_not_checked("thd", ctl.settings)
        say = ctl._dac_not_checked_say(ctl.settings)
    assert "was made with unbalanced inputs, so its maximum input level and the path aren't known for the DAC as set up " \
           "now. Run the DAC check again as it is set up" in why
    assert say.startswith("Not run: this DAC has not been checked as it is set up now, at ")
    dac = ctl.state()["dac"]
    assert dac["checkedWords"].startswith("Not checked as set up now: this project's DAC check for “")
    assert "was made with unbalanced inputs, so the path and the maximum input level are not known here." in dac["checkedWords"]
    _confirmed(ctl)
    with pytest.raises(ApiError) as e:
        ctl.run("thd", show=False)
    assert e.value.code == "dac_not_checked"
    # a check made with balanced inputs is the balanced runs' own, and not the unbalanced ones'
    _checked_at(ctl, 15.0)
    with ctl.lock:
        assert ctl._dac_levels(ctl.settings)["l2V"] == 15.0
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    with ctl.lock:
        assert ctl._dac_levels(ctl.settings)["l2V"] == 30.0
    # a saved check whose settings say no input wiring: unbalanced
    s = json.loads(json.dumps(ctl.settings))
    s["path"].pop("mode", None)
    with ctl.lock:
        assert ctl._dac_key(s) == ctl._dac_key(ctl.settings)


def _checked_failing(c, l2, l1=-0.5, path="Sample rate"):
    res = {"summary": "", "checks": [], "channels": {"L": {}, "R": {}},
           "dac": {"record": {"l1Dbfs": l1, "l2V": l2}, "paths": [{"name": path, "word": "failed"}], "l1Dbfs": l1,
                   "l2V": l2}}
    return c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), res, None)


def test_a_newer_failed_check_with_the_other_wiring_is_not_undone_by_an_older_pass(ctl):
    """A check with unbalanced inputs passes; a check of the same DAC, output and format with balanced inputs fails its
    sample-rate test; the project goes back to unbalanced inputs. The newest check of that DAC as set up failed, so the
    run is refused as main refuses after a failed check, in main's words; a pass with the other wiring never stands for
    a balanced run, and the unbalanced pass stands again once a newer unbalanced check passes."""
    from app.controller import ApiError
    ctl.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter"}, "path": {"mode": "Unbalanced"}})
    _checked_at(ctl, 30.0)
    ctl.patch_settings({"path": {"mode": "Balanced"}})
    _checked_failing(ctl, 30.0)
    failed_id = ctl.session.runs[-1]["id"]
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    with ctl.lock:
        why = ctl._dac_not_checked("thd", ctl.settings)
        say = ctl._dac_not_checked_say(ctl.settings)
        dev, fmt = ctl._dac_ident(ctl.settings)
        dev = ctl._dac_device_name(ctl.settings) or dev
    assert why is not None and why.startswith(f"the last DAC check for “{dev}” at {fmt}, run {failed_id}")
    assert why.endswith("failed its path check (Sample rate), so a measurement through that path would be of the path. "
                        "Put right what it found, then run the DAC check again.")
    assert say == (f"Not run: the last DAC check at {fmt} failed (Sample rate). Put right what it found, then open DAC: "
                   "device and path and press Run.")
    _confirmed(ctl)
    with pytest.raises(ApiError) as e:
        ctl.run("thd", show=False)
    assert e.value.code == "dac_not_checked"
    # a check that could not be made with balanced inputs, newer than every check: refused with unbalanced ones too
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    _checked_at(ctl, 30.0)
    with ctl.lock:
        assert ctl._dac_not_checked("thd", ctl.settings) is None
        bal = json.loads(json.dumps(ctl.settings))
        bal["path"]["mode"] = "Balanced"
        import time
        time.sleep(1.1)
        from app import controller as C
        ctl._dac_check_failed[ctl._dac_key(bal)] = (C._now(), "the DAC was not heard")
        why = ctl._dac_not_checked("thd", ctl.settings)
    assert why is not None and "could not be made (the DAC was not heard)" in why


def test_a_dsd_comparison_across_rates_takes_only_runs_made_with_the_same_input_wiring():
    """S10's table across DSD rates gathers the project's earlier DSD runs of the DAC as set up: 2 V on one leg at DSD64
    with unbalanced inputs is never set beside 4 V across the pair at DSD128 with balanced inputs (a 6.02 dB that is
    the wiring's, not the rate's); each wiring's runs are its own, and a run that says no wiring counts as unbalanced."""
    import types
    from app.controller import Controller
    runs = [{"id": "u", "meas": "thd"}, {"id": "b", "meas": "thd"}]
    fig = {"u": {"2822400": {"sacdV": {"L": 2.0, "R": 2.0}}}, "b": {"5644800": {"sacdV": {"L": 4.0, "R": 4.0}}}}
    rig = {"u": "bench|Unbalanced", "b": "bench|Unbalanced|in balanced"}

    def stub(wiring):
        return types.SimpleNamespace(
            session=types.SimpleNamespace(runs=runs),
            _dac_run_read=lambda sess, rid: ("when", {"dac": {"record": {"dsdRateFigures": fig[rid]}}},
                                             ("sim-dsd", "DSD64", rig[rid])),
            _dac_key=lambda s: ("sim-dsd", "DSD64", "bench|Unbalanced" + ("|in balanced" if wiring == "balanced" else "")))
    for wiring, rate, volts in (("unbalanced", "2822400", 2.0), ("balanced", "5644800", 4.0)):
        got = Controller._dac_dsd_rates(stub(wiring), {})
        assert set(got) == {rate} and got[rate]["sacdV"] == {"L": volts, "R": volts}, (wiring, got)


# ---- B2: the pilot is charged where it plays ---------------------------------------------------------------------------

def test_the_pilot_is_charged_on_both_inputs_with_each_inputs_own_gain():
    """A part that drives one channel, the header's pilot on both at -20 dBFS: IN R behind +26 dB of gain takes the
    pilot at 50 V where the part's own signal puts 22 V on IN L; a part of digital silence still plays its pilot."""
    s = _settings("direct")
    xt = next(p for p in DS.plans("xtalk", s, l1_dbfs=0.0) if p.name == "xt:997:L:0")
    sent = signals.make(xt.spec)
    full = {"L": (25.0, "check"), "R": (25.0 * 10 ** (26 / 20), "check")}
    c, v, _, by_pilot = DS.peak_on_inputs(xt, sent, full, pilot=True)
    assert c == "R" and by_pilot and v == pytest.approx(25.0 * 10 ** (26 / 20) * 0.1)
    assert DS.over_stop_point(v)
    c, v, _, by_pilot = DS.peak_on_inputs(xt, sent, full)          # no pilot: its own channel alone
    assert c == "L" and not by_pilot and not DS.over_stop_point(v)
    # an all-zero part between pilots (the audio-device route) with +40 dB before the inputs: 3 V RMS full scale
    zero = next(p for p in DS.plans("dac", s, l1_dbfs=0.0) if p.name == "zero:codes")
    assert zero.pilots
    fs_in = 3.0 * math.sqrt(2) * 100.0
    c, v, _, by_pilot = DS.peak_on_inputs(zero, signals.make(zero.spec), {"L": (fs_in, "check"), "R": (fs_in, "check")})
    assert by_pilot and v == pytest.approx(42.43, abs=0.01) and DS.over_stop_point(v)


def test_a_run_of_silence_between_pilots_is_refused_for_its_pilot_before_anything_plays(monkeypatch, tmp_path):
    _parts(monkeypatch, ("zero:codes",), meas="noise")
    b = Bench(monkeypatch, tmp_path, "direct", actual=3.0, check=3.0, ext=40.0)
    with pytest.raises(DS.Refusal) as e:
        b.run("noise")
    assert e.value.words.startswith("The 997 Hz pilot tone at −20 dBFS that plays with the signal “Silence (all-zero "
                                    "codes)” would put 42.4 V peak on IN ")
    assert b.plays == []


# ---- B3: a pilot that clipped gives a lower bound; the first record that did not clip gives the figure ----------------

# (this computer's player only: the person's span is put on the range the pilot's onset was heard on, which holds it)
def test_a_clipped_pilot_bound_refuses_a_part_still_to_come_at_once(monkeypatch, tmp_path, route="computer"):
    """The check (25 V RMS) passes both parts; the DAC was turned up to 45 V RMS since. t20's span, on +12 dBV as the check
    predicts, clips on its own pilot: the full scale is at least +12 dBV's clip over the pilot's -20 dB, about 60 V,
    which puts t1, still to come, past the stop point: the run ends there, t20's file having started."""
    _parts(monkeypatch, ("t20", "t1"))
    b = Bench(monkeypatch, tmp_path, route, actual=45.0, check=25.0)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    then = "computer-pilot" if route == "computer" else "person-pilot"
    assert e.value.details["part"] == "t1" and e.value.details["source"] == "pilot-clipped", e.value.words
    assert e.value.details["atLeast"] is True and e.value.details["started"] is True
    assert e.value.words.startswith("The 997 Hz tone at −1 dBFS would put at least ")
    assert "as this file's pilot tone, which clipped the input range, measured it. " + DS.PEAK_THEN_WORDS[then] \
        in e.value.words
    assert 40.46 < e.value.details["peakV"] < 56.7             # a lower bound: under the 56.7 V t1 would put there
    assert b.qa.input_over is not None and b.qa.input_over["predicted"] is True
    if route == "computer":
        assert b.halts == [1]
    else:
        assert b.asked == [1]


def test_after_a_clipped_pilot_the_parts_own_reading_gives_the_full_scale_for_the_files_after_it(monkeypatch, tmp_path,
                                                                                                    route="computer"):
    """The check (14 V RMS) passes; the DAC is at 40 V RMS. t20's span on +6 dBV clips on its pilot: the bound (about 30 V)
    passes t1, so the run goes on as before, and t20's reading, on a range that holds it, shows the full scale: t1 is
    refused from it before it is asked for or played."""
    _parts(monkeypatch, ("t20", "t1"))
    b = Bench(monkeypatch, tmp_path, route, actual=40.0, check=14.0)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["part"] == "t1" and e.value.details["source"] == "signal", e.value.words
    assert e.value.details["started"] is False and e.value.details["peakV"] == pytest.approx(50.4, rel=0.03)
    assert "as an earlier signal of this run measured it. " + DS.PEAK_THEN_WORDS[route] in e.value.words
    assert b.qa.input_over is None
    assert (b.halts == [] and len(b.plays) == 1) if route == "computer" else b.asked == [1]


def _transient_on_the_pilot(mp, volts_over=3.3, after_s=0.4, size=3.0):
    """The simulated DAC with one short transient of `size` volts on a crest of the first file's pilot, after_s into it
    (the first sample past volts_over is its onset)."""
    from dac.sim.dac import SimulatedDac
    real, state = SimulatedDac.volts, {}

    def volts(self, ch, fs, t0, n):
        v = np.asarray(real(self, ch, fs, t0, n), float)
        if "at" not in state and ch == "L":
            on = np.flatnonzero(np.abs(v) > volts_over)
            if on.size:
                k0 = on[0] + int(after_s * fs)
                state["at"] = t0 + (k0 + int(np.argmax(v[k0:k0 + int(fs / 997.0) + 1]))) / fs
        if "at" in state:
            v = v + (np.abs(float(t0) + np.arange(n) / fs - state["at"]) < 0.00015) * size
        return v
    mp.setattr(SimulatedDac, "volts", volts)
    return state


def test_a_transient_on_the_pilots_crest_gives_no_bound_and_the_run_goes_on_as_on_main(monkeypatch, tmp_path):
    """A 35 V peak DAC (its check agrees) plays t20's file: its pilot, 3.5 V peak, is read on +12 dBV, and one 3 V
    transient on a crest clips the range. That is no pilot over the range: no bound is taken (it would say at least
    60 V, and refuse t1, a fine 31 V), and the run goes on as on main."""
    _parts(monkeypatch, ("t20", "t1"))
    state = _transient_on_the_pilot(monkeypatch)
    fs_v = 35.0 / math.sqrt(2)
    b = Bench(monkeypatch, tmp_path, "computer", actual=fs_v, check=fs_v)
    raw = b.run()
    assert state and [p["name"] for p in raw.meta["parts"]] == ["t20", "t1"] and b.qa.input_over is None


def _listener(fs=48000, ext=(0.0, 0.0)):
    from types import SimpleNamespace
    lst = DS._FileListener.__new__(DS._FileListener)
    lst.fs, lst._pilot_fs = fs, {}
    lst.qa = SimpleNamespace(ext_db=ext, calibration=None, input_range=12, sample_rate=fs)
    return lst


def _pilot_record(left, right, fs=48000, full=5.0):
    """A record of the header's pilot (1 s at 997 Hz, from 0.2 s on, ending at its falling edge), each input's volts
    given as a function of time, clipped at the record's full scale `full` as the analyzer's converter clips them."""
    from types import SimpleNamespace
    n = int(1.4 * fs)
    t = np.arange(n) / fs
    on = (t >= 0.2) & (t < 1.2)
    x = {c: np.clip(np.where(on, f(t), 0.0), -full, full) for c, f in (("L", left), ("R", right))}
    peak = max(float(np.max(np.abs(v))) for v in x.values())
    rec = SimpleNamespace(left=x["L"], right=x["R"], overloaded=peak >= full * 0.999, adc_peak_fraction=peak / full,
                          input_range=12)
    return rec, SimpleNamespace(pilot_end=int(1.2 * fs))


def test_a_clipped_pilot_gives_a_bound_only_where_it_truly_clipped_each_input_on_its_own():
    """The bound is taken on an input only where its pilot reached the record's full scale on both polarities in most of
    its cycles; a clean input's pilot gives its own figure beside it; a transient on one crest, or an offset that clips
    one polarity only, gives nothing on that input (its part's own reading gives it later, as on main)."""
    w = 2 * np.pi * 997.0
    full = 5.0
    sine = lambda a, dc=0.0: (lambda t: a * np.sin(w * t) + dc)                    # noqa: E731
    spike = lambda a: (lambda t: a * np.sin(w * t) + (np.abs(t - 0.70025) < 0.00015) * 3.0)   # noqa: E731
    for left, want_l in ((sine(2 * full), "pilot-clipped"), (spike(3.5), None), (sine(3.0, 2.6), None)):
        lst = _listener()
        rec, hr = _pilot_record(left, sine(2.5), full=full)
        assert rec.overloaded
        lst._clipped_bound(rec, hr, "t20")
        got = {c: (round(v, 1), how) for c, (v, _, how) in lst._pilot_fs.items()}
        assert got.get("R") == (25.0, "pilot"), got                  # 2.5 V peak at -20 dBFS: 25 V full scale
        if want_l is None:
            assert "L" not in got, got
        else:
            assert got["L"] == (50.0, "pilot-clipped"), got          # at least the full scale over -20 dB


def test_the_pilots_figure_for_the_prediction_is_its_own_line_not_the_records_broadband_level():
    """At 192 kHz a 3 V peak pilot beside 3 V peak of 50 kHz (a DSD converter's ultrasonic noise, out of the audio band):
    the full scale from the pilot is 30 V, its own line's, not 42.4 V from the record's whole level; the pilot's level
    for the range (_span_pilot_rms, main's) is as it was."""
    w = 2 * np.pi * 997.0
    fs = 192000
    lst = _listener(fs)
    noisy = lambda t: 3.0 * np.sin(w * t) + 3.0 * np.sin(2 * np.pi * 50000.0 * t)       # noqa: E731
    rec, hr = _pilot_record(noisy, lambda t: 3.0 * np.sin(w * t), fs=fs, full=100.0)
    lst._learn_pilot(rec, hr, "t1")
    assert lst._pilot_fs["L"][0] == pytest.approx(30.0, rel=0.01) and lst._pilot_fs["R"][0] == pytest.approx(30.0, rel=0.01)
    assert lst._span_pilot_rms(rec, hr) == pytest.approx(3.0, rel=0.01)        # the broadband level, for the range


def test_dsd_files_a_parts_own_reading_after_a_clipped_pilot_gives_the_full_scale_at_0_db_sacd(monkeypatch):
    """A DSD test file whose pilot clipped: the part's own reading, a clean -60 dB SA-CD tone of 35 mV peak, shows 70 V
    peak at full modulation; 0 dB SA-CD is half of that, as on the audio-device route, so the 0 dB SA-CD tone to come is
    worked out at 35 V, not 70 V."""
    from types import SimpleNamespace
    from dac import pathcheck as PC
    lst = _listener()
    lst._pilot_fs = {"L": (1.0, "dsd:t20", "pilot-clipped")}
    monkeypatch.setattr(PC, "full_scale_per_channel", lambda part: {"L": 0.035 / 0.0005 / math.sqrt(2.0)})
    lst._learn_from_signal(SimpleNamespace(spec=SimpleNamespace(fmt="dsd")), "dsd:t60")
    assert lst._pilot_fs["L"] == (pytest.approx(35.0), "dsd:t60", "signal")
    lst._learn_from_signal(SimpleNamespace(spec=SimpleNamespace(fmt="pcm")), "t60")     # PCM: full scale as read
    assert lst._pilot_fs["L"][0] == pytest.approx(70.0)


class _Q:
    """An analyzer as limit_look sees it: each record clipped or not as told, its range changes kept."""

    def __init__(self, rng, clip):
        self.input_range, self.sample_rate, self.calibration, self.input_over = rng, 48000, None, None
        self.ranges, self.clip = [], clip

    def set_input_range(self, r):
        self.ranges.append(int(r))
        self.input_range = int(r)

    def record(self, n):
        from types import SimpleNamespace
        return SimpleNamespace(left=np.zeros(n), right=np.zeros(n), overloaded=self.clip(self.input_range),
                               input_range=self.input_range, over_input=False)


def test_the_look_after_a_clip_on_a_range_that_cannot_show_the_limit():
    from dac import run as R
    assert [r for r in (0, 6, 12, 18, 24, 30, 36, 42) if R.shows_limit(_Q(0, None), r)] == [30, 36, 42]
    for rng in (0, 6, 12, 18, 24):
        q = _Q(rng, lambda r: r < 30)
        held, changed = [], []
        R.limit_look(q, q.record(4096), held.append, lambda: changed.append(1))
        assert q.ranges == [30, rng] and len(held) == 1 and held[0].input_range == 30 and changed == [1]
    for rng in (30, 36, 42):                         # a range that shows the limit: no look
        q = _Q(rng, lambda r: True)
        R.limit_look(q, q.record(4096), lambda g: None)
        assert q.ranges == []
    q = _Q(12, lambda r: False)                       # nothing clipped: no look
    R.limit_look(q, q.record(4096), lambda g: None)
    assert q.ranges == []

    def stop(g):                                      # the look read past the limit: the stop, the range left there
        q.input_over = {"words": "past"}
        raise R.InputOver(q.input_over)
    q = _Q(18, lambda r: r < 30)
    with pytest.raises(R.InputOver):
        R.limit_look(q, q.record(4096), stop)
    assert q.ranges == [30]


def test_the_runner_looks_after_a_reading_that_clipped_before_its_retake_one_range_up(monkeypatch):
    """The audio-device route: a reading that clipped on +18 dBV is retaken one range up, on +24 dBV, which can't show the
    limit either: a look on +30 dBV comes before the retake, the range then put back to +24 dBV. Where the retake is on
    a range that shows the limit, it is the look: nothing before it."""
    from dac import run as R
    looks = []
    real = R.limit_look

    def spy(qa, rec, held, changed=None, back=None):
        if getattr(rec, "overloaded", False) and int(rec.input_range) < 30:
            looks.append(int(rec.input_range))
        return real(qa, rec, held, changed, back)
    monkeypatch.setattr(R, "limit_look", spy)
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=FS, settle_s=0.0, relock_s=0.0)
    qa.connect()
    seq = []
    was = qa.set_input_range
    monkeypatch.setattr(qa, "set_input_range", lambda r: (seq.append(int(r)), was(r))[1])
    runner = R.Runner(qa, object())
    rec = type("Rec", (), {"overloaded": True, "input_range": 18, "left": np.zeros(8), "right": np.zeros(8)})()
    qa.set_input_range(24)
    seq.clear()
    runner._look_due = rec
    assert runner._look_before() and looks == [18] and seq == [30, 24] and runner._look_due is None
    qa.set_input_range(30)
    seq.clear()
    runner._look_due = rec
    assert not runner._look_before() and seq == [] and runner._look_due is rec     # the record on +30 dBV is the look
    runner._record(4096)
    assert seq == [] and looks == [18] and runner._look_due is None
    qa.close()


# ---- the look never delays a record that already shows the limit -------------------------------------------------------

def _played_on(mp, step=None, burst=None):
    """The simulated DAC as the test hears it: each render's first frame on the DAC's time base (the list returned), its
    level stepped up step = (from when, by how much), and a 45 V peak burst of 20 ms at `burst` (seconds on that base)."""
    from dac.sim.dac import SimulatedDac
    first = []
    real = SimulatedDac.volts

    def volts(self, ch, fs, t0, n):
        v = np.asarray(real(self, ch, fs, t0, n), float)
        t = float(t0) + np.arange(n) / fs
        if ch == "L":
            first.append(float(t0))
        if step is not None:
            v = v * np.where(t >= step[0], step[1], 1.0)
        if burst is not None:
            v = v + ((t >= burst) & (t < burst + 0.02)) * 45.0 * np.sin(2 * np.pi * 1000.0 * t)
        return v
    mp.setattr(SimulatedDac, "volts", volts)
    return first


def _records(mp, b, first):
    """Each record of the run: (range, frames, clipped, its first frame on the DAC's time base). The DAC plays on while
    the analyzer waits for its relays (300 ms here), as a real one does: the analyzer's time is the simulated source's,
    and its waits run that on (nothing here depends on the computer's clock or how busy it is)."""
    fake, qa = b.fake, b.qa
    rec = qa.record

    def waits(s):
        if s > 0:
            fake.source_time_s += s

    def record(n, *a, **k):
        k0 = len(first)
        r = rec(n, *a, **k)
        log.append((int(r.input_range), int(n), bool(r.overloaded), first[k0] if len(first) > k0 else None))
        return r
    log = []
    mp.setattr(qa, "clock", lambda: float(fake.source_time_s))
    mp.setattr(qa, "_sleep", waits)
    qa._input_changed_at = float(fake.source_time_s)            # (the last change of range on that time from here)
    mp.setattr(qa, "record", record)
    return log


def _timed_run(tmp, route, names, actual, check, *, main=False, step=None, burst=None, settle=0.0):
    """One run on a fresh bench: (its records, the Raw or the error it ended with, the bench). main: as main took its
    records (no look after a clip: none of them can see one)."""
    from dac import run as R
    with pytest.MonkeyPatch.context() as mp:
        _parts(mp, names)
        first = _played_on(mp, step, burst)
        b = Bench(mp, tmp, route, actual=actual, check=check, settle_s=0.3)
        if settle is not None:
            b.s["dac"]["settleS"] = float(settle)
        log = _records(mp, b, first)
        if main:
            mp.setattr(R, "shows_limit", lambda qa, rng: True)
        try:
            got = b.run()
        except E.MeasureError as e:
            got = e
        return log, got, b


def _same_records(got, want):
    assert [r[:3] for r in got] == [r[:3] for r in want]
    assert all(abs(g[3] - w[3]) < 0.01 for g, w in zip(got, want)), (got, want)


def test_files_a_reading_on_42_dbv_after_a_clipped_pilot_is_the_look_taken_when_main_took_it(tmp_path):
    """This computer plays t20; its span, on +6 dBV as the check (14 V) predicts, clips on its pilot (the DAC is at 40 V).
    main's next record was the reading on +42 dBV, a range that shows the limit: it is the look, taken exactly when main
    took it, nothing before it. A 45 V burst 200 ms into that record stops the run as on main; before, a look on +30 dBV
    and two waits for the relays came first and the burst fell between records, unseen."""
    want, got, _ = _timed_run(tmp_path / "main", "computer", ("t20",), 40.0, 14.0, main=True)
    assert not isinstance(got, Exception) and want[0][0] == 6 and want[0][2] and want[1][0] == 42
    log, got, _ = _timed_run(tmp_path / "now", "computer", ("t20",), 40.0, 14.0)
    assert not isinstance(got, Exception)
    _same_records(log, want)                          # no record more, none later
    log, got, b = _timed_run(tmp_path / "burst", "computer", ("t20",), 40.0, 14.0, burst=want[1][3] + 0.2)
    assert isinstance(got, E.MeasureError) and not isinstance(got, DS.Refusal), got
    assert "more than the 40 V peak this app lets the analyzer's inputs take" in str(got)
    assert b.qa.input_over is not None and b.qa.input_over["peakV"] > STOP and log[-1][0] == 42


def test_files_with_the_wait_to_settle_the_reading_after_a_clipped_pilot_still_fits_its_file(tmp_path):
    """As above with the wait for the input to settle (the file holds that much more signal): the play's records are
    main's, one play, the reading taken whole in it."""
    want, _, _ = _timed_run(tmp_path / "main", "computer", ("t20",), 40.0, 14.0, main=True, settle=None)
    log, got, b = _timed_run(tmp_path / "now", "computer", ("t20",), 40.0, 14.0, settle=None)
    assert not isinstance(got, Exception) and len(b.plays) == 1
    assert b.s["dac"]["settleS"] > 0 and got.meta.get("settleS", 0) > 0
    _same_records(log, want)


def test_direct_a_retake_on_30_dbv_after_a_reading_clipped_on_24_dbv_is_the_look_taken_when_main_took_it(tmp_path):
    """The audio-device route: t1's range is +24 dBV; the DAC's level rises 3.5 dB just before the reading, which clips, and
    is taken again one range up, on +30 dBV, a range that shows the limit: that retake is the look, taken when main took
    it. A 45 V burst 200 ms into it stops the run as on main."""
    plain, _, _ = _timed_run(tmp_path / "plain", "direct", ("t1",), 13.0, 13.0, main=True)
    assert plain[-1][0] == 24
    step = (plain[-1][3] - 0.05, 1.5)                  # just before the reading's record
    want, got, _ = _timed_run(tmp_path / "main", "direct", ("t1",), 13.0, 13.0, main=True, step=step)
    assert not isinstance(got, Exception)
    assert [r[0] for r in want[-2:]] == [24, 30] and want[-2][2] and not want[-1][2]
    log, got, _ = _timed_run(tmp_path / "now", "direct", ("t1",), 13.0, 13.0, step=step)
    assert not isinstance(got, Exception)
    _same_records(log, want)
    log, got, b = _timed_run(tmp_path / "burst", "direct", ("t1",), 13.0, 13.0, step=step, burst=want[-1][3] + 0.2)
    assert isinstance(got, E.MeasureError) and not isinstance(got, DS.Refusal), got
    assert b.qa.input_over is not None and b.qa.input_over["peakV"] > STOP and log[-1][0] == 30


# ---- a look is a disturbance of the wait to settle ---------------------------------------------------------------------

class _Clocked(_Q):
    """_Q on a clock of its own: a record takes its length, a change of range the relays' 0.3 s; every record and change
    kept with the clock as it began ("record", range, frames, t) and ("range", range, t)."""

    def __init__(self, rng, clip):
        super().__init__(rng, clip)
        self.t, self.log, self.k = 0.0, [], 0

    def set_input_range(self, r):
        super().set_input_range(r)
        self.t += 0.3
        self.log.append(("range", int(r), self.t))

    def record(self, n):
        from types import SimpleNamespace
        got = SimpleNamespace(left=np.zeros(n), right=np.zeros(n), overloaded=self.clip(self.input_range, self.k),
                              input_range=self.input_range, over_input=False)
        self.log.append(("record", int(self.input_range), int(n), self.t))
        self.k += 1
        self.t += n / self.sample_rate
        return got


def _waiting(clip, n=48000):
    from dac import run as R
    q = _Clocked(12, clip)
    runner = R.Runner(q, object(), settle_s=1.0, clock=lambda: q.t)
    runner._disturbed_at = 0.0                      # a signal started (or the range changed) at 0
    rec, said = runner._reading_record(n)
    reading = next(x for x in q.log if x[0] == "record" and x[2] == n)
    changed = max([x[2] for x in q.log if x[0] == "range" and x[2] <= reading[3]], default=0.0)
    return q, said, reading, changed


def test_a_look_during_the_wait_to_settle_starts_the_wait_again():
    """The wait's last piece clips on +12 dBV, a range that can't show the limit: the look on +30 dBV comes before the
    reading, and the reading's record starts the whole wait after the range is put back, as after any change of range;
    the reading's time (acquiredS) and its age (sinceS) are its own, the look in neither."""
    q, said, reading, changed = _waiting(lambda rng, k: rng < 30 and k == 1)
    assert [x[1] for x in q.log if x[0] == "range"] == [30, 12]          # the look, the range put back
    assert reading[3] - changed >= 1.0 - 1e-9, q.log
    assert said["sinceS"] >= 1.0 - 1e-9 and said["acquiredS"] == pytest.approx(reading[3])
    # the reading itself clipped: its time is still its own (the look it owes comes after it)
    q, said, reading, _ = _waiting(lambda rng, k: rng < 30 and k == 2)
    assert said["acquiredS"] == pytest.approx(reading[3])


def test_the_wait_starts_again_after_a_look_a_bounded_number_of_times():
    """Every piece clips where the limit can't be seen: the wait starts again after a look at most SETTLE_LOOKS_MOST
    times, then the reading is taken, its age said as it is."""
    from dac import run as R
    q, said, reading, changed = _waiting(lambda rng, k: rng < 30)
    looks = len([x for x in q.log if x[0] == "range" and x[1] == 30])
    assert R.SETTLE_LOOKS_MOST <= looks <= 4 * (R.SETTLE_LOOKS_MOST + 1)
    assert said["sinceS"] == pytest.approx(reading[3] - changed, abs=1e-6)


# ---- B4: the larger figure, per channel ----------------------------------------------------------------------------------

def test_the_larger_of_the_runs_own_figure_and_the_checks_for_each_channel(tmp_path):
    assert DS._merged({"L": (29.0, "part")}, {"L": 41.0, "R": 20.0}) == {"L": (41.0, "check"), "R": (20.0, "check")}
    assert DS._merged({"L": (45.0, "part")}, {"L": 41.0, "R": 20.0}) == {"L": (45.0, "part"), "R": (20.0, "check")}
    assert DS._merged({"R": (21.0, "pilot")}, None) == {"R": (21.0, "pilot")}
    # a check with no L2 for both channels together, but one for a channel: that channel's own
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=FS, relock_s=0.0)
    qa.connect()
    s = _settings("direct")
    E.set_bench(qa, s)
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": None, "l2VByChannel": {"L": 30.0, "R": None}}
    assert DS.check_full_scale(ctx, DS.dac_settings(s), "thd") == {"L": pytest.approx(30.0 * math.sqrt(2))}
    qa.close()


def test_direct_a_rolled_off_earlier_part_does_not_lower_the_checks_figure(monkeypatch, tmp_path):
    """An earlier part shows a full scale 3 dB under the check's (a DAC filter rolling it off): the louder part after it
    is judged by the check's larger figure and refused before it plays."""
    ps = _parts(monkeypatch, ("t20", "t1"))
    l2 = _rms_for(STOP + 0.5, ps[1])
    b = Bench(monkeypatch, tmp_path, "direct", actual=l2 * 10 ** (-3 / 20), check=l2)
    # the check alone refuses t1 before anything plays: here the run-wide refusal is taken out to reach the part's own
    monkeypatch.setattr(DS, "_peaks_before", lambda *a, **k: None)
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["part"] == "t1" and e.value.details["source"] == "check"
    assert len(b.plays) == 1                                # t20 played, t1 never


# ---- B6: DSD on the audio-device route ------------------------------------------------------------------------------------

def test_direct_dsd_a_louder_part_is_judged_by_an_earlier_dsd_parts_figure(monkeypatch, tmp_path):
    """DSD on the audio-device route: no saved check's figure applies, but a DSD part earlier in the run shows the full
    scale (its volts at full modulation, 0 dB SA-CD being half that peak): the louder part after it is refused before it
    plays."""
    _parts(monkeypatch, ("dsd:t20", "dsd:t0"), fmt="DSD")
    # the DSD-capable simulated DAC plays 0 dB SA-CD 6 dB under its PCM full scale: 60 V RMS puts 42.4 V peak on the inputs
    b = Bench(monkeypatch, tmp_path, "direct", actual=60.0, check=None)
    b.s["dac"].update({"format": "DSD", "device": "sim-dsd"})
    with pytest.raises(DS.Refusal) as e:
        b.run()
    assert e.value.details["part"] == "dsd:t0" and e.value.details["source"] == "part", e.value.words
    assert e.value.words.startswith("The 1 kHz tone at 0 dB SA-CD would put 42.") and b.qa.input_over is None
    assert len(b.plays) == 1


# ---- a run the prediction passes: as on the branch's head ------------------------------------------------------------

# The one fixed run whose span clipped on a range that can't show the limit (0 dBV: the check, L2 1.88 V, under-reads the
# simulated DAC by about 2 dB, and the gain before the inputs is -6 dB; its pilot read whole): its next record, the
# reading on +6 dBV, can't show the limit either, so since the look after such a record (B3) it takes one more short
# record, on +30 dBV, before that reading, so its later records are of other samples and start later in their files. It
# is held to the head's by its whole structure and every figure within what other samples of the same noise give, not
# by its samples' digests.
LOOKED = {"thd|computer|levels|-6.0"}
TIMING = {"playedFrom", "signalS", "digest"}


def _alike(got, want, path=""):
    """got against want: the same keys, lengths, words (their figures aside), codes and flags; each figure within 1 dB or
    5 % of the head's, a graph's points aside
    (other samples of the same noise), but where a record lies in its file, which the look moves, and a long list's
    digest, whose figures are those samples' (TIMING: its length is held)."""
    assert type(got) is type(want) or {type(got), type(want)} <= {int, float}, path
    if isinstance(want, dict):
        assert set(got) == set(want), path
        for k in want:
            if k not in TIMING:
                _alike(got[k], want[k], f"{path}/{k}")
    elif isinstance(want, list):
        assert len(got) == len(want), path
        for i, (x, y) in enumerate(zip(got, want)):
            _alike(x, y, f"{path}[{i}]")
    elif isinstance(want, float) and path.startswith("/graph/"):
        pass                                       # a graph's points: the samples' own noise, point by point
    elif isinstance(want, float) and not isinstance(want, bool):
        assert abs(got - want) <= max(1.0, 0.05 * abs(want)), (path, got, want)
    elif isinstance(want, str):                    # the same words, the figures in them those samples' own
        num = re.compile(r"[−+-]?\d+(?:\.\d+)?")
        assert num.sub("#", got) == num.sub("#", want), (path, got, want)
    else:
        assert got == want, (path, got, want)


@pytest.mark.parametrize("case", G.CASES, ids=lambda c: G.key(*c))
def test_a_run_not_refused_is_the_heads_own(case, tmp_path, monkeypatch):
    """The whole Raw (plans, every part's record, its samples' digests) and the analysed result, on a fixed simulated
    unit and DAC, on both routes and with each player, with and without a saved check and with a divider declared:
    those the branch's head made (tests/data/dac_peak_golden.json, from tests/peak_golden.py before this change); the one
    run that clipped on a range that can't show the limit (LOOKED) by its structure and figures, its look said. What later
    versions changed on purpose is put back for it (tests/as_0_59.py)."""
    import as_0_59
    from dac import run as R
    as_0_59.put_back(monkeypatch)
    looks = []
    real = R.limit_look

    def spy(qa, rec, held, changed=None, back=None):
        if getattr(rec, "overloaded", False) and not R.shows_limit(qa, int(rec.input_range)):
            looks.append(int(rec.input_range))
        return real(qa, rec, held, changed, back)
    monkeypatch.setattr(R, "limit_look", spy)
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))[G.key(*case)]
    route, levels, ext, meas = case
    raw, s = G.run(route, levels, ext, tmp_path, meas=meas)
    got = json.loads(json.dumps(G.whole(raw, s)))
    # (since then: a later run says that the saved check its L2 comes from did not record the input range, as this one's)
    from app import dacanalyse as DA
    notes = got["result"]["dac"]["record"]["notes"]
    assert notes.count(DA.L2_RANGE_NOT_RECORDED) == (1 if levels and meas == "thd" else 0)
    got["result"]["dac"]["record"]["notes"] = [n for n in notes if n != DA.L2_RANGE_NOT_RECORDED]
    if G.key(*case) in LOOKED:
        assert looks == [0]
        assert set(got["arrays"]) == set(want["arrays"])
        _alike(got["meta"], want["meta"])
        _alike(got["result"], want["result"])
        return
    assert looks == []
    assert got["arrays"] == want["arrays"]
    assert got["meta"] == want["meta"]
    assert got["result"] == want["result"]
