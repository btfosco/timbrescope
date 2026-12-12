"""The wait for the input to settle on the test-file route (app.dacsource._FileListener, dac.sink.files.play_seconds):
every reading starts at least dac.settleS after its signal starts in the file and after the input range last changed,
each PCM file holding that much more signal for every reading taken from one play of it. Nothing is measured to decide
it and nothing is recorded twice. And the low-level noise modulation's weak tones, whose files now end with a closing
pilot, are timed by the two pilots where their own lines can't time them.

The route is the owner's: source "Test files", played by "This computer" (the demo's simulated player through the
simulated sharp-filter DAC), PCM 48 kHz 24-bit, the DAC's level known from a check. The simulated analyzer has the
bench's settling: its input coupling at 0.64 Hz (0.25 s) following the DAC between records, a 1 mV offset after each
range change (qa403.fake's coupling_follows_source and range_settle_v, as tests/test_dac_settle_wait.py has them), and
its waits for its relays (0.3 s) on the DAC's time base, as at the bench the DAC plays on while the analyzer waits.
The bench's two runs that showed the fault were made so, with readings of 1.4 s; the first samples of their 20 Hz
records hold the settling, which with the wait off is in the span read here too (nothing forced beyond the shape).

The values main gave (MAIN_*) were taken from version 0.19.1's source, unchanged, by fingerprint() on the same runs; the
figures and tolerances are this file's own."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
import types
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacplayer as DP
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac import pathcheck as PC
from dac import run as RUN
from dac.files.wav import read_wav, write_wav
from dac.model import spec
from dac.sim.presets import DEMO_DACS
from dac.sink.base import StreamStatus
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

FS = 192000                                  # DAC work's capture rate
TAU_HZ = 1.0 / (2.0 * math.pi * 0.25)        # the bench's settling, 0.25 s
RANGE_V = 1e-3                               # ... and its size after a range change
RELAYS_S = 0.3                               # the analyzer's wait for its relays (qa403.analyzer's default)
GAP_S = 0.1                                  # between two records at the bench (a round trip over USB, a judgement)
WAIT = 2.0                                   # the setting's default


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, str(tmp_path_factory.mktemp("native")))
    N.reset()
    yield
    mp.undo()
    N.reset()


def _analyzer(fs=FS, coupled=True):
    """The simulated analyzer with the bench's settling (coupled) and its relays' waits on the DAC's time base."""
    kw = dict(input_coupling_hz=TAU_HZ, coupling_follows_source=True, range_settle_v=RANGE_V) if coupled else {}
    fake = FakeAnalyzer(realtime=False, seed=5, source_gap_s=GAP_S, **kw)
    qa = QA403(fake, sample_rate=fs, settle_s=RELAYS_S, relock_s=0.0)
    qa.connect()

    def sleep(self, seconds):
        if seconds > 0:
            fake.source_time_s += seconds
    qa._sleep = types.MethodType(sleep, qa)
    qa.clock = types.MethodType(lambda self: float(fake.source_time_s), qa)
    fake._clock = lambda: float(fake.source_time_s)
    qa._input_changed_at = qa.clock()
    qa._attenuator_out_at = qa.clock() - 10.0
    return fake, qa


def _dac():
    return next(make for dev, make in DEMO_DACS if dev.id == "sim-sharp-filter")()


def _settings(wait, fs=FS, **dac):
    s = ST.defaults()
    s["dac"].update(dict(source="Test files", player="This computer", format="PCM", rate=48000, bits=24, capture=fs,
                         settleS=wait), **dac)
    s["noise"]["mains"] = 50
    return s


def _plan(name, f, level=-20.0, ranges="one", seconds=1.4, channels="LR"):
    return RUN.Plan(name, spec("sine", 48000, bits=24, freq=f, level=level, channels=channels), seconds=seconds,
                    ranges=ranges)


def _xt(names):
    """The crosstalk parts named, as the measurement plans them (20 Hz, 39.91 Hz and 1 kHz asked)."""
    s = _settings(0.0)
    s["xtalk"].update(pts="Custom", list="20, 39.91, 1k")
    by = {p.name: p for p in DS.plans("xtalk", s)}
    return [by[n] for n in names]


class _Run:
    """One acquisition on the route: its Raw, the analysis where asked, every part as the listener took it (first, one
    range up, read again), and the files' folder."""

    def __init__(self, root, meas, wait, plans=None, *, fs=FS, coupled=True, analyse=True, player=None, person=False,
                 **dac):
        self.fake, self.qa = _analyzer(fs, coupled)
        s = _settings(wait, fs, **dac)
        if meas == "nmod":
            s["nmod"]["what"] = "Low-level noise modulation (6.4.5)"
        ctx = E.Ctx(qa=self.qa, settings=s)
        root = Path(root)
        ctx.dac_state_dir = root / "state"
        ctx.dac_files_dir = self.folder = root / "files"
        ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}
        dac = _dac()
        if person:
            play = DS.demo_player(self.folder, dac, qa=self.qa, stop_first=True)
            ctx.pause = lambda words, details: play(details["number"])
        else:
            ctx.dac_player = (player or DP.SimulatedPlayer)(dac, self.qa)
        self.parts = {}
        mp = pytest.MonkeyPatch()
        real_part = DS._FileListener.part
        got = self.parts

        def part(listener, plan, entry, sent):
            out = real_part(listener, plan, entry, sent)
            got[plan.name] = out[0]
            return out
        mp.setattr(DS._FileListener, "part", part)
        if plans is not None:
            mp.setattr(DS, "plans", lambda m, ss, l1_dbfs=None, **kw: list(plans))
        try:
            self.raw = DS.acquire(ctx, meas)
            self.res = DA.analyse(self.raw, s) if analyse else None
        finally:
            mp.undo()
        self.rows = {r["name"]: r for r in self.raw.meta["parts"]}

    def continuity(self):
        return next(pc for pc in self.res["dac"]["paths"] if pc.get("name") == "continuity")


def _fit(part):
    f = part.grid.fit
    return f.ppm, f.drift_ppm_per_s


def _digest(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def fingerprint(run):
    """What main's records and figures are compared by: each file's bytes (its fileDigest), each record's samples, each
    part's stored meta (less the play's wall-clock timings), and the analysis's results and path checks."""
    man = json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))
    files = [[f["path"], f["fileDigest"], f["frames"], f["signalFrames"], f.get("closingPilotAt")] for f in man["files"]]
    arrays = {k: hashlib.sha256(np.ascontiguousarray(v).tobytes()).hexdigest()[:16] for k, v in run.raw.arrays.items()}
    rows = {}
    for r in run.raw.meta["parts"]:
        r = json.loads(json.dumps(r, default=str))
        for k in ("meta", "upMeta", "againMeta"):
            if isinstance(r.get(k), dict):
                r[k].pop("play", None)
        rows[r["name"]] = _digest(r)
    out = {"files": files, "arrays": arrays, "rows": rows}
    if run.res is not None:
        out["results"] = _digest(run.res["dac"]["results"])
        out["paths"] = _digest(run.res["dac"]["paths"])
    return out


# ------------------------------------------------------------------------------------------------ crosstalk

XT = ("xt:20:L", "xt:20:R", "xt:39.91:L", "xt:39.91:R", "xt:1000:L", "xt:1000:R")


@pytest.fixture(scope="module")
def crosstalk(tmp_path_factory):
    return {w: _Run(tmp_path_factory.mktemp(f"xt{w}"), "xtalk", w, _xt(XT)) for w in (0.0, WAIT)}


def test_with_the_wait_off_a_crosstalk_run_through_test_files_fails_as_the_bench_did(crosstalk):
    pc = crosstalk[0.0].continuity()
    assert pc["word"] == "failed" and "xt:20:" in pc.get("detail", ""), pc.get("detail")


def test_with_the_wait_on_it_does_not_fail_and_the_20_hz_clock_agrees_with_the_1_khz(crosstalk):
    run = crosstalk[WAIT]
    pc = run.continuity()
    assert pc["word"] != "failed", pc.get("detail")
    assert not run.res["dac"]["record"].get("broken"), run.res["dac"]["record"].get("broken")
    # the 20 Hz and 39.91 Hz records' own fits against the 1 kHz record's on the same channel, the 1 kHz ratio carried
    # back by its own drift over the time between them (the simulated DAC drifts 0.002 ppm/s): ratio within 0.05 ppm,
    # drift within 0.01 ppm/s
    def apart(r):
        out = {}
        for n in ("xt:20:L", "xt:20:R", "xt:39.91:L", "xt:39.91:R"):
            p, ref = r.parts[n], r.parts["xt:1000:" + n[-1]]
            (pp, dd), (p0, d0) = _fit(p), _fit(ref)
            dt = float(p.capture.meta["atS"]) - float(ref.capture.meta["atS"])
            out[n] = (pp - (p0 + d0 * dt), dd - d0)
        return out
    on = apart(run)
    assert all(abs(a) < 0.05 and abs(b) < 0.01 for a, b in on.values()), on
    off = apart(crosstalk[0.0])
    assert max(abs(b) for a, b in off.values()) > 0.05, off            # with the wait off they were bent


def test_each_reading_starts_the_wait_after_its_signal_and_after_the_last_range_change(crosstalk):
    run = crosstalk[WAIT]
    for n in XT:
        m = run.rows[n]["meta"]
        st = m["settle"]
        # in the record's own time: where the reading starts in the file, through the header's fit, and when its first
        # frame came after the last change of range on the acquisition's clock
        assert m["playedFrom"] / 48000.0 >= WAIT - 1e-6 and st["signalS"] >= WAIT - 1e-6, (n, m["playedFrom"], st)
        assert st["rangeS"] is not None and st["rangeS"] >= WAIT, (n, st)
        assert st["limitS"] == WAIT and st["sinceS"] == min(st["signalS"], st["rangeS"])
        assert "2 s after the header" in m["steadyWords"]
    # each file holds the wait's worth more signal for its one reading, and says what it was written for
    files = json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))["files"]
    short = json.loads((crosstalk[0.0].folder / "manifest.json").read_text(encoding="utf-8"))["files"]
    for a, b in zip(files, short):
        assert a["settleS"] == WAIT and "settleS" not in b
        assert a["signalFrames"] - b["signalFrames"] == pytest.approx(WAIT * 48000, abs=1)


# ------------------------------------------------------------------------------------------------ two ranges

@pytest.fixture(scope="module")
def two_ranges(tmp_path_factory):
    """A 20 Hz part and a 1 kHz part on two ranges (the first, one range up, the first read again), wait off and on."""
    plans = [_plan("t20", 20.0, ranges="two"), _plan("t1k", 1000.0, ranges="two")]
    out = {}
    for w in (0.0, WAIT):
        run = _Run(tmp_path_factory.mktemp(f"two{w}"), "thd", w, plans, analyse=False)
        for part in run.parts.values():
            for sub in (part, part.up, part.again):
                if sub is not None:
                    DA._block_check(sub, False)
        out[w] = run
    return out


@pytest.mark.parametrize("which", ("first", "up", "again"))
def test_each_record_of_a_20_hz_part_on_two_ranges_is_clean_with_the_wait_on(two_ranges, which):
    run = two_ranges[WAIT]

    def sub(name):
        p = run.parts[name]
        return {"first": p, "up": p.up, "again": p.again}[which]
    s20, s1k = sub("t20"), sub("t1k")
    assert s20 is not None and s1k is not None, run.rows["t20"]["meta"].get("notes")
    assert s20.blocks["word"] != "failed", s20.blocks["text"]
    st = s20.capture.meta["settle"]
    assert st["signalS"] >= WAIT - 1e-6 and st["rangeS"] >= WAIT and st["sinceS"] >= WAIT - 1e-6, st
    if which != "first":
        # a further record after its own change of range: the wait counted from that change
        assert st["rangeS"] < st["signalS"], st
    (p, d), (p0, d0) = _fit(s20), _fit(s1k)
    assert abs(d - d0) < 0.01, (which, d, d0)


def test_with_the_wait_off_a_record_after_a_range_change_is_bent(two_ranges):
    run = two_ranges[0.0]
    bent = []
    for which in ("up", "again"):
        s20, s1k = getattr(run.parts["t20"], which), getattr(run.parts["t1k"], which)
        bent.append((s20.blocks["word"], abs(_fit(s20)[1] - _fit(s1k)[1])))
        assert "settle" not in s20.capture.meta                            # with 0, nothing new is stored
    assert any(w == "failed" or d > 0.02 for w, d in bent), bent


# ------------------------------------------------------------------------------------------------ with 0: main's

# fingerprint() of the two runs with the wait at 0, from version 0.19.1's source
MAIN_XT = {
 "files": [
  [
   "0001-xt-20-l.wav",
   "sha256:471b0f051007021efb9b701fdda631d503c591f07d8ffbafb255029131f101cf",
   356864,
   246464,
   None
  ],
  [
   "0002-xt-20-r.wav",
   "sha256:ae7ed9fea53f432e64bc71b55ed9889ebc88ccb616122634f2fe4d8c2b64a314",
   356864,
   246464,
   None
  ],
  [
   "0003-xt-39-91-l.wav",
   "sha256:72f4c71638da3e0e88e8240df0cef7d2ad361d0f2f98ca466599f1f46660fc71",
   338432,
   228032,
   None
  ],
  [
   "0004-xt-39-91-r.wav",
   "sha256:b914cdfd2358fc7c36bb4bed5415c959baef42f998dd74966880f3c1a1dc9557",
   338432,
   228032,
   None
  ],
  [
   "0005-xt-1000-l.wav",
   "sha256:f2d6eb0075cbf2ce9ad6772d4ee48237223688f34955535c3318d0027c0a23e5",
   350720,
   240320,
   None
  ],
  [
   "0006-xt-1000-r.wav",
   "sha256:e2c92ffef8dd145541a000cd44f858133699f50e5fb4ed353300dd9cbf90c3df",
   350720,
   240320,
   None
  ]
 ],
 "arrays": {
  "xt:20:L:L": "95d112a69de12c50",
  "xt:20:L:R": "ec25e2c6c99210e6",
  "xt:20:R:L": "65a0c66ed109b3bf",
  "xt:20:R:R": "89cf2edb2835c801",
  "xt:39.91:L:L": "89fa9b2aeb7e327d",
  "xt:39.91:L:R": "ebd39a37d05235fd",
  "xt:39.91:R:L": "311914071ba39792",
  "xt:39.91:R:R": "7aad16f10980fd19",
  "xt:1000:L:L": "ef89db54664c0e68",
  "xt:1000:L:R": "a5b82a4470524ed0",
  "xt:1000:R:L": "d84c1d4515fbe4af",
  "xt:1000:R:R": "1cc0627a9b76975b",
  "L": "95d112a69de12c50",
  "R": "ec25e2c6c99210e6"
 },
 "rows": {
  "xt:20:L": "05b4fbe443ef87d4",
  "xt:20:R": "4c275d899ca74245",
  "xt:39.91:L": "2d4b51c2904ce382",
  "xt:39.91:R": "6348bd598efbddd8",
  "xt:1000:L": "fc6465ff24dbd43c",
  "xt:1000:R": "42c37eaa79948764"
 },
 "results": "2d1f0f4604ac0ef3",
 "paths": "3e2779748866dfe5"
}
MAIN_TWO = {
 "files": [
  [
   "0001-t20.wav",
   "sha256:ab85493d57dc0bcd29a531c2ffab9f118c49224de9587be8d21b79af596b4397",
   561792,
   451392,
   None
  ],
  [
   "0002-t1k.wav",
   "sha256:212b680495c65af546584744462260969d8e9754d3c19513bb0832493d572fb2",
   543360,
   432960,
   None
  ]
 ],
 "arrays": {
  "t20:L": "95d112a69de12c50",
  "t20:R": "9e01662c3ce5265c",
  "t20@up:L": "ebfe56e12173fdb6",
  "t20@up:R": "4b10e55856e35aad",
  "t20@again:L": "7869460ec8ad9345",
  "t20@again:R": "f447859168e91569",
  "t1k:L": "8ca86b44cf4cf264",
  "t1k:R": "f25eab8892bf595c",
  "t1k@up:L": "841456ac2637849f",
  "t1k@up:R": "b2a9ebcfcb1cbc60",
  "t1k@again:L": "4573790683806a2c",
  "t1k@again:R": "64b1783a546603f4",
  "L": "95d112a69de12c50",
  "R": "9e01662c3ce5265c"
 },
 "rows": {
  "t20": "0d775d5b62752715",
  "t1k": "bea65bc3e9e5ff38"
 }
}


def test_with_the_wait_at_0_the_files_records_and_figures_are_main_s(crosstalk, two_ranges):
    assert fingerprint(crosstalk[0.0]) == MAIN_XT
    assert fingerprint(two_ranges[0.0]) == MAIN_TWO


# ------------------------------------------------------------------------------------------------ a real fault

class _Dropout(DP.SimulatedPlayer):
    """The demo's player, the file it plays silent for 48 frames from file frame `at` of its signal (as a silent
    dropout of the stream would leave it)."""

    def __init__(self, sim, qa, at=0, **kw):
        super().__init__(sim, qa, **kw)
        self.at = int(at)

    def _begin(self, src, after_s, gen):
        codes, rate, bits = read_wav(src)
        lead = int(round(float(self.lead_of(src)) * rate)) if hasattr(self, "lead_of") else 0
        from dac.files import header as H
        k = lead + int(round(H.header_seconds() * rate)) + self.at
        codes = np.array(codes)
        codes[k:k + 48] = 0
        out = Path(src).with_name("dropout-" + Path(src).name)
        write_wav(out, codes, rate, bits)
        super()._begin(out, after_s, gen)


@pytest.mark.parametrize("into", ("early", "late", "lead"))
def test_a_dropout_in_the_span_read_fails_continuity_and_one_in_the_lead_in_is_outside_it(tmp_path, into):
    lead = int(WAIT * 48000)
    at = {"early": lead + 480, "late": lead + int(1.2 * 48000), "lead": int(0.8 * 48000)}[into]
    run = _Run(tmp_path, "thd", WAIT, [_plan("t20", 20.0)], analyse=False,
               player=lambda sim, qa: _Dropout(sim, qa, at=at))
    part = run.parts["t20"]
    k0 = float(part.capture.meta["playedFrom"])
    DA._block_check(part, False)
    word = PC.continuity([part], StreamStatus()).word
    if into == "lead":
        assert at + 48 < k0 and word != "failed", (at, k0, word)
    else:
        assert k0 < at < k0 + 1.4 * 48000 and word == "failed", (at, k0, word)


# ------------------------------------------------------------------------------------------------ plays and players

class _DeafOnce(DP.SimulatedPlayer):
    """The demo's player, playing nothing the first time it is asked (a DAC that did not wake)."""

    def __init__(self, sim, qa, **kw):
        super().__init__(sim, qa, **kw)
        self.asked = 0

    def play(self, path, **kw):
        self.asked += 1
        if self.asked == 1:
            self.stop()
            return
        super().play(path, **kw)


def test_the_header_is_still_read_and_a_part_not_heard_is_played_again(tmp_path):
    run = _Run(tmp_path, "thd", WAIT, [_plan("t1k", 1000.0, seconds=0.5)], fs=48000, coupled=False, analyse=False,
               player=_DeafOnce)
    m = run.rows["t1k"]["meta"]
    assert m["play"]["tries"] == 2 and m["header"]["number"] == 1
    assert m["settle"]["signalS"] >= WAIT - 1e-6 and m["settle"]["rangeS"] >= WAIT


def test_files_the_person_plays_get_the_same_wait(tmp_path):
    run = _Run(tmp_path, "thd", WAIT, [_plan("t20", 20.0, ranges="two", seconds=0.5)], fs=48000, analyse=False,
               person=True, player="I play them")
    for tag in ("meta", "upMeta", "againMeta"):
        st = run.rows["t20"][tag]["settle"]
        assert st["signalS"] >= WAIT - 1e-6 and st["rangeS"] >= WAIT, (tag, st)


# ------------------------------------------------------------------------------------------------ the files

def test_a_set_written_for_one_wait_is_not_played_with_another(tmp_path):
    from dac.sink.files import play_seconds, write_set
    plans = [_plan("t1k", 1000.0, seconds=0.5, ranges="two")]
    write_set(tmp_path / "w2", plans, settle_s=WAIT)
    write_set(tmp_path / "w0", plans)
    from dac.files.manifest import Manifest
    e2, e0 = Manifest.read(tmp_path / "w2").files[0], Manifest.read(tmp_path / "w0").files[0]
    assert e2.settle_s == WAIT and e0.settle_s == 0.0 and "settleS" not in e0.to_json()
    # three readings from one play: the wait three times over
    assert e2.signal_frames - e0.signal_frames == pytest.approx(3 * WAIT * 48000, abs=1)
    sent = DS._sent_of(plans[0], None)
    assert e2.signal_frames == math.ceil(play_seconds(0.5, sent, "two", WAIT) * 48000)
    d2, d0 = DS.dac_settings(_settings(WAIT)), DS.dac_settings(_settings(0.0))
    assert DS._exported_set([tmp_path / "w2"], d2, plans, None) is not None
    assert DS._exported_set([tmp_path / "w2"], d0, plans, None) is None
    assert DS._exported_set([tmp_path / "w0"], d2, plans, None) is None
    assert DS._exported_set([tmp_path / "w0"], d0, plans, None) is not None


def test_dsd_files_are_written_and_read_as_they_were():
    assert DS.files_settle_s({"format": "DSD", "settleS": WAIT}) == 0.0
    assert DS.files_settle_s({"format": "PCM", "settleS": WAIT}) == WAIT
    assert DS.files_settle_s({"format": "PCM", "settleS": 0}) == 0.0


def test_the_setting_is_offered_where_it_acts():
    f = ST.SCHEMA["dac"]["settleS"]
    assert f.relevant({"source": "Audio device"}) and f.relevant({"source": "Test files", "format": "PCM"})
    assert not f.relevant({"source": "Test files", "format": "DSD"})
    assert not f.relevant({"source": "Analyzer outputs"})


# ------------------------------------------------------------------------------------------------ noise modulation

NMOD_WEAK = tuple(f"lowmod:{-k}" for k in range(50, 131, 10))


@pytest.fixture(scope="module")
def nmod(tmp_path_factory):
    """Low-level noise modulation on the route (the plain simulated analyzer, short readings), the wait at 0, as main
    ran it, and at 2 s with the part at -60 dB never heard."""
    class Deaf(DP.SimulatedPlayer):
        def play(self, path, **kw):
            # (the private copy it plays: the file's name, a number after it where one copy is already there)
            if re.search(r"-lowmod-60(-|$)", Path(path).stem):
                self.stop()
                return
            super().play(path, **kw)
    return {0.0: _Run(tmp_path_factory.mktemp("nm0"), "nmod", 0.0, fs=48000, coupled=False, readS=0.3),
            WAIT: _Run(tmp_path_factory.mktemp("nm2"), "nmod", WAIT, fs=48000, coupled=False, readS=0.3,
                       player=Deaf)}


def _lowmod(run):
    nm = next(r for r in run.res["dac"]["results"] if r["procedure"] == "aes17more.noise_mod_low")
    return nm


def test_the_weak_tones_files_end_with_a_closing_pilot_and_are_timed_by_the_pilots(nmod):
    run = nmod[0.0]
    files = {f["name"]: f for f in json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))["files"]}
    assert "closingPilotAt" not in files["lowmod:-40"] and "closingPilotAt" in files["zero"]
    for n in NMOD_WEAK:
        assert files[n]["closingPilotAt"] >= files[n]["signalAt"] + files[n]["signalFrames"]
        m = run.rows[n]["meta"]
        assert m.get("closingPilot") and "pilots" not in m, (n, m.get("pilots"))
        assert run.parts[n].grid is not None and run.parts[n].grid.fit.source.startswith("pilots"), n
        # the reading ends before the closing pilot's idle starts: the span read never holds it
        assert m["playedFrom"] + len(run.raw.arrays[n + ":L"]) <= files[n]["signalFrames"]     # (captured at 48 kHz)


def test_noise_modulation_gives_its_low_level_figures_where_main_gave_none(nmod):
    # main read the -40 dB level alone ("fewer than two levels read"): every reading a dash
    nm = _lowmod(nmod[0.0])
    rec = nm["record"]["noiseModLow"]
    for c in "LR":
        assert rec[c]["belowIdle"] is True and rec[c]["levelsReadDb"][0] == -40.0, rec[c]
        assert len(rec[c]["levelsReadDb"]) > len(MAIN_NMOD_READ_DB), rec[c]["levelsReadDb"]
    assert all(rd.get("value") is not None for rd in nm["readings"]), [rd for rd in nm["readings"]
                                                                       if rd.get("value") is None][:2]


def test_the_figures_above_the_weak_tones_are_main_s(nmod):
    run = nmod[0.0]
    for n in ("zero", "lowmod:-40"):
        assert fingerprint_part(run, n) == MAIN_NMOD_PARTS[n], n
    rec = _lowmod(run)["record"]["noiseModLow"]
    for c in "LR":
        got = (rec[c]["idleDbv"], rec[c]["toneDbvByLevel"]["-40"], rec[c]["dof"])
        assert got == MAIN_NMOD_RECORD[c], (c, got)


def fingerprint_part(run, name):
    r = json.loads(json.dumps(run.rows[name], default=str))
    r["meta"].pop("play", None)
    return {"row": _digest(r), "L": hashlib.sha256(np.ascontiguousarray(run.raw.arrays[name + ":L"]).tobytes()).hexdigest()[:16]}


def test_with_the_wait_on_the_weak_tones_are_read_and_a_part_never_played_is_not_heard(nmod):
    run = nmod[WAIT]
    gone = {x["name"]: x for x in run.raw.meta.get("leftOut") or []}
    assert list(gone) == ["lowmod:-60"] and "not heard" in gone["lowmod:-60"]["words"], gone
    for n in NMOD_WEAK:
        if n == "lowmod:-60":
            continue
        assert run.parts[n].grid is not None and run.rows[n]["meta"]["settle"]["signalS"] >= WAIT - 1e-6, n


# main's: the zero and -40 dB parts' records (fingerprint_part), the idle noise, the -40 dB tone (dBV) and the
# degrees of freedom of the idle noise's bands, and the levels it read
MAIN_NMOD_PARTS = {
 "zero": {
  "row": "4ee2f5c5b12cb5bd",
  "L": "44596455c8206a59"
 },
 "lowmod:-40": {
  "row": "daa7b10bc407e29d",
  "L": "7f88aacbceef74a3"
 }
}
MAIN_NMOD_RECORD = {"L": (-110.40493320649254, -33.979399999581624, 172.3781029097485),
                    "R": (-110.37826381055757, -33.97939309656482, 172.3781029097485)}
MAIN_NMOD_READ_DB = [-40.0]
