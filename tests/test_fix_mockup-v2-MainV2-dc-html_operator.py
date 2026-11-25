"""The interface mockup's example session names a synthetic operator, not a real person."""

import re
from pathlib import Path

MOCKUP = Path(__file__).resolve().parent.parent / "mockup" / "v2" / "MainV2.dc.html"


def test_mockup_session_operator_is_synthetic():
    text = MOCKUP.read_text(encoding="utf-8")
    m = re.search(r"session:\s*\{[^}]*\boperator:\s*'([^']*)'", text)
    assert m, "session fixture with an operator not found in the mockup"
    assert m.group(1) == "Example operator"
