"""A procedure's summary says nothing that rests on readings the analysis withdrew [design 0, rule 2; 7.3, 8.4].

Summaries say more than their figures: a sign of rollover, a noise that changes with level, a polarity, a standing
("verified"), a signed figure printed as its size with the louder channel named. Once a figure is withheld for a break
or shown as a dash by the clock's gate, the summary is rebuilt from what stands: what it is about and the figures it
printed, each as it now stands, and nothing else. Each summary below is worded as its procedure words it
(dac.meas.aes17more's overload and noise modulation, dac.meas.aes17's polarity and gain matching, dac.meas.dsd's THD+N).
"""
import sys
import types

import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import dacviews as DV
from dac import meas as MEAS
from dac import model as M
from dac import run as RUN
from dac import text as W


def _gate_dash(r):
    return M.dash(r.key, r.label, r.unit, "the clock's leakage is within 10 dB of this figure", channel=r.channel)


def _withdrawn(summary, as_run, gated=(), held=(), name="proc"):
    withheld = [M.dash(r.key, r.label, r.unit, "withheld", channel=r.channel) if (r.key, r.channel) in held else r
                for r in as_run]
    final = [_gate_dash(r) if (r.key, r.channel) in gated and not r.is_dash else r for r in withheld]
    return DA._summary_withdrawn(summary, as_run, withheld, final, name)


def test_a_sign_of_rollover_goes_with_its_figure():
    rs = [M.Reading("overloadThdn", "THD+N at 3 dB over L1", -12.0, "dB", channel="L"),
          M.Reading("overloadThdn", "THD+N at 3 dB over L1", -30.0, "dB", channel="R")]
    summary = (f"Output at 3 dB over L1: L {rs[0].words()}; R {rs[1].words()}. Rollover strongly indicated on L "
               f"(THD+N over 20 %, clause 6.6.8's sign).")
    out = _withdrawn(summary, rs, gated={("overloadThdn", "L")})
    assert "Rollover" not in out and rs[0].words() not in out, out
    assert out.startswith(f"Output at 3 dB over L1: — (shown as a dash by the clock's gate, 8.4) (L), "
                          f"{rs[1].words()} (R)."), out
    assert "1 reading shown as a dash by the clock's gate (8.4)." in out


def test_a_noise_change_verdict_goes_with_its_figures():
    rs = [M.Reading("noiseMod", "Low-level noise modulation", 3.0, "dB", channel="L"),
          M.Reading("noiseMod", "Low-level noise modulation", 2.0, "dB", channel="R")]
    summary = (f"Low-level noise modulation, largest: L {rs[0].words()}; R {rs[1].words()}. Noise changes with level "
               f"beyond what unchanging noise would read.")
    out = _withdrawn(summary, rs, held={("noiseMod", "L"), ("noiseMod", "R")})
    assert "changes with level" not in out and "3 dB" not in out and "2 dB" not in out, out
    assert out.startswith("Low-level noise modulation, largest: — (withheld for a break in the stream, 7.3) (L), "
                          "— (withheld for a break in the stream, 7.3) (R)."), out
    assert "2 readings withheld for a break in the stream (7.3)." in out


def test_a_polarity_verdict_goes_with_its_readings():
    rs = [M.Reading("polarityBurst", "Polarity, the burst", 0.0, "°", channel="L"),
          M.Reading("polarityBurst", "Polarity, the burst", 180.0, "°", channel="R")]
    out = _withdrawn("Polarity: L non-inverting; R inverting.", rs, gated={("polarityBurst", "L")})
    assert "inverting" not in out, out
    assert out.startswith("Polarity: — (shown as a dash by the clock's gate, 8.4)."), out


def test_a_standing_goes_with_its_figure():
    r = M.Reading("thdn", "THD+N", -100.0, "dB", channel="L",
                  standing=M.Standing("verified", 20.0, -120.0, "verified"))
    out = _withdrawn(W.minus(f"THD+N at 0 dB SA-CD: {r.words()}, verified."), [r], gated={("thdn", "L")})
    assert "verified" not in out and r.words() not in out, out
    assert out.startswith("THD+N at 0 dB SA-CD: — (shown as a dash by the clock's gate, 8.4) (L)."), out


def test_a_signed_figure_printed_as_its_size_goes_with_the_louder_channel():
    r = M.Reading("gainMatching", "Gain matching, left less right", -0.12, "dB")
    out = _withdrawn(f"Gain matching {W.db(0.12)}, R louder.", [r], gated={("gainMatching", "")})
    assert "0.12" not in out and "louder" not in out, out
    assert out.startswith("Gain matching: — (shown as a dash by the clock's gate, 8.4)."), out


def test_a_summary_with_nothing_withdrawn_is_left_as_it_was():
    rs = [M.Reading("polarityBurst", "Polarity, the burst", 0.0, "°", channel="L")]
    assert DA._summary_dashed("Polarity: L non-inverting.", rs, rs, rs) == "Polarity: L non-inverting."


# ---------------------------------------------------------------------------------------------------------------------
# Through the analysis, into the report
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("pol"), fs=48000)
    try:
        return TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")])
    finally:
        b.close()


def test_a_withdrawn_verdict_is_not_in_the_report(raw, monkeypatch):
    mod = types.ModuleType("dac.meas._verdict_stand_in")

    def verdicts(inp):
        return M.Result("stand.verdicts", readings=[
            M.Reading("polarityBurst", "Polarity, the burst", 0.0, "°", channel="L"),
            M.Reading("polarityBurst", "Polarity, the burst", 0.0, "°", channel="R")],
            summary="Polarity: L non-inverting; R non-inverting.")
    mod.verdicts = verdicts
    monkeypatch.setitem(sys.modules, "dac.meas._verdict_stand_in", mod)
    monkeypatch.setitem(MEAS.MODULES, "stand", "dac.meas._verdict_stand_in")
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["stand.verdicts"])
    real = DA._gated

    def gated(procedure, r, *a, **k):
        if procedure == "stand.verdicts" and not r.is_dash:
            return _gate_dash(r), True
        return real(procedure, r, *a, **k)
    monkeypatch.setattr(DA, "_gated", gated)
    DA.clear_cache()
    try:
        res = DA.analyse(raw, TA.settings())
    finally:
        DA.clear_cache()
    got = next(M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == "stand.verdicts")
    assert all(r.is_dash for r in got.readings)
    assert "inverting" not in got.summary, got.summary
    notes = [n for b in DV.report_section(res) for n in b.get("notes") or []]
    assert notes and not any("inverting" in n for n in notes), notes
