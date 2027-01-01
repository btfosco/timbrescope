"""A run of DSD test files is not said to be over DoP: the person's player decides how the DSD reaches the DAC. Its words
differ from those of a run over DoP, and nothing else does: no check counts that did not count before, and a check saved
by 0.78.0 still counts."""
import copy
import gzip
import json
import re
from pathlib import Path

import pytest

from conftest import need_native

from app import dacsource as DS
from app import dacviews as DV
from app import dsdfiles as DF
from app import engine as E
from app import limits as LM
from app import present as PR
from app import readings as RD
from app import reanalyse as RA
from app import recipes as RC
from app import report as RP
from app import settings as ST
from app import shown as SH
from app import terms as TM
from dac import names as NM
from tests.test_dac_recipes import SLOW, _native_dir, ctl, digital  # noqa: F401  (the module's fixtures)

DSD = {2822400: "DSD64 (2.8224 MHz)", 5644800: "DSD128 (5.6448 MHz)", 11289600: "DSD256 (11.2896 MHz)",
       22579200: "DSD512 (22.5792 MHz)", 45158400: "DSD1024 (45.1584 MHz)", 49152000: "DSD1024 (49.152 MHz)"}
PRESENT = Path(__file__).resolve().parent / "fixtures" / "present"
ROUTES = ("Audio device", "Test files")
FORMATS = [{"format": "PCM", "rate": 48000, "bits": 24}] + [{"format": "DSD", "dsdRate": r} for r in DSD]


def words_at_0_78(d):
    """A run's format words as 0.78.0 wrote them: DSD "over DoP" on either route."""
    return DSD[d["dsdRate"]] + " over DoP" if d["format"] == "DSD" else DS.format_words(d)


def saved_run(settings, fmt, route=None, device="Test files"):
    """A `dac` run's settings and results as 0.78.0 saved them."""
    d = {"record": {"l1Dbfs": -0.5, "l2V": 2.0, "transport": "DoP" if fmt.startswith("DSD") else "PCM", "format": fmt},
         "paths": [{"name": "dop", "word": "not shown", "detail": "DoP: L: decoded, THD+N −93.8 dB.", "figures": {}}],
         "results": [], "sentence": "", "l1Dbfs": -0.5, "l2V": 2.0, "format": fmt, "device": {"id": device, "name": device}}
    if route is not None:
        d["route"] = d["record"]["route"] = route
    return settings, {"generic": "dac", "summary": "In this run, not checked: DoP decoding.",
                      "checks": [{"level": "warn", "text": "Dop not shown: DoP: L: decoded, THD+N −93.8 dB."}],
                      "channels": {"L": {}, "R": {}}, "dac": d}


def with_dac(ctl, route, fmt):
    s = copy.deepcopy(ctl.settings)
    s["dac"].update(fmt, source=route, device=SLOW)
    return s


@pytest.mark.parametrize("says_route", (True, False))
def test_no_saved_check_counts_that_did_not_count_before(ctl, says_route):
    """Every pair of a saved check (as 0.78.0 wrote it) and today's settings, over both routes, PCM and DSD64 to DSD1024:
    a check counts now only where it counted by the words and the device's id then, and one that says its route counts
    just as it did, but for DSD1024 on an audio device, which nothing can play."""
    digital(ctl)
    every = [(r, f) for r in ROUTES for f in FORMATS]
    then, now = {}, {}
    for i, (route, fmt) in enumerate(every):
        made = with_dac(ctl, route, fmt)
        dev = ctl._dac_device_id(made)
        s, res = saved_run(made, words_at_0_78(fmt), route if says_route else None, dev)
        rid = ctl.session.add_run("dac", s, E.Raw("dac", 192000, {}), res, None)["id"]
        with ctl.lock:
            got = ctl._dac_run_read(ctl.session, rid)
            for j, (route2, fmt2) in enumerate(every):
                today = with_dac(ctl, route2, fmt2)
                then[i, j] = ((dev, words_at_0_78(fmt), ctl._dac_key(made)[2])
                              == (ctl._dac_device_id(today), words_at_0_78(fmt2), ctl._dac_key(today)[2]))
                now[i, j] = got is not None and got[2] == ctl._dac_key(today)
    assert not [k for k in now if now[k] and not then[k]]
    lost = {(every[i][0], every[i][1].get("dsdRate")) for (i, j) in then if then[i, j] and not now[i, j]}
    fast = {("Audio device", r) for r in DSD if r > 30e6}
    assert lost == (fast if says_route else fast | {("Test files", r) for r in DSD})
    assert sum(then.values()) == len(every)


@pytest.mark.parametrize("rate,name", ((2822400, "DSD64 (2.8224 MHz)"), (5644800, "DSD128 (5.6448 MHz)"),
                                       (11289600, "DSD256 (11.2896 MHz)")))
def test_a_check_of_0_78_0_on_file_playback_counts_and_compares_as_today(ctl, rate, name):
    digital(ctl, source="Test files", format="DSD", dsdRate=rate)
    s, res = saved_run(ctl.settings, name + " over DoP", "Test files", ctl._dac_device_id(ctl.settings))
    rid = ctl.session.add_run("dac", s, E.Raw("dac", 192000, {}), copy.deepcopy(res), None)["id"]
    with ctl.lock:
        assert ctl._dac_last()[0] == rid and ctl._dac_not_checked("thd", ctl.settings) is None
    rec = ctl.session.run_record(rid)["results"]
    assert rec["dac"]["format"] == rec["dac"]["record"]["format"] == name
    assert rec["dac"]["record"]["transport"] == "The player's choice" and "DoP" not in json.dumps(rec)
    text, detail = rec["checks"][0]["text"], rec["dac"]["paths"][0]["detail"]
    assert text == "Dop not shown: " + detail == "Dop not shown: DSD decoding: L: decoded, THD+N −93.8 dB."   # (one check still)
    assert DF.said(text) == SH.check_names(text) == "DSD decoding not shown: L: decoded, THD+N −93.8 dB."
    on_disk = (ctl.session.path / "runs" / f"{rid}.json").read_text(encoding="utf-8")
    assert name + " over DoP" in on_disk              # what was saved stays
    made_now = DF.today(copy.deepcopy(res))
    assert RA.as_read(made_now) == RA.as_read(rec)                # no word reads as a figure that moved


def test_a_recording_compared_on_its_own_reads_both_sides_in_todays_words(ctl, monkeypatch):
    """A run of 0.78.0 recalculated from its file, with no project open, says the same as from the project: nothing differs
    where only the words did, a figure that moved still does, and the file stays as it was."""
    digital(ctl, source="Test files", format="DSD", dsdRate=2822400)
    s, res = saved_run(ctl.settings, "DSD64 (2.8224 MHz) over DoP", "Test files")
    rid = ctl.session.add_run("dac", s, E.Raw("dac", 192000, {}, {"source": "dac"}), copy.deepcopy(res), None)["id"]
    monkeypatch.setitem(E.ANALYSE, "dac", lambda raw, s: DF.today(copy.deepcopy(res)))
    runs = ctl.session.path / "runs"
    before = (runs / f"{rid}.json").read_bytes()
    alone, within = RA.analyse_file(runs / f"{rid}.npz"), RA.analyse_again(ctl.session, rid)
    assert within["sameAsKept"] is True and alone["differences"] == [] and alone["sameAsKept"] is True
    moved = copy.deepcopy(res)
    moved["dac"]["l2V"] = 2.1
    monkeypatch.setitem(E.ANALYSE, "dac", lambda raw, s: DF.today(copy.deepcopy(moved)))
    assert RA.analyse_file(runs / f"{rid}.npz")["differences"] == ["results.dac.l2V"]
    assert (runs / f"{rid}.json").read_bytes() == before


def test_a_run_over_dop_and_one_of_pcm_keep_every_word(ctl):
    for route, fmt in (("Audio device", "DSD64 (2.8224 MHz) over DoP"), ("Audio device", "PCM 48 kHz 24-bit"),
                       ("Test files", "PCM 48 kHz 24-bit")):
        _, res = saved_run({}, fmt, route)
        assert DF.today(copy.deepcopy(res)) == res and not (fmt.startswith("DSD") and DF.played(res))
    assert DF.run_format("DSD64 (2.8224 MHz) over DoP", None) == "DSD64 (2.8224 MHz) over DoP"


def present_run(route):
    """A saved DSD check of an earlier version, as read from a project, its codes sent by `route`."""
    res = json.loads(gzip.open(PRESENT / "check_dc_dsd.json.gz", "rt", encoding="utf-8").read())["results"]
    assert "DSD arrives whole (DoP)" in res["summary"]
    res["dac"]["route"] = res["dac"]["record"]["route"] = route
    return DF.today(res)


OLD_NAMES = re.compile(r"DoP decoding|DSD arrives whole|\bDop |\bdop: |DoP( failed)?: (?=[A-Z])|DoP check")


def test_the_check_of_the_decoded_tone_has_one_name_on_both_routes():
    """One check, one name wherever a person reads it: "DSD decoding", sent over DoP or by a player; its key and its
    stored fields stay."""
    assert NM.CHECKS["dop"] == "dop" and NM.FAMILIES["dop"][0] == "DSD decoding"
    topic = NM.check_topics()["check_dop"]
    assert topic["title"] == "DSD decoding" and "“DoP decoding”" in topic["paras"][-1]
    assert "Over DoP, a hiss means that the DAC did not lock to DoP; from a player, that the DAC did not take the stream as DSD." in topic["paras"][0]
    assert "is sent as DoP" not in topic["paras"][0]
    for name in ("dop", "dsdlock"):
        assert not OLD_NAMES.search(json.dumps([NM.FAMILIES[name], NM.INFO[name]], ensure_ascii=False)), name


@pytest.mark.parametrize("route", ROUTES)
def test_what_is_shown_of_a_saved_run_names_the_check_one_way(route):
    """A DSD check of an earlier version, as saved ("DSD arrives whole (DoP)", "DoP: L: locked, …"): its page, its report
    and its CSV name the check "DSD decoding", on either route."""
    res = present_run(route)
    page = PR.present("dac", {"results": res, "verdict": None, "runId": None})
    said = {"page": page, "report": DV.report_section(res), "csv": DV.csv_rows(res), "checks": RP._check_lines(res) + RP._check_lines(res, False),
            "flags": [SH.check_names(c["text"]) for c in res["checks"]]}
    for where, words in said.items():
        words = [t for t in _strings(words) if not TM.is_typed(t)]
        assert not [t[:200] for t in words if OLD_NAMES.search(t)], where
        assert any("DSD decoding" in t for t in words), where
    assert [k["name"] for k in page["checks"] if k["family"] == "dop"] == ["DSD decoding"]
    assert res["dac"]["results"][0]["checks"][0]["name"] == "dop"


def _by_id(v, at=()):
    """Every value under a key that something is found by, with where it stands; a notice's rows are such ids too."""
    if isinstance(v, dict):
        for k, x in v.items():
            if k in ("id", "family", "key", "members", "check", "stimulus", "cause", "action") or (k == "rows" and "cause" in v):
                yield at + (k,), json.dumps(x, sort_keys=True, default=str)
            yield from _by_id(x, at + (k,))
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v):
            yield from _by_id(x, at + (i,))


@pytest.mark.parametrize("route", ROUTES)
def test_nothing_is_found_by_an_id_that_the_exchange_of_words_changed(route, monkeypatch):
    """A notice's id, a check's, a family's and a reading's key are on the page what they were before its words were
    exchanged: the notice of a failed decoding check set aside in 0.78.0 stays set aside."""
    res = present_run(route)
    dop = [k for p in res["dac"]["results"] for k in p.get("checks") or [] if k["name"] == "dop"]
    for k in dop + [c for c in res["dac"]["paths"] if c["name"] == "dop"]:
        k["word"] = "failed"
    assert dop
    doc = {"results": res, "verdict": None, "runId": None}
    page = PR.present("dac", copy.deepcopy(doc))
    with monkeypatch.context() as mp:
        mp.setattr(DF, "shown", lambda v, results: v)
        plain = PR.present("dac", copy.deepcopy(doc))
    assert list(_by_id(page)) == list(_by_id(plain)) and len(list(_by_id(page))) > 100
    assert [n["id"] for n in page["notices"] if n["cause"] == "failed"] == ["failed:DSD arrives whole (DoP)"]
    assert NM.notice_id("dop", "DSD decoding") == "failed:DSD arrives whole (DoP)"
    every = [NM.notice_id(f, v[0]) for f, v in NM.FAMILIES.items()]
    assert [x["id"] for x in DF.shown([{"id": i} for i in every], res)] == every
    assert [x["id"] for x in DF.said([{"id": i} for i in every], names=False)] == every


def test_a_refusal_names_the_failed_check_as_the_page_does(ctl):
    """"DSD decoding", never the key "dop", in the window's words and the API's."""
    digital(ctl, source="Test files", format="DSD", dsdRate=2822400)
    _, res = saved_run(ctl.settings, "DSD64 (2.8224 MHz)", "Test files", ctl._dac_device_id(ctl.settings))
    res["dac"]["paths"] = [{"name": k, "word": "failed"} for k in ("dop", "channels")]
    with ctl.lock:
        ctl.session.add_run("dac", copy.deepcopy(ctl.settings), E.Raw("dac", 192000, {}), res, None)
        api, say = ctl._dac_not_checked("thd", ctl.settings), ctl._dac_not_checked_say(ctl.settings)
    assert "failed its path checks (DSD decoding, Channel identification), so" in api
    assert "failed (DSD decoding, Channel identification). Put right" in say
    assert not [k for k in NM.CHECKS if NM.family(k)[1] in (k, NM.UNKNOWN_CHECK)]


def test_a_run_saved_under_the_earlier_names_is_no_figure_that_moved_when_it_is_recalculated():
    """0.78.0 stored "DoP decoding" in a DSD run's summary and "DoP lock: ..." in a limit's verdict: read as today's
    names on both sides of the comparison, so the names alone never say that a recalculated run differs."""
    now = present_run("Audio device")
    now["summary"] = "In this run, confirmed: Stream continuity; not checked: DSD decoding."
    now["dac"]["pathsWords"] = now["summary"]
    was = copy.deepcopy(now)
    was["summary"] = was["dac"]["pathsWords"] = now["summary"].replace("DSD decoding", "DoP decoding")
    name = "%s lock: the decoded tone's THD+N"
    graded = [{"ok": False, "more": [{"reading": name % w, "max": -100.0, "ok": False}]} for w in ("DSD", "DoP")]
    a, b = ({"results": RA.as_read(r), "verdict": RA.saved_deep(v)} for r, v in zip((now, was), graded))
    assert RA.same_figures(a, b) == []
    b["results"]["summary"] += " Edited."
    assert RA.same_figures(a, b) == ["results.summary"]


def test_no_list_of_settings_names_the_dsd_transport_of_a_run_from_test_files():
    """The setting keeps its value; the report's settings, a sequence's changes and the API's words leave it out where
    the player of the files makes the choice, and name it as before for an audio device."""
    f = ST.SCHEMA["dac"]["transport"]
    assert f.relevant.when == 'format == "DSD" and source != "Test files"' and f.choices == ("DoP",)
    for route, said in (("Audio device", True), ("Test files", False)):
        s = ST.defaults()
        s["dac"].update(source=route, format="DSD", device=SLOW)
        assert s["dac"]["transport"] == "DoP"
        for meas in ("dac", "thd"):
            rec = {"settings": s, "results": saved_run(s, "DSD64 (2.8224 MHz) over DoP", route)[1]}
            assert ("DSD transport DoP" in RP._dac_settings_text(rec, meas)) is said, (route, meas)
            assert (["DSD transport", "DoP"] in RP._setting_parts(rec, meas)) is said, (route, meas)
            draft = {"name": "x", "steps": [{"meas": meas, "settings": {"dac": {"transport": "DoP"}}}]}
            keys = [e["key"] for e in RC.changes(draft, project=s)["fromDefaults"]]
            assert ("transport" in keys) is said, (route, meas)
            draft["steps"][0]["settings"]["dac"]["source"] = "Test files"         # (the step's own source goes before the project's)
            assert "transport" not in [e["key"] for e in RC.changes(draft, project=s)["fromDefaults"]]


def test_format_words_and_the_folders_of_a_set():
    d = dict(ST.defaults()["dac"], format="DSD", dsdRate=2822400, source="Audio device")
    assert DS.format_words(d) == "DSD64 (2.8224 MHz) over DoP"
    assert DS.format_words(dict(d, source="Test files")) == "DSD64 (2.8224 MHz)"
    assert DS.format_words(dict(d, dsdRate=45158400)) == "DSD1024 (45.1584 MHz)"           # never sent over DoP
    # today's name first, the only one written; then the one of 0.78.0 and before, read alone
    assert DS.files_folders(d) == ["DAC test files, DSD64 (2.8224 MHz)", "DAC test files, DSD64 (2.8224 MHz) over DoP"]
    assert DS.files_folders(dict(d, format="PCM", rate=48000, bits=24)) == ["DAC test files, PCM 48 kHz 24-bit"]


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _strings(x)


def test_no_word_of_the_checks_names_dop_in_a_file_run():
    """Every sentence the checks' registry holds for the checks a DSD run makes, but the check's paragraph in the Guide,
    which says what a hiss means on either route."""
    held = [t for t in _strings([v for k, v in vars(NM).items() if not k.startswith("__") and isinstance(v, (dict, list, tuple))])
            if "DoP" in t and t != NM.INFO["dop"]]
    assert len(held) >= 5
    assert not [DF.said(t) for t in held if re.search(r"DoP|Dop ", DF.said(t))]


def test_a_readings_own_name_stays_in_the_result_and_is_reworded_where_shown():
    res = saved_run({}, "DSD64 (2.8224 MHz) over DoP", "Test files")[1]
    label = "DoP lock: the decoded tone's THD+N"               # (as every version stored it)
    res["dac"]["results"] = [{"readings": [{"key": "dopLock", "label": label, "reason": "DoP: L: none"}]}]
    kept = DF.today(res)["dac"]["results"][0]["readings"][0]
    assert kept["label"] == label and kept["reason"] == "DSD decoding: L: none"
    assert TM.shown_label(kept["label"]) == SH.saved_words(kept["label"]) == "DSD lock: the decoded tone's THD+N"


@pytest.mark.parametrize("route", ROUTES)
def test_the_lock_reading_has_one_name_and_a_limit_saved_under_the_earlier_one_still_grades_it(route):
    """"DSD lock" on the page, in the report, the CSV, the limits' list and a limit's verdict, on either route; what the
    run stored stays."""
    was, now = "DoP lock: the decoded tone's THD+N", "DSD lock: the decoded tone's THD+N"
    res = present_run(route)
    stored = [r["label"] for p in res["dac"]["results"] for r in p.get("readings") or [] if r["key"] == "dopLock"]
    assert stored == [was, was]
    page = PR.present("dac", {"results": res, "verdict": None, "runId": None})
    rows = [r[0] for r in RD.readings_rows("dac", res)]
    for where, words in {"page": page, "report": DV.report_section(res), "csv": DV.csv_rows(res), "limits": rows}.items():
        words = [t for t in _strings(words) if not TM.is_typed(t)]
        assert not [t[:200] for t in words if "DoP lock" in t] and any(t.startswith(now) for t in words), where
    rule = {"meas": "dac", "channel": "LR", "min": None, "margin": 0.0}
    for name in (was, now):
        for most, good in ((-90.0, True), (-100.0, False)):
            got, = LM.grade_rules("dac", res, [dict(rule, reading=name, max=most)])
            assert (got["reading"], got["ok"], got["passes"]) == (now, good, {"L": good, "R": good}), name
    placed = dict(rule, reading=was, max=-90.0, nth=0)
    assert rows[LM.rule_row("dac", RD.readings_rows("dac", res), placed)] == now
    saved = {"ok": False, "more": [dict(rule, reading=was, max=-100.0, ok=False)]}
    assert LM.verdict_now("dac", saved, res)["more"][0]["reading"] == now and saved["more"][0]["reading"] == was


@pytest.mark.parametrize("route", ROUTES)
def test_while_a_dsd_signal_is_made_the_progress_line_says_so_and_which(tmp_path, monkeypatch, route):
    """Rendering a part takes up to minutes at DSD1024; nothing plays meanwhile, and the line says what is made."""
    from dac.sim.presets import DEMO_DACS
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    need_native("the compiled modulator loop")
    every = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: [p for p in every(*a, **k) if p.name in ("dsd:t0", "dsd:t20")])
    s = ST.defaults()
    s["dac"].update(format="DSD", source=route, device="sim-dsd", acquisitionS=0.3)
    s["noise"]["mains"] = 50
    qa = QA403(FakeAnalyzer(realtime=False, seed=5), sample_rate=192000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    said = []
    player = DS.demo_player(tmp_path / "files", next(m for d, m in DEMO_DACS if d.id == "sim-dsd")(), qa=qa)
    ctx = E.Ctx(qa=qa, settings=s, progress=lambda k, n, words: said.append(words),
                pause=lambda words, details: player(details["number"]))
    ctx.dac_state_dir, ctx.dac_files_dir = tmp_path / "state", tmp_path / "files"
    raw = DS.acquire(ctx, "thd")
    making = [w for w in said if w.startswith("Making the test signal")]
    tones = ["Tone at 0 dB SA-CD", "Tone at −20 dB SA-CD"]
    if route == "Test files":
        assert making == [f"Making the test signal {i + 1} of 2: {t}" for i, t in enumerate(tones)]
        assert said[:2] == making and raw.meta["format"] == "DSD64 (2.8224 MHz)"          # both before a file plays
    else:
        assert making == [f"Making the test signal: {t}" for t in tones]
        assert said.index(making[0]) < next(i for i, w in enumerate(said) if w.startswith("Playing dsd:t0"))
        assert raw.meta["format"] == "DSD64 (2.8224 MHz) over DoP"
