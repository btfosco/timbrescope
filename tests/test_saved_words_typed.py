"""Nothing a person typed is ever reworded (the closing round of the "saved" build): the words earlier versions stored
for what was stored are put in today's words only in the sentences the program wrote. A hand reading's label, a run's
note and a sequence's name typed as "Nothing was kept." or "Baseline kept for this analyzer" are shown, exported and
compared exactly as typed; a recalculation that differs only in a typed label says it differs. Demo only."""
import json
import re
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")

from test_trend_by_hand import controller, through                # noqa: E402

TYPED = ["Nothing was kept.", "Baseline kept for this analyzer"]


def _hand_run(tmp_path):
    c = controller(tmp_path)
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    j, _ = through(c, c.run("trend"), TYPED)
    rid = j["runIds"][-1]
    return c, rid


def _strings(x, out):
    if isinstance(x, str):
        out.append(x)
    elif isinstance(x, dict):
        for v in x.values():
            _strings(v, out)
    elif isinstance(x, list):
        for v in x:
            _strings(v, out)
    return out


def test_a_typed_label_is_shown_and_exported_as_typed(tmp_path):
    from app import readings as RD
    c, rid = _hand_run(tmp_path)
    try:
        shown = c.results("trend")
        words = " ".join(_strings(shown.get("present"), []))
        for t in TYPED:
            assert t in words, (t, "the presentation")
        assert "Nothing was saved." not in words and "Baseline saved for this analyzer" not in words
        rec = c.session.run_record(rid)
        f = Path(tempfile.mkdtemp(dir=tmp_path)) / "run.csv"
        RD.write_csv(f, "trend", rec)
        csv = f.read_text(encoding="utf-8")
        for t in TYPED:
            assert t in csv, (t, "the CSV")
        assert "Nothing was saved." not in csv and "Baseline saved for this analyzer" not in csv
        # (a run's note and the project's name typed so: as typed in the presentation, the CSV and a made report)
        c.set_note(rid, TYPED[0])
        c.patch_settings({"session": {"name": TYPED[1]}})
        rec = c.session.run_record(rid)
        assert rec.get("note") == TYPED[0]
        RD.write_csv(f, "trend", rec)
        csv = f.read_text(encoding="utf-8")
        assert TYPED[0] in csv and "Nothing was saved." not in csv
        from app import report as RP
        lines = [RP._log_line(e) for e in c.log()]
        assert not any("Nothing was saved." in x or "Baseline saved for this analyzer" in x for x in lines), lines
    finally:
        c.shutdown()


def test_a_recalculation_that_differs_only_in_a_typed_label_says_it_differs(tmp_path):
    from app import reanalyse as RA
    c, rid = _hand_run(tmp_path)
    try:
        assert RA.for_app(c, rid, {})["sameAsKept"] is True
        f = c.session.path / "runs" / f"{rid}.json"
        rec = json.loads(f.read_text(encoding="utf-8"))
        rec["results"]["hand"]["labels"][0] = "Nothing was saved."          # (a stored label, typed otherwise)
        for row in rec["results"]["hand"].get("rows") or []:
            if row.get("label") == TYPED[0]:
                row["label"] = "Nothing was saved."
        f.write_text(json.dumps(rec), encoding="utf-8")
        got = RA.for_app(c, rid, {})
        assert got["sameAsKept"] is False and got["differenceCount"] >= 1, got.get("differences")
    finally:
        c.shutdown()


def test_a_sequence_s_name_in_the_log_is_shown_as_typed_in_the_window_and_the_report(tmp_path, monkeypatch):
    from app.controller import Controller
    from app.store import Store
    from app import report as RP
    from test_window_js import window_js
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Log")
        c._log("job", "Sequence started: Nothing was kept, 3 steps")
        c._log("job", "Sequence started: Baseline kept for this analyzer, 2 steps")
        c._log("job", "Sequence cancelled: Nothing was kept, nothing kept")           # (0.37.0's ending: its tail mapped)
        log = [dict(e) for e in c.log()]
        h = window_js(tmp_path, "QA.S.log = %s; return QA.pages.extra('session');" % json.dumps(log), c.state(), {})
        import html
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))
        assert "Sequence started: Nothing was kept, 3 steps" in t and "Sequence started: Baseline kept for this analyzer, 2 steps" in t, t
        assert "Sequence cancelled: Nothing was kept, nothing saved" in t, t
        lines = [RP._log_line(e) for e in log]
        assert any(x.endswith("Sequence started: Nothing was kept, 3 steps") for x in lines), lines
        assert any(x.endswith("Sequence started: Baseline kept for this analyzer, 2 steps") for x in lines), lines
        assert any(x.endswith("Sequence cancelled: Nothing was kept, nothing saved") for x in lines), lines
    finally:
        c.shutdown()
