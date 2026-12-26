"""The DoP check, S11's lock and the highest usable DSD level, each channel by its own figures [design 4.4, 6.2, 7.3, 9.2,
10.3 S1, S2, S11; design 6.1, 13.1].

- A channel the record holds no level for is not given the other channel's; a PCM reference with no tone over its noise
  gives no full scale; the source said is the one used. A full scale that was not measured (worked out from the gain at a
  low level, from L2 where L1 is under full scale, or as given) is marked so and never confirms.
- Lock lost in the capture one range up, or in the first range's second reading, is not passed over.
- THD+N and noise are each held against the stream's own and worded apart, with the floor of the silent DSD records
  beside noise that stands over the stream's.
- Continuity names the DoP carrier frame wherever it holds a DSD record to it.
- Where THD+N and compression both reach their limits in one step, the lower crossing is the level.

Parts and players are tests/test_fix_dac-pathcheck_dop.py's; the compiled modulator is built in a temporary folder and
the file is skipped without a C compiler. The tolerances are this file's own judgement."""
from __future__ import annotations

import dataclasses
import importlib
import math

import numpy as np
import pytest

from dac import names as NM
from dac import pathcheck as PC
from dac.dsd.render import render
from dac.meas import dsd as D
from dac.meas import run as meas_run
from dac.model import MeasInput, spec
from dac.sim.faults import fault

_DOP = importlib.import_module("test_fix_dac-pathcheck_dop")
_HI = importlib.import_module("test_fix_dac-meas-dsd_highest")
native, streams = _DOP.native, _DOP.streams           # the module's fixtures
Player, _dac, CARRIER, FULL_V = _DOP.Player, _DOP._dac, _DOP.CARRIER, _DOP.FULL_V


def _inp(parts, **kw):
    return MeasInput(parts=dict(parts), settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}, **kw)


def _both(inp):
    return meas_run("path.dop", inp).checks[0], D.s11_lock(inp).checks[0]


@pytest.fixture(scope="module")
def clean(streams):
    pl = Player(_dac())
    return {n: pl.part(n, streams[n]) for n in ("dsd:t20", "dsd:t0", "pcm:t0")}


# ---------------------------------------------------------------------------------------------------------- full scale

@pytest.mark.parametrize("l1, both", ((None, "cannot tell"), (0.0, "confirmed")))
def test_a_channel_with_no_level_of_its_own_is_not_given_the_others(clean, l1, both):
    for pc in _both(_inp({"dsd:t20": clean["dsd:t20"]}, l2_v=FULL_V, l1_dbfs=l1,
                         record={"l2VByChannel": {"L": FULL_V}, "l2BasisRange": {"L": 12}})):
        ch = pc.figures["channels"]
        assert ch["L"]["fullScaleV"] == pytest.approx(FULL_V) and ch["R"]["fullScaleV"] is None, ch
        assert pc.word == ("not shown" if l1 is not None else "cannot tell"), pc.detail
    # one figure for the device, no channel named: both; a measured full scale only where the record says L1 was full scale
    pc = _both(_inp({"dsd:t20": clean["dsd:t20"]}, l2_v=FULL_V, l1_dbfs=l1, record={"l2BasisRange": {"": 12}}))[0]
    assert pc.word == both and pc.figures["channels"]["R"]["fullScaleV"] == pytest.approx(FULL_V), pc.detail


def test_a_pcm_reference_with_no_tone_over_its_noise_gives_no_full_scale(clean, streams):
    dead = Player(_dac(gains=(0.0, -300.0))).part("pcm:t0", streams["pcm:t0"])
    inp = _inp({"dsd:t20": clean["dsd:t20"], "dsd:t0": clean["dsd:t0"], "pcm:t0": dead})
    for pc in _both(inp):
        ch = pc.figures["channels"]
        assert ch["L"]["fullScaleV"] == pytest.approx(FULL_V, rel=0.01) and ch["R"]["fullScaleV"] is None, ch
        assert "withheld: R, pcm:t0 could not be read" in pc.detail and "its tone is not above the noise" in pc.detail, pc.detail
    off = [r for r in D.s1_reference(inp).readings if r.key == "dsdOffsetDb"]
    assert {r.channel: r.is_dash for r in off} == {"L": False, "R": True}, off


GAIN = {"gainDbVfsByChannel": {"L": 6.0206, "R": 6.0206}}          # 2 V at full scale by the gain at a low level
AT_12 = {"l2BasisRange": {"L": 12, "R": 12, "": 12}}               # L2 read on the +12 dBV range, as every capture here is


def _tones(clean):
    return {n: clean[n] for n in ("dsd:t20", "dsd:t0")}


def _offsets(inp):
    res = D.s1_reference(inp)
    return [res.reading("dsdOffsetDb", c) for c in "LR"]


def test_a_full_scale_worked_out_from_the_gain_places_the_tone_and_never_confirms(clean):
    """The DAC decodes 0 dB SA-CD at 2 V. Its PCM gain at a low level makes 2 V at full scale too; whether its PCM output
    really gets there (1.74 V would be an offset of +1.2 dB) was not read, so nothing is confirmed."""
    inp = _inp(_tones(clean), record=GAIN)
    for pc in _both(inp):
        assert pc.word == "cannot tell", pc.detail
        assert "estimated from the gain" in pc.detail and "not at full scale, where the DAC's output may be lower" in pc.detail, pc.detail
        for x in pc.figures["channels"].values():
            assert x["fullScaleV"] == pytest.approx(2.0, abs=1e-4) and x["fullScaleMeasured"] is False, x
        assert NM.path_reason("dop", pc.word, pc.figures) == "dop-level-estimated"
    for r in _offsets(inp):                                  # the figure stays, marked
        assert r.value == pytest.approx(0.0, abs=0.05) and r.notes[0].startswith("PCM full scale estimated from the gain"), r
    assert D.s1_reference(inp).record["pcmFullScale"]["R"]["measured"] is False


def test_an_output_measured_at_full_scale_comes_before_the_gain(clean):
    """The same DAC, its PCM output read as 1.74 V at 0 dBFS (L1 at full scale): 20 lg (2 / 1.74) = +1.21 dB."""
    inp = _inp(_tones(clean), l2_v=1.74, l1_dbfs=0.0, record=dict(GAIN, **AT_12, l2VByChannel={"L": 1.74, "R": 1.74}))
    for pc in _both(inp):
        assert pc.word == "cannot tell" and "neither 0 nor about −6 dB" in pc.detail, pc.detail
        assert NM.path_reason("dop", pc.word, pc.figures) == "dop-level-off"
    assert [r.value for r in _offsets(inp)] == pytest.approx([1.21, 1.21], abs=0.03)
    # and where that measured output is 2 V, the check confirms, as it always did
    ok = _inp(_tones(clean), l2_v=2.0, l1_dbfs=0.0, record=dict(GAIN, **AT_12, l2VByChannel={"L": 2.0, "R": 2.0}))
    assert [pc.word for pc in _both(ok)] == ["confirmed", "confirmed"]


@pytest.mark.parametrize("levels,given,said", (
    # L1 3 dB under full scale, 1.4159 V there: raised by 3 dB, 2 V
    ({"l2_v": 1.4159, "l1_dbfs": -3.0}, None, "estimated from L2 of the DAC check at −3 dBFS"),
    ({}, 2.0, "as entered (Rated full-scale output)")))
def test_no_other_figure_that_was_not_read_at_full_scale_confirms(clean, levels, given, said):
    inp = _inp(_tones(clean), **levels)
    inp.settings["dac"]["fullScaleV"] = given
    pc = _both(inp)[0]
    assert pc.word == "cannot tell" and said in pc.detail, pc.detail
    assert pc.figures["channels"]["L"]["toneDbfs"] == pytest.approx(-20.0, abs=0.05), pc.figures


@pytest.mark.parametrize("src,said", (
    ({}, "at a low level (not saved)"),
    ({"gainSource": {"part": "t20", "levelDbfs": -20.0}, "gainBasisRange": 0}, "at −20 dBFS on the 0 dBV input range"),
    # the −20 dBFS tone was not read, so the gain is the ladder's lowest step's
    ({"gainSource": {"part": "ladder:-60", "levelDbfs": -60.0}, "gainBasisRange": 6}, "at −60 dBFS on the +6 dBV input range")))
def test_the_gain_is_said_at_the_level_it_was_read_at(clean, src, said):
    inp = _inp(_tones(clean), record=dict(GAIN, **src))
    for text in [pc.detail for pc in _both(inp)] + [_offsets(inp)[0].notes[0]]:
        gain = text[text.index("estimated from the gain"):]
        assert said in gain and ("−20 dBFS" in gain) == ("−20 dBFS" in said), text


def test_the_source_said_is_the_one_the_full_scale_came_from(clean, streams):
    from dac import signals
    t20 = signals.make(spec("sine", CARRIER, bits=24, level=-20.0, freq=1000.0, dither="tpdf", seed=1))
    s11 = D.s11_lock(_inp({"dsd:t20": clean["dsd:t20"], "t20": Player(_dac()).part("t20", t20)})).checks[0]
    assert s11.word == "cannot tell", s11.detail            # 20 dB under full scale: an estimate
    assert s11.figures["channels"]["L"]["fullScaleV"] == pytest.approx(FULL_V, rel=0.01), s11.figures
    assert "not known in this run" not in s11.detail and "this run's tone at −20 dBFS" in s11.detail, s11.detail
    none = D.s11_lock(_inp({"dsd:t20": clean["dsd:t20"]})).checks[0]
    assert "not known in this run" in none.detail, none.detail


# ---------------------------------------------------------------------------------------------------------------- lock

@pytest.mark.parametrize("name,which,said", (("dsd:t0", "up", "dsd:t0 one range up"),
                                             ("dsd:t20", "again", "dsd:t20 read again")))
def test_lock_lost_in_a_further_capture_of_a_part_is_not_passed_over(clean, streams, name, which, said):
    at = streams[name].lead // 16 + int(0.2 * CARRIER)
    lost = Player(_dac()).part(name, streams[name], faults=[fault("lose-dop-marker", at=at)])
    parts = dict(clean, **{name: dataclasses.replace(clean[name], **{which: lost})})
    for pc in _both(_inp(parts)):
        assert pc.word == "failed", pc.detail
        assert f"{said} L: a burst of hiss" in pc.detail, pc.detail
        assert pc.figures["lockLookedAt"] == ["dsd:t0"] and pc.figures["lockLookedAtFurther"] == [said], pc.figures
    ok = _both(_inp(dict(clean, **{name: dataclasses.replace(clean[name], **{which: clean[name]})})))[0]
    assert ok.word == "confirmed" and said in ok.detail, ok.detail


# ---------------------------------------------------------------------------------------------- noise and THD+N apart

def _with_own(stream, **own):
    figs = dict(stream.figures)
    figs["channels"] = {c: dict((stream.figures.get("channels") or {}).get(c) or stream.figures, **own) for c in "LR"}
    return dataclasses.replace(stream, figures=figs)


def test_each_figure_is_held_against_the_streams_own_by_itself(clean):
    p = clean["dsd:t20"]
    info = PC.dop(p, None, FULL_V).figures["channels"]["L"]
    tone = float((p.sent.figures.get("channels") or {}).get("L", p.sent.figures)["toneDbSacd"])
    # only the THD+N missing: the noise is still compared
    pc = PC.dop(p, _with_own(p.sent, thdnDb=None), FULL_V)
    assert pc.word == "not shown" and "the stream's own THD+N not known" in pc.detail, pc.detail
    assert "THD+N and noise are not known" not in pc.detail and "of the stream's own" in pc.detail, pc.detail
    # one over the stream's own, the other under it
    pc = PC.dop(p, _with_own(p.sent, thdnDb=info["thdnDb"] - 5.0, noiseDbSacd=info["noiseDb"] + 5.0 + tone), FULL_V)
    assert pc.word == "not shown", pc.detail
    first = pc.detail.split("; R: ")[0]
    thdn, noise = first.index("THD+N"), first.index("noise −")
    assert "above the stream's own" in first[thdn:noise] and "below the stream's own" in first[noise:], first


def _silent(kind):
    return render(spec(kind, _DOP.DSD64, bits=1, fmt="dsd", profile="quiet", seed=1, params={}), seconds=_DOP.RENDER_S)


@pytest.fixture(scope="module")
def noisy(streams):
    """dsd:t20 on a DAC whose own noise equals the stream's, and the silent records on it and on a quiet DAC."""
    sent = streams["dsd:t20"]
    own = (sent.figures.get("channels") or {}).get("L") or sent.figures
    v = FULL_V * 10 ** (-20.0 / 20.0) * 10 ** ((float(own["noiseDbSacd"]) - float(own["toneDbSacd"])) / 20.0)
    pl, quiet = Player(_dac(noise_v=v)), Player(_dac())
    sil = {n: _silent(k) for n, k in (("dsd:zero", "zero"), ("dsd:silence", "silence"))}
    return {"tone": pl.part("dsd:t20", sent), "same": {n: pl.part(n, s) for n, s in sil.items()},
            "quiet": {n: quiet.part(n, s) for n, s in sil.items()}}


@pytest.mark.parametrize("which,over,said", (("same", 0.0, "the noise floor explains it"),
                                             ("quiet", 3.0, "the noise floor does not explain all of it")))
def test_the_floor_of_the_silent_records_stands_beside_the_noise_and_the_word_stays(clean, noisy, which, over, said):
    parts = {"dsd:t20": noisy["tone"], "pcm:t0": clean["pcm:t0"]}
    was = meas_run("path.dop", _inp(parts)).checks[0]
    pc = meas_run("path.dop", _inp(dict(parts, **noisy[which]))).checks[0]
    assert pc.word == was.word == "not shown", pc.detail
    for ch, info in pc.figures["channels"].items():
        fls = {fl["record"]: fl for fl in info["floors"]}
        assert set(fls) == {"dsd:silence", "dsd:zero"}, info
        for fl in fls.values():
            assert fl["overSumDb"] == pytest.approx(over, abs=1.0), fl
    assert said in pc.detail and "added (as powers)" in pc.detail, pc.detail
    assert ("the noise floor explains it" in pc.detail) == (which == "same"), pc.detail
    assert not any(i.get("floors") for i in was.figures["channels"].values()), was.figures


def test_s11_and_the_dop_check_say_the_same_of_one_run(clean, noisy):
    """Both set the floor of the silent DSD records beside noise that is over the stream's own."""
    pc, s11 = _both(_inp(dict(noisy["same"], **{"dsd:t20": noisy["tone"], "pcm:t0": clean["pcm:t0"]})))
    for ch in "LR":
        assert [fl["record"] for fl in s11.figures["channels"][ch]["floors"]] == ["dsd:silence", "dsd:zero"], s11.figures
        assert s11.figures["channels"][ch] == pc.figures["channels"][ch]
    assert "the noise floor explains it" in s11.detail, s11.detail


# --------------------------------------------------------------------------------------------------- the carrier frame

def test_a_failed_run_names_the_carrier_frame_its_dsd_records_are_held_to(clean):
    p = dataclasses.replace(clean["dsd:t20"], blocks={"word": "failed", "text": "Failed: x."})
    pc = PC.continuity([p])
    assert pc.word == "failed" and "one DoP frame, 16 DSD samples" in pc.detail, pc.detail


def test_a_dsd_records_period_figures_are_for_the_carrier_frame(clean):
    p = clean["dsd:t20"]
    g = p.grid
    assert 99.0 * g.fs / g.period == pytest.approx(1000.0, rel=1e-4)          # 99 cycles of the tone a period
    # on a 1 kHz sine of 1 V peak in 1 µV RMS of white noise: moved by s seconds it differs from itself by (2π 1000 s)^2 / 2
    # V^2, and that is flagged from ten times the 2e-12 V^2 two periods differ by in noise alone, so from
    # s = sqrt(40) 1e-6 / (2π 1000) = 1.007 ns; and 16 samples move it 16 times as far as one, 256 times in power
    n = len(np.asarray(g.left))
    sine = np.sin(2.0 * np.pi * 99.0 * np.arange(n) / g.period) + np.random.default_rng(3).normal(0.0, 1e-6, n)
    plain = PC._period_bursts(dataclasses.replace(p, grid=dataclasses.replace(g, left=sine)), "L")
    assert plain["frameDsdSamples"] == 16, plain
    assert plain["oneFrameTimes"] / plain["oneDsdSampleTimes"] == pytest.approx(256.0, rel=0.01), plain
    assert plain["smallestSlipS"] == pytest.approx(1.007e-9, rel=0.15), plain
    pb = PC._period_bursts(p, "L")
    assert pb["frameDsdSamples"] == 16 and pb["oneFrameTimes"] > pb["oneDsdSampleTimes"], pb
    pcm = PC._period_bursts(clean["pcm:t0"], "L")
    assert "oneDsdSampleTimes" not in pcm and "frameDsdSamples" not in pcm, pcm


def test_more_than_one_frame_names_the_carrier_frame(native):
    p = Player(_dac(noise_v=1e-4)).part("dsd:t60", _DOP._dsd(-60.0))
    pc = PC._continuity_long([p])
    assert pc.word == "cannot tell", pc.detail
    assert "more than one DoP frame (16 DSD samples)" in pc.detail, pc.detail
    assert "frame of the DAC's rate" not in pc.detail, pc.detail
    row = NM.continuity_rows(pc.figures, pc.reasons)[0]
    assert "one DoP frame, 16 DSD samples" in row[3] and NM.short_finding(row[3]) == "could not see a slip of one DoP frame", row


# ------------------------------------------------------------------------------------------- the highest usable level

@pytest.mark.parametrize("row,level,why", (
    # between 0 and +1 dB SA-CD both limits are crossed: THD+N at +0.8, compression at +0.3
    ({-20.0: (-90.0, 0.0), 0.0: (-56.0, 0.0), 1.0: (-36.0, -1.0)}, 0.3, "lower than the input level predicts"),
    ({-20.0: (-90.0, 0.0), 0.0: (-44.0, 0.0), 1.0: (-34.0, -0.375)}, 0.4, "THD+N reaches")))
def test_the_lower_of_two_crossings_in_one_step_is_the_level(monkeypatch, row, level, why):
    res = _HI._run(monkeypatch, {"L": row, "R": row})
    for ch in ("L", "R"):
        hi = res.reading("dsdHighest", ch)
        assert hi.value == pytest.approx(level, abs=0.01) and why in hi.notes[0], hi
    assert res.record["l1DbSacd"] == pytest.approx(level, abs=0.01)



class _Unread:
    """A level of _HI._run's rows that was played and whose capture could not be read."""

    def __iter__(self):
        raise D._Dash("the input was overloaded")


def test_the_search_ends_at_a_level_that_was_not_read(monkeypatch):
    """0 dB SA-CD good, +1 not read, +2 past the limit: somewhere over 0, nothing more."""
    row = {-20.0: (-90.0, 0.0), 0.0: (-60.0, 0.0), 1.0: _Unread(), 2.0: (-20.0, 0.0)}
    res = _HI._run(monkeypatch, {"L": row, "R": row})
    for ch in "LR":
        hi = res.reading("dsdHighest", ch)
        assert hi.value == 0.0 and hi.bound == ">", hi
        assert "+1 dB SA-CD was not read (the input was overloaded)" in hi.notes[0], hi.notes
    assert res.record["l1DbSacd"] is None


def test_a_last_level_not_read_is_not_said_to_be_the_highest_played(monkeypatch):
    row = {-20.0: (-90.0, 0.0), 0.0: (-60.0, 0.0), 1.0: _Unread()}
    hi = _HI._run(monkeypatch, {"L": row, "R": row}).reading("dsdHighest", "L")
    assert hi.value == 0.0 and hi.bound == ">" and "+1 dB SA-CD was not read" in hi.notes[0], hi


def test_a_limit_met_under_the_level_not_read_stands(monkeypatch):
    # THD+N from −60 dB at 0 to −20 dB at +1: −40 dB half way
    row = {-20.0: (-90.0, 0.0), 0.0: (-60.0, 0.0), 1.0: (-20.0, 0.0), 2.0: _Unread()}
    hi = _HI._run(monkeypatch, {"L": row, "R": row}).reading("dsdHighest", "L")
    assert hi.value == pytest.approx(0.5) and hi.bound is None, hi
