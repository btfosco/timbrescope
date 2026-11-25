"""The error table of the API reference names the refusals of analysing a run again (POST /api/v1/runs/{id}/analyse),
which reach the API as app.reanalyse.Refused turned into the same code and status, and not those only the command line
(python -m app.reanalyse) gives."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import gen_api_reference as G  # noqa: E402


def test_the_refusals_of_analysing_again_are_in_the_error_table_with_their_status():
    errors = G.errors()
    want = {"capture_setting": "400", "label_setting": "400", "no_such_setting": "400",
            "no_such_measurement": "409", "project_changed": "409"}
    for code, status in want.items():
        assert code in errors, code
        assert errors[code][0] == status, (code, errors[code])
    assert errors["capture_setting"][1].startswith("… (…) says what was captured")
    assert errors["project_changed"][1].startswith("The project was closed or opened again while … was being analysed")
    table = G.render()
    for code, status in want.items():
        assert f"| `{code}` | {status} | " in table, code


def test_refusals_only_the_command_line_gives_are_not_listed_as_api_errors():
    errors = G.errors()
    for code in ("project_in_use", "project_not_writable", "session_unreadable"):
        assert code not in errors, code
    assert errors["no_such_project"][0] == "404"
    assert errors["no_recording"][0] == "409, 500"
