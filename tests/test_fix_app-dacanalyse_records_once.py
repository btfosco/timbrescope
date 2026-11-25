"""Each record of a digital run goes into the continuity check once [design 7.3, 7.2 items 2, 3].

dac.pathcheck's continuity takes a part's reading one range up and its first range read again as records of their own;
the analysis hands it the parts as they are, so no record appears twice under two names."""
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import run as RUN


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("once"), fs=96000, noise_v=1e-6)
    try:
        return TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "two")])
    finally:
        b.close()


def test_every_record_is_judged_once(raw):
    assert raw.meta["parts"][0]["up"] and raw.meta["parts"][0]["again"]
    DA.clear_cache()
    res = DA.analyse(raw, TA.settings())
    cont = next(p for p in res["dac"]["paths"] if p["name"] == "continuity")
    labels = sorted(cont["figures"]["parts"])
    assert labels == ["t1", "t1 one range up", "t1 read again"], labels
