"""[design 10.4 K3; 10.3 S12, which runs K3 for DSD]: K3 compares each figure read through the low-pass with the same
figure read without it. A figure read on one side only was not compared, so the check can't say it agrees: "confirmed"
only when every figure was compared and agreed. Where some were compared and some not, the words say how many of each,
never that none could be compared. "failed" still outranks "cannot tell"."""
import tests.test_dac_checks as TK
from dac import meas


def _k3(rec, procedure="checks.k3_lowpass"):
    res = meas.run(procedure, TK._inp({}, record=rec))
    TK._readable(res)
    return res.checks[0]


def test_figures_read_without_the_low_pass_only_keep_the_check_from_confirming():
    rec = TK._lp_record()
    rec["lowpass"]["with"] = rec["lowpass"]["with"][:1]          # only THD+N read through the filter; four without
    for proc in ("checks.k3_lowpass", "dsd.s12_lowpass"):
        c = _k3(rec, proc)
        assert c.word == "cannot tell", (proc, c.word, c.detail)
        assert "1 of 4" in c.detail, c.detail
        assert "3 read without the low-pass only" in c.detail, c.detail


def test_partial_coverage_is_not_called_zero_comparisons():
    rec = TK._lp_record()                                       # four matched and agreeing, h5 read with it only
    c = _k3(rec)
    assert c.word == "cannot tell"
    assert "No figure could be compared" not in c.detail, c.detail
    assert "4 of 5" in c.detail and "1 read with the low-pass only" in c.detail, c.detail


def test_a_failed_comparison_outranks_an_unmatched_figure():
    from dac.meas import checks as K
    resp = K._response(TK.LP_RESPONSE)
    upset = TK._lp_record(thdn_with=-103.0 + K._band_gain(resp, 20.0, 20000.0) - K._gain_at(resp, 1000.0))
    upset["lowpass"]["with"] = upset["lowpass"]["with"][:1]
    assert _k3(upset).word == "failed"


def test_every_figure_compared_and_agreeing_is_confirmed():
    rec = TK._lp_record()
    rec["lowpass"]["with"] = rec["lowpass"]["with"][:4]
    c = _k3(rec)
    assert c.word == "confirmed", c.detail
