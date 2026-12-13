"""A DAC reading's claim to AES17, carried one way and worded by one function everywhere (rule 3; the fit gate's B2
and its item 4): the standard's name with a clause stands bare only on a reading whose own claim is that full name;
otherwise "by the method of", "a reading of" or nothing, in the run's summary, each procedure's summary, the labels
the window is sent, the readings table, the headline, the report and the CSV.

Every DAC measurement's generic result is made with the default settings (the room's temperature not stated, so
nothing is named plainly) by app.dacanalyse.analyse from captures of a simulated DAC, each plan cut to a few short
parts. The tonal plans are captured straight from the simulated DAC; digital zero has no line of its own to time the
DAC's clock by and plays between pilots (8.5), so noise and oob, the overload part with an L1 under full scale, and
DSD64's dac, thd and noise run end to end in demo (app.dacsource.acquire: the simulated analyzer recording a
simulated DAC on its own clock, pilots and all). Nothing is played to the computer's audio devices and nothing
touches the analyzer."""
import functools
import re

import numpy as np
import pytest

from conftest import need_native

import dac.native as N
from pathlib import Path

from app import dacanalyse as DA
from app import dacsource as DS
from app import dacviews as V
from app import engine as E
from app import settings as ST
from dac import model as M
from dac import run as RUN
from dac import signals
from dac.capture import lowest_range, peak_dbv
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac, capture, lines_of
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from conftest import run_native_dir  # noqa: E402

FS = 48000                     # the capture rate: quick (its 5.2.5 departure is one more reason nothing is named)
SECONDS = 0.25                 # each part's reading, at least two of its signal's periods
# the end-to-end runs in demo, by case: (measurement, format, capture rate, settings of the measurement's own group,
# L1 the last device check found (dBFS, or None), the parts kept (None: every part of the default plan))
DEMO = {"noise": ("noise", "PCM", 48000, {}, None, None),
        "oob": ("oob", "PCM", 96000, {}, None, None),          # out-of-band noise needs the capture's reach past 20 kHz
        # AES17 6.6.8 plays 3 dB over L1 only for a DAC whose L1 is 3 dB or more under full scale (10.1)
        "oob:over": ("oob", "PCM", 48000, {"what": "Peaks and headroom"}, -6.0, ("over",)),
        "dac/dsd": ("dac", "DSD", 48000, {}, None, ("dsd:t0",)),
        "thd/dsd": ("thd", "DSD", 48000, {}, None, ("dsd:t0",)),
        "noise/dsd": ("noise", "DSD", 48000, {}, None, ("dsd:zero", "dsd:t60"))}
DEMO_READ_S = 0.1              # each demo part's reading: the simulation of a DSD part is the file's slowest step
DEMO_DSD_WAIT_S = 1.0          # the DSD stream's lead, shortened as tests/test_dac_dsd_app.py does
MEASUREMENTS = ("dac", "thd", "tvf", "tvl", "xtalk", "imd", "trend", "nmod", "lowlevel", "jtest") + tuple(DEMO)
UNCLAIMED = ("lowlevel", "jtest")      # measurements none of whose readings names a clause
_TMP = {}                              # the module's temporary folder (the demo runs' state)
# the parts kept of the longer default plans: enough for each procedure to read something
KEEP = {
    "dac": ("left", "right", "t20", "ladder:-20", "ladder:-1", "ladder:0", "zero"),
    "thd": ("t1", "t0", "t20", "t60", "pol:two-tone", "known:0"),
    "tvf": ("f:20:-20", "f:997:-20", "f:20000:-20", "f:20:-1", "f:997:-1"),
    "tvl": ("zero", "lvl:0", "lvl:-40", "lin:-5", "lin:-10", "lin:-15", "lin:-125"),
    "xtalk": ("xt:997:L", "xt:997:R"),
    "trend": ("stab:0", "stab:1"),
    "nmod": ("sigmod", "zero", "lowmod:-40", "lowmod:-50", "lowmod:-130"),
}
# a claim to the standard with its clause, or without one where the name ends the phrase ("Dynamic range (AES17)",
# "per AES17."), follows a word that claims conformance with it ("per AES17 at 1 kHz", "according to AES17 in the
# passband") or is called compliant ("AES17-compliant"), and the words, at any case, that make it less than the full
# name [design 0, rule 3]; a mention that is no claim ("AES17's low-pass", "the AES17-2020 notch") is not matched
CLAIM = re.compile(r"(?:((?i:by the method of|a reading of))\s+|\b((?i:per|to|under|following|by|with|against))\s+)?"
                   r"AES17(?:-\d{4})?(?:\s+\d+(?:\.\d+)*|(?(2)(?!['’]s\b)|"
                   r"(?=\s*(?:[)\],;:.]|$)|[-\s]+(?:compliant|conformant|conforming)\b)))")
FULL = re.compile(r"AES17(?:\s+\d+(?:\.\d+)*)?")             # the full name, with its clause or (older results) alone


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    _TMP["dir"] = tmp_path_factory.mktemp("state")
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _settings():
    s = ST.defaults()
    s["dac"].update(source="Audio device", device="sim-test", capture=FS, acquisitionS=SECONDS)
    return s


def _demo(case):
    """A case of DEMO end to end through app.dacsource.acquire and app.dacanalyse.analyse in demo."""
    meas, fmt, fs, group, l1, keep = DEMO[case]
    if fmt == "DSD":
        need_native("the compiled DSD modulator")
    s = ST.defaults()
    s["dac"].update(format=fmt, source="Audio device", device="sim-dsd" if fmt == "DSD" else "sim-sharp-filter",
                    capture=fs, acquisitionS=DEMO_READ_S)
    s[meas].update(group)
    s["noise"]["mains"] = 50
    every = DS.plans

    def plans(m, st, *, l1_dbfs=None, input_bits=None):
        return [p for p in every(m, st, l1_dbfs=l1_dbfs, input_bits=input_bits) if keep is None or p.name in keep]
    mp = pytest.MonkeyPatch()
    mp.setattr(DS, "plans", plans)
    mp.setattr(RUN, "DSD_WAIT_S", DEMO_DSD_WAIT_S)
    try:
        fake = FakeAnalyzer(realtime=False, seed=5)
        qa = QA403(fake, sample_rate=fs, settle_s=0.02, relock_s=0.0)
        qa.connect()
        ctx = E.Ctx(qa=qa, settings=s)
        ctx.dac_state_dir = Path(_TMP["dir"]) / case.replace("/", "-").replace(":", "-")
        if l1 is not None:
            ctx.dac_levels = {"l1Dbfs": l1, "l2V": 1.0}
        DA.clear_cache()
        raw = DS.acquire(ctx, meas)
        assert fake.voiced_with_source == 0                 # the analyzer's own outputs played nothing
        assert keep is None or [p["name"] for p in raw.meta["parts"]] == list(keep), raw.meta["parts"]
        return DA.analyse(raw, s)
    finally:
        mp.undo()


@functools.lru_cache(maxsize=None)
def _result(meas):
    if meas in DEMO:
        return _demo(meas)
    s = _settings()
    plans = [p for p in DS.plans(meas, s) if meas not in KEEP or p.name in KEEP[meas]]
    dac = SimulatedDac(full_scale_v=2.0, ppm=12.0, a2=3e-5, a3=1e-5, noise_v=2e-6, seed=3)
    arrays, parts = {}, []
    for p in plans:
        sig = signals.make(p.spec)
        dac.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
        period_s = float(getattr(sig, "period", 0) or 0) / float(sig.spec.rate)
        left, right = capture(dac, FS, 0.25, int(max(SECONDS, 2.2 * period_s) * FS))
        rng = lowest_range(peak_dbv(max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)))
        arrays[f"{p.name}:L"], arrays[f"{p.name}:R"] = left, right
        parts.append({"name": p.name, "spec": p.spec.to_json(), "digest": sig.digest, "range": rng,
                      "overloaded": False, "meta": {"mainsHz": 50.0}})
    meta = {"source": "dac", "route": "Audio device", "parts": parts, "format": "PCM 48 kHz 24-bit",
            "device": {"id": "sim-test", "name": "Simulated DAC"}}
    return DA.analyse(E.Raw(meas, FS, arrays, meta), s)


def _bare(text):
    """The claims in a text that name the standard, with a clause or without, and nothing less: "AES17 6.3.7" or
    "(AES17)" alone."""
    return [m.group(0) for m in CLAIM.finditer(str(text or "")) if not m.group(1)]


def _readings(res):
    return [(p, r) for p in res["dac"]["results"] for r in p["readings"]]


@pytest.mark.parametrize("meas", MEASUREMENTS)
def test_no_text_names_the_standard_for_a_reading_that_has_not_earned_it(meas):
    res = _result(meas)
    rs = _readings(res)
    assert rs, meas
    # the default settings leave the room's temperature unstated (AES17 4.1): no reading is under the full name
    full = {r["named"] for _, r in rs if FULL.fullmatch(str(r["named"] or ""))}
    assert not full, (meas, full)
    claimed = [r for _, r in rs if "AES17" in str(r["named"] or "")]
    assert meas in UNCLAIMED or claimed, meas                                 # the test sees the method's claims
    # a reading's own notes never cite its own clause bare (a method's clause, as 5.2.9's band, may stand)
    for _, r in rs:
        own = set(re.findall(r"AES17(?:-\d{4})?\s+(\d+(?:\.\d+)+)", str(r["named"] or "")))
        for n in r.get("notes") or ():
            assert not [b for b in _bare(n) if b.split()[-1] in own], (meas, r["key"], r["named"], n)
    # the labels the window is sent carry no bare claim, and say the claim their reading makes
    for _, r in rs:
        assert not _bare(r["label"]), (meas, r["key"], r["label"], r["named"])
        if "AES17" in str(r["named"] or ""):
            assert r["named"] in r["label"], (r["label"], r["named"])
    # the run's summary (the job's results[].summary, the project log, recipe steps, the report's series table and the
    # headline's fallback all carry it) and every procedure's own summary
    assert not _bare(res["summary"]), (meas, res["summary"])
    for p, _ in rs:
        assert not _bare(p.get("summary")), (meas, p["procedure"], p.get("summary"))
    for c in res["checks"]:
        assert not _bare(c["text"]), (meas, c)
    # the readings table, the headline, the report's sections and the CSV: a label, a summary note or a reading's
    # note line's label never; departures name the clause departed from, and are left out here
    rows = V.readings_rows(res)
    for row in rows[:[r[0] for r in rows].index("Route")]:      # the record's departures by clause follow it
        if row[0] != V.DEPARTURE_LABEL:
            assert not _bare(row[0]), (meas, row)
    assert not _bare(V.headline(res)["text"]), (meas, V.headline(res))
    for b in V.report_section(res):
        assert not _bare(b["title"]), b["title"]
        for row in b["rows"]:
            if row[0] != V.DEPARTURE_LABEL and not b["title"].startswith(("The record", "Path checks")):
                assert not _bare(row[0]), (meas, b["title"], row)
        procs = [p for p, _ in rs if V._procedure_title(p["procedure"]) == b["title"]]
        for n in b["notes"]:
            if procs and n == V._words(procs[0].get("summary") or ""):
                assert not _bare(n), (meas, n)
            elif ": " in n and n.split(": ", 1)[0] in {V.label(r) + s for _, r in rs for s in ("", " (left)",
                                                                                              " (right)")}:
                assert not _bare(n.split(": ", 1)[0]), (meas, n)
    for row in V.csv_rows(res)[2:]:
        if len(row) > 4 and row[0] and "." in row[0]:
            assert not _bare(row[3]), (meas, row)
    # one way a claim is carried: each label is already worded as the one function words it, and every form in use
    # is one of the four
    for _, r in rs:
        assert r["label"] == A.labelled(r["label"], r["named"]), (r["key"], r["label"], r["named"])
        assert A.claim_form(r["named"]) in A.CLAIM_FORMS


def test_the_four_forms_of_a_claim_are_made_and_printed_in_one_place():
    # gate item 4: one canonical set of forms, the full name; "by the method of"; "a reading of"; none
    assert A.claim("6.4.5", A.CLAIM_FULL) == "AES17 6.4.5"
    assert A.claim("6.4.5", A.CLAIM_METHOD) == "by the method of AES17 6.4.5"
    assert A.claim("6.4.3", A.CLAIM_METHOD, in_part=True) == "by the method of AES17 6.4.3, in part"
    assert A.claim("6.8.4", A.CLAIM_READING) == "a reading of AES17 6.8.4"
    assert A.claim("6.8.4", A.CLAIM_NONE) == ""
    with pytest.raises(ValueError):
        A.claim("6.3.1", "named")
    for named, form in (("AES17 6.4.5", "full"), ("AES17", "full"), ("by the method of AES17 6.3.1", "method"),
                        ("by the method of AES17 6.3.1, with 0 dB SA-CD as reference", "method"),
                        ("a reading of AES17 6.8.4", "reading"), ("", ""), (None, "")):
        assert A.claim_form(named) == form, named
    # the views print each as it is named: a full claim is not turned into the method, a reading of a clause is not
    # turned into its method, and the window's foot (tiles.js dacClaim) shows `named` as it stands
    for label, named, want in (
            ("Low-level noise modulation, largest", "AES17 6.4.5", "Low-level noise modulation, largest (AES17 6.4.5)"),
            ("Low-level noise modulation (AES17 6.4.5), largest", "AES17 6.4.5",
             "Low-level noise modulation (AES17 6.4.5), largest"),
            ("Group delay variation (AES17 6.8.4)", "a reading of AES17 6.8.4",
             "Group delay variation (a reading of AES17 6.8.4)"),
            ("Gain non-linearity (AES17 6.3.7), largest departure", "by the method of AES17 6.3.7",
             "Gain non-linearity (by the method of AES17 6.3.7), largest departure"),
            ("Gain non-linearity (AES17 6.3.7), largest departure", "", "Gain non-linearity, largest departure"),
            ("THD+N (AES17 6.3.1)", "AES17", "THD+N (AES17 6.3.1)"),
            # a citation of a part of the method (5.2.x) is no claim: left where it stands, the claim added after
            ("Response read through the AES17 5.2.9 band", "by the method of AES17 6.2.3",
             "Response read through the AES17 5.2.9 band (by the method of AES17 6.2.3)"),
            ("Idle noise (AES17 6.4.2) per AES17 5.2.7 weighting", "AES17 6.4.2",
             "Idle noise (AES17 6.4.2) per AES17 5.2.7 weighting"),
            ("Idle noise (AES17 6.4.2) per AES17 5.2.7 weighting", "",
             "Idle noise per AES17 5.2.7 weighting")):
        r = M.Reading("k", label, -100.0, "dB", named=named)
        assert A.labelled(label, named) == want and V.label(r) == want, (label, named, V.label(r))
        assert A.labelled(want, named) == want                              # worded once, worded the same again
    # the row of two channels takes the lesser claim of the two
    ranks = [V._claim({"named": n}) for n in ("", "a reading of AES17 6.8.4", "by the method of AES17 6.3.1",
                                              "AES17 6.3.1", "AES17")]
    assert ranks == [0, 1, 2, 3, 3]


def test_the_run_summary_words_its_headline_with_the_readings_own_claim():
    # B2: the summary took the headline reading's raw label, so a reading of aes17more read "(AES17 6.3.7)" there
    # while the reading itself said "by the method of"
    def summary(label, named):
        r = M.Reading("gainNonlinearity", label, 0.3, "dB", channel="L", named=named)
        return DA._summary([M.Result("aes17more.gain_nonlinearity", readings=[r])], ["gainNonlinearity"], "")
    got = summary("Gain non-linearity (AES17 6.3.7), largest departure", "by the method of AES17 6.3.7")
    assert got.startswith("Gain non-linearity (by the method of AES17 6.3.7), largest departure: 0.3 dB (L)"), got
    assert not _bare(got)
    got = summary("Gain non-linearity, largest departure", "AES17 6.3.7")
    assert got.startswith("Gain non-linearity, largest departure (AES17 6.3.7): 0.3 dB (L)"), got
    got = summary("Gain non-linearity (AES17 6.3.7), largest departure", "")
    assert "AES17" not in got, got
