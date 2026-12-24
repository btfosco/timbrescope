"""The characterisation for DAC measurements with balanced inputs (0.51.0): the same figures, read by the same method,
on the balanced loopback (OUT L+ and L− to IN L+ and L−, the same for R) and the balanced swap; every tone at the same
level across the input pair as the unbalanced procedure plays it, each output leg at half the voltage; saved for
balanced inputs alone, so a DAC run read with balanced inputs is judged against it and never against the unbalanced
record (nor the other way round); and everything for unbalanced inputs as it was in 0.50.0.

The procedure is the program's own [design 7.6]. Demo mode and the simulated analyzer only (qa403.fake models the
balanced loopback as both legs into IN+ and IN−, which read twice one leg, its per-range noise and its clip); nothing is
played to the computer's audio devices, and the store and config folders are the test's own."""
import hashlib
import itertools
import json
import math
import time

import pytest

import dac.native as N
from app import characterise as CH
from app import engine as E
from app import hookupdraw as HD
from app.controller import ApiError, Controller
from app.store import Store
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

import as_0_59
import char_golden as G
from conftest import char_confirm

LOOP = {"shorted": {"IN L": None, "IN R": None}, "loopback": {"IN L": "OUT L", "IN R": "OUT R"},
        "swap": {"IN L": "OUT R", "IN R": "OUT L"}, "polarity": {"IN L": None, "IN R": None},
        "loopback-balanced": {"IN L": "OUT L±", "IN R": "OUT R±"}, "swap-balanced": {"IN L": "OUT R±", "IN R": "OUT L±"}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


class _Ctx:
    """The job's context as the controller gives it, for one wiring, the person answering at once and rewiring the
    simulated bench; every tone played logged as (kind, Hz, dBV across the pair, input range, dBV on each leg)."""

    def __init__(self, wiring, level=16.5, seed=7):
        self.fake = FakeAnalyzer(realtime=False, distortion=(1e-4, 1e-3), seed=seed, crosstalk_db_1k=-110.0)
        self.qa = QA403(self.fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
        self.qa.connect()
        self.qa.input_wiring = wiring
        self.qa.arm(level, output=wiring, channels="LR")
        self.char_wiring = wiring
        self.asked, self.played = [], []
        self.should_stop = lambda: False
        self.progress = lambda k, n, msg: None
        qa, rec, wave = self.qa, self.qa.record, self.qa.record_waveform

        def record(n, tone_hz=None, tone_dbv=None, channels="L", dwell_s=0.0, centre_n=None):
            if tone_dbv is not None:
                self.played.append(("tone", round(float(tone_hz), 3), round(float(tone_dbv), 6), qa.input_range,
                                    float(tone_dbv) + 20 * math.log10(qa.out_scale)))
            return rec(n, tone_hz=tone_hz, tone_dbv=tone_dbv, channels=channels, dwell_s=dwell_s, centre_n=centre_n)

        def record_waveform(n, left=None, right=None, keep_all=False):
            pk = max(float(max(abs(left))), float(max(abs(right))))
            dbv = 20 * math.log10(pk / math.sqrt(2))
            self.played.append(("pair", 0.0, round(dbv, 6), qa.input_range, dbv + 20 * math.log10(qa.out_scale)))
            return wave(n, left, right, keep_all=keep_all)
        qa.record, qa.record_waveform = record, record_waveform

    def pause(self, text, info):
        assert info["measurement"] == "characterise" and text
        self.asked.append(dict(info, text=text))
        if info["step"] in LOOP:
            self.fake.wiring = dict(LOOP[info["step"]])
        return "skip" if info["step"] == "polarity" else None


def _run(wiring, steps=None, level=16.5):
    ctx = _Ctx(wiring, level)
    out = CH.run(ctx, steps=steps)
    ctx.qa.close()
    return ctx, out


@pytest.fixture(scope="module")
def both():
    """Each wiring's whole run; the balanced one's cabling check (_cabling_check) drawing its tones with the simulated
    analyzer's noise left where it was (its streams' count put back), so that both runs' records are of the same noise
    samples, as before the check (that the check changes nothing else is its own test's)."""
    real = CH._cabling_check

    def quiet(job, swapped):
        fake = job.qa.transport
        n = fake.streams
        try:
            return real(job, swapped)
        finally:
            fake.streams = n
    CH._cabling_check = quiet
    try:
        return {w: _run(w) for w in ("unbalanced", "balanced")}
    finally:
        CH._cabling_check = real


# -- what stays: the unbalanced procedure's record and a DAC run's whole result, as 0.50.0 made them ------------------------

@pytest.fixture
def analyzers_own_as_0_59(monkeypatch):
    """What later versions changed on purpose put back as 0.59.0 had it (tests/as_0_59.py), so that the runs stored before
    are still compared figure for figure and nothing else in them has moved."""
    as_0_59.put_back(monkeypatch)


def test_the_unbalanced_record_and_a_dac_runs_whole_result_are_those_0_50_0_made(analyzers_own_as_0_59):
    """On a fixed simulated unit (tests/char_golden.py): the unbalanced procedure's saved record, and the whole result of
    a DAC run read with unbalanced inputs against it, figure for figure as version 0.50.0 made them
    (tests/data/char_golden_unbalanced.json, written by 0.50.0 from the same module)."""
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))
    got = json.loads(json.dumps(G.make_both(), sort_keys=True, ensure_ascii=False))
    assert got["record"] == want["record"]
    assert got["dac"] == want["dac"]


@pytest.fixture
def range_choice_before_0_55(monkeypatch):
    """The choice of input range as every version before 0.55.0 made it: a clip point measured on the unit counted as
    measured, so this DAC's loudest tones (5.52 dBV, 2 V at −0.5 dBFS) were read on +6 dBV, where 0.55.0 reads them on +12
    (tests/test_dac_capture.py and tests/test_char_sheet_level.py hold that). With it, the runs stored before are still
    compared figure for figure, so nothing else in them has moved."""
    from dac import capture as C
    now = C.lowest_range

    def before(p, ch=None, spare_db=1.0):
        for r in C.RANGES_DBV:
            if C.clip_point_dbv(r, ch) - p >= spare_db:
                return r
        return now(p, ch, spare_db)
    monkeypatch.setattr(C, "lowest_range", before)


def test_a_dac_runs_level_and_distortion_and_intermodulation_are_those_0_50_0_made(range_choice_before_0_55,
                                                                                   analyzers_own_as_0_59):
    """A DAC at 48 kHz (captured at 192 kHz) read with unbalanced inputs against the same record: its Level & distortion
    and Intermodulation results, figure for figure (each long list by its digest) as version 0.50.0 made them
    (tests/data/char_golden_unbalanced.json's thd48 and imd48, written by d21e3db0 from the same module)."""
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))
    got = json.loads(json.dumps(G.make_more(), sort_keys=True, ensure_ascii=False))
    assert got["thd48"] == want["thd48"]
    assert got["imd48"] == want["imd48"]


def test_a_whole_dac_run_with_balanced_inputs_is_judged_against_the_balanced_record_as_written(range_choice_before_0_55,
                                                                                               analyzers_own_as_0_59):
    """The balanced procedure's record at 192 kHz, and a whole Level & distortion run of a DAC at 48 kHz with balanced
    inputs judged against it (never against an unbalanced one), as the commit that added
    tests/data/char_golden_balanced.json made them."""
    want = json.loads(G.GOLDEN_BALANCED.read_text(encoding="utf-8"))
    got = json.loads(json.dumps(G.make_balanced(), sort_keys=True, ensure_ascii=False))
    assert got["record"]["wiring"] == "balanced"
    assert got["record"] == want["record"]
    assert got["thd48"] == want["thd48"]


def test_the_unbalanced_plans_of_every_set_of_ticks_are_those_0_50_0_made():
    """Every change of rate the sheet counts for a run with unbalanced ticks, from every rate, as in 0.50.0 (the digest
    of CH.plan_changes over every set of ticks, taken from 0.50.0)."""
    opts = [("shorted",), ("unbalanced",), ("baseline:unbalanced", "baseline:balanced"), ("rate-wait",), ("polarity",),
            ("check384",)]
    out, plain = {}, {}
    for start in (48000, 96000, 192000, 384000):
        for pick in itertools.product(*[[None] + list(o) for o in opts]):
            t = [k for k in pick if k]
            if t:
                out[f"{start}:{','.join(t)}"] = CH.plan_changes(t, start)
                if "rate-wait" not in t:
                    plain[f"{start}:{','.join(t)}"] = CH.plan_changes(t, start)
    digest = lambda o: hashlib.sha1(json.dumps(o, sort_keys=True).encode()).hexdigest()   # noqa: E731
    # without Sample-rate settling time, as 0.50.0 made them (the digest of 0.52.0's own over these 188 sets); with it,
    # since 0.53.0 two more changes at each rate, unwaited, for the clock's timing (tests/test_measured_wait.py)
    assert len(plain) == 188 and digest(plain) == "bbf0bc6acfff33b4a4583179ee29067dadc85856"
    assert len(out) == 380 and digest(out) == "82f0f9079da2605bc927b6de0bfdadf5cb42d4dc"


def test_a_balanced_run_changes_rate_as_the_unbalanced_one_does_on_its_own_loopback():
    for start in (48000, 96000, 192000, 384000):
        for extra in ([], ["rate-wait"], ["polarity", "check384"]):
            assert CH.plan_changes(["balanced", "baseline:balanced"] + extra, start) == \
                CH.plan_changes(["unbalanced", "baseline:unbalanced"] + extra, start)
            assert CH.plan_changes(["balanced", "baseline:unbalanced"] + extra, start) == \
                CH.plan_changes(["unbalanced", "baseline:balanced"] + extra, start)


# -- the balanced procedure: its prompts, its figures, its levels ---------------------------------------------------------

def test_the_balanced_prompts_ask_for_the_balanced_loopback_and_swap_in_the_programs_own_words(both):
    ctx, _ = both["balanced"]
    asked = {a["step"]: a for a in ctx.asked}
    assert [a["step"] for a in ctx.asked] == ["shorted", "loopback-balanced", "swap-balanced", "polarity"]
    # the shorted inputs: the unbalanced procedure's own prompt, word for word
    assert asked["shorted"]["steps"] == both["unbalanced"][0].asked[0]["steps"]
    lb = asked["loopback-balanced"]
    assert lb["head"] == CH.BALANCED_HEAD and lb["continueLabel"] == CH.BALANCED_DONE
    assert lb["steps"] == [CH.TAKE_OFF["shorted"]] + CH.BALANCED_DO[1:]
    sw = asked["swap-balanced"]
    assert sw["head"] == CH._step_of("swap")["head"] and sw["continueLabel"] == CH._step_of("swap")["done"]
    assert sw["steps"] == ["Take the four loopback cables off the inputs.", "Connect OUT L+ to IN R+ and OUT L− to IN R−.",
                           "Connect OUT R+ to IN L+ and OUT R− to IN L−."]
    assert asked["polarity"]["steps"] == ["Take the four loopback cables off the inputs.", "Have a 1.5 V dry cell to hand."]
    for a in ctx.asked:                                   # the one line is the same words in order
        assert a["text"] == " ".join(a["steps"] + [a["reads"]])
    # each drawn as cabled, the changed leads marked
    leads = lambda k: [(x["from"], x["to"], x["changed"]) for x in HD.characterisation(k)["leads"]]   # noqa: E731
    assert leads("loopback-balanced") == [("OUT L+", "IN L+", True), ("OUT L−", "IN L−", True), ("OUT R+", "IN R+", True),
                                          ("OUT R−", "IN R−", True)]
    assert leads("swap-balanced") == [("OUT L+", "IN R+", True), ("OUT L−", "IN R−", True), ("OUT R+", "IN L+", True),
                                      ("OUT R−", "IN L−", True)]
    assert not any(c for _, _, c in leads("rate-wait-balanced"))


def test_the_balanced_procedure_makes_every_figure_the_unbalanced_one_makes(both):
    (_, u), (_, b) = both["unbalanced"], both["balanced"]
    assert b["wiring"] == "balanced" and u["wiring"] == "unbalanced"
    assert b["stepsRun"] == u["stepsRun"] == ["shorted", "loopback", "swap"]
    for k in CH.STEP_FIGURES["shorted"] + CH.STEP_FIGURES["loopback"] + CH.STEP_FIGURES["swap"]:
        if isinstance(u.get(k), list):                    # the close-in skirt: a figure at each offset
            assert [o for o, _ in b[k]] == [o for o, _ in u[k]], k
        else:
            assert set(b.get(k) or {}) >= set(u.get(k) or {}), k
    # the doubled voltage of the balanced loopback is the pair's: the same tone reads the same on the same range
    for k, v in u["rangeStepsDb"].items():
        assert abs(b["rangeStepsDb"][k] - v) < 0.01, k
    for rng, by in u["clipByInputDbv"].items():
        for c in "LR":
            assert abs(b["clipByInputDbv"][rng][c] - by[c]) < 0.06, (rng, c)
    # its harmonics are the input's own (the simulated input law), at the same distance under the same range
    for key, row in u["harmonics"].items():
        for c in "LR":
            for h in ("2", "3"):
                assert abs(b["harmonics"][key][c][h] - row[c][h]) < 1.0, (key, c, h)
    # the noise of the shorted inputs is read the same way: the same figures on the same simulated unit
    assert b["noiseDbv"] == u["noiseDbv"] and b["mainsDbv"] == u["mainsDbv"]
    # the inputs' difference from the balanced swap: each input's own, the generator's taken out
    assert abs(b["channelDiff"]["levelDb"]) < 0.01 and set(b["channelDiff"]["phaseDeg"]) == {"997", "20000"}


def test_every_tone_reaches_the_inputs_as_in_the_unbalanced_procedure_each_leg_at_half_the_voltage():
    """The loopback's tones, both wirings at the same level chosen: every point the unbalanced procedure plays is played
    balanced at the same level across the pair, on the same input range; a balanced leg is 6.02 dB under it; the loudest
    tone across the pair is the same; nothing passes the level chosen. The only points added are those near the tops of
    the +12 and +18 dBV ranges (harmonics, low frequencies, modulation distortion) that the unbalanced generator cannot
    play 8 dB under its full scale: a balanced leg, 6 dB lower, can."""
    u, _ = _run("unbalanced", ["loopback"])
    b, _ = _run("balanced", ["loopback"])
    pu = {p[:4] for p in u.played}
    pb = {p[:4] for p in b.played}
    assert pu <= pb
    extra = pb - pu
    assert extra and all(r in (12, 18) and tone > 10.0 for k, f, tone, r in extra), extra
    assert {f for k, f, _, _ in extra if k == "tone"} >= {997.0} and any(k == "pair" for k, *_ in extra)
    for p in b.played:
        assert abs(p[4] - (p[2] - 20 * math.log10(2.0))) < 1e-6
    assert max(p[2] for p in b.played) == max(p[2] for p in u.played) <= 16.5 + 1e-9
    assert max(p[4] for p in b.played) <= max(p[4] for p in u.played) - 6.0
    # each leg stays where the generator is clean: 8 to 18 dB under its output range's full scale, or further down
    for k, f, tone, rng, leg in b.played:
        if k == "tone" and f == 997.0 and tone < rng - 0.4:
            gen = CH._gen_range(tone, 0.5)
            assert gen is None or gen[1] >= CH.GEN_UNDER_MIN_DB


def test_at_0_dbv_the_balanced_procedure_leaves_out_what_the_unbalanced_one_leaves_out():
    _, u = _run("unbalanced", ["loopback"], level=0.0)
    _, b = _run("balanced", ["loopback"], level=0.0)
    assert b["ceilingDbv"] == u["ceilingDbv"] == 0.0
    # (every point the unbalanced run leaves out above it; balanced, also the points near the tops of +12 and +18 dBV
    # its generator could play cleanly, above the level too: never one the level would allow)
    ab, au = ({(a["step"], a["what"]): a for a in x["aboveCeiling"]} for x in (b, u))
    assert set(ab) >= set(au) and all(ab[k]["toneDbv"] > 10.0 for k in set(ab) - set(au))
    assert all(a["toneDbv"] > 0.0 for a in ab.values())


def test_the_clip_points_not_reached_balanced_are_said_as_the_procedures_own_hold(both):
    _, b = both["balanced"]
    _, u = both["unbalanced"]
    gl = [g for g in b["parts"]["loopback"]["genLeft"] if g["what"] == "clip"]
    assert gl and gl[0].get("held") is True and gl[0]["where"] == [g for g in u["parts"]["loopback"]["genLeft"]
                                                                   if g["what"] == "clip"][0]["where"]
    rows = CH.not_read_rows(b)
    held = [r for r in rows if r["cause"].startswith("Not reached: the balanced procedure plays")]
    assert held == [{"cause": "Not reached: the balanced procedure plays no more than +16.5 dBV across the inputs, as the "
                              "unbalanced one does",
                     "what": "clip points: +18 dBV, +24 dBV, +30 dBV, +36 dBV, +42 dBV",
                     "fix": "Nothing: a clip point not reached keeps its starting value, the range's name plus 0.5 dB"}]
    assert any("the balanced procedure plays at most +16.5 dBV across the inputs, as the unbalanced one does" in n
               for n in b["notes"])
    assert not any("balanced" in n for n in u["notes"])


def test_the_steps_for_each_wiring_as_the_api_lists_them():
    unb, bal = CH.steps_for("unbalanced"), CH.steps_for("balanced")
    assert [s["key"] for s in bal] == [s["key"] for s in unb] == list(CH.STEP_KEYS)
    assert [s["prompt"] for s in bal] == ["shorted", "loopback-balanced", "rate-wait-balanced", "swap-balanced", "polarity"]
    for s, st in zip(unb, CH.STEPS):                      # the unbalanced words are STEPS' own
        assert s["do"] == st["do"] and s["ask"] == st["ask"]
    assert bal[1]["do"] == CH.bench_do("loopback", "shorted", "balanced")
    assert bal[3]["do"] == CH.bench_do("swap", "balanced", "balanced")


# -- the controller: the run, its records, the judging ----------------------------------------------------------------------

def _wait(c, jid, states, timeout=300.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def _through(c, job, seen=None):
    asked = []
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j, asked
        p = j["prompt"]
        asked.append(p["step"])
        if seen is not None:
            seen.append((p["step"], c.qa.output_wiring, bool(p.get("drawing"))))
        kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
        c.continue_job(job["id"], by="test", prompt=p["n"], **kw)
        _wait(c, job["id"], ("running", "done", "failed", "cancelled"))


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def test_a_balanced_run_with_its_baseline_saves_every_rate_for_balanced_inputs_alone(ctl, monkeypatch):
    armed = []
    arm = QA403.arm

    def spy(self, ceiling_dbv=0.0, output="unbalanced", channels="LR"):
        armed.append(output)
        return arm(self, ceiling_dbv, output=output, channels=channels)
    monkeypatch.setattr(QA403, "arm", spy)
    seen = []
    job = ctl.characterise(by="test", steps=["shorted", "loopback", "swap", "polarity"], baseline="balanced",
                           wiring="balanced", confirm=char_confirm(ctl, 16.5), level=16.5, check384=True)
    j, asked = _through(ctl, job, seen)
    assert j["state"] == "done", j
    assert asked == ["shorted", "loopback-balanced", "swap-balanced", "polarity"], asked
    assert all(d for _, _, d in seen)                      # each prompt drawn
    # the outputs armed balanced only: the characterisation's tones and the balanced baseline's
    assert armed and set(armed) == {"balanced"}, set(armed)
    end = j["results"][0]
    for r in (48000, 96000, 192000):
        assert f"{r // 1000} kHz: saved for analogue measurements and for DAC measurements (balanced inputs)." in end["ending"]
    assert "384 kHz: part 1 of 2 of the 384 kHz check (nothing playing)" in end["ending"]
    assert end["kept"]["wiring"] == "balanced" and end["readout"]["wiring"] == "balanced"
    serial = ctl.qa.info.serial
    for r in (48000, 96000, 192000):
        f = CH.kept(ctl.store, r, "balanced", unit=serial)
        assert f["wiring"] == "balanced" and set(f["stepsRun"]) >= {"shorted", "loopback", "swap"}, r
        assert CH.kept(ctl.store, r, "unbalanced", unit=serial) is None
    got = ctl.characterisation()
    st = {w["wiring"]: w for w in got["wirings"]}
    assert st["balanced"]["state"] in ("current", "skipped") and st["unbalanced"]["state"] == "none"
    assert [x["state"] for x in got["chars"]["balanced"]["dac"]] == [st["balanced"]["state"]] * 3
    assert [x["state"] for x in got["chars"]["unbalanced"]["dac"]] == ["none"] * 3
    assert [x["state"] for x in got["chars"]["balanced"]["analogue"]] == ["current"] * 3 or \
        all(x["state"] in ("current", "flagged") for x in got["chars"]["balanced"]["analogue"])
    assert sorted(got["readoutsByWiring"]["balanced"]) == ["192000", "48000", "96000"]
    assert got["readoutsByWiring"]["unbalanced"] == {} == got["readouts"]
    # its minutes measured from its own records; the unbalanced part's still an estimate
    assert got["sheet"]["minutes"]["balanced"]["measured"] is True
    assert got["sheet"]["minutes"]["unbalanced"]["measured"] is False


def test_a_balanced_run_reads_an_unbalanced_baseline_after_its_swap_on_its_own_loopback(ctl):
    job = ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], baseline="unbalanced", wiring="balanced",
                           confirm=char_confirm(ctl))
    j, asked = _through(ctl, job)
    assert j["state"] == "done", j
    assert asked == ["shorted", "loopback-balanced", "swap-balanced", "baseline"], asked
    p = [x for x in ctl.job_info(job["id"])["results"][0]["ending"].split(". ") if x.startswith("48 kHz")][0]
    assert "for analogue measurements (unbalanced inputs)" in p and "for DAC measurements (balanced inputs)" in p


def test_the_wiring_is_checked(ctl):
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["shorted"], wiring="mixed", confirm=char_confirm(ctl))
    assert e.value.status == 400 and e.value.code == "bad_request" and "wiring: unbalanced or balanced" in e.value.message


def _figs(ctl, wiring):
    from conftest import whole_characterisation
    return whole_characterisation(192000, wiring, ctl.qa.firmware)


def test_a_dac_run_is_judged_against_its_own_wirings_record_only(ctl):
    serial = ctl.qa.info.serial
    # an unbalanced record only: unbalanced runs have it, balanced ones have none
    CH.keep(ctl.store, 192000, "unbalanced", _figs(ctl, "unbalanced"), unit=serial)
    with ctl.lock:
        fu, why_u = ctl._char_for_dac(192000, "unbalanced")
        fb, why_b = ctl._char_for_dac(192000, "balanced")
    assert fu is not None and fu["wiring"] == "unbalanced" and why_u is None
    assert fb is None and why_b == "The analyzer is not characterised for these inputs: DAC figures are not judged against it."
    # and the other way round
    CH.keep(ctl.store, 96000, "balanced", dict(_figs(ctl, "balanced"), rate=96000), unit=serial)
    with ctl.lock:
        assert ctl._char_for_dac(96000, "unbalanced")[0] is None
        assert ctl._char_for_dac(96000, "balanced")[0]["wiring"] == "balanced"
    got = ctl.characterisation()
    st = {w["wiring"]: w for w in got["wirings"]}
    assert st["unbalanced"]["state"] != "notBuilt" and st["balanced"]["state"] != "notBuilt"


def test_a_record_saved_by_an_earlier_version_reads_as_it_did(ctl):
    """An unbalanced record written by 0.50.0 (its figures as the golden file holds them) is kept and read back as it
    was, its standing unchanged by the balanced records beside it."""
    serial = ctl.qa.info.serial
    rec = json.loads(G.GOLDEN.read_text(encoding="utf-8"))["record"]
    rec["made"] = "2026-12-01T10:00:00Z"
    for p in rec["parts"].values():
        p["made"], p["firmware"] = "2026-12-01T10:00:00Z", ctl.qa.firmware
    CH.keep(ctl.store, 192000, "unbalanced", rec, unit=serial)
    before = CH.standing(CH.kept(ctl.store, 192000, "unbalanced", unit=serial), "unbalanced", firmware=ctl.qa.firmware)
    CH.keep(ctl.store, 192000, "balanced", dict(_figs(ctl, "balanced")), unit=serial)
    after = CH.kept(ctl.store, 192000, "unbalanced", unit=serial)
    assert CH.standing(after, "unbalanced", firmware=ctl.qa.firmware) == before
    assert after["harmonics"] == rec["harmonics"] and after["noiseDbv"] == rec["noiseDbv"]
    assert before["state"] in ("current", "skipped")


def test_the_sheet_offers_each_wirings_procedure_with_its_own_stages(tmp_path):
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.connect()
        got = c.characterisation()
        parts = {p["key"]: p for p in got["sheet"]["parts"]}
        assert parts["balanced"]["enabled"] is True and parts["balanced"]["label"] == "For DAC measurements, balanced inputs"
        stages = got["sheet"]["stagesBalanced"]
        assert [s["stage"] for s in stages] == ["shorted", "loopback-balanced", "rate-wait-balanced", "swap-balanced",
                                                "baseline", "polarity"]
        assert all(s["drawing"] for s in stages)
        assert [s["stage"] for s in got["sheet"]["stages"]] == ["shorted", "loopback", "rate-wait", "swap",
                                                                "baseline-balanced", "polarity"]
        assert "balanced,baseline:balanced" in got["sheet"]["plans"] and "unbalanced,baseline:unbalanced" in got["sheet"]["plans"]
        assert [s["prompt"] for s in got["stepsBalanced"]] == ["shorted", "loopback-balanced", "rate-wait-balanced",
                                                               "swap-balanced", "polarity"]
    finally:
        c.shutdown()


# -- the window: the sheet for balanced inputs -----------------------------------------------------------------------------

from test_window_js import app, window_js  # noqa: E402,F401  (skips off macOS)

SHEET = """
  var C = %s; QA.S.char = C; QA.S.ui.dates = 'Day first'; var lv = C.sheet.levels[0];
  QA.S.ui.charSheet = { ticks: QA.charStartTicks(C, '%s'), baselineWiring: '%s', wiring: '%s', level: lv.dbv,
                        checks: lv.hookup.checks.map(function () { return false; }), key: lv.hookup.key };
  var sh = QA.S.ui.charSheet;
  return { sheet: QA.pages.sheet(), body: QA.charBody(sh), ticked: QA.charTicked(sh) };"""


def test_the_sheet_for_balanced_inputs_offers_the_balanced_procedure_and_sends_its_wiring(app):
    c, ctl, tmp = app
    c.connect(demo=True)
    char = json.loads(json.dumps(ctl.characterisation()))
    b = window_js(tmp, SHEET % (json.dumps(char), "balanced", "balanced", "balanced"), ctl.state(), {})
    assert 'data-key="balanced"' in b["sheet"] and 'data-key="unbalanced"' not in b["sheet"]
    assert b["body"]["wiring"] == "balanced" and b["body"]["steps"] == ["shorted", "loopback", "swap", "polarity"]
    assert b["body"]["baseline"] == "balanced" and b["body"]["check384"] is True
    assert b["ticked"] == ["balanced", "baseline:balanced", "polarity", "check384"]
    assert "The loopback balanced, four connections" in b["sheet"] and "Two loopback cables, unbalanced" not in b["sheet"]
    u = window_js(tmp, SHEET % (json.dumps(char), "unbalanced", "unbalanced", "unbalanced"), ctl.state(), {})
    assert 'data-key="unbalanced"' in u["sheet"] and 'data-key="balanced"' not in u["sheet"]
    assert "wiring" not in u["body"] and u["ticked"] == ["unbalanced", "baseline:unbalanced", "polarity", "check384"]


# -- A1: polarity, the shorted part and the sheet's minutes from the wiring chosen --------------------------------------

def test_the_sheet_ticks_polarity_and_times_its_parts_from_the_wiring_chosen(app, tmp_path):
    """Unbalanced records at every rate with the polarity known and their parts timed; nothing saved for balanced inputs:
    the balanced sheet ticks Polarity (its record has none) where the unbalanced one does not, and a balanced run's
    shorted inputs, rate waits and polarity are timed from the balanced records (here: none, the plain estimate)."""
    c, ctl, tmp = app
    c.connect(demo=True)
    serial = ctl.qa.info.serial
    for r in CH.CHAR_RATES:
        f = dict(_figs(ctl, "unbalanced"), rate=r, polarityKnown=True,
                 polarity={"L": "non-inverting", "R": "non-inverting"})
        f["parts"] = dict(f.get("parts") or {})
        for k, sec in (("shorted", 600.0), ("rate-wait", 900.0), ("polarity", 300.0)):
            f["parts"][k] = dict(f["parts"].get(k) or {"made": "2026-12-20T10:00:00Z", "firmware": ctl.qa.firmware},
                                 seconds=sec)
        CH.keep(ctl.store, r, "unbalanced", f, unit=serial)
    char = json.loads(json.dumps(ctl.characterisation()))
    pol = next(o for o in char["sheet"]["options"] if o["key"] == "polarity")
    assert pol["tickedBy"] == {"unbalanced": False, "balanced": True}
    m, mb = char["sheet"]["minutes"], char["sheet"]["minutesBalanced"]
    assert m["polarity"]["measured"] is True and mb["polarity"]["measured"] is False
    assert m["shorted"]["minutes"] != mb["shorted"]["minutes"] and mb["shorted"]["measured"] is False
    assert char["sheet"]["plansBalanced"]["shorted,polarity"]["minutes"] != char["sheet"]["plans"]["shorted,polarity"]["minutes"]
    b = window_js(tmp, SHEET % (json.dumps(char), "balanced", "balanced", "balanced"), ctl.state(), {})
    u = window_js(tmp, SHEET % (json.dumps(char), "unbalanced", "unbalanced", "unbalanced"), ctl.state(), {})
    assert "polarity" in b["ticked"] and "polarity" not in u["ticked"]


# -- A3: a record of the other wiring is never handed over ----------------------------------------------------------------

def test_a_record_of_the_other_wiring_is_refused_where_it_is_handed_over(ctl):
    fb = _figs(ctl, "balanced")
    fu = _figs(ctl, "unbalanced")
    fw = ctl.qa.firmware
    assert CH.for_dac(fu, "unbalanced", fw)[0] is not None and CH.for_dac(fb, "balanced", fw)[0] is not None
    for fig, asked in ((fb, "unbalanced"), (fu, "balanced")):
        got, why = CH.for_dac(fig, asked, fw)
        assert got is None and why == "The analyzer is not characterised for these inputs: DAC figures are not judged against it."
    legacy = {k: v for k, v in fu.items() if k != "wiring"}       # a record that says no wiring: unbalanced
    assert CH.for_dac(legacy, "unbalanced", fw)[0] is not None and CH.for_dac(legacy, "balanced", fw)[0] is None


# -- A4: the sentences -----------------------------------------------------------------------------------------------------

def test_the_sentences_say_what_each_wiring_does(ctl):
    got = ctl.characterisation()
    adds = {lv["dbv"]: lv["adds"] for lv in got["sheet"]["levels"]}
    assert adds[16.5] == "Every point the procedure plays, up to +16.5 dBV."
    hk = next(lv["hookup"] for lv in got["sheet"]["levels"] if lv["dbv"] == 16.5)
    assert ("(6.68 V RMS, 9.45 V peak at the outputs; with balanced inputs across each output pair, half on each leg)"
            in hk["checks"][1])
    sw = next(s for s in got["sheet"]["stagesBalanced"] if s["stage"] == "swap-balanced")
    assert sw["words"] == "The cables swapped left for right at the inputs: + stays on +, − on −"
    import json as _json
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    pages = (root / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert "The outputs stay off while you change the cables." in pages
    topics = _json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    pick = " ".join(topics["char_pick"]["paras"])
    assert ("An unbalanced DAC output connected to balanced inputs puts half its voltage on both legs in common, which the "
            "balanced loopback does not") in pick
    doc = (root / "docs" / "api.md").read_text(encoding="utf-8")
    assert "characterise [--by \"who\"] [--step KEY ...] [--baseline unbalanced|balanced] [--wiring unbalanced|balanced] " \
           "[--check384]" in doc


# -- A2: the balanced cabling checked before a record is saved -------------------------------------------------------------

class _Crossing(FakeAnalyzer):
    """The simulated analyzer with the + and − cables of the inputs named in `crossed` (by prompt step) swapped: what
    arrives at that input arrives inverted."""

    crossed = {}
    step = None

    def _at_input(self, v, name, fs, in_range, adc_db, started, frames_before, rng, connected):
        if name in self.crossed.get(self.step, ()):
            v = -v
        return super()._at_input(v, name, fs, in_range, adc_db, started, frames_before, rng, connected)


class _Cabled(_Ctx):
    """_Ctx with the bench as the person leaves it at each prompt, wrong as `wrong` says at the n-th time each step is
    asked ({(step, n): wiring}), and the + and − cables crossed where `crossed` says ({(step, n): inputs})."""

    def __init__(self, wiring, wrong=None, crossed=None):
        super().__init__(wiring)
        fake = _Crossing(realtime=False, distortion=(1e-4, 1e-3), seed=7, crosstalk_db_1k=-110.0)
        self.qa.close()
        self.fake = fake
        self.qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
        self.qa.connect()
        self.qa.input_wiring = wiring
        self.qa.arm(16.5, output=wiring, channels="LR")
        self.wrong, self.crossings, self.n = dict(wrong or {}), dict(crossed or {}), {}

    def pause(self, text, info):
        assert info["measurement"] == "characterise" and text
        self.asked.append(dict(info, text=text))
        st = info["step"]
        n = self.n[st] = self.n.get(st, 0) + 1
        if st in LOOP:
            self.fake.wiring = dict(self.wrong.get((st, n), LOOP[st]))
            _Crossing.crossed = {st: self.crossings.get((st, n), ())}
            self.fake.step = st
        return "skip" if st == "polarity" else None


def _cabled_run(wrong=None, crossed=None, steps=("shorted", "loopback", "swap")):
    ctx = _Cabled("balanced", wrong, crossed)
    try:
        out = CH.run(ctx, steps=list(steps), rates=[48000])
    finally:
        ctx.qa.close()
        _Crossing.crossed = {}
    return ctx, out


def _again(ctx):
    """Each prompt asked again for the cabling, with what it says was found."""
    return [(a["step"], a["caution"][0]) for a in ctx.asked if a.get("caution")]


@pytest.mark.parametrize("case, step, said", [
    ({"wrong": {("loopback-balanced", 1): {"IN L": "OUT L", "IN R": "OUT R±"}}}, "loopback-balanced",
     "IN L is 6.0 dB low. One of its two cables is off or on the wrong connector."),
    ({"crossed": {("loopback-balanced", 1): ("IN R",)}}, "loopback-balanced",
     "IN R is inverted. Check its cable and any adapter on it."),
    ({"wrong": {("loopback-balanced", 1): {"IN L": "OUT R±", "IN R": "OUT L±"}}}, "loopback-balanced",
     "The left output arrives on IN R: the cables are swapped. The right output arrives on IN L: the cables are swapped."),
    ({"wrong": {("swap-balanced", 1): {"IN L": "OUT L±", "IN R": "OUT R±"}}}, "swap-balanced",
     "The left output arrives on IN L: the cables are not swapped. The right output arrives on IN R: the cables are not "
     "swapped."),
    ({"wrong": {("swap-balanced", 1): {"IN L": "OUT R±", "IN R": "OUT L"}}}, "swap-balanced",
     "IN R is 6.0 dB low. One of its two cables is off or on the wrong connector."),
])
def test_a_wrong_balanced_cabling_is_found_and_its_prompt_returns_before_anything_is_saved(case, step, said):
    ctx, out = _cabled_run(**case)
    assert _again(ctx) == [(step, said + " Nothing was saved for this step. Put the cables right, then continue.")]
    steps = [a["step"] for a in ctx.asked]
    assert steps.count(step) == 2                          # asked again once, and right the second time
    assert out["stepsRun"] == ["shorted", "loopback", "swap"]
    assert abs(out["channelDiff"]["levelDb"]) < 0.05 and all(abs(v) < 5.0 for v in out["channelDiff"]["phaseDeg"].values())


def test_crossed_in_both_the_loopback_and_the_swap_is_found_at_each():
    """One pair's + and − crossed in the loopback and left crossed for the swap: found at the loopback, and again at the
    swap where it is still crossed (the inputs' difference read only once both are right)."""
    ctx, out = _cabled_run(crossed={("loopback-balanced", 1): ("IN L",), ("swap-balanced", 1): ("IN R",)})
    assert [s for s, _ in _again(ctx)] == ["loopback-balanced", "swap-balanced"]
    assert all("is inverted. Check its cable and any adapter on it." in w for _, w in _again(ctx))
    assert all(abs(v) < 5.0 for v in out["channelDiff"]["phaseDeg"].values())


def test_with_no_one_to_ask_a_wrong_cabling_ends_the_run_saving_nothing_of_the_step():
    ctx = _Cabled("balanced", wrong={("loopback-balanced", 1): {"IN L": "OUT L", "IN R": "OUT R±"}})
    saved = []
    ctx.part_done = saved.append
    ctx.pause = None
    try:
        with pytest.raises(E.MeasureError) as e:
            CH.run(ctx, steps=["loopback"], rates=[48000])
    finally:
        ctx.qa.close()
    assert str(e.value).startswith("IN L is 6.0 dB low") and saved == []


def test_a_correct_cabling_passes_and_its_record_is_the_one_read_without_the_check(monkeypatch):
    """Cabled right, the check asks nothing again, and the record is the one a run without the check reads: its tones'
    records drawn here with the simulated analyzer's noise left where it was (its streams' count put back), so that the
    check's own records change nothing of what follows."""
    real = CH._cabling_check

    def quiet(job, swapped):
        fake = job.qa.transport
        n = fake.streams
        try:
            return real(job, swapped)
        finally:
            fake.streams = n
    monkeypatch.setattr(CH, "_cabling_check", quiet)
    ctx, with_check = _cabled_run()
    assert _again(ctx) == []
    monkeypatch.setattr(CH, "_cabling_check", lambda job, swapped: None)
    _, without = _cabled_run()
    strip = lambda f: {k: v for k, v in f.items() if k not in ("made", "parts", "byRate")}   # noqa: E731
    assert strip(with_check) == strip(without)


def test_the_unbalanced_procedure_checks_its_cabling_before_each_steps_readings(monkeypatch):
    """(0.52.0, was: the unbalanced procedure has no cabling check) before the loopback's readings and again before the
    swap's, as the balanced one's (tests/test_small_points_052.py has the rest); with no switch to leave it out (0.54.0)."""
    calls = []
    monkeypatch.setattr(CH, "_cabling_check", lambda job, swapped: calls.append(swapped))
    _run("unbalanced", ["loopback", "swap"])
    assert calls == [False, True]
    assert not hasattr(CH, "CABLING_UNBALANCED")


# -- the rate waits alone: the cabling checked first, and a wait timed only on a tone that is there ------------------------

def _with_rates(ctx, wiring):
    """ctx able to change the analyzer's rate (ctx.set_rate), the bench as it was."""
    def set_rate(rate):
        ctx.qa.close()
        qa = QA403(ctx.fake, sample_rate=int(rate), settle_s=0.0, relock_s=0.0)
        qa.connect()
        qa.input_wiring = wiring
        qa.arm(16.5, output=wiring, channels="LR")
        ctx.qa = qa
    ctx.set_rate = set_rate
    return ctx


def test_the_rate_waits_alone_with_balanced_inputs_check_the_cabling_first(monkeypatch):
    """Only the sample-rate settling time ticked, with balanced inputs and IN L's cables off: the balanced cabling is
    checked before the rate waits (the loopback's own check did not run in this run), and the loopback's prompt returns
    saying so; once right, every rate's wait is timed on the tone."""
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    ctx = _with_rates(_Cabled("balanced", wrong={("loopback-balanced", 1): {"IN L": None, "IN R": "OUT R±"}}),
                      "balanced")
    try:
        out = CH.run(ctx, steps=["rate-wait"])
    finally:
        ctx.qa.close()
        _Crossing.crossed = {}
    assert _again(ctx) == [("loopback-balanced", "No tone reached IN L. Check its cable. Nothing was saved for this "
                                                 "step. Put the cables right, then continue.")]
    assert set(out["waitsS"]) == {"48000", "96000", "192000"}


@pytest.mark.parametrize("wiring", ("unbalanced", "balanced"))
def test_a_rate_wait_is_timed_only_on_a_tone_that_is_there(monkeypatch, wiring):
    """IN L's cable off for the waits (the cabling check passed over here, as the unbalanced procedure has none): no
    tone arrives, and no wait is timed on the silence (it would read settled at once); the run says so."""
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    monkeypatch.setattr(CH, "_cabling_check", lambda job, swapped: None)
    prompt = "loopback-balanced" if wiring == "balanced" else "loopback"
    ctx = _with_rates(_Cabled(wiring, wrong={(prompt, 1): {"IN L": None, "IN R": LOOP[prompt]["IN R"]}}), wiring)
    try:
        out = CH.run(ctx, steps=["rate-wait"])
    finally:
        ctx.qa.close()
    assert not out.get("waitsS"), out.get("waitsS")
    assert any("no tone arrived on IN L" in n for n in out.get("notes") or []), out.get("notes")

