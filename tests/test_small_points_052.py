"""Small points of behaviour collected from 0.48.0 to 0.51.0 (0.52.0): test files played by hand after a DAC setting
changed, the Spectrum view of a DAC's Intermodulation page, the unbalanced characterisation's cabling check, six points
of the analogue pages and Three-tone's steps in the window's self-test.

Demo mode and the simulated analyzer and DAC only; nothing is played to the computer's audio devices, and the store and
config folders are the test's own."""
import json

import pytest

import dac.native as N
from app import characterise as CH
from app import engine as E
from qa403.analyzer import QA403

from test_characterise_balanced import LOOP, _Cabled, _Crossing, _with_rates

import char_golden as G


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


# -- T3: the unbalanced characterisation checks its cabling before it saves a record ---------------------------------------

def _unbalanced_run(wrong=None, crossed=None, steps=("shorted", "loopback", "swap"), saved=None):
    ctx = _Cabled("unbalanced", wrong, crossed)
    if saved is not None:
        ctx.part_done = saved.append
    try:
        out = CH.run(ctx, steps=list(steps), rates=[48000])
    finally:
        ctx.qa.close()
        _Crossing.crossed = {}
    return ctx, out


def _again(ctx):
    return [(a["step"], a["caution"][0]) for a in ctx.asked if a.get("caution")]


AGAIN = " Nothing was saved for this step: put the cables right, then continue."


@pytest.mark.parametrize("case, step, said", [
    # no cable on IN L
    ({"wrong": {("loopback", 1): {"IN L": None, "IN R": "OUT R"}}}, "loopback", "IN L shows no tone: its cable is off."),
    # the cables swapped in the loopback
    ({"wrong": {("loopback", 1): {"IN L": "OUT R", "IN R": "OUT L"}}}, "loopback",
     "The left output arrives on IN R: the cables are swapped. The right output arrives on IN L: the cables are swapped."),
    # not swapped for the swap
    ({"wrong": {("swap", 1): {"IN L": "OUT L", "IN R": "OUT R"}}}, "swap",
     "The left output arrives on IN L: the cables are not swapped. The right output arrives on IN R: the cables are not "
     "swapped."),
    # one input quiet in the swap
    ({"wrong": {("swap", 1): {"IN L": "OUT R", "IN R": None}}}, "swap", "IN R shows no tone: its cable is off."),
    # an input inverted
    ({"crossed": {("loopback", 1): ("IN R",)}}, "loopback", "IN R is inverted: check its cable and any adapter on it."),
])
def test_t3_a_wrong_unbalanced_cabling_is_found_and_its_prompt_returns_with_nothing_saved(case, step, said):
    saved = []
    ctx, out = _unbalanced_run(saved=saved, **case)
    assert _again(ctx) == [(step, said + AGAIN)]
    assert [a["step"] for a in ctx.asked].count(step) == 2           # asked again once, right the second time
    assert out["stepsRun"] == ["shorted", "loopback", "swap"]
    # what was read on the wrong cabling was put back: the figures are those of the right one
    assert abs(out["channelDiff"]["levelDb"]) < 0.05 and all(abs(v) < 5.0 for v in out["channelDiff"]["phaseDeg"].values())
    # nothing of the step was saved before its cabling was right (each save after the prompt's last asking)
    again = next(a for a in ctx.asked if a.get("caution"))
    assert again["text"].startswith(said)


def test_t3_the_returned_prompt_keeps_every_thing_it_asks_to_be_done():
    ctx, _ = _unbalanced_run(wrong={("loopback", 1): {"IN L": None, "IN R": "OUT R"}})
    first, again = [a for a in ctx.asked if a["step"] == "loopback"]
    assert again["head"] == first["head"] and again["continueLabel"] == first["continueLabel"]
    assert again["steps"] == ["Take the loopback cables and the shorting caps off the inputs.",
                              "Connect OUT L+ to IN L+ with an unbalanced loopback cable.",
                              "Connect OUT R+ to IN R+ with the other.", "Fit shorting caps on IN L− and IN R−."]


def test_t3_with_no_one_to_ask_a_wrong_unbalanced_cabling_ends_the_run_saving_nothing_of_the_step():
    ctx = _Cabled("unbalanced", wrong={("loopback", 1): {"IN L": "OUT R", "IN R": "OUT L"}})
    saved = []
    ctx.part_done = saved.append
    ctx.pause = None
    ctx.fake.wiring = {"IN L": "OUT R", "IN R": "OUT L"}
    try:
        with pytest.raises(E.MeasureError) as e:
            CH.run(ctx, steps=["loopback"], rates=[48000])
    finally:
        ctx.qa.close()
    assert str(e.value).startswith("The left output arrives on IN R: the cables are swapped") and saved == []


def test_t3_the_settling_time_alone_checks_the_unbalanced_cabling_first(monkeypatch):
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    ctx = _with_rates(_Cabled("unbalanced", wrong={("loopback", 1): {"IN L": None, "IN R": "OUT R"}}), "unbalanced")
    try:
        out = CH.run(ctx, steps=["rate-wait"])
    finally:
        ctx.qa.close()
    assert _again(ctx) == [("loopback", "IN L shows no tone: its cable is off." + AGAIN)]
    assert set(out["waitsS"]) == {"48000", "96000", "192000"}


def test_t3_a_correct_unbalanced_cabling_passes_and_its_record_is_the_one_read_without_the_check(monkeypatch):
    """Cabled right, nothing is asked again, and the record is figure for figure the one a run without the check reads:
    the loopback's cabling is judged on the tones its clip points' search plays on each output alone (no record of its
    own), the swap's on two tones of its own after the swapped reading, the last record of the step."""
    played, judged = [], []
    real_check, real_words = CH._cabling_check, CH._cabling_words
    monkeypatch.setattr(CH, "_cabling_check", lambda job, swapped: played.append(swapped) or real_check(job, swapped))
    monkeypatch.setattr(CH, "_cabling_words", lambda job, swapped, h: judged.append(swapped) or real_words(job, swapped, h))
    ctx, with_check = _unbalanced_run()
    assert _again(ctx) == [] and played == [True] and judged == [False, True]
    monkeypatch.setattr(CH, "_cabling_check", lambda job, swapped: None)
    monkeypatch.setattr(CH, "_cabling_words", lambda job, swapped, h: None)
    _, without = _unbalanced_run()
    strip = lambda f: {k: v for k, v in f.items() if k not in ("made", "parts", "byRate")}   # noqa: E731
    assert json.dumps(strip(with_check), sort_keys=True) == json.dumps(strip(without), sort_keys=True)


def test_t3_the_stored_unbalanced_record_is_unchanged_by_the_check():
    """The stored record of 0.50.0 (tests/data/char_golden_unbalanced.json) is read again with the check in place."""
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))
    rec, _ = G.unbalanced_record()
    assert json.loads(json.dumps(G.normal(rec), sort_keys=True, ensure_ascii=False)) == want["record"]


# -- T1: test files played by hand after a DAC setting was changed ----------------------------------------------------------

from test_dac_three_tone import _controller as _dac_controller, _native, _procs, _run as _dac_run  # noqa: E402,F401

X16 = ("pair:60-7k", "pair:19-20k", "pair:700-1700")      # the pairs played at the Generator level (dac.level)


def _old_files_run(tmp_path, monkeypatch, change, old_played=True, meas="imd"):
    """Test files written for the player with the settings as they were, `change` then made to the dac group, and a
    run with "I play them" in which the person plays the old files (the demo's person plays from the old folder), or,
    old_played False, the files the run asks for."""
    from app import dacsource as DS
    ctl = _dac_controller(tmp_path, source="Test files", player="I play them")
    old = tmp_path / "old set"
    ctl.dac_testfiles(str(old), [meas])
    ctl.patch_settings({"dac": change})
    from test_dac_window_pages import dac_checked
    dac_checked(ctl)                                      # (a check for the format now in force)
    if old_played:
        real = DS.demo_player
        monkeypatch.setattr(DS, "demo_player", lambda folder, sim, **kw: (lambda play: (lambda n, where=None: play(n, old)))(
            real(folder, sim, **kw)))
    return ctl, _dac_run(ctl, meas)


def _readings_of(res, part):
    """The readings made from a part: its stimulus, or its code in the key ("pairProduct:60-7k:…")."""
    code = part.split(":", 1)[-1]
    return [r for p in res["results"]["dac"]["results"] for r in p["readings"]
            if (r.get("stimulus") or {}).get("part") == part
            or (not r.get("stimulus") and code in str(r["key"]).split(":"))]


def test_t1_old_files_at_another_level_are_found_and_every_reading_of_them_says_so(_native, tmp_path, monkeypatch):
    ctl, res = _old_files_run(tmp_path, monkeypatch, {"level": -7.0})
    try:
        words = ("the test files played were written with other settings (−1 dBFS where the setting gives −7 dBFS): "
                 "write the test files again and play the new ones")
        rec = res["results"]["dac"]["record"]
        found = {x["name"]: x for x in rec.get("olderFiles") or []}
        assert set(found) == set(X16), found
        assert all(found[n]["found"] == "other" and found[n]["words"] == words for n in X16)
        for n in X16:
            rs = _readings_of(res, n)
            assert rs and all(r["value"] is None and r["reason"] == words for r in rs), (n, rs[:2])
            assert words in rec["signals"][n]["description"]
        # the pairs at L1 and the multitone, the same in both sets, are read
        assert any(r["value"] is not None for r in _readings_of(res, "pair:hf"))
        assert any(r["value"] is not None for r in _procs(res)["spectra.x17_multitone"]["readings"])
        # the page's checks say it, the part named
        from app import present as PR
        p = PR.present("imd", res)
        assert any(words in json.dumps(c, ensure_ascii=False) for c in p.get("checks") or []) or \
            any(words in json.dumps(f, ensure_ascii=False) for f in p["figures"])
    finally:
        ctl.shutdown()


def test_t1_the_new_files_played_after_the_change_are_read_as_ever(_native, tmp_path, monkeypatch):
    ctl, res = _old_files_run(tmp_path, monkeypatch, {"level": -7.0}, old_played=False)
    try:
        rec = res["results"]["dac"]["record"]
        assert {x["found"] for x in rec.get("olderFiles") or []} <= {"asked"}
        for n in X16:
            assert any(r["value"] is not None for r in _readings_of(res, n))
    finally:
        ctl.shutdown()


@pytest.mark.parametrize("change, said, meas", [
    ({"dither": "Off"}, "TPDF dither where the setting gives none", "noise"),
    ({"bits": 16}, "24-bit words where the setting gives 16-bit", "imd"),
])
def test_t1_a_change_the_capture_cannot_show_is_said_and_the_readings_stand(_native, tmp_path, monkeypatch, change, said,
                                                                             meas):
    ctl, res = _old_files_run(tmp_path, monkeypatch, change, meas=meas)
    try:
        rec = res["results"]["dac"]["record"]
        items = rec.get("olderFiles") or []
        assert items and all(x["found"] == "cannot tell" and said in x["said"] for x in items), items
        assert any(r["value"] is not None for p in res["results"]["dac"]["results"] for r in p["readings"])
        checks = json.dumps(res["results"]["dac"].get("preChecks") or res["results"], ensure_ascii=False)
        assert "can’t show which set was played" in checks or "can't show which set was played" in checks
    finally:
        ctl.shutdown()


# -- T2: the Spectrum view of a DAC project's Intermodulation page ----------------------------------------------------------

@pytest.fixture(scope="module")
def imd_run(_native, tmp_path_factory):
    ctl = _dac_controller(tmp_path_factory.mktemp("imd_spectrum"))
    try:
        res = _dac_run(ctl)
        yield ctl, res
    finally:
        ctl.shutdown()


def test_t2_every_other_signal_of_the_set_is_drawn_from_its_raw_capture(imd_run):
    from app import present as PR
    ctl, res = imd_run
    disp = (res.get("display") or {}).get("spectrum") or {}
    pairs = ["pair:hf", "pair:mod"] + list(X16)
    assert set(pairs + ["multitone", "threetone"]) <= set(disp), sorted(disp)
    assert disp["pair:60-7k"]["hz"] == [60.0, 7000.0] and disp["pair:60-7k"]["unit"] in ("dBFS", "dBV")
    p = PR.present("imd", res)
    sp = next(v for v in p["views"] if v["id"] == "spectrum")
    assert sp["trace"] == "full" and all(sp["per"][s] == "full" for s in pairs + ["multitone"]), sp
    assert sp["per"]["threetone"] == "none"                 # (its own view, Three-tone spectrum)
    assert next(v for v in p["views"] if v["id"] == "three")["trace"] == "full"


def test_t2_each_pairs_tones_and_products_are_given_for_its_markers(imd_run):
    from app import present as PR
    ctl, res = imd_run
    p = PR.present("imd", res)
    one = p["pairs"]["pair:60-7k"]
    assert one["hz"] == [60.0, 7000.0] and one["reference"] == "the higher-frequency tone"
    prods = one["channels"]["L"]["products"]
    assert prods and {q["name"] for q in prods} >= {"f2 − f1", "f1 + f2"} and all(q["order"] in (2, 3, 4) for q in prods)
    assert all(abs(q["hz"] - abs(q["hz"])) == 0 and q["hz"] > 0 for q in prods)
    # each product as the pairs' procedure read it, dB against the higher-frequency tone
    reads = {r["key"]: r for x in res["results"]["dac"]["results"] if x["procedure"] == "spectra.x16_pairs"
             for r in x["readings"] if r["channel"] == "L"}
    q = next(q for q in prods if q["name"] == "f2 − f1")
    assert q["db"] == reads["pairProduct:60-7k:-1f1+1f2"]["value"]


def test_t2_a_picture_of_a_pairs_spectrum_is_drawn_from_its_raw_capture(imd_run):
    ctl, res = imd_run
    rid = ctl.current["imd"]
    got = ctl.picture_stimulus("imd", rid, res["results"], stimulus="pair:60-7k")
    assert got["id"] == "pair:60-7k" and got["spectrum"] and got["spectrum"]["hz"] == [60.0, 7000.0]
    assert "three" not in got


def test_t2_the_dac_imd_presentations_of_main_move_only_by_the_pairs_markers():
    """The two stored DAC Intermodulation fixtures: with `pairs` taken out the presentation is main's, hash for hash."""
    import sys
    from pathlib import Path
    from app import present as PR
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    sys.path.insert(0, str(here))
    import make_main_presentations as MK
    main = json.loads((here / "main_presentations.json").read_text(encoding="utf-8"))
    seen = 0
    for n, r in MK.fixtures():
        if n in ("pages_dc_imd.json.gz", "pages_dx_imd.json.gz"):
            pr = PR.present("imd", MK.got_of(r))
            assert pr.pop("pairs")
            assert MK.digest(pr) == main[f"{n}|imd"]
            seen += 1
    assert seen == 2
