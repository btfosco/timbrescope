"""The DoP check, S11's lock and the highest usable DSD level, each channel by its own figures [design 4.4, 6.2, 7.3, 9.2,
10.3 S1, S2, S11; design 6.1, 13.1].

- A channel the record holds no level for is not given the other channel's; a PCM reference with no tone over its noise
  gives no full scale; without that reference the gain at a linear drive comes before L2; the source said is the one used.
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
    return MeasInput(parts=dict(parts), settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0}, **kw)


def _both(inp):
    return meas_run("path.dop", inp).checks[0], D.s11_lock(inp).checks[0]


@pytest.fixture(scope="module")
def clean(streams):
    pl = Player(_dac())
    return {n: pl.part(n, streams[n]) for n in ("dsd:t20", "dsd:t0", "pcm:t0")}


# ---------------------------------------------------------------------------------------------------------- full scale

@pytest.mark.parametrize("l1", (None, 0.0))
def test_a_channel_with_no_level_of_its_own_is_not_given_the_others(clean, l1):
    for pc in _both(_inp({"dsd:t20": clean["dsd:t20"]}, l2_v=FULL_V, l1_dbfs=l1, record={"l2VByChannel": {"L": FULL_V}})):
        ch = pc.figures["channels"]
        assert ch["L"]["fullScaleV"] == pytest.approx(FULL_V) and ch["R"]["fullScaleV"] is None, ch
        assert pc.word == "not shown", pc.detail
    # one figure for the device, no channel named: both, as before
    pc = _both(_inp({"dsd:t20": clean["dsd:t20"]}, l2_v=FULL_V, l1_dbfs=l1))[0]
    assert pc.word == "confirmed", pc.detail


def test_a_pcm_reference_with_no_tone_over_its_noise_gives_no_full_scale(clean, streams):
    dead = Player(_dac(gains=(0.0, -300.0))).part("pcm:t0", streams["pcm:t0"])
    inp = _inp({"dsd:t20": clean["dsd:t20"], "dsd:t0": clean["dsd:t0"], "pcm:t0": dead})
    for pc in _both(inp):
        ch = pc.figures["channels"]
        assert ch["L"]["fullScaleV"] == pytest.approx(FULL_V, rel=0.01) and ch["R"]["fullScaleV"] is None, ch
        assert "withheld: R, pcm:t0 could not be read" in pc.detail and "over its noise" in pc.detail, pc.detail
    off = [r for r in D.s1_reference(inp).readings if r.key == "dsdOffsetDb"]
    assert {r.channel: r.is_dash for r in off} == {"L": False, "R": True}, off


def test_without_the_pcm_reference_the_gain_comes_before_l2(clean):
    """A DAC whose output at L1 (0 dBFS) is compressed by 1 dB: L2 is 1 dB under full scale by the gain at -20 dBFS."""
    gain = 20.0 * math.log10(FULL_V)
    l2 = FULL_V * 10.0 ** (-1.0 / 20.0)
    inp = _inp({"dsd:t20": clean["dsd:t20"], "dsd:t0": clean["dsd:t0"]}, l2_v=l2, l1_dbfs=0.0,
               record={"l2VByChannel": {"L": l2, "R": l2}, "gainDbVfsByChannel": {"L": gain, "R": gain}})
    pc, s11 = _both(inp)
    for c in "LR":
        assert pc.figures["channels"][c]["fullScaleV"] == pytest.approx(FULL_V), pc.figures
        assert D.s1_reference(inp).reading("dsdOffsetDb", c).value == pytest.approx(0.0, abs=0.1)
    assert "from the gain the device check measured" in s11.detail, s11.detail


def test_the_source_said_is_the_one_the_full_scale_came_from(clean, streams):
    from dac import signals
    t20 = signals.make(spec("sine", CARRIER, bits=24, level=-20.0, freq=1000.0, dither="tpdf", seed=1))
    s11 = D.s11_lock(_inp({"dsd:t20": clean["dsd:t20"], "t20": Player(_dac()).part("t20", t20)})).checks[0]
    assert s11.figures["channels"]["L"]["fullScaleV"] == pytest.approx(FULL_V, rel=0.01), s11.figures
    assert "not known in this run" not in s11.detail and "−20 dBFS tone" in s11.detail, s11.detail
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
    assert "over the stream's own" in first[thdn:noise] and "under the stream's own" in first[noise:], first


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


@pytest.mark.parametrize("which,over,said", (("same", 0.0, "no more than that floor accounts for"),
                                             ("quiet", 3.0, "more than that floor accounts for")))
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
    assert said in pc.detail and "added as powers" in pc.detail, pc.detail
    assert ("no more than that floor" in pc.detail) == (which == "same"), pc.detail
    assert not any(i.get("floors") for i in was.figures["channels"].values()), was.figures


# --------------------------------------------------------------------------------------------------- the carrier frame

def test_a_failed_run_names_the_carrier_frame_its_dsd_records_are_held_to(clean):
    p = dataclasses.replace(clean["dsd:t20"], blocks={"word": "failed", "text": "Failed: x."})
    pc = PC.continuity([p])
    assert pc.word == "failed" and "one DoP carrier frame, 16 DSD samples" in pc.detail, pc.detail


def test_a_dsd_records_period_figures_are_for_the_carrier_frame(clean):
    p = clean["dsd:t20"]
    pb = PC._period_bursts(p, "L")
    assert pb["frameDsdSamples"] == 16 and pb["oneFrameTimes"] > 100.0 * pb["oneDsdSampleTimes"], pb
    assert pb["smallestSlipS"] == pytest.approx((1.0 / p.spec.rate) / math.sqrt(pb["oneDsdSampleTimes"])), pb
    pcm = PC._period_bursts(clean["pcm:t0"], "L")
    assert "oneDsdSampleTimes" not in pcm and "frameDsdSamples" not in pcm, pcm


def test_more_than_one_frame_names_the_carrier_frame(native):
    p = Player(_dac(noise_v=1e-4)).part("dsd:t60", _DOP._dsd(-60.0))
    pc = PC._continuity_long([p])
    assert pc.word == "cannot tell", pc.detail
    assert "more than one DoP carrier frame (16 DSD samples)" in pc.detail, pc.detail
    assert "frame of the DAC's rate" not in pc.detail, pc.detail
    row = NM.continuity_rows(pc.figures, pc.reasons)[0]
    assert "one DoP frame, 16 DSD samples" in row[3] and NM.short_finding(row[3]) == "could not see a slip of one DoP frame", row


# ------------------------------------------------------------------------------------------- the highest usable level

@pytest.mark.parametrize("row,level,why", (
    # between 0 and +1 dB SA-CD both limits are crossed: THD+N at +0.8, compression at +0.3
    ({-20.0: (-90.0, 0.0), 0.0: (-56.0, 0.0), 1.0: (-36.0, -1.0)}, 0.3, "short of following"),
    ({-20.0: (-90.0, 0.0), 0.0: (-44.0, 0.0), 1.0: (-34.0, -0.375)}, 0.4, "THD+N reaches")))
def test_the_lower_of_two_crossings_in_one_step_is_the_level(monkeypatch, row, level, why):
    res = _HI._run(monkeypatch, {"L": row, "R": row})
    for ch in ("L", "R"):
        hi = res.reading("dsdHighest", ch)
        assert hi.value == pytest.approx(level, abs=0.01) and why in hi.notes[0], hi
    assert res.record["l1DbSacd"] == pytest.approx(level, abs=0.01)
