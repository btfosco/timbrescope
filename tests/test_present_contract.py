"""The page's presentation of a run (app/present.py), from either source, against the frozen runs: every figure the
run's own (value, bound, interval and standing copied as three independent fields, never judged again); L and R one
figure only where every part agrees; the grade on the figure graded alone, a failed limit in the verdict line however
healthy the checks; each check once, its producer's word, an older analogue check never read as confirmed; the
standing against the analyzer's own a channel's own, and none under a weighting the baseline lacks. And the read path:
a run is shown as measured (its stored results and grade, never analysed again) unless the person asks, or an
analysis setting changed since; the page says which."""
import copy
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "present"))

from app import baseline as BL  # noqa: E402
from app import present as PR  # noqa: E402
from present_claims import FIXTURES, load  # noqa: E402
import make_fixtures as MF  # noqa: E402

import dac.native as N  # noqa: E402


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _got(name, own=None):
    rec = load(name)
    if own is not None:
        rec["own"] = own
    return {"results": rec["results"], "verdict": rec.get("verdict"), "own": rec.get("own"), "runId": "r0001",
            "created": rec.get("created")}


def _cells(p):
    for f in p["figures"]:
        for ch, c in f["per"].items():
            yield f, ch, c


@pytest.mark.parametrize("name", FIXTURES)
def test_every_fixture_presents_in_the_fixed_words(name):
    p = PR.present("thd", _got(name))
    assert p and p["v"] == PR.V and p["source"] == ("dac" if name.startswith("dac") else "analogue")
    for f, ch, c in _cells(p):
        assert c["standing"] in PR.STANDINGS + (None,), (f["id"], ch, c)
        assert c["bound"] in (None, "<", ">")
        if c["text"] == "—":
            assert c["value"] is None and c["why"], (f["id"], ch, c)       # a dash always says why
    for k in p["checks"]:
        assert k["verdict"] in PR.VERDICTS and k["symbol"] == PR.VERDICTS[k["verdict"]]
    assert p["line"]["level"] in ("ok", "warn", "bad") and p["mode"]["analysis"] == "as measured"


@pytest.mark.parametrize("name", [n for n in FIXTURES if n.startswith("dac")])
def test_a_dac_figure_is_its_reading_copied(name):
    rec = load(name)
    p = PR.present("thd", _got(name))
    readings = {}
    for proc in rec["results"]["dac"]["results"]:
        for r in proc["readings"]:
            readings.setdefault((r["key"], r.get("channel") or "LR"), r)
    seen = 0
    for f, ch, c in _cells(p):
        chans = ["L", "R"] if ch == "LR" else [ch]
        for cc in chans:
            r = readings.get((f["id"], cc)) or readings.get((f["id"], "LR"))
            if r is None:
                continue
            seen += 1
            if r["value"] is None:
                assert c["value"] is None and c["why"] == PR.public(r["reason"])
                continue
            assert c["value"] == pytest.approx(r["value"], rel=0, abs=0) and c["bound"] == r["bound"]
            assert c["interval"] == r["interval"]                                   # the lower end's None kept
            word = (r.get("standing") or {}).get("word")
            assert c["standing"] == {"interval": "between", "bound": "a bound"}.get(word, word) or c["kind"] == "word"
            if r["interval"] and r["interval"][0] is None and word in ("interval", "limited by the test signal"):
                assert "perhaps nothing" in c["why"]
    assert seen or name == "dac_thd_old_readings"


def test_an_older_run_s_headline_figure_kept_only_in_channels_is_read_as_today_s_page_reads_it():
    # its value from channels, its unit from a reading of the key anywhere in the run, its bound from channelBounds; with
    # no unit anywhere, a dash that says so (as the tiles say it), never a figure without its unit
    rec = load("dac_thd_old_readings")
    p = PR.present("thd", _got("dac_thd_old_readings"))
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert all(x["value"] is None and x["why"] == "the result gave this figure without its unit" for x in thdn["per"].values())
    one = copy.deepcopy(rec)
    one["results"]["dac"]["results"][0]["readings"].append({"key": "thdn", "label": "", "value": -1.0, "unit": "dB",
                                                            "channel": "X", "bound": None, "reason": None})
    p = PR.present("thd", {"results": one["results"], "verdict": None})
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert thdn["per"]["L"]["value"] == rec["results"]["channels"]["L"]["thdn"] and thdn["per"]["L"]["unit"] == "dB"


def test_l_and_r_are_one_figure_only_where_every_part_agrees():
    per = {"L": PR.cell(-100.0, "−100.0", "dB", standing="measured"), "R": PR.cell(-100.0, "−100.0", "dB", standing="measured")}
    assert list(PR._merge(per)) == ["LR"]
    for k, v in (("bound", "<"), ("standing", "limited by the analyzer"), ("why", "x"), ("interval", [None, -99.0]), ("text", "−100.1")):
        other = dict(per, R=dict(per["R"], **{k: v}))
        assert set(PR._merge(other)) == {"L", "R"}, k


def test_the_analogue_figures_are_the_run_s_readings():
    rec = load("analogue_thd")
    p = PR.present("thd", _got("analogue_thd"))
    C = rec["results"]["channels"]
    by = {f["id"]: f for f in p["figures"]}
    for fid in ("thd", "thdn", "snr", "level"):
        for c in "LR":
            cell = by[fid]["per"].get(c) or by[fid]["per"]["LR"]
            if C[c][fid] is None and fid == "thd":          # no harmonic above the noise: the bound, said as one
                assert cell["value"] == C[c]["thdBound"] and cell["bound"] == "<" and cell["standing"] == "below the noise"
            else:
                assert cell["value"] == C[c][fid], (fid, c)
    assert by["match"]["per"]["R−L"]["value"] == rec["results"]["match"]["db"]               # its own sign convention
    assert set(by["xtalk"]["per"]) == {"L→R", "R→L"}                                         # driven → heard


def test_a_clipped_run_s_figures_are_not_the_device_s():
    p = PR.present("thd", _got("analogue_thd_clipped"))
    by = {f["id"]: f for f in p["figures"]}
    for fid in ("thd", "thdn", "snr"):
        for c in by[fid]["per"].values():
            assert c["standing"] == "clipped" and c["why"] == PR.CLIPPED_WHY and c["value"] is None
    lv = list(by["level"]["per"].values())[0]
    assert lv["bound"] == ">" and lv["standing"] == "clipped" and lv["why"].startswith("at least")


def test_one_channel_played_says_so_on_the_other():
    p = PR.present("thd", _got("analogue_thd_left"))
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert thdn["per"]["R"]["why"] == "not playing" and thdn["per"]["L"]["value"] is not None


def test_the_standing_against_the_analyzer_s_own_is_each_channel_s_own():
    rec = load("analogue_thd")
    base = dict(MF.BASE, floors={"6": {c: {"flat": -160.0, "a": -162.0} for c in "LR"}})
    own = BL.against("thd", rec["results"], base)
    assert own["channels"]["L"]["close"] and not own["channels"]["R"]["close"]
    p = PR.present("thd", _got("analogue_thd", own))
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert thdn["per"]["L"]["standing"] == "limited by the analyzer" and "dB above the analyzer's own" in thdn["per"]["L"]["why"]
    assert thdn["per"]["R"]["standing"] == "measured" and "dB above the analyzer's own" in thdn["per"]["R"]["why"]
    weighted = copy.deepcopy(rec["results"])
    weighted["weighting"] = "C"
    p = PR.present("thd", {"results": weighted, "verdict": None, "own": own})
    thdn = next(f for f in p["figures"] if f["id"] == "thdn")
    assert all(c["standing"] != "limited by the analyzer" and "analyzer" not in c["why"] for c in thdn["per"].values())


def test_the_grade_is_on_the_figure_graded_and_a_failed_limit_is_in_the_line():
    p = PR.present("thd", _got("analogue_thd_failed"))
    g = p["grade"]
    assert g["state"] == "fail" and g["figure"] == "thdn" and g["metric"] == "THD+N" and g["channels"] == {"L": False, "R": False}
    assert [f["id"] for f in p["figures"] if f["graded"]] == ["thdn"]
    assert "limit FAIL: THD+N" in p["line"]["text"] and p["line"]["level"] == "bad"      # PASS and FAIL: a limit's words
    assert PR.present("thd", _got("analogue_thd_cancelled"))["grade"] is None


def test_each_check_once_in_its_producer_s_word():
    p = PR.present("thd", _got("dac_thd"))
    fams = [k["family"] for k in p["checks"]]
    assert fams.count("continuity") == 1 and fams.count("level") == 1       # a path check is not listed twice
    rec = load("dac_thd")
    words = sorted(k["word"] for proc in rec["results"]["dac"]["results"] for k in proc["checks"])
    assert sorted(k["verdict"] for k in p["checks"] if not k["id"].startswith(("stream", "procedure"))) == words
    a = PR.present("thd", _got("analogue_thd"))
    assert all(k["verdict"] != "confirmed" for k in a["checks"])            # an older "ok" is never read as confirmed
    assert all(k["verdict"] != "not applicable" for k in a["checks"] + p["checks"])


def test_a_figure_read_at_the_loudest_tone_names_that_tone_even_at_0_dbfs():
    # an older run's unsuffixed SINAD and ENOB are the loudest part's (0 dBFS here), never the default tone's
    p = PR.present("thd", _got("dac_thd"))
    by = {f["id"]: f for f in p["figures"]}
    assert by["sinad"]["stimulus"] == "t0" and by["enob"]["stimulus"] == "t0"
    assert by["enob"]["per"]["L"]["value"] == by["enob:0"]["per"]["L"]["value"]
    assert by["thdn"]["stimulus"] == "t1"


def test_the_stimuli_are_named_by_their_real_level_and_the_default_is_one_db_below_l1():
    p = PR.present("thd", _got("dac_thd"))
    names = [s["name"] for s in p["stimuli"]]
    assert "−1 dBFS" in names and not any(n.startswith("t") for n in names)
    assert [s["id"] for s in p["stimuli"] if s["default"]] == ["t1"]
    spec = next(v for v in p["views"] if v["id"] == "spectrum")
    assert spec["trace"] == "reduced" and spec["reduced"] == "remainder floor and fitted lines" and "t1" in spec["stimuli"]
    assert not any(v["id"] in ("spectrum-near", "spectrum-log") for v in p["views"])      # the one spectrum, zoomed or log
    got = dict(_got("dac_thd"), display={"spectrum": {"t1": {"cols": 960}}})
    spec = next(v for v in PR.present("thd", got)["views"] if v["id"] == "spectrum")
    assert spec["trace"] == "full" and spec["per"]["t1"] == "full" and spec["per"]["t60"] == "reduced"
    old = next(v for v in PR.present("thd", _got("dac_thd_old_series"))["views"] if v["id"] == "spectrum")
    assert old["trace"] == "reduced"                                        # what survives, under its true name
    none = next(v for v in PR.present("thd", _got("dac_thd_old_records"))["views"] if v["id"] == "spectrum")
    assert none["trace"] == "none" and set(none["per"].values()) == {"none"}


# -- the read path ----------------------------------------------------------------------------------------------------

@pytest.fixture
def ctl(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Read path", {"dut": "none"})
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the read path test")
    assert c.wait_job(c.run("thd")["id"], 120)["state"] == "done"
    yield c
    c.shutdown()


def test_a_run_is_shown_as_measured_never_analysed_again(ctl, monkeypatch):
    from app import engine as E
    rid = ctl.current["thd"]
    kept = ctl.session.run_record(rid)

    def refuse(*a, **k):
        raise AssertionError("analysed again")
    monkeypatch.setitem(E.ANALYSE, "thd", refuse)          # before the run is opened: opening it analyses nothing
    ctl.open_run(rid)
    assert ctl.error is None
    got = ctl.results("thd")
    assert got["analysis"] == "as measured" and got["present"]["mode"]["analysis"] == "as measured"
    assert got["results"]["channels"]["L"]["thdn"] == kept["results"]["channels"]["L"]["thdn"]
    assert got["verdict"] == kept["verdict"] and got["gradedNow"] is False


def test_an_analysis_setting_changed_shows_it_analysed_again_and_as_measured_puts_it_back(ctl):
    ctl.patch_settings({"thd": {"notch": "One octave (AES17-2015)"}})
    got = ctl.results("thd")
    assert got["analysis"] == "analysed again" and got["present"]["mode"]["analysis"] == "analysed again"
    back = ctl.set_analysis("thd", "as measured")
    assert back["analysis"] == "as measured"
    ctl.patch_settings({"limits": {"on": True, "thd": -150.0}})                # a limit is a grade, not a reading
    got = ctl.results("thd")
    # (changed on purpose, 0.44.0: the verdict saved with the run, made with Limits off, until a regrade is asked)
    kept = ctl.session.run_record(ctl.current["thd"])["verdict"]
    assert got["analysis"] == "as measured" and got["gradedNow"] is False and got["verdict"]["limitsOn"] is False
    assert got["verdict"]["pass"] == kept["pass"] and not got["present"]["grade"]["inForce"]
    got = ctl.set_analysis("thd", "as measured", regrade=True, run=ctl.current["thd"])
    assert got["analysis"] == "as measured" and got["gradedNow"] is True and got["verdict"]["pass"] is False
    with pytest.raises(Exception):
        ctl.set_analysis("thd", "now")


def test_the_table_has_a_row_a_check_its_label_the_weakest_and_the_line_counts_the_rows():
    p = PR.present("thd", _got("dac_thd"))
    rows = p["checkTable"]["run"] + p["checkTable"]["tone"]
    assert len({r["name"] for r in rows}) == len(rows) and len(rows) < len(p["checks"])
    every = {k["id"]: k for k in p["checks"]}
    for r in rows:
        labels = [every[m]["label"] for m in r["members"]]
        assert r["label"] == min(labels, key=PR.LABEL_ORDER.index)              # never better than its worst member
    assert sum(p["checkTable"]["counts"].values()) == len(rows)                 # counts of checks, not of tones
    assert sum(int(x.split()[0]) for x in p["line"]["text"].split(" · ") if x.split()[0].isdigit()) == len(rows)
    assert sorted(m for r in rows for m in r["members"]) == sorted(every)      # every check of the run in one row


def test_a_record_in_the_evidence_is_named_by_its_stimulus_never_its_code():
    rec = load("dac_thd")
    p = PR.present("thd", _got("dac_thd"))
    codes = set((rec["results"]["dac"]["record"].get("testLevels") or {}))
    for k in p["checks"]:
        for row in (k.get("evidence") or {}).get("rows") or []:
            for cell in row:
                assert not any(c in str(cell).split() for c in codes), (k["name"], row)
    names = [s["name"] for s in p["stimuli"]]
    assert len(names) == len(set(names))                                       # two tones and a burst at one level: told apart


def test_a_limit_on_another_reading_that_fails_is_named_and_the_figure_s_chip_keeps_its_own():
    got = _got("analogue_thd_failed")
    v = dict(got["verdict"], own=True, more=[{"reading": "Gain", "label": "Gain", "state": "fail", "passes": {"L": False}}])
    p = PR.present("thd", dict(got, verdict=v))
    assert p["grade"]["own"] == "pass" and p["grade"]["overall"] == "fail"
    assert "limit FAIL: Gain" in p["line"]["text"] and "THD+N" not in p["line"]["text"].split("limit FAIL:")[1]



def test_a_record_without_its_audio_opens_as_measured_with_no_word_of_analysing(ctl, monkeypatch):
    rid = ctl.current["thd"]

    def gone(r):
        raise KeyError(r)
    monkeypatch.setattr(ctl.session, "raw", gone)
    ctl.error = None
    got = ctl.open_run(rid)
    assert got["analysis"] == "as measured" and got["results"] and ctl.error is None


def test_the_mode_is_set_up_with_the_controller_and_follows_the_run_not_the_page(ctl, tmp_path):
    from app.controller import Controller
    # a controller opening a project at launch (no new project, no session loaded by hand) shows its run as measured
    path = ctl.session.path
    rid = ctl.current["thd"]
    ctl.shutdown()
    c2 = Controller(ctl.store, demo=True, fake_realtime=False, project=str(path))
    try:
        got = c2.results("thd")
        assert got["runId"] == rid and got["analysis"] == "as measured"
        assert c2.state()["analysisMode"]["thd"] == "as measured"
    finally:
        c2.shutdown()


def test_show_as_measured_moves_the_result_stamp_and_a_new_run_starts_as_measured(ctl):
    s0 = ctl.state()["stamps"]["thd"]
    ctl.set_analysis("thd", "analysed again")
    s1 = ctl.state()["stamps"]["thd"]
    assert s1 != s0 and ctl.state()["analysisMode"]["thd"] == "analysed again"
    ctl.set_analysis("thd", "as measured")
    assert ctl.state()["stamps"]["thd"] != s1 and ctl.state()["analysisMode"]["thd"] == "as measured"
    ctl.set_analysis("thd", "analysed again")
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    assert ctl.results("thd")["analysis"] == "as measured" and ctl.state()["analysisMode"]["thd"] == "as measured"


def test_an_overlay_as_measured_is_its_own_run_with_its_own_settings_never_the_run_on_show(ctl):
    a = ctl.current["thd"]
    ctl.patch_settings({"thd": {"freq": 2000.0}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the read path test")
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    b = ctl.current["thd"]
    ctl.open_run(a)
    ctl.set_analysis("thd", "analysed again")              # the run on show analysed again, kept beside it
    ctl.patch_settings({"thd": {"fscale": "Linear"}})       # today's axis differs from both runs'
    over = ctl.run_results(b, "measured")
    kept = ctl.session.run_record(b)["results"]
    assert over["results"]["channels"]["L"]["thdn"] == kept["channels"]["L"]["thdn"]
    shown = ctl.results("thd")["results"]["graph"]["spectrum"]
    assert over["results"]["graph"]["spectrum"]["lin"] is True and over["results"]["graph"]["spectrum"]["Lmx"] != shown["Lmx"]
    assert over["results"]["fundamentalHz"] == kept["fundamentalHz"]


# -- every recorded figure, each claim whole ------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["dac_thd", "dac_thd_old_series", "dac_thd_old_records"])
def test_every_recorded_reading_has_its_row_under_its_procedure(name):
    from app import dacviews as DV
    rec = load(name)
    p = PR.present("thd", _got(name))
    named = {s["id"]: s["name"] for s in p["stimuli"]}
    rows = [r for sec in p["record"] for r in sec["rows"]]
    labels = [str(r[0]).strip() for r in rows]
    want = {}
    unplayed = " ".join(str(r) for sec in p["record"] if sec["title"].startswith("Not measured") for r in sec["rows"])
    for proc in rec["results"]["dac"]["results"]:
        for r in proc["readings"]:
            if r.get("value") is None and proc["procedure"].split(".")[-1].split("_", 1)[-1].replace("_", " ") in unplayed:
                continue                                   # a procedure this run did not play: said once, with its name
            lab = PR._by_name(PR.public(DV.label(r)), named)
            want.setdefault((proc["procedure"], r["key"]), set()).add(lab)
    for (proc, key), labs in want.items():
        # each reading's row (L and R its columns, labelled by one of them), under each procedure that read it
        assert any(lab in labels for lab in labs), (proc, key, labs)
    narrow = [r for r in rows if str(r[0]).startswith("THD+N, narrow notch")]
    assert len(narrow) >= 2 and len({tuple(r[1:]) for r in narrow}) >= 1


def test_a_bound_and_an_interval_on_one_reading_are_both_kept():
    from app import dacviews as DV
    r = {"key": "h2", "label": "H2", "value": -120.0, "unit": "dBc", "channel": "L", "bound": "<", "reason": None,
         "interval": [None, -120.0], "standing": {"word": "limited by the test signal", "text": "at most -120 dBc, perhaps nothing"}}
    c = PR._dac_cell(r, DV._Levels({"dac": {}}), False)
    assert c["bound"] == "<" and c["interval"] == [None, -120.0] and c["standing"] == "limited by the test signal"
    open_top = PR._dac_cell(dict(r, interval=[-130.0, None]), DV._Levels({"dac": {}}), False)
    assert open_top["interval"] == [-130.0, None]
    # the report's cell, which every reading and the report print: the bound and the interval, each said
    both = DV.cell(dict(r, interval=[-131.0, -120.0]))
    assert both.startswith("< ") and "between" in both and "−131" in both, both
    assert "perhaps nothing" in DV.cell(r)
    assert "at least −130" in DV.cell(dict(r, interval=[-130.0, None]))


def test_each_figure_s_stimulus_is_its_own_never_a_count_or_another_tone():
    p = PR.present("thd", _got("dac_thd"))
    by = {f["id"]: f for f in p["figures"]}
    assert by["repeat:thdn:0"]["stimulus"] == by["thdn"]["stimulus"] == "t1"        # a repeat's index is not a level
    assert by["polarityTwoTone"]["stimulus"] == "pol:two-tone" and by["polarityBurst"]["stimulus"] == "pol:burst"
    assert by["enob"]["stimulus"] == "t0"
    old = PR.present("thd", _got("dac_thd_old_records"))                              # parts kept as a list
    assert {f["id"]: f["stimulus"] for f in old["figures"]}["thdn"] == "t1"
    names = [s["name"] for s in p["stimuli"]]
    assert len(names) == len(set(names))
    rec = copy.deepcopy(load("dac_thd"))
    for t in rec["results"]["dac"]["record"]["testLevels"].values():                  # a run that never knew its L1
        t["reference"] = "0 dBFS (L1 not known)"
    q = PR.present("thd", {"results": rec["results"]})
    t1 = next(s for s in q["stimuli"] if s["id"] == "t1")
    assert t1["re"]["unit"] == "dB re 0 dBFS (L1 not known)" and not t1["belowL1"]
    # the analogue spectrum draws the tone: its one stimulus; the readings taken with the generator off or the tone
    # 60 dB down say so in their own names
    got = _got("analogue_thd")
    res = copy.deepcopy(got["results"])
    for c in "LR":
        res["channels"][c].update(snrMeasured=110.0, dynamicRange=112.0)
    a = PR.present("thd", dict(got, results=res))
    assert [s["id"] for s in a["stimuli"]] == ["tone"]
    by = {f["id"]: f for f in a["figures"]}
    assert by["snrMeasured"]["stimulus"] is None and "generator off" in by["snrMeasured"]["name"]
    assert by["dynamicRange"]["stimulus"] is None and "60 dB down" in by["dynamicRange"]["name"]


def test_a_clipped_run_dashes_what_its_tiles_dash_and_keeps_its_bounds_outward():
    p = PR.present("thd", _got("analogue_thd_clipped"))
    for f in p["figures"]:
        if PR.clip_dashed(f["id"]):
            assert all(c["standing"] == "clipped" and c["value"] is None for c in f["per"].values()), f["id"]
    by = {f["id"]: f for f in p["figures"]}
    assert all(c["bound"] == ">" and c["alt"].endswith("°") for c in by["gain"]["per"].values())     # its phase kept
    # the one list of what a clipped run dashes: the tiles' own
    tiles = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "tiles.js").read_text(encoding="utf-8")
    import re as _re
    js = _re.search(r"const CLIP_DASH = \{([^}]*)\}", tiles).group(1)
    assert set(_re.findall(r"([a-z_]+): 1", js)) == set(PR.CLIP_DASH_TILES)


def test_a_warning_that_a_shown_figure_could_not_be_read_is_a_problem_and_no_line_is_clean_without_checks():
    got = _got("analogue_thd")
    res = copy.deepcopy(got["results"])
    res["checks"] = [{"level": "warn", "id": "thd.leak_read_nothing", "outcome": "cannot tell", "reason": "leakage", "affects": ["thdn", "snr"],
                      "text": "The window leaks over the noise: THD+N and SNR could not be read."}]
    p = PR.present("thd", dict(got, results=res))
    # a reason with nothing true to do is the Checks line's alone, never a notice (changed on purpose); the check's own
    # words are its evidence
    assert p["line"]["head"] == "Read with caveats" and not p["notices"]
    assert "THD+N and SNR could not be read" in p["checks"][0]["evidence"]["words"]
    res["checks"] = []
    q = PR.present("thd", dict(got, results=res))
    assert q["line"]["head"] == "No checks made"


def test_a_partial_grade_keeps_its_channels_beside_a_rule_and_a_bound_s_percent_rounds_outward():
    got = _got("analogue_thd_failed")
    v = dict(got["verdict"], own=True, unsure={"L": "straddles"}, ownPerChannel={"R": True},
             perChannel={"R": False}, more=[{"reading": "Gain", "state": "fail", "passes": {"R": False}}])
    g = PR.present("thd", dict(got, verdict=v))["grade"]
    assert g["own"] == "partial" and g["channels"] == {"R": True}
    assert PR._pct(-100.8, "<") == "<0.00092 %"                                       # < 0.00091201 %, rounded up


# -- every check the producer made, once, in its own words and scope ----------------------------------------------------------

def test_continuity_s_evidence_is_each_pilot_s_row_as_the_page_drew_it():
    p = PR.present("thd", _got("dac_thd"))
    k = next(k for k in p["checks"] if k["family"] == "continuity")
    named = {s["id"]: s["name"] for s in p["stimuli"]}
    # every record a row; the four played between pilots: its record, channel, word and what the pilots found
    # (what was found is short, the whole of it on demand: changed on purpose)
    whole = lambda x: x["more"] if isinstance(x, dict) else x                  # noqa: E731
    rows = [r[:3] + [whole(r[3])] for r in k["evidence"]["rows"] if "the pilots around" in whole(r[3])]
    parts = next(c for pp in _got("dac_thd")["results"]["dac"]["results"] for c in pp["checks"] if c["name"] == "continuity")["figures"]["parts"]
    said = [n for r in k["evidence"]["rows"] for n in r[0].split("; ")]
    assert len(said) == len(parts) > 4                                         # every record named, once
    assert len(rows) == 4 and {r[2] for r in rows} == {"✓\u00a0confirmed"}
    first = next(r for r in rows if r[0] == named["t90"])
    assert first[1] == "L" and "+14.8 ps" in first[3] and "25.7 ns" in first[3] and "34.3 ns" in first[3]
    assert any(r[0] == PR._by_name("pol:burst", named) and r[1] == "R" for r in rows)
    # a record that kept its parts as a list says the same
    rec = load("dac_thd")
    path = next(c for proc in rec["results"]["dac"]["results"] for c in proc["checks"] if c["name"] == "continuity")
    from dac import names as NM
    listed = dict(path["figures"], parts=[dict(v, name=n) for n, v in path["figures"]["parts"].items()])
    assert NM.pilot_rows(listed) == NM.pilot_rows(path["figures"])


def test_a_producer_check_with_no_known_id_keeps_its_words_severity_and_scope_and_only_a_duplicate_goes():
    got = _got("dac_thd")
    res = copy.deepcopy(got["results"])
    n0 = len(PR.present("thd", got)["checks"])
    res["checks"] += [{"level": "warn", "text": "3 readings shown as a dash by the clock's gate (8.4): the clock drifts."},
                      {"level": "warn", "text": "The block check (7.3) flagged the record of t1: a step. No slip shows."}]
    p = PR.present("thd", dict(got, results=res))
    assert len(p["checks"]) == n0 + 2                                          # the K-checks' copies are not listed again
    gate = next(k for k in p["checks"] if "clock's gate" in k["evidence"].get("words", ""))
    glitch = next(k for k in p["checks"] if "flagged the record" in k["evidence"].get("words", ""))
    # an older run's words: named by what they are (the names changed on purpose: each says what the check does)
    assert (gate["name"], glitch["name"]) == ("Readings held for clock timing", "Stream continuity")
    assert gate["severity"] == "warn" and gate["verdict"] == "cannot tell" and gate["material"]
    assert glitch["coverage"] == "−1 dBFS" and glitch["severity"] == "warn"


def test_a_check_s_scope_is_the_producer_s():
    # the analyzer's own check says no figure can be judged against it: it bears on every figure it names
    p = PR.present("thd", _got("dac_thd"))
    own = next(k for k in p["checks"] if k["family"] == "own")
    assert "thdn" in own["affects"] and own["material"] and p["line"]["head"] == "Read with caveats"
    # an analogue check the producer scoped to one channel stays that channel's
    got = _got("analogue_thd")
    res = copy.deepcopy(got["results"])
    res["checks"] = [{"level": "warn", "id": "path.unheard", "outcome": "failed", "affects": ["level", "gain"], "channel": "R",
                      "text": "IN R reads no signal, so the gain check leaves it out: is its cable in?"}]
    a = PR.present("thd", dict(got, results=res))
    assert a["checks"][0]["coverage"] == "channel R" and a["checks"][0]["scope"] == "channel"


def test_a_dsd_stream_check_names_its_level_in_db_sa_cd():
    got = _got("dac_thd")
    res = copy.deepcopy(got["results"])
    res["dac"]["record"]["signals"]["t1"]["spec"]["fmt"] = "dsd"
    res["checks"].append({"level": "warn", "id": "stream.glitch", "outcome": "cannot tell", "affects": ["*"], "part": "t1",
                          "text": "The block check flagged the record of t1."})
    p = PR.present("thd", dict(got, results=res))
    k = next(k for k in p["checks"] if k["id"].startswith("stream.glitch"))
    assert k["stimulus"].endswith("dB SA-CD")


# -- a report under today's settings: one path, its mode resolved once ------------------------------------------------------

def test_a_report_of_the_run_on_show_as_the_window_shows_it_uses_its_stored_readings_and_its_saved_verdict(ctl, monkeypatch):
    from pathlib import Path
    from app import engine as E
    from app.report import make_report
    rid = ctl.current["thd"]
    ctl.open_run(rid)
    ctl.patch_settings({"limits": {"on": True, "thd": -150.0}})
    # (changed on purpose, 0.44.0: the page and the report give the verdict saved with the run (made with Limits off:
    # none in force), the page today's only on request; 0.52.0: one run, one account, so a report made while the page
    # shows today's grading carries today's, and says so)
    assert ctl.results("thd")["gradedNow"] is False and ctl.results("thd")["verdict"]["limitsOn"] is False
    assert ctl.set_analysis("thd", "as measured", regrade=True, run=ctl.current["thd"])["verdict"]["pass"] is False

    def refuse(*a, **k):
        raise AssertionError("analysed again")
    monkeypatch.setitem(E.ANALYSE, "thd", refuse)
    r = make_report(ctl, "csv", [rid], analysis="now")
    assert [(g["grade"], g["basis"]) for g in r["grades"]] == [("fail", "today")]
    text = Path(r["files"][0]).read_text(encoding="utf-8")
    assert "As measured" in text and not re.search(r"\bgraded again\b", text) and "Recalculated" not in text
    assert re.search(r'verdict,"?FAIL', text) and "graded against today" in text
    ctl.set_analysis("thd", "as measured", regrade=False, run=rid)          # the saved verdict on show: none in force
    assert not make_report(ctl, "csv", [rid], analysis="now")["grades"]


def test_a_report_under_today_s_settings_never_takes_the_controller_s_cached_result(ctl):
    import copy as _copy
    from pathlib import Path
    from app.report import make_report
    rid = ctl.current["thd"]
    ctl.open_run(rid)
    fake = _copy.deepcopy(ctl.session.run_record(rid)["results"])
    fake["channels"]["L"]["thdn"] = -12.345
    ctl._results["thd"] = fake                                        # a recalculation held while the run is shown as measured
    r = make_report(ctl, "csv", [rid], analysis="now")
    text = Path(r["files"][0]).read_text(encoding="utf-8")
    assert "-12.345" not in text and "As measured" in text and "Recalculated" not in text    # its result and its label one


# -- what is only drawn is never analysed again ---------------------------------------------------------------------------------

def _columns_only(monkeypatch):
    """The analyser refused unless it is asked for the spectrum's columns alone."""
    from app import engine as E
    real = E.ANALYSE["thd"]

    def only(raw, s):
        if not s.get("_columns"):
            raise AssertionError("analysed again")
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, "thd", only)


def test_a_display_unit_is_drawn_from_the_stored_reading_and_never_analyses_again(ctl, monkeypatch):
    rid = ctl.current["thd"]
    ctl.open_run(rid)
    _columns_only(monkeypatch)
    ctl.error = None
    for patch in ({"thdUnit": "%"}, {"units": "dBu"}, {"thdUnit": "dB", "units": "dBV"}):
        ctl.patch_settings({"thd": patch})
        got = ctl.results("thd")
        assert got["analysis"] == "as measured" and got["results"]["channels"]["L"]["thdn"] is not None and ctl.error is None
    monkeypatch.undo()
    ctl.set_analysis("thd", "analysed again")
    ctl.results("thd")
    _columns_only(monkeypatch)
    ctl.patch_settings({"thd": {"thdUnit": "%"}})
    assert ctl.results("thd")["analysis"] == "analysed again" and ctl.error is None


def test_a_step_opened_as_measured_an_axis_and_a_zoom_take_the_spectrum_s_columns_only(ctl, monkeypatch):
    rid = ctl.current["thd"]
    ctl.patch_settings({"thd": {"notch": "One octave (AES17-2015)"}})
    _columns_only(monkeypatch)
    ctl.error = None
    got = ctl.open_run(rid, settings="run")                    # its own notch put back: what it was measured with
    assert got["analysis"] == "as measured" and ctl.error is None
    ctl.patch_settings({"thd": {"fscale": "Linear"}})
    got = ctl.results("thd")
    assert got["drawnAgain"] is True and got["results"]["graph"]["spectrum"]["lin"] is True
    z = ctl.spectrum_zoom("thd", 900.0, 1100.0)
    assert z["spectrum"]["fmax"] == 1100.0 and z["analysis"] == "as measured"


def test_a_run_kept_before_its_checks_said_their_scope_is_the_same_as_kept_when_nothing_changed():
    from app import reanalyse as RA
    kept = load("analogue_thd")["results"]
    assert all(set(c) <= {"level", "text"} for c in kept.get("checks") or [])        # as an older version kept them
    new = copy.deepcopy(kept)
    for c in new.get("checks") or []:
        c.update(id="thd.window_chosen", outcome="noted", affects=[], about="the window", channel="L")
    assert RA.same_figures(new, kept) == []
    assert RA.same_figures({"v": {"pass": True, "ownPerChannel": {"L": True}}}, {"v": {"pass": True}}) == []


def test_a_verdict_kept_before_it_said_its_limits_were_on_is_not_in_force_with_limits_off():
    got = _got("analogue_thd_failed")
    v = {k: x for k, x in got["verdict"].items() if k != "limitsOn"}
    p = PR.present("thd", dict(got, verdict=v), "as measured", {"on": False})
    assert p["grade"]["inForce"] is False and "limit failed" not in p["line"]["text"]
    assert PR.present("thd", dict(got, verdict=v), "as measured", {"on": True})["grade"]["inForce"] is True


# -- the closing patch: what a report says and takes, a check's scope, an interval ---------------------------------------------

def test_a_report_says_a_mode_only_run_by_run(ctl, monkeypatch):
    from app import report as RP
    rid = ctl.current["thd"]
    ctl.open_run(rid)
    said = []
    real = RP._write
    monkeypatch.setattr(RP, "_write", lambda book, job, toc: (said.append(job["analysis"]), real(book, job, toc))[1])
    RP.make_report(ctl, "pdf", [rid], analysis="now", sections={"cover": True, "summary": True})
    assert said and "analysed again on" not in said[0].lower()       # the run on show was reported as measured
    assert "each run's page says" in said[0]


def test_a_report_takes_the_screen_s_view_by_its_id_only_for_the_view_the_window_shows(ctl):
    from app import plots
    from app.report import make_report
    rid = ctl.current["thd"]
    ctl.open_run(rid)
    sel = {"thd": {"runId": rid, "view": "Waveform", "analysis": "as measured"}}
    assert plots.view_id("thd", ctl.session.run_record(rid)["results"], "Waveform") == "waveform"
    now = make_report(ctl, "csv", [rid], analysis="now", selection=sel)
    kept = make_report(ctl, "csv", [rid], analysis="measured", selection=sel)
    assert now["views"][rid] == ["waveform"] and kept["views"][rid] != ["waveform"]


def test_a_check_bears_on_a_figure_only_as_its_producer_scoped_it():
    got = _got("dac_thd")
    res = copy.deepcopy(got["results"])
    res["checks"].append({"level": "bad", "id": "stream.slip", "outcome": "failed", "affects": ["*"], "part": "t60",
                          "text": "A slip in the record of t60."})
    p = PR.present("thd", dict(got, results=res))
    slip = next(k for k in p["checks"] if k["id"].startswith("stream.slip"))
    by = {f["id"]: f for f in p["figures"]}
    assert "thdn" not in slip["bears"] and by["thdn"]["stimulus"] == "t1"
    assert all(by[f]["stimulus"] in (None, "t60") for f in slip["bears"])


def test_a_reading_no_larger_than_the_analyzer_s_own_is_given_no_lower_end():
    """Under "a bound" the device's part is only known to be under the sum of the two: a lower end printed beside it
    would say the device has a harmonic the program cannot know it has. An interval's own standing keeps both ends."""
    from app import dacviews as DV
    r = {"key": "h2", "value": -150.0, "unit": "dBc", "channel": "L", "bound": "<", "interval": [-160.0, -150.0],
         "standing": {"word": "bound", "text": "at or below the analyzer's own"}}
    assert DV.cell(r) == "< −150 dBc (a bound)"
    both = dict(r, standing={"word": "limited by the test signal"})
    assert "between −160 and −150 dBc" in DV.cell(both)


def test_a_run_kept_without_results_is_never_labelled_as_measured(ctl, monkeypatch):
    from pathlib import Path
    from app.report import make_report
    rid = ctl.current["thd"]
    ctl.open_run(rid)
    real = ctl.session.run_record

    def bare(r):
        rec = real(r)
        return dict(rec, results=None) if r == rid else rec
    monkeypatch.setattr(ctl.session, "run_record", bare)
    r = make_report(ctl, "csv", [rid], analysis="now")
    text = Path(r["files"][0]).read_text(encoding="utf-8")
    assert "As measured" not in text and "Recalculated" in text
