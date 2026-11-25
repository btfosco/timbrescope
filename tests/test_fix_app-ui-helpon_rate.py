"""The sample rate's help says when the rate check runs and what its tone and image can show [design 6.2, "Rate"].

Only the DAC page's run plays the rate-check tone and runs path.rate (app.dacanalyse.PROCEDURES); a noise run, or
any other page's, does not. Its words are those of dac.pathcheck: an image where a converter at the signal's rate puts
it is "confirmed", yet samples repeated into a converter at a multiple of the rate leave the same image, so it does
not show the converter's own rate; no image seen is "not shown"; a tone removed by a filter is "cannot tell"."""
import json
from pathlib import Path

from app.dacanalyse import PROCEDURES

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))


def _rate_help() -> str:
    return " ".join(HELP["topics"]["dac_rate"]["paras"])


def test_the_rate_check_runs_with_the_dac_page_only():
    assert [m for m, procs in PROCEDURES.items() if "path.rate" in procs] == ["dac"]
    assert "path.rate" not in PROCEDURES["noise"]


def test_the_rate_help_does_not_promise_a_measured_confirmation_on_every_run():
    text = _rate_help()
    assert "every run" not in text.lower(), text
    assert "confirms it by measurement" not in text, text
    assert "DAC page" in text, text


def test_the_rate_help_names_what_the_check_cannot_show():
    text = _rate_help()
    for word in ("confirmed", "not shown", "cannot tell", "failed"):
        assert word in text, (word, text)
    # the image shows where a converter at the signal's rate puts it, not the converter's own rate
    assert "where the DAC really runs" not in text, text
    assert "multiple of the rate" in text, text
