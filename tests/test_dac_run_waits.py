"""The runner's faults and edges [design 7.2 item 1, 7.4, 8.2 "Margin", 8.5]: dac.run, beside test_dac_run.

A DAC that starts late or never (the simulated sink's PLAY_DELAY_S stands for the device's latency or a DAC that
unmutes late), a record that overloads after a clean probe, pilots that would set the range, pilots that arrive late
or never, a tone too weak to time, and a DSD64 part. The bench and helpers are test_dac_run's. The runner's ways
are the program's own [design 7.2, 7.4, 8.5]; the figures asserted are this file's planted cases."""
import dataclasses
import math

import numpy as np
import pytest

import dac.native as N
import dac.sink.simulated as SS
from dac import capture as _CP
from dac import run as RUN
from dac import thresholds as T
from dac.clock import coherent as C
from dac.model import spec
from dac.sim.dac import SimulatedDac
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from test_dac_run import (DEV, PPM_TOL, RATE, Bench, _analyzer, _figures, _native_dir, _sine, _tone,  # noqa: F401
                          state_root)

def _rms_eighths(x):
    q = len(x) // 8
    return [10 * math.log10(np.mean(np.asarray(x[i * q:(i + 1) * q]) ** 2)) for i in range(8)]


def test_the_wait_waits_for_a_tone_that_starts_late(state_root, monkeypatch):
    """[design 7.4]: a DAC that starts half a second after the play (the device's latency, a DAC unmuting) gives probes
    with no line over the noise; the wait goes on until the tone is there and steady, and the record holds the tone from
    its first frame."""
    monkeypatch.setattr(SS, "PLAY_DELAY_S", 0.5)
    b = Bench(state_root, ppm=12.3, range_dbv=0)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("t1", _sine(997.0, -20.0), seconds=0.5, ranges="one"))
    finally:
        b.close()
    m = part.capture.meta
    assert m["probes"] > 1 and m["steady"] is True and m["toneSeen"] is True
    assert m["waitedS"] >= 0.5
    eighths = _rms_eighths(part.capture.left)
    assert max(eighths) - min(eighths) < 0.2, eighths          # no silence at the record's start
    assert m["analysis"]["fit"] == "own"
    assert part.grid.fit.ppm == pytest.approx(12.3, abs=0.1)
    assert _figures(part)[0] == pytest.approx(20 * math.log10(2.0) - 20.0, abs=0.02)


def test_a_dac_that_never_starts_is_waited_for_then_said(state_root, monkeypatch):
    """[design 7.4]: no line ever stands over the noise: the wait gives up after STEADY_GIVE_UP_S and says it could not
    judge, not that the tone was unsteady."""
    monkeypatch.setattr(SS, "PLAY_DELAY_S", 100.0)
    b = Bench(state_root, range_dbv=6)
    try:
        cap = b.runner(first_on_top=False).capture(RUN.Plan("t1", _sine(1000.0), seconds=0.25, ranges="one"))
    finally:
        b.close()
    m = cap.meta
    assert m["steady"] is None and m["toneSeen"] is False
    assert m["waitedS"] >= RUN.STEADY_GIVE_UP_S and m["probes"] > 1
    assert "No line of the signal stood over the noise" in m["steadyWords"]


def test_a_record_that_overloads_after_a_clean_probe_is_taken_again_one_range_up(state_root, monkeypatch):
    """[design 7.2] item 1: the probe missed the peak (planted: the probes report a quarter of it and no overload), so
    the range chosen is too low; the record overloads, steps one range up and is taken again, clean."""
    b = Bench(state_root, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        plan = RUN.Plan("t1", _sine(1000.0), seconds=0.4, ranges="one")
        n_probe = r._probe_frames(r.sent(plan.spec))
        record = b.qa.record

        def missed(n, *a, **k):
            rec = record(n, *a, **k)
            if n == n_probe:
                rec = dataclasses.replace(rec, overloaded=False, adc_peak_fraction=rec.adc_peak_fraction / 4.0)
            return rec
        monkeypatch.setattr(b.qa, "record", missed)
        part = r.part(plan)
    finally:
        b.close()
    m = part.capture.meta
    # 6 (where it was), 0 (the probe's low peak), then the record overloads on 0 and goes one up to 6
    assert m["ranges"] == [6, 0, 6], m["ranges"]
    assert part.capture.input_range == 6 and m["overload"] is False and part.capture.overloaded is False
    assert _figures(part)[0] == pytest.approx(20 * math.log10(2.0) - 1.0, abs=0.01)


def test_pilots_that_would_hold_the_range_up_play_lower(state_root):
    """[design 7.2] item 1 with [design 8.5]: a 20 V DAC's pilot (-20 dBFS, 2 V) overloads the 0 dBV range and would
    hold the range at +6 dBV or above, but digital zero between the pilots needs the lowest; the pilots play lower and
    the signal is read on 0 dBV."""
    b = Bench(state_root, full_scale_v=20.0, ppm=-47.1, range_dbv=0)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("zero", spec("zero", RATE), seconds=0.5, ranges="one",
                                                          pilots=True))
    finally:
        b.close()
    m = part.capture.meta
    assert part.capture.input_range == 0 and m["ranges"][-1] == 0 and m["overload"] is False
    assert m["pilots"]["downDb"] < 0 and m["pilots"]["levelDbfs"] < T.PILOT_DBFS
    assert "setRange" not in m["pilots"]
    assert part.grid.fit.ppm == pytest.approx(-47.1, abs=0.1)
    noise = 10 * math.log10(C.band_parts(part.split, "L", 20.0, 20000.0, fs=part.grid.fs)[1])
    assert noise < -105.0          # the 0 dBV range's noise, not +6 dBV's


@pytest.mark.parametrize("pilot,clip", ((-0.46, {"0": 0.578}), (-0.46, None), (-1.5, {"0": -1.0})), ids=("over the cap", "no record", "clips low"))
def test_pilots_are_lowered_to_what_the_choice_of_range_holds_and_never_raised(state_root, pilot, clip):
    """The pilots go by the same bound as the range the signal is read on (dac.capture.held_dbv). By the converter's own clip
    point, pilots just over that bound were left as they were, and those of a unit whose range was measured to clip a
    decibel lower than its converter's correction says were played louder than PILOT_DBFS."""
    ch = None if clip is None else _CP.Characterisation(clip_dbv=clip, harmonics={"0|0.5": {"L": {"2": -120.0}}})
    b = Bench(state_root, full_scale_v=10 ** ((pilot - T.PILOT_DBFS) / 20), ppm=-47.1, range_dbv=0)
    try:
        r = b.runner(first_on_top=False, characterisation=ch)
        part = r.part(RUN.Plan("zero", spec("zero", RATE), seconds=0.5, ranges="one", pilots=True))
    finally:
        b.close()
    m = part.capture.meta
    assert part.capture.input_range == 0 and m["overload"] is False
    assert m["pilots"]["downDb"] == -1 and m["pilots"]["levelDbfs"] == T.PILOT_DBFS - 1
    assert _CP.lowest_range(pilot, ch) == 6 and _CP.lowest_range(pilot - 1, ch) == 0      # (the choice's own word for both)
    assert part.grid.fit.ppm == pytest.approx(-47.1, abs=0.1)


def test_pilots_are_never_louder_than_a_decibel_under_the_calibrated_full_scale(state_root):
    """No clip point measured, a unit whose calibration puts full scale 0.37 dB over the names of its 0 and +6 dBV ranges, a
    quiet signal and pilots at +0.45 dBV first captured on +6 dBV: the pilots go 2 dB down, to 1 dB and more under that
    full scale. By the bound the range is chosen by alone (the name plus half a decibel) they went 1 dB down, with 0.92 dB
    to spare."""
    pilot = 0.45
    b = Bench(state_root, full_scale_v=10 ** ((pilot - T.PILOT_DBFS) / 20), ppm=-47.1, range_dbv=6)
    try:
        cal = dataclasses.replace(b.qa.calibration, adc_db={r: (9.6 - 0.2197,) * 2 for r in b.qa.calibration.adc_db})
        b.fake.cal = b.qa.calibration = cal
        full = [_CP.peak_dbv(RUN.range_clip_v(b.qa, r)) for r in (0, 6)]
        r = b.runner(first_on_top=False)
        part = r.part(RUN.Plan("zero", spec("zero", RATE), seconds=0.5, ranges="one", pilots=True))
    finally:
        b.close()
    assert full == pytest.approx([0.37, 6.37], abs=0.001)
    m = part.capture.meta
    assert m["ranges"] == [6, 0] and part.capture.input_range == 0 and m["overload"] is False
    assert m["pilots"]["downDb"] == -2 and pilot + m["pilots"]["downDb"] <= full[0] - T.RANGE_SPARE_DB
    assert "setRange" not in m["pilots"] and part.grid.fit.ppm == pytest.approx(-47.1, abs=0.1)


def test_pilots_are_lowered_by_no_fewer_decibels_than_full_scale_asks():
    """In whole decibels, on a unit with no calibration and no clip point measured: the two bounds are then one figure, worked out in two
    ways that can round to either side of a whole decibel. Pilots at 2.663882089108208 V peak go 7 dB down to 0 dBV, not 6."""
    class Unit:
        qa, characterisation = object(), None
        _full_scale_v = RUN.Runner._full_scale_v
    for v in [2.663882089108208] + [10 ** (x / 997.0) for x in range(200, 1600)]:
        for want in (0, 6, 12):
            fits = RUN.range_clip_v(Unit.qa, want) / 10 ** (T.RANGE_SPARE_DB / 20.0)
            if v > fits:
                full = math.floor(20.0 * math.log10(fits / v))
                assert RUN.Runner._pilots_down(Unit(), want, v) in (full, full - 1) and full <= -1, (v, want)
    assert RUN.Runner._pilots_down(Unit(), 0, 2.663882089108208) == -7


def test_pilots_from_a_dac_that_starts_late_are_taken_again_longer(state_root, monkeypatch):
    """[design 8.5]: a DAC that starts 0.9 s late leaves the second pilot outside a record of the feed plus
    PILOT_TAIL_S; the record is taken once more, longer by how late the first pilot began, and the pilots time the
    clock. The late start is more than ALIGN_MOST_S off the stream's count, yet the signal is placed between the pilots
    as seen, both ends of its span clear of them, and digital zero reads the 0 dBV range's noise, not a pilot's."""
    monkeypatch.setattr(SS, "PLAY_DELAY_S", 0.9)
    b = Bench(state_root, ppm=-47.1, range_dbv=0)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("zero", spec("zero", RATE), seconds=0.5, ranges="one",
                                                          pilots=True))
    finally:
        b.close()
    m = part.capture.meta
    assert m["pilots"]["lateS"] >= 0.9
    assert m["analysis"]["fit"] == "pilots" and part.grid.fit.ppm == pytest.approx(-47.1, abs=0.1)
    (_, first_end), (second_start, _) = m["pilots"]["spans"]
    k0, k1 = m["signalSpan"]
    # clear of where each pilot sounds, not only of where it is timed (PILOT_TRIM_S inside its envelope)
    sounds = (RUN.PILOT_TRIM_S + 0.5 * RUN.PILOT_ENV_BLOCK_S + 0.5 * RUN.PILOT_FADE_S) * part.capture.fs
    assert first_end + sounds <= k0 < k1 <= second_start - sounds, (m["pilots"]["spans"], m["signalSpan"])
    assert not m["pilots"]["alignment"]["atEdge"]
    noise = 10 * math.log10(C.band_parts(part.split, "L", 20.0, 20000.0, fs=part.grid.fs)[1])
    assert noise < -105.0, noise


def test_pilots_that_never_arrive_say_so_in_the_analysis(state_root, monkeypatch):
    """The pilots were asked for and failed: analysis.why names the pilots, not only the signal's lack of lines."""
    monkeypatch.setattr(SS, "PLAY_DELAY_S", 100.0)
    b = Bench(state_root, range_dbv=0)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("zero", spec("zero", RATE), seconds=0.25, ranges="one",
                                                          pilots=True))
    finally:
        b.close()
    why = part.capture.meta["analysis"]["why"]
    assert part.grid is None and why[0].startswith("The pilots could not time the DAC's clock")


def test_failed_pilots_after_a_strong_tone_leave_no_reading(state_root, monkeypatch):
    """[design 8.5]: digital zero after a strong tone (the session's fit is there), its trailing pilot missing on both
    takes: the record holds the first pilot and nothing says where the signal alone lies, so there is no grid and no
    idle reading, not the session's fit reading the pilot's power as the idle level."""
    b = Bench(state_root, ppm=-47.1, range_dbv=0)
    take = RUN.Runner._take_pilots

    def no_trailing_pilot(self, plan, sent, codes, rate, late_s, read_s):
        codes = np.array(codes, copy=True)
        codes[-int(round(T.PILOT_S * rate)):] = 0
        return take(self, plan, sent, codes, rate, late_s, read_s)
    monkeypatch.setattr(RUN.Runner, "_take_pilots", no_trailing_pilot)
    try:
        r = b.runner(first_on_top=False)
        r.part(RUN.Plan("t1", _sine(997.0, -1.0), seconds=0.5, ranges="one"))
        assert r.session_fit is not None
        part = r.part(RUN.Plan("zero", spec("zero", RATE), seconds=0.5, ranges="one", pilots=True))
    finally:
        b.close()
    m = part.capture.meta
    assert "lateS" in m["pilots"] and "signalSpan" not in m
    assert part.grid is None and part.split is None
    assert m["analysis"]["fit"] is None
    assert m["analysis"]["why"][0].startswith("The pilots could not time the DAC's clock")


def test_a_weak_tone_without_pilots_is_taken_again_between_pilots(state_root):
    """[design 8.5]'s table: a tone too weak to time is timed by the pilots, as digital zero is."""
    b = Bench(state_root, ppm=200.0, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        weak = r.part(RUN.Plan("lowtone", _sine(1000.0, -100.0, bits=16), seconds=1.0, ranges="one"))
    finally:
        b.close()
    m = weak.capture.meta
    assert "retakenWithPilots" in m and m["plan"]["pilots"] is True
    assert m["analysis"]["fit"] == "pilots" and weak.grid.fit.ppm == pytest.approx(200.0, abs=0.1)
    assert 20 * math.log10(_tone(weak).amp_v / math.sqrt(2)) == pytest.approx(20 * math.log10(2.0) - 100.0, abs=1.0)


def test_analyse_part_falls_back_on_the_sessions_fit_placed_by_correlation_and_says_so(state_root):
    """The last resort (analyse_part given another part's fit, as for a DSD stream, which has no pilots yet): the ratio
    and drift of that fit, placed by cross-correlation; analysis.fit says "session"."""
    b = Bench(state_root, ppm=200.0, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        strong = r.part(RUN.Plan("t1", _sine(), seconds=0.5, ranges="one"))
        assert r.session_fit is not None and r.session_fit.source.startswith("tone")
        plan = RUN.Plan("lowtone", _sine(1000.0, -100.0, bits=16), seconds=1.0, ranges="one")
        cap = r.capture(plan)
        weak = RUN.analyse_part("lowtone", r.sent(plan.spec), cap, fit=r.session_fit)
    finally:
        b.close()
    a = weak.capture.meta["analysis"]
    assert a["fit"] == "session" and "alignment" in a and a["ownFitRefused"] == "no_strong_line"
    assert "could not time" in " ".join(a["why"])
    assert weak.grid.fit.ppm == pytest.approx(strong.grid.fit.ppm, abs=1e-9)
    assert 20 * math.log10(_tone(weak).amp_v / math.sqrt(2)) == pytest.approx(20 * math.log10(2.0) - 100.0, abs=1.0)


# ---- DSD -------------------------------------------------------------------------------------------------------------

def _need_native():
    """The DSD case only with the compiled modulator loop: without it the plain-Python reference would modulate millions
    of samples a channel before the stream plays. Skipped where TIMBRESCOPE_NATIVE=off or no C compiler is found; with
    a compiler, a library that does not build or load is a failure, not a skip. The program's own test policy."""
    if N.available():
        return
    if N.switched_off():
        pytest.skip(f"the compiled modulator loop is turned off: {N.unavailable_reason()}")
    compiler, why = N.find_compiler()
    if compiler is None:
        pytest.skip(f"no compiled modulator loop can be built here: {why}")
    pytest.fail(f"a C compiler ({compiler}) is here but the compiled modulator loop is not available: "
                f"{N.unavailable_reason()}")


def test_a_dsd64_part_through_the_runner(tmp_path):
    """A DSD64 stream (DoP [DoP 1.1], [design 5.4]'s -6 dB SA-CD tone) to a DAC that reads 0 dB SA-CD 6 dB under PCM
    full scale ([design 9.2]'s common offset): the stream plays once, the wait sits out its lead, the record stays
    inside the signal, the fit reads the offset and the tone has the level the DAC's DSD level gives."""
    _need_native()
    fake, qa = _analyzer(48000)
    qa.set_input_range(6)
    dac = SimulatedDac(name="Test DAC", ppm=-47.1, noise_v=2e-6, seed=3, dsd={"accepts": True, "level_db": -6.0})
    dev = Device(id=DEV, name="Test DAC", transport="usb", channels=2, rates=(176400,), formats=("int24",),
                 volume=False, mute=False, dop=True)
    sink = SimulatedSink([(dev, dac)], tmp_path / "s", guard=False, now=lambda: float(fake.source_time_s))
    sink.on_open = lambda d, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest(DEV, 2822400, 24, carrier="dop"))
    try:
        sp = spec("sine", 2822400, bits=1, fmt="dsd", freq=1000.0, level=-6.0)
        part = RUN.Runner(qa, stream, first_on_top=False).part(RUN.Plan("dsd:t", sp, seconds=0.2, ranges="one"))
    finally:
        stream.close()
    m = part.capture.meta
    assert m["steady"] is True and not m.get("pastSignalEnd")
    assert m["analysis"]["fit"] == "own" and part.grid.fit.ppm == pytest.approx(-47.1, abs=PPM_TOL)
    assert _figures(part)[0] == pytest.approx(20 * math.log10(2.0) - 6.0 - 6.0, abs=0.02)
    assert fake.voiced_with_source == 0
