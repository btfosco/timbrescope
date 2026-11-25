"""The help of GET /api/v1/setup names every setting an exported setup leaves out beyond the device's identity:
the DAC's audio device and the Generator's file where it is a path on this computer [design 12.2]."""
from app import settings as ST
from app.server import ROUTES


def _help(method, path):
    for m, pattern, _, h in ROUTES:
        if m == method and pattern == path:
            return h
    raise AssertionError(f"no route {method} {path}")


def test_get_setup_help_names_what_is_left_out():
    h = _help("GET", "/api/v1/setup")
    for g, k in ST.SETUP_PRIVATE:
        assert f"{g}.{k}" in h, h
    assert "gen.file" in h, h
    assert "path on this computer" in h, h
