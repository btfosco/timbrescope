"""The DAC's clock and what is read against it: the pilots' check (a USB line beside the tone: tests/
test_dacfix_usb_beside.py), the span between two pilots, the weighted low-pass on a short record, and the low-level procedures' idle references and graphs. Simulated
DAC and analyzer only; the planted figures are this file's own."""
import math

import numpy as np
import pytest

import test_dac_beyond_lowlevel as TL
from dac import filters as F
from dac import meas
from dac import model as M
from dac import run as RUN
from dac import signals
from dac.clock import blocks as BK
from dac.clock import coherent as C
from dac.model import spec
from dac.sim.dac import SimulatedDac
from app import dacanalyse as DA
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from test_dac_run import _analyzer, _native_dir  # noqa: F401

FS = 48000


# ---- the pilots' check -------------------------------------------------------------------------------------------------

def test_a_confirmed_pilot_check_says_a_rate_that_came_back_is_not_covered():
    """4.167 ppm for 5 s between the pilots is one 48 kHz frame, which a frame lost there can hide: the two pilots'
    rates are the same either way, so the word may stand but not without saying so."""
    got = BK.pilot_slip(0.3, 0.3, 0.0, 997.0, FS, scatter_s=1e-9)
    assert got["word"] == "confirmed" and "came back" in got["text"], got["text"]
    slipped = BK.pilot_slip(0.3, 0.3 + 2 * math.pi * 997.0 / FS, 0.0, 997.0, FS, scatter_s=1e-9)
    assert slipped["word"] == "failed" and "came back" not in slipped["text"]


# ---- the span between pilots found in the wide envelope blocks ------------------------------------------------------------

def _headroom_part(folder, monkeypatch, shift_s):
    """The full-scale headroom sequence at 44.1 kHz between pilots (the 10 ms envelope blocks can't part it from them),
    the placing moved by shift_s (positive: the signal is read later)."""
    placed = RUN._placed

    def moved(*a, **k):
        fit, how = placed(*a, **k)
        a0, a1, a2 = fit.a
        return M.ClockFit(fit.fs_capture, fit.rate, (a0 - shift_s, a1, a2), fit.sigma_s, fit.source), how
    monkeypatch.setattr(RUN, "_placed", moved)
    fake, qa = _analyzer(FS)
    dev = Device(id="sim-wide", name="Test DAC", transport="usb", channels=2, rates=(44100,), formats=("int24",),
                 volume=False, mute=False)
    sink = SimulatedSink([(dev, SimulatedDac(name="Test DAC", ppm=5.0, noise_v=1e-6))], folder, guard=False,
                         now=lambda: float(fake.source_time_s))
    sink.on_open = lambda d, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest("sim-wide", 44100, 24))
    try:
        return RUN.Runner(qa, stream).part(RUN.Plan(
            "headroom:mls:1", spec("headroom-mls", 44100, params={"fraction": 1.0}), seconds=0.25, ranges="one",
            pilots=True))
    finally:
        stream.close()


def test_a_wide_signal_placed_right_between_its_pilots_is_still_read(tmp_path, monkeypatch):
    m = _headroom_part(tmp_path, monkeypatch, 0.0).capture.meta
    assert "signalSpan" in m and m["analysis"]["fit"] == "pilots", m["pilots"]


@pytest.mark.parametrize("shift_s", [-0.09, -0.07, 0.07, 0.09])
def test_a_wide_signal_placed_into_a_pilot_is_refused(tmp_path, monkeypatch, shift_s):
    m = _headroom_part(tmp_path, monkeypatch, shift_s).capture.meta
    assert "signalSpan" not in m, (m["pilots"]["spans"], m["signalSpan"])
    assert "does not lie between the pilots" in m["pilots"]["why"], m["pilots"]["why"]


# ---- the weighted low-pass on a short record --------------------------------------------------------------------------------

def _split(x):
    z = np.zeros(len(x))
    return M.Split(method="period-average", lines={"L": [], "R": []}, coherent={"L": z, "R": z},
                   remainder={"L": x, "R": z})


@pytest.mark.parametrize("weight", ["CCIR-RMS", "A", "468"])
@pytest.mark.parametrize("fs,seconds", [(192000, 0.25), (96000, 0.25), (48000, 0.25), (192000, 1.4)])
def test_a_20_hz_line_is_weighted_as_at_20_hz_on_a_short_record(fs, seconds, weight):
    n = int(fs * seconds)
    x = math.sqrt(2.0) * np.sin(2.0 * np.pi * 20.0 * np.arange(n) / fs + 0.3)
    got = C.band_sum(_split(x), "L", 20.0, 20000.0, fs=fs, weight=weight, lowpass=True)
    assert abs(10.0 * math.log10(got / float(F.weighting(weight, 20.0)))) <= F.LOWPASS_FLAT_DB, 10.0 * math.log10(got)


def test_white_noise_through_the_weighted_low_pass_reads_as_before(monkeypatch):
    x = np.random.default_rng(1).standard_normal(48000)
    args = dict(fs=192000, weight="CCIR-RMS", lowpass=True)
    got = C.band_sum(_split(x), "L", 20.0, 20000.0, **args)
    monkeypatch.setattr(C, "_lobe_excess", lambda *a: 0.0)
    assert got == pytest.approx(C.band_sum(_split(x), "L", 20.0, 20000.0, **args), rel=1e-6)


# ---- idle references: digital zero is dither alone ---------------------------------------------------------------------------

def _zero(mode):
    sig = signals.make(spec("zero", 48000, zero=mode))
    return TL._part("zero", sig, SimulatedDac(noise_v=10e-6, seed=9), seconds=2.0)


def test_all_zero_codes_are_no_idle_reference_for_jitter():
    parts = TL._jitter_parts()
    parts["zero"] = _zero("codes")
    res = meas.run("lowlevel.x15_jitter", TL._inp(parts))
    r = res.reading("jitter", "L")
    assert r.is_dash and "all-zero codes" in r.reason, r.words()
    pairs = [p for c in res.record["jitter"].values() for o in c.values() for p in o["pairs"]]
    assert pairs and all(p["atZero"] is None and not p["called"] for p in pairs)
    # the dithered zero still is one
    good = meas.run("lowlevel.x15_jitter", TL._inp(TL._jitter_parts()))
    assert any(p["called"] for c in good.record["jitter"].values() for o in c.values() for p in o["pairs"])


def test_all_zero_codes_are_not_read_as_the_dacs_own_noise_at_digital_zero():
    parts = TL._noise_parts(lambda s: SimulatedDac(noise_v=20e-6, seed=s))
    parts["zero"] = _zero("codes")
    res = meas.run("lowlevel.x26_own_noise", TL._inp(parts))
    for ch in "LR":
        r = res.reading("ownNoise:zero", ch)
        assert r.is_dash and "all-zero codes" in r.reason, r
        assert res.reading("ownNoiseModulation", ch).is_dash
        assert not res.reading("ownNoise:t60", ch).is_dash


# ---- graph points and their readings ----------------------------------------------------------------------------------------

def _gated(res, key, ch):
    before = list(res.readings)
    at = next(i for i, r in enumerate(before) if r.key == key and r.channel == ch)
    res.readings[at] = M.dash(key, before[at].label, before[at].unit, "gated", channel=ch)
    DA._finish_series(res, before, {})


def test_the_table_by_rate_hides_a_dashed_point_where_the_record_and_a_part_give_one_figure():
    """thdnL from the record at 44.1 kHz and from a part's left channel at 48 kHz: a series each, each point hidden
    with its own reading."""
    sig = signals.make(spec("sine", 48000, freq=1000.0, level=-1.0))
    parts = {"rate:48000": TL._part("rate:48000", sig, SimulatedDac())}
    rec = {"byRate": {"44100": {"thdnL": {"value": -110.0, "unit": "dB"}}}}
    res = meas.run("lowlevel.x24_rates", TL._inp(parts, record=rec))
    s = {x.channel: x for x in res.series if x.key.startswith("rates:thdnL")}
    assert set(s) == {"", "L"} and s[""].y == [-110.0, None], {c: x.y for c, x in s.items()}
    assert s["L"].y == [None, pytest.approx(res.reading("rateThdn:48000", "L").value)]
    _gated(res, "rateThdn:48000", "L")
    assert s["L"].y == [None, None] and s[""].y == [-110.0, None]
    _gated(res, "rate:44100:thdnL", "")
    assert s[""].y == [None, None]


def test_the_low_level_traces_name_their_points_readings_or_none():
    """Every measured trace of the low-level procedures says which of its points are readings, so none is matched by
    value: a noise at one offset that equals the floor's reading stays when that reading is dashed."""
    sweep = signals.make(spec("slow-sweep", 48000, params={"under_tone": False}))
    tone = signals.make(spec("sine", 48000, freq=1000.0, level=-80.0))
    done = [meas.run("lowlevel.x15_jitter", TL._inp(TL._jitter_parts())),
            meas.run("lowlevel.x18_clock", TL._inp(TL._jitter_parts(ppm=20.0)))]
    idle = meas.run("lowlevel.x8_idle_tones", TL._inp({
        "slow": TL._part("slow", sweep, SimulatedDac(noise_v=10e-6)),
        "floor": TL._part("floor", tone, SimulatedDac(noise_v=10e-6))}))
    for res in done + [idle]:
        assert res.series
        for s in res.series:
            assert s.role != "measured" or getattr(s, "reading_keys", None) is not None, (res.procedure, s.key)
    s = next(x for x in idle.series if x.key == "idleNoise:slow:L")
    s.y = [idle.reading("idleFloor", "L").value] + list(s.y)[1:]
    drawn = list(s.y)
    _gated(idle, "idleFloor", "L")
    assert s.y == drawn
