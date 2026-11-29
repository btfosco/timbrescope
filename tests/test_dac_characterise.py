"""Characterising the analyzer for DAC work (app/characterise.py, [design 7.6, 7.5]) and keeping the figures beside
the unit's baselines (app/baseline.py), on the simulated analyzer with a stand-in for the job's context whose prompts
are answered at once (and rewire the simulated bench as the person would).

The procedure is the program's own [design 7.6]. The expected figures are the differences planted in the simulated
analyzer (a polynomial input law, gains low on one input, output and range) worked out here by trigonometric
identity; [design 2.2]'s bench figures for the shape of the clock's steps (one period of 49.152 MHz); the jitter
conversions of [design Appendix B; design T25] (sources: [Dunn 1992, 3.2, eq. 1; Dunn AN-5 p. 23, eq. 9]); and
[AES17 6.5.1]'s bands for the power-line figure."""
import json
import math

import numpy as np

import pytest

from app import baseline as BL
from app import characterise as CH
from app.store import Store
from dac.capture import Characterisation, characterisation_from
from qa403 import protocol as P
from qa403 import signals as SIG
from qa403.analyzer import QA403
from qa403.fake import FLOOR_DBV, FakeAnalyzer

A2, A3 = 1e-4, 1e-3           # the simulated input's distortion: y = x + A2 x^2 + A3 x^3 (volts)
IN_R_DB = 0.08                # planted: IN R reads this much low (its converter's correction off by it)
GEN_R_DB = 0.05               # planted: OUT R plays this much low
LOOPBACK = {"IN L": "OUT L", "IN R": "OUT R"}
RANGE6_DB = 0.04              # planted: the +6 dBV range reads this much low on both inputs


def _analyzer(fs=48000, fake=None):
    fake = fake or FakeAnalyzer(realtime=False, distortion=(A2, A3), seed=3)
    qa = QA403(fake, sample_rate=fs, settle_s=0.0, relock_s=0.0)
    qa.connect()
    qa.arm(18.0, channels="LR")
    return fake, qa


def _plant(fake):
    """Corrections the simulated analyzer applies that its driver doesn't know: input R and output R low, and the
    +6 dBV range low."""
    adc = {r: (l, rr) for r, (l, rr) in fake.cal.adc_db.items()}
    dac = {r: (s0, s1) for r, (s0, s1) in fake.cal.dac_db.items()}
    adc = {r: (l + (RANGE6_DB if r == 6 else 0.0), rr + IN_R_DB + (RANGE6_DB if r == 6 else 0.0)) for r, (l, rr) in adc.items()}
    dac = {r: (s0 + GEN_R_DB, s1) for r, (s0, s1) in dac.items()}       # slot 0 drives OUT R
    fake.cal = P.Calibration(adc_db=adc, dac_db=dac)


class Ctx:
    """The job's context as the controller gives it, the person answering every prompt at once."""

    def __init__(self, qa, fake, answer="skip", set_rate=False, on_cell=None):
        self.qa, self.fake = qa, fake
        self.asked = []
        self.answer = answer
        self.on_cell = on_cell
        self.should_stop = lambda: False
        self.progress = lambda k, n, msg: None
        if set_rate:
            self.set_rate = self._set_rate

    def pause(self, text, info):
        assert info["measurement"] == "characterise" and text
        step = info["step"]
        self.asked.append(step)
        wiring = {"shorted": {"IN L": None, "IN R": None}, "loopback": {"IN L": "OUT L", "IN R": "OUT R"},
                  "swap": {"IN L": "OUT R", "IN R": "OUT L"}, "polarity": {"IN L": None, "IN R": None}}
        if step in wiring:
            self.fake.wiring = wiring[step]
        if step.startswith("polarity:") and self.on_cell:
            self.on_cell(self.fake, self.qa.sample_rate)
        return self.answer if step == "polarity" else None

    def _set_rate(self, rate):
        self.qa.close()
        _, self.qa = _analyzer(rate, self.fake)


@pytest.fixture(scope="module")
def full():
    """One run of every default step at 48 kHz, with the planted differences; the person leaves the polarity."""
    fake, qa = _analyzer()
    _plant(fake)
    ctx = Ctx(qa, fake, answer="skip")
    out = CH.run(ctx)
    qa.close()
    return ctx, out


def test_noise_of_every_range_is_read_within_a_decibel_of_the_simulated_floor(full):
    ctx, out = full
    assert ctx.asked == ["shorted", "loopback", "swap", "polarity"]
    for rng, floor in FLOOR_DBV.items():
        row = out["noiseDbv"][f"{rng}|48000"]
        for c in "LR":
            assert abs(row[c] - floor) < 1.0, (rng, c, row[c], floor)
    # only the rate in force without a way to change it: the figures say which are missing
    assert out["ratesRead"] == [48000] and out["missingRates"] == [96000, 192000]
    assert any("96 kHz" in n and "can't change" in n for n in out["notes"])
    ch = Characterisation.from_json(out)
    assert ch.own_noise(0, 48000, "L") == out["noiseDbv"]["0|48000"]["L"] and ch.own_noise(0, 192000, "L") is None


def test_harmonics_by_range_and_distance_match_the_simulated_input_and_keep_the_generator_clean(full):
    _, out = full
    ch = Characterisation.from_json(out)
    for rng in (0, 6, 12, 18):
        assert ch.has_harmonics(rng)
    for rng in (24, 30, 36, 42):                   # the attenuator ranges are not characterised ([design 7.2] item 5)
        assert not ch.has_harmonics(rng)
    # y = x + A2 x^2 + A3 x^3 on a tone of peak A: second A2 A / 2, third A3 A^2 / 4 against the tone (by cos^2 and
    # cos^3 identities, computed here)
    for rng, under in ((0, 8.0), (6, 14.0), (12, 20.0)):
        amp = math.sqrt(2) * 10 ** ((rng - under) / 20)
        h2 = 20 * math.log10(A2 * amp / 2)
        h3 = 20 * math.log10(A3 * amp ** 2 / 4)
        for c in "LR":
            row = out["harmonics"][f"{rng}|{int(under)}"][c]
            assert set(row) == {str(h) for h in range(2, 21)}
            assert abs(row["2"] - h2) < 0.3 and abs(row["3"] - h3) < 0.3, (rng, under, c, row, h2, h3)
            assert row["5"] < h3 - 40                 # nothing the law doesn't make, only the bins' noise
            lb = ch.loopback(rng, under, 2, c)
            assert lb is not None and abs(lb["dbc"] - row["2"]) < 1e-9 and lb["source"] == "grid"
    # every point played with the generator 8 to 18 dB under its output range, or quieter where the tone is low;
    # +18 dBV at 2 dB under needs the generator nearer its top, so it isn't read and the note says so
    for key, gen in out["harmonicsGenerator"].items():
        for c in "LR":
            for g in gen[c]:
                assert g["genUnderDb"] >= CH.GEN_UNDER_MIN_DB and g["outputRangeDbv"] in P.OUTPUT_RANGES_DBV
    assert out["harmonicsGenerator"]["0|8"]["L"] == [{"outputRangeDbv": 8, "genUnderDb": 16.0}]
    assert "18|2" not in out["harmonics"] and "18|8" in out["harmonics"]
    assert any("Harmonics not read" in n and "+18 dBV" in n for n in out["notes"])
    assert ch.loopback(18, 4.0, 3, "L")["heldFromDb"] == 8.0


def test_low_frequencies_and_the_modulation_distortion_baseline_match_the_simulated_law(full):
    _, out = full
    ch = Characterisation.from_json(out)
    for f in CH.LOW_FREQS_HZ:
        for under in CH.LOW_FREQ_UNDERS_DB:
            amp = math.sqrt(2) * 10 ** (-under / 20)
            row = out["lowFreq"][f"0|{under:g}|{int(f)}"]
            for c in "LR":
                assert abs(row[c] - 20 * math.log10(A2 * amp / 2)) < 0.3, (f, under, c, row)
    assert ch.low_freq_h2(0, 2.0, 30.0, "L") is not None
    # 41 Hz with 7993 Hz at 4 : 1, peak 2 dB under the 0 dBV range: A2 makes w2 +/- w1 at A2 a1 of the high tone,
    # A3 makes w2 +/- 2 w1 at 3 A3 a1^2 / 4
    peak = math.sqrt(2) * 10 ** (-2 / 20)
    a1 = 4 * peak / 5
    for c in "LR":
        sb = out["imdBaseline"]["0|2"][c]
        assert abs(sb["41"] - 20 * math.log10(A2 * a1)) < 0.3, sb
        assert abs(sb["82"] - 20 * math.log10(3 * A3 * a1 ** 2 / 4)) < 0.3, sb
    got = ch.imd_baseline_dbc(0, 2.0, 41, "L")
    assert got is not None and abs(got["dbc"] - out["imdBaseline"]["0|2"]["L"]["41"]) < 1e-9


def test_the_step_between_ranges_catches_a_planted_one(full):
    _, out = full
    steps = out["rangeStepsDb"]
    assert set(steps) == {f"{a}|{b}" for a, b in zip(FLOOR_DBV, list(FLOOR_DBV)[1:])}
    assert abs(steps["0|6"] + RANGE6_DB) < 0.005 and abs(steps["6|12"] - RANGE6_DB) < 0.005, steps
    for k, v in steps.items():
        if k not in ("0|6", "6|12"):
            assert abs(v) < 0.005, (k, v)
    ch = Characterisation.from_json(out)
    assert abs(ch.range_step(0, 12)) < 0.005


class _DriftingQA(QA403):
    """The driver over the simulator, with every record read DRIFT_DB louder than the one before: the generator or
    the input drifting between reads [design 7.3]."""
    DRIFT_DB = 0.02

    def record(self, *a, **k):
        rec = super().record(*a, **k)
        self.reads = getattr(self, "reads", 0) + 1
        g = 10 ** (self.DRIFT_DB * self.reads / 20)
        rec.left, rec.right = rec.left * g, rec.right * g
        return rec


def test_the_range_step_is_read_in_turn_and_a_drift_between_reads_stays_out_of_it():
    fake = FakeAnalyzer(realtime=False, seed=4)
    fake.wiring = LOOPBACK
    _plant(fake)
    qa = _DriftingQA(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    qa.arm(18.0, channels="LR")
    job = CH._Job(type("C", (), {"qa": qa})(), ["loopback"])
    CH._range_steps(job)
    qa.close()
    steps = characterisation_from({"rangeSteps": job.readings["rangeSteps"]}).range_steps_db
    # read once each way the drift of one read (0.02 dB) would sit in every step
    assert abs(steps["0|6"] + RANGE6_DB) < 0.004 and abs(steps["6|12"] - RANGE6_DB) < 0.004, steps
    for k, v in steps.items():
        if k not in ("0|6", "6|12"):
            assert abs(v) < 0.004, (k, v)
    # the two reads on one range are two reads apart: their difference is the repeatability kept beside the step
    for k, rep in job.extra["rangeStepRepeatDb"].items():
        for c in "LR":
            assert abs(rep[c] - 2 * _DriftingQA.DRIFT_DB) < 0.004, (k, rep)


def test_the_clip_point_of_each_range_the_generator_reaches_is_the_simulated_inputs():
    fake = FakeAnalyzer(realtime=False, seed=6)
    fake.wiring = LOOPBACK
    _, qa = _analyzer(fake=fake)
    job = CH._Job(type("C", (), {"qa": qa})(), ["loopback"])
    CH._clip_points(job)
    cal = qa.calibration.adc_db
    qa.close()
    # the simulated ADC's full scale, as the driver reads it, as the dBV of a sine with that peak
    for rng in (0, 6, 12):
        for i, c in enumerate("LR"):
            want = 20 * math.log10(10 ** (cal[rng][i] / 20) * 10 ** ((rng - 6) / 20) / math.sqrt(2))
            got = job.extra["clipByInputDbv"][str(rng)][c]
            assert abs(got - want) < CH.CLIP_RESOLUTION_DB, (rng, c, got, want)
    ch = characterisation_from({"clip": job.readings["clip"]})
    assert set(ch.clip_dbv) == {"0", "6", "12"}
    assert ch.clip_point(0) == min(job.extra["clipByInputDbv"]["0"].values()) and ch.clip_point(18) is None
    # the generator plays at most +16.5 dBV here: +18 dBV and the attenuator ranges keep the starting value
    assert any(n.startswith("Clip point not found on +18 dBV, +24 dBV") for n in job.notes), job.notes


def test_a_run_keeps_the_clip_points_and_the_lowest_ranges_harmonics_further_under(full):
    _, out = full
    assert set(out["clipDbv"]) == {"0", "6", "12"} and set(out["clipByInputDbv"]) == {"0", "6", "12"}
    for rng in ("0", "6", "12"):
        assert abs(out["clipDbv"][rng] - (int(rng) + 0.58)) < 0.06, out["clipDbv"]
    ch = Characterisation.from_json(out)
    for under in CH.HARMONIC_UNDERS_LOWEST_DB:
        assert f"0|{int(under)}" in out["harmonics"] and f"6|{int(under)}" not in out["harmonics"]
    # a DAC's tone 50 dB under the lowest range now has the analyzer in loopback beside it; on the next range up not
    assert ch.loopback(0, 50.0, 3, "L") is not None and ch.loopback(6, 50.0, 3, "L") is None
    # read with the generator on its lowest output range, far under its full scale, and the distance kept beside it
    assert out["harmonicsGenerator"]["0|56"]["L"] == [{"outputRangeDbv": -12, "genUnderDb": 44.0}]


def test_the_cable_swap_tells_the_inputs_difference_from_the_generators(full):
    _, out = full
    cd = out["channelDiff"]
    # left less right: the inputs' own is the planted IN R, the generator's the planted OUT R, each taken out of the other
    assert abs(cd["levelDb"] - IN_R_DB) < 0.003, cd
    for f in ("997", "20000"):
        assert abs(cd["levelDbByHz"][f] - IN_R_DB) < 0.003 and abs(cd["generatorLevelDb"][f] - GEN_R_DB) < 0.003, cd
        assert abs(cd["phaseDeg"][f]) < 0.05 and abs(cd["generatorPhaseDeg"][f]) < 0.05, cd
    assert "swap" in out["stepsRun"]


def test_the_close_in_bound_is_kept_at_every_offset_and_looked_up_inside_their_span(full):
    _, out = full
    pts = dict((o, s) for o, s in out["closeInSRtHz"])
    assert set(pts) == set(CH.CLOSE_IN_OFFSETS_HZ) and all(v > 0 for v in pts.values())
    ch = Characterisation.from_json(out)
    assert ch.close_in(700.0) is not None and ch.close_in(5.0) is None


def test_the_conversion_to_time_meets_appendix_b():
    # [design T25]: 500 ps peak-to-peak on 20 kHz puts each sideband at -96.1 dB [Dunn 1992, 3.2]: the RMS of that
    # sinusoidal jitter is 250 ps / sqrt 2
    j = CH._time_of(10 ** (-96.1 / 20), 20000.0)
    assert abs(20 * math.log10(j / (250e-12 / math.sqrt(2)))) < 0.05, j
    # [design T25]: 3.5 ns RMS on 12 kHz gives a pair 71.6 dB under the tone [Dunn AN-5 p. 23, eq. 9], so each side
    # 3 dB less
    j = CH._time_of(10 ** (-71.6 / 20) / math.sqrt(2), 12000.0)
    assert abs(20 * math.log10(j / 3.5e-9)) < 0.05, j


class _Rec:
    pass


class _JitterQA:
    """A stand-in driver whose loopback tone carries white timing jitter of known RMS density (band-limited well
    under the tone so nothing folds)."""
    sample_rate = 48000
    output_pin = None
    out_scale = 1.0
    J_RMS = 2e-9                                 # RMS over 0 to half the rate: density J_RMS / sqrt(fs / 2)

    def set_input_range(self, r):
        pass

    def record(self, n, tone_hz=None, tone_dbv=None, channels="LR", centre_n=None):
        fs = self.sample_rate
        rng = np.random.default_rng(2)
        tau = np.fft.rfft(rng.normal(0.0, self.J_RMS, n))
        tau[np.fft.rfftfreq(n, 1 / fs) > 3000.0] = 0
        tau = np.fft.irfft(tau, n)
        f = round(tone_hz * centre_n / fs) * fs / centre_n
        x = math.sqrt(2) * 10 ** (tone_dbv / 20) * np.sin(2 * np.pi * f * (np.arange(n) / fs + tau))
        r = _Rec()
        r.left = r.right = x
        r.tone_hz, r.overloaded = f, False
        return r


def test_the_close_in_bound_reads_a_planted_jitter_density_in_seconds_per_root_hertz(monkeypatch):
    monkeypatch.setattr(CH, "CLOSE_IN_BLOCKS", 41)             # a longer record, so the estimate is steady
    qa = _JitterQA()
    job = CH._Job(type("C", (), {"qa": qa})(), ["loopback"])
    CH._close_in(job)
    want = qa.J_RMS / math.sqrt(qa.sample_rate / 2)
    pts = dict(job.readings["closeIn"][0])
    for off in (100.0, 200.0, 500.0, 1000.0):
        assert abs(20 * math.log10(pts[off] / want)) < 0.5, (off, pts[off], want)


def test_the_polarity_left_for_another_time_is_not_known(full):
    _, out = full
    # left for another time: no polarity figure at all (a step not read through carries none: fix round 1, K2)
    assert out.get("polarityKnown") is not True and not out.get("polarity") and "polarity" not in out["stepsRun"]
    assert any("not checked" in n for n in out["notes"])


def _cell(kind):
    def plant(fake, fs):
        at = SIG.lead_frames(fs) + 4096
        if kind == "pop":                               # the same way up on both inputs
            fake.pops = [(at, 1.2)]
        else:                                           # the simulator's thump turns over on IN R: an inverting input
            fake.thumps = [(at, 1.2, 0.05)]
    return plant


def test_a_dry_cell_read_upward_on_both_inputs_makes_the_polarity_known():
    fake, qa = _analyzer()
    ctx = Ctx(qa, fake, answer="check", on_cell=_cell("pop"))
    out = CH.run(ctx, ["polarity"])
    assert ctx.asked == ["polarity", "polarity:L", "polarity:R"]
    assert out["polarity"] == {"L": "non-inverting", "R": "non-inverting"} and out["polarityKnown"] is True
    assert out["stepsRun"] == ["polarity"]
    qa.close()


def test_an_input_that_reads_the_cell_downward_leaves_the_polarity_unknown_and_says_so():
    fake, qa = _analyzer()
    out = CH.run(Ctx(qa, fake, answer="check", on_cell=_cell("thump")), ["polarity"])
    assert out["polarity"] == {"L": "non-inverting", "R": "inverting"} and out["polarityKnown"] is False
    assert any(n.startswith("IN R read the cell's step downward") for n in out["notes"])
    # no cell at all: neither input is called anything
    fake, qa = _analyzer()
    out = CH.run(Ctx(qa, fake, answer="check"), ["polarity"])
    assert out["polarity"] == {"L": None, "R": None} and out["polarityKnown"] is False
    assert any("saw no cell" in n for n in out["notes"])
    qa.close()


class _HeldCell:
    """A 1.5 V cell held on the inputs from on_s to off_s of the source's time, then taken away: a step up and, on
    removal, an equal step down, both seen through the inputs' AC coupling. sign: +1 the right way round, per input."""

    def __init__(self, on_s, off_s, sign):
        self.on_s, self.off_s, self.sign = on_s, off_s, sign

    def volts(self, ch, fs, t0, n):
        t = t0 + np.arange(n) / fs
        return 1.5 * self.sign[ch] * ((t >= self.on_s) & (t < self.off_s))


def _held(sign):
    def plant(fake, fs):
        t = fake.source_time_s
        fake.source = _HeldCell(t + 1.0, t + 2.5, sign)
    return plant


def test_a_cell_held_and_taken_away_through_the_coupling_is_read_by_its_touch_not_its_removal():
    fake = FakeAnalyzer(realtime=False, seed=7, input_coupling_hz=2.0)
    _, qa = _analyzer(fake=fake)
    out = CH.run(Ctx(qa, fake, answer="check", on_cell=_held({"L": 1.0, "R": -1.0})), ["polarity"])
    qa.close()
    # the removal is as large as the touch, a second and a half later and the other way: the touch decides
    assert out["polarity"] == {"L": "non-inverting", "R": "inverting"}, out
    fake = FakeAnalyzer(realtime=False, seed=7, input_coupling_hz=2.0)
    _, qa = _analyzer(fake=fake)
    out = CH.run(Ctx(qa, fake, answer="check", on_cell=_held({"L": 1.0, "R": 1.0})), ["polarity"])
    qa.close()
    assert out["polarity"] == {"L": "non-inverting", "R": "non-inverting"} and out["polarityKnown"] is True


def test_with_a_way_to_change_rate_every_rate_is_read_and_the_wait_after_each_change_is_timed(monkeypatch):
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)          # 87 s on the bench; a second shows the reading here
    fake, qa = _analyzer()
    ctx = Ctx(qa, fake, set_rate=True)
    out = CH.run(ctx, ["shorted", "rate-wait"])
    assert ctx.asked == ["shorted", "loopback", "rate-wait"]
    assert out["ratesRead"] == [48000, 96000, 192000] and out["missingRates"] == []
    for rate in CH.CHAR_RATES:
        for rng, floor in FLOOR_DBV.items():
            row = out["noiseDbv"][f"{rng}|{rate}"]
            assert abs(row["L"] - floor) < 1.0 and abs(row["R"] - floor) < 1.0, (rate, rng, row)
    # one clock and nothing stepping in the simulator: each reading is right from the start of its record
    assert set(out["waitsS"]) == {"48000", "96000", "192000"}
    for rate, w in out["rateWaits"].items():
        assert w["lastStepS"] is None and w["settled"] is True and out["waitsS"][rate] == w["rightFromS"]
    assert out["stepsRun"] == ["shorted", "rate-wait"] and ctx.qa.sample_rate == 48000
    assert 384000 not in CH._rates()             # 384 kHz stays behind CAPTURE_384_AVAILABLE [design 12.8]
    ctx.qa.close()


STEP_S = 20.35e-9                      # [design 2.2]: one period of 49.152 MHz


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class _SteppingQA:
    """A stand-in driver whose loopback tone's timing steps by 20.35 ns at given times after each change of rate
    [design 2.2], on a clock of its own: record() first waits settle_s (the driver's settle after a range change), then
    streams."""

    def __init__(self, fs, clock, steps_at, settle_s):
        self.sample_rate, self.clock, self.steps_at, self.settle_s = fs, clock, steps_at, settle_s
        self.relock_s, self.output_pin, self.out_scale, self.on_capture = 0.0, None, 1.0, None
        self.rate_changed_at = clock.now

    def set_input_range(self, r):
        pass

    def record(self, n, tone_hz=None, tone_dbv=None, channels="L", **kw):
        fs = self.sample_rate
        lead = SIG.lead_frames(fs)
        self.clock.now += self.settle_s
        if self.on_capture:
            self.on_capture((lead + n) / fs)
        since0 = self.clock.now - self.rate_changed_at + lead / fs
        t = np.arange(n) / fs
        tau = sum(STEP_S * (since0 + t >= a) for a in self.steps_at)
        x = math.sqrt(2) * 10 ** (tone_dbv / 20) * np.sin(2 * np.pi * tone_hz * (t + tau))
        x = x + np.random.default_rng(5).normal(0.0, 10 ** (FLOOR_DBV[0] / 20) * math.sqrt(fs / 2 / 19980), n)
        self.clock.now += (lead + n) / fs
        if self.on_capture:
            self.on_capture(None)
        r = _Rec()
        r.left = r.right = x
        r.tone_hz, r.block_start, r.overloaded, r.seconds = tone_hz, lead, False, (lead + n) / fs
        return r


def _waits(monkeypatch, steps_at, settle_s=2.0, record_s=8.0):
    clock = _Clock()
    monkeypatch.setattr(CH, "_clock", clock)
    monkeypatch.setattr(CH, "RATE_WAIT_S", record_s)
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))

    class C:
        qa = _SteppingQA(48000, clock, steps_at, settle_s)

        def set_rate(self, rate):
            clock.now += 0.5
            self.qa = _SteppingQA(rate, clock, steps_at, settle_s)

    job = CH._Job(C(), ["rate-wait"])
    CH._rate_waits(job)
    return job


def test_the_wait_after_a_change_of_rate_ends_at_the_last_planted_step_counted_from_the_change(monkeypatch):
    steps = [2.9, 4.2, 6.6]               # seconds after the change, at lengthening intervals [design 2.2]
    job = _waits(monkeypatch, steps)
    assert [w["rate"] for w in job.readings["waits"]] == [48000, 96000]
    for rate in ("48000", "96000"):
        w = job.extra["rateWaits"][rate]
        lead = SIG.lead_frames(int(rate)) / int(rate)
        # timed from the change to the stream's first frame: the driver's 2 s settle included
        assert abs(w["sinceChangeS"] - (2.0 + lead)) < 1e-9, w
        blk = 0.17
        assert abs(w["lastStepS"] - steps[-1]) <= blk + 0.01, w
        assert steps[-1] <= w["rightFromS"] <= steps[-1] + 2 * blk + 0.01, w
        assert w["settled"] is True
    assert {w["rightFromS"] for w in job.readings["waits"]} == {w["rightFromS"] for w in job.extra["rateWaits"].values()}
    assert not job.notes


def test_with_no_step_the_reading_is_right_from_the_records_start_and_a_late_step_says_so(monkeypatch):
    job = _waits(monkeypatch, [])
    for w in job.extra["rateWaits"].values():
        assert w["lastStepS"] is None and w["rightFromS"] == w["sinceChangeS"]
    job = _waits(monkeypatch, [3.0, 9.6])           # the last step in the record's last quarter
    for w in job.extra["rateWaits"].values():
        assert abs(w["lastStepS"] - 9.6) <= 0.18 and w["settled"] is False, w
    assert any("still stepped" in n for n in job.notes)


def test_the_rate_wait_without_a_way_to_change_rate_says_it_was_not_timed():
    fake, qa = _analyzer()
    out = CH.run(Ctx(qa, fake), ["rate-wait"])
    assert not out.get("waitsS") and "rate-wait" not in out["stepsRun"]      # (none at all: fix round 1, K2)
    assert any("wait after a change of rate was not timed" in n for n in out["notes"])
    qa.close()


def test_steps_carry_words_for_the_person_and_an_unknown_step_is_refused():
    assert [s["key"] for s in CH.STEPS] == ["shorted", "loopback", "rate-wait", "swap", "polarity"]
    for s in CH.STEPS:
        assert s["needs"] in ("shorted", "loopback", "cell") and len(s["ask"]) > 40
        assert not any(ch.isdigit() and s["ask"][i - 1] == "-" for i, ch in enumerate(s["ask"]) if i)
    assert [s["key"] for s in CH.STEPS if s["default"]] == ["shorted", "loopback", "swap", "polarity"]
    fake, qa = _analyzer()
    with pytest.raises(ValueError):
        CH.run(Ctx(qa, fake), ["shorted", "warp"])
    qa.close()


# --- keeping the figures ----------------------------------------------------------------------------------------------

def _figures(**over):
    base = {"noise": [{"range": 0, "rate": 192000, "L": -116.0, "R": -116.3}],
            "harmonics": [{"range": 0, "underDb": 2, "channel": "L", "dbc": {"3": -118.0}}],
            "closeIn": [[[10.0, 4e-12], [100.0, 1e-12]]], "polarityKnown": True}
    base.update(over)
    out = characterisation_from(base).to_json()
    out.update({"rate": 192000, "wiring": "unbalanced", "stepsRun": ["shorted", "loopback", "polarity"],
                "ratesRead": [192000], "missingRates": [48000, 96000], "polarity": {"L": "non-inverting", "R": "non-inverting"},
                "notes": []})
    return out


UNIT = "UNIT-UNDER-TEST"


def test_keep_and_kept_round_trip_beside_the_baselines_and_leave_them_as_they_were(tmp_path):
    store = Store(tmp_path / "projects", config_dir=tmp_path / "config")
    base = {"floors": {"0": {"L": {"flat": -116.0}}}, "rate": 192000, "wiring": "unbalanced", "at": "then"}
    store.save_baselines({UNIT: {BL.key(192000, "unbalanced"): base}})
    figs = _figures()
    CH.keep(store, 192000, "unbalanced", figs, unit=UNIT)
    got = CH.kept(store, 192000, "unbalanced", unit=UNIT)
    assert got == figs and Characterisation.from_json(got).to_json() == Characterisation.from_json(figs).to_json()
    # the baselines are as they were, and nothing that reads a unit's baselines meets the characterisation
    allb = store.baselines()
    assert allb[UNIT] == {BL.key(192000, "unbalanced"): base}
    assert BL.unit_of(allb[UNIT], 192000, "unbalanced") == BL.unit_of({BL.key(192000, "unbalanced"): base}, 192000, "unbalanced")
    # the figures themselves never carry the unit's name (it is only the key, as for the baselines)
    assert UNIT not in json.dumps(got)
    # another rate, wiring or unit: nothing kept
    assert CH.kept(store, 48000, "unbalanced", unit=UNIT) is None
    assert CH.kept(store, 192000, "balanced", unit=UNIT) is None and CH.kept(store, 192000, "unbalanced") is None
    # the same through the file the store keeps (the config folder, or the file itself)
    assert CH.kept(tmp_path / "config", 192000, "unbalanced", unit=UNIT) == figs
    assert CH.kept(tmp_path / "config" / "baselines.json", 192000, "unbalanced", unit=UNIT) == figs


def test_a_later_run_replaces_what_it_measured_and_keeps_what_it_left_out(tmp_path):
    f = tmp_path / "baselines.json"
    CH.keep(f, 192000, "unbalanced", _figures(), unit=UNIT)
    later = _figures(noise=[{"range": 0, "rate": 48000, "L": -115.0, "R": -115.5}], harmonics=[],
                     closeIn=[[[10.0, 9e-12], [100.0, 5e-13]]], polarityKnown=False)
    later.update(stepsRun=["shorted", "loopback"], polarity={})
    later["waitsS"] = {"48000": 40.0}
    CH.keep(f, 192000, "unbalanced", later, unit=UNIT)
    got = CH.kept(f, 192000, "unbalanced", unit=UNIT)
    # the shorted inputs run again replace the whole of that part: the 192 kHz noise read before is not kept under the
    # new part's date (fix round 2, B1)
    assert got["noiseDbv"] == {"0|48000": {"L": -115.0, "R": -115.5}}
    assert got["harmonics"] == {}                              # measured again (nothing read): replaced
    assert got["polarityKnown"] is True and got["polarity"] == {"L": "non-inverting", "R": "non-inverting"}
    assert got["waitsS"] == {"48000": 40.0}
    assert got["closeInSRtHz"] == [[10.0, 4e-12], [100.0, 5e-13]]     # the lowest skirt seen so far [design 7.5]
    assert got["ratesRead"] == [48000] and got["missingRates"] == [96000, 192000]
    assert set(got["stepsRun"]) == {"shorted", "loopback", "polarity"}
    with pytest.raises(ValueError):
        CH.keep(f, 192000, "unbalanced", {"noiseDbv": {"5|48000": {"L": "loud"}}}, unit=UNIT)


def test_figures_that_belong_to_a_rate_reach_that_rates_record_and_the_rest_stays_with_the_runs(tmp_path):
    f = tmp_path / "baselines.json"
    figs = _figures(noise=[{"range": 0, "rate": r, "L": -116.0 - r / 1e6, "R": -116.3} for r in (48000, 96000, 192000)])
    figs.update(rate=48000, stepsRun=["shorted", "loopback", "rate-wait", "polarity"], ratesRead=[48000, 96000, 192000],
                missingRates=[])
    figs["waitsS"] = {"48000": 47.0, "96000": 31.0, "192000": 20.0}
    CH.keep(f, 48000, "unbalanced", figs, unit=UNIT)
    assert CH.kept(f, 48000, "unbalanced", unit=UNIT) == CH._merge(None, figs)
    # a DAC run at 192 kHz finds the noise and the wait read at 192 kHz in a run made at 48 kHz ...
    at192 = CH.kept(f, 192000, "unbalanced", unit=UNIT)
    assert BL.own_for_dac(at192, 0, 192000, "L") == -116.0 - 0.192
    assert Characterisation.from_json(at192).waits_s == {"48000": 47.0, "96000": 31.0, "192000": 20.0}
    # ... but not the loopback figures, which were read at 48 kHz, nor the polarity
    # (fix round 2, N3: none of them, not even empty, in that rate's record)
    assert not {"harmonics", "closeInSRtHz", "polarityKnown", "polarity", "channelDiff", "clipDbv"} & set(at192)
    assert set(at192["stepsRun"]) == {"shorted", "rate-wait"} and at192["ratesRead"] == [48000, 96000, 192000]
    # what 192 kHz's record held already stays, and nothing is written for a wiring the run wasn't made with
    later = _figures(noise=[{"range": 6, "rate": 48000, "L": -112.0, "R": -112.9}])
    later.update(rate=48000, stepsRun=["shorted"])
    CH.keep(f, 48000, "unbalanced", later, unit=UNIT)
    assert CH.kept(f, 192000, "unbalanced", unit=UNIT)["waitsS"]["192000"] == 20.0
    assert CH.kept(f, 96000, "balanced", unit=UNIT) is None


def test_own_for_dac_is_the_input_ranges_own_noise_at_that_rate_or_nothing():
    figs = _figures()
    assert BL.own_for_dac(figs, 0, 192000, "L") == -116.0 and BL.own_for_dac(figs, 0, 192000, "R") == -116.3
    assert BL.own_for_dac(Characterisation.from_json(figs), 0, 192000, "R") == -116.3
    assert BL.own_for_dac(figs, 0, 48000, "L") is None           # never another rate's figure
    assert BL.own_for_dac(figs, 6, 192000, "L") is None and BL.own_for_dac(None, 0, 192000, "L") is None
    with pytest.raises(ValueError):
        BL.own_for_dac(figs, 5, 192000, "L")


# --- the analyzer's own power-line figure from its shorted inputs [design 7.6; AES17 6.5.1, 5.2.11] -------------------

SHORTED_HUM = ((50.0, 1.0e-6), (150.0, 0.5e-6))       # Hz, volts RMS: pickup that reaches the shorted inputs too


class _HumOnShortedInputs(FakeAnalyzer):
    """The simulated analyzer with its mains pickup on the inputs whatever is connected to them (the fake adds it only
    on a connected input): a real unit's shorted inputs still pick up the mains."""

    def _at_input(self, v, name, fs, in_range, adc_db, started, frames_before, rng, connected):
        return super()._at_input(v, name, fs, in_range, adc_db, started, frames_before, rng, True)


def test_the_shorted_step_reads_the_analyzers_own_mains_bands_from_its_noise_records():
    from dac.meas import aes17more as A17M
    fake = _HumOnShortedInputs(realtime=False, distortion=(A2, A3), seed=3, hum=list(SHORTED_HUM))
    fake, qa = _analyzer(fake=fake)
    records = []
    real = qa.record

    def counted(*a, **kw):
        records.append(kw)
        return real(*a, **kw)
    qa.record = counted
    ctx = Ctx(qa, fake)
    out = CH.run(ctx, ["shorted"])
    qa.close()
    # no step and no capture of its own: the same one record per range as the noise
    assert ctx.asked == ["shorted"] and len(records) == len(CH._C.RANGES_DBV)
    assert CH.STEP_KEYS == ("shorted", "loopback", "rate-wait", "swap", "polarity")
    ch = Characterisation.from_json(json.loads(json.dumps(out)))
    width = A17M.POWER_LINE_BAND_SHARE * 50.0
    for rng in (0, 6):
        in_band = FLOOR_DBV[rng] + 10 * math.log10(width / 19980.0)    # the white floor in one 25 Hz band
        for c in "LR":
            bands = ch.own_mains(rng, 48000, c, 50.0)
            assert bands is not None and len(bands) == A17M.POWER_LINE_ORDERS, bands
            # the planted pickup at M = 1 and 3, with the floor in the band beside it; the others the floor alone
            for m, (hz, rms) in ((1, SHORTED_HUM[0]), (3, SHORTED_HUM[1])):
                want = 10 * math.log10(rms ** 2 + 10 ** (in_band / 10))
                assert abs(bands[m - 1] - want) < 0.3, (rng, c, m, bands[m - 1], want)
            for m in (2, 4, 5):
                assert abs(bands[m - 1] - in_band) < 2.0, (rng, c, m, bands[m - 1], in_band)
            # the 60 Hz figure is read from the same record: its first band (45 to 75 Hz) holds the 50 Hz pickup
            b60 = ch.own_mains(rng, 48000, c, 60.0)
            assert b60 is not None and abs(b60[0] - bands[0]) < 0.3 and abs(b60[1] - in_band) < 2.0
    # kept per range and capture rate beside the noise, and only at the rate read
    assert set(out["mainsDbv"]) == set(out["noiseDbv"])
    assert ch.own_mains(0, 192000, "L", 50.0) is None and ch.own_mains(0, 48000, "L", 55.0) is None


def test_the_shorted_steps_mains_figure_is_the_one_power_line_judges_by():
    # the figure the characterisation keeps reads in the same bands the DAC's power-line products are read in: a
    # shorted record of the planted pickup gives, through aes17more's own band arithmetic, the planted level
    from dac.meas import aes17more as A17M
    fs, n = 48000, 1 << 17
    t = np.arange(n) / fs
    x = math.sqrt(2) * 1e-6 * np.sin(2 * np.pi * 100.0 * t) + np.random.default_rng(2).normal(0.0, 1e-9, n)
    bands = CH.mains_bands_dbv(x, fs, 50.0)
    assert len(bands) == A17M.POWER_LINE_ORDERS and abs(bands[1] - (-120.0)) < 0.05, bands
    assert all(b < -150.0 for i, b in enumerate(bands) if i != 1), bands
    # a record too short for bins of a band's eighth: no figure rather than a wrong one
    assert CH.mains_bands_dbv(x[:1000], fs, 50.0) is None


def test_the_mains_figures_are_kept_by_rate_and_carried_over_as_the_noise_is(tmp_path):
    f = tmp_path / "baselines.json"
    mains = [{"range": 0, "rate": r, "mainsHz": 50.0, "L": [-139.0 - k for k in range(5)], "R": [-140.0] * 5}
             for r in (48000, 192000)]
    figs = _figures(noise=[{"range": 0, "rate": r, "L": -116.0, "R": -116.3} for r in (48000, 192000)], mains=mains)
    figs.update(rate=48000, stepsRun=["shorted", "loopback", "polarity"], ratesRead=[48000, 192000], missingRates=[])
    CH.keep(f, 48000, "unbalanced", figs, unit=UNIT)
    # a DAC run at 192 kHz finds the figure read at 192 kHz in a run made at 48 kHz, as it finds the noise
    at192 = Characterisation.from_json(CH.kept(f, 192000, "unbalanced", unit=UNIT))
    assert at192.own_mains(0, 192000, "L", 50.0) == [-139.0, -140.0, -141.0, -142.0, -143.0]
    # a later run that leaves the shorted step out keeps it; one that reads it again replaces the whole part, its
    # other rates' figures with it (fix round 2, B1)
    later = _figures(noise=[], harmonics=[])
    later.update(rate=48000, stepsRun=["loopback"])
    CH.keep(f, 48000, "unbalanced", later, unit=UNIT)
    assert Characterisation.from_json(CH.kept(f, 48000, "unbalanced", unit=UNIT)).own_mains(0, 48000, "R", 50) == \
        [-140.0] * 5
    again = _figures(noise=[{"range": 0, "rate": 48000, "L": -116.0, "R": -116.3}],
                     mains=[dict(mains[0], L=[-150.0] * 5)])
    again.update(rate=48000, stepsRun=["shorted"])
    CH.keep(f, 48000, "unbalanced", again, unit=UNIT)
    got = Characterisation.from_json(CH.kept(f, 48000, "unbalanced", unit=UNIT))
    assert got.own_mains(0, 48000, "L", 50) == [-150.0] * 5 and got.own_mains(0, 192000, "L", 50) is None


def test_an_older_characterisation_without_the_mains_figure_still_loads():
    old = _figures()
    old.pop("mainsDbv", None)
    old = json.loads(json.dumps(old))
    ch = Characterisation.from_json(old)
    assert ch.mains_dbv == {} and ch.own_mains(0, 192000, "L", 50.0) is None
    assert ch.own_noise(0, 192000, "L") == -116.0 and "mainsDbv" not in ch.to_json()
