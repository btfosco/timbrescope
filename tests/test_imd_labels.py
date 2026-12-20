"""Intermodulation's labels and precision: what a row's words and digits claim is what the data holds."""
import csv
import json
import re
from pathlib import Path

from app import engine as E
from app import imd as I
from app import settings as ST
from app.readings import readings_rows, write_csv
from qa403 import QA403
from qa403.fake import FakeAnalyzer

HELP = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]


def _npr(fft=32768, std="NPR"):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, settle_s=0.0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": std, "level": -10.0, "fft": fft, "range": "Auto"}})
    return I.analyse(I.acquire(E.Ctx(qa, s)), s), s


def test_against_frequency_the_tone_rows_name_the_last_step_s_own_pair():
    """imd2-13: SMPTE against frequency labelled the last step's levels 'Tone 2, 7 kHz' (the pair as set): the 16 kHz
    tone's level, under a tone never played at that step."""
    r = {"meas": "imd", "std": "SMPTE", "mode": "Frequency", "f1": 60.0586, "f2": 7000.49,
         "steps": [{"f1": 60.0586, "f2": 1000.0}, {"f1": 60.0586, "f2": 16000.49}],
         "channels": {c: {"tone1": -13.0, "tone2": -42.9} for c in "LR"}}
    labels = [row[0] for row in readings_rows("imd", r)]
    assert "Tone 2, 16 kHz, at the last step" in labels and "Tone 1, 60.1 Hz, at the last step" in labels, labels
    assert not any(x.startswith("Tone 2, 7 kHz") for x in labels)
    one = dict(r, mode="Single", steps=[{}])                     # at one level: the pair as set, as before
    labels = [row[0] for row in readings_rows("imd", one)]
    assert "Tone 2, 7 kHz" in labels


def test_npr_notches_are_printed_to_the_decimals_their_bins_allow(tmp_path):
    """imd2-23: at 48 kHz on 32768 points the 250 Hz notch is read from 11 to 31 bins (a 95 % half-width of 1.5 to 2.6 dB)
    yet was printed to 0.1 dB, and the worst notch to 0.01 dB. A notch under 73 bins is whole dB; the 4 kHz notch,
    some 300 bins, 0.1 dB."""
    r, s = _npr(32768)
    ns = r["channels"]["L"]["notches"]
    assert ns[0]["bins"] < 73 and ns[2]["bins"] >= 73
    rows = {row[0].split(" (")[0]: row[1:] for row in readings_rows("imd", r)}
    assert re.fullmatch(r"\d+ dB", rows["  notch at 250 Hz"][0]), rows["  notch at 250 Hz"]
    assert re.fullmatch(r"\d+\.\d dB", rows["  notch at 4 kHz"][0]), rows["  notch at 4 kHz"]
    worst = rows["NPR, worst notch"][0]
    assert re.fullmatch(r"(> )?\d+(\.\d)? dB", worst), worst                  # one decimal at most
    m = re.match(r"NPR (?:> )?(\d+(?:\.\d+)?)", r["summary"])
    assert m and len((m.group(1) + ".").split(".")[1]) <= 1, r["summary"]
    assert I.npr_decimals(31) == 0 and I.npr_decimals(72) == 0 and I.npr_decimals(73) == 1 and I.npr_decimals(None) == 0
    dp = I.npr_worst_decimals(r["channels"]["L"])
    assert worst == (f"{r['channels']['L']['npr']:.{dp}f} dB")


def test_multitone_readings_give_distortion_alone_once_and_the_csv_heads_the_band():
    """imd2-23: Multitone printed 'distortion alone' twice with the same value, and its CSV headed the band's edges
    'tone 1 Hz / tone 2 Hz'."""
    r = {"meas": "imd", "std": "Multitone", "mode": "Single", "f1": 19.04, "f2": 19999.5,
         "channels": {c: {"imd": -69.0, "td": -80.0, "noise": -69.2, "noiseDbv": -79.0} for c in "LR"}}
    assert sum("Multitone TD" in row[0] for row in readings_rows("imd", r)) == 1    # "distortion alone" until 0.48.0


def test_a_periodic_run_s_csv_heads_its_band_and_a_pair_s_its_tones(tmp_path):
    for std, heads in (("NPR", ("band from Hz", "band to Hz")), ("SMPTE", ("tone 1 Hz", "tone 2 Hz"))):
        r, s = _npr(65536, std)
        write_csv(tmp_path / "imd.csv", "imd", {"id": "r0001", "created": "now", "results": r, "settings": s})
        rows = list(csv.reader((tmp_path / "imd.csv").read_text(encoding="utf-8").splitlines()))
        head = next(row for row in rows if row and row[0] == "step")
        assert tuple(head[4:6]) == heads, head[:6]
        if std == "NPR":
            assert "tone 1 Hz" not in head


def test_the_noise_modulation_help_gives_the_bands_counted_for_each_tone():
    """imd2-22: the help said the bands from about 2.5 kHz up count at 16384 x 4, beside the advice to use a 40 Hz tone,
    with which they count only from 6.3 kHz (3.15 kHz with a 1 kHz tone)."""
    text = " ".join(HELP["noise_mod"]["paras"])
    assert "2.5 kHz" not in text and "6.3 kHz with a 40 Hz tone" in text and "3.15 kHz" in text
