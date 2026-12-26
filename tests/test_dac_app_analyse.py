"""Analysis of digital runs [design 8, 11.1 to 11.3, 12.4, 6.4; design T18, T19]: app.dacanalyse.

Raws are built as app.dacsource lays them out, from parts a dac.run.Runner captured through qa403.analyzer.QA403 over
a FakeAnalyzer whose source is a SimulatedDac played by a SimulatedSink (demo construction; the analyzer's outputs play
nothing). The test's own small helper writes the Raw (app.dacsource is not imported, so a fault there can't hide one
here).

Where the expected numbers come from: the simulated DAC's presets (its 12.3 ppm offset, 2 V at full scale, the levels
planted); the clock gate's thresholds and leakage of [design 8.4] (20 log10(2 pi f sigma), the RMS jitter-to-noise
relation of [Dunn AN-5 p. 23, eq. 9]); and for [design T18] the program's own analogue reading of the same recording."""
import dataclasses
import json
import math
import re
import sys
import types

import numpy as np
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import engine as E
from app import settings as ST
from dac import meas as MEAS
from dac import model as M
from dac import run as RUN
from dac import signals as SG
from dac.capture import Characterisation
from dac.clock import blocks as B
from dac.model import spec
from dac.sim.dac import SimulatedDac
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from qa403 import signals as QS
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from conftest import run_native_dir  # noqa: E402

RATE = 48000
DEV = "sim-test-dac"
PPM = 12.3                       # the simulated DAC's offset: no drift and no wander, so its offset is this throughout
PPM_TOL = 0.01                   # the offset read against the DAC's own, ppm ([design T3]'s tolerance)
T18_TOL_DB = 0.1                 # [design T18]: level and THD+N against the program's own analogue reading


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    """The compiled library, if built at all, goes to a temporary folder of this module's own."""
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    mp.delenv(N.ENV_SWITCH, raising=False)
    N.reset()
    yield
    mp.undo()
    N.reset()


# ---------------------------------------------------------------------------------------------------------------------
# A bench and a Raw as app.dacsource lays it out
# ---------------------------------------------------------------------------------------------------------------------

class Bench:
    def __init__(self, root, *, fs, ppm=PPM, wander_ppm=0.0, wander_hz=0.05, noise_v=2e-6, a3=0.0, rate=RATE):
        self.fake = FakeAnalyzer(seed=5)
        self.qa = QA403(self.fake, sample_rate=fs, settle_s=0.1, relock_s=0.0, capture_384=False)
        self.qa.connect()
        record = self.qa.record

        def noted(n, *a, **k):
            self.fake.record_t0 = float(self.fake.source_time_s) + QS.lead_frames(fs) / fs
            return record(n, *a, **k)
        self.qa.record = noted
        self.dac = SimulatedDac(name="Test DAC", ppm=ppm, drift_ppm_per_s=0.0, wander_ppm=wander_ppm,
                                wander_hz=wander_hz, noise_v=noise_v, full_scale_v=2.0, a3=a3, seed=3)
        self.device = Device(id=DEV, name="Test DAC", transport="usb", channels=2, rates=(44100, 48000, 96000),
                             formats=("int24",), volume=False, mute=False)
        self.sink = SimulatedSink([(self.device, self.dac)], root, guard=False,
                                  now=lambda: float(self.fake.source_time_s))
        self.sink.on_open = lambda d, x: setattr(self.fake, "source", x)
        self.stream = self.sink.open(OpenRequest(DEV, rate, 24))

    def close(self):
        self.stream.close()
        assert self.fake.voiced_with_source == 0          # the analyzer's outputs played nothing


def _meta_of(cap):
    m = cap.to_json()["meta"]
    m.pop("analysis", None)
    m.pop("twoRanges", None)
    return m


def make_raw(bench, meas, plans, *, route="Audio device", characterisation=None, l1=None, l2=None, mains=60.0):
    """Capture each plan with a Runner and lay the Raw out as app.dacsource does."""
    runner = RUN.Runner(bench.qa, bench.stream, mains_hz=mains,
                        characterisation=Characterisation.from_json(characterisation) if characterisation else None)
    arrays, parts = {}, []
    for plan in plans:
        p = runner.part(plan)
        entry = {"name": plan.name, "spec": plan.spec.to_json(), "digest": p.capture.digest,
                 "range": int(p.capture.input_range), "overloaded": bool(p.capture.overloaded),
                 "up": p.up is not None, "again": p.again is not None,
                 "sinceChangeS": p.capture.meta.get("sinceChangeS"), "meta": _meta_of(p.capture)}
        arrays[f"{plan.name}:L"] = p.capture.left.astype(np.float32)
        arrays[f"{plan.name}:R"] = p.capture.right.astype(np.float32)
        for which, q in (("up", p.up), ("again", p.again)):
            if q is not None:
                arrays[f"{plan.name}@{which}:L"] = q.capture.left.astype(np.float32)
                arrays[f"{plan.name}@{which}:R"] = q.capture.right.astype(np.float32)
                entry[f"{which}Meta"] = _meta_of(q.capture)
        parts.append(entry)
    first = arrays[f"{plans[0].name}:L"]
    k = len(first) // 4096
    arrays["L"] = first[:k * 4096].reshape(k, 4096)
    arrays["R"] = arrays[f"{plans[0].name}:R"][:k * 4096].reshape(k, 4096)
    rb = bench.stream.readback()
    meta = {"source": "dac", "route": route, "device": bench.device.to_json(), "readback": rb.to_json(),
            "status": bench.stream.status().to_json(), "format": "PCM 48 kHz 24-bit", "parts": parts,
            "l1Dbfs": l1, "l2V": l2, "characterisation": characterisation}
    return E.Raw(meas, int(bench.qa.sample_rate), arrays, meta)


def settings(**dac):
    s = ST.defaults()
    s["noise"]["mains"] = 60
    s["dac"] = {"source": "Audio device", "device": DEV, "format": "PCM", "rate": RATE, "bits": 24,
                "dither": "Triangular", "seed": 1, "level": -1.0, "bandEdge": 20000.0, "capture": 192000,
                "acquisitionS": 1.0, "checks": "Rate, level and continuity", "fullScaleV": 0.0, "output": "Unbalanced",
                "control": "No volume control", "shows": "filter: sharp", "shownRate": "48 kHz",
                "shownFormat": "PCM", "volume": "fixed", "supply": "its own mains supply", "mainsV": 230.0,
                "computer": "Earthed", "warmupMin": 5.0, "notchQ": 3.0, "gateExcessNs": 100.0,
                "temperatureC": 23.0, "emphasis": "No emphasis control",
                "gateMarginDb": 10.0, **dac}
    return s


def _sine(level, channels="LR", freq=997.0):
    return spec("sine", RATE, bits=24, freq=freq, level=level, channels=channels)


def _dac_plans(read_s):
    ps = [RUN.Plan("left", _sine(-30.0, "L"), read_s, "one"), RUN.Plan("right", _sine(-30.0, "R"), read_s, "one"),
          RUN.Plan("ratecheck", spec("ratecheck", RATE, bits=24, level=-6.0), read_s, "one"),
          RUN.Plan("t20", _sine(-20.0), read_s, "one")]
    # a shorter ladder than the dac plan's -20, -10, -6, -3, -1, 0 (the file's time): a clean DAC's L1 is full scale
    # either way
    ps += [RUN.Plan(f"ladder:{d}", _sine(float(d)), read_s, "one") for d in (-20, -3, 0)]
    # the dac plan's zero is left out for the file's time: the rate-check tone, too weak to time at 96 kHz capture,
    # is taken again between pilots by the runner [design 8.5], so a pilot capture (signalSpan, pilotFit as JSON) is
    # rebuilt all the same
    return ps


@pytest.fixture(scope="module")
def dac_raw(tmp_path_factory):
    b = Bench(tmp_path_factory.mktemp("dac"), fs=96000)
    try:
        raw = make_raw(b, "dac", _dac_plans(0.5))
        truth_ppm = float(b.dac.ppm_at(b.fake.record_t0))
    finally:
        b.close()
    return raw, truth_ppm


@pytest.fixture(scope="module")
def thd_raw(tmp_path_factory):
    b = Bench(tmp_path_factory.mktemp("thd"), fs=192000, noise_v=1e-6)
    try:
        raw = make_raw(b, "thd", [RUN.Plan("t1", _sine(-1.0), 1.0, "two")])
    finally:
        b.close()
    return raw


def _clean_char(raw):
    """The analyzer's own figures, far under the DAC's (dac.capture.Characterisation [design 7.6], as the app holds
    it)."""
    e = raw.meta["parts"][0]
    # its loopback harmonics too, every one in the band (beyond the tenth as well): its noise alone earns THD+N no
    # margin [AES17 5.2.11, Table 2]
    rows = {c: {str(h): -160.0 for h in range(2, 41)} for c in ("L", "R")}
    return Characterisation(noise_dbv={f"{e['range']}|{raw.fs}": {"L": -150.0, "R": -150.0}},
                            harmonics={f"{e['range']}|0": rows, f"{e['range']}|200": rows}).to_json()


# ---------------------------------------------------------------------------------------------------------------------
# [design T19]: every reading readable
# ---------------------------------------------------------------------------------------------------------------------

_NUM = r"−?\d+(\.\d+)?"


def _readable(res):
    for rj in res["dac"]["results"]:
        for d in rj["readings"]:
            r = M.Reading.from_json(d)
            w = r.words()
            assert not re.search(r"\d[eE][+-]?\d", w), w          # no exponent notation ("noise-limited" is words)
            if r.is_dash:
                assert r.reason and w.startswith("— ("), (rj["procedure"], d)
            elif r.bound:
                assert re.match(rf"^[<>] {_NUM}", w), w
            else:
                assert re.match(rf"^{_NUM}", w), w
            assert "passed" not in w.lower()


def _shape(res):
    json.dumps(res, allow_nan=False)                     # the result travels as JSON
    assert res["generic"] == "dac" and isinstance(res["summary"], str) and res["summary"]
    assert set(res["channels"]) == {"L", "R"}
    for c in res["checks"]:
        assert c["level"] in ("ok", "warn", "bad") and c["text"]
    for v in res["graph"]["views"].values():
        assert v["title"] and "x" in v and "y" in v and isinstance(v["series"], list)
    for k in ("route", "device", "format", "results", "paths", "record", "clock", "sentence", "headline", "l1Dbfs",
              "l2V"):
        assert k in res["dac"], k


# ---------------------------------------------------------------------------------------------------------------------
# The device check: path words, L1 and L2, the clock
# ---------------------------------------------------------------------------------------------------------------------

def test_dac_raw_gives_path_words_levels_and_the_clock_offset(dac_raw):
    raw, truth = dac_raw
    DA.clear_cache()
    res = DA.analyse(raw, settings())
    _shape(res)
    _readable(res)
    names = {p["name"] for p in res["dac"]["paths"]}
    assert {"rate", "level", "continuity", "channels"} <= names, names
    for p in res["dac"]["paths"]:
        assert p["word"] in M.WORDS
    # the checks carry the words' levels: confirmed ok, not shown and cannot tell warn, failed bad
    levels = {"confirmed": "ok", "not shown": "warn", "cannot tell": "warn", "failed": "bad"}
    texts = {c["text"]: c["level"] for c in res["checks"]}
    for p in res["dac"]["paths"]:
        name = p["name"][:1].upper() + p["name"][1:]
        hit = [lv for t, lv in texts.items() if t.startswith(f"{name} {p['word']}: ")]
        assert hit and hit[0] == levels[p["word"]], p
    # rate and continuity are confirmed on a clean simulated path; nothing failed
    by = {p["name"]: p["word"] for p in res["dac"]["paths"]}
    assert by["rate"] == "confirmed" and by["continuity"] == "confirmed", by
    assert "failed" not in by.values()
    assert res["dac"]["record"]["paths"] == by
    # every part with a tone and a grid was checked block by block, and Part.blocks holds that report (path.continuity
    # and the procedures read it there)
    checked = 0
    for part, rep, _ in DA._CACHE.values():
        if part.grid is not None and DA._strong_tone(part) is not None:
            assert rep is not None and part.blocks == dict(rep.to_json(), channel=part.blocks["channel"]), part.name
            assert part.blocks["channel"] in part.spec.channels
            checked += 1
    assert checked >= 5, checked
    # L1 (a clean DAC reaches neither limit: full scale) and L2 (the 2 V the simulated DAC gives at full scale)
    # [design 9.1; AES17 6.2.1, 6.2.6]
    assert res["dac"]["l1Dbfs"] == pytest.approx(0.0, abs=0.01)
    assert res["dac"]["l2V"] == pytest.approx(2.0, rel=0.01)
    assert res["channels"]["L"]["l1Dbfs"] is not None and res["dac"]["headline"][0] == "l1Dbfs"
    # the clock offset, from the strongest tone, against the simulated DAC's own [design 8.1, 8.4]
    clk = res["dac"]["clock"]
    assert clk["ppm"] == pytest.approx(truth, abs=PPM_TOL) and truth == pytest.approx(PPM, abs=1e-9)
    assert clk["sigmaNs"] is not None and clk["gate"]["ok"] and clk["label"]
    assert res["dac"]["sentence"] == "Path checked for rate, word length, level and continuity."
    # [design 6.4]'s sentence, then what this run's own checks found, so "word length" is not claimed where none was
    # checked
    assert res["dac"]["sentence"] in res["summary"] and res["summary"].endswith(res["dac"]["pathsWords"])
    pw = res["dac"]["pathsWords"]
    # (changed on purpose in 0.11.0: each check by the name and the word the page gives it, "inconclusive: No dropouts")
    from dac import names as NM
    said = {"cannot tell": "inconclusive", "not shown": "not checked"}
    for name, word in by.items():
        assert re.search(rf"{said.get(word, word)}: [^;]*{re.escape(NM.family(name)[1])}", pw), (name, word, pw)
    assert "clock" in res["graph"]["views"]
    # x18_clock is named for the device check [design 10.2 X18]
    assert "lowlevel.x18_clock" in [r["procedure"] for r in res["dac"]["results"]]
    rc = next(e for e in raw.meta["parts"] if e["name"] == "ratecheck")
    assert rc["meta"].get("pilotFit") and rc["meta"].get("signalSpan")
    assert res["dac"]["record"]["points"]["ratecheck"]["periods"]


def test_the_record_holds_every_item_of_11_1(dac_raw):
    raw, _ = dac_raw
    res = DA.analyse(raw, settings())
    rec = res["dac"]["record"]
    for k in DA.RECORD_ITEMS:
        assert k in rec, k
    assert rec["route"] == "Audio device" and rec["device"]["name"] == "Test DAC"
    assert rec["rate"] == RATE and rec["bits"] == 24 and rec["dsdRate"] is None
    sig = rec["signals"]["t20"]
    assert sig["digestOk"] and sig["digest"].startswith("sha256:") and "997 Hz" in sig["description"]
    assert set(sig["levelFigures"]) == {"peakFormulaDb", "largestSampleDb", "truePeakDb", "rmsDbfs"}
    assert rec["testLevels"]["t20"]["level"] == -20.0 and rec["testLevels"]["t20"]["reference"]
    a = rec["analysis"]
    assert a["band"] == {"loHz": 20.0, "hiHz": 20000.0} and a["detector"] == "RMS"
    assert a["notch"]["q"] == 3.0 and a["notch"]["shape"] == "second-order" and a["guardHz"] == 12.0
    assert rec["capture"]["nominalHz"] == 96000
    assert rec["capture"]["confirmed"]["offsetPpm"] == pytest.approx(PPM, abs=PPM_TOL)
    assert rec["ranges"]["t20"]["range"] in (0, 6, 12, 18, 24, 30, 36, 42)
    assert rec["points"]["ladder:0"]["frames"] > 0 and rec["points"]["ladder:0"]["captureRate"] == 96000
    assert set(rec["paths"]) >= {"rate", "level", "continuity"}
    assert rec["answers"] == {"shownRate": "48 kHz", "shownFormat": "PCM", "volume": "fixed", "fullScaleV": None,
                              "shows": "filter: sharp"}   # (0.25.0's three only where the run's settings hold them: these do not)
    pb = rec["playback"]
    assert pb["system"] and pb["device"] == "Test DAC" and pb["transport"] == "usb" and pb["soleUse"] is True
    assert rec["dacSettings"]["shows"] == "filter: sharp" and rec["dacSettings"]["control"] == "No volume control"
    assert rec["power"]["supply"] == "its own mains supply" and rec["power"]["mainsV"] == 230.0
    assert rec["power"]["computer"] == "Earthed"
    assert rec["clock"]["ppm"] == pytest.approx(PPM, abs=PPM_TOL)
    assert rec["readback"]["width"] == 24 and rec["pathBits"] == 24 and rec["status"]["underruns"] == 0
    assert rec["l1Dbfs"] == pytest.approx(0.0, abs=0.01) and rec["l2VByChannel"]
    assert rec["dither"]["byPart"]["t20"] == "tpdf" and rec["seed"]["byPart"]["t20"] == 1
    # the file route names its player and says less in its sentence [design 6.4, 4.3]
    raw_f = E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "route": "Test files"})
    rf = DA.analyse(raw_f, settings(player="a generic player"))
    assert rf["dac"]["record"]["playback"]["player"] == "a generic player"
    assert rf["dac"]["sentence"] == "Path checked for rate and word length only."


def test_a_digest_that_does_not_match_is_said(dac_raw):
    raw, _ = dac_raw
    meta = dict(raw.meta)
    meta["parts"] = [dict(p) for p in raw.meta["parts"]]
    meta["parts"][3]["digest"] = "sha256:" + "0" * 64
    res = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, meta), settings())
    bad = [c for c in res["checks"] if c["level"] == "bad" and "digest" in c["text"]]
    assert bad and "t20" in bad[0]["text"]
    assert res["dac"]["record"]["signals"]["t20"]["digestOk"] is False


def test_an_earlier_l2_reaches_path_level(dac_raw):
    raw, _ = dac_raw
    raw_e = E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "l1Dbfs": 0.0, "l2V": 1.5})
    res = DA.analyse(raw_e, settings())
    by = {p["name"]: p for p in res["dac"]["paths"]}
    # 2 V now against 1.5 V before: the level moved (a planted change of 2.5 dB is far past 0.05 dB) [design 6.2]
    assert by["level"]["word"] == "failed", by["level"]
    assert res["dac"]["record"]["dacLevels"]["l2V"] == 1.5


# ---------------------------------------------------------------------------------------------------------------------
# A DAC-capable measurement: naming [design 0, rule 3], standing, a procedure not built
# ---------------------------------------------------------------------------------------------------------------------

def test_thd_named_aes17_only_when_every_clause_holds(thd_raw):
    raw = thd_raw
    char = _clean_char(raw)
    # every clause holds only with L1 known ([AES17 6.2.1]: levels re L1); the raw was played re 0 dBFS, so L1 0 dBFS
    ok = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "characterisation": char, "l1Dbfs": 0.0}),
                    settings())
    _shape(ok)
    _readable(ok)
    thdn = M.Result.from_json(next(r for r in ok["dac"]["results"] if r["procedure"] == "aes17.thdn"))
    r = thdn.reading("thdn", "L")
    assert r.named == "AES17 6.3.1" and r.standing.word == "verified" and r.departures == (), r
    assert ok["dac"]["headline"][0] == "thdn" and ok["channels"]["L"]["thdn"] == pytest.approx(r.value)
    assert ok["summary"].startswith("THD+N (AES17 6.3.1): ") and "verified" in ok["summary"]
    # t1 on two ranges [design 7.2]: the readings one range up and again were rebuilt from the Raw and analysed; the
    # record carries the difference between ranges and the analyzer in loopback beside each harmonic
    e = raw.meta["parts"][0]
    assert e["up"] and e["again"]
    assert thdn.reading("thdnUp", "L") is not None and thdn.reading("thdnAgain", "L") is not None
    rec = ok["dac"]["record"]
    assert rec["ranges"]["t1"]["up"] > rec["ranges"]["t1"]["range"] == rec["ranges"]["t1"]["again"]
    two = rec["twoRanges"]["t1"]
    assert two["upRange"] == rec["ranges"]["t1"]["up"] and two["channels"]["L"]["harmonics"]
    # an unknown supply is a departure [AES17 4.2]: no longer under the standard's name
    nosup = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "characterisation": char}),
                       settings(supply=""))
    r2 = M.Result.from_json(next(x for x in nosup["dac"]["results"] if x["procedure"] == "aes17.thdn")) \
        .reading("thdn", "L")
    assert r2.named == "by the method of AES17 6.3.1" and any(d.startswith("AES17 4.2") for d in r2.departures)
    assert "AES17 4.2" in nosup["dac"]["record"]["departures"]
    # without a characterisation: not judged, and [AES17 5.2.11] departs
    bare = DA.analyse(raw, settings())
    r3 = M.Result.from_json(next(x for x in bare["dac"]["results"] if x["procedure"] == "aes17.thdn")) \
        .reading("thdn", "L")
    assert r3.standing.word == "not judged" and not r3.named.startswith("AES17")
    assert "AES17 5.2.11" in bare["dac"]["record"]["departures"]
    # parts the thd run did not play are dashes saying so, and the result still stands
    dr = M.Result.from_json(next(x for x in bare["dac"]["results"] if x["procedure"] == "aes17.dynamic_range"))
    assert all(x.is_dash and x.reason == M.NOT_MEASURED for x in dr.readings)


def test_a_procedure_not_built_is_a_dash_and_the_rest_stands(thd_raw, monkeypatch):
    monkeypatch.setitem(MEAS.MODULES, "spectra", "dac.meas._not_here_spectra")
    res = DA.analyse(thd_raw, settings())
    _shape(res)
    _readable(res)
    x1 = next(r for r in res["dac"]["results"] if r["procedure"] == "spectra.x1_spectra")
    assert x1["readings"] and all(d["value"] is None and "not built yet" in d["reason"] for d in x1["readings"])
    assert any("Not built yet" in c["text"] and "spectra.x1_spectra" in c["text"] for c in res["checks"])
    thdn = next(r for r in res["dac"]["results"] if r["procedure"] == "aes17.thdn")
    assert thdn["readings"][0]["value"] is not None
    # a DSD run names the DSD procedures (dac.meas.dsd's, held absent here): dashes saying so, the result still
    # assembled
    monkeypatch.setitem(MEAS.MODULES, "dsd", "dac.meas._not_here_dsd")
    dsd = DA.analyse(E.Raw(thd_raw.meas, thd_raw.fs, thd_raw.arrays,
                           {**thd_raw.meta, "format": "DSD64 (2.8224 MHz) over DoP"}), settings(format="DSD"))
    _shape(dsd)
    assert dsd["dac"]["procedures"] == "thd/dsd"
    assert [r["procedure"] for r in dsd["dac"]["results"]] == DA.PROCEDURES["thd/dsd"]
    s3 = next(r for r in dsd["dac"]["results"] if r["procedure"] == "dsd.s3_thdn")
    assert s3["readings"][0]["value"] is None and "not built yet" in s3["readings"][0]["reason"]


def test_procedures_cover_every_key_of_7_6():
    keys = ("dac", "thd", "noise", "tvf", "tvl", "xtalk", "imd", "trend", "nmod", "oob", "lowlevel", "jtest")
    # (Impulse & step response, played as one file, reads itself: its marks are its clock and its check)
    assert DA.PROCEDURES["impulse"] == ["response.impulse_step", DA.REPEAT_PROCEDURE]
    for k in keys:
        assert DA.PROCEDURES[k] and DA.PROCEDURES[f"{k}/dsd"], k
        for name in DA.PROCEDURES[k] + DA.PROCEDURES[f"{k}/dsd"]:
            mod, _, fn = name.partition(".")
            assert mod in MEAS.MODULES and fn, name
    # the table's own procedures are there [design 12.4]
    assert {"aes17.max_levels", "lowlevel.x18_clock"} <= set(DA.PROCEDURES["dac"])
    assert all(n in DA.PROCEDURES["dac"] for n in ("path.rate", "path.level", "path.toggle", "path.sublsb",
                                                    "path.dither", "path.continuity", "path.channels"))
    assert {"aes17.thdn", "aes17.dynamic_range", "spectra.x2_figures", "turnback.k5_methods"} <= \
        set(DA.PROCEDURES["thd"])
    assert {"lowlevel.x14_jtest", "lowlevel.x15_jitter"} == \
        set(DA.PROCEDURES["jtest"]) - {"path.continuity", DA.REPEAT_PROCEDURE}
    # [design 11.2]: repeatability (X23) for every digital measurement's headline, run last, on what the others read
    for k in keys:
        assert DA.PROCEDURES[k][-1] == "lowlevel.x23_repeat", k
    assert all(n.startswith(("dsd.", "path.", "lowlevel.x18")) for k in keys for n in DA.PROCEDURES[f"{k}/dsd"])
    assert "enob" in DA.HEADLINES["thd"]          # X2's ENOB, with its back-off, in thd's headline [design 12.4]
    assert DA.NEVER_GATED == {"lowlevel.x14_jtest", "lowlevel.x15_jitter", "lowlevel.x18_clock", "response.impulse_step"}


def test_a_failing_procedure_is_a_dash_and_a_bad_check(thd_raw, monkeypatch):
    mod = types.ModuleType("dac.meas._broken")

    def thdn(inp):
        raise RuntimeError("planted")
    mod.thdn = thdn
    monkeypatch.setitem(sys.modules, "dac.meas._broken", mod)
    monkeypatch.setitem(MEAS.MODULES, "broken", "dac.meas._broken")
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["broken.thdn", "aes17.thdn"])
    res = DA.analyse(thd_raw, settings())
    _readable(res)
    assert any(c["level"] == "bad" and "broken.thdn" in c["text"] for c in res["checks"])
    assert res["dac"]["results"][1]["readings"][0]["value"] is not None


def test_the_cache_answers_a_setting_change(thd_raw, monkeypatch):
    DA.clear_cache()
    DA.analyse(thd_raw, settings())
    calls = []
    real = RUN.analyse_part
    monkeypatch.setattr(RUN, "analyse_part", lambda *a, **k: calls.append(1) or real(*a, **k))
    res = DA.analyse(thd_raw, settings(notchQ=1.41))
    assert not calls, "the parts were analysed again for an analysis setting"
    r = M.Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == "aes17.thdn"))
    assert "notch Q 1.41" in " ".join(r.reading("thdn", "L").notes)


# ---------------------------------------------------------------------------------------------------------------------
# The clock gate [design 8.4]
# ---------------------------------------------------------------------------------------------------------------------

WANDER_SIGMA_S = 8.3e-9          # the scatter the 1 ppm, 1 Hz wander of the bench below leaves over a 1 s reading
STEERED_SIGMA_S = 150e-9         # over [design 8.4]'s 100 ns: a clock being steered


def _rep(sigma_s):
    """A BlockReport's figures as the gate reads them: sigma, the scatter a full-level tone predicts, the blocks."""
    return types.SimpleNamespace(sigma_s=sigma_s, predicted_s=4.6e-12, blocks=6)


def _leak(sigma_s, f=997.0):
    # [design 8.4]'s leakage, by the test's own arithmetic: the RMS jitter-to-noise relation [Dunn AN-5 p. 23, eq. 9]
    return 20 * math.log10(2 * math.pi * f * sigma_s)


def _fake_lowlevel(monkeypatch):
    """A stand-in for lowlevel.x18_clock, so the gate's rule is tested alone: a reading about the clock in dBc, close
    enough to the leakage of the wander below (about -86 dBc at 997 Hz) that the leakage rule would dash it were it
    gated."""
    mod = types.ModuleType("dac.meas._clock_stand_in")

    def x18_clock(inp):
        p = next(iter(inp.parts.values()))
        return M.Result("lowlevel.x18_clock", readings=[
            M.Reading("clockPpm", "Clock offset", p.grid.fit.ppm, "ppm"),
            M.Reading("clockWanderDbc", "Wander as leakage", -80.0, "dBc")])
    mod.x18_clock = x18_clock
    monkeypatch.setitem(sys.modules, "dac.meas._clock_stand_in", mod)
    monkeypatch.setitem(MEAS.MODULES, "lowlevel", "dac.meas._clock_stand_in")


def test_the_gate_never_hides_a_reading_about_the_clock():
    """[design 8.4]: the same reading, dashed when an in-band figure would be, stands when it is about the clock."""
    r = M.Reading("clockWanderDbc", "Wander as leakage", -80.0, "dBc", channel="L")
    assert _leak(WANDER_SIGMA_S) > -80.0 - 10.0                 # within the 10 dB margin: the rule would hold
    g, dashed = DA._gated("aes17.thdn", r, _rep(WANDER_SIGMA_S), 997.0, 100e-9, 10.0)
    assert dashed and g.is_dash
    for proc in ("lowlevel.x14_jtest", "lowlevel.x15_jitter", "lowlevel.x18_clock"):
        g, dashed = DA._gated(proc, r, _rep(STEERED_SIGMA_S), 997.0, 100e-9, 10.0)
        assert not dashed and g.value == -80.0, proc


def test_the_gate_takes_the_degrees_of_freedom_the_block_check_leaves():
    """[design 8.4] with [design 7.3; design errata E16]: lines fitted beside the tone leave the blocks' scatter fewer
    degrees of freedom (BlockReport.dof),
    so a small excess the gate would see over blocks - 1 is within a clean clock's spread over those few. The same
    figures dash without dof and stand with it."""
    from dac.clock import blocks as B
    one = 4.6e-12 / math.sqrt(2.0)
    lo, hi = B.seen_share(6) * one, B.seen_share(6, 1.5) * one
    assert hi > 1.2 * lo
    excess = 0.5 * (lo + hi)
    sigma = math.sqrt(excess ** 2 + one ** 2)
    r = M.Reading("thdn", "THD+N", -100.0, "dB", channel="L")
    plain = types.SimpleNamespace(sigma_s=sigma, predicted_s=4.6e-12, blocks=6, dof=float("nan"))
    fitted = types.SimpleNamespace(sigma_s=sigma, predicted_s=4.6e-12, blocks=6, dof=1.5)
    g, dashed = DA._gated("aes17.thdn", r, plain, 997.0, 1e-15, 10.0)          # any excess seen is steering here
    assert dashed and g.is_dash
    g, dashed = DA._gated("aes17.thdn", r, fitted, 997.0, 1e-15, 10.0)
    assert not dashed and g.value == -100.0


def test_the_gate_holds_the_leakage_against_figures_in_db_against_the_tone():
    """[design 8.4]: "the leakage ... within 10 dB of the figure being reported", the figure in dB against the tone in
    use."""
    rep = _rep(WANDER_SIGMA_S)
    lk = _leak(WANDER_SIGMA_S)
    assert -87.0 < lk < -84.0
    levels = {"t60": {"levelRe": -60.0}}

    def dashed(proc, key, value, unit, sigma=WANDER_SIGMA_S):
        return DA._gate_result(proc, [M.Reading(key, key, value, unit, channel="L")], _rep(sigma), 997.0, 100e-9,
                               10.0, levels)[0][0].is_dash
    # THD+N of -100 dB: the leakage is 14 dB over it
    assert dashed("aes17.thdn", "thdn", -100.0, "dB")
    # dynamic range, L2 over the noise on a tone 60 dB down: against that tone the noise is about -50 dB, 36 dB over
    # the leakage, so no variant is dashed, weighted ("dB CCIR-RMS") or not ("dB") alike
    for key, unit in (("dynamicRange", "dB CCIR-RMS"), ("dynamicRangeUnweighted", "dB"), ("drA", "dB"),
                      ("dynamicRangeNoNotch", "dB CCIR-RMS")):
        assert not dashed("aes17.dynamic_range", key, 110.0, unit), key
        assert dashed("aes17.dynamic_range", key, 110.0, unit, sigma=STEERED_SIGMA_S), key
    # the units: a figure in dB against the tone counts whatever words follow "dB"
    assert dashed("aes17.thdn", "thdnRemovedBins", -100.0, "dB re the total signal through the same band")
    # crosstalk is one channel over the other, no level close to the driving tone; full-scale levels are no figure
    # against the tone; the steered clock's rule still dashes them
    assert not dashed("aes17.crosstalk", "crosstalk:1000", -110.0, "dB")
    assert dashed("aes17.crosstalk", "crosstalk:1000", -110.0, "dB", sigma=STEERED_SIGMA_S)
    assert not dashed("spectra.x1_spectra", "floor", -100.0, "dBFS")
    # ENOB is SINAD with the back-off: dashed with it, at the headline and at each level
    out, n, why = DA._gate_result("spectra.x2_figures", [
        M.Reading("sinad", "SINAD", 117.0, "dB", channel="L"), M.Reading("enob", "ENOB", 19.3, "bits", channel="L"),
        M.Reading("sinad:-60", "SINAD", 57.0, "dB", channel="L"),
        M.Reading("enob:-60", "ENOB", 19.3, "bits", channel="L"),
        M.Reading("enob", "ENOB", 19.3, "bits", channel="R")], rep, 997.0, 100e-9, 10.0, levels)
    assert out[0].is_dash and out[1].is_dash and "SINAD" in out[1].reason and "σ" in out[1].reason
    assert not out[2].is_dash and not out[3].is_dash        # -57 dB is 28 dB over the leakage
    assert not out[4].is_dash                                # the right channel's SINAD was not dashed
    assert n == 2 and why


def test_a_wandering_clock_dashes_in_band_figures_but_not_the_clock_reading(tmp_path, monkeypatch):
    b = Bench(tmp_path, fs=48000, wander_ppm=1.0, wander_hz=1.0)
    try:
        raw = make_raw(b, "thd", [RUN.Plan("t1", _sine(-1.0), 1.0, "one"), RUN.Plan("t60", _sine(-60.0), 1.0, "one")])
    finally:
        b.close()
    _fake_lowlevel(monkeypatch)
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["aes17.thdn", "aes17.dynamic_range", "spectra.x2_figures",
                                               "lowlevel.x18_clock"])
    res = DA.analyse(raw, settings())
    _readable(res)
    by = {r["procedure"]: M.Result.from_json(r) for r in res["dac"]["results"]}
    r = by["aes17.thdn"].reading("thdn", "L")
    assert r.is_dash and "σ" in r.reason and B.CLOCK_LABEL in r.reason, r
    assert res["dac"]["gated"].get("aes17.thdn", 0) >= 2
    assert any(c["level"] == "warn" and "clock's gate" in c["text"] and "σ" in c["text"] for c in res["checks"])
    clock = res["dac"]["clock"]
    assert clock["sigmaNs"] > 1.0 and clock["gate"]["seen"] and clock["gate"]["excessLeakageDbc"] > -100.0, clock
    # the clock's leakage near -86 dBc, within 10 dB of the stand-in's -80 dBc: it stands only because it is X18's
    assert clock["gate"]["excessLeakageDbc"] > -90.0
    clk = by["lowlevel.x18_clock"]
    assert not clk.reading("clockPpm").is_dash and not clk.reading("clockWanderDbc").is_dash
    # dynamic range on t60: its variants are judged alike, against the -60 dB tone (none is near the leakage)
    dr = by["aes17.dynamic_range"]
    for ch in ("L", "R"):
        dashes = {k: dr.reading(k, ch).is_dash for k in ("dynamicRange", "dynamicRangeUnweighted")}
        assert dashes == {"dynamicRange": False, "dynamicRangeUnweighted": False}, (ch, dashes)
    # X2: ENOB goes with the SINAD it is taken from
    x2 = by["spectra.x2_figures"]
    for ch in ("L", "R"):
        sinad, enob = x2.reading("sinad", ch), x2.reading("enob", ch)
        assert sinad.is_dash and enob.is_dash and "SINAD" in enob.reason, (ch, sinad, enob)
    # the same DAC without the wander: nothing is dashed by the gate
    b2 = Bench(tmp_path / "steady", fs=48000)
    try:
        raw2 = make_raw(b2, "thd", [RUN.Plan("t1", _sine(-1.0), 1.0, "one")])
    finally:
        b2.close()
    res2 = DA.analyse(raw2, settings())
    assert not res2["dac"]["gated"] and not M.Result.from_json(res2["dac"]["results"][0]).reading("thdn", "L").is_dash


# ---------------------------------------------------------------------------------------------------------------------
# The checks a reading's standing or a procedure's finding raises; bounds; repeatability [design 11.2]
# ---------------------------------------------------------------------------------------------------------------------

def test_limited_readings_and_a_suspected_mute_are_warnings():
    def st(word):
        return M.Standing(word, margin_db=1.0, own_db=-110.0, text=word)
    results = [
        M.Result("aes17.thdn", readings=[M.Reading("thdn", "THD+N", -108.0, "dB", channel="L",
                                                   standing=st("limited by the analyzer")),
                                         M.Reading("thdn", "THD+N", -100.0, "dB", channel="R",
                                                   standing=st("verified"))]),
        M.Result("aes17.dynamic_range", readings=[M.Reading("dynamicRange", "Dynamic range", 118.0, "dB CCIR-RMS",
                                                            channel="R", standing=st("limited by the test signal"))]),
        M.Result("aes17.idle_noise", readings=[M.Reading("idleNoise", "Idle channel noise", -120.0, "dBV CCIR-RMS",
                                                         channel="L")],
                 record={"muteSuspected": True, "muteSuspectedBy": {"L": True, "R": False}})]
    checks = DA._checks(results, {}, None, [], [])
    warn = [c["text"] for c in checks if c["level"] == "warn"]
    assert any("THD+N (L) is limited by the analyzer" in t for t in warn), warn
    assert any("Dynamic range (R) is limited by the test signal" in t for t in warn), warn
    assert any("mute suspected" in t and "(L)" in t for t in warn), warn
    assert len(warn) == 3                                   # the verified reading and the idle noise raise nothing
    assert all(c["level"] in ("ok", "warn", "bad") for c in checks)
    calm = [M.Result("aes17.thdn", readings=[M.Reading("thdn", "THD+N", -100.0, "dB", channel="R",
                                                      standing=st("verified"))])]
    assert DA._checks(calm, {}, None, [], []) == []


def test_a_bound_keeps_its_sign_beside_the_channels_numbers():
    res = [M.Result("aes17.thdn", readings=[M.Reading("thdn", "THD+N", -120.0, "dB", channel="L", bound="<"),
                                            M.Reading("thdn", "THD+N", -101.0, "dB", channel="R")])]
    bounds = {}
    ch = DA._channels(res, ["thdn"], bounds)
    assert ch == {"L": {"thdn": -120.0}, "R": {"thdn": -101.0}}
    assert bounds == {"L": {"thdn": "<"}}


def _echo_x23(monkeypatch, seen):
    """A stand-in for lowlevel.x23_repeat, so the test sees what record["repeat"] it was given."""
    mod = types.ModuleType("dac.meas._repeat_stand_in")

    def x23_repeat(inp):
        seen.append(json.loads(json.dumps(inp.record.get("repeat"))))
        return M.Result("lowlevel.x23_repeat", readings=[M.dash("repeatSpread", "Repeatability", "", "a stand-in")])
    mod.x23_repeat = x23_repeat
    monkeypatch.setitem(sys.modules, "dac.meas._repeat_stand_in", mod)
    monkeypatch.setitem(MEAS.MODULES, "lowlevel", "dac.meas._repeat_stand_in")


def test_repeatability_is_shown_beside_the_headline(thd_raw, monkeypatch):
    """[design 11.2]: X23 runs on the headline figure's several readings (t1 and t1 read again on the first range,
    [design 7.2]), and
    the spread, highest less lowest, is shown beside each headline figure."""
    seen = []
    _echo_x23(monkeypatch, seen)
    res = DA.analyse(thd_raw, settings())
    _shape(res)
    _readable(res)
    assert res["dac"]["results"][-1]["procedure"] == "lowlevel.x23_repeat"
    thdn = M.Result.from_json(next(r for r in res["dac"]["results"] if r["procedure"] == "aes17.thdn"))
    for ch in ("L", "R"):
        a, b = thdn.reading("thdn", ch).value, thdn.reading("thdnAgain", ch).value
        rep = res["dac"]["repeat"]["thdn"][ch]
        assert rep["readings"] == 2 and rep["spread"] == pytest.approx(abs(a - b), abs=1e-12), rep
        assert rep["unit"] == "dB" and "between 2 readings" in rep["words"]
    assert seen and seen[0]["key"] == "thdn" and len(seen[0]["readings"]) == 4
    assert sorted(r["channel"] for r in seen[0]["readings"]) == ["L", "L", "R", "R"]
    assert "Repeatability: " in res["summary"]
    # a figure read once has no spread: a dash with its reason, never a number
    once = res["dac"]["repeat"].get("dynamicRange") or {}
    for v in once.values():
        assert v["spread"] is None and v["words"].startswith("— (")


def test_a_dac_runs_on_its_own_clock_whatever_the_meta(thd_raw, monkeypatch):
    """No Raw says the DAC shares the analyzer's clock [design 8]: analyse never assumes it."""
    asked = []
    real = RUN.analyse_part
    monkeypatch.setattr(RUN, "analyse_part", lambda *a, **k: asked.append(k.get("single_clock")) or real(*a, **k))
    DA.clear_cache()
    DA.analyse(E.Raw(thd_raw.meas, thd_raw.fs, thd_raw.arrays, {**thd_raw.meta, "singleClock": True}), settings())
    assert asked and not any(asked)


# ---------------------------------------------------------------------------------------------------------------------
# A DSD part [design 5.5, 11.1]: rebuilt as its route rendered it
# ---------------------------------------------------------------------------------------------------------------------

DSD64 = 2822400


@pytest.fixture(scope="module")
def dsd_raw(tmp_path_factory):
    """One DSD64 part (DoP, a 1 kHz tone at -6 dB SA-CD, a 0.2 s reading on one range) played by the runner."""
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    qa.set_input_range(6)
    dac = SimulatedDac(name="Test DAC", ppm=PPM, noise_v=2e-6, seed=3, dsd={"accepts": True, "level_db": -6.0})
    dev = Device(id=DEV, name="Test DAC", transport="usb", channels=2, rates=(176400,), formats=("int24",),
                 volume=False, mute=False, dop=True)
    sink = SimulatedSink([(dev, dac)], tmp_path_factory.mktemp("dsd"), guard=False,
                         now=lambda: float(fake.source_time_s))
    sink.on_open = lambda d, x: setattr(fake, "source", x)
    stream = sink.open(OpenRequest(DEV, DSD64, 24, carrier="dop"))
    sp = spec("sine", DSD64, bits=1, fmt="dsd", freq=1000.0, level=-6.0, seed=4)
    try:
        runner = RUN.Runner(qa, stream, mains_hz=60.0, first_on_top=False)
        p = runner.part(RUN.Plan("dsd:t", sp, seconds=0.2, ranges="one"))
    finally:
        stream.close()
    assert fake.voiced_with_source == 0
    entry = {"name": "dsd:t", "spec": sp.to_json(), "digest": p.capture.digest, "range": int(p.capture.input_range),
             "overloaded": bool(p.capture.overloaded), "up": False, "again": False,
             "sinceChangeS": p.capture.meta.get("sinceChangeS"), "meta": _meta_of(p.capture)}
    arrays = {"dsd:t:L": p.capture.left.astype(np.float32), "dsd:t:R": p.capture.right.astype(np.float32)}
    k = len(arrays["dsd:t:L"]) // 4096
    arrays["L"] = arrays["dsd:t:L"][:k * 4096].reshape(k, 4096)
    arrays["R"] = arrays["dsd:t:R"][:k * 4096].reshape(k, 4096)
    meta = {"source": "dac", "route": "Audio device", "device": dev.to_json(), "format": "DSD64 over DoP",
            "parts": [entry], "l1Dbfs": None, "l2V": None}
    return E.Raw("thd", 48000, arrays, meta), p


def test_a_dsd_part_matches_its_digest_on_either_route(dsd_raw, monkeypatch):
    from dac.sink import files as FS
    monkeypatch.setitem(MEAS.MODULES, "dsd", "dac.meas._not_here_dsd")
    raw, p = dsd_raw
    DA.clear_cache()
    res = DA.analyse(raw, settings(format="DSD"))
    _shape(res)
    _readable(res)
    assert res["dac"]["procedures"] == "thd/dsd"
    assert not [c for c in res["checks"] if c["level"] == "bad"], res["checks"]
    rec = res["dac"]["record"]
    sig = rec["signals"]["dsd:t"]
    assert sig["digestOk"] and sig["digestAsMade"] == p.capture.digest
    assert rec["dsdRate"] == DSD64 and rec["rate"] is None and rec["bits"] is None
    # [design 11.1]: for DSD the modulator's profile, its dither and seed, and the stream's own figures [design 5.5]
    d = rec["dsd"]["dsd:t"]
    assert d["profile"] == p.sent.profile and d["seed"] == 4
    assert d["dither"] is not None and d["dither"]["pp"] >= 0 and isinstance(d["dither"]["seed"], int)
    assert d["streamFigures"]["levelDbSacd"] == pytest.approx(-6.0, abs=0.5)
    assert set(sig["levelFigures"]) == {"levelDbSacd", "peakDbSacd", "peakModulation", "longTermDbSacd"}
    assert rec["testLevels"]["dsd:t"] == {"level": -6.0, "unit": "dB SA-CD", "levelRe": -6.0,
                                          "reference": "0 dB SA-CD"}
    assert res["dac"]["clock"]["ppm"] == pytest.approx(PPM, abs=PPM_TOL)
    # the test-file route renders each file for dac.sink.files.play_seconds (the longest capture), another length
    # and so another digest: the part is made again as that route made it
    made = FS.dsd_stream(p.spec, 0.2, "one")
    assert made.digest != p.capture.digest
    meta = {**raw.meta, "route": "Test files", "parts": [{**raw.meta["parts"][0], "digest": made.digest}]}
    rf = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, meta), settings(format="DSD", source="Test files"))
    assert rf["dac"]["record"]["signals"]["dsd:t"]["digestOk"], rf["checks"]
    assert not [c for c in rf["checks"] if "digest" in c["text"]]


# ---------------------------------------------------------------------------------------------------------------------
# [design T18]: the analyzer's own generator as the source
# ---------------------------------------------------------------------------------------------------------------------

def test_t18_loopback_agrees_with_the_programs_own_thd():
    """[design T18]: the program's existing analogue measurement is the reference. The tone is played through
    QA403.record_waveform rather than QA403.record, because QA403.record bin-centres its tone for the block
    (996.83 Hz here), and the DAC analysis is handed 997 Hz as sent. The figure compared is the narrow-notch THD+N
    (thdnNarrow: the tone's line and a guard of ±12 Hz out), which is the program's own arithmetic; the AES17 reading
    (thdn, the Q 3 notch) differs from it by about 0.1 dB by design, so it is not the one held to 0.1 dB."""
    fs, fft = 48000, 65536
    fake = FakeAnalyzer(seed=5)
    qa = QA403(fake, sample_rate=fs, settle_s=0.1, relock_s=0.0)
    qa.connect()
    qa.arm()
    qa.set_input_range(0)
    # the generator plays exactly 997 Hz (QA403.record would bin-centre it for the block)
    lead = QS.lead_frames(fs)
    t = np.arange(2 * lead + fft) / fs
    wave = QS.fade_ends(math.sqrt(2) * 10 ** (-6.0 / 20) * np.sin(2 * math.pi * 997.0 * t), fs)
    rec = qa.record_waveform(fft, left=wave)
    # the program's existing analogue reading of this very recording
    s = ST.defaults()
    s["thd"].update({"freq": 997.0, "round": "Off", "fft": fft, "avg": 1, "xtalk": "Off", "range": 0,
                     "thdRef": "Whole signal (IEC, AP)"})
    meta = {"tone": True, "f": 997.0, "dbv": -6.0, "channels": "L", "fft": fft, "avg": 1, "out_wiring": "Unbalanced",
            "in_wiring": "Unbalanced", "exact": True, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0],
            "input_range": 0, "output_range": qa.output_range, "overloaded": False, "block_starts": [rec.block_start]}
    raw = E.Raw("thd", fs, {"L": rec.left[None, :].astype(np.float32), "R": rec.right[None, :].astype(np.float32)},
                meta)
    ref = E.analyse_thd(raw, s)["channels"]["L"]
    # the same recording through the DAC analysis: one clock (unity), the 997 Hz the generator played as "sent"
    sp = spec("sine", fs, freq=997.0, level=-1.0)
    sig = SG.make(sp)
    cap = M.Capture(fs=fs, left=rec.left.astype(np.float32).astype(float),
                    right=rec.right.astype(np.float32).astype(float), input_range=0, overloaded=False, spec=sp,
                    digest=sig.digest, meta={"mainsHz": 60.0})
    part = RUN.analyse_part("t1", sig, cap, single_clock=True)
    assert part.capture.meta["analysis"]["fit"] == "unity" and part.grid is not None
    tone = [lf for lf in part.split.lines["L"] if lf.line.role == "tone"][0]
    level = 20 * math.log10(tone.amp_v / math.sqrt(2))
    assert level == pytest.approx(ref["level"], abs=T18_TOL_DB)
    res = MEAS.run("aes17.thdn", M.MeasInput({"t1": part}, {"dac": {"supply": "x"}, "mainsHz": 60.0,
                        "path": {"extL": 0.0, "extR": 0.0}}))
    # the same arithmetic as the program's: the tone's own line and a narrow guard taken out (its ±10 Hz notch),
    # the residual against the whole signal
    narrow = res.reading("thdnNarrow", "L").value
    assert narrow == pytest.approx(ref["thdn"], abs=T18_TOL_DB), (narrow, ref["thdn"])
    assert -125.0 < ref["thdn"] < -90.0                    # a real figure, not the floor of nothing


# ---------------------------------------------------------------------------------------------------------------------
# The block check is told of every tone the signal carries
# ---------------------------------------------------------------------------------------------------------------------

def test_a_tone_above_the_timing_share_is_still_fitted_beside_the_timed_one():
    """At 44.1 kHz AES17's high-frequency pair is 18 and 20 kHz [AES17 6.3.5]; 20 kHz is above the share of the rate a
    timed tone may have (0.45 [design 2.3]), so 18 kHz is timed, but 20 kHz must still be fitted beside it or it beats
    against the timed tone [design 7.3]."""
    sig = SG.make(spec("pair", 44100, bits=24, level=-2.0, params={"name": "hf"}))
    part = types.SimpleNamespace(sent=sig, spec=sig.spec)
    f, _, others, _ = DA._strong_tone(part)
    tones = sorted({float(ln.freq) for ln in sig.lines if ln.role == "tone"})
    assert len(tones) == 2 and tones[1] > 0.45 * 44100, tones
    assert f == pytest.approx(tones[0]) and others == pytest.approx([tones[1]]), (f, others)


def test_the_imd_pair_at_44k1_is_not_gated_on_a_clean_dac(tmp_path):
    """With 20 kHz left out of the block check, a clean DAC at 44.1 kHz would scatter by nanoseconds and the clock
    gate [design 8.4] would dash every IMD reading, blaming the clock. It must not."""
    b = Bench(tmp_path, fs=96000, rate=44100)
    try:
        sp = spec("pair", 44100, bits=24, level=-2.0, params={"name": "hf"})
        raw = make_raw(b, "imd", [RUN.Plan("pair:hf", sp, 0.5, "one")])
    finally:
        b.close()
    res = DA.analyse(raw, settings(rate=44100))
    clock = res["dac"]["clock"]
    assert clock["sigmaNs"] < 0.1 and not clock["gate"]["seen"], clock
    assert not res["dac"]["gated"], res["dac"]["gated"]
    r = M.Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == "aes17more.diff_freq"))
    assert not r.reading("diffFreq", "L").is_dash, r.reading("diffFreq", "L")


def test_a_sub_audio_sine_is_not_timed_block_by_block():
    """The lowlevel run's 'slow' part is a 1 Hz sine standing in for a moving offset: a block of the check holds a
    fifth of its cycle and the analyzer's input coupling turns it, so timing it flagged a block on a clean simulated DAC
    (sim-slow-filter, 44.1 kHz, 48 kHz capture) and failed continuity. It is not timed; 'slow:under' is timed on its
    997 Hz tone, the 1 Hz sine fitted beside it."""
    slow = spec("slow-sweep", RATE, bits=24, dither="tpdf", params={"under_tone": False})
    under = spec("slow-sweep", RATE, bits=24, dither="tpdf", params={"under_tone": True})
    assert DA._strong_tone(types.SimpleNamespace(sent=SG.make(slow), spec=slow)) is None
    f, _, others, _ = DA._strong_tone(types.SimpleNamespace(sent=SG.make(under), spec=under))
    assert f == pytest.approx(997.0) and others == pytest.approx([1.0])


def test_the_axes_relative_to_l1_and_l2_are_named_in_words():
    """[AES17 6.3.4]'s THD+N against output re L2 (aes17's thdnVsOutput series, x in 'dB re L2') gets an axis named in
    words, as the levels re L1 do, not its bare unit."""
    for unit, words in (("dB re L1", "Level re L1"), ("dB re L2", "Output re L2")):
        sr = M.Series(key="k:L", label="x", view="thdn-level", x=[-1.0], y=[-100.0], x_unit=unit, y_unit="dB",
                      channel="L", kind="points")
        assert DA._axis([sr], "x") == {"label": words, "unit": unit, "log": False}, unit


# ---- the clock gate's bounds [design 8.4] and the stream as sent -----------------------------------------------------

class _Rep:
    """A block report as the gate reads it: one scatter, its prediction and the blocks it was read over."""
    def __init__(self, sigma_s, predicted_s=1e-11, blocks=60):
        self.sigma_s, self.predicted_s, self.blocks, self.dof = sigma_s, predicted_s, blocks, None


def test_the_gate_keeps_a_less_than_bound_and_never_gates_the_stream_as_sent():
    steered = _Rep(8e-6)                     # 8 us of scatter: a steered clock, over the 100 ns the gate allows
    leaky = _Rep(5e-10)                      # 0.5 ns at 20 kHz: leakage about -84 dBc, inside a -130 dB figure's margin
    # (20 log10(2 pi x 20 kHz x 0.5 ns) = -84.0 dBc [design 8.4])
    for rep, f0 in ((steered, 997.0), (leaky, 20000.0)):
        plain = M.Reading("diffFreq", "Difference-frequency distortion", -130.0, "dB", channel="L")
        out, dashed = DA._gated("aes17more.diff_freq", plain, rep, f0, 100e-9, 10.0)
        assert dashed and out.is_dash, out                                        # the gate does dash a figure
        bound = M.Reading("iecDiffFreq:mod", "Difference products", -132.0, "dB", channel="R", bound="<")
        out, dashed = DA._gated("spectra.x16_pairs", bound, rep, f0, 100e-9, 10.0)
        if rep is steered:
            # a steered clock smears a line out of its bin, so a bound read from the bin's noise is not kept
            assert dashed and out.is_dash and "steered" in out.reason, out
        else:
            # a "<" bound stays true under the leakage the clock adds: kept, the gate's words beside it
            assert not dashed and out.value == -132.0 and out.bound == "<", out
            assert any(n.startswith("the clock's gate (8.4) would show a figure here as a dash") for n in out.notes)
        # a ">" bound may be the leakage itself: dashed as before; and L1's bound is no level the leakage leaves true
        for r in (dataclasses.replace(bound, bound=">"),
                  M.Reading("l1Dbfs", "Maximum input level (L1)", -20.0, "dBFS", channel="L", bound="<")):
            out, dashed = DA._gated("aes17.max_levels", r, steered, 997.0, 100e-9, 10.0)
            assert dashed and out.is_dash, r
        # a figure of the stream as sent passes through no clock: never gated, nothing added
        sent = M.Reading("dynamicRangeSent", "Dynamic range, the stream as sent", 120.0, "dB", channel="L")
        out, dashed = DA._gated("dsd.s4_dynamic_range", sent, rep, f0, 100e-9, 10.0)
        assert not dashed and out == sent
        own = M.Reading("ditherNoise:t60", "The signal's own noise as sent, t60", -140.0, "dB", channel="L")
        assert DA._gated("lowlevel.x26_own_noise", own, rep, f0, 100e-9, 10.0) == (own, False)
    # what the gate gives a procedure: under leakage the bound kept and the dash counted; steered, both dashed
    two = [M.Reading("a", "A", -132.0, "dB", channel="L", bound="<"), M.Reading("a", "A", -131.0, "dB", channel="R")]
    rs, n, why = DA._gate_result("spectra.x16_pairs", two, leaky, 20000.0, 100e-9, 10.0)
    assert n == 1 and rs[0].bound == "<" and rs[1].is_dash and "leakage" in why
    rs, n, why = DA._gate_result("spectra.x16_pairs", two, steered, 997.0, 100e-9, 10.0)
    assert n == 2 and rs[0].is_dash and rs[1].is_dash and "steered" in why


def test_a_converter_run_analysed_again_is_given_the_answers_it_kept_and_no_others(dac_raw):
    """(0.29.0 left this) a converter run analysed again was given the five answer keys whether or not it kept them, so
    its record showed "Not asked" or "— (not given)" for answers it never had. It is given what it kept: by its own
    settings (the window's Recalculate), and where own settings filled a gap with a default (app.reanalyse)."""
    from app import reanalyse as RA
    raw, _ = dac_raw
    s = settings()
    for k in ("shownRate", "volume"):
        del s["dac"][k]
    rec = DA.analyse(raw, s)["dac"]["record"]
    assert rec["answers"] == {"shownFormat": "PCM", "fullScaleV": None, "shows": "filter: sharp"}
    res = {"dac": {"record": {"answers": {"shownRate": "", "shownFormat": "Not asked", "volume": ""}}}}
    RA._kept_answers(res, [{"setting": "dac.shownFormat", "value": "Not asked", "words": "…"}, {"setting": "thd.fft", "value": 1}])
    assert res["dac"]["record"]["answers"] == {"shownRate": "", "volume": ""}


def test_a_kept_recalculation_holds_the_answers_the_first_run_kept_no_more(dac_raw, tmp_path):
    """(review F9) keeping a recalculation saved its settings with the assumed answers filled in, so recalculating that
    copy gave them back as if the run had kept them. A kept recalculation holds what the first run kept."""
    from app import reanalyse as RA
    from app.store import Store
    raw, _ = dac_raw
    s = settings()
    for k in ("shownRate", "volume"):
        del s["dac"][k]
    res = DA.analyse(raw, s)
    st = Store(tmp_path / "d")
    sess = st.new_project("Kept again", ST.defaults())
    rid = sess.add_run("dac", s, raw, res, None)["id"]
    first = RA.analyse_again(sess, rid, keep=True)
    kept = sess.run_record(first["keptAs"])
    assert "shownRate" not in kept["settings"]["dac"] and "volume" not in kept["settings"]["dac"]
    again = RA.analyse_again(sess, first["keptAs"])
    ans = again["results"]["dac"]["record"]["answers"]
    assert "shownRate" not in ans and "volume" not in ans and ans["shownFormat"] == "PCM"
