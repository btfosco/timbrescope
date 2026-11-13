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
