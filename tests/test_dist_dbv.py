"""The level sweep's distortion as levels, dBV (Metzler, AMH p.86): a choice of the level sweep's alone."""
import pytest

from app import settings as ST


def test_dbv_is_offered_on_the_level_sweep_only():
    assert ST.validate_patch(ST.defaults(), {"tvl": {"dist": "dBV"}})["tvl"]["dist"] == "dBV"
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"tvf": {"dist": "dBV"}})
