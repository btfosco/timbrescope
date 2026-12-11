"""What a run stores and what its CSV gives are as 0.18.0 gave them for the same capture: the build that writes a figure
one way changes only how the window writes and draws (tests/fixtures/present/make_main_stored.py made the table from
main's source). The flags a new run stores (made from its page's presentation for some pages) carry no sign or digit
the window added; the CSV carries no view the window draws beside the run's own (the full-level crosstalk)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
sys.path.insert(0, str(HERE))

import make_main_stored as MK  # noqa: E402

MAIN = json.loads((HERE / "main_stored.json").read_text(encoding="utf-8"))


def test_what_a_run_stores_and_its_csv_are_main_s(tmp_path):
    now = MK.table(tmp_path)
    assert set(now) == set(MAIN) and len(MAIN) > 1000
    differ = [k for k in MAIN if now[k] != MAIN[k]]
    assert differ == [], differ[:10]


def test_the_test_sees_a_csv_change(tmp_path, monkeypatch):
    """The control: a CSV with the full-level crosstalk view's series in it no longer matches main's."""
    from app import dacviews as DV
    real = DV._view_table
    monkeypatch.setattr(DV, "_view_table", lambda res, full=True: real(res, True))
    now = MK.table(tmp_path)
    assert any(now[k] != MAIN[k] for k in MAIN if k.endswith("xtalk.json.gz|csv"))
