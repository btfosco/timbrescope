"""The comparison of harmonics on two input ranges where nothing stood over the noise (the check `ranges`, reason
`under-noise`) is a quiet outcome (the owner's decision of 11 December 2026): listed among the checks as noted, in its
own words; no notice, not counted as inconclusive, no flag under the title, no "with caveats" in Run history, the report
or the CSV. A run kept by an earlier version that stored it as inconclusive is shown so by its reason code, its file
unchanged; every other outcome of the check is as it was. A new run stores it quiet: its line in the run's checks is
"ok", outcome "noted"."""
import gzip
import json
from pathlib import Path

import pytest

from app import dacanalyse as DA
from app import engine as E
from app import present as PR
from dac import model as DM
from dac import names as NM

FX = Path(__file__).parent / "fixtures" / "present"


def fixture(name):
    return json.load(gzip.open(FX / name, "rt", encoding="utf-8"))


def got(r):
    return {"results": r["results"], "verdict": r.get("verdict"), "runId": "r0001", "appVersion": r.get("appVersion"),
            "settings": r.get("settings")}


def ranges_members(p):
    return [k for k in p["checks"] if k.get("family") == "ranges"]


@pytest.mark.parametrize("name,page", [("words_wc_thd.json.gz", "thd"), ("words_wd_thd.json.gz", "thd"),
                                       ("words_wc_tvl.json.gz", "tvl"), ("ux_f.json.gz", "thd"),
                                       ("words_wc_thd.json.gz", "dac")])
def test_nothing_over_the_noise_on_two_ranges_is_listed_as_noted_and_raises_nothing(name, page):
    r = fixture(name)
    p = PR.present(page, got(r))
    ms = ranges_members(p)
    quiet = [k for k in ms if k.get("reason") == "under-noise"]
    assert quiet, [k.get("reason") for k in ms]
    for k in quiet:
        assert (k["label"], k["labelWord"], k["verdict"]) == ("noted", "noted", "noted"), k
        assert k["cell"] == NM.QUIET[("ranges", "under-noise")]["cell"]
    # every other outcome of the check as it was: its own label (on the check page, the word the run stored)
    for k in ms if page != "dac" else ():
        if k.get("reason") not in ("under-noise", None, NM.SEVERAL):
            assert k["label"] == NM.REASONS[k["reason"]]["label"] or k["verdict"] == "failed", k
    rows = p["checkTable"]["run"] + p["checkTable"]["tone"]
    row = next(x for x in rows if x["family"] == "ranges")
    for c in (row.get("cells") or {}).values():
        if c["cell"] == NM.QUIET[("ranges", "under-noise")]["cell"]:
            assert c["label"] == "noted"
    # no notice, no flag of it; it is not among those counted inconclusive
    ids = {k["id"] for k in quiet}
    for n in p["notices"]:
        assert not (set(n.get("rows") or []) & {row["id"]} and row["label"] == "noted"), n
    assert not any("two ranges" in f["text"].lower() or "harmonics below noise" in f["text"] for f in p["flags"]), p["flags"]
    assert ids


def test_a_run_whose_only_shortfall_is_this_is_measured_cleanly_on_the_checks_line():
    r = fixture("words_wc_thd.json.gz")
    p = PR.present("thd", got(r))
    row = next(x for x in p["checkTable"]["run"] + p["checkTable"]["tone"] if x["family"] == "ranges")
    assert "inconclusive" in p["checkTable"]["counts"]            # (the t1 tone's drift: inconclusive as it was)
    assert row["cells"]["t0"]["label"] == "noted" and row["cells"]["t1"]["label"] == "inconclusive"


def test_run_history_the_report_and_a_new_runs_flags_leave_it_out():
    r = fixture("words_wc_thd.json.gz")
    texts = [f["text"] for f in E.run_flags("thd", r["results"])]
    assert not [t for t in texts if t.startswith("K2 two ranges") and " not shown: " in t], texts
    assert [t for t in texts if t.startswith("K2 two ranges (t1) cannot tell")]      # the drift stays
    # the flags an earlier version stored with the run: shown without it, by its reason code
    kept = E.shown_flags(r["flags"], r["results"])
    assert len(kept) == len(r["flags"]) - 3 and not [f for f in kept if " not shown: " in f["text"]]
    assert E.shown_flags(r["flags"], None) == r["flags"]          # (nothing to read its reason from: as stored)


def test_a_new_run_stores_it_quiet():
    pc = DM.PathCheck("K2 two ranges (t0)", "not shown", "L: no harmonic stood over the noise.",
                      {"channels": {"L": {"harmonics": {"2": _h()}}}}).why(*DM.check_why("not shown", [("L", "not shown", "under-noise")]))
    other = DM.PathCheck("K2 two ranges (t1)", "cannot tell", "L: the DAC moved.", {}).why(
        *DM.check_why("cannot tell", [("L", "cannot tell", "moved")]))
    res = DM.Result(procedure="checks.k2_ranges")
    res.checks += [pc, other]
    out = DA._checks([res], {}, None, [], [])
    assert out[0]["level"] == "ok" and out[0]["outcome"] == "noted" and out[0]["reason"] == "under-noise"
    assert out[1]["level"] == "warn" and "outcome" not in out[1]
    # the same reason of another check is no quiet outcome
    assert not NM.quiet("clock", "under-noise") and NM.quiet("ranges", "under-noise")


def test_run_history_in_the_window_shows_a_kept_run_without_it(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("DAC")
        r = fixture("words_wc_thd.json.gz")
        info = c.session.add_run("thd", r["settings"], E.Raw("thd", 48000, {}), r["results"], r.get("verdict"),
                                 {"appVersion": r["appVersion"]})
        # (as an earlier version kept it: its flags in its record and in the project's list)
        p = Path(c.session.path) / "runs" / f"{info['id']}.json"
        rec = json.loads(p.read_text(encoding="utf-8"))
        rec["flags"] = r["flags"]
        rec.pop("flagsMore", None)                     # (kept before 0.31.0: no flags past the six)
        p.write_text(json.dumps(rec), encoding="utf-8")
        c.session.data["runs"][-1]["flags"] = r["flags"]
        before = p.read_bytes()
        shown = next(x for x in c.state()["runs"] if x["id"] == info["id"])
        assert not [f for f in shown["flags"] if " not shown: " in f["text"]] and len(shown["flags"]) == len(r["flags"]) - 3
        assert c.session.data["runs"][-1]["flags"] == r["flags"] and p.read_bytes() == before     # nothing rewritten
    finally:
        c.shutdown()


@pytest.mark.parametrize("words", [
    "L: none of the signal played was on this input at 3 of 10 steps, so the sweep's worst isn't known and L is not judged.",
    "R: none of the signal played was on this input at 3 of 10 steps, so the sweep's worst isn't known and R is not graded.",
    "L: nothing came back on it, so L is not judged.", "R: nothing came back on it, so R is not graded."])
def test_an_imd_sweep_s_not_judged_sentence_is_the_not_judged_check_whatever_its_joining_word(words):
    """0.26.0 left this: "… and R is not judged." (and an earlier run's "… not graded.") was read as a note kept with the
    run; it is the not-judged check, named as the other not-judged sentences are (0.27.0)."""
    assert NM.unnamed_check("imd", {"text": words, "level": "warn"}) == ("imd.ungraded", "ungraded")


# -- the fix round: by the evidence, not by the reason code alone ---------------------------------------------------------

def _k2(word, reason, reasons, channels):
    return {"name": "K2 two ranges (t0)", "word": word, "detail": "L: …", "reason": reason, "reasons": reasons,
            "figures": {"range": 0, "second": {}, "upRange": 6, "channels": channels}}


def _h(seen=False, differs=False, low=-130.0, up=-128.0, noise=-110.0):
    return {"seen": seen, "differs": differs, "dbc": low, "difference": {"lowDbc": low, "upDbc": up, "noiseDbc": noise, "dbc": -140.0}}


def test_nothing_stood_over_the_noise_only_where_neither_range_shows_a_harmonic():
    """(B1) a harmonic buried on the lower range and 35 dB over the noise one range up is no "nothing above the
    noise": the outcome stays as kept."""
    quiet = _k2("not shown", "under-noise", {"L": "under-noise", "R": "under-noise"}, {"L": {"harmonics": {"2": _h()}}, "R": {"harmonics": {"2": _h()}}})
    assert NM.ranges_outcome(quiet) == "noted"
    loud = _k2("not shown", "under-noise", {"L": "under-noise", "R": "under-noise"},
               {"L": {"harmonics": {"2": _h(differs=True, up=-75.0)}}, "R": {"harmonics": {"2": _h()}}})
    assert NM.ranges_outcome(loud) is None
    old = dict(quiet, reasons=None)                              # (a record without its members: as kept)
    assert NM.ranges_outcome(old) is None
    assert NM.ranges_outcome(dict(quiet, figures={})) is None


def test_a_channel_with_nothing_to_compare_is_no_reservation_about_the_other():
    """(B3) L compared and confirmed, R with nothing over the noise: the check is confirmed."""
    c = _k2("not shown", "under-noise", {"R": "under-noise"}, {"L": {"harmonics": {"2": _h(seen=True, low=-80.0)}}, "R": {"harmonics": {"2": _h()}}})
    assert NM.ranges_outcome(c) == "confirmed"


def test_a_stored_failure_or_inconclusive_with_that_reason_is_never_quiet():
    """(B2) only the outcome the evidence makes quiet: a check kept "cannot tell" (or "failed") with that reason keeps
    its word, its flag, and a new run keeps its line a warning."""
    for word in ("cannot tell", "failed"):
        c = _k2(word, "under-noise", {"L": "under-noise"}, {"L": {"harmonics": {"2": _h()}}})
        assert NM.ranges_outcome(c) is None
    pc = DM.PathCheck("K2 two ranges (t0)", "cannot tell", "L: no harmonic stood over the noise.", {}).why(
        "under-noise", {"L": "under-noise"})
    res = DM.Result(procedure="checks.k2_ranges")
    res.checks.append(pc)
    assert DA._checks([res], {}, None, [], [])[0]["level"] == "warn"
    results = {"dac": {"results": [{"procedure": "checks.k2_ranges", "checks": [pc.to_json()]}]},
               "checks": [{"level": "warn", "reason": "under-noise", "text": "K2 two ranges (t0) cannot tell: L: no harmonic stood over the noise."}]}
    assert [f["text"] for f in E.run_flags("thd", results)] == ["K2 two ranges (t0) cannot tell: L: no harmonic stood over the noise."]


def test_a_tone_with_nothing_to_compare_does_not_outrank_a_confirmed_one():
    """(B3) one tone with nothing over the noise beside a confirmed one: the row is confirmed, the checks line has no
    "noted" of it; only where nothing anywhere could be compared is the check the note."""
    import copy
    r = fixture("words_wc_thd.json.gz")
    res = copy.deepcopy(r["results"])
    for p in res["dac"]["results"]:
        if p.get("procedure") != "checks.k2_ranges":
            continue
        keep = [k for k in p["checks"] if k["name"] in ("K2 two ranges (t0)", "K2 two ranges (t20)")]
        assert len(keep) == 2
        keep[1]["word"], keep[1]["reason"], keep[1]["reasons"] = "confirmed", None, {}
        p["checks"] = keep
    p = PR.present("thd", dict(got(r), results=res))
    row = next(x for x in p["checkTable"]["run"] + p["checkTable"]["tone"] if x["family"] == "ranges")
    assert row["label"] == "confirmed" and row["cells"]["t0"]["label"] == "noted" and row["cells"]["t20"]["label"] == "confirmed", row


def _only_this(r):
    """words_wc_thd made a run whose only shortfall is the two-ranges check with nothing to compare at three tones: the
    other checks left out, its kept lines and flags the three of it, as 0.26.0 kept them."""
    import copy
    r = copy.deepcopy(r)
    res = r["results"]
    for p in res["dac"]["results"]:
        if p.get("procedure") == "checks.k2_ranges":
            p["checks"] = [k for k in p["checks"] if NM.ranges_outcome(k) == "noted"]
        else:
            p["checks"] = []
    lines = [c for c in res["checks"] if c.get("reason") == "under-noise" and c["text"].startswith("K2 two ranges")]
    assert len(lines) == 3
    res["checks"] = lines
    r["flags"] = [{"level": "warn", "code": "check", "text": c["text"]} for c in lines]
    return r


def test_quiet_in_every_place_for_a_kept_run_and_a_new_one(tmp_path):
    """(B4) one kept run (its lines "warn", its flags kept) and one new run (its lines "ok", "noted", no flag) whose
    only shortfall is this: the checks line, the flag under the title, Run history's card, the DAC check page's summary,
    the report's run line (engine.shown_flags), the CSV, runs side by side and a sequence step's result: no caveat, no
    warning, no "inconclusive"."""
    import csv, io
    from app import readings as RD
    from app.controller import Controller
    from app.store import Store
    from app import reanalyse as RA
    kept = _only_this(fixture("words_wc_thd.json.gz"))
    new = json.loads(json.dumps(kept))
    for c in new["results"]["checks"]:
        c.update(level="ok", outcome="noted")
    new.pop("flags")
    assert E.run_flags("thd", new["results"]) == [] and E.run_flags("thd", kept["results"]) == []
    assert E.shown_flags(kept["flags"], kept["results"]) == []
    # (B5) the two read alike: a run kept with "warn" analysed again to "ok" is the same
    assert RA.same_figures({"results": RA.as_read(new["results"])}, {"results": RA.as_read(kept["results"])}) == []
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("DAC")
        ids = []
        for r in (kept, new):
            info = c.session.add_run("thd", r["settings"], E.Raw("thd", 48000, {}), r["results"], r.get("verdict"), {"appVersion": r["appVersion"]})
            ids.append(info["id"])
        p = Path(c.session.path) / "runs" / f"{ids[0]}.json"
        rec = json.loads(p.read_text(encoding="utf-8")); rec["flags"] = kept["flags"]; p.write_text(json.dumps(rec), encoding="utf-8")
        c.session.data["runs"][0]["flags"] = kept["flags"]
        c.session.data["recipeRuns"] = [{"id": "q0001", "steps": [{"name": "THD+N", "meas": "thd", "runId": ids[0],
                                                                    "checks": [{"level": "warn", "text": f["text"]} for f in kept["flags"]]}]}]
        st = c.state()
        assert all(not x.get("flags") for x in st["runs"]), [x.get("flags") for x in st["runs"]]
        assert st["recipeRuns"][0]["steps"][0]["checks"] == []
        assert c.session.data["recipeRuns"][0]["steps"][0]["checks"]                        # (kept as stored)
        for rid, r in zip(ids, (kept, new)):
            for page in ("thd", "dac"):
                pr = PR.present(page, got(dict(r, id=rid)))
                rows = pr["checkTable"]["run"] + pr["checkTable"]["tone"]
                ranges = [x for x in rows if x["family"] == "ranges"]
                assert ranges and all(x["label"] == "noted" and x.get("nothingToCompare") for x in ranges), ranges
                if page == "dac":
                    # (the check page plays its path checks from the run's record too, which this run cut down does not
                    # confirm: its summary held to the rows this test is about, every other row confirmed)
                    from app import present_check as PC
                    srows = pr["summary"]["rows"]
                    assert [x for x in srows if x.get("family") == "ranges" and x.get("nothingToCompare")]
                    alone = [dict(x, label="confirmed") if x.get("kind") == "check" and x.get("family") != "ranges" else x for x in srows]
                    assert PC._verdict(pr, r["results"], alone)["level"] == "ok"
                    assert not [f for f in pr["flags"] if "two ranges" in f["text"].lower()]
                    continue
                said = json.dumps({k: pr.get(k) for k in ("line", "flags", "notices")}, ensure_ascii=False)
                assert "inconclusive" not in said and "caveat" not in said and "two ranges" not in said.lower(), (page, said)
                assert not pr["flags"] and not pr["notices"] and pr["line"]["level"] == "ok", (pr["flags"], pr["notices"], pr["line"])
            f = tmp_path / f"{rid}.csv"
            RD.write_csv(f, "thd", dict(r, id=rid))
            rows = [x for x in csv.reader(io.StringIO(f.read_text(encoding="utf-8")))]
            assert not [x for x in rows if "Same harmonics on two input ranges" in ",".join(x) and ("inconclusive" in ",".join(x) or "not shown" in ",".join(x).split("—")[-1])], rows
        # runs side by side: the rows of this check say nothing inconclusive (the run's other checks, the stream's
        # continuity among them, keep their own words)
        side = c.compare("thd", ids, "measured")
        mine = [x for x in side.get("rows") or [] if "two input ranges" in json.dumps(x, ensure_ascii=False) or "two ranges" in json.dumps(x, ensure_ascii=False)]
        assert not [x for x in mine if "inconclusive" in json.dumps(x, ensure_ascii=False)], mine
    finally:
        c.shutdown()


def test_the_not_judged_sentence_names_the_channel_it_begins_with():
    """(D2) "L: … and R is not judged." is not the not-judged check of L."""
    assert NM.unnamed_check("imd", {"text": "L: none of the signal played was on this input at 3 of 10 steps, so the sweep's "
                                            "worst isn't known and R is not judged.", "level": "warn"}) == (None, None)


def test_a_seventh_flag_kept_past_the_six_takes_the_place_of_one_that_becomes_quiet(tmp_path, monkeypatch):
    """(0.27.0 left this) a run's six stored flags were filtered after the cut, so a seventh dropped when it was saved
    did not come back when one of the six became quiet. A new run keeps those past the six (flagsMore) and the next
    takes the place; a run kept before has none, and shows as it did (one fewer)."""
    from app.controller import Controller
    from app.store import Store
    res = {"checks": [{"level": "warn", "text": f"Check {k} says something."} for k in range(8)]}
    assert len(E.run_flags_all("noise", res)) == 8 and E.run_flags("noise", res) == E.run_flags_all("noise", res)[:6]
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Flags")
        rid = c.session.add_run("noise", {}, E.Raw("noise", 48000, {}), res, None)["id"]
        rec = c.session.run_record(rid)
        assert [f["text"] for f in rec["flags"]] == [f"Check {k} says something." for k in range(6)]
        assert [f["text"] for f in rec["flagsMore"]] == ["Check 6 says something.", "Check 7 says something."]
        monkeypatch.setattr(NM, "quiet_lines", lambda r: {"Check 2 says something.": "confirmed"})
        texts = [f["text"] for f in E.shown_flags(rec["flags"], rec["results"], rec.get("flagsMore"))]
        assert texts == [f"Check {k} says something." for k in (0, 1, 3, 4, 5, 6)]
        assert [f["text"] for f in E.shown_flags(rec["flags"], rec["results"])] == [f"Check {k} says something." for k in (0, 1, 3, 4, 5)]
        with c.lock:                                   # (as Run history lists it, where a flag may be quiet)
            assert [f["text"] for f in c._kept_flags_shown(rid, rec["flags"])] == texts
    finally:
        c.shutdown()


def test_a_sequence_step_s_warnings_follow_its_runs_to_the_trash_and_back_and_read_every_run(tmp_path):
    """(0.27.0 left this) a kept sequence step's warnings were read from its linked run and kept between polls: a run
    moved to the Trash or restored meanwhile showed the earlier reading until the project was opened again; a step of
    several runs read only the last. Each is read as it stands now, and every run of a step is read."""
    from app.controller import Controller
    from app.store import Store
    r = fixture("words_wc_thd.json.gz")
    quiet = [f for f in r["flags"] if " not shown: " in f["text"]]
    assert len(quiet) == 3
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("DAC")
        a = c.session.add_run("thd", r["settings"], E.Raw("thd", 48000, {}), r["results"], r.get("verdict"), {"appVersion": r["appVersion"]})["id"]
        b = c.session.add_run("thd", r["settings"], E.Raw("thd", 48000, {}), {"checks": []}, None, {"appVersion": r["appVersion"]})["id"]
        warn = [{"level": f["level"], "text": f["text"]} for f in quiet]
        c.session.data["recipeRuns"] = [{"id": "q1", "recipe": "x", "name": "X", "state": "done", "steps": [
            {"name": "One", "meas": "thd", "state": "done", "runId": a, "checks": list(warn)},
            {"name": "Two", "meas": "thd", "state": "done", "runId": b, "runs": [a, b], "checks": list(warn)}]}]
        steps = lambda: c.recipe_runs()[-1]["steps"]          # noqa: E731
        assert steps()[0]["checks"] == [] and steps()[1]["checks"] == []     # quiet in run a, never raised by run b
        c.delete_run(a)
        assert steps()[0]["checks"] == warn and steps()[1]["checks"] == warn  # its run in the Trash: as kept
        c.restore_run(a)
        assert steps()[0]["checks"] == [] and steps()[1]["checks"] == []
    finally:
        c.shutdown()


def test_run_history_shows_the_flag_that_takes_a_quiet_one_s_place(tmp_path, monkeypatch):
    """(review F1) six kept flags, one read quiet now and one kept past them: still six, so Run history, which replaced
    the list only when its length changed, showed the quiet flag and hid the new one. It compares the lists."""
    from app.controller import Controller
    from app.store import Store
    from dac import text as T
    r = fixture("words_wc_thd.json.gz")
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("DAC")
        rid = c.session.add_run("thd", r["settings"], E.Raw("thd", 48000, {}), r["results"], r.get("verdict"), {"appVersion": r["appVersion"]})["id"]
        rec = c.session.run_record(rid)
        six, more = rec["flags"], rec.get("flagsMore") or []
        assert len(six) == 6 and more
        gone = next(f["text"] for f in six if f["text"].startswith("K2 two ranges"))
        real = NM.quiet_lines
        monkeypatch.setattr(NM, "quiet_lines", lambda res: dict(real(res), **{T.minus(gone): "confirmed"}))
        listed = next(x for x in c.state()["runs"] if x["id"] == rid)
        texts = [f["text"] for f in listed["flags"]]
        assert gone not in texts and more[0]["text"] in texts and len(texts) == 6, texts
    finally:
        c.shutdown()
