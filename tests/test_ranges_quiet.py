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
    pc = DM.PathCheck("K2 two ranges (t0)", "not shown", "L: no harmonic stood over the noise.", {}).why(
        *DM.check_why("not shown", [("L", "not shown", "under-noise")]))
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
