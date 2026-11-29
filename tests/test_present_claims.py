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


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.mark.parametrize("name", FIXTURES)
def test_each_fixture_s_claims_are_frozen_with_it(name):
    assert claims(load(name)) == frozen(name)


def test_a_run_made_today_makes_the_claims_frozen_from_0_6_0(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "present"))
    import make_fixtures as MF
    made = MF.make(tmp_path)
    assert sorted(made) == sorted(FIXTURES)
    for name, rec in made.items():
        got, want = claims(rec), frozen(name)
        for k in want:
            assert got.get(k) == want[k], (name, k)


# -- what the page says of these runs ------------------------------------------------------------------------------------

# a clause or section number, a design reference, a part code, a check code, a file name or a path
FORBIDDEN = [
    (r"\(\d+\.\d+(?:\.\d+)*(?: item \d+)?\)", "a clause or section number in brackets"),
    (r"\b(?:AES17|IEC 60268-3|BS\.468|SB)\s?(?:-\d+)?\s\d+(?:\.\d+)+", "a clause number"),
    (r"\b(?:Decision|Appendix|clause|section)\s\d", "a design reference"),
    (r"(?<![\w.])(?:dsd:|pcm:)?t\d{1,3}(?![\w.])", "a part code"),
    (r"\b[KX]\d{1,2}\b", "a check or procedure code"),
    (r"\b[\w-]+\.(?:wav|json|npz|csv|dsf|dff|pdf)\b", "a file name"),
    (r"(?:^|[\s(])/(?:Users|Volumes|private|tmp|home)/", "a path"),
]


def said_wrongly(text):
    return [(why, m.group(0)) for pat, why in FORBIDDEN for m in re.finditer(pat, text)]


def test_the_patterns_find_what_they_are_for():
    bad = ("K2 two ranges (t1) not shown · by the method of AES17 6.3.1 · (7.3) · file 0001-t0.wav · /Users/x/a")
    found = {why for why, _ in said_wrongly(bad)}
    assert found == {"a clause or section number in brackets", "a clause number", "a part code",
                     "a check or procedure code", "a file name", "a path"}
    assert not said_wrongly("THD+N −116.2 dB at −1.0 dBFS · H2 to H10 · 20 Hz – 20 kHz · 0.00016 %")


# where the page as it stands still says one of these (the DAC's checks, by their codes and parts): the target
TODAY_FAILS = {"dac_thd", "dac_thd_old_readings", "dac_thd_old_series", "dac_thd_old_records"}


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
        got = {"measurement": "thd", "runId": rec.get("id") or "r0001", "results": rec["results"], "verdict": rec.get("verdict"),
               "own": rec.get("own"), "headline": HL.headline("thd", rec["results"], rec.get("own"))}
        body = ("QA.S.results.thd = " + json.dumps(got) + "; QA.S.server.view.page = 'thd';"
                " var t = __tilesRead('thd'); QA.graph.render('thd');"
                " return { tiles: t.html, banners: QA.pages.banners(), head: document.getElementById('graphHead').innerHTML };")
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
