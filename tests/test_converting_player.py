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
import dataclasses
import hashlib
import html
import json
import math
import time
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from dac import names as NM
from dac import pathcheck as PC
from dac import signals
from dac.meas import run as meas_run
from dac.model import MeasInput, spec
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
WORD_SAID = "The player converts the files, so these read the player's output, not the DAC's input word."
BLOCK_SAID = "A converting player's own low-level tones cannot be told from a disturbed block here."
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
        "Whether the player changes the files before the DAC: oversampling, sample-rate conversion or PCM to DSD.")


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
    assert was.detail == ("No image of the rate-check tone at 22.1 kHz: the path filtered or resampled the signal (the tone "
                          "at 22 kHz reads −0.122 dB against the reference at 997 Hz; the strongest other line, at 23.15 kHz, "
                          "is 123 dB under the tone and is at no rate's image place).")
    assert not was.figures["imageSeen"] and abs(was.figures["elsewhereHz"] - 23151.9) < 3.0
    now = _checks("path.rate", oversampled, STATED).checks[0]
    assert (now.word, now.reason) == ("not shown", "player-converts")
    assert now.detail == ("The player resamples, as stated: no image of the rate-check tone at 22.1 kHz (the tone at 22 kHz "
                          "reads −0.122 dB against the reference at 997 Hz).")
    said = NM.describe("rate", now.word, now.reason)
    assert (said["word"], said["label"]) == ("not judged", "missing")


def test_the_image_where_the_rate_puts_it_says_that_no_resampling_was_seen():
    parts = _rate_parts()
    was, now = (_checks("path.rate", parts, d).checks[0] for d in (BY_HAND, STATED))
    assert was.word == "confirmed" and was.detail.startswith("The image of the rate-check tone sits 102.2 Hz above it, at 22.1 kHz")
    assert (now.word, now.reason) == ("not shown", "player-converts")
    assert now.detail == "No resampling seen, although the player is set as converting: t" + was.detail[1:]


def test_an_image_at_another_rate_s_place_keeps_its_words_and_is_as_stated_where_the_conversion_is():
    parts = _rate_parts(faults=[fault("resample", from_rate=44100, to_rate=48000)])
    was, now = (_checks("path.rate", parts, d).checks[0] for d in (BY_HAND, STATED))
    assert was.word == "failed" and was.reason is None
    assert was.detail.startswith("The rate-check tone's image sits at 26 kHz, not at 22.1 kHz: the path resampled the signal (")
    assert now.word == "not shown" and now.detail.startswith(
        "The player resamples, as stated: an image of the rate-check tone at 26 kHz, where a converter at another rate puts it (")


def test_a_tone_that_does_not_come_through_still_fails_with_the_conversion_stated():
    parts = {n: _part(n, sig, faults=[fault("volume", db=-200.0)], fs=FS_HI, seconds=0.4, fit="unity")
             for n, sig in (("ratecheck", _make("ratecheck")), ("t20", _tone(-20.0)))}
    was, now = (_checks("path.rate", parts, d).checks[0] for d in (dict(BY_HAND, rate=48000), dict(STATED, rate=48000)))
    assert was.word == now.word == "failed" and was.detail == now.detail
    assert now.detail == "Neither the rate-check tone at 23.95 kHz nor the 997 Hz reference came through."


def test_the_word_length_is_a_reading_of_the_player_s_output_never_the_dac_s_input_word():
    keep16 = [fault("keep-bits", keep=16, rule="floor")]
    parts = {f"toggle:{k}": _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}), seconds=0.3, fit="unity", faults=keep16)
             for k in range(12, 19)}
    parts["sublsb"] = _part("sublsb", _make("sublsb", freq=1000.0), fit="unity", faults=keep16)
    for name in ("path.toggle", "path.sublsb", "path.dither"):
        was, now = (_checks(name, parts, dict(d, rate=48000), l2_v=2.0) for d in (BY_HAND, STATED))
        w, n = was.checks[0], now.checks[0]
        assert (n.word, n.reason) == ("not shown", "player-converts"), name
        assert n.detail == f"{WORD_SAID} {w.detail}" and w.reason is None, name
        assert {k: v for k, v in n.figures.items() if k != "converting"} == w.figures, name       # the figures as read
        assert [r.value for r in was.readings] == [r.value for r in now.readings], name
        assert all(WORD_SAID in r.notes for r in now.readings), name
        assert not any(WORD_SAID in r.notes for r in was.readings), name
    failed = _checks("path.toggle", parts, dict(BY_HAND, rate=48000)).checks[0]
    stated = _checks("path.toggle", parts, dict(STATED, rate=48000)).checks[0]
    assert failed.word == "failed" and failed.figures["bitsInUse"] == 16
    assert Controller._dac_bits_in_use({"paths": [failed.to_json()]}) == 16            # later runs dither at it ...
    assert Controller._dac_bits_in_use({"paths": [stated.to_json()]}) is None          # ... never at the player's


def test_dop_is_reported_not_judged_but_a_hiss_still_fails(dsd_stream):
    dsd = dict(BY_HAND, format="DSD")
    locked, hiss = ({"dsd:t0": _dop_part(dsd_stream, accepts=a)} for a in (True, False))
    was, now = (_checks("path.dop", locked, d, l2_v=2.0) for d in (dsd, dict(dsd, conversion=CONVERTS)))
    assert was.checks[0].word == "confirmed" and was.checks[0].reason is None
    assert (now.checks[0].word, now.checks[0].reason) == ("not shown", "player-converts")
    assert now.checks[0].detail == ("The player converts the files, so this reads the player and the DAC together, not the "
                                    "DAC's decoding of the stream as sent. " + was.checks[0].detail)
    assert [r.value for r in was.readings] == [r.value for r in now.readings]
    lock = _checks("dsd.s11_lock", locked, dict(dsd, conversion=CONVERTS), l2_v=2.0).checks[0]
    assert (lock.name, lock.word, lock.reason) == ("lock and switching", "not shown", "player-converts")
    for name in ("path.dop", "dsd.s11_lock"):
        for d in (dsd, dict(dsd, conversion=CONVERTS)):
            assert _checks(name, hiss, d, l2_v=2.0).checks[0].word == "failed", (name, d)


GAP = "block 5 at 0.763 s reads −1.31 dB against the blocks round it: a block that differs from its neighbours"


def _flagged(part, pilots):
    """The part with its block check failed as a disturbed block leaves it; with `pilots`, played with the pilots that a
    file of a weak tone carries, whose own verdict is "cannot tell"."""
    out = dataclasses.replace(part, blocks={"word": "failed", "text": "Failed: " + GAP, "blocks": 8, "smallestSlipS": None,
                                            "flagged": [{"kind": "gap", "block": 4, "words": GAP, "stepS": None}]})
    meta = dict(getattr(part.capture, "meta", None) or {}, **({"closingPilot": {"hz": 997.0}} if pilots else {}))
    return dataclasses.replace(out, capture=dataclasses.replace(part.capture, meta=meta))


@pytest.fixture(scope="module")
def clean():
    return {"t20": _part("t20", _tone(-20.0), seconds=1.0),
            "n1": _part("n1", _make("lowlevel-dithered", bits=17, freq=1000.0, params={"n_bits": 16}), seconds=1.0, fit="unity")}


def test_a_flagged_block_in_a_record_too_weak_to_time_is_cannot_tell_only_with_the_conversion_stated(clean):
    parts = {"t20": clean["t20"], "n1": _flagged(clean["n1"], True)}
    was, now = (_checks("path.continuity", parts, d).checks[0] for d in (BY_HAND, STATED))
    assert was.word == "failed" and was.detail == "Continuity: n1: the block check flagged a block."
    assert was.reasons == {"n1": "flagged"} and "playerTones" not in was.figures
    assert now.word == "cannot tell" and now.figures["playerTones"] == ["n1"] and now.figures["checked"] == ["t20"]
    assert now.reasons == {"n1": "player-tones"} and now.figures["parts"]["n1"]["flags"] == []
    assert now.figures["parts"]["n1"]["doubts"][0] == f"{BLOCK_SAID} B{GAP[1:]}"
    assert "1 holds a disturbed block, or the player's own tones" in now.detail
    row = next(r for r in NM.continuity_rows(now.figures, now.reasons) if r[0] == "n1")
    assert row[2].endswith("inconclusive") and row[3].startswith(BLOCK_SAID)


def test_a_real_gap_in_a_record_clear_of_the_noise_fails_whatever_is_stated(clean):
    parts = {"t20": _flagged(clean["t20"], False), "n1": _flagged(clean["n1"], True)}
    was, now = (_checks("path.continuity", parts, d).checks[0] for d in (BY_HAND, STATED))
    assert was.word == now.word == "failed"
    assert was.detail == "Continuity: t20: the block check flagged a block; n1: the block check flagged a block."
    assert now.detail == "Continuity: t20: the block check flagged a block."
    # a gap in the samples themselves, seen by the predictor or the periods, in the -20 dBFS record
    gone = _part("t20", _tone(-20.0), seconds=1.0, faults=[fault("dropout", at=48000, count=48)])
    for d in (BY_HAND, STATED):
        pc = _checks("path.continuity", {"t20": gone, "n1": clean["n1"]}, d).checks[0]
        assert pc.word == "failed" and "t20: " in pc.detail, d
    # and pilots that show a slip between them are never set aside
    assert not PC.player_tones(parts["n1"], {"word": "failed"}) and PC.player_tones(parts["n1"], {"word": "cannot tell"})
    assert not PC.player_tones(parts["t20"])


# -- the owner's case, end to end: one capture through the simulated player, read both ways ------------------------------

KEPT = ("ratecheck", "t20", "ladder:0", "sublsb", "n1", "n", "lowbits:offset", "lowbits:plain")


def _capture(folder, faults=()):
    s = ST.defaults()
    s["analyzer"]["demo"], s["noise"]["mains"] = True, 50
    s["dac"].update(BY_HAND, acquisitionS=1.4)
    fake = FakeAnalyzer(realtime=False, seed=5, source_gap_s=0.05)
    qa = QA403(fake, sample_rate=192000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    sim = SimulatedDac(name="A converting player", full_scale_v=2.9, ppm=12.3, drift_ppm_per_s=0.002, wander_ppm=0.001,
                       seed=11, noise_v=2e-6, player=PLAYER)
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir, ctx.dac_files_dir = folder / "state", folder / "files"
    play = DS.demo_player(folder / "files", sim, qa=qa, stop_first=True)
    ctx.pause = lambda words, details: play(details["number"])
    plans = DS.plans
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(DS, "plans", lambda *a, **k: [p for p in plans(*a, **k) if p.name in KEPT])
        return DS.acquire(ctx, "dac"), s


@pytest.fixture(scope="module")
def owners(tmp_path_factory):
    raw, s = _capture(tmp_path_factory.mktemp("owners"))
    out = {}
    for conversion in (NONE, CONVERTS):
        mine = copy.deepcopy(s)
        mine["dac"]["conversion"] = conversion
        out[conversion] = (DA.analyse(raw, mine), mine)
    return out


def _paths(res):
    return {p["name"]: p for p in res["dac"]["paths"]}


def test_the_owner_s_run_fails_with_none_and_goes_on_with_the_conversion_stated(owners):
    was, now = _paths(owners[NONE][0]), _paths(owners[CONVERTS][0])
    assert was["rate"]["word"] == "failed" and was["continuity"]["word"] == "failed"
    flagged = sorted(k for k, v in was["continuity"]["reasons"].items() if v == "flagged")
    assert flagged and set(flagged) <= {"sublsb", "n1", "n", "lowbits:offset", "lowbits:plain"}, flagged
    assert Controller._dac_failed_paths(owners[NONE][0]) == ["rate", "continuity"]
    assert now["rate"]["word"] == "not shown" and now["rate"]["reason"] == "player-converts"
    assert now["continuity"]["word"] == "cannot tell" and now["continuity"]["figures"]["playerTones"] == [
        n for n in was["continuity"]["figures"]["parts"] if n in flagged]
    assert {"t20", "ladder:0"} <= set(now["continuity"]["figures"]["checked"])
    for name in ("word length (sub-LSB tone)", "word length (dither)"):
        assert now[name]["reason"] == "player-converts" and now[name]["detail"].startswith(WORD_SAID), name
    for name in ("level", "channels"):                                      # judged as ever
        assert {k: now[name][k] for k in ("word", "detail")} == {k: was[name][k] for k in ("word", "detail")}, name
    assert Controller._dac_failed_paths(owners[CONVERTS][0]) == []
    bad = [c for c in owners[CONVERTS][0]["checks"] if c["level"] == "bad"]
    assert not bad, bad                                                     # nor "A slip in the stream was found"
    kept = [c for c in owners[CONVERTS][0]["checks"] if c.get("reason") == "player-tones"]
    assert len(kept) == len(flagged) and all(BLOCK_SAID in c["text"] and "kept and flagged" in c["text"] for c in kept)


def test_a_run_with_the_conversion_stated_says_so_in_its_record_its_page_the_report_and_the_csv(owners):
    from app import dacviews, present, runpage
    res, s = owners[CONVERTS]
    rec = res["dac"]["record"]
    assert rec["playback"]["player"] == "I play them" and rec["playback"]["conversion"] == CONVERTS
    assert RUN_LINE in rec["notes"] and DA.CONVERTED_RUN_WORDS == RUN_LINE
    assert res["dac"]["sentence"] == "The player converts the files: the path's rate and word length are read, not judged."
    rows = dacviews._record_rows(res, dacviews._Levels(res))
    assert ["Player conversion", CONVERTS] in [[r[0], r[1]] for r in rows]
    p = present.present("dac", {"results": res, "runId": "001", "created": "2026-12-24T12:00:00", "settings": s})
    shown = {r["name"]: r for r in p["summary"]["rows"]}
    assert [shown[n]["labelWord"] for n in ("DAC runs at the rate sent", "Sub-LSB tone", "Word-length reduction",
                                            "Stream continuity")] == ["not judged"] * 3 + ["inconclusive"]
    why = {k["family"]: k["whyWords"] or k["evidence"]["words"] for k in p["checks"] if k["reason"] == "player-converts"}
    assert why["rate"].startswith("The player resamples, as stated: no image of the rate-check tone at 22.1 kHz (")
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
    assert said.startswith(f"the last DAC check for “the DAC” at {fmt}, run {rid}") and "failed its path checks (rate, continuity)" in said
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
    assert "failed its path checks (rate, continuity)" in ctl._dac_not_checked("noise", ctl.settings)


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


# -- the simulation's own ------------------------------------------------------------------------------------------------

def test_the_simulated_dacs_play_as_in_0_61_0_bit_for_bit_and_the_player_is_off_by_default():
    want = {"sim-sharp-filter": "2576eea43ff1946f99a2f23892c2020f5643720d3a351b47d83aa0daf8a0330a",
            "sim-slow-filter": "a06abceb50bd2fb95f6651c01841c679aa37cb0215c4789ddd7b6b2191194135",
            "sim-dsd": "3cb23e3e5468d4c66db24256d5267bd9fe5b392770756ab79305c4d231d62733"}      # made by 0.61.0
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
