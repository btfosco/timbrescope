"""THD+N's band to 30 or 80 kHz, the "common values of high-frequency cutoff" of older specs (Metzler, AMH p.31), where
the sample rate reaches them; asked for beyond it, the band is cut there and the result says so."""
from app import engine as E
from app import settings as ST


def test_the_wide_bands_and_where_the_rate_cuts_them():
    s = ST.validate_patch(ST.defaults(), {"thd": {"band": "20-80k"}})
    assert E.band_of(s["thd"], 192000) == (20.0, 80000.0) and E.band_checks(s["thd"], 192000) == []
    lo, hi = E.band_of(s["thd"], 48000)
    assert hi < 24000
    w = E.band_checks(s["thd"], 48000)
    assert len(w) == 1 and "80 kHz" in w[0]["text"] and "192 kHz reaches it" in w[0]["text"]
    s30 = ST.validate_patch(ST.defaults(), {"noise": {"band": "20-30k"}})
    assert E.band_of(s30["noise"], 96000) == (20.0, 30000.0) and "96 kHz reaches it" in E.band_checks(s30["noise"], 48000)[0]["text"]
    assert E.band_checks(ST.defaults()["thd"], 48000) == []


def test_bands_weight_their_edge_bins_sit_on_the_iec_grid_and_leave_unresolved_bands_out():
    """A51: whole bins by their centre moved the low bands +/-1 dB at 32k; base-2 centres with exact labels."""
    import math
    import numpy as np
    from app import engine as E
    from qa403 import measure as M
    fs = 48000
    rng = np.random.default_rng(4)
    for n in (32768, 8192):
        sps = {c: M.average_spectra([1e-3 * rng.standard_normal(n) for _ in range(16)], fs, "hann", "power") for c in "LR"}
        B = E.band_graph(sps, fs, 3)
        # white noise: every band's level is its width in dB (10 log10 of the band in hertz) over the density
        dens = 10 * math.log10(1e-6 / (fs / 2))
        for fc, lo, hi, v in zip(B["f"], B["lo"], B["hi"], B["L"]):
            sigma = 4.34 / math.sqrt(max(1.0, (hi - lo) / (fs / n)) / 1.5 * 16)    # the band's own scatter: its independent bins (Hann: 1.5 a bin) x averages
            assert abs(v - (dens + 10 * math.log10(hi - lo))) < max(0.3, 4.5 * sigma), (n, fc, v)
        assert B["base"] == "Base 10" and 1000.0 in B["f"]
        if n == 32768:
            assert B["nominal"][:3] == [20.0, 25.0, 31.5] and B["unresolved"] == 0 and B["nominal"][-1] == 20000.0 and len(B["f"]) == 31
        else:
            assert B["unresolved"] >= 1 and B["nominal"][0] >= 31.5                # 5.9 Hz bins: the lowest thirds can't be resolved
    sps4 = {c: M.spectrum(1e-3 * rng.standard_normal(4096), fs, "hann") for c in "LR"}
    B4 = E.band_graph(sps4, fs, 3)
    assert B4["unresolved"] >= 1 and B4["f"][0] > 20.0                     # the 20 and 25 Hz bands can't be resolved at 4k
    # base 2 on request; even bands sit half a band off the 1 kHz line
    B2 = E.band_graph(sps, fs, 3, "Base 2")
    assert B2["base"] == "Base 2" and any(abs(f - 1000.0) < 1e-6 for f in B2["f"]) and any(abs(f - 2000.0) < 1e-6 for f in B2["f"])
    B6 = E.band_graph(sps, fs, 6)
    assert not any(abs(f - 1000.0) < 1.0 for f in B6["f"]) and any(abs(math.log(f / 1000.0) / math.log(10 ** 0.3) * 6 - 0.5) < 1e-6 for f in B6["f"])
    p, w = E.band_power(np.array([10.0, 20.0, 30.0]), 10.0, np.array([1.0, 1.0, 1.0]), 15.0, 30.0)
    assert p == 1.5 and w == 1.5                                           # half of the 20 Hz bin's cell and half of the 30 Hz one


def test_a_band_with_nothing_left_under_the_rate_is_refused_in_words():
    """sweeps2-25: a Custom band whose bottom is at or above 0.45 x the rate was cut to nothing, and the analysis failed
    after the sweep had played ('attempt to get argmax of an empty sequence')."""
    import pytest
    g = {"band": "Custom", "lo": 21700.0, "hi": 22000.0}
    with pytest.raises(E.MeasureError) as e:
        E.band_of(g, 48000)
    assert str(e.value) == ("The band asked for, 21.7 to 22 kHz, lies above 21.6 kHz, the most this rate reads "
                            "(0.45 × 48 kHz): choose a band under it, or 96 kHz.")
    assert E.band_of(g, 96000) == (21700.0, 22000.0)
    with pytest.raises(E.MeasureError, match="ends at or below where it starts"):
        E.band_of({"band": "Custom", "lo": 5000.0, "hi": 1000.0}, 48000)
