"""Presenting a DAC measurement's generic result (app.dacviews; [design 11.1 to 11.3, 12.4, 12.7; design T19]).

Two generic results as app.dacanalyse lays them out: one assembled from real Results (aes17 procedures run on parts that
dac.run.analyse_part brought onto the grid of a simulated DAC at +12 ppm), and one made by hand to hold every standing,
bounds both ways, dashes, intervals, levels in dBFS and dB SA-CD, departures on one channel only and readings whose
labels claim more than their names allow. A third, `analysed`, is what app.dacanalyse.analyse writes for a short run,
so the record rows are checked against the record the analysis really writes.

Where the expected numbers come from: the words and steps of [design 11, 11.2; design errata E20] and dac.text; volts
computed here from L2 and the level in dB (dBFS by [AES17 3.12.3], dB SA-CD from the DSD-to-PCM offset of
[design 9.2]); the intervals and bounds from dac.standing's three-times rule [AES17 5.2.11; design 11.2]."""
import csv
import io
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from dac import names as NM

from app import terms as TM  # noqa: E402
from app import dacviews as V
from app import headline as HL
from dac import meas, signals
from dac import pathcheck as PC
from dac import run as RUN
from dac import standing as S
from dac import text as T
from dac.capture import Characterisation, lowest_range, peak_dbv
from dac.model import WORDS, Capture, ClockFit, MeasInput, PathCheck, Reading, Result, Series, Standing, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from conftest import run_native_dir  # noqa: E402

FS = 48000                  # capture rate: quick, and its [AES17 5.2.5] departure is one more to show
RATE = 48000
T0 = 0.25                   # the capture starts this long after the play, clear of the filter's start transient
PPM = 12.0
ROOT = Path(__file__).resolve().parents[1]

# [design T19]: a reading's cell is a number with its unit, a "<" or ">" bound, or a dash with its reason; beside a
# figure, in one parenthesis, its volts and its standing
NUMBER = r"[−+]?\d+(?:\.\d+)?"
CELL = re.compile(rf"^(?:[<>] )?{NUMBER}(?P<unit>°| [^\s(]\S*(?: [^\s(]\S*)*?)(?: \((?P<extra>.+)\))?$")
BARE_FIGURE = re.compile(rf"^(?:[<>] )?{NUMBER}$")              # a figure with no unit: never in a cell
DASH = re.compile(r"^— \(.+\)$")
EXPONENT = re.compile(r"(?<!\w)\d+(?:\.\d+)?[eE][+−-]?\d+\b")     # a digest's hex is no exponent
HYPHEN_MINUS = re.compile(r"(?<![\w.])-(?=\d)")


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    """The resampler may build the compiled library: into a temp folder, never under the home folder."""
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


# ---------------------------------------------------------------------------------------------------------------------
# A generic result as app.dacanalyse lays it out
# ---------------------------------------------------------------------------------------------------------------------

VIEW_TITLES = {"response": "Frequency response", "levels": "Up the ladder", "thdn-level": "THD+N against level"}


def _generic(results, paths, *, headline, record=None, clock=None, l1=0.0, l2=2.0, route="Audio device",
             graph=True, **dac_extra):
    """The generic result's shape around Results and PathChecks, as app.dacanalyse assembles it."""
    views = {}
    for r in results:
        for s in r.series:
            v = views.setdefault(s.view, {"title": VIEW_TITLES.get(s.view, s.label),
                                          "x": {"label": "", "unit": s.x_unit, "log": s.log_x},
                                          "y": {"label": "", "unit": s.y_unit, "log": False}, "series": []})
            v["series"].append(s.to_json())
    level = {"confirmed": "ok", "not shown": "warn", "cannot tell": "warn", "failed": "bad"}
    chans = {"L": {}, "R": {}}
    for key in headline:
        for r in results:
            for x in r.readings:
                if x.key == key and x.channel in chans:
                    chans[x.channel][key] = x.value
    res = {"generic": "dac", "summary": results[0].summary if results else "",
           "checks": [{"level": level[p.word], "text": f"{p.name}: {p.word}"} for p in paths],
           "channels": chans,
           "dac": {"route": route, "device": {"id": "sim-sharp-filter", "name": "Simulated DAC, sharp filter"},
                   "format": "PCM 48 kHz 24-bit", "results": [r.to_json() for r in results],
                   "paths": [p.to_json() for p in paths], "record": dict(record or {}),
                   "clock": clock if clock is not None else {"ppm": PPM, "driftPpmPerS": 0.0, "sigmaNs": 0.41,
                                                             "leakageDbc": -131.0, "gate": {"ok": True, "note": ""}},
                   "sentence": PC.sentence(route), "headline": list(headline), "l1Dbfs": l1, "l2V": l2, **dac_extra}}
    if graph:
        res["graph"] = {"views": views}
    return res


def _part(name, sig, dac, seconds, *, fit=None):
    dac.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    left, right = capture(dac, FS, T0, int(seconds * FS), analyzer_noise_dbv=-116.0)
    rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)))
    cap = Capture(fs=FS, left=left, right=right, input_range=rng, overloaded=False, spec=sig.spec, digest=sig.digest,
                  meta={"mainsHz": 50.0})
    return RUN.analyse_part(name, sig, cap, fit=fit)


@pytest.fixture(scope="module")
def real():
    """aes17 procedures over parts of a simulated DAC with a little distortion and noise, analysed by
    dac.run.analyse_part (own clock fits for tones; a one-clock fit placed at the capture's start for digital zero,
    which has no line to time)."""
    signals.clear_cache()
    d = SimulatedDac(full_scale_v=2.0, ppm=PPM, a2=3e-5, a3=1e-5, noise_v=2e-6)
    parts = {}
    for name, lvl, f in (("t1", -1.0, 997.0), ("t20", -20.0, 997.0), ("t60", -60.0, 997.0),
                         ("f:997:-20", -20.0, 997.0), ("f:5000:-20", -20.0, 5000.0),
                         ("ladder:-20", -20.0, 997.0), ("ladder:-6", -6.0, 997.0), ("ladder:-1", -1.0, 997.0),
                         ("ladder:0", 0.0, 997.0)):
        parts[name] = _part(name, signals.make(spec("sine", RATE, level=lvl, freq=f)), d, 1.1)
    zero = signals.make(spec("zero", RATE))
    parts["zero"] = _part("zero", zero, d, 1.1, fit=ClockFit.of(FS, RATE, a0=T0, source="unity"))
    assert all(p.grid is not None for p in parts.values()), [n for n, p in parts.items() if p.grid is None]
    # the analyzer's own noise on every range at this capture rate, so standings are judged
    char = Characterisation(noise_dbv={f"{r}|{FS}": {"L": -116.0, "R": -116.0} for r in (0, 6, 12, 18, 24)})
    inp = MeasInput(parts=parts, settings={"dac": {"supply": "", "control": "No volume control"}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}},
                    analyzer=char.to_json(), l1_dbfs=0.0, l2_v=2.0)
    results = [meas.run(p, inp) for p in ("aes17.thdn", "aes17.dynamic_range", "aes17.idle_noise",
                                          "aes17.gain_matching", "aes17.max_levels", "aes17.response")]
    paths = [PC.level(2.0, maker_v=2.0), PC.continuity(list(parts.values()), None)]
    # the record in the shape app.dacanalyse._base_record writes it (the `analysed` fixture runs the analysis itself)
    record = {"readback": {"soleUse": True, "rate": RATE, "width": 24},
              "dither": {"setting": "Triangular", "byPart": {n: "tpdf" for n in parts}},
              "seed": {"setting": 1, "byPart": {n: 1 for n in parts}},
              "capture": {"nominalHz": FS, "confirmed": {"nominalHz": FS, "ratioToDac": 1 + PPM * 1e-6,
                                                         "offsetPpm": PPM, "words": "as the analysis words it"},
                          "label": "relative to the analyzer's clock, of unknown accuracy"},
              "power": {"supply": "", "mainsV": 230.0, "computer": "On battery", "mainsHz": 50.0},
              "answers": {"shownRate": "48 kHz", "shownFormat": "PCM", "volume": "", "fullScaleV": 2.0,
                          "shows": "filter: sharp"},
              "l2VByChannel": {"L": 2.0, "R": 2.0}, "warmupMin": 5.0}
    return _generic(results, paths, headline=["thdn", "dynamicRange", "idleNoise", "gainMatching", "l1Dbfs"],
                    record=record), results


@pytest.fixture(scope="module")
def analysed(tmp_path_factory):
    """The generic result app.dacanalyse.analyse writes for a short "dac" run (the analysis tests' own bench and Raw:
    a simulated DAC at +12.3 ppm captured through the simulated analyzer), so the views are read against the record
    the analysis really writes, not a shape this file made up."""
    import tests.test_dac_app_analyse as TA
    from app import dacanalyse as DA
    signals.clear_cache()
    b = TA.Bench(tmp_path_factory.mktemp("sink"), fs=96000, noise_v=1e-6)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(0.3))
    finally:
        b.close()
    res = DA.analyse(raw, TA.settings())
    return res, [Result.from_json(r) for r in res["dac"]["results"]]


def _record_of(rows):
    i = [row[0] for row in rows].index("Route")
    return {row[0]: row[1] for row in rows[i:]}


def _judged_harmonic(value, own, key="h2", ch="L"):
    return S.judged(Reading(key=key, label=f"Harmonic 2", value=value, unit="dBc", channel=ch), own)


@pytest.fixture(scope="module")
def hand():
    """Every standing, both bounds, dashes, intervals, levels with volts, and labels that claim too much."""
    rs = [
        # headline: THD+N named as AES17 on the left only; its right channel departs
        Reading(key="thdn", label="THD+N (AES17 6.3.1)", value=-104.32, unit="dB", channel="L", named="AES17",
                standing=Standing("verified", 14.0, -118.3, "14.0 dB clear of the analyzer's own, −118 dB: verified "
                                                             "by the three-times rule.")),
        Reading(key="thdn", label="THD+N (by the method of AES17 6.3.1)", value=-101.0, unit="dB", channel="R",
                named="by the method of AES17 6.3.1", departures=("AES17 4.2: the DAC's supply is not stated",),
                standing=Standing("limited by the analyzer", 5.0, -106.0, "Only 5 dB clear of the analyzer's own.")),
        # every standing of [design 11.2]
        _judged_harmonic(-110.0, -116.0),                                  # interval
        _judged_harmonic(-120.0, -118.0, key="h3"),                        # bound at the sum
        _judged_harmonic(-90.0, -125.0, key="h4"),                         # verified
        S.judged(Reading(key="dr", label="Dynamic range", value=111.0, unit="dB CCIR-RMS", channel="L",
                         named="by the method of AES17 6.4.1, with 0 dB SA-CD as reference"),
                 115.0, kind="noise", larger_is_better=True),            # limited by the analyzer, a ">" bound
        S.judged(Reading(key="dr", label="Dynamic range", value=100.0, unit="dB CCIR-RMS", channel="R",
                         named="by the method of AES17 6.4.1, with 0 dB SA-CD as reference"),
                 130.0, signal_db=104.0, kind="noise", larger_is_better=True),   # limited by the test signal
        Reading(key="idleWide", label="Idle noise, wide (AES17 6.4.2)", value=-98.4, unit="dBV", channel="L",
                named="", standing=Standing("not judged", None, None, "The analyzer's own figure is not known.")),
        Reading(key="idleWide", label="Idle noise, wide (AES17 6.4.2)", value=None, unit="dBV", channel="R",
                reason="the capture overloaded"),
        # levels: dBFS (volts from L2 at L1), dB SA-CD (volts from the output at 0 dB SA-CD), a peak (no volts)
        Reading(key="tone", label="Tone level", value=-20.0, unit="dBFS", channel="L"),
        Reading(key="tone", label="Tone level", value=-20.0, unit="dBFS", channel="R"),
        Reading(key="sacd", label="DSD tone level", value=-6.0, unit="dB SA-CD", channel=""),
        Reading(key="peak", label="True peak", value=0.69, unit="dB FS peak", channel=""),
        # small and large figures, degrees, a channel-less dash and a not-measured part
        Reading(key="tiny", label="Gain matching, left less right", value=-5.26e-7, unit="dB", channel=""),
        Reading(key="big", label="Rate read", value=5644800.0, unit="Hz", channel=""),
        Reading(key="pol", label="Polarity", value=180.0, unit="°", channel="L"),
        Reading(key="pol", label="Polarity", value=0.0, unit="°", channel="R"),
        Reading(key="x", label="Crosstalk", value=None, unit="dB", channel="", reason="not measured in this run"),
    ]
    series = [
        Series("resp:L", "Response", "response", [20.0, 1000.0, 20000.0], [-0.1, 0.0, -0.2], "Hz", "dB", "L",
               log_x=True),
        Series("resp:R", "Response", "response", [20.0, 1000.0, 20000.0], [-0.1, None, -0.3], "Hz", "dB", "R",
               log_x=True),
        Series("sent", "Signal as sent", "response", [20.0, 1000.0, 20000.0], [0.0, 0.0, 0.0], "Hz", "dB", "",
               log_x=True, role="as sent"),
        Series("own", "The analyzer's own", "response", [20.0, 20000.0], [-0.05, -0.05], "Hz", "dB", "L",
               log_x=True, role="analyzer"),
        Series("lim", "Limit", "response", [20.0, 20000.0], [-0.5, -0.5], "Hz", "dB", "", log_x=True, role="limit"),
        Series("ref", "Reference", "response", [20.0, 20000.0], [0.1, 0.1], "Hz", "dB", "", log_x=True,
               role="reference"),
        Series("lines", "Lines", "spectrum", [997.0, 1994.0, 2991.0], [-20.0, -120.0, -135.0], "Hz", "dBFS", "L",
               kind="stem"),
        Series("floor", "Floor", "spectrum", [0.0, 10000.0, 24000.0], [-150.0, -148.0, -146.0], "Hz", "dBFS", "L",
               kind="band"),
        Series("pts", "Steps", "spectrum", [1000.0, 2000.0], [-30.0, -40.0], "Hz", "dBFS", "R", kind="points"),
        Series("none", "Nothing read", "empty", [1.0, 2.0], [None, None], "s", "dB", "L"),
    ]
    res_a = Result("aes17.thdn", readings=rs[:10], series=series[:6],
                   checks=[PathCheck("k1", "cannot tell", "the analyzer's own is -116 dB, within 3 dB")],
                   record={"band": {"loHz": 20.0, "hiHz": 20000.0}, "detector": "RMS", "notch": "Q 3, second-order",
                           "guardHz": 12.0, "supply": "", "parts": {"t1": {"range": 6, "captureRate": 192000,
                                                                            "rate": 48000, "dither": "tpdf",
                                                                            "seed": 7, "digest": "sha256:abc"}}},
                   summary="THD+N −104 dB (L), −101 dB (R).")
    res_b = Result("lowlevel.x99_made_up", readings=rs[10:], series=series[6:])
    paths = [PathCheck("rate", "confirmed", "48000 Hz read as 48000 Hz"),
             PathCheck("level", "not shown", "no maker's figure, no earlier run"),
             PathCheck("continuity", "failed", "a slip of 3 frames at -12 s")]
    res = _generic([res_a, res_b], paths, headline=["thdn", "missingKey", "tone"],
                   record={"sacdV": 1.0, "l2VByChannel": {"L": 2.0, "R": 1.0}, "note": "kept"},
                   clock={}, route="Test files")
    return res, [res_a, res_b]


def _all_readings(results):
    return [r for res in results for r in res.readings]


def _reading_cells_ok(results, gres):
    levels = V._Levels(gres)
    for r in _all_readings(results):
        c = V.cell(r, levels)
        if r.is_dash:
            assert DASH.match(c), (r.key, c)
            assert r.reason in c
            continue
        m = CELL.match(c)
        assert m, (r.key, c)
        got = (m.group("unit") or "").strip()
        # a time in ns reads in the unit that reads best (0.0214 ns as 21.4 ps)
        assert got == r.unit or (r.unit == "ns" and got in ("ps", "µs")), (r.key, c, r.unit)
        if r.bound:
            assert c.startswith(r.bound + " "), (r.key, c)


def _texts_ok(rows):
    for row in rows:
        assert len(row) == 3 and all(isinstance(x, str) for x in row), row
        assert row[1], row                              # never an empty first cell: a figure, a word or a dash
        for x in row:
            assert not EXPONENT.search(x), row
            assert not HYPHEN_MINUS.search(x), row
            assert "passed" not in x.lower(), row


# ---------------------------------------------------------------------------------------------------------------------
# [design T19]: readable rows
# ---------------------------------------------------------------------------------------------------------------------

def test_t19_every_cell_of_both_results_is_readable(real, hand, analysed):
    for gres, results in (real, hand, analysed):
        _reading_cells_ok(results, gres)
        rows = V.readings_rows(gres)
        _texts_ok(rows)
        # the reading rows (not departures, checks or the record) are figures with their units, bounds or dashes in
        # both columns
        blocks = V.report_section(gres)
        for b in blocks:
            if b["title"].startswith("Path checks"):
                continue
            if b["title"] == V.NOT_ASKED_TITLE:
                # the procedures not asked for, named once: words, never a figure
                assert [r[0] for r in b["rows"]] == [V.NOT_ASKED_LABEL] and not BARE_FIGURE.match(b["rows"][0][1])
                continue
            for row in b["rows"]:
                if b["title"].startswith("The record"):
                    # the record's cells are words, or figures with their units: never a bare figure, never a bare
                    # dash
                    assert not BARE_FIGURE.match(row[1]) and row[1] != T.DASH, row
                    continue
                head = row[1].split(":")[0].split(" (")[0]
                if row[0] == V.DEPARTURE_LABEL or head in WORDS or head in {w for _, w in NM.LABELS.values()}:
                    continue                    # a check's row: its result in the page's words, then what was seen
                for x in row[1:]:
                    if x:
                        assert CELL.match(x) or DASH.match(x), (b["title"], row)
    # the check can fail: a figure without its unit is caught
    assert not CELL.match("128") and BARE_FIGURE.match("128") and CELL.match("128 dB")


def test_standings_are_printed_beside_their_figures(hand):
    gres, results = hand
    lv = V._Levels(gres)
    by = {(r.key, r.channel): V.cell(r, lv) for r in _all_readings(results)}
    assert by[("thdn", "L")] == "−104 dB (verified)"
    assert by[("thdn", "R")] == "−101 dB (limited by the analyzer)"
    lo, hi = S.interval(-110.0, -116.0)
    # the window's words: one unit, at the end; each end rounded outward, so the interval printed holds it
    assert by[("h2", "L")] == (f"−110 dBc (between {T.sig(lo, step=T.step_for('dBc'), toward=T.DOWN)} and "
                               f"{T.num(hi, 'dBc', toward=T.UP)})") == "−110 dBc (between −117 and −106 dBc)"
    assert lo == pytest.approx(-116.0, abs=0.1) and hi == pytest.approx(-106.5, abs=0.1)
    # no larger than the analyzer's own: a "<" bound at the sum of the two, never at the analyzer's alone
    # (rounded up, so the bound printed holds the sum)
    assert by[("h3", "L")] == f"< {T.num(S.interval(-120.0, -118.0)[1], 'dBc', toward=T.UP)} (a bound)" == "< −112 dBc (a bound)"
    assert by[("h4", "L")] == "−90 dBc (verified)"
    assert by[("dr", "L")] == "> 111 dB CCIR-RMS (limited by the analyzer)"
    assert by[("dr", "R")].startswith("100 dB CCIR-RMS (limited by the test signal")
    assert by[("idleWide", "L")] == "−98.4 dBV (not judged)"
    assert by[("idleWide", "R")] == "— (the capture overloaded)"
    # [design errata E20]: never finer than the unit's step (dac.text.STEPS)
    assert by[("tiny", "")] == "0.000 dB"
    assert by[("big", "")] == "5640000 Hz"
    assert by[("pol", "L")] == "180°"


def test_levels_in_dbfs_and_db_sacd_carry_volts_where_the_result_knows_them(hand, real):
    gres, results = hand
    lv = V._Levels(gres)
    by = {(r.key, r.channel): V.cell(r, lv) for r in _all_readings(results)}
    # L2 at L1 = 0 dBFS: 2 V on the left, 1 V on the right (l2VByChannel); −20 dBFS is a tenth of that
    assert by[("tone", "L")] == "−20 dBFS (200 mV)"
    assert by[("tone", "R")] == "−20 dBFS (100 mV)"
    assert by[("sacd", "")] == "−6 dB SA-CD (501 mV)"          # 1 V at 0 dB SA-CD
    assert by[("peak", "")] == "0.69 dB FS peak"                 # a peak is no RMS level: no volts claimed
    # L1 6 dB under full scale: full scale is 6 dB over L2
    g2 = dict(gres, dac=dict(gres["dac"], l1Dbfs=-6.0, record={}))
    assert V.cell(Reading("t", "T", -20.0, "dBFS"), V._Levels(g2)) == "−20 dBFS (399 mV)"
    # L1 only a bound (None): L2 sits at no known level, so no volts
    g3 = dict(gres, dac=dict(gres["dac"], l1Dbfs=None, record={}))
    assert V.cell(Reading("t", "T", -20.0, "dBFS"), V._Levels(g3)) == "−20 dBFS"
    # the DSD reference from the DSD-to-PCM offset when the output at 0 dB SA-CD is not given
    g4 = dict(gres, dac=dict(gres["dac"], record={"dsdOffsetDb": -6.0}))
    assert V.cell(Reading("s", "S", 0.0, "dB SA-CD"), V._Levels(g4)) == "0 dB SA-CD (1 V)"
    # the real result's L1 row carries L2 beside it
    rows = V.readings_rows(real[0])
    assert ["Maximum input level (L1)", "0 dBFS (2 V)", ""] in rows


def test_a_label_says_aes17_only_where_its_reading_is_named(real, hand):
    for gres, results in (real, hand):
        for r in _all_readings(results):
            lab = V.label(r)
            assert ("AES17" in lab) == ("AES17" in r.named), (r.label, r.named, lab)
            if not r.named.startswith("AES17"):
                assert "(AES17 " not in lab, lab
        named = {V.label(r) for r in _all_readings(results) if "AES17" in r.named}
        for row in V.readings_rows(gres):
            if row[0] != V.DEPARTURE_LABEL and "AES17" in row[0]:
                # a row of both channels as one figure says so after the reading's own label
                base = re.sub(r", (?:the \w+ of the two channels|both channels as one figure)$", "", row[0])
                assert base in named, row
    gres, _ = hand
    rows = V.readings_rows(gres)
    labels = [row[0] for row in rows]
    # one channel named, the other departed: the row claims only the method
    assert labels[0] == "THD+N (by the method of AES17 6.3.1)"
    assert "Idle noise, wide" in labels and not any("Idle noise, wide (" in x for x in labels)
    assert "Dynamic range (by the method of AES17 6.4.1, with 0 dB SA-CD as reference)" in labels
    # a claim written outside parentheses, or in square brackets, is caught as well
    method = "by the method of AES17 6.3.1"
    for text, named, want in (
            ("THD+N, AES17 6.3.1", method, "THD+N, by the method of AES17 6.3.1"),
            ("THD+N [AES17 6.3.1]", method, "THD+N [by the method of AES17 6.3.1]"),
            ("THD+N (AES17 6.3.1, CCIR-RMS)", method, "THD+N (by the method of AES17 6.3.1, CCIR-RMS)"),
            ("THD+N, by the method of AES17 6.3.1", method, "THD+N, by the method of AES17 6.3.1"),
            ("THD+N, AES17 6.3.1", "", "THD+N"),
            ("THD+N [AES17 6.3.1]", "", "THD+N"),
            ("THD+N (AES17 6.3.1, CCIR-RMS)", "", "THD+N (CCIR-RMS)"),
            ("THD+N (CCIR-RMS, AES17 6.3.1)", "", "THD+N (CCIR-RMS)"),
            ("Dynamic range (by the method of AES17 6.4.1, with 0 dB SA-CD as reference)", "",
             "Dynamic range (with 0 dB SA-CD as reference)"),
            ("THD+N, AES17 6.3.1", "AES17", "THD+N, AES17 6.3.1")):
        got = V.label(Reading("t", text, -100.0, "dB", named=named))
        assert got == want, (text, named, got)
        if named != "AES17":
            # [design 0, rule 3]: no plain claim survives anywhere in a label whose reading is not named AES17's
            assert not re.search(r"(?<!by the method of )AES17", got), got


def test_departures_follow_their_reading_as_rows_of_their_own(real, hand):
    gres, _ = hand
    rows = V.readings_rows(gres)
    assert rows[0][1:] == ["−104 dB (verified)", "−101 dB (limited by the analyzer)"]
    assert rows[1] == [V.DEPARTURE_LABEL, "AES17 4.2: the DAC's supply is not stated (right only)", ""]
    # the real result: the THD+N row (first headline) has its departures under it, the supply's among them
    rows = V.readings_rows(real[0])
    assert "THD+N" in rows[0][0]
    deps = []
    for row in rows[1:]:
        if row[0] != V.DEPARTURE_LABEL:
            break
        deps.append(row[1])
    assert any(d.startswith("AES17 4.2") for d in deps), deps
    thdn = real[1][0].reading("thdn", "L")
    assert set(thdn.departures) <= {re.sub(r" \((left|right) only\)$", "", d) for d in deps}


def test_headline_readings_come_first_in_order_then_procedures_checks_and_record(real, hand):
    gres, results = real
    rows = V.readings_rows(gres)
    firsts = [row[0] for row in rows if row[0] != V.DEPARTURE_LABEL]
    want = [V.label(results[0].reading("thdn", "L")), V.label(results[1].reading("dynamicRange", "L")),
            V.label(results[2].reading("idleNoise", "L")), V.label(results[3].reading("gainMatching")),
            V.label(results[4].reading("l1Dbfs", "L"))]
    assert firsts[:5] == want
    # gain matching has no channel: its figure fills L and leaves R empty
    gm = next(row for row in rows if row[0] == want[3])
    assert gm[1] and gm[2] == ""
    # a headline reading is not shown a second time under its procedure
    assert sum(1 for row in rows if row[0] == want[0]) == 1
    # each harmonic appears once, both channels on its row
    h2 = [row for row in rows if row[0] == "Harmonic 2"]
    assert len(h2) == 1 and h2[0][1] and h2[0][2]
    # path checks by their plain names, each its result in the page's words, then the record
    names = [row[0] for row in rows]
    # (named by what it does: changed on purpose)
    lvl = next(row for row in rows if row[0] == NM.FAMILIES["level"][0])
    assert lvl[1].split(":")[0].split(" (")[0] in {w for _, w in NM.LABELS.values()}
    i_rec = names.index("Route")
    assert names.index(NM.FAMILIES["level"][0]) < i_rec
    rec = {row[0]: row[1] for row in rows[i_rec:]}
    assert rec["Route"] == "Audio device"
    assert rec["Format"] == "PCM 48 kHz 24-bit"
    assert rec["Device"] == "Simulated DAC, sharp filter"
    assert rec["Sole use of the device"] == "held"
    assert rec["Dither and seed"] == "triangular (TPDF), seed 1"
    # the record holds the DAC against the capture (+12 ppm): the capture against the DAC is its reciprocal
    assert rec["Analyzer sample rate as confirmed"] == ("48000 Hz nominal, −12 ppm against the DAC's clock (relative to the "
                                                "analyzer's clock, of unknown accuracy)")
    assert rec["Mains frequency"] == "50 Hz"
    assert "t1: " in rec["Input ranges"] and "dBV" in rec["Input ranges"]
    assert rec["Digest of t1"].startswith("sha256:")
    assert rec["Clock offset, DAC against analyzer"] == "+12 ppm"
    assert rec["Clock drift"] == "0 ppm/s"
    assert rec["Timing scatter (sigma)"] == "410 ps"                # under 1 ns reads in ps
    assert rec["The DAC's supply"] == "not entered"
    assert rec["Mains voltage"] == "230 V"
    assert rec["The computer"] == "On battery"
    assert rec["Rate the DAC shows"] == "48 kHz"
    assert rec["Volume as set"] == "not entered"
    assert rec["Rated full-scale output"] == "2 V"
    assert rec["Band"] == "20 Hz to 20 kHz" and rec["Detector"] == "RMS" and rec["Guard round the tone"] == "±12 Hz"
    assert rec["Path"] == PC.sentence("Audio device")
    # an entry the views don't know is still shown, with the unit its name gives, not the unit's word as a name
    assert rec["Warmup"] == "5 min"
    assert rec["Read back from the system"] == "rate: 48000 Hz; width: 24 bits"
    # the hand-made result: test files hold no sole use; a clock with nothing in it is a dash with its reason
    hrows = V.readings_rows(hand[0])
    hrec = {row[0]: row[1] for row in hrows}
    assert hrec["Sole use of the device"] == "— (not known on this route)"
    assert hrec["Clock offset, DAC against analyzer"] == "— (no clock fit in this result)"
    assert hrec["Dither and seed"] == "triangular (TPDF), seed 7"
    assert hrec["Analyzer sample rate as confirmed"].startswith("192000 Hz (nominal")
    # a check by its plain name, its result in the page's words (a hand-made check records no reason: said so)
    assert hrec[NM.FAMILIES["continuity"][0]] == "failed: a slip of 3 frames at −12 s"     # (its name now: on purpose)
    assert hrec["k1"].startswith("reason not recorded: ")
    assert hrec["Note"] == "kept"


def _leaves(v, path=()):
    """Every word the record holds, with where it sits."""
    if isinstance(v, dict):
        for k, x in v.items():
            yield from _leaves(x, path + (str(k),))
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _leaves(x, path)
    elif isinstance(v, str) and v.strip():
        yield path, v


def test_the_record_rows_say_what_the_analysis_record_holds(analysed):
    """[design 11.1] against the record app.dacanalyse writes: each item's row carries the record's own value."""
    gres, _ = analysed
    rec = gres["dac"]["record"]
    rows = V.readings_rows(gres)
    i = [row[0] for row in rows].index("Route")
    rrows = rows[i:]
    got = {row[0]: row[1] for row in rrows}
    # the DAC's rate and word length, as written
    assert got["Rate"] == f"{rec['rate']} Hz" and got["Word length"] == f"{rec['bits']} bits"
    assert got["Transport"] == rec["transport"]
    assert got["Word length the system reports"] == f"{rec['pathBits']} bits"
    # dither and its seed: the setting the record holds ("Triangular", seed 1), every part alike
    assert rec["dither"]["setting"] == "Triangular" and set(rec["dither"]["byPart"].values()) == {"tpdf"}
    assert got["Dither and seed"] == f"triangular (TPDF), seed {rec['seed']['setting']}"
    # the capture rate as confirmed against the DAC's clock: the record's nominal rate and the reciprocal of its offset
    # (offsetPpm is the DAC against the capture [design 8.4])
    conf = rec["capture"]["confirmed"]
    assert conf is not None
    back = (1.0 / (1.0 + conf["offsetPpm"] * 1e-6) - 1.0) * 1e6
    assert got["Analyzer sample rate as confirmed"] == (f"{rec['capture']['nominalHz']} Hz nominal, "
                                                f"{T.num(back, 'ppm', signed=True)} against the DAC's "
                                                f"clock ({rec['capture']['label']})")
    assert abs(conf["offsetPpm"] - 12.3) < 0.05                    # the simulated DAC's offset, as a check of the row
    # each signal: description, digest against the signal as made, the four level figures
    assert len(rec["signals"]) == 7
    for n, e in rec["signals"].items():
        name = T.minus(n)
        # (its kind by its name since 0.17.1: "ratecheck" is "rate check")
        from app import dacviews as _DV
        assert got[f"Signal {name}"].startswith(T.minus(_DV._signal_words(e["description"], []))), n
        assert got[f"Digest of {name}"] == f"{e['digest']}, the signal as made", n
        lf = got[f"Level figures of {name}"]
        assert f"RMS {T.num(e['levelFigures']['rmsDbfs'], 'dBFS')}" in lf, lf
        assert f"true peak {T.num(e['levelFigures']['truePeakDb'], 'dB FS peak')}" in lf, lf
    # every part's input range, from the record's ranges (all seven, not only the procedures' parts)
    for n, e in rec["ranges"].items():
        assert f"{T.minus(n)}: {T.num(e['range'], 'dBV', signed=True)}" in got["Input ranges"], n
    assert "ranges tried" in got["Input ranges"]                    # a part that stepped through ranges says so
    # each spectrum's points and averages
    for n, e in rec["points"].items():
        p = got[f"Points of {T.minus(n)}"]
        assert p.startswith(f"{e['frames']} frames captured at {e['captureRate']} Hz"), p
        assert f"spectra of {e['periodFrames']} points" in p, p
    # the test level and what it is relative to; band, weighting, dB references
    for n, e in rec["testLevels"].items():
        assert f"{T.minus(n)}: {T.num(e['level'], e['unit'])}" in got["Test levels"], n
        assert f"relative to {e['reference']}" in got["Test levels"]
    assert got["Weighting"] == "THD+N: none; dynamic range: CCIR-RMS; idle noise: CCIR-RMS"
    assert f"dBc: {rec['analysis']['dbReferences']['dBc']}" in got["Reference of each dB figure"]
    assert got["Notch"] == rec["analysis"]["notch"]["words"]
    # the difference between ranges: none taken in this run, and the row says why
    assert rec["twoRanges"] == {}
    assert got["Difference between ranges"] == "— (no part was read on two ranges in this run)"
    # the playback chain and the DAC's settings
    assert got["System version"] == rec["playback"]["system"]
    assert got["The device's connection"] == rec["playback"]["transport"] == "usb"
    assert got["Sole use of the device"] == "held"
    assert got["The DAC's output"] == rec["dacSettings"]["output"] == "Unbalanced"
    assert got["The DAC's volume control"] == rec["dacSettings"]["control"]
    assert got["Mains frequency"] == T.num(rec["power"]["mainsHz"], "Hz")
    # the clock, the departures by clause, what was found and the record's notes
    assert got["Clock fitted on"] == T.minus(rec["clock"]["fromPart"])
    if rec["departures"]:
        for clause, texts in rec["departures"].items():
            assert got[f"Departures, {clause}"] == "; ".join(T.minus(t) for t in texts)
    else:
        assert got["Departures from the standard"] == "none in this result's readings"
    for n, e in rec["found"].items():
        assert any(row[0].startswith("Found: ") and row[1] == T.minus(e["words"]) for row in rrows), n
    assert rec["notes"]
    for nt in rec["notes"]:
        assert ["Note", T.minus(nt), ""] in rrows, nt
    # nothing the record holds is dropped: every word in it is somewhere in the rows (a signal's spec is the
    # description's source; the path checks' words are the path check rows; the capture's sentence is its figures,
    # which its row states, as asserted above)
    text = " | ".join(" ".join(row) for row in rows).lower()
    missing = [(p, w) for p, w in _leaves(rec) if T.minus(w).strip().lower() not in text
               and not (len(p) > 2 and p[0] == "signals" and p[2] == "spec")
               and p != ("capture", "confirmed", "words")
               # (since 0.17.1 a signal's kind and a sample format are said in words: "rate check", "24-bit integer")
               and not (p[0] == "signals" and p[-1] == "description" and V._signal_words(w, []).lower() in text)
               and not (p == ("readback", "physical") and re.fullmatch(r"(?:int|float)\d+", str(w)))
               # (since 0.25.0 a stored computer earthing is shown by its name: "Earthed" as "Mains, earth pin")
               and not (p == ("power", "computer") and TM.choice_label("dac", "computer", w).lower() in text)
               # a path check's own word: its row says it in the page's words (above)
               and not (p[0] == "paths" and w in WORDS)]
    assert not missing, missing


def test_an_entry_the_views_dont_know_is_flattened_with_its_units_not_dropped(analysed):
    gres, _ = analysed
    g = dict(gres, dac=dict(gres["dac"], record=dict(gres["dac"]["record"])))
    rec = g["dac"]["record"]
    rec["madeUp"] = {"deepEntry": {"word": "kept here", "levelDb": -3.0}, "count": 4}
    rec["holdMs"] = 250.0
    rec["dither"] = {"setting": "Triangular", "byPart": dict(rec["dither"]["byPart"], toggle="off")}
    rec["seed"] = {"setting": 1, "byPart": dict(rec["seed"]["byPart"], toggle=1)}
    got = _record_of(V.readings_rows(g))
    assert got["Made up"] == "deep entry (word: kept here; level: −3 dB); count: 4"
    assert got["Hold"] == "250 ms"
    # a part whose dither differs from the setting is named
    assert got["Dither and seed"] == "triangular (TPDF), seed 1; toggle: off"
    # the analysis without a clock fit: the capture rate is nominal, and the row says why
    rec["capture"] = {"nominalHz": 96000, "confirmed": None, "label": "x"}
    got = _record_of(V.readings_rows(g))
    assert got["Analyzer sample rate as confirmed"] == "96000 Hz (nominal; not confirmed: no clock fit in this result)"


def test_the_departures_row_never_says_none_while_a_reading_departs(real):
    gres, results = real
    g = dict(gres, dac=dict(gres["dac"], record=dict(gres["dac"]["record"], departures={})))
    got = _record_of(V.readings_rows(g))
    assert "Departures from the standard" not in got
    deps = {d for r in _all_readings(results) for d in r.departures if d.startswith("AES17 4.2")}
    assert deps and all(T.minus(d) in got["Departures, AES17 4.2"] for d in deps), got.get("Departures, AES17 4.2")


def test_a_key_read_per_channel_and_as_one_figure_gives_rows_told_apart(analysed):
    gres, results = analysed
    rows = V.readings_rows(gres)
    l1 = [row for row in rows if row[0].startswith("Maximum input level (L1) (")]
    assert len(l1) == 2 and len({row[0] for row in l1}) == 2, l1
    both = next(row for row in l1 if row[2] == "")
    assert both[0].endswith(", the lower of the two channels"), both
    per = next(row for row in l1 if row[2])
    assert per[1] and per[2]


def test_dsd_levels_carry_volts_from_the_dop_checks_offset(hand):
    """[design 9.2]: the output at 0 dB SA-CD is PCM full scale moved by the DSD-to-PCM offset the DoP check measured
    (0 dB SA-CD being a sine at half the full modulation [SA-CD Part 2 D.2])."""
    gres, _ = hand
    dop = PathCheck("dop", "confirmed", "decoded", {"fullScaleV": 2.0, "channels": {"L": {"offsetDb": -6.0},
                                                                                   "R": {"offsetDb": 0.0}}})
    g = dict(gres, dac=dict(gres["dac"], record={}, paths=[dop.to_json()]))
    lv = V._Levels(g)
    # independently: 2 V at -6 dB is 1.002 V at 0 dB SA-CD; -3 dB SA-CD from there is 0.7096 V; the right's 1.416 V
    assert 2.0 * 10 ** (-9 / 20) == pytest.approx(0.7096, abs=1e-4)
    assert V.cell(Reading("s", "S", -3.0, "dB SA-CD", channel="L"), lv) == "−3 dB SA-CD (710 mV)"
    assert V.cell(Reading("s", "S", -3.0, "dB SA-CD", channel="R"), lv) == "−3 dB SA-CD (1.42 V)"
    # without the check (and nothing else carrying the reference) no volts are claimed
    g2 = dict(gres, dac=dict(gres["dac"], record={}, paths=[]))
    assert V.cell(Reading("s", "S", -3.0, "dB SA-CD", channel="L"), V._Levels(g2)) == "−3 dB SA-CD"


def test_volts_beside_a_bound_are_the_same_bound(hand):
    gres, _ = hand
    lv = V._Levels(gres)                                # L1 0 dBFS, L2 2 V on the left: −120 dBFS is 2 µV
    assert V.cell(Reading("n", "Noise", -120.0, "dBFS", channel="L", bound="<"), lv) == "< −120 dBFS (< 2 µV)"
    assert V.cell(Reading("n", "Level", -1.0, "dBFS", channel="L", bound=">"), lv) == "> −1 dBFS (> 1.78 V)"


def test_an_axis_keeps_its_unit_when_the_units_letters_are_in_the_label(analysed):
    assert V._axis_words({"label": "Timing against the fit", "unit": "ns"}, []) == "Timing against the fit (ns)"
    assert V._axis_words({"label": "Gain stability", "unit": "s"}, []) == "Gain stability (s)"
    assert V._axis_words({"label": "Level (dB)", "unit": "dB"}, []) == "Level (dB)"
    assert V._axis_words({"label": "dB", "unit": "dB"}, []) == "dB"
    assert V._axis_words({"label": "", "unit": ""}, ["Hz", "Hz"]) == "Hz"
    pytest.importorskip("matplotlib")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    gres, _ = analysed
    fig = plt.figure()
    try:
        ax = fig.add_subplot(111)
        for view, meta in gres["graph"]["views"].items():
            ax.clear()
            V.draw(ax, gres, view, "light")
            for axis, label in (("x", ax.get_xlabel()), ("y", ax.get_ylabel())):
                unit = (meta.get(axis) or {}).get("unit")
                if unit:
                    assert label.endswith(f"({unit})") or label == unit, (view, axis, label)
    finally:
        plt.close(fig)


def test_the_analysed_result_runs_through_every_view_function(analysed):
    gres, results = analysed
    rows = V.readings_rows(gres)
    assert rows and [r for b in V.report_section(gres) for r in b["rows"]] == rows
    h = V.headline(gres)
    assert h["text"].endswith(".") and h["good"] == ""
    head = gres["dac"]["headline"][0]
    first = next(r for res in results for r in res.readings if r.key == head)
    assert h["text"].startswith(V.label(first).split(" (")[0]), (h["text"], V.label(first))
    out = V.csv_rows(gres)
    n = sum(len(r.readings) for r in results)
    i = out.index(["procedure", "key", "channel", "label", "value", "unit", "bound", "reason", "standing",
                   "interval low", "interval high", "named", "departures", "notes", "range low", "range high"])
    assert len(out[i + 1: i + 1 + n]) == n
    assert V.views(gres) == list(gres["graph"]["views"])


def test_headline_has_the_shape_app_headline_answers(real, hand):
    shape = set(HL.headline("thd", {"summary": "x"}))
    for gres, results in (real, hand):
        h = V.headline(gres)
        assert set(h) == shape and h["good"] == ""
        assert h["text"].endswith(".") and not HYPHEN_MINUS.search(h["text"]) and not EXPONENT.search(h["text"])
    h = V.headline(hand[0])["text"]
    # the first headline reading, both channels, and the most limited channel's standing sentence
    assert h.startswith("THD+N (by the method of AES17 6.3.1): −104 dB (verified) on the left, −101 dB (limited by "
                        "the analyzer) on the right.")
    assert "Only 5 dB clear of the analyzer's own." in h
    text = V.headline(real[0])["text"]
    cells = [V.cell(real[1][0].reading("thdn", c), V._Levels(real[0])) for c in "LR"]
    assert all(c in text for c in cells) or (cells[0] == cells[1] and f"{cells[0]} on both channels" in text), text
    assert any(T.minus(real[1][0].reading("thdn", c).standing.text) in text for c in "LR"), text
    # no headline reading: the summary; nothing at all: None
    assert V.headline({"summary": "Nothing read", "dac": {"headline": []}}) == {"text": "Nothing read.", "good": ""}
    assert V.headline({}) is None and V.headline(None) is None


def test_draw_makes_a_png_of_every_view_styled_by_role(real, hand):
    pytest.importorskip("matplotlib")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots as P
    for gres, _ in (real, hand):
        vs = V.views(gres)
        assert vs == list(gres["graph"]["views"])
        for theme in ("light", "dark", "bw"):
            for view in vs:
                fig = plt.figure(figsize=(6, 3), dpi=60)
                try:
                    ax = fig.add_subplot(111)
                    title = V.draw(ax, gres, view, theme)
                    assert title and title == ax.get_title(loc="left")
                    buf = io.BytesIO()
                    fig.savefig(buf, format="png")
                    assert buf.getvalue()[:8] == b"\x89PNG\r\n\x1a\n" and len(buf.getvalue()) > 1000
                finally:
                    plt.close(fig)
    assert "response" in V.views(real[0]) and "levels" in V.views(real[0])
    t = P.THEMES["light"]
    fig = plt.figure()
    try:
        ax = fig.add_subplot(111)
        assert V.draw(ax, hand[0], "response", "light") == "Frequency response"
        assert ax.get_xscale() == "log"
        assert ax.get_xlabel() == "Hz" and ax.get_ylabel() == "dB"
        lines = {ln.get_label(): ln for ln in ax.get_lines()}
        assert lines["Response (L)"].get_linestyle() == "-" and lines["Response (L)"].get_color() == t["L"]
        assert lines["Response (R)"].get_color() == t["R"]
        assert lines["Signal as sent"].get_linestyle() == "--" and lines["Signal as sent"].get_color() == t["muted"]
        assert lines["The analyzer's own (L)"].get_linestyle() == ":"
        assert lines["Limit"].get_color() == t["limit"]
        assert lines["Reference"].get_linestyle() == "-."
        ax.clear()
        assert V.draw(ax, hand[0], "spectrum", "light") == "Lines"
        assert ax.get_xscale() == "linear" and ax.get_ylabel() == "dBFS"
        ax.clear()
        V.draw(ax, hand[0], "empty", "light")
        assert any("Nothing to draw" in x.get_text() for x in ax.texts)
        with pytest.raises(ValueError):
            V.draw(ax, hand[0], "no-such-view", "light")
        ax.clear()
        V.draw(ax, real[0], "response", "light")
        assert ax.get_title(loc="left") == "Frequency response" and "dB" in ax.get_ylabel()
    finally:
        plt.close(fig)


def test_views_come_from_the_series_when_the_result_has_no_graph(hand):
    _, results = hand
    bare = _generic(results, [], headline=["thdn"], graph=False)
    assert V.views(bare) == ["response", "spectrum", "empty"]


def test_csv_rows_parse_as_csv_at_full_precision(real, hand):
    for gres, results in (real, hand):
        rows = V.csv_rows(gres)
        assert all(isinstance(x, str) for row in rows for x in row)
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        back = list(csv.reader(io.StringIO(buf.getvalue())))
        assert back == rows
        n = sum(len(r.readings) for r in results)
        head = rows.index(["procedure", "key", "channel", "label", "value", "unit", "bound", "reason", "standing",
                           "interval low", "interval high", "named", "departures", "notes", "range low",
                           "range high"])
        body = rows[head + 1: head + 1 + n]
        assert len(body) == n
        for row, r in zip(body, _all_readings(results)):
            assert row[1] == r.key and row[2] == r.channel
            if r.is_dash:
                assert row[4] == "" and row[7] == r.reason
            else:
                assert "e" not in row[4].lower() and float(row[4]) == r.value      # full precision, no exponent
        for view, meta in gres["graph"]["views"].items():
            for s in meta["series"]:
                i = rows.index(["series", s["label"], "view", view, "channel", s["channel"], "role", s["role"]])
                pts = rows[i + 2: i + 2 + len(s["x"])]
                for (x, y), xv, yv in zip(pts, s["x"], s["y"]):
                    assert float(x) == xv
                    assert (y == "") if yv is None else (float(y) == yv)
    tiny = next(row for row in V.csv_rows(hand[0]) if row[1:2] == ["tiny"])
    assert tiny[4] == "-0.000000526"


def test_report_section_has_the_blocks_report_lays_out(real, hand):
    pytest.importorskip("matplotlib")
    from app import report as RP
    for gres, results in (real, hand):
        blocks = V.report_section(gres)
        assert blocks and all(set(b) == {"title", "rows", "notes"} for b in blocks)
        assert all(isinstance(b["title"], str) and b["title"] for b in blocks)
        assert all(isinstance(n, str) and not HYPHEN_MINUS.search(n) for b in blocks for n in b["notes"])
        assert [r for b in blocks for r in b["rows"]] == V.readings_rows(gres)
        titles = [b["title"] for b in blocks]
        assert titles[0] == "Headline readings" and titles[-1] == "The record (11.1)"
        assert "Path checks (section 6)" in titles
        # the report's aligned tables lay any such rows out within the page (app.report._table_layout)
        width = RP.RIGHT - RP.LEFT
        for b in blocks:
            lay = RP._table_layout([b["title"], "L", "R"], b["rows"][:20], set(), width)
            assert min(lay["widths"]) > 0 and sum(lay["widths"]) <= width - 2 * RP.TABLE_GAP + 1e-9, (b["title"], lay)
    blocks = V.report_section(real[0])
    thdn = next(b for b in blocks if b["title"].startswith("THD+N"))
    # band, weighting, detector, notch and reference of the dB travel in the notes [design 11.1]
    assert any("band 20 Hz to" in n and "detector RMS" in n for n in thdn["notes"]), thdn["notes"]
    head = blocks[0]
    assert any("The analyzer's own" in n or "clear of the analyzer's own" in n for n in head["notes"]), head["notes"]
    paths = next(b for b in blocks if b["title"].startswith("Path checks"))
    assert paths["notes"] == [PC.sentence("Audio device")]
    made_up = next(b for b in V.report_section(hand[0]) if "made up" in b["title"].lower())
    assert made_up["title"] == "X99 made up"


def test_importing_the_views_stays_cheap():
    """matplotlib only when something is drawn."""
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    out = subprocess.run([sys.executable, "-c", "import sys, app.dacviews; print('matplotlib' in sys.modules)"],
                         capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"


def test_rule_2_a_dash_without_its_reason_still_reads_as_a_dash():
    """A reading that reached the views without its reason (a fault upstream) is never printed bare."""
    c = V.cell({"key": "x", "label": "X", "value": None, "unit": "dB", "reason": None})
    assert c == f"— ({V.NO_REASON})"
    c = V.cell({"key": "x", "label": "X", "value": float("nan"), "unit": "dB", "reason": "the gate closed"})
    assert c == "— (the gate closed)"


# ---------------------------------------------------------------------------------------------------------------------
# Full scale from the gain the device check measured [design 9.1]; the record's conditions and word lengths;
# the averages of [design F4/F5 5]
# ---------------------------------------------------------------------------------------------------------------------

FS_V = 2.0                          # the planted DAC's full-scale output, volts RMS
GAIN = 20 * math.log10(FS_V)        # dB(V/FS): the -20 dBFS tone's output scaled up 20 dB
COMPRESSION_DB = -0.5               # at L1, 6 dB under full scale, the planted DAC is 0.5 dB short of its gain


def _compressing(*, gain=True):
    """A device check's result whose L1 is -6 dBFS and whose output there falls 0.5 dB short of the gain."""
    l1 = -6.0
    l2 = FS_V * 10 ** ((l1 + COMPRESSION_DB) / 20)
    rs = [Reading("l1Dbfs", "Maximum input level (L1)", l1, "dBFS", channel=c) for c in "LR"]
    rs += [Reading("l2V", "Maximum output level (L2)", l2, "V", channel=c) for c in "LR"]
    if gain:
        rs += [Reading("gainDbVfs", "Gain", GAIN, "dB(V/FS)", channel=c) for c in "LR"]
    rs += [Reading("tone", "Tone level", -20.0, "dBFS", channel=c) for c in "LR"]
    res = Result("aes17.max_levels", readings=rs)
    return _generic([res], [], headline=["l1Dbfs", "l2V"] + (["gainDbVfs"] if gain else []), l1=l1, l2=l2,
                    record={"l1Dbfs": l1, "l2V": l2})


def test_full_scale_comes_from_the_gain_the_check_measured_and_says_so():
    g = _compressing()
    lv = V._Levels(g)
    assert lv.full_scale_v("L") == pytest.approx(FS_V, rel=1e-9) and lv.full_scale_v("") == pytest.approx(FS_V)
    assert lv.full_scale_from("") == V.FULL_SCALE_FROM_GAIN
    # -20 dBFS is a tenth of full scale: 200 mV, where L2 raised by L1 would give 0.5 dB less (189 mV)
    assert V.cell(Reading("tone", "Tone level", -20.0, "dBFS", channel="L"), lv) == "−20 dBFS (200 mV)"
    got = _record_of(V.readings_rows(g))
    assert got["Full scale (the volts beside each dBFS level)"] == f"2 V, {V.FULL_SCALE_FROM_GAIN}"
    assert got["Maximum input level (L1)"] == "−6 dBFS (1 V)"
    # no gain measured: L2 raised by L1, the 0.5 dB short, and the row says where it came from
    g2 = _compressing(gain=False)
    lv2 = V._Levels(g2)
    assert lv2.full_scale_v("L") == pytest.approx(FS_V * 10 ** (COMPRESSION_DB / 20), rel=1e-9)
    assert V.cell(Reading("tone", "Tone level", -20.0, "dBFS", channel="L"), lv2) == "−20 dBFS (189 mV)"
    got2 = _record_of(V.readings_rows(g2))
    assert got2["Full scale (the volts beside each dBFS level)"] == f"1.89 V, {V.FULL_SCALE_FROM_L2}"
    # a later run carries the check's gain in its record (app.dacanalyse): the same full scale
    g3 = dict(g2, dac=dict(g2["dac"], record={"l1Dbfs": -6.0, "l2V": g2["dac"]["l2V"],
                                              "gainDbVfsByChannel": {"L": GAIN, "R": GAIN - 6.0206}}))
    lv3 = V._Levels(g3)
    assert lv3.full_scale_v("L") == pytest.approx(FS_V) and lv3.full_scale_v("R") == pytest.approx(1.0, rel=1e-4)
    assert _record_of(V.readings_rows(g3))["Full scale (the volts beside each dBFS level)"] == \
        f"2 V (left 2 V, right 1 V), {V.FULL_SCALE_FROM_GAIN}"
    # nothing known: a dash with its reason
    g4 = dict(g2, dac=dict(g2["dac"], l1Dbfs=None, record={"l1Dbfs": None}))
    assert V._Levels(g4).full_scale_from("") is None
    assert _record_of(V.readings_rows(g4))["Full scale (the volts beside each dBFS level)"].startswith("— (not known")


def test_the_analysed_dac_check_takes_full_scale_from_its_own_gain(analysed):
    gres, _ = analysed
    rec = gres["dac"]["record"]
    assert set(rec["gainDbVfsByChannel"]) == {"L", "R"} and rec["gainDbVfs"] == rec["gainDbVfsByChannel"]["L"]
    lv = V._Levels(gres)
    assert lv.full_scale_from("L") == V.FULL_SCALE_FROM_GAIN
    assert lv.full_scale_v("L") == pytest.approx(10 ** (rec["gainDbVfsByChannel"]["L"] / 20), rel=1e-12)
    assert lv.full_scale_v("L") == pytest.approx(2.0, rel=0.01)          # the simulated DAC's 2 V full scale


def test_the_record_rows_print_the_conditions_and_the_input_word_length(analysed):
    from dac.meas import aes17 as A17
    gres, _ = analysed
    got = _record_of(V.readings_rows(gres))
    assert got["DUT input word length"] == f"— ({V.INPUT_BITS_UNKNOWN})"
    assert got["Emphasis"] == "No emphasis control"          # the analysis tests' settings state the conditions
    assert got["Room temperature"] == "23 °C"
    assert got["Warm-up"] == "5 min, as entered, not timed"
    # the words for where the length came from are aes17's own (input_word_length)
    assert A17.input_word_length({"inputBits": 16})[1] == V.INPUT_BITS_STATED
    assert A17.input_word_length({"bitsInUse": 20})[1] == V.INPUT_BITS_TOGGLE

    def rows(**rec):
        g = dict(gres, dac=dict(gres["dac"], record=dict(gres["dac"]["record"], **rec)))
        return _record_of(V.readings_rows(g))
    assert rows(inputBits=16)["DUT input word length"] == "16 bits (as stated)"
    assert rows(bitsInUse=20)["DUT input word length"] == "20 bits (as the 6.7.3 toggle found it)"
    assert rows(inputBits=16, bitsInUse=20)["DUT input word length"] == \
        "16 bits (as stated); the 6.7.3 toggle found 20 bits"
    r = rows(emphasis="Not stated", temperatureC=None)
    assert r["Emphasis"] == "not entered"
    assert r["Room temperature"] == "not entered"
    r = rows(emphasis="Off, as the maker recommends", temperatureC=23.0, warmUp={"statedMin": 30.0, "timed": False})
    assert r["Emphasis"] == "Off, as the maker recommends"
    assert r["Room temperature"] == "23 °C"
    assert r["Warm-up"] == "30 min, as entered, not timed"
    # [AES17 4.5]: 0 min reads as not stated, as the analysis takes it (aes17.condition_departures: WARMUP_NOT_STATED)
    from dac.meas import aes17 as _A17
    assert rows(warmUp={"statedMin": 0.0, "timed": False})["Warm-up"] == "not entered"
    assert _A17.WARMUP_NOT_STATED in _A17.condition_departures({"dac": {"warmupMin": 0.0}})
    assert _A17.WARMUP_NOT_STATED not in _A17.condition_departures({"dac": {"warmupMin": 30.0}})
    assert "not entered" in rows(warmUp={"statedMin": None, "timed": False})["Warm-up"]
    # none of them is shown twice, flattened under its key
    assert not {"Input bits", "Bits in use", "Temperature", "Warm up"} & set(got)


def test_each_part_s_points_row_prints_its_overlap_and_effective_averages(analysed):
    gres, _ = analysed
    rec = gres["dac"]["record"]
    got = _record_of(V.readings_rows(gres))
    seen = 0
    for n, e in rec["points"].items():
        row = got[f"Points of {T.minus(n)}"]
        if e.get("overlapPct") is None:
            continue
        assert (f"remainder at the default block: {e['remainderBlocks']} blocks of {e['remainderPoints']} points, "
                f"overlap "
                f"{T.num(e['overlapPct'], '%')}, {T.num(e['effectiveAverages'])} effective averages") in row, row
        assert "overlap 50 %" in row
        seen += 1
    assert seen >= 5
    # averages each its own capture read alike: no overlap, the effective count the count set
    g = dict(gres, dac=dict(gres["dac"], record=dict(rec, points={"t20": {"frames": 1000, "captureRate": 96000,
                                                                          "remainderBlocks": 4, "overlapPct": 0.0,
                                                                          "effectiveAverages": 4.0}})))
    assert "remainder at the default block: 4 blocks, overlap 0 %, 4 effective averages" in \
        _record_of(V.readings_rows(g))["Points of t20"]
    # a part read in one long block: one average, in the singular, and no overlap quoted for it
    one = {"procedure": "spectra.x16_pairs", "remainderBlocks": 1, "remainderPoints": 32768, "overlapPct": 50.0,
           "effectiveAverages": 1.0}
    assert V._averaging_words(one) == "1 block of 32768 points, 1 effective average"
    g = dict(gres, dac=dict(gres["dac"], record=dict(rec, points={"t20": {
        "frames": 1000, "remainderBlocks": 4, "overlapPct": 0.0, "effectiveAverages": 4.0, "ownBlocks": [one]}})))
    row = _record_of(V.readings_rows(g))["Points of t20"]
    assert "in longer blocks: 1 block of 32768 points, 1 effective average" in row and "averages" not in \
        row.split("in longer blocks:")[1], row


def test_the_help_explains_x12_s_readings_and_a_pair_product_on_an_image():
    import json as _json
    topics = _json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    t = topics["oob_peaks_readings"]
    assert t["title"] and len(t["paras"]) >= 3
    text = " ".join(t["paras"])
    # (each reading by what it is, never its key: changed on purpose in 0.17.1, the window names no key)
    for said in ("Line at each odd multiple", "Products:", "summed products"):
        assert said in text, said
    assert not any(k in text for k in ("peaksLine", "peaksProducts", "pairProducts"))
    # the lines named for what lies there (on a linear DAC, the tone's own images); the products the change between
    # the two copies, a "<" bound on a linear DAC and a dash without the lower copy; a pair product on an image a dash
    assert "images" in text and "3.01 dB lower" in text and "“<” bound" in text and "dash" in text
    assert "can’t be told apart from the filter’s image" in text and "left out" in text
    # [design 10.2 X12; design errata E14, E15] as dac.meas.spectra computes it: the lower copy scaled by the tone's
    # own ratio as read (a flat gain step cancels), and a DAC's ordinary distortion told apart from clipping by a
    # smooth third-order law
    assert "scaled by the two levels as sent" not in text
    assert "the tone’s own ratio between the copies as read" in text and "flat gain step cancels" in text
    assert "smooth third-order law" in text and "ordinary distortion" in text
    assert not re.search(r"\bpass(ed|es)\b", text, re.I) and "analyser" not in text.lower()
    assert not EXPONENT.search(text) and not HYPHEN_MINUS.search(text)


# ---------------------------------------------------------------------------------------------------------------------
# What every view prints: the polarity's word, the AES17 notes, the DSD stream's units, times, procedures not asked
# ---------------------------------------------------------------------------------------------------------------------

def _gate_result(results, **kw):
    return _generic(results, [], headline=kw.pop("headline", []), graph=False, **kw)


def test_polarity_prints_the_clauses_word_in_every_view():
    # [design errata E7]: [AES17 6.2.8] reports "non-inverting" or "inverting", so that word is the reading as printed
    # (table, report, CSV); the degrees stay the reading's value for code that reads them
    res = Result("aes17.polarity", readings=[
        Reading("polarityTwoTone", "Polarity by the two-tone signal", 0.0, "°", channel="L",
                named="by the method of AES17 6.2.8"),
        Reading("polarityTwoTone", "Polarity by the two-tone signal", 180.0, "°", channel="R",
                named="by the method of AES17 6.2.8")])
    g = _gate_result([res])
    row = next(r for r in V.readings_rows(g) if r[0].startswith("Polarity by the two-tone signal"))
    assert row[1:] == ["non-inverting", "inverting"], row
    assert not any("°" in c for c in row[1:])
    csv_rows = [r for r in V.csv_rows(g) if len(r) > 4 and r[1] == "polarityTwoTone"]
    assert [(r[2], r[4], r[5]) for r in csv_rows] == [("L", "non-inverting", ""), ("R", "inverting", "")]
    blocks = V.report_section(g)
    assert any(r[1:] == ["non-inverting", "inverting"] for b in blocks for r in b["rows"])
    # any other reading in degrees keeps its figure
    assert V.cell(Reading("phaseBetween:997", "Phase", 0.0, "°")) == "0°"


def test_the_full_scale_note_is_printed_once_in_the_notes_and_the_csv_never_as_a_departure():
    from dac.meas import aes17 as A
    rs = [Result("aes17.thdn", readings=[Reading("thdn", "THD+N", -100.0, "dB", channel="L")],
                 record={"aes17Notes": list(A.AES17_NOTES)}),
          Result("aes17more.diff_freq", readings=[Reading("diffFreq", "Difference", -110.0, "dB", channel="L")],
                 record={"aes17Notes": list(A.AES17_NOTES)})]
    g = _gate_result(rs)
    full = A.AES17_NOTES[0]
    assert "2^(n−1)" in full and "3.12.1" in full and "0.0003 dB" in full
    notes = [n for b in V.report_section(g) for n in b["notes"]]
    assert notes.count(full) == 1, notes                         # once for the whole result, not once a procedure
    rec = next(b for b in V.report_section(g) if b["title"].startswith("The record"))
    assert full in rec["notes"]
    csv_text = [c for row in V.csv_rows(g) for c in row]
    assert csv_text.count(full) == 1
    assert not any(full in r for row in V.readings_rows(g) for r in row)          # not a departure row
    # a result with no AES17 procedure says nothing of it
    assert V.aes17_notes(_gate_result([Result("spectra.x1_spectra", readings=[])])) == []


def test_the_dsd_streams_record_entries_read_with_their_own_units_and_names():
    # a density is dB SA-CD per hertz, not hertz; the two peak modulation figures are told apart [SA-CD Part 2 D.3.1];
    # the arithmetic's residue under -250 dB SA-CD is nothing, as dac.dsd.figures calls it; a band's level has its unit
    from dac.dsd import figures as DF
    assert V.DUST_DB_SACD == DF.DUST_DB_SACD
    figs = {"hf40to100DbSacd": -321.4, "peakModulation": 0.643, "peakModulationDbSacd": 2.18,
            "bandsDb": {"20-50k": -326.2, "50-100k": -20.9},
            "halfRateLine": {"seen": False, "underDb": -19.2, "floorDbSacdHz": -53.1, "hz": 1400000.0}}
    w = V._flat(figs)
    assert "floor: −53.1 dB SA-CD/Hz" in w and "floor db sacd" not in w and "−53.1 Hz" not in w, w
    assert "peak modulation, share of full modulation: 0.643" in w
    assert "peak modulation as a sine's peak level: 2.18 dB SA-CD" in w
    assert "hf40to100: nothing (under −250 dB SA-CD: the arithmetic's own residue)" in w, w
    assert "20-50k: nothing (under −250 dB SA-CD" in w and "50-100k: −20.9 dB SA-CD" in w, w
    assert "frequency: 1400000 Hz" in w
    assert "−321" not in w and "−326" not in w
    # a line's level and its bound when none is seen are dB SA-CD (dac.dsd.figures._line_window), and the bound
    # under the arithmetic's residue is nothing
    w = V._flat({"halfRateLine": {"seen": True, "hz": 1411200.0, "db": -15.5, "underDb": None},
                 "quarterRateLine": {"seen": False, "hz": None, "db": None, "underDb": -260.0}})
    assert "level: −15.5 dB SA-CD" in w and "under: nothing (under −250 dB SA-CD" in w, w
    assert "−260" not in w and "under: −19.2 dB SA-CD" in V._flat(figs), V._flat(figs)


def test_times_under_a_nanosecond_read_in_picoseconds():
    # readable figures [design 11]: a time reads in the unit that reads best
    assert V._time_words(0.000356) == "0.356 ps"
    assert V._time_words(0.41) == "410 ps"
    assert V._time_words(2.5) == "2.5 ns"
    assert V._time_words(7940.0) == "7.94 µs"
    assert V._flat({"sigmaNs": 0.000356}) == "sigma: 0.356 ps"
    # the readings' own cells too (table, report, headline): the scatter about the fit and a jitter skirt's bound
    sigma = Reading("clockSigma", "Timing scatter about the fit", 0.0214, "ns", channel="L")
    skirt = Reading("skirtJitter:20k", "Skirt on 20 kHz as jitter, RMS", 0.00816, "ns", channel="L", bound="<")
    assert V.cell(sigma) == "21.4 ps", V.cell(sigma)
    assert V.cell(skirt) == "< 8.16 ps", V.cell(skirt)
    assert V.cell(Reading("t", "T", 2.5, "ns")) == "2.5 ns"
    # the spreadsheet keeps the figure in ns at full precision
    assert V._csv_num(0.00816) == "0.00816"


def test_a_procedure_not_asked_for_is_listed_once_with_the_others():
    # a default out-of-band run would print 42 dashes "not measured in this run", one for each reading of each
    # procedure it did not play; such a procedure is named once in a group, and its dashes stay in the CSV
    from dac.model import NOT_MEASURED, dash
    played = Result("aes17more.oob_noise", readings=[Reading("oobNoise", "Out-of-band noise", -90.0, "dB",
                                                             channel="L")])
    unasked = [Result("aes17more.images", readings=[dash("images", "Images", "dB", NOT_MEASURED, channel=c)
                                                    for c in "LR"]),
               Result("spectra.x9_wide", readings=[dash(f"wide:{k}", "Wide", "dB", NOT_MEASURED) for k in range(5)])]
    partly = Result("aes17.polarity", readings=[
        dash("polarityBurst", "Polarity by the burst", "°", NOT_MEASURED, channel="L"),
        Reading("polarityTwoTone", "Polarity by the two-tone signal", 0.0, "°", channel="L")])
    g = _gate_result([played] + unasked + [partly])
    rows = V.readings_rows(g)
    assert sum(1 for r in rows for c in r if NOT_MEASURED in c) == 1, rows    # the partly played one keeps its dash
    group = [b for b in V.report_section(g) if b["title"] == V.NOT_ASKED_TITLE]
    assert len(group) == 1 and group[0]["rows"] == [[V.NOT_ASKED_LABEL, "Images (clause 6.6.7); X9 wide", ""]], group
    assert sum(1 for r in V.csv_rows(g) if NOT_MEASURED in r) == 8               # every dash, reading by reading
