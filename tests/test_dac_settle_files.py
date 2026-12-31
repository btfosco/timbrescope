"""The wait for the input to settle on the test-file route (app.dacsource._FileListener, dac.sink.files.play_seconds):
every reading starts at least dac.settleS after its signal starts in the file and after the input range last changed,
each PCM file this computer plays long enough for every reading taken from one play of it with the wait before each.
Nothing is measured to decide it and nothing is recorded twice. Files the person plays, and DSD files, are as main's.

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
from conftest import run_native_dir  # noqa: E402

FS = 192000                                  # DAC work's capture rate
TAU_HZ = 1.0 / (2.0 * math.pi * 0.25)        # the bench's settling, 0.25 s
RANGE_V = 1e-3                               # ... and its size after a range change
RELAYS_S = 0.3                               # the analyzer's wait for its relays (qa403.analyzer's default)
GAP_S = 0.1                                  # between two records at the bench (a round trip over USB, a judgement)
WAIT = 2.0                                   # the setting's default


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _analyzer(fs=FS, coupled=True, synced=True, relays=RELAYS_S):
    """The simulated analyzer with the bench's settling (coupled) and its relays' waits on the DAC's time base
    (synced); synced=False: the simulator as shipped, its relays waited on the computer's clock while the DAC's time
    stands, so its own clock and the acquisition's do not agree."""
    kw = dict(input_coupling_hz=TAU_HZ, coupling_follows_source=True, range_settle_v=RANGE_V) if coupled else {}
    fake = FakeAnalyzer(realtime=False, seed=5, source_gap_s=GAP_S, **kw)
    qa = QA403(fake, sample_rate=fs, settle_s=relays, relock_s=0.0)
    qa.connect()
    if not synced:
        return fake, qa

    def sleep(self, seconds):
        if seconds > 0:
            fake.source_time_s += seconds
    qa._sleep = types.MethodType(sleep, qa)
    qa.clock = types.MethodType(lambda self: float(fake.source_time_s), qa)
    fake._clock = lambda: float(fake.source_time_s)
    qa._input_changed_at = qa.clock()
    qa._attenuator_out_at = qa.clock() - 10.0
    return fake, qa


def _dac(dev_id="sim-sharp-filter"):
    return next(make for dev, make in DEMO_DACS if dev.id == dev_id)()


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

    def __init__(self, root, meas, wait, plans=None, *, fs=FS, coupled=True, analyse=True, player_cls=None, person=False,
                 levels=True, before=None, should_stop=None, synced=True, relays=RELAYS_S, **dac):
        self.fake, self.qa = _analyzer(fs, coupled, synced, relays)
        self.records = []                     # every record: (the DAC's time when it was asked, its frames)
        real_record = self.qa.record

        def record(n, *a, **k):
            self.records.append((float(self.fake.source_time_s), int(n)))
            return real_record(n, *a, **k)
        self.qa.record = record
        s = _settings(wait, fs, **dac)
        if meas == "nmod":
            s["nmod"]["what"] = "Low-level noise modulation (6.4.5)"
        ctx = E.Ctx(qa=self.qa, settings=s, **({"should_stop": should_stop} if should_stop else {}))
        root = Path(root)
        ctx.dac_state_dir = root / "state"
        ctx.dac_files_dir = self.folder = root / "files"
        if levels:
            ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 2.0}
        self.ctx = ctx
        if before is not None:
            before(self)
        dac = _dac("sim-dsd" if s["dac"].get("format") == "DSD" else "sim-sharp-filter")
        if person:
            play = DS.demo_player(self.folder, dac, qa=self.qa, stop_first=True)
            ctx.pause = lambda words, details: play(details["number"])
        else:
            ctx.dac_player = (player_cls or DP.SimulatedPlayer)(dac, self.qa)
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
    part's stored meta (less the play's wall-clock timings, and less what a DSD part says of its rendering, dsdMade, which
    came later: the DSD test reads it), and the analysis's results and path checks."""
    man = json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))
    files = [[f["path"], f["fileDigest"], f["frames"], f["signalFrames"], f.get("closingPilotAt")] for f in man["files"]]
    arrays = {k: hashlib.sha256(np.ascontiguousarray(v).tobytes()).hexdigest()[:16] for k, v in run.raw.arrays.items()}
    rows = {}
    for r in run.raw.meta["parts"]:
        r = json.loads(json.dumps(r, default=str))
        for k in ("meta", "upMeta", "againMeta"):
            if isinstance(r.get(k), dict):
                r[k].pop("play", None)
                r[k].pop("dsdMade", None)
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
    # The DAC's warm-up entered as 5 minutes, as the settings' default had it when MAIN_XT was taken: its default is 0
    # ("not entered") since 0.39.0, which adds AES17's warm-up departure to every result and so moves the results'
    # digest by that note alone. MAIN_XT is compared under the condition it was taken under, never regenerated.
    # What versions after 0.59.0 changed on purpose is put back for that run too (tests/as_0_59.py)
    import as_0_59
    out = {}
    for w in (0.0, WAIT):
        with pytest.MonkeyPatch.context() as mp:
            if w == 0.0:
                as_0_59.put_back(mp)
            out[w] = _Run(tmp_path_factory.mktemp(f"xt{w}"), "xtalk", w, _xt(XT), warmupMin=5.0)
    return out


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
        assert st["rangeS"] is not None and st["limitS"] == WAIT and st["sinceS"] == min(st["signalS"], st["rangeS"])
        # and by the analyzer's own time of its last change, carried to the reading's first sample
        assert m["sinceChangeS"] >= WAIT, (n, m["sinceChangeS"])
        assert "2 s after the header" in m["steadyWords"]
    # each file is long enough for its readings with the wait, and says what it was written for
    files = json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))["files"]
    short = json.loads((crosstalk[0.0].folder / "manifest.json").read_text(encoding="utf-8"))["files"]
    for a, b in zip(files, short):
        assert a["settleS"] == WAIT and "settleS" not in b and a["signalFrames"] > b["signalFrames"] + WAIT * 48000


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
    assert st["signalS"] >= WAIT - 1e-6 and st["sinceS"] >= WAIT - 1e-6, st
    # the analyzer's own time since its last change of range at the record's start, and its lead-in (the block's first
    # frame comes that long after the start, qa403.analyzer's since_change_s)
    from qa403 import signals as QS
    assert s20.capture.meta["sinceChangeS"] + QS.lead_frames(FS) / FS >= WAIT, s20.capture.meta["sinceChangeS"]
    if which != "first":
        # a further record after its own change of range: the wait counted from that change
        assert s20.capture.meta["sinceChangeS"] < st["signalS"], st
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
               player_cls=lambda sim, qa: _Dropout(sim, qa, at=at))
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
               player_cls=_DeafOnce)
    m = run.rows["t1k"]["meta"]
    assert m["play"]["tries"] == 2 and m["header"]["number"] == 1
    assert m["settle"]["signalS"] >= WAIT - 1e-6 and m["sinceChangeS"] >= WAIT


def _person(root, wait):
    """A part on two ranges played by the person (the demo's player when asked), the DAC's level not known."""
    return _Run(root, "thd", wait, [_plan("t20", 20.0, ranges="two", seconds=0.5)], fs=48000, analyse=False,
                person=True, player="I play them", levels=False)


@pytest.mark.parametrize("wait", (0.0, WAIT, 7.5))
def test_files_the_person_plays_are_written_and_read_as_on_main_whatever_the_setting(tmp_path, wait):
    assert fingerprint(_person(tmp_path, wait)) == MAIN_PERSON


# ------------------------------------------------------------------------------------------------ the files

def test_a_set_written_for_one_wait_is_not_played_with_another(tmp_path):
    from dac.sink.files import play_seconds, write_set
    plans = [_plan("t1k", 1000.0, seconds=0.5, ranges="two")]
    write_set(tmp_path / "w2", plans, settle_s=WAIT)
    write_set(tmp_path / "w0", plans)
    from dac.files.manifest import Manifest
    e2, e0 = Manifest.read(tmp_path / "w2").files[0], Manifest.read(tmp_path / "w0").files[0]
    assert e2.settle_s == WAIT and e0.settle_s == 0.0 and "settleS" not in e0.to_json()
    sent = DS._sent_of(plans[0], None)
    assert e2.signal_frames > e0.signal_frames
    assert e2.signal_frames == math.ceil(play_seconds(0.5, sent, "two", WAIT) * 48000)
    d2, d0 = DS.dac_settings(_settings(WAIT)), DS.dac_settings(_settings(0.0))
    assert DS._exported_set([tmp_path / "w2"], d2, plans, None) is not None
    assert DS._exported_set([tmp_path / "w2"], d0, plans, None) is None
    assert DS._exported_set([tmp_path / "w0"], d2, plans, None) is None
    assert DS._exported_set([tmp_path / "w0"], d0, plans, None) is not None


def _dsd(root, wait):
    """A DSD part on the route, the wait set as given: its file and its record."""
    s = _settings(wait, 48000, format="DSD", acquisitionS=0.3)
    plan = next(p for p in DS.plans("thd", s) if p.name == "dsd:pol")
    return _Run(root, "thd", wait, [plan], fs=48000, coupled=False, analyse=False, format="DSD", acquisitionS=0.3)


@pytest.mark.parametrize("wait", (0.0, WAIT))
def test_dsd_files_are_written_and_read_as_they_were(tmp_path, wait):
    run = _dsd(tmp_path, wait)
    assert fingerprint(run) == MAIN_DSD
    assert run.rows["dsd:pol"]["meta"]["dsdMade"] == {"seconds": 0.3, "ranges": "one"}


# ------------------------------------------------------------------------------------------------ the rule to the sample

def test_a_wait_off_the_frame_grid_is_held_to_the_sample_at_four_times_the_files_rate(tmp_path):
    wait = 1.500009                          # 72000.43 frames of the file at 48 kHz (the span holds the reading)
    run = _Run(tmp_path, "thd", wait, [_plan("t1k", 1000.0, seconds=0.5)], analyse=False)
    m = run.rows["t1k"]["meta"]
    assert "playedFromWords" not in m                                   # cut from the header's own span
    # the reading's first sample, in the file through the header's fit, is not before the wait has passed
    assert m["playedFrom"] >= wait * 48000, (m["playedFrom"], wait * 48000)
    assert m["playedFrom"] < wait * 48000 + 1.0                         # and no more than a frame after it


def test_a_range_changed_by_something_else_just_before_a_part_counts(tmp_path):
    def outside(run):
        run.qa.set_input_range(12)
        run.qa.set_input_range(0)            # the range the part's span takes: the listener changes nothing
        run.changed = float(run.fake.source_time_s)
    run = _Run(tmp_path, "thd", WAIT, [_plan("t1k", 1000.0, seconds=0.5)], fs=48000, analyse=False, before=outside)
    m = run.rows["t1k"]["meta"]
    assert m["ranges"] == [0]
    # the analyzer's own count of frames since the change: the wait, and never more than its clock's time since it
    st = m["settle"]
    assert st["rangeS"] is not None and WAIT <= st["rangeS"] <= m["sinceChangeS"] + 0.1, (st, m["sinceChangeS"])


def test_a_reading_too_long_for_one_record_with_the_wait_is_refused_before_anything_plays(tmp_path, monkeypatch):
    # one record of 0.9 s at 192 kHz: the reading (0.3 s asked, 0.42 s of whole periods and margins; 162000 frames at
    # the 384 kHz the file is sized for) fits, the reading and the half second of the wait in front of it do not
    monkeypatch.setattr(RUN, "MAX_FRAMES", 172000)
    run = {}
    with pytest.raises(E.MeasureError, match="can't be recorded at 192 kHz"):
        _Run(tmp_path, "thd", WAIT, [_plan("t1k", 1000.0, seconds=0.3)], analyse=False,
             before=lambda r: run.setdefault("r", r))
    assert run["r"].records == []                                       # nothing recorded, nothing played


def test_a_long_wait_is_never_one_record_and_a_stop_is_heard_within_a_second(tmp_path):
    wait = 10.0
    run = _Run(tmp_path, "thd", wait, [_plan("t1k", 1000.0, ranges="two", seconds=0.5)], fs=48000, coupled=False,
               analyse=False)
    from dac.files import header as H
    span = DS._chunks((DS.PLAY_AFTER_S + DS.PLAY_START_MOST_S + H.header_seconds() + DS.READ_LEAD_S) * 48000)
    n_read = len(run.raw.arrays["t1k:L"])
    longest = max(n for _, n in run.records)
    assert longest <= max(span, DS._chunks(n_read + DS.WAIT_PIECE_S * 48000)), (longest, span, n_read)
    for tag in ("meta", "upMeta", "againMeta"):
        assert run.rows["t1k"][tag]["settle"]["sinceS"] >= wait - 1e-6, tag
    # a Stop asked 4 s into the wait before the first reading is heard within a second of the DAC's time
    asked = {}

    def stop_soon(r):
        asked["run"] = r
    def should_stop():
        r = asked.get("run")
        if r is None or len(r.records) < 3:
            return False
        t0 = r.records[2][0]                 # (the span, then the wait's pieces)
        if float(r.fake.source_time_s) >= t0 + 4.0:
            asked.setdefault("at", float(r.fake.source_time_s))
            return True
        return False
    with pytest.raises(E.Cancelled):
        _Run(tmp_path / "stop", "thd", wait, [_plan("t1k", 1000.0, seconds=0.5)], fs=48000, coupled=False,
             analyse=False, before=stop_soon, should_stop=should_stop)
    r = asked["run"]
    assert float(r.fake.source_time_s) - asked["at"] <= 1.0, (asked["at"], r.fake.source_time_s)


@pytest.mark.parametrize("relays", (2.0, 3.0))
def test_every_reading_a_part_can_take_lies_in_its_file_at_the_worst(tmp_path, monkeypatch, relays):
    """The player's largest start allowance, the DAC's level not known (the span on the highest range, the reading
    after it on a lower one), the relays' wait in force (3 s: longer than the wait), a part on two ranges and its first
    reading overloaded: the part is played again on the range up (no room for a retake is written into a file), and
    there every reading is taken, none dropped, none past the signal's end."""
    monkeypatch.setattr(DS, "PLAY_START_S", DS.PLAY_START_MOST_S)
    real_capture, done = DS._FileListener._capture, []

    def capture(self, plan, sent, rec, k0, k1, seq, periods, read_s, played_from, **where):
        cap = real_capture(self, plan, sent, rec, k0, k1, seq, periods, read_s, played_from, **where)
        if not done:
            done.append(1)
            cap = dataclasses.replace(cap, overloaded=True)
        return cap
    monkeypatch.setattr(DS._FileListener, "_capture", capture)

    run = _Run(tmp_path, "thd", WAIT, [_plan("t20", 20.0, ranges="two")], fs=48000, analyse=False, levels=False,
               relays=relays)
    row = run.rows["t20"]
    assert done and row["up"] and row["again"], row["meta"].get("notes")
    assert not [n for n in row["meta"].get("notes", []) if "was not taken" in n], row["meta"].get("notes")
    assert row["meta"]["play"]["tries"] == 2 and row["meta"]["play"]["missed"][0]["kind"] == "ended"
    for tag in ("meta", "upMeta", "againMeta"):
        assert row[tag]["settle"]["rangeS"] >= WAIT and row[tag]["settle"]["signalS"] >= WAIT - 1e-6, tag
    frames = json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))["files"][0]["signalFrames"]
    for tag, key in (("meta", "t20:L"), ("upMeta", "t20@up:L"), ("againMeta", "t20@again:L")):
        end = row[tag]["playedFrom"] + len(run.raw.arrays[key])           # (captured at the file's rate)
        assert end <= frames, (tag, end, frames)


def test_with_the_simulator_as_shipped_every_reading_of_a_part_on_two_ranges_is_taken_at_its_deadline(tmp_path):
    """The simulator's own clock and the acquisition's apart (its relays, 1.5 s, waited on the computer's clock while
    the DAC's time stands), the wait 2 s: the first reading, one range up and read again are all taken, each the wait's
    frames after its change of range and the wait into its signal."""
    run = _Run(tmp_path, "thd", WAIT, [_plan("t20", 20.0, ranges="two", seconds=0.5)], fs=48000, coupled=False,
               analyse=False, synced=False, relays=1.5)
    row = run.rows["t20"]
    assert row["up"] and row["again"], row["meta"].get("notes")
    for tag in ("meta", "upMeta", "againMeta"):
        st = row[tag]["settle"]
        assert st["rangeS"] >= WAIT and st["signalS"] >= WAIT - 1e-6, (tag, st)


def test_every_reading_starts_at_the_one_deadline_even_with_the_latest_timestamp_allowed(tmp_path, monkeypatch):
    """The header's fit warning that its start may be half a pilot cycle out, and every record's start reported late
    by the whole slack the reader allows for: the span's reading and a further record's are both no earlier than the
    deadline with its half cycle (the further one placed where the late timestamp puts it, so its true place is the
    slack earlier)."""
    from dac.files import header as H
    real = H.read_header

    def warned(*a, **k):
        hr = real(*a, **k)
        return dataclasses.replace(hr, note="The pilot's edge and its phase disagree.") if hr.fit is not None else hr
    monkeypatch.setattr(H, "read_header", warned)
    half = 0.5 * 48000 / 997.0
    real_timed = DS._FileListener._record_timed
    late = {}

    def timed(self, n, start=None):
        rec, mono, on_player, t = real_timed(self, n, start)
        if t is not None and late.get("on"):
            t += self._slack_frames() / float(self.fs)
        late["on"] = True                      # (the span's own record places itself through the header)
        return rec, mono, on_player, t
    monkeypatch.setattr(DS._FileListener, "_record_timed", timed)
    for wait, further in ((1.5, False), (2.5, True)):
        late.clear()
        run = _Run(tmp_path / str(wait), "thd", wait, [_plan("t1k", 1000.0, seconds=0.5)], analyse=False)
        m = run.rows["t1k"]["meta"]
        assert ("playedFromWords" in m) is further
        true = m["playedFrom"] - (DS._FileListener._slack_frames(types.SimpleNamespace(fs=FS)) * 48000 / FS
                                  if further else 0.0)
        assert true >= wait * 48000 + half - 1e-6, (wait, true, wait * 48000 + half)


def test_the_closing_pilot_s_record_is_bounded_as_the_others_are(tmp_path):
    s = _settings(WAIT, 48000, acquisitionS=0.5)
    zero = next(p for p in DS.plans("noise", s) if p.name == "zero")
    run = _Run(tmp_path, "noise", WAIT, [zero], fs=48000, coupled=False, analyse=False, acquisitionS=0.5)
    assert run.rows["zero"]["meta"].get("closingPilot"), run.rows["zero"]["meta"].get("pilots")
    from dac.files import header as H
    span = DS._chunks((DS.PLAY_AFTER_S + DS.PLAY_START_MOST_S + H.header_seconds() + WAIT) * 48000
                      + len(run.raw.arrays["zero:L"]))
    rest = sorted(n for _, n in run.records)[:-1]           # every record but the span
    assert max(rest) <= 3.0 * 48000, (max(rest) / 48000.0)
    assert max(n for _, n in run.records) <= span


def test_a_set_exported_for_another_word_length_is_not_used_and_fresh_files_are_read(tmp_path):
    from dac.sink.files import write_set

    def part(bits):
        s = _settings(WAIT, 48000, bits=bits, acquisitionS=0.5)
        return dataclasses.replace(next(p for p in DS.plans("thd", s) if p.name == "t20"), ranges="one")
    write_set(tmp_path / "export", [part(24)], settle_s=WAIT)

    def exported(run):
        run.ctx.dac_export_dirs = [tmp_path / "export"]
    run = _Run(tmp_path / "run", "thd", WAIT, [part(16)], fs=48000, coupled=False, analyse=False, bits=16,
               before=exported)
    assert (tmp_path / "run" / "files" / "manifest.json").is_file()            # its own set, written fresh
    assert run.rows["t20"]["meta"]["file"]["number"] == 1 and len(run.raw.arrays["t20:L"])


def test_a_reading_the_file_can_no_longer_hold_has_the_part_played_again(tmp_path):
    """A 20 s reading planned into the span on the range the DAC's level as last known gave (here ten times its real
    level), which its pilot then shows is wrong: the span's reading is spent, and the readings on the right range
    would run past the signal; the part is played again, and there every reading is taken."""
    def louder(run):
        run.ctx.dac_levels = {"l1Dbfs": 0.0, "l2V": 20.0}
    run = _Run(tmp_path, "thd", WAIT, [_plan("t1k", 1000.0, ranges="two", seconds=20.0)], fs=48000, coupled=False,
               analyse=False, before=louder)
    row = run.rows["t1k"]
    assert row["up"] and row["again"], row["meta"].get("notes")
    assert not [n for n in row["meta"].get("notes", []) if "was not taken" in n]
    assert row["meta"]["play"]["tries"] == 2 and row["meta"]["play"]["missed"][0]["kind"] == "ended"


# ------------------------------------------------------------------------------------------------ kept runs

def test_a_run_kept_before_the_wait_is_not_said_to_have_waited():
    import gzip
    from app import report as RP
    kept = json.loads(gzip.open(Path(__file__).resolve().parent / "fixtures" / "present" / "check_dc_quick.json.gz").read())
    assert kept["settings"]["dac"]["source"] == "Test files" and kept["settings"]["dac"]["settleS"] == 2.0
    assert "Settling time" not in RP._dac_settings_text(kept, "dac")
    assert not any(k == "Settling time" for k, _ in RP._setting_parts(kept, "dac"))
    now = json.loads(json.dumps(kept["settings"]))
    now["dac"]["settleS"] = 3.0
    unused = ST.not_used_by("dac", kept["settings"], kept["results"])
    item = next(c for c in ST.changes("dac", now, kept["settings"], unused)["run"] if c["key"] == "settleS")
    assert item["used"] is False
    # a run that waited says so, and its setting is counted as used
    waited = json.loads(json.dumps(kept))
    waited["results"]["dac"]["record"]["settleS"] = 2.0
    assert "Settling time 2 s" in RP._dac_settings_text(waited, "dac")
    assert any(k == "Settling time" for k, _ in RP._setting_parts(waited, "dac"))
    unused = ST.not_used_by("dac", waited["settings"], waited["results"])
    item = next(c for c in ST.changes("dac", now, waited["settings"], unused)["run"] if c["key"] == "settleS")
    assert item["used"] is True


def test_a_run_that_waited_keeps_the_wait_in_its_record(crosstalk):
    assert crosstalk[WAIT].res["dac"]["record"]["settleS"] == WAIT
    assert "settleS" not in crosstalk[0.0].res["dac"]["record"]


# fingerprint() of the person's part and of the DSD part, from version 0.19.1's source
MAIN_PERSON = {
 "files": [
  [
   "0001-t20.wav",
   "sha256:54c0d76abd65bac3fd4ba1c2282501ecc6900185375c86d165b590f493844bcc",
   432768,
   322368,
   None
  ]
 ],
 "arrays": {
  "t20:L": "4b74cfd5afac8ec3",
  "t20:R": "fb87deb89656c7cb",
  "t20@up:L": "deddb98a45186fdf",
  "t20@up:R": "b3d5132bf9687714",
  "t20@again:L": "ef38610a5e19c89c",
  "t20@again:R": "73a45cd9fd1a9e10",
  "L": "4b74cfd5afac8ec3",
  "R": "fb87deb89656c7cb"
 },
 "rows": {
  "t20": "9f37557daf1fd3d1"
 }
}
MAIN_DSD = {
 "files": [
  [
   "0001-dsd-pol.dsf",
   "sha256:dd0e01c426e0710652c96b83d7422a04bc73e99ad59518a39ae711649e015f47",
   18985344,
   12493824,
   None
  ]
 ],
 "arrays": {
  "dsd:pol:L": "92d5e24d697d6816",
  "dsd:pol:R": "2e370011db1623b9",
  "L": "92d5e24d697d6816",
  "R": "2e370011db1623b9"
 },
 "rows": {
  "dsd:pol": "3dfce56b2b9bc825"
 }
}
