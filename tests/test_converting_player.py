"""A player that converts the test files before the DAC (oversampling, sample-rate conversion, PCM to DSD), as the
person states it: dac.conversion, "Player conversion" (issue 7).

Such a player removes the image that shows the rate, and its one-bit modulator makes tones of its own as strong as the
weakest test tones. Stated, the DAC check reports the rate and the word length without judging them, and reads
"cannot tell" where a flagged block may be those tones; a real fault still fails. Not stated ("None", the default),
everything is judged as in 0.61.0, whose hookup checks are kept in tests/data/dac_hookup_0610.json (each combination of
source, player, volume control, output, wiring, format, stated output, demo, device and divider, made by that version).

The simulated player (dac.sim.dac, SimulatedDac's `player`) plays the owner's case: 44.1 kHz files through a long
linear-phase filter (no image at 22.1 kHz), a pair of lines 1153 Hz either side of a tone and 123 dB under it, and idle
tones under the weakest signals alone, 334.8 Hz and its harmonics, as strong as the -97.5 dBFS tone: the third, 7.4 Hz
from the 997 Hz tone, beats with it from block to block. Nothing plays a sound; every folder is a temporary one."""
import copy
import csv
import dataclasses
import hashlib
import html
import json
import math
import re
import time
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from app import recipes as RC
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from dac import names as NM
from dac import pathcheck as PC
from dac import signals
from dac.meas import run as meas_run
from dac.clock import fit as CF
from dac.model import Capture, MeasInput, Part, Reading, Result, spec
from dac.sim import presets
from dac.sim.dac import SimulatedDac, lines_of
from dac.sim.faults import fault
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from test_dac_pathcheck import FS_HI, _dop_part, _make, _part, _tone, dsd_stream  # noqa: F401  (a fixture)
from test_window_js import app, window_js  # noqa: F401  (the fixture)

HERE = Path(__file__).resolve().parent
NONE, CONVERTS = "None", "Resampled or converted"
BY_HAND = {"source": "Test files", "player": "I play them", "bits": 24, "rate": 44100}
STATED = dict(BY_HAND, conversion=CONVERTS)
WRITTEN = ("The player plays each file as written, at its own rate and word length, with no volume control, resampling "
           "or effects between it and the DAC.")
CONVERTED = ("The player converts each file before the DAC (oversampling, sample-rate conversion or conversion to DSD), "
             "with no volume control or other effects between it and the DAC.")
RUN_LINE = "Measured through a converting player: the readings are of the player and the DAC together."
WORD_SAID = ("The player converts the files, so this check measures the player's output, not the word length the DAC "
             "receives.")
BLOCK_SAID = "so the flagged block may be a disturbance or the effect of the player's own tones."
DOP_SAID = ("The player converts the files, so this check measures the player and the DAC together, not the DAC's own "
            "decoding of the stream.")
RESAMPLES = "The player resamples the files, as set under Player conversion: "
DEPARTS = "the player converts the files before the DAC, so this is a reading of the player and the DAC together"
PLAYER = {"idle": [(334.8, -97.5), (669.6, -97.5), (1004.4, -97.5)], "sideband": (1153.0, -123.0)}


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    mp.undo()
    N.reset()


# -- 1: the setting ------------------------------------------------------------------------------------------------------

def test_the_setting_is_offered_only_where_a_person_plays_the_files_and_its_default_is_none():
    f = ST.SCHEMA["dac"]["conversion"]
    assert (f.default, tuple(f.choices), f.label) == ("None", ("None", "Resampled or converted"), "Player conversion")
    for source, player, shown in (("Test files", "I play them", True), ("Test files", "This computer", False),
                                  ("Audio device", "I play them", False), ("Analyzer outputs", "I play them", False)):
        g = dict(ST.defaults()["dac"], source=source, player=player, conversion=CONVERTS)
        assert bool(f.relevant(g)) is shown and PC.converting(g) is shown, (source, player)
        assert ST.dac_converts({"dac": g}) is shown
    assert not PC.converting(BY_HAND) and not PC.converting(dict(BY_HAND, conversion=NONE)) and not PC.converting(None)
    assert ST.defaults()["dac"]["conversion"] == "None"


def test_the_dac_page_has_the_row_under_playback_mode_for_files_a_person_plays_and_for_nothing_else(app):
    c, ctl, tmp = app
    c.set(dac=STATED)
    body = """
      var S = QA.S.server.settings, out = {};
      out.person = QA.panels('dac');
      S.dac.player = 'This computer'; out.computer = QA.panels('dac');
      S.dac.player = 'I play them'; S.dac.source = 'Audio device'; out.device = QA.panels('dac');
      return out;"""
    ans = window_js(tmp, body, ctl.state(), c.schema())
    h = ans["person"]
    for v in (NONE, CONVERTS):
        assert f'data-set="dac.conversion" data-v="{v}"' in h, v
    assert h.index('data-set="dac.player"') < h.index('data-set="dac.conversion"') < h.index('data-set="dac.format"')
    assert "Player conversion" in h and "Resampled or converted" in h
    said = html.unescape(h)
    assert "Not entered: the files’ own word length is used." in said and "the DAC check finds" not in said
    assert "Not entered: the word length the DAC check finds is used." in html.unescape(ans["computer"])
    assert "dac.conversion" not in ans["computer"] and "dac.conversion" not in ans["device"]
    names = json.loads((HERE.parent / "app" / "ui" / "terms.json").read_text(encoding="utf-8"))["terms"]
    assert [x["hint"] for x in names if "dac.conversion" in (x.get("keys") or ())] == ["Whether the player changes the files before the DAC."]
    topic = json.loads((HERE.parent / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["dac_conversion"]
    assert topic["title"] == "Player conversion" and topic["paras"][0].startswith(
        "Whether the player changes the files before the DAC, by oversampling, sample-rate conversion or conversion of PCM to DSD.")


# -- 2: the hookup -------------------------------------------------------------------------------------------------------

def _hookup_settings(key):
    src, player, ctrl, output, mode, fmt, fs, demo, dev, ext = key.split("|")
    s = ST.defaults()
    s["analyzer"]["demo"] = demo == "True"
    s["path"]["mode"], s["path"]["extL"] = mode, float(ext)
    s["dac"].update(source=src, player=player, control=ctrl, output=output, format=fmt, fullScaleV=float(fs), device=dev)
    return s


def test_every_hookup_sentence_is_0_61_0_s_but_the_player_s_own_where_a_conversion_is_stated(monkeypatch):
    kept = json.loads((HERE / "data" / "dac_hookup_0610.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(Controller, "_AUDIO_ON", True)
    monkeypatch.setattr(Controller, "_AUDIO_NAMES", {"plain": ("Bench DAC", "usb", False), "loud": ("Desk receiver", "hdmi", True)})
    assert len(kept["hookups"]) == 1152
    replaced = 0
    for name, (key, ix) in kept["hookups"].items():
        was = [kept["sentences"][i] for i in ix]
        s = _hookup_settings(name)
        assert s["dac"]["conversion"] == NONE
        assert (Controller.hookup_key_of(s), Controller._dac_hookup_lines(s)) == (key, was), name
        s["dac"]["conversion"] = CONVERTS
        now, by_hand = Controller._dac_hookup_lines(s), name.startswith("Test files|I play them|")
        assert now == [CONVERTED if by_hand and x == WRITTEN else x for x in was], name
        assert (Controller.hookup_key_of(s) != key) is by_hand and (was.count(WRITTEN) == 1) is by_hand, name
        assert ("|converts" in Controller.hookup_key_of(s)) is by_hand
        replaced += by_hand
    assert replaced == 384


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("DAC")
    c.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0}, "path": {"mode": "Unbalanced"},
                      "dac": BY_HAND})
    c.connect()
    yield c
    c.shutdown()


def _confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def test_changing_the_setting_ends_the_confirmation_and_says_why(ctl):
    _confirm(ctl)
    before = ctl.hookup_info()
    ctl.patch_settings({"dac": {"conversion": CONVERTS}})
    after = ctl.hookup_info()
    assert before["confirmed"] and not after["confirmed"] and CONVERTED in after["checks"] and WRITTEN not in after["checks"]
    assert "Player conversion, from “None” to “Resampled or converted”" in ctl.log()[-1]["text"]
    with pytest.raises(ApiError) as e:
        ctl.confirm_hookup([True] * len(after["checks"]), by="test", key=before["key"])
    assert e.value.code == "hookup_changed" and "Player conversion, from “None” to “Resampled or converted”" in e.value.message
    _confirm(ctl)
    ctl.patch_settings({"dac": {"player": "This computer"}})           # who plays them says it all: the one change named
    assert "who plays the files" in ctl.log()[-1]["text"] and "Player conversion" not in ctl.log()[-1]["text"]


# -- 3: the path checks --------------------------------------------------------------------------------------------------

def _checks(name, parts, dac, **kw):
    return meas_run(name, MeasInput(parts=parts, settings={"dac": dac}, **kw))


def _rate_parts(dac=None, faults=(), rate=44100):
    return {n: _part(n, sig, dac=copy.deepcopy(dac), faults=faults, fs=FS_HI, seconds=1.0)
            for n, sig in (("ratecheck", _make("ratecheck", rate=rate)), ("t20", _tone(-20.0, freq=997.0, rate=rate)))}


@pytest.fixture(scope="module")
def oversampled():
    return _rate_parts(SimulatedDac(full_scale_v=2.9, noise_v=1e-6, player=PLAYER))


def test_a_missing_image_is_said_as_seen_and_reported_not_judged_where_the_conversion_is_stated(oversampled):
    was = _checks("path.rate", oversampled, BY_HAND).checks[0]
    assert (was.word, was.reason) == ("failed", "image-filtered")
    assert was.detail == ("No image of the rate-check tone detected at 22.1 kHz: the path filtered or resampled the signal (the tone "
                          "at 22 kHz reads −0.122 dB against the reference at 997 Hz). The strongest other line, at 23.15 kHz, "
                          "is 123 dB below the tone and is not at the image frequency of any PCM sample rate.")
    assert not was.figures["imageSeen"] and abs(was.figures["elsewhereHz"] - 23151.9) < 3.0
    now = _checks("path.rate", oversampled, STATED).checks[0]
    assert (now.word, now.reason) == ("not shown", "player-converts")
    assert now.detail == (RESAMPLES + "no image of the rate-check tone detected at 22.1 kHz (the tone at 22 kHz "
                          "reads −0.122 dB against the reference at 997 Hz).")
    said = NM.describe("rate", now.word, now.reason)
    assert (said["word"], said["label"]) == ("not judged", "missing")


def test_the_image_where_the_rate_puts_it_says_that_no_resampling_was_seen():
    parts = _rate_parts()
    was, now = (_checks("path.rate", parts, d).checks[0] for d in (BY_HAND, STATED))
    assert was.word == "confirmed" and was.detail.startswith("The image of the rate-check tone sits 102.2 Hz above it, at 22.1 kHz")
    assert (now.word, now.reason) == ("not shown", "player-converts")
    assert now.detail.startswith("No resampling detected, although Player conversion is set to Resampled or converted: the image of the rate-check tone "
                                 "sits 102.2 Hz above it, at 22.1 kHz, where a converter at the signal's rate, ")


def test_an_image_at_another_rate_s_place_keeps_its_words_and_is_as_stated_where_the_conversion_is():
    parts = _rate_parts(faults=[fault("resample", from_rate=44100, to_rate=48000)])
    was, now = (_checks("path.rate", parts, d).checks[0] for d in (BY_HAND, STATED))
    assert was.word == "failed" and was.reason is None
    assert was.detail.startswith("The rate-check tone's image sits at 26 kHz, not at 22.1 kHz: the path resampled the signal (")
    assert now.word == "not shown" and now.detail.startswith(
        RESAMPLES + "an image of the rate-check tone at 26 kHz, where a converter at another rate puts it (")


NEITHER = "Neither the rate-check tone at 22 kHz nor the 997 Hz reference came through."


def _held(hz, volts=0.0, spurs=(), seconds=1.0, fs=192000):
    """A record of its own making: a tone of `volts` peak at hz, `spurs` ((Hz, V), ...) beside it, 1.6 uV of noise."""
    t = np.arange(int(seconds * fs)) / fs
    x = np.random.default_rng(3).normal(0.0, 1.6e-6 * math.sqrt(fs / 2 / 19980.0), len(t))
    for f, v in ((hz, volts),) + tuple(spurs):
        x += v * np.cos(2 * math.pi * f * t + 0.7)
    return x


def _rate_of(tone, reference, spurs=()):
    """The rate check's two records at 44.1 kHz with the tones at these volts (0: not there), `spurs` beside the first."""
    out = {}
    for name, sig, x in (("ratecheck", _make("ratecheck", rate=44100), None), ("t20", _tone(-20.0, freq=997.0, rate=44100), None)):
        hz = sig.lines[0].freq
        x = _held(hz, tone if name == "ratecheck" else reference, spurs if name == "ratecheck" else ())
        out[name] = Part(name, sig.spec, sig, Capture(192000, x, x.copy(), 0, False, sig.spec, sig.digest))
    return out


@pytest.mark.parametrize("dac", (BY_HAND, STATED), ids=("none", "stated"))
def test_with_neither_tone_nor_reference_a_line_above_half_the_rate_is_said_to_be_nothing_of_theirs(dac):
    """A muted DAC with a spur at 30 kHz, and material played 10 % fast, its tone landing at 24.2 kHz: neither tone is
    at its place, so nothing is said of a filter or a resampling."""
    for spur in (30000.0, 24200.0):
        pc = _checks("path.rate", _rate_of(0.0, 0.0, [(spur, 0.01)]), dac).checks[0]
        assert (pc.word, pc.reason, pc.detail) == ("failed", "nothing-through", NEITHER), spur


def test_a_candidate_image_is_named_where_no_first_image_is_detected():
    """The tone (22 kHz) through with a stronger line at 23.15 kHz, at no rate's image place, and a line round the rate's
    second multiple (88.2 - 22 = 66.2 kHz), or one just over the noise where 48 kHz puts an image (26 kHz)."""
    ft = _make("ratecheck", rate=44100).lines[0].freq
    late = _rate_of(1.0, 0.1, [(23152.0, 1e-3), (2 * 44100 - ft, 1e-4)])
    was, now = (_checks("path.rate", late, d).checks[0] for d in (BY_HAND, STATED))
    assert (was.word, was.reason) == ("failed", "image-filtered") and "laterImageHz" not in was.figures
    assert was.detail.startswith("No image of the rate-check tone detected at 22.1 kHz; an image around a higher "
                                 "multiple of the sample rate was detected at 66.2 kHz (the tone at 22 kHz reads ")
    assert "the path filtered or resampled" not in was.detail and "The strongest other line, at 23.15 kHz, is 60 dB below" in was.detail
    assert now.word == "not shown" and now.detail.startswith(
        RESAMPLES + "no image of the rate-check tone detected at 22.1 kHz; an image around a higher multiple of the "
        "sample rate was detected at 66.2 kHz (the tone at 22 kHz reads ")
    rec = PC._Rec(_rate_of(1.0, 0.1)["ratecheck"], "L")
    near = math.sqrt(rec.noise(48000 - ft) * 10 ** 1.8)                          # 18 dB over the noise: between the thresholds
    faint = _rate_of(1.0, 0.1, [(23152.0, 1e-3), (48000 - ft, near)])
    line = "a line at 26 kHz, just above the noise, may be the image from a converter at another sample rate"
    was, now = (_checks("path.rate", faint, d).checks[0] for d in (BY_HAND, STATED))
    assert was.word == "failed" and was.detail.startswith(f"No image of the rate-check tone detected at 22.1 kHz; {line} (the tone at ")
    assert now.word == "not shown" and now.detail.startswith(
        RESAMPLES + f"no image of the rate-check tone detected at 22.1 kHz; {line} (the tone at ")


INPUT_WORDS = ("DAC decodes", "locked", "lost lock", "the path", "a path", "bits in use", "in use of", "rounds", "floors", "truncat",
               "is kept", "dithered", "Appendix B")            # what a diagnosis of the DAC's input is said with


def test_the_word_length_is_a_reading_of_the_player_s_output_never_the_dac_s_input_word():
    keep16 = [fault("keep-bits", keep=16, rule="floor")]
    parts = {f"toggle:{k}": _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}), seconds=0.3, fit="unity", faults=keep16)
             for k in range(12, 19)}
    parts["sublsb"] = _part("sublsb", _make("sublsb", freq=1000.0), fit="unity", faults=keep16)
    said = {}
    for name in ("path.toggle", "path.sublsb", "path.dither"):
        now = _checks(name, parts, dict(STATED, rate=48000), l2_v=2.0)
        n = said[name] = now.checks[0]
        assert (n.word, n.reason) == ("not shown", "player-converts") and n.detail.startswith(WORD_SAID + " "), name
        read = n.detail[len(WORD_SAID):]
        assert not [w for w in INPUT_WORDS if w in read], read                      # what was seen, no word length worked out
        for r in now.readings:
            assert WORD_SAID in r.notes and not [w for w in INPUT_WORDS if w in " ".join((r.reason or "",) + r.notes[2:])], r
    toggles = said["path.toggle"].detail
    assert "The toggles of bits 12 to 16 were detected, each 6" in toggles and " below the one before. The level at bit 17 is " in toggles, toggles
    assert " below that at bit 16. The noise in the record of bit 16 is " in toggles and "from 20 Hz to 20 kHz. Measured in one bin of " in toggles
    # 16 bits kept by flooring: the tone under one bit comes out as a square wave, its third harmonic 9.5 dB lower
    assert re.search(r"The sub-LSB tone sent at −\d+(\.\d+)? dBFS came out at −\d+(\.\d+)? dBFS, its third harmonic 9\.\d+ dB lower\.$",
                     said["path.sublsb"].detail), said["path.sublsb"].detail
    assert said["path.dither"].detail == WORD_SAID + " The sub-LSB tone: a square wave."
    row = {"family": "wordlength", "label": "missing"}
    from app import present_check as PCK
    got = {"dac": {"results": [{"checks": [dict(said["path.toggle"].to_json(), evidence={"family": "wordlength"})]}]}}
    assert PCK.found(row, [], got) == "toggles detected down to bit 16"
    failed = _checks("path.toggle", parts, dict(BY_HAND, rate=48000)).checks[0]
    stated = _checks("path.toggle", parts, dict(STATED, rate=48000)).checks[0]
    assert failed.word == "failed" and failed.figures["bitsInUse"] == 16
    assert Controller._dac_bits_in_use({"paths": [failed.to_json()]}) == 16            # later runs dither at it ...
    assert Controller._dac_bits_in_use({"paths": [stated.to_json()]}) is None          # ... never at the player's


def test_dop_is_reported_not_judged_but_a_hiss_still_fails(dsd_stream):
    dsd = dict(BY_HAND, format="DSD")
    locked, hiss = ({"dsd:t0": _dop_part(dsd_stream, accepts=a)} for a in (True, False))
    # (the L2 was read at full scale, on this tone's range: an L2 alone confirms nothing since then)
    full = {"l2_v": 2.0, "l1_dbfs": 0.0, "record": {"l2VByChannel": {"L": 2.0, "R": 2.0}, "l2BasisRange": {"L": 0, "R": 0}}}
    was, now = (_checks("path.dop", locked, d, **full) for d in (dsd, dict(dsd, conversion=CONVERTS)))
    assert was.checks[0].word == "confirmed" and was.checks[0].reason is None
    assert was.checks[0].detail.startswith("The DAC decodes the DoP stream: L: the tone at ")
    lock = _checks("dsd.s11_lock", locked, dict(dsd, conversion=CONVERTS), l2_v=2.0).checks[0]
    assert lock.name == "lock and switching"
    for pc in (now.checks[0], lock):
        assert (pc.word, pc.reason) == ("not shown", "player-converts")
        assert re.match(re.escape(DOP_SAID) + r" L: the tone at −?0(\.\d+)? dBFS, THD\+N −\d", pc.detail), pc.detail
        assert "the stream as sent: THD+N −" in pc.detail and pc.detail.endswith(" Measured on dsd:t0.")
        assert not [w for w in INPUT_WORDS if w in pc.detail[len(DOP_SAID):]], pc.detail
    for name in ("path.dop", "dsd.s11_lock"):
        assert _checks(name, hiss, dsd, l2_v=2.0).checks[0].word == "failed", name
        pc = _checks(name, hiss, dict(dsd, conversion=CONVERTS), l2_v=2.0).checks[0]
        assert (pc.word, pc.reason) == ("failed", "dsd-hiss") and " in a hiss, THD+N " in pc.detail, pc.detail
        assert not [w for w in INPUT_WORDS if w in pc.detail[len(DOP_SAID):]], pc.detail


def test_a_dsd_filter_is_not_worked_out_from_a_modulator_that_is_the_player_s(dsd_stream):
    dsd = dict(BY_HAND, format="DSD")
    zero = _dop_part(dsd_stream)
    parts = {"dsd:zero": dataclasses.replace(zero, name="dsd:zero"), "dsd:t0": zero}
    was = _checks("dsd.s6_filter", parts, dsd)
    assert was.series and any(r.key == "dsdFilterCut" and not r.is_dash for r in was.readings)
    now = _checks("dsd.s6_filter", parts, dict(dsd, conversion=CONVERTS))
    assert not now.series and {(r.key, r.channel) for r in now.readings} == {(k, c) for k in ("dsdFilter", "dsdFilterCut") for c in "LR"}
    assert {r.reason for r in now.readings} == {"the player converts the files, so the noise at the filter's input comes from the "
                                                "player's own modulator and is not known"}


# -- what the block check flags: a bench's own seven flags, and real breaks in the same records --------------------------

# The four records of a bench's run through a converting player whose modulator makes idle tones (0.61.0: seven flags, no
# frame lost): the tone and the lines beside it, dBV, as read there. The noise in 20 Hz to 20 kHz was -101.6 / -98.8 dBV.
# Two lines are not on that list, as only the strongest were given, each put just under the weakest given on its channel:
# 999.4 Hz in sublsb (the DAC there adds a line at every multiple of it), 1004.4 Hz on L in lowbits:offset (as on R).
BENCH = {
    "sublsb": {"L": (-100.42, ((7999.0, -103.5), (2998.3, -106.8), (3997.7, -107.1), (4997.1, -107.2), (999.4, -108.0))),
               "R": (-98.38, ((7999.0, -107.5), (2998.3, -110.7), (4997.1, -111.0), (999.4, -111.1)))},
    "n1": {"L": (-82.80, ((38.4, -101.7), (989.7, -102.9), (21.9, -103.5), (1004.6, -104.6))),
           "R": (-82.05, ((1004.5, -96.0), (989.4, -97.3), (26.9, -98.0), (1026.2, -99.7)))},
    "lowbits:offset": {"L": (-89.23, ((334.8, -87.7), (669.6, -95.5), (1331.8, -103.6), (1004.4, -104.5))),
                       "R": (-89.55, ((334.8, -83.3), (669.6, -89.7), (1666.6, -98.7), (1004.4, -98.7)))},
    "lowbits:plain": {"L": (-86.09, ((765.0, -120.0), (300.4, -119.8), (660.3, -121.7))),
                      "R": (-85.99, ((7998.7, -113.1), (2998.3, -114.9), (4997.1, -114.9)))}}
# (record, kind, block from 1, level change in dB, time step in s), as the run's words gave them
FLAGS = (("sublsb", "slip", 9, 0.0, 71e-6), ("n1", "gap", 1, -1.26, 29.4e-6), ("n1", "gap", 2, 2.03, 65.3e-6), ("n1", "slip", 4, 0.0, 55.8e-6),
         ("n1", "gap", 11, 1.03, -44.7e-6), ("lowbits:offset", "gap", 10, -0.802, None), ("lowbits:plain", "gap", 1, -0.292, 3.97e-6))
MOVED = "The other lines and the noise in this record can shift a block by up to "
SETTLES = "The player's filter is still settling at the record's start, so a timing step of less than one frame there is not judged."


def _record(name, *, move=None, lost=0, down=None, fs=48000, seconds=1.9):
    """One of BENCH's records, checked block by block as the program does: `lost` frames of 44.1 kHz gone at `move` seconds
    (under nought: played twice), a block's length from `down` 6 dB lower."""
    from dac.clock import coherent as C
    from dac.clock import resample as R
    sig = _tone(-90.0, freq=997.0, rate=44100)
    t = np.arange(int(seconds * fs)) / fs
    at = t + (np.where(t >= move, lost / 44100.0, 0.0) if move is not None else 0.0)
    env = np.where((t >= down) & (t < down + 0.17), 10 ** (-6 / 20), 1.0) if down is not None else 1.0
    out = []
    for i, ch in enumerate("LR"):
        tone, lines = BENCH[name][ch]
        x = math.sqrt(2) * 10 ** (tone / 20) * env * np.cos(2 * math.pi * sig.lines[0].freq * at)
        for k, (hz, db) in enumerate(lines):
            x += math.sqrt(2) * 10 ** (db / 20) * np.cos(2 * math.pi * hz * t + k + i)
        noise = 10 ** ({"L": -101.6, "R": -98.8}[ch] / 20) * math.sqrt(fs / 2 / 19980.0)
        out.append(x + np.random.default_rng(i).normal(0, noise, len(t)))
    cap = Capture(fs, *out, 0, False, sig.spec, sig.digest, meta={"closingPilot": {"hz": 997.0}})
    grid = R.to_grid(cap, CF.unity(fs, 44100), sig.period, 44100, kind="pcm")
    part = Part(name, sig.spec, sig, cap, grid, C.split(grid, sig))
    rep, why = DA._block_check(part, False)
    assert rep is not None and part.blocks["blocks"] == 11, why
    return part


def _with_flags(part, flags):
    """The record with the bench's own flags in place of those its block check made here."""
    return dataclasses.replace(part, blocks=dict(part.blocks, word="failed", flagged=[
        {"kind": k, "block": n - 1, "levelDb": db, "stepS": s, "words": f"block {n}"} for _, k, n, db, s in flags]))


def _continuity_of(parts, dac):
    pc = _checks("path.continuity", {p.name: p for p in parts}, dac).checks[0]
    return pc, Controller._dac_failed_paths({"dac": {"paths": [pc.to_json()]}})


@pytest.fixture(scope="module")
def bench():
    return {name: _record(name) for name in BENCH}


@pytest.mark.parametrize("flag", FLAGS, ids=[f"{f[0]} block {f[2]}" for f in FLAGS])
def test_each_of_the_bench_s_seven_flags_reads_cannot_tell_only_with_the_conversion_stated(bench, flag):
    part = _with_flags(bench[flag[0]], [flag])
    was, refused = _continuity_of([part], BY_HAND)
    assert was.word == "failed" and refused == ["continuity"] and was.reasons == {flag[0]: "flagged"}
    assert was.detail == f"Continuity: {flag[0]}: the block check flagged a block."
    now, refused = _continuity_of([part], STATED)
    kept = now.figures["parts"][flag[0]]
    assert now.word == "cannot tell" and refused == [] and now.figures["playerTones"] == [flag[0]], (now.detail, kept)
    assert kept["doubts"][0].startswith(SETTLES if flag[0] == "lowbits:plain" else MOVED), kept["doubts"]


def test_the_bench_s_run_ends_with_no_failed_check_and_the_bounds_are_the_ones_worked_out_by_hand(bench):
    parts = [_with_flags(p, [f for f in FLAGS if f[0] == name]) for name, p in bench.items()]
    assert _continuity_of(parts, BY_HAND)[1] == ["continuity"]
    pc, refused = _continuity_of(parts, STATED)
    assert pc.word == "cannot tell" and refused == [] and pc.figures["playerTones"] == list(BENCH)
    assert "4 have a disturbed block or the player's own tones" in pc.detail
    # by hand, twice 20 log10(1 + a) and asin(a) / (2 pi 997 Hz). n1 on R: 1004.5 Hz 13.95 dB under the tone (a 0.201) and
    # 989.4 Hz 15.25 dB under (0.173); 1026.2 Hz (0.131) is 29 Hz off, a sixteenth of it left: 0.382 with the noise
    for name, ch, a in (("n1", "R", 0.385), ("sublsb", "R", 0.25), ("lowbits:offset", "L", 0.183), ("lowbits:plain", "R", 0.003)):
        m = pc.figures["parts"][name]["blockMoves"]
        assert m["channel"] == ch and abs(m["ratio"] - a) < 0.02 * (1 + a), (name, m)
        assert abs(m["levelDb"] - 2 * 20 * math.log10(1 + a)) < 0.4 and abs(m["stepS"] - 2 * math.asin(a) / (2 * math.pi * 997)) < 8e-6, (name, m)
        assert abs(m["toneDbv"] - BENCH[name][ch][0]) < 0.2
    m = pc.figures["parts"]["n1"]["blockMoves"]
    assert [round(x["hz"]) for x in m["near"]] in ([1004, 989], [1005, 989]) and abs(m["near"][0]["dbv"] + 96.0) < 0.3, m
    row = next(r for r in NM.continuity_rows(pc.figures, pc.reasons) if r[0] == "n1")
    assert row[2].endswith("inconclusive") and row[3].startswith(MOVED) and BLOCK_SAID + " Block 1, block 2, block 4, block 11" in row[3]
    assert NM.short_finding(pc.figures["parts"]["n1"]["doubts"][0]).startswith("disturbed block or player's own tones")
    assert NM.short_finding(SETTLES) == "disturbed block or player's own tones" and NM.said_words(SETTLES) == SETTLES


@pytest.mark.parametrize("name", sorted(BENCH))
@pytest.mark.parametrize("fault_", (dict(move=0.93, lost=100), dict(move=0.93, lost=-4410), dict(down=0.85)),
                         ids=("100 frames lost", "4410 frames played twice", "a block 6 dB down"))
def test_a_real_break_in_the_same_records_fails_whatever_is_stated(name, fault_):
    part = _record(name, **fault_)
    for dac in (BY_HAND, STATED):
        pc, refused = _continuity_of([part], dac)
        assert pc.word == "failed" and refused == ["continuity"] and "playerTones" not in pc.figures, (dac, part.blocks["flagged"], pc.figures["parts"])


@pytest.mark.parametrize("move", (0.93, 0.085), ids=("in the middle", "in the first block"))
def test_one_frame_lost_beside_lines_27_db_down_fails_and_so_does_a_whole_frame_s_step_at_the_start(bench, move):
    part = _record("lowbits:plain", move=move, lost=1)
    assert [fl["kind"] for fl in part.blocks["flagged"]] == ["slip"]
    for dac in (BY_HAND, STATED):
        assert _continuity_of([part], dac)[1] == ["continuity"], dac
    for flag, held in ((("", "gap", 1, -0.3, 22.7e-6), True), (("", "gap", 1, -1.1, 4e-6), True), (("", "gap", 2, -0.3, 4e-6), True),
                       (("", "slip", 1, 0.0, 4e-6), True), (("", "gap", 11, 0.9, -22.6e-6), False), (("", "gap", 1, 0.9, None), False)):
        assert (_continuity_of([_with_flags(bench["lowbits:plain"], [flag])], STATED)[1] == ["continuity"]) is held, flag
    # one flag that nothing explains, beside one that something does: the record is judged
    both = [FLAGS[-1], ("", "slip", 6, 0.0, 22.7e-6)]
    assert _continuity_of([_with_flags(bench["lowbits:plain"], both)], STATED)[1] == ["continuity"]


def test_the_block_check_runs_on_no_record_without_a_tone():
    from dac.clock import resample as R
    sig = _make("zero", rate=44100)
    x = _held(1000.0)
    part = Part("zero", sig.spec, sig, Capture(192000, x, x.copy(), 0, False, sig.spec, sig.digest, meta={}))
    part = dataclasses.replace(part, grid=R.to_grid(part.capture, CF.unity(192000, 44100), 0, 44100, kind="pcm"))
    assert DA._block_check(part, False) == (None, "no tone to time") and PC.player_tones(part) == (None, None)


def test_a_gap_in_the_samples_of_a_record_clear_of_the_noise_fails_whatever_is_stated(bench):
    gone = _part("t20", _tone(-20.0), seconds=1.0, faults=[fault("dropout", at=48000, count=48)])
    n1 = _with_flags(bench["n1"], [f for f in FLAGS if f[0] == "n1"])
    for d in (BY_HAND, STATED):
        pc = _checks("path.continuity", {"t20": gone, "n1": n1}, d).checks[0]
        assert pc.word == "failed" and "t20: " in pc.detail and ("n1: " in pc.detail) is (d is BY_HAND), d


def test_a_run_keeps_each_flag_s_figures_beside_its_words_and_the_window_s_words_stay(bench):
    parts = {n: _with_flags(bench[n], [f for f in FLAGS if f[0] == n]) for n in ("n1", "lowbits:offset")}
    assert DA._flags_kept(parts, "n1", "", True) == [
        {"kind": "gap", "block": 1, "levelDb": -1.26, "stepS": 29.4e-6}, {"kind": "gap", "block": 2, "levelDb": 2.03, "stepS": 65.3e-6},
        {"kind": "slip", "block": 4, "levelDb": 0.0, "stepS": 55.8e-6}, {"kind": "gap", "block": 11, "levelDb": 1.03, "stepS": -44.7e-6}]
    assert DA._flags_kept(parts, "lowbits:offset", "", False) == [{"kind": "gap", "block": 10, "levelDb": -0.802, "stepS": None}]
    assert DA._flags_kept(parts, "lowbits:offset", "", True) == [] and DA._flags_kept(parts, "lowbits:offset", "up", False) == []
    assert [x[0] for x in DA._broken(parts)] == ["n1"] and DA._broken(parts, DA._tones_of(parts)) == []
    assert [x[0] for x in DA._glitched(parts)] == ["lowbits:offset"] and [x[0] for x in DA._glitched(parts, DA._tones_of(parts))] == ["n1", "lowbits:offset"]


def test_the_note_on_a_reading_names_its_records_in_the_window_s_words():
    from app import present as PR
    note = ("holds the record of n1; t0, one range up, where the block check flagged either a glitch or a converting player's own "
            "low-level tones (7.3): kept, because the check can't tell which")
    named = {"n1": "a low-level tone in 17-bit words, dithered", "t0": "0 dBFS"}
    for said in (PR._glitch_said(note, named, {"t0": {"up": 18}}), PR._tones_said(note, named, {"t0": {"up": 18}})):
        assert said == ("holds the record of a low-level tone in 17-bit words, dithered and 0 dBFS on the +18 dBV range, which the stream "
                        "check flagged. The reading is kept, because the cause may be the player's own tones or the device")


def test_a_sentence_other_code_reads_is_known_by_it_in_its_words_now_and_in_0_61_0_s():
    from app import present as PR
    # the check's own sentence, one record not judged: 0.61.0 kept "1 are not judged", a run made now "1 is not judged"
    head = "No dropout, repeat or splice in 5 of 10 records, the smallest slip they could show 23.4 ns; "
    for kept in ("1 are not judged for continuity", "1 is not judged for continuity", "4 are not judged for continuity",
                 "1 has a disturbed block or the player's own tones", "4 have a disturbed block or the player's own tones"):
        said = PR._several_said("continuity", head + "2 could not show a slip of one frame; " + kept + ".", {})
        assert said["cell"] == "2 could not show one frame, " + kept, kept
        assert said["whyWords"] == "No break in 5 of 10 records; 2 could not show a slip of one frame; " + kept + ".", kept
    # the note on a reading: counted beside its record's flag, and said in the window's words
    plain = "holds the record of t0, where the block check flagged a glitch with no slip in the stream (7.3): kept, as it may be the device's"
    tones = ("holds the record of t0, where the block check flagged either a glitch or a converting player's own low-level tones "
             "(7.3): kept, because the check can't tell which")
    for note in (plain, tones):
        res = {"dac": {"results": [{"procedure": "aes17.thdn", "readings": [{"key": "thdn", "channel": "L", "value": -100.0, "notes": [note]}]}]}}
        assert PR._touched(res, ["t0"]) == {"withheld": 0, "flagged": 1} and PR._touched(res, ["t20"])["flagged"] == 0, note
        assert "which the stream check flagged" in PR._glitch_said(note, {"t0": "0 dBFS"}, {}) and NM.said_words(note) == note
    # the words of a check: the person's own player named, never "the source"
    for said in (WORD_SAID, DOP_SAID, SETTLES, RESAMPLES + "no image", PC.CONVERTED_SENTENCE,
                 MOVED + "5.7 dB and 126 µs from its neighbours, " + BLOCK_SAID, "4 have a disturbed block or the player's own tones."):
        assert NM.said_words(said) == said, said
    assert NM.short_finding(MOVED + "5.7 dB and 126 µs from its neighbours, " + BLOCK_SAID) == "disturbed block or player's own tones"
    # what 0.61.0 stored of a player is said as it was
    assert NM.said_words("The response follows 50/15 µs de-emphasis: the player applies it.").endswith("something in the path applies it.")


def test_one_record_is_said_in_the_singular():
    f = {"parts": {"t20": {}, "n1": {"playerTones": True}, "n": {}}, "checked": ["t20"], "setAside": ["n"], "playerTones": ["n1"]}
    pc = PC._short_continuity(PC.PathCheck("continuity", "cannot tell", "", f))
    assert pc.detail == ("No dropout, repeat or splice in 1 of 3 records; 1 is not judged for continuity; 1 has a disturbed block or the "
                         "player's own tones.")
    f = dict(f, parts=dict(f["parts"], z={}, k={"playerTones": True}), setAside=["n", "z"], playerTones=["n1", "k"])
    pc = PC._short_continuity(PC.PathCheck("continuity", "cannot tell", "", f))
    assert pc.detail.endswith("in 1 of 5 records; 2 are not judged for continuity; 2 have a disturbed block or the player's own tones.")


def test_the_low_level_sentences_where_nothing_was_detected():
    assert PC._toggle_read({"channels": {"L": {}}}) == "None of the bit toggles could be measured."
    assert PC._toggle_read({"channels": {"L": {"levelsDb": {"12": -100.0}}}}) == "The toggle of bit 12 is not above the noise."
    assert PC._sublsb_read({"sentDbfs": -110.0, "way": "gone"}) == (
        "The sub-LSB tone sent at −110 dBFS was not detected, although at that level it should be well above the noise.")


def test_what_was_found_of_dsd_through_a_converting_player():
    from app import present as PR
    from app import present_check as PCK
    def found(label, ch, **f):
        k = {"name": "lock and switching", "figures": dict(f, converting=True, channels={"L": ch}, lockLookedAt=["a", "b"]), "evidence": {"family": "dsdlock"}}
        return PCK.found({"family": "dsdlock", "label": label}, [], {"dac": {"results": [{"checks": [k]}]}})
    assert found("failed", {"thdnDb": -60.0, "bursts": [0.2]}) == "1 burst of hiss on 3 tones"
    assert found("failed", {"thdnDb": -60.0, "bursts": [0.2, 0.9]}) == "2 bursts of hiss on 3 tones"
    assert found("failed", {"thdnDb": -2.0}) == "hiss with the tone on 3 tones" and found("failed", {}) == "no tone on 3 tones"
    assert PR._fault("dsdlock", "dsd-hiss", {}) == "Hiss or no tone from DSD"


# -- the owner's case, end to end: one capture through the simulated player, read both ways ------------------------------

KEPT = ("left", "right", "ratecheck", "t20", "ladder:0", "sublsb", "n1", "n", "lowbits:offset", "lowbits:plain")


def _capture(folder, meas="dac", only=KEPT, **player):
    """One run of `meas` (its parts of `only`) through the simulated player, the files played by hand: (raw, settings)."""
    s = ST.defaults()
    s["analyzer"]["demo"], s["noise"]["mains"] = True, 50
    s["dac"].update(BY_HAND, acquisitionS=1.4)
    fake = FakeAnalyzer(realtime=False, seed=5, source_gap_s=0.05)
    qa = QA403(fake, sample_rate=192000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    sim = SimulatedDac(name="A converting player", full_scale_v=2.9, ppm=12.3, drift_ppm_per_s=0.002, wander_ppm=0.001,
                       seed=11, noise_v=2e-6, player=PLAYER, **player)
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir, ctx.dac_files_dir = folder / "state", folder / "files"
    play = DS.demo_player(folder / "files", sim, qa=qa, stop_first=True)
    ctx.pause = lambda words, details: play(details["number"])
    plans = DS.plans
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(DS, "plans", lambda *a, **k: [p for p in plans(*a, **k) if p.name in only])
        return DS.acquire(ctx, meas), s


def _analysed(raw, s, conversion):
    mine = copy.deepcopy(s)
    mine["dac"]["conversion"] = conversion
    return DA.analyse(raw, mine), mine


@pytest.fixture(scope="module")
def captured(tmp_path_factory):
    return _capture(tmp_path_factory.mktemp("owners"))


@pytest.fixture(scope="module")
def owners(captured):
    raw, s = captured
    return {conversion: _analysed(raw, s, conversion) for conversion in (NONE, CONVERTS)}


def _paths(res):
    return {p["name"]: p for p in res["dac"]["paths"]}


LEVEL_AS_READ = ("Full-scale output L 2.9 V; R 2.9 V; no maker's figure and no earlier run to hold it against, so a volume control "
                 "already in the path would not show.")
LEFT_ALONE = "The left tone on the left input, "


def test_the_owner_s_run_fails_with_none_and_goes_on_with_the_conversion_stated(owners):
    was, now = _paths(owners[NONE][0]), _paths(owners[CONVERTS][0])
    assert was["rate"]["word"] == "failed" and was["continuity"]["word"] == "failed"
    flagged = ["sublsb", "lowbits:plain"]                                   # (the player's idle tones sound under these two alone)
    assert sorted(k for k, v in was["continuity"]["reasons"].items() if v == "flagged") == sorted(flagged)
    assert Controller._dac_failed_paths(owners[NONE][0]) == ["rate", "continuity"]
    assert now["rate"]["word"] == "not shown" and now["rate"]["reason"] == "player-converts"
    assert now["continuity"]["word"] == "cannot tell" and now["continuity"]["figures"]["playerTones"] == flagged
    assert {"t20", "ladder:0"} <= set(now["continuity"]["figures"]["checked"])
    for name in ("word length (sub-LSB tone)", "word length (dither)"):
        assert now[name]["reason"] == "player-converts" and now[name]["detail"].startswith(WORD_SAID), name
    for paths in (was, now):                                                # judged as ever
        assert (paths["level"]["word"], paths["level"]["detail"]) == ("not shown", LEVEL_AS_READ)
        assert paths["channels"]["word"] == "not shown" and paths["channels"]["detail"].startswith(LEFT_ALONE)
    assert Controller._dac_failed_paths(owners[CONVERTS][0]) == []
    bad = [c for c in owners[CONVERTS][0]["checks"] if c["level"] == "bad"]
    assert not bad, bad                                                     # nor "A slip in the stream was found"
    kept = [c for c in owners[CONVERTS][0]["checks"] if c.get("reason") == "player-tones"]
    assert [c["part"] for c in kept] == flagged and all(BLOCK_SAID in c["text"] and "kept and flagged" in c["text"] for c in kept)
    # every flag's figures are kept beside its words, in both
    for conversion in (NONE, CONVERTS):
        entries = owners[conversion][0]["dac"]["record"]["glitches"]
        assert [e["part"] for e in entries] == flagged and "broken" not in owners[conversion][0]["dac"]["record"]
        for e in entries:
            assert len(e["flags"]) == e["words"].count("block ") - e["words"].count("a block that differs")
            assert all(set(x) == {"kind", "block", "levelDb", "stepS"} and x["kind"] == "gap" for x in e["flags"])


def test_a_run_with_the_conversion_stated_says_so_in_its_record_its_page_the_report_and_the_csv(owners):
    from app import dacviews, present, runpage
    res, s = owners[CONVERTS]
    rec = res["dac"]["record"]
    assert rec["playback"]["player"] == "I play them" and rec["playback"]["conversion"] == CONVERTS
    assert RUN_LINE in rec["notes"] and DA.CONVERTED_RUN_WORDS == RUN_LINE
    assert res["dac"]["sentence"] == "The player converts the files: the path's sample rate and word length are reported, not judged."
    rows = dacviews._record_rows(res, dacviews._Levels(res))
    assert ["Player conversion", CONVERTS] in [[r[0], r[1]] for r in rows]
    p = present.present("dac", {"results": res, "runId": "001", "created": "2026-12-24T12:00:00", "settings": s})
    shown = {r["name"]: r for r in p["summary"]["rows"]}
    assert [shown[n]["labelWord"] for n in ("DAC runs at the rate sent", "Sub-LSB tone", "Word-length reduction",
                                            "Stream continuity")] == ["not judged"] * 3 + ["inconclusive"]
    why = {k["family"]: k["whyWords"] or k["evidence"]["words"] for k in p["checks"] if k["reason"] == "player-converts"}
    assert why["rate"].startswith(RESAMPLES + "no image of the rate-check tone detected at 22.1 kHz (")
    assert why["sublsb"] == why["dither"] == WORD_SAID
    flagged = [k for k in p["checks"] if k["reason"] == "player-tones" and k["id"].startswith("stream.glitch")]
    assert flagged and all("dBFS" in k["coverage"] or "sine" in k["coverage"] for k in flagged), [k["coverage"] for k in flagged]
    assert p["summary"]["line"]["text"].startswith("Measurements can go ahead.") and "3 not judged" in p["summary"]["line"]["text"]
    assert any(r["name"] == "Player conversion" and r["run"] == CONVERTS for r in p["asPlayed"])
    assert p["pageNote"] == RUN_LINE                       # (over the cards of the page, in the window and the report)
    page = runpage.page("dac", {"id": "001", "created": "2026-12-24T12:00:00", "settings": s, "results": res}, p)
    assert page["pageNote"] == RUN_LINE
    was = present.present("dac", {"results": owners[NONE][0], "runId": "001", "created": "2026-12-24T12:00:00", "settings": s})
    assert "pageNote" not in was
    # with None nothing of it is anywhere
    none, _ = owners[NONE]
    text = json.dumps(none, default=str)
    assert "onversion" not in text and "converting" not in text and "player-" not in text
    assert none["dac"]["sentence"] == "Path checked for rate and word length only."


# -- 4: later measurements -----------------------------------------------------------------------------------------------

# -- 5: every page, report and CSV ---------------------------------------------------------------------------------------

PAGES = {"noise": ("zero", "t60"), "tvf": ("f:997:-1", "f:997:-20", "f:4000:-1", "f:4000:-20"), "tvl": ("zero", "lvl:0", "lvl:-20", "lin:-20"),
         "xtalk": ("xt:997:L", "xt:997:R", "xt:997:L:0", "xt:997:R:0")}


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    out = {}
    for m, only in PAGES.items():
        raw, s = _capture(tmp_path_factory.mktemp(m), m, only)
        out[m] = {conversion: _analysed(raw, s, conversion) + (raw,) for conversion in (NONE, CONVERTS)}
    return out


@pytest.mark.parametrize("m", sorted(PAGES))
def test_every_csv_and_report_names_the_conversion_and_says_what_was_read(ctl, pages, monkeypatch, tmp_path, m):
    from app import readings as RD
    from test_report_window import csv_rows, flat, made
    for conversion, said in ((CONVERTS, True), (NONE, False)):
        res, s, raw = pages[m][conversion]
        rec = {"id": "r0001", "created": "2026-12-24T12:00:00", "results": res, "settings": s, "analyzer": {}}
        RD.write_csv(tmp_path / "x.csv", m, rec)
        rid = ctl.session.add_run(m, s, raw, res, None)["id"]
        got, drawn, _ = made(monkeypatch, ctl, "both", [rid], analysis="measured")
        for rows in (list(csv.reader(open(tmp_path / "x.csv", encoding="utf-8"))), csv_rows(got)):
            assert (["Player conversion", CONVERTS] in [r[:2] for r in rows]) is said, (m, conversion)
            assert any(RUN_LINE in cell for r in rows for cell in r) is said, (m, conversion)
        text = flat(drawn)
        assert (RUN_LINE in text) is said and (f"Player conversion {CONVERTS}" in text) is said, (m, conversion)


# -- 3: what later readings say ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("m", sorted(PAGES))
def test_every_reading_named_after_a_clause_departs_once_and_the_figures_stay(pages, m):
    def readings(conversion):
        return [r for p in pages[m][conversion][0]["dac"]["results"] for r in p["readings"]]
    was, now = readings(NONE), readings(CONVERTS)
    named = [r for r in now if "AES17" in (r.get("named") or "")]
    assert named and all(r["departures"].count(DEPARTS) == 1 and not r["named"].startswith("AES17") for r in named), m
    assert DEPARTS in now[0]["departures"] or not now[0].get("named")
    assert not any(DEPARTS in d for r in was for d in r["departures"])
    assert [(r["key"], r.get("channel"), r.get("value")) for r in was] == [(r["key"], r.get("channel"), r.get("value")) for r in now]


def test_a_reading_with_no_other_departure_is_by_the_clause_s_method_and_a_rate_is_the_file_s():
    from dac.meas import aes17 as A17
    r = Reading("idleNoise", "Idle channel noise (AES17 6.4.2)", -100.0, "dBV", channel="L", named="AES17 6.4.2")
    line = Reading("imageNarrow:997", "First image", -90.0, "dB", channel="L", notes=("the line at 43103 Hz (the DAC's rate less the tone)",),
                   departures=(DEPARTS,), named="by the method of AES17 6.6.7, in part")
    plain = Reading("other", "Another", 1.0, "dB", reason=None)
    got = DA._as_converted(Result(procedure="aes17.idle", readings=[r, line, plain], summary="to half the DAC's rate")).readings
    assert (got[0].named, got[0].label, got[0].departures) == ("by the method of AES17 6.4.2", "Idle channel noise (by the method of AES17 6.4.2)", (DEPARTS,))
    assert got[1].notes == ("the line at 43103 Hz (the file's rate less the tone)",) and got[1].departures == (DEPARTS,)
    assert got[2] == plain
    assert DEPARTS in A17.run_departures(MeasInput(parts={}, settings={"dac": STATED}))
    assert DEPARTS not in A17.run_departures(MeasInput(parts={}, settings={"dac": BY_HAND}))


# -- what the check answers today for other faults with the conversion stated: held, not changed -------------------------

def _run_of(raw, s, conversion, *, change=lambda x: x, gone=(), **dac):
    """The capture analysed again with each part's two channels put through `change`, the parts `gone` never heard."""
    out = copy.deepcopy(raw)
    for p in list(out.meta["parts"]):
        n = p["name"]
        if n in gone:
            out.meta["parts"].remove(p)
            out.arrays.pop(f"{n}:L"), out.arrays.pop(f"{n}:R")
            continue
        out.arrays[f"{n}:L"], out.arrays[f"{n}:R"] = change((out.arrays[f"{n}:L"], out.arrays[f"{n}:R"]))
    if gone:
        out.meta["leftOut"] = [{"name": n} for n in gone]
    mine = copy.deepcopy(s)
    mine["dac"].update(dac)
    res, _ = _analysed(out, mine, conversion)
    return _paths(res), Controller._dac_failed_paths(res)


def test_what_the_check_answers_for_a_file_left_out_channels_swapped_and_a_level_off(captured):
    raw, s = captured
    three = 10 ** (-3 / 20)
    # the rate check's file never played: nothing to say of the rate, and nothing refused
    paths, refused = _run_of(raw, s, CONVERTS, gone=("ratecheck",))
    assert refused == [] and (paths["rate"]["word"], paths["rate"]["reason"]) == ("not shown", "left-out")
    assert paths["rate"]["detail"].startswith("The rate-check tone: not measured in this run. ratecheck was left out of the run (not heard)")
    # the -20 dBFS tone's: its own record alone is missing
    paths, refused = _run_of(raw, s, CONVERTS, gone=("t20",))
    assert refused == [] and paths["rate"]["reason"] == "player-converts" and paths["continuity"]["word"] == "cannot tell"
    assert "t20 was left out of the run (not heard)" in paths["continuity"]["detail"]
    # the channels swapped
    paths, refused = _run_of(raw, s, CONVERTS, change=lambda x: x[::-1])
    assert refused == ["channels"] and paths["channels"]["detail"].startswith("The left tone came out on the right input; ")
    # 3 dB down on both channels, then on one, against the maker's 2.9 V
    paths, refused = _run_of(raw, s, CONVERTS, change=lambda x: (x[0] * three, x[1] * three), fullScaleV=2.9)
    assert refused == ["level"] and paths["level"]["detail"] == (
        "Full-scale output L 2.053 V: −3.00 dB against the maker's 2.9 V (outside 1 dB); R 2.053 V: −3.00 dB against the maker's "
        "2.9 V (outside 1 dB): a volume or level change in the path.")
    paths, refused = _run_of(raw, s, CONVERTS, change=lambda x: (x[0] * three, x[1]), fullScaleV=2.9)
    assert refused == ["level"] and paths["level"]["detail"].endswith("a balance setting, or a level change on one channel, in the path.")


def test_what_the_check_answers_for_dsd_that_comes_out_as_silence(dsd_stream):
    from dac.clock import resample as R
    part = _dop_part(dsd_stream)
    x = np.random.default_rng(1).normal(0, 1e-6, len(part.capture.left))
    cap = dataclasses.replace(part.capture, left=x, right=x.copy())
    part = dataclasses.replace(part, capture=cap,
                               grid=R.to_grid(cap, CF.unity(192000, part.spec.rate), 0, part.spec.rate, kind="pcm"))
    pc = _checks("path.dop", {"dsd:t0": part}, dict(STATED, format="DSD"), l2_v=2.0).checks[0]
    assert (pc.word, pc.reason) == ("failed", "dsd-hiss")
    assert pc.detail == DOP_SAID + " L: no tone at 997 Hz; R: no tone at 997 Hz. Measured on dsd:t0."


def _checked(c, res):
    """A DAC check of these results kept in the project for the settings as they stand."""
    keep = {"summary": "", "checks": [], "channels": {"L": {"gainDbVfs": 9.2}, "R": {"gainDbVfs": 9.2}},
            "dac": {"record": {"l1Dbfs": -0.5, "l2V": 2.7}, "paths": res["dac"]["paths"], "l1Dbfs": -0.5, "l2V": 2.7,
                    "clock": {"ppm": 1.0, "driftPpmPerS": 0.0}, "sentence": ""}}
    return c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), keep, None)["id"]


def test_later_measurements_go_ahead_and_a_check_stands_for_its_own_choice_alone(ctl, owners):
    s = ctl.settings
    rid = _checked(ctl, owners[NONE][0])
    fmt = "PCM 44.1 kHz 24-bit"
    said = ctl._dac_not_checked("noise", s)
    assert said.startswith(f"the last DAC check for “the DAC” at {fmt}, run {rid}") and "failed its path checks (DAC runs at the rate sent, Stream continuity)" in said
    ctl.patch_settings({"dac": {"conversion": CONVERTS}})
    said = ctl._dac_not_checked("noise", ctl.settings)
    assert f"this project's DAC check for “the DAC” at {fmt} was made with Player conversion set to “None”, so" in said
    assert ctl._dac_not_checked_say(ctl.settings) == (
        f"Not run: this DAC has not been checked as it is set up now, at {fmt}. Its last check was made with Player "
        "conversion set to “None”. Open DAC: device and path and press Run.")
    with ctl.lock:
        assert "was made with Player conversion set to “None”" in ctl.dac_info()["checkedWords"]
    _confirm(ctl)
    with pytest.raises(ApiError) as e:
        ctl.run("noise")
    assert (e.value.status, e.value.code) == (409, "dac_not_checked")
    _checked(ctl, owners[CONVERTS][0])
    assert ctl._dac_not_checked("noise", ctl.settings) is None                       # nothing failed: it may go ahead
    j = ctl.run("noise")
    end = time.monotonic() + 120
    while ctl.job_info(j["id"])["state"] not in ("done", "failed", "cancelled") and time.monotonic() < end:
        time.sleep(0.05)
    assert ctl.job_info(j["id"])["state"] == "done", ctl.job_info(j["id"])
    rec = ctl.session.run_record(ctl.session.runs[-1]["id"])
    assert rec["settings"]["dac"]["conversion"] == CONVERTS and RUN_LINE in rec["results"]["dac"]["record"]["notes"]
    # back to None: the check with the conversion does not stand for it, and the older one failed
    ctl.patch_settings({"dac": {"conversion": NONE}})
    assert "failed its path checks (DAC runs at the rate sent, Stream continuity)" in ctl._dac_not_checked("noise", ctl.settings)


def test_the_setting_goes_out_and_comes_back_with_the_settings_and_is_saved_with_the_project(ctl):
    ctl.patch_settings({"dac": {"conversion": CONVERTS}})
    out = json.loads(json.dumps(ctl.settings))["dac"]
    ctl.patch_settings({"dac": {"conversion": NONE}})
    ctl.patch_settings({"dac": out})                                                 # the group as a file has it
    assert ctl.settings["dac"] == out and out["conversion"] == CONVERTS
    where = ctl.session.path
    ctl.new_project("Another")
    assert ctl.settings["dac"]["conversion"] == NONE                                 # a new project: the default
    ctl.open_project(str(where))
    assert ctl.settings["dac"]["conversion"] == CONVERTS
    with pytest.raises(ApiError):
        ctl.patch_settings({"dac": {"conversion": "Perhaps"}})


def test_a_sequence_step_can_t_state_the_conversion_and_the_refusal_says_why(ctl):
    said = "step 2: dac.conversion can't be set in a step, because Player conversion is set on the DAC page and applies to every step"
    for m in ("dac", "noise"):
        raw = {"name": "Own", "steps": [{"meas": "dac"}, {"meas": m, "settings": {"dac": {"conversion": CONVERTS}}}]}
        with pytest.raises(ApiError) as e:
            ctl.save_recipe(raw)
        assert e.value.code == "bad_recipe" and e.value.extra["step"] == 1 and said in e.value.message
        chk = ctl.check_recipe(raw)
        assert chk["ok"] is False and chk["problem"]["step"] == 1 and chk["problem"]["message"] == said
    # a run would leave it out whatever a file holds
    assert RC.step_patch({"meas": "dac", "settings": {"dac": {"conversion": CONVERTS, "seed": 9}}}, ctl.settings) == {"dac": {"seed": 9}}


@pytest.mark.parametrize("conversion", (NONE, CONVERTS))
def test_every_step_of_a_sequence_runs_with_the_project_s_conversion(ctl, monkeypatch, conversion):
    """A DAC check and a measurement after it, one short part each, played by hand (the simulated player at each ask)."""
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: [dataclasses.replace(next((p for p in plans(*a, **k) if "997" in p.name), plans(*a, **k)[0]), ranges="one", pilots=False)])
    l1 = {"l1Dbfs": -0.5, "l2V": 2.0, "l2VByChannel": {"L": 2.0, "R": 2.0}}
    for m in ("dac", "noise"):
        monkeypatch.setitem(E.ANALYSE, m, lambda raw, s, m=m: dict({"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}},
                                                                   **({"dac": {"record": l1, "paths": [], "sentence": "", "l1Dbfs": -0.5, "l2V": 2.0}} if m == "dac" else {})))
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}, "dac": {"conversion": conversion}})
    _confirm(ctl)
    rid = ctl.save_recipe({"name": "Check and noise", "session": {"dut": "device"}, "steps": [
        {"meas": "dac", "settings": {"dac": {"acquisitionS": 0.25}}}, {"meas": "noise", "settings": {"dac": {"acquisitionS": 0.25}}}]})["id"]
    j = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)
    assert j["state"] == "done", j
    runs = [ctl.session.run_record(r["runId"]) for r in j["results"]]
    assert [r["meas"] for r in runs] == ["dac", "noise"]
    assert [r["settings"]["dac"]["conversion"] for r in runs] == [conversion] * 2 and ctl.settings["dac"]["conversion"] == conversion
    assert [(r["settings"]["dac"]["source"], r["settings"]["dac"]["player"]) for r in runs] == [("Test files", "I play them")] * 2


# -- the simulation's own ------------------------------------------------------------------------------------------------

def test_the_simulated_dacs_play_as_in_0_61_0_bit_for_bit_and_the_player_is_off_by_default():
    want = {"sim-sharp-filter": "2576eea43ff1946f99a2f23892c2020f5643720d3a351b47d83aa0daf8a0330a",
            "sim-slow-filter": "a06abceb50bd2fb95f6651c01841c679aa37cb0215c4789ddd7b6b2191194135",
            "sim-dsd": "3cb23e3e5468d4c66db24256d5267bd9fe5b392770756ab79305c4d231d62733",      # these made by 0.61.0
            "sim-dsd512": "5171589161d0205edf0736464cb8ae62b6e48f871232f00429416e5d6c60803a"}      # and this one as it joined the demo
    sig = signals.make(spec("ratecheck", 44100, bits=24))
    for dev, make in presets.DEMO_DACS:
        d = make()
        assert d.player is None and "player" not in d.truth
        d.play(rate=44100, bits=24, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
        a = d.render(192000, 0.2, 20000)
        d.play(rate=44100, bits=24, frames=sig.frames, lines=(), start_s=1.0)
        b = d.render(192000, 1.2, 20000)
        assert hashlib.sha256(np.stack(a + b).tobytes()).hexdigest() == want[dev.id], dev.id


# -- 6: the block check's words ------------------------------------------------------------------------------------------

def test_a_disturbed_block_is_said_as_what_was_measured():
    from dac.clock import blocks as BK
    from dac.clock import fit as CF
    fs = 48000
    t = np.arange(int(2.0 * fs)) / fs
    x = 0.5 * np.cos(2 * math.pi * 997.0 * t)
    x[int(1.0 * fs):int(1.01 * fs)] = 0.0                              # 10 ms gone, the timing kept
    rep = BK.block_check(x, fs, 997.0, CF.unity(fs, fs)).to_json()
    assert rep["word"] == "failed"
    assert rep["flagged"][0]["words"].endswith(" dB against the blocks round it: a block that differs from its neighbours")
    assert "lost" not in rep["text"] and "zeroed" not in rep["text"]
