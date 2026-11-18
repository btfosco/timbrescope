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
    assert rows["Phase between the channels, R−L, largest"][0].startswith("44.") and rows["Phase between the channels, R−L, largest"][0].endswith(" at 20.1 Hz")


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
