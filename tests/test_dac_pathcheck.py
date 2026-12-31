"""Path verification by measurement [design 6.1 to 6.4, 4.3, 12.3]: dac.pathcheck.

[design T12, T24]: a simulated 24-bit path that keeps 16 bits by each of [design Appendix B]'s five rules; the N + 1
tone, the low-bits pair and the sub-LSB tone give the table's results and dither_way names the rule; dithered for N bits the
tone shows no harmonics under any rule. [design T14]: clean paths (slow, minimum-phase and absent filters, a filter
that stops below half the rate, a noisy DAC) never answer "failed" and never "confirmed" on no evidence.
[design T1]: every path fault of [design 13.1] that a path check is for is caught, planted with dac.sim.faults.

Where the expected figures come from: the five rules' harmonics, level shifts and low-bits results
[design Appendix B; design 6.2, "Word length, a third way"]; the floored sub-LSB tone, a square near -94.2 dBFS with its
third 9.54 dB lower (20 lg 3; [design 6.2] rounds it to 9.6) [design 6.2, "Word length, a second way"]; the toggle's
fall of 3 to 9 dB per bit (the 3 dB is [AES17 6.7.3 b]'s, the 9 dB the program's own [design 6.2]), read in a narrow
band where the clause asks for its band-pass filter [AES17 5.2.9], a stated departure; the rate check's image 100 Hz
above the tone, and at 26.0 kHz for 44.1 kHz material resampled to 48 kHz [design 6.2, "Rate"]; DoP's lock and its hiss, the tone about 54 dB under full scale and about -56 dBFS of noise in
20 kHz [design 4.4; DoP 1.1 §4]; the DSD-to-PCM offset of 0 or about -6 dB [design 9.2; SA-CD Part 2 E.1]; dithered
16-bit silence [design Appendix B]; the de-emphasis figures [design Appendix B; design 6.2]; the level check's 1 dB
against the maker's figure and 0.05 dB against an earlier run, starting values [design 15.2]. The path checks
themselves, their thresholds and their words are the program's own [design 6, 7.3]; the tolerances asserted here are
this file's own judgement.

Parts are built here from a SimulatedDac (dac.sim.capture with the analyzer's floor), the clock fit, the resampler
and the split; the runner (dac.run) is not used. The compiled resampler, if built at all, goes to a
temporary folder of this module's own."""
from __future__ import annotations

import dataclasses
import json
import math

import numpy as np
import pytest

from dac import dither as D
from dac import filters as FL
from dac import native as N
from dac import names as NM
from dac import pathcheck as PC
from dac import signals
from dac import text as X
from dac import thresholds as T
from dac.checkvalues import B
from dac.clock import coherent as C
from dac.clock import fit as CF
from dac.clock import resample as R
from dac.errors import Refused
from dac.meas import run as meas_run
from dac.model import WORDS, Capture, MeasInput, Part, PathCheck, Result, spec
from dac.sim.dac import SimulatedDac, capture, filter_response, lines_of
from dac.sim.faults import FaultyFeed, fault
from dac.sink.base import Device, OpenRequest, Readback, StreamStatus
from dac.sink.simulated import SimulatedSink
from conftest import run_native_dir  # noqa: E402

RATE = 48000
FS = 48000                 # capture rate for the low-level parts (the grid is then the DAC's own rate)
FS_HI = 96000              # capture rate for the rate check: the image at 24.05 kHz is under the analyzer's cut
FS_DEFAULT = 192000        # the default capture rate [design 7.1]
FULL_V = 2.0               # the simulated DAC's full scale, volts RMS
T0 = 0.5                   # capture starts this long after the play: the sharp filter's start has rung down
TONE = 1000.0              # the low-level tones (moved by the loop to 1000.05 Hz: a period of 0.417 s)
NOISY_V = FULL_V * 10 ** (-95.0 / 20.0)   # [design T14]'s noisy DAC: its noise at -95 dBFS in 20 Hz to 20 kHz


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


# ---------------------------------------------------------------------------------------------------------- helpers

def _make(kind, rate=RATE, **kw):
    return signals.make(spec(kind, rate, **kw))


def _part(name, sig, *, faults=(), dac=None, fs=FS, seconds=0.9, fit="auto", stream_bits=24, noise_dbv=-116.0,
          dac_kw=None):
    """The signal played (as `stream_bits` codes) through the faults into a SimulatedDac, captured, fitted (the fit,
    or unity when the tone is too weak to time), brought onto the grid and split."""
    rate = sig.spec.rate
    shift = stream_bits - sig.spec.bits
    feed = FaultyFeed(lambda s, n: sig.frames(s, n).astype(np.int64) << shift, list(faults), bits=stream_bits,
                      rate=rate)
    d = dac if dac is not None else SimulatedDac(full_scale_v=FULL_V, **(dac_kw or {}))
    d.play(rate=feed.rate, bits=stream_bits, frames=feed.frames, lines=feed.lines(lines_of(sig)), start_s=0.0)
    left, right = capture(d, fs, T0, int(seconds * fs), analyzer_noise_dbv=noise_dbv)
    cap = Capture(fs, left, right, 0, False, sig.spec, sig.digest)
    cf = CF.unity(fs, rate)
    if fit == "auto":
        try:
            cf = CF.fit(left, right, fs, rate, sig.lines)
        except Refused:
            pass
    try:
        grid = R.to_grid(cap, cf, sig.period, rate, kind="pcm")
    except ValueError:              # shorter than one period (997 Hz loops over a second): every grid sample
        grid = R.to_grid(cap, cf, 0, rate, kind="pcm")
    try:
        sp = C.split(grid, sig)
    except ValueError:
        sp = None
    return Part(name, sig.spec, sig, cap, grid, sp)


def _low_parts(rule, *, keep=16, n_bits=16):
    """The five signals of [design 6.2]'s third way through a 24-bit path keeping `keep` bits by `rule` (None: all
    24)."""
    flt = [fault("keep-bits", keep=keep, rule=rule)] if rule else []
    sigs = {
        "n1": _make("lowlevel-dithered", bits=n_bits + 1, freq=TONE, params={"n_bits": n_bits}),
        "n": _make("lowlevel-dithered", bits=n_bits, freq=TONE),
        "lowbits:offset": _make("lowbits", bits=n_bits + 4, freq=TONE, params={"offset": True}),
        "lowbits:plain": _make("lowbits", bits=n_bits + 4, freq=TONE, params={"offset": False}),
        "sublsb": _make("sublsb", freq=TONE),
    }
    return {nm: _part(nm, s, faults=flt, fit="unity") for nm, s in sigs.items()}


def _tone(level=-20.0, freq=TONE, channels="LR", rate=RATE):
    return _make("sine", rate=rate, freq=freq, level=level, channels=channels)


def _toggles(lo=12, hi=24, seconds=0.3, **kw):
    return {k: _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}), seconds=seconds, fit="unity", **kw)
            for k in range(lo, hi + 1)}


def _evidence_ok(pc: PathCheck):
    """[design T14]: a check that says "confirmed" shows what it rests on."""
    if pc.word != "confirmed":
        return
    f = pc.figures
    if pc.name == "rate":
        assert f["toneSeen"] and f["imageSeen"], pc
    elif pc.name == "word length (toggle)":
        assert f["bitsInUse"] == f["bits"], pc
    elif pc.name == "word length (sub-LSB tone)":
        assert f["way"] == "clean" and f["noiseDbfs"] < f["l16Dbfs"] - PC.DITHER16_MARGIN_DB, pc
    elif pc.name == "channels":
        assert f["left"]["ownSeen"] and f["right"]["ownSeen"], pc
    elif pc.name == "continuity":
        assert f["checked"] and f["smallestSlipS"] is not None, pc
    elif pc.name == "level":
        assert f.get("makerOk") or f.get("earlierOk"), pc


# ------------------------------------------------------------------- [design T12, T24, Appendix B]: the five rules

def _row_check(rule, pc, parts):
    row = B["truncation"][rule]
    seen = pc.figures["seen"]
    assert pc.word == "failed" and pc.figures["rule"] == rule, (rule, pc.detail)
    assert seen["harmonics"] == row["harmonics"], (rule, seen)
    assert seen["offset"] == row["offset"] and seen["plain"] == row["plain"], (rule, seen)
    assert seen["sublsb"] == row["sublsb"], (rule, seen)
    # the tone's level moves as [design Appendix B] says (0, -2.0, +2.0, -2.6 dB), within 0.15 dB
    assert abs(seen["shift"] - row["tone_shift_db"]) <= 0.15, (rule, seen["shift"])
    # the harmonics' levels at N = 16: within 1.0 dB of the table's figures, 1.5 dB where it says "near"
    tol = 1.5 if row["levels_near"] else 1.0
    got = {int(k): v for k, v in pc.figures["harmonics"].items()}
    for h, want in row["levels_dbfs"].items():
        assert h in got and abs(got[h] - want) <= tol, (rule, h, got.get(h), want)
    # dithered for N bits: no harmonics under any rule
    assert pc.figures["nHarmonics"] == [], (rule, pc.figures["nHarmonics"])
    # the sub-LSB tone alone: a square wave near -94.2 dBFS with its third 9.54 dB lower (20 lg 3; [design 6.2] rounds
    # it to 9.6) (floor), else gone
    # [design 6.2, "Word length, a second way"; Appendix B]
    sub = PC.sublsb(parts["sublsb"], FULL_V)
    assert sub.word == "failed", (rule, sub.detail)
    if row["sublsb"] == "square":
        assert sub.figures["way"] == "square"
        sq = B["sublsb_floored"]
        assert abs(sub.figures["toneDbfs"] - sq["tone_dbfs"]) <= 0.3, sub.figures
        assert abs(-sub.figures["thirdDbc"] - sq["third_below_db"]) <= 0.3, sub.figures
    else:
        assert sub.figures["way"] == "gone", (rule, sub.figures)


@pytest.mark.parametrize("rule", D.RULES)
def test_each_rule_gives_appendix_b_and_is_named(rule):
    parts = _low_parts(rule)
    pc = PC.dither_way(parts["n1"], parts["n"], parts["lowbits:offset"], parts["lowbits:plain"], parts["sublsb"])
    _row_check(rule, pc, parts)
    assert pc.word in WORDS and "passed" not in pc.detail


def test_a_path_that_keeps_every_bit_shows_no_rounding():
    parts = _low_parts(None)
    pc = PC.dither_way(parts["n1"], parts["n"], parts["lowbits:offset"], parts["lowbits:plain"], parts["sublsb"])
    assert pc.word == "confirmed" and pc.figures["rule"] is None, pc.detail
    assert pc.figures["seen"]["harmonics"] == "none"
    sub = PC.sublsb(parts["sublsb"], FULL_V)
    # clean, but a clean tone does not show every bit kept (a shorter word dithered under the noise reads the same)
    assert sub.word == "cannot tell" and sub.figures["way"] == "clean", sub.detail


def test_the_n_bit_tone_shows_no_harmonics_under_any_rule():
    sig = _make("lowlevel-dithered", bits=16, freq=TONE)
    for rule in D.RULES:
        p = _part("n", sig, faults=[fault("keep-bits", keep=16, rule=rule)], fit="unity", seconds=0.5)
        r = PC._Rec(p, "L")
        f = sig.lines[0].freq
        assert r.seen(f)
        assert not any(r.seen(h * f) for h in range(2, PC.HARMONICS_READ + 1)), rule


def test_missing_signals_leave_the_rule_unnamed():
    parts = _low_parts("nearest-even")
    pc = PC.dither_way(parts["n1"], parts["n"], None, None, None)
    assert pc.word == "cannot tell" and pc.figures["rule"] is None, pc.detail
    # nearest-even and toward-zero both show odd harmonics; the shift alone parts them, so it is named only with all
    assert set(pc.figures["matches"]) == {"nearest-even"}


# ------------------------------------------------------------------------------ [design T14]: clean paths


def test_a_16_bit_stream_says_it_cannot_carry_the_dither_test():
    """[design 6.2, "Word length, a third way"]: at 16 bits the run plays n1 dithered for 16 bits (asking whether the
    path keeps 15) and no sub-LSB tone, so the check said "cannot tell ... some signals could not be read". The true
    reason: a 16-bit stream has no room for the 17-bit word that asks whether all 16 bits are kept. The words say so and
    what would show it, and nothing is made up: still "cannot tell", with the rule unnamed."""
    sigs = {
        "n1": _make("lowlevel-dithered", bits=16, freq=TONE, params={"n_bits": 15}),
        "n": _make("lowlevel-dithered", bits=15, freq=TONE),
        "lowbits:offset": _make("lowbits", bits=16, freq=TONE, params={"offset": True}),
        "lowbits:plain": _make("lowbits", bits=16, freq=TONE, params={"offset": False}),
    }
    parts = {nm: _part(nm, sg, fit="unity", stream_bits=16) for nm, sg in sigs.items()}
    got = [parts.get(nm) for nm in ("n1", "n", "lowbits:offset", "lowbits:plain", "sublsb")]
    pc = PC.dither_way(*got, full_scale_v=FULL_V, stream_bits=16)
    assert pc.word == "cannot tell" and pc.figures["rule"] is None and pc.figures.get("noRoom"), pc.detail
    for words in ("a 16-bit stream can't carry this test", "no room for a 17th bit", "keeps 15 bits",
                  "24-bit stream", "toggle check"):
        assert words in pc.detail, (words, pc.detail)
    assert "could not be read" not in pc.detail
    # through the procedure, the stream's word length from the settings
    res = meas_run("path.dither", MeasInput(parts=parts, settings={"dac": {"bits": 16}}))
    assert res.checks[0].word == "cannot tell" and "17th bit" in res.checks[0].detail
    # where the word length is not known, the old words stand: nothing is assumed
    assert "could not be read" in PC.dither_way(*got, full_scale_v=FULL_V).detail
    assert PC._nth(21) == "21st" and PC._nth(17) == "17th" and PC._nth(12) == "12th"

CLEAN = {
    "slow filter": {"filter": "slow"},
    "minimum-phase filter": {"filter": "minimum"},
    "no filter (zero-order hold)": {"filter": "none"},
    "a noisy DAC": {"noise_v": NOISY_V},
}


@pytest.mark.parametrize("case", sorted(CLEAN))
def test_clean_paths_never_fail_and_never_confirm_on_no_evidence(case):
    kw = CLEAN[case]
    rc = _part("ratecheck", _make("ratecheck"), fs=FS_HI, seconds=0.5, dac_kw=kw)
    ref = _part("t20", _tone(-20.0), fs=FS_HI, seconds=0.5, dac_kw=kw)
    left = _part("left", _tone(-20.0, channels="L"), seconds=0.4, dac_kw=kw)
    right = _part("right", _tone(-20.0, channels="R"), seconds=0.4, dac_kw=kw)
    sub = _part("sublsb", _make("sublsb", freq=TONE), fit="unity", dac_kw=kw)
    # the toggles over a quiet analyzer: over the default floor (-122 dBFS) a path dithered to 21 bits reads the same,
    # so no toggle past bit 21 shows a bit kept there [design 6.2]
    tog = _toggles(dac_kw=kw, noise_dbv=-150.0)
    full = _part("t0", _tone(-1.0), seconds=0.4, dac_kw=kw)
    l2 = PC.full_scale_v(full)
    checks = [PC.rate(rc, ref), PC.wordlength_toggle(tog, 24), PC.sublsb(sub, l2),
              PC.channels(left, right), PC.continuity([rc, ref, left, right, sub, full], StreamStatus()),
              PC.level(l2, FULL_V, None)]
    for pc in checks:
        assert pc.word in WORDS and pc.word != "failed", (case, pc.name, pc.detail)
        _evidence_ok(pc)
    by = {pc.name: pc for pc in checks}
    if case == "a noisy DAC":
        # bits under the DAC's noise, and a sub-LSB tone over a noise as high as a 16-bit dither's
        assert by["word length (toggle)"].word == "cannot tell"
        assert by["word length (sub-LSB tone)"].word == "cannot tell"
    else:
        assert by["word length (toggle)"].word == "confirmed"
        # a clean sub-LSB tone never confirms: a shorter word dithered under the noise reads the same
        assert by["word length (sub-LSB tone)"].word == "cannot tell"
        assert by["word length (sub-LSB tone)"].figures["way"] == "clean"
    assert by["rate"].word == "confirmed", by["rate"].detail
    # the rate-check part, its tone near half the rate, is one the program does not time and was played without pilots:
    # it is named and set aside, not held against the run [design 7.3, 8.5; design errata E19]; the run still can't be
    # confirmed here, for the sub-LSB record below
    assert by["continuity"].word == "cannot tell"
    assert by["continuity"].figures["setAside"] == ["ratecheck"] and by["continuity"].figures["notTimed"] == []
    # the sub-LSB tone could show a slip only far over a frame (and on some DACs a quieter tone too): with it the run
    # can't be confirmed either [design 7.3], and on the records that could show one frame it is
    pc = PC.continuity([ref, left, right, sub, full], StreamStatus())
    assert pc.word == "cannot tell" and "sublsb" in pc.figures["notChecked"], (pc.detail, pc.figures)
    shown = [p for p in (ref, left, right, full) if p.name in pc.figures["checked"]]
    assert shown and PC.continuity(shown, StreamStatus()).word == "confirmed"
    assert by["channels"].word == "confirmed"


def _with_noise(p, dbfs, seed):
    """The part with white noise added to its record (grid and capture alike), of `dbfs` in 20 Hz to 20 kHz: a DAC
    whose own noise is that high, the record otherwise as it was."""
    rng = np.random.default_rng(seed)

    def add(x, fs):
        sigma = FULL_V * 10 ** (dbfs / 20.0) / math.sqrt((20000.0 - 20.0) / (fs / 2.0))
        return x + sigma * rng.standard_normal(len(x))

    g, c = p.grid, p.capture
    grid = dataclasses.replace(g, left=add(g.left, g.fs), right=add(g.right, g.fs))
    cap = dataclasses.replace(c, left=add(c.left, c.fs), right=add(c.right, c.fs))
    return dataclasses.replace(p, capture=cap, grid=grid)


@pytest.fixture(scope="module")
def quiet_parts():
    return _toggles(12, 24, noise_dbv=-150.0), _part("sublsb", _make("sublsb", freq=TONE), fit="unity")


def test_a_noisy_dac_never_fails_the_toggle_or_the_sub_lsb_tone(quiet_parts):
    # [design T14] over the DAC's noise, -100 to -130 dBFS in 1 dB steps and three seeds: bits under the DAC's own
    # noise answer "cannot tell" [design 6.2], never "failed", however near the threshold a line falls
    tog, sub = quiet_parts
    seen = set()
    for dbfs in np.arange(-100.0, -130.5, -1.0):
        for seed in (1, 2, 3):
            t = PC.wordlength_toggle({k: _with_noise(p, dbfs, (seed, k, int(-dbfs))) for k, p in tog.items()}, 24)
            assert t.word != "failed", (dbfs, seed, t.detail)
            sl = PC.sublsb(_with_noise(sub, dbfs, (seed, 99, int(-dbfs))), FULL_V)
            assert sl.word != "failed", (dbfs, seed, sl.detail)
            seen.add((t.word, sl.word, t.figures["lastToggleSeen"]))
    # the sweep reaches both ends: toggles under the noise, and every toggle clear of it (seen to bit 24, though a DAC
    # noise of -130 dBFS or more is that of a word dithered to 22 bits or fewer, so the bits past that are not shown
    # kept [design 6.2])
    words = {w for q in seen for w in q[:2]}
    last = {q[2] for q in seen}
    assert "cannot tell" in words and 24 in last and min(last) < 24, seen


def test_the_sub_lsb_tone_over_a_raised_noise_is_never_called_gone():
    # the case that read "gone": the DAC's noise near -78.5 dBFS puts the -110 dBFS tone about 10 dB over its bin
    sub = _part("sublsb", _make("sublsb", freq=TONE), fit="unity")
    for seed in range(1, 9):
        pc = PC.sublsb(_with_noise(sub, -78.5, seed), FULL_V)
        assert pc.word == "cannot tell", (seed, pc.figures["way"], pc.detail)


@pytest.mark.parametrize("keep", (20, 22))
@pytest.mark.parametrize("rule", ("floor", "nearest-even"))
def test_a_path_that_keeps_20_or_22_bits_is_not_a_true_24_bit_path(keep, rule):
    # [design T1]: the sub-LSB tone through a path that keeps fewer than 24 bits comes out distorted; "clean" needs
    # no harmonics [design 6.2], so the check never says "a true 24-bit path" here
    sub = _part("sublsb", _make("sublsb", freq=TONE), faults=[fault("keep-bits", keep=keep, rule=rule)], fit="unity")
    pc = PC.sublsb(sub, FULL_V)
    assert pc.word != "confirmed" and "true 24-bit" not in pc.detail, (keep, rule, pc.detail)
    if keep == 20:
        assert pc.word == "failed" and pc.figures["way"] in ("distorted", "square"), (rule, pc.detail)
        if pc.figures["way"] == "distorted":
            assert "fewer than 24 bits" in pc.detail and "dBc" in pc.detail


def test_a_filter_that_stops_below_half_the_rate_cannot_tell_and_prints_the_tones_level():
    # a DAC whose filter stops at 0.99 of half the rate (an oversampler to twice the rate with that filter): the
    # rate-check tone at 0.998 of it is removed, the 997 Hz reference is not
    stop = [fault("resample", from_rate=RATE, to_rate=2 * RATE, pass_edge=0.95, stop_edge=0.99)]
    rc = _part("ratecheck", _make("ratecheck"), faults=stop, fs=FS_HI, seconds=0.5)
    ref = _part("t20", _tone(-20.0), faults=stop, fs=FS_HI, seconds=0.5)
    pc = PC.rate(rc, ref)
    assert pc.word == "cannot tell", pc.detail
    assert pc.figures["referenceSeen"] and not pc.figures["toneSeen"]
    assert pc.figures["toneDbRe997Under"] < -100.0
    assert "against the reference at 1 kHz" in pc.detail and "< −" in pc.detail
    # the sub-LSB tone and the channels pass this filter as they are: no failure either
    sub = _part("sublsb", _make("sublsb", freq=TONE), faults=stop, fit="unity")
    assert PC.sublsb(sub, FULL_V).word != "failed"


@pytest.mark.parametrize("case", sorted(k for k in CLEAN if k != "a noisy DAC"))
def test_rate_and_continuity_at_the_default_capture_rate(case):
    # [design T14] at 192 kHz capture ([design 7.1]'s default): the image at 24.05 kHz and its neighbours are in reach,
    # and still a clean path is confirmed for rate and never fails continuity
    kw = CLEAN[case]
    rc = _part("ratecheck", _make("ratecheck"), fs=FS_DEFAULT, seconds=0.2, dac_kw=kw)
    ref = _part("t20", _tone(-20.0), fs=FS_DEFAULT, seconds=0.2, dac_kw=kw)
    full = _part("t0", _tone(-1.0), fs=FS_DEFAULT, seconds=0.2, dac_kw=kw)
    rate = PC.rate(rc, ref)
    assert rate.word == "confirmed", (case, rate.detail)
    cont = PC.continuity([rc, ref, full], StreamStatus())
    assert cont.word != "failed", (case, cont.detail)
    _evidence_ok(rate)
    _evidence_ok(cont)


def test_material_resampled_to_twice_the_rate_cannot_tell():
    # 48 kHz material resampled to 96 kHz: the DAC's image at 96 - 24 kHz = 72 kHz is also where a DAC at 48 kHz
    # that oversamples inside leaves its second; no image at 24.05 kHz, so the images don't show a DAC at the
    # signal's rate, and the two can't be told apart: "cannot tell", never "confirmed" nor "not shown"
    flt = [fault("resample", from_rate=RATE, to_rate=2 * RATE)]
    rc = _part("ratecheck", _make("ratecheck"), faults=flt, fs=FS_DEFAULT, seconds=0.2)
    ref = _part("t20", _tone(-20.0), faults=flt, fs=FS_DEFAULT, seconds=0.2)
    pc = PC.rate(rc, ref)
    assert pc.word == "cannot tell", pc.detail
    assert abs(pc.figures["laterImageHz"] - (2 * RATE - pc.figures["toneHz"])) < 1e-6, pc.figures
    assert not pc.figures["imageSeen"]


def test_a_sharp_filter_shows_tone_and_image_at_minus_100_db():
    rc = _part("ratecheck", _make("ratecheck"), fs=FS_HI, seconds=0.5)
    ref = _part("t20", _tone(-20.0), fs=FS_HI, seconds=0.5)
    pc = PC.rate(rc, ref)
    assert pc.word == "confirmed", pc.detail
    # the image at the rate less the tone: about 100 Hz above it (the loop moves the tone a little)
    assert abs(pc.figures["imageHz"] - (RATE - pc.figures["toneHz"])) < 1e-6
    assert abs(pc.figures["imageHz"] - pc.figures["toneHz"] - 100.0) < 5.0
    # the tone's level against the reference is a reading of the filter: the simulator's sharp filter's gain there
    want = 20 * math.log10(abs(filter_response("sharp", pc.figures["toneHz"], RATE)))
    assert abs(pc.figures["toneDbRe997"] - want) < 0.2, (pc.figures["toneDbRe997"], want)


@pytest.mark.parametrize("rate, fs, could", [(192000, FS_DEFAULT, 384000), (176400, FS_DEFAULT, 384000),
                                              (48000, 48000, 96000)])
def test_a_tone_past_the_captures_reach_cannot_tell_and_names_the_rate_that_could(rate, fs, could):
    """[design 7.1, 6.2 "Rate"]: the rate-check tone (or its image) past what the capture is read to, dac.filters'
    usable share of its rate (86.4 kHz at 192 kHz, 21.6 kHz at 48 kHz). At 192 kHz the tone is at 95.95 kHz; at 176.4
    kHz the image at 88.25 kHz was read and called "confirmed" on the simulator's flat response alone; at 48 kHz
    captured at 48 kHz the tone at 23.95 kHz. Each is "cannot tell", blaming the capture and not the DAC's filter, and
    naming the capture rate that reaches both. A reference that did not come through still fails."""
    rc = _part("ratecheck", _make("ratecheck", rate=rate), fs=fs, seconds=0.2)
    ref = _part("t20", _tone(-20.0, rate=rate), fs=fs, seconds=0.2)
    pc = PC.rate(rc, ref)
    assert pc.word == "cannot tell", pc.detail
    assert pc.figures["beyondReach"] and pc.figures["reachHz"] == pytest.approx(FL.CAPTURE_USABLE_SHARE * fs)
    assert pc.figures["reachingCaptureHz"] == could
    assert "filter removes" not in pc.detail and "says nothing of the DAC's filter" in pc.detail, pc.detail
    assert f"a capture at {X.num(could / 1000.0, 'kHz', n=4)} reaches both" in pc.detail, pc.detail
    _evidence_ok(pc)
    gone = _part("t20", _tone(-20.0, rate=rate), faults=[fault("volume", db=-200.0)], fs=fs, seconds=0.2,
                 fit="unity")
    assert PC.rate(rc, gone).word == "failed"


def test_no_reference_and_no_tone_fails():
    rc = _part("ratecheck", _make("ratecheck"), faults=[fault("volume", db=-200.0)], fs=FS_HI, seconds=0.4,
               fit="unity")
    ref = _part("t20", _tone(-20.0), faults=[fault("volume", db=-200.0)], fs=FS_HI, seconds=0.4, fit="unity")
    pc = PC.rate(rc, ref)
    assert pc.word == "failed" and not pc.figures["referenceSeen"], pc.detail


# ------------------------------------------------------------------------- [design T1, 13.1]: path faults

def test_resampled_path_fails_the_rate_check_with_the_image_at_26_khz():
    # 44.1 kHz material resampled to 48 kHz puts the image at 26.0 kHz [design 6.2, "Rate"]
    flt = [fault("resample", from_rate=44100, to_rate=48000)]
    rc = _part("ratecheck", _make("ratecheck", rate=44100), faults=flt, fs=FS_HI, seconds=0.5)
    ref = _part("t20", _tone(-20.0, rate=44100), faults=flt, fs=FS_HI, seconds=0.5)
    pc = PC.rate(rc, ref)
    assert pc.word == "failed", pc.detail
    assert abs(pc.figures["elsewhereHz"] - 26000.0) < 10.0, pc.figures
    assert "26" in pc.detail and "resampled" in pc.detail
    # the same material at 44.1 kHz played at its own rate is confirmed
    ok = PC.rate(_part("ratecheck", _make("ratecheck", rate=44100), fs=FS_HI, seconds=0.5),
                 _part("t20", _tone(-20.0, rate=44100), fs=FS_HI, seconds=0.5))
    assert ok.word == "confirmed", ok.detail


def test_a_balance_setting_fails_the_level_check_channel_by_channel():
    # [design T1, 13.1]: a balance setting moves one channel; each channel is held against the maker's figure and its
    # own earlier run. -0.5 dB on the right is inside the maker's 1 dB but outside the earlier run's 0.05 dB ...
    def run(right_db, earlier):
        p = _part("ladder:0", _tone(0.0), faults=[fault("balance", left_db=0.0, right_db=right_db)], seconds=0.5)
        # the earlier check read its level on the same input range as this run
        rec = {"earlierL2V": earlier, "dacLevels": {"l2BasisRange": {"L": 0, "R": 0, "": 0}}} if earlier else {}
        return meas_run("path.level", MeasInput(parts={"ladder:0": p}, settings={"dac": {"fullScaleV": FULL_V}},
                                                record=rec))
    half = run(-0.5, FULL_V)
    pc = half.checks[0]
    assert pc.word == "failed" and "balance" in pc.detail, pc.detail
    ch = pc.figures["channels"]
    assert ch["L"]["earlierOk"] and not ch["R"]["earlierOk"] and ch["R"]["makerOk"], ch
    assert abs(ch["R"]["earlierDb"] + 0.5) < 0.02 and abs(ch["L"]["earlierDb"]) < 0.02
    assert {r.channel for r in half.readings} == {"L", "R"}
    assert abs(half.reading("fullScaleV", "R").value / FULL_V - 10 ** (-0.5 / 20)) < 1e-3
    # ... and -1.5 dB fails against the maker's figure alone
    pc = run(-1.5, None).checks[0]
    assert pc.word == "failed" and not pc.figures["channels"]["R"]["makerOk"], pc.detail
    assert pc.figures["channels"]["L"]["makerOk"]
    # no balance: confirmed on both channels, and a per-channel earlier run is read as such
    assert run(0.0, FULL_V).checks[0].word == "confirmed"
    assert run(0.0, {"L": FULL_V, "R": FULL_V * 10 ** (-0.5 / 20)}).checks[0].word == "failed"


def test_level_differences_read_to_two_decimals():
    # numbers readable [design T19]: a difference of nothing is "0.00 dB", never a long run of zeros
    pc = PC.level(FULL_V * (1 + 1e-12), FULL_V, FULL_V)
    assert "0.00 dB against the maker's" in pc.detail and "0000" not in pc.detail, pc.detail
    pc = PC.level(FULL_V * 10 ** (-0.5 / 20), FULL_V, FULL_V)
    assert "−0.50 dB against" in pc.detail and "-0" not in pc.detail, pc.detail


def test_volume_in_the_path_fails_the_level_check():
    sig = _tone(-1.0)
    clean = PC.full_scale_v(_part("t0", sig, seconds=0.5))
    assert abs(clean - FULL_V) / FULL_V < 1e-3
    half = PC.full_scale_v(_part("t0", sig, faults=[fault("volume", db=-0.5)], seconds=0.5))
    assert abs(20 * math.log10(half / clean) + 0.5) < 0.01
    pc = PC.level(half, None, clean)
    assert pc.word == "failed" and not pc.figures["earlierOk"], pc.detail
    # half a decibel is inside the maker's starting tolerance (1 dB [design 15.2]): only the earlier run catches it ...
    assert PC.level(half, FULL_V, None).word == "confirmed"
    assert PC.level(half, FULL_V, clean).word == "failed"
    # ... and a volume past that tolerance fails against the maker's figure alone
    low = PC.full_scale_v(_part("t0", sig, faults=[fault("volume", db=-1.5)], seconds=0.5))
    pc = PC.level(low, FULL_V, None)
    assert pc.word == "failed" and not pc.figures["makerOk"], pc.detail
    assert PC.level(clean, FULL_V, clean).word == "confirmed"
    assert PC.level(clean, None, None).word == "not shown"
    assert PC.level(None, FULL_V, clean).word == "not shown"


@pytest.mark.parametrize("rule", D.RULES)
def test_a_path_that_keeps_16_bits_fails_the_toggle(rule):
    # [AES17 6.7.3 b]: a bit is not in use when the tone changes by less than 3 dB from the bit before; the program
    # also asks for no more than 9 dB [design 6.2], and reads in a narrow band, not the clause's band-pass filter
    # [AES17 5.2.9], so the reading carries that departure
    tog = _toggles(12, 18, faults=[fault("keep-bits", keep=16, rule=rule)])     # the check stops at bit 17
    pc = PC.wordlength_toggle(tog, 24)
    assert pc.word == "failed" and pc.figures["bitsInUse"] == 16, pc.detail
    assert pc.figures["departure"].startswith("AES17 5.2.9") and "narrow band" in pc.figures["band"]


def test_added_dither_reads_as_reduced_with_dither():
    # the noise of a 16-bit dither, the dithered silence of [design Appendix B; design 6.2, "a second way"]
    sub = _part("sublsb", _make("sublsb", freq=TONE), faults=[fault("add-dither", word=16)], fit="unity")
    pc = PC.sublsb(sub, FULL_V)
    assert pc.word == "cannot tell" and pc.figures["way"] == "reduced with dither", pc.detail
    assert abs(pc.figures["noiseDbfs"] - B["dither_silence_16_dbfs"][RATE]) < 0.5, pc.figures["noiseDbfs"]


@pytest.mark.parametrize("kind", ("dropout", "repeat"))
def test_dropout_and_repeat_fail_continuity(kind):
    sig = _tone(-1.0)
    at = int((T0 + 0.3) * RATE)                    # inside the capture
    p = _part("t1", sig, faults=[fault(kind, at=at, count=480)], seconds=0.6)
    pc = PC.continuity([p], StreamStatus())
    assert pc.word == "failed", pc.detail
    clean = PC.continuity([_part("t1", sig, seconds=0.6)], StreamStatus())
    assert clean.word == "confirmed", clean.detail
    assert clean.figures["smallestSlipS"] < 1.0 / RATE


@pytest.mark.parametrize("kind", ("dropout", "repeat"))
def test_a_splice_of_four_samples_is_caught_by_the_predictor_alone(kind):
    sig = _tone(-1.0)
    at = int((T0 + 0.2) * RATE)
    p = _part("t1", sig, faults=[fault(kind, at=at, count=4)], seconds=0.4, fit="unity")
    pr = PC.predictor(p.capture.left)
    assert pr["flagged"], pr
    k = int((at / RATE - T0) * FS)
    assert min(abs(i - k) for i in pr["flagged"]) < 200, (pr["flagged"][:4], k)
    assert not PC.predictor(_part("t1", sig, seconds=0.4, fit="unity").capture.left)["flagged"]


@pytest.mark.parametrize("freq,level", ((100.0, -20.0), (1000.0, -60.0)))
def test_a_one_frame_repeat_anywhere_in_the_cycle_is_caught_or_the_check_cannot_tell(freq, level):
    # [design 7.3]: a slip at a crest of the tone shows least. Planted at eight places in the cycle, a one-frame repeat
    # is either caught, or the smallest slip printed is over one frame and the answer "cannot tell"; never "confirmed"
    sig = _tone(level, freq=freq)
    q = RATE / freq / 8.0
    for k in range(8):
        at = int(0.7 * RATE + k * q)
        pc = PC.continuity([_part("t1", sig, faults=[fault("repeat", at=at, count=1)], seconds=0.4, fit="unity")],
                           StreamStatus())
        assert pc.word == "failed" or (pc.word == "cannot tell" and pc.figures["smallestSlipS"] > 1.0 / RATE), \
            (freq, level, k, pc.word, pc.detail)


def test_the_one_frame_spike_is_least_at_a_crest():
    # where the sine is steepest one frame is a step of A w T; at a crest it is a bend, about A w T (w / fs): worked
    # out here from the sine's slope and curvature
    for f, fs in ((100.0, 48000), (1000.0, 48000), (997.0, 192000)):
        w = 2 * math.pi * f
        s = PC.one_frame_spike(f, RATE, fs)
        assert 0 < s < (w / RATE) * (w / fs) * 1.5, (f, fs, s)


def test_stream_flags_fail_continuity_and_a_weak_tone_cannot_tell():
    p = _part("t1", _tone(-1.0), seconds=0.4)
    assert PC.continuity([p], StreamStatus(underruns=1)).word == "failed"
    assert PC.continuity([p], {"underruns": 0, "overloads": 2}).word == "failed"
    weak = _part("sublsb", _make("sublsb", freq=TONE), fit="unity")
    pc = PC.continuity([weak], None)
    assert pc.word == "cannot tell" and pc.figures["smallestSlipS"] > 1.0 / RATE, pc.detail
    # a block report written by the block checks [design 7.3] is read as it is
    flagged = PC.continuity([Part(p.name, p.spec, p.sent, p.capture, p.grid, p.split, blocks={"word": "failed"})])
    assert flagged.word == "failed"


def test_swapped_channels_fail_and_straight_ones_confirm():
    sw = [fault("swap")]
    left = _part("left", _tone(-20.0, channels="L"), faults=sw, seconds=0.4)
    right = _part("right", _tone(-20.0, channels="R"), faults=sw, seconds=0.4)
    pc = PC.channels(left, right)
    assert pc.word == "failed" and "swapped" in pc.detail, pc.detail
    ok = PC.channels(_part("left", _tone(-20.0, channels="L"), seconds=0.4),
                     _part("right", _tone(-20.0, channels="R"), seconds=0.4))
    assert ok.word == "confirmed", ok.detail
    for side in ("left", "right"):
        apart = ok.figures[side]["apartDb"]
        assert apart is None or apart >= PC.CHANNEL_APART_DB


def test_deemphasis_applied_to_the_codes_fails():
    freqs = (250.0, 1000.0, 5000.0, 10000.0, 20000.0)

    def response(with_deemph, **kw):
        out = {}
        for f in freqs:
            flt = [fault("volume", db=float(FL.deemphasis_db(f)))] if with_deemph else []
            sig = _tone(-20.0, freq=f)
            p = _part(f"f:{f}:-20", sig, faults=flt, seconds=0.5, fit="unity", **kw)
            r = PC._Rec(p, "L")
            out[f] = 20 * math.log10(r.amp(sig.lines[0].freq) / sig.lines[0].amp)
        return out

    on = response(True)
    assert abs((on[1000.0] - on[250.0]) - (B["deemphasis_db"][1000] - float(FL.deemphasis_db(250.0)))) < 0.05
    pc = PC.deemphasis(on)
    assert pc.word == "failed", pc.detail
    assert PC.deemphasis(response(False)).word == "confirmed"
    # a slow filter at 44.1 kHz (3 dB down at 20 kHz) is neither: never "failed"
    slow = {f: float(20 * np.log10(np.abs(filter_response("slow", f, 44100)))) for f in freqs}
    assert PC.deemphasis(slow).word in ("cannot tell", "confirmed")


def test_no_evidence_is_never_confirmed():
    # every toggle under a DAC's noise, a part too weak to time, no reference for the level, signals missing
    loud = {"noise_v": FULL_V * 10 ** (-60.0 / 20.0)}
    tog = PC.wordlength_toggle(_toggles(12, 24, dac_kw=loud), 24)
    assert tog.word == "cannot tell" and tog.figures["bitsInUse"] < 24, tog.detail
    assert PC.wordlength_toggle({}, 24).word == "not shown"
    assert PC.wordlength_toggle(_toggles(12, 22), 24).word == "not shown"     # bits 23 and 24 not played
    assert PC.wordlength_toggle(_toggles(20, 24), 24).word == "not shown"     # no 12-bit baseline [AES17 6.7.3 b]
    assert PC.continuity([], None).word == "not shown"
    assert PC.channels(None, None).word == "not shown"
    sub = _part("sublsb", _make("sublsb", freq=TONE), fit="unity", dac_kw=loud)
    assert PC.sublsb(sub, FULL_V).word == "cannot tell"


def test_the_figures_of_appendix_b_de_emphasis():
    pc = PC.deemphasis({100.0: 0.0, 1000.0: B["deemphasis_db"][1000], 20000.0: B["deemphasis_db"][20000]})
    assert pc.word == "failed"
    assert PC.deemphasis({1000.0: 0.0}).word == "not shown"


# ------------------------------------------------------------------------------------------------------- DoP

DSD64 = 2822400
CARRIER = DSD64 // 16


@pytest.fixture(scope="module")
def dsd_stream():
    from dac.dsd import render
    return render.render(spec("sine", DSD64, bits=1, fmt="dsd", freq=997.0, level=0.0), seconds=0.4)


def _dop_part(stream, *, accepts=True, faults=(), noise_dbv=None, offset_db=0.0):
    from dac.dsd import render
    feed = render.dop_feed(stream)
    frames = feed.frames
    if faults:
        frames = FaultyFeed(feed, list(faults), bits=24, rate=CARRIER).frames
    d = SimulatedDac(full_scale_v=FULL_V, dsd={"accepts": accepts, "level_db": offset_db})
    d.play(rate=CARRIER, bits=24, frames=frames, lines=lines_of(stream), start_s=0.0, carrier="dop",
           length=feed.length)
    t0 = stream.lead / DSD64 + 0.02
    left, right = capture(d, 192000, t0, int(0.3 * 192000), analyzer_noise_dbv=noise_dbv)
    cap = Capture(192000, left, right, 0, False, stream.spec, stream.digest)
    # the grid a runner would make for a DSD part: the DAC's clock (here exact), every grid sample
    grid = R.to_grid(cap, CF.unity(192000, DSD64), 0, DSD64, kind="dsd")
    return Part("dsd:t0", stream.spec, stream, cap, grid)


def _words_hiss_20k_dbfs(stream):
    """The DoP words of the left channel played as PCM, read straight from the words: their noise in 20 Hz to 20 kHz,
    the tone taken off, in dB against a full-scale sine."""
    from dac.dsd import render
    feed = render.dop_feed(stream)
    n = 1 << 15
    x = np.asarray(feed.frames(stream.lead // 16 + 20000, n))[:, 0].astype(np.float64) / 2 ** 23
    w = np.hanning(n)
    X_ = np.fft.rfft((x - x.mean()) * w)
    f = np.arange(len(X_)) * CARRIER / n
    p = 2.0 * np.abs(X_) ** 2 / (np.sum(w ** 2) * n) / 0.5
    m = (f >= 20.0) & (f <= 20000.0) & (np.abs(f - 997.0) > 50.0)
    return float(10.0 * np.log10(np.sum(p[m]) * (20000.0 - 20.0) / (20000.0 - 20.0 - 100.0)))


def test_dop_locked_confirmed_unlocked_and_lost_marker_failed(dsd_stream):
    st = dsd_stream
    part = _dop_part(st)
    ok = PC.dop(part, None, FULL_V)
    assert ok.word == "confirmed", ok.detail
    for ch, info in ok.figures["channels"].items():
        assert abs(info["thdnDb"] - info["ownThdnDb"]) <= PC.DOP_MATCH_DB
        # the witness of [design 4.4]: the decoded tone at its expected level, 0 dB SA-CD at PCM full scale (offset
        # 0 dB, the recommendation of [SA-CD Part 2 E.1])
        assert abs(info["toneDbfs"] - 0.0) <= 0.1 and abs(info["offsetDb"]) <= 0.1, info
    # the noise matches but the full-scale output is not known: the expected level is not shown, so neither is DoP
    unknown = PC.dop(part)
    assert unknown.word == "not shown" and "not known" in unknown.detail, unknown.detail
    # a DAC with the common -6 dB DSD-to-PCM offset [design 9.2] is confirmed too; one with neither offset cannot tell
    six = PC.dop(_dop_part(st, offset_db=-6.0), None, FULL_V)
    assert six.word == "confirmed" and all(abs(i["offsetDb"] + 6.0) <= 0.1 for i in six.figures["channels"].values())
    # read against a full scale 3 dB higher, the same tone sits 3 dB from either offset
    assert PC.dop(part, None, FULL_V * 10 ** (3.0 / 20.0)).word == "cannot tell"
    # the analyzer's own floor over the stream's noise: locked, but whether every bit arrived is not shown
    hidden = PC.dop(_dop_part(st, noise_dbv=-116.0), None, FULL_V)
    assert hidden.word == "not shown", hidden.detail
    # a DAC that doesn't take DoP plays the words as a hiss: not locked, the tone about 54 dB under full scale
    # ([design 4.4], within 1 dB) and the hiss of the words as PCM, both printed. [design 4.4]'s "about -56 dBFS in 20
    # kHz" takes the DSD bits as independent; a modulator's neighbouring bits are not (its noise is shaped), and the
    # words as sent give their own figure, which the reading matches within 0.5 dB and [design 4.4]'s within 4.5 dB
    hiss = PC.dop(_dop_part(st, accepts=False), None, FULL_V)
    assert hiss.word == "failed" and "not locked" in hiss.detail, hiss.detail
    words_db = _words_hiss_20k_dbfs(st)
    for ch, info in hiss.figures["channels"].items():
        assert abs(info["toneDbfs"] - PC.DOP_HISS_TONE_DBFS) <= 1.0, info
        assert abs(info["hissDbfs"] - words_db) <= 0.5, (info["hissDbfs"], words_db)
        assert abs(info["hissDbfs"] - PC.DOP_HISS_20K_DBFS) <= 4.5, info
        assert X.db(info["toneDbfs"], "dBFS") in hiss.detail and X.db(info["hissDbfs"], "dBFS") in hiss.detail
    # one lost marker: out of lock for 32 frames [DoP 1.1 §4], a burst of hiss
    at = st.lead // 16 + int(0.15 * CARRIER)
    lost = PC.dop(_dop_part(st, faults=[fault("lose-dop-marker", at=at)]))
    assert lost.word == "failed" and "lost lock" in lost.detail, lost.detail
    # as the procedure path.dop, PCM full scale the DAC check's L2 at an L1 of 0 dBFS, read on this tone's input range
    p = _dop_part(st)
    res = meas_run("path.dop", MeasInput(parts={"dsd:t0": p}, settings={}, l2_v=FULL_V, l1_dbfs=0.0,
                                         record={"l2BasisRange": {"": p.capture.input_range}}))
    assert res.checks[0].word == "confirmed" and res.reading("dopThdnDb", "L").value < -110.0
    assert meas_run("path.dop", MeasInput(parts={"dsd:t0": _dop_part(st)}, settings={})).checks[0].word == "not shown"


# ------------------------------------------------------------------------------------- read-back, sentence

def _device(**kw):
    d = dict(id="dev-1", name="Test DAC", transport="usb", channels=2, rates=(44100, 48000, 96000),
             formats=("int24", "int32"), volume=True, mute=True)
    d.update(kw)
    return Device(**d)


def _readback(**kw):
    d = dict(rate=48000, physical="int24", integer=True, width=24, volume_db={"L": 0.0, "R": 0.0},
             unity_db={"L": 0.0, "R": 0.0}, muted={"L": False, "R": False}, sole_use=True, transport="usb")
    d.update(kw)
    return Readback(**d)


def test_readback_confirms_fails_by_condition_and_is_not_shown_on_the_file_route():
    req = OpenRequest(device_id="dev-1", rate=48000, bits=24)
    assert PC.readback(_readback(), req, _device()).word == "confirmed"
    bad = PC.readback(_readback(volume_db={"L": -6.0, "R": 0.0}), req, _device())
    assert bad.word == "failed" and bad.figures["failed"][0]["condition"] == "volume"
    rate = PC.readback(_readback(rate=44100), req, _device())
    assert rate.word == "failed" and rate.figures["failed"][0]["condition"] == "rate"
    assert PC.readback(None, req, _device()).word == "not shown"


def test_the_sentence_for_each_route():
    full = "Path checked for rate, word length, level and continuity."
    files = "Path checked for rate and word length only."
    assert PC.sentence("Audio device") == full and PC.sentence("device") == full and PC.sentence("simulated") == full
    assert PC.sentence("Test files") == files and PC.sentence("files") == files
    with pytest.raises(ValueError):
        PC.sentence("Analyzer outputs")


# ---------------------------------------------------------------------------------- the procedures path.*

def test_procedures_through_the_registry():
    parts = {
        "ratecheck": _part("ratecheck", _make("ratecheck"), fs=FS_HI, seconds=0.4),
        "t20": _part("t20", _tone(-20.0), fs=FS_HI, seconds=0.4),
        "left": _part("left", _tone(-20.0, channels="L"), seconds=0.3),
        "right": _part("right", _tone(-20.0, channels="R"), seconds=0.3),
        "ladder:0": _part("ladder:0", _tone(-1.0), seconds=0.5),
        "sublsb": _part("sublsb", _make("sublsb", freq=TONE), fit="unity"),
    }
    parts.update({f"toggle:{k}": p for k, p in _toggles(12, 24, noise_dbv=-150.0).items()})   # a quiet analyzer
    inp = MeasInput(parts=parts, settings={"dac": {"bits": 24, "fullScaleV": FULL_V}},
                    record={"status": StreamStatus().to_json(), "earlierL2V": FULL_V})
    # path.level: the ladder's one step, at -1 dBFS, gives no L2 at L1 (full scale lies past it), so the earlier run's L2
    # can't be held against this run's: "cannot tell", not confirmed on the maker's figure alone [design 6.2, 9.1]
    want = {"path.rate": "confirmed", "path.level": "cannot tell", "path.sublsb": "cannot tell",
            "path.channels": "confirmed", "path.continuity": "cannot tell",     # nothing times the rate-check part
            "path.toggle": "confirmed", "path.dither": None, "path.dop": "not shown", "path.deemphasis": "not shown"}
    for name, word in want.items():
        res = meas_run(name, inp)
        assert isinstance(res, Result) and res.procedure == name
        assert len(res.checks) == 1 and res.checks[0].word in WORDS, (name, res.checks)
        if word:
            assert res.checks[0].word == word, (name, res.checks[0].detail)
        for rd in res.readings:                      # [design T19]: a number, a bound or a dash with its reason
            assert rd.words()
        assert "passed" not in res.summary
        json.dumps(res.to_json())                    # figures and readings are plain JSON
    # an underrun the runner saw on a capture (its meta "status") fails continuity when the record has no status
    bad = _part("t20", _tone(-20.0), fs=FS_HI, seconds=0.4)
    bad.capture.meta["status"] = {"framesPlayed": 96000, "underruns": 1, "overloads": 0, "changes": [], "playing": True}
    good = {k: v for k, v in dict(parts, t20=bad).items() if k != "ratecheck"}
    st = meas_run("path.continuity", MeasInput(parts=good, settings={}, record={}))
    assert st.checks[0].word == "failed" and "underrun" in st.checks[0].detail, st.checks[0].detail
    bad.capture.meta["status"]["underruns"] = 0
    # the records that could show a slip of one frame (not the sub-LSB tone's nor the toggles' [design 7.3])
    good = {k: v for k, v in good.items() if k != "sublsb" and not k.startswith("toggle:")}
    assert meas_run("path.continuity", MeasInput(parts=good, settings={}, record={})).checks[0].word == "confirmed"
    # parts not played: "not shown" and a dash saying so
    empty = meas_run("path.sublsb", MeasInput(parts={}, settings={}))
    assert empty.checks[0].word == "not shown" and empty.readings[0].reason == "not measured in this run"
    # the toggle's reading carries the narrow band and its departure
    tg = meas_run("path.toggle", inp).readings[0]
    assert tg.value == 24 and tg.departures and "narrow band" in tg.notes[0]
    # the same functions still answer a check's own arguments with a PathCheck
    assert isinstance(PC.rate(parts["ratecheck"], parts["t20"]), PathCheck)
    assert isinstance(PC.level(FULL_V, FULL_V, None), PathCheck)


# -- continuity on signals that are not one sine (the oob run's square and impulse) ------------------------------------

def _wide_parts(rate, fs, faults=(), seconds=0.3):
    """A square and an impulse train through a slow-filter DAC (it passes what lies near half its rate, which a
    capture at 48 kHz then resamples least well)."""
    sq = _make("square", rate=rate)
    imp = _make("impulse", rate=rate, params={"record_s": 1.4})
    kw = {"faults": faults, "fs": fs, "seconds": seconds, "dac_kw": {"filter": "slow"}}
    return [_part("square", sq, **kw), _part("impulse", imp, **kw)]


def test_a_square_and_an_impulse_on_a_clean_path_do_not_fail_continuity():
    # The predictor follows a sine: a square's edges are not splices (at the default capture rate it found one).
    sq = _part("square", _make("square"), fs=FS_DEFAULT, seconds=0.15)
    pc = PC.continuity([sq], StreamStatus())
    assert pc.word != "failed", pc.detail
    assert PC._one_tone(sq, "L") is None           # its harmonics are the signal's own, 9.5 dB under the tone and up
    assert PC._one_tone(_part("t1", _tone(-1.0), seconds=0.2), "L") is not None     # a sine's record still is
    # An impulse resampled from a capture rate near the DAC's leaves the same error at the same place in every period:
    # not a period departing from the others.
    pc = PC.continuity(_wide_parts(44100, FS), StreamStatus())
    assert pc.word != "failed", pc.detail


@pytest.mark.parametrize("kind", ("dropout", "repeat"))
def test_a_dropout_or_a_repeat_in_a_square_or_an_impulse_still_fails_continuity(kind):
    # a dropout zeroes 1 ms: in an impulse train it is planted over an impulse (elsewhere it changes nothing at all);
    # a repeat delays everything after it, so every later period moves
    rate = 44100
    at = int((T0 + 0.15) * rate)
    for p in _wide_parts(rate, FS, faults=[fault(kind, at=at, count=48)]):
        if kind == "dropout" and p.name == "impulse":
            codes = np.abs(p.sent.frames(at, int(0.06 * rate))[:, 0])
            p = _wide_parts(rate, FS, faults=[fault(kind, at=at + int(np.argmax(codes)) - 24, count=48)])[1]
        pc = PC.continuity([p], StreamStatus())
        assert pc.word == "failed" and "period departs" in pc.detail, (p.name, kind, pc.detail)


# -- parts with no tone to time are timed by their two pilots [design 7.3, last bullet; 8.5] ---------------------------

@pytest.fixture(scope="module")
def _pilot_root(tmp_path_factory):
    return tmp_path_factory.mktemp("pilot-sinks")


def _pilot_part(root, kind, faults=(), *, rate=RATE, fs=FS_HI, **kw):
    """A part played between two pilots through dac.run's runner: a FakeAnalyzer whose source is a SimulatedDac played
    by a SimulatedSink with `faults` (silent: the stream's flags don't see them), as test_dac_run's bench does."""
    from dac import run as RUN
    from test_dac_run import _analyzer
    fake, qa = _analyzer(fs)
    fake.source_time_s = 0.0
    dac = SimulatedDac(name="Test DAC", full_scale_v=FULL_V, ppm=5.0, noise_v=1e-6, seed=3)
    dev = Device(id="sim-pilots", name="Test DAC", transport="usb", channels=2, rates=(rate,), formats=("int24",),
                 volume=False, mute=False)
    sink = SimulatedSink([(dev, dac)], root / f"s{len(list(root.iterdir()))}", guard=False,
                         now=lambda: float(fake.source_time_s), faults=[(f, {"silent": True}) for f in faults])
    sink.on_open = lambda d_, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest("sim-pilots", rate, 24))
    try:
        return RUN.Runner(qa, stream, mains_hz=50.0).part(RUN.Plan(kind, spec(kind, rate, **kw), seconds=0.5,
                                                                   ranges="one", pilots=True))
    finally:
        stream.close()


def test_a_part_between_pilots_is_timed_by_them(_pilot_root):
    """[design 7.3, 8.5]: digital zero carries no tone, and continuity said "not shown" for it although it plays
    between two pilots.
    Now the second pilot's phase is read against where the first predicts it (dac.clock.blocks.pilot_slip): clean,
    "confirmed" with the smallest slip the pilots could show; three frames played twice between them, "failed" at
    -3 frames; with neither a tone nor pilots, still "not shown"."""
    clean = _pilot_part(_pilot_root, "zero")
    ph = PC.pilot_phases(clean)
    assert ph is not None and ph["predicted"] < 0 and ph["scatterS"] is not None
    pc = PC.continuity([clean], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert pc.figures["byPilots"] == ["zero"] and pc.figures["parts"]["zero"]["pilots"]["word"] == "confirmed"
    assert pc.figures["smallestSlipS"] < 1.0 / RATE and "timed with the pilot tones around them: zero" in pc.detail
    _evidence_ok(pc)
    n_p = int(round(T.PILOT_S * RATE))
    rep = _pilot_part(_pilot_root, "zero", [fault("repeat", at=n_p + int(0.3 * RATE), count=3)])
    bad = PC.continuity([rep], StreamStatus())
    assert bad.word == "failed", bad.detail
    got = bad.figures["parts"]["zero"]["pilots"]
    assert got["wholeFrames"] == -3 and abs(got["frames"] + 3) < 0.1, got
    assert "pilots show a slip" in bad.detail and "−3 frames" in bad.detail
    # the same record without its pilots' meta: nothing to time it by
    bare = dataclasses.replace(clean, capture=dataclasses.replace(clean.capture, meta={}), blocks=None)
    assert PC.continuity([bare], StreamStatus()).word == "not shown"
    # pilots played but not timed (the runner keeps meta "pilots" with its "why" and writes no "pilotFit"): the part
    # did play between pilots, so "not shown ... none was played between pilots" would be false; it can't tell, and
    # says why
    meta = {k: v for k, v in clean.capture.meta.items() if k != "pilotFit"}
    meta["pilots"] = dict(meta["pilots"], why="The pilots could not time the DAC's clock: the second pilot is missing")
    untimed = dataclasses.replace(clean, capture=dataclasses.replace(clean.capture, meta=meta), blocks=None)
    pc = PC.continuity([untimed], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    # the check's words count its records; each record's own words are its row of the evidence
    rows = " ".join(" ".join(r) for r in NM.continuity_rows(pc.figures, pc.reasons))
    assert "played between pilots" not in pc.detail + rows and "could not be timed" in rows, rows
    assert "the second pilot is missing" in rows, rows
    assert pc.figures["parts"]["zero"]["pilots"]["word"] == "cannot tell"
    rd = meas_run("path.continuity", MeasInput(parts={"zero": untimed}, settings={}, record={})).readings[0]
    assert rd.value is None and "could not be timed" in rd.reason and "none was played" not in rd.reason, rd.reason
    # without a "why" too
    meta["pilots"] = {k: v for k, v in meta["pilots"].items() if k != "why"}
    pc = PC.continuity([dataclasses.replace(untimed, capture=dataclasses.replace(clean.capture, meta=meta))],
                       StreamStatus())
    rows = " ".join(" ".join(r) for r in NM.continuity_rows(pc.figures, pc.reasons))
    assert pc.word == "cannot tell" and "could not be read" in rows, rows


# -- a signal that is not a sine is not judged by a block check made for one [design 7.3] ------------------------

def test_which_signals_are_timed_as_a_sine():
    """dac.pathcheck.timed_as_sine: a tone, and its own lines together PREDICT_OWN_UNDER_DB under it, and not gated.
    The square (its third harmonic 9.5 dB down), the headroom square, the impulse, the sequence, noise and the
    polarity burst are not; a sine, a pair, the two-tone polarity signal and the J-test (its square 1 LSB) are."""
    import types
    kinds = {"sine": True, "pair": True, "polarity-two-tone": True, "jtest": True, "square": False,
             "headroom-square": False, "impulse": False, "headroom-mls": False, "polarity-burst": False,
             "noise": False}
    for kind, want in kinds.items():
        params = ({"record_s": 1.4} if kind in ("impulse", "noise") else {"name": "hf"} if kind == "pair" else {})
        sig = _make(kind, params=params) if params else _make(kind)
        part = types.SimpleNamespace(name=kind, spec=sig.spec, sent=sig)
        assert PC.timed_as_sine(part) is want, kind


def test_a_square_between_pilots_is_judged_by_them_not_by_its_block_check(_pilot_root):
    """[design 7.3]: the square at 44.1 kHz (100.227 Hz) read as a sine in blocks gave "the block check flagged a block"
    on a clean DAC. Now played between pilots, its continuity is its pilots' and its periods': a failed block check of
    its fundamental, planted here, is kept beside it in the figures but decides nothing; a sine's still fails. Three
    frames played twice between the pilots still fail the square."""
    rate = 44100
    sq = _pilot_part(_pilot_root, "square", rate=rate)
    assert not PC.timed_as_sine(sq) and PC._one_tone(sq, "L") is None
    told = dataclasses.replace(sq, blocks={"word": "failed", "smallestSlipS": 1e-9})
    pc = PC.continuity([told], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    info = pc.figures["parts"]["square"]
    assert "blocks" not in info and "not a sine" in info["blocksNotUsed"] and info["pilots"]["word"] == "confirmed"
    assert pc.figures["byPilots"] == ["square"]
    sine = _part("t1", _tone(-1.0), seconds=0.3)
    assert PC.continuity([dataclasses.replace(sine, blocks={"word": "failed"})], StreamStatus()).word == "failed"
    n_p = int(round(T.PILOT_S * rate))
    rep = _pilot_part(_pilot_root, "square", [fault("repeat", at=n_p + int(0.3 * rate), count=3)], rate=rate)
    bad = PC.continuity([rep], StreamStatus())
    assert bad.word == "failed", bad.detail


def test_a_square_with_no_pilots_is_named_as_checked_by_its_periods():
    """[design 6.2, 7.3]: a headroom square and a square played with no pilots (Peaks and headroom) had their periods
    compared, found nothing, and fell out of the continuity check without a word: 'not shown', 'none carries a tone
    strong enough to time'. Now the period comparison gives its own smallest slip (a one-frame shift of the mean
    period at its most telling place against BURST_TIMES its reference): clean, each is confirmed and named as checked
    by its periods with a slip far under a tenth of a frame; three frames played twice still fail."""
    rate = 44100
    for kind, kw in (("headroom-square", {"params": {"fraction": 0.5}}), ("square", {})):
        sig = _make(kind, rate=rate, **kw)
        clean = _part(kind, sig, seconds=0.7)
        assert not PC.timed_as_sine(clean) and not (clean.capture.meta or {}).get("pilots")
        pc = PC.continuity([clean], StreamStatus())
        assert pc.word == "confirmed", (kind, pc.detail)
        assert pc.figures["checked"] == [kind] and pc.figures["byPeriods"] == [kind], pc.figures
        assert f"checked by their periods (6.2), no tone fit judging them: {kind}" in pc.detail, pc.detail
        slip = pc.figures["smallestSlipS"]
        assert 0 < slip < 0.1 / rate, (kind, slip)
        assert pc.figures["parts"][kind]["periodsSmallestSlipS"] == slip
        bad = _part(kind, sig, faults=[fault("repeat", at=int(1.0 * rate), count=3)], seconds=0.7)
        pb = PC.continuity([bad], StreamStatus())
        assert pb.word == "failed" and "a period departs" in pb.detail, (kind, pb.detail)


def test_a_period_shorter_than_a_block_is_judged_over_several():
    """[design 7.3]: an Out of band All run at 192 kHz failed on a clean DAC: 'peaks:4: a period departs from the
    periods beside it'. Its tone at a quarter of the rate has a period of four frames, and each difference of two
    periods was a block of its own: a power from four samples of noise, 67,118 of them, the worst 7.7 to 9.4 times the
    median against BURST_TIMES 10. Read over as many differences as make a block (about BURST_BLOCK_S), the worst stands
    under twice the median; one frame played twice still fails."""
    rate = 192000
    sig = _make("peaks-between", rate=rate, params={"divisor": 4})
    assert sig.period == 4
    clean = _part("peaks:4", sig, fs=rate, seconds=1.4)
    pc = PC.continuity([clean], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    for ch, pb in pc.figures["parts"]["peaks:4"]["periods"].items():
        blocks_wanted = (clean.grid.periods - 1) // round(PC.BURST_BLOCK_S * rate / 4)
        assert pb["blocks"] == blocks_wanted and pb["worstTimes"] < 2.0, (ch, pb["blocks"], pb["worstTimes"])
    bad = _part("peaks:4", sig, faults=[fault("repeat", at=int(0.7 * rate), count=1)], fs=rate, seconds=1.4)
    pb = PC.continuity([bad], StreamStatus())
    assert pb.word == "failed" and "a period departs" in pb.detail, pb.detail


# ----------------------------------------------------------- [design T24]: the device check's own plans, by each rule

def _device_check_parts(rule):
    """The five signals as the device check plans them for a 24-bit stream at 48 kHz (app.dacsource.plans "dac"),
    through a path keeping 16 bits by `rule`."""
    from app import dacsource as DS
    from app import settings as ST
    s = ST.defaults()
    s["dac"].update(bits=24, rate=RATE)
    s["noise"]["mains"] = 50
    names = ("n1", "n", "lowbits:offset", "lowbits:plain", "sublsb")
    ps = {p.name: p for p in DS.plans("dac", s) if p.name in names}
    assert set(ps) == set(names)
    flt = [fault("keep-bits", keep=16, rule=rule)]
    return {nm: _part(nm, signals.make(p.spec), faults=flt, fit="unity", seconds=p.seconds)
            for nm, p in ps.items()}


@pytest.mark.parametrize("rule", D.RULES)
def test_the_device_checks_low_bits_pair_tells_the_rules_apart(rule):
    parts = _device_check_parts(rule)
    pc = PC.dither_way(parts["n1"], parts["n"], parts["lowbits:offset"], parts["lowbits:plain"], parts["sublsb"])
    row = B["truncation"][rule]
    seen = pc.figures["seen"]
    # nearest rounding turns the pair on its offset into pulses [design Appendix B]: the pair lies under the bits the
    # path keeps, not in the bottom four of the stream's word
    assert seen.get("offset") == row["offset"] and seen.get("plain") == row["plain"], (rule, pc.figures)
    assert pc.figures["rule"] == rule, (rule, pc.detail)
