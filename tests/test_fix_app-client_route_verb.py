"""The client's coverage of the routes is by verb and address: a GET of an address does not stand for the POST of it."""
import re

import pytest

pytest.importorskip("matplotlib")                    # tests/test_api_audit.py needs the app extras

from tests.test_api_audit import ROOT, routes_without_a_client_call  # noqa: E402

SRC = (ROOT / "app" / "client.py").read_text()


def test_the_post_of_the_self_test_has_its_own_client_call():
    assert ("POST", r"/api/v1/selftest") not in routes_without_a_client_call(SRC)


def test_a_client_with_the_get_but_not_the_post_of_an_address_is_found_short():
    # the client with every POST of the self-test address taken out (its GET left in)
    # (that address alone: the self-test's hook at /api/v1/selftest/reads is another address)
    cut = re.sub(r'self\.request\("POST", "/api/v1/selftest",', 'self.request("POST", "/api/v1/elsewhere",', SRC)
    assert 'self.get("/api/v1/selftest")' in cut and '"POST", "/api/v1/selftest"' not in cut
    assert routes_without_a_client_call(cut) == [("POST", r"/api/v1/selftest")]
