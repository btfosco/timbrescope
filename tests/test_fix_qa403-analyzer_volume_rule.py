"""An L1 the clock's gate rejects is no figure anywhere it is printed [design 8.4, 9.1, 9.3; AES17 6.2.1]: with the
volume control at maximum, the rule's words say where the control drives the output to L1 when L1 lies under full
scale; once L1 is a dash those words must not give the rejected figure, in the procedure's summary or in the record's
volume rule.

Planted: a simulated DAC with a cubic term (a3 0.08: THD+N about -34 dB at full scale, -40 dB some 3 dB under it, so
L1 lies under full scale) on a clock being steered (8 ppm of wander at 5 Hz, the gate's own test case), the control
set "At maximum"."""
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M

_native_dir = TA._native_dir
SENTENCE = "drives the output to L1 at"


@pytest.fixture(scope="module")
def steered_at_max(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("steered"), fs=96000, wander_ppm=8.0, wander_hz=5.0, a3=0.08)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(0.5))
    finally:
        b.close()
    DA.clear_cache()
    return DA.analyse(raw, TA.settings(control="At maximum", volume="100"))


def test_a_rejected_l1_is_not_given_by_the_volume_rule(steered_at_max):
    ml = next(M.Result.from_json(r) for r in steered_at_max["dac"]["results"] if r["procedure"] == "aes17.max_levels")
    l1 = [r for r in ml.readings if r.key == "l1Dbfs"]
    assert l1 and all(r.is_dash and "steered" in r.reason for r in l1), l1
    rec = steered_at_max["dac"]["record"]
    assert rec["l1Dbfs"] is None and "steered" in rec["l1Why"]
    rule = ml.record["volumeRule"]["words"]
    assert "at maximum (9.3 item 2)" in rule                           # the rule itself is still said
    assert SENTENCE not in rule, rule
    assert SENTENCE not in ml.summary, ml.summary
    assert SENTENCE not in rec["found"]["volumeRule"]["words"], rec["found"]["volumeRule"]
