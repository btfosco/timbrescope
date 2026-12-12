"""What a run stores is as 0.18.0 stored it for the same capture, and every number of its CSV is as 0.18.0 wrote it
(tests/fixtures/present/make_main_stored.py made the table from main's source): the build that writes a figure one way
changed only how the window writes and draws, and 0.20.0 the CSV's words alone (the window's, docs/api.md says what
moved), its hash taken again from this version. The flags a new run stores (made from its page's presentation for some
pages) carry no sign or digit the window added; the CSV carries no view the window draws beside the run's own (the
full-level crosstalk)."""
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


def test_every_number_of_the_csv_is_main_s(tmp_path):
    """Block by block, every cell of the CSV that is a number, as written, is main's for every kept run: the words around
    them may change, a number never (nor its place among its block's numbers)."""
    now = MK.table(tmp_path)
    keys = [k for k in MAIN if k.endswith("|numbers")]
    assert len(keys) > 150 and sum(len(MAIN[k]) for k in keys if isinstance(MAIN[k], dict)) > 300
    differ = []
    for k in keys:
        a, b = MAIN[k], now[k]
        if not (isinstance(a, dict) and isinstance(b, dict)):
            if a != b:                                 # (a CSV main could not write, by the error it met, or one only one wrote)
                differ.append((k, a if not isinstance(a, dict) else "written", b if not isinstance(b, dict) else "written"))
            continue
        differ += [(k, block) for block in sorted(set(a) | set(b)) if a.get(block) != b.get(block)]
    assert differ == [], differ[:10]


def test_the_numbers_test_sees_a_number_change():
    """The control: one number of a block changed, and its block no longer matches; a word changed, and none moves."""
    text = "run,r1\n\nreading,L,R\nTHD+N,−80 dB,−81 dB\n\ncolumn centre Hz,L max dBV\n20.0,-90.5\n30.0,-91.25\n"
    a = MK.numbers_digest(text)
    assert list(a) == ["0:column centre Hz"]
    assert MK.numbers_digest(text.replace("-91.25", "-91.26")) != a
    assert MK.numbers_digest(text.replace("THD+N,−80 dB", "THD+N,−80.0 dB")) == a


def test_the_test_sees_a_csv_change(tmp_path, monkeypatch):
    """The control: a CSV with the full-level crosstalk view's series in it no longer matches main's."""
    from app import dacviews as DV
    real = DV._view_table
    monkeypatch.setattr(DV, "_view_table", lambda res, full=True: real(res, True))
    now = MK.table(tmp_path)
    assert any(now[k] != MAIN[k] for k in MAIN if k.endswith("xtalk.json.gz|csv"))
