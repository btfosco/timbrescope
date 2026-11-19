"""The phase between the two channels across the band, from one sweep (a stereo spec's "±2° 20 Hz - 20 kHz";
Metzler, AMH pp.103-106 for azimuth)."""
import numpy as np

from app import engine as E
from app import readings as RD
from app import settings as ST
from qa403 import QA403
from qa403.dut import HighPass
from qa403.fake import FakeAnalyzer


def test_a_difference_in_one_channels_bass_shows_as_phase_between_the_channels():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"method": "Chirp", "level": -10.0, "len": 131072}})
    raw = E.acquire_fr(E.Ctx(qa, s))
    n = len(raw.arrays["R"])
    f = np.fft.rfftfreq(n, 1 / raw.fs)
    H = 1 / (1 - 1j * 20.0 / np.maximum(f, 1e-9))                 # the right channel through a 20 Hz high-pass
    H[0] = 0
    raw.arrays["R"] = np.fft.irfft(np.fft.rfft(raw.arrays["R"].astype(float)) * H, n)
    r = E.analyse_fr(raw, s)
    mt = r["match"]
    assert abs(mt["phase1kDeg"] - np.degrees(np.arctan(20.0 / 1000.0))) < 0.3     # leads by 1.15 degrees at 1 kHz
    assert 40 < mt["phaseDevDeg"] < 50 and mt["phaseDevAt"] < 25                  # 45 degrees at 20 Hz, the largest
    assert abs(mt["phase10kDeg"]) < 0.3
    rows = {row[0]: row[1:] for row in RD.readings_rows("fr", r)}
    # the band's end itself, read as the marks are (channels2-23): 45° at 20 Hz, not the nearest point inside, 20.1 Hz
    assert rows["Phase between the channels, R−L, largest"][0] == "45.0 ° at 20 Hz"


def test_with_one_channel_playing_the_silent_input_has_no_polarity_phase_or_match():
    """channels-2: with path.chan Left the right input holds only noise, yet its phase at the tone was read as a
    polarity (normal one run, inverted the next), the pair given a channel match of -154 dB, and the headline said one
    channel was inverted against the other."""
    from app import headline as HL
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left"}, "thd": {"fft": 16384}})
    for _ in range(3):
        r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
        assert r["tone"]["channels"] == "L"
        assert r["channels"]["L"]["polarity"] == "same" and r["channels"]["L"]["phase"] is not None
        assert r["channels"]["R"]["polarity"] is None and r["channels"]["R"]["phase"] is None
        assert r["match"] is None
        rows = {row[0]: row[1:] for row in RD.readings_rows("thd", r)}
        assert rows["Polarity"] == ["normal", "—"] and "Channel match, R−L" not in rows
        t = HL.headline("thd", r)["text"]
        assert t.startswith("THD+N is −1") and " / " not in t.split(":")[0] and "inverted" not in t   # the left's alone
    s2 = ST.validate_patch(ST.defaults(), {"thd": {"fft": 16384}})                 # both playing: the match is there
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s2)), s2)
    assert r["match"]["db"] is not None and abs(r["match"]["db"]) < 0.1


def test_the_channel_match_across_the_band_is_labelled_as_a_change_from_1_khz():
    """channels-15: 'largest across 20 Hz – 20 kHz' under 'Channel match, R−L, at 1 kHz' read as the largest match, where
    it is the largest change from the 1 kHz match (a device 1 dB out flat reads 0 there)."""
    r = {"meas": "fr", "match": {"at1kDb": -1.0, "bandDevDb": 0.0, "phaseDevDeg": 0.1, "phaseDevAt": 20.0,
                                  "phase1kDeg": 0.0, "phase10kDeg": 0.0, "phase20kDeg": 0.0}}
    by = {row[0]: row[1:] for row in RD.readings_rows("fr", r)}
    assert "  its largest change from 1 kHz" in by and by["  its largest change from 1 kHz"][0].startswith("0.000")
    assert not any(k.startswith("  largest across") and v[0].startswith("0.000") for k, v in by.items())   # not the change under the match's name
    import json
    from pathlib import Path
    help_ = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    assert "largest change from its value at 1 kHz" in help_["topics"]["frmatch"]["paras"][0]


def test_the_largest_phase_between_the_channels_reaches_the_band_s_ends():
    """channels2-23: R 20 µs later than L reads -144.0° at 20 kHz, but the largest was taken over the graph's points
    alone, the last at 19.4 kHz: '-140.0° at 19.4 kHz' above a row giving -144.0° at 20 kHz."""
    for method in ("Chirp", "Noise"):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"fr": {"method": method, "level": -10.0, "len": 131072}})
        raw = E.acquire_fr(E.Ctx(qa, s))
        x = np.asarray(raw.arrays["R"], dtype=float)
        f = np.fft.rfftfreq(len(x), 1 / raw.fs)
        raw.arrays["R"] = np.fft.irfft(np.fft.rfft(x) * np.exp(-2j * np.pi * f * 20e-6), len(x))   # R 20 µs late
        mt = E.analyse_fr(raw, s)["match"]
        assert abs(mt["phase20kDeg"] - -144.0) < 0.1, (method, mt)
        assert abs(mt["phaseDevDeg"] - -144.0) < 0.1 and mt["phaseDevAt"] == 20000.0, (method, mt)
        rows = {row[0]: row[1:] for row in RD.readings_rows("fr", {"meas": "fr", "match": mt})}
        assert rows["Phase between the channels, R−L, largest"][0] == "-144.0 ° at 20 kHz", (method, rows)


def test_a_response_with_one_channel_playing_gives_the_silent_one_no_figures_and_the_pair_no_match():
    """channels2-7: with Channels that play Left, the right input's floor was read as a gain of -117 dB, corners, delays
    of 405 ms, and a channel match and phase between the channels against it, in the readings and the window."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left"}, "fr": {"len": 65536}})
    r = E.analyse_fr(E.acquire_fr(E.Ctx(qa, s)), s)
    assert r["channelsPlayed"] == "L" and r["match"] is None and "rel" not in (r.get("graph") or {})
    rows = {row[0]: row[1:] for row in RD.readings_rows("fr", r)}
    assert rows["Gain at 1 kHz"][0].startswith("0.0") and rows["Gain at 1 kHz"][1] == "—"
    for k in ("−3 dB, low", "−3 dB, high", "±1 dB, low", "±1 dB, high", "Group delay at 20 Hz", "Phase at 20 kHz",
              "  the device adds", "Delay, the analyzer's outputs to its inputs"):
        assert rows[k][1] == "—", (k, rows[k])
    assert not any(k.startswith("Channel match") or k.startswith("Phase between the channels") for k in rows)
