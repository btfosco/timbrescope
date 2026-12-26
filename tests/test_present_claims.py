"""No claim moves: the Level & distortion runs frozen from 0.6.0's code (tests/fixtures/present/, analogue and DAC, a
clipped run, one channel played, a failed grade, a run a cancel cut short, a DAC run's older saved shapes) keep their
readings, bounds, intervals, standings, check verdicts, grades and series gaps, and a run made today makes the same
claims as the run frozen from 0.6.0 (the simulation is seeded, so the program makes the same run again: anything that
differs is the program's doing). What the page says of these runs names no clause, part code, check code, file or
path: the target the page is built to, marked where today's page does not meet it yet."""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from present_claims import FIXTURES, claims, frozen, load  # noqa: E402

import dac.native as N  # noqa: E402
from dac.pathcheck import PILOTS_LIMIT_WORDS  # noqa: E402


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.mark.parametrize("name", FIXTURES)
def test_each_fixture_s_claims_are_frozen_with_it(name):
    assert claims(load(name)) == frozen(name)


def test_a_run_made_today_makes_the_claims_frozen_from_0_6_0(tmp_path, monkeypatch):
    import as_0_59
    as_0_59.put_back(monkeypatch)              # (what later versions changed on purpose has tests of its own, named there)
    sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "present"))
    import make_fixtures as MF
    made = MF.make(tmp_path)
    assert sorted(made) == sorted(FIXTURES)
    for name, rec in made.items():
        got, want = claims(rec), frozen(name)
        # (changed on purpose in 0.27.0: a new run keeps the comparison on two ranges where nothing stood over the noise
        # quiet, its line in the run's checks "ok", outcome "noted"; its words as they were. The frozen run kept no
        # reasons, so it held it as "warn")
        if "top" in want and "top" in got:
            quiet = {c["text"] for c in (rec.get("results") or {}).get("checks") or [] if c.get("outcome") == "noted"}
            assert quiet == {t for _, t in want["top"] if t.startswith("K2 two ranges") and " not shown: " in t}, (name, quiet)
            # (changed on purpose after 0.59.0: continuity says after its result what the pilot tones can't show, and
            # "pilot tones" for "pilots"; its level and the rest of its words as they were)
            got = dict(got, top=[[lv, t.replace(f" {PILOTS_LIMIT_WORDS}.", "").replace("timed with the pilot tones around them", "timed by the pilots around them")] for lv, t in got["top"]])
            want = dict(want, top=[["ok" if t in quiet else lv, t] for lv, t in want["top"]])
        for k in want:
            assert got.get(k) == want[k], (name, k)


# -- what the page says of these runs ------------------------------------------------------------------------------------

# a clause or section number, a design reference, a part code, a check code, a file name or a path
FORBIDDEN = [
    (r"\(\d+\.\d+(?:\.\d+)*(?: item \d+)?\)", "a clause or section number in brackets"),
    (r"\b(?:AES17|IEC 60268-3|BS\.468|SB)\s?(?:-\d+)?\s\d+(?:\.\d+)+", "a clause number"),
    (r"\bSB [A-Z]\.\d|(?<=, )\d+\.\d+(?:\.\d+)*[a-z]?(?=\))|(?:(?<='s )|(?<=the ))\d+\.\d+\.\d+[a-z]? (?=[a-z])", "a bare clause number"),
    (r"\b(?:Decision|Appendix|clauses?|section)\s\d|\bclauses\b", "a design reference"),
    (r"\bkey: \w|\b(?:aes17|spectra|checks|lowlevel|turnback|stream|procedure)\.[a-z][\w]*", "an internal key"),
    (r"(?<![\w.])(?:dsd:|pcm:)?t\d{1,3}(?![\w.])", "a part code"),
    (r"\b[KX]\d{1,2}\b", "a check or procedure code"),
    (r"\b[\w-]+\.(?:wav|json|npz|csv|dsf|dff|pdf)\b", "a file name"),
    (r"(?:^|[\s(])/(?:Users|Volumes|private|tmp|home)/", "a path"),
]


def said_wrongly(text):
    return [(why, m.group(0)) for pat, why in FORBIDDEN for m in re.finditer(pat, text)]


def test_the_patterns_find_what_they_are_for():
    bad = ("K2 two ranges (t1) not shown · by the method of AES17 6.3.1 · (7.3) · file 0001-t0.wav · /Users/x/a"
           " · (not characterised, 7.6) · the 6.7.3 toggle · (SB D.2) · clauses 6.2.1 · key: thdn · aes17.thdn failed")
    found = {why for why, _ in said_wrongly(bad)}
    assert found == {"a clause or section number in brackets", "a clause number", "a part code",
                     "a check or procedure code", "a file name", "a path", "a bare clause number", "a design reference",
                     "an internal key"}
    assert not said_wrongly("macOS 27.2.1 · 0.6.0 · 2 V (within 0.05 dB)")
    assert not said_wrongly("THD+N −116.2 dB at −1.0 dBFS · H2 to H10 · 20 Hz – 20 kHz · 0.00016 %")


# where the page still says one of these: none (the page drawn from the presentation names none of them)
TODAY_FAILS = set()


def _page_text(tmp_path, name):
    from app import headline as HL
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    from tests.test_dac_window_pages import window
    rec = load(name)
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        ctl.new_project("Words", {"dut": "none"})
        if rec["results"].get("generic"):
            ctl.patch_settings({"dac": {"source": "Audio device"}})
        st, schema = ctl.state(), cl.schema()
        from app import present as PR
        res = rec["results"]
        if res.get("generic"):                     # a test-file run's header and a failed procedure, as the record keeps them
            res = json.loads(json.dumps(res))
            res["dac"]["record"]["header"] = {"manifest": "manifest.json", "reads": {}, "layout": "one folder"}
            res["checks"] = list(res.get("checks") or []) + [{"level": "bad", "id": "procedure.failed", "outcome": "failed",
                                                              "affects": ["aes17.thdn"], "procedure": "aes17.thdn",
                                                              "text": "The procedure aes17.thdn failed: ValueError: t1 too short."}]
            rec = dict(rec, results=res)
        # the film strip's card and the run line's flag, as the run list gives them
        flag = next((c["text"] for c in res.get("checks") or [] if c.get("level") != "ok"), "IN L: a check")
        st["runs"] = [{"id": rec.get("id") or "r0001", "meas": "thd", "created": rec.get("created") or "2026-11-01T10:00:00",
                       "summary": res.get("summary") or "", "flags": [{"level": "warn", "text": flag}], "dut": "none", "wiring": ""}]
        st["current"]["thd"] = rec.get("id") or "r0001"
        compare = None
        if res.get("generic"):                     # runs side by side: the record's readings, as the comparison gives them
            from app import dacviews as DV
            compare = {"t": {"runs": [{"id": "r0001", "label": "r0001"}, {"id": "r0002", "label": "r0002"}], "delta": "difference",
                             "analysis": "measured", "rows": [{"reading": r[0], "L": [r[1], r[1]], "R": [r[2], r[2]], "deltaL": "", "deltaR": ""}
                                                              for r in DV.readings_rows(res)]}}
        got = {"measurement": "thd", "runId": rec.get("id") or "r0001", "results": rec["results"], "verdict": rec.get("verdict"),
               "own": rec.get("own"), "headline": HL.headline("thd", rec["results"], rec.get("own")), "analysis": "as measured"}
        got["present"] = PR.present("thd", got, "as measured")
        # the page as it opens, then with every reading and every check open, each check's evidence too
        body = ("QA.S.results.thd = " + json.dumps(got) + "; QA.S.server.view.page = 'thd';"
                " var t = __tilesRead('thd'); QA.graph.render('thd');"
                + (" QA.S.compare = { thd: " + json.dumps(compare) + " };" if compare else "") +
                " var first = { tiles: t.html, banners: QA.pages.banners(), head: document.getElementById('graphHead').innerHTML,"
                " film: QA.pages.film('thd'), line: QA.pages.runLine('thd'), side: " + ("QA.pages.compare('thd')" if compare else "''") + " };"
                " QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: '*' } }; QA.S.ui.presentChecks = { thd: true };"
                " var all = QA.tiles('thd'), ev = (QA.S.results.thd.present.checks || []).map(function (k) {"
                "   QA.S.ui.presentCheck = { thd: { run: QA.S.results.thd.runId, id: k.id } }; return QA.tiles('thd'); }).join(' ');"
                " return { tiles: first.tiles, banners: first.banners, head: first.head, film: first.film, line: first.line, side: first.side,"
                " all: all, evidence: ev };")
        from tests.test_window_js import HELP  # noqa: F401  (loaded by window)
        ans = window(tmp_path, body, st, schema)
    finally:
        ctl.shutdown()
        srv.stop()
    html = " ".join(ans.values())
    return re.sub(r"<[^>]*>", " ", html.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'"))


@pytest.mark.skipif(sys.platform != "darwin", reason="the window's scripts run in JavaScriptCore (macOS)")
@pytest.mark.parametrize("name", [pytest.param(n, marks=pytest.mark.xfail(strict=True, reason="the target: today's page names them"))
                                  if n in TODAY_FAILS else n for n in FIXTURES])
def test_the_page_names_no_clause_part_or_check_code_file_or_path(tmp_path, name):
    text = _page_text(tmp_path, name)
    assert not said_wrongly(text), said_wrongly(text)[:8]
