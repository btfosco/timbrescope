"""Every reading made with a DSD stream over the peak modulation limit [SA-CD Part 2 D.3.1] says so once, whichever
procedure made it: a whole device check in demo with every stream over the limit, and each procedure on parts played to a
simulated DAC. Only the streams that entered a figure are named, each DSD procedure's record holds every stream it can
name, and an output level saved by an earlier run says what its own stream was.

The parts are tests/test_dac_dsd_meas.py's; the whole run is app.dacsource.acquire and app.dacanalyse.analyse on the
simulated analyzer. Skipped without a C compiler."""
import dataclasses
import importlib
import json
import re

import numpy as np
import pytest

from dac import model as M
from dac import run as RUN
from dac.clock import fit as F
from dac import thresholds as T
from dac.meas import dsd as D
from dac.model import MeasInput

_MEAS = importlib.import_module("test_dac_dsd_meas")
_APP = importlib.import_module("test_dac_dsd_app")
native, streams, clean, noisy = _MEAS.native, _MEAS.streams, _MEAS.clean, _MEAS.noisy      # that module's fixtures

# readings of a DSD run that rest on no DSD stream, each with its reason
NOT_ON_A_DSD_STREAM = {"pcmAfterDsd": "read on pcm:t0, plain PCM words"}


def _said(departures):
    return [d for d in departures if d.startswith(D.PEAK_WHAT)]


def _names(departure):
    """The signals a departure names."""
    m = re.match(re.escape(D.PEAK_WHAT) + r"the test signals? (.*?) reach", departure)
    return [n for n in re.split(r", | and ", m.group(1))]


def _flagged(part):
    sent = part.sent
    figs = dict(sent.figures, peakModulation=22 / 28, peakModulationWhole=22 / 28,
                limitsOk=dict(sent.figures["limitsOk"], peakModulation=False))
    return dataclasses.replace(part, sent=dataclasses.replace(sent, figures=figs))


def _run(proc, parts, over, **kw):
    from dac import meas as MEAS
    res = MEAS.run(proc, _MEAS._inp({n: _flagged(p) if n in over else p for n, p in parts.items()}, **kw))
    for r in res.readings:
        assert len(_said(r.departures)) <= 1, (r.key, r.departures)
        if proc.startswith("dsd."):
            for d in _said(r.departures):
                for n in _names(d):
                    assert n in res.record["streams"] or n.endswith("from an earlier run"), (r.key, n, res.record.get("streams"))
    return res


def _by_key(res, ch="L"):
    """{key: the signals its departure names, [] with none} for the readings that are no dash."""
    return {r.key: [n for d in _said(r.departures) for n in _names(d)]
            for r in res.readings if r.channel in (ch, "") and not r.is_dash}


# ---- a whole run ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("meas", ["dac", "noise", "lowlevel"])
def test_every_reading_of_a_whole_dsd_run_says_that_its_streams_are_over_the_limit(native, tmp_path, monkeypatch, meas):
    monkeypatch.setattr(RUN, "DSD_WAIT_S", 1.0)
    monkeypatch.setattr(T, "DSD_MOD_LIMIT", 1 / 28)              # (every stream is over it, silence and all)
    _, res = _APP._demo(tmp_path, meas, _APP._settings(acquisitionS=0.25))
    d = json.loads(json.dumps(res["dac"]))
    assert d["record"]["dsd"] and not any(e["streamFigures"]["limitsOk"]["peakModulation"]
                                          for e in d["record"]["dsd"].values())
    seen = {}
    for r in d["results"]:
        for x in r["readings"]:
            if x["value"] is None:
                continue
            n = len(_said(x.get("departures") or []))
            assert n == (0 if x["key"] in NOT_ON_A_DSD_STREAM else 1), (r["procedure"], x["key"], x.get("departures"))
            seen.setdefault(r["procedure"], set()).add(x["key"])
    if meas == "dac":
        assert seen["path.dop"] == {"dopThdnDb"} and seen["path.continuity"] == {"smallestSlipNs"}, seen
        assert {"clockPpm", "clockDrift", "clockSigma", "clockDriftOverTime"} <= seen["lowlevel.x18_clock"], seen
        assert "pcmAfterDsd" in seen["dsd.s11_lock"]
    else:
        assert "smallestSlipNs" in seen["path.continuity"] and len(seen) >= 4, seen


# ---- the procedures outside dac.meas.dsd: the streams that entered the figure ---------------------------------------------

def test_the_dop_check_names_the_tone_it_judged(clean):
    parts = {n: clean[n] for n in ("dsd:t0", "dsd:t20", "pcm:t0")}
    assert _by_key(_run("path.dop", parts, ("dsd:t20",))) == {"dopThdnDb": ["dsd:t20"]}
    assert _by_key(_run("path.dop", parts, ("dsd:t0",))) == {"dopThdnDb": []}


def test_the_clock_names_the_part_it_was_read_from(clean):
    parts = {n: clean[n] for n in ("dsd:t0", "dsd:t20")}
    head = _by_key(_run("lowlevel.x18_clock", parts, ("dsd:t0", "dsd:t20")), "")
    one = head["clockPpm"]
    assert len(one) == 1 and head["clockDrift"] == one
    other = [n for n in parts if n not in one]
    assert _by_key(_run("lowlevel.x18_clock", parts, other), "")["clockPpm"] == []


def test_a_borrowed_clock_fit_is_said_of_the_stream_it_was_made_from(clean):
    def timed_by(part, how):
        return dataclasses.replace(part, capture=dataclasses.replace(part.capture, meta=dict(part.capture.meta, analysis=how)))
    parts = {"dsd:t0": clean["dsd:t0"], "dsd:t60": timed_by(clean["dsd:t60"], {"fit": "session", "fitFrom": "dsd:t0"})}
    times = {n: dataclasses.replace(p, capture=dataclasses.replace(p.capture, meta=dict(p.capture.meta, atS=float(i))))
             for i, (n, p) in enumerate(parts.items())}
    for over, want in (("dsd:t0", ["dsd:t0"]), ("dsd:t60", [])):
        assert _by_key(_run("lowlevel.x18_clock", times, (over,)), "")["clockDriftOverTime"] == want
        head = _by_key(_run("lowlevel.x18_clock", dict(reversed(list(parts.items()))), (over,)), "")
        assert head["clockPpm"] == head["clockDrift"] == want
    # and the note names both: the part whose clock it is, and the one its fit was made from
    for name, said in (("dsd:t60", "Read from part dsd:t60, which was timed with the clock fit from part dsd:t0."), ("dsd:t0", "Read from part dsd:t0.")):
        res = _run("lowlevel.x18_clock", {name: parts[name], **parts}, ())
        notes = [r.notes[0] for r in res.readings if r.key in ("clockPpm", "clockDrift")]
        assert len(notes) == 2 and all(n.endswith(said) for n in notes), (name, notes)
    # a fit of its own: its own stream
    own = {"dsd:t60": timed_by(clean["dsd:t60"], {"fit": "own"})}
    assert _by_key(_run("lowlevel.x18_clock", own, ("dsd:t60",)), "")["clockPpm"] == ["dsd:t60"]


def _at(part, at, how=None):
    """The part with its time in the run, and how its clock was fitted."""
    meta = {k: v for k, v in part.capture.meta.items() if k != "atS"}
    meta.update({} if at is None else {"atS": float(at)}, **({"analysis": how} if how else {}))
    return dataclasses.replace(part, capture=dataclasses.replace(part.capture, meta=meta))


def _clock_notes(parts):
    res = _run("lowlevel.x18_clock", parts, ())
    return {r.key: " ".join(r.notes) for r in res.readings}, {r.key: r.value for r in res.readings}


def test_the_drift_over_the_run_names_the_parts_its_slope_was_read_from(clean):
    lent = {"fit": "session", "fitFrom": "dsd:t0"}
    parts = {"dsd:t20": _at(clean["dsd:t20"], None), "dsd:t0": _at(clean["dsd:t0"], 0.0), "dsd:t60": _at(clean["dsd:t60"], 9.0, lent),
             "pcm:t0": _at(clean["pcm:t0"], 4.0)}
    said, value = _clock_notes(parts)
    # the first part gives the offset, the drift within the record and the scatter; it has no time, so it is not in the slope
    head = said["clockPpm"]
    assert head.endswith("Read from part dsd:t20.") and said["clockDrift"] == said["clockSigma"] == head
    drift = said["clockDriftOverTime"]
    assert value["clockDriftOverTime"] is not None
    assert drift.startswith("Relative to the analyzer's clock, whose accuracy is unknown. ")
    assert drift.endswith(" This is the slope of the clock offset over time, from part dsd:t0, part pcm:t0 and part dsd:t60. "
                          "The clock fit from part dsd:t0 was also used to time part dsd:t60."), drift
    # a first part without a time is not in it
    parts["dsd:t0"] = _at(clean["dsd:t0"], None)
    drift = _clock_notes(parts)[0]["clockDriftOverTime"]
    assert "over time, from part pcm:t0 and part dsd:t60. The clock fit from part dsd:t0 was also used to time" in drift, drift
    # each timed by its own lines: nothing is said of another part's fit
    parts = {n: _at(clean[n], i) for i, n in enumerate(("dsd:t0", "dsd:t20"))}
    drift = _clock_notes(parts)[0]["clockDriftOverTime"]
    assert drift.endswith("over time, from part dsd:t0 and part dsd:t20.") and "clock fit" not in drift


def test_the_scatter_of_a_borrowed_fit_names_the_part_the_fit_was_made_from(clean):
    parts = {"dsd:t60": _at(clean["dsd:t60"], None, {"fit": "session", "fitFrom": "dsd:t0"}), "dsd:t0": clean["dsd:t0"]}
    said, _ = _clock_notes(parts)
    assert said["clockSigma"] == said["clockPpm"] and said["clockSigma"].endswith("which was timed with the clock fit from part dsd:t0.")


def test_readings_of_the_gain_are_named_by_their_number_and_many_as_a_span():
    from dac.meas import lowlevel as LL
    assert LL._parts_said(["stab:0"]) == "reading 1"
    assert LL._parts_said(["stab:0", "stab:1"]) == "reading 1 and reading 2"
    assert LL._parts_said([f"stab:{k}" for k in range(60)]) == "readings 1 to 60"
    assert LL._parts_said(["stab:0", "stab:1", "stab:2", "stab:4", "t20"]) == "readings 1 to 3, reading 5 and part t20"


def test_the_analysis_says_which_part_a_borrowed_fit_was_made_from(native, tmp_path, monkeypatch):
    from app import dacanalyse as DA
    monkeypatch.setattr(RUN, "DSD_WAIT_S", 1.0)
    own = RUN._own_fit

    def refused(capture, span, rate, lines, info, *a):
        if capture.spec.fmt == "dsd" and capture.spec.level == -60.0:
            info["why"].append("Its own lines could not time the DAC's clock")
            return None
        fit = own(capture, span, rate, lines, info, *a)
        info["unresolvedHz"] = []       # (as with a tone off the USB frame rates: only then is a fit carried on)
        return fit
    monkeypatch.setattr(RUN, "_own_fit", refused)
    _APP._demo(tmp_path, "dac", _APP._settings(acquisitionS=0.25))
    how = {got[0].name: got[0].capture.meta["analysis"] for got in DA._CACHE.values()}
    assert how["dsd:t60"]["fit"] == "session", how["dsd:t60"]
    src = how["dsd:t60"]["fitFrom"]
    assert src != "dsd:t60" and how[src]["fit"] == "own" and "fitFrom" not in how[src]


@pytest.mark.parametrize("fault", [None, "slip", "glitch"])
def test_the_part_a_fit_was_borrowed_from_is_always_among_the_parts_the_clock_is_read_from(native, tmp_path, monkeypatch, fault):
    """A record that slipped or holds a glitch lends no fit, and only such a record is left out of what a procedure is
    given: so the part named as the fit's source is there, with its own stream."""
    from app import dacanalyse as DA
    from dac import meas as MEAS
    monkeypatch.setattr(RUN, "DSD_WAIT_S", 1.0)
    own_fit, blocks, run, given, lenders = RUN._own_fit, DA._block_check, MEAS.run, [], []

    def refused(capture, span, rate, lines, info, *a):
        if capture.spec.fmt == "dsd" and capture.spec.level == -60.0:
            info["why"].append("Its own lines could not time the DAC's clock")
            return None
        fit = own_fit(capture, span, rate, lines, info, *a)
        info["unresolvedHz"] = []       # (as with a tone off the USB frame rates: only then is a fit carried on)
        return fit

    def flagged(part, single):
        rep = blocks(part, single)
        if part.name.startswith("dsd:") and part.capture.spec.level != -60.0 and (part.capture.meta.get("analysis") or {}).get("fit") == "own":
            lenders.append(part.name)
            if fault and lenders[0] == part.name:                    # (the first that could lend its fit broke)
                part.blocks = dict(part.blocks or {}, word="failed", flagged=[{"kind": fault, "block": 1, "stepS": 1e-5 if fault == "slip" else None,
                                                                              "words": "planted"}])
        return rep

    def seen(name, inp):
        if name == "lowlevel.x18_clock":
            given.append(inp.parts)
        return run(name, inp)
    monkeypatch.setattr(RUN, "_own_fit", refused)
    monkeypatch.setattr(DA, "_block_check", flagged)
    monkeypatch.setattr(MEAS, "run", seen)
    _APP._demo(tmp_path, "dac", _APP._settings(acquisitionS=0.25))
    first = lenders[0]
    assert len(given) == (2 if fault else 1) and first in given[0] and (fault is None or first not in given[1]), (first, [list(g) for g in given])
    for parts in given:
        lent = {n: p.capture.meta["analysis"].get("fitFrom") for n, p in parts.items() if (p.capture.meta.get("analysis") or {}).get("fit") == "session"}
        assert "dsd:t60" in lent and all(src in parts for src in lent.values()), (lent, list(parts))
        assert fault is None or first not in lent.values(), lent


def test_a_part_kept_for_two_runs_names_the_fit_each_borrowed(native, tmp_path, monkeypatch):
    """The analysed parts are kept and shared. Two donors whose fits are equal must not end up in one part."""
    from app import dacanalyse as DA
    seen = []

    class Got(Exception):
        pass
    monkeypatch.setattr(DA, "_CACHE", type(DA._CACHE)())
    monkeypatch.setattr(DA, "_block_check", lambda part, single: (None, "not asked"))
    monkeypatch.setattr(DA, "_sent", lambda *a, **k: type("Sent", (), {"digest": "d"})())
    monkeypatch.setattr(DA, "_rebuild_notes", lambda part, entry, notes, checks, ok: notes.append(part.capture.meta["analysis"]["fitFrom"]))

    def analyse_part(name, sent, cap, fit=None, **kw):
        cap.meta["analysis"] = {"fit": "session"}
        return M.Part(name=name, spec=cap.spec, sent=sent, capture=cap)
    monkeypatch.setattr(RUN, "analyse_part", analyse_part)
    sp = M.spec("sine", 2822400, bits=1, fmt="dsd", level=-60.0, freq=1000.0)
    raw = type("Raw", (), {"arrays": {"a:L": np.zeros(8), "a:R": np.zeros(8)}, "fs": 192000})()
    entry = {"name": "a", "spec": sp.to_json(), "range": 0, "digest": "d", "meta": {}}
    fit = F.unity(192000, 2822400)
    for donor in ("one", "two", "one"):
        notes = []
        part, _ = DA._analysed(raw, entry, fit, False, None, "", notes, [], "", fallback_of=donor)
        seen.append((part, notes))
        assert notes == [donor]
    assert [p.capture.meta["analysis"]["fitFrom"] for p, _ in seen] == ["one", "two", "one"]
    assert seen[0][0] is seen[2][0] and seen[0][0] is not seen[1][0]


# ---- the DSD measurements ------------------------------------------------------------------------------------------------

def test_s7_and_s8_and_s13(native, streams):
    pl = _MEAS.Player(_MEAS._dac())
    f = {f"dsd:f:{x}": pl.part(f"dsd:f:{x}", _MEAS._dsd("sine", -20.0, float(x))) for x in (1000, 4000)}
    got = _by_key(_run("dsd.s7_response", f, ("dsd:f:4000",)))
    assert got == {"response:1000": [], "response:4000": ["dsd:f:4000"]}
    got = _by_key(_run("dsd.s7_response", f, ("dsd:f:1000",)))
    assert got == {"response:1000": ["dsd:f:1000"], "response:4000": ["dsd:f:1000"]}
    # the reference is another part of the run: named, and in the record
    f2 = {"dsd:t20": pl.part("dsd:t20", streams["dsd:t20"]), "dsd:f:4000": f["dsd:f:4000"]}
    assert _by_key(_run("dsd.s7_response", f2, ("dsd:t20",))) == {"response:4000": ["dsd:t20"]}

    dac = _MEAS._dac()
    dac.final_stages.append(_MEAS._cubic_stage(c2=2e-3, c3=2e-3))
    pl = _MEAS.Player(dac)
    pairs = {f"dsd:pair:{n}": pl.part(f"dsd:pair:{n}", _MEAS._dsd("pair", -1.0, None, name=n, seconds=s))
             for n, s in (("hf", _MEAS.RENDER_S), ("mod", 1.15))}
    got = _by_key(_run("dsd.s8_pairs", pairs, ("dsd:pair:hf",)))
    assert got["diffFreq"] == ["dsd:pair:hf"] and got["modDist"] == [], got

    two = {"dsd:t0": pl.part("dsd:t0", streams["dsd:t0"]),
           "dsd:profile2:t0": pl.part("dsd:profile2:t0", streams["dsd:t0:hl"])}
    got = _by_key(_run("dsd.s13_whose", two, ("dsd:profile2:t0",)))
    assert got["whose:h3"] == ["dsd:profile2:t0"], got


def test_the_mute_reading_names_the_reference_only_where_something_was_taken_off(noisy, clean):
    parts = dict(noisy[False], **{"dsd:t0": clean["dsd:t0"]})
    got = _by_key(_run("dsd.s4_dynamic_range", parts, ("dsd:t0",)))
    assert got["silenceUnderZero"] == ["dsd:t0"]                     # the stream's own noise, in that output's volts
    assert got["idleNoise"] == ["dsd:t0"] and got["idleNoiseSent"] == ["dsd:t0"]      # its standing uses them
    assert got["idleNoiseSilence"] == []
    got = _by_key(_run("dsd.s4_dynamic_range", parts, ("dsd:silence",)))
    assert got["silenceUnderZero"] == ["dsd:silence"] and got["idleNoise"] == []


def test_the_mute_reading_names_no_reference_where_nothing_was_taken_off(noisy, clean, monkeypatch):
    monkeypatch.setattr(D, "_stream_noise_db_sacd", lambda *a, **k: None)
    parts = dict(noisy[False], **{"dsd:t0": clean["dsd:t0"]})
    got = _by_key(_run("dsd.s4_dynamic_range", parts, ("dsd:t0",)))
    assert got["silenceUnderZero"] == [] and got["idleNoise"] == []


def test_the_filter_names_the_silence_capture_only_where_it_was_taken_off(clean):
    parts = {n: clean[n] for n in ("dsd:t0", "dsd:zero", "dsd:silence")}
    got = _by_key(_run("dsd.s6_filter", parts, ("dsd:silence",)))
    assert got and all(v == ["dsd:silence"] for v in got.values()), got
    lost = parts["dsd:silence"]
    parts["dsd:silence"] = dataclasses.replace(lost, capture=dataclasses.replace(lost.capture, overloaded=True))
    got = _by_key(_run("dsd.s6_filter", parts, ("dsd:silence",)))
    assert got and not any(got.values()), got


def test_each_dsd_procedures_record_holds_the_streams_it_can_name(clean):
    parts = {n: clean[n] for n in ("dsd:t0", "dsd:t20", "dsd:t60", "dsd:zero", "dsd:silence", "dsd:pol", "pcm:t0")}
    dsd = [n for n in parts if n.startswith("dsd:")]
    for proc in _MEAS.PROCEDURES:
        res = _run(f"dsd.{proc}", parts, dsd)                        # (_run holds the names against the record)
        if any(_said(r.departures) for r in res.readings):
            assert res.record["streams"], proc


# ---- an output level of an earlier run ------------------------------------------------------------------------------------

def test_an_output_saved_with_a_stream_over_the_limit_says_so_in_a_later_run(clean):
    ref = {"dsd:t0": clean["dsd:t0"], "pcm:t0": clean["pcm:t0"]}
    later = {n: clean[n] for n in ("dsd:zero", "dsd:silence")}
    kept = json.loads(json.dumps(_run("dsd.s1_reference", ref, ("dsd:t0",)).record))
    assert kept[D.SACD_SIGNAL_RECORD]["L"]["signal"] == "dsd:t0"
    got = _by_key(_run("dsd.s5_ultrasonic", later, (), record=kept))
    assert got["ultra40to100k"] == ["dsd:t0 from an earlier run"] and got["ultra40to100kSent"] == []
    # a level of an earlier run read once more is saved with what it said
    res = D._sacd_part(_MEAS._inp(later, record=kept), "R")
    assert D._peak_saved(res) == kept[D.SACD_SIGNAL_RECORD]["R"]
    # saved with a stream within the limit, or by an older version: nothing is said
    fine = _run("dsd.s1_reference", ref, ()).record
    assert D.SACD_SIGNAL_RECORD not in fine
    old = {k: v for k, v in kept.items() if k != D.SACD_SIGNAL_RECORD}
    for rec in (fine, old):
        assert not any(_by_key(_run("dsd.s5_ultrasonic", later, (), record=rec)).values())


@pytest.mark.parametrize("scale", [{"gainDbVfsByChannel": {"L": 6.0, "R": 6.0}, "gainBasisRange": 12},
                                   {"l2VByChannel": {"L": 2.0, "R": 2.0}, "l2BasisRange": {"L": 12, "R": 12, "": 12}}])
def test_a_saved_output_stands_in_for_a_tone_that_cannot_be_read(clean, scale):
    # this run's own 1 kHz tone cannot be read, and PCM full scale is a level the DAC check saved: S1 gives the saved
    # output against it, marked with the earlier run's stream (it once asked that stream for its capture)
    kept = json.loads(json.dumps(_run("dsd.s1_reference", {n: clean[n] for n in ("dsd:t0", "pcm:t0")}, ("dsd:t0",)).record))
    dead = {"dsd:t0": dataclasses.replace(clean["dsd:t0"], grid=None)}
    given = {"l2_v": 2.0, "l1_dbfs": 0.0} if "l2VByChannel" in scale else {}
    res = _run("dsd.s1_reference", dead, (), record={**kept, **scale}, **given)
    got = _by_key(res)
    assert got["sacdV"] == got["dsdOffsetDb"] == ["dsd:t0 from an earlier run"], [(r.key, r.reason) for r in res.readings]
    v = {r.key: r.value for r in res.readings if r.channel == "L"}
    assert v["sacdV"] == pytest.approx(kept["sacdVByChannel"]["L"])
    assert v["dsdOffsetDb"] == pytest.approx(D._db20(v["sacdV"] / (2.0 if given else 10.0 ** (6.0 / 20.0))), abs=1e-6)


def _stream_notes(res, ch="L"):
    """What S1's output says of the stream it was read on, by its notes."""
    ns = res.reading("sacdV", ch).notes
    return [n for n in ns if n.startswith(("the stream's own tone", "profile "))]


def test_the_outputs_notes_describe_the_stream_it_was_read_on(clean):
    parts = {"dsd:t0": clean["dsd:t0"], "dsd:t20": clean["dsd:t20"]}
    zero, own = _stream_notes(_run("dsd.s1_reference", parts, ())), _stream_notes(_run("dsd.s1_reference", {"dsd:t20": clean["dsd:t20"]}, ()))
    assert len(zero) == len(own) == 2 and zero != own and "asked 0 dB SA-CD" in zero[0] and "asked −20 dB SA-CD" in own[0], (zero, own)
    # the first tone is there and cannot be read: the output is read on the next, and so are its notes
    parts["dsd:t0"] = dataclasses.replace(clean["dsd:t0"], grid=None)
    res = _run("dsd.s1_reference", parts, ())
    for ch in "LR":
        assert "scaled from dsd:t20" in res.reading("sacdV", ch).notes[0]
    assert _stream_notes(res) == own


def test_an_output_of_an_earlier_run_is_not_given_the_level_or_profile_of_this_runs_unread_tone(clean):
    ref = {n: clean[n] for n in ("dsd:t0", "pcm:t0")}
    dead = {"dsd:t0": dataclasses.replace(clean["dsd:t0"], grid=None)}
    for over in ((), ("dsd:t0",)):
        saved = json.loads(json.dumps(_run("dsd.s1_reference", ref, over).record))
        res = _run("dsd.s1_reference", dead, (), record=saved)
        got = res.reading("sacdV", "L")
        assert got.value == pytest.approx(saved["sacdVByChannel"]["L"]) and "from an earlier reading" in got.notes[0]
        assert _stream_notes(res) == [] and len(got.notes) == 3, got.notes


def test_the_run_keeps_what_the_output_was_read_with_and_drops_it_with_the_output():
    from app import dacanalyse as DA
    from dac.model import Result, dash
    assert D.SACD_SIGNAL_RECORD in DA.DSD_RECORD_KEYS
    sig = {"signal": "dsd:t0", "peakModulation": 22 / 28, "peakModulationWhole": 22 / 28}
    res = Result(procedure="dsd.s1_reference", readings=[dash("sacdV", "", "V", "gone", channel="L")],
                 record={"sacdV": 1.0, "sacdVByChannel": {"L": 1.0, "R": 1.1}, D.SACD_SIGNAL_RECORD: {"L": sig, "R": sig}})
    DA._dsd_levels_dashed(res)
    assert res.record["sacdVByChannel"] == {"R": 1.1} and res.record[D.SACD_SIGNAL_RECORD] == {"R": sig}


def test_the_document_says_what_the_records_hold():
    from pathlib import Path
    text = " ".join((Path(__file__).resolve().parents[1] / "docs" / "api.md").read_text(encoding="utf-8").split())
    at = text.index("**A DSD stream over the peak modulation limit.**")
    said = text[at:at + 2600]
    assert D.SACD_SIGNAL_RECORD in said and "from an earlier run" in said and "path.continuity" in said, said


def test_a_signal_of_an_earlier_rate_is_not_this_runs_of_the_same_name(clean):
    """S10 gives an earlier run's figure at another rate with its departure as that run wrote it; the streams in its record
    are this run's alone, and the document says so."""
    from pathlib import Path
    ref = {n: clean[n] for n in ("dsd:t0", "pcm:t0")}
    earlier = D.merge_rates([json.loads(json.dumps(D.rate_figures([_run("dsd.s1_reference", ref, ("dsd:t0",))], 5644800)))])
    res = D.s10_rates(_MEAS._inp(ref, record={"dsdRates": earlier}))
    got = _by_key(res)
    assert got["rates:5644800:sacdV"] == ["dsd:t0"] and got["rates:2822400:sacdV"] == [], got
    assert list(res.record["streams"]) == ["dsd:t0"]
    assert res.record["streams"]["dsd:t0"]["digest"] == clean["dsd:t0"].sent.digest
    assert res.record["streams"]["dsd:t0"]["figures"]["peakModulation"] <= T.DSD_MOD_LIMIT
    table = res.record["dsdRatesTable"]
    assert table["5644800"]["earlier"] is True and "earlier" not in table["2822400"]
    text = " ".join((Path(__file__).resolve().parents[1] / "docs" / "api.md").read_text(encoding="utf-8").split())
    said = text[text.index("**A DSD stream over the peak modulation limit.**"):][:2600]
    assert "so of every signal such an entry can name" not in said
    assert "belongs to the earlier run, at that run's rate, and not to this run, even if this run has a signal with the same name. `streams` does not include it" in said, said
