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


def test_the_noise_modulation_help_gives_the_bands_counted_for_each_tone():
    """imd2-22: the help said the bands from about 2.5 kHz up count at 16384 x 4, beside the advice to use a 40 Hz tone,
    with which they count only from 6.3 kHz (3.15 kHz with a 1 kHz tone)."""
    text = " ".join(HELP["noise_mod"]["paras"])
    assert "2.5 kHz" not in text and "6.3 kHz with a 40 Hz tone" in text and "3.15 kHz" in text
