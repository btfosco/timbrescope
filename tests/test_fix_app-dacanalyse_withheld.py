"""What a break in the stream withholds, and what it leaves [design 7.3, 8.5; the F1 ruling].

The owner's ruling on F1: a noise, THD+N or dynamic range reading that holds a glitch "is flagged and kept, because a
pop may be the device's. It is dropped only where 7.3's phase test shows a slip in the transport." So a capture whose
block check found a slip, or whose pilots [design 8.5] show one between them, is withheld from every reading that
depends on it; one whose block check found a glitch, or a gap its timing shows no slip at, is kept and its readings
flagged. A reading that is the same without the broken capture is taken from the run without it, whole (its notes,
its interval, the graphs and checks beside it); a withheld figure is not left in the procedure's summary; path.level
reads no broken ladder step; and a capture that broke gives no later part its clock fit.

Raws are built as tests/test_dac_app_analyse.py builds them. A slip is planted as there: two capture frames (one frame
of the DAC's 48 kHz at 96 kHz capture) played twice. A glitch is a block report written over the analysis' own, as the
block check words one (dac.clock.blocks), since what is judged here is what the analysis does with it."""
import sys
import types

import numpy as np
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import engine as E
from dac import meas as MEAS
from dac import model as M
from dac import run as RUN
from dac.model import spec

FS = 96000
REPEAT = 2


def _planted(raw, key, at=None):
    """The run with REPEAT capture frames played twice in one capture (past its middle, or at `at`), both channels."""
    arrays = dict(raw.arrays)
    for ch in "LR":
        x = np.asarray(arrays[f"{key}:{ch}"])
        n = (len(x) // 2 + 1000) if at is None else int(at)
        arrays[f"{key}:{ch}"] = np.concatenate([x[:n], x[n - REPEAT:n], x[n:]])[:len(x)].astype(x.dtype)
    return E.Raw(raw.meas, raw.fs, arrays, raw.meta)


def _analysed(raw, s=None):
    DA.clear_cache()
    res = DA.analyse(raw, s or TA.settings())
    by = {r["procedure"]: M.Result.from_json(r) for r in res["dac"]["results"]}
    return res, by


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("withheld"), fs=FS, noise_v=1e-6)
    try:
        return TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one"),
                                      RUN.Plan("t60", TA._sine(-60.0), 1.0, "one")])
    finally:
        b.close()


# ---------------------------------------------------------------------------------------------------------------------
# A glitch, and a gap the phase shows no slip at, are flagged and kept
# ---------------------------------------------------------------------------------------------------------------------

GLITCH = {"block": 3, "kind": "glitch", "tS": 0.4, "slipAtS": None, "stepS": 4e-8, "frames": None, "levelDb": 0.0,
          "sinceChangeS": None,
          "words": "block 4 at 0.4 s is off the clock fit by +40 ns and the next is back: a glitch"}
GAP = {"block": 3, "kind": "gap", "tS": 0.4, "slipAtS": None, "stepS": None, "frames": None, "levelDb": -3.0,
       "sinceChangeS": None,
       "words": "block 4 at 0.4 s reads −3.0 dB against the blocks round it: frames lost or zeroed"}


@pytest.mark.parametrize("flag", [GLITCH, GAP], ids=["glitch", "gap"])
def test_a_glitch_is_flagged_and_kept(raw, monkeypatch, flag):
    real = DA._block_check

    def failed(part, single_clock):
        rep, why = real(part, single_clock)
        if rep is not None and part.name == "t60":
            b = dict(part.blocks)
            b.update(word="failed", flagged=[flag], text=f"Failed: {flag['words']}. The record is to be taken again "
                                                         f"or the block dropped.")
            part.blocks = b
        return rep, why
    monkeypatch.setattr(DA, "_block_check", failed)
    res, by = _analysed(raw)
    dr = [r for r in by["aes17.dynamic_range"].readings if r.key == "dynamicRange"]
    assert len(dr) == 2 and not any(r.is_dash for r in dr), dr
    # flagged: each reading that holds the record says so, and the run says it once
    assert all(any("7.3" in n and "t60" in n for n in r.notes) for r in dr), [r.notes for r in dr]
    assert any(c["level"] == "warn" and "t60" in c["text"] and "7.3" in c["text"] for c in res["checks"]), \
        res["checks"]
    assert not any("withheld" in c["text"] for c in res["checks"])
    assert "broken" not in res["dac"]["record"]
    # the readings that do not hold it carry no such note
    thdn = [r for r in by["aes17.thdn"].readings if r.key == "thdn"]
    assert thdn and not any(any("t60" in n for n in r.notes) for r in thdn)


# ---------------------------------------------------------------------------------------------------------------------
# A slip the pilots show
# ---------------------------------------------------------------------------------------------------------------------

def _zero_rms(inp):
    """A stand-in for a noise reading on a part played between pilots: its record's RMS over the signal's span."""
    p = inp.part("zero")
    k0, k1 = p.capture.meta.get("signalSpan") or (0, len(p.capture.left))
    v = float(np.sqrt(np.mean(np.square(np.asarray(p.capture.left, float)[int(k0):int(k1)]))))
    return M.Result("stand.zero_noise", readings=[M.Reading("zeroNoise", "Noise on digital zero",
                                                            20 * np.log10(v), "dBV", channel="L")],
                    summary=f"Noise on digital zero {20 * np.log10(v):.1f} dBV.")


def test_a_slip_between_the_pilots_withholds_what_reads_the_part(tmp_path, monkeypatch):
    b = TA.Bench(tmp_path, fs=FS, noise_v=1e-6)
    try:
        raw = TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one"),
                                     RUN.Plan("zero", spec("zero", TA.RATE), 0.5, "one", pilots=True)])
    finally:
        b.close()
    meta = raw.meta["parts"][1]["meta"]
    assert meta.get("pilotFit") and meta.get("signalSpan"), meta.keys()
    k0, k1 = meta["signalSpan"]
    mod = types.ModuleType("dac.meas._zero_stand_in")
    mod.zero_noise = _zero_rms
    monkeypatch.setitem(sys.modules, "dac.meas._zero_stand_in", mod)
    monkeypatch.setitem(MEAS.MODULES, "stand", "dac.meas._zero_stand_in")
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["stand.zero_noise", "path.continuity"])
    res, by = _analysed(raw)
    assert not by["stand.zero_noise"].readings[0].is_dash
    res, by = _analysed(_planted(raw, "zero", at=(int(k0) + int(k1)) // 2))
    cont = next(p for p in res["dac"]["paths"] if p["name"] == "continuity")
    assert cont["word"] == "failed" and "pilots" in cont["detail"], cont
    r = by["stand.zero_noise"].readings[0]
    assert r.is_dash and "7.3" in r.reason, r
    assert any(c["level"] == "bad" and "zero" in c["text"] and "withheld" in c["text"] for c in res["checks"])


# ---------------------------------------------------------------------------------------------------------------------
# The same number is not proof that a reading holds nothing of the broken capture
# ---------------------------------------------------------------------------------------------------------------------

def _names(inp):
    """A stand-in whose figure is the same with or without any part, but whose notes, check and graph name them."""
    names = ", ".join(sorted(inp.parts))
    return M.Result("stand.names", readings=[M.Reading("same", "The same figure", 1.0, "dB", channel="L",
                                                       notes=(f"read from {names}",))],
                    series=[M.Series("names:L", "Parts", "names", list(range(len(inp.parts))),
                                     [1.0] * len(inp.parts), "", "dB", channel="L")],
                    checks=[M.PathCheck("names", "confirmed", f"read from {names}")],
                    summary=f"Read from {names}.")


def test_an_equal_figure_is_taken_whole_from_the_run_without_the_broken_capture(raw, monkeypatch):
    mod = types.ModuleType("dac.meas._names_stand_in")
    mod.names = _names
    monkeypatch.setitem(sys.modules, "dac.meas._names_stand_in", mod)
    monkeypatch.setitem(MEAS.MODULES, "stand", "dac.meas._names_stand_in")
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["stand.names"])
    res, by = _analysed(_planted(raw, "t60"))
    got = by["stand.names"]
    r = got.reading("same", "L")
    assert not r.is_dash and r.value == 1.0
    assert r.notes == ("read from t1",), r.notes
    assert [len(s.x) for s in got.series] == [1], got.series
    assert all("t60" not in c.detail for c in got.checks), got.checks


# ---------------------------------------------------------------------------------------------------------------------
# A withheld figure is not left in the summary
# ---------------------------------------------------------------------------------------------------------------------

def test_a_withheld_figure_is_not_left_in_the_summary(raw):
    clean, cby = _analysed(raw)
    figures = [r.words() for r in cby["aes17.dynamic_range"].readings if r.key == "dynamicRange"]
    assert figures and all(f in cby["aes17.dynamic_range"].summary for f in figures), cby["aes17.dynamic_range"]
    res, by = _analysed(_planted(raw, "t60"))
    dr = by["aes17.dynamic_range"]
    got = [r for r in dr.readings if r.key == "dynamicRange"]
    assert sorted(r.channel for r in got) == ["L", "R"], got
    assert all(r.is_dash for r in got), got
    for f in figures:
        assert f not in dr.summary, dr.summary
    assert "withheld" in dr.summary and "—" in dr.summary, dr.summary


# ---------------------------------------------------------------------------------------------------------------------
# path.level and a broken ladder step
# ---------------------------------------------------------------------------------------------------------------------

def test_path_level_reads_no_broken_ladder_step(tmp_path):
    b = TA.Bench(tmp_path, fs=FS)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(0.5))
    finally:
        b.close()
    res, by = _analysed(_planted(raw, "ladder:0"))
    assert res["dac"]["record"]["broken"][0]["part"] == "ladder:0"
    fs_v = [r for r in by["path.level"].readings if r.key == "fullScaleV"]
    assert fs_v and all(r.is_dash and "7.3" in r.reason for r in fs_v), fs_v


# ---------------------------------------------------------------------------------------------------------------------
# A broken capture gives no later part its clock fit
# ---------------------------------------------------------------------------------------------------------------------

def test_a_broken_capture_gives_no_later_part_its_clock_fit(raw, monkeypatch):
    seen = {}
    real = DA._analysed

    def spy(raw_, entry, fallback, *a, **k):
        seen[str(entry.get("name"))] = fallback
        return real(raw_, entry, fallback, *a, **k)
    monkeypatch.setattr(DA, "_analysed", spy)
    _analysed(raw)
    assert seen["t60"] is not None                      # whole, t1's fit is the session's for what follows
    # a slip late in t1's record: its own lines still time it, and its block check finds the slip
    res, _ = _analysed(_planted(raw, "t1", at=80000))
    assert res["dac"]["record"]["broken"] == [{"part": "t1", "capture": "first", "words": res["dac"]["record"]
                                               ["broken"][0]["words"], "flags": res["dac"]["record"]["broken"][0]["flags"]}]
    # its flag's figures beside its words: one frame of 48 kHz (20.8 us) lost in the fifth block
    flag, = res["dac"]["record"]["broken"][0]["flags"]
    assert (flag["kind"], flag["block"]) == ("slip", 5) and abs(flag["stepS"] + 20.8e-6) < 2e-6 and abs(flag["levelDb"]) < 0.1, flag
    assert seen["t60"] is None, seen["t60"]
