"""A result in a sentence of plain words, and what counts as good."""
from app import headline as HL
from app import settings as ST


def test_a_distortion_reading_in_words():
    ch = {"thdn": -42.0, "level": 9.03, "watts": 1.0, "polarity": "same",
          "made": {"most": "thd", "share": {"thd": 0.97, "hum": 0.02, "noise": 0.01}, "humKind": None},
          "harmonics": [{"n": 2, "dbc": -42.3}, {"n": 3, "dbc": -61.0}, {"n": 4, "dbc": None}]}
    h = HL.headline("thd", {"channels": {"L": ch, "R": dict(ch)}, "summary": "THD+N -42.0 / -42.0 dB"})
    assert h["text"] == "THD+N is −42.0 dB (0.794 %) at 2.83 V, 1 W: nearly all distortion, the second harmonic largest."
    assert h["good"].startswith("For scale (rules of thumb):") and "valve" in h["good"]
    hum = dict(ch, made={"most": "hum", "share": {"thd": 0.1, "hum": 0.8, "noise": 0.1}, "humKind": {"name": "twice the mains: ripple", "text": ""}}, polarity="inverted")
    t = HL.headline("thd", {"channels": {"L": hum, "R": ch}})["text"]
    assert "mostly hum (twice the mains: ripple)" in t and t.endswith("One channel reads inverted against the other (or lags it by about half a cycle).")
    t = HL.headline("thd", {"channels": {"L": ch}}, {"same": True, "close": True, "least": 0.2})["text"]
    assert "the analyzer’s own floor" in t
    assert "Only 3.2 dB above the analyzer’s own" in HL.headline("thd", {"channels": {"L": ch}}, {"same": False, "close": True, "least": 3.2})["text"]
    # just short of the three-times margin (9.54 dB): to a tenth, never rounded up to a figure that would be clear of it
    t = HL.headline("thd", {"channels": {"L": ch}}, {"same": False, "close": True, "least": 9.5})["text"]
    assert "Only 9.5 dB above the analyzer’s own: part of it is the analyzer’s." in t, t


def test_a_noise_reading_in_words_and_the_rest_by_their_summary():
    n = {"rms": -92.0, "humShare": 0.82, "humKind": {"name": "the mains frequency itself", "text": ""}}
    h = HL.headline("noise", {"weighting": "A", "channels": {"L": n, "R": dict(n, rms=-95.0, humShare=0.1)}})
    assert h["text"] == "Noise is −92.0 dBV / −95.0 dBV (25.1 µV), A-weighted: mostly hum (the mains frequency itself)."
    q = HL.headline("noise", {"weighting": "None", "channels": {"L": {"rms": -111.9, "humShare": 0.005}}}, {"same": True})["text"]
    assert "hiss, with no hum to speak of" in q and "at least this quiet" in q
    q = HL.headline("noise", {"weighting": "None", "channels": {"L": {"rms": -111.9, "humShare": 0.005}}}, {"same": False, "close": True, "least": 9.5})["text"]
    assert "Only 9.5 dB above the analyzer’s own noise: part of it is the analyzer’s." in q, q
    assert HL.headline("fr", {"summary": "Flat within ±0.02 dB, 20 Hz – 20 kHz"})["text"] == "Flat within ±0.02 dB, 20 Hz – 20 kHz."
    assert HL.headline("zout", None) is None and HL.headline("gen", {"summary": "Played"})["good"] == ""
    assert set(ST.MEASUREMENTS) <= set(HL.GOOD)                          # every measurement has its yardstick (or says it has none)


def test_the_noise_headline_quotes_the_detected_figure_and_takes_the_external_gain_off():
    """A53: it quoted the RMS whatever the detector, and ignored the external gain the tiles subtract."""
    from app import headline as HL
    r = {"channels": {"L": {"rms": -73.5, "detected": -69.4, "humShare": 0.01}, "R": {"rms": -73.7, "detected": -69.6, "humShare": 0.01}},
         "weighting": "468", "detector": "Quasi-peak", "qpRead": "Mean", "summary": "x"}
    t = HL.headline("noise", r)["text"]
    assert "−69.4" in t and "quasi-peak" in t and "468-weighted" in t and "−73.5" not in t
    t2 = HL.headline("noise", r, ext_db=20.0)["text"]
    assert "−89.4" in t2 and "input-referred (less the 20 dB external gain)" in t2 and "output" not in t2     # audit reports-10: the tile's word


def test_with_external_gain_the_headlines_say_the_figures_are_input_referred():
    """window-1: less the external gain a noise figure is the device's input noise, not its output's; the THD headline
    quoted the analyzer's level beside a Level tile showing it less the gain, and named no point."""
    n = HL.headline("noise", {"weighting": "None", "channels": {"L": {"rms": -97.0, "humShare": 0.5}}}, ext_db=20.0)["text"]
    assert n.startswith("Noise is −117.0 dBV (1.41 µV), unweighted, input-referred (less the 20 dB external gain):") and "device's output" not in n
    ch = {"thdn": -60.0, "level": 6.0206, "watts": None}
    t = HL.headline("thd", {"channels": {"L": ch}}, ext_db=20.0)["text"]
    assert "at 200 mV input-referred (2 V at the analyzer)" in t
    t = HL.headline("thd", {"channels": {"L": dict(ch, watts=0.5)}}, ext_db=20.0)["text"]
    assert "at 200 mV input-referred (2 V at the analyzer, 500 mW)" in t
    assert "at 2 V." in HL.headline("thd", {"channels": {"L": ch}})["text"]          # no gain: as before
    r3 = {"channels": {"L": {"rms": -73.5, "detected": None, "humShare": 0.01}, "R": {"rms": -73.7, "detected": None, "humShare": 0.01}}, "weighting": "A", "detector": "RMS"}
    assert "−73.5" in HL.headline("noise", r3)["text"] and "rms" not in HL.headline("noise", r3)["text"].lower()


def test_the_distortion_headline_reads_only_the_channels_played_and_names_an_inverted_one_beside_an_unclear_one():
    """channels-2: with one channel played the silent input's noise gave the worst THD+N and a polarity; an inverted
    channel beside an unclear one was said to be 'inverted against the other'."""
    ch = {"thdn": -100.0, "level": 0.0, "polarity": "same"}
    noise = {"thdn": 30.0, "level": -113.0, "polarity": "inverted"}
    t = HL.headline("thd", {"tone": {"channels": "L"}, "channels": {"L": ch, "R": noise}})["text"]
    assert t.startswith("THD+N is −100.0 dB") and "inverted" not in t and "30.0" not in t
    t = HL.headline("thd", {"tone": {"channels": "LR"}, "channels": {"L": dict(ch, polarity="unclear"), "R": dict(ch, polarity="inverted")}})["text"]
    assert t.endswith("The right channel reads inverted (or is delayed by about half a cycle).")
    t = HL.headline("thd", {"tone": {"channels": "LR"}, "channels": {"L": ch, "R": dict(ch, polarity="inverted")}})["text"]
    assert t.endswith("One channel reads inverted against the other (or lags it by about half a cycle).")


def test_an_inverted_reading_says_a_delay_of_half_a_cycle_reads_the_same():
    """channels2-6: a device that only delays by 0.5 ms at 1 kHz reads -177.8 degrees, and the headline said flatly
    'The output is inverted.': one tone can't tell the two apart."""
    ch = {"thdn": -103.0, "level": -10.0, "phase": -177.8, "polarity": "inverted"}
    t = HL.headline("thd", {"tone": {"channels": "LR", "hz": 1000.0}, "fundamentalHz": 1001.2, "channels": {"L": ch, "R": dict(ch)}})["text"]
    assert "The output is inverted." not in t
    assert t.endswith("The tone’s phase reads inverted at 1 kHz: the output is inverted, or the device delays it by about half a cycle, 500 µs."), t
    same = dict(ch, phase=2.3, polarity="same")
    t = HL.headline("thd", {"tone": {"channels": "LR"}, "fundamentalHz": 100.0, "channels": {"L": same, "R": ch}})["text"]
    assert t.endswith("One channel reads inverted against the other at 100 Hz (or lags it by about half a cycle, 5 ms)."), t


def test_the_readings_polarity_row_says_a_delay_of_half_a_cycle_reads_the_same():
    """b18-polarity-rows: the headline hedged an inverted reading (or a delay of half a cycle at this frequency), but the
    readings' Polarity row still said a flat 'inverted' (Level & distortion) and 'Inverted' (Square & triangle). Both say
    the headline's hedge; the row keeps its label."""
    from app import engine as E
    from app import wave as WV
    from app.readings import readings_rows
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    fake.dut_gain = -1.0
    qa = QA403(fake, relock_s=0)
    qa.connect()
    w = ST.wiring(ST.defaults()["path"])
    qa.arm(ST.CEILING_DBV, output=w["out"])
    qa.input_wiring = w["in"]
    s = ST.validate_patch(ST.defaults(), {"thd": {"fft": 16384, "level": -10.0, "freq": 1000.0}})
    r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(qa, s)), s)
    assert all(r["channels"][c]["polarity"] == "inverted" for c in "LR")
    row = [x for x in readings_rows("thd", r) if x[0] == "Polarity"][0]
    assert row[1:] == ["inverted, or delayed by about half a cycle, 500 µs"] * 2, row
    assert HL.inverted_words(None) == "inverted, or delayed by about half a cycle" and HL.half_cycle(63.0) == "half a cycle, 7.9 ms"
    s["wave"].update(shape="Square", freq=1000.0, vpp=1.0, fft=32768, avg=2, range="Auto")
    r = WV.analyse(WV.acquire(E.Ctx(qa, s)), s)
    row = [x for x in readings_rows("wave", r) if x[0] == "Polarity"][0]
    assert row[1:] == ["Inverted, or delayed by about half a cycle, 500 µs"] * 2, row
    assert all("is inverted, or delayed by about half a cycle, 500 µs" in k["text"] for k in r["checks"] if "inverted" in k["text"])


def test_a_reading_whose_input_clipped_is_the_analyzer_s_not_the_device_s():
    """window2-8: Level & distortion at its defaults on a 12 dB device clipped the analyzer's input, and the headline gave
    'THD+N is -13.3 dB (21.6 %) at 2.64 V, 871 mW: nearly all distortion' as the device's. It says the input clipped and
    gives no figure: no THD+N, level, power or made-of; the same for Noise & hum."""
    ch = {"thdn": -13.3, "level": 8.44, "watts": 0.871, "polarity": "same",
          "made": {"most": "thd", "share": {"thd": 1.0, "hum": 0.0, "noise": 0.0}}, "harmonics": [{"n": 3, "dbc": -13.5}]}
    for m, r in (("thd", {"overloaded": True, "channels": {"L": ch, "R": dict(ch)}}),
                 ("noise", {"overloaded": True, "weighting": "None", "channels": {"L": {"rms": -2.0, "humShare": 0.9}}})):
        t = HL.headline(m, r)["text"]
        assert t.startswith("The analyzer’s input clipped"), t
        assert "%" not in t and "mW" not in t and " V" not in t and "dB" not in t and "distortion" not in t and "hum" not in t, t
        assert "higher input range" in t
    assert HL.headline("thd", {"overloaded": False, "channels": {"L": ch}})["text"].startswith("THD+N is")


def test_a_noise_figure_through_the_user_curve_says_so_in_the_headline_and_the_verdict():
    """tones2-15: With the user curve On, the headline said 'unweighted' (with no standard weighting) or 'A-weighted'
    beside an A-weighted row 5 dB lower, and the verdict's qualifier named only the standard weighting."""
    from app import engine as E
    ch = {"L": {"rms": -109.7, "humShare": 0.01}, "R": {"rms": -109.6, "humShare": 0.01}}
    for wt, user, says in (("None", True, "through your curve (Mic)"), ("A", True, "A-weighted and through your curve (Mic)"),
                           ("User", False, "through your curve (Mic)"), ("None", False, "unweighted"), ("A", False, "A-weighted:")):
        r = {"weighting": wt, "weightingUser": user, "weightingUserName": "Mic" if user or wt == "User" else None,
             "band": [20.0, 20000.0], "channels": ch}
        t = HL.headline("noise", r)["text"]
        assert says in t, (wt, user, t)
        if user or wt == "User":
            assert "unweighted" not in t
        q = E.verdict("noise", r, {"noise": -100.0}).get("qualifier")
        assert q == {("None", True): "20–20k, through your curve", ("A", True): "20–20k, A-weighted + your curve",
                     ("User", False): "20–20k, through your curve", ("None", False): "20–20k",
                     ("A", False): "20–20k, A-weighted"}[(wt, user)], (wt, user, q)
