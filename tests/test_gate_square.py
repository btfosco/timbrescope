"""The final gate's B3 (and errata E19): a tone near, but not on, a mains multiple, and the square of 'Impulse and
step', whose clock was called steered and whose continuity "failed" on a clean simulated DAC at 44.1 kHz.

What the gate traced, and what was found. The X11 square is asked at 100 Hz; at 44.1 kHz its whole-frame period makes
it 100.227 Hz. Read as a sine in blocks of 0.17 s (17.04 of its cycles), its own harmonics (a third of it at 300.68 Hz
and on) leaked into each block's phase by a share that changes from block to block: 2.6 us of scatter with no line on
another clock fitted at all. The 100 Hz mains multiple fitted beside the tone (0.04 of a cycle against it in a block)
multiplied that by about 3.3; it did not cause it. So every block is now a whole number of the tone's cycles; a part
that is not a sine is judged for continuity by its pilots and periods and is never the session's clock while a sine
part is there; and the square plays between pilots, as the impulse beside it does.

The gate's suggested rule, a line a block can't resolve left in the tone whatever it does over the record, was tried
and not kept: with the mains multiple planted at -100 dBV, left in the tone it moved a 100 or 120 Hz tone's blocks by
up to 5 ns ("cannot tell" at 0.45 Hz off in 0.17 s blocks and 0.9 Hz off in 0.1 s blocks), where fitted beside it the
same records read 0.03 to 0.1 ns and were confirmed. The table below holds that.

Tolerances: the scatter of a clean record against the 5 ns floor of 7.3 (it lies far under); the step's overshoot and
the impulse's peak within 0.3 % and 0.05 dB of the 48 kHz run's (13.2 %, -0.685 dB FS peak: the same DAC model)."""
import math
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from dac import model as M
from dac import thresholds as T
from dac.clock import blocks as BK
from dac.run import Plan
from dac.signals import make
from dac.sim.dac import SimulatedDac, capture, lines_of
from dac.sim.faults import FaultyFeed, fault

FS = 48000
T0 = 1.0
HUM_DBV = -100.0


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _truth(ppm, rate, fs=FS):
    return M.ClockFit.of(fs, rate, ppm=ppm, source="truth")


def _record(sig, rec_s, faults=(), *, fs=FS, ppm=5.0, hum_hz=(), noise_v=2e-6):
    d = SimulatedDac(ppm=ppm, noise_v=noise_v)
    rate = sig.spec.rate
    feed = FaultyFeed(sig.frames, list(faults), bits=sig.spec.bits, rate=rate)
    d.play(rate=rate, bits=sig.spec.bits, frames=feed.frames, lines=feed.lines(lines_of(sig)), start_s=0.0)
    left, _ = capture(d, fs, T0, int(round(rec_s * fs)))
    k = np.arange(len(left)) / fs
    for i, h in enumerate(hum_hz):
        left = left + 10 ** (HUM_DBV / 20.0) * math.sqrt(2.0) * np.cos(2 * math.pi * h * k + 0.4 + i)
    return left


# ------------------------------------------------------------------------------------------- (a) the table of offsets

OFFSETS_HZ = (0.05, 0.12, 0.227, 0.45, 0.9, 3.0)
RECORDS_S = (1.4, 0.4)          # 8 blocks of 0.17 s (the reading's default), and 4 shorter blocks of whole cycles


@pytest.mark.parametrize("rec_s", RECORDS_S)
@pytest.mark.parametrize("mains", (50.0, 60.0))
def test_tones_at_small_offsets_from_a_mains_multiple(rec_s, mains):
    """A sine just over the second mains multiple (100 or 120 Hz) by each of OFFSETS_HZ, on a clean simulated DAC
    5 ppm off the analyzer, read at both block lengths the code uses, without hum and with the mains multiple itself
    planted at -100 dBV on the analyzer's clock; then with a real slip (one frame played twice) half way into the third
    block. Clean: confirmed at every offset, the blocks whole cycles of the tone, the scatter far under 7.3's 5 ns floor;
    the multiple left in the tone only where it turns by under COINCIDENT_TURNS over the record, else fitted beside it.
    With the slip: "failed", the slip in its block (in four short blocks, which leave no two blocks beyond it on each
    side, "cannot tell": never passed)."""
    rate = 48000
    for off in OFFSETS_HZ:
        sig = make(M.spec("sine", rate, freq=2 * mains + off, level=-1.0))
        ft = sig.lines[0].freq
        for hum in ((), (2 * mains,)):
            clean = BK.block_check(_record(sig, rec_s, hum_hz=hum), FS, ft, _truth(5.0, rate))
            assert clean.word == "confirmed" and not clean.flagged, (off, hum, clean.text)
            # a line left in the tone moves its blocks a little over the record (up to 1.1 ns here); fitted, 0.1 ns
            share = 0.3 if (hum and clean.coincident) else 0.1
            assert clean.sigma_s < share * T.BLOCK_FLOOR_S, (off, hum, clean.sigma_s)
            cycles = clean.block_s * ft * (1 + 5e-6)
            assert cycles == pytest.approx(round(cycles), abs=0.02), (off, cycles)
            record_turns = abs(ft * (1 + 5e-6) - 2 * mains) * clean.blocks * clean.block_s
            assert (2 * mains in clean.coincident) == (record_turns <= BK.COINCIDENT_TURNS), (off, record_turns)
            if hum and not clean.coincident and record_turns < 1.0:      # within one bin of the record: beside it
                assert "beats with it through the blocks, so it is fitted beside the tone" in clean.text, clean.text
            assert "fewer than" not in clean.text or clean.blocks == BK.MIN_BLOCKS, clean.text
        at = int(round(rate * (T0 + 2.5 * clean.block_s)))
        slipped = BK.block_check(_record(sig, rec_s, [fault("repeat", at=at, count=1)], hum_hz=(2 * mains,)), FS, ft,
                                 _truth(5.0, rate))
        slips = [fl for fl in slipped.flagged if fl["kind"] == "slip"]
        if clean.blocks >= 2 * BK.MIN_BLOCKS:
            assert slipped.word == "failed" and slips and slips[0]["block"] in (1, 2, 3), (off, slipped.text)
        else:
            assert slipped.word != "confirmed" and slipped.flagged, (off, slipped.text)


@pytest.mark.parametrize("rec_s", RECORDS_S)
@pytest.mark.parametrize("line_hz", (250.0, 1000.0))
def test_tones_at_small_offsets_from_a_higher_multiple_and_a_usb_rate(rec_s, line_hz):
    """The review's rows for (a): the table above at a higher mains multiple (250 Hz, 5 x 50 Hz, among the square's
    and the others' harmonics) and at 1 kHz (the USB frame rate, and 20 x 50 Hz), at 44.1 kHz (the other family of
    rates), a few offsets each: clean, with the line itself planted at -100 dBV on the analyzer's clock, confirmed with
    the scatter under 0.3 of 7.3's floor; one frame played twice is never confirmed, and fails where the record has
    blocks enough on each side of it."""
    rate = 44100
    for off in (0.12, 0.45, 3.0):
        sig = make(M.spec("sine", rate, freq=line_hz + off, level=-1.0))
        ft = sig.lines[0].freq
        clean = BK.block_check(_record(sig, rec_s, hum_hz=(line_hz,)), FS, ft, _truth(5.0, rate))
        assert clean.word == "confirmed" and not clean.flagged, (off, clean.text)
        assert clean.sigma_s < 0.3 * T.BLOCK_FLOOR_S, (off, clean.sigma_s)
        at = int(round(rate * (T0 + 2.5 * clean.block_s)))
        slipped = BK.block_check(_record(sig, rec_s, [fault("repeat", at=at, count=1)], hum_hz=(line_hz,)), FS, ft,
                                 _truth(5.0, rate))
        assert slipped.word != "confirmed" and slipped.flagged, (off, slipped.text)
        if clean.blocks >= 2 * BK.MIN_BLOCKS:
            assert slipped.word == "failed", (off, slipped.text)


def test_the_gates_tone_beside_100_hz_is_fitted_beside_it_and_confirmed():
    """The gate's case on a sine: 100.227 Hz beside 100 Hz mains planted at -100 dBV, over a 1.4 s record (0.32 of a
    cycle over the record, 0.04 in a block). Fitted beside the tone at the cost the report states (about 3.3 times the
    predicted scatter, under two degrees of freedom left for the gate), the record is confirmed with a scatter under
    0.5 ns; left in the tone, the same line would move the blocks by about 2 ns."""
    rate = 44100
    sig = make(M.spec("sine", rate, freq=100.227, level=-1.0))
    ft = sig.lines[0].freq
    rep = BK.block_check(_record(sig, 1.4, hum_hz=(100.0,)), FS, ft, _truth(5.0, rate))
    assert rep.coincident == () and rep.word == "confirmed" and rep.sigma_s < 0.5e-9, rep.text
    assert "100 Hz (2 × 50 Hz) lies within one bin of the record of the tone and beats" in rep.text, rep.text
    assert rep.hum_inflation > 5.0 and rep.dof < 3.0


@pytest.mark.parametrize("rate", (44100, 96000))
def test_the_square_is_read_in_whole_cycles_at_every_rate(rate):
    """The X11 square (100 Hz asked; 100.227 Hz at 44.1 kHz) read as a sine on a clean DAC at the default capture
    rate, four blocks of 0.17 s: 44.1 kHz, the one rate of the six whose square is not 100 Hz, and 96 kHz (the gate's
    cases, run in demo over HTTP, read 1.4 s at all six rates: 2.5 ns at 176.4 and 192 kHz, see below): every block a whole number of its cycles, so its harmonics stay out of the blocks' phases; confirmed, its
    scatter under 7.3's 5 ns floor (2.6 us at 44.1 kHz before). At 176.4 and 192 kHz the DAC passes the harmonics to
    some 80 kHz, and a block's length, a whole number of capture frames, falls a sixth of a frame off 17 cycles, which
    leaves about 2.5 ns; at 44.1 to 96 kHz well under 1 ns."""
    fs = 192000
    sq = make(M.spec("square", rate))
    f = sq.lines[0].freq
    rep = BK.block_check(_record(sq, 0.7, fs=fs, noise_v=0.0), fs, f, _truth(5.0, rate, fs))
    assert rep.word == "confirmed" and not rep.flagged, rep.text
    assert rep.sigma_s < 0.2 * T.BLOCK_FLOOR_S, rep.sigma_s
    cycles = rep.block_s * f * (1 + 5e-6)
    assert cycles == pytest.approx(round(cycles), abs=0.01) and round(cycles) == 17


def _own(sig):
    return [ln.freq for ln in sig.lines if ln.role == "own" and ln.channel == "L"]


def _square_record(sig, rec_s, ppm, *, fs=192000, slip_at_s=None):
    """The square as a DAC with a flat band to 0.45 of its rate plays it (its own lines summed: the simulated DAC
    takes 4 to 10 s a record at these rates), captured from T0 on the DAC's clock ppm off the analyzer's, so the
    record starts within a few capture frames of one of its edges; slip_at_s: one frame played twice that many
    seconds into the record (the DAC's time behind by a frame from there)."""
    k = np.arange(int(round(rec_s * fs)), dtype=float)
    tau = (T0 + k / fs) * (1.0 + ppm * 1e-6)
    if slip_at_s is not None:
        tau = np.where(k / fs >= slip_at_s, tau - 1.0 / sig.spec.rate, tau)
    f = sig.lines[0].freq
    z1 = np.exp(2j * math.pi * ((f * tau) % 1.0))
    x = np.zeros(len(k))
    zn, n = np.ones(len(k), dtype=complex), 0
    # every line a whole multiple of the tone: its phasor the tone's raised to that power, step by step
    for ln in sorted(sig.lines, key=lambda ln: ln.freq):
        if ln.channel == "L" and ln.role in ("tone", "own") and ln.freq < 0.45 * sig.spec.rate:
            m = int(round(ln.freq / f))
            zn, n = zn * z1 ** (m - n), m
            x += ln.amp * np.real(zn * np.exp(1j * ln.phase))
    return x


@pytest.mark.parametrize("rate", (48000, 192000))
def test_the_squares_blocks_start_where_its_cycle_is_flat_at_any_dac_offset(rate):
    """The review of B3: whole cycles alone left a block up to half a capture frame off them, and with the capture
    starting on one of the square's edges its block ends sat on edges and walked across them: at -20 ppm the clean
    square read 'cannot tell' with 72 to 77 ns of scatter at every rate, at -10 ppm 74 ns at 48 kHz. Given the
    square's own lines, its blocks start where its cycle is flattest (and a mains multiple on one of its harmonics,
    300 Hz here, is not fitted over the record, which left 4 ns): confirmed at -20, -10, +5 and +12.3 ppm with the
    scatter under a tenth of 7.3's 5 ns floor, every time reported still counted from the record's first frame; read
    without them, the same records go over the floor. A frame played twice is never confirmed."""
    fs = 192000
    sq = make(M.spec("square", rate))
    f = sq.lines[0].freq
    worst_plain = 0.0
    for ppm in (-20.0, -10.0, 5.0, 12.3):
        x = _square_record(sq, 1.4, ppm)
        rep = BK.block_check(x, fs, f, _truth(ppm, rate, fs), own=_own(sq))
        assert rep.word == "confirmed" and not rep.flagged, (ppm, rep.text)
        assert rep.sigma_s < 0.1 * T.BLOCK_FLOOR_S, (ppm, rep.sigma_s)
        # the blocks start within the first cycle, a quarter of it from an edge, and their times say so
        cycle_s = 1.0 / f
        t0 = float(rep.t_s[0]) - (rep.block_s - 1.0 / fs) / 2.0
        assert 0.0 < t0 < cycle_s and abs((t0 / cycle_s) % 0.5 - 0.25) < 0.05, (ppm, t0)
        worst_plain = max(worst_plain, BK.block_check(x, fs, f, _truth(ppm, rate, fs)).sigma_s)
    assert worst_plain > T.BLOCK_FLOOR_S, worst_plain
    x = _square_record(sq, 0.7, -20.0, slip_at_s=0.3)
    rep = BK.block_check(x, fs, f, _truth(-20.0, rate, fs), own=_own(sq))
    assert rep.word != "confirmed" and rep.flagged, rep.text
    x = _square_record(sq, 1.4, -20.0, slip_at_s=0.6)
    rep = BK.block_check(x, fs, f, _truth(-20.0, rate, fs), own=_own(sq))
    slips = [fl for fl in rep.flagged if fl["kind"] == "slip"]
    assert rep.word == "failed" and slips and abs(slips[0]["slipAtS"] - 0.6) < rep.block_s, rep.text


# -------------------------------------------------------------------------- (b) end to end: Impulse and step at 44.1 kHz

def _settings(rate, read_s, what="Impulse and step"):
    from test_dac_app_acquire import _settings as base
    s = base(source="Audio device", device="sim-sharp-filter", rate=rate, acquisitionS=read_s,
             checks="Rate, level and continuity")
    s.setdefault("oob", {})["what"] = what
    return s


def _run(tmp_path, s, meas="oob"):
    from test_dac_app_acquire import _analyzer, _ctx
    fake, qa = _analyzer(FS)
    raw = DS.acquire(_ctx(qa, s, Path(tmp_path)), meas)
    return raw, DA.analyse(raw, s)


def _reading(res, proc, key, ch="L"):
    r = next(x for x in res["dac"]["results"] if x["procedure"] == proc)
    return next(x for x in r["readings"] if x["key"] == key and x.get("channel") == ch)


def test_impulse_and_step_at_44_1_khz_is_continuous_and_its_clock_not_steered(tmp_path):
    """The gate's d44-imp in demo: the impulse and the square, each between pilots, read for 1.4 s. Continuity
    confirmed (by the pilots), the clock not called steered, and the eight impulse and step figures numbers, as at
    48 kHz (step overshoot 13.2 %, impulse peak -0.685 dB FS peak)."""
    raw, res = _run(tmp_path, _settings(44100, 1.4))
    rows = {p["name"]: p for p in raw.meta["parts"]}
    assert set(rows) == {"impulse", "square"} and all(p["meta"]["plan"]["pilots"] for p in rows.values())
    cont = next(p for p in res["dac"]["paths"] if p["name"] == "continuity")
    assert cont["word"] == "confirmed", cont["detail"]
    assert "square" in cont["figures"]["byPilots"] and "blocksNotUsed" in cont["figures"]["parts"]["square"]
    gate = res["dac"]["clock"]["gate"]
    assert gate is None or gate["ok"], gate
    for ch in ("L", "R"):
        for key in ("impulsePeak", "impulsePeakSamples", "stepPeak", "stepOvershoot"):
            r = _reading(res, "spectra.x11_impulse", key, ch)
            assert r["value"] is not None, (key, ch, r.get("reason"))
        assert _reading(res, "spectra.x11_impulse", "stepOvershoot", ch)["value"] == pytest.approx(13.2, abs=0.3)
        assert _reading(res, "spectra.x11_impulse", "impulsePeak", ch)["value"] == pytest.approx(-0.685, abs=0.05)


def test_a_square_is_never_the_sessions_clock_beside_a_sine(tmp_path, monkeypatch):
    """The square's fundamental (-3.9 dBFS) stands over a tone at -20 dB re L1, and was the session's clock by
    amplitude; a part that is not a sine is chosen only when no sine part was checked."""
    plans = DS.plans

    def two(meas, s, **kw):
        ps = {p.name: p for p in plans(meas, s, **kw)}
        return [Plan(n, ps[n].spec, seconds=0.5, ranges="one", pilots=ps[n].pilots) for n in ("square", "t20")]
    monkeypatch.setattr(DS, "plans", two)
    s = _settings(44100, 0.5, what="All")
    raw, res = _run(tmp_path, s)
    assert [p["name"] for p in raw.meta["parts"]] == ["square", "t20"]
    assert res["dac"]["clock"]["fromPart"] == "t20", res["dac"]["clock"]


def test_x18_leaves_out_a_part_its_fit_does_not_describe():
    """With every part timed (item 3), X18 fits the clock's offset against time over all of them; at 176.4 kHz the
    rate check's tone (88.1 kHz, over CONTINUITY_TOP_SHARE of the rate, its image beside it) was fitted at 1246 ppm
    against 12.3 ppm for the rest, and the drift read -9.2 ppm/s. It is left out of the drift; the rest give 0.002."""
    import types
    from dac.meas import lowlevel as LL

    def part(name, kind, ppm, at, rate=176400, **kw):
        sig = make(M.spec(kind, rate, **kw))
        fit = M.ClockFit.of(192000, rate, ppm=ppm, source="tone")
        return types.SimpleNamespace(name=name, spec=sig.spec, sent=sig, grid=types.SimpleNamespace(fit=fit),
                                     capture=types.SimpleNamespace(meta={"atS": at}))
    parts = {"left": part("left", "sine", 12.30, 0.0, freq=997.0), "ratecheck": part("ratecheck", "ratecheck", 1246.3, 7.4),
             "t20": part("t20", "sine", 12.30 + 0.002 * 8.4, 8.4, freq=997.0),
             "zero": part("zero", "sine", 12.30 + 0.002 * 26.2, 26.2, freq=997.0)}
    res = LL.x18_clock(M.MeasInput(parts=parts, settings={}, record={}))
    assert res.reading("clockDriftOverTime").value == pytest.approx(0.002, rel=1e-6)
