"""The API reference is generated from the code; it must be up to date, and the guide must name every endpoint."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_api_reference_is_up_to_date():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_api_reference as G
    assert (ROOT / "docs" / "api-reference.md").read_text(encoding="utf-8") == G.render(), \
        "docs/api-reference.md is out of date: run python scripts/gen_api_reference.py"


def test_the_guide_mentions_every_endpoint():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_api_reference as G
    from app.server import ROUTES
    guide = (ROOT / "docs" / "api.md").read_text(encoding="utf-8")
    missing = []
    for _, pattern, _, _ in ROUTES:
        path = G.path_of(pattern)
        tail = path.replace("/api/v1", "") or "/api/v1"
        probe = re.sub(r"\{\w+\}", "{", tail).split("{")[0].rstrip("/") or tail
        if probe not in guide:
            missing.append(path)
    assert not missing, f"docs/api.md doesn't mention {missing}"
