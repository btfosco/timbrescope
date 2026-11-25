"""The file header's entry in the record and in its rows in the window, the report and the CSV (app.dacanalyse,
app.dacviews): the files' layout, and no folder of the person's [design 11.1]."""
import csv
import io
import types

from app import dacanalyse as DA
from app import dacviews as V

FS = 96000
PRIVATE = "/Volumes/someone-private/timbrescope-test-files"


def _result(record):
    return {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {}, "R": {}},
            "dac": {"route": "Test files", "device": {"id": "files", "name": "Test files"}, "format": "PCM 48 kHz",
                    "results": [], "paths": [], "record": dict(record), "clock": {}, "sentence": "", "headline": [],
                    "l1Dbfs": None, "l2V": None}}


def _all_text(res):
    rows = V.readings_rows(res)
    blocks = V.report_section(res)
    buf = io.StringIO()
    csv.writer(buf).writerows(rows + V.csv_rows(res))
    return rows, " ".join(" ".join(r) for b in blocks for r in b["rows"]) + " " + buf.getvalue()


# ---------------------------------------------------------------------------------------------------------------------
# The file header's folder [design 11.1]: the record names the files' layout, not where on the computer they were
# ---------------------------------------------------------------------------------------------------------------------

def test_a_stored_header_s_folder_is_not_printed_but_the_rest_of_it_is():
    """A result saved before the folder was left out of the record still holds it: none of the views print it."""
    rec = {"route": "Test files", "header": {"folder": PRIVATE, "manifest": "manifest.json", "reads": {},
                                             "layout": {"symbols": 16}}}
    rows, text = _all_text(_result(rec))
    assert "someone-private" not in text and PRIVATE not in text
    head = [r for r in rows if r[0].lower().startswith("file header")]
    assert head and "manifest.json" in head[0][1], rows


def test_the_analysis_leaves_the_folder_out_of_the_record():
    meta = {"header": {"folder": PRIVATE, "manifest": "manifest.json", "reads": {}, "layout": {"symbols": 16}}}
    raw = types.SimpleNamespace(meta=meta)
    rec = DA._base_record(raw, {}, DA._dac_settings({}), {}, FS, {}, "", [])
    assert "folder" not in rec["header"] and rec["header"]["manifest"] == "manifest.json"
