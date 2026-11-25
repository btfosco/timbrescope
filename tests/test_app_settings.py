import pytest

from app import settings as ST


def test_defaults_pass_their_own_checks():
    s = ST.defaults()
    assert ST.validate_patch(s, {}) == s
    pub = ST.schema_public()
    assert pub["thd"]["fft"]["choices"][-1] == 1048576 and pub["thd"]["level"]["max"] == 0.0


def test_values_are_coerced_and_checked():
    s = ST.defaults()
    t = ST.validate_patch(s, {"thd": {"fft": "32768", "range": "auto", "level": "−6", "win": "flat top"}})
    assert t["thd"]["fft"] == 32768 and t["thd"]["range"] == "Auto" and t["thd"]["level"] == -6.0 and t["thd"]["win"] == "Flat top"
    assert s["thd"]["fft"] == 131072                                  # the original isn't touched
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"thd": {"level": 1.0}})
    assert "ceiling" in str(e.value)
    for bad in ({"thd": {"fft": 1000}}, {"thd": {"nope": 1}}, {"nope": {}}, {"tvl": {"from": 0, "to": -10}},
                {"fr": {"stop": 30000}}, {"thd": {"band": "Custom", "lo": 500, "hi": 400}}, {"thd": {"freq": "abc"}}):
        with pytest.raises(ST.SettingsError):
            ST.validate_patch(s, bad)
    assert ST.validate_patch(s, {"tvf": {"settle": "none"}})["tvf"]["settle"] is None
    assert ST.validate_patch(s, {"analyzer": {"rate": 96000}, "fr": {"stop": 40000}})["fr"]["stop"] == 40000


def test_changes_split_into_next_run_and_applied():
    s = ST.defaults()
    snap = ST.defaults()
    t = ST.validate_patch(s, {"thd": {"range": 0, "win": "Flat top", "markers": "Off", "freq": 2000, "fundHz": 5000},
                              "path": {"chan": "Left"}})
    ch = ST.changes("thd", t, snap)
    assert [c["key"] for c in ch["run"]] == ["freq", "range", "chan"]
    assert [c["key"] for c in ch["applied"]] == ["win"]                # fundHz doesn't matter while fund is Generator
    assert ST.changes("noise", t, snap) == {"run": [], "applied": []}   # channels don't matter for noise
    assert ST.changes("thd", t, None) == {"run": [], "applied": []}     # nothing on show: nothing to compare with
    t2 = ST.validate_patch(s, {"fr": {"ppo": "12"}})
    assert ST.changes("fr", t2, snap)["run"] == []                       # points matter only when stepped
    t3 = ST.validate_patch(t2, {"fr": {"method": "Stepped"}})
    assert [c["key"] for c in ST.changes("fr", t3, snap)["run"]] == ["method", "ppo"]


def test_wiring():
    assert ST.wiring(ST.defaults()["path"]) == {"out": "balanced", "in": "balanced", "channels": "LR", "mixed": False}
    p = dict(ST.defaults()["path"], mode="Mixed", out="Unbalanced", chan="Right")
    assert ST.wiring(p) == {"out": "unbalanced", "in": "balanced", "channels": "R", "mixed": True}


def test_a_custom_band_with_no_fft_bin_and_a_typed_fundamental_past_the_rate_are_refused():
    """tones2-25: a Custom band 100-120 Hz at FFT 1024 (48 kHz: bins 46.9 Hz apart) and a Typed fundamental of 30 kHz at
    48 kHz were taken, and the analysis then failed with an internal error."""
    s = ST.defaults()
    for g in ("thd", "noise"):
        with pytest.raises(ST.SettingsError) as e:
            ST.validate_patch(s, {g: {"fft": 1024, "band": "Custom", "lo": 100.0, "hi": 120.0}})
        assert e.value.group == g and "holds no FFT bin at 1024 points (46.9 Hz apart): widen it or choose a larger FFT" in e.value.message
        assert ST.validate_patch(s, {g: {"fft": 2048, "band": "Custom", "lo": 100.0, "hi": 120.0}})[g]["band"] == "Custom"
    with pytest.raises(ST.SettingsError) as e:
        ST.validate_patch(s, {"thd": {"fund": "Typed", "fundHz": 30000.0}})
    assert e.value.key == "fundHz" and "below 22800 Hz" in e.value.message
    assert ST.validate_patch(s, {"thd": {"fund": "Generator", "fundHz": 30000.0}})["thd"]["fundHz"] == 30000.0
    assert ST.validate_patch(s, {"analyzer": {"rate": 192000}, "thd": {"fund": "Typed", "fundHz": 30000.0}})["thd"]["fundHz"] == 30000.0


def test_the_four_recommended_windows_are_one_list_carried_on_every_window_field():
    """[design F4/F5 3]: Hann, Blackman-Harris, the flat top and the
    Equiripple, held once (WINDOWS_RECOMMENDED) and published on each window field of GET /schema, in the field's order."""
    assert ST.WINDOWS_RECOMMENDED == ("Hann", "Blackman-Harris", "Flat top", "Equiripple")
    assert set(ST.WINDOWS_RECOMMENDED) <= set(ST.WINDOWS) and set(ST.WINDOW_KEYS) == set(ST.WINDOWS)
    pub = ST.schema_public()
    wins = sorted((g, k) for g, fields in pub.items() for k, f in fields.items() if "recommended" in f)
    assert wins == sorted((g, "win") for g in ("thd", "noise", "tvf", "tvl", "maxout", "trend", "gen")), wins
    for g, k in wins:
        assert pub[g][k]["recommended"] == ["Hann", "Blackman-Harris", "Flat top", "Equiripple"], g
        assert pub[g][k]["choices"] == list(ST.WINDOWS)
