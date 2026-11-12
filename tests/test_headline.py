"""A result in a sentence of plain words, and what counts as good."""
from app import headline as HL
from app import settings as ST


def test_a_distortion_reading_in_words():
    ch = {"thdn": -42.0, "level": 9.03, "watts": 1.0, "polarity": "same",
          "made": {"most": "thd", "share": {"thd": 0.97, "hum": 0.02, "noise": 0.01}, "humKind": None},
          "harmonics": [{"n": 2, "dbc": -42.3}, {"n": 3, "dbc": -61.0}, {"n": 4, "dbc": None}]}
    h = HL.headline("thd", {"channels": {"L": ch, "R": dict(ch)}, "summary": "THD+N -42.0 / -42.0 dB"})
    assert h["text"] == "THD+N is −42.0 dB (0.794 %) at 2.83 V, 1 W: nearly all distortion, the second harmonic largest."
    assert h["good"].startswith("For scale:") and "valve" in h["good"]
    hum = dict(ch, made={"most": "hum", "share": {"thd": 0.1, "hum": 0.8, "noise": 0.1}, "humKind": {"name": "twice the mains: ripple", "text": ""}}, polarity="inverted")
    t = HL.headline("thd", {"channels": {"L": hum, "R": ch}})["text"]
    assert "mostly hum (twice the mains: ripple)" in t and t.endswith("One channel is inverted against the other.")
    t = HL.headline("thd", {"channels": {"L": ch}}, {"same": True, "close": True, "least": 0.2})["text"]
    assert "the analyzer’s own floor" in t
    assert "Only 3 dB above the analyzer’s own" in HL.headline("thd", {"channels": {"L": ch}}, {"same": False, "close": True, "least": 3.2})["text"]


def test_a_noise_reading_in_words_and_the_rest_by_their_summary():
    n = {"rms": -92.0, "humShare": 0.82, "humKind": {"name": "the mains frequency itself", "text": ""}}
    h = HL.headline("noise", {"weighting": "A", "channels": {"L": n, "R": dict(n, rms=-95.0, humShare=0.1)}})
    assert h["text"] == "Noise is −92.0 dBV / −95.0 dBV (25.1 µV), A-weighted: mostly hum (the mains frequency itself)."
    q = HL.headline("noise", {"weighting": "None", "channels": {"L": {"rms": -111.9, "humShare": 0.005}}}, {"same": True})["text"]
    assert "hiss, with no hum to speak of" in q and "at least this quiet" in q
    assert HL.headline("fr", {"summary": "Flat within ±0.02 dB, 20 Hz – 20 kHz"})["text"] == "Flat within ±0.02 dB, 20 Hz – 20 kHz."
    assert HL.headline("zout", None) is None and HL.headline("gen", {"summary": "Played"})["good"] == ""
    assert set(ST.MEASUREMENTS) <= set(HL.GOOD)                          # every measurement has its yardstick (or says it has none)
