"""The points test of test_dac_app_record checks the record's block figures against the remainder the analysis really
split, not only against the record's own periods and period length [design F4/F5 5]: a record whose periods x period
frames disagree with that remainder must fail it."""
import pytest

from app import dacanalyse as DA
from dac import run as RUN
import test_dac_app_record as REC
from test_dac_app_record import reach_raw  # noqa: F401
from test_dac_app_analyse import _native_dir  # noqa: F401

TRIM = 1000     # samples taken off the split remainder: too few to change the default block or its count at 96 kHz


def test_the_points_test_fails_a_record_whose_grid_disagrees_with_the_remainder_split(reach_raw, monkeypatch):  # noqa: F811
    """The part's remainder is cut short after the split while its grid (periods, period frames) stays whole, so the
    points record says 1 x 96000 samples where 95000 were split; the figures still agree with the record's own
    arithmetic, and only a comparison with the analysed remainder finds the disagreement."""
    real = RUN.analyse_part

    def trimmed(*a, **k):
        part = real(*a, **k)
        if part.name == "pair:mod" and part.split is not None:
            part.split.remainder = {ch: r[:-TRIM] for ch, r in part.split.remainder.items()}
        return part

    monkeypatch.setattr(RUN, "analyse_part", trimmed)
    DA.clear_cache()
    try:
        with pytest.raises(AssertionError):
            REC.test_each_part_s_points_carry_the_default_block_s_and_each_procedure_s_own(reach_raw)
    finally:
        DA.clear_cache()


def test_the_points_test_holds_on_an_untouched_record(reach_raw):  # noqa: F811
    """The control: the same test, with nothing cut, passes."""
    DA.clear_cache()
    REC.test_each_part_s_points_carry_the_default_block_s_and_each_procedure_s_own(reach_raw)
