"""The capture rate against the DAC's clock, in that direction [design 8.4]: the words app.dacanalyse writes and the
record row app.dacviews prints (window, report and CSV)."""
import csv
import io
import types

import pytest

from app import dacanalyse as DA
from app import dacviews as V
from dac import text as T
from dac.model import ClockFit

FS = 96000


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
# The capture rate against the DAC's clock [design 8.4]: the fit's ratio is the DAC's time over the capture's, so the
# capture against the DAC is its reciprocal
# ---------------------------------------------------------------------------------------------------------------------

def _clock_part(a1):
    fit = ClockFit(FS, 48000, (0.0, a1, 0.0), 1e-9, "own")
    return types.SimpleNamespace(grid=types.SimpleNamespace(fit=fit), name="t1")


def test_the_capture_rate_words_are_the_reciprocal_of_the_dac_s_offset():
    blk = DA._clock_block(None, _clock_part(1.0001), 997.0, 100e-9, 10.0)
    assert blk["ppm"] == pytest.approx(100.0, abs=1e-6)                 # the DAC against the capture
    cr = blk["captureRate"]
    want = (1.0 / 1.0001 - 1.0) * 1e6                                    # -99.990001 ppm
    assert want == pytest.approx(-99.990001, abs=1e-6)
    assert cr["offsetPpm"] == pytest.approx(100.0, abs=1e-6)             # kept as saved records hold it
    assert T.minus("-99.99 ppm") in cr["words"], cr["words"]


def test_the_record_row_prints_the_capture_against_the_dac():
    """A saved record holds offsetPpm as the DAC against the capture (+100 ppm): the row turns it round."""
    rec = {"route": "Audio device",
           "capture": {"nominalHz": FS, "label": "relative to the analyzer's clock, of unknown accuracy",
                       "confirmed": {"nominalHz": FS, "ratioToDac": 1.0001, "offsetPpm": 100.0}}}
    rows, _ = _all_text(_result(rec))
    row = next(r for r in rows if r[0] == "Analyzer sample rate as confirmed")
    assert row[1].startswith(f"96000 Hz nominal, {T.minus('-99.99')}") or \
        row[1].startswith(f"96000 Hz nominal, {T.minus('-100')} ppm"), row
    assert "+100 ppm" not in row[1], row
