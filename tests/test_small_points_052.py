"""Small points of behaviour collected from 0.48.0 to 0.51.0 (0.52.0): test files played by hand after a DAC setting
changed, the Spectrum view of a DAC's Intermodulation page, the unbalanced characterisation's cabling check, six points
of the analogue pages and Three-tone's steps in the window's self-test.

Demo mode and the simulated analyzer and DAC only; nothing is played to the computer's audio devices, and the store and
config folders are the test's own."""
import json
from pathlib import Path

import pytest

import dac.native as N
from app import characterise as CH
from app import engine as E
from qa403.analyzer import QA403

from test_characterise_balanced import LOOP, _Cabled, _Crossing, _with_rates

import as_0_59
import char_golden as G


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


# -- C: the unbalanced characterisation checks its cabling before its readings (the fix round, part B) -------------------

def _unbalanced_run(wrong=None, crossed=None, steps=("shorted", "loopback", "swap"), saved=None, gain_db=None, read=None):
    ctx = _Cabled("unbalanced", wrong, crossed)
    if saved is not None:
        ctx.part_done = saved.append
    if gain_db is not None:
        ctx.fake.dut_gain = 10 ** (gain_db / 20)             # a gain stage left in the loopback
    real = CH._harmonics
    if read is not None:                                     # the first reading of the loopback, among the prompts
        CH._harmonics = lambda job: read.append(len(ctx.asked)) or real(job)
    try:
        out = CH.run(ctx, steps=list(steps), rates=[48000])
    finally:
        CH._harmonics = real
        ctx.qa.close()
        _Crossing.crossed = {}
    return ctx, out


def _again(ctx):
    return [(a["step"], a["caution"][0]) for a in ctx.asked if a.get("caution")]


AGAIN = " Nothing was saved for this step. Put the cables right, then continue."


@pytest.mark.parametrize("case, step, said", [
    # no cable on IN L
    ({"wrong": {("loopback", 1): {"IN L": None, "IN R": "OUT R"}}}, "loopback", "No tone reached IN L. Check its cable."),
    # the cables swapped in the loopback
    ({"wrong": {("loopback", 1): {"IN L": "OUT R", "IN R": "OUT L"}}}, "loopback",
     "The left output arrives on IN R: the cables are swapped. The right output arrives on IN L: the cables are swapped."),
    # not swapped for the swap
    ({"wrong": {("swap", 1): {"IN L": "OUT L", "IN R": "OUT R"}}}, "swap",
     "The left output arrives on IN L: the cables are not swapped. The right output arrives on IN R: the cables are not "
     "swapped."),
    # one input quiet in the swap
    ({"wrong": {("swap", 1): {"IN L": "OUT R", "IN R": None}}}, "swap", "No tone reached IN R. Check its cable."),
    # an input inverted
    ({"crossed": {("loopback", 1): ("IN R",)}}, "loopback", "IN R is inverted. Check its cable and any adapter on it."),
])
def test_c1_c4_a_wrong_unbalanced_cabling_is_found_before_the_readings_and_its_prompt_returns(case, step, said):
    saved, read = [], []
    ctx, out = _unbalanced_run(saved=saved, read=read, **case)
    assert _again(ctx) == [(step, said + AGAIN)]
    assert [a["step"] for a in ctx.asked].count(step) == 2           # asked again once, right the second time
    assert out["stepsRun"] == ["shorted", "loopback", "swap"]
    assert abs(out["channelDiff"]["levelDb"]) < 0.05 and all(abs(v) < 5.0 for v in out["channelDiff"]["phaseDeg"].values())
    again = next(a for a in ctx.asked if a.get("caution"))
    assert again["text"].startswith(said)
    if step == "loopback":
        # found before the first reading: the loopback's first tones are read only after the prompt was asked again
        at = ctx.asked.index(again)
        assert read and read[0] > at, (read, at)


def test_c1_the_returned_prompt_keeps_every_thing_it_asks_to_be_done():
    ctx, _ = _unbalanced_run(wrong={("loopback", 1): {"IN L": None, "IN R": "OUT R"}})
    first, again = [a for a in ctx.asked if a["step"] == "loopback"]
    assert again["head"] == first["head"] and again["continueLabel"] == first["continueLabel"]
    assert again["steps"] == ["Take the loopback cables and the shorting caps off the inputs.",
                              "Connect OUT L+ to IN L+ with an unbalanced loopback cable.",
                              "Connect OUT R+ to IN R+ with the other.", "Fit shorting caps on IN L− and IN R−."]


def test_c1_with_no_one_to_ask_a_wrong_unbalanced_cabling_ends_the_run_saving_nothing_of_the_step():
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


def test_c1_the_settling_time_alone_checks_the_unbalanced_cabling_first(monkeypatch):
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    ctx = _with_rates(_Cabled("unbalanced", wrong={("loopback", 1): {"IN L": None, "IN R": "OUT R"}}), "unbalanced")
    try:
        out = CH.run(ctx, steps=["rate-wait"])
    finally:
        ctx.qa.close()
    assert _again(ctx) == [("loopback", "No tone reached IN L. Check its cable." + AGAIN)]
    assert set(out["waitsS"]) == {"48000", "96000", "192000"}


@pytest.mark.parametrize("wiring", ["unbalanced", "balanced"])
def test_c2_a_gain_stage_left_in_the_loopback_fails_the_check(wiring):
    """+15 dB in the loop: the check's tone overloads the 0 dBV range, which passed before (its level and polarity were
    not judged on an overloaded record); nothing is saved, and with no one to ask the run ends in those words."""
    ctx = _Cabled(wiring)
    ctx.fake.dut_gain = 10 ** (15 / 20)
    saved = []
    ctx.part_done = saved.append
    ctx.pause = None
    ctx.fake.wiring = dict(LOOP["loopback" if wiring == "unbalanced" else "loopback-balanced"])
    try:
        with pytest.raises(E.MeasureError) as e:
            CH.run(ctx, steps=["loopback"], rates=[48000])
    finally:
        ctx.qa.close()
    # (N12) the record can't tell which input overloaded: the words name none, once
    assert str(e.value) == ("An input is overloaded by the check's tone: take out anything but the cables between the "
                            "outputs and the inputs." + AGAIN), str(e.value)
    assert saved == []


def test_c1_the_stored_unbalanced_record_is_unchanged_with_the_check_s_records_not_taken(monkeypatch):
    """The stored record of 0.50.0 (tests/data/char_golden_unbalanced.json), read again with the check left out (the
    switch for tests): the procedure's own figures did not change, figure for figure (the noise above the audio band,
    saved since, left out: tests/as_0_59.py)."""
    as_0_59.put_back(monkeypatch)
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))
    rec, _ = G.unbalanced_record(check=False)
    assert json.loads(json.dumps(G.normal(rec), sort_keys=True, ensure_ascii=False)) == want["record"]


def _noise_tol(margin_db):
    """How far a reading margin_db over the noise can move with the noise drawn again: ten times the noise's mean
    amplitude beside it (a reading 28 dB over its block's noise moved 1.28 dB; the bound there is 2.9 dB, and 0.3 dB 60 dB
    over it)."""
    import math
    return 20 * math.log10(1 + 10 * 10 ** (-margin_db / 20))


def _noise_of(readings):
    """A block's noise: the power mean of its readings that stand less than 20 dB over their median (those at the
    noise), dB."""
    import math
    import statistics
    med = statistics.median(readings)
    low = [x for x in readings if x < med + 20.0]
    return 10 * math.log10(sum(10 ** (x / 10) for x in low) / len(low))


def test_c1_a_correct_unbalanced_cabling_passes_and_every_figure_is_within_the_noise_of_the_stored_one(monkeypatch):
    """With the check made first (its four records before the loopback's own move every later record's noise draw): a
    correct cabling passes, nothing is asked again, and the record has every key the stored one has; each harmonic and IMD
    product that stands 20 dB or more over its block's median (the noise) is within the noise's reach of the stored
    one (ten times the noise's amplitude beside it: 1.28 dB the largest, H3 on the +12 dBV range 28 dB over its block's
    noise), every other figure within 0.05 (the lowest-frequency gains, 0.025 dB the
    largest); the readings at the noise are the noise drawn again (their block medians within 6 dB)."""
    import statistics
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))["record"]
    as_0_59.put_back(monkeypatch)                       # (the noise above the audio band, saved since, left out)
    ctx, _ = _unbalanced_run()
    assert _again(ctx) == []
    rec, _ = G.unbalanced_record(check=True)
    got = json.loads(json.dumps(G.normal(rec), sort_keys=True, ensure_ascii=False))
    worst = 0.0
    for fam in ("harmonics", "imdBaseline"):
        assert set(got[fam]) == set(want[fam])
        for blk in want[fam]:
            for c in ("L", "R"):
                a, b = want[fam][blk][c], got[fam][blk][c]
                assert set(a) == set(b)
                med = statistics.median(list(a.values()))
                if len(a) > 5:
                    assert abs(med - statistics.median(list(b.values()))) < 6.0, (fam, blk, c)
                noise = _noise_of(list(a.values()))
                for h, x in a.items():
                    if x >= med + 20.0:
                        assert abs(x - b[h]) <= _noise_tol(x - noise), (fam, blk, c, h, x, b[h])
                        worst = max(worst, abs(x - b[h]))
    assert worst > 0.0

    def walk(x, y, path):
        if path in ("/harmonics", "/imdBaseline", "/byRate"):
            return
        if isinstance(x, dict):
            assert set(x) == set(y), path
            for k in x:
                walk(x[k], y[k], path + "/" + k)
        elif isinstance(x, list):
            assert len(x) == len(y), path
            for p, q in zip(x, y):
                walk(p, q, path)
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            assert abs(x - y) <= 0.05, (path, x, y)
        else:
            assert x == y, (path, x, y)
    walk(want, got, "")


def test_c3_a_demo_characterisation_with_a_6_db_attenuator_declared_passes_its_correct_cabling(tmp_path):
    """The simulated bench of a characterisation is bare (its sheet's first check is that nothing but the analyzer and its
    cables is connected): a project that declares a 6 dB attenuator after the outputs is characterised on a correct
    cabling with nothing asked again (it was refused as 6 dB low before)."""
    from app.controller import Controller
    from app.store import Store
    from conftest import char_confirm
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("Pad")
        c.patch_settings({"analyzer": {"settle": 0.1}, "path": {"mode": "Unbalanced", "pad": 6.0}})
        c.connect()
        c.qa.settle_s = 0.0
        job = c.characterise(by="test at the bench", steps=["loopback"], confirm=char_confirm(c))
        j = c.wait_job(job["id"], 120)
        cautions = []
        while j["state"] == "waiting":
            cautions += j["prompt"].get("caution") or []
            c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
            j = c.wait_job(job["id"], 300)
        assert cautions == [] and j["state"] == "done", (cautions, j.get("error"))
    finally:
        c.shutdown()


# -- T1: test files played by hand after a DAC setting was changed ----------------------------------------------------------

from test_dac_three_tone import _controller as _dac_controller, _native, _procs, _run as _dac_run  # noqa: E402,F401

X16 = ("pair:60-7k", "pair:19-20k", "pair:700-1700")      # the pairs played at the Generator level (dac.level)


def _old_files_run(tmp_path, monkeypatch, change, old_played=True, meas="imd", expect="done"):
    """Test files written for the player with the settings as they were, `change` then made to the dac group, and a
    run with "I play them" in which the person plays the old files (the demo's person plays from the old folder), or,
    old_played False, the files the run asks for. (ctl, the job as it ended, the results or None, the files played)."""
    from app import dacsource as DS
    ctl = _dac_controller(tmp_path, source="Test files", player="I play them")
    old = tmp_path / "old set"
    ctl.dac_testfiles(str(old), [meas])
    ctl.patch_settings({"dac": change})
    from test_dac_window_pages import dac_checked
    dac_checked(ctl)                                      # (a check for the format now in force)
    played = []
    real = DS.demo_player

    def player(folder, sim, **kw):
        play = real(folder, sim, **kw)

        def at(n, where=None):
            played.append(int(n))
            return play(n, old) if old_played else play(n, where) if where is not None else play(n)
        return at
    monkeypatch.setattr(DS, "demo_player", player)
    runs = len(ctl.session.runs)
    job = ctl.run(meas)
    for _ in range(8):
        job = ctl.wait_job(job["id"], 600)
        if job["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="the old files test")
    assert job["state"] == expect, job
    return ctl, job, (ctl.results(meas) if expect == "done" else None), played, runs


def test_n4_old_files_end_the_whole_sequence_with_their_code(_native, tmp_path, monkeypatch):
    """In a sequence the old-files stop was a step's error the next step recovered from: the next step ran while the
    person's player played on. It ends the whole sequence, as a peak refusal does, with its code in the job; nothing
    more runs."""
    from app import dacsource as DS
    ctl = _dac_controller(tmp_path, source="Test files", player="I play them")
    try:
        old = tmp_path / "old set"
        ctl.dac_testfiles(str(old), ["imd", "noise"])
        ctl.patch_settings({"dac": {"level": -7.0}})
        from test_dac_window_pages import dac_checked
        dac_checked(ctl)
        real = DS.demo_player

        def player(folder, sim, **kw):
            play = real(folder, sim, **kw)
            return lambda n, where=None: play(n, old)
        monkeypatch.setattr(DS, "demo_player", player)
        # (the steps state the level that the files were not made at: since 0.57.0 a step starts the DAC page's from the default)
        low = {"dac": {"level": -7.0}}
        ctl.save_recipe({"name": "Old files", "steps": [{"meas": "imd", "name": "Pairs", "settings": low}, {"meas": "noise", "name": "Noise after", "settings": low}]})
        rid = next(r["id"] for r in ctl.recipes() if r["name"] == "Old files")
        info = ctl.hookup_info()
        ctl.confirm_hookup([True] * len(info["checks"]), by="the old files test", key=info.get("key"))
        job = ctl.run_recipe(rid, show=False)
        for _ in range(40):
            job = ctl.wait_job(job["id"], 600)
            if job["state"] != "waiting":
                break
            ctl.continue_job(job["id"], by="the old files test", prompt=job["prompt"]["n"])
        assert job["state"] == "failed" and job.get("errorCode") == DS.CODE_OLDER, (job["state"], job.get("error"))
        assert "Stop your player now." in job["error"]
        st = [s.get("status") for s in job["recipe"]["steps"]]
        assert st[1] == "skipped" and not [r for r in job["results"] if r.get("step") == 1], st
    finally:
        ctl.shutdown()


def _readings_of(res, part):
    """The readings made from a part: its stimulus, or its code in the key ("pairProduct:60-7k:…")."""
    code = part.split(":", 1)[-1]
    return [r for p in res["results"]["dac"]["results"] for r in p["readings"]
            if (r.get("stimulus") or {}).get("part") == part
            or (not r.get("stimulus") and code in str(r["key"]).split(":"))]


def test_o1_the_decision_is_made_near_the_pilot_and_by_a_clear_margin():
    """app.dacsource.older_found: the old set only where the part's level is the old set's within tolerance and nearer it
    by a clear margin, from a tone near the pilot's frequency; else it cannot tell, and says why."""
    from app.dacsource import older_found
    near = 997.0
    assert older_found({"L": (6.1, near, "pilot"), "R": (5.9, near, "pilot")}, 6.0) == ("other", "")
    assert older_found({"L": (0.2, near, "pilot")}, 6.0) == ("asked", "")
    # old files 1 dB apart: never tellable (before, a part within 1.5 dB of the level asked for was the new file)
    f, why = older_found({"L": (1.0, near, "pilot")}, 1.0)
    assert f == "cannot tell" and "closer than the 3 dB" in why, why
    # new files through a DAC 3.2 dB down at 20 kHz, the old set 3 dB quieter: not taken for the old set
    f, why = older_found({"L": (-3.2, 19500.0, "pilot"), "R": (-3.2, 19500.0, "pilot")}, -3.0)
    assert f == "cannot tell" and "too far from the pilot tone" in why, why
    f, why = older_found({"L": (3.0, near, "pilot")}, 6.0)
    assert f == "cannot tell" and "lies between the two sets" in why
    assert older_found({"L": (6.0, near, "pilot-clipped")}, 6.0)[1] == "its file's pilot tone clipped the input range"
    assert older_found({"L": (None, None, "pilot")}, 6.0)[1] == "it has no tone to compare with its file's pilot tone"


def test_o2_old_files_stop_the_run_with_the_person_told_to_stop_the_player(_native, tmp_path, monkeypatch):
    ctl, job, _, played, runs = _old_files_run(tmp_path, monkeypatch, {"level": -7.0}, expect="failed")
    try:
        err = job.get("error") or ""
        assert err.endswith(" was written with other settings (−1 dBFS where the setting gives "
                            "−7 dBFS). The run was stopped. Write the test files again and play the new ones. Stop your "
                            "player now."), err
        assert err[:1].isupper()
        # nothing saved, and nothing more asked for or played after the part found
        assert len(ctl.session.runs) == runs and ctl.current.get("imd") is None
        from app import dacsource as DS
        # (the third file, the pair at 60 Hz and 7 kHz, is the first at the Generator level: the last one played)
        assert job["runIds"] == [] and played[-1] == job["progress"]["k"] + 1 and max(played) < job["progress"]["n"], (played, job)
        # (N13) the part is no longer the subject of "was played": the test file is
        assert err.startswith("The test file played for two tones, 60 Hz and 7 kHz was written with other settings"), err
        assert "Every test signal analysed" not in json.dumps(job, ensure_ascii=False)
    finally:
        ctl.shutdown()


def test_o2_the_computer_s_own_player_plays_the_run_s_own_files_and_never_an_old_set(_native, tmp_path, monkeypatch):
    """With This computer playing, the files played are the ones the run writes for itself: an old set written for the
    player is never played, so nothing is found and the run reads as ever."""
    ctl = _dac_controller(tmp_path, source="Test files", player="This computer")
    try:
        ctl.dac_testfiles(str(tmp_path / "old set"), ["imd"])
        ctl.patch_settings({"dac": {"level": -7.0}})
        from test_dac_window_pages import dac_checked
        dac_checked(ctl)
        res = _dac_run(ctl)
        assert not res["results"]["dac"]["record"].get("olderFiles")
        assert any(r["value"] is not None for r in _readings_of(res, X16[0]))
    finally:
        ctl.shutdown()


def test_o1_the_new_files_played_after_the_change_are_read_as_ever(_native, tmp_path, monkeypatch):
    ctl, _, res, _, _ = _old_files_run(tmp_path, monkeypatch, {"level": -7.0}, old_played=False)
    try:
        rec = res["results"]["dac"]["record"]
        found = {x["name"]: x for x in rec.get("olderFiles") or []}
        assert {x["found"] for x in found.values()} <= {"asked", "cannot tell"}
        # (the pair at 19 and 20 kHz is too far from the pilot to be compared: said, its readings kept)
        assert found["pair:19-20k"]["found"] == "cannot tell" and "too far from the pilot tone" in found["pair:19-20k"]["why"]
        for n in X16:
            assert any(r["value"] is not None for r in _readings_of(res, n))
    finally:
        ctl.shutdown()


@pytest.mark.parametrize("change, said, meas", [
    ({"dither": "Off"}, "TPDF dither where the setting gives none", "noise"),
    ({"bits": 16}, "24-bit words where the setting gives 16-bit", "imd"),
])
def test_o1_a_change_the_capture_cannot_show_is_said_and_the_readings_stand(_native, tmp_path, monkeypatch, change, said,
                                                                             meas):
    ctl, _, res, _, _ = _old_files_run(tmp_path, monkeypatch, change, meas=meas)
    try:
        rec = res["results"]["dac"]["record"]
        items = rec.get("olderFiles") or []
        assert items and all(x["found"] == "cannot tell" and said in x["said"] for x in items), items
        assert all(x["words"].startswith("The run cannot tell whether the test file played for ") and " is a new one or "
                   "one of an older set: the two sets differ only in " + said + ", which a capture does not show." in x["words"]
                   for x in items), items[0]["words"]
        assert any(r["value"] is not None for p in res["results"]["dac"]["results"] for r in p["readings"])
        checks = json.dumps(res["results"]["dac"].get("preChecks") or res["results"], ensure_ascii=False)
        assert "The run cannot tell whether" in checks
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


# -- T4: six points of the analogue pages (the window's own code, run as tests/test_window_js.py runs it) -----------------

@pytest.fixture
def win(tmp_path):
    pytest.importorskip("matplotlib")
    import shutil
    import sys
    if sys.platform != "darwin" or not shutil.which("osascript"):
        pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)")
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("Small points", dut="device", device="A line stage")
    c.connect(demo=True)
    c.set(analyzer={"settle": 0.1})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def _js(win, body, ui=None):
    from test_window_js import window_js
    c, ctl, tmp = win
    return window_js(tmp, body, ctl.state(), c.schema(), ui)


def test_t4a_a_card_hidden_on_the_live_tiles_stays_hidden_on_the_run_s_cards_and_the_menus_stay(win):
    c, ctl, tmp = win
    c.set(thd={"fft": 8192, "xtalk": "Off"})
    c.run("thd", wait=True)
    thd = c.results("thd")
    ans = _js(win, "QA.S.results.thd = " + json.dumps(thd) + """;
      QA.S.ui.tilesOff = { thd: ['snr'] }; QA.S.ui.cardsOff = {};
      const p = QA.present.of('thd'), c1 = QA.present.cards('thd', p);
      QA.S.ui.tilesOff = {}; QA.S.ui.cardsOff = { thd: ['thdn'] };
      return { offs: c1.offs, snr: (p.figures.find((f) => f.id === 'snr') || {}).tile, tiles: QA.tilesOffOf('thd'),
               html: QA.tiles('thd') };""", ui={})
    assert ans["snr"] == "snr" and "snr" in ans["offs"]          # hidden on the live tiles: hidden on the run's cards
    assert "thdn" in ans["tiles"]                                 # hidden on the run's cards: hidden on the live tiles
    c.set(thd={"fft": 8192})
    ans = _js(win, "QA.S.results.thd = " + json.dumps(thd) + "; QA.S.ui.cardsOff = {}; return QA.tiles('thd');", ui={})
    assert 'class="tmenus"' in ans and 'data-set="thd.band"' in ans and 'data-set="thd.weight"' in ans


def test_t4b_spacing_is_off_with_its_cause_for_an_iso_list(win):
    c, ctl, tmp = win
    c.set(tvf={"pts": "ISO"})
    html = _js(win, "return QA.panels('tvf');")
    row = html[html.index('data-set="tvf.spacing"') - 400: html.index('data-set="tvf.spacing"') + 400]
    assert "disabled" in row and "Not used: the ISO frequencies already have log spacing." in html and "⚠ Not used: the ISO" not in html
    c.set(tvf={"pts": "PPO"})
    html = _js(win, "return QA.panels('tvf');")
    i = html.index('data-set="tvf.spacing"')
    assert "disabled" not in html[i - 60: i + 20]


def test_t4c_the_analyzer_input_impedance_is_one_value_on_both_pages(win):
    c, ctl, tmp = win
    for rin, words in ((100000, "100 kΩ from IN+ to ground"), (200000, "200 kΩ across IN+ and IN−")):
        c.set(zout={"rin": rin}, imp={"rin": rin})
        html = _js(win, "return QA.panels('signal');")
        assert words + ", each channel" in html
    c.set(zout={"rin": 200000}, imp={"rin": 100000})
    assert "Impedance takes 100 kΩ from IN+ to ground" in _js(win, "return QA.panels('signal');")


def test_t4d_a_run_waiting_for_the_person_says_so_and_counts_the_points_measured(win):
    ans = _js(win, """
      const p = { measurement: 'cmrr', index: 0, of: 1, k: 8, n: 18, message: 'Differential: 16000 Hz', points: 9, series: 1 };
      QA.S.server.job = { id: 'j1', state: 'waiting', progress: p, prompt: { n: 1, text: 'x' } };
      return { count: QA.progressCount(p), none: QA.progressCount({ k: 3, n: 10, points: 0 }), frac: QA.progressFrac(p) };""")
    assert ans["count"] == 9 and ans["none"] == 3 and abs(ans["frac"] - 9 / 18) < 1e-9
    graph = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "graph.js").read_text(encoding="utf-8")
    assert "waitingHere ? '<span class=\"verdict\"" in graph and ">Waiting for you</span>" in graph


def test_t4e_recalculate_is_off_with_its_cause_on_a_data_logging_run(win):
    from app import present as PR
    c, ctl, tmp = win
    c.set(trend={"duration": 2, "fft": 8192})
    c.run("trend", wait=True)
    got = c.results("trend")
    p = PR.present("trend", got)
    assert p["mode"]["recalc"] is False and p["mode"]["recalcWhy"] == PR.RECALC_NONE_WHY
    html = _js(win, "QA.S.results.trend = " + json.dumps(got) + "; return QA.tiles('trend');", ui={})
    assert 'data-v="analysed again"' not in html and "nothing to read again" in html
    # Level & distortion keeps a recording: Recalculate is offered
    c.set(thd={"fft": 8192, "xtalk": "Off"})
    c.run("thd", wait=True)
    assert "recalc" not in PR.present("thd", c.results("thd"))["mode"]


def test_t4f_the_signal_generator_has_one_bar_and_its_times_named(win):
    root = Path(__file__).resolve().parents[1]
    gen = (root / "app" / "gen.py").read_text(encoding="utf-8")
    assert 'f"Playing {text} · {el:.0f} of {dur:.0f} s measured · IN L' in gen
    ans = _js(win, """
      const p = { measurement: 'gen', index: 0, of: 1, k: 2, n: 12, message: 'Playing sine, 1000.12 Hz · 3 of 12 s measured · IN L −10.0 dBV' };
      QA.S.server.job = { id: 'j1', state: 'running', progress: p, measurements: ['gen'] };
      QA.S.ui.page = 'gen';
      return { banners: QA.pages.banners('gen') };""")
    line = ans["banners"]
    assert "3 of 12 s measured" in line and " · 2 of 12" not in line
    graph = (root / "app" / "ui" / "js" / "graph.js").read_text(encoding="utf-8")
    assert "const bar = waiting || p.measurement === 'gen' ? ''" in graph
    panels = (root / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    assert "'Plays for about ' + QA.secs(QA.genPlays(G, c.rate).s)" in panels


# -- T5: Three-tone's steps in the window's self-test -----------------------------------------------------------------------

def test_t5_three_tone_has_a_step_of_its_own_in_the_self_test_on_both_pages():
    import re
    src = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "selftest.js").read_text(encoding="utf-8")
    analogue = "intermodulation: Three-tone at one level, its three tones and products marked"
    dac = ("Intermodulation played from the DAC: Three-tone spectrum with its three tones marked, each pair’s spectrum with "
           "its two tones")
    for name in (analogue, dac):
        assert src.count(f"def('{name}'") == 1, name
        assert src.count(f"        '{name}',\n") == 1, name           # in one shard
    shard = lambda k: src[src.index(f"      {k}: {{ setup:"):]                 # noqa: E731
    assert shard("more").index(f"'{analogue}'") < shard("more").index("] },")
    assert shard("dac").index(f"'{dac}'") < shard("dac").index("] },")
    body = src[src.index(f"def('{analogue}'"):src.index("def('square and triangle")]
    assert "choose('#panels select[data-set=\"imd.std\"]', 'Three-tone')" in body and "['t1', 't2', 't3']" in body
    assert re.search(r"present-view\"\]\[data-v=\"three\"", src[src.index(f"def('{dac}'"):])


def test_t4e_the_stored_data_logging_presentations_of_main_move_only_by_the_recalculate_flag():
    import sys
    from app import present as PR
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    sys.path.insert(0, str(here))
    import make_main_presentations as MK
    main = json.loads((here / "main_presentations.json").read_text(encoding="utf-8"))
    seen = 0
    for n, r in MK.fixtures():
        if n in ("pages_an_trend.json.gz", "pages_an_trend_stopped.json.gz", "pages_ax_trend_hand.json.gz"):
            pr = PR.present("trend", MK.got_of(r))
            assert pr["mode"].pop("recalc") is False and pr["mode"].pop("recalcWhy") == PR.RECALC_NONE_WHY
            assert MK.digest(pr) == main[f"{n}|trend"]
            seen += 1
    assert seen == 3
