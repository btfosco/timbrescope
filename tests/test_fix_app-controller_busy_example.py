"""The API reference's error table gives, for `busy`, the refusal a person usually meets (a measurement running), not
the one said only while the app quits, whichever the code checks first; nothing the app says is changed."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import gen_api_reference as G  # noqa: E402


def test_the_busy_row_names_a_running_measurement():
    status, text = G.errors()["busy"]
    assert status == "409"
    assert text.startswith("A measurement is running"), text
    assert "| `busy` | 409 | A measurement is running" in G.render()


def test_other_codes_keep_their_first_message():
    errors = G.errors()
    assert errors["project_changed"][1].startswith("The project was closed or opened again while … was being analysed")
